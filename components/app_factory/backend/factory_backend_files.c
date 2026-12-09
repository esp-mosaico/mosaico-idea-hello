// SPDX-License-Identifier: Apache-2.0
#include "factory_backend_internal.h"
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "esp_log.h"
#include "factory_storage.h"


static esp_err_t nand_mount(void)
{
    return factory_storage_mount();
}

static bool make_path(char *dest, size_t capacity, const char *directory, const char *name)
{
    const int length = snprintf(dest, capacity, "%s/%s", directory, name);
    return length >= 0 && (size_t)length < capacity;
}

void factory_hw_file_completion_locked(factory_command_t command, bool ok)
{
    if (command == FACTORY_CMD_NAND_SELECT) {
        factory_hw_backend.state.file_selection_ok = ok;
        factory_hw_backend.state.file_selection_generation++;
    } else if (command == FACTORY_CMD_NAND_DELETE) {
        factory_hw_backend.state.file_delete_ok = ok;
        factory_hw_backend.state.file_delete_generation++;
    }
}

void factory_hw_file_completion(factory_command_t command, bool ok)
{
    factory_hw_state_lock();
    factory_hw_file_completion_locked(command, ok);
    factory_hw_state_unlock();
}

static void invalidate_files_locked(const char *message)
{
    factory_hw_backend.state.files_valid = false;
    factory_hw_backend.state.file_count = 0;
    factory_hw_backend.state.selected_file = -1;
    memset(factory_hw_backend.state.files, 0, sizeof(factory_hw_backend.state.files));
    factory_hw_backend.state.file_content[0] = '\0';
    snprintf(factory_hw_backend.state.nand_status, sizeof(factory_hw_backend.state.nand_status), "%s", message);
}

static void invalidate_files(const char *message)
{
    factory_hw_state_lock();
    invalidate_files_locked(message);
    factory_hw_state_unlock();
}

bool factory_hw_nand_scan(bool refresh_storage)
{
    const esp_err_t mount_err = nand_mount();
    if (mount_err != ESP_OK) {
        factory_hw_backend.storage_checked = false;
        factory_hw_state_lock();
        factory_hw_backend.state.storage_valid = false;
        factory_hw_backend.state.storage_checked = true;
        factory_hw_backend.state.storage_total_bytes = 0;
        factory_hw_backend.state.storage_free_bytes = 0;
        snprintf(factory_hw_backend.state.storage_status, sizeof(factory_hw_backend.state.storage_status), "NAND mount failed");
        factory_hw_state_unlock();
        invalidate_files("NAND mount failed");
        ESP_LOGE(TAG, "NAND mount failed: %s", esp_err_to_name(mount_err));
        return false;
    }
    /* Metadata capacity is cached during this read-only session. Directory
     * navigation reuses it; Storage's refresh recomputes from current metadata. */
    if (refresh_storage || !factory_hw_backend.storage_checked) {
        uint64_t total = 0;
        uint64_t free_bytes = 0;
        factory_hw_state_lock();
        factory_hw_backend.state.storage_checked = false;
        factory_hw_state_unlock();
        const esp_err_t capacity_err = factory_storage_info(&total, &free_bytes);
        factory_hw_backend.storage_checked = true;
        factory_hw_state_lock();
        factory_hw_backend.state.storage_checked = true;
        factory_hw_backend.state.storage_valid = capacity_err == ESP_OK && total > 0 && free_bytes <= total;
        factory_hw_backend.state.storage_total_bytes = factory_hw_backend.state.storage_valid ? total : 0;
        factory_hw_backend.state.storage_free_bytes = factory_hw_backend.state.storage_valid ? free_bytes : 0;
        snprintf(factory_hw_backend.state.storage_status, sizeof(factory_hw_backend.state.storage_status), "%s",
                 factory_hw_backend.state.storage_valid ? "Storage ready" : "Storage information unavailable");
        factory_hw_state_unlock();
    }
    factory_hw_state_lock();
    strlcpy(factory_hw_backend.current_path, factory_hw_backend.state.nand_path, sizeof(factory_hw_backend.current_path));
    factory_hw_state_unlock();
    DIR *dir = opendir(factory_hw_backend.current_path);
    if (!dir) {
        invalidate_files("Open directory failed");
        return false;
    }
    memset(factory_hw_backend.file_scratch, 0, sizeof(factory_hw_backend.file_scratch));
    size_t count = 0;
    struct dirent *entry;
    int scan_error = 0;
    while (count < FACTORY_FILE_MAX) {
        errno = 0;
        entry = readdir(dir);
        if (!entry) {
            scan_error = errno;
            break;
        }
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) {
            continue;
        }
        if (strlen(entry->d_name) >= sizeof(factory_hw_backend.file_scratch[count].name)) {
            ESP_LOGW(TAG, "Skip long file name");
            continue;
        }
        strlcpy(factory_hw_backend.file_scratch[count].name, entry->d_name, sizeof(factory_hw_backend.file_scratch[count].name));
        if (!make_path(factory_hw_backend.scratch_path, sizeof(factory_hw_backend.scratch_path), factory_hw_backend.current_path, entry->d_name)) {
            ESP_LOGW(TAG, "Skip long file path");
            continue;
        }
        struct stat info;
        if (stat(factory_hw_backend.scratch_path, &info) != 0) {
            scan_error = errno ? errno : EIO;
            break;
        }
        factory_hw_backend.file_scratch[count].directory = S_ISDIR(info.st_mode);
        factory_hw_backend.file_scratch[count].size = (size_t)info.st_size;
        count++;
    }
    if (closedir(dir) != 0 && scan_error == 0) {
        scan_error = errno ? errno : EIO;
    }
    if (scan_error != 0) {
        invalidate_files("Scan directory failed");
        ESP_LOGE(TAG, "NAND scan failed: errno=%d", scan_error);
        return false;
    }
    factory_hw_state_lock();
    memcpy(factory_hw_backend.state.files, factory_hw_backend.file_scratch, sizeof(factory_hw_backend.state.files));
    factory_hw_backend.state.file_count = count;
    factory_hw_backend.state.files_valid = true;
    factory_hw_backend.state.selected_file = -1;
    snprintf(factory_hw_backend.state.file_content, sizeof(factory_hw_backend.state.file_content), "Select a file");
    snprintf(factory_hw_backend.state.nand_status, sizeof(factory_hw_backend.state.nand_status), "%u items", (unsigned)count);
    factory_hw_state_unlock();
    return true;
}

static void selection_failed(const char *message)
{
    factory_hw_state_lock();
    factory_hw_backend.state.selected_file = -1;
    factory_hw_backend.state.file_content[0] = '\0';
    snprintf(factory_hw_backend.state.nand_status, sizeof(factory_hw_backend.state.nand_status), "%s", message);
    factory_hw_file_completion_locked(FACTORY_CMD_NAND_SELECT, false);
    factory_hw_state_unlock();
}

void factory_hw_nand_select(uint32_t index)
{
    factory_hw_state_lock();
    if (!factory_hw_backend.state.files_valid || index >= factory_hw_backend.state.file_count ||
            !factory_hw_backend.state.files[index].directory) {
        factory_hw_state_unlock();
        selection_failed("Invalid file selection");
        return;
    }
    factory_hw_backend.state.selected_file = -1;
    factory_hw_backend.state.file_content[0] = '\0';
    const factory_file_t file = factory_hw_backend.state.files[index];
    const bool path_valid = make_path(factory_hw_backend.scratch_path, sizeof(factory_hw_backend.scratch_path), factory_hw_backend.state.nand_path, file.name);
    factory_hw_state_unlock();
    if (!path_valid) {
        selection_failed("Path too long");
        return;
    }
    if (strlen(factory_hw_backend.scratch_path) >= sizeof(factory_hw_backend.state.nand_path)) {
        selection_failed("Path too long");
        return;
    }
    factory_hw_state_lock();
    strlcpy(factory_hw_backend.state.nand_path, factory_hw_backend.scratch_path, sizeof(factory_hw_backend.state.nand_path));
    invalidate_files_locked("Reading directory");
    factory_hw_state_unlock();
    const bool ok = factory_hw_nand_scan(false);
    factory_hw_file_completion(FACTORY_CMD_NAND_SELECT, ok);
}

void factory_hw_nand_up(void)
{
    factory_hw_state_lock();
    char *slash = strrchr(factory_hw_backend.state.nand_path, '/');
    if (slash && slash > factory_hw_backend.state.nand_path + strlen(NAND_ROOT)) {
        *slash = '\0';
    } else {
        strlcpy(factory_hw_backend.state.nand_path, NAND_ROOT, sizeof(factory_hw_backend.state.nand_path));
    }
    invalidate_files_locked("Reading directory");
    factory_hw_state_unlock();
    factory_hw_nand_scan(false);
}

// SPDX-License-Identifier: Apache-2.0
#include "factory_idea_save.h"
#include "factory_identity.h"
#include "factory_nand_options.h"
#include "factory_idea_stream.h"
#include "ideas_package.h"
#include "cJSON.h"
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef ESP_PLATFORM
#include "esp_log.h"
#include "miniz.h"
#else
#include <zlib.h>
#endif
#include "factory_idea_assets.inc"
#ifdef ESP_PLATFORM
/* The NAND backend has no symbolic links. */
#define idea_node_stat stat
#else
#define idea_node_stat lstat
#endif

static void trace_result(const char *step, esp_err_t err)
{
#ifdef ESP_PLATFORM
    ESP_LOGI("factory_idea", "save step=%s result=%s (0x%x)", step, esp_err_to_name(err), (unsigned)err);
#else
    (void)step; (void)err;
#endif
}

static void trace_file_error(const char *step, const char *path, int error)
{
#ifdef ESP_PLATFORM
    ESP_LOGE("factory_idea", "save step=%s path=%s errno=%d", step, path, error);
#else
    (void)step; (void)path; (void)error;
#endif
}

typedef struct {
    const factory_idea_io_t *io;
    factory_idea_capture_t capture;
    ideas_package_t *package;
    char *firmware;
    unsigned char *assets;
    factory_idea_state_t *state;
    factory_idea_progress_fn progress;
    void *progress_ctx;
    unsigned copied_parts;
    esp_err_t verify_error;
} save_t;
/* Only the worker owns this adapter while the store validates a capture. */
static save_t *active;

static esp_err_t open_assets(save_t *save)
{
    save->assets = malloc(FACTORY_IDEA_ASSET_BYTES);
    if (!save->assets) return ESP_ERR_NO_MEM;
#ifdef ESP_PLATFORM
    /* The ROM decoder state must not consume the hardware worker's stack. */
    tinfl_decompressor *decoder = calloc(1, sizeof(*decoder));
    if (!decoder) return ESP_ERR_NO_MEM;
    size_t input = sizeof(idea_assets_deflate), output = FACTORY_IDEA_ASSET_BYTES;
    tinfl_init(decoder);
    tinfl_status result = tinfl_decompress(decoder, idea_assets_deflate, &input,
        save->assets, save->assets, &output,
        TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF);
    free(decoder);
    return result == TINFL_STATUS_DONE && input == sizeof(idea_assets_deflate) &&
        output == FACTORY_IDEA_ASSET_BYTES ? ESP_OK : ESP_ERR_INVALID_CRC;
#else
    uLongf size = FACTORY_IDEA_ASSET_BYTES;
    return uncompress(save->assets, &size, idea_assets_deflate, sizeof(idea_assets_deflate)) == Z_OK &&
        size == FACTORY_IDEA_ASSET_BYTES ? ESP_OK : ESP_ERR_INVALID_CRC;
#endif
}

static void publish(save_t *save, factory_idea_phase_t phase)
{
    save->state->phase = phase;
    if (save->progress) save->progress(save->state, save->progress_ctx);
}

static esp_err_t identity(const factory_idea_capture_t *capture, char release[65])
{
    char hashes[FACTORY_IDEA_PARTS * 64];
    if (capture->count < 2 || capture->count > FACTORY_IDEA_PARTS) return ESP_ERR_INVALID_SIZE;
    for (size_t i = 0; i < capture->count; ++i) {
        const factory_idea_part_t *part = &capture->parts[i];
        if (!part->size || part->offset > capture->flash_size ||
            part->size > capture->flash_size - part->offset ||
            part->sha256[64] || strspn(part->sha256, "0123456789abcdef") != 64)
            return ESP_ERR_INVALID_SIZE;
        memcpy(hashes + i * 64, part->sha256, 64);
    }
    return ideas_hash_data(hashes, capture->count * 64, release) ? ESP_OK : ESP_FAIL;
}

static bool record_valid(const factory_idea_record_t *record)
{
    return record->schema == 1 && !record->project[64] && !record->release[64] && !record->code[6] &&
        !strcmp(record->project, FACTORY_IDEA_PROJECT) && !strcmp(record->code, FACTORY_IDEA_CODE) &&
        strspn(record->release, "0123456789abcdef") == 64;
}

static bool same_application(const factory_idea_capture_t *capture, const char *release,
                             const ideas_package_t *saved)
{
    /* Length is only a fast rejection; identity covers every captured part. */
    return capture->count >= 2 && capture->parts[1].size &&
        saved->application_size == capture->parts[1].size &&
        !strcmp(saved->application_id, FACTORY_IDEA_PROJECT) &&
        !strcmp(saved->release_id, release);
}

esp_err_t factory_idea_check(const factory_idea_io_t *io, const char *root, factory_idea_state_t *state)
{
    if (!io || !io->load_record || !root || !state) return ESP_ERR_INVALID_STATE;
    factory_idea_record_t record = {0};
    state->saved = false;
    state->checked = true;
    esp_err_t err = io->load_record(io->ctx, &record);
    if (err != ESP_OK || !record_valid(&record)) return err == ESP_OK ? ESP_ERR_INVALID_CRC : err;
    ideas_package_t *saved = calloc(1, sizeof(*saved));
    if (!saved) return ESP_ERR_NO_MEM;
    factory_idea_capture_t *capture = NULL;
    uint32_t current_size = 0;
    if (io->application_size) err = io->application_size(io->ctx, &current_size);
    else {
        capture = calloc(1, sizeof(*capture));
        if (!capture) { free(saved); return ESP_ERR_NO_MEM; }
        err = io->inspect ? io->inspect(io->ctx, capture) : ESP_ERR_INVALID_STATE;
        if (err == ESP_OK && capture->count >= 2) current_size = capture->parts[1].size;
    }
    /* Reject missing or differently sized copies before scanning live NOR.
     * NAND payload authentication belongs to the explicit save operation. */
    if (err == ESP_OK) err = ideas_store_metadata(root, record.code, saved);
    if (err == ESP_OK && (!current_size || current_size != saved->application_size ||
            strcmp(saved->application_id, FACTORY_IDEA_PROJECT) ||
            strcmp(saved->release_id, record.release))) err = ESP_ERR_INVALID_CRC;
    if (err == ESP_OK) {
        err = ESP_ERR_NOT_FOUND;
        for (size_t i = 0; i < saved->file_count; ++i) {
            if (saved->files[i].size != current_size ||
                    strcmp(saved->files[i].sha256, saved->application_sha256)) continue;
            char path[IDEAS_PATH_BYTES]; struct stat st;
            err = ideas_store_path(root, record.code, saved->files[i].name, path);
            if (err == ESP_OK && (stat(path, &st) || !S_ISREG(st.st_mode) ||
                    st.st_size != (off_t)current_size)) err = ESP_ERR_INVALID_SIZE;
            break;
        }
    }
    if (err == ESP_OK && !capture) {
        capture = calloc(1, sizeof(*capture));
        if (!capture) err = ESP_ERR_NO_MEM;
        else err = io->inspect ? io->inspect(io->ctx, capture) : ESP_ERR_INVALID_STATE;
    }
    if (err == ESP_OK) {
        char release[65];
        err = identity(capture, release);
        if (err == ESP_OK && !same_application(capture, release, saved)) err = ESP_ERR_INVALID_CRC;
    }
    state->saved = err == ESP_OK;
    free(capture);
    free(saved);
    return err;
}

static cJSON *descriptor(save_t *save, const char *code, const char *release)
{
    const factory_idea_capture_t *capture = &save->capture;
    cJSON *manifest = cJSON_CreateObject();
    if (!manifest) return NULL;
    cJSON_AddStringToObject(manifest, "schema", "esp-iris-system-update/0.2");
    cJSON_AddStringToObject(manifest, "release", capture->version);
    cJSON_AddStringToObject(manifest, "target_layout_sha256", capture->parts[0].sha256);
    cJSON *target = cJSON_AddObjectToObject(manifest, "target");
    cJSON_AddNumberToObject(target, "chip_id", 32);
    cJSON_AddNumberToObject(target, "flash_size", capture->flash_size);
    cJSON *components = cJSON_AddArrayToObject(manifest, "components");
    for (size_t i = 0; i < capture->count; ++i) {
        cJSON *part = cJSON_CreateObject();
        if (!part) { cJSON_Delete(manifest); return NULL; }
        char name[32];
        snprintf(name, sizeof(name), "part-%u.bin", (unsigned)i);
        cJSON_AddNumberToObject(part, "id", i + 1);
        cJSON_AddStringToObject(part, "kind", i == 0 ? "partition_table" : i == 1 ? "application" : "data");
        cJSON_AddStringToObject(part, "file", name);
        cJSON_AddNumberToObject(part, "target_offset", capture->parts[i].offset);
        cJSON_AddNumberToObject(part, "size", capture->parts[i].size);
        cJSON_AddStringToObject(part, "sha256", capture->parts[i].sha256);
        cJSON_AddItemToArray(components, part);
    }
    save->firmware = cJSON_PrintUnformatted(manifest);
    cJSON_Delete(manifest);
    char sha[65];
    if (!save->firmware || !ideas_hash_data(save->firmware, strlen(save->firmware), sha)) return NULL;
    cJSON *root = cJSON_CreateObject();
    if (!root) return NULL;
    cJSON_AddStringToObject(root, "schema", "mosaico-ideas/device-release/1");
    cJSON_AddStringToObject(root, "release_id", release);
    cJSON *app = cJSON_AddObjectToObject(root, "application");
    cJSON_AddStringToObject(app, "code", code);
    cJSON_AddStringToObject(app, "id", FACTORY_IDEA_PROJECT);
    const bool chinese = !strcmp(capture->name, FACTORY_APP_TITLE_ZH);
    cJSON *firmware = cJSON_AddObjectToObject(root, "firmware");
    cJSON *ref = cJSON_AddObjectToObject(firmware, "manifest");
    cJSON_AddStringToObject(ref, "path", "firmware/manifest.json");
    cJSON_AddNumberToObject(ref, "size", strlen(save->firmware));
    cJSON_AddStringToObject(ref, "sha256", sha);
    cJSON *device = cJSON_ParseWithLength((const char *)save->assets, FACTORY_IDEA_DEVICE_BYTES);
    if (!device) { cJSON_Delete(root); return NULL; }
    cJSON_ReplaceItemInObjectCaseSensitive(device, "default_locale", cJSON_CreateString(chinese ? "zh-CN" : "en"));
    cJSON_AddItemToObject(root, "device", device);
    return root;
}

/* The store's offline check accepts only this already verified live capture.
 * Payload hashes bind the NAND image/table to esp_image_verify and the live
 * partition-table verification performed by the device adapter. */
esp_err_t factory_system_update_check_idea(const char *manifest, const char *directory)
{
    if (!active || !manifest || !directory || strcmp(manifest, active->firmware)) return ESP_ERR_INVALID_STATE;
    return ESP_OK;
}

static esp_err_t unchanged(void *ctx)
{
    save_t *save = ctx;
    if (!FACTORY_NAND_PERF_BASELINE && save->io->finish_capture) {
        if (save->copied_parts != (1U << save->capture.count) - 1U) return ESP_ERR_INVALID_STATE;
        esp_err_t err = save->io->finish_capture(save->io->ctx, &save->capture);
        if (err == ESP_OK) publish(save, FACTORY_IDEA_COMMITTING);
        return err;
    }
    factory_idea_capture_t *now = calloc(1, sizeof(*now));
    if (!now) return ESP_ERR_NO_MEM;
    esp_err_t err = save->io->inspect(save->io->ctx, now);
    if (err == ESP_OK && memcmp(now, &save->capture, sizeof(*now))) err = ESP_ERR_INVALID_STATE;
    free(now);
    if (err == ESP_OK) publish(save, FACTORY_IDEA_COMMITTING);
    return err;
}

static esp_err_t copy_error(const char *step, const char *path)
{
    const int error = errno;
    trace_file_error(step, path, error);
    return error == ENOSPC ? FACTORY_IDEA_ERR_FULL : ESP_FAIL;
}

static esp_err_t copy_file(const ideas_file_t *file, const char *path, void *ctx)
{
    save_t *save = ctx;
    const bool manifest = !strcmp(file->name, "firmware/manifest.json");
    const unsigned char *memory = manifest ? (const unsigned char *)save->firmware : NULL;
    for (size_t i = 0; !memory && i < sizeof(idea_assets) / sizeof(*idea_assets); ++i)
        if (!strcmp(file->name, idea_assets[i].name) && file->size == idea_assets[i].size)
            memory = save->assets + idea_assets[i].offset;
    size_t part = 0;
    if (!memory) {
        char name[40];
        for (; part < save->capture.count; ++part) {
            snprintf(name, sizeof(name), "firmware/part-%u.bin", (unsigned)part);
            if (!strcmp(name, file->name)) break;
        }
        if (part == save->capture.count) return ESP_ERR_INVALID_ARG;
    }
    unsigned char *buffer = memory ? NULL : malloc(4096);
    if (!memory && !buffer) return ESP_ERR_NO_MEM;
    errno = 0;
    FILE *out = fopen(path, "wb");
    esp_err_t err = out ? ESP_OK : copy_error("open", path);
    factory_idea_stream_t stream = {0};
    if (!FACTORY_NAND_PERF_BASELINE && !memory && err == ESP_OK &&
            !factory_idea_stream_begin(&stream)) err = ESP_FAIL;
    if (out && memory) {
        errno = 0;
        if (fwrite(memory, 1, file->size, out) != file->size) err = copy_error("write metadata", path);
    }
    if (memory && err == ESP_OK) {
        save->state->completed += file->size;
        publish(save, FACTORY_IDEA_COPYING);
    }
    for (uint32_t pos = 0; !memory && err == ESP_OK && pos < file->size;) {
        size_t n = file->size - pos < 4096 ? file->size - pos : 4096;
        err = save->io->read(save->io->ctx, save->capture.parts[part].offset + pos, buffer, n);
        if (!FACTORY_NAND_PERF_BASELINE && err == ESP_OK &&
                !factory_idea_stream_update(&stream, buffer, n)) err = ESP_FAIL;
        if (err == ESP_OK) {
            errno = 0;
            if (fwrite(buffer, 1, n, out) != n) err = copy_error("write payload", path);
        }
        if (err == ESP_OK) save->state->completed += n;
        publish(save, FACTORY_IDEA_COPYING);
        pos += n;
        if (save->io->yield) save->io->yield(save->io->ctx);
    }
    if (!FACTORY_NAND_PERF_BASELINE && !memory) {
        char actual[65];
        if (err == ESP_OK) {
            if (!factory_idea_stream_finish(&stream, actual)) err = ESP_FAIL;
        } else factory_idea_stream_abort(&stream);
        if (err == ESP_OK && strcmp(actual, file->sha256)) err = ESP_ERR_INVALID_CRC;
        if (err == ESP_OK) save->copied_parts |= 1U << part;
    }
    if (out) {
        /* Preserve the first error before cleanup can change errno. */
        if (err == ESP_OK) {
            errno = 0;
            if (fflush(out)) err = copy_error("flush", path);
        }
        if (err == ESP_OK) {
            errno = 0;
            if (fsync(fileno(out))) err = copy_error("sync", path);
        }
        errno = 0;
        if (fclose(out) && err == ESP_OK) err = copy_error("close", path);
    }
    free(buffer);
    trace_result("copy file", err);
    return err;
}

static esp_err_t verify_file(const ideas_file_t *file, const char *path, void *ctx)
{
    save_t *save = ctx;
    publish(save, FACTORY_IDEA_VERIFYING);
    if (save->verify_error != ESP_OK) return save->verify_error;
    return ideas_hash_file_progress(path, file->size, file->sha256, NULL, NULL);
}
static void stage(ideas_store_stage_t stage, void *ctx)
{
    save_t *save = ctx;
    if (stage == IDEAS_STORE_VERIFY && save->io->begin_verify)
        save->verify_error = save->io->begin_verify(save->io->ctx);
    publish(save, FACTORY_IDEA_VERIFYING);
}

static bool damaged(esp_err_t err)
{
    return err == ESP_ERR_NOT_FOUND || err == ESP_ERR_INVALID_SIZE || err == ESP_ERR_INVALID_CRC;
}

/* Read only the owner of a Vibe journal. This lets a retry recover the first
 * interrupted save even when neither generation has a readable descriptor. */
static bool owned_journal(const char *root, const char *code)
{
    struct { uint32_t magic; char project[65]; } owner = {0};
    char path[IDEAS_PATH_BYTES];
    int n = snprintf(path, sizeof(path), "%s/%s/.roots", root, code);
    if (n < 0 || (size_t)n >= sizeof(path)) return false;
    FILE *file = fopen(path, "rb");
    if (!file) return false;
    const size_t bytes = offsetof(factory_idea_record_t, release);
    bool ok = fread(&owner, 1, bytes, file) == bytes;
    fclose(file);
    return ok && owner.magic == 0x49444531U && !owner.project[64] && !strcmp(owner.project, FACTORY_IDEA_PROJECT);
}

/* A first save can stop after staging its descriptor, before .roots exists.
 * Accept only our parsed descriptor, with no committed generation or journal. */
static bool owned_staging(const char *root, const char *code, ideas_package_t *package)
{
    char path[IDEAS_PATH_BYTES];
    const char *absent[] = {".roots", "current", ".previous"};
    struct stat st;
    for (size_t i = 0; i < sizeof(absent) / sizeof(*absent); ++i) {
        int n = snprintf(path, sizeof(path), "%s/%s/%s", root, code, absent[i]);
        if (n < 0 || (size_t)n >= sizeof(path) || !idea_node_stat(path, &st) || errno != ENOENT) return false;
    }
    int n = snprintf(path, sizeof(path), "%s/%s/.incoming/manifest.json", root, code);
    if (n < 0 || (size_t)n >= sizeof(path) || idea_node_stat(path, &st) || !S_ISREG(st.st_mode) ||
            st.st_size <= 0 || st.st_size > IDEAS_DESCRIPTOR_BYTES) return false;
    FILE *file = fopen(path, "rb");
    if (!file) return false;
    char *json = malloc((size_t)st.st_size);
    bool ok = json && fread(json, 1, (size_t)st.st_size, file) == (size_t)st.st_size &&
        !ferror(file) && fgetc(file) == EOF;
    if (fclose(file)) ok = false;
    if (ok) ok = ideas_package_parse(json, (size_t)st.st_size, code, package) == ESP_OK &&
        !strcmp(package->application_id, FACTORY_IDEA_PROJECT);
    free(json);
    return ok;
}

static esp_err_t choose_code(const char *root, ideas_package_t *existing, char code[7])
{
    DIR *dir = opendir(root);
    if (!dir && errno != ENOENT) {
        trace_file_error("open catalog", root, errno);
        return ESP_FAIL;
    }
    size_t count = 0;
    bool occupied = false;
    struct dirent *entry;
    while (dir && (entry = readdir(dir))) {
        if (!ideas_local_code_valid(entry->d_name)) continue;
        esp_err_t err = ideas_store_metadata(root, entry->d_name, existing);
        if (err == ESP_OK) {
            ++count;
            if (!strcmp(entry->d_name, FACTORY_IDEA_CODE)) {
                occupied = true;
                if (strcmp(existing->application_id, FACTORY_IDEA_PROJECT)) {
                    closedir(dir); return ESP_ERR_INVALID_STATE;
                }
            }
        } else if (err == ESP_ERR_INVALID_ARG || err == ESP_ERR_NOT_SUPPORTED) {
            /* A newer/foreign descriptor is not evidence of a broken volume.
             * Count the occupied slot, but never adopt, repair or delete an
             * entry whose ownership this parser cannot authenticate. */
            ++count;
            if (!strcmp(entry->d_name, FACTORY_IDEA_CODE)) {
                closedir(dir); return ESP_ERR_INVALID_STATE;
            }
#ifdef ESP_PLATFORM
            ESP_LOGW("factory_idea", "Skipping incompatible IDEA code=%s result=0x%x",
                     entry->d_name, (unsigned)err);
#endif
        } else if (damaged(err)) {
            if (!strcmp(entry->d_name, FACTORY_IDEA_CODE)) {
                if (!owned_journal(root, entry->d_name) &&
                        !(err == ESP_ERR_NOT_FOUND && owned_staging(root, entry->d_name, existing))) {
                    closedir(dir); return ESP_ERR_INVALID_STATE;
                }
                occupied = true;
            }
        } else {
            trace_result("read catalog metadata", err);
            closedir(dir); return err;
        }
    }
    if (dir && closedir(dir)) return ESP_FAIL;
    if (!occupied && count >= IDEAS_MAX_ITEMS) return FACTORY_IDEA_ERR_FULL;
    strcpy(code, FACTORY_IDEA_CODE);
    return ESP_OK;
}

esp_err_t factory_idea_save(const factory_idea_io_t *io, const char *root, uint64_t free_bytes,
                           factory_idea_state_t *state, factory_idea_progress_fn progress, void *ctx)
{
    if (!io || !io->read || !io->load_record || !io->save_record || !root || !state || active)
        return ESP_ERR_INVALID_STATE;
    bool rejected_existing = false;
    if (io->application_size) {
        factory_idea_state_t checked = {0};
        const esp_err_t check = factory_idea_check(io, root, &checked);
        trace_result("check existing copy", check);
        if (check == ESP_OK && checked.saved) {
            /* Startup authenticates live identity and metadata. An explicit
             * save must authenticate all NAND payloads before reusing them. */
            ideas_package_t *verified = calloc(1, sizeof(*verified));
            if (!verified) return ESP_ERR_NO_MEM;
            const esp_err_t integrity = ideas_store_read(root, FACTORY_IDEA_CODE, verified);
            free(verified);
            trace_result("verify existing copy", integrity);
            if (integrity == ESP_OK) {
                state->busy = false; state->saved = state->checked = state->reused = state->copy_saved = true;
                state->error = ESP_OK; state->completed = state->total = 0;
                state->phase = FACTORY_IDEA_SAVED; ++state->generation;
                if (progress) progress(state, ctx);
                return ESP_OK;
            }
            if (!damaged(integrity)) return integrity;
            rejected_existing = !FACTORY_NAND_PERF_BASELINE;
        }
    }
    if (!io->inspect) return ESP_ERR_INVALID_STATE;
    save_t *save = calloc(1, sizeof(*save));
    ideas_package_t *existing = calloc(1, sizeof(*existing));
    if (!save || !existing) { free(save); free(existing); return ESP_ERR_NO_MEM; }
    save->package = calloc(1, sizeof(*save->package));
    if (!save->package) { free(save); free(existing); return ESP_ERR_NO_MEM; }
    save->io = io; save->state = state; save->progress = progress; save->progress_ctx = ctx;
    state->busy = true; state->saved = false; state->reused = false; state->copy_saved = false;
    state->error = ESP_OK; state->completed = state->total = 0;
    publish(save, FACTORY_IDEA_CHECKING);
    char release[65], code[7] = "";
    esp_err_t err = io->inspect(io->ctx, &save->capture);
    trace_result("inspect live image", err);
    if (err == ESP_OK) {
        err = identity(&save->capture, release);
        trace_result("capture identity", err);
    }
    if (err == ESP_OK) {
        err = choose_code(root, existing, code);
        trace_result("select code", err);
    }
    if (err == ESP_OK) {
        err = FACTORY_NAND_PERF_BASELINE ? ideas_store_read(root, code, existing) :
                                          ideas_store_metadata(root, code, existing);
        trace_result("read existing metadata", err);
        if (err == ESP_OK && rejected_existing) err = ESP_ERR_INVALID_CRC;
        if (!FACTORY_NAND_PERF_BASELINE && err == ESP_OK && same_application(&save->capture, release, existing)) {
            /* Only a candidate that could actually be reused needs the old
             * payload scan. Replacement still uses the original store journal. */
            err = ideas_store_read(root, code, existing);
            trace_result("verify existing candidate", err);
        }
        if (err == ESP_OK && same_application(&save->capture, release, existing)) {
            state->reused = true;
            /* Persist the identity of the authenticated copy actually kept. */
            strcpy(release, existing->release_id);
        }
        else if (err == ESP_OK || damaged(err)) err = ESP_OK;
    }
    if (err == ESP_OK && !state->reused) err = open_assets(save);
    cJSON *root_json = err == ESP_OK && !state->reused ? descriptor(save, code, release) : NULL;
    char *json = root_json ? cJSON_PrintUnformatted(root_json) : NULL;
    if (err == ESP_OK && !state->reused && !json) err = ESP_ERR_NO_MEM;
    if (err == ESP_OK && !state->reused) {
        err = ideas_package_parse(json, strlen(json), code, save->package);
        trace_result("parse package", err);
    }
    if (err == ESP_OK && !state->reused) {
        err = ideas_package_firmware(save->package, save->firmware, strlen(save->firmware));
        trace_result("parse firmware", err);
    }
    if (err == ESP_OK && !state->reused) {
        state->total = save->package->total_size;
        /* A writable mount does not scan usage. Unknown capacity is not zero
         * or a claim of unlimited space: the transaction must handle ENOSPC. */
        if (free_bytes != FACTORY_IDEA_FREE_BYTES_UNKNOWN &&
                (free_bytes < state->total || free_bytes - state->total < 256U * 1024U))
            err = FACTORY_IDEA_ERR_FULL;
    }
    if (err == ESP_OK && !state->reused) {
        active = save;
        err = ideas_store_download_gated(root, json, strlen(json), save->package,
                                        copy_file, verify_file, save, stage, unchanged);
        active = NULL;
        trace_result("store transaction", err);
        if (err == ESP_OK) {
            err = ideas_store_finish(root, save->package);
            trace_result("finish transaction", err);
        }
    }
    /* The commit gate authenticated the snapshot and complete NAND readback.
     * Finishing the journal cannot modify the source. */
    if (err == ESP_OK) {
        state->copy_saved = true;
        factory_idea_record_t record = {0}, old = {0};
        record.schema = 1;
        strcpy(record.project, FACTORY_IDEA_PROJECT); strcpy(record.release, release); strcpy(record.code, code);
        esp_err_t loaded = io->load_record(io->ctx, &old);
        if (loaded != ESP_OK || memcmp(&old, &record, sizeof(record))) err = io->save_record(io->ctx, &record);
        if (err != ESP_OK) err = FACTORY_IDEA_ERR_RECORD;
        trace_result("save record", err);
    }
    trace_result("complete", err);
    state->error = err; state->saved = err == ESP_OK; state->busy = false; state->checked = true;
    state->completed = err == ESP_OK ? state->total : state->completed;
    ++state->generation;
    publish(save, err == ESP_OK ? FACTORY_IDEA_SAVED : FACTORY_IDEA_FAILED);
    cJSON_free(json); cJSON_Delete(root_json); cJSON_free(save->firmware);
    free(save->assets); free(save->package); free(existing); free(save);
    return err;
}

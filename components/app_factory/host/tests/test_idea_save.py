#!/usr/bin/env python3
"""Exercise the real Vibe NAND transaction core using disposable host files."""
from pathlib import Path
from _support import component_includes, controls_enabled
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tools'))
from factory_paths import utils_root, managed_components

ERRORS = '''#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_NOT_SUPPORTED 0x106
#define ESP_ERR_INVALID_CRC 0x109
'''

TEST = r'''
#include "factory_idea_save.h"
#include "factory_identity.h"
#include "presentation_expected.h"
#include "ideas_package.h"
#include "cJSON.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static unsigned char table[4096], app[8192], resource[4096];
static uint32_t app_size = sizeof(app);
static uint32_t resource_size = sizeof(resource);
static factory_idea_record_t record;
static unsigned reads, writes, syncs, renames, inspections;
static unsigned old_payload_opens, verify_begins, capture_finishes;
static bool deny_old_payload, corrupt_nand, fail_verify_gate;
static bool has_record, fail_record, fail_read, corrupt_copy, fail_sync, mutate_source;
static bool fail_catalog_io;
static int interrupt_at, fail_rename;
FILE *factory_test_integrity_open(const char *path, const char *mode) {
    if (strstr(path, "/current/") && strstr(path, ".bin")) {
        ++old_payload_opens;
        if (deny_old_payload) { errno = EIO; return NULL; }
    }
    return fopen(path, mode);
}
int factory_test_lstat(const char *path, struct stat *st) {
    if (fail_catalog_io && strstr(path, "/d42731/.roots")) { errno = EIO; return -1; }
    if (interrupt_at == 4 && strstr(path, "/.incoming/manifest.json")) _exit(73);
    return lstat(path, st);
}
static unsigned no_space_at; /* 1=open, 2=write, 3=flush, 4=sync, 5=close, 6=commit */
FILE *factory_test_fopen(const char *path, const char *mode) {
    if (no_space_at == 1 && strchr(mode, 'w')) {
        no_space_at = 0; errno = ENOSPC; return NULL;
    }
    return fopen(path, mode);
}
size_t factory_test_fwrite(const void *data, size_t size, size_t count, FILE *out) {
    if (no_space_at == 2) {
        no_space_at = 0;
        size_t written = fwrite(data, size, count / 2, out);
        errno = ENOSPC; return written;
    }
    return fwrite(data, size, count, out);
}
int factory_test_fflush(FILE *out) {
    if (no_space_at == 3) { no_space_at = 0; errno = ENOSPC; return EOF; }
    return fflush(out);
}
int factory_test_fclose(FILE *out) {
    int result = fclose(out);
    if (no_space_at == 5) { no_space_at = 0; errno = ENOSPC; return EOF; }
    return result;
}
int factory_test_fsync(int fd) {
    struct stat st;
    if (!fstat(fd, &st) && S_ISDIR(st.st_mode)) return fsync(fd); /* ESP LittleFS: no-op */
    ++syncs;
    if (no_space_at == 4) { no_space_at = 0; errno = ENOSPC; return -1; }
    if (fail_sync) { fail_sync = false; errno = EIO; return -1; }
    return fsync(fd);
}
int factory_test_rename(const char *from, const char *to) {
    ++renames;
    const bool current = strstr(from, "/current") != NULL;
    const bool incoming = strstr(from, "/.incoming") != NULL;
    if (no_space_at == 6 && incoming) { no_space_at = 0; errno = ENOSPC; return -1; }
    if (fail_rename && incoming) { fail_rename = 0; errno = EIO; return -1; }
    if (interrupt_at == 1 && current) _exit(73);
    int result = rename(from, to);
    if (!result && ((interrupt_at == 2 && current) || (interrupt_at == 3 && incoming))) _exit(73);
    return result;
}
static int inspect(void *ctx, factory_idea_capture_t *capture) {
    (void)ctx;
    memset(capture, 0, sizeof(*capture));
    ++inspections;
    if (mutate_source && inspections > 1) resource[7] ^= 1;
    capture->flash_size = 4U * 1024U * 1024U;
    capture->count = 3;
    strcpy(capture->name, getenv("FACTORY_TEST_ZH") ? FACTORY_APP_TITLE_ZH : FACTORY_APP_TITLE_EN); strcpy(capture->version, "test");
    capture->parts[0].offset = 0x8000; capture->parts[0].size = sizeof(table);
    capture->parts[1].offset = 0x210000; capture->parts[1].size = app_size;
    capture->parts[2].offset = 0x300000; capture->parts[2].size = resource_size;
    assert(ideas_hash_data(table, sizeof(table), capture->parts[0].sha256));
    assert(ideas_hash_data(app, app_size, capture->parts[1].sha256));
    assert(ideas_hash_data(resource, resource_size, capture->parts[2].sha256));
    return ESP_OK;
}
static int read_flash(void *ctx, uint32_t offset, void *out, size_t size) {
    (void)ctx;
    ++reads;
    if (fail_read) return ESP_FAIL;
    unsigned char *base = offset >= 0x300000 ? resource : offset >= 0x210000 ? app : table;
    uint32_t start = offset >= 0x300000 ? 0x300000 : offset >= 0x210000 ? 0x210000 : 0x8000;
    memcpy(out, base + offset - start, size);
    if (corrupt_copy) ((unsigned char *)out)[0] ^= 1;
    return ESP_OK;
}
static int load(void *ctx, factory_idea_record_t *out) {
    (void)ctx;
    if (!has_record) return ESP_ERR_NOT_FOUND;
    *out = record; return ESP_OK;
}
static int persist(void *ctx, const factory_idea_record_t *value) {
    (void)ctx;
    ++writes;
    if (fail_record) return ESP_FAIL;
    record = *value; has_record = true; return ESP_OK;
}
static const factory_idea_io_t io = {.inspect=inspect, .read=read_flash, .load_record=load, .save_record=persist};
static int application_size(void *ctx, uint32_t *out) {(void)ctx;*out=app_size;return ESP_OK;}
static int begin_verify(void *ctx) {
    const char *root = ctx; ++verify_begins;
    if (fail_verify_gate) return ESP_FAIL;
    if (corrupt_nand) {
        char path[512];
        snprintf(path, sizeof(path), "%s/%s/.incoming/firmware/part-1.bin", root, FACTORY_IDEA_CODE);
        FILE *file = fopen(path, "r+b"); assert(file);
        int byte = fgetc(file); assert(byte != EOF); rewind(file);
        assert(fputc(byte ^ 1, file) != EOF && !fclose(file));
    }
    return ESP_OK;
}
static int finish_capture(void *ctx, const factory_idea_capture_t *capture) {
    (void)ctx; assert(capture->count == 3); ++capture_finishes; return ESP_OK;
}
static void reset_faults(void) {
    fail_read = fail_record = corrupt_copy = fail_sync = mutate_source = false;
    fail_catalog_io = false;
    fail_rename = interrupt_at = no_space_at = 0;
    inspections = reads = writes = syncs = renames = 0;
    old_payload_opens = verify_begins = capture_finishes = 0;
    deny_old_payload = corrupt_nand = fail_verify_gate = false;
}
static void unchanged_saved(const char *root, const char *release) {
    ideas_package_t *p = malloc(sizeof(*p));
    assert(p && ideas_store_read(root, record.code, p) == ESP_OK);
    assert(!strcmp(p->release_id, release)); free(p);
}
static void save(const char *root, factory_idea_state_t *state) {
    assert(factory_idea_save(&io, root, FACTORY_IDEA_FREE_BYTES_UNKNOWN, state, NULL, NULL) == ESP_OK);
    assert(state->saved && !state->busy && state->copy_saved);
}
static uint32_t saved_resource_bytes(const char *root) {
    ideas_package_t *p = malloc(sizeof(*p)); assert(p);
    assert(ideas_store_read(root, record.code, p) == ESP_OK);
    uint32_t bytes = 0;
    for (size_t i = 0; i < p->file_count; ++i)
        if (!strcmp(p->files[i].name, "firmware/part-2.bin")) bytes = p->files[i].size;
    free(p); assert(bytes); return bytes;
}
static size_t foreign_json_size;
static char foreign_json_sha[65], foreign_journal_sha[65];
typedef struct { uint32_t size; char sha[65]; } test_root_record_t;
typedef struct { uint32_t magic; char application_id[65]; test_root_record_t roots[2]; } test_journal_t;
static void copy_fixture(const char *from, const char *to) {
    FILE *in = fopen(from, "rb"), *out = fopen(to, "wb"); assert(in && out);
    unsigned char buffer[4096]; size_t n;
    while ((n = fread(buffer, 1, sizeof(buffer), in))) assert(fwrite(buffer, 1, n, out) == n);
    assert(!ferror(in)); assert(!fclose(in)); assert(!fclose(out));
}
static void seed_newer_idea(const char *root) {
    char from[512], to[512];
    ideas_package_t *p = calloc(1, sizeof(*p)); assert(p);
    assert(ideas_store_read(root, record.code, p) == ESP_OK);
    snprintf(to, sizeof(to), "%s/d42731", root); assert(!mkdir(to, 0700));
    snprintf(to, sizeof(to), "%s/d42731/current", root); assert(!mkdir(to, 0700));
    snprintf(to, sizeof(to), "%s/d42731/current/firmware", root); assert(!mkdir(to, 0700));
    for (size_t i = 0; i < p->file_count; ++i) {
        if (strncmp(p->files[i].name, "firmware/", 9)) continue;
        snprintf(from, sizeof(from), "%s/%s/current/%s", root, record.code, p->files[i].name);
        snprintf(to, sizeof(to), "%s/d42731/current/%s", root, p->files[i].name);
        copy_fixture(from, to);
    }
    snprintf(from, sizeof(from), "%s/%s/current/manifest.json", root, record.code);
    FILE *in = fopen(from, "rb"); assert(in);
    char *json = calloc(p->root_size + 1, 1); assert(json);
    assert(fread(json, 1, p->root_size, in) == p->root_size); assert(!fclose(in));
    cJSON *doc = cJSON_Parse(json); assert(doc); free(json);
    cJSON *app_object = cJSON_GetObjectItemCaseSensitive(doc, "application");
    assert(cJSON_ReplaceItemInObjectCaseSensitive(app_object, "code", cJSON_CreateString("d42731")));
    assert(cJSON_ReplaceItemInObjectCaseSensitive(app_object, "id", cJSON_CreateString("foreign-project")));
    assert(cJSON_ReplaceItemInObjectCaseSensitive(doc, "schema", cJSON_CreateString("mosaico-ideas/local/2")));
    cJSON_AddStringToObject(app_object, "name", "Foreign");
    cJSON_AddStringToObject(app_object, "description", "Foreign IDEA");
    cJSON *device = cJSON_GetObjectItemCaseSensitive(doc, "device");
    assert(cJSON_ReplaceItemInObjectCaseSensitive(device, "presentations", cJSON_CreateArray()));
    assert(cJSON_AddStringToObject(doc, "author", "Utils publisher"));
    json = cJSON_PrintUnformatted(doc); assert(json); cJSON_Delete(doc);
    foreign_json_size = strlen(json);
    assert(ideas_hash_data(json, foreign_json_size, foreign_json_sha));
    snprintf(to, sizeof(to), "%s/d42731/current/manifest.json", root);
    FILE *out = fopen(to, "wb"); assert(out);
    assert(fwrite(json, 1, foreign_json_size, out) == foreign_json_size); assert(!fclose(out));
    cJSON_free(json);
    test_journal_t journal = {.magic = 0x49444531U};
    strcpy(journal.application_id, "foreign-project");
    journal.roots[0].size = foreign_json_size; strcpy(journal.roots[0].sha, foreign_json_sha);
    assert(ideas_hash_data(&journal, sizeof(journal), foreign_journal_sha));
    snprintf(to, sizeof(to), "%s/d42731/.roots", root);
    out = fopen(to, "wb"); assert(out);
    assert(fwrite(&journal, 1, sizeof(journal), out) == sizeof(journal)); assert(!fclose(out));
    int result = ideas_store_metadata(root, "d42731", p);
    /* Pinned Utils rejects author; newer Utils accepts the same valid package. */
    assert(result == ESP_ERR_INVALID_ARG || result == ESP_OK);
    fprintf(stderr, "Foreign IDEA with publisher field: metadata result=0x%x\n", result);
    free(p);
}
static void unchanged_foreign(const char *root) {
    char path[512];
    snprintf(path, sizeof(path), "%s/d42731/current/manifest.json", root);
    assert(ideas_hash_file(path, foreign_json_size, foreign_json_sha));
    snprintf(path, sizeof(path), "%s/d42731/.roots", root);
    assert(ideas_hash_file(path, sizeof(test_journal_t), foreign_journal_sha));
}
int main(int argc, char **argv) {
    assert(argc == 2);
    const char *root = argv[1];
    memset(table, 0x55, sizeof(table)); memset(app, 0xaa, sizeof(app)); memset(resource, 0x11, sizeof(resource));
    factory_idea_state_t state = {0};
    /* Reproduce the device panic before the first journal is committed. */
    pid_t initial = fork(); assert(initial >= 0);
    if (!initial) {
        interrupt_at = 4;
        (void)factory_idea_save(&io, root, FACTORY_IDEA_FREE_BYTES_UNKNOWN, &state, NULL, NULL);
        _exit(1);
    }
    int initial_status; assert(waitpid(initial, &initial_status, 0) == initial);
    assert(WIFEXITED(initial_status) && WEXITSTATUS(initial_status) == 73);
    assert(!has_record);
    char staged_path[256];
    snprintf(staged_path, sizeof(staged_path), "%s/%s/.incoming/manifest.json", root, FACTORY_IDEA_CODE);
    FILE *staged = fopen(staged_path, "rb"); assert(staged);
    char staged_json[IDEAS_DESCRIPTOR_BYTES];
    size_t staged_size = fread(staged_json, 1, sizeof(staged_json), staged);
    assert(staged_size && staged_size < sizeof(staged_json) && !ferror(staged)); assert(!fclose(staged));
    cJSON *foreign = cJSON_ParseWithLength(staged_json, staged_size); assert(foreign);
    cJSON_ReplaceItemInObjectCaseSensitive(cJSON_GetObjectItemCaseSensitive(foreign, "application"),
        "id", cJSON_CreateString("foreign-project"));
    char *foreign_json = cJSON_PrintUnformatted(foreign); assert(foreign_json); cJSON_Delete(foreign);
    staged = fopen(staged_path, "wb"); assert(staged);
    assert(fwrite(foreign_json, 1, strlen(foreign_json), staged) == strlen(foreign_json)); assert(!fclose(staged));
    char foreign_sha[65]; assert(ideas_hash_data(foreign_json, strlen(foreign_json), foreign_sha));
    assert(factory_idea_save(&io, root, FACTORY_IDEA_FREE_BYTES_UNKNOWN, &state, NULL, NULL) == ESP_ERR_INVALID_STATE);
    assert(!writes && ideas_hash_file(staged_path, strlen(foreign_json), foreign_sha));
    cJSON_free(foreign_json);
    staged = fopen(staged_path, "wb"); assert(staged);
    assert(fwrite(staged_json, 1, staged_size, staged) == staged_size); assert(!fclose(staged));
    save(root, &state); assert(reads && writes == 1 && syncs && renames);
    ideas_package_t *named = malloc(sizeof(*named));
    assert(named && ideas_store_read(root, record.code, named) == ESP_OK);
    const bool chinese = getenv("FACTORY_TEST_ZH") != NULL;
    assert(!strcmp(FACTORY_APP_TITLE_ZH, EXPECTED_IDEA_NAME_ZH));
    assert(!strcmp(FACTORY_APP_TITLE_EN, EXPECTED_IDEA_NAME_EN));
    assert(!strcmp(named->name, chinese ? EXPECTED_IDEA_NAME_ZH : EXPECTED_IDEA_NAME_EN));
    assert(!strcmp(record.code, FACTORY_IDEA_CODE));
    assert(named->asset_count[0] == 3 && named->asset_count[1] == 3);
    assert(!strcmp(named->description, chinese ? EXPECTED_IDEA_DESCRIPTION_ZH : EXPECTED_IDEA_DESCRIPTION_EN));
    assert(!strcmp(named->default_locale, chinese ? "zh-CN" : "en"));
    free(named);
    if (chinese) return 0;
    const factory_idea_record_t first = record;
    unchanged_saved(root, first.release);
    seed_newer_idea(root);
    reset_faults(); save(root, &state);
    if (!(state.reused && !reads && !writes && !syncs && !renames)) fprintf(stderr, "dedup reused=%d reads=%u writes=%u syncs=%u renames=%u\n", state.reused, reads, writes, syncs, renames);
    assert(state.reused && !reads && !writes && !syncs && !renames);
    assert(old_payload_opens > 0); /* Explicit reuse still hashes old payloads. */
    reset_faults(); deny_old_payload = true;
    assert(factory_idea_save(&io, root, 0, &state, NULL, NULL) == ESP_FAIL);
    assert(!reads && !writes && !syncs && !renames && old_payload_opens);
    reset_faults();
    assert(factory_idea_check(&io, root, &state) == ESP_OK && state.saved);
    assert(!reads && !writes && !syncs && !renames); /* reboot check is read-only */
    factory_idea_io_t fast = io; fast.application_size = application_size;
    fast.inspect = NULL; /* Length alone cannot authenticate the running copy. */
    assert(factory_idea_check(&fast, root, &state) == ESP_ERR_INVALID_STATE && !state.saved);
    assert(factory_idea_save(&fast, root, 0, &state, NULL, NULL) == ESP_ERR_INVALID_STATE);
    fast.inspect = inspect;
    assert(factory_idea_check(&fast, root, &state) == ESP_OK && state.saved);
    assert(factory_idea_save(&fast, root, 0, &state, NULL, NULL) == ESP_OK && state.reused);
    assert(!reads && !writes && !syncs && !renames);

    /* Equal lengths do not imply equal application, UI or partition contents.
     * Keep the original root intact for the transaction failure matrix below. */
    unsigned char *changed[] = {app, resource, table};
    const unsigned part_ids[] = {1, 2, 0};
    const size_t part_sizes[] = {sizeof(app), sizeof(resource), sizeof(table)};
    for (unsigned change = 0; change < 3; ++change) {
        char changed_root[512], path[768], expected[65];
        snprintf(changed_root, sizeof(changed_root), "%s-content-%u", root, change);
        reset_faults(); save(changed_root, &state); assert(!state.reused);
        changed[change][0] ^= 1;
        assert(factory_idea_check(&fast, changed_root, &state) == ESP_ERR_INVALID_CRC && !state.saved);
        reset_faults(); deny_old_payload = true;
        assert(factory_idea_save(&fast, changed_root, 0, &state, NULL, NULL) == FACTORY_IDEA_ERR_FULL);
        assert(!old_payload_opens && !reads && !writes && !syncs && !renames);
        deny_old_payload = false; unchanged_saved(changed_root, first.release);
        reset_faults(); save(changed_root, &state);
        assert(!state.reused && reads && writes == 1 && syncs && renames);
        assert(strcmp(record.release, first.release));
        assert(ideas_hash_data(changed[change], part_sizes[change], expected));
        snprintf(path, sizeof(path), "%s/%s/current/firmware/part-%u.bin", changed_root,
                 FACTORY_IDEA_CODE, part_ids[change]);
        assert(ideas_hash_file(path, part_sizes[change], expected));
        assert(factory_idea_check(&fast, changed_root, &state) == ESP_OK && state.saved);
        reset_faults();
        assert(factory_idea_save(&fast, changed_root, 0, &state, NULL, NULL) == ESP_OK && state.reused);
        assert(!reads && !writes && !syncs && !renames && old_payload_opens);
        changed[change][0] ^= 1; record = first;
    }
    app[0] ^= 1;
    assert(factory_idea_check(&io, root, &state) == ESP_ERR_INVALID_CRC && !state.saved);
    reset_faults();
    assert(factory_idea_save(&io, root, 0, &state, NULL, NULL) == FACTORY_IDEA_ERR_FULL);
    assert(!state.reused && !reads && !writes && !syncs && !renames);
    assert(!strcmp(record.release, first.release));
    app_size -= 16; /* A different complete image length replaces the old copy. */
    assert(factory_idea_check(&io, root, &state) != ESP_OK && !state.saved);
    reset_faults(); deny_old_payload = true;
    assert(factory_idea_save(&io, root, 0, &state, NULL, NULL) == FACTORY_IDEA_ERR_FULL);
    assert(!old_payload_opens); /* No old full scan when replacement is certain. */
    deny_old_payload = false;
    unchanged_saved(root, first.release);
    reset_faults(); fail_catalog_io = true;
    assert(factory_idea_save(&io, root, FACTORY_IDEA_FREE_BYTES_UNKNOWN, &state, NULL, NULL) == ESP_FAIL);
    unchanged_saved(root, first.release);
    reset_faults(); unchanged_foreign(root);
    /* Exercise the real transaction with no advisory capacity gate. A failure
     * at any write stage must leave the previous generation recoverable. */
    for (unsigned point = 1; point <= 6; ++point) {
        reset_faults(); no_space_at = point;
        int err = factory_idea_save(&io, root, FACTORY_IDEA_FREE_BYTES_UNKNOWN, &state, NULL, NULL);
        assert(err != ESP_OK && !state.saved && !no_space_at);
        if (point <= 5) assert(err == FACTORY_IDEA_ERR_FULL);
        unchanged_saved(root, first.release);
    }
    reset_faults(); fail_read = true;
    assert(factory_idea_save(&io, root, 1024U*1024U, &state, NULL, NULL) != ESP_OK && !state.saved);
    unchanged_saved(root, first.release);
    reset_faults(); corrupt_copy = true;
    assert(factory_idea_save(&io, root, 1024U*1024U, &state, NULL, NULL) == ESP_ERR_INVALID_CRC);
    unchanged_saved(root, first.release);
    reset_faults(); fail_sync = true;
    assert(factory_idea_save(&io, root, 1024U*1024U, &state, NULL, NULL) != ESP_OK);
    unchanged_saved(root, first.release);
    reset_faults(); fail_rename = 1;
    assert(factory_idea_save(&io, root, 1024U*1024U, &state, NULL, NULL) != ESP_OK);
    unchanged_saved(root, first.release);
    reset_faults(); mutate_source = true;
    assert(factory_idea_save(&io, root, 1024U*1024U, &state, NULL, NULL) != ESP_OK);
    unchanged_saved(root, first.release);
    reset_faults(); fail_record = true;
    assert(factory_idea_save(&io, root, 1024U*1024U, &state, NULL, NULL) == FACTORY_IDEA_ERR_RECORD);
    assert(state.copy_saved && !state.saved);
    reset_faults(); save(root, &state);
    assert(state.reused && !reads && writes == 1 && !syncs && !renames);
    assert(!strcmp(record.code, first.code) && strcmp(record.release, first.release));

    /* Kill the writer before/after both directory renames. A retry must
     * recover one valid generation using the original Vibe journal. */
    for (int point = 1; point <= 3; ++point) {
        reset_faults(); app[point] ^= 1; app_size -= 16;
        pid_t child = fork(); assert(child >= 0);
        if (!child) {
            interrupt_at = point;
            (void)factory_idea_save(&io, root, 1024U*1024U, &state, NULL, NULL);
            _exit(1);
        }
        int status; assert(waitpid(child, &status, 0) == child);
        assert(WIFEXITED(status) && WEXITSTATUS(status) == 73);
        save(root, &state);
        assert(!strcmp(record.code, first.code));
        assert(factory_idea_check(&io, root, &state) == ESP_OK && state.saved);
    }
    /* Startup checks lengths; explicit saving still verifies copied bytes. */
    char path[256]; snprintf(path, sizeof(path), "%s/%s/current/firmware/part-2.bin", root, record.code);
    FILE *damaged = fopen(path, "r+b"); assert(damaged); fputc(0x82, damaged); fclose(damaged);
    reset_faults(); assert(factory_idea_check(&fast, root, &state) == ESP_OK && state.saved);
    assert(!syncs && !renames && !writes);
    factory_idea_io_t device_io = io; device_io.application_size = application_size;
    assert(factory_idea_save(&device_io, root, FACTORY_IDEA_FREE_BYTES_UNKNOWN,
                             &state, NULL, NULL) == ESP_OK);
    assert(state.saved && state.copy_saved && !state.reused);
    snprintf(path, sizeof(path), "%s/%s/current/firmware/part-1.bin", root, record.code);
    assert(unlink(path) == 0);
    assert(factory_idea_check(&fast, root, &state) != ESP_OK && !state.saved);
    unchanged_foreign(root);
    /* Existing full resource copies and unaligned compact prefixes use the
     * same Vibe manifest/journal format and retain transactional replacement. */
    char compact_root[256]; snprintf(compact_root, sizeof(compact_root), "%s-compact", root);
    reset_faults(); has_record = false;
    save(compact_root, &state); assert(saved_resource_bytes(compact_root) == sizeof(resource));
    app_size -= 16; resource_size -= 37;
    save(compact_root, &state); assert(!state.reused && saved_resource_bytes(compact_root) == resource_size);
    assert(factory_idea_check(&fast, compact_root, &state) == ESP_OK && state.saved);
    reset_faults(); save(compact_root, &state); assert(state.reused && !reads && !writes);
    const factory_idea_record_t compact = record;
    app_size -= 16; resource_size -= 11; fail_read = true;
    assert(factory_idea_save(&io, compact_root, FACTORY_IDEA_FREE_BYTES_UNKNOWN, &state, NULL, NULL) != ESP_OK);
    unchanged_saved(compact_root, compact.release);
    char stream_root[256]; snprintf(stream_root, sizeof(stream_root), "%s-stream", root);
    factory_idea_io_t stream_io = io;
    stream_io.ctx = stream_root; stream_io.begin_verify = begin_verify; stream_io.finish_capture = finish_capture;
    reset_faults(); has_record = false;
    assert(factory_idea_save(&stream_io, stream_root, FACTORY_IDEA_FREE_BYTES_UNKNOWN,
                             &state, NULL, NULL) == ESP_OK);
    assert(inspections == 1 && verify_begins == 1 && capture_finishes == 1 && reads);
    const factory_idea_record_t streamed = record;
    app_size -= 16; reset_faults(); corrupt_nand = true;
    assert(factory_idea_save(&stream_io, stream_root, FACTORY_IDEA_FREE_BYTES_UNKNOWN,
                             &state, NULL, NULL) == ESP_ERR_INVALID_CRC);
    assert(verify_begins == 1 && !capture_finishes);
    unchanged_saved(stream_root, streamed.release);
    reset_faults(); fail_verify_gate = true;
    assert(factory_idea_save(&stream_io, stream_root, FACTORY_IDEA_FREE_BYTES_UNKNOWN,
                             &state, NULL, NULL) == ESP_FAIL);
    assert(verify_begins == 1 && !capture_finishes);
    unchanged_saved(stream_root, streamed.release);
    reset_faults(); corrupt_copy = true;
    assert(factory_idea_save(&stream_io, stream_root, FACTORY_IDEA_FREE_BYTES_UNKNOWN,
                             &state, NULL, NULL) == ESP_ERR_INVALID_CRC);
    assert(!verify_begins && !capture_finishes);
    unchanged_saved(stream_root, streamed.release);
    reset_faults();
    assert(factory_idea_save(&stream_io, stream_root, FACTORY_IDEA_FREE_BYTES_UNKNOWN,
                             &state, NULL, NULL) == ESP_OK);
    assert(inspections == 1 && verify_begins == 1 && capture_finishes == 1);
    puts("IDEA save: PASS (unknown capacity, ENOSPC open/partial write/flush/sync/close/commit, Vibe format, full/compact resource compatibility, content dedup/replace, reboot, IO/hash faults, record retry, interrupted recovery)");
    return 0;
}
'''


def main():
    utils = utils_root()
    vibe = utils / 'vibe-mode/components'
    component = ROOT / 'components/app_factory'
    candidates = [managed_components() / 'espressif__cjson/cJSON',
                  vibe.parent / 'managed_components/espressif__cjson/cJSON']
    cjson = next((p for p in candidates if (p / 'cJSON.c').is_file()), None)
    if cjson is None:
        raise RuntimeError('Resolve espressif/cjson first with the pinned IDF build')
    openssl = Path(os.environ.get('OPENSSL_ROOT_DIR', '/opt/homebrew/opt/openssl@3'))
    with tempfile.TemporaryDirectory(prefix='factory-idea-') as directory:
        temp = Path(directory)
        (temp / 'esp_err.h').write_text(ERRORS)
        presentations = json.loads((ROOT / 'mosaico-ideas.json').read_text())['device']['presentations']
        expected = {
            'EXPECTED_IDEA_NAME_ZH': presentations['zh-CN']['name'],
            'EXPECTED_IDEA_NAME_EN': presentations['en']['name'],
            'EXPECTED_IDEA_DESCRIPTION_ZH': presentations['zh-CN']['description'],
            'EXPECTED_IDEA_DESCRIPTION_EN': presentations['en']['description'],
        }
        (temp / 'presentation_expected.h').write_text(''.join(
            f'#define {name} {json.dumps(value, ensure_ascii=False)}\n' for name, value in expected.items()))
        (temp / 'test.c').write_text(TEST)
        sources = [temp / 'test.c', component / 'factory_idea_save.c', cjson / 'cJSON.c']
        sources += [vibe / 'app_ideas/src' / f'ideas_{name}.c'
                    for name in ('package', 'store', 'integrity', 'presentation', 'font', 'image')]
        includes = [temp, component, vibe / 'app_ideas/private', vibe / 'app_ideas/include',
                    cjson, openssl / 'include']
        flags = ['-std=c11', '-D_DEFAULT_SOURCE', '-Wall', '-Wextra', '-Werror']
        sdk_flags = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] if sys.platform == 'darwin' else []
        sanitizers = [*sdk_flags, '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-omit-frame-pointer']
        flags += sanitizers
        llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
        compiler = os.environ.get('CC') or (str(llvm) if llvm.is_file() else 'cc')
        flags += [f'-I{path}' for path in includes]
        flags += component_includes()
        objects = []
        for index, source in enumerate(sources):
            obj = temp / f'{index}.o'
            inject = ['-Dfsync=factory_test_fsync', '-Drename=factory_test_rename'] if source != temp / 'test.c' else []
            if source.name == 'factory_idea_save.c':
                inject += ['-Dfopen=factory_test_fopen', '-Dfwrite=factory_test_fwrite',
                           '-Dfflush=factory_test_fflush', '-Dfclose=factory_test_fclose']
            if source.name == 'ideas_store.c':
                inject += ['-Dlstat=factory_test_lstat']
            if source.name == 'ideas_integrity.c':
                inject += ['-Dfopen=factory_test_integrity_open']
            if source.name.startswith('ideas_'):
                inject += ['-Wno-sign-compare']  # Match IDF's warning policy for the pinned core.
            subprocess.run([compiler, *flags, *inject, '-c', str(source), '-o', str(obj)], check=True)
            objects.append(str(obj))
        binary = temp / 'test'
        subprocess.run([compiler, *sanitizers, *objects, f'-L{openssl / "lib"}', '-lcrypto', '-lz', '-lm', '-o', str(binary)], check=True)
        subprocess.run([str(binary), str(temp / 'ideas')], check=True)
        subprocess.run([str(binary), str(temp / 'ideas-zh')], check=True, env={**os.environ, 'FACTORY_TEST_ZH': '1'})
        if controls_enabled():
            source = (component / 'factory_idea_save.c').read_text()
            for name, before, after in (
                    ('length-only-check', '!strcmp(saved->release_id, release)', '(release != NULL)'),
                    ('length-only-save', 'same_application(&save->capture, release, existing)',
                     'same_application(&save->capture, existing->release_id, existing)')):
                assert before in source
                mutated = temp / f'{name}.c'
                mutated.write_text(source.replace(before, after))
                obj = temp / f'{name}.o'
                subprocess.run([compiler, *flags, '-Dfopen=factory_test_fopen',
                                '-Dfwrite=factory_test_fwrite', '-Dfflush=factory_test_fflush',
                                '-Dfclose=factory_test_fclose', '-Dfsync=factory_test_fsync',
                                '-Drename=factory_test_rename', '-c', str(mutated), '-o', str(obj)], check=True)
                mutant = temp / name
                subprocess.run([compiler, *sanitizers, objects[0], str(obj), *objects[2:],
                                f'-L{openssl / "lib"}', '-lcrypto', '-lz', '-lm', '-o', str(mutant)], check=True)
                result = subprocess.run([str(mutant), str(temp / f'ideas-{name}')],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                assert result.returncode != 0 and 'Assertion failed' in result.stderr, result.stderr
                print(f'IDEA save control: rejected {name}')


if __name__ == '__main__':
    main()

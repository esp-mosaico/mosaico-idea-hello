#!/usr/bin/env python3
"""Exercise the real flash capture adapter with bounded reads, SHA-256 and scheduling."""
from pathlib import Path
from _support import component_includes
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[4]

HEADERS = {
    'esp_err.h': '''#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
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
''',
    'esp_flash_partitions.h': '''#pragma once
#include "esp_err.h"
typedef struct { uint32_t offset, size; } esp_partition_pos_t;
typedef struct {
    uint8_t type, subtype;
    esp_partition_pos_t pos;
    char label[16];
} esp_partition_info_t;
#define ESP_PARTITION_TYPE_APP 0
#define ESP_PARTITION_TYPE_DATA 1
#define ESP_PARTITION_SUBTYPE_APP_OTA_0 0x10
#define ESP_PARTITION_TABLE_MAX_ENTRIES 95
int esp_partition_table_verify(const esp_partition_info_t *, bool, int *);
''',
    'esp_app_desc.h': '''#pragma once
typedef struct { char project_name[32], version[32]; } esp_app_desc_t;
''',
    'esp_image_format.h': '''#pragma once
#include "esp_flash_partitions.h"
typedef struct { uint8_t words[23], hash_appended; } esp_image_header_t;
typedef struct { uint32_t words[2]; } esp_image_segment_header_t;
typedef struct { uint32_t image_len; esp_image_header_t image; uint8_t image_digest[32]; } esp_image_metadata_t;
#define ESP_IMAGE_VERIFY_SILENT 0
int esp_image_get_metadata(const esp_partition_pos_t *, esp_image_metadata_t *);
int esp_image_verify(int, const esp_partition_pos_t *, esp_image_metadata_t *);
''',
    'esp_ota_ops.h': '''#pragma once
#include "esp_err.h"
typedef struct { uint32_t address, size; } esp_partition_t;
const esp_partition_t *esp_ota_get_running_partition(void);
''',
    'esp_flash.h': '''#pragma once
#include "esp_err.h"
extern void *esp_flash_default_chip;
int esp_flash_read(void *, void *, uint32_t, uint32_t);
int esp_flash_get_size(void *, uint32_t *);
''',
    'esp_iris.h': '''#pragma once
#include "esp_err.h"
typedef struct { bool active; } esp_iris_ota_status_t;
int esp_iris_ota_get_status(esp_iris_ota_status_t *);
''',
    'freertos/FreeRTOS.h': '''#pragma once
#include <stdint.h>
typedef uint32_t TickType_t;
#define pdMS_TO_TICKS(ms) ((ms) / 10U)
''',
    'freertos/task.h': '''#pragma once
#include "FreeRTOS.h"
TickType_t xTaskGetTickCount(void);
void vTaskDelay(TickType_t);
''',
    'nvs.h': '''#pragma once
#include "esp_err.h"
typedef int nvs_handle_t;
#define NVS_READONLY 0
#define NVS_READWRITE 1
#define ESP_ERR_NVS_NOT_FOUND ESP_ERR_NOT_FOUND
int nvs_open_from_partition(const char *, const char *, int, nvs_handle_t *);
int nvs_get_blob(nvs_handle_t, const char *, void *, size_t *);
int nvs_set_blob(nvs_handle_t, const char *, const void *, size_t);
int nvs_commit(nvs_handle_t);
void nvs_close(nvs_handle_t);
''',
    'psa/crypto.h': '''#pragma once
#include <openssl/evp.h>
#include <stddef.h>
typedef struct { EVP_MD_CTX *ctx; } psa_hash_operation_t;
#define PSA_HASH_OPERATION_INIT {0}
#define PSA_ALG_SHA_256 0x02000009U
#define PSA_SUCCESS 0
static inline psa_hash_operation_t psa_hash_operation_init(void) { return (psa_hash_operation_t){0}; }
extern unsigned crypto_live, crypto_updates, fail_update_at;
extern int fail_init, fail_setup, fail_finish;
static inline int psa_crypto_init(void) { return fail_init ? -1 : 0; }
static inline int psa_hash_setup(psa_hash_operation_t *op, unsigned alg) {
    if (fail_setup || alg != PSA_ALG_SHA_256) return -1;
    op->ctx = EVP_MD_CTX_new();
    if (!op->ctx) return -1;
    ++crypto_live;
    return EVP_DigestInit_ex(op->ctx, EVP_sha256(), NULL) == 1 ? 0 : -1;
}
static inline int psa_hash_update(psa_hash_operation_t *op, const void *data, size_t size) {
    if (++crypto_updates == fail_update_at) return -1;
    return EVP_DigestUpdate(op->ctx, data, size) == 1 ? 0 : -1;
}
static inline int psa_hash_finish(psa_hash_operation_t *op, unsigned char *out,
                                  size_t capacity, size_t *size) {
    unsigned n = 0;
    if (fail_finish || capacity < 32 || EVP_DigestFinal_ex(op->ctx, out, &n) != 1) return -1;
    *size = n;
    return 0;
}
static inline int psa_hash_abort(psa_hash_operation_t *op) {
    if (op->ctx) { EVP_MD_CTX_free(op->ctx); op->ctx = NULL; --crypto_live; }
    return 0;
}
''',
}

TEST = r'''
#include "factory_idea_save.h"
#include "factory_locale.h"
#include "esp_app_desc.h"
#include "esp_flash.h"
#include "esp_flash_partitions.h"
#include "esp_image_format.h"
#include "esp_iris.h"
#include "esp_ota_ops.h"
#include "freertos/task.h"
#include "nvs.h"
#include "psa/crypto.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "factory_idea_device.c"

#define UI_OFFSET 0xf00000U
#define UI_CAPACITY 0x100000U
#define APP_BYTES 8192U
static unsigned char flash[16U * 1024U * 1024U];
static esp_partition_info_t parts[3];
static const esp_partition_t running = {.address = 0x210000, .size = 0x200000};
static unsigned ui_read_end, ui_reads, yields, nvs_writes;
static bool active, mutate_header, manual_clock;
static unsigned mutate_app;
static bool mutate_table;
static uint32_t app_bytes = APP_BYTES;
static unsigned flash_reads, readbacks;
static TickType_t ticks;
static uint32_t fail_read_at;
unsigned crypto_live, crypto_updates, fail_update_at;
int fail_init, fail_setup, fail_finish;
void *esp_flash_default_chip;

int esp_flash_read(void *chip, void *out, uint32_t offset, uint32_t size) {
    (void)chip;
    ++flash_reads;
    assert(offset <= sizeof(flash) && size <= sizeof(flash) - offset);
    if (fail_read_at && offset <= fail_read_at && fail_read_at - offset < size) return ESP_FAIL;
    if (offset >= UI_OFFSET) {
        ++ui_reads;
        if (mutate_header && ui_reads == 2) flash[UI_OFFSET + 12] ^= 1;
        if (offset - UI_OFFSET + size > ui_read_end) ui_read_end = offset - UI_OFFSET + size;
    }
    memcpy(out, flash + offset, size);
    return ESP_OK;
}
int esp_flash_get_size(void *chip, uint32_t *size) { (void)chip; *size = sizeof(flash); return ESP_OK; }
const esp_partition_t *esp_ota_get_running_partition(void) { return &running; }
int esp_partition_table_verify(const esp_partition_info_t *table, bool md5, int *count) {
    (void)table; (void)md5; *count = 3;
    if (mutate_table) flash[0x8000 + 4000] ^= 1;
    return ESP_OK;
}
int esp_image_get_metadata(const esp_partition_pos_t *pos, esp_image_metadata_t *metadata) {
    assert(pos->offset == running.address); metadata->image_len = app_bytes;
    memcpy(&metadata->image, flash + running.address, sizeof(metadata->image));
    memcpy(metadata->image_digest, flash + running.address + app_bytes - 32, 32); return ESP_OK;
}
int esp_image_verify(int mode, const esp_partition_pos_t *pos, esp_image_metadata_t *metadata) {
    (void)mode; int result = esp_image_get_metadata(pos, metadata);
    if (mutate_app) flash[running.address + (mutate_app == 1 ? 2000 : app_bytes - 1)] ^= 1;
    return result;
}
int factory_storage_prepare_readback(void) { ++readbacks; return ESP_OK; }
int esp_iris_ota_get_status(esp_iris_ota_status_t *status) { status->active = active; return ESP_OK; }
TickType_t xTaskGetTickCount(void) { return manual_clock ? ticks : ++ticks; }
void vTaskDelay(TickType_t tick) { assert(tick == 1); ++ticks; ++yields; }
factory_language_t factory_locale_load(bool *required) {
    if (required) *required = false; return FACTORY_LANGUAGE_EN;
}
const char *factory_locale_text(factory_language_t language, const char *text) { (void)language; return text; }
int nvs_open_from_partition(const char *p, const char *s, int mode, nvs_handle_t *handle) {
    (void)p; (void)s; (void)handle;
    if (mode == NVS_READWRITE) ++nvs_writes;
    return ESP_ERR_NVS_NOT_FOUND;
}
int nvs_get_blob(nvs_handle_t h, const char *k, void *v, size_t *s) {
    (void)h; (void)k; (void)v; (void)s; return ESP_ERR_NVS_NOT_FOUND;
}
int nvs_set_blob(nvs_handle_t h, const char *k, const void *v, size_t s) {
    (void)h; (void)k; (void)v; (void)s; ++nvs_writes; return ESP_OK;
}
int nvs_commit(nvs_handle_t h) { (void)h; ++nvs_writes; return ESP_OK; }
void nvs_close(nvs_handle_t h) { (void)h; }

static void table_update(void) { memcpy(flash + 0x8000, parts, sizeof(parts)); }
static void payload_size(uint32_t bytes) {
    unsigned n;
    memcpy(flash + UI_OFFSET + 12, &bytes, sizeof(bytes));
    assert(EVP_Digest(flash + UI_OFFSET + 64, bytes, flash + UI_OFFSET + 16,
                      &n, EVP_sha256(), NULL) == 1 && n == 32);
}
static void app_digest(void) {
    unsigned n;
    assert(EVP_Digest(flash + running.address, app_bytes - 32,
                     flash + running.address + app_bytes - 32, &n, EVP_sha256(), NULL) == 1 && n == 32);
}
static void reset(void) {
    assert(!crypto_live);
    memset(flash, 0xff, sizeof(flash)); memset(parts, 0, sizeof(parts));
    parts[0] = (esp_partition_info_t){.type = ESP_PARTITION_TYPE_APP,
        .subtype = ESP_PARTITION_SUBTYPE_APP_OTA_0, .pos = {running.address, running.size}};
    parts[1] = (esp_partition_info_t){.type = ESP_PARTITION_TYPE_DATA,
        .subtype = 0x40, .pos = {UI_OFFSET, UI_CAPACITY}, .label = "ui_apps"};
    parts[2] = (esp_partition_info_t){.type = ESP_PARTITION_TYPE_DATA,
        .subtype = 0x41, .pos = {0xe00000, 4096}, .label = "other_assets"};
    table_update();
    esp_app_desc_t desc = {.project_name = "hello_mosaico", .version = "test"};
    memcpy(flash + running.address + sizeof(esp_image_header_t) + sizeof(esp_image_segment_header_t),
           &desc, sizeof(desc));
    app_bytes = APP_BYTES;
    ((esp_image_header_t *)(flash + running.address))->hash_appended = 1;
    app_digest();
    unsigned char *header = flash + UI_OFFSET;
    memset(header, 0, 64); memcpy(header, "MOSGSP\0\1", 8);
    header[8] = 1; header[10] = 64;
    for (unsigned i = 0; i < 9001; ++i) header[64 + i] = (unsigned char)i;
    payload_size(9001);
    ui_reads = ui_read_end = yields = nvs_writes = crypto_updates = fail_update_at = 0;
    fail_read_at = 0; fail_init = fail_setup = fail_finish = 0;
    active = mutate_header = mutate_table = false;
    mutate_app = flash_reads = readbacks = 0;
}
static factory_idea_capture_t expect_inspect(int expected) {
    factory_idea_capture_t capture;
    const factory_idea_io_t *io = factory_idea_device_io();
    assert(io->inspect(io->ctx, &capture) == expected);
    assert(!crypto_live && !nvs_writes);
    return capture;
}
static void check_yield_budget(void) {
    manual_clock = true; ticks = yields = 0;
    TickType_t last = 0;
    for (unsigned chunk = 0; chunk < 640; ++chunk) {
        if (chunk % 20 == 19) ++ticks;
        yield_if_due(&last);
    }
    assert(yields == 16 && ticks == 48);
    last = UINT32_MAX - 1; ticks = 1;
    unsigned prior = yields;
    yield_if_due(&last);
    assert(yields == prior + 1);
    manual_clock = false;
}
int main(void) {
    check_yield_budget();
    const uint32_t sizes[] = {1, 4032, 4033, 9001, UI_CAPACITY - 64};
    for (unsigned i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i) {
        reset(); payload_size(sizes[i]);
        factory_idea_capture_t capture = expect_inspect(ESP_OK);
        assert(capture.count == 4 && capture.parts[1].size == APP_BYTES);
        assert(capture.parts[2].offset == UI_OFFSET && capture.parts[2].size == 64 + sizes[i]);
        assert(capture.parts[3].size == parts[2].pos.size);
        assert(ui_read_end == 64 + sizes[i] && yields);
        unsigned char digest[32]; unsigned n; char hex[65];
        assert(EVP_Digest(flash + UI_OFFSET, 64 + sizes[i], digest, &n, EVP_sha256(), NULL) == 1);
        for (unsigned k = 0; k < 32; ++k) snprintf(hex + 2 * k, 3, "%02x", digest[k]);
        assert(!strcmp(capture.parts[2].sha256, hex));
    }
    for (unsigned byte = 0; byte < 3; ++byte) {
        reset(); flash[UI_OFFSET + (unsigned[]){0, 8, 10}[byte]] ^= 1;
        expect_inspect(ESP_ERR_INVALID_SIZE); assert(ui_read_end == 64);
    }
    const uint32_t invalid[] = {0, UI_CAPACITY - 63, UINT32_MAX};
    for (unsigned i = 0; i < 3; ++i) {
        reset(); memcpy(flash + UI_OFFSET + 12, &invalid[i], sizeof(invalid[i]));
        expect_inspect(ESP_ERR_INVALID_SIZE); assert(ui_read_end == 64);
    }
    reset(); parts[1].pos.size = 63; table_update(); expect_inspect(ESP_ERR_INVALID_SIZE); assert(!ui_reads);
    reset(); parts[1].pos.size = UI_CAPACITY + 1; table_update(); expect_inspect(ESP_ERR_INVALID_SIZE); assert(!ui_reads);
    reset(); parts[1].pos.offset = sizeof(flash) + 1; table_update(); expect_inspect(ESP_ERR_INVALID_SIZE); assert(!ui_reads);
    for (unsigned i = 0; i < 3; ++i) {
        reset(); flash[UI_OFFSET + 64 + (unsigned[]){0, 4096, 9000}[i]] ^= 1;
        factory_idea_capture_t capture = expect_inspect(ESP_ERR_INVALID_CRC); assert(capture.count == 2);
    }
    reset(); flash[UI_OFFSET + 16] ^= 1; expect_inspect(ESP_ERR_INVALID_CRC);
    reset(); mutate_header = true; expect_inspect(ESP_ERR_INVALID_STATE);
    reset(); fail_read_at = UI_OFFSET; expect_inspect(ESP_FAIL);
    reset(); fail_read_at = UI_OFFSET + 4096; expect_inspect(ESP_FAIL);
    reset(); fail_init = 1; expect_inspect(ESP_FAIL);
    reset(); fail_setup = 1; expect_inspect(ESP_FAIL);
    reset(); fail_finish = 1; expect_inspect(ESP_FAIL);
    /* Fail a later UI update after both hash operations acquired their state. */
    reset(); fail_update_at = 6; expect_inspect(ESP_FAIL);
    reset(); active = true; expect_inspect(ESP_ERR_INVALID_STATE); assert(!ui_reads);
    reset(); mutate_app = 1; expect_inspect(ESP_ERR_INVALID_CRC);
    reset(); mutate_app = 2; expect_inspect(ESP_ERR_INVALID_CRC);
    reset(); mutate_table = true; expect_inspect(ESP_ERR_INVALID_STATE);
    reset(); app_bytes = APP_BYTES + 16; app_digest();
    factory_idea_capture_t bound = expect_inspect(ESP_OK);
    assert(bound.parts[1].size == APP_BYTES + 16);
    const factory_idea_io_t *io = factory_idea_device_io();
    unsigned before = flash_reads;
    assert(io->finish_capture(io->ctx, &bound) == ESP_OK && flash_reads == before);
    active = true; assert(io->finish_capture(io->ctx, &bound) == ESP_ERR_INVALID_STATE); active = false;
    assert(io->begin_verify(io->ctx) == ESP_OK && readbacks == 1);
    reset(); ((esp_image_header_t *)(flash + running.address))->hash_appended = 0;
    bound = expect_inspect(ESP_OK); before = flash_reads;
    assert(io->finish_capture(io->ctx, &bound) == ESP_OK && flash_reads > before);
    reset(); strcpy(parts[1].label, "unknown_assets"); table_update();
    factory_idea_capture_t capture = expect_inspect(ESP_OK);
    assert(capture.parts[2].size == UI_CAPACITY && ui_read_end == UI_CAPACITY);
    puts("IDEA device: PASS (exact UI prefix/SHA-256, sector boundaries, yield budget/tick wrap, full capacity, malformed/overflow headers, payload/header mutations, IO/crypto cleanup, OTA exclusion, other partitions)");
    return 0;
}
'''


def main():
    openssl = Path(os.environ.get('OPENSSL_ROOT_DIR', '/opt/homebrew/opt/openssl@3'))
    with tempfile.TemporaryDirectory(prefix='factory-idea-device-') as directory:
        temp = Path(directory)
        for name, content in HEADERS.items():
            path = temp / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        source = temp / 'test.c'
        source.write_text(TEST)
        component = ROOT / 'components/app_factory'
        binary = temp / 'test'
        llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
        compiler = os.environ.get('CC') or (str(llvm) if llvm.exists() else 'cc')
        sdk_flags = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] if sys.platform == 'darwin' else []
        subprocess.run([
            compiler, *sdk_flags, '-std=c11', '-Wall', '-Wextra', '-Werror',
            '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
            f'-I{temp}', f'-I{component}', *component_includes(), f'-I{openssl / "include"}',
            str(source),
            f'-L{openssl / "lib"}', '-lcrypto', '-o', str(binary),
        ], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    main()

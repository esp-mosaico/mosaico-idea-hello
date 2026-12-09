// SPDX-License-Identifier: Apache-2.0
#include "factory_idea_save.h"
#include "factory_identity.h"
#include "factory_locale.h"
#include "factory_storage.h"
#include "factory_nand_options.h"
#include "esp_app_desc.h"
#include "esp_flash.h"
#include "esp_flash_partitions.h"
#include "esp_image_format.h"
#include "esp_iris.h"
#include "esp_ota_ops.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "psa/crypto.h"
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    TickType_t last_yield;
    bool snapshot_bound;
} idea_device_t;

/* The version-1 ui_apps envelope is shared with the existing bundle loader. */
typedef struct {
    uint8_t magic[8];
    uint16_t version, header_size;
    uint32_t bundle_size;
    uint8_t bundle_sha256[32], reserved[16];
} idea_ui_header_t;

_Static_assert(sizeof(idea_ui_header_t) == 64, "ui_apps header must be 64 bytes");

/* The serialized hardware worker is the sole owner of this adapter. */
static idea_device_t device;

static void yield_if_due(TickType_t *last_yield)
{
    const TickType_t now = xTaskGetTickCount();
    if (now - *last_yield >= pdMS_TO_TICKS(20)) {
        vTaskDelay(1);
        *last_yield = xTaskGetTickCount();
    }
}

static bool ota_idle(void)
{
    /* Normal applications delegate NOR updates to retained Vibe Mode (reboot).
     * Reject an active transport before capturing or committing a snapshot. */
    esp_iris_ota_status_t status = {0};
    esp_err_t err = esp_iris_ota_get_status(&status);
    return (err == ESP_OK || err == ESP_ERR_NOT_FOUND || err == ESP_ERR_NOT_SUPPORTED) && !status.active;
}

static esp_err_t read_flash(void *ctx, uint32_t offset, void *out, size_t size)
{
    (void)ctx;
    return esp_flash_read(esp_flash_default_chip, out, offset, size);
}

static esp_err_t application_size(void *ctx, uint32_t *out)
{
    (void)ctx;
    if (!out) return ESP_ERR_INVALID_ARG;
    const esp_partition_t *running = esp_ota_get_running_partition();
    if (!running || running->address != 0x210000) return ESP_ERR_INVALID_STATE;
    const esp_partition_pos_t pos = {.offset = running->address, .size = running->size};
    esp_image_metadata_t metadata = {0};
    const esp_err_t err = esp_image_get_metadata(&pos, &metadata);
    if (err != ESP_OK) return err;
    if (!metadata.image_len || metadata.image_len > running->size) return ESP_ERR_INVALID_SIZE;
    *out = metadata.image_len;
    return ESP_OK;
}

typedef struct {
    const void *prefix;
    size_t prefix_size;
    const uint8_t *digest;
    uint32_t begin, end;
    bool appended_digest;
} part_proof_t;

static esp_err_t add_part(factory_idea_capture_t *capture, uint32_t offset, uint32_t size,
                          const part_proof_t *proof)
{
    if (capture->count >= FACTORY_IDEA_PARTS || !size || offset > capture->flash_size ||
        size > capture->flash_size - offset) return ESP_ERR_INVALID_SIZE;
    unsigned char *buffer = malloc(4096);
    if (!buffer) return ESP_ERR_NO_MEM;
    psa_hash_operation_t hash = PSA_HASH_OPERATION_INIT;
    psa_hash_operation_t payload_hash = PSA_HASH_OPERATION_INIT;
    esp_err_t err = psa_crypto_init() == PSA_SUCCESS &&
        psa_hash_setup(&hash, PSA_ALG_SHA_256) == PSA_SUCCESS ? ESP_OK : ESP_FAIL;
    if (err == ESP_OK && proof && proof->digest && psa_hash_setup(&payload_hash, PSA_ALG_SHA_256) != PSA_SUCCESS)
        err = ESP_FAIL;
    TickType_t last_yield = xTaskGetTickCount();
    for (uint32_t pos = 0; err == ESP_OK && pos < size;) {
        size_t n = size - pos < 4096 ? size - pos : 4096;
        err = read_flash(NULL, offset + pos, buffer, n);
        if (err == ESP_OK && proof && proof->prefix && !pos &&
                (proof->prefix_size > n || memcmp(buffer, proof->prefix, proof->prefix_size)))
            err = ESP_ERR_INVALID_STATE;
        if (err == ESP_OK && psa_hash_update(&hash, buffer, n) != PSA_SUCCESS) err = ESP_FAIL;
        if (err == ESP_OK && proof && proof->digest) {
            const uint32_t begin = pos > proof->begin ? pos : proof->begin;
            const uint32_t end = pos + n < proof->end ? pos + n : proof->end;
            if (end > begin && psa_hash_update(&payload_hash, buffer + begin - pos, end - begin) != PSA_SUCCESS)
                err = ESP_FAIL;
            /* Bind both image body and its appended digest to esp_image_verify,
             * even if the trailer spans two copy chunks. */
            const uint32_t tail = pos > proof->end ? pos : proof->end;
            if (err == ESP_OK && proof->appended_digest && pos + n > tail &&
                    memcmp(buffer + tail - pos, proof->digest + tail - proof->end, pos + n - tail))
                err = ESP_ERR_INVALID_CRC;
        }
        pos += n;
        yield_if_due(&last_yield);
    }
    unsigned char digest[32];
    size_t length = 0;
    if (err == ESP_OK && proof && proof->digest) {
        if (psa_hash_finish(&payload_hash, digest, sizeof(digest), &length) != PSA_SUCCESS || length != 32)
            err = ESP_FAIL;
        else if (memcmp(digest, proof->digest, sizeof(digest)))
            err = ESP_ERR_INVALID_CRC;
    }
    if (err == ESP_OK && (psa_hash_finish(&hash, digest, sizeof(digest), &length) != PSA_SUCCESS || length != 32))
        err = ESP_FAIL;
    if (err == ESP_OK) {
        static const char hex[] = "0123456789abcdef";
        factory_idea_part_t *part = &capture->parts[capture->count++];
        part->offset = offset; part->size = size;
        for (size_t i = 0; i < 32; ++i) {
            part->sha256[i * 2] = hex[digest[i] >> 4];
            part->sha256[i * 2 + 1] = hex[digest[i] & 15];
        }
        part->sha256[64] = 0;
    }
    psa_hash_abort(&payload_hash);
    psa_hash_abort(&hash);
    free(buffer);
    return err;
}

static esp_err_t add_resource_part(factory_idea_capture_t *capture, const esp_partition_info_t *part)
{
    if (part->subtype != 0x40 || memcmp(part->label, "ui_apps", sizeof("ui_apps")))
        return add_part(capture, part->pos.offset, part->pos.size, NULL);
    if (part->pos.size < sizeof(idea_ui_header_t) || part->pos.offset > capture->flash_size ||
        part->pos.size > capture->flash_size - part->pos.offset)
        return ESP_ERR_INVALID_SIZE;
    idea_ui_header_t header;
    esp_err_t err = read_flash(NULL, part->pos.offset, &header, sizeof(header));
    if (err != ESP_OK) return err;
    static const uint8_t magic[8] = {'M', 'O', 'S', 'G', 'S', 'P', 0, 1};
    if (memcmp(header.magic, magic, sizeof(magic)) || header.version != 1 ||
        header.header_size != sizeof(header) || !header.bundle_size ||
        header.bundle_size > part->pos.size - sizeof(header))
        return ESP_ERR_INVALID_SIZE;
    /* Recovery erases the complete data partition before restoring this prefix.
     * Keep only the authenticated envelope/payload; the tail is not UI content. */
    const part_proof_t proof = {.prefix = &header, .prefix_size = sizeof(header),
        .digest = header.bundle_sha256, .begin = sizeof(header), .end = sizeof(header) + header.bundle_size};
    return add_part(capture, part->pos.offset, proof.end, &proof);
}

static esp_err_t inspect(void *ctx, factory_idea_capture_t *capture)
{
    idea_device_t *owner = ctx;
    owner->snapshot_bound = false;
    memset(capture, 0, sizeof(*capture));
    const esp_partition_t *running = esp_ota_get_running_partition();
    if (!running || running->address != 0x210000 || !ota_idle()) return ESP_ERR_INVALID_STATE;
    esp_partition_info_t *table = malloc(4096);
    if (!table) return ESP_ERR_NO_MEM;
    int count = 0;
    esp_err_t err = read_flash(NULL, 0x8000, table, 4096);
    if (err == ESP_OK) err = esp_partition_table_verify(table, false, &count);
    if (err == ESP_OK && (count < 1 || count > ESP_PARTITION_TABLE_MAX_ENTRIES)) err = ESP_ERR_INVALID_SIZE;
    const esp_partition_info_t *app = NULL;
    for (int i = 0; err == ESP_OK && i < count; ++i) {
        if (table[i].type == ESP_PARTITION_TYPE_APP && table[i].subtype == ESP_PARTITION_SUBTYPE_APP_OTA_0) {
            if (app) err = ESP_ERR_INVALID_ARG;
            app = &table[i];
        }
    }
    if (err == ESP_OK && (!app || app->pos.offset != running->address)) err = ESP_ERR_NOT_FOUND;
    esp_image_metadata_t metadata = {0};
    esp_app_desc_t description = {0};
    if (err == ESP_OK) err = esp_image_verify(ESP_IMAGE_VERIFY_SILENT, &app->pos, &metadata);
    if (err == ESP_OK) err = read_flash(NULL, app->pos.offset + sizeof(esp_image_header_t) +
                                      sizeof(esp_image_segment_header_t), &description, sizeof(description));
    if (err == ESP_OK && (!memchr(description.project_name, 0, sizeof(description.project_name)) ||
                         !memchr(description.version, 0, sizeof(description.version)))) err = ESP_ERR_INVALID_ARG;
    if (err == ESP_OK) {
        snprintf(capture->name, sizeof(capture->name), "%s",
                 factory_locale_text(factory_locale_load(NULL), FACTORY_APP_TITLE_ZH));
        memcpy(capture->version, description.version, sizeof(description.version));
        err = esp_flash_get_size(esp_flash_default_chip, &capture->flash_size);
    }
    const part_proof_t table_proof = {.prefix = table, .prefix_size = 4096};
    if (err == ESP_OK) err = add_part(capture, 0x8000, 4096,
                                     FACTORY_NAND_PERF_BASELINE ? NULL : &table_proof);
    /* The parsed image length includes headers/trailer, unlike slot capacity. */
    bool bind = false;
#if !CONFIG_SECURE_BOOT && !CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT
    bind = !FACTORY_NAND_PERF_BASELINE && metadata.image.hash_appended && metadata.image_len > 32;
#endif
    const part_proof_t app_proof = {.digest = metadata.image_digest,
        .end = metadata.image_len > 32 ? metadata.image_len - 32 : 0, .appended_digest = true};
    if (err == ESP_OK) err = add_part(capture, app->pos.offset, metadata.image_len, bind ? &app_proof : NULL);
    /* Match Develop: retain app resource partitions, excluding NVS, sysmeta,
     * selectors, Vibe Mode, bootloader and crash evidence. */
    for (int i = 0; err == ESP_OK && i < count; ++i) {
        const esp_partition_info_t *part = &table[i];
        if (part->type == ESP_PARTITION_TYPE_DATA && part->subtype >= 0x06 && part->subtype != 0x90 &&
            part->pos.offset >= app->pos.offset + app->pos.size)
            err = add_resource_part(capture, part);
    }
    if (err == ESP_OK && !ota_idle()) err = ESP_ERR_INVALID_STATE;
    owner->snapshot_bound = err == ESP_OK && bind;
    free(table);
    return err;
}

static esp_err_t begin_verify(void *ctx)
{
    (void)ctx;
    return factory_storage_prepare_readback();
}

static esp_err_t finish_capture(void *ctx, const factory_idea_capture_t *capture)
{
    idea_device_t *owner = ctx;
    const esp_partition_t *running = esp_ota_get_running_partition();
    if (!running || running->address != capture->parts[1].offset || !ota_idle())
        return ESP_ERR_INVALID_STATE;
    /* Every copied source byte matched the capture, whose table, ESP image
     * digest and UI envelope were independently verified. Unsigned legacy
     * images without an appended digest retain the original final scan. */
    if (owner->snapshot_bound) return ESP_OK;
    factory_idea_capture_t *now = calloc(1, sizeof(*now));
    if (!now) return ESP_ERR_NO_MEM;
    esp_err_t err = inspect(ctx, now);
    if (err == ESP_OK && memcmp(now, capture, sizeof(*now))) err = ESP_ERR_INVALID_STATE;
    free(now);
    return err;
}

static esp_err_t load_record(void *ctx, factory_idea_record_t *record)
{
    (void)ctx;
    nvs_handle_t handle;
    esp_err_t err = nvs_open_from_partition("sysmeta", "factory_ui", NVS_READONLY, &handle);
    if (err != ESP_OK) return err == ESP_ERR_NVS_NOT_FOUND ? ESP_ERR_NOT_FOUND : err;
    size_t size = sizeof(*record);
    err = nvs_get_blob(handle, "idea_saved", record, &size);
    nvs_close(handle);
    if (err == ESP_OK && size != sizeof(*record)) err = ESP_ERR_INVALID_SIZE;
    return err == ESP_ERR_NVS_NOT_FOUND ? ESP_ERR_NOT_FOUND : err;
}

static esp_err_t save_record(void *ctx, const factory_idea_record_t *record)
{
    (void)ctx;
    nvs_handle_t handle;
    esp_err_t err = nvs_open_from_partition("sysmeta", "factory_ui", NVS_READWRITE, &handle);
    if (err != ESP_OK) return err;
    err = nvs_set_blob(handle, "idea_saved", record, sizeof(*record));
    if (err == ESP_OK) err = nvs_commit(handle);
    nvs_close(handle);
    return err;
}

static void yield_worker(void *ctx)
{
    idea_device_t *owner = ctx;
    yield_if_due(&owner->last_yield);
}

const factory_idea_io_t *factory_idea_device_io(void)
{
    static const factory_idea_io_t io = {
        .ctx = &device, .inspect = inspect, .read = read_flash, .load_record = load_record,
        .save_record = save_record, .yield = yield_worker,
        .application_size = application_size,
        .begin_verify = begin_verify, .finish_capture = finish_capture,
    };
    return &io;
}

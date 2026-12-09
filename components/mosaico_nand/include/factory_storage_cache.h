// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "esp_blockdev.h"
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Metadata for a cached logical page. */
typedef struct {
    uint64_t address, age;
} factory_storage_cache_entry_t;

/** Write-through view of a borrowed block device, used by one serialized storage worker. */
typedef struct {
    esp_blockdev_t view;
    esp_blockdev_handle_t source;
    factory_storage_cache_entry_t *entries;
    uint8_t *data;
    size_t page_size, count;
    uint64_t clock, hits, misses;
} factory_storage_cache_t;

/**
 * @brief Initialize a logical read cache and expose its block device view.
 *
 * The source remains caller-owned. If cache storage cannot be allocated, the view still forwards I/O.
 *
 * @param[out] cache New cache instance. Deinitialize any existing cache on this instance before reusing it.
 * @param[in] source Block device with a read operation and a valid page geometry.
 * @param[in] bytes Cache budget in bytes, rounded down to complete pages and capped at 64 pages.
 * @return ESP_OK once the view is initialized, or ESP_ERR_INVALID_ARG for invalid inputs.
 */
esp_err_t factory_storage_cache_init(factory_storage_cache_t *cache, esp_blockdev_handle_t source, size_t bytes);

/**
 * @brief Discard cached pages before verifying underlying data.
 * @param[in,out] cache Initialized cache.
 */
void factory_storage_cache_invalidate(factory_storage_cache_t *cache);

/**
 * @brief Free cache buffers after consumers stop using the view. The caller still owns the source.
 * @param[in,out] cache Cache to clear.
 */
void factory_storage_cache_deinit(factory_storage_cache_t *cache);

#ifdef __cplusplus
}
#endif

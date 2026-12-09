// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdint.h>

#include "esp_blockdev.h"
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Read the stored LittleFS geometry without scanning allocation metadata.
 * @param[in] source Borrowed block device. The caller must hold exclusive access and keep it unmounted.
 * @param[out] bytes Stored volume capacity in bytes on success.
 * @return ESP_OK on success, or an argument, geometry, or filesystem error.
 */
esp_err_t factory_storage_volume_size(esp_blockdev_handle_t source, uint64_t *bytes);

/**
 * @brief Read stored capacity and allocation usage from an existing LittleFS volume.
 * @param[in] source Borrowed block device. The caller must hold exclusive access and keep it unmounted.
 * @param[out] bytes Stored volume capacity in bytes on success.
 * @param[out] used Bytes occupied by allocated blocks, including filesystem metadata.
 * @return ESP_OK on success, or an argument, geometry, or filesystem error.
 */
esp_err_t factory_storage_volume_info(esp_blockdev_handle_t source, uint64_t *bytes, uint64_t *used);

#ifdef __cplusplus
}
#endif

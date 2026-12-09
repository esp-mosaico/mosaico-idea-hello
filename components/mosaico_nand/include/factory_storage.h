// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdint.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Mount the shared Vibe Mode NAND volume read-only at /nand and collect usage.
 *
 * Use from the serialized storage worker with exclusive access to the block device.
 *
 * @return ESP_OK on success, or a storage initialization or mount error.
 */
esp_err_t factory_storage_mount(void);

/**
 * @brief Open a writable /nand mount for an exclusive IDEA save transaction.
 *
 * The mount preserves the existing filesystem and skips the usage scan.
 *
 * @return ESP_OK on success, or a storage initialization or mount error.
 */
esp_err_t factory_storage_mount_for_idea_save(void);

/**
 * @brief Discard cached reads before verifying newly staged files.
 *
 * Call from the save worker after syncing and closing all staged files.
 *
 * @return ESP_OK on a writable mount, or ESP_ERR_INVALID_STATE.
 */
esp_err_t factory_storage_prepare_readback(void);

/**
 * @brief Format NAND and mount it for an IDEA save retry.
 *
 * This erases existing NAND files. Call only for explicitly confirmed recovery after a failed save.
 *
 * @return ESP_OK on success, or an error opening, formatting, or mounting the volume.
 */
esp_err_t factory_storage_format_for_idea_save(void);

/**
 * @brief Get usable capacity from the read-only browser mount.
 *
 * The worker may remount the volume to refresh usage. Close all files and directories before calling.
 *
 * @param[out] total Volume capacity in bytes.
 * @param[out] free_bytes Available capacity in bytes.
 * @return ESP_OK on success, ESP_ERR_INVALID_STATE without outputs or valid usage, or a refresh error.
 */
esp_err_t factory_storage_info(uint64_t *total, uint64_t *free_bytes);

/**
 * @brief Close the mount and release worker-owned NAND and SPI resources.
 * @return ESP_OK when released, or a cleanup error. Retry cleanup before handing ownership to another worker.
 */
esp_err_t factory_storage_close(void);

#ifdef __cplusplus
}
#endif

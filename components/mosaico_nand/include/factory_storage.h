// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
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
 * @brief Open an exclusive writable /nand mount without scanning usage.
 *
 * The mount preserves the existing filesystem and skips the usage scan.
 *
 * @return ESP_OK on success, or a storage initialization or mount error.
 */
esp_err_t factory_storage_mount_for_idea_save(void);

/**
 * @brief Predicate polled between blocks to abort a long storage scan.
 *
 * @param[in] ctx Caller-supplied context pointer.
 * @return true to cancel the operation before touching the next block or formatting.
 */
typedef bool (*factory_storage_cancel_fn_t)(void *ctx);

/**
 * @brief Mount a valid /nand volume or create one after verifying erased physical NAND.
 *
 * If an existing volume cannot be mounted, every non-bad physical page is checked for
 * both its driver-reported free-page marker and all-0xFF payload before formatting.
 * Any non-blank page, read error, invalid geometry, or all-bad device fails closed.
 * When @p cancel is non-null, it is polled before each block and immediately before
 * formatting; returning true aborts without writing.
 *
 * @param[in] cancel Optional cancellation callback.
 * @param[in] ctx Opaque pointer passed to @p cancel.
 * @return ESP_OK on success, ESP_ERR_INVALID_STATE if non-blank, ESP_ERR_NOT_FOUND if no
 *         good pages exist, ESP_ERR_NOT_FINISHED if cancelled, or an initialization,
 *         read, or mount error.
 */
esp_err_t factory_storage_initialize_blank(factory_storage_cancel_fn_t cancel, void *ctx);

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

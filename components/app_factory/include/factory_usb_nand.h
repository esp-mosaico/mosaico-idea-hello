// SPDX-License-Identifier: Apache-2.0
#pragma once

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Register the deferred Iris `nand` file volume and blank-NAND init RPC (0x4642/1).
 *
 * Call once during startup before the application's first esp_iris_start(). The backend
 * hardware worker owns mounting, draining, and unmounting the underlying NAND volume.
 *
 * @return ESP_OK on success, or an Iris volume or RPC registration error.
 */
esp_err_t factory_usb_nand_register(void);

#ifdef __cplusplus
}
#endif

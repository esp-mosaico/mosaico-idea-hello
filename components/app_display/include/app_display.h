// SPDX-License-Identifier: Apache-2.0
#pragma once

#include "esp_err.h"
#include "esp_gsp_esp_lcd.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Initialize the BSP display and optional touch for GSP.
 *
 * Call once during startup before starting GSP. The BSP retains ownership of the hardware handles.
 *
 * @param[out] out_config Configuration to pass to GSP. Required and unchanged on failure.
 * @return ESP_OK on success, ESP_ERR_INVALID_ARG for a null output, or a BSP initialization error.
 */
esp_err_t app_display_init(esp_gsp_esp_lcd_config_t *out_config);

#ifdef __cplusplus
}
#endif

// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"
#include "esp_gsp_esp_lcd.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Initialize the BSP display and optional touch for GSP.
 *
 * Call once during startup before starting GSP. The BSP owns the panel and touch.
 * This adapter retains the presenter for the firmware lifetime, and GSP borrows it.
 *
 * @param[out] out_config Configuration to pass to GSP. Required and unchanged on failure.
 * @return ESP_OK on success, ESP_ERR_INVALID_ARG for a null output, or a BSP initialization error.
 */
esp_err_t app_display_init(esp_gsp_esp_lcd_config_t *out_config);

/**
 * @brief Change the CO5300 idle mode after the presenter's pending transfers finish.
 *
 * Call from the GSP render task before drawing. AOD caps the current brightness
 * at 20 percent and exit reapplies the application's effective brightness.
 * A failed or partial exit can be retried.
 *
 * @param[in] enabled Whether to enter AOD.
 * @param[in] brightness Effective application brightness in percent.
 * @return ESP_OK if the requested state is active, or a transport/presenter error.
 */
esp_err_t app_display_set_aod(bool enabled, uint8_t brightness);

#ifdef __cplusplus
}
#endif

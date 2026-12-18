// SPDX-License-Identifier: Apache-2.0

#include "app_display.h"

#include "bsp/esp_mosaico.h"
#include "esp_check.h"
#include "esp_display_present.h"
#include "esp_lcd_panel_io.h"
#include "esp_log.h"
#include "sdkconfig.h"

static const char *TAG = "gsp_board";
static esp_display_presenter_t *s_presenter;
static bool s_aod_active;
static bool s_aod_restore_needed;

static esp_err_t board_display_init(esp_display_present_target_config_t *out_target)
{
    ESP_RETURN_ON_FALSE(out_target != NULL, ESP_ERR_INVALID_ARG, TAG,
                        "present target is null");

    const bsp_display_config_t config = BSP_DISPLAY_DEFAULT_CONFIG();
    esp_lcd_panel_handle_t panel = NULL;
    ESP_RETURN_ON_ERROR(bsp_display_new(&config, &panel), TAG,
                        "initialize CO5300");
    ESP_RETURN_ON_FALSE(panel != NULL && bsp_display_get_panel_io() != NULL,
                        ESP_ERR_INVALID_STATE, TAG, "panel/io missing");

    *out_target = (esp_display_present_target_config_t) {
        .hw = {
            .panel = panel,
            .io = bsp_display_get_panel_io(),
            .panel_type = ESP_DISPLAY_PRESENT_PANEL_IO,
            .input_pixel_format = ESP_DISPLAY_PRESENT_PIXEL_FORMAT_RGB565,
            .rotation = ESP_DISPLAY_PRESENT_ROTATE_0,
            .swap_bytes = true,
#if CONFIG_BSP_CO5300_ENABLE_TE
            .te_enabled = true,
            .te_sync = {
                .gpio_num = BSP_LCD_TE,
                .bus_freq_hz = BSP_LCD_PIXEL_CLOCK_HZ,
                .data_lines = BSP_LCD_DATA_WIDTH,
            },
#endif
        },
        .fb = {
            .mode = ESP_DISPLAY_PRESENT_MODE_AUTO,
        },
        .drawbuf = {
            .te_compose_buffers = 2,
        },
    };
    const char *te_mode = "off";
    int te_gpio = -1;
#if CONFIG_BSP_CO5300_ENABLE_TE
    te_mode = "on";
    te_gpio = BSP_LCD_TE;
#endif
    ESP_LOGI(TAG, "GSP present target %dx%d RGB565 TE=%s GPIO=%d",
             BSP_LCD_H_RES, BSP_LCD_V_RES, te_mode, te_gpio);
    return ESP_OK;
}

static esp_err_t board_touch_init(esp_lcd_touch_handle_t *out_touch)
{
    ESP_RETURN_ON_FALSE(out_touch != NULL, ESP_ERR_INVALID_ARG, TAG,
                        "touch output is null");
    const esp_err_t err = bsp_touch_new(BSP_LCD_ROTATION_DEFAULT, out_touch);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "touch unavailable (%s); continuing without it",
                 esp_err_to_name(err));
        *out_touch = NULL;
        return ESP_OK;
    }
    return ESP_OK;
}

esp_err_t app_display_init(esp_gsp_esp_lcd_config_t *out_config)
{
    ESP_RETURN_ON_FALSE(out_config != NULL, ESP_ERR_INVALID_ARG, TAG, "output is null");
    esp_gsp_esp_lcd_config_t config = ESP_GSP_ESP_LCD_CONFIG_INIT();
    /* CO5300 QSPI requires both the X origin and width in multiples of 4 pixels.
     * GSP defaults to no expansion; the BSP rounder only covers LVGL. */
    config.render_alignment = (esp_display_present_render_alignment_t) {
        .x_pixels = 4,
        .width_pixels = 4,
    };
    ESP_RETURN_ON_ERROR(board_display_init(&config.display), TAG, "display initialization");
    ESP_RETURN_ON_ERROR(board_touch_init(&config.touch), TAG, "touch initialization");
    /* Match GSP 1.5.1's internal presenter configuration. Borrowing it lets
     * render-task panel commands fence the same presenter GSP is using. */
    const esp_display_presenter_config_t presenter_config = {
        .width = BSP_LCD_H_RES,
        .height = BSP_LCD_V_RES,
        .pixel_format = ESP_DISPLAY_PRESENT_PIXEL_FORMAT_RGB565,
        .max_damage_areas = 128,
        .target = config.display,
    };
    ESP_RETURN_ON_ERROR(esp_display_presenter_create(&presenter_config, &s_presenter), TAG, "presenter initialization");
    config.presenter = s_presenter;
    *out_config = config;
    return ESP_OK;
}

static esp_err_t set_panel_aod(esp_lcd_panel_io_handle_t io, bool enabled, uint8_t brightness)
{
    const uint8_t page = 0;
    esp_err_t err = esp_lcd_panel_io_tx_param(io, 0x0200FE00, &page, 1);
    if (enabled && err == ESP_OK) {
        err = bsp_display_brightness_set(brightness < 20 ? brightness : 20);
    }
    if (err == ESP_OK) {
        /* Idle mode retains the displayed image and keeps the panel scanning. */
        err = esp_lcd_panel_io_tx_param(io, enabled ? 0x02003900 : 0x02003800, NULL, 0);
    }
    if (!enabled && err == ESP_OK) {
        err = bsp_display_brightness_set(brightness);
    }
    return err;
}

esp_err_t app_display_set_aod(bool enabled, uint8_t brightness)
{
    if (enabled ? s_aod_active : !s_aod_restore_needed) {
        return ESP_OK;
    }
    esp_lcd_panel_io_handle_t io = bsp_display_get_panel_io();
    if (!io || !s_presenter) {
        return ESP_ERR_INVALID_STATE;
    }
    esp_err_t err = esp_display_presenter_quiesce(s_presenter, 500);
    if (err != ESP_OK) {
        return err;
    }
    if (s_aod_restore_needed) {
        s_aod_active = false;
        err = set_panel_aod(io, false, brightness);
        if (err != ESP_OK) {
            return err;
        }
        s_aod_restore_needed = false;
    }
    if (enabled) {
        s_aod_restore_needed = true;
        err = set_panel_aod(io, true, brightness);
        s_aod_active = err == ESP_OK;
        if (err != ESP_OK) {
            s_aod_restore_needed = set_panel_aod(io, false, brightness) != ESP_OK;
        }
    }
    return err;
}

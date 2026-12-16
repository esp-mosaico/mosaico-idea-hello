// SPDX-License-Identifier: Apache-2.0
#include <stdatomic.h>

#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_iris.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "iris_ota_support.h"
#include "iris_screen_mirror.h"
#include "nvs_flash.h"
#include "ui_bundle.h"

#include "app_display.h"
#include "app_factory.h"
#include "factory_input.h"
#include "factory_usb_nand.h"

static const char *TAG = "hello_mosaico";

static void boot_stage(const char *stage, int64_t *previous)
{
    const int64_t now = esp_timer_get_time();
    ESP_LOGI(TAG, "Boot %s: uptime=%lu ms stage=%lu ms", stage,
             (unsigned long)(now / 1000), (unsigned long)((now - *previous) / 1000));
    *previous = now;
}

/* The composition root retains owned handles, never controller internals. */
static struct {
    esp_gsp_handle_t ui;
    app_factory_handle_t controller;
    esp_gsp_esp_lcd_pause_t *shutdown_pause;
    atomic_bool ready;
    atomic_bool stopping;
} s_application;

static esp_err_t application_shutdown(void *user_arg, void *ctx)
{
    (void)user_arg;
    (void)ctx;
    if (!atomic_load(&s_application.ready)) {
        return ESP_OK;
    }
    const TickType_t retry_delay = pdMS_TO_TICKS(10) ? pdMS_TO_TICKS(10) : 1;
    if (atomic_exchange(&s_application.stopping, true)) {
        while (atomic_load(&s_application.ready)) {
            vTaskDelay(retry_delay);
        }
        return ESP_OK;
    }
    bool reported = false;
    while (s_application.controller) {
        const esp_gsp_err_t err = app_factory_destroy(&s_application.controller);
        if (err == ESP_GSP_OK) {
            break;
        }
        if (!reported) {
            ESP_LOGW(TAG, "Restart waiting for application cleanup: %d", err);
        }
        reported = true;
        vTaskDelay(retry_delay);
    }
    /* Retain the UI while quiescing its LCD transfers. The pointer RPC and
     * screen provider still borrow it until the SDK stops USB and resets. */
    if (s_application.ui) {
        esp_err_t err;
        reported = false;
        do {
            err = esp_gsp_esp_lcd_pause(s_application.ui, 1000, &s_application.shutdown_pause);
            if (err != ESP_OK) {
                if (!reported) {
                    ESP_LOGW(TAG, "Restart waiting for display quiescence: %d", err);
                }
                reported = true;
                vTaskDelay(retry_delay);
            }
        } while (err != ESP_OK);
    }
    atomic_store(&s_application.ready, false);
    return ESP_OK;
}

/* Static shutdown runs with scheduling available, before dynamic USB shutdown. */
ESP_SHUTDOWN_HANDLER_REGISTER(application_shutdown_event, 0)
{
    return application_shutdown(user_arg, ctx);
}

void app_main(void)
{
    int64_t previous = esp_timer_get_time();
    boot_stage("app_main", &previous);
    ESP_ERROR_CHECK_WITHOUT_ABORT(esp_iris_boot_probe());
    ESP_ERROR_CHECK(nvs_flash_init());
    boot_stage("metadata", &previous);
    esp_gsp_config_t config;
    const esp_err_t err = ui_bundle_open(&config);
    if (err != ESP_OK) {
        iris_ota_support_start();
        ESP_LOGE(TAG, "GSP UI unavailable (0x%x); Recovery RPC remains active", err);
        return;
    }
    boot_stage("UI bundle", &previous);
    esp_gsp_esp_lcd_config_t display;
    const esp_err_t display_err = app_display_init(&display);
    if (display_err != ESP_OK) {
        iris_ota_support_start();
        ESP_LOGE(TAG, "Display unavailable (0x%x); Recovery RPC remains active", display_err);
        return;
    }
    boot_stage("panel/touch", &previous);
    display.perf_log = true;
    const esp_err_t mirror_err = iris_screen_mirror_init();
    if (mirror_err != ESP_OK) {
        ESP_LOGW(TAG, "Screen capture unavailable (0x%x)", mirror_err);
    }
    const esp_err_t ui_err = esp_gsp_esp_lcd_start(&config, &display, &s_application.ui);
    if (ui_err != ESP_OK) {
        iris_ota_support_start();
        ESP_LOGE(TAG, "Renderer unavailable (0x%x); Recovery RPC remains active", ui_err);
        return;
    }
    boot_stage("renderer", &previous);
    if (mirror_err == ESP_OK) {
        ESP_ERROR_CHECK_WITHOUT_ABORT(iris_screen_mirror_attach(s_application.ui));
    }
    const esp_gsp_err_t controller_err = app_factory_create(s_application.ui, &s_application.controller);
    if (controller_err != ESP_GSP_OK) {
        iris_ota_support_start();
        ESP_LOGE(TAG, "Controller unavailable (0x%x); Recovery RPC remains active", controller_err);
        return;
    }
    boot_stage("visible UI", &previous);
    ESP_ERROR_CHECK_WITHOUT_ABORT(factory_input_register(s_application.ui));
    ESP_ERROR_CHECK_WITHOUT_ABORT(factory_usb_nand_register());
    atomic_store(&s_application.ready, true);
    ESP_LOGI(TAG, "Hello Mosaico UI ready");
    const int64_t visible_at = previous;
    /* GSP is already presenting and accepting local input. USB enumeration
     * and Recovery services must not hold the first visible frame hostage. */
    iris_ota_support_start();
    boot_stage("Iris (after UI)", &previous);
    ESP_LOGI(TAG, "Boot summary: first_ui=%lu ms services=%lu ms",
             (unsigned long)(visible_at / 1000), (unsigned long)(previous / 1000));
    /* Orderly restart first drains the worker and pauses the display. */
}

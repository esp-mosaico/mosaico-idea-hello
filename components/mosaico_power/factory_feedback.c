// SPDX-License-Identifier: Apache-2.0
#include "factory_feedback.h"
#include <stdatomic.h>
static _Atomic uint32_t count;

#ifdef ESP_PLATFORM
#include "bsp/esp_mosaico.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "nvs.h"
#include "nvs_flash.h"

/* One foreground controller owns feedback. The mutex/timer remain valid until
 * reboot so an already dispatched timer callback never sees freed storage. */
static SemaphoreHandle_t lock;
static esp_timer_handle_t timer;
static bool enabled, registered;
static int64_t last_pulse_us;

static void motor_off(void *ctx)
{
    (void)ctx;
    xSemaphoreTake(lock, portMAX_DELAY);
    (void)bsp_motor_set(false);
    xSemaphoreGive(lock);
}

void factory_feedback_stop(void)
{
    if (!lock) {
        return;
    }
    xSemaphoreTake(lock, portMAX_DELAY);
    enabled = false;
    if (timer) {
        (void)esp_timer_stop(timer);
    }
    (void)bsp_motor_set(false);
    xSemaphoreGive(lock);
}

void factory_feedback_start(void)
{
    bool preference = true;
    nvs_handle_t handle;
    if (nvs_flash_init_partition("sysmeta") == ESP_OK &&
            nvs_open_from_partition("sysmeta", "vibe_prefs", NVS_READONLY, &handle) == ESP_OK) {
        uint32_t value;
        if (nvs_get_u32(handle, "haptics", &value) == ESP_OK) {
            preference = value != 0U;
        }
        nvs_close(handle);
    }
    if (!preference) {
        return;
    }
    if (!lock) {
        lock = xSemaphoreCreateMutex();
    }
    if (!lock || bsp_motor_init() != ESP_OK) {
        ESP_LOGW("factory_feedback", "Haptic motor unavailable");
        return;
    }
    const esp_timer_create_args_t args = {.callback = motor_off, .name = "factory_haptic"};
    if ((!timer && esp_timer_create(&args, &timer) != ESP_OK) ||
            (!registered && esp_register_shutdown_handler(factory_feedback_stop) != ESP_OK)) {
        ESP_LOGW("factory_feedback", "Haptic timer/shutdown setup failed");
        factory_feedback_stop();
        return;
    }
    registered = true;
    enabled = true;
    last_pulse_us = 0;
}

void factory_feedback_pulse(void)
{
    if (!lock || xSemaphoreTake(lock, 0) != pdTRUE) {
        return;
    }
    const int64_t now = esp_timer_get_time();
    if (enabled && now - last_pulse_us >= 35000) {
        (void)esp_timer_stop(timer);
        if (bsp_motor_set(true) == ESP_OK) {
            /* Match Vibe Mode's 10ms click and 35ms anti-burst interval. */
            if (esp_timer_start_once(timer, 10000) == ESP_OK) {
                count++;
                last_pulse_us = now;
            } else {
                (void)bsp_motor_set(false);
            }
        }
    }
    xSemaphoreGive(lock);
}
#else
#include <stdbool.h>
#include <stdlib.h>
static bool enabled;
void factory_feedback_start(void)
{
    const char *value = getenv("FACTORY_SIM_HAPTICS");
    enabled = !value || value[0] != '0';
    count = 0;
}
void factory_feedback_pulse(void)
{
    if (enabled) {
        count++;
    }
}
void factory_feedback_stop(void)
{
    enabled = false;
}
#endif

uint32_t factory_feedback_count(void)
{
    return count;
}

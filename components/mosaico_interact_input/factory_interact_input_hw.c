// SPDX-License-Identifier: Apache-2.0
#include "factory_interact_input.h"
#include <string.h>
#include "bsp/subboard.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "touch_sensor_lowlevel.h"

esp_err_t factory_touch_probe_gpio(const gpio_num_t pins[2], uint8_t *grounded);

static const char *TAG = "factory_input";
static portMUX_TYPE sample_lock = portMUX_INITIALIZER_UNLOCKED;
static struct {
    factory_interact_input_t input;
    factory_interact_sample_t sample;
    uint32_t sampled_at[2];
    gpio_num_t pins[2];
    uint32_t channels[2];
    touch_lowlevel_handle_t callbacks[2];
    bool active, created, running, suspended, cache_valid;
} adapter;

static uint32_t now_ms(void)
{
    return (uint32_t)((uint64_t)esp_timer_get_time() / 1000U);
}

static void sample_callback(uint32_t channel, touch_lowlevel_state_t state, void *values, void *arg)
{
    (void)arg;
    if (state != TOUCH_LOWLEVEL_STATE_NEW_DATA || !values) { return; }
    portENTER_CRITICAL_ISR(&sample_lock);
    if (adapter.active && adapter.running &&
            (channel == adapter.channels[0] || channel == adapter.channels[1])) {
        const unsigned index = channel == adapter.channels[0] ? 0U : 1U;
        memcpy(adapter.sample.raw[index], values, sizeof(adapter.sample.raw[index]));
        ++adapter.sample.sequence[index];
        adapter.sampled_at[index] = now_ms();
    }
    portEXIT_CRITICAL_ISR(&sample_lock);
}

static esp_err_t read_gpio(uint8_t *grounded)
{
    if (adapter.running) { return factory_touch_probe_gpio(adapter.pins, grounded); }
    const gpio_config_t config = {
        .pin_bit_mask = (UINT64_C(1) << adapter.pins[0]) | (UINT64_C(1) << adapter.pins[1]),
        .mode = GPIO_MODE_INPUT, .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE, .intr_type = GPIO_INTR_DISABLE,
    };
    const esp_err_t err = gpio_config(&config);
    if (err != ESP_OK) { return err; }
    esp_rom_delay_us(300);
    *grounded = (gpio_get_level(adapter.pins[0]) ? 0U : 1U) |
                (gpio_get_level(adapter.pins[1]) ? 0U : 2U);
    return ESP_OK;
}

static esp_err_t start_touch(uint8_t grounded)
{
    if (grounded == 3U || adapter.running) { return ESP_OK; }
    esp_err_t err;
    if (!adapter.created) {
        /* Calibration uses channel zero as its reference. A key held at boot
         * must never become that reference while the other pad is open. */
        uint32_t channels[2] = {adapter.channels[0], adapter.channels[1]};
        if (grounded & 1U) {
            channels[0] = adapter.channels[1]; channels[1] = adapter.channels[0];
        }
        touch_lowlevel_config_t config = {.channel_num = 2, .channel_list = channels};
        err = touch_sensor_lowlevel_create(&config);
        if (err != ESP_OK) { return err; }
        adapter.created = true;
        for (unsigned i = 0; i < 2U; ++i) {
            err = touch_sensor_lowlevel_register(adapter.channels[i], sample_callback, NULL, &adapter.callbacks[i]);
            if (err != ESP_OK) { return err; }
        }
    }
    err = touch_sensor_lowlevel_start();
    portENTER_CRITICAL(&sample_lock);
    adapter.running = err == ESP_OK;
    adapter.cache_valid = err == ESP_OK;
    portEXIT_CRITICAL(&sample_lock);
    return err;
}

int factory_interact_input_stop(void)
{
    if (!adapter.active && !adapter.suspended && !adapter.created) { return ESP_OK; }
    adapter.cache_valid = false;
    if (adapter.created) {
        esp_err_t err = touch_sensor_lowlevel_stop();
        if (err != ESP_OK) { return err; }
        portENTER_CRITICAL(&sample_lock);
        adapter.running = false;
        portEXIT_CRITICAL(&sample_lock);
        for (unsigned i = 0; i < 2U; ++i) {
            if (adapter.callbacks[i]) {
                err = touch_sensor_lowlevel_unregister(adapter.callbacks[i]);
                if (err != ESP_OK) { return err; }
                adapter.callbacks[i] = NULL;
            }
        }
        err = touch_sensor_lowlevel_delete();
        if (err != ESP_OK) { return err; }
        adapter.created = false;
    }
    for (unsigned i = 0; i < 2U; ++i) {
        const esp_err_t err = gpio_reset_pin(adapter.pins[i]);
        if (err != ESP_OK) { return err; }
    }
    portENTER_CRITICAL(&sample_lock);
    adapter.active = adapter.suspended = false;
    portEXIT_CRITICAL(&sample_lock);
    return ESP_OK;
}

int factory_interact_input_suspend(void)
{
    if (!adapter.active) { return ESP_OK; }
    /* A partial start must be fully unwound, never retained for resume. */
    if (adapter.created && !adapter.cache_valid) { return factory_interact_input_stop(); }
    if (adapter.created) {
        const esp_err_t err = touch_sensor_lowlevel_stop();
        if (err != ESP_OK) { return err; }
        portENTER_CRITICAL(&sample_lock);
        adapter.running = false;
        portEXIT_CRITICAL(&sample_lock);
    }
    for (unsigned i = 0; i < 2U; ++i) {
        const esp_err_t err = gpio_reset_pin(adapter.pins[i]);
        if (err != ESP_OK) { return err; }
    }
    portENTER_CRITICAL(&sample_lock);
    adapter.active = false;
    adapter.suspended = true;
    portEXIT_CRITICAL(&sample_lock);
    return ESP_OK;
}

int factory_interact_input_start(int slot)
{
    if ((unsigned)slot >= BSP_SUBBOARD_SLOT_COUNT) { return ESP_ERR_INVALID_ARG; }
    if (adapter.active) { return ESP_ERR_INVALID_STATE; }
    const gpio_num_t pins[2] = {
        bsp_subboard_map_gpio((bsp_subboard_slot_t)slot, GPIO_NUM_13),
        bsp_subboard_map_gpio((bsp_subboard_slot_t)slot, GPIO_NUM_12),
    };
    for (unsigned i = 0; i < 2U; ++i) {
        if (pins[i] < GPIO_NUM_6 || pins[i] > GPIO_NUM_19) { return ESP_ERR_NOT_SUPPORTED; }
    }
    if (adapter.suspended && ((adapter.created && !adapter.cache_valid) ||
            pins[0] != adapter.pins[0] || pins[1] != adapter.pins[1])) {
        const esp_err_t err = factory_interact_input_stop();
        if (err != ESP_OK) { return err; }
    }
    portENTER_CRITICAL(&sample_lock);
    if (!adapter.suspended) { memset(&adapter, 0, sizeof(adapter)); }
    /* Hardware calibration survives suspend; presses and baselines do not. */
    memset(&adapter.input, 0, sizeof(adapter.input));
    memset(&adapter.sample, 0, sizeof(adapter.sample));
    memset(adapter.sampled_at, 0, sizeof(adapter.sampled_at));
    for (unsigned i = 0; i < 2U; ++i) {
        adapter.pins[i] = pins[i];
        adapter.channels[i] = (uint32_t)(pins[i] - GPIO_NUM_6);
    }
    adapter.suspended = false;
    adapter.active = true;
    portEXIT_CRITICAL(&sample_lock);
    uint8_t grounded;
    esp_err_t err = read_gpio(&grounded);
    if (err == ESP_OK) { err = start_touch(grounded); }
    /* On failure retain ownership until the worker explicitly closes us. */
    return err;
}

int factory_interact_input_poll(factory_interact_input_state_t *out)
{
    if (!adapter.active || !out) { return ESP_ERR_INVALID_STATE; }
    uint8_t grounded;
    esp_err_t err = read_gpio(&grounded);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Input probe failed: %s", esp_err_to_name(err));
        return err;
    }
    const uint32_t now = now_ms();
    factory_interact_sample_t sample;
    portENTER_CRITICAL(&sample_lock);
    sample = adapter.sample;
    for (unsigned i = 0; i < 2U; ++i) {
        sample.age_ms[i] = sample.sequence[i] ? now - adapter.sampled_at[i] : UINT32_MAX;
    }
    portEXIT_CRITICAL(&sample_lock);
    sample.grounded = grounded;
    const uint8_t old_pressed = adapter.input.state.pressed;
    const uint8_t old_source[2] = {adapter.input.state.source[0], adapter.input.state.source[1]};
    factory_interact_input_update(&adapter.input, &sample, now);
    *out = adapter.input.state;
    if (old_pressed != out->pressed || old_source[0] != out->source[0] || old_source[1] != out->source[1]) {
        ESP_LOGI(TAG, "L=%s:%u R=%s:%u ground=%u raw=%lu/%lu/%lu,%lu/%lu/%lu",
                 out->source[0] == FACTORY_INTERACT_KEY ? "key" : "touch", !!(out->pressed & 1U),
                 out->source[1] == FACTORY_INTERACT_KEY ? "key" : "touch", !!(out->pressed & 2U), grounded,
                 (unsigned long)out->raw[0][0], (unsigned long)out->raw[0][1], (unsigned long)out->raw[0][2],
                 (unsigned long)out->raw[1][0], (unsigned long)out->raw[1][1], (unsigned long)out->raw[1][2]);
    }
    if (!adapter.running) { err = start_touch(grounded); }
    return err;
}

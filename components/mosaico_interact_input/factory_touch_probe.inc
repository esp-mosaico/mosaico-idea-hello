// SPDX-License-Identifier: Apache-2.0
/* Included only in the SHA-pinned private low-level translation unit. The
 * factory worker is the sole controller owner. No GPIO drives a push-pull
 * level; probing uses only internal weak pulls while analog scanning is off. */
#include "driver/gpio.h"
#include "esp_private/gpio.h"
#include "esp_rom_sys.h"

static esp_err_t factory_touch_read_frame(uint32_t index, uint32_t *data)
{
    /* Scan-done already identifies a complete frame. Capture the pinned S31
     * three-frequency table directly under the same peripheral lock used by
     * IDF. Do not dereference mutable driver channel/base objects in this ISR. */
    touch_lowlevel_t *ctx = &s_touch_lowlevel;
    if (index >= ctx->config.channel_num || ctx->runtime_sens_cfg.sample_cfg_num != 3U) {
        return ESP_ERR_INVALID_STATE;
    }
    const uint32_t channel = ctx->config.channel_list[index];
    portENTER_CRITICAL_ISR(&g_touch_spinlock);
    for (unsigned f = 0; f < 3U; ++f) {
        touch_ll_read_chan_data(channel, (uint8_t)f, TOUCH_LL_READ_SMOOTH, &data[f]);
    }
    portEXIT_CRITICAL_ISR(&g_touch_spinlock);
    return ESP_OK;
}

esp_err_t factory_touch_probe_gpio(const gpio_num_t pins[2], uint8_t *grounded)
{
    touch_lowlevel_t *ctx = &s_touch_lowlevel;
    if (!ctx->touch_pad_started || !ctx->sens_enabled || !grounded ||
            !_is_channel_configured((uint32_t)(pins[0] - 6)) ||
            !_is_channel_configured((uint32_t)(pins[1] - 6))) {
        return ESP_ERR_INVALID_STATE;
    }
    __atomic_store_n(&factory_touch_paused, true, __ATOMIC_RELEASE);
    esp_err_t ret = factory_touch_controller_suspend(ctx->sens_handle);
    if (ret != ESP_OK) {
        __atomic_store_n(&factory_touch_paused, false, __ATOMIC_RELEASE);
        return ret;
    }
    ret = touch_sensor_stop_continuous_scanning(ctx->sens_handle);
    if (ret == ESP_OK) {
        ctx->touch_pad_started = false;
        ret = touch_sensor_disable(ctx->sens_handle);
        if (ret == ESP_OK) { ctx->sens_enabled = false; }
    }
    const gpio_config_t config = {
        .pin_bit_mask = (UINT64_C(1) << pins[0]) | (UINT64_C(1) << pins[1]),
        .mode = GPIO_MODE_INPUT, .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE, .intr_type = GPIO_INTR_DISABLE,
    };
    const bool probe_pads = ret == ESP_OK;
    if (probe_pads) { ret = gpio_config(&config); }
    uint8_t low = 3U;
    if (ret == ESP_OK) {
        esp_rom_delay_us(300);
        for (unsigned n = 0; n < 3U; ++n) {
            for (unsigned i = 0; i < 2U; ++i) {
                if (gpio_get_level(pins[i])) { low &= (uint8_t)~(1U << i); }
            }
            esp_rom_delay_us(100);
        }
    }
    /* Restore every pad and the controller even when the GPIO probe failed. */
    if (probe_pads) {
        for (unsigned i = 0; i < 2U; ++i) {
            const esp_err_t restore = gpio_config_as_analog(pins[i]);
            if (ret == ESP_OK) { ret = restore; }
        }
    }
    esp_err_t restore = ESP_OK;
    if (!ctx->sens_enabled) {
        restore = touch_sensor_enable(ctx->sens_handle);
        ctx->sens_enabled = restore == ESP_OK;
        if (ret == ESP_OK) { ret = restore; }
    }
    if (ctx->sens_enabled && !ctx->touch_pad_started) {
        /* Exclude a closed switch from analog scanning. A finite timeout
         * alone does not guarantee complete multi-frequency frames on S31. */
        uint16_t disabled = factory_touch_disabled_channels;
        if (ret == ESP_OK) {
            disabled = 0;
            for (unsigned i = 0; i < 2U; ++i) {
                if (low & (1U << i)) { disabled |= (uint16_t)(1U << (pins[i] - 6)); }
            }
        }
        uint16_t enabled = 0;
        for (uint32_t i = 0; i < ctx->config.channel_num; ++i) {
            enabled |= (uint16_t)(1U << ctx->config.channel_list[i]);
        }
        portENTER_CRITICAL(&g_touch_spinlock);
        factory_touch_disabled_channels = disabled;
        touch_ll_enable_channel_mask(enabled & (uint16_t)~disabled);
        portEXIT_CRITICAL(&g_touch_spinlock);
        restore = touch_sensor_start_continuous_scanning(ctx->sens_handle);
        ctx->touch_pad_started = restore == ESP_OK;
        if (ret == ESP_OK) { ret = restore; }
    }
    if (ctx->sens_enabled && ctx->touch_pad_started) {
        __atomic_store_n(&factory_touch_paused, false, __ATOMIC_RELEASE);
        restore = factory_touch_controller_resume(ctx->sens_handle);
        if (restore != ESP_OK) { __atomic_store_n(&factory_touch_paused, true, __ATOMIC_RELEASE); }
        if (ret == ESP_OK) { ret = restore; }
    }
    if (ret == ESP_OK) { *grounded = low; }
    return ret;
}

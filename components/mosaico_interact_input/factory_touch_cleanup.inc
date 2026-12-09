// SPDX-License-Identifier: Apache-2.0
/* The worker retains every handle until its corresponding delete succeeds. */
static esp_err_t _destroy_runtime_hardware(touch_lowlevel_t *ctx)
{
    if (!ctx || !ctx->sens_handle) { return ESP_OK; }
    __atomic_store_n(&factory_touch_paused, true, __ATOMIC_RELEASE);
    esp_err_t err = factory_touch_controller_suspend(ctx->sens_handle);
    if (err != ESP_OK) { return err; }
    if (ctx->touch_pad_started) {
        err = touch_sensor_stop_continuous_scanning(ctx->sens_handle);
        if (err != ESP_OK) { return err; }
        ctx->touch_pad_started = false;
    }
    if (ctx->sens_enabled) {
        err = touch_sensor_disable(ctx->sens_handle);
        if (err != ESP_OK) { return err; }
        ctx->sens_enabled = false;
    }
#if SOC_TOUCH_SUPPORT_PROX_SENSING
    err = touch_sensor_config_proximity_sensing(ctx->sens_handle, NULL);
    if (err != ESP_OK) { return err; }
#endif
    for (uint32_t i = 0; i < ctx->config.channel_num; ++i) {
        if (ctx->channels[i].chan_handle) {
            err = touch_sensor_del_channel(ctx->channels[i].chan_handle);
            if (err != ESP_OK) { return err; }
            ctx->channels[i].chan_handle = NULL;
        }
    }
    err = touch_sensor_del_controller(ctx->sens_handle);
    if (err != ESP_OK) { return err; }
    ctx->sens_handle = NULL;
    factory_touch_disabled_channels = 0;
    return ESP_OK;
}

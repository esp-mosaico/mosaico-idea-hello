// SPDX-License-Identifier: Apache-2.0
#include "factory_diagnostics.h"
#include "factory_feedback.h"
#include <stdio.h>

int factory_format_idea_snapshot(const factory_idea_state_t *s, uint32_t elapsed_ms,
                                 char *out, size_t capacity)
{
    return snprintf(out, capacity,
        "{\"phase\":%u,\"busy\":%u,\"checked\":%u,\"saved\":%u,\"reused\":%u,\"copy_saved\":%u,"
        "\"generation\":%lu,\"completed\":%llu,\"total\":%llu,\"error\":%d,\"elapsed_ms\":%lu}",
        (unsigned)s->phase, s->busy, s->checked, s->saved, s->reused, s->copy_saved,
        (unsigned long)s->generation, (unsigned long long)s->completed, (unsigned long long)s->total,
        s->error, (unsigned long)elapsed_ms);
}

int factory_format_snapshot(const factory_snapshot_t *s, char *out, size_t capacity)
{
    /* Read-only metadata; never expose PCM samples, files or credentials. */
    return snprintf(out, capacity,
                    "{\"page\":%u,\"hardware_page\":%u,\"hardware_polls\":%lu,\"ui_ms\":%lu,\"camera_module\":%u,\"interact_module\":%u,"
                    "\"camera_available\":%u,\"interact_available\":%u,\"camera_check\":%u,\"camera_wrong_slot\":%u,\"camera_error\":%d,\"interact_error\":%d,"
                    "\"camera_probe_done\":%u,\"camera_probe_shared_bus\":%u,\"camera_i2c_mask\":%u,\"camera_pin_levels\":%u,\"camera_probe_error\":%d,"
                    "\"vision\":[%u,%u,%u,%u,%lu],"
                    "\"leds\":%u,\"left_touch\":%u,\"right_touch\":%u,\"pir\":%u,\"light\":%u,"
                    "\"ai\":%u,\"boot\":%u,\"left_io\":%u,\"right_io\":%u,"
                    "\"audio_operation\":%u,\"audio_last\":%u,\"audio_error\":%u,\"recorded\":%u,\"audio_level\":%u,\"audio_progress\":%u,"
                    "\"imu_available\":%u,\"accel_mg\":[%d,%d,%d],\"gyro_dps10\":[%d,%d,%d],"
                    "\"storage_valid\":%u,\"file_count\":%u,\"files_valid\":%u,"
                    "\"eeprom_profile\":%u,\"eeprom_slot\":%u,\"eeprom_busy\":%u,\"haptic_count\":%lu,"
                    "\"brightness\":%u,\"saved_brightness\":%u,\"volume\":%u,\"eco\":%u,\"dfs\":%u,\"settings_saved\":%u,\"settings_error\":%d,"
                    "\"power_source\":%u,\"sleeping\":%u,\"sleep_mode\":%u,\"sleep_seconds\":%lu,\"light_sleep_ms\":%lu,\"sleep_entries\":%lu,"
                    "\"wake_reason\":%u,\"wake_generation\":%lu,\"imu_wake_ready\":%u,\"power_error\":%d,\"sleep_error_stage\":%u,"
                    "\"ai_raw\":%u,\"ai_inhibited\":%u,\"ai_presses\":%lu,\"ai_clicks\":%lu,"
                    "\"usb_connected\":%u,\"usb_generation\":%lu,\"usb_wake_ready\":%u,\"usb_wake_native\":%u,\"sleep_rejects\":%lu,"
                    "\"power_raw\":[%u,%u,%d,%d,%u,%lu]}",
                    (unsigned)s->page, (unsigned)s->hardware_page, (unsigned long)s->hardware_polls,
                    (unsigned long)s->ui_ready_ms,
                    (unsigned)s->camera_module, (unsigned)s->interact_module,
                    s->camera_available, s->interact_available, s->camera_check_ok, s->camera_wrong_slot,
                    s->camera_error, s->interact_error,
                    s->camera_probe_done, s->camera_probe_shared_bus, s->camera_i2c_mask, s->camera_pin_levels, s->camera_probe_error,
                    (unsigned)s->camera_mode, (unsigned)s->camera_color, (unsigned)s->camera_detection.count,
                    (unsigned)s->camera_detection.status, (unsigned long)s->camera_detection_us,
                    s->interact.leds, s->interact.key_l, s->interact.key_r, s->interact.pir, s->interact.light,
                    s->keys.ai, s->keys.boot, s->keys.left_levels, s->keys.right_levels,
                    (unsigned)s->audio.operation, (unsigned)s->audio.last_operation, (unsigned)s->audio.error,
                    s->audio.recorded, s->audio.level, s->audio.progress,
                    s->imu_available, s->accel_mg[0], s->accel_mg[1], s->accel_mg[2],
                    s->gyro_dps10[0], s->gyro_dps10[1], s->gyro_dps10[2],
                    s->storage_valid, (unsigned)s->file_count, s->files_valid,
                    (unsigned)s->eeprom_profile, (unsigned)s->eeprom_slot, s->eeprom_busy,
                    (unsigned long)factory_feedback_count(),
                    s->system.effective_brightness, s->system.preferences.brightness, s->system.preferences.volume,
                    s->system.preferences.eco, s->system.dfs_enabled, s->system.settings_saved, s->system.settings_error,
                    (unsigned)s->system.source, s->system.sleeping, (unsigned)s->system.sleep_mode,
                    (unsigned long)s->system.elapsed_seconds, (unsigned long)s->system.light_sleep_ms, (unsigned long)s->system.sleep_entries,
                    (unsigned)s->system.wake_reason, (unsigned long)s->system.wake_generation, s->system.imu_wake_ready, s->system.error,
                    s->system.sleep_error_stage, s->system.keys[FACTORY_KEY_AI].raw, s->system.keys[FACTORY_KEY_AI].inhibited,
                    (unsigned long)s->system.keys[FACTORY_KEY_AI].press_generation, (unsigned long)s->system.keys[FACTORY_KEY_AI].click_generation,
                    s->system.usb_connected, (unsigned long)s->system.usb_generation, s->system.usb_wake_ready,
                    s->system.usb_wake_native, (unsigned long)s->system.sleep_rejects,
                    s->system.usb_link, s->system.battery_flags, s->system.battery_mv, s->system.battery_ma,
                    s->system.last_wake_pins, (unsigned long)s->system.ignored_wakes);
}

#ifdef ESP_PLATFORM
#include "esp_iris.h"
#include "esp_log.h"
#include "esp_pm.h"
#include "factory_power.h"

static esp_err_t sleep_probe_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                                size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    if (request->payload_size != 0U && request->payload_size != 1U && request->payload_size != 3U) {
        return ESP_ERR_INVALID_SIZE;
    }
    if (request->payload_size) {
        const unsigned mode = request->payload[0];
        if (mode < 1U || mode > 5U) { return ESP_ERR_INVALID_ARG; }
        unsigned duration = 100U;
        if (request->payload_size == 3U) {
            duration = (unsigned)request->payload[1] | (unsigned)request->payload[2] << 8;
            if (duration < 10U || duration > 2000U) { return ESP_ERR_INVALID_ARG; }
        }
        factory_backend_command(FACTORY_CMD_POWER_PROBE, mode | duration << 8);
    }
    const int written = factory_power_probe_format((char *)response, capacity);
    if (written < 0 || (size_t)written >= capacity) { return ESP_ERR_INVALID_SIZE; }
    *size = (size_t)written;
    return ESP_OK;
}

/* Supplied by the project's private capture driver copy. */
extern int factory_camera_dvp_diagnostics(char *out, size_t capacity);
extern int factory_camera_dvp_signal_diagnostics(char *out, size_t capacity);
extern int factory_camera_sensor_diagnostics(char *out, size_t capacity);

static esp_err_t camera_observation_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                                       size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    if (request->payload_size || capacity < 2U) return ESP_ERR_INVALID_SIZE;
    /* Serialize directly into the executor-owned buffer, keeping its 4 KiB
     * stack available for sensor metadata formatting and transport frames. */
    size_t used = 0;
    int amount = snprintf((char *)response, capacity, "{\"signals\":");
    if (amount < 0 || (size_t)amount >= capacity - used) return ESP_ERR_INVALID_SIZE;
    used += (size_t)amount;
    amount = factory_camera_dvp_signal_diagnostics((char *)response + used, capacity - used);
    if (amount < 0 || (size_t)amount >= capacity - used) return ESP_ERR_INVALID_SIZE;
    used += (size_t)amount;
    amount = snprintf((char *)response + used, capacity - used, ",\"sensor\":");
    if (amount < 0 || (size_t)amount >= capacity - used) return ESP_ERR_INVALID_SIZE;
    used += (size_t)amount;
    amount = factory_camera_sensor_diagnostics((char *)response + used, capacity - used);
    if (amount < 0 || (size_t)amount >= capacity - used) return ESP_ERR_INVALID_SIZE;
    used += (size_t)amount;
    amount = snprintf((char *)response + used, capacity - used, "}");
    if (amount < 0 || (size_t)amount >= capacity - used) return ESP_ERR_INVALID_SIZE;
    *size = used + (size_t)amount;
    return ESP_OK;
}

static esp_err_t camera_profile_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                                   size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    if (request->payload_size) { return ESP_ERR_INVALID_SIZE; }
    const int written = factory_camera_dvp_diagnostics((char *)response, capacity);
    if (written < 0 || (size_t)written >= capacity) { return ESP_ERR_INVALID_SIZE; }
    *size = (size_t)written;
    return ESP_OK;
}

static esp_err_t camera_probe_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                                 size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    if (capacity < 256U) { return ESP_ERR_INVALID_SIZE; }
    if (request->payload_size) {
        if (request->payload_size != 2U) { return ESP_ERR_INVALID_SIZE; }
        const unsigned mode = request->payload[0], value = request->payload[1];
        if (!((mode == 1U && value <= 1U) || (mode == 2U && value <= 3U) || (mode == 3U && value == 0U))) {
            return ESP_ERR_INVALID_ARG;
        }
        factory_backend_command(FACTORY_CMD_CAMERA_PATTERN, mode << 8 | value);
    }
    const int written = factory_backend_camera_probe_diagnostics((char *)response, capacity);
    if (written < 0 || (size_t)written >= capacity) { return ESP_ERR_INVALID_SIZE; }
    *size = (size_t)written;
    return ESP_OK;
}

static esp_err_t power_profile_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                                  size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    if (request->payload_size || capacity < 2) {
        return ESP_ERR_INVALID_SIZE;
    }
    FILE *stream = fmemopen(response, capacity, "w");
    if (!stream) {
        return ESP_ERR_NO_MEM;
    }
    esp_pm_config_t config;
    esp_err_t err = esp_pm_get_configuration(&config);
    if (err == ESP_OK) {
        fprintf(stream, "CPU DFS configured: %d-%d MHz; auto light sleep: %u\n",
                config.min_freq_mhz, config.max_freq_mhz, config.light_sleep_enable);
        err = esp_pm_dump_locks(stream);
    }
    const long length = ftell(stream);
    const bool invalid = ferror(stream) || length < 0 || (size_t)length >= capacity;
    fclose(stream);
    if (invalid) {
        return ESP_ERR_INVALID_SIZE;
    }
    *size = (size_t)length;
    return err;
}

static esp_err_t status_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                            size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    if (request->payload_size != 0) {
        return ESP_ERR_INVALID_SIZE;
    }
    const int written = factory_backend_diagnostics((char *)response, capacity);
    if (written < 0 || (size_t)written >= capacity) {
        return ESP_ERR_INVALID_SIZE;
    }
    *size = (size_t)written;
    return ESP_OK;
}
static esp_err_t interact_input_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                                    size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    if (request->payload_size) { return ESP_ERR_INVALID_SIZE; }
    const int written = factory_backend_interact_diagnostics((char *)response, capacity);
    if (written < 0 || (size_t)written >= capacity) { return ESP_ERR_INVALID_SIZE; }
    *size = (size_t)written;
    return ESP_OK;
}

static esp_err_t idea_save_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                               size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    /* Empty = status, 01 = ordinary save. No destructive command is exposed.
     * Validate the reply buffer before admitting any side effect. */
    if (capacity < 384U || request->payload_size > 1U) return ESP_ERR_INVALID_SIZE;
    if (request->payload_size) {
        if (request->payload[0] != 1U) return ESP_ERR_INVALID_ARG;
        const esp_err_t err = factory_backend_save_idea();
        if (err != ESP_OK) return err;
    }
    const int written = factory_backend_idea_diagnostics((char *)response, capacity);
    if (written < 0 || (size_t)written >= capacity) return ESP_ERR_INVALID_SIZE;
    *size = (size_t)written;
    return ESP_OK;
}

static uint8_t registered_methods;

static void register_method(uint16_t method, esp_iris_rpc_handler_t handler)
{
    const uint8_t bit = (uint8_t)(1U << (method - 1U));
    if (registered_methods & bit) { return; }
    const esp_err_t err = esp_iris_rpc_register(0x4641, method, handler, NULL);
    ESP_ERROR_CHECK_WITHOUT_ABORT(err);
    if (err == ESP_OK) { registered_methods |= bit; }
}

void factory_diagnostics_register(void)
{
    register_method(1, status_rpc);
    register_method(2, power_profile_rpc);
    register_method(3, camera_profile_rpc);
    register_method(4, sleep_probe_rpc);
    register_method(5, camera_probe_rpc);
    register_method(6, interact_input_rpc);
    register_method(7, idea_save_rpc);
    register_method(8, camera_observation_rpc);
}

int factory_diagnostics_unregister(void)
{
    for (uint16_t method = 1; method <= 8; ++method) {
        const uint8_t bit = (uint8_t)(1U << (method - 1U));
        if (!(registered_methods & bit)) { continue; }
        /* The pinned Iris executor rejects removal while a callback is live. */
        const esp_err_t err = esp_iris_rpc_unregister(0x4641, method);
        if (err != ESP_OK && err != ESP_ERR_NOT_FOUND) { return err; }
        registered_methods &= (uint8_t)~bit;
    }
    return ESP_OK;
}
#else
void factory_diagnostics_register(void) {}
int factory_diagnostics_unregister(void) { return 0; }
#endif

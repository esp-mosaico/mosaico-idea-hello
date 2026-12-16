// SPDX-License-Identifier: Apache-2.0
#include "factory_backend_internal.h"
#include <stdio.h>
#include <string.h>
#include "bsp/esp_mosaico.h"
#include "esp_log.h"
#include "esp_timer.h"

_Static_assert(BSP_MAGNETOMETER_NUM == 2, "Magnetic activity requires the pinned two-sensor BSP");
_Static_assert(sizeof(((struct bmm150_mag_data *)0)->x) == sizeof(int16_t),
               "Magnetic activity requires compensated integer microtesla");

static void log_camera_facing(unsigned facing, bool s1_valid, bool s0_valid,
                              const int32_t ut[2][3], int32_t median_z)
{
    static const char *const names[] = {"unknown", "front", "rear"};
    const char *label = facing <= FACTORY_CAMERA_FACING_REAR ? names[facing] : "unknown";
    if (s1_valid) {
        ESP_LOGI(TAG, "Camera facing: %s (med=%ld s0z=%ld s1z=%ld s0ok=%u)",
                 label, (long)median_z, (long)ut[0][2], (long)ut[1][2], (unsigned)s0_valid);
    } else {
        ESP_LOGI(TAG, "Camera facing: %s (no valid left Z sample)", label);
    }
}

static void publish_activity(void)
{
    if (!factory_hw_backend.activity_initialized) return;
    factory_hw_state_lock();
    factory_hw_backend.state.activity = *factory_activity_state(&factory_hw_backend.activity);
    factory_hw_backend.state.camera_facing = factory_hw_backend.camera_facing_filter.facing;
    factory_hw_state_unlock();
}

bool factory_hw_activity_enable(bool enabled)
{
    if (!factory_hw_backend.activity_initialized) {
        /* The camera's left Y axis clips at one endpoint. The measured Z
         * difference rejects body rotation while preserving fold contrast. */
        const factory_activity_config_t config = {
            .magnetic_delta_ut = 80, .magnetic_noise_ut = 20,
            .baseline_ms = 400, .confirm_ms = 400, .cooldown_ms = 400,
            .max_sample_gap_ms = 1500, .magnetic_axes = 4,
        };
        if (!factory_activity_init(&factory_hw_backend.activity, &config)) return false;
        factory_hw_backend.activity_initialized = true;
    }
    if (enabled != factory_hw_backend.activity_enabled) {
        factory_activity_reset(&factory_hw_backend.activity);
        factory_camera_facing_reset(&factory_hw_backend.camera_facing_filter);
        factory_hw_backend.activity_enabled = enabled;
        factory_hw_backend.activity_input_at = 0;
        publish_activity();
    }
    if (!enabled) {
        if (!factory_hw_magnetic_stop()) return false;
        if (!factory_hw_activity_release_input(false)) return false;
    }
    return true;
}

void factory_hw_activity_input(const factory_interact_input_state_t *input)
{
    if (!factory_hw_backend.activity_initialized || !factory_hw_backend.activity_enabled) return;
    factory_activity_keys(&factory_hw_backend.activity, input ? input->ready : 0,
                          input ? input->pressed : 0, (uint32_t)(esp_timer_get_time() / 1000));
    publish_activity();
}

bool factory_hw_activity_release_input(bool retain_calibration)
{
    if (!factory_hw_backend.activity_input_claimed) return true;
    factory_hw_activity_input(NULL);
    factory_hw_backend.activity_input_running = false;
    const esp_err_t err = retain_calibration ? factory_interact_input_suspend() : factory_interact_input_stop();
    if (err != ESP_OK) return false;
    if (mosaico_module_mgr_release(&factory_hw_backend.activity_input_lease) != ESP_OK) return false;
    factory_hw_backend.activity_input_claimed = false;
    factory_hw_backend.activity_input_at = 0;
    return true;
}

void factory_hw_activity_watch_poll(void)
{
    if (!factory_hw_backend.activity_enabled) return;
    const TickType_t now = xTaskGetTickCount();
    if (factory_hw_backend.activity_input_at && (int32_t)(now - factory_hw_backend.activity_input_at) < 0) return;
    factory_hw_backend.activity_input_at = now + pdMS_TO_TICKS(20);
    if (factory_hw_module_state(MOSAICO_MODULE_MGR_SLOT_RIGHT, MOSAICO_BOARD_TYPE_INTERACT) != FACTORY_MODULE_READY) {
        factory_hw_activity_input(NULL);
        (void)factory_hw_activity_release_input(false);
        return;
    }
    if (factory_hw_backend.activity_input_claimed && !factory_hw_backend.activity_input_running &&
            !factory_hw_activity_release_input(false)) return;
    if (!factory_hw_backend.activity_input_claimed) {
        if (factory_hw_backend.activity_input_retry_at && (int32_t)(now - factory_hw_backend.activity_input_retry_at) < 0) return;
        /* Observe only the two shared input pads. Keep EEPROM probing alive;
         * ADC, LEDs and IR remain owned by the active interaction page. */
        const mosaico_module_mgr_claim_config_t config = {
            .expected_type = MOSAICO_BOARD_TYPE_INTERACT, .slot = MOSAICO_MODULE_MGR_SLOT_RIGHT,
            .timeout_ms = 0,
        };
        esp_err_t err = mosaico_module_mgr_claim(&config, &factory_hw_backend.activity_input_lease);
        if (err == ESP_OK) {
            factory_hw_backend.activity_input_claimed = true;
            err = factory_interact_input_start(MOSAICO_MODULE_MGR_SLOT_RIGHT);
        }
        factory_hw_backend.activity_input_error = err;
        if (err != ESP_OK) {
            (void)factory_hw_activity_release_input(false);
            factory_hw_backend.activity_input_retry_at = now + pdMS_TO_TICKS(1000);
            return;
        }
        factory_hw_backend.activity_input_running = true;
    }
    factory_interact_input_state_t input = {0};
    const esp_err_t err = factory_interact_input_poll(&input);
    factory_hw_backend.activity_input_error = err;
    if (err != ESP_OK) {
        factory_hw_activity_input(NULL);
        (void)factory_hw_activity_release_input(false);
        factory_hw_backend.activity_input_retry_at = now + pdMS_TO_TICKS(1000);
        return;
    }
    factory_hw_activity_input(&input);
}

/* One worker owns sensor configuration; UI and RPC readers take snapshots. */
bool factory_hw_magnetic_stop(void)
{
    bool stopped = true;
    for (unsigned i = 0; i < BSP_MAGNETOMETER_NUM; ++i) {
        if (!factory_hw_backend.magnetic_owned[i]) continue;
        struct bmm150_dev *sensor = bsp_magnetometer_get_handle((bsp_magnetometer_t)i);
        if (sensor) {
            struct bmm150_settings settings = {.pwr_mode = BMM150_POWERMODE_SUSPEND};
            if (bmm150_set_op_mode(&settings, sensor) != BMM150_OK) {
                stopped = false;
                continue;
            }
        }
        if (bsp_magnetometer_deinit((bsp_magnetometer_t)i) != ESP_OK) {
            stopped = false;
            continue;
        }
        factory_hw_backend.magnetic_owned[i] = false;
        factory_hw_backend.magnetic_retry_at[i] = 0;
    }
    factory_camera_facing_reset(&factory_hw_backend.camera_facing_filter);
    factory_hw_state_lock();
    factory_hw_backend.magnetic_valid = 0;
    factory_hw_backend.magnetic_valid_axes = 0;
    factory_hw_backend.state.camera_facing = FACTORY_CAMERA_FACING_UNKNOWN;
    factory_hw_state_unlock();
    if (factory_hw_backend.activity_initialized) {
        factory_activity_magnetic(&factory_hw_backend.activity, 0, NULL, (uint32_t)(esp_timer_get_time() / 1000));
        publish_activity();
    }
    factory_hw_backend.magnetic_sample_at = 0;
    return stopped;
}

void factory_hw_magnetic_poll(void)
{
    const TickType_t now = xTaskGetTickCount();
    if (factory_hw_backend.magnetic_sample_at && (int32_t)(now - factory_hw_backend.magnetic_sample_at) < 0) return;
    factory_hw_backend.magnetic_sample_at = now + pdMS_TO_TICKS(100);
    int32_t samples[2][3] = {{0}};
    int errors[2] = {ESP_OK, ESP_OK};
    uint8_t valid = 0;
    uint8_t valid_axes = 0;
    for (unsigned i = 0; i < BSP_MAGNETOMETER_NUM; ++i) {
        if (factory_hw_backend.magnetic_retry_at[i] && (int32_t)(now - factory_hw_backend.magnetic_retry_at[i]) < 0) {
            errors[i] = ESP_ERR_TIMEOUT;
            continue;
        }
        bool init_attempted = false;
        if (!bsp_magnetometer_get_handle((bsp_magnetometer_t)i)) {
            /* A failed init can retain an I2C handle for retryable cleanup. */
            factory_hw_backend.magnetic_owned[i] = true;
            init_attempted = true;
            errors[i] = bsp_magnetometer_init((bsp_magnetometer_t)i);
        }
        struct bmm150_mag_data sample = {0};
        if (errors[i] == ESP_OK) errors[i] = bsp_magnetometer_read((bsp_magnetometer_t)i, &sample);
        if (errors[i] != ESP_OK) {
            factory_hw_backend.magnetic_retry_at[i] = now + pdMS_TO_TICKS(init_attempted ? 1000U : 250U);
            continue;
        }
        if (sample.x == BMM150_OVERFLOW_OUTPUT || sample.y == BMM150_OVERFLOW_OUTPUT || sample.z == BMM150_OVERFLOW_OUTPUT) {
            errors[i] = ESP_ERR_INVALID_RESPONSE;
        }
        samples[i][0] = (int32_t)sample.x;
        samples[i][1] = (int32_t)sample.y;
        samples[i][2] = (int32_t)sample.z;
        for (unsigned axis = 0; axis < 3; ++axis) {
            if (samples[i][axis] != BMM150_OVERFLOW_OUTPUT) valid_axes |= (uint8_t)(1U << (3U * i + axis));
        }
        if (errors[i] == ESP_OK) valid |= (uint8_t)(1U << i);
    }
    const uint32_t now_ms = (uint32_t)(esp_timer_get_time() / 1000);
    const bool camera = factory_hw_backend.state.camera_module == FACTORY_MODULE_READY &&
                        !factory_hw_backend.state.camera_wrong_slot;
    const bool camera_attached = !factory_hw_backend.state.camera_wrong_slot &&
                                 factory_hw_backend.state.camera_module != FACTORY_MODULE_MISSING &&
                                 factory_hw_backend.state.camera_module != FACTORY_MODULE_ERROR;
    const uint8_t effective_axes = camera ? valid_axes : 0U;
    if (factory_hw_backend.activity_initialized && factory_hw_backend.activity_enabled) {
        factory_activity_magnetic(&factory_hw_backend.activity, effective_axes, samples, now_ms);
    }
    const unsigned previous_facing = factory_hw_backend.camera_facing_filter.facing;
    const unsigned facing = factory_camera_facing_update(&factory_hw_backend.camera_facing_filter,
                                                         camera_attached, effective_axes, samples, now_ms);
    if (facing != previous_facing) {
        const bool s1_valid = (effective_axes & FACTORY_CAMERA_FACING_S1_Z_BIT) != 0U;
        const bool s0_valid = (effective_axes & FACTORY_CAMERA_FACING_S0_Z_BIT) != 0U;
        log_camera_facing(facing, s1_valid, s0_valid, samples,
                          factory_hw_backend.camera_facing_filter.median_z_ut);
    }
    factory_hw_state_lock();
    memcpy(factory_hw_backend.magnetic_ut, samples, sizeof(samples));
    memcpy(factory_hw_backend.magnetic_error, errors, sizeof(errors));
    factory_hw_backend.magnetic_valid = valid;
    factory_hw_backend.magnetic_valid_axes = valid_axes;
    factory_hw_backend.state.camera_facing = (uint8_t)facing;
    ++factory_hw_backend.magnetic_sequence;
    factory_hw_state_unlock();
    publish_activity();
}

int factory_hw_magnetic_diagnostics(char *out, size_t capacity)
{
    int32_t samples[2][3];
    int errors[2];
    factory_hw_state_lock();
    memcpy(samples, factory_hw_backend.magnetic_ut, sizeof(samples));
    memcpy(errors, factory_hw_backend.magnetic_error, sizeof(errors));
    const uint32_t sequence = factory_hw_backend.magnetic_sequence;
    const uint8_t valid = factory_hw_backend.magnetic_valid;
    const uint8_t axes = factory_hw_backend.magnetic_valid_axes;
    factory_hw_state_unlock();
    return snprintf(out, capacity,
        "{\"sequence\":%lu,\"valid\":%u,\"axes\":%u,\"ut\":[[%ld,%ld,%ld],[%ld,%ld,%ld]],\"error\":[%d,%d]}",
        (unsigned long)sequence, (unsigned)valid, (unsigned)axes,
        (long)samples[0][0], (long)samples[0][1], (long)samples[0][2],
        (long)samples[1][0], (long)samples[1][1], (long)samples[1][2], errors[0], errors[1]);
}

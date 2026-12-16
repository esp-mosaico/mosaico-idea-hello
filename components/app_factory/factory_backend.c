// SPDX-License-Identifier: Apache-2.0
#include "backend/factory_backend_internal.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "bsp/esp_mosaico.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "factory_diagnostics.h"
#include "factory_motion.h"
#include "factory_power.h"
#include "factory_storage.h"
#include "iris_ota_support.h"


backend_t factory_hw_backend;

void factory_hw_state_lock(void)
{
    xSemaphoreTake(factory_hw_backend.lock, portMAX_DELAY);
}
void factory_hw_state_unlock(void)
{
    xSemaphoreGive(factory_hw_backend.lock);
}

int factory_backend_diagnostics(char *out, size_t capacity)
{
    if (!factory_hw_backend.lock) {
        return -1;
    }
    factory_hw_state_lock();
    int written = factory_format_snapshot(&factory_hw_backend.state, out, capacity);
    const uint32_t frames = factory_hw_backend.camera_frames, received = factory_hw_backend.camera_received;
    const factory_activity_state_t activity = factory_hw_backend.state.activity;
    const unsigned facing = factory_hw_backend.state.camera_facing;
    const unsigned stage = factory_hw_backend.camera_stage;
    factory_hw_state_unlock();
    if (written > 0 && (size_t)written < capacity && out[written - 1] == '}') {
        const int extra = snprintf(out + written - 1, capacity - (size_t)written + 1U,
                                   ",\"focus_draws\":%lu,\"camera_frames\":%lu,\"camera_received\":%lu,\"camera_stage\":%u,"
                                   "\"activity\":{\"keys\":%lu,\"magnetic\":%lu,\"pressed\":%u,\"ready\":%u,\"magnetic_ready\":%u,\"z\":%ld,\"facing\":%u}}",
                                   (unsigned long)factory_focus_draw_count(), (unsigned long)frames,
                                   (unsigned long)received, stage, (unsigned long)activity.key_generation,
                                   (unsigned long)activity.magnetic_generation, (unsigned)activity.pressed,
                                   (unsigned)activity.ready, activity.magnetic_ready ? 1U : 0U,
                                   (long)activity.magnetic_difference_ut[2], facing);
        written = extra < 0 ? -1 : written - 1 + extra;
    }
    return written;
}

int factory_backend_idea_diagnostics(char *out, size_t capacity)
{
    if (!factory_hw_backend.lock) return -1;
    factory_hw_state_lock();
    const factory_idea_state_t state = factory_hw_backend.state.idea;
    const uint32_t elapsed = state.busy ?
        (uint32_t)((xTaskGetTickCount() - factory_hw_backend.idea_admitted_at) * portTICK_PERIOD_MS) : factory_hw_backend.idea_elapsed_ms;
    factory_hw_state_unlock();
    return factory_format_idea_snapshot(&state, elapsed, out, capacity);
}

void factory_hw_set_status(char *dest, size_t size, const char *text)
{
    factory_hw_state_lock();
    snprintf(dest, size, "%s", text);
    factory_hw_state_unlock();
}

void factory_hw_transition_page(factory_page_t page)
{
    if ((page != FACTORY_PAGE_HOME && page != FACTORY_PAGE_CAMERA) || !factory_hw_backend.activity_enabled) {
        if (!factory_hw_activity_release_input(page == FACTORY_PAGE_INTERACT)) return;
    }
    if (page != FACTORY_PAGE_HOME && page != FACTORY_PAGE_CAMERA && page != FACTORY_PAGE_INTERACT &&
            !factory_hw_magnetic_stop()) return;
    if (factory_hw_backend.active_page == FACTORY_PAGE_NAND && factory_storage_close() != ESP_OK) {
        /* SPI3 and DVP compete for the finite GDMA channels. Release the
         * read-only volume before another hardware page can claim DMA. */
        return;
    }
    if (factory_hw_backend.active_page == FACTORY_PAGE_AUDIO) {
        factory_audio_destroy(factory_hw_backend.audio);
        factory_hw_backend.audio = NULL;
        factory_hw_state_lock();
        factory_hw_backend.audio_requested = FACTORY_AUDIO_IDLE;
        factory_hw_backend.audio_cancel_requested = false;
        memset(&factory_hw_backend.state.audio, 0, sizeof(factory_hw_backend.state.audio));
        factory_hw_state_unlock();
    }
    const bool retain_input = page == FACTORY_PAGE_HOME || page == FACTORY_PAGE_CAMERA || page == FACTORY_PAGE_INTERACT;
    if (factory_hw_backend.active_page == FACTORY_PAGE_INTERACT) {
        if (!(retain_input ? factory_hw_interact_suspend() : factory_hw_interact_close())) { return; }
    } else if (!retain_input && factory_interact_input_stop() != ESP_OK) {
        return;
    }
    if (factory_hw_backend.active_page == FACTORY_PAGE_CAMERA && !factory_hw_camera_close(true)) {
        return;
    }
    if (factory_hw_backend.active_page == FACTORY_PAGE_EEPROM) {
        factory_hw_backend.eeprom_ready = false;
        factory_hw_ensure_module_manager();
    }
    if (page == FACTORY_PAGE_EEPROM) {
        factory_hw_backend.eeprom_ready = factory_hw_stop_module_manager();
        if (!factory_hw_backend.eeprom_ready) {
            factory_hw_set_status(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "Module manager busy");
        }
    } else if (page != FACTORY_PAGE_SLEEP) {
        factory_hw_ensure_module_manager();
    }
    if (page == FACTORY_PAGE_SLEEP && !factory_hw_stop_module_manager()) {
        return;
    }
    if (page != FACTORY_PAGE_HOME && page != FACTORY_PAGE_CAMERA && factory_hw_backend.imu_started) {
        if (bsp_imu_stop() != ESP_OK) { return; }
        factory_hw_backend.imu_started = false;
        factory_hw_state_lock();
        factory_hw_backend.state.imu_available = false;
        factory_hw_state_unlock();
    }
    factory_hw_backend.active_page = page;
    if (page == FACTORY_PAGE_AUDIO) {
        factory_hw_backend.audio = factory_audio_create();
        if (!factory_hw_backend.audio) {
            factory_hw_state_lock();
            factory_hw_backend.state.audio.error = FACTORY_AUDIO_MEMORY_ERROR;
            factory_hw_state_unlock();
        }
    }
    if (page == FACTORY_PAGE_CAMERA) {
        factory_hw_backend.camera_retry_at = 0;
        factory_hw_state_lock();
        factory_hw_backend.state.camera_probe_done = false;
        factory_hw_backend.state.camera_i2c_mask = 0;
        factory_hw_backend.state.camera_pin_levels = 0;
        factory_hw_backend.state.camera_probe_error = ESP_OK;
        factory_hw_state_unlock();
    }
    if (page == FACTORY_PAGE_NAND) {
        factory_hw_nand_scan(false);
    }
}

static void save_language(uint32_t arg)
{
    const int err = arg <= FACTORY_LANGUAGE_EN ? factory_locale_save((factory_language_t)arg) : ESP_ERR_INVALID_ARG;
    factory_hw_state_lock();
    if (err == ESP_OK) {
        factory_hw_backend.state.language = (factory_language_t)arg;
        factory_hw_backend.state.language_required = false;
    }
    factory_hw_backend.state.language_error = err;
    factory_hw_backend.state.language_generation++;
    factory_hw_state_unlock();
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "Save language: %s", esp_err_to_name(err));
    }
}

static void handle_command(command_item_t item)
{
    switch (item.command) {
    case FACTORY_CMD_INTERACT_LED: factory_hw_interact_set_led(item.arg); break;
    case FACTORY_CMD_INTERACT_IR: factory_hw_interact_send_ir(); break;
    case FACTORY_CMD_CAMERA_FLASH: factory_hw_camera_toggle_flash(); break;
    case FACTORY_CMD_CAMERA_FLIP:
        factory_hw_camera_toggle_flip();
        break;
    case FACTORY_CMD_CAMERA_MODE:
    case FACTORY_CMD_CAMERA_COLOR:
        if ((item.command == FACTORY_CMD_CAMERA_MODE && item.arg <= FACTORY_VISION_COLOR) ||
                (item.command == FACTORY_CMD_CAMERA_COLOR && item.arg <= FACTORY_VISION_BLUE)) {
            factory_hw_state_lock();
            const bool unchanged = item.command == FACTORY_CMD_CAMERA_MODE ? factory_hw_backend.state.camera_mode == (factory_vision_mode_t)item.arg :
                factory_hw_backend.state.camera_mode == FACTORY_VISION_COLOR && factory_hw_backend.state.camera_color == (factory_vision_color_t)item.arg;
            factory_hw_state_unlock();
            if (unchanged) break;
            factory_hw_camera_vision_close();
            factory_hw_state_lock();
            if (item.command == FACTORY_CMD_CAMERA_MODE) factory_hw_backend.state.camera_mode = (factory_vision_mode_t)item.arg;
            else {
                factory_hw_backend.state.camera_mode = FACTORY_VISION_COLOR;
                factory_hw_backend.state.camera_color = (factory_vision_color_t)item.arg;
            }
            factory_hw_state_unlock();
        }
        break;
    case FACTORY_CMD_CAMERA_PATTERN: factory_hw_camera_debug_command(item.arg); break;
    case FACTORY_CMD_CAMERA_CAPTURE: {
        factory_hw_state_lock();
        const bool available = factory_hw_backend.state.camera_available;
        factory_hw_state_unlock();
        const bool recent = available && factory_hw_backend.camera &&
                            xTaskGetTickCount() - factory_hw_backend.camera_last_frame <= pdMS_TO_TICKS(CAMERA_FRAME_RECENT_MS);
        factory_hw_state_lock();
        factory_hw_backend.state.camera_check_generation++;
        factory_hw_backend.state.camera_check_ok = recent;
        factory_hw_state_unlock();
        factory_hw_set_status(factory_hw_backend.state.camera_status, sizeof(factory_hw_backend.state.camera_status), recent ? "Live frame OK" : "Camera frame unavailable");
        break;
    }
    case FACTORY_CMD_EEPROM_PREV:
    case FACTORY_CMD_EEPROM_NEXT:
    case FACTORY_CMD_EEPROM_SELECT:
    case FACTORY_CMD_EEPROM_SLOT:
        break;
    case FACTORY_CMD_EEPROM_READ: factory_hw_eeprom_operation(false, item.arg); break;
    case FACTORY_CMD_EEPROM_WRITE: factory_hw_eeprom_operation(true, item.arg); break;
    case FACTORY_CMD_NAND_UP: factory_hw_nand_up(); break;
    case FACTORY_CMD_NAND_REFRESH: factory_hw_nand_scan(item.arg != 0U); break;
    case FACTORY_CMD_NAND_SELECT: factory_hw_nand_select(item.arg); break;
    case FACTORY_CMD_NAND_DELETE: break; /* Reserved command; NAND is read-only. */
    case FACTORY_CMD_AUDIO_TONE:
    case FACTORY_CMD_AUDIO_RECORD:
    case FACTORY_CMD_AUDIO_PLAYBACK:
    case FACTORY_CMD_AUDIO_STOP:
        break; /* The worker-owned audio mailbox never enters this queue. */
    case FACTORY_CMD_BRIGHTNESS: factory_power_setting(FACTORY_SETTING_BRIGHTNESS, item.arg); break;
    case FACTORY_CMD_VOLUME: factory_power_setting(FACTORY_SETTING_VOLUME, item.arg); break;
    case FACTORY_CMD_ECO: factory_power_setting(FACTORY_SETTING_ECO, item.arg); break;
    case FACTORY_CMD_AUTO_SLEEP: factory_power_setting(FACTORY_SETTING_AUTO_SLEEP, item.arg); break;
    case FACTORY_CMD_LANGUAGE: save_language(item.arg); break;
    case FACTORY_CMD_WAKE: factory_power_wake((factory_wake_t)item.arg); break;
    case FACTORY_CMD_POWER_PROBE:
        if (!factory_hw_usb_nand_poll(false)) {
            break;
        }
        factory_hw_transition_page(FACTORY_PAGE_SLEEP);
        if (factory_hw_backend.active_page == FACTORY_PAGE_SLEEP) {
            factory_power_probe_run(item.arg);
        }
        factory_hw_transition_page(FACTORY_PAGE_HOME);
        break;
    }
}

static bool command_page(factory_command_t command, factory_page_t *out_page)
{
    switch (command) {
    case FACTORY_CMD_POWER_PROBE:
        *out_page = FACTORY_PAGE_HOME;
        return true;
    case FACTORY_CMD_BRIGHTNESS:
    case FACTORY_CMD_VOLUME:
    case FACTORY_CMD_ECO:
    case FACTORY_CMD_AUTO_SLEEP:
    case FACTORY_CMD_LANGUAGE:
        *out_page = FACTORY_PAGE_SETTINGS;
        return true;
    case FACTORY_CMD_WAKE:
        *out_page = FACTORY_PAGE_SLEEP;
        return true;
    case FACTORY_CMD_AUDIO_TONE:
    case FACTORY_CMD_AUDIO_RECORD:
    case FACTORY_CMD_AUDIO_PLAYBACK:
    case FACTORY_CMD_AUDIO_STOP:
        *out_page = FACTORY_PAGE_AUDIO;
        return true;
    case FACTORY_CMD_INTERACT_LED:
    case FACTORY_CMD_INTERACT_IR:
        *out_page = FACTORY_PAGE_INTERACT;
        return true;
    case FACTORY_CMD_CAMERA_FLASH:
    case FACTORY_CMD_CAMERA_FLIP:
    case FACTORY_CMD_CAMERA_CAPTURE:
    case FACTORY_CMD_CAMERA_PATTERN:
    case FACTORY_CMD_CAMERA_MODE:
    case FACTORY_CMD_CAMERA_COLOR:
        *out_page = FACTORY_PAGE_CAMERA;
        return true;
    case FACTORY_CMD_EEPROM_PREV:
    case FACTORY_CMD_EEPROM_NEXT:
    case FACTORY_CMD_EEPROM_SELECT:
    case FACTORY_CMD_EEPROM_SLOT:
    case FACTORY_CMD_EEPROM_READ:
    case FACTORY_CMD_EEPROM_WRITE:
        *out_page = FACTORY_PAGE_EEPROM;
        return true;
    case FACTORY_CMD_NAND_UP:
    case FACTORY_CMD_NAND_REFRESH:
    case FACTORY_CMD_NAND_SELECT:
        *out_page = FACTORY_PAGE_NAND;
        return true;
    default:
        return false;
    }
}

static int16_t imu_quantize(float value, float scale)
{
    const float scaled = value * scale;
    return (int16_t)(scaled < -32767.0f ? -32767.0f : scaled > 32767.0f ? 32767.0f : scaled);
}

void factory_hw_imu_poll(void)
{
    const TickType_t now = xTaskGetTickCount();
    if ((int32_t)(now - factory_hw_backend.imu_sample_at) < 0) {
        return;
    }
    factory_hw_backend.imu_sample_at = now + pdMS_TO_TICKS(50);
    if (!factory_hw_backend.imu_started && (int32_t)(now - factory_hw_backend.imu_retry_at) < 0) {
        return;
    }
    if (!factory_hw_backend.imu_started) {
        const bsp_imu_config_t config = BSP_IMU_CONFIG_DEFAULT();
        if ((bsp_imu_get_handle() || bsp_imu_init() == ESP_OK) && bsp_imu_start(&config) == ESP_OK) {
            factory_hw_backend.imu_started = true;
        } else {
            (void)bsp_imu_deinit();
            factory_hw_backend.imu_retry_at = now + pdMS_TO_TICKS(2000);
        }
    }
    float x, y, z, gx, gy, gz;
    const bool valid = factory_hw_backend.imu_started && bsp_imu_get_accel(&x, &y, &z) == ESP_OK &&
                       bsp_imu_get_gyro(&gx, &gy, &gz) == ESP_OK && isfinite(x) && isfinite(y) && isfinite(z) &&
                       isfinite(gx) && isfinite(gy) && isfinite(gz);
    factory_hw_state_lock();
    factory_hw_backend.state.imu_checked = true;
    factory_hw_backend.state.imu_available = valid;
    if (valid) {
        factory_hw_backend.state.accel_mg[0] = imu_quantize(x, 1000.0f);
        factory_hw_backend.state.accel_mg[1] = imu_quantize(y, 1000.0f);
        factory_hw_backend.state.accel_mg[2] = imu_quantize(z, 1000.0f);
        factory_hw_backend.state.gyro_dps10[0] = imu_quantize(gx, 10.0f);
        factory_hw_backend.state.gyro_dps10[1] = imu_quantize(gy, 10.0f);
        factory_hw_backend.state.gyro_dps10[2] = imu_quantize(gz, 10.0f);
    }
    factory_hw_state_unlock();
}

static void audio_poll(void)
{
    factory_hw_state_lock();
    const factory_audio_operation_t requested = factory_hw_backend.audio_requested;
    const bool cancel = factory_hw_backend.audio_cancel_requested;
    factory_hw_backend.audio_requested = FACTORY_AUDIO_IDLE;
    factory_hw_backend.audio_cancel_requested = false;
    const bool active = factory_hw_backend.state.page == FACTORY_PAGE_AUDIO;
    factory_hw_state_unlock();
    if (!active) {
        return;
    }
    if (!factory_hw_backend.audio) {
        factory_hw_backend.audio = factory_audio_create();
    }
    if (factory_hw_backend.audio) {
        if (cancel) {
            factory_audio_cancel(factory_hw_backend.audio);
        } else if (requested != FACTORY_AUDIO_IDLE) {
            factory_audio_set_volume(factory_hw_backend.audio, factory_hw_backend.state.system.preferences.volume);
            factory_audio_request(factory_hw_backend.audio, requested);
        }
        factory_audio_tick(factory_hw_backend.audio);
    }
    factory_hw_state_lock();
    if (factory_hw_backend.state.page == FACTORY_PAGE_AUDIO && factory_hw_backend.audio_requested == FACTORY_AUDIO_IDLE) {
        if (factory_hw_backend.audio) {
            factory_hw_backend.state.audio = *factory_audio_state(factory_hw_backend.audio);
        } else {
            factory_hw_backend.state.audio.operation = FACTORY_AUDIO_IDLE;
            factory_hw_backend.state.audio.error = FACTORY_AUDIO_MEMORY_ERROR;
        }
    }
    factory_hw_state_unlock();
}

static void poll_system_state(factory_page_t page)
{
    factory_system_state_t system;
    factory_power_poll(&system, page == FACTORY_PAGE_SLEEP, page == factory_hw_backend.active_page);
    factory_hw_state_lock();
    factory_hw_backend.state.system = system;
    factory_hw_backend.state.keys.ai = system.keys[FACTORY_KEY_AI].down;
    factory_hw_backend.state.keys.boot = system.keys[FACTORY_KEY_BOOT].down;
    factory_hw_state_unlock();
}

static bool worker_wait_for_ui(void)
{
    xSemaphoreTake(factory_hw_backend.ready, portMAX_DELAY);
    factory_hw_state_lock();
    const bool stop = factory_hw_backend.stop;
    factory_hw_state_unlock();
    return !stop;
}

static bool usb_nand_page_allowed(factory_page_t page)
{
    return page == FACTORY_PAGE_HOME || page == FACTORY_PAGE_SETTINGS;
}

bool factory_hw_usb_nand_allowed_now(void)
{
    factory_hw_state_lock();
    const bool allowed = !factory_hw_backend.stop && !factory_hw_backend.idea_requested &&
                         !factory_hw_backend.idea_cleanup_pending &&
                         usb_nand_page_allowed(factory_hw_backend.state.page);
    factory_hw_state_unlock();
    return allowed && usb_nand_page_allowed(factory_hw_backend.active_page);
}

static void worker_release_resources(bool retain_storage)
{
    /* Keep the worker and its queues owned until every peripheral has released
     * its lease. The caller cannot safely report completion on a failed close. */
    factory_hw_state_lock();
    factory_hw_backend.power_ready = false;
    factory_hw_state_unlock();
    while (!factory_hw_activity_release_input(false)) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    while (!factory_hw_magnetic_stop()) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    factory_power_stop();
    if (factory_hw_backend.idea_sleep_lock) {
        while (esp_pm_lock_delete(factory_hw_backend.idea_sleep_lock) != ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(50));
        }
        factory_hw_backend.idea_sleep_lock = NULL;
    }
    factory_audio_destroy(factory_hw_backend.audio);
    factory_hw_backend.audio = NULL;
    /* Deinit also releases a partially created sensor without a public handle. */
    while (bsp_imu_deinit() != ESP_OK) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    while (!factory_hw_interact_close()) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    while (!factory_hw_camera_close(true)) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    if (!retain_storage) {
        while (factory_storage_close() != ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(50));
        }
    }
    while (!factory_hw_stop_module_manager()) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }
}

static void worker(void *arg)
{
    (void)arg;
    /* UI startup never waits for a peripheral. A failed controller can cancel
     * this wait without touching the panel, buses, sensors or user storage. */
    if (!worker_wait_for_ui()) {
        xSemaphoreGive(factory_hw_backend.done);
        vTaskDelete(NULL);
        return;
    }
    const int64_t hardware_started = esp_timer_get_time();
    factory_power_start(factory_hw_backend.ui);
    factory_system_state_t initial_system;
    factory_power_poll(&initial_system, false, true);
    factory_hw_state_lock();
    factory_hw_backend.state.system = initial_system;
    factory_hw_backend.power_ready = true;
    factory_hw_state_unlock();
    factory_hw_ensure_module_manager();
    factory_hw_imu_poll();
    factory_hw_idea_check_startup();
    ESP_LOGI(TAG, "Background hardware ready: %lu ms after visible UI",
             (unsigned long)((esp_timer_get_time() - hardware_started) / 1000));
    while (true) {
        factory_hw_state_lock();
        const bool stop = factory_hw_backend.stop;
        const factory_page_t page = factory_hw_backend.state.page;
        const bool activity = factory_hw_backend.activity_requested;
        const bool saving_idea = factory_hw_backend.idea_requested;
        factory_hw_state_unlock();
        if (stop) {
            break;
        }
        const bool usb_nand_allowed = !saving_idea && !factory_hw_backend.idea_cleanup_pending &&
                                     (page == FACTORY_PAGE_HOME || page == FACTORY_PAGE_SETTINGS) &&
                                     (factory_hw_backend.active_page == FACTORY_PAGE_HOME ||
                                      factory_hw_backend.active_page == FACTORY_PAGE_SETTINGS);
        if (!factory_hw_usb_nand_poll(usb_nand_allowed)) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        if (factory_hw_backend.idea_cleanup_pending) {
            if (factory_storage_close() != ESP_OK) { vTaskDelay(pdMS_TO_TICKS(50)); continue; }
            factory_hw_state_lock();
            factory_hw_backend.idea_cleanup_pending = false;
            factory_hw_state_unlock();
        }
        if (saving_idea) {
            factory_hw_idea_save_worker();
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }
        /* Keep wake input and power telemetry live while a previous page
         * is retrying teardown. Actual sleep waits for page ownership. */
        poll_system_state(page);
        if (!factory_hw_activity_enable(activity && (page == FACTORY_PAGE_HOME || page == FACTORY_PAGE_CAMERA ||
                                                     page == FACTORY_PAGE_INTERACT))) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        if (page != factory_hw_backend.active_page) {
            factory_hw_transition_page(page);
        }
        factory_hw_state_lock();
        factory_hw_backend.state.hardware_page = factory_hw_backend.active_page;
        ++factory_hw_backend.state.hardware_polls;
        factory_hw_state_unlock();
        if (page != FACTORY_PAGE_EEPROM && page != FACTORY_PAGE_SLEEP) {
            factory_hw_ensure_module_manager();
        }
        if (page == factory_hw_backend.active_page && page != FACTORY_PAGE_SLEEP) {
            factory_hw_modules_poll();
        }
        command_item_t item;
        while (xQueueReceive(factory_hw_backend.commands, &item, 0) == pdTRUE) {
            factory_page_t expected;
            if (command_page(item.command, &expected) && expected == page &&
                    (page == factory_hw_backend.active_page || item.command == FACTORY_CMD_WAKE)) {
                handle_command(item);
            }
        }
        if (page != factory_hw_backend.active_page) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        if (factory_hw_backend.activity_enabled && (page == FACTORY_PAGE_HOME || page == FACTORY_PAGE_CAMERA)) {
            factory_hw_activity_watch_poll();
        }
        if (page == FACTORY_PAGE_INTERACT) {
            factory_hw_interact_poll();
        } else if (page == FACTORY_PAGE_CAMERA) {
            factory_hw_imu_poll();
            factory_hw_camera_port_poll();
            /* Sample before blocking camera open/dequeue so transition time
             * does not stack onto the previous magnetic poll interval. */
            if (factory_hw_backend.activity_enabled) factory_hw_magnetic_poll();
            factory_hw_camera_poll();
        } else if (page == FACTORY_PAGE_AUDIO) {
            audio_poll();
        } else if (page == FACTORY_PAGE_HOME) {
            factory_hw_imu_poll();
            factory_hw_camera_port_poll();
        }
        if (factory_hw_backend.activity_enabled) factory_hw_magnetic_poll();
        /* Audio codec I/O paces 20ms chunks with a bounded driver timeout. */
        const bool audio_busy = page == FACTORY_PAGE_AUDIO && factory_hw_backend.audio &&
                                factory_audio_state(factory_hw_backend.audio)->operation != FACTORY_AUDIO_IDLE;
        /* A third preview can be produced while the presenter owns two.
         * Poll active capture at one tick so backpressure adds no extra 20ms. */
        const bool camera_busy = page == FACTORY_PAGE_CAMERA && factory_hw_backend.camera;
        vTaskDelay(audio_busy || camera_busy ? 1 : pdMS_TO_TICKS(20));
    }
    const bool retain_storage = factory_hw_usb_nand_shutdown();
    worker_release_resources(retain_storage);
    xSemaphoreGive(factory_hw_backend.done);
    vTaskDelete(NULL);
}

int factory_backend_start(esp_gsp_handle_t ui)
{
    memset(&factory_hw_backend, 0, sizeof(factory_hw_backend));
    factory_hw_backend.ui = ui;
    factory_hw_backend.active_page = FACTORY_PAGE_HOME;
    factory_hw_backend.state.camera_module = FACTORY_MODULE_RECOGNIZING;
    factory_hw_backend.state.interact_module = FACTORY_MODULE_RECOGNIZING;
    factory_hw_backend.state.selected_file = -1;
    factory_hw_backend.state.language = factory_locale_load(&factory_hw_backend.state.language_required);
    factory_hw_backend.state.system.preferences = factory_power_load_preferences();
    factory_hw_backend.state.system.effective_brightness = factory_effective_brightness(&factory_hw_backend.state.system.preferences, false);
    factory_hw_backend.state.system.settings_saved = true;
    snprintf(factory_hw_backend.state.interact.status, sizeof(factory_hw_backend.state.interact.status), "Connect interaction board");
    snprintf(factory_hw_backend.state.interact.ir_status, sizeof(factory_hw_backend.state.interact.ir_status), "OFF");
    snprintf(factory_hw_backend.state.camera_status, sizeof(factory_hw_backend.state.camera_status), "Connect camera to left slot");
    snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "Ready");
    snprintf(factory_hw_backend.state.eeprom_data, sizeof(factory_hw_backend.state.eeprom_data), "Select Read or Write");
    snprintf(factory_hw_backend.state.nand_path, sizeof(factory_hw_backend.state.nand_path), NAND_ROOT);
    snprintf(factory_hw_backend.state.nand_status, sizeof(factory_hw_backend.state.nand_status), "Not mounted");
    snprintf(factory_hw_backend.state.storage_status, sizeof(factory_hw_backend.state.storage_status), "Not mounted");
    snprintf(factory_hw_backend.state.file_content, sizeof(factory_hw_backend.state.file_content), "Select a file");
    factory_hw_backend.lock = xSemaphoreCreateMutex();
    factory_hw_backend.done = xSemaphoreCreateBinary();
    factory_hw_backend.ready = xSemaphoreCreateBinary();
    factory_hw_backend.commands = xQueueCreate(12, sizeof(command_item_t));
    if (!factory_hw_backend.lock || !factory_hw_backend.done || !factory_hw_backend.ready || !factory_hw_backend.commands || xTaskCreate(worker, "factory_hw", BACKEND_STACK, NULL, 4, &factory_hw_backend.task) != pdPASS) {
        ESP_LOGE(TAG, "Backend allocation failed");
        if (factory_hw_backend.commands) {
            vQueueDelete(factory_hw_backend.commands);
        }
        if (factory_hw_backend.done) {
            vSemaphoreDelete(factory_hw_backend.done);
        }
        if (factory_hw_backend.ready) {
            vSemaphoreDelete(factory_hw_backend.ready);
        }
        if (factory_hw_backend.lock) {
            vSemaphoreDelete(factory_hw_backend.lock);
        }
        memset(&factory_hw_backend, 0, sizeof(factory_hw_backend));
        return -1;
    }
    return 0;
}

void factory_backend_ui_ready(void)
{
    if (factory_hw_backend.ready) {
        factory_hw_state_lock();
        factory_hw_backend.state.ui_ready_ms = (uint32_t)(esp_timer_get_time() / 1000);
        factory_hw_state_unlock();
        xSemaphoreGive(factory_hw_backend.ready);
    }
}

void factory_backend_stop(void)
{
    if (!factory_hw_backend.task) {
        return;
    }
    factory_hw_state_lock();
    factory_hw_backend.stop = true;
    factory_hw_state_unlock();
    /* Also cancel a worker whose controller failed before its first frame. */
    xSemaphoreGive(factory_hw_backend.ready);
    xSemaphoreTake(factory_hw_backend.done, portMAX_DELAY);
    vQueueDelete(factory_hw_backend.commands);
    vSemaphoreDelete(factory_hw_backend.done);
    vSemaphoreDelete(factory_hw_backend.ready);
    vSemaphoreDelete(factory_hw_backend.lock);
    memset(&factory_hw_backend, 0, sizeof(factory_hw_backend));
}

void factory_backend_set_page(factory_page_t page)
{
    if (!factory_hw_backend.lock || (unsigned)page > FACTORY_PAGE_SLEEP) {
        return;
    }
    factory_hw_state_lock();
    if ((factory_hw_backend.state.eeprom_busy || factory_hw_backend.state.idea.busy) && factory_hw_backend.state.page != page) {
        factory_hw_state_unlock();
        return;
    }
    if (page == FACTORY_PAGE_CAMERA && factory_hw_backend.state.page != page) {
        factory_hw_backend.state.camera_mode = FACTORY_VISION_MOTION;
        memset(&factory_hw_backend.state.camera_detection, 0, sizeof(factory_hw_backend.state.camera_detection));
        factory_hw_backend.state.camera_detection_us = 0;
    }
    factory_hw_backend.state.page = page;
    factory_hw_state_unlock();
}

void factory_backend_set_activity_enabled(bool enabled)
{
    if (!factory_hw_backend.lock) return;
    factory_hw_state_lock();
    factory_hw_backend.activity_requested = enabled;
    factory_hw_state_unlock();
}

void factory_backend_command(factory_command_t command, uint32_t arg)
{
    factory_page_t expected_page;
    if (!factory_hw_backend.commands || !command_page(command, &expected_page)) {
        return;
    }
    factory_hw_state_lock();
    if (factory_hw_backend.state.idea.busy || factory_hw_backend.idea_cleanup_pending) { factory_hw_state_unlock(); return; }
    if (factory_hw_backend.state.page != expected_page) {
        factory_hw_file_completion_locked(command, false);
        factory_hw_state_unlock();
        return;
    }
    if (expected_page == FACTORY_PAGE_AUDIO) {
        if (command == FACTORY_CMD_AUDIO_STOP) {
            factory_hw_backend.audio_cancel_requested = true;
        } else if (factory_hw_backend.state.audio.operation == FACTORY_AUDIO_IDLE && !factory_hw_backend.audio_cancel_requested &&
                   (command != FACTORY_CMD_AUDIO_PLAYBACK || factory_hw_backend.state.audio.recorded)) {
            factory_hw_backend.audio_requested = command == FACTORY_CMD_AUDIO_TONE ? FACTORY_AUDIO_TONE :
                                      command == FACTORY_CMD_AUDIO_RECORD ? FACTORY_AUDIO_RECORD : FACTORY_AUDIO_PLAYBACK;
            factory_hw_backend.state.audio.operation = factory_hw_backend.audio_requested;
            factory_hw_backend.state.audio.error = FACTORY_AUDIO_OK;
            factory_hw_backend.state.audio.progress = 0;
        }
        factory_hw_state_unlock();
        return;
    }
    const bool eeprom = expected_page == FACTORY_PAGE_EEPROM;
    if (eeprom && factory_hw_backend.state.eeprom_busy) {
        factory_hw_state_unlock();
        return;
    }
    if (command == FACTORY_CMD_EEPROM_PREV || command == FACTORY_CMD_EEPROM_NEXT || command == FACTORY_CMD_EEPROM_SELECT) {
        size_t selected = arg;
        if (command == FACTORY_CMD_EEPROM_PREV) {
            selected = (factory_hw_backend.state.eeprom_profile + factory_backend_profile_count() - 1U) % factory_backend_profile_count();
        } else if (command == FACTORY_CMD_EEPROM_NEXT) {
            selected = (factory_hw_backend.state.eeprom_profile + 1U) % factory_backend_profile_count();
        }
        const bool valid = selected < factory_backend_profile_count();
        factory_hw_backend.state.eeprom_profile = valid ? selected : FACTORY_EEPROM_PROFILE_COUNT;
        factory_hw_backend.state.eeprom_slot = valid ? factory_eeprom_profile_info(selected)->fixed_slot : FACTORY_EEPROM_SLOT_UNSELECTED;
        factory_hw_backend.state.eeprom_result = valid ? FACTORY_EEPROM_IDLE : FACTORY_EEPROM_ERROR;
        snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "%s", valid ? "Ready" : "Unsupported EEPROM profile");
        factory_hw_backend.state.eeprom_data[0] = '\0';
        factory_hw_state_unlock();
        return;
    }
    if (command == FACTORY_CMD_EEPROM_SLOT) {
        if (factory_eeprom_target_valid(factory_hw_backend.state.eeprom_profile, (factory_eeprom_slot_t)arg)) {
            factory_hw_backend.state.eeprom_slot = (factory_eeprom_slot_t)arg;
            factory_hw_backend.state.eeprom_result = FACTORY_EEPROM_IDLE;
            snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "Ready");
            factory_hw_backend.state.eeprom_data[0] = '\0';
        }
        factory_hw_state_unlock();
        return;
    }
    if (eeprom) {
        const uint32_t target = factory_eeprom_target_token(factory_hw_backend.state.eeprom_profile, factory_hw_backend.state.eeprom_slot);
        if (!factory_eeprom_target_valid(factory_hw_backend.state.eeprom_profile, factory_hw_backend.state.eeprom_slot) ||
                (command == FACTORY_CMD_EEPROM_WRITE && arg != target)) {
            factory_hw_backend.state.eeprom_result = FACTORY_EEPROM_ERROR;
            snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "Review the selected EEPROM target");
            factory_hw_state_unlock();
            return;
        }
        arg = target;
        factory_hw_backend.state.eeprom_busy = true;
        factory_hw_backend.state.eeprom_writing = command == FACTORY_CMD_EEPROM_WRITE;
        factory_hw_backend.state.eeprom_result = FACTORY_EEPROM_BUSY;
        snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "%s",
                 command == FACTORY_CMD_EEPROM_WRITE ? "Writing and verifying" : "Reading EEPROM");
    }
    factory_hw_state_unlock();
    const command_item_t item = {.command = command, .arg = arg};
    if (xQueueSend(factory_hw_backend.commands, &item, 0) != pdTRUE) {
        ESP_LOGW(TAG, "Command queue full: %d", command);
        if (eeprom) {
            factory_hw_state_lock();
            factory_hw_backend.state.eeprom_busy = false;
            factory_hw_backend.state.eeprom_result = FACTORY_EEPROM_ERROR;
            snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "Command queue full");
            factory_hw_state_unlock();
        } else if (command == FACTORY_CMD_NAND_SELECT || command == FACTORY_CMD_NAND_DELETE) {
            factory_hw_set_status(factory_hw_backend.state.nand_status, sizeof(factory_hw_backend.state.nand_status), "Command queue full");
            factory_hw_file_completion(command, false);
        }
    }
}

static esp_err_t request_idea_save(bool format)
{
    if (!factory_hw_backend.lock) return ESP_ERR_INVALID_STATE;
    factory_hw_state_lock();
    if (!factory_hw_backend.state.idea.checked || factory_hw_backend.state.idea.busy || factory_hw_backend.idea_cleanup_pending || factory_hw_backend.state.eeprom_busy ||
        (format && (factory_hw_backend.state.idea.phase != FACTORY_IDEA_FAILED || factory_hw_backend.state.idea.saved || factory_hw_backend.state.idea.copy_saved ||
                    factory_hw_backend.state.idea.error == FACTORY_IDEA_ERR_RECORD)) ||
        factory_hw_backend.state.page == FACTORY_PAGE_KEYS || factory_hw_backend.state.page == FACTORY_PAGE_SLEEP ||
        factory_hw_backend.state.system.sleeping) {
        factory_hw_state_unlock();
        return ESP_ERR_INVALID_STATE;
    }
    factory_hw_backend.idea_requested = true;
    factory_hw_backend.idea_format_requested = format;
    factory_hw_backend.idea_admitted_at = xTaskGetTickCount();
    factory_hw_backend.idea_elapsed_ms = 0;
    factory_hw_backend.state.idea.busy = true;
    factory_hw_backend.state.idea.saved = factory_hw_backend.state.idea.reused = factory_hw_backend.state.idea.copy_saved = false;
    factory_hw_backend.state.idea.phase = format ? FACTORY_IDEA_FORMATTING : FACTORY_IDEA_CHECKING;
    factory_hw_backend.state.idea.error = ESP_OK;
    factory_hw_backend.state.idea.completed = factory_hw_backend.state.idea.total = 0;
    factory_hw_state_unlock();
    return ESP_OK;
}

esp_err_t factory_backend_save_idea(void)
{
    return request_idea_save(false);
}

esp_err_t factory_backend_format_and_save_idea(void)
{
    return request_idea_save(true);
}

void factory_backend_read_keys(factory_key_t out[FACTORY_KEY_COUNT])
{
    factory_hw_state_lock();
    const bool ready = factory_hw_backend.power_ready;
    factory_hw_state_unlock();
    if (ready) factory_power_read_keys(out);
    else memset(out, 0, sizeof(factory_key_t) * FACTORY_KEY_COUNT);
}

void factory_backend_snapshot(factory_snapshot_t *out)
{
    if (!out || !factory_hw_backend.lock) {
        return;
    }
    factory_hw_state_lock();
    *out = factory_hw_backend.state;
    factory_hw_state_unlock();
    /* Key polling remains independent of EEPROM and filesystem operations. */
    factory_backend_read_keys(out->system.keys);
    out->keys.ai = out->system.keys[FACTORY_KEY_AI].down;
    out->keys.boot = out->system.keys[FACTORY_KEY_BOOT].down;
}

int factory_backend_enter_vibe(void)
{
    if (!factory_hw_backend.lock) return ESP_ERR_INVALID_STATE;
    factory_hw_state_lock();
    const bool busy = factory_hw_backend.state.idea.busy || factory_hw_backend.idea_cleanup_pending || factory_hw_backend.state.eeprom_busy;
    factory_hw_state_unlock();
    if (busy || factory_usb_nand_busy()) return ESP_ERR_INVALID_STATE;
    return iris_ota_support_enter_recovery();
}

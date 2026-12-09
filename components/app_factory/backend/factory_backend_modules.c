// SPDX-License-Identifier: Apache-2.0
#include "factory_backend_internal.h"
#include "esp_log.h"


void factory_hw_ensure_module_manager(void)
{
    if (factory_hw_backend.module_mgr_started) {
        return;
    }
    const TickType_t now = xTaskGetTickCount();
    if ((int32_t)(now - factory_hw_backend.module_retry_at) < 0) {
        return;
    }
    const esp_err_t err = mosaico_module_mgr_init(NULL);
    if (err == ESP_OK) {
        factory_hw_backend.module_mgr_started = true;
        factory_hw_backend.module_refresh_at = xTaskGetTickCount() + pdMS_TO_TICKS(1500);
    } else {
        ESP_LOGE(TAG, "Module manager init failed: %s", esp_err_to_name(err));
        factory_hw_backend.module_retry_at = now + pdMS_TO_TICKS(1000);
        factory_hw_state_lock();
        factory_hw_backend.state.camera_module = FACTORY_MODULE_ERROR;
        factory_hw_backend.state.interact_module = FACTORY_MODULE_ERROR;
        factory_hw_state_unlock();
    }
}

bool factory_hw_stop_module_manager(void)
{
    if (!factory_hw_backend.module_mgr_started) {
        return true;
    }
    const esp_err_t err = mosaico_module_mgr_deinit();
    if (err == ESP_OK) {
        factory_hw_backend.module_mgr_started = false;
        /* Modules may move while discovery is stopped; prove the port again. */
        factory_hw_backend.camera_port_candidate = false;
        factory_hw_backend.camera_port_checked = false;
        factory_hw_backend.camera_right_port = false;
    } else {
        ESP_LOGE(TAG, "Module manager stop failed: %s", esp_err_to_name(err));
    }
    return err == ESP_OK;
}

factory_module_state_t factory_hw_module_state(mosaico_module_mgr_slot_t slot, uint8_t expected_type)
{
    mosaico_module_mgr_info_t *info = &factory_hw_backend.module_info;
    const bool interaction = slot == MOSAICO_MODULE_MGR_SLOT_RIGHT && expected_type == MOSAICO_BOARD_TYPE_INTERACT;
    if (!factory_hw_backend.module_mgr_started || mosaico_module_mgr_get_info(slot, info) != ESP_OK) {
        if (interaction) factory_hw_backend.interact_probe_error_pending = false;
        return FACTORY_MODULE_RECOGNIZING;
    }
    if (info->presence == MOSAICO_MODULE_PRESENCE_ABSENT) {
        if (interaction) factory_hw_backend.interact_probe_error_pending = false;
        return FACTORY_MODULE_MISSING;
    }
    if (interaction) {
        const bool input_owned = (factory_hw_backend.activity_enabled && factory_hw_backend.activity_input_claimed &&
                                  factory_hw_backend.activity_input_running) ||
                                 (factory_hw_backend.active_page == FACTORY_PAGE_INTERACT &&
                                  factory_hw_backend.interact_ready && factory_hw_backend.interact);
        /* A single shared-bus timeout must not discard a working input's
         * calibration. Keep its proven lease briefly while probing recovers;
         * sustained errors and identity/ownership changes still close it. */
        if (input_owned && info->last_error == ESP_ERR_TIMEOUT &&
                info->presence == MOSAICO_MODULE_PRESENCE_PRESENT &&
                info->owner_state == MOSAICO_MODULE_OWNER_CLAIMED &&
                info->descriptor_state == MOSAICO_MODULE_DESCRIPTOR_VALID && info->eeprom.board_type == expected_type) {
            const TickType_t now = xTaskGetTickCount();
            if (!factory_hw_backend.interact_probe_error_pending) {
                factory_hw_backend.interact_probe_error_pending = true;
                factory_hw_backend.interact_probe_error_since = now;
            }
            if (now - factory_hw_backend.interact_probe_error_since < pdMS_TO_TICKS(INTERACT_PROBE_GRACE_MS)) {
                return FACTORY_MODULE_READY;
            }
        } else {
            factory_hw_backend.interact_probe_error_pending = false;
        }
    }
    /* A shared-I2C probe failure is not evidence that a running DVP sensor
     * disappeared. Preserve its proven identity and lease while valid frames
     * keep arriving. Definite removal, identity changes and a stalled stream
     * still use the normal error/teardown path. */
    if (info->last_error != ESP_OK && slot == MOSAICO_MODULE_MGR_SLOT_LEFT &&
            expected_type == MOSAICO_BOARD_TYPE_CAMERA && factory_hw_backend.camera &&
            !factory_hw_backend.camera_closing && factory_hw_backend.active_page == FACTORY_PAGE_CAMERA &&
            factory_hw_backend.state.camera_available && info->presence == MOSAICO_MODULE_PRESENCE_PRESENT &&
            info->owner_state == MOSAICO_MODULE_OWNER_CLAIMED &&
            info->descriptor_state == MOSAICO_MODULE_DESCRIPTOR_VALID && info->eeprom.board_type == expected_type &&
            (xTaskGetTickCount() - factory_hw_backend.camera_last_frame) < pdMS_TO_TICKS(CAMERA_STALL_MS)) {
        return FACTORY_MODULE_READY;
    }
    if (info->last_error != ESP_OK) {
        return FACTORY_MODULE_ERROR;
    }
    if (info->presence == MOSAICO_MODULE_PRESENCE_UNKNOWN ||
            info->descriptor_state == MOSAICO_MODULE_DESCRIPTOR_UNKNOWN ||
            info->owner_state == MOSAICO_MODULE_OWNER_RESTORING) {
        return FACTORY_MODULE_RECOGNIZING;
    }
    return info->descriptor_state == MOSAICO_MODULE_DESCRIPTOR_VALID && info->eeprom.board_type == expected_type ?
           FACTORY_MODULE_READY : FACTORY_MODULE_ERROR;
}

void factory_hw_modules_poll(void)
{
    if (!factory_hw_backend.module_mgr_started) {
        return;
    }
    /* A fast unplug/replug can fit entirely inside presence debounce. Refresh
     * the descriptor as well as ACK state so cached types cannot persist. */
    const TickType_t now = xTaskGetTickCount();
    if ((int32_t)(now - factory_hw_backend.module_refresh_at) >= 0) {
        for (unsigned i = 0; i < 2U; ++i) {
            const mosaico_module_mgr_slot_t slot = (mosaico_module_mgr_slot_t)i;
            if (mosaico_module_mgr_get_info(slot, &factory_hw_backend.module_info) == ESP_OK &&
                    (factory_hw_backend.module_info.owner_state == MOSAICO_MODULE_OWNER_FREE ||
                     (i == MOSAICO_MODULE_MGR_SLOT_RIGHT &&
                      (factory_hw_backend.activity_input_claimed || factory_hw_backend.interact)))) {
                (void)mosaico_module_mgr_request_rescan(slot);
            }
        }
        factory_hw_backend.module_refresh_at = now + pdMS_TO_TICKS(1500);
    }
    const factory_module_state_t camera = factory_hw_module_state(MOSAICO_MODULE_MGR_SLOT_LEFT, MOSAICO_BOARD_TYPE_CAMERA);
    const factory_module_state_t interact = factory_hw_module_state(MOSAICO_MODULE_MGR_SLOT_RIGHT, MOSAICO_BOARD_TYPE_INTERACT);
    if (factory_hw_backend.active_page != FACTORY_PAGE_INTERACT &&
            (interact == FACTORY_MODULE_MISSING || interact == FACTORY_MODULE_ERROR)) {
        /* A retained calibration belongs to this physical module only. */
        (void)factory_interact_input_stop();
    }
    const mosaico_module_mgr_info_t *right = &factory_hw_backend.module_info;
    const bool right_camera_descriptor = interact == FACTORY_MODULE_ERROR && right->slot == MOSAICO_MODULE_MGR_SLOT_RIGHT &&
        right->presence == MOSAICO_MODULE_PRESENCE_PRESENT && right->descriptor_state == MOSAICO_MODULE_DESCRIPTOR_VALID &&
        right->eeprom.board_type == MOSAICO_BOARD_TYPE_CAMERA && right->last_error == ESP_OK;
    /* The camera EEPROM answers at the left address from either connector.
     * Keep the last RESET/PWDN proof through descriptor refreshes and drop it
     * only on definite presence changes. */
    const bool right_present = interact != FACTORY_MODULE_MISSING && interact != FACTORY_MODULE_RECOGNIZING;
    if (camera == FACTORY_MODULE_MISSING || right_present) {
        factory_hw_backend.camera_port_checked = false;
        factory_hw_backend.camera_right_port = false;
    }
    factory_hw_backend.camera_port_candidate = (camera == FACTORY_MODULE_READY || camera == FACTORY_MODULE_ERROR) &&
                                    interact == FACTORY_MODULE_MISSING;
    factory_hw_state_lock();
    if (camera == FACTORY_MODULE_READY && factory_hw_backend.state.camera_module == FACTORY_MODULE_MISSING) {
        factory_hw_backend.camera_retry_at = 0;
    }
    factory_hw_backend.state.camera_module = camera;
    factory_hw_backend.state.interact_module = interact;
    factory_hw_backend.state.camera_wrong_slot = right_camera_descriptor || factory_hw_backend.camera_right_port;
    factory_hw_state_unlock();
}

int factory_backend_interact_diagnostics(char *out, size_t capacity)
{
    if (!factory_hw_backend.lock) { return -1; }
    factory_hw_state_lock();
    const int written = factory_interact_input_format(&factory_hw_backend.state.interact.input, out, capacity);
    factory_hw_state_unlock();
    if (written > 0 && (size_t)written < capacity && out[written - 1] == '}') {
        char magnetic[256];
        const int count = factory_hw_magnetic_diagnostics(magnetic, sizeof(magnetic));
        if (count < 0 || (size_t)count >= sizeof(magnetic)) return -1;
        const int extra = snprintf(out + written - 1, capacity - (size_t)written + 1U,
                                   ",\"magnetic\":%s}", magnetic);
        return extra < 0 ? -1 : written - 1 + extra;
    }
    return written;
}

static bool interact_close(bool retain_calibration)
{
    factory_hw_activity_input(NULL);
    factory_hw_backend.interact_ready = false;
    factory_hw_state_lock();
    factory_hw_backend.state.interact_available = false;
    factory_hw_backend.state.interact.key_l = false;
    factory_hw_backend.state.interact.key_r = false;
    factory_hw_backend.state.interact.pir = false;
    factory_hw_backend.state.interact.light = 0;
    factory_hw_backend.state.interact.leds = 0;
    factory_hw_backend.state.interact.input.pressed = 0;
    factory_hw_backend.state.interact.input.grounded = 0;
    factory_hw_backend.state.interact.input.ready = 0;
    factory_hw_state_unlock();
    const esp_err_t input_err = retain_calibration ? factory_interact_input_suspend() : factory_interact_input_stop();
    if (input_err != ESP_OK) {
        ESP_LOGE(TAG, "Input close failed: %s", esp_err_to_name(input_err));
        return false;
    }
    if (!factory_hw_backend.interact) {
        return true;
    }
    const esp_err_t err = mosaico_interact_close(factory_hw_backend.interact);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Interaction close failed: %s", esp_err_to_name(err));
    } else {
        factory_hw_backend.interact = NULL;
        factory_hw_backend.manual_leds = 0;
    }
    return err == ESP_OK;
}

bool factory_hw_interact_close(void)
{
    return interact_close(false);
}

bool factory_hw_interact_suspend(void)
{
    return interact_close(true);
}

static esp_err_t interact_apply_leds(uint8_t pressed)
{
    /* The left pad is LED 5; the right pad is LED 4. Releasing a pad also
     * clears its manual latch so that the corresponding light goes dark. */
    const uint8_t held = ((pressed & 1U) << 5) | ((pressed & 2U) << 3);
    const uint8_t previous = ((factory_hw_backend.state.interact.input.pressed & 1U) << 5) |
                             ((factory_hw_backend.state.interact.input.pressed & 2U) << 3);
    factory_hw_backend.manual_leds &= (uint8_t)~(previous & (uint8_t)~held);
    const uint8_t desired = factory_hw_backend.manual_leds | held;
    if (desired == factory_hw_backend.state.interact.leds) { return ESP_OK; }
    static const mosaico_interact_rgb_t colors[] = {
        {255, 64, 64}, {64, 255, 112}, {64, 128, 255}, {192, 96, 255}, {255, 245, 160}, {255, 245, 160},
    };
    mosaico_interact_rgb_t frame[6] = {0};
    for (unsigned i = 0; i < 6; ++i) {
        if (desired & (1U << i)) { frame[i] = colors[i]; }
    }
    const esp_err_t err = mosaico_interact_led_write(factory_hw_backend.interact, frame, 6);
    if (err != ESP_OK) {
        if (factory_hw_backend.state.interact_error != err) {
            ESP_LOGW(TAG, "Interaction LEDs failed: %s", esp_err_to_name(err));
        }
        return err;
    }
    factory_hw_state_lock();
    factory_hw_backend.state.interact.leds = desired;
    factory_hw_state_unlock();
    return ESP_OK;
}

void factory_hw_interact_poll(void)
{
    if (factory_hw_module_state(MOSAICO_MODULE_MGR_SLOT_RIGHT, MOSAICO_BOARD_TYPE_INTERACT) != FACTORY_MODULE_READY) {
        (void)factory_hw_interact_close();
        factory_hw_state_lock();
        factory_hw_backend.state.interact_error = ESP_OK;
        factory_hw_state_unlock();
        factory_hw_set_status(factory_hw_backend.state.interact.status, sizeof(factory_hw_backend.state.interact.status), "Connect interaction board");
        return;
    }
    if (factory_hw_backend.interact && !factory_hw_backend.interact_ready && !factory_hw_interact_close()) {
        return;
    }
    if (!factory_hw_backend.interact) {
        const TickType_t now = xTaskGetTickCount();
        if ((int32_t)(now - factory_hw_backend.interact_retry_at) < 0) {
            return;
        }
        mosaico_interact_config_t config = MOSAICO_INTERACT_DEFAULT_CONFIG();
        config.slot = MOSAICO_MODULE_MGR_SLOT_RIGHT;
        /* The module retains the lease, LEDs, ADC and PIR. The application
         * adapter exclusively owns Touch/GPIO arbitration on the shared pads. */
        config.button_mode = MOSAICO_INTERACT_BUTTON_MODE_GPIO;
        esp_err_t err = mosaico_interact_open(&config, &factory_hw_backend.interact);
        if (err == ESP_OK) { err = factory_interact_input_start(config.slot); }
        if (err != ESP_OK) {
            ESP_LOGW(TAG, "Interaction unavailable: %s", esp_err_to_name(err));
            factory_hw_state_lock();
            factory_hw_backend.state.interact_error = err;
            factory_hw_state_unlock();
            (void)factory_hw_interact_close();
            factory_hw_backend.interact_retry_at = now + pdMS_TO_TICKS(1000);
            factory_hw_set_status(factory_hw_backend.state.interact.status, sizeof(factory_hw_backend.state.interact.status), "Interaction connection failed");
            return;
        }
        factory_hw_backend.interact_ready = true;
        factory_hw_set_status(factory_hw_backend.state.interact.status, sizeof(factory_hw_backend.state.interact.status), "Interaction board connected");
    }
    mosaico_interact_inputs_t inputs;
    esp_err_t err = mosaico_interact_read_inputs(factory_hw_backend.interact, &inputs);
    factory_interact_input_state_t input_state = {0};
    if (err == ESP_OK) { err = factory_interact_input_poll(&input_state); }
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "Interaction read failed: %s", esp_err_to_name(err));
        factory_hw_state_lock();
        factory_hw_backend.state.interact_available = false;
        factory_hw_backend.state.interact_error = err;
        factory_hw_backend.state.interact.input.error = err;
        factory_hw_state_unlock();
        factory_hw_set_status(factory_hw_backend.state.interact.status, sizeof(factory_hw_backend.state.interact.status), "Sensor read failed");
        (void)factory_hw_interact_close();
        factory_hw_backend.interact_retry_at = xTaskGetTickCount() + pdMS_TO_TICKS(1000);
        return;
    }
    const esp_err_t led_err = interact_apply_leds(input_state.pressed);
    factory_hw_state_lock();
    factory_hw_backend.state.interact_available = true;
    factory_hw_backend.state.interact_error = led_err;
    factory_hw_backend.state.interact.input = input_state;
    factory_hw_backend.state.interact.key_l = (input_state.pressed & 1U) != 0;
    factory_hw_backend.state.interact.key_r = (input_state.pressed & 2U) != 0;
    factory_hw_backend.state.interact.pir = inputs.motion_detected;
    factory_hw_backend.state.interact.light = inputs.light_level;
    factory_hw_state_unlock();
    factory_hw_activity_input(&input_state);
}

void factory_hw_interact_set_led(unsigned index)
{
    if (!factory_hw_backend.interact || index >= 6) {
        return;
    }
    factory_hw_backend.manual_leds ^= (uint8_t)(1U << index);
    const esp_err_t err = interact_apply_leds(factory_hw_backend.state.interact.input.pressed);
    if (err != ESP_OK) {
        factory_hw_backend.manual_leds ^= (uint8_t)(1U << index);
    }
    factory_hw_state_lock();
    factory_hw_backend.state.interact_error = err;
    factory_hw_state_unlock();
}

void factory_hw_interact_send_ir(void)
{
    if (!factory_hw_backend.interact) {
        return;
    }
    const esp_err_t err = mosaico_interact_ir_send_nec(factory_hw_backend.interact, 0x00, 0x10);
    factory_hw_set_status(factory_hw_backend.state.interact.ir_status, sizeof(factory_hw_backend.state.interact.ir_status), err == ESP_OK ? "SENT" : "FAIL");
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "IR send failed: %s", esp_err_to_name(err));
    }
}

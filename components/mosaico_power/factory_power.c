// SPDX-License-Identifier: Apache-2.0
#include "factory_power.h"

#include <string.h>
#include <stdio.h>
#include "bsp/esp_mosaico.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/rtc_io.h"
#include "esp_attr.h"
#include "esp_cache.h"
#include "esp_heap_caps.h"
#include "esp_gsp_esp_lcd.h"
#include "esp_log.h"
#include "esp_pm.h"
#include "esp_private/usb_phy.h"
#include "esp_sleep.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "sdkconfig.h"
#include "tusb.h"

#define WAKE_AI (UINT64_C(1) << BSP_BUTTON_AI_GPIO)
#define WAKE_TOUCH (UINT64_C(1) << BSP_LCD_TOUCH_INT)

static portMUX_TYPE key_lock = portMUX_INITIALIZER_UNLOCKED;
static factory_key_t physical_keys[FACTORY_KEY_COUNT];
static esp_timer_handle_t key_timer;
static bool key_sampling_paused;
static const gpio_num_t wake_pads[] = {BSP_BUTTON_AI_GPIO, BSP_LCD_TOUCH_INT};

static struct {
    factory_system_state_t state;
    factory_usb_state_t usb;
    esp_gsp_handle_t ui;
    esp_gsp_esp_lcd_pause_t *pause;
    i2c_master_dev_handle_t gauge;
    bool wake_enabled;
    bool sleep_request_done;
    bool wake_pads_saved;
    bool usb_phy_suspended;
    bool cpu_retention_ready;
    bool sleep_frame_started;
    gpio_io_config_t wake_pad_config[2];
    uint64_t sleep_output_mask, sleep_output_selected;
    bool dirty;
    int brightness;
    esp_err_t brightness_error;
    uint64_t save_at, power_at, entered_at, redraw_at, pause_after;
    uint64_t slept_us;
} power;

/* A software reset can preserve this checkpoint; EN/power reset may clear it.
 * Record only while caches are enabled. No file or NVS write is involved. */
static RTC_NOINIT_ATTR volatile struct {
    uint32_t magic, stage, entries, check;
} sleep_checkpoint;

static void checkpoint_update(uint32_t stage)
{
    const uint32_t magic = UINT32_C(0x46534C50);
    sleep_checkpoint.magic = magic;
    sleep_checkpoint.stage = stage;
    sleep_checkpoint.entries = power.state.sleep_entries;
    sleep_checkpoint.check = magic ^ stage ^ power.state.sleep_entries;
}

static esp_err_t resume_ui(void);

static struct {
    uint32_t sequence, mode, duration_ms, stage, elapsed_us, causes;
    esp_err_t error;
    uint64_t output_sleep_before, output_sleep_armed;
    uint32_t memory_phase, memory_index, memory_expected, memory_actual;
} sleep_probe;

int factory_power_probe_format(char *out, size_t capacity)
{
    portENTER_CRITICAL(&key_lock);
    const uint32_t sequence = sleep_probe.sequence, mode = sleep_probe.mode;
    const uint32_t duration = sleep_probe.duration_ms;
    const uint32_t stage = sleep_probe.stage, elapsed = sleep_probe.elapsed_us, causes = sleep_probe.causes;
    const esp_err_t error = sleep_probe.error;
    const uint64_t before = sleep_probe.output_sleep_before, armed = sleep_probe.output_sleep_armed;
    const uint32_t phase = sleep_probe.memory_phase, index = sleep_probe.memory_index;
    const uint32_t expected = sleep_probe.memory_expected, actual = sleep_probe.memory_actual;
    portEXIT_CRITICAL(&key_lock);
    return snprintf(out, capacity, "{\"sequence\":%lu,\"mode\":%lu,\"duration_ms\":%lu,\"stage\":%lu,\"elapsed_us\":%lu,\"causes\":%lu,\"error\":%d,\"output_sleep_before\":\"%016llx\",\"output_sleep_armed\":\"%016llx\",\"memory\":[%lu,%lu,%lu,%lu]}",
                    (unsigned long)sequence, (unsigned long)mode, (unsigned long)duration, (unsigned long)stage,
                    (unsigned long)elapsed, (unsigned long)causes, error, (unsigned long long)before, (unsigned long long)armed, (unsigned long)phase, (unsigned long)index, (unsigned long)expected, (unsigned long)actual);
}

static uint64_t now_ms(void)
{
    return (uint64_t)esp_timer_get_time() / 1000U;
}

static void key_poll(void *ctx)
{
    (void)ctx;
    portENTER_CRITICAL(&key_lock);
    if (!key_sampling_paused) {
        const uint64_t now = now_ms();
        factory_key_sample(&physical_keys[FACTORY_KEY_AI], gpio_get_level(BSP_BUTTON_AI_GPIO) == 0, now);
        factory_key_sample(&physical_keys[FACTORY_KEY_BOOT], gpio_get_level(BSP_BUTTON_BOOT_GPIO) == 0, now);
    }
    portEXIT_CRITICAL(&key_lock);
}

static esp_err_t save_wakeup_pads(void)
{
    if (!power.wake_pads_saved) {
        for (unsigned i = 0; i < sizeof(wake_pads) / sizeof(wake_pads[0]); ++i) {
            const esp_err_t err = gpio_get_io_config(wake_pads[i], &power.wake_pad_config[i]);
            if (err != ESP_OK) { return err; }
        }
        power.wake_pads_saved = true;
    }
    return ESP_OK;
}

static esp_err_t restore_wakeup_pads(void)
{
    esp_err_t result = ESP_OK;
    if (power.wake_pads_saved) {
        for (unsigned i = 0; i < sizeof(wake_pads) / sizeof(wake_pads[0]); ++i) {
            const gpio_num_t pin = wake_pads[i];
            const gpio_io_config_t *cfg = &power.wake_pad_config[i];
            const gpio_pull_mode_t pull = cfg->pu ? (cfg->pd ? GPIO_PULLUP_PULLDOWN : GPIO_PULLUP_ONLY) :
                (cfg->pd ? GPIO_PULLDOWN_ONLY : GPIO_FLOATING);
            /* EXT1 leaves the pad in RTC mode even after a rejected sleep.
             * Release HOLD before restoring the digital input and its pulls.
             * Direction/pull setters preserve the touch driver's ISR. */
            esp_err_t err = rtc_gpio_hold_dis(pin);
            if (result == ESP_OK) { result = err; }
            err = rtc_gpio_deinit(pin);
            if (result == ESP_OK) { result = err; }
            err = gpio_set_direction(pin, GPIO_MODE_INPUT);
            if (result == ESP_OK) { result = err; }
            err = gpio_set_pull_mode(pin, pull);
            if (result == ESP_OK) { result = err; }
        }
    }
    return result;
}

/* IDF isolates ordinary GPIOs in light sleep. Keep the panel reset/CS and
 * board rail controls on their active configuration while the MCU clock is
 * gated; otherwise the OLED/touch supply or reset can float and lose state.
 * Preserve each caller's SLP_SEL bit, including on partial setup failure. */
static esp_err_t restore_sleep_outputs(void)
{
    esp_err_t result = ESP_OK;
    for (unsigned pin = 0; pin < 64U; ++pin) {
        const uint64_t bit = UINT64_C(1) << pin;
        if (!(power.sleep_output_mask & bit)) { continue; }
        const esp_err_t err = power.sleep_output_selected & bit ?
            gpio_sleep_sel_en((gpio_num_t)pin) : gpio_sleep_sel_dis((gpio_num_t)pin);
        if (err == ESP_OK) { power.sleep_output_mask &= ~bit; }
        else if (result == ESP_OK) { result = err; }
    }
    if (!power.sleep_output_mask) { power.sleep_output_selected = 0; }
    return result;
}

static esp_err_t prepare_sleep_outputs(void)
{
    if (power.sleep_output_mask) { return ESP_ERR_INVALID_STATE; }
    bsp_board_variant_t variant;
    esp_err_t err = bsp_board_variant_get(&variant);
    if (err != ESP_OK) { return err; }
    const bool v1_0 = variant == BSP_BOARD_VARIANT_V1_0;
    const gpio_num_t pins[] = {BSP_POWER_VCC_3V3_CTRL, BSP_POWER_SWITCH_GPIO,
        v1_0 ? BSP_LCD_RST_V1_0 : BSP_LCD_RST_V1_2, BSP_LCD_CS,
        BSP_POWER_CODEC_3V3_CTRL_V1_0};
    const unsigned count = v1_0 ? 5U : 4U;
    for (unsigned i = 0; i < count; ++i) {
        gpio_io_config_t config;
        err = gpio_get_io_config(pins[i], &config);
        if (err != ESP_OK) { break; }
        const uint64_t bit = UINT64_C(1) << pins[i];
        power.sleep_output_mask |= bit;
        if (config.slp_sel) { power.sleep_output_selected |= bit; }
        err = gpio_sleep_sel_dis(pins[i]);
        if (err != ESP_OK) { break; }
    }
    if (err != ESP_OK) { (void)restore_sleep_outputs(); }
    return err;
}

static esp_err_t prepare_wakeup_pulls(void)
{
    /* EXT1 selects the RTC pad mux. Digital GPIO pull-ups alone do not
     * bias the RTC input; keep both active-low wake inputs high at rest. */
    for (unsigned i = 0; i < sizeof(wake_pads) / sizeof(wake_pads[0]); ++i) {
        esp_err_t err = rtc_gpio_init(wake_pads[i]);
        if (err != ESP_OK) { return err; }
        err = rtc_gpio_set_direction(wake_pads[i], RTC_GPIO_MODE_INPUT_ONLY);
        if (err != ESP_OK) { return err; }
        err = rtc_gpio_pullup_en(wake_pads[i]);
        if (err != ESP_OK) { return err; }
        err = rtc_gpio_pulldown_dis(wake_pads[i]);
        if (err != ESP_OK) { return err; }
    }
    return ESP_OK;
}

void factory_power_read_keys(factory_key_t out[FACTORY_KEY_COUNT])
{
    portENTER_CRITICAL(&key_lock);
    memcpy(out, physical_keys, sizeof(physical_keys));
    portEXIT_CRITICAL(&key_lock);
}

static void save_preferences(void)
{
    if (!power.dirty) {
        return;
    }
    const factory_preferences_t *p = &power.state.preferences;
    const uint32_t packed = 0xF1000000U | (uint32_t)p->eco << 16 | (uint32_t)p->volume << 8 | p->brightness;
    nvs_handle_t handle;
    esp_err_t err = nvs_open_from_partition("sysmeta", "factory_ui", NVS_READWRITE, &handle);
    if (err == ESP_OK) {
        err = nvs_set_u32(handle, "prefs", packed);
        if (err == ESP_OK) {
            err = nvs_set_u32(handle, "auto_sleep_s", p->auto_sleep_seconds);
        }
        if (err == ESP_OK) {
            err = nvs_commit(handle);
        }
        nvs_close(handle);
    }
    power.state.settings_saved = err == ESP_OK;
    power.state.settings_error = err;
    power.dirty = false;
    if (err != ESP_OK) {
        ESP_LOGW("factory_power", "Save preferences: %s", esp_err_to_name(err));
    }
}

static void apply_brightness(void)
{
    const uint8_t brightness = factory_effective_brightness(&power.state.preferences, power.state.sleeping);
    if (power.brightness != brightness) {
        /* Brightness commands share the presenter's SPI device. Retire its
         * in-flight transfers before sending a command from the worker. */
        const bool paused_here = power.pause == NULL;
        esp_err_t err = paused_here ? esp_gsp_esp_lcd_pause(power.ui, 500, &power.pause) : ESP_OK;
        if (err == ESP_OK) {
            err = bsp_display_brightness_set(brightness);
        }
        if (err == ESP_OK) {
            power.brightness = brightness;
            power.state.effective_brightness = brightness;
        }
        if (paused_here && power.pause) {
            const esp_err_t resume_err = resume_ui();
            if (err == ESP_OK) {
                err = resume_err;
            }
        }
        if (err != ESP_OK) {
            power.state.error = err;
            power.brightness_error = err;
        } else if (power.state.error == power.brightness_error) {
            power.state.error = power.brightness_error = ESP_OK;
        }
    }
}

static bool gauge_word(uint8_t reg, uint16_t *word)
{
    uint8_t bytes[2];
    if (!power.gauge || i2c_master_transmit_receive(power.gauge, &reg, 1, bytes, sizeof(bytes), 100) != ESP_OK) {
        return false;
    }
    *word = (uint16_t)bytes[0] | (uint16_t)bytes[1] << 8;
    return true;
}

static bool poll_source(uint64_t now)
{
    if (now < power.power_at) {
        return false;
    }
    power.power_at = now + 200U;
    /* On this board VBUS is forced valid by the USB stack. Unplugging can
     * suspend the bus without clearing mounted, as in Vibe Mode. The gauge
     * still identifies charging power when a connected host suspends. */
    const bool mounted = tud_mounted(), suspended = tud_suspended();
    const bool usb = mounted && !suspended;
    uint16_t voltage = 0, current = 0, flags = 0;
    const bool valid = gauge_word(0x08, &voltage) && gauge_word(0x0A, &flags) && gauge_word(0x0C, &current);
    power.state.battery_flags = flags;
    power.state.battery_mv = (int16_t)voltage;
    power.state.battery_ma = (int16_t)current;
    const factory_power_source_t source = factory_power_classify(usb, valid, flags, (int16_t)voltage, (int16_t)current);
    /* A near-zero discharge reading during sleep is inconclusive. Retain a
     * measured battery source until USB/charging or a gauge fault is observed. */
    if (source != FACTORY_POWER_UNKNOWN || !power.state.sleeping || !valid ||
            power.state.source != FACTORY_POWER_BATTERY || (int16_t)current > 0) {
        power.state.source = source;
    }
    return factory_usb_update(&power.usb, &power.state, mounted, suspended, now);
}

static esp_err_t resume_ui(void)
{
    if (power.pause) {
        checkpoint_update(20);
        const esp_err_t err = esp_gsp_esp_lcd_resume_paused(power.pause, &power.ui);
        checkpoint_update(21);
        if (err == ESP_OK) {
            power.pause = NULL;
            if (power.brightness_error && power.state.error == power.brightness_error) {
                power.state.error = power.brightness_error = ESP_OK;
            }
        } else {
            power.state.error = err;
        }
        return err;
    }
    return ESP_OK;
}

static void set_usb_phy_suspended(bool suspended)
{
    if (power.usb_phy_suspended == suspended) { return; }
    if (suspended) { usb_phy_clear_otg_wakeup_status(); }
    usb_phy_set_otg_suspend_state(suspended);
    if (!suspended) { usb_phy_clear_otg_wakeup_status(); }
    power.usb_phy_suspended = suspended;
}

static void disable_wakeup(void)
{
    const esp_err_t output_err = restore_sleep_outputs();
    if (output_err != ESP_OK) {
        power.state.error = output_err;
        power.state.sleep_error_stage = 15;
    }
    set_usb_phy_suspended(false);
    if (power.wake_enabled) {
        (void)esp_sleep_disable_ext1_wakeup_io(WAKE_AI | WAKE_TOUCH);
        (void)gpio_wakeup_disable(BSP_BUTTON_BOOT_GPIO);
        (void)esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_GPIO);
        (void)esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_TIMER);
        (void)esp_sleep_disable_usb_wakeup();
        power.state.usb_wake_ready = false;
        power.wake_enabled = false;
    }
    const esp_err_t err = restore_wakeup_pads();
    if (err != ESP_OK) {
        power.state.error = err;
        power.state.sleep_error_stage = 8;
    } else {
        power.wake_pads_saved = false;
    }
}

void factory_power_wake(factory_wake_t reason)
{
    if (!power.state.sleeping || (reason != FACTORY_WAKE_AI && reason != FACTORY_WAKE_TOUCH &&
            reason != FACTORY_WAKE_BOOT && reason != FACTORY_WAKE_USB)) {
        return;
    }
    power.state.sleeping = false;
    power.state.elapsed_seconds = (uint32_t)((now_ms() - power.entered_at) / 1000U);
    power.sleep_request_done = true;
    power.state.wake_reason = reason;
    ++power.state.wake_generation;
    disable_wakeup();
    key_poll(NULL);
    portENTER_CRITICAL(&key_lock);
    factory_key_consume(&physical_keys[FACTORY_KEY_AI]);
    factory_key_consume(&physical_keys[FACTORY_KEY_BOOT]);
    memcpy(power.state.keys, physical_keys, sizeof(physical_keys));
    portEXIT_CRITICAL(&key_lock);
    resume_ui();
    apply_brightness();
    ESP_LOGI("factory_power", "Wake source=%u elapsed=%lus light_sleep=%lums entries=%lu",
             (unsigned)reason, (unsigned long)power.state.elapsed_seconds,
             (unsigned long)power.state.light_sleep_ms, (unsigned long)power.state.sleep_entries);
}

factory_preferences_t factory_power_load_preferences(void)
{
    factory_preferences_t preferences = factory_preferences_default();
    nvs_handle_t handle;
    if (nvs_open_from_partition("sysmeta", "factory_ui", NVS_READONLY, &handle) == ESP_OK) {
        uint32_t packed;
        if (nvs_get_u32(handle, "prefs", &packed) == ESP_OK && (packed & 0xFFFE0000U) == 0xF1000000U) {
            const factory_preferences_t saved = {
                .brightness = packed & 255U,
                .volume = (packed >> 8) & 255U,
                .eco = (packed >> 16) & 1U,
                .auto_sleep_seconds = preferences.auto_sleep_seconds,
            };
            if (factory_preferences_valid(&saved)) {
                preferences = saved;
            }
        }
        uint32_t timeout;
        if (nvs_get_u32(handle, "auto_sleep_s", &timeout) == ESP_OK) {
            (void)factory_preferences_set(&preferences, FACTORY_SETTING_AUTO_SLEEP, timeout);
        }
        nvs_close(handle);
    }
    return preferences;
}

void factory_power_start(esp_gsp_handle_t ui)
{
    memset(&power, 0, sizeof(power));
    if (sleep_checkpoint.magic == UINT32_C(0x46534C50) && sleep_checkpoint.check ==
            (sleep_checkpoint.magic ^ sleep_checkpoint.stage ^ sleep_checkpoint.entries)) {
        ESP_LOGI("factory_power", "Previous sleep checkpoint stage=%lu entries=%lu",
                 (unsigned long)sleep_checkpoint.stage, (unsigned long)sleep_checkpoint.entries);
    }
    checkpoint_update(1);
    power.ui = ui;
    power.brightness = -1;
    power.state.preferences = factory_power_load_preferences();
    power.state.settings_saved = true;
    const gpio_config_t keys = {.pin_bit_mask = (UINT64_C(1) << BSP_BUTTON_AI_GPIO) | (UINT64_C(1) << BSP_BUTTON_BOOT_GPIO),
        .mode = GPIO_MODE_INPUT, .pull_up_en = GPIO_PULLUP_ENABLE};
    (void)gpio_config(&keys);
    portENTER_CRITICAL(&key_lock);
    memset(physical_keys, 0, sizeof(physical_keys));
    key_sampling_paused = false;
    portEXIT_CRITICAL(&key_lock);
    const esp_timer_create_args_t timer = {.callback = key_poll, .name = "factory_keys", .skip_unhandled_events = true};
    if (esp_timer_create(&timer, &key_timer) == ESP_OK) {
        if (esp_timer_start_periodic(key_timer, 20000) != ESP_OK) {
            (void)esp_timer_delete(key_timer);
            key_timer = NULL;
        }
    }
    if (bsp_i2c_init() == ESP_OK) {
        const i2c_device_config_t gauge = {.dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = BSP_BATTERY_I2C_ADDR, .scl_speed_hz = 100000};
        (void)i2c_master_bus_add_device(bsp_i2c_get_handle(), &gauge, &power.gauge);
    }
    /* Enabling DFS may retime MSPI. Retire display/PPA DMA first and reuse
     * the same pause for the initial brightness command. */
    const esp_pm_config_t config = {.max_freq_mhz = CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ,
        .min_freq_mhz = 40, .light_sleep_enable = false};
    esp_err_t err = esp_gsp_esp_lcd_pause(power.ui, 500, &power.pause);
    const bool paused = err == ESP_OK;
    if (paused) { err = esp_pm_configure(&config); }
    power.state.dfs_enabled = err == ESP_OK && config.min_freq_mhz < config.max_freq_mhz;
    if (err != ESP_OK) { power.state.error = err; }
    if (paused) { apply_brightness(); }
    if (power.pause) {
        const esp_err_t resume_error = resume_ui();
        if (resume_error != ESP_OK) { power.state.error = resume_error; }
    }
    if (!paused && !power.pause) { apply_brightness(); }
    ESP_LOGI("factory_power", "DFS %d-%d MHz: %s; automatic sleep disabled",
             config.min_freq_mhz, config.max_freq_mhz, esp_err_to_name(err));
}

void factory_power_setting(factory_setting_t setting, uint32_t value)
{
    if (factory_preferences_set(&power.state.preferences, setting, value)) {
        power.dirty = true;
        power.state.settings_saved = false;
        power.state.settings_error = 0;
        power.save_at = now_ms() + 500U;
        apply_brightness();
    }
}

void factory_power_poll(factory_system_state_t *out, bool sleeping, bool resources_ready)
{
    const uint64_t now = now_ms();
    if (power.pause && !power.state.sleeping) {
        resume_ui();
    }
    const bool inserted = poll_source(now);
    if (power.state.sleeping && inserted) {
        factory_power_wake(FACTORY_WAKE_USB);
    }
    if (!key_timer) {
        key_poll(NULL);
    }
    factory_power_read_keys(power.state.keys);
    if (power.dirty && now >= power.save_at) {
        save_preferences();
    }
    if (!sleeping && power.state.sleeping) {
        factory_power_wake(FACTORY_WAKE_AI);
    } else if (sleeping && !power.state.sleeping && !power.sleep_request_done) {
        power.entered_at = now;
        power.redraw_at = now + 1000U;
        power.slept_us = 0;
        power.sleep_frame_started = false;
        power.state.sleeping = true;
        power.state.wake_reason = FACTORY_WAKE_NONE;
        power.state.error = 0;
        power.state.sleep_error_stage = 0;
        power.state.sleep_rejects = 0;
        power.state.ignored_wakes = 0;
        power.state.last_wake_pins = 0;
        power.state.usb_wake_native = false;
        power.state.light_sleep_ms = power.state.elapsed_seconds = power.state.sleep_entries = 0;
        power.state.sleep_mode = FACTORY_SLEEP_PREPARING;
        save_preferences();
        power.state.imu_wake_ready = false;
        apply_brightness();
    }
    if (!sleeping) {
        power.sleep_request_done = false;
    }
    if (power.state.sleeping) {
        power.state.elapsed_seconds = (uint32_t)((now - power.entered_at) / 1000U);
        const bool ai = power.state.keys[FACTORY_KEY_AI].down;
        const bool boot = power.state.keys[FACTORY_KEY_BOOT].down;
        if (now - power.entered_at > 600U && (ai || boot)) {
            factory_power_wake(ai ? FACTORY_WAKE_AI : FACTORY_WAKE_BOOT);
        } else if (!resources_ready) {
            /* A pending peripheral teardown must not block wake input or
             * USB telemetry, and is never permission to suspend the MCU. */
            power.state.sleep_mode = FACTORY_SLEEP_PREPARING;
            set_usb_phy_suspended(false);
            resume_ui();
        } else if (power.state.source != FACTORY_POWER_BATTERY) {
            power.state.sleep_mode = power.state.source == FACTORY_POWER_USB ? FACTORY_SLEEP_USB : FACTORY_SLEEP_UNKNOWN;
            set_usb_phy_suspended(false);
            resume_ui();
        } else if (power.state.error) {
            power.state.sleep_mode = FACTORY_SLEEP_ERROR;
            set_usb_phy_suspended(false);
            resume_ui();
        } else if (now - power.entered_at >= 1500U) {
            const bool first = !power.sleep_frame_started;
            power.state.sleep_mode = power.state.sleep_entries ? FACTORY_SLEEP_LIGHT : FACTORY_SLEEP_PREPARING;
            if (first || now >= power.redraw_at) {
                power.sleep_frame_started = true;
                /* Give the sparse clock one frame every five seconds. The
                 * one-second timer also detects USB insertion and BOOT. */
                resume_ui();
                power.redraw_at = now + 5000U;
                power.pause_after = now + 150U;
            }
            if (now < power.pause_after) {
                *out = power.state;
                return;
            }
            if (!gpio_get_level(BSP_LCD_TOUCH_INT)) {
                /* Leave the touch controller to its GSP owner. A pending
                 * release IRQ must be drained before arming level wake. */
                resume_ui();
                power.pause_after = now + 100U;
                *out = power.state;
                return;
            }
            esp_err_t err = ESP_OK;
            uint8_t stage = 1;
            if (!power.pause) {
                err = esp_gsp_esp_lcd_pause(power.ui, 1500, &power.pause);
            }
            if (err == ESP_OK && !power.wake_enabled) {
                stage = 2;
                err = esp_sleep_disable_usb_wakeup();
                if (err == ESP_OK) {
                    err = esp_sleep_enable_ext1_wakeup_io(WAKE_AI | WAKE_TOUCH, ESP_EXT1_WAKEUP_ANY_LOW);
                }
                if (err == ESP_OK) {
                    stage = 4;
                    err = gpio_wakeup_enable(BSP_BUTTON_BOOT_GPIO, GPIO_INTR_LOW_LEVEL);
                }
                if (err == ESP_OK) {
                    stage = 5;
                    err = esp_sleep_enable_gpio_wakeup();
                }
                /* Also owns partial setup when the second call fails. */
                power.wake_enabled = true;
            }
            /* Battery sleep has no attached USB host session to resume.
             * Keep native USB wake/PHY control out of this path. Cable power
             * or a fresh USB configuration is detected on the 1 s timer. */
            if (err == ESP_OK) {
                stage = 6;
                err = esp_sleep_enable_timer_wakeup(1000000);
            }
            if (err == ESP_OK) {
                stage = 9;
                err = save_wakeup_pads();
            }
#if CONFIG_PM_POWER_DOWN_CPU_IN_LIGHT_SLEEP
            if (err == ESP_OK && !power.cpu_retention_ready) {
                /* esp_pm_configure(auto_sleep=false) frees this context. */
                stage = 12;
                err = esp_sleep_cpu_retention_init();
                power.cpu_retention_ready = err == ESP_OK;
            }
#endif
            if (err == ESP_OK) {
                stage = 14;
                err = prepare_sleep_outputs();
            }
            if (err == ESP_OK) {
                portENTER_CRITICAL(&key_lock);
                key_sampling_paused = true;
                portEXIT_CRITICAL(&key_lock);
                stage = 13;
                err = prepare_wakeup_pulls();
                if (err == ESP_OK) {
                    const int64_t start = esp_timer_get_time();
                    stage = 7;
                    checkpoint_update(10);
                    err = esp_light_sleep_start();
                    checkpoint_update(11);
                    if (err == ESP_OK) {
                        power.state.sleep_mode = FACTORY_SLEEP_LIGHT;
                        power.slept_us += (uint64_t)(esp_timer_get_time() - start);
                        power.state.light_sleep_ms = (uint32_t)(power.slept_us / 1000U);
                        ++power.state.sleep_entries;
                    }
                }
                /* Restore after every return, including timer wakes and
                 * failures, before the independent key sampler can run. */
                const esp_err_t output_err = restore_sleep_outputs();
                if (err == ESP_OK && output_err != ESP_OK) {
                    err = output_err;
                    stage = 15;
                }
                const esp_err_t restore_err = restore_wakeup_pads();
                if (err == ESP_OK && restore_err != ESP_OK) {
                    err = restore_err;
                    stage = 8;
                }
                portENTER_CRITICAL(&key_lock);
                key_sampling_paused = false;
                portEXIT_CRITICAL(&key_lock);
                if (err == ESP_OK) {
                    const uint32_t causes = esp_sleep_get_wakeup_causes();
                    if (causes & (1U << ESP_SLEEP_WAKEUP_USB)) {
                        /* This source is not armed by battery sleep. Let the
                         * measured power/connection poll validate insertion. */
                        ++power.state.ignored_wakes;
                    } else if (causes & (1U << ESP_SLEEP_WAKEUP_EXT1)) {
                        const uint64_t pins = esp_sleep_get_ext1_wakeup_status();
                        power.state.last_wake_pins = (uint8_t)pins;
                        if ((pins & WAKE_AI) && !gpio_get_level(BSP_BUTTON_AI_GPIO)) {
                            factory_power_wake(FACTORY_WAKE_AI);
                        } else {
                            /* A touch IRQ can also mean release or noise.
                             * Resume its GSP owner; only an actual touch
                             * click sends FACTORY_CMD_WAKE. */
                            if (!(pins & WAKE_TOUCH)) { ++power.state.ignored_wakes; }
                            resume_ui();
                            power.pause_after = now_ms() + 200U;
                        }
                    } else if (causes & (1U << ESP_SLEEP_WAKEUP_GPIO)) {
                        factory_power_wake(FACTORY_WAKE_BOOT);
                    } else if (power.state.sleep_entries == 1) {
                        /* Publish the first measured MCU sleep promptly. */
                        resume_ui();
                        power.redraw_at = now_ms() + 5000U;
                        power.pause_after = now_ms() + 150U;
                    }
                }
            }
            if (err == ESP_ERR_SLEEP_REJECT && stage == 7) {
                /* An asserted wake source or a busy peer core is a retry,
                 * not a permanent sleep fault. Let touch/USB drain first. */
                ++power.state.sleep_rejects;
                power.state.sleep_error_stage = 0;
                resume_ui();
                power.pause_after = now_ms() + 150U;
            } else if (err != ESP_OK) {
                power.state.error = err;
                power.state.sleep_error_stage = stage;
                power.state.sleep_mode = FACTORY_SLEEP_ERROR;
                disable_wakeup();
                resume_ui();
                ESP_LOGW("factory_power", "Light sleep stage=%u: %s", (unsigned)stage, esp_err_to_name(err));
            }
        }
    }
    apply_brightness();
    *out = power.state;
}

static esp_err_t memory_copy_mismatch(unsigned phase, unsigned index, unsigned expected, unsigned actual)
{
    portENTER_CRITICAL(&key_lock);
    sleep_probe.memory_phase = phase;
    sleep_probe.memory_index = index;
    sleep_probe.memory_expected = expected;
    sleep_probe.memory_actual = actual;
    portEXIT_CRITICAL(&key_lock);
    return ESP_FAIL;
}

static esp_err_t memory_copy_sync(uint8_t *buffer)
{
    esp_err_t err = esp_cache_msync(buffer, 4096U,
        ESP_CACHE_MSYNC_FLAG_DIR_C2M | ESP_CACHE_MSYNC_FLAG_TYPE_DATA);
    if (err == ESP_OK) {
        err = esp_cache_msync(buffer, 4096U, ESP_CACHE_MSYNC_FLAG_DIR_M2C |
            ESP_CACHE_MSYNC_FLAG_INVALIDATE | ESP_CACHE_MSYNC_FLAG_TYPE_DATA);
    }
    return err;
}

static esp_err_t memory_probe_copy_blocks(uint32_t *buffer, unsigned speed)
{
    /* Both complete cache-line regions belong to the 512 KiB probe buffer.
     * Inspect real PSRAM after writeback, rather than only CPU cache hits. */
    uint8_t *source = (uint8_t *)buffer;
    uint8_t *target = source + 65536U;
    static const uint16_t lengths[] = {65, 127, 128, 129, 255, 256, 257,
        385, 386, 387, 415, 416, 417, 511, 512, 513, 1023, 1024, 2048};
    static const uint8_t offsets[] = {0, 1, 2, 3, 31, 32, 63, 64};
    void *(*volatile copy)(void *, const void *, size_t) = memcpy;
    void *(*volatile move)(void *, const void *, size_t) = memmove;
    for (unsigned i = 0; i < 4096U; ++i) {
        source[i] = (uint8_t)(i * 37U + 11U);
    }
    esp_err_t err = memory_copy_sync(source);
    for (unsigned length = 0; err == ESP_OK && length < sizeof(lengths) / sizeof(lengths[0]); ++length) {
        const unsigned count = lengths[length];
        const unsigned phase = 1000U + speed * 100U + length;
        for (unsigned from = 0; err == ESP_OK && from < sizeof(offsets); ++from) {
            for (unsigned to = 0; err == ESP_OK && to < sizeof(offsets); ++to) {
                const unsigned start = 64U + offsets[to];
                memset(target, 0xA6, 4096U);
                copy(target + start, source + offsets[from], count);
                err = memory_copy_sync(target);
                for (unsigned i = 0; err == ESP_OK && i < start + count + 64U; ++i) {
                    const unsigned expected = i >= start && i < start + count ?
                        (uint8_t)((i - start + offsets[from]) * 37U + 11U) : 0xA6U;
                    const unsigned actual = ((volatile uint8_t *)target)[i];
                    if (actual != expected) {
                        return memory_copy_mismatch(phase, (from << 24) | (to << 20) | i, expected, actual);
                    }
                }
            }
        }
        for (unsigned at = 0; err == ESP_OK && at < sizeof(offsets); ++at) {
            for (unsigned delta = 1; err == ESP_OK && delta <= 3U; ++delta) {
                const unsigned start = 64U + offsets[at];
                for (unsigned i = 0; i < 4096U; ++i) {
                    ((volatile uint8_t *)target)[i] = (uint8_t)(i * 37U + 11U);
                }
                move(target + start + delta, target + start, count);
                err = memory_copy_sync(target);
                for (unsigned i = 0; err == ESP_OK && i < start + delta + count + 64U; ++i) {
                    const unsigned original = i >= start + delta && i < start + delta + count ? i - delta : i;
                    const unsigned expected = (uint8_t)(original * 37U + 11U);
                    const unsigned actual = ((volatile uint8_t *)target)[i];
                    if (actual != expected) {
                        return memory_copy_mismatch(phase + 1000U, (at << 24) | (delta << 20) | i, expected, actual);
                    }
                }
            }
        }
    }
#if CONFIG_IDF_TARGET_ESP32S31
    for (unsigned at = 0; err == ESP_OK && at < sizeof(offsets); ++at) {
        const unsigned start = 64U + offsets[at];
        const uint32_t value = UINT32_C(0x2f041224);
        memset(target, 0xA6, 4096U);
        /* Match the unaligned word operations in the archived GSP code. */
        __asm__ volatile ("sw %0, 0(%1)" :: "r"(value), "r"(target + start) : "memory");
        err = memory_copy_sync(target);
        for (unsigned i = 0; err == ESP_OK && i < start + 68U; ++i) {
            const unsigned expected = i >= start && i < start + sizeof(value) ?
                (value >> (8U * (i - start))) & 255U : 0xA6U;
            const unsigned actual = ((volatile uint8_t *)target)[i];
            if (actual != expected) {
                return memory_copy_mismatch(3000U + speed * 100U + at, i, expected, actual);
            }
        }
        uint32_t loaded;
        __asm__ volatile ("lw %0, 0(%1)" : "=r"(loaded) : "r"(target + start) : "memory");
        if (err == ESP_OK && loaded != value) {
            return memory_copy_mismatch(4000U + speed * 100U + at, start, value, loaded);
        }
    }
#endif
    return err;
}

/* Engineering-only PSRAM/DFS discriminator. It owns all tested memory;
 * no user storage or application object is read or modified. GSP is paused. */
static esp_err_t memory_probe_run(unsigned duration_ms)
{
    const size_t bytes = 512U * 1024U;
    uint32_t *buffer = heap_caps_aligned_alloc(256U, bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!buffer) { return ESP_ERR_NO_MEM; }
    esp_pm_config_t original;
    esp_err_t err = esp_pm_get_configuration(&original);
    if (err != ESP_OK) { heap_caps_free(buffer); return err; }
    uint32_t value = UINT32_C(0x31415926);
    for (size_t i = 0; i < bytes / sizeof(*buffer); ++i) {
        value = value * UINT32_C(1664525) + UINT32_C(1013904223);
        buffer[i] = value;
    }
    err = esp_cache_msync(buffer, bytes, ESP_CACHE_MSYNC_FLAG_DIR_C2M | ESP_CACHE_MSYNC_FLAG_TYPE_DATA);
    const unsigned frequencies[] = {320U, 40U, 80U, 160U};
    for (unsigned phase = 0; err == ESP_OK && phase < 32U; ++phase) {
        portENTER_CRITICAL(&key_lock);
        sleep_probe.memory_phase = phase + 1U;
        portEXIT_CRITICAL(&key_lock);
        const esp_pm_config_t fixed = {.max_freq_mhz = frequencies[phase % 4U],
            .min_freq_mhz = frequencies[phase % 4U], .light_sleep_enable = false};
        err = esp_pm_configure(&fixed);
        if (err != ESP_OK) { break; }
        err = esp_cache_msync(buffer, bytes, ESP_CACHE_MSYNC_FLAG_DIR_M2C |
            ESP_CACHE_MSYNC_FLAG_INVALIDATE | ESP_CACHE_MSYNC_FLAG_TYPE_DATA);
        if (err != ESP_OK) { break; }
        value = UINT32_C(0x31415926);
        for (size_t i = 0; i < bytes / sizeof(*buffer); ++i) {
            value = value * UINT32_C(1664525) + UINT32_C(1013904223);
            const uint32_t actual = ((volatile uint32_t *)buffer)[i];
            if (actual != value) {
                portENTER_CRITICAL(&key_lock);
                sleep_probe.memory_index = (uint32_t)i;
                sleep_probe.memory_expected = value;
                sleep_probe.memory_actual = actual;
                portEXIT_CRITICAL(&key_lock);
                err = ESP_FAIL;
                break;
            }
        }
    }
    /* With an explicit duration, test the same data across a real timer-only
     * sleep too. The default 100 ms request performs only the DFS/copy control. */
    if (err == ESP_OK && duration_ms > 100U) {
        bool domain = false;
        err = esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
        if (err == ESP_OK) {
            err = esp_sleep_pd_config(ESP_PD_DOMAIN_CNNT, ESP_PD_OPTION_ON);
            domain = err == ESP_OK;
        }
        if (err == ESP_OK) {
            const esp_pm_config_t fixed = {.max_freq_mhz = 320, .min_freq_mhz = 320, .light_sleep_enable = false};
            err = esp_pm_configure(&fixed);
        }
        if (err == ESP_OK) { err = prepare_sleep_outputs(); }
        if (err == ESP_OK) { err = esp_sleep_enable_timer_wakeup((uint64_t)duration_ms * 1000U); }
        if (err == ESP_OK) {
            sleep_probe.memory_phase = 40U;
            const int64_t start = esp_timer_get_time();
            err = esp_light_sleep_start();
            sleep_probe.elapsed_us = (uint32_t)(esp_timer_get_time() - start);
            sleep_probe.causes = esp_sleep_get_wakeup_causes();
        }
        const esp_err_t outputs = restore_sleep_outputs();
        if (err == ESP_OK) { err = outputs; }
        (void)esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
        if (domain) { (void)esp_sleep_pd_config(ESP_PD_DOMAIN_CNNT, ESP_PD_OPTION_AUTO); }
        if (err == ESP_OK) {
            sleep_probe.memory_phase = 41U;
            err = esp_cache_msync(buffer, bytes, ESP_CACHE_MSYNC_FLAG_DIR_M2C |
                ESP_CACHE_MSYNC_FLAG_INVALIDATE | ESP_CACHE_MSYNC_FLAG_TYPE_DATA);
            value = UINT32_C(0x31415926);
            for (size_t i = 0; err == ESP_OK && i < bytes / sizeof(*buffer); ++i) {
                value = value * UINT32_C(1664525) + UINT32_C(1013904223);
                const uint32_t actual = ((volatile uint32_t *)buffer)[i];
                if (actual != value) {
                    sleep_probe.memory_index = (uint32_t)i;
                    sleep_probe.memory_expected = value;
                    sleep_probe.memory_actual = actual;
                    err = ESP_FAIL;
                }
            }
        }
    }
    /* Probe ordinary and overlapping byte copies at all pointer alignments.
     * This also distinguishes a bad library copy from PSRAM retention loss. */
    uint8_t source[68];
    for (unsigned i = 0; i < sizeof(source); ++i) { source[i] = (uint8_t)(i * 37U + 11U); }
    for (unsigned speed = 0; err == ESP_OK && speed < 2U; ++speed) {
        const esp_pm_config_t fixed = {.max_freq_mhz = speed ? 320U : 40U,
            .min_freq_mhz = speed ? 320U : 40U, .light_sleep_enable = false};
        err = esp_pm_configure(&fixed);
        sleep_probe.memory_phase = 33U + speed;
        for (unsigned src = 0; err == ESP_OK && src < 4U; ++src) {
            for (unsigned dst = 0; err == ESP_OK && dst < 4U; ++dst) {
                for (unsigned length = 1; err == ESP_OK && length <= 64U; ++length) {
                    uint8_t *bytes_buffer = (uint8_t *)buffer;
                    memset(bytes_buffer, 0xA6, 96U);
                    memcpy(bytes_buffer + 16U + dst, source + src, length);
                    for (unsigned i = 0; i < 96U; ++i) {
                        const uint32_t expected = i >= 16U + dst && i < 16U + dst + length ?
                            source[src + i - 16U - dst] : 0xA6U;
                        if (bytes_buffer[i] != expected) {
                            sleep_probe.memory_index = i;
                            sleep_probe.memory_expected = expected;
                            sleep_probe.memory_actual = bytes_buffer[i];
                            err = ESP_FAIL;
                            break;
                        }
                    }
                }
            }
        }
        for (unsigned offset = 1U; err == ESP_OK && offset <= 3U; ++offset) {
            uint8_t *bytes_buffer = (uint8_t *)buffer;
            for (unsigned i = 0; i < 96U; ++i) { bytes_buffer[i] = (uint8_t)i; }
            memmove(bytes_buffer + offset, bytes_buffer, 64U);
            for (unsigned i = 0; i < 96U; ++i) {
                const uint32_t expected = i >= offset && i < offset + 64U ? i - offset : i;
                if (bytes_buffer[i] != expected) {
                    sleep_probe.memory_index = i;
                    sleep_probe.memory_expected = expected;
                    sleep_probe.memory_actual = bytes_buffer[i];
                    err = ESP_FAIL;
                    break;
                }
            }
        }
        if (err == ESP_OK) { err = memory_probe_copy_blocks(buffer, speed); }
    }
    const esp_err_t restored = esp_pm_configure(&original);
    if (err == ESP_OK) { err = restored; }
    heap_caps_free(buffer);
    return err;
}

/* A real MCU sleep probe, independent of USB dimming and user sleep counters.
 * Modes: timer only, timer+GPIO, timer+USB, or all production wake sources.
 * The caller has stopped module/IMU I/O. Never run from the RPC task. */
void factory_power_probe_run(unsigned request)
{
    const unsigned mode = request & 255U;
    const unsigned duration = request >> 8 ? request >> 8 : 100U;
    portENTER_CRITICAL(&key_lock);
    ++sleep_probe.sequence;
    sleep_probe.mode = mode;
    sleep_probe.duration_ms = duration;
    sleep_probe.stage = 1;
    sleep_probe.elapsed_us = sleep_probe.causes = 0;
    sleep_probe.error = ESP_OK;
    sleep_probe.memory_phase = sleep_probe.memory_index = sleep_probe.memory_expected = sleep_probe.memory_actual = 0;
    portEXIT_CRITICAL(&key_lock);
    esp_err_t err = ESP_OK;
    bool pads = false, domain = false;
    uint32_t elapsed = 0, causes = 0;
    if (mode < 1U || mode > 5U || duration < 10U || duration > 2000U || power.state.sleeping || !power.state.usb_connected ||
            power.wake_enabled || !gpio_get_level(BSP_BUTTON_AI_GPIO) ||
            !gpio_get_level(BSP_BUTTON_BOOT_GPIO) || !gpio_get_level(BSP_LCD_TOUCH_INT)) {
        err = ESP_ERR_INVALID_STATE;
    }
    if (err != ESP_OK) { goto finished; }
    /* Let the RPC acknowledgement leave USB before the controller is paused. */
    if (err == ESP_OK) { vTaskDelay(pdMS_TO_TICKS(500)); }
    if (err == ESP_OK) { err = esp_gsp_esp_lcd_pause(power.ui, 1500, &power.pause); }
    if (mode == 5U) {
        if (err == ESP_OK) { err = memory_probe_run(duration); }
        elapsed = sleep_probe.elapsed_us;
        causes = sleep_probe.causes;
        if (power.pause) {
            const esp_err_t resumed = resume_ui();
            if (err == ESP_OK) { err = resumed; }
        }
        goto finished;
    }
    if (err == ESP_OK) { err = esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL); }
    if (err == ESP_OK) {
        err = esp_sleep_pd_config(ESP_PD_DOMAIN_CNNT, ESP_PD_OPTION_ON);
        domain = err == ESP_OK;
    }
    if (err == ESP_OK) { err = prepare_sleep_outputs(); }
    const uint64_t output_before = power.sleep_output_selected;
    uint64_t output_armed = 0;
    for (unsigned pin = 0; pin < 64U; ++pin) {
        if (!(power.sleep_output_mask & (UINT64_C(1) << pin))) { continue; }
        gpio_io_config_t config;
        if (gpio_get_io_config((gpio_num_t)pin, &config) == ESP_OK && config.slp_sel) {
            output_armed |= UINT64_C(1) << pin;
        }
    }
    portENTER_CRITICAL(&key_lock);
    sleep_probe.output_sleep_before = output_before;
    sleep_probe.output_sleep_armed = output_armed;
    portEXIT_CRITICAL(&key_lock);
    if (err == ESP_OK && (mode == 2U || mode == 4U)) {
        err = save_wakeup_pads();
        if (err == ESP_OK) {
            portENTER_CRITICAL(&key_lock);
            key_sampling_paused = true;
            portEXIT_CRITICAL(&key_lock);
            pads = true;
            err = prepare_wakeup_pulls();
        }
        if (err == ESP_OK) { err = esp_sleep_enable_ext1_wakeup_io(WAKE_AI | WAKE_TOUCH, ESP_EXT1_WAKEUP_ANY_LOW); }
        if (err == ESP_OK) { err = gpio_wakeup_enable(BSP_BUTTON_BOOT_GPIO, GPIO_INTR_LOW_LEVEL); }
        if (err == ESP_OK) { err = esp_sleep_enable_gpio_wakeup(); }
    }
    const bool usb = mode == 3U || mode == 4U;
    if (err == ESP_OK && usb) { err = esp_sleep_enable_usb_wakeup(); }
    if (err == ESP_OK) { err = esp_sleep_enable_timer_wakeup((uint64_t)duration * 1000U); }
    if (err == ESP_OK) {
        portENTER_CRITICAL(&key_lock);
        sleep_probe.stage = 2;
        portEXIT_CRITICAL(&key_lock);
        if (usb) { usb_phy_clear_otg_wakeup_status(); usb_phy_set_otg_suspend_state(true); }
        const int64_t start = esp_timer_get_time();
        err = esp_light_sleep_start();
        elapsed = (uint32_t)(esp_timer_get_time() - start);
        causes = esp_sleep_get_wakeup_causes();
        portENTER_CRITICAL(&key_lock);
        sleep_probe.stage = 4;
        sleep_probe.elapsed_us = elapsed;
        sleep_probe.causes = causes;
        portEXIT_CRITICAL(&key_lock);
        if (usb) { usb_phy_set_otg_suspend_state(false); usb_phy_clear_otg_wakeup_status(); }
    }
    const esp_err_t output_err = restore_sleep_outputs();
    if (err == ESP_OK) { err = output_err; }
    (void)esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
    if (pads) {
        (void)gpio_wakeup_disable(BSP_BUTTON_BOOT_GPIO);
        const esp_err_t restored = restore_wakeup_pads();
        if (err == ESP_OK) { err = restored; }
        if (restored == ESP_OK) { power.wake_pads_saved = false; }
        portENTER_CRITICAL(&key_lock);
        key_sampling_paused = false;
        portEXIT_CRITICAL(&key_lock);
    }
    if (domain) { (void)esp_sleep_pd_config(ESP_PD_DOMAIN_CNNT, ESP_PD_OPTION_AUTO); }
    if (power.pause) {
        portENTER_CRITICAL(&key_lock);
        sleep_probe.stage = 5;
        portEXIT_CRITICAL(&key_lock);
        const esp_err_t resumed = resume_ui();
        if (err == ESP_OK) { err = resumed; }
    }
finished:
    portENTER_CRITICAL(&key_lock);
    sleep_probe.elapsed_us = elapsed;
    sleep_probe.causes = causes;
    sleep_probe.error = err;
    sleep_probe.stage = 3;
    portEXIT_CRITICAL(&key_lock);
    ESP_LOGI("factory_power", "Sleep probe mode=%u duration=%luus causes=%lu error=%s",
             mode, (unsigned long)elapsed, (unsigned long)causes, esp_err_to_name(err));
}

static void stop_retry(esp_err_t error, const char *resource, bool *reported)
{
    if (!*reported) {
        ESP_LOGW("factory_power", "Waiting to release %s: %s", resource, esp_err_to_name(error));
        *reported = true;
    }
    vTaskDelay(pdMS_TO_TICKS(50));
}

void factory_power_stop(void)
{
    bool reported = false;
    esp_err_t err;
    if (key_timer) {
        while ((err = esp_timer_stop(key_timer)) != ESP_OK && err != ESP_ERR_INVALID_STATE) {
            stop_retry(err, "key sampling", &reported);
        }
        while ((err = esp_timer_delete(key_timer)) != ESP_OK) {
            stop_retry(err, "key timer", &reported);
        }
        key_timer = NULL;
    }
    save_preferences();
    reported = false;
    do {
        disable_wakeup();
        if (power.sleep_output_mask || power.wake_pads_saved) {
            stop_retry(power.state.error, "wakeup GPIO", &reported);
        }
    } while (power.sleep_output_mask || power.wake_pads_saved);
    reported = false;
    while ((err = resume_ui()) != ESP_OK) {
        stop_retry(err, "display pause", &reported);
    }
    reported = false;
    if (power.gauge) {
        while ((err = i2c_master_bus_rm_device(power.gauge)) != ESP_OK) {
            stop_retry(err, "battery device", &reported);
        }
        power.gauge = NULL;
    }
#if CONFIG_PM_POWER_DOWN_CPU_IN_LIGHT_SLEEP
    if (power.cpu_retention_ready) { (void)esp_sleep_cpu_retention_deinit(); }
#endif
    memset(&power, 0, sizeof(power));
}

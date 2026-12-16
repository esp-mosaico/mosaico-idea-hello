// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Physical keys reported by the power service. */
typedef enum {
    FACTORY_KEY_AI,
    FACTORY_KEY_BOOT,
    FACTORY_KEY_COUNT,
} factory_key_id_t;

/** Power sources recognized by the USB and battery policy. */
typedef enum {
    FACTORY_POWER_UNKNOWN,
    FACTORY_POWER_USB,
    FACTORY_POWER_BATTERY,
} factory_power_source_t;

/** Reason recorded for an application wake event. */
typedef enum {
    FACTORY_WAKE_NONE,
    FACTORY_WAKE_AI,
    FACTORY_WAKE_TOUCH,
    FACTORY_WAKE_IMU,
    FACTORY_WAKE_BOOT,
    FACTORY_WAKE_USB,
} factory_wake_t;

/** Settings accepted by the preference API. */
typedef enum {
    FACTORY_SETTING_BRIGHTNESS,
    FACTORY_SETTING_VOLUME,
    FACTORY_SETTING_ECO,
    FACTORY_SETTING_AUTO_SLEEP,
} factory_setting_t;

/** Effective sleep policy and transition state. */
typedef enum {
    FACTORY_SLEEP_PREPARING,
    FACTORY_SLEEP_USB,
    FACTORY_SLEEP_LIGHT,
    FACTORY_SLEEP_UNKNOWN,
    FACTORY_SLEEP_ERROR,
} factory_sleep_mode_t;

/** Persisted display, audio, and power preferences. */
typedef struct {
    uint8_t brightness; /**< Normal brightness from 10 to 100 percent. */
    uint8_t volume;     /**< Playback volume from 0 to 100 percent. */
    bool eco;           /**< Apply the eco brightness limit. */
    uint8_t auto_sleep_seconds; /**< Battery-only home timeout. Zero disables it. */
} factory_preferences_t;

/** Debouncer state and event generations for one physical key. */
typedef struct {
    bool raw, down, armed, inhibited;
    uint64_t changed_at, pressed_at;
    uint32_t press_generation, click_generation;
    uint64_t clicked_at;
    uint32_t double_generation;
    bool click_pair;
} factory_key_t;

#define FACTORY_BOOT_DOUBLE_MS 350U /**< Window for combining two BOOT clicks, in milliseconds. */

/** State of the consumer that resolves single and double BOOT clicks. */
typedef struct {
    uint32_t click_generation, double_generation;
    uint64_t deadline;
    bool pending;
} factory_boot_shortcut_t;

/** Shortcut events emitted after BOOT clicks are resolved. */
typedef enum {
    FACTORY_BOOT_NONE,
    FACTORY_BOOT_SINGLE,
    FACTORY_BOOT_DOUBLE,
} factory_boot_event_t;

/**
 * @brief Resolve a BOOT click sequence into a shortcut event.
 * @param[in,out] shortcut Caller-owned resolver state. Zero-initialize on startup.
 * @param[in] key Current debounced BOOT key state.
 * @param[in] now_ms Monotonic time in milliseconds.
 * @param[in] enabled False to consume events and clear a pending single click without firing a shortcut.
 * @return Resolved single or double click, or FACTORY_BOOT_NONE while waiting or disabled.
 */
factory_boot_event_t factory_boot_shortcut(factory_boot_shortcut_t *shortcut, const factory_key_t *key,
                                           uint64_t now_ms, bool enabled);

/** Snapshot of the power service, including input, sleep, and USB status. */
typedef struct {
    factory_preferences_t preferences;
    factory_key_t keys[FACTORY_KEY_COUNT];
    factory_power_source_t source;
    factory_sleep_mode_t sleep_mode;
    factory_wake_t wake_reason;
    uint32_t wake_generation;
    uint32_t elapsed_seconds;
    uint32_t light_sleep_ms;
    uint32_t sleep_entries;
    uint32_t usb_generation;
    uint32_t usb_power_only_generation;
    uint32_t sleep_rejects;
    uint32_t ignored_wakes;
    int error;
    int settings_error;
    uint8_t effective_brightness;
    uint8_t sleep_error_stage;
    uint8_t usb_link;
    uint8_t last_wake_pins;
    uint16_t battery_flags;
    int16_t battery_mv, battery_ma;
    bool dfs_enabled;
    bool sleeping;
    bool imu_wake_ready;
    bool settings_saved;
    bool usb_known;
    bool usb_connected;
    bool usb_power_only;
    bool usb_wake_ready;
    bool usb_wake_native;
} factory_system_state_t;

/** Caller-owned state for detecting USB connection and power-only events. */
typedef struct {
    uint64_t power_only_since;
    bool host_seen, powered, waiting, announced;
} factory_usb_state_t;

/**
 * @brief Update USB status and report a new connection for wake policy.
 * @param[in,out] usb USB history. Zero-initialize at startup.
 * @param[in,out] state Snapshot containing the current power source and the previous USB state.
 * @param[in] mounted USB stack reports a mounted host.
 * @param[in] suspended USB stack reports host suspend.
 * @param[in] now_ms Monotonic time in milliseconds.
 * @return True for a new data connection or external-power insertion, false otherwise.
 */
bool factory_usb_update(factory_usb_state_t *usb, factory_system_state_t *state,
                        bool mounted, bool suspended, uint64_t now_ms);

/**
 * @brief Get the default user preferences.
 * @return 80 percent brightness, full volume, and eco mode disabled.
 */
factory_preferences_t factory_preferences_default(void);

/**
 * @brief Check whether preferences can be accepted from storage.
 * @param[in] preferences Preferences to validate.
 * @return True for a non-null value with brightness and volume in range.
 */
bool factory_preferences_valid(const factory_preferences_t *preferences);

/**
 * @brief Calculate the brightness applied to the panel.
 * @param[in] preferences Valid preferences.
 * @param[in] sleeping Use the sleep-screen brightness.
 * @return Actual brightness in percent after the sleep or eco limit is applied.
 */
uint8_t factory_effective_brightness(const factory_preferences_t *preferences, bool sleeping);

/**
 * @brief Change a preference if the current mode allows it.
 * @param[in,out] preferences Preferences to update.
 * @param[in] setting Setting to change.
 * @param[in] value Brightness from 10 to 100, volume from 0 to 100, or eco mode as zero or one.
 * @return True if accepted, false for invalid inputs or a brightness change while eco mode is active.
 */
bool factory_preferences_set(factory_preferences_t *preferences, factory_setting_t setting, uint32_t value);

/**
 * @brief Classify power using the USB session and a battery gauge sample.
 * @param[in] usb_active True when USB has an active data connection.
 * @param[in] gauge_valid True when flags, voltage, and current are valid.
 * @param[in] flags BQ27220 BatteryStatus flags.
 * @param[in] voltage_mv Battery voltage in millivolts.
 * @param[in] current_ma Battery current in milliamps, positive when charging.
 * @return USB, battery, or unknown when evidence is inconclusive.
 */
factory_power_source_t factory_power_classify(bool usb_active, bool gauge_valid, uint16_t flags,
                                              int16_t voltage_mv, int16_t current_ma);

/**
 * @brief Debounce one physical key and record press and click events.
 * @param[in,out] key Caller-owned state. Zero-initialize before sampling.
 * @param[in] down True when the active-low pin is pressed.
 * @param[in] now_ms Monotonic time in milliseconds.
 */
void factory_key_sample(factory_key_t *key, bool down, uint64_t now_ms);

/**
 * @brief Consume a press used for waking and require release before emitting a click.
 * @param[in,out] key Current debouncer state.
 */
void factory_key_consume(factory_key_t *key);

#ifdef __cplusplus
}
#endif

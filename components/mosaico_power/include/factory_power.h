// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stddef.h>

#include "esp_gsp.h"
#include "factory_system.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Read UI preferences from the initialized NVS partition without starting the power service.
 * @return Saved valid preferences, or default preferences if none can be read.
 */
factory_preferences_t factory_power_load_preferences(void);

/**
 * @brief Start the singleton power service from its owning worker after NVS and GSP are ready.
 * @param[in] ui Borrowed GSP handle, kept valid until factory_power_stop() returns.
 */
void factory_power_start(esp_gsp_handle_t ui);

/** Flush pending preferences and release power resources before stopping GSP. May wait for cleanup. */
void factory_power_stop(void);

/**
 * @brief Advance key, USB, preference, and sleep handling on the owning worker.
 * @param[out] out Required snapshot of the current system state.
 * @param[in] sleeping True when the application requests the sleep screen.
 * @param[in] resources_ready True after the application releases the peripherals that must be idle for sleep.
 */
void factory_power_poll(factory_system_state_t *out, bool sleeping, bool resources_ready);

/**
 * @brief Apply a valid preference on the owning worker and schedule it for persistence.
 * @param[in] setting Preference to change.
 * @param[in] value Percent for brightness or volume, or zero or one for eco mode.
 */
void factory_power_setting(factory_setting_t setting, uint32_t value);

/**
 * @brief Wake the sleeping application from its owning worker.
 * @param[in] reason AI key, touch, BOOT key, or USB insertion.
 */
void factory_power_wake(factory_wake_t reason);

/**
 * @brief Copy the latest debounced key states under the key lock.
 * @param[out] out Caller-provided array of FACTORY_KEY_COUNT elements.
 */
void factory_power_read_keys(factory_key_t out[FACTORY_KEY_COUNT]);

/**
 * @brief Run a bounded engineering sleep diagnostic on the hardware owner.
 * @param[in] mode Diagnostic mode in the low byte. Higher bits optionally encode duration in milliseconds.
 */
void factory_power_probe_run(unsigned mode);

/**
 * @brief Read the latest sleep diagnostic as JSON.
 * @param[out] out Output buffer.
 * @param[in] capacity Output buffer size in bytes, including the terminator.
 * @return Character count excluding the terminator, or a negative formatting error.
 */
int factory_power_probe_format(char *out, size_t capacity);

#ifdef __cplusplus
}
#endif

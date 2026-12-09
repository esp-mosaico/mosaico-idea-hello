// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define FACTORY_INTERACT_CHANNELS 2U    /**< Number of input pads. */
#define FACTORY_INTERACT_FREQUENCIES 3U /**< Number of touch frequencies sampled per pad. */

/** Resolved source for a shared pad. */
typedef enum {
    FACTORY_INTERACT_TOUCH,
    FACTORY_INTERACT_KEY,
} factory_interact_source_t;

/** Raw hardware snapshot, indexed by pad and then by frequency. */
typedef struct {
    uint32_t raw[2][3];
    uint32_t sequence[2];
    uint32_t age_ms[2];
    uint8_t grounded; /**< Bit mask of pads sampled low as GPIO inputs. */
} factory_interact_sample_t;

/** Debounced input snapshot and lifetime counters for one active session. */
typedef struct {
    uint32_t raw[2][3], baseline[2][3];
    uint32_t sequence[2], age_ms[2];
    uint32_t presses[2], releases[2], key_presses[2], touch_presses[2];
    uint8_t source[2]; /**< Resolved source per pad. */
    uint8_t pressed;   /**< Bit mask of pressed pads. */
    uint8_t grounded;  /**< Bit mask of pads sampled low. */
    uint8_t ready;     /**< Bit mask of confirmed mechanical keys or calibrated touch pads. */
    int error;
} factory_interact_input_state_t;

/** Caller-owned input filter state. Zero-initialize before the first sample. */
typedef struct {
    factory_interact_input_state_t state;
    struct {
        uint32_t sequence, rearm_at;
        uint8_t warmup, key_count, touch_count;
        bool key_down, touch_down, key_candidate, touch_candidate, rearming;
    } channel[2];
} factory_interact_input_t;

/**
 * @brief Update touch baselines and key state from one hardware sample.
 * @param[in,out] input Caller-owned filter. Serialize all updates to the instance.
 * @param[in] sample Raw readings and per-pad sample ages.
 * @param[in] now_ms Monotonic time in milliseconds.
 */
void factory_interact_input_update(factory_interact_input_t *input,
                                   const factory_interact_sample_t *sample, uint32_t now_ms);

/**
 * @brief Format an input snapshot as diagnostic JSON.
 * @param[in] state Snapshot to format.
 * @param[out] out Output buffer.
 * @param[in] capacity Output buffer size in bytes, including the terminator.
 * @return Character count excluding the terminator, or a negative formatting error.
 *         A count at or above capacity indicates truncation.
 */
int factory_interact_input_format(const factory_interact_input_state_t *state, char *out, size_t capacity);

/**
 * @brief Start the hardware adapter or resume it on the same module and slot.
 *
 * Call from the owning worker while holding the module in GPIO mode. The adapter owns both shared pads.
 * A partial start can retain resources. Call factory_interact_input_stop() before releasing the lease.
 *
 * @param[in] slot BSP_SUBBOARD_SLOT_LEFT (0) or BSP_SUBBOARD_SLOT_RIGHT (1).
 * @return ESP_OK, ESP_ERR_INVALID_ARG for an invalid slot, or another ESP-IDF state or driver error.
 */
int factory_interact_input_start(int slot);

/**
 * @brief Sample the active adapter from the owning worker and update its filter.
 * @param[out] out Filtered input after sampling. Use it when the function returns ESP_OK.
 * @return ESP_OK, ESP_ERR_INVALID_STATE when inactive or out is NULL, or a driver error.
 */
int factory_interact_input_poll(factory_interact_input_state_t *out);

/**
 * @brief Release the GPIOs and discard the adapter configuration and calibration.
 * @return ESP_OK once released, or a driver error. Retain the lease and retry after an error.
 */
int factory_interact_input_stop(void);

/**
 * @brief Release runtime hardware and GPIOs while retaining successful hardware calibration.
 *
 * Resume on the same module and slot. Start resets software baselines and press state. Call
 * factory_interact_input_stop() after module removal or replacement, before handing Touch to another owner,
 * and at shutdown.
 *
 * @return ESP_OK on success, or a driver error with ownership retained for retry.
 */
int factory_interact_input_suspend(void);

#ifdef __cplusplus
}
#endif

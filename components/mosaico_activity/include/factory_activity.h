// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Thresholds for comparing compensated readings from the two magnetometers. */
typedef struct {
    uint16_t magnetic_delta_ut;  /**< Minimum difference from the established baseline, in microtesla. */
    uint16_t magnetic_noise_ut;  /**< Accepted variation while a candidate reading is stable, in microtesla. */
    uint16_t baseline_ms;        /**< Stable time required to establish a reference. */
    uint16_t confirm_ms;         /**< Stable time required to accept a new magnetic event. */
    uint16_t cooldown_ms;        /**< Interval after key or magnetic activity before accepting magnetic events. */
    uint16_t max_sample_gap_ms;  /**< Maximum time between samples before re-establishing the baseline. */
    uint8_t magnetic_axes;       /**< Axis mask with X=1, Y=2 and Z=4. Sensor 1 minus sensor 0. */
} factory_activity_config_t;

/** Filtered readiness and event generations for a consumer to poll. */
typedef struct {
    uint32_t key_generation;
    uint32_t magnetic_generation;
    uint8_t pressed;
    uint8_t ready;
    bool magnetic_ready;
    int32_t magnetic_difference_ut[3]; /**< Confirmed reference, sensor 1 minus sensor 0 in microtesla. */
} factory_activity_state_t;

/** Caller-owned filter state. Serialize access to each instance. */
typedef struct {
    factory_activity_config_t config;
    factory_activity_state_t state;
    int32_t baseline[3], candidate[3];
    uint32_t stable_at, candidate_at, sample_at, key_at, magnetic_at;
    uint8_t armed_keys, previous_pressed;
    bool primed, candidate_valid, sample_seen, key_seen, magnetic_seen;
} factory_activity_t;

/**
 * @brief Initialize an allocation-free activity filter.
 * @param[out] activity Caller-owned instance to initialize.
 * @param[in] config Filter thresholds copied into the instance.
 * @return True on success, false for invalid arguments or thresholds.
 */
bool factory_activity_init(factory_activity_t *activity, const factory_activity_config_t *config);

/**
 * @brief Reset baselines and held-input arming while retaining event generations.
 * @param[in,out] activity Initialized filter.
 */
void factory_activity_reset(factory_activity_t *activity);

/**
 * @brief Update two debounced inputs. A contact held at startup or recovery must first be released.
 * @param[in,out] activity Initialized filter.
 * @param[in] ready Mask of available inputs in bits 0 and 1.
 * @param[in] pressed Mask of pressed inputs in bits 0 and 1.
 * @param[in] now_ms Monotonic time in milliseconds.
 */
void factory_activity_keys(factory_activity_t *activity, uint8_t ready, uint8_t pressed, uint32_t now_ms);

/**
 * @brief Update the filter with compensated magnetic samples.
 * @param[in,out] activity Initialized filter.
 * @param[in] valid_axes Mask containing X, Y, Z for sensor 0, then X, Y, Z for sensor 1. Clear saturated axes.
 * @param[in] ut Samples in microtesla indexed by sensor and axis, or NULL for an unavailable sample.
 * @param[in] now_ms Monotonic time in milliseconds.
 */
void factory_activity_magnetic(factory_activity_t *activity, uint8_t valid_axes,
                               const int32_t ut[2][3], uint32_t now_ms);

/**
 * @brief Read the current activity state without copying it.
 * @param[in] activity Initialized filter.
 * @return Borrowed state updated by subsequent calls, or NULL when activity is NULL.
 */
const factory_activity_state_t *factory_activity_state(const factory_activity_t *activity);

#ifdef __cplusplus
}
#endif

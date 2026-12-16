// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "factory_activity.h"

enum { FACTORY_CAMERA_FACING_UNKNOWN, FACTORY_CAMERA_FACING_FRONT, FACTORY_CAMERA_FACING_REAR };

/* Product calibration: sensor-1 minus sensor-0 Z, in microtesla. */
#define FACTORY_CAMERA_FACING_FRONT_UT 320
#define FACTORY_CAMERA_FACING_REAR_UT 280
#define FACTORY_CAMERA_FACING_Z_MASK ((uint8_t)((1U << 2) | (1U << 5)))
#define FACTORY_CAMERA_FACING_CONFIRM_SAMPLES 2U
#define FACTORY_CAMERA_FACING_WINDOW_GAP_MS 1500U
#define FACTORY_CAMERA_FACING_HOLD_MS 2500U

typedef struct {
    int32_t window[3];
    uint8_t count;
    uint8_t index;
    uint8_t facing;
    uint8_t candidate;
    uint8_t streak;
    bool has_valid;
    uint32_t last_valid_ms;
    int32_t median_z_ut;
} factory_camera_facing_filter_t;

static inline unsigned factory_camera_facing_from_z(int32_t z)
{
    return z >= FACTORY_CAMERA_FACING_FRONT_UT ? FACTORY_CAMERA_FACING_FRONT :
           z <= FACTORY_CAMERA_FACING_REAR_UT ? FACTORY_CAMERA_FACING_REAR : FACTORY_CAMERA_FACING_UNKNOWN;
}

static inline int32_t factory_camera_facing_median3(int32_t a, int32_t b, int32_t c)
{
    if (a > b) { const int32_t t = a; a = b; b = t; }
    if (b > c) { b = c; }
    return a > b ? a : b;
}

static inline void factory_camera_facing_reset(factory_camera_facing_filter_t *filter)
{
    if (filter) { memset(filter, 0, sizeof(*filter)); }
}

/* Classify facing independently of the fold-event jump detector so transitions
 * settle via a 3-sample median plus hysteresis without stalling in [12, 80) uT
 * or flashing unknown across brief camera-open/I2C gaps. */
static inline unsigned factory_camera_facing_update(factory_camera_facing_filter_t *filter,
                                                    bool camera_attached, uint8_t valid_axes,
                                                    const int32_t ut[2][3], uint32_t now_ms)
{
    if (!filter) { return FACTORY_CAMERA_FACING_UNKNOWN; }
    if (!camera_attached) {
        factory_camera_facing_reset(filter);
        return FACTORY_CAMERA_FACING_UNKNOWN;
    }
    const bool z_valid = ut && (valid_axes & FACTORY_CAMERA_FACING_Z_MASK) == FACTORY_CAMERA_FACING_Z_MASK &&
                         ut[0][2] >= -32767 && ut[0][2] <= 32767 &&
                         ut[1][2] >= -32767 && ut[1][2] <= 32767;
    const bool expired = !filter->has_valid ||
                         (uint32_t)(now_ms - filter->last_valid_ms) >= FACTORY_CAMERA_FACING_HOLD_MS;
    if (!z_valid) {
        filter->count = 0U;
        filter->index = 0U;
        filter->candidate = FACTORY_CAMERA_FACING_UNKNOWN;
        filter->streak = 0U;
        if (expired) {
            filter->facing = FACTORY_CAMERA_FACING_UNKNOWN;
            filter->has_valid = false;
        }
        return filter->facing;
    }
    if (!filter->has_valid || (uint32_t)(now_ms - filter->last_valid_ms) > FACTORY_CAMERA_FACING_WINDOW_GAP_MS) {
        filter->count = 0U;
        filter->index = 0U;
        filter->candidate = FACTORY_CAMERA_FACING_UNKNOWN;
        filter->streak = 0U;
        if (expired) { filter->facing = FACTORY_CAMERA_FACING_UNKNOWN; }
    }
    const int32_t dz = ut[1][2] - ut[0][2];
    filter->window[filter->index] = dz;
    filter->index = (uint8_t)((filter->index + 1U) % 3U);
    if (filter->count < 3U) { ++filter->count; }
    const int32_t med = filter->count == 1U ? filter->window[0] :
                        filter->count == 2U ? (int32_t)(((int64_t)filter->window[0] + filter->window[1]) / 2) :
                        factory_camera_facing_median3(filter->window[0], filter->window[1], filter->window[2]);
    filter->median_z_ut = med;
    filter->last_valid_ms = now_ms;
    filter->has_valid = true;
    const unsigned instant = factory_camera_facing_from_z(dz);
    const unsigned raw = instant == factory_camera_facing_from_z(med) ? instant : FACTORY_CAMERA_FACING_UNKNOWN;
    if (raw == FACTORY_CAMERA_FACING_UNKNOWN || raw == filter->facing) {
        filter->candidate = FACTORY_CAMERA_FACING_UNKNOWN;
        filter->streak = 0U;
    } else if (raw == filter->candidate) {
        if (++filter->streak >= FACTORY_CAMERA_FACING_CONFIRM_SAMPLES) {
            filter->facing = (uint8_t)raw;
            filter->candidate = FACTORY_CAMERA_FACING_UNKNOWN;
            filter->streak = 0U;
        }
    } else {
        filter->candidate = (uint8_t)raw;
        filter->streak = 1U;
    }
    return filter->facing;
}

static inline unsigned factory_camera_facing(const factory_activity_state_t *activity)
{
    if (!activity || !activity->magnetic_ready) { return FACTORY_CAMERA_FACING_UNKNOWN; }
    return factory_camera_facing_from_z(activity->magnetic_difference_ut[2]);
}

/* A temporary unknown orientation retains the last confirmed preview mapping.
 * The existing mirror button toggles relative to the automatic front mirror. */
static inline bool factory_camera_preview_flip_for(unsigned facing, bool manual_flip, bool *front)
{
    if (facing == FACTORY_CAMERA_FACING_FRONT || facing == FACTORY_CAMERA_FACING_REAR) {
        *front = facing == FACTORY_CAMERA_FACING_FRONT;
    }
    return *front != manual_flip;
}

static inline bool factory_camera_preview_flip(const factory_activity_state_t *activity,
                                               bool manual_flip, bool *front)
{
    return factory_camera_preview_flip_for(factory_camera_facing(activity), manual_flip, front);
}

// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "factory_activity.h"

enum { FACTORY_CAMERA_FACING_UNKNOWN, FACTORY_CAMERA_FACING_FRONT, FACTORY_CAMERA_FACING_REAR };

/* Product calibration: stable sensor-1 minus sensor-0 Z, in microtesla. */
static inline unsigned factory_camera_facing(const factory_activity_state_t *activity)
{
    if (!activity->magnetic_ready) return FACTORY_CAMERA_FACING_UNKNOWN;
    const int32_t z = activity->magnetic_difference_ut[2];
    return z >= 320 ? FACTORY_CAMERA_FACING_FRONT :
           z <= 280 ? FACTORY_CAMERA_FACING_REAR : FACTORY_CAMERA_FACING_UNKNOWN;
}

/* A temporary unknown orientation retains the last confirmed preview mapping.
 * The existing mirror button toggles relative to the automatic front mirror. */
static inline bool factory_camera_preview_flip(const factory_activity_state_t *activity,
                                               bool manual_flip, bool *front)
{
    const unsigned facing = factory_camera_facing(activity);
    if (facing) *front = facing == FACTORY_CAMERA_FACING_FRONT;
    return *front != manual_flip;
}

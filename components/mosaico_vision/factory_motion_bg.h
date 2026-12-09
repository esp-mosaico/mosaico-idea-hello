// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stdint.h>

enum { FACTORY_MOTION_W = 96, FACTORY_MOTION_H = 64, FACTORY_MOTION_N = FACTORY_MOTION_W * FACTORY_MOTION_H };
typedef struct {
    uint16_t mean[3]; /* RGB means in Q8.8. */
    uint16_t variance, weight; /* Variance is Q8.8; weights sum to 65535. */
} factory_motion_gaussian_t;
typedef struct {
    factory_motion_gaussian_t models[FACTORY_MOTION_N][3];
    uint16_t queue[FACTORY_MOTION_N];
    uint8_t previous[FACTORY_MOTION_N][3];
    uint8_t gray[FACTORY_MOTION_N], prev_gray[FACTORY_MOTION_N];
    uint8_t flags[FACTORY_MOTION_N], mask[FACTORY_MOTION_N], current[FACTORY_MOTION_N], activity[FACTORY_MOTION_N];
    bool initialized, camera_moving;
    int8_t remainder_x, remainder_y;
    uint16_t noise_variance, activity_threshold;
    uint8_t observations;
} factory_motion_bg_t;

/* A bounded, integer RGB Gaussian mixture. No allocation or model files.
 * The first call seeds the model and returns false; later calls write flags. */
bool factory_motion_bg_update(factory_motion_bg_t *state, const uint16_t *pixels, unsigned width, unsigned height);

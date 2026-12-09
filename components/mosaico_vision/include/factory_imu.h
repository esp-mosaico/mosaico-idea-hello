// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Filter and neutral pose for the screen tilt indicator. */
typedef struct {
    bool initialized;
    bool centered;
    uint64_t timestamp_ms;
    float sensor_pitch, sensor_roll;
    float zero_pitch, zero_roll;
} factory_imu_t;

/** Motion and settling state for the camera. */
typedef struct {
    bool initialized, moving, settling;
    int16_t accel_mg[3];
    uint32_t moving_until_ms, settling_until_ms;
} factory_camera_motion_t;

/**
 * @brief Classify current camera motion from cached sensor samples.
 * @param[in,out] motion Caller-owned filter state. Zero-initialize before use.
 * @param[in] available True when the sensor samples are valid.
 * @param[in] accel_mg Acceleration in milligravity, in X, Y, Z order.
 * @param[in] gyro_dps10 Angular velocity in tenths of a degree per second, in X, Y, Z order.
 * @param[in] now_ms Monotonic time in milliseconds.
 * @return 0 for still or unavailable, 1 for handheld movement, or 2 for rapid movement or settling.
 */
unsigned factory_imu_camera_motion(factory_camera_motion_t *motion, bool available,
                                   const int16_t accel_mg[3], const int16_t gyro_dps10[3], uint32_t now_ms);

/**
 * @brief Map cached motion samples to the screen tilt indicator. Performs no sensor I/O.
 * @param[in,out] imu Caller-owned filter and neutral pose. Zero-initialize before use.
 * @param[in] accel_mg Acceleration in milligravity, in X, Y, Z order.
 * @param[in] gyro_dps10 Angular velocity in tenths of a degree per second, in X, Y, Z order.
 * @param[in] now_ms Monotonic time in milliseconds.
 * @param[out] x Horizontal position in pixels relative to the indicator area.
 * @param[out] y Vertical position in pixels relative to the indicator area.
 */
void factory_imu_update(factory_imu_t *imu, const int16_t accel_mg[3],
                        const int16_t gyro_dps10[3], uint64_t now_ms,
                        int16_t *x, int16_t *y);

#ifdef __cplusplus
}
#endif

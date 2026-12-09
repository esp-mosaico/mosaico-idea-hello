// SPDX-License-Identifier: Apache-2.0
#include "factory_imu.h"
#include <math.h>

unsigned factory_imu_camera_motion(factory_camera_motion_t *s, bool available,
                                   const int16_t accel[3], const int16_t gyro[3], uint32_t now)
{
    if (!s || !available || !accel || !gyro) {
        if (s) s->initialized = s->moving = s->settling = false;
        return 0;
    }
    int spin = 0, change = 0;
    for (unsigned i = 0; i < 3; ++i) {
        int g = gyro[i]; if (g < 0) g = -g; if (g > spin) spin = g;
        int d = accel[i] - s->accel_mg[i]; if (d < 0) d = -d;
        if (s->initialized && d > change) change = d;
        s->accel_mg[i] = accel[i];
    }
    s->initialized = true;
    if (spin >= 12 || change >= 35) { s->moving = true; s->moving_until_ms = now + 220U; }
    if (spin >= 120 || change >= 180) { s->settling = true; s->settling_until_ms = now + 180U; }
    if (s->moving && (int32_t)(now - s->moving_until_ms) >= 0) s->moving = false;
    if (s->settling && (int32_t)(now - s->settling_until_ms) >= 0) s->settling = false;
    return s->settling ? 2U : s->moving ? 1U : 0U;
}

static float wrap(float angle)
{
    while (angle > 180.0f) {
        angle -= 360.0f;
    }
    while (angle < -180.0f) {
        angle += 360.0f;
    }
    return angle;
}

void factory_imu_update(factory_imu_t *imu, const int16_t a[3], const int16_t g[3],
                        uint64_t now_ms, int16_t *x, int16_t *y)
{
    const float ax = a[0], ay = a[1], az = a[2];
    const float pitch = atan2f(-ax, sqrtf(ay * ay + az * az)) * 57.2957795f;
    const float roll = atan2f(ay, az) * 57.2957795f;
    const float dt = (float)(now_ms - imu->timestamp_ms) * 0.001f;
    if (!imu->initialized || dt <= 0.0f || dt > 0.25f) {
        imu->sensor_pitch = pitch;
        imu->sensor_roll = roll;
        imu->initialized = true;
    } else {
        /* Same sensor/screen transform as framework-claw's sensor_service.
         * A time-based weight preserves its 0.96-at-20ms response at our rate. */
        const float alpha = 0.5f / (0.5f + dt);
        const float predicted_roll = imu->sensor_roll + (float)g[0] * 0.1f * dt;
        imu->sensor_roll = wrap(predicted_roll + (1.0f - alpha) * wrap(roll - predicted_roll));
        imu->sensor_pitch = alpha * (imu->sensor_pitch + (float)g[1] * 0.1f * dt) + (1.0f - alpha) * pitch;
    }
    imu->timestamp_ms = now_ms;
    const float screen_pitch = imu->sensor_roll;
    const float screen_roll = -imu->sensor_pitch;
    if (!imu->centered) {
        /* Center the first valid pose, including upright handheld use. */
        imu->zero_pitch = screen_pitch;
        imu->zero_roll = screen_roll;
        imu->centered = true;
    }
    /* Roll toward the lowered screen edge; keep sensor/filter axes unchanged. */
    float dx = wrap(screen_roll - imu->zero_roll) * 0.5f;
    float dy = -wrap(screen_pitch - imu->zero_pitch) * 0.5f;
    const float length = sqrtf(dx * dx + dy * dy);
    if (length > 17.0f) {
        dx *= 17.0f / length;
        dy *= 17.0f / length;
    }
    *x = (int16_t)(19 + (int32_t)(dx + (dx >= 0 ? 0.5f : -0.5f)));
    *y = (int16_t)(19 + (int32_t)(dy + (dy >= 0 ? 0.5f : -0.5f)));
}

// SPDX-License-Identifier: Apache-2.0
#include "factory_activity.h"
#include <stddef.h>
#include <string.h>

static uint64_t distance_squared(const int32_t a[3], const int32_t b[3], uint8_t axes)
{
    uint64_t sum = 0;
    for (unsigned i = 0; i < 3; ++i) {
        if (axes & (1U << i)) {
            const int64_t delta = (int64_t)a[i] - b[i];
            sum += (uint64_t)(delta * delta);
        }
    }
    return sum;
}

bool factory_activity_init(factory_activity_t *activity, const factory_activity_config_t *config)
{
    if (!activity || !config || !config->magnetic_axes || (config->magnetic_axes & ~7U) ||
            !config->magnetic_noise_ut || config->magnetic_noise_ut >= config->magnetic_delta_ut ||
            !config->baseline_ms || !config->confirm_ms || !config->cooldown_ms ||
            config->max_sample_gap_ms < config->confirm_ms) return false;
    const factory_activity_config_t selected = *config;
    memset(activity, 0, sizeof(*activity));
    activity->config = selected;
    return true;
}

void factory_activity_reset(factory_activity_t *activity)
{
    if (!activity) return;
    const factory_activity_config_t config = activity->config;
    const uint32_t keys = activity->state.key_generation;
    const uint32_t magnetic = activity->state.magnetic_generation;
    memset(activity, 0, sizeof(*activity));
    activity->config = config;
    activity->state.key_generation = keys;
    activity->state.magnetic_generation = magnetic;
}

void factory_activity_keys(factory_activity_t *activity, uint8_t ready, uint8_t pressed, uint32_t now)
{
    if (!activity) return;
    ready &= 3U;
    pressed &= ready;
    activity->armed_keys &= ready;
    activity->armed_keys |= ready & (uint8_t)~pressed;
    const uint8_t rising = pressed & activity->armed_keys & (uint8_t)~activity->previous_pressed;
    if (rising) ++activity->state.key_generation;
    if (pressed) {
        activity->key_seen = true;
        activity->key_at = now;
    }
    activity->previous_pressed = pressed;
    activity->state.pressed = pressed;
    activity->state.ready = ready;
}

void factory_activity_magnetic(factory_activity_t *activity, uint8_t valid_axes, const int32_t ut[2][3], uint32_t now)
{
    if (!activity) return;
    const factory_activity_config_t *config = &activity->config;
    const uint8_t required = config->magnetic_axes | (uint8_t)(config->magnetic_axes << 3);
    bool valid = ut && (valid_axes & required) == required;
    int32_t vector[3] = {0};
    if (valid) {
        for (unsigned i = 0; i < 3; ++i) {
            if (!(config->magnetic_axes & (1U << i))) continue;
            if (ut[0][i] < -32767 || ut[0][i] > 32767 || ut[1][i] < -32767 || ut[1][i] > 32767) {
                valid = false;
                break;
            }
            vector[i] = ut[1][i] - ut[0][i];
        }
    }
    if (!valid || (activity->sample_seen && now - activity->sample_at > config->max_sample_gap_ms)) {
        activity->primed = activity->candidate_valid = activity->state.magnetic_ready = false;
    }
    activity->sample_at = now;
    activity->sample_seen = true;
    if (!valid) return;
    const bool key_priority = activity->state.pressed ||
        (activity->key_seen && now - activity->key_at < config->cooldown_ms);
    const bool cooling = activity->magnetic_seen && now - activity->magnetic_at < config->cooldown_ms;
    if (!activity->primed || key_priority || cooling) {
        memcpy(activity->baseline, vector, sizeof(vector));
        activity->stable_at = now;
        activity->primed = true;
        activity->candidate_valid = false;
        return;
    }
    const uint64_t noise = (uint64_t)config->magnetic_noise_ut * config->magnetic_noise_ut;
    const uint64_t delta = (uint64_t)config->magnetic_delta_ut * config->magnetic_delta_ut;
    const uint64_t distance = distance_squared(vector, activity->baseline, config->magnetic_axes);
    if (!activity->state.magnetic_ready) {
        if (distance > noise) {
            memcpy(activity->baseline, vector, sizeof(vector));
            activity->stable_at = now;
        } else if (now - activity->stable_at >= config->baseline_ms) {
            activity->state.magnetic_ready = true;
            memcpy(activity->state.magnetic_difference_ut, activity->baseline, sizeof(activity->baseline));
        }
        return;
    }
    if (distance < delta) {
        activity->candidate_valid = false;
        /* Follow small sensor drift, without following a slow physical fold. */
        if (distance <= noise) {
            for (unsigned i = 0; i < 3; ++i) activity->baseline[i] += (vector[i] - activity->baseline[i]) / 8;
            if (now - activity->stable_at >= config->baseline_ms)
                memcpy(activity->state.magnetic_difference_ut, activity->baseline, sizeof(activity->baseline));
        }
        return;
    }
    if (!activity->candidate_valid || distance_squared(vector, activity->candidate, config->magnetic_axes) > noise) {
        memcpy(activity->candidate, vector, sizeof(vector));
        activity->candidate_at = now;
        activity->candidate_valid = true;
        return;
    }
    if (now - activity->candidate_at < config->confirm_ms) return;
    memcpy(activity->baseline, activity->candidate, sizeof(activity->baseline));
    memcpy(activity->state.magnetic_difference_ut, activity->baseline, sizeof(activity->baseline));
    activity->candidate_valid = false;
    activity->magnetic_seen = true;
    activity->magnetic_at = now;
    ++activity->state.magnetic_generation;
}

const factory_activity_state_t *factory_activity_state(const factory_activity_t *activity)
{
    return activity ? &activity->state : NULL;
}

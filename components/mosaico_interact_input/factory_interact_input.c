// SPDX-License-Identifier: Apache-2.0
#include "factory_interact_input.h"
#include <stdio.h>
#include <string.h>

static bool debounce(bool candidate, bool *previous, uint8_t *count)
{
    if (candidate != *previous) {
        *previous = candidate;
        *count = 1;
    } else if (*count < 2U) {
        ++*count;
    }
    return *count >= 2U;
}

void factory_interact_input_update(factory_interact_input_t *input,
                                  const factory_interact_sample_t *sample, uint32_t now_ms)
{
    factory_interact_input_state_t *s = &input->state;
    memcpy(s->raw, sample->raw, sizeof(s->raw));
    memcpy(s->sequence, sample->sequence, sizeof(s->sequence));
    memcpy(s->age_ms, sample->age_ms, sizeof(s->age_ms));
    s->grounded = sample->grounded;
    for (unsigned i = 0; i < 2U; ++i) {
        const unsigned bit = 1U << i;
        const bool old_pressed = (s->pressed & bit) != 0;
        const bool grounded = (sample->grounded & bit) != 0;
        if (debounce(grounded, &input->channel[i].key_candidate, &input->channel[i].key_count) &&
                grounded != input->channel[i].key_down) {
            input->channel[i].key_down = grounded;
            if (grounded) {
                s->source[i] = FACTORY_INTERACT_KEY;
                ++s->key_presses[i];
            } else {
                /* Released and removed switches are electrically identical.
                 * Resume listening after contact bounce, rather than latch a
                 * guessed presence bit. Only a real touch changes the source. */
                input->channel[i].rearm_at = now_ms + 200U;
                input->channel[i].rearming = true;
            }
        }
        if (grounded || input->channel[i].key_down) {
            input->channel[i].warmup = 0;
            input->channel[i].touch_down = false;
            input->channel[i].touch_count = 0;
            input->channel[i].touch_candidate = false;
            /* Readiness describes a valid input, not just a touch baseline.
             * Keep a previously ready channel through key debounce; a key
             * held at startup becomes ready only with its confirmed press. */
            if (input->channel[i].key_down) { s->ready |= (uint8_t)bit; }
        } else if (sample->age_ms[i] > 100U) {
            /* Repeated cached samples must never sustain a phantom touch. */
            input->channel[i].touch_down = false;
            input->channel[i].warmup = 0;
            s->ready &= (uint8_t)~bit;
        } else if ((!input->channel[i].rearming || (int32_t)(now_ms - input->channel[i].rearm_at) >= 0) &&
                   sample->sequence[i] != input->channel[i].sequence) {
            input->channel[i].rearming = false;
            input->channel[i].sequence = sample->sequence[i];
            bool valid = true;
            for (unsigned f = 0; f < 3U; ++f) {
                valid &= sample->raw[i][f] > 0U && sample->raw[i][f] < 1000000U;
            }
            if (!valid) {
                input->channel[i].touch_down = false;
                input->channel[i].warmup = 0;
                s->ready &= (uint8_t)~bit;
            } else if (input->channel[i].warmup < 4U) {
                for (unsigned f = 0; f < 3U; ++f) {
                    const unsigned n = input->channel[i].warmup;
                    s->baseline[i][f] = n ? (s->baseline[i][f] * n + sample->raw[i][f]) / (n + 1U) : sample->raw[i][f];
                }
                if (++input->channel[i].warmup == 4U) { s->ready |= (uint8_t)bit; }
            } else {
                unsigned votes = 0;
                for (unsigned f = 0; f < 3U; ++f) {
                    const uint32_t base = s->baseline[i][f];
                    uint32_t threshold = base / 12U;
                    if (threshold < 250U) { threshold = 250U; }
                    if (input->channel[i].touch_down) { threshold /= 2U; }
                    votes += sample->raw[i][f] > base && sample->raw[i][f] - base > threshold;
                }
                const bool touched = votes >= 2U;
                if (debounce(touched, &input->channel[i].touch_candidate, &input->channel[i].touch_count) &&
                        touched != input->channel[i].touch_down) {
                    input->channel[i].touch_down = touched;
                    if (touched) {
                        s->source[i] = FACTORY_INTERACT_TOUCH;
                        ++s->touch_presses[i];
                    }
                }
                if (!touched && !input->channel[i].touch_down) {
                    for (unsigned f = 0; f < 3U; ++f) {
                        const int32_t delta = (int32_t)sample->raw[i][f] - (int32_t)s->baseline[i][f];
                        s->baseline[i][f] = (uint32_t)((int32_t)s->baseline[i][f] + delta / 64);
                    }
                }
            }
        }
        const bool pressed = input->channel[i].key_down || (!grounded && input->channel[i].touch_down);
        if (pressed) { s->pressed |= (uint8_t)bit; }
        else { s->pressed &= (uint8_t)~bit; }
        if (pressed != old_pressed) {
            if (pressed) { ++s->presses[i]; }
            else { ++s->releases[i]; }
        }
    }
}

int factory_interact_input_format(const factory_interact_input_state_t *s, char *out, size_t capacity)
{
    return snprintf(out, capacity,
        "{\"source\":[%u,%u],\"pressed\":%u,\"grounded\":%u,\"ready\":%u,\"error\":%d,"
        "\"raw\":[[%lu,%lu,%lu],[%lu,%lu,%lu]],\"baseline\":[[%lu,%lu,%lu],[%lu,%lu,%lu]],"
        "\"sequence\":[%lu,%lu],\"age_ms\":[%lu,%lu],\"presses\":[%lu,%lu],\"releases\":[%lu,%lu],"
        "\"key_presses\":[%lu,%lu],\"touch_presses\":[%lu,%lu]}",
        s->source[0], s->source[1], s->pressed, s->grounded, s->ready, s->error,
        (unsigned long)s->raw[0][0], (unsigned long)s->raw[0][1], (unsigned long)s->raw[0][2],
        (unsigned long)s->raw[1][0], (unsigned long)s->raw[1][1], (unsigned long)s->raw[1][2],
        (unsigned long)s->baseline[0][0], (unsigned long)s->baseline[0][1], (unsigned long)s->baseline[0][2],
        (unsigned long)s->baseline[1][0], (unsigned long)s->baseline[1][1], (unsigned long)s->baseline[1][2],
        (unsigned long)s->sequence[0], (unsigned long)s->sequence[1],
        (unsigned long)s->age_ms[0], (unsigned long)s->age_ms[1],
        (unsigned long)s->presses[0], (unsigned long)s->presses[1],
        (unsigned long)s->releases[0], (unsigned long)s->releases[1],
        (unsigned long)s->key_presses[0], (unsigned long)s->key_presses[1],
        (unsigned long)s->touch_presses[0], (unsigned long)s->touch_presses[1]);
}

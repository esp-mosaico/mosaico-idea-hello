// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define FACTORY_CAMERA_FRAME_TIMEOUT_MS 1000U
#include "esp_err.h"

typedef struct {
    uint32_t generation;
    esp_err_t error;
    bool pattern, saved;
    uint8_t original_phase, phase, samples, settle;
    uint32_t last_sample_ms;
    uint32_t raw_crc[3], rgb_crc[3];
} factory_camera_probe_t;

/* Only the camera-owning worker calls apply/observe. No frame is borrowed or
 * returned by this diagnostic; the extra video reference is always closed. */
void factory_camera_probe_apply(factory_camera_probe_t *probe, unsigned mode, unsigned value);
void factory_camera_probe_observe(factory_camera_probe_t *probe, const void *raw, size_t raw_size,
                                  const void *rgb, size_t rgb_size, uint32_t now_ms);
int factory_camera_probe_format(const factory_camera_probe_t *probe, char *out, size_t capacity);

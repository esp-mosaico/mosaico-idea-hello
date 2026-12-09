// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "esp_gsp.h"

typedef struct {
    uint32_t cycle_ms;
    bool low_power;
    bool inactive;
} factory_focus_t;

uint64_t factory_motion_now_ms(void);
float factory_motion_ease(float progress, float x1, float x2);
void factory_focus_draw(const esp_gsp_canvas_surface_t *surface, void *ctx);
uint32_t factory_focus_draw_count(void);

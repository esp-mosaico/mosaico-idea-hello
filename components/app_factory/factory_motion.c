// SPDX-License-Identifier: Apache-2.0
#include "factory_motion.h"

#include <math.h>
#include <stddef.h>
#include <stdatomic.h>
#include <string.h>
#include <time.h>

typedef struct {
    float r;
    float g;
    float b;
} color_t;

static _Atomic uint32_t focus_draws;

uint32_t factory_focus_draw_count(void)
{
    return atomic_load_explicit(&focus_draws, memory_order_relaxed);
}

uint64_t factory_motion_now_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) {
        return 0;
    }
    return (uint64_t)now.tv_sec * 1000U + (uint64_t)now.tv_nsec / 1000000U;
}

static float clamp(float value)
{
    return value < 0.0f ? 0.0f : value > 1.0f ? 1.0f : value;
}

float factory_motion_ease(float progress, float x1, float x2)
{
    const float x = clamp(progress);
    float low = 0.0f;
    float high = 1.0f;
    for (unsigned i = 0; i < 12; ++i) {
        const float t = (low + high) * 0.5f;
        const float u = 1.0f - t;
        const float at = 3.0f * u * u * t * x1 + 3.0f * u * t * t * x2 + t * t * t;
        if (at < x) {
            low = t;
        } else {
            high = t;
        }
    }
    const float t = (low + high) * 0.5f;
    return t * t * (3.0f - 2.0f * t);
}

static float focus_progress(uint32_t time, float x1, float x2)
{
    const float t = (float)(time % 5800U) / 5800.0f;
    if (t < 0.24f || t >= 0.77f) {
        return 0.0f;
    }
    if (t < 0.41f) {
        return factory_motion_ease((t - 0.24f) / 0.17f, x1, x2);
    }
    if (t < 0.53f) {
        return 1.0f;
    }
    return 1.0f - factory_motion_ease((t - 0.53f) / 0.24f, x1, x2);
}

static color_t blend(color_t base, color_t ink, float alpha)
{
    const float a = clamp(alpha);
    base.r += (ink.r - base.r) * a;
    base.g += (ink.g - base.g) * a;
    base.b += (ink.b - base.b) * a;
    return base;
}

static float stroke(float distance, float radius, float width)
{
    return clamp(width * 0.5f + 0.5f - fabsf(distance - radius));
}

void factory_focus_draw(const esp_gsp_canvas_surface_t *surface, void *ctx)
{
    atomic_fetch_add_explicit(&focus_draws, 1U, memory_order_relaxed);
    const factory_focus_t *focus = ctx;
    const float turn = focus_progress(focus->cycle_ms, 0.45f, 0.25f);
    const float glass = focus_progress(focus->cycle_ms, 0.42f, 0.58f);
    const float scale = 1.0f - 0.06f * turn;
    const float angle = (-22.0f + 56.0f * turn) * 0.01745329252f;
    const float sin_a = sinf(angle);
    const float cos_a = cosf(angle);
    const float lens_radius = 19.44f * (1.0f - 0.09f * glass);
    const float lens_stroke = 4.536f * (1.0f - 0.09f * glass);
    const color_t paper = focus->low_power ? (color_t){24, 24, 24} : (color_t){244, 244, 242};
    const color_t ink = focus->low_power ? (focus->inactive ? (color_t){119, 119, 119} : (color_t){218, 218, 218}) :
        (focus->inactive ? (color_t){125, 125, 120} : (color_t){21, 21, 21});
    const color_t red = focus->inactive ? (color_t){133, 133, 133} : (color_t){217, 54, 48};

    for (uint16_t y = 0; y < surface->height; ++y) {
        uint8_t *row = (uint8_t *)surface->pixels + (size_t)y * surface->stride_bytes;
        for (uint16_t x = 0; x < surface->width; ++x) {
            const float dx = (float)(surface->x + x) + 0.5f - 33.0f;
            const float dy = (float)(surface->y + y) + 0.5f - 33.48f;
            const float distance = sqrtf(dx * dx + dy * dy);
            color_t color = blend(paper, ink, stroke(distance, 25.92f * scale, 1.08f) * 0.22f);
            color = blend(color, ink, stroke(distance, lens_radius, lens_stroke));
            for (unsigned tick = 0; tick < 4; ++tick) {
                float ux;
                float uy;
                switch (tick) {
                case 0: ux = sin_a; uy = -cos_a; break;
                case 1: ux = cos_a; uy = sin_a; break;
                case 2: ux = -sin_a; uy = cos_a; break;
                default: ux = -cos_a; uy = -sin_a; break;
                }
                const float radial = dx * ux + dy * uy;
                const float tangent = dx * -uy + dy * ux;
                const float coverage = fminf(3.24f * scale + 0.5f - fabsf(radial - 23.76f * scale),
                                             1.62f * scale + 0.5f - fabsf(tangent));
                color = blend(color, tick == 0 ? red : ink, clamp(coverage) * (tick == 0 ? 1.0f : 0.65f));
            }
            color = blend(color, red, clamp(3.24f + 0.5f - distance));
            const uint8_t r = (uint8_t)(color.r + 0.5f);
            const uint8_t g = (uint8_t)(color.g + 0.5f);
            const uint8_t b = (uint8_t)(color.b + 0.5f);
            if (surface->pixel_format == ESP_GSP_CANVAS_PIXEL_RGB888) {
                row[(size_t)x * 3U] = r;
                row[(size_t)x * 3U + 1U] = g;
                row[(size_t)x * 3U + 2U] = b;
            } else {
                const uint16_t pixel = (uint16_t)(((uint16_t)(r >> 3) << 11) | ((uint16_t)(g >> 2) << 5) | (b >> 3));
                memcpy(row + (size_t)x * 2U, &pixel, sizeof(pixel));
            }
        }
    }
}

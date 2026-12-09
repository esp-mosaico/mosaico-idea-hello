// SPDX-License-Identifier: Apache-2.0
#include "factory_motion_bg.h"
#include <string.h>

enum { W = FACTORY_MOTION_W, H = FACTORY_MOTION_H, N = FACTORY_MOTION_N, BACKGROUND_WEIGHT = 45875 };
static int minimum(int a, int b) { return a < b ? a : b; }
static int maximum(int a, int b) { return a > b ? a : b; }
static int absolute(int x) { return x < 0 ? -x : x; }
static int clipped(int x, int low, int high) { return minimum(high, maximum(low, x)); }
static void current_rgb(const factory_motion_bg_t *s, unsigned i, int rgb[3])
{
    const uint8_t *rg = (const uint8_t *)s->queue;
    rgb[0] = rg[2U * i]; rgb[1] = rg[2U * i + 1U]; rgb[2] = s->current[i];
}
static void sample(factory_motion_bg_t *s, const uint16_t *pixels, unsigned width, unsigned height)
{
    unsigned edges[W + 1]; uint8_t *rg = (uint8_t *)s->queue;
    for (unsigned x = 0; x <= W; ++x) edges[x] = x * width / W;
    for (unsigned y = 0; y < H; ++y) {
        const unsigned y0 = y * height / H, y1 = maximum((int)y0 + 1, (int)((y + 1) * height / H));
        for (unsigned x = 0; x < W; ++x) {
            const unsigned x0 = edges[x], x1 = maximum((int)x0 + 1, (int)edges[x + 1]);
            unsigned r = 0, g = 0, b = 0;
            for (unsigned yy = y0; yy < y1; ++yy) for (unsigned xx = x0; xx < x1; ++xx) {
                const uint16_t p = pixels[yy * width + xx]; r += (p >> 11) & 31U; g += (p >> 5) & 63U; b += p & 31U;
            }
            const unsigned count = (x1 - x0) * (y1 - y0), i = y * W + x;
            r = (r * 255U + count * 31U / 2U) / (count * 31U);
            g = (g * 255U + count * 63U / 2U) / (count * 63U);
            b = (b * 255U + count * 31U / 2U) / (count * 31U);
            /* Reuse the BFS queue and morphology scratch until classification
             * finishes; keep 8-bit means instead of re-quantizing to RGB565. */
            rg[2U * i] = (uint8_t)r; rg[2U * i + 1U] = (uint8_t)g; s->current[i] = (uint8_t)b;
            s->gray[i] = (uint8_t)((77U * r + 150U * g + 29U * b + 128U) >> 8);
        }
    }
}
static void seed_pixel(factory_motion_bg_t *s, unsigned i)
{
    int rgb[3]; current_rgb(s, i, rgb);
    memset(s->models[i], 0, sizeof(s->models[i]));
    for (unsigned k = 0; k < 3; ++k) s->models[i][0].mean[k] = (uint16_t)(rgb[k] << 8);
    s->models[i][0].variance = 25U << 8;
    s->models[i][0].weight = 65535;
}
static int photometric_delta(const factory_motion_bg_t *s, unsigned i, int channel)
{
    if (channel < 0) return (int)s->gray[i] - s->prev_gray[i];
    int rgb[3]; current_rgb(s, i, rgb);
    return rgb[channel] - ((s->models[i][0].mean[channel] + 128) >> 8);
}
static int exposure(const factory_motion_bg_t *s, int channel)
{
    uint16_t hist[128] = {0}; unsigned count = 0, sum = 0, bin = 0;
    /* A border reference prevents a close hand covering the center from
     * being mistaken for a global exposure change. */
    for (unsigned y = 0; y < H; ++y) for (unsigned x = 0; x < W; ++x) {
        if (x >= 2 && x < W - 2 && y >= 2 && y < H - 2) continue;
        const unsigned i = y * W + x;
        const int delta = photometric_delta(s, i, channel);
        ++hist[minimum(127, (delta + 258) / 4)]; ++count;
    }
    for (; bin < 127; ++bin) { sum += hist[bin]; if (sum > count / 2) break; }
    const int coarse = (int)bin * 4 - 256;
    unsigned agreeing = 0, selected = 0; int sum_delta = 0;
    for (unsigned y = 0; y < H; ++y) for (unsigned x = 0; x < W; ++x) {
        if (x >= 2 && x < W - 2 && y >= 2 && y < H - 2) continue;
        const unsigned i = y * W + x;
        const int delta = photometric_delta(s, i, channel);
        agreeing += absolute(delta - coarse) <= 8;
        if ((unsigned)minimum(127, (delta + 258) / 4) == bin) { sum_delta += delta; ++selected; }
    }
    return agreeing * 4U >= count * 3U && selected ? sum_delta / (int)selected : 0;
}
static void exposure_fit(const factory_motion_bg_t *s, unsigned channel, int *gain, int *offset)
{
    *gain = 256; *offset = exposure(s, (int)channel);
    /* Fit gain as well as offset: automatic exposure and white balance change
     * bright and dark stationary surfaces by different amounts. Reject recent
     * foreground and outliers so a hand does not become the lighting reference. */
    for (unsigned pass = 0; pass < 3; ++pass) {
        int64_t sx = 0, sy = 0, sxx = 0, sxy = 0, count = 0;
        for (unsigned y = 0; y < H; ++y) for (unsigned x = 0; x < W; ++x) {
            if (x >= 2 && x < W - 2 && y >= 2 && y < H - 2) continue;
            const unsigned i = y * W + x;
            if ((s->flags[i] & 1U) || s->models[i][0].weight < BACKGROUND_WEIGHT) continue;
            int rgb[3]; current_rgb(s, i, rgb);
            const int old = (s->models[i][0].mean[channel] + 128) >> 8;
            const int error = rgb[channel] - (old * *gain + 128) / 256 - *offset;
            if ((unsigned)(error * error) > 9U * s->noise_variance + 256U) continue;
            sx += old; sy += rgb[channel]; sxx += old * old; sxy += old * rgb[channel]; ++count;
        }
        if (count < (W + H) * 2 / 3) return;
        const int64_t denominator = count * sxx - sx * sx;
        if (denominator > count * count * 64) {
            const int64_t numerator = count * sxy - sx * sy;
            *gain = clipped((int)((numerator * 256 + denominator / 2) / denominator), 160, 384);
        }
        *offset = (int)((sy * 256 - *gain * sx) / (count * 256));
    }
}
static void calibrate_noise(factory_motion_bg_t *s, int bias)
{
    uint16_t histogram[128] = {0}; unsigned count = 0, previous_foreground = 0;
    for (unsigned i = 0; i < N; ++i) previous_foreground += (s->flags[i] & 1U) != 0;
    if (s->observations >= 8 && previous_foreground > N / 3U) return;
    for (unsigned y = 0; y < H; ++y) for (unsigned x = 0; x < W; ++x) {
        if (x >= 2 && x < W - 2 && y >= 2 && y < H - 2) continue;
        const unsigned i = y * W + x; int rgb[3]; current_rgb(s, i, rgb); unsigned residual = 0;
        for (unsigned c = 0; c < 3; ++c) residual += (unsigned)absolute(rgb[c] - s->previous[i][c] - bias);
        ++histogram[minimum(127, (int)residual)]; ++count;
    }
    unsigned sum = 0, median = 128, p95 = 0;
    for (unsigned i = 0; i < 128; ++i) {
        sum += histogram[i]; if (median == 128 && sum > count / 2U) median = i;
        if (sum * 20U >= count * 19U) { p95 = i; break; }
    }
    const unsigned variance = (unsigned)clipped((int)(median * median / 4U), 16, 225);
    const unsigned threshold = (unsigned)clipped((int)p95 + 4, 12, 96);
    s->noise_variance = (uint16_t)((3U * s->noise_variance + variance + 2U) / 4U);
    s->activity_threshold = (uint16_t)((3U * s->activity_threshold + threshold + 2U) / 4U);
}
static int shifted_gray(const factory_motion_bg_t *s, int x, int y, int dx2, int dy2)
{
    const int xx = x + dx2 / 2, yy = y + dy2 / 2;
    const int sx = dx2 % 2, sy = dy2 % 2;
    const int a = s->prev_gray[yy * W + xx];
    if (!sx && !sy) return a;
    if (!sy) return (a + s->prev_gray[yy * W + xx + sx] + 1) / 2;
    if (!sx) return (a + s->prev_gray[(yy + sy) * W + xx] + 1) / 2;
    return (a + s->prev_gray[yy * W + xx + sx] + s->prev_gray[(yy + sy) * W + xx] +
            s->prev_gray[(yy + sy) * W + xx + sx] + 2) / 4;
}
static bool translation(const factory_motion_bg_t *s, int bias, int *dx, int *dy)
{
    unsigned textured = 0, points = 0, quadrants = 0;
    for (int y = 4; y < H - 4; y += 5) for (int x = 4; x < W - 4; x += 5) {
        ++points;
        if (absolute(s->prev_gray[y * W + x - 2] - s->prev_gray[y * W + x + 2]) +
            absolute(s->prev_gray[(y - 2) * W + x] - s->prev_gray[(y + 2) * W + x]) > 16) {
            ++textured; quadrants |= 1U << ((y >= H / 2 ? 2U : 0U) + (x >= W / 2 ? 1U : 0U));
        }
    }
    *dx = *dy = 0;
    if (s->camera_moving ? !textured : (textured * 8U < points ||
            (quadrants != 15U && quadrants != 7U && quadrants != 11U && quadrants != 13U && quadrants != 14U))) return false;
    unsigned best = UINT32_MAX, original = 0; int bx = 0, by = 0;
    for (int yy = -4; yy <= 4; ++yy) for (int xx = -4; xx <= 4; ++xx) {
        unsigned cost = 0;
        for (int y = 4; y < H - 4; y += 5) for (int x = 4; x < W - 4; x += 5)
            cost += (unsigned)minimum(absolute((int)s->gray[y * W + x] - shifted_gray(s, x, y, xx, yy) - bias), 64);
        cost += points * (unsigned)(absolute(xx) + absolute(yy)) / 8U;
        if (!xx && !yy) original = cost;
        if (cost < best) { best = cost; bx = xx; by = yy; }
    }
    if ((!bx && !by) || best * 20U >= original * 17U) return false;
    *dx = bx; *dy = by;
    return true;
}
static void shift_models(factory_motion_bg_t *s, int dx, int dy)
{
    if (!dx && !dy) return;
    const int step = dy < 0 ? -1 : 1;
    for (int y = dy < 0 ? H - 1 : 0; y >= 0 && y < H; y += step) {
        const int sy = y + dy;
        if (sy >= 0 && sy < H) {
            const int start = maximum(0, -dx), source = maximum(0, dx);
            memmove(&s->models[y * W + start], &s->models[sy * W + source],
                    (size_t)(W - absolute(dx)) * sizeof(s->models[0]));
        }
        for (int x = 0; x < W; ++x) if (sy < 0 || sy >= H || x + dx < 0 || x + dx >= W) seed_pixel(s, (unsigned)(y * W + x));
    }
}
static unsigned distance(const factory_motion_gaussian_t *g, const int rgb[3])
{
    unsigned sum = 0;
    for (unsigned k = 0; k < 3; ++k) { const int d = rgb[k] - ((g->mean[k] + 128) >> 8); sum += (unsigned)(d * d); }
    return sum;
}
static bool interpolated_match(const factory_motion_gaussian_t *a, const factory_motion_gaussian_t *b, const int rgb[3])
{
    int origin[3], delta[3], dot = 0, norm = 0;
    for (unsigned c = 0; c < 3; ++c) {
        origin[c] = (a->mean[c] + 128) >> 8;
        delta[c] = ((b->mean[c] + 128) >> 8) - origin[c];
        dot += (rgb[c] - origin[c]) * delta[c]; norm += delta[c] * delta[c];
    }
    const int t = norm ? clipped(dot * 256 / norm, 0, 256) : 0;
    unsigned error = 0;
    for (unsigned c = 0; c < 3; ++c) {
        const int d = rgb[c] - origin[c] - delta[c] * t / 256;
        error += (unsigned)(d * d);
    }
    return error <= (9U * (unsigned)maximum(a->variance, b->variance) >> 8);
}
static bool classify(factory_motion_gaussian_t models[3], const int rgb[3], unsigned noise_variance)
{
    int matched = -1; unsigned d2 = 0, cumulative = 0; bool background = false;
    for (unsigned k = 0; k < 3; ++k) {
        factory_motion_gaussian_t *g = &models[k];
        if (g->variance < noise_variance * 256U) g->variance = (uint16_t)(noise_variance * 256U);
        if (g->weight && (d2 = distance(g, rgb)) <= (9U * g->variance >> 8)) {
            matched = (int)k; background = cumulative < BACKGROUND_WEIGHT; break;
        }
        cumulative += g->weight;
    }
    for (unsigned k = 0; k < 3; ++k) models[k].weight -= (models[k].weight + 63U) / 64U;
    if (matched >= 0) {
        factory_motion_gaussian_t *g = &models[matched];
        g->weight = (uint16_t)minimum(65535, g->weight + 1024);
        const int rho = clipped(262144 / maximum(g->weight, 1), 4, 128);
        for (unsigned k = 0; k < 3; ++k) g->mean[k] = (uint16_t)clipped((int)g->mean[k] + rho * ((rgb[k] << 8) - g->mean[k]) / 256, 0, 255 << 8);
        g->variance = (uint16_t)clipped((int)g->variance + rho * ((int)(d2 / 3U) * 256 - g->variance) / 256, (int)noise_variance << 8, 225 << 8);
    } else {
        factory_motion_gaussian_t *g = &models[2];
        for (unsigned k = 0; k < 3; ++k) g->mean[k] = (uint16_t)(rgb[k] << 8);
        g->variance = (uint16_t)(maximum(25, (int)noise_variance) << 8); g->weight = 4096;
    }
    unsigned total = 0;
    for (unsigned k = 0; k < 3; ++k) total += models[k].weight;
    for (unsigned k = 0; k < 3; ++k) models[k].weight = (uint16_t)(((uint32_t)models[k].weight * 65535U + total / 2U) / total);
    for (unsigned k = 1; k < 3; ++k) for (unsigned j = k; j > 0 && models[j].weight > models[j - 1].weight; --j) {
        const factory_motion_gaussian_t temp = models[j]; models[j] = models[j - 1]; models[j - 1] = temp;
    }
    return background;
}
bool factory_motion_bg_update(factory_motion_bg_t *s, const uint16_t *pixels, unsigned width, unsigned height)
{
    sample(s, pixels, width, height);
    if (!s->initialized) {
        for (unsigned i = 0; i < N; ++i) seed_pixel(s, i);
        memset(s->flags, 0, N); memset(s->activity, 0, N); s->initialized = true; s->remainder_x = s->remainder_y = 0;
        for (unsigned i = 0; i < N; ++i) { int rgb[3]; current_rgb(s, i, rgb); for (unsigned c = 0; c < 3; ++c) s->previous[i][c] = (uint8_t)rgb[c]; }
        s->noise_variance = 16; s->activity_threshold = 12; s->observations = 0;
        memcpy(s->prev_gray, s->gray, N);
        return false;
    }
    const int bias = exposure(s, -1); int dx2, dy2;
    const bool shaking = translation(s, bias, &dx2, &dy2);
    s->remainder_x += (int8_t)dx2; s->remainder_y += (int8_t)dy2;
    const int dx = s->remainder_x / 2, dy = s->remainder_y / 2;
    s->remainder_x -= (int8_t)(2 * dx); s->remainder_y -= (int8_t)(2 * dy);
    shift_models(s, dx, dy);
    int gain[3], correction[3];
    for (unsigned c = 0; c < 3; ++c) exposure_fit(s, c, &gain[c], &correction[c]);
    if (correction[0] || correction[1] || correction[2] || gain[0] != 256 || gain[1] != 256 || gain[2] != 256) {
        const unsigned variance_scale = (unsigned)(gain[0] * gain[0] + gain[1] * gain[1] + gain[2] * gain[2] + 384) / 768U;
        for (unsigned i = 0; i < N; ++i) {
            for (unsigned k = 0; k < 3; ++k) if (s->models[i][k].weight) {
                for (unsigned c = 0; c < 3; ++c)
                    s->models[i][k].mean[c] = (uint16_t)clipped(((int)s->models[i][k].mean[c] * gain[c] + 128) / 256 + correction[c] * 256, 0, 255 << 8);
                s->models[i][k].variance = (uint16_t)clipped((int)((s->models[i][k].variance * variance_scale + 128) / 256U), 16 << 8, 225 << 8);
            }
            for (unsigned c = 0; c < 3; ++c)
                s->previous[i][c] = (uint8_t)clipped((s->previous[i][c] * gain[c] + 128) / 256 + correction[c], 0, 255);
        }
    }
    calibrate_noise(s, 0); if (s->observations < 255) ++s->observations;
    for (int y = 0; y < H; ++y) for (int x = 0; x < W; ++x) {
        const unsigned i = (unsigned)(y * W + x); int rgb[3]; current_rgb(s, i, rgb);
        int previous[3];
        const int px = clipped(x + dx2 / 2, 0, W - 1), py = clipped(y + dy2 / 2, 0, H - 1);
        for (unsigned c = 0; c < 3; ++c) previous[c] = s->previous[py * W + px][c];
        unsigned delta = 0;
        for (unsigned c = 0; c < 3; ++c) delta += (unsigned)absolute(rgb[c] - previous[c]);
        if (delta > s->activity_threshold) s->activity[i] = 4;
        else if (s->activity[i]) --s->activity[i];
        bool tolerated = false;
        const factory_motion_gaussian_t *center = &s->models[i][0];
        /* A small background-edge displacement is not foreground even when a
         * plain wall lacks enough texture for global registration. Only search
         * unmatched pixels, and retain the original edge unless global camera
         * motion is confirmed; slow object motion can then accumulate past it. */
        if (center->weight >= BACKGROUND_WEIGHT && distance(center, rgb) > (9U * center->variance >> 8))
            for (int yy = maximum(0, y - 2); yy <= minimum(H - 1, y + 2) && !tolerated; ++yy)
            for (int xx = maximum(0, x - 2); xx <= minimum(W - 1, x + 2); ++xx) {
                const int dx = xx - x, dy = yy - y;
                if ((!dx && !dy) || dx * dx + dy * dy > 4) continue;
                const factory_motion_gaussian_t *g = &s->models[yy * W + xx][0];
                if (g->weight >= BACKGROUND_WEIGHT && interpolated_match(center, g, rgb)) { tolerated = true; break; }
            }
        if (tolerated) {
            if (shaking || s->camera_moving) for (unsigned c = 0; c < 3; ++c) {
                factory_motion_gaussian_t *g = &s->models[i][0];
                /* IMU confirms that a locally explained edge belongs to the
                 * moving camera. Follow it immediately instead of accumulating
                 * several frames of lag into a false foreground strip. */
                g->mean[c] = s->camera_moving ? (uint16_t)(rgb[c] << 8) :
                    (uint16_t)((int)g->mean[c] + ((rgb[c] << 8) - g->mean[c]) / 16);
            }
            s->flags[i] = 0;
        } else s->flags[i] = classify(s->models[i], rgb, s->noise_variance) ? 0U : (s->activity[i] ? 3U : 1U);
    }
    for (unsigned i = 0; i < N; ++i) {
        int rgb[3]; current_rgb(s, i, rgb);
        for (unsigned c = 0; c < 3; ++c) s->previous[i][c] = (uint8_t)((2U * s->previous[i][c] + (unsigned)rgb[c] + 1U) / 3U);
    }
    memcpy(s->prev_gray, s->gray, N);
    return true;
}

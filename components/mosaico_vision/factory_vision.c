// SPDX-License-Identifier: Apache-2.0
#include "factory_vision.h"
#include "factory_motion_bg.h"
#include <string.h>

enum { W = 160, H = 92, N = W * H, INTERVAL_MS = 80, CANDIDATES = 12 };
typedef struct { int l, t, r, b; unsigned area, moving, support; } region_t;
typedef struct { region_t box; uint8_t hits, misses; } track_t;
struct factory_vision {
    union {
        struct { uint8_t current[N], flags[N], mask[N]; uint16_t queue[N]; } color_data;
        factory_motion_bg_t motion_data;
    };
    track_t tracks[FACTORY_VISION_BOXES];
    factory_vision_result_t result;
    uint32_t last_ms;
    unsigned width, height;
    uint8_t mode, color, camera_motion;
    bool initialized;
};
_Static_assert(sizeof(struct factory_vision) <= 256U * 1024U, "Bound vision workspace");

static int absolute(int n) { return n < 0 ? -n : n; }
static int minimum(int a, int b) { return a < b ? a : b; }
static int maximum(int a, int b) { return a > b ? a : b; }
size_t factory_vision_workspace_size(void) { return sizeof(factory_vision_t); }
void factory_vision_set_camera_motion(factory_vision_t *v, unsigned level)
{
    if (v) v->camera_motion = (uint8_t)(level > 2U ? 2U : level);
}
void factory_vision_reset(factory_vision_t *v)
{
    if (v) { v->initialized = false; memset(v->tracks, 0, sizeof(v->tracks)); memset(&v->result, 0, sizeof(v->result)); }
}
factory_vision_t *factory_vision_init(void *workspace, size_t bytes)
{
    if (!workspace || bytes < sizeof(factory_vision_t) || (uintptr_t)workspace % _Alignof(factory_vision_t)) return NULL;
    memset(workspace, 0, sizeof(factory_vision_t));
    return workspace;
}

static bool selected_color(int r, int g, int b, unsigned color)
{
    const int high = maximum(r, maximum(g, b)), low = minimum(r, minimum(g, b));
    const int chroma = high - low;
    /* Primary-color targets need both saturation and channel dominance.
     * A neutral surface with a white-balance cast is not a colored target. */
    if (high < 44 || chroma < 36 || chroma * 255 < high * 112) return false;
    const int dominant = color == FACTORY_VISION_RED ? r - maximum(g, b) :
        color == FACTORY_VISION_GREEN ? g - maximum(r, b) : b - maximum(r, g);
    if (dominant * 255 < high * 100) return false;
    int hue;
    if (high == r) hue = 30 * (g - b) / chroma;
    else if (high == g) hue = 60 + 30 * (b - r) / chroma;
    else hue = 120 + 30 * (r - g) / chroma;
    if (hue < 0) hue += 180;
    if (color == FACTORY_VISION_RED) return hue <= 8 || hue >= 172;
    if (color == FACTORY_VISION_GREEN) return hue >= 42 && hue <= 82;
    return hue >= 100 && hue <= 132;
}
static void sample(factory_vision_t *v, const uint16_t *pixels, unsigned width, unsigned height)
{
    unsigned xs[W + 1];
    for (unsigned x = 0; x <= W; ++x) xs[x] = x * width / W;
    for (unsigned y = 0; y < H; ++y) {
        const unsigned y0 = y * height / H, y1 = maximum((int)y0 + 1, (int)((y + 1) * height / H));
        for (unsigned x = 0; x < W; ++x) {
            const unsigned x0 = xs[x], x1 = maximum((int)x0 + 1, (int)xs[x + 1]);
            unsigned r = 0, g = 0, b = 0;
            for (unsigned yy = y0; yy < y1; ++yy) for (unsigned xx = x0; xx < x1; ++xx) {
                const uint16_t p = pixels[yy * width + xx]; r += (p >> 11) & 31U; g += (p >> 5) & 63U; b += p & 31U;
            }
            const unsigned count = (x1 - x0) * (y1 - y0);
            r = (r * 255U + count * 31U / 2U) / (count * 31U);
            g = (g * 255U + count * 63U / 2U) / (count * 63U);
            b = (b * 255U + count * 31U / 2U) / (count * 31U);
            const unsigned i = y * W + x;
            v->color_data.current[i] = (uint8_t)((77 * r + 150 * g + 29 * b + 128) >> 8);
            v->color_data.flags[i] = v->mode == FACTORY_VISION_COLOR && selected_color(r, g, b, v->color) ? 1U : 0U;
        }
    }
}
typedef struct { unsigned w, h, n; uint8_t *flags, *mask, *current; uint16_t *queue; } grid_t;
static grid_t grid(factory_vision_t *v)
{
    if (v->mode == FACTORY_VISION_MOTION) return (grid_t){FACTORY_MOTION_W, FACTORY_MOTION_H, FACTORY_MOTION_N,
        v->motion_data.flags, v->motion_data.mask, v->motion_data.current, v->motion_data.queue};
    return (grid_t){W, H, N, v->color_data.flags, v->color_data.mask, v->color_data.current, v->color_data.queue};
}
static void clean_mask(factory_vision_t *v)
{
    const grid_t g = grid(v);
    memset(g.mask, 0, g.n);
    for (int y = 1; y < (int)g.h - 1; ++y) for (int x = 1; x < (int)g.w - 1; ++x) {
        const int i = y * (int)g.w + x; unsigned neighbors = 0;
        for (int yy = -1; yy <= 1; ++yy) for (int xx = -1; xx <= 1; ++xx) neighbors += g.flags[i + yy * (int)g.w + xx] & 1U;
        g.mask[i] = neighbors >= 5U || ((g.flags[i] & 1U) && neighbors >= 3U);
    }
    memset(g.current, 0, g.n);
    for (int y = 1; y < (int)g.h - 1; ++y) for (int x = 1; x < (int)g.w - 1; ++x) {
        const int i = y * (int)g.w + x; unsigned neighbors = 0;
        for (int yy = -1; yy <= 1; ++yy) for (int xx = -1; xx <= 1; ++xx) neighbors |= g.mask[i + yy * (int)g.w + xx];
        g.current[i] = neighbors != 0;
    }
}
static bool mergeable(const region_t *a, const region_t *b, bool motion)
{
    (void)motion;
    const int gx = maximum(a->l, b->l) - minimum(a->r, b->r);
    const int gy = maximum(a->t, b->t) - minimum(a->b, b->b);
    return gx <= 2 && gy <= 2;
}
static unsigned regions(factory_vision_t *v, region_t out[CANDIDATES])
{
    const grid_t g = grid(v);
    unsigned count = 0;
    for (unsigned start = 0; start < g.n; ++start) {
        if (!g.current[start]) continue;
        region_t box = {(int)g.w, (int)g.h, 0, 0, 0, 0, 0};
        unsigned head = 0, tail = 1;
        g.queue[0] = (uint16_t)start; g.current[start] = 0;
        while (head < tail) {
            const unsigned i = g.queue[head++];
            const int x = (int)(i % g.w), y = (int)(i / g.w);
            box.l = minimum(box.l, x); box.r = maximum(box.r, x + 1);
            box.t = minimum(box.t, y); box.b = maximum(box.b, y + 1);
            ++box.area; box.moving += (g.flags[i] & 2U) != 0; box.support += (g.flags[i] & 1U) != 0;
            for (int yy = -1; yy <= 1; ++yy) for (int xx = -1; xx <= 1; ++xx) {
                const int nx = x + xx, ny = y + yy;
                if ((unsigned)nx >= g.w || (unsigned)ny >= g.h) continue;
                const unsigned neighbor = (unsigned)(ny * (int)g.w + nx);
                if (g.current[neighbor]) {
                    g.current[neighbor] = 0;
                    g.queue[tail++] = (uint16_t)neighbor;
                }
            }
        }
        const bool motion = v->mode == FACTORY_VISION_MOTION;
        if (box.area < (motion ? 24U : 12U) || box.r - box.l < 3 || box.b - box.t < 3 ||
                (motion && (box.support < 8U || box.support * 5U < box.area || box.moving < (unsigned)maximum(6, (int)box.support / 20))) ||
                (!motion && (box.support < 12U || box.support * 5U < box.area * 2U))) continue;
        unsigned target = count;
        for (unsigned i = 0; i < count; ++i) if (mergeable(&out[i], &box, motion)) { target = i; break; }
        if (target < count) {
            region_t *a = &out[target];
            a->l = minimum(a->l, box.l); a->t = minimum(a->t, box.t);
            a->r = maximum(a->r, box.r); a->b = maximum(a->b, box.b);
            a->area += box.area; a->moving += box.moving; a->support += box.support;
        } else if (count < CANDIDATES) out[count++] = box;
        else {
            unsigned smallest = 0;
            for (unsigned i = 1; i < count; ++i) if (out[i].area < out[smallest].area) smallest = i;
            if (box.area > out[smallest].area) out[smallest] = box;
        }
    }
    return count;
}
static int match_cost(const region_t *a, const region_t *b, bool motion)
{
    const int dx = absolute(a->l + a->r - b->l - b->r), dy = absolute(a->t + a->b - b->t - b->b);
    const int limit = (motion ? 48 : 16) + minimum(a->r - a->l, b->r - b->l) + minimum(a->b - a->t, b->b - b->t);
    return dx + dy < limit ? dx + dy : 10000;
}
static void track(factory_vision_t *v, region_t *boxes, unsigned count)
{
    bool used[CANDIDATES] = {false};
    for (unsigned i = 0; i < FACTORY_VISION_BOXES; ++i) {
        track_t *t = &v->tracks[i];
        if (!t->hits) continue;
        int best = -1, cost = 10000;
        for (unsigned j = 0; j < count; ++j) if (!used[j]) {
            const int c = match_cost(&t->box, &boxes[j], v->mode == FACTORY_VISION_MOTION);
            if (c < cost) { cost = c; best = (int)j; }
        }
        if (best < 0) { if (++t->misses > 2) t->hits = 0; continue; }
        used[best] = true; t->misses = 0;
        if (t->hits < 255U) ++t->hits;
        t->box.l = (t->box.l * 2 + boxes[best].l * 3 + 2) / 5;
        t->box.t = (t->box.t * 2 + boxes[best].t * 3 + 2) / 5;
        t->box.r = (t->box.r * 2 + boxes[best].r * 3 + 2) / 5;
        t->box.b = (t->box.b * 2 + boxes[best].b * 3 + 2) / 5;
        t->box.area = boxes[best].area; t->box.support = boxes[best].support; t->box.moving = boxes[best].moving;
    }
    for (unsigned i = 0; i < FACTORY_VISION_BOXES; ++i) if (!v->tracks[i].hits) {
        int largest = -1;
        for (unsigned j = 0; j < count; ++j)
            if (!used[j] && (largest < 0 || boxes[j].area > boxes[largest].area)) largest = (int)j;
        if (largest >= 0) { v->tracks[i] = (track_t){.box = boxes[largest], .hits = 1}; used[largest] = true; }
    }
    v->result.count = 0;
    const grid_t g = grid(v);
    for (unsigned i = 0; i < FACTORY_VISION_BOXES; ++i) if (v->tracks[i].hits >= 2U ||
            (v->mode == FACTORY_VISION_MOTION && v->tracks[i].hits && v->tracks[i].box.support >= 24U && v->tracks[i].box.moving * 3U >= v->tracks[i].box.support)) {
        const region_t *b = &v->tracks[i].box;
        const unsigned l = (unsigned)b->l * v->width / g.w, t = (unsigned)b->t * v->height / g.h;
        const unsigned r = ((unsigned)b->r * v->width + g.w - 1U) / g.w;
        const unsigned bottom = ((unsigned)b->b * v->height + g.h - 1U) / g.h;
        v->result.boxes[v->result.count++] = (factory_vision_box_t){l, t, r - l, bottom - t};
    }
}
bool factory_vision_process(factory_vision_t *v, const uint16_t *pixels, size_t count,
                            unsigned width, unsigned height, factory_vision_mode_t mode,
                            factory_vision_color_t color, uint32_t now_ms, factory_vision_result_t *result)
{
    if (!result) return false;
    memset(result, 0, sizeof(*result));
    if (!v || !pixels || !width || !height || width > 480U || height > 480U || count < (size_t)width * height ||
            (unsigned)mode > FACTORY_VISION_COLOR || (unsigned)color > FACTORY_VISION_BLUE) {
        result->status = FACTORY_VISION_UNAVAILABLE; return false;
    }
    if (mode == FACTORY_VISION_PREVIEW) { factory_vision_reset(v); return false; }
    if (!v->initialized || v->mode != mode || v->color != color || v->width != width || v->height != height ||
            now_ms - v->last_ms > (mode == FACTORY_VISION_MOTION ? 1500U : 600U)) {
        factory_vision_reset(v);
        if (mode == FACTORY_VISION_MOTION) v->motion_data.initialized = false;
    }
    v->mode = (uint8_t)mode; v->color = (uint8_t)color; v->width = width; v->height = height;
    if (v->initialized && now_ms - v->last_ms < INTERVAL_MS &&
            !(mode == FACTORY_VISION_MOTION && v->camera_motion == 2U)) { *result = v->result; return false; }
    v->last_ms = now_ms; v->initialized = true; v->result.status = FACTORY_VISION_READY;
    if (mode == FACTORY_VISION_MOTION && v->camera_motion == 2U) {
        v->motion_data.initialized = false;
        memset(v->tracks, 0, sizeof(v->tracks));
        v->result.count = 0; v->result.status = FACTORY_VISION_SCENE_CHANGED;
        *result = v->result;
        return true;
    }
    if (mode == FACTORY_VISION_MOTION) v->motion_data.camera_moving = v->camera_motion != 0;
    const bool ready = mode == FACTORY_VISION_MOTION ? factory_motion_bg_update(&v->motion_data, pixels, width, height) : true;
    if (mode == FACTORY_VISION_COLOR) sample(v, pixels, width, height);
    if (!ready) { v->result.count = 0; v->result.status = FACTORY_VISION_LEARNING; }
    else {
        clean_mask(v);
        region_t boxes[CANDIDATES];
        track(v, boxes, regions(v, boxes));
    }
    *result = v->result;
    return true;
}
static void border(uint16_t *pixels, unsigned width, unsigned height, const factory_vision_box_t *b, unsigned inset, uint16_t color)
{
    unsigned l = minimum(width, b->x + inset), t = minimum(height, b->y + inset);
    unsigned r = minimum(width, (unsigned)b->x + b->w), bottom = minimum(height, (unsigned)b->y + b->h);
    if (r <= inset || bottom <= inset) return;
    r -= inset; bottom -= inset;
    if (l >= r || t >= bottom) return;
    for (unsigned x = l; x < r; ++x) { pixels[t * width + x] = color; pixels[(bottom - 1U) * width + x] = color; }
    for (unsigned y = t; y < bottom; ++y) { pixels[y * width + l] = color; pixels[y * width + r - 1U] = color; }
}
void factory_vision_draw(uint16_t *pixels, size_t count, unsigned width, unsigned height,
                        const factory_vision_result_t *result, factory_vision_mode_t mode, factory_vision_color_t color)
{
    if (!pixels || !result || !width || !height || width > 480U || height > 480U || count < (size_t)width * height ||
            mode == FACTORY_VISION_PREVIEW) return;
    static const uint16_t colors[] = {0xfb09, 0x5ed2, 0x547f};
    uint16_t outline = mode == FACTORY_VISION_COLOR && (unsigned)color < 3U ? colors[color] : 0xff27;
    for (unsigned i = 0; i < result->count && i < FACTORY_VISION_BOXES; ++i) {
        border(pixels, width, height, &result->boxes[i], 0, 0);
        border(pixels, width, height, &result->boxes[i], 1, outline);
        border(pixels, width, height, &result->boxes[i], 2, outline);
    }
}

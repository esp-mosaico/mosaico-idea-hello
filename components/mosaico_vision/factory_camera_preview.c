// SPDX-License-Identifier: Apache-2.0
#include "factory_camera_preview.h"

static unsigned channel(int value)
{
    return value < 0 ? 0U : value > 255 ? 255U : (unsigned)value;
}

bool factory_camera_preview_convert(const uint8_t *source, size_t source_bytes,
                                    uint32_t width, uint32_t height, uint32_t stride,
                                    uint16_t *output, size_t output_pixels,
                                    uint32_t output_width, uint32_t output_height, bool flip)
{
    /* Bound both address arithmetic and the small row-offset scratch buffer.
     * No DMA engine receives a cropped or unaligned PSRAM address. */
    if (!source || !output || width < 2U || (width & 1U) || width > 4096U ||
            !height || height > 4096U || !output_width || output_width > 480U ||
            !output_height || output_height > 480U ||
            output_pixels < (size_t)output_width * output_height) {
        return false;
    }
    if (!stride) { stride = width * 2U; }
    if (stride < width * 2U || (stride & 1U) || height > source_bytes / stride) {
        return false;
    }
    uint32_t crop_height = height;
    uint32_t crop_width = height * output_height / output_width;
    if (crop_width > width) {
        crop_width = width;
        crop_height = width * output_width / output_height;
    }
    crop_width &= ~1U;
    if (!crop_width || !crop_height) { return false; }
    const uint32_t left = ((width - crop_width) / 2U) & ~1U;
    const uint32_t top = (height - crop_height) / 2U;
    size_t rows[480];
    for (uint32_t x = 0; x < output_width; ++x) {
        const uint32_t sample = flip ? output_width - 1U - x : x;
        rows[x] = (size_t)(top + sample * crop_height / output_width) * stride;
    }
    /* Rotation walks source rows at the VGA stride. A full output row
     * repeatedly evicts those cache lines before the next row reuses them.
     * Small tiles keep both the UYVY source and RGB565 destination local;
     * sampling coordinates and the BT.601 arithmetic stay unchanged. */
    enum { TILE = 32 };
    for (uint32_t ty = 0; ty < output_height; ty += TILE) {
        const uint32_t end_y = output_height - ty < TILE ? output_height : ty + TILE;
        uint16_t columns[TILE];
        for (uint32_t y = ty; y < end_y; ++y) {
            columns[y - ty] = (uint16_t)((left + crop_width - 1U - y * crop_width / output_height) * 2U);
        }
        for (uint32_t tx = 0; tx < output_width; tx += TILE) {
            const uint32_t end_x = output_width - tx < TILE ? output_width : tx + TILE;
            for (uint32_t y = ty; y < end_y; ++y) {
                const uint16_t column = columns[y - ty];
                const size_t pair_offset = column & ~3U;
                const unsigned luma_index = (column & 2U) ? 3U : 1U;
                uint16_t *dest = output + (size_t)y * output_width;
                for (uint32_t x = tx; x < end_x; ++x) {
                    const uint8_t *pair = source + rows[x] + pair_offset;
                    const int luma = (int)pair[luma_index] - 16;
                    const int u = (int)pair[0] - 128, v = (int)pair[2] - 128;
                    const int base = 298 * luma + 128;
                    const unsigned r = channel((base + 409 * v) >> 8);
                    const unsigned g = channel((base - 100 * u - 208 * v) >> 8);
                    const unsigned b = channel((base + 516 * u) >> 8);
                    dest[x] = (uint16_t)(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
                }
            }
        }
    }
    return true;
}

// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define FACTORY_CAMERA_WIDTH 448U  /**< Application preview width in pixels. */
#define FACTORY_CAMERA_HEIGHT 320U /**< Application preview height in pixels. */

/**
 * @brief Produce a clockwise-270-degree, center-cropped RGB565 preview from UYVY.
 *
 * Supply separate input and output buffers whose ownership stays with the caller.
 *
 * @param[in] source UYVY frame with two pixels per four-byte group.
 * @param[in] source_bytes Readable size of source in bytes.
 * @param[in] width Input width in pixels. Must be even and at most 4096.
 * @param[in] height Input height in pixels, from 1 to 4096.
 * @param[in] stride Input row length in bytes, or zero for packed rows.
 * @param[out] output Destination for packed RGB565 pixels.
 * @param[in] output_pixels Capacity of output in pixels.
 * @param[in] output_width Output width in pixels, from 1 to 480.
 * @param[in] output_height Output height in pixels, from 1 to 480.
 * @param[in] flip Mirror the displayed image horizontally.
 * @return True on success, false for invalid dimensions, strides, or buffer sizes.
 */
bool factory_camera_preview_convert(const uint8_t *source, size_t source_bytes,
                                    uint32_t width, uint32_t height, uint32_t stride,
                                    uint16_t *output, size_t output_pixels,
                                    uint32_t output_width, uint32_t output_height, bool flip);

#ifdef __cplusplus
}
#endif

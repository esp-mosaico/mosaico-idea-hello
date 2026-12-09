// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Preview mode or detector to run on the preview image. */
typedef enum {
    FACTORY_VISION_PREVIEW,
    FACTORY_VISION_MOTION,
    FACTORY_VISION_COLOR,
} factory_vision_mode_t;

/** Primary colors recognized by color detection. */
typedef enum {
    FACTORY_VISION_RED,
    FACTORY_VISION_GREEN,
    FACTORY_VISION_BLUE,
} factory_vision_color_t;

/** Detector state for the current frame. */
typedef enum {
    FACTORY_VISION_READY,
    FACTORY_VISION_LEARNING,
    FACTORY_VISION_SCENE_CHANGED,
    FACTORY_VISION_UNAVAILABLE,
} factory_vision_status_t;

#define FACTORY_VISION_BOXES 4U /**< Maximum number of detection boxes per result. */

/** Bounding box in preview pixel coordinates. */
typedef struct {
    uint16_t x, y, w, h;
} factory_vision_box_t;

/** Detector status and valid bounding boxes for the current preview. */
typedef struct {
    factory_vision_status_t status;
    uint8_t count;
    factory_vision_box_t boxes[FACTORY_VISION_BOXES];
} factory_vision_result_t;

/** Opaque detector state stored in caller-owned workspace. */
typedef struct factory_vision factory_vision_t;

/**
 * @brief Get the storage needed for one detector.
 * @return Required workspace size in bytes.
 */
size_t factory_vision_workspace_size(void);

/**
 * @brief Initialize detector state in caller-owned memory.
 * @param[out] workspace Writable memory with the alignment provided by malloc.
 * @param[in] bytes Available workspace size in bytes.
 * @return Detector handle borrowing the workspace, or NULL for an invalid workspace.
 */
factory_vision_t *factory_vision_init(void *workspace, size_t bytes);

/**
 * @brief Discard detection history, such as after a camera orientation change.
 * @param[in,out] vision Detector handle.
 */
void factory_vision_reset(factory_vision_t *vision);

/**
 * @brief Provide camera motion for the motion detector.
 * @param[in,out] vision Detector handle.
 * @param[in] level 0 for still, 1 for handheld movement, or 2 for rapid movement or settling.
 */
void factory_vision_set_camera_motion(factory_vision_t *vision, unsigned level);

/**
 * @brief Process an already rotated and cropped RGB565 preview without allocating.
 *
 * Call serially for each workspace. Boxes use the same coordinates as the input frame.
 *
 * @param[in,out] vision Detector handle.
 * @param[in] pixels Packed RGB565 preview, before drawing overlays.
 * @param[in] count Number of available pixels.
 * @param[in] width Preview width in pixels, from 1 to 480.
 * @param[in] height Preview height in pixels, from 1 to 480.
 * @param[in] mode Preview, motion detection, or color detection.
 * @param[in] color Selected primary color.
 * @param[in] now_ms Monotonic time in milliseconds.
 * @param[out] result Required result, which can contain the previous detection between updates.
 * @return True when the result was recomputed, false in preview mode, between updates, or for invalid input.
 */
bool factory_vision_process(factory_vision_t *vision, const uint16_t *pixels, size_t count,
                            unsigned width, unsigned height, factory_vision_mode_t mode,
                            factory_vision_color_t color, uint32_t now_ms,
                            factory_vision_result_t *result);

/**
 * @brief Draw clipped detection boxes into the RGB565 preview after processing it.
 * @param[in,out] pixels Packed destination preview.
 * @param[in] count Number of available pixels.
 * @param[in] width Preview width in pixels, from 1 to 480.
 * @param[in] height Preview height in pixels, from 1 to 480.
 * @param[in] result Detection result for the same preview geometry.
 * @param[in] mode Detector mode used to produce the result.
 * @param[in] color Selected primary color in color mode.
 */
void factory_vision_draw(uint16_t *pixels, size_t count, unsigned width, unsigned height,
                         const factory_vision_result_t *result, factory_vision_mode_t mode,
                         factory_vision_color_t color);

#ifdef __cplusplus
}
#endif

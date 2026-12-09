// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Operation performed by the audio worker. */
typedef enum {
    FACTORY_AUDIO_IDLE,
    FACTORY_AUDIO_TONE,
    FACTORY_AUDIO_RECORD,
    FACTORY_AUDIO_PLAYBACK,
} factory_audio_operation_t;

/** Result of the most recent audio operation. */
typedef enum {
    FACTORY_AUDIO_OK,
    FACTORY_AUDIO_SETUP_ERROR,
    FACTORY_AUDIO_IO_ERROR,
    FACTORY_AUDIO_MEMORY_ERROR,
} factory_audio_error_t;

/** Current operation and progress published by the audio worker. */
typedef struct {
    factory_audio_operation_t operation;
    factory_audio_operation_t last_operation;
    factory_audio_error_t error;
    bool recorded;       /**< A temporary recording is available for playback. */
    uint8_t level;       /**< Relative input level from 0 to 100. */
    uint8_t progress;    /**< Current operation progress from 0 to 100 percent. */
    uint32_t generation; /**< Increments when an operation finishes or is canceled. */
} factory_audio_state_t;

/** Audio context owned by a single worker. */
typedef struct factory_audio factory_audio_t;

/**
 * @brief Allocate the audio context.
 *
 * Use it from one worker, which borrows the BSP codec and stores recordings in temporary PSRAM.
 *
 * @return An idle context or NULL if allocation fails.
 */
factory_audio_t *factory_audio_create(void);

/**
 * @brief Set output volume for the next tone or playback while idle.
 * @param[in,out] audio Audio context.
 * @param[in] percent Volume from 0 to 100. Other values are ignored.
 */
void factory_audio_set_volume(factory_audio_t *audio, uint8_t percent);

/**
 * @brief Stop active audio, erase the temporary recording, and free the context.
 * @param[in] audio Audio context to release, or NULL.
 */
void factory_audio_destroy(factory_audio_t *audio);

/**
 * @brief Start the requested operation while idle.
 *
 * Playback requires a recorded clip. Setup errors are published in the context state.
 *
 * @param[in,out] audio Audio context.
 * @param[in] operation Tone, recording, or playback request.
 */
void factory_audio_request(factory_audio_t *audio, factory_audio_operation_t operation);

/**
 * @brief Process the next codec block and update progress. May wait for codec I/O.
 * @param[in,out] audio Audio context.
 */
void factory_audio_tick(factory_audio_t *audio);

/**
 * @brief Stop the active operation. A successful partial recording remains playable.
 * @param[in,out] audio Audio context.
 */
void factory_audio_cancel(factory_audio_t *audio);

/**
 * @brief Read the current operation state from the owning worker.
 * @param[in] audio Valid audio context.
 * @return Borrowed state valid until the context is destroyed.
 */
const factory_audio_state_t *factory_audio_state(const factory_audio_t *audio);

#ifdef __cplusplus
}
#endif

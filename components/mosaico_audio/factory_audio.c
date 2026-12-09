// SPDX-License-Identifier: Apache-2.0
#include "factory_audio.h"

#include <stddef.h>
#include <string.h>

#include "bsp/esp_mosaico.h"
#include "esp_codec_dev.h"
#include "esp_heap_caps.h"
#include "esp_log.h"

#define AUDIO_RATE 16000U
#define AUDIO_CHUNK 320U
#define AUDIO_RECORD_SAMPLES (AUDIO_RATE * 3U)
#define AUDIO_TONE_SAMPLES (AUDIO_RATE * 5U / 4U)

struct factory_audio {
    factory_audio_state_t state;
    esp_codec_dev_handle_t codec;
    bool opened;
    bool output;
    uint8_t volume;
    int16_t *recording;
    size_t recorded_samples;
    size_t position;
    uint32_t phase;
    unsigned warmup;
    unsigned drain_samples;
    int16_t chunk[AUDIO_CHUNK];
};

static const char *TAG = "factory_audio";

static void close_codec(factory_audio_t *audio)
{
    if (!audio->codec || !audio->opened) {
        audio->codec = NULL;
        return;
    }
    if (audio->output && esp_codec_dev_set_out_mute(audio->codec, true) != ESP_CODEC_DEV_OK) {
        ESP_LOGW(TAG, "Speaker mute failed");
    }
    if (esp_codec_dev_close(audio->codec) != ESP_CODEC_DEV_OK) {
        ESP_LOGW(TAG, "Codec close failed");
        audio->state.error = FACTORY_AUDIO_IO_ERROR;
    }
    audio->codec = NULL;
    audio->opened = false;
}

static void finish(factory_audio_t *audio, factory_audio_error_t error)
{
    const factory_audio_operation_t operation = audio->state.operation;
    audio->state.error = error;
    close_codec(audio);
    if (operation == FACTORY_AUDIO_RECORD) {
        audio->state.recorded = audio->state.error == FACTORY_AUDIO_OK && audio->recorded_samples > 0U;
    }
    audio->state.last_operation = operation;
    audio->state.operation = FACTORY_AUDIO_IDLE;
    audio->state.level = 0;
    audio->state.generation++;
}

factory_audio_t *factory_audio_create(void)
{
    factory_audio_t *audio = heap_caps_calloc(1, sizeof(factory_audio_t), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (audio) {
        audio->volume = 100;
    }
    return audio;
}

void factory_audio_set_volume(factory_audio_t *audio, uint8_t percent)
{
    if (audio && audio->state.operation == FACTORY_AUDIO_IDLE && percent <= 100) {
        audio->volume = percent;
    }
}

void factory_audio_cancel(factory_audio_t *audio)
{
    if (!audio || audio->state.operation == FACTORY_AUDIO_IDLE) {
        return;
    }
    /* Stop finalizes only the samples actually captured, just like reaching
     * the time limit. Leaving the page still destroys and wipes the buffer. */
    finish(audio, FACTORY_AUDIO_OK);
}

void factory_audio_destroy(factory_audio_t *audio)
{
    if (audio) {
        factory_audio_cancel(audio);
        if (audio->recording) {
            memset(audio->recording, 0, AUDIO_RECORD_SAMPLES * sizeof(int16_t));
            heap_caps_free(audio->recording);
        }
        heap_caps_free(audio);
    }
}

void factory_audio_request(factory_audio_t *audio, factory_audio_operation_t operation)
{
    if (!audio || audio->state.operation != FACTORY_AUDIO_IDLE || operation == FACTORY_AUDIO_IDLE ||
            operation > FACTORY_AUDIO_PLAYBACK || (operation == FACTORY_AUDIO_PLAYBACK && !audio->state.recorded)) {
        return;
    }
    audio->state.operation = operation;
    audio->state.error = FACTORY_AUDIO_OK;
    audio->state.progress = 0;
    audio->state.level = 0;
    audio->position = 0;
    audio->phase = 0;
    audio->drain_samples = 0;
    if (operation == FACTORY_AUDIO_RECORD) {
        audio->state.recorded = false;
        audio->recorded_samples = 0;
        if (!audio->recording) {
            audio->recording = heap_caps_malloc(AUDIO_RECORD_SAMPLES * sizeof(int16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        }
        if (!audio->recording) {
            finish(audio, FACTORY_AUDIO_MEMORY_ERROR);
            return;
        }
    }
    audio->output = operation != FACTORY_AUDIO_RECORD;
    audio->codec = audio->output ? bsp_audio_codec_speaker_init() : bsp_audio_codec_microphone_init();
    esp_codec_dev_sample_info_t format = {.sample_rate = AUDIO_RATE, .bits_per_sample = 16, .channel = 1};
    if (!audio->codec) {
        finish(audio, FACTORY_AUDIO_SETUP_ERROR);
        return;
    }
    /* The codec API can enable I2S and mark the device open before a later
     * codec setup step fails. Every open attempt needs a matching close. */
    audio->opened = true;
    if (esp_codec_dev_open(audio->codec, &format) != ESP_CODEC_DEV_OK) {
        finish(audio, FACTORY_AUDIO_SETUP_ERROR);
        return;
    }
    int result;
    if (audio->output) {
        result = esp_codec_dev_set_out_vol(audio->codec, (operation == FACTORY_AUDIO_TONE ? 95 : 90) * audio->volume / 100);
        if (result == ESP_CODEC_DEV_OK) {
            result = esp_codec_dev_set_out_mute(audio->codec, audio->volume == 0);
        }
    } else {
        result = esp_codec_dev_set_in_gain(audio->codec, 24.0f);
        audio->warmup = 2U;
    }
    if (result != ESP_CODEC_DEV_OK) {
        finish(audio, FACTORY_AUDIO_SETUP_ERROR);
    }
}

static void tone(factory_audio_t *audio, size_t count)
{
    /* C5-E5-G5-C6 arpeggio, with short rests and softened note edges. */
    static const struct {
        uint16_t hz, samples;
    } notes[] = {
        {523, 2880}, {0, 800}, {659, 2880}, {0, 800},
        {784, 2880}, {0, 800}, {1047, 5760}, {0, 3200},
    };
    for (size_t i = 0; i < count; ++i) {
        size_t local = audio->position + i;
        unsigned note = 0;
        while (note + 1U < sizeof(notes) / sizeof(notes[0]) && local >= notes[note].samples) {
            local -= notes[note++].samples;
        }
        if (!notes[note].hz) {
            audio->chunk[i] = 0;
            continue;
        }
        if (local == 0) {
            audio->phase = 0;
        }
        audio->phase += (uint32_t)(((uint64_t)notes[note].hz << 32U) / AUDIO_RATE);
        const int32_t saw = (int32_t)(audio->phase >> 16U);
        const int32_t triangle = (saw < 32768 ? saw : 65535 - saw) - 16384;
        int32_t envelope = 1024 - (int32_t)(local * 300U / notes[note].samples);
        if (local < 96U) {
            envelope = envelope * (int32_t)local / 96;
        }
        const size_t left = notes[note].samples - local;
        if (left < 560U) {
            envelope = envelope * (int32_t)left / 560;
        }
        const int32_t sample = triangle * 24000 / 16384;
        audio->chunk[i] = (int16_t)(sample * envelope / 1024);
    }
}

void factory_audio_tick(factory_audio_t *audio)
{
    if (!audio || audio->state.operation == FACTORY_AUDIO_IDLE) {
        return;
    }
    if (audio->state.operation == FACTORY_AUDIO_PLAYBACK && audio->position == audio->recorded_samples) {
        /* I2S write queues DMA data. A 120ms silent tail is longer than the
         * BSP's 6x240-frame TX queue, so muting cannot cut recorded speech. */
        memset(audio->chunk, 0, sizeof(audio->chunk));
        if (esp_codec_dev_write(audio->codec, audio->chunk, sizeof(audio->chunk)) != ESP_CODEC_DEV_OK) {
            finish(audio, FACTORY_AUDIO_IO_ERROR);
            return;
        }
        audio->drain_samples += AUDIO_CHUNK;
        if (audio->drain_samples >= AUDIO_RATE * 3U / 25U) {
            finish(audio, FACTORY_AUDIO_OK);
        }
        return;
    }
    const bool recording = audio->state.operation == FACTORY_AUDIO_RECORD;
    const size_t total = recording ? AUDIO_RECORD_SAMPLES : audio->state.operation == FACTORY_AUDIO_TONE ?
                         AUDIO_TONE_SAMPLES : audio->recorded_samples;
    const size_t remaining = total - audio->position;
    const size_t count = remaining < AUDIO_CHUNK ? remaining : AUDIO_CHUNK;
    if (!count) {
        finish(audio, FACTORY_AUDIO_OK);
        return;
    }
    int result;
    if (recording) {
        result = esp_codec_dev_read(audio->codec, audio->chunk, (int)(count * sizeof(int16_t)));
        if (result == ESP_CODEC_DEV_OK && audio->warmup) {
            audio->warmup--;
            return;
        }
        if (result == ESP_CODEC_DEV_OK) {
            uint32_t peak = 0;
            for (size_t i = 0; i < count; ++i) {
                const int32_t sample = audio->chunk[i];
                const uint32_t magnitude = (uint32_t)(sample < 0 ? -sample : sample);
                if (magnitude > peak) {
                    peak = magnitude;
                }
            }
            /* A responsive input indicator, not a calibrated sound level. */
            audio->state.level = (uint8_t)(peak >= 8192U ? 100U : peak * 100U / 8192U);
            memcpy(audio->recording + audio->position, audio->chunk, count * sizeof(int16_t));
            audio->recorded_samples += count;
        }
    } else {
        if (audio->state.operation == FACTORY_AUDIO_TONE) {
            tone(audio, count);
        } else {
            /* Software-volume implementations may modify their input. */
            memcpy(audio->chunk, audio->recording + audio->position, count * sizeof(int16_t));
        }
        result = esp_codec_dev_write(audio->codec, audio->chunk, (int)(count * sizeof(int16_t)));
    }
    if (result != ESP_CODEC_DEV_OK) {
        finish(audio, FACTORY_AUDIO_IO_ERROR);
        return;
    }
    audio->position += count;
    audio->state.progress = (uint8_t)(audio->position * 100U / total);
    if (audio->position == total && audio->state.operation != FACTORY_AUDIO_PLAYBACK) {
        finish(audio, FACTORY_AUDIO_OK);
    }
}

const factory_audio_state_t *factory_audio_state(const factory_audio_t *audio)
{
    return &audio->state;
}

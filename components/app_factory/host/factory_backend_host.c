// SPDX-License-Identifier: Apache-2.0
#include "factory_backend.h"
#include "factory_diagnostics.h"
#include "factory_camera_facing.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <time.h>
#include <pthread.h>
#endif

#define GSP_BUNDLE_ENABLE_RAW_IDS
#include "bundle_gsp.h"

#define SIM_STORAGE_TOTAL (512ULL * 1024ULL * 1024ULL)
#define SIM_STORAGE_FREE (384ULL * 1024ULL * 1024ULL)

typedef struct {
    const char *name;
    const char *directory;
    bool folder;
    size_t size;
} sim_file_t;

static const sim_file_t files[] = {
    {"logs", "/nand", true, 0},
    {"device.txt", "/nand", false, 128},
    {"capture.bin", "/nand", false, 4096},
    {"boot.log", "/nand/logs", false, 64},
};

static struct {
    factory_snapshot_t state;
    factory_usb_state_t usb;
    esp_gsp_handle_t ui;
    uint64_t started_at;
    uint64_t eeprom_done_at;
    uint64_t idea_started_at;
    uint32_t idea_elapsed_ms;
    uint64_t audio_started_at;
    uint32_t audio_recorded_ms;
    uint64_t sleep_started_at;
    unsigned wake_input;
    factory_module_state_t camera_target;
    factory_module_state_t interact_target;
    size_t eeprom_target;
    factory_eeprom_slot_t eeprom_slot;
    bool eeprom_write;
    bool idea_formatted;
    bool input_sequence;
    bool camera_flip;
    bool camera_front, camera_preview_mirrored;
    uint8_t manual_leds;
    uint8_t file_indices[FACTORY_FILE_MAX];
} backend;

static void interact_apply_leds(uint8_t pressed)
{
    const uint8_t held = ((pressed & 1U) << 5) | ((pressed & 2U) << 3);
    const uint8_t previous = ((backend.state.interact.input.pressed & 1U) << 5) |
                             ((backend.state.interact.input.pressed & 2U) << 3);
    backend.manual_leds &= (uint8_t)~(previous & (uint8_t)~held);
    backend.state.interact.leds = backend.manual_leds | held;
    backend.state.interact.input.pressed = pressed;
}


static uint64_t clock_ms(void)
{
#ifdef _WIN32
    return GetTickCount64();
#else
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) {
        return 0;
    }
    return (uint64_t)now.tv_sec * 1000U + (uint64_t)now.tv_nsec / 1000000U;
#endif
}

/* Match the board's independent 20 ms sampler. A synchronous simulator draw
 * can delay UI ticks; it must not erase a double-click between snapshots. */
static struct {
    factory_key_t keys[FACTORY_KEY_COUNT];
    factory_activity_t activity;
    factory_camera_facing_filter_t camera_facing_filter;
    bool activity_enabled;
    uint64_t activity_magnetic_at;
    unsigned wake, source;
    bool running, stop;
#ifdef _WIN32
    CRITICAL_SECTION lock;
    HANDLE thread;
#else
    pthread_t thread;
#endif
} input_poller;
#ifndef _WIN32
static pthread_mutex_t input_lock = PTHREAD_MUTEX_INITIALIZER;
#endif
static void lock_input(void)
{
#ifdef _WIN32
    EnterCriticalSection(&input_poller.lock);
#else
    pthread_mutex_lock(&input_lock);
#endif
}
static void unlock_input(void)
{
#ifdef _WIN32
    LeaveCriticalSection(&input_poller.lock);
#else
    pthread_mutex_unlock(&input_lock);
#endif
}

/* Reuse the independent input sampler so a slow native render never erases
 * a physical-input fixture edge. The ordinary visual demo sequence is separate. */
static void sample_activity(uint64_t now)
{
    if (!input_poller.activity_enabled) return;
    unsigned camera = FACTORY_MODULE_READY, interact = FACTORY_MODULE_READY;
    const char *configured = getenv("FACTORY_SIM_MODULES");
    if (configured && (!strcmp(configured, "none") || !strcmp(configured, "error"))) camera = interact = 0;
    else if (configured && !strcmp(configured, "camera")) interact = 0;
    else if (configured && !strcmp(configured, "interact")) camera = 0;
    const char *module_path = getenv("FACTORY_SIM_MODULE_INPUT");
    FILE *module = module_path ? fopen(module_path, "r") : NULL;
    if (module) {
        unsigned left, right;
        if (fscanf(module, "%u %u", &left, &right) == 2) {camera = left; interact = right;}
        fclose(module);
    }
    unsigned left = 0, right = 0, motion = 0, light = 0;
    const char *key_path = getenv("FACTORY_SIM_INTERACT_INPUT");
    FILE *keys = key_path ? fopen(key_path, "r") : NULL;
    const bool valid_keys = keys && fscanf(keys, "%u %u %u %u", &left, &right, &motion, &light) == 4 && left < 2 && right < 2;
    if (keys) fclose(keys);
    factory_activity_keys(&input_poller.activity, valid_keys && interact == FACTORY_MODULE_READY ? 3 : 0,
                          (uint8_t)(left | (right << 1)), (uint32_t)now);
    if (now - input_poller.activity_magnetic_at < 100U) return;
    input_poller.activity_magnetic_at = now;
    int32_t samples[2][3] = {{0}};
    uint8_t axes = 0;
    const char *mag_path = getenv("FACTORY_SIM_MAGNETIC_INPUT");
    FILE *magnetic = mag_path ? fopen(mag_path, "r") : NULL;
    if (magnetic) {
        long values[6];
        if (fscanf(magnetic, "%ld %ld %ld %ld %ld %ld", &values[0], &values[1], &values[2],
                   &values[3], &values[4], &values[5]) == 6) {
            for (unsigned i = 0; i < 6; ++i) {
                if (values[i] >= -32767 && values[i] <= 32767) {
                    samples[i / 3][i % 3] = (int32_t)values[i];
                    axes |= (uint8_t)(1U << i);
                }
            }
        }
        fclose(magnetic);
    }
    const bool camera_ready = camera == FACTORY_MODULE_READY;
    const bool camera_attached = camera != FACTORY_MODULE_MISSING && camera != FACTORY_MODULE_ERROR;
    const uint8_t effective_axes = camera_ready ? axes : 0U;
    factory_activity_magnetic(&input_poller.activity, effective_axes, samples, (uint32_t)now);
    (void)factory_camera_facing_update(&input_poller.camera_facing_filter, camera_attached,
                                       effective_axes, samples, (uint32_t)now);
}
#ifdef _WIN32
static DWORD WINAPI poll_input(LPVOID ctx)
#else
static void *poll_input(void *ctx)
#endif
{
    const char *path = ctx;
    for (;;) {
        unsigned ai = 0, boot = 0, wake = 0, source = FACTORY_POWER_USB;
        FILE *file = path ? fopen(path, "r") : NULL;
        bool valid = file && fscanf(file, "%u %u %u %u", &ai, &boot, &wake, &source) == 4;
        if (file) fclose(file);
        lock_input();
        const bool stop = input_poller.stop;
        if (!stop) sample_activity(clock_ms());
        if (valid) {
            const uint64_t now = clock_ms();
            factory_key_sample(&input_poller.keys[FACTORY_KEY_AI], ai != 0, now);
            factory_key_sample(&input_poller.keys[FACTORY_KEY_BOOT], boot != 0, now);
            input_poller.wake = wake; input_poller.source = source;
        }
        unlock_input();
        if (stop) break;
#ifdef _WIN32
        Sleep(20);
#else
        struct timespec delay = {.tv_nsec = 20000000}; nanosleep(&delay, NULL);
#endif
    }
    return 0;
}

static bool start_input(void)
{
    const char *path = getenv("FACTORY_SIM_SYSTEM_INPUT");
    if (!path && !getenv("FACTORY_SIM_INTERACT_INPUT") && !getenv("FACTORY_SIM_MAGNETIC_INPUT")) return true;
    memset(&input_poller, 0, sizeof(input_poller));
    const factory_activity_config_t activity_config = {80, 12, 400, 400, 400, 600, 4};
    if (!factory_activity_init(&input_poller.activity, &activity_config)) return false;
    input_poller.source = FACTORY_POWER_USB;
#ifdef _WIN32
    InitializeCriticalSection(&input_poller.lock);
    input_poller.thread = CreateThread(NULL, 0, poll_input, (void *)path, 0, NULL);
    input_poller.running = input_poller.thread != NULL;
#else
    input_poller.running = pthread_create(&input_poller.thread, NULL, poll_input, (void *)path) == 0;
#endif
    return input_poller.running;
}

static void stop_input(void)
{
    if (!input_poller.running) return;
    lock_input(); input_poller.stop = true; unlock_input();
#ifdef _WIN32
    WaitForSingleObject(input_poller.thread, INFINITE);
    CloseHandle(input_poller.thread); DeleteCriticalSection(&input_poller.lock);
#else
    pthread_join(input_poller.thread, NULL);
#endif
    input_poller.running = false;
}

static void sim_wake(factory_wake_t reason)
{
    if (reason != FACTORY_WAKE_AI && reason != FACTORY_WAKE_TOUCH &&
            reason != FACTORY_WAKE_BOOT && reason != FACTORY_WAKE_USB) { return; }
    factory_system_state_t *s = &backend.state.system;
    if (s->sleeping) {
        s->sleeping = false;
        s->wake_reason = reason;
        ++s->wake_generation;
        for (unsigned i = 0; i < FACTORY_KEY_COUNT; ++i) {
            factory_key_consume(&s->keys[i]);
        }
        if (input_poller.running) {
            lock_input();
            for (unsigned i = 0; i < FACTORY_KEY_COUNT; ++i) factory_key_consume(&input_poller.keys[i]);
            unlock_input();
        }
        s->effective_brightness = factory_effective_brightness(&s->preferences, false);
    }
}

static void system_simulation(uint64_t now)
{
    factory_system_state_t *s = &backend.state.system;
    unsigned wake = 0, source = FACTORY_POWER_USB;
    if (input_poller.running) {
        const bool controlled_keys = getenv("FACTORY_SIM_SYSTEM_INPUT") != NULL;
        lock_input();
        if (controlled_keys) memcpy(s->keys, input_poller.keys, sizeof(s->keys));
        backend.state.activity = *factory_activity_state(&input_poller.activity);
        backend.state.camera_facing = input_poller.camera_facing_filter.facing;
        wake = input_poller.wake; source = input_poller.source;
        unlock_input();
        /* Interaction/magnetic fixtures do not own the body-key demo. */
        if (controlled_keys) {
            backend.state.keys.ai = s->keys[FACTORY_KEY_AI].down;
            backend.state.keys.boot = s->keys[FACTORY_KEY_BOOT].down;
        }
    }
    s->source = source <= FACTORY_POWER_BATTERY ? (factory_power_source_t)source : FACTORY_POWER_UNKNOWN;
    const bool usb = s->source == FACTORY_POWER_USB && !getenv("FACTORY_SIM_USB_POWER_ONLY");
    const bool inserted = factory_usb_update(&backend.usb, s, usb, false, now);
    if (s->sleeping && inserted) {
        sim_wake(FACTORY_WAKE_USB);
    }
    if (s->sleeping) {
        s->elapsed_seconds = (uint32_t)((now - backend.sleep_started_at) / 1000U);
        s->sleep_mode = s->source == FACTORY_POWER_USB ? FACTORY_SLEEP_USB :
            s->source == FACTORY_POWER_BATTERY ? FACTORY_SLEEP_LIGHT : FACTORY_SLEEP_UNKNOWN;
        if (s->sleep_mode == FACTORY_SLEEP_LIGHT) {
            s->light_sleep_ms = s->elapsed_seconds * 1000U;
            s->sleep_entries = s->elapsed_seconds;
        }
        if (now - backend.sleep_started_at > 600U) {
            if (s->keys[FACTORY_KEY_AI].down) {
                sim_wake(FACTORY_WAKE_AI);
            } else if (s->keys[FACTORY_KEY_BOOT].down) {
                sim_wake(FACTORY_WAKE_BOOT);
            } else if (wake != backend.wake_input && wake > 0 && wake <= FACTORY_WAKE_USB && wake != FACTORY_WAKE_IMU) {
                sim_wake((factory_wake_t)wake);
            }
        }
    }
    backend.wake_input = wake;
}

static uint16_t camera_pixels[FACTORY_CAMERA_WIDTH * FACTORY_CAMERA_HEIGHT];
static _Alignas(8) uint8_t vision_workspace[256U * 1024U];
static factory_vision_t *vision;
static uint64_t preview_at, invalidated_at;

static void draw_preview(const esp_gsp_canvas_surface_t *surface, void *ctx)
{
    (void)ctx;
    const uint64_t now = clock_ms();
    const bool flip = factory_camera_preview_flip_for(backend.state.camera_facing,
        backend.camera_flip, &backend.camera_front);
    if (flip != backend.camera_preview_mirrored) {
        factory_vision_reset(vision);
        backend.camera_preview_mirrored = flip;
        preview_at = 0;
    }
    if (!preview_at || now - preview_at >= 65U) {
        preview_at = now;
        const unsigned phase = (unsigned)((now - backend.started_at) / 70U) % 120U;
        const unsigned shift = phase < 60U ? phase : 120U - phase;
        for (unsigned y = 0; y < FACTORY_CAMERA_HEIGHT; ++y) for (unsigned x = 0; x < FACTORY_CAMERA_WIDTH; ++x) {
            const unsigned px = flip ? FACTORY_CAMERA_WIDTH - 1U - x : x;
            uint16_t pixel = backend.state.camera_flash ? 0x738e : 0x4a69;
            if (px >= 42U + shift && px < 108U + shift && y >= 48U && y < 110U) pixel = backend.state.camera_flash ? 0xfbaa : 0xf986;
            if (px >= 186U && px < 246U && y >= 145U && y < 202U) pixel = backend.state.camera_flash ? 0x6f8e : 0x2ee6;
            if (px >= 312U && px < 374U && y >= 64U && y < 132U) pixel = backend.state.camera_flash ? 0x647f : 0x22df;
            camera_pixels[y * FACTORY_CAMERA_WIDTH + x] = pixel;
        }
        if (!vision) vision = factory_vision_init(vision_workspace, sizeof(vision_workspace));
        factory_vision_process(vision, camera_pixels, FACTORY_CAMERA_WIDTH * FACTORY_CAMERA_HEIGHT,
            FACTORY_CAMERA_WIDTH, FACTORY_CAMERA_HEIGHT, backend.state.camera_mode, backend.state.camera_color,
            (uint32_t)now, &backend.state.camera_detection);
        factory_vision_draw(camera_pixels, FACTORY_CAMERA_WIDTH * FACTORY_CAMERA_HEIGHT,
            FACTORY_CAMERA_WIDTH, FACTORY_CAMERA_HEIGHT, &backend.state.camera_detection,
            backend.state.camera_mode, backend.state.camera_color);
    }
    if ((unsigned)surface->x + surface->width > FACTORY_CAMERA_WIDTH ||
            (unsigned)surface->y + surface->height > FACTORY_CAMERA_HEIGHT) return;
    for (unsigned y = 0; y < surface->height; ++y)
        memcpy((uint8_t *)surface->pixels + y * surface->stride_bytes,
               camera_pixels + ((unsigned)surface->y + y) * FACTORY_CAMERA_WIDTH + (unsigned)surface->x,
               surface->width * sizeof(uint16_t));
}

static bool file_fault(const char *stage)
{
    const char *fault = getenv("FACTORY_SIM_FILE_ERROR");
    return fault && !strcmp(fault, stage);
}

static uint32_t eeprom_delay_ms(void)
{
    const char *configured = getenv("FACTORY_SIM_EEPROM_DELAY_MS");
    if (configured) {
        char *end = NULL;
        const unsigned long delay = strtoul(configured, &end, 10);
        if (end != configured && *end == '\0' && delay >= 300U && delay <= 10000U) {
            return (uint32_t)delay;
        }
    }
    return 300U;
}

static void file_completion(factory_command_t command, bool ok)
{
    if (command == FACTORY_CMD_NAND_SELECT) {
        backend.state.file_selection_ok = ok;
        backend.state.file_selection_generation++;
    } else if (command == FACTORY_CMD_NAND_DELETE) {
        backend.state.file_delete_ok = ok;
        backend.state.file_delete_generation++;
    }
}

static void invalidate_files(const char *message)
{
    backend.state.files_valid = false;
    backend.state.file_count = 0;
    backend.state.selected_file = -1;
    memset(backend.state.files, 0, sizeof(backend.state.files));
    backend.state.file_content[0] = '\0';
    snprintf(backend.state.nand_status, sizeof(backend.state.nand_status), "%s", message);
}

static bool scan_files(void)
{
    backend.state.storage_valid = true;
    backend.state.storage_checked = true;
    backend.state.storage_total_bytes = SIM_STORAGE_TOTAL;
    backend.state.storage_free_bytes = SIM_STORAGE_FREE;
    snprintf(backend.state.storage_status, sizeof(backend.state.storage_status), "Storage ready (simulated)");
    if (file_fault("scan")) {
        invalidate_files("Directory scan failed (simulated)");
        return false;
    }
    backend.state.file_count = 0;
    backend.state.selected_file = -1;
    memset(backend.state.files, 0, sizeof(backend.state.files));
    for (size_t i = 0; i < sizeof(files) / sizeof(files[0]); ++i) {
        if (strcmp(backend.state.nand_path, files[i].directory)) {
            continue;
        }
        const size_t index = backend.state.file_count++;
        backend.file_indices[index] = (uint8_t)i;
        factory_file_t *file = &backend.state.files[index];
        snprintf(file->name, sizeof(file->name), "%s", files[i].name);
        file->directory = files[i].folder;
        file->size = files[i].size;
    }
    backend.state.files_valid = true;
    snprintf(backend.state.nand_status, sizeof(backend.state.nand_status), "%u items", (unsigned)backend.state.file_count);
    snprintf(backend.state.file_content, sizeof(backend.state.file_content), "Select a file");
    return true;
}

static void update_simulation(void)
{
    const uint64_t now = clock_ms();
    factory_idea_state_t *idea = &backend.state.idea;
    if (idea->busy) {
        const uint64_t age = now - backend.idea_started_at;
        backend.idea_elapsed_ms = (uint32_t)age;
        idea->total = 100;
        idea->completed = age >= 1500U ? 100U : age / 15U;
        idea->phase = age < 200U ? FACTORY_IDEA_CHECKING : age < 1000U ? FACTORY_IDEA_COPYING :
                      age < 1400U ? FACTORY_IDEA_VERIFYING : FACTORY_IDEA_COMMITTING;
        if (age >= 1600U) {
            const char *fault = backend.idea_formatted ? NULL : getenv("FACTORY_SIM_IDEA_ERROR");
            idea->error = fault && !strcmp(fault, "space") ? FACTORY_IDEA_ERR_FULL :
                          fault && !strcmp(fault, "record") ? FACTORY_IDEA_ERR_RECORD : fault ? -1 : 0;
            idea->copy_saved = !idea->error || idea->error == FACTORY_IDEA_ERR_RECORD ||
                               (fault && !strcmp(fault, "close"));
            if (!idea->error && factory_locale_reset_selection() != 0) idea->error = FACTORY_IDEA_ERR_RECORD;
            idea->saved = idea->error == 0;
            idea->busy = false;
            idea->phase = idea->saved ? FACTORY_IDEA_SAVED : FACTORY_IDEA_FAILED;
            ++idea->generation;
        }
    }
    const uint64_t elapsed = now - backend.started_at;
    const char *imu = getenv("FACTORY_SIM_IMU");
    backend.state.imu_checked = true;
    backend.state.imu_available = !imu || strcmp(imu, "missing");
    backend.state.accel_mg[0] = imu && !strcmp(imu, "fixed") ? 0 : (int16_t)((int32_t)(elapsed / 10U % 2000U) - 1000);
    backend.state.accel_mg[1] = imu && !strcmp(imu, "fixed") ? 0 : (int16_t)((int32_t)(elapsed / 13U % 2000U) - 1000);
    backend.state.accel_mg[2] = 1000;
    factory_audio_state_t *audio = &backend.state.audio;
    if (audio->operation != FACTORY_AUDIO_IDLE) {
        const uint64_t duration = audio->operation == FACTORY_AUDIO_TONE ? 1250U :
                                  audio->operation == FACTORY_AUDIO_PLAYBACK ? backend.audio_recorded_ms + 120U : 3000U;
        const uint64_t age = now - backend.audio_started_at;
        const uint64_t content_duration = audio->operation == FACTORY_AUDIO_PLAYBACK ? backend.audio_recorded_ms : duration;
        audio->progress = (uint8_t)(age >= content_duration ? 100U : age * 100U / content_duration);
        audio->level = audio->operation == FACTORY_AUDIO_RECORD ? (uint8_t)(12U + age / 37U % 78U) : 0;
        const char *fault = getenv("FACTORY_SIM_AUDIO_ERROR");
        if (fault && !strcmp(fault, "setup")) {
            audio->error = FACTORY_AUDIO_SETUP_ERROR;
        } else if (fault && !strcmp(fault, "io") && age > 300U) {
            audio->error = FACTORY_AUDIO_IO_ERROR;
        }
        if (age >= duration || audio->error != FACTORY_AUDIO_OK) {
            if (audio->operation == FACTORY_AUDIO_RECORD) {
                audio->recorded = audio->error == FACTORY_AUDIO_OK;
                backend.audio_recorded_ms = audio->recorded ? 3000U : 0U;
            }
            audio->last_operation = audio->operation;
            audio->operation = FACTORY_AUDIO_IDLE;
            audio->level = 0;
            audio->generation++;
        }
    }
    backend.state.camera_module = elapsed < 700U ? FACTORY_MODULE_RECOGNIZING : backend.camera_target;
    backend.state.interact_module = elapsed < 700U ? FACTORY_MODULE_RECOGNIZING : backend.interact_target;
    /* Host-only discovery fixture, independent of page-owned hardware. */
    const char *module_path = getenv("FACTORY_SIM_MODULE_INPUT");
    FILE *modules = module_path ? fopen(module_path, "r") : NULL;
    if (modules) {
        unsigned camera, interact;
        if (fscanf(modules, "%u %u", &camera, &interact) == 2 &&
                camera <= FACTORY_MODULE_ERROR && interact <= FACTORY_MODULE_ERROR) {
            backend.state.camera_module = (factory_module_state_t)camera;
            backend.state.interact_module = (factory_module_state_t)interact;
        }
        fclose(modules);
    }
    backend.state.camera_available = backend.state.page == FACTORY_PAGE_CAMERA && backend.state.camera_module == FACTORY_MODULE_READY;
    /* Host-only link fixture: absent, ready, failed stream, proven right port. */
    const char *link_path = getenv("FACTORY_SIM_CAMERA_LINK");
    if (link_path) {
        FILE *link = fopen(link_path, "r");
        unsigned state = 0;
        if (link) {
            if (fscanf(link, "%u", &state) != 1 || state > 3U) { state = 0; }
            fclose(link);
        }
        backend.state.camera_module = state ? FACTORY_MODULE_READY : FACTORY_MODULE_MISSING;
        backend.state.camera_wrong_slot = state == 3U;
        /* The port proof only runs while the right slot reads empty. */
        if (state == 3U) { backend.state.interact_module = FACTORY_MODULE_MISSING; }
        backend.state.camera_available = backend.state.page == FACTORY_PAGE_CAMERA && state == 1U;
        backend.state.camera_error = state == 2U ? 0x107 : 0;
    }
    backend.state.interact_available = backend.state.page == FACTORY_PAGE_INTERACT && backend.state.interact_module == FACTORY_MODULE_READY;
    if (backend.input_sequence) {
        const unsigned step = (unsigned)(elapsed / 600U) % 4U;
        backend.state.keys.ai = step == 1U;
        backend.state.keys.boot = step == 2U;
        backend.state.interact.key_l = step == 1U;
        backend.state.interact.key_r = step == 2U;
        backend.state.interact.pir = step == 3U;
        backend.state.interact.light = (uint8_t)((elapsed / 80U) % 101U);
    }
    /* Host-only physical module inputs, supplied atomically by the preview. */
    const char *interact_path = getenv("FACTORY_SIM_INTERACT_INPUT");
    FILE *interact = interact_path ? fopen(interact_path, "r") : NULL;
    if (interact) {
        unsigned left, right, motion, light, left_source = 0, right_source = 0;
        const int fields = fscanf(interact, "%u %u %u %u %u %u", &left, &right, &motion, &light, &left_source, &right_source);
        if ((fields == 4 || fields == 6) && left <= 1U && right <= 1U && motion <= 1U && light <= 100U &&
                left_source <= 1U && right_source <= 1U) {
            const bool available = backend.state.interact_available;
            backend.state.interact.key_l = available && left;
            backend.state.interact.key_r = available && right;
            backend.state.interact.input.source[0] = (uint8_t)left_source;
            backend.state.interact.input.source[1] = (uint8_t)right_source;
            backend.state.interact.pir = available && motion;
            backend.state.interact.light = (uint8_t)light;
        }
        fclose(interact);
    }
    if (!backend.state.interact_available) {
        backend.state.interact.key_l = backend.state.interact.key_r = false;
        backend.manual_leds = 0;
    }
    interact_apply_leds((uint8_t)(backend.state.interact.key_l | backend.state.interact.key_r << 1));
    system_simulation(now);
    if (backend.state.eeprom_busy && now >= backend.eeprom_done_at) {
        backend.state.eeprom_busy = false;
        backend.state.eeprom_result = FACTORY_EEPROM_OK;
        snprintf(backend.state.eeprom_status, sizeof(backend.state.eeprom_status), "%s OK (simulated)",
                 backend.eeprom_write ? "Write and verify" : "Read");
        snprintf(backend.state.eeprom_data, sizeof(backend.state.eeprom_data),
                 "Address: 0x%02X\nType: 0x%02X\nName: %s\nHW: 1.2\nSW: 1.0",
                 backend.eeprom_slot == FACTORY_EEPROM_SLOT_LEFT ? 0x50U : 0x51U,
                 (unsigned)factory_eeprom_profile_info(backend.eeprom_target)->type,
                 factory_eeprom_profile_info(backend.eeprom_target)->name);
    }
}

int factory_backend_start(esp_gsp_handle_t ui)
{
    memset(&backend, 0, sizeof(backend));
    backend.state.idea.checked = true;
    if (!start_input()) return -1;
    backend.ui = ui;
    backend.started_at = clock_ms();
    backend.state.selected_file = -1;
    backend.state.language = factory_locale_load(&backend.state.language_required);
    backend.state.system.preferences = factory_preferences_default();
    backend.state.system.effective_brightness = 80;
    backend.state.system.settings_saved = true;
    backend.state.system.dfs_enabled = true;
    backend.state.system.imu_wake_ready = false;
    backend.camera_target = FACTORY_MODULE_READY;
    backend.interact_target = FACTORY_MODULE_READY;
    const char *modules = getenv("FACTORY_SIM_MODULES");
    if (modules && !strcmp(modules, "none")) {
        backend.camera_target = backend.interact_target = FACTORY_MODULE_MISSING;
    } else if (modules && !strcmp(modules, "camera")) {
        backend.interact_target = FACTORY_MODULE_MISSING;
    } else if (modules && !strcmp(modules, "interact")) {
        backend.camera_target = FACTORY_MODULE_MISSING;
    } else if (modules && !strcmp(modules, "error")) {
        backend.camera_target = backend.interact_target = FACTORY_MODULE_ERROR;
    }
    const char *sequence = getenv("FACTORY_SIM_INPUT_SEQUENCE");
    backend.input_sequence = sequence && !strcmp(sequence, "1");
    backend.state.interact.light = 42;
    snprintf(backend.state.interact.status, sizeof(backend.state.interact.status), "Simulator");
    snprintf(backend.state.interact.ir_status, sizeof(backend.state.interact.ir_status), "OFF");
    snprintf(backend.state.camera_status, sizeof(backend.state.camera_status), "Simulated preview");
    snprintf(backend.state.eeprom_status, sizeof(backend.state.eeprom_status), "Ready");
    snprintf(backend.state.nand_path, sizeof(backend.state.nand_path), "/nand");
    snprintf(backend.state.nand_status, sizeof(backend.state.nand_status), "Not mounted");
    snprintf(backend.state.storage_status, sizeof(backend.state.storage_status), "Not mounted");
    snprintf(backend.state.file_content, sizeof(backend.state.file_content), "Select a file");
    update_simulation();
    return esp_gsp_canvas_set_draw_cb(ui, GSP_FACTORY_BIND_CAMERA_CANVAS, draw_preview, NULL) == ESP_GSP_OK ? 0 : -1;
}

void factory_backend_ui_ready(void)
{
    /* The host backend has no blocking peripheral initialization. */
}

void factory_backend_set_activity_enabled(bool enabled)
{
    if (!input_poller.running) return;
    lock_input();
    if (enabled != input_poller.activity_enabled) {
        factory_activity_reset(&input_poller.activity);
        factory_camera_facing_reset(&input_poller.camera_facing_filter);
        input_poller.activity_enabled = enabled;
    }
    unlock_input();
}

void factory_backend_stop(void)
{
    stop_input();
    if (backend.ui) {
        (void)esp_gsp_canvas_stop(backend.ui, GSP_FACTORY_BIND_CAMERA_CANVAS);
    }
    memset(&backend, 0, sizeof(backend));
}

void factory_backend_set_page(factory_page_t page)
{
    if (backend.state.idea.busy) return;
    if ((unsigned)page > FACTORY_PAGE_SLEEP || backend.state.page == page || backend.state.eeprom_busy) {
        return;
    }
    if (backend.state.page == FACTORY_PAGE_CAMERA) {
        backend.state.camera_flash = false;
        factory_vision_reset(vision); preview_at = 0;
    }
    if (backend.state.page == FACTORY_PAGE_INTERACT) {
        backend.state.interact.leds = 0;
        backend.state.interact.input.pressed = 0;
        backend.manual_leds = 0;
    }
    if (backend.state.page == FACTORY_PAGE_AUDIO) {
        memset(&backend.state.audio, 0, sizeof(backend.state.audio));
    }
    if (page == FACTORY_PAGE_CAMERA) {
        backend.state.camera_mode = FACTORY_VISION_MOTION;
        memset(&backend.state.camera_detection, 0, sizeof(backend.state.camera_detection));
        backend.state.camera_detection_us = 0;
        factory_vision_reset(vision);
    }
    backend.state.page = page;
    factory_system_state_t *s = &backend.state.system;
    s->sleeping = page == FACTORY_PAGE_SLEEP;
    if (s->sleeping) {
        s->wake_reason = FACTORY_WAKE_NONE;
        backend.sleep_started_at = clock_ms();
        s->elapsed_seconds = s->light_sleep_ms = s->sleep_entries = 0;
    }
    s->effective_brightness = factory_effective_brightness(&s->preferences, s->sleeping);
    update_simulation();
    if (page == FACTORY_PAGE_CAMERA && backend.ui) {
        (void)esp_gsp_canvas_invalidate(backend.ui, GSP_FACTORY_BIND_CAMERA_CANVAS);
    } else if (page == FACTORY_PAGE_NAND) {
        scan_files();
    }
}

static bool command_page(factory_command_t command, factory_page_t *out_page)
{
    switch (command) {
    case FACTORY_CMD_BRIGHTNESS:
    case FACTORY_CMD_VOLUME:
    case FACTORY_CMD_ECO:
    case FACTORY_CMD_AUTO_SLEEP:
    case FACTORY_CMD_LANGUAGE: *out_page = FACTORY_PAGE_SETTINGS; return true;
    case FACTORY_CMD_WAKE: *out_page = FACTORY_PAGE_SLEEP; return true;
    case FACTORY_CMD_AUDIO_TONE:
    case FACTORY_CMD_AUDIO_RECORD:
    case FACTORY_CMD_AUDIO_PLAYBACK:
    case FACTORY_CMD_AUDIO_STOP: *out_page = FACTORY_PAGE_AUDIO; return true;
    case FACTORY_CMD_INTERACT_LED:
    case FACTORY_CMD_INTERACT_IR: *out_page = FACTORY_PAGE_INTERACT; return true;
    case FACTORY_CMD_CAMERA_FLASH:
    case FACTORY_CMD_CAMERA_FLIP:
    case FACTORY_CMD_CAMERA_CAPTURE:
    case FACTORY_CMD_CAMERA_MODE:
    case FACTORY_CMD_CAMERA_COLOR: *out_page = FACTORY_PAGE_CAMERA; return true;
    case FACTORY_CMD_EEPROM_PREV:
    case FACTORY_CMD_EEPROM_NEXT:
    case FACTORY_CMD_EEPROM_SELECT:
    case FACTORY_CMD_EEPROM_SLOT:
    case FACTORY_CMD_EEPROM_READ:
    case FACTORY_CMD_EEPROM_WRITE: *out_page = FACTORY_PAGE_EEPROM; return true;
    case FACTORY_CMD_NAND_UP:
    case FACTORY_CMD_NAND_REFRESH:
    case FACTORY_CMD_NAND_SELECT: *out_page = FACTORY_PAGE_NAND; return true;
    default: return false;
    }
}

void factory_backend_command(factory_command_t command, uint32_t arg)
{
    if (backend.state.idea.busy) return;
    factory_page_t expected_page;
    if (!command_page(command, &expected_page)) {
        return;
    }
    if (expected_page != backend.state.page) {
        file_completion(command, false);
        return;
    }
    update_simulation();
    if (command == FACTORY_CMD_WAKE) {
        sim_wake((factory_wake_t)arg);
        return;
    }
    if (command == FACTORY_CMD_LANGUAGE) {
        const int err = arg <= FACTORY_LANGUAGE_EN ? factory_locale_save((factory_language_t)arg) : -1;
        if (err == 0) {
            backend.state.language = (factory_language_t)arg;
            backend.state.language_required = false;
        }
        backend.state.language_error = err;
        backend.state.language_generation++;
        return;
    }
    if (expected_page == FACTORY_PAGE_SETTINGS) {
        factory_preferences_set(&backend.state.system.preferences,
            command == FACTORY_CMD_BRIGHTNESS ? FACTORY_SETTING_BRIGHTNESS :
            command == FACTORY_CMD_VOLUME ? FACTORY_SETTING_VOLUME :
            command == FACTORY_CMD_AUTO_SLEEP ? FACTORY_SETTING_AUTO_SLEEP : FACTORY_SETTING_ECO, arg);
        backend.state.system.effective_brightness = factory_effective_brightness(&backend.state.system.preferences, false);
        return;
    }
    if (expected_page == FACTORY_PAGE_AUDIO) {
        factory_audio_state_t *audio = &backend.state.audio;
        if (command == FACTORY_CMD_AUDIO_STOP) {
            if (audio->operation == FACTORY_AUDIO_IDLE) return;
            if (audio->operation == FACTORY_AUDIO_RECORD) {
                const uint64_t elapsed = clock_ms() - backend.audio_started_at;
                backend.audio_recorded_ms = elapsed > 40U ? (uint32_t)(elapsed < 3000U ? elapsed - 40U : 3000U) : 0U;
                audio->recorded = backend.audio_recorded_ms > 0U && audio->error == FACTORY_AUDIO_OK;
            }
            audio->last_operation = audio->operation;
            audio->operation = FACTORY_AUDIO_IDLE;
            audio->level = 0;
            audio->generation++;
        } else if (audio->operation == FACTORY_AUDIO_IDLE &&
                   (command != FACTORY_CMD_AUDIO_PLAYBACK || audio->recorded)) {
            audio->operation = command == FACTORY_CMD_AUDIO_TONE ? FACTORY_AUDIO_TONE :
                               command == FACTORY_CMD_AUDIO_RECORD ? FACTORY_AUDIO_RECORD : FACTORY_AUDIO_PLAYBACK;
            audio->error = FACTORY_AUDIO_OK;
            audio->progress = 0;
            audio->level = 0;
            if (audio->operation == FACTORY_AUDIO_RECORD) {
                audio->recorded = false;
                backend.audio_recorded_ms = 0;
            }
            backend.audio_started_at = clock_ms();
        }
        return;
    }
    if (expected_page == FACTORY_PAGE_EEPROM && backend.state.eeprom_busy) {
        return;
    }
    switch (command) {
    case FACTORY_CMD_INTERACT_LED:
        if (backend.state.interact_available && arg < 6U) {
            backend.manual_leds ^= (uint8_t)(1U << arg);
            interact_apply_leds(backend.state.interact.input.pressed);
        }
        break;
    case FACTORY_CMD_INTERACT_IR:
        snprintf(backend.state.interact.ir_status, sizeof(backend.state.interact.ir_status), "%s", backend.state.interact_available ? "SENT" : "FAIL");
        break;
    case FACTORY_CMD_CAMERA_FLASH:
        if (backend.state.camera_available) {
            backend.state.camera_flash = !backend.state.camera_flash;
            (void)esp_gsp_canvas_invalidate(backend.ui, GSP_FACTORY_BIND_CAMERA_CANVAS);
        }
        break;
    case FACTORY_CMD_CAMERA_FLIP:
        if (backend.state.camera_available) {
            backend.camera_flip = !backend.camera_flip;
            factory_vision_reset(vision); preview_at = 0;
            (void)esp_gsp_canvas_invalidate(backend.ui, GSP_FACTORY_BIND_CAMERA_CANVAS);
        }
        break;
    case FACTORY_CMD_CAMERA_MODE:
    case FACTORY_CMD_CAMERA_COLOR:
        if ((command == FACTORY_CMD_CAMERA_MODE && arg <= FACTORY_VISION_COLOR) ||
                (command == FACTORY_CMD_CAMERA_COLOR && arg <= FACTORY_VISION_BLUE)) {
            const bool unchanged = command == FACTORY_CMD_CAMERA_MODE ? backend.state.camera_mode == (factory_vision_mode_t)arg :
                backend.state.camera_mode == FACTORY_VISION_COLOR && backend.state.camera_color == (factory_vision_color_t)arg;
            if (unchanged) break;
            if (command == FACTORY_CMD_CAMERA_MODE) backend.state.camera_mode = (factory_vision_mode_t)arg;
            else { backend.state.camera_mode = FACTORY_VISION_COLOR; backend.state.camera_color = (factory_vision_color_t)arg; }
            factory_vision_reset(vision); preview_at = 0;
            memset(&backend.state.camera_detection, 0, sizeof(backend.state.camera_detection));
            (void)esp_gsp_canvas_invalidate(backend.ui, GSP_FACTORY_BIND_CAMERA_CANVAS);
        }
        break;
    case FACTORY_CMD_CAMERA_CAPTURE:
        backend.state.camera_check_generation++;
        backend.state.camera_check_ok = backend.state.camera_available;
        snprintf(backend.state.camera_status, sizeof(backend.state.camera_status), "%s", backend.state.camera_available ? "Live frame OK (simulated)" : "Camera unavailable");
        break;
    case FACTORY_CMD_EEPROM_PREV:
    case FACTORY_CMD_EEPROM_NEXT:
    case FACTORY_CMD_EEPROM_SELECT: {
        size_t profile = arg;
        if (command == FACTORY_CMD_EEPROM_PREV) {
            profile = (backend.state.eeprom_profile + factory_backend_profile_count() - 1U) % factory_backend_profile_count();
        } else if (command == FACTORY_CMD_EEPROM_NEXT) {
            profile = (backend.state.eeprom_profile + 1U) % factory_backend_profile_count();
        }
        const bool valid = profile < factory_backend_profile_count();
        backend.state.eeprom_profile = valid ? profile : FACTORY_EEPROM_PROFILE_COUNT;
        backend.state.eeprom_slot = valid ? factory_eeprom_profile_info(profile)->fixed_slot : FACTORY_EEPROM_SLOT_UNSELECTED;
        backend.state.eeprom_result = valid ? FACTORY_EEPROM_IDLE : FACTORY_EEPROM_ERROR;
        snprintf(backend.state.eeprom_status, sizeof(backend.state.eeprom_status), "%s", valid ? "Ready" : "Unsupported EEPROM profile");
        backend.state.eeprom_data[0] = '\0';
        break;
    }
    case FACTORY_CMD_EEPROM_SLOT:
        if (factory_eeprom_target_valid(backend.state.eeprom_profile, (factory_eeprom_slot_t)arg)) {
            backend.state.eeprom_slot = (factory_eeprom_slot_t)arg;
            backend.state.eeprom_result = FACTORY_EEPROM_IDLE;
            snprintf(backend.state.eeprom_status, sizeof(backend.state.eeprom_status), "Ready");
            backend.state.eeprom_data[0] = '\0';
        }
        break;
    case FACTORY_CMD_EEPROM_READ:
    case FACTORY_CMD_EEPROM_WRITE:
        if (!factory_eeprom_target_valid(backend.state.eeprom_profile, backend.state.eeprom_slot) ||
                (command == FACTORY_CMD_EEPROM_WRITE && arg != factory_eeprom_target_token(backend.state.eeprom_profile, backend.state.eeprom_slot))) {
            backend.state.eeprom_result = FACTORY_EEPROM_ERROR;
            snprintf(backend.state.eeprom_status, sizeof(backend.state.eeprom_status), "Review the selected EEPROM target");
            break;
        }
        backend.eeprom_target = backend.state.eeprom_profile;
        backend.eeprom_slot = backend.state.eeprom_slot;
        backend.eeprom_write = command == FACTORY_CMD_EEPROM_WRITE;
        backend.eeprom_done_at = clock_ms() + eeprom_delay_ms();
        backend.state.eeprom_busy = true;
        backend.state.eeprom_writing = backend.eeprom_write;
        backend.state.eeprom_result = FACTORY_EEPROM_BUSY;
        snprintf(backend.state.eeprom_status, sizeof(backend.state.eeprom_status), "%s", backend.eeprom_write ? "Writing and verifying" : "Reading EEPROM");
        break;
    case FACTORY_CMD_NAND_UP:
        snprintf(backend.state.nand_path, sizeof(backend.state.nand_path), "/nand");
        scan_files();
        break;
    case FACTORY_CMD_NAND_REFRESH: scan_files(); break;
    case FACTORY_CMD_NAND_SELECT:
        backend.state.selected_file = -1;
        backend.state.file_content[0] = '\0';
        if (!backend.state.files_valid || arg >= backend.state.file_count ||
                !backend.state.files[arg].directory || file_fault("select")) {
            snprintf(backend.state.nand_status, sizeof(backend.state.nand_status), "File selection failed (simulated)");
            file_completion(FACTORY_CMD_NAND_SELECT, false);
        } else {
            const size_t file_index = backend.file_indices[arg];
            snprintf(backend.state.nand_path, sizeof(backend.state.nand_path), "/nand/%s", files[file_index].name);
            const bool ok = scan_files();
            file_completion(FACTORY_CMD_NAND_SELECT, ok);
        }
        break;
    default: break;
    }
}

int factory_backend_save_idea(void)
{
    if (backend.state.idea.busy || backend.state.eeprom_busy || backend.state.page == FACTORY_PAGE_KEYS ||
        backend.state.page == FACTORY_PAGE_SLEEP || backend.state.system.sleeping) return -1;
    backend.state.idea.reused = backend.state.idea.saved;
    backend.state.idea.saved = false;
    backend.state.idea.copy_saved = false;
    backend.state.idea.busy = true;
    backend.state.idea.error = 0;
    backend.state.idea.phase = FACTORY_IDEA_CHECKING;
    backend.state.idea.completed = backend.state.idea.total = 0;
    backend.idea_started_at = clock_ms();
    backend.idea_elapsed_ms = 0;
    return 0;
}

int factory_backend_format_and_save_idea(void)
{
    if (backend.state.idea.phase != FACTORY_IDEA_FAILED || backend.state.idea.saved ||
        backend.state.idea.copy_saved || backend.state.idea.error == FACTORY_IDEA_ERR_RECORD) return -1;
    const int err = factory_backend_save_idea();
    if (!err) {
        backend.idea_formatted = true;
        backend.state.idea.phase = FACTORY_IDEA_FORMATTING;
    }
    return err;
}

void factory_backend_read_keys(factory_key_t out[FACTORY_KEY_COUNT])
{
    system_simulation(clock_ms());
    memcpy(out, backend.state.system.keys, sizeof(backend.state.system.keys));
}

void factory_backend_snapshot(factory_snapshot_t *out)
{
    if (out) {
        update_simulation();
        const uint64_t now = clock_ms();
        if (backend.state.page == FACTORY_PAGE_CAMERA && backend.state.camera_available && now - invalidated_at >= 80U) {
            invalidated_at = now;
            (void)esp_gsp_canvas_invalidate(backend.ui, GSP_FACTORY_BIND_CAMERA_CANVAS);
        }
        *out = backend.state;
    }
}

int factory_backend_interact_diagnostics(char *out, size_t capacity)
{
    return factory_interact_input_format(&backend.state.interact.input, out, capacity);
}

int factory_backend_diagnostics(char *out, size_t capacity)
{
    update_simulation();
    return factory_format_snapshot(&backend.state, out, capacity);
}

int factory_backend_idea_diagnostics(char *out, size_t capacity)
{
    update_simulation();
    return factory_format_idea_snapshot(&backend.state.idea, backend.idea_elapsed_ms, out, capacity);
}

int factory_backend_enter_vibe(void)
{
    /* Keep the simulator alive after accepting the restart intent. */
    return getenv("FACTORY_SIM_VIBE_ERROR") ? -1 : 0;
}

// SPDX-License-Identifier: Apache-2.0
#include "factory_backend_internal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "bsp/esp_mosaico.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "esp_cache.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_private/esp_clk.h"
#include "esp_timer.h"
#include "factory_imu.h"
#include "factory_camera_facing.h"
#include "linux/videodev2.h"

#define GSP_BUNDLE_ENABLE_RAW_IDS
#include "bundle_gsp.h"

/* Supplied by the pinned, build-private DVP controller. */
extern bool factory_camera_dvp_halted(void);
extern esp_err_t factory_camera_dvp_resume_halted(void);
extern bool factory_camera_dvp_snapshot_timeout(uint32_t now_ms);
extern void factory_camera_dvp_snapshot_signals(bool timeout);
extern void factory_camera_sensor_snapshot(bool failed, uint32_t now_ms);

int factory_backend_camera_probe_diagnostics(char *out, size_t capacity)
{
    if (!factory_hw_backend.lock) { return -1; }
    factory_hw_state_lock();
    const factory_camera_probe_t probe = factory_hw_backend.camera_probe;
    factory_hw_state_unlock();
    return factory_camera_probe_format(&probe, out, capacity);
}

static void camera_debug_opened(void)
{
    factory_hw_state_lock();
    const uint32_t next = factory_hw_backend.camera_probe.generation + 1U;
    factory_hw_backend.camera_probe = (factory_camera_probe_t){.generation = next};
    factory_hw_state_unlock();
}

void factory_hw_camera_debug_command(uint32_t arg)
{
    factory_hw_state_lock();
    factory_camera_probe_t next = factory_hw_backend.camera_probe;
    factory_hw_state_unlock();
    if (factory_hw_backend.camera && !factory_hw_backend.camera_closing && factory_hw_backend.active_page == FACTORY_PAGE_CAMERA) {
        factory_camera_probe_apply(&next, arg >> 8, arg & 255U);
    } else {
        ++next.generation;
        next.error = ESP_ERR_INVALID_STATE;
    }
    /* A failed diagnostic may have reset shared capture settings. Teardown
     * before another DQBUF so capture never inherits an unbounded wait. */
    if (next.error != ESP_OK) { factory_hw_backend.camera_closing = true; }
    factory_hw_state_lock();
    factory_hw_backend.camera_probe = next;
    factory_hw_state_unlock();
}
static void __attribute__((noinline)) camera_check_heap(const char *stage)
{
    /* Only stream boundaries and the first converted frame are checked.
     * Preserve the first corrupting phase without per-frame log traffic. */
    if (!heap_caps_check_integrity_all(true)) {
        ESP_LOGE(TAG, "Camera heap integrity failed: %s", stage);
        abort();
    }
}

static void camera_buffer_released(void *ctx)
{
    const size_t index = (size_t)(uintptr_t)ctx;
    if (index >= CAMERA_BUFFERS) {
        return;
    }
    /* GSP releases in render-task context: never wait on the worker mutex. */
    atomic_store_explicit(&factory_hw_backend.camera_buffers[index].busy, 0U, memory_order_release);
}

static int camera_acquire_buffer(void)
{
    int selected = -1;
    for (size_t i = 0; i < CAMERA_BUFFERS; ++i) {
        if (factory_hw_backend.camera_buffers[i].pixels &&
                !atomic_exchange_explicit(&factory_hw_backend.camera_buffers[i].busy, 1U, memory_order_acquire)) {
            selected = (int)i;
            break;
        }
    }
    return selected;
}

static factory_vision_t *camera_vision;
static bool camera_vision_failed;
static factory_camera_motion_t camera_motion;

static void camera_tracking_reset(void)
{
    factory_vision_reset(camera_vision);
    memset(&camera_motion, 0, sizeof(camera_motion));
}

void factory_hw_camera_vision_close(void)
{
    heap_caps_free(camera_vision);
    camera_vision = NULL;
    camera_vision_failed = false;
    factory_hw_state_lock();
    memset(&factory_hw_backend.state.camera_detection, 0, sizeof(factory_hw_backend.state.camera_detection));
    factory_hw_backend.state.camera_detection_us = 0;
    factory_hw_state_unlock();
}

static void camera_vision_apply(uint16_t *pixels)
{
    factory_hw_imu_poll();
    factory_hw_state_lock();
    const factory_vision_mode_t mode = factory_hw_backend.state.camera_mode;
    const factory_vision_color_t color = factory_hw_backend.state.camera_color;
    const bool imu_available = factory_hw_backend.state.imu_available;
    int16_t accel[3], gyro[3];
    memcpy(accel, factory_hw_backend.state.accel_mg, sizeof(accel));
    memcpy(gyro, factory_hw_backend.state.gyro_dps10, sizeof(gyro));
    factory_hw_state_unlock();
    if (mode == FACTORY_VISION_PREVIEW) {
        if (camera_vision || camera_vision_failed) factory_hw_camera_vision_close();
        return;
    }
    if (!camera_vision && !camera_vision_failed) {
        void *workspace = heap_caps_malloc(factory_vision_workspace_size(), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        camera_vision = factory_vision_init(workspace, factory_vision_workspace_size());
        if (!camera_vision) { heap_caps_free(workspace); camera_vision_failed = true; }
    }
    factory_vision_result_t detection = {0};
    const int64_t start = esp_timer_get_time();
    const unsigned motion_level = factory_imu_camera_motion(&camera_motion, imu_available, accel, gyro, (uint32_t)(start / 1000));
    factory_vision_set_camera_motion(camera_vision, motion_level);
    const bool processed = factory_vision_process(camera_vision, pixels,
        FACTORY_CAMERA_WIDTH * FACTORY_CAMERA_HEIGHT, FACTORY_CAMERA_WIDTH, FACTORY_CAMERA_HEIGHT,
        mode, color, (uint32_t)(start / 1000), &detection);
    const uint32_t elapsed = (uint32_t)(esp_timer_get_time() - start);
    factory_vision_draw(pixels, FACTORY_CAMERA_WIDTH * FACTORY_CAMERA_HEIGHT,
                        FACTORY_CAMERA_WIDTH, FACTORY_CAMERA_HEIGHT, &detection, mode, color);
    factory_hw_state_lock();
    factory_hw_backend.state.camera_detection = detection;
    if (processed) factory_hw_backend.state.camera_detection_us = elapsed;
    factory_hw_state_unlock();
}

static esp_err_t camera_convert(const mosaico_camera_frame_t *frame, uint16_t *output)
{
    ESP_RETURN_ON_FALSE(frame && output && frame->data, ESP_ERR_INVALID_ARG, TAG, "Invalid camera frame");
    ESP_RETURN_ON_FALSE(frame->pixel_format == V4L2_PIX_FMT_UYVY, ESP_ERR_NOT_SUPPORTED, TAG, "Camera format unsupported");
    ESP_RETURN_ON_FALSE(frame->width >= 2U && frame->width <= 4096U && !(frame->width & 1U) &&
                        frame->height && frame->height <= 4096U,
                        ESP_ERR_INVALID_SIZE, TAG, "Camera frame dimensions invalid");
    const uint32_t stride = frame->bytes_per_line ? frame->bytes_per_line : frame->width * 2U;
    ESP_RETURN_ON_FALSE(stride >= frame->width * 2U && !(stride & 1U) && frame->height <= frame->size / stride,
                        ESP_ERR_INVALID_SIZE, TAG, "Camera frame exceeds its buffer");
    ESP_RETURN_ON_ERROR(esp_cache_msync((void *)frame->data, frame->size,
                                        ESP_CACHE_MSYNC_FLAG_DIR_M2C | ESP_CACHE_MSYNC_FLAG_INVALIDATE), TAG, "Camera cache sync");
    factory_hw_state_lock();
    const bool flip = factory_camera_preview_flip_for(factory_hw_backend.state.camera_facing,
        factory_hw_backend.camera_flip, &factory_hw_backend.camera_front);
    factory_hw_state_unlock();
    if (flip != factory_hw_backend.camera_preview_mirrored) {
        /* Mirrored pixels have a new coordinate system, not physical motion. */
        camera_tracking_reset();
        factory_hw_backend.camera_preview_mirrored = flip;
    }
    ESP_RETURN_ON_FALSE(factory_camera_preview_convert(frame->data, frame->size, frame->width, frame->height,
                            stride, output, FACTORY_CAMERA_WIDTH * FACTORY_CAMERA_HEIGHT,
                            FACTORY_CAMERA_WIDTH, FACTORY_CAMERA_HEIGHT, flip),
                        ESP_ERR_INVALID_SIZE, TAG, "Convert camera preview");
    /* Apply only to a worker-owned preview, before the existing cache/DMA fence. */
    if (!factory_hw_backend.camera_probe.pattern) camera_vision_apply(output);
    const esp_err_t synced = esp_cache_msync(output, CAMERA_BYTES, ESP_CACHE_MSYNC_FLAG_DIR_C2M);
    if (synced == ESP_OK && factory_hw_backend.camera_check_first_frame) {
        camera_check_heap("first converted frame");
        factory_hw_backend.camera_check_first_frame = false;
    }
    if (synced == ESP_OK && factory_hw_backend.camera_probe.pattern) {
        factory_hw_state_lock();
        factory_camera_probe_t next = factory_hw_backend.camera_probe;
        factory_hw_state_unlock();
        factory_camera_probe_observe(&next, frame->data, frame->size, output, CAMERA_BYTES,
                                     (uint32_t)xTaskGetTickCount() * portTICK_PERIOD_MS);
        factory_hw_state_lock();
        factory_hw_backend.camera_probe = next;
        factory_hw_state_unlock();
    }
    return synced;
}

static void camera_probe_sensor(void)
{
    /* Only after failed detection, while the camera lease and CPU lock are
     * held. Address probes transfer no register or EEPROM data. */
    const gpio_num_t reset = bsp_subboard_map_gpio(BSP_SUBBOARD_SLOT_LEFT, GPIO_NUM_53);
    const gpio_num_t pwdn = bsp_subboard_map_gpio(BSP_SUBBOARD_SLOT_LEFT, GPIO_NUM_48);
    const gpio_config_t pins = {.pin_bit_mask = (UINT64_C(1) << reset) | (UINT64_C(1) << pwdn),
        .mode = GPIO_MODE_INPUT_OUTPUT};
    i2c_master_bus_handle_t bus = bsp_subboard_get_i2c_bus();
    uint8_t mask = 0, levels = 0;
    const bool shared = bus && bus == bsp_i2c_get_handle();
    esp_err_t err = bus ? gpio_set_level(reset, 0) : ESP_ERR_INVALID_STATE;
    if (err == ESP_OK) { err = gpio_set_level(pwdn, 1); }
    if (err == ESP_OK) { err = gpio_config(&pins); }
    if (err == ESP_OK) {
        vTaskDelay(pdMS_TO_TICKS(10));
        err = gpio_set_level(pwdn, 0);
    }
    if (err == ESP_OK) {
        vTaskDelay(pdMS_TO_TICKS(10));
        err = gpio_set_level(reset, 1);
    }
    if (err == ESP_OK) {
        vTaskDelay(pdMS_TO_TICKS(30));
        levels = (uint8_t)(gpio_get_level(reset) | (gpio_get_level(pwdn) << 1));
        const uint8_t addresses[] = {0x21, 0x30, 0x3c, 0x68, 0x50};
        for (size_t i = 0; i < sizeof(addresses); ++i) {
            const esp_err_t result = i2c_master_probe(bus, addresses[i], 25);
            if (result == ESP_OK) { mask |= (uint8_t)(1U << i); }
            else if (result != ESP_ERR_NOT_FOUND && err == ESP_OK) { err = result; }
        }
    }
    /* Leave an unrecognized sensor in standby before returning its lease. */
    const esp_err_t reset_err = gpio_set_level(reset, 0);
    const esp_err_t pwdn_err = gpio_set_level(pwdn, 1);
    if (err == ESP_OK) { err = reset_err != ESP_OK ? reset_err : pwdn_err; }
    factory_hw_state_lock();
    factory_hw_backend.state.camera_probe_done = true;
    factory_hw_backend.state.camera_probe_shared_bus = shared;
    factory_hw_backend.state.camera_i2c_mask = mask;
    factory_hw_backend.state.camera_pin_levels = levels;
    factory_hw_backend.state.camera_probe_error = err;
    factory_hw_state_unlock();
    ESP_LOGW(TAG, "Camera probe: RST GPIO%d=%u PWDN GPIO%d=%u ACK=0x%02x shared=%u result=%s",
             reset, (unsigned)(levels & 1U), pwdn, (unsigned)((levels >> 1U) & 1U),
             (unsigned)mask, (unsigned)shared, esp_err_to_name(err));
}

static bool camera_right_port_probe(void)
{
    /* Only with the right slot empty, so no module driver owns its pins. A
     * sensor ACK that follows the right connector's RESET/PWDN through two
     * standby cycles proves the camera's port; constant ACKs (IMU, a left
     * camera) cancel out. Address probes transfer no register data. */
    const gpio_num_t reset = bsp_subboard_map_gpio(BSP_SUBBOARD_SLOT_RIGHT, GPIO_NUM_53);
    const gpio_num_t pwdn = bsp_subboard_map_gpio(BSP_SUBBOARD_SLOT_RIGHT, GPIO_NUM_48);
    const gpio_config_t pins = {.pin_bit_mask = (UINT64_C(1) << reset) | (UINT64_C(1) << pwdn),
        .mode = GPIO_MODE_OUTPUT};
    static const uint8_t sensors[] = {0x21, 0x30, 0x3c, 0x68};
    i2c_master_bus_handle_t bus = bsp_subboard_get_i2c_bus();
    if (!bus) {
        return false;
    }
    uint8_t follows = (uint8_t)((1U << sizeof(sensors)) - 1U);
    esp_err_t err = gpio_set_level(pwdn, 0);
    if (err == ESP_OK) { err = gpio_set_level(reset, 1); }
    if (err == ESP_OK) { err = gpio_config(&pins); }
    for (unsigned step = 0; err == ESP_OK && follows && step < 4U; ++step) {
        const bool awake = (step & 1U) == 0U;
        if (step) {
            err = gpio_set_level(pwdn, !awake);
            if (err == ESP_OK) { err = gpio_set_level(reset, awake); }
        }
        vTaskDelay(pdMS_TO_TICKS(20));
        uint8_t ack = 0;
        for (size_t i = 0; err == ESP_OK && i < sizeof(sensors); ++i) {
            if (i2c_master_probe(bus, sensors[i], 25) == ESP_OK) { ack |= (uint8_t)(1U << i); }
        }
        follows &= awake ? ack : (uint8_t)~ack;
    }
    (void)gpio_reset_pin(reset);
    (void)gpio_reset_pin(pwdn);
    return err == ESP_OK && follows;
}

void factory_hw_camera_port_poll(void)
{
    if (!factory_hw_backend.module_mgr_started || !factory_hw_backend.camera_port_candidate || factory_hw_backend.camera || factory_hw_backend.camera_closing) {
        return;
    }
    /* Re-prove a wrong port periodically: a fast move to the left can fit
     * inside presence debounce and would otherwise keep a stale warning. */
    const TickType_t now = xTaskGetTickCount();
    if (factory_hw_backend.camera_port_checked &&
            (!factory_hw_backend.camera_right_port || (int32_t)(now - factory_hw_backend.camera_port_check_at) < 0)) {
        return;
    }
    const bool right = camera_right_port_probe();
    if (right != factory_hw_backend.camera_right_port) {
        ESP_LOGW(TAG, "Camera port: %s", right ? "right connector (unsupported)" : "not on the right connector");
    }
    factory_hw_backend.camera_port_checked = true;
    factory_hw_backend.camera_right_port = right;
    factory_hw_backend.camera_port_check_at = xTaskGetTickCount() + pdMS_TO_TICKS(CAMERA_PORT_RECHECK_MS);
}

static esp_err_t camera_open(void)
{
    /* Keep the capture pipeline at the maximum CPU frequency, including
     * blocked frame waits and asynchronous DMA. Release only after teardown. */
    if (!factory_hw_backend.camera_cpu_lock) {
        ESP_RETURN_ON_ERROR(esp_pm_lock_create(ESP_PM_CPU_FREQ_MAX, 0, "factory_camera",
                                               &factory_hw_backend.camera_cpu_lock), TAG, "Create camera CPU lock");
    }
    if (!factory_hw_backend.camera_cpu_locked) {
        ESP_RETURN_ON_ERROR(esp_pm_lock_acquire(factory_hw_backend.camera_cpu_lock), TAG, "Acquire camera CPU lock");
        factory_hw_backend.camera_cpu_locked = true;
    }
    camera_check_heap("before open");
    mosaico_camera_config_t config = MOSAICO_CAMERA_DEFAULT_CONFIG();
    config.slot = MOSAICO_MODULE_MGR_SLOT_LEFT;
    /* The 448x320 preview needs no megapixel capture. Both supported sensors
     * expose VGA UYVY; use the reference's one-second frame wait at startup. */
    config.width = 640;
    config.height = 480;
    config.buffer_count = 2;
    config.frame_timeout_ms = FACTORY_CAMERA_FRAME_TIMEOUT_MS;
    ESP_RETURN_ON_ERROR(mosaico_camera_new(&config, &factory_hw_backend.camera), TAG, "Discover camera");
    camera_debug_opened();
    const esp_err_t open_err = mosaico_camera_open(factory_hw_backend.camera);
    if (open_err == ESP_ERR_NOT_FOUND && !factory_hw_backend.state.camera_probe_done) {
        camera_probe_sensor();
    }
    ESP_RETURN_ON_ERROR(open_err, TAG, "Open camera");
    ESP_LOGI(TAG, "Camera capture CPU %u MHz", (unsigned)(esp_clk_cpu_freq() / 1000000U));
    ESP_RETURN_ON_ERROR(mosaico_camera_start_stream(factory_hw_backend.camera), TAG, "Start camera");
    for (size_t i = 0; i < CAMERA_BUFFERS; ++i) {
        factory_hw_backend.camera_buffers[i].pixels = heap_caps_aligned_calloc(128, 1, CAMERA_BYTES,
                                                                    MALLOC_CAP_SPIRAM | MALLOC_CAP_DMA | MALLOC_CAP_8BIT);
        ESP_RETURN_ON_FALSE(factory_hw_backend.camera_buffers[i].pixels, ESP_ERR_NO_MEM, TAG, "Allocate camera buffer");
    }
    camera_check_heap("stream started");
    factory_hw_backend.camera_check_first_frame = true;
    factory_hw_backend.camera_started_at = xTaskGetTickCount();
    factory_hw_state_lock();
    factory_hw_backend.state.camera_error = ESP_OK;
    factory_hw_state_unlock();
    factory_hw_set_status(factory_hw_backend.state.camera_status, sizeof(factory_hw_backend.state.camera_status), "Receiving camera frame");
    return ESP_OK;
}

static esp_err_t camera_release_frame(void)
{
    if (!factory_hw_backend.camera_frame_pending) {
        return ESP_OK;
    }
    const esp_err_t err = mosaico_camera_return_frame(factory_hw_backend.camera, &factory_hw_backend.camera_frame);
    if (err == ESP_OK) {
        factory_hw_backend.camera_frame_pending = false;
        memset(&factory_hw_backend.camera_frame, 0, sizeof(factory_hw_backend.camera_frame));
    }
    return err;
}

bool factory_hw_camera_close(bool stop_canvas)
{
    factory_hw_backend.camera_closing = true;
    if ((int32_t)(xTaskGetTickCount() - factory_hw_backend.camera_close_retry_at) < 0) {
        return false;
    }
    factory_hw_state_lock();
    factory_hw_backend.state.camera_available = false;
    factory_hw_backend.state.camera_flash = false;
    factory_hw_state_unlock();
    factory_hw_backend.camera_last_frame = 0;
    if (stop_canvas && factory_hw_backend.ui) {
        const esp_gsp_err_t stop_err = esp_gsp_canvas_stop(factory_hw_backend.ui, GSP_FACTORY_BIND_CAMERA_CANVAS);
        const esp_gsp_err_t flush_err = stop_err == ESP_GSP_OK ? esp_gsp_flush(factory_hw_backend.ui, 1000) : stop_err;
        if (flush_err != ESP_GSP_OK) {
            ESP_LOGE(TAG, "Camera canvas stop failed: %d", flush_err);
            return false;
        }
    }
    /* The release callback is the ownership boundary, including for a frame
     * already latched by the presenter when the canvas stop was enqueued. */
    bool busy = false;
    for (size_t i = 0; i < CAMERA_BUFFERS; ++i) {
        busy |= atomic_load_explicit(&factory_hw_backend.camera_buffers[i].busy, memory_order_acquire);
    }
    if (busy) {
        return false;
    }
    if (factory_hw_backend.camera) {
        /* QBUF failure retains ownership in the BSP. Keep the frame and the
         * handle until both return and deletion succeed, including on retry. */
        if (camera_release_frame() != ESP_OK) {
            return false;
        }
        camera_check_heap("before driver deletion");
        const esp_err_t err = mosaico_camera_del(factory_hw_backend.camera);
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "Camera close failed: %s", esp_err_to_name(err));
            factory_hw_backend.camera_close_retry_at = xTaskGetTickCount() + pdMS_TO_TICKS(250);
            factory_hw_state_lock();
            factory_hw_backend.state.camera_error = err;
            factory_hw_backend.camera_stage = 4;
            factory_hw_state_unlock();
            return false;
        }
        factory_hw_backend.camera = NULL;
        camera_check_heap("driver deleted");
    }
    for (size_t i = 0; i < CAMERA_BUFFERS; ++i) {
        heap_caps_free(factory_hw_backend.camera_buffers[i].pixels);
        factory_hw_backend.camera_buffers[i] = (camera_buffer_t) {
            0
        };
    }
    if (factory_hw_backend.camera_cpu_locked) {
        if (esp_pm_lock_release(factory_hw_backend.camera_cpu_lock) != ESP_OK) {
            return false;
        }
        factory_hw_backend.camera_cpu_locked = false;
    }
    if (factory_hw_backend.camera_cpu_lock) {
        if (esp_pm_lock_delete(factory_hw_backend.camera_cpu_lock) != ESP_OK) {
            return false;
        }
        factory_hw_backend.camera_cpu_lock = NULL;
    }
    factory_hw_camera_vision_close();
    memset(&camera_motion, 0, sizeof(camera_motion));
    camera_check_heap("stream closed");
    factory_hw_backend.camera_check_first_frame = false;
    factory_hw_backend.camera_closing = false;
    factory_hw_backend.camera_close_retry_at = 0;
    return true;
}

void factory_hw_camera_poll(void)
{
    if (factory_hw_backend.camera_closing) {
        (void)factory_hw_camera_close(true);
        return;
    }
    if (factory_hw_backend.camera_right_port ||
            factory_hw_module_state(MOSAICO_MODULE_MGR_SLOT_LEFT, MOSAICO_BOARD_TYPE_CAMERA) != FACTORY_MODULE_READY) {
        if (factory_hw_backend.camera) {
            (void)factory_hw_camera_close(true);
        }
        factory_hw_state_lock();
        factory_hw_backend.state.camera_error = ESP_OK;
        factory_hw_backend.state.camera_probe_done = false;
        factory_hw_backend.state.camera_i2c_mask = 0;
        factory_hw_backend.state.camera_pin_levels = 0;
        factory_hw_backend.state.camera_probe_error = ESP_OK;
        factory_hw_state_unlock();
        factory_hw_set_status(factory_hw_backend.state.camera_status, sizeof(factory_hw_backend.state.camera_status), "Connect camera to left slot");
        return;
    }
    if (!factory_hw_backend.camera) {
        const TickType_t now = xTaskGetTickCount();
        if ((int32_t)(now - factory_hw_backend.camera_retry_at) < 0) {
            return;
        }
        const esp_err_t err = camera_open();
        if (err != ESP_OK) {
            ESP_LOGW(TAG, "Camera unavailable: %s", esp_err_to_name(err));
            factory_hw_state_lock();
            factory_hw_backend.state.camera_error = err;
            factory_hw_state_unlock();
            (void)factory_hw_camera_close(false);
            factory_hw_backend.camera_retry_at = xTaskGetTickCount() + pdMS_TO_TICKS(CAMERA_RETRY_MS);
            factory_hw_set_status(factory_hw_backend.state.camera_status, sizeof(factory_hw_backend.state.camera_status), "Connect camera to left slot");
            return;
        }
        /* STREAMON already waits for the sensor. Consume the first available
         * frame now instead of adding another worker polling interval. */
    }
    const int slot = camera_acquire_buffer();
    if (slot < 0) {
        return;
    }
    esp_err_t err = mosaico_camera_get_frame(factory_hw_backend.camera, &factory_hw_backend.camera_frame);
    if (err == ESP_ERR_TIMEOUT) {
        const uint32_t now_ms = (uint32_t)(esp_timer_get_time() / 1000);
        if (factory_camera_dvp_snapshot_timeout(now_ms)) factory_camera_sensor_snapshot(true, now_ms);
    }
    unsigned stage = 1U;
    if (err == ESP_OK) {
        factory_hw_backend.camera_frame_pending = true;
        factory_hw_state_lock();
        ++factory_hw_backend.camera_received;
        const bool first_received = factory_hw_backend.camera_received == 1U;
        factory_hw_state_unlock();
        if (first_received) {
            factory_camera_dvp_snapshot_signals(false);
            factory_camera_sensor_snapshot(false, (uint32_t)(esp_timer_get_time() / 1000));
            ESP_LOGI(TAG, "First camera frame: %lux%lu stride=%lu bytes=%u",
                     (unsigned long)factory_hw_backend.camera_frame.width, (unsigned long)factory_hw_backend.camera_frame.height,
                     (unsigned long)factory_hw_backend.camera_frame.bytes_per_line, (unsigned)factory_hw_backend.camera_frame.size);
        }
        stage = 2U;
        err = camera_convert(&factory_hw_backend.camera_frame, factory_hw_backend.camera_buffers[slot].pixels);
        const esp_err_t release_err = camera_release_frame();
        if (release_err != ESP_OK) {
            /* Failed ownership return must never enter the bad-frame grace. */
            err = release_err;
            stage = 4U;
        }
    }
    if (err == ESP_OK) {
        stage = 3U;
        const esp_gsp_err_t push = esp_gsp_canvas_try_push(factory_hw_backend.ui, GSP_FACTORY_BIND_CAMERA_CANVAS,
                                                           factory_hw_backend.camera_buffers[slot].pixels, CAMERA_STRIDE,
                                                           camera_buffer_released, (void *)(uintptr_t)slot);
        if (push == ESP_GSP_OK) {
            factory_hw_backend.camera_last_frame = xTaskGetTickCount();
            factory_hw_state_lock();
            const bool first_frame = !factory_hw_backend.state.camera_available;
            factory_hw_backend.state.camera_available = true;
            factory_hw_backend.state.camera_error = ESP_OK;
            factory_hw_backend.camera_stage = 0;
            ++factory_hw_backend.camera_frames;
            if (first_frame) {
                snprintf(factory_hw_backend.state.camera_status, sizeof(factory_hw_backend.state.camera_status), "Camera ready");
            }
            factory_hw_state_unlock();
            return;
        }
        /* A full render queue is backpressure, not a lost sensor. */
        if (push == ESP_GSP_ERR_TIMEOUT) {
            camera_buffer_released((void *)(uintptr_t)slot);
            return;
        }
        err = push;
    }
    camera_buffer_released((void *)(uintptr_t)slot);
    if (err != ESP_OK) {
        factory_hw_state_lock();
        factory_hw_backend.camera_stage = (uint8_t)stage;
        factory_hw_state_unlock();
        const TickType_t last = factory_hw_backend.camera_last_frame ? factory_hw_backend.camera_last_frame : factory_hw_backend.camera_started_at;
        const bool invalid_frame = err == ESP_ERR_INVALID_RESPONSE || err == ESP_ERR_INVALID_SIZE;
        if (((stage == 1U && (err == ESP_ERR_TIMEOUT || invalid_frame)) || (stage == 2U && invalid_frame)) &&
                (xTaskGetTickCount() - last) < pdMS_TO_TICKS(CAMERA_STALL_MS)) {
            /* A short capture gap or incomplete frame keeps the valid preview,
             * after returning any dequeued frame to its owner. Keep the inline
             * loading state before the first frame. Confirm a stall before
             * replacing the page with an error and reconnecting the sensor. */
            esp_err_t resumed = ESP_OK;
            if (stage == 1U && factory_camera_dvp_halted()) {
                /* Let bouncing frame signals settle with DMA inhibited. Only
                 * the capture controller is resynchronized, never the sensor. */
                vTaskDelay(pdMS_TO_TICKS(60) ? pdMS_TO_TICKS(60) : 1);
                resumed = factory_camera_dvp_resume_halted();
                if (resumed == ESP_OK) {
                    camera_tracking_reset();
                    ESP_LOGI(TAG, "Capture resynchronized; sensor and preview retained");
                }
            }
            if (resumed == ESP_OK) return;
            /* A failed controller restart may have consumed a queued buffer.
             * Keep ownership until full cleanup; do not retry it as a gap. */
            err = resumed;
            stage = 5U;
        }
        factory_hw_state_lock();
        factory_hw_backend.camera_stage = (uint8_t)stage;
        factory_hw_backend.state.camera_available = false;
        factory_hw_backend.state.camera_error = err;
        factory_hw_state_unlock();
        factory_hw_set_status(factory_hw_backend.state.camera_status, sizeof(factory_hw_backend.state.camera_status), "Camera frame unavailable");
        ESP_LOGW(TAG, "Camera preview failed at stage %u: %s", stage, esp_err_to_name(err));
        (void)factory_hw_camera_close(true);
        factory_hw_backend.camera_retry_at = xTaskGetTickCount() + pdMS_TO_TICKS(CAMERA_RETRY_MS);
        /* A camera moved right inside presence debounce opens, then stalls. */
        factory_hw_backend.camera_port_checked = false;
    }
}

void factory_hw_camera_toggle_flash(void)
{
    if (!factory_hw_backend.camera) {
        return;
    }
    factory_hw_state_lock();
    const bool enable = !factory_hw_backend.state.camera_flash;
    factory_hw_state_unlock();
    const esp_err_t err = enable ? mosaico_camera_flash_trigger(factory_hw_backend.camera) : mosaico_camera_flash_stop(factory_hw_backend.camera);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "Camera flash failed: %s", esp_err_to_name(err));
        return;
    }
    factory_hw_state_lock();
    factory_hw_backend.state.camera_flash = enable;
    factory_hw_state_unlock();
}

void factory_hw_camera_toggle_flip(void)
{
    factory_hw_backend.camera_flip = !factory_hw_backend.camera_flip;
    camera_tracking_reset();
}

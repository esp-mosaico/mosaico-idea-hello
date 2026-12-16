// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdatomic.h>

#include "factory_backend.h"
#include "factory_camera_facing.h"
#include "factory_camera_probe.h"
#include "esp_pm.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mosaico_module_camera.h"
#include "mosaico_module_interact.h"
#include "mosaico_module_mgr.h"

/* NAND save verification nests filesystem and Dhara calls, like the Ideas worker. */
#define BACKEND_STACK 16384
#define CAMERA_STRIDE (FACTORY_CAMERA_WIDTH * sizeof(uint16_t))
#define CAMERA_BYTES (CAMERA_STRIDE * FACTORY_CAMERA_HEIGHT)
#define CAMERA_BUFFERS 3
#define CAMERA_RETRY_MS 1000
#define CAMERA_FRAME_RECENT_MS 1000
#define CAMERA_STALL_MS 3000
#define CAMERA_PORT_RECHECK_MS 2000
#define INTERACT_PROBE_GRACE_MS 500U
#define EEPROM_PAGE_SIZE 8U
#define NAND_ROOT "/nand"

_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "Camera frame ownership requires lock-free atomics");

typedef struct {
    factory_command_t command;
    uint32_t arg;
} command_item_t;

typedef struct {
    uint16_t *pixels;
    atomic_uint busy;
} camera_buffer_t;

typedef struct {
    SemaphoreHandle_t lock;
    SemaphoreHandle_t done;
    SemaphoreHandle_t ready;
    QueueHandle_t commands;
    TaskHandle_t task;
    esp_gsp_handle_t ui;
    factory_snapshot_t state;
    factory_page_t active_page;
    bool idea_requested;
    bool idea_format_requested;
    bool idea_cleanup_pending;
    TickType_t idea_admitted_at;
    uint32_t idea_elapsed_ms;
    esp_pm_lock_handle_t idea_sleep_lock;
    bool stop;
    bool power_ready;
    bool imu_started;
    TickType_t imu_retry_at;
    TickType_t imu_sample_at;
    bool magnetic_owned[2];
    TickType_t magnetic_sample_at;
    TickType_t magnetic_retry_at[2];
    int32_t magnetic_ut[2][3];
    int magnetic_error[2];
    uint32_t magnetic_sequence;
    uint8_t magnetic_valid;
    uint8_t magnetic_valid_axes;
    factory_activity_t activity;
    factory_camera_facing_filter_t camera_facing_filter;
    bool activity_initialized;
    bool activity_requested;
    bool activity_enabled;
    TickType_t activity_input_at;
    mosaico_module_lease_t activity_input_lease;
    bool activity_input_claimed;
    bool activity_input_running;
    int activity_input_error;
    TickType_t activity_input_retry_at;
    factory_audio_t *audio;
    factory_audio_operation_t audio_requested;
    bool audio_cancel_requested;
    bool module_mgr_started;
    TickType_t module_retry_at;
    TickType_t module_refresh_at;
    TickType_t interact_probe_error_since;
    bool interact_probe_error_pending;
    bool eeprom_ready;
    mosaico_interact_handle_t interact;
    bool interact_ready;
    TickType_t interact_retry_at;
    uint8_t manual_leds;
    mosaico_camera_handle_t camera;
    esp_pm_lock_handle_t camera_cpu_lock;
    bool camera_cpu_locked;
    bool camera_closing;
    bool camera_check_first_frame;
    TickType_t camera_close_retry_at;
    bool camera_frame_pending;
    mosaico_camera_frame_t camera_frame;
    camera_buffer_t camera_buffers[CAMERA_BUFFERS];
    bool camera_flip;
    bool camera_front, camera_preview_mirrored;
    TickType_t camera_retry_at;
    TickType_t camera_last_frame;
    TickType_t camera_started_at;
    uint32_t camera_frames;
    uint32_t camera_received;
    uint8_t camera_stage;
    bool camera_port_candidate;
    bool camera_port_checked;
    bool camera_right_port;
    TickType_t camera_port_check_at;
    factory_camera_probe_t camera_probe;
    bool storage_checked;
    uint8_t eeprom_image[MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE];
    uint8_t eeprom_expected[MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE];
    mosaico_module_mgr_info_t module_info;
    factory_file_t file_scratch[FACTORY_FILE_MAX];
    char current_path[192];
    char scratch_path[256];
} backend_t;

#define TAG "factory_backend"

/* One serialized worker owns hardware. UI/RPC callers use the state mutex;
 * camera release callbacks use only atomic buffer flags. */
extern backend_t factory_hw_backend;


/* Internal worker operations, never exposed through app_factory.h. */
void factory_hw_camera_debug_command(uint32_t arg);
void factory_hw_camera_vision_close(void);
void factory_hw_camera_port_poll(void);
bool factory_hw_camera_close(bool stop_canvas);
void factory_hw_camera_poll(void);
void factory_hw_camera_toggle_flash(void);
void factory_hw_camera_toggle_flip(void);
void factory_hw_ensure_module_manager(void);
bool factory_hw_stop_module_manager(void);
factory_module_state_t factory_hw_module_state(mosaico_module_mgr_slot_t slot, uint8_t expected_type);
void factory_hw_modules_poll(void);
void factory_hw_magnetic_poll(void);
bool factory_hw_magnetic_stop(void);
int factory_hw_magnetic_diagnostics(char *out, size_t capacity);
bool factory_hw_activity_enable(bool enabled);
void factory_hw_activity_input(const factory_interact_input_state_t *input);
bool factory_hw_activity_release_input(bool retain_calibration);
void factory_hw_activity_watch_poll(void);
bool factory_hw_interact_close(void);
bool factory_hw_interact_suspend(void);
void factory_hw_interact_poll(void);
void factory_hw_interact_set_led(unsigned index);
void factory_hw_interact_send_ir(void);
void factory_hw_eeprom_operation(bool write, uint32_t target);
void factory_hw_file_completion_locked(factory_command_t command, bool ok);
void factory_hw_file_completion(factory_command_t command, bool ok);
bool factory_hw_nand_scan(bool refresh_storage);
bool factory_hw_usb_nand_allowed_now(void);
bool factory_hw_usb_nand_poll(bool allowed);
bool factory_hw_usb_nand_shutdown(void);
bool factory_usb_nand_busy(void);
void factory_hw_nand_select(uint32_t index);
void factory_hw_nand_up(void);
void factory_hw_idea_check_startup(void);
void factory_hw_idea_save_worker(void);
void factory_hw_state_lock(void);
void factory_hw_state_unlock(void);
void factory_hw_set_status(char *dest, size_t size, const char *text);
void factory_hw_transition_page(factory_page_t page);
void factory_hw_imu_poll(void);

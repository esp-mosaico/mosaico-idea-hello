// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_gsp.h"
#include "factory_eeprom_profiles.h"
#include "factory_audio.h"
#include "factory_system.h"
#include "factory_idea_save.h"
#include "factory_locale.h"
#include "factory_vision.h"
#include "factory_interact_input.h"
#include "factory_activity.h"
#include "factory_camera_preview.h"

#define FACTORY_FILE_MAX 24

typedef enum {
    FACTORY_MODULE_MISSING,
    FACTORY_MODULE_RECOGNIZING,
    FACTORY_MODULE_READY,
    FACTORY_MODULE_ERROR,
} factory_module_state_t;

typedef enum {
    FACTORY_EEPROM_IDLE,
    FACTORY_EEPROM_BUSY,
    FACTORY_EEPROM_OK,
    FACTORY_EEPROM_ERROR,
} factory_eeprom_result_t;

typedef enum {
    FACTORY_PAGE_HOME,
    FACTORY_PAGE_INTERACT,
    FACTORY_PAGE_CAMERA,
    FACTORY_PAGE_EEPROM,
    FACTORY_PAGE_KEYS,
    FACTORY_PAGE_NAND,
    FACTORY_PAGE_AUDIO,
    FACTORY_PAGE_SETTINGS,
    FACTORY_PAGE_SLEEP,
} factory_page_t;

typedef enum {
    FACTORY_CMD_INTERACT_LED,
    FACTORY_CMD_INTERACT_IR,
    FACTORY_CMD_CAMERA_FLASH,
    FACTORY_CMD_CAMERA_FLIP,
    FACTORY_CMD_CAMERA_CAPTURE,
    FACTORY_CMD_EEPROM_PREV,
    FACTORY_CMD_EEPROM_NEXT,
    FACTORY_CMD_EEPROM_READ,
    FACTORY_CMD_EEPROM_WRITE, /* arg captures the confirmed profile and interface. */
    FACTORY_CMD_NAND_UP,
    FACTORY_CMD_NAND_REFRESH,
    FACTORY_CMD_NAND_SELECT,
    FACTORY_CMD_NAND_DELETE, /* Reserved ID, rejected: NAND is read-only. */
    FACTORY_CMD_EEPROM_SELECT,
    FACTORY_CMD_EEPROM_SLOT,
    FACTORY_CMD_AUDIO_TONE,
    FACTORY_CMD_AUDIO_RECORD,
    FACTORY_CMD_AUDIO_PLAYBACK,
    FACTORY_CMD_AUDIO_STOP,
    FACTORY_CMD_BRIGHTNESS,
    FACTORY_CMD_VOLUME,
    FACTORY_CMD_ECO,
    FACTORY_CMD_WAKE,
    FACTORY_CMD_POWER_PROBE,
    FACTORY_CMD_CAMERA_PATTERN,
    FACTORY_CMD_CAMERA_MODE,
    FACTORY_CMD_CAMERA_COLOR,
    FACTORY_CMD_LANGUAGE,
    FACTORY_CMD_AUTO_SLEEP,
} factory_command_t;

int factory_backend_camera_probe_diagnostics(char *out, size_t capacity);

typedef struct {
    bool key_l;
    bool key_r;
    bool pir;
    uint8_t leds;
    uint8_t light;
    factory_interact_input_state_t input;
    char status[48];
    char ir_status[16];
} factory_interact_state_t;

typedef struct {
    bool ai;
    bool boot;
    uint8_t left_levels; /* Legacy diagnostic fields, retained as zero. */
    uint8_t right_levels;
} factory_keys_state_t;

typedef struct {
    char name[64];
    bool directory;
    size_t size;
} factory_file_t;

typedef struct {
    factory_page_t page;
    factory_page_t hardware_page;
    uint32_t hardware_polls;
    /* Application timer uptime at the first presented frame. */
    uint32_t ui_ready_ms;
    factory_module_state_t camera_module;
    factory_module_state_t interact_module;
    /* Legacy right-address descriptor diagnostic; not physical-side proof. */
    bool camera_wrong_slot;
    bool camera_available;
    bool interact_available;
    int camera_error;
    bool camera_probe_done;
    bool camera_probe_shared_bus;
    uint8_t camera_i2c_mask;
    uint8_t camera_pin_levels;
    int camera_probe_error;
    int interact_error;
    factory_interact_state_t interact;
    factory_activity_state_t activity;
    uint8_t camera_facing;
    factory_keys_state_t keys;
    factory_system_state_t system;
    factory_audio_state_t audio;
    factory_idea_state_t idea;
    /* Saved interface language, shared with Vibe Mode. The generation counts
     * completed save requests, including failures reported in language_error.
     * language_required mirrors Vibe Mode's pending first-run language step
     * and clears on the first successful save. */
    factory_language_t language;
    uint32_t language_generation;
    int language_error;
    bool language_required;
    bool imu_available;
    bool imu_checked;
    int16_t accel_mg[3];
    int16_t gyro_dps10[3];
    bool camera_flash;
    factory_vision_mode_t camera_mode;
    factory_vision_color_t camera_color;
    factory_vision_result_t camera_detection;
    uint32_t camera_detection_us;
    uint32_t camera_check_generation;
    bool camera_check_ok;
    char camera_status[48];
    size_t eeprom_profile;
    factory_eeprom_slot_t eeprom_slot;
    bool eeprom_busy;
    bool eeprom_writing; /* Type of the admitted operation, retained with its result. */
    factory_eeprom_result_t eeprom_result;
    char eeprom_status[64];
    char eeprom_data[256];
    char nand_path[192];
    char nand_status[48];
    bool storage_valid;
    bool storage_checked;
    uint64_t storage_total_bytes;
    uint64_t storage_free_bytes;
    char storage_status[64];
    char file_content[512];
    bool files_valid; /* Catalog validity is independent of capacity-query success. */
    uint32_t file_selection_generation;
    bool file_selection_ok;
    uint32_t file_delete_generation;
    bool file_delete_ok;
    factory_file_t files[FACTORY_FILE_MAX];
    size_t file_count;
    int selected_file;
} factory_snapshot_t;

int factory_backend_start(esp_gsp_handle_t ui);
/* Release deferred hardware initialization after the first UI frame's fence. */
void factory_backend_ui_ready(void);
void factory_backend_stop(void);
void factory_backend_set_page(factory_page_t page);
void factory_backend_set_activity_enabled(bool enabled);
void factory_backend_command(factory_command_t command, uint32_t arg);
/* Nonblocking admission; busy/error is reported without dropping a command. */
int factory_backend_save_idea(void);
int factory_backend_format_and_save_idea(void);
/* Schedule a planned restart into retained Vibe Mode; zero means accepted. */
int factory_backend_enter_vibe(void);
void factory_backend_snapshot(factory_snapshot_t *out);
/* Cheap key-only snapshot for the UI tick; independent of hardware jobs. */
void factory_backend_read_keys(factory_key_t out[FACTORY_KEY_COUNT]);
int factory_backend_diagnostics(char *out, size_t capacity);
int factory_backend_interact_diagnostics(char *out, size_t capacity);
int factory_backend_idea_diagnostics(char *out, size_t capacity);

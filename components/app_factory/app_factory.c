// SPDX-License-Identifier: Apache-2.0
#include "app_factory.h"

#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

#define GSP_BUNDLE_ENABLE_RAW_IDS
#include "bundle_gsp.h"
#include "factory_backend.h"
#include "factory_camera_facing.h"
#include "factory_motion.h"
#include "factory_imu.h"
#include "factory_feedback.h"
#include "factory_diagnostics.h"
#include "factory_locale.h"

#include "factory_locale_bindings.inc"
#include "factory_theme.inc"

#define ANIMATION_MS 33U
#define SNAPSHOT_MS 90U
#define HOME_IDLE_MS 15000U
#define HISTORY_MAX 12U
#ifdef ESP_PLATFORM
#include "sdkconfig.h"
#include "app_display.h"
#include "esp_app_desc.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#define LOCALE_INIT_BATCH (CONFIG_ESP_GSP_QUEUE_DEPTH / 4U)
#endif

typedef enum {
    ROUTE_HOME, ROUTE_INTERACT, ROUTE_CAMERA, ROUTE_EEPROM, ROUTE_KEYS,
    ROUTE_FILES, ROUTE_HELP, ROUTE_COMMUNITY, ROUTE_STORAGE, ROUTE_EEPROM_PICKER,
    ROUTE_AUDIO, ROUTE_SETTINGS, ROUTE_SLEEP, ROUTE_VIBE, ROUTE_LANGUAGE, ROUTE_WELCOME, ROUTE_COUNT,
} route_t;

typedef enum { CONFIRM_NONE, CONFIRM_EEPROM, CONFIRM_IDEA, CONFIRM_NOTICE, CONFIRM_IDEA_FORMAT, CONFIRM_BRIGHTNESS } confirm_t;
/* Indexes notice_styles in factory_theme.inc. */
typedef enum { NOTICE_INFO, NOTICE_WARNING, NOTICE_ERROR } notice_t;
typedef enum { INTERACT_GUIDE_LED = 1, INTERACT_GUIDE_TOUCH, INTERACT_GUIDE_DONE } interact_guide_t;

struct app_factory {
    esp_gsp_handle_t ui;
    factory_language_t language;
    uint32_t language_generation;
    void *timer;
    esp_gsp_list_t file_list;
    esp_gsp_list_t profile_list;
    factory_snapshot_t snapshot;
    factory_snapshot_t next;
    route_t route;
    route_t history[HISTORY_MAX];
    unsigned history_count;
    uint32_t activity_key_seen, activity_magnetic_seen;
    unsigned camera_facing_seen;
    unsigned question;
    confirm_t confirm;
    notice_t toast_notice, dialog_notice;
    bool camera_wrong_port, wrong_port_pending;
    factory_boot_shortcut_t boot_shortcut;
    bool idea_dialog_running;
    unsigned idea_progress;
    bool vibe_pending;
    factory_focus_t focus;
    uint64_t origin_ms;
    uint64_t home_activity_ms;
    bool home_idle;
    uint64_t last_snapshot_ms;
    uint64_t nav_until_ms;
    uint64_t toast_until_ms;
    uint64_t ir_until_ms;
    uint64_t file_until_ms;
    uint64_t check_until_ms;
    uint64_t key_until_ms[FACTORY_KEY_COUNT];
    uint32_t key_press[FACTORY_KEY_COUNT], key_click[FACTORY_KEY_COUNT], wake_generation;
    uint32_t key_test_last_press[FACTORY_KEY_COUNT];
    bool key_test_down[FACTORY_KEY_COUNT], key_test_release[FACTORY_KEY_COUNT];
    uint8_t key_test_phase[FACTORY_KEY_COUNT];
    uint32_t usb_generation, usb_power_only_generation;
    bool usb_notice_ready;
    bool usb_power_notice;
    bool theme_ready, eco;
    bool initializing;
    unsigned init_commands;
#ifdef ESP_PLATFORM
    uint64_t aod_retry_ms;
    TaskHandle_t initializing_task;
    SemaphoreHandle_t initialized;
#endif
    bool home_theme_ready, home_eco, home_camera_ready, home_interact_ready;
    bool intro_done;
    bool pending_file;
    bool pending_check;
    bool camera_tools;
    bool camera_view_valid, status_view_valid;
    uint64_t camera_view_key;
    uint8_t status_view_key;
    bool storage_progress_pending;
    interact_guide_t guide_step;
    bool guide_led_pending;
    uint8_t guide_led_mask;
    uint8_t guide_led_expected;
    uint8_t guide_touch_armed;
    uint32_t file_generation;
    size_t confirmed_profile;
    factory_eeprom_slot_t confirmed_slot;
    uint32_t check_generation;
    unsigned pressed;
    bool pointer_down;
    int16_t imu_x, imu_y;
    factory_imu_t imu;
    unsigned api_errors;
    int16_t motion_values[12];
    int16_t home_arrow_offset[2];
    char text[640];
#ifndef ESP_PLATFORM
    FILE *trace;
#endif
};

/* The hardware backend has one owner. List bindings can outlive this owner,
 * so their callbacks resolve a live controller instead of borrowing it. */
static struct app_factory *controller_owner;
static _Atomic(struct app_factory *) list_controller;

static const gsp_component_key_t page_keys[ROUTE_COUNT] = {
    GSP_FACTORY_OBJ_KEY_HOME, GSP_FACTORY_OBJ_KEY_INTERACT_PAGE, GSP_FACTORY_OBJ_KEY_CAMERA_PAGE,
    GSP_FACTORY_OBJ_KEY_EEPROM_PAGE, GSP_FACTORY_OBJ_KEY_KEYS_PAGE, GSP_FACTORY_OBJ_KEY_NAND_PAGE,
    GSP_FACTORY_OBJ_KEY_HELP_PAGE, GSP_FACTORY_OBJ_KEY_COMMUNITY_PAGE,
    GSP_FACTORY_OBJ_KEY_STORAGE_PAGE, GSP_FACTORY_OBJ_KEY_EEPROM_PICKER_PAGE, GSP_FACTORY_OBJ_KEY_AUDIO_PAGE,
    GSP_FACTORY_OBJ_KEY_SETTINGS_PAGE, GSP_FACTORY_OBJ_KEY_SLEEP_PAGE, GSP_FACTORY_OBJ_KEY_VIBE_PAGE,
    GSP_FACTORY_OBJ_KEY_LANGUAGE_PAGE, GSP_FACTORY_OBJ_KEY_WELCOME_PAGE,
};
#ifndef ESP_PLATFORM
static const char *const route_names[ROUTE_COUNT] = {
    "home", "interact", "camera", "eeprom", "keys", "files", "help", "community", "storage", "eeprom_picker", "audio", "settings", "sleep", "vibe",
    "language", "welcome",
};
#endif

static void checked_at(struct app_factory *app, esp_gsp_err_t result, unsigned line)
{
#ifdef ESP_PLATFORM
    /* Startup setters enqueue asynchronously. Bound all startup mutations,
     * including the initial render and animations, rather than just labels.
     * Runtime render-task callers must never wait on their own queue. */
    if (result == ESP_GSP_OK && app->initializing &&
        xTaskGetCurrentTaskHandle() == app->initializing_task && ++app->init_commands >= LOCALE_INIT_BATCH) {
        app->init_commands = 0;
        result = esp_gsp_flush(app->ui, 1000U);
    }
#endif
    if (result != ESP_GSP_OK) {
        if (app->api_errors++ == 0U) {
            fprintf(stderr, "Factory UI update failed: %d at line %u\n", result, line);
        }
    }
}
#define checked(app, result) checked_at((app), (result), __LINE__)

static void text(struct app_factory *app, uint16_t bind, const char *value)
{
    const char *copy = factory_locale_text(app->language, value);
    const esp_gsp_err_t result = esp_gsp_set_text(app->ui, bind, copy);
    if (result != ESP_GSP_OK && !app->api_errors) fprintf(stderr, "Factory text bind=%u\n", bind);
    checked(app, result);
    for (size_t i = 0; i < sizeof(oled_text_binds) / sizeof(oled_text_binds[0]); ++i) {
        if (oled_text_binds[i].normal == bind) {
            checked(app, esp_gsp_set_text(app->ui, oled_text_binds[i].eco, copy));
            break;
        }
    }
}

static void visible(struct app_factory *app, uint16_t bind, bool show)
{
    const esp_gsp_err_t result = esp_gsp_set_visible(app->ui, bind, show);
    if (result != ESP_GSP_OK && !app->api_errors) fprintf(stderr, "Factory visible bind=%u\n", bind);
    checked(app, result);
}

static void scalar(struct app_factory *app, gsp_component_key_t key, gsp_property_key_t property, int32_t number)
{
    const gsp_value_t value = {.type = GSP_VALUE_I32, .data.i32 = number};
    checked(app, esp_gsp_component_set_property(app->ui, key, property, &value));
}

static void opacity(struct app_factory *app, gsp_component_key_t key, int32_t value)
{
    scalar(app, key, GSP_FACTORY_PROP_KEY_OPACITY, value);
}

static void tween_opacity(struct app_factory *app, gsp_component_key_t key, int32_t value, uint32_t ms)
{
    const gsp_value_t target = {.type = GSP_VALUE_I32, .data.i32 = value};
    checked(app, esp_gsp_component_animate_property_to(app->ui, key, GSP_FACTORY_PROP_KEY_OPACITY,
                                                       &target, ms, ESP_GSP_EASE_OUT));
}

static void camera_tools_set(struct app_factory *app, bool open)
{
    if (app->camera_tools == open) return;
    app->camera_tools = open;
    visible(app, GSP_FACTORY_BIND_CAMERA_TOOLS, open);
    if (open) {
        scalar(app, GSP_FACTORY_OBJ_KEY_CAMERA_TOOLS_PANEL, GSP_FACTORY_PROP_KEY_Y, 480);
        const gsp_value_t target = {.type = GSP_VALUE_I32, .data.i32 = 256};
        checked(app, esp_gsp_component_animate_property_to(app->ui, GSP_FACTORY_OBJ_KEY_CAMERA_TOOLS_PANEL,
            GSP_FACTORY_PROP_KEY_Y, &target, 180U, ESP_GSP_EASE_OUT));
    }
}

static void trace_state(struct app_factory *app)
{
#ifndef ESP_PLATFORM
    if (!app->trace) {
        return;
    }
    const factory_snapshot_t *s = &app->snapshot;
    fprintf(app->trace,
            "{\"language\":\"%s\",\"route\":\"%s\",\"question\":%u,\"confirm\":\"%s\","
            "\"profile_count\":%u,\"eeprom_profile\":%u,\"eeprom_busy\":%s,\"eeprom_result\":%u,\"eeprom_writing\":%s,\"confirmed_profile\":%u,\"eeprom_slot\":%u,\"confirmed_slot\":%u,"
            "\"camera_module\":%u,\"interact_module\":%u,\"camera_available\":%s,\"interact_available\":%s,"
            "\"camera_mode\":%u,\"camera_color\":%u,\"camera_regions\":%u,\"camera_detection_status\":%u,"
            "\"camera_tools\":%s,\"camera_light\":%s,\"camera_wrong_slot\":%s,\"camera_error\":%d,"
            "\"toast_notice\":%u,\"dialog_notice\":%u,"
            "\"storage_valid\":%s,\"storage_total\":%" PRIu64 ",\"storage_free\":%" PRIu64 ","
            "\"leds\":%u,\"activity_keys\":%lu,\"activity_magnetic\":%lu,\"activity_pressed\":%u,\"activity_ready\":%u,\"magnetic_ready\":%s,"
            "\"guide_step\":%u,\"guide_led_pending\":%s,\"touch_left\":%s,\"touch_right\":%s,"
            "\"input_left_source\":%u,\"input_right_source\":%u,"
            "\"pir\":%s,\"light\":%u,\"ir_status\":\"%s\",\"ir_until_ms\":%" PRIu64 ","
            "\"ai\":%s,\"boot\":%s,\"key_ai_test\":%u,\"key_boot_test\":%u,\"file_count\":%u,\"selected_file\":%d,\"api_errors\":%u,\"targets\":{",
            app->language == FACTORY_LANGUAGE_EN ? "en" : "zh", route_names[app->route], app->question,
            app->confirm == CONFIRM_EEPROM ? "eeprom" : app->confirm == CONFIRM_IDEA ? "idea" :
            app->confirm == CONFIRM_NOTICE ? "notice" : app->confirm == CONFIRM_IDEA_FORMAT ? "idea-format" :
            app->confirm == CONFIRM_BRIGHTNESS ? "brightness" : "none",
            (unsigned)factory_backend_profile_count(), (unsigned)s->eeprom_profile,
            s->eeprom_busy ? "true" : "false", (unsigned)s->eeprom_result,
            s->eeprom_writing ? "true" : "false", (unsigned)app->confirmed_profile,
            (unsigned)s->eeprom_slot, (unsigned)app->confirmed_slot,
            (unsigned)s->camera_module, (unsigned)s->interact_module,
            s->camera_available ? "true" : "false", s->interact_available ? "true" : "false",
            (unsigned)s->camera_mode, (unsigned)s->camera_color, (unsigned)s->camera_detection.count, (unsigned)s->camera_detection.status,
            app->camera_tools ? "true" : "false", s->camera_flash ? "true" : "false",
            s->camera_wrong_slot ? "true" : "false", s->camera_error,
            (unsigned)app->toast_notice, (unsigned)app->dialog_notice,
            s->storage_valid ? "true" : "false", s->storage_total_bytes, s->storage_free_bytes,
            (unsigned)s->interact.leds, (unsigned long)s->activity.key_generation, (unsigned long)s->activity.magnetic_generation,
            (unsigned)s->activity.pressed, (unsigned)s->activity.ready, s->activity.magnetic_ready ? "true" : "false",
            (unsigned)app->guide_step, app->guide_led_pending ? "true" : "false",
            s->interact.key_l ? "true" : "false", s->interact.key_r ? "true" : "false",
            (unsigned)s->interact.input.source[0], (unsigned)s->interact.input.source[1],
            s->interact.pir ? "true" : "false", (unsigned)s->interact.light,
            s->interact.ir_status, app->ir_until_ms,
            s->keys.ai ? "true" : "false", s->keys.boot ? "true" : "false",
            (unsigned)app->key_test_phase[FACTORY_KEY_AI], (unsigned)app->key_test_phase[FACTORY_KEY_BOOT],
            (unsigned)s->file_count, s->selected_file, app->api_errors);
    if (app->confirm == CONFIRM_IDEA && !s->idea.busy) {
        fprintf(app->trace, "\"confirm_cancel\":[44,322,180,56],\"confirm_idea\":[256,322,180,56]");
    } else if (app->confirm != CONFIRM_NONE && !s->idea.busy) {
        fprintf(app->trace, "%s\"confirm_cancel\":[44,276,180,56],\"%s\":[256,276,180,56]",
                "", "confirm_eeprom");
    }
    fprintf(app->trace, "},\"vibe_pending\":%s,\"haptic_count\":%" PRIu32 ",\"profile_order\":[", app->vibe_pending ? "true" : "false", factory_feedback_count());
    for (size_t i = 0; i < factory_backend_profile_count(); ++i) {
        fprintf(app->trace, "%s%u", i ? "," : "", (unsigned)factory_eeprom_profile_at(i));
    }
    fprintf(app->trace, "],\"audio_operation\":%u,\"audio_last\":%u,\"audio_recorded\":%s,\"audio_error\":%u,\"audio_level\":%u,\"audio_progress\":%u,\"audio_generation\":%" PRIu32 ",\"imu_available\":%s,\"imu_ball_x\":%d,\"imu_ball_y\":%d,",
            (unsigned)s->audio.operation, (unsigned)s->audio.last_operation, s->audio.recorded ? "true" : "false",
            (unsigned)s->audio.error, s->audio.level, s->audio.progress, s->audio.generation, s->imu_available ? "true" : "false", app->imu_x, app->imu_y);
    fprintf(app->trace, "\"idea_busy\":%s,\"idea_saved\":%s,\"idea_phase\":%u,\"idea_error\":%d,\"idea_generation\":%" PRIu32 ",",
            s->idea.busy ? "true" : "false", s->idea.saved ? "true" : "false",
            (unsigned)s->idea.phase, s->idea.error, s->idea.generation);
    fprintf(app->trace, "\"language_generation\":%" PRIu32 ",\"language_error\":%d,\"language_required\":%s,",
            s->language_generation, s->language_error, s->language_required ? "true" : "false");
    fprintf(app->trace, "\"auto_sleep_seconds\":%u,", (unsigned)s->system.preferences.auto_sleep_seconds);
    fprintf(app->trace, "\"home_idle\":%s,\"boot_click\":%u,\"boot_double\":%u,\"boot_pending\":%s,\"input_ms\":%" PRIu64 ",",
            app->home_idle ? "true" : "false",
            (unsigned)s->system.keys[FACTORY_KEY_BOOT].click_generation,
            (unsigned)s->system.keys[FACTORY_KEY_BOOT].double_generation,
            app->boot_shortcut.pending ? "true" : "false", factory_motion_now_ms());
    fprintf(app->trace, "\"brightness\":%u,\"saved_brightness\":%u,\"volume\":%u,\"eco\":%s,\"dfs\":%s,\"sleeping\":%s,\"sleep_mode\":%u,\"power_source\":%u,\"sleep_seconds\":%lu,\"light_sleep_ms\":%lu,\"wake_reason\":%u,\"usb_connected\":%s,\"usb_generation\":%lu,\"usb_power_only\":%s,\"usb_power_only_generation\":%lu,\"usb_power_notice\":%s}\n",
            s->system.effective_brightness, s->system.preferences.brightness, s->system.preferences.volume,
            s->system.preferences.eco ? "true" : "false", s->system.dfs_enabled ? "true" : "false", s->system.sleeping ? "true" : "false",
            (unsigned)s->system.sleep_mode, (unsigned)s->system.source, (unsigned long)s->system.elapsed_seconds,
            (unsigned long)s->system.light_sleep_ms, (unsigned)s->system.wake_reason,
            s->system.usb_connected ? "true" : "false", (unsigned long)s->system.usb_generation,
            s->system.usb_power_only ? "true" : "false", (unsigned long)s->system.usb_power_only_generation, app->usb_power_notice ? "true" : "false");
    fflush(app->trace);
#else
    (void)app;
#endif
}

static void sync_panel_aod(struct app_factory *app, uint64_t now)
{
#ifdef ESP_PLATFORM
    const bool sleep_page = app->route == ROUTE_SLEEP;
    /* The first sleep frame is submitted during the navigation interval. */
    if (now >= app->aod_retry_ms && (!sleep_page || now >= app->nav_until_ms)) {
        const bool enabled = app->home_idle || sleep_page;
        const uint8_t brightness = factory_effective_brightness(&app->snapshot.system.preferences, sleep_page);
        const esp_err_t err = app_display_set_aod(enabled, brightness);
        if (err != ESP_OK) {
            app->aod_retry_ms = now + 1000U;
            ESP_LOGW("factory", "Display AOD %s: %s", enabled ? "enter" : "exit", esp_err_to_name(err));
        }
    }
#else
    (void)app;
    (void)now;
#endif
}

static void home_activity(struct app_factory *app, uint64_t now)
{
    app->home_activity_ms = now;
    if (app->home_idle) {
        app->home_idle = false;
#ifdef ESP_PLATFORM
        app->aod_retry_ms = 0;
#endif
        sync_panel_aod(app, now);
        trace_state(app);
    }
}

static void set_panel_route(struct app_factory *app, route_t route, uint64_t now)
{
    const bool leaving_sleep = app->route == ROUTE_SLEEP;
    app->route = route;
    app->nav_until_ms = now + 100U;
    home_activity(app, now);
    if (leaving_sleep) {
#ifdef ESP_PLATFORM
        app->aod_retry_ms = 0;
#endif
        /* Return to normal color and brightness before drawing the wake page. */
        sync_panel_aod(app, now);
    }
}

static void show(struct app_factory *app, route_t route, bool push);

static void update_home_idle(struct app_factory *app, uint64_t now)
{
    const factory_system_state_t *system = &app->snapshot.system;
    const uint32_t sleep_seconds = system->preferences.auto_sleep_seconds;
    if (app->route != ROUTE_HOME || !app->intro_done || app->pointer_down ||
            app->confirm != CONFIRM_NONE || app->boot_shortcut.pending || app->vibe_pending ||
            app->snapshot.idea.busy || app->snapshot.eeprom_busy || system->sleeping ||
            system->keys[FACTORY_KEY_AI].raw || system->keys[FACTORY_KEY_BOOT].raw ||
            now < app->nav_until_ms || app->toast_until_ms) {
        home_activity(app, now);
    } else if (sleep_seconds && system->source == FACTORY_POWER_BATTERY && !system->usb_connected &&
               now - app->home_activity_ms >= sleep_seconds * 1000U) {
        app->history_count = 0;
        show(app, ROUTE_SLEEP, false);
        return;
    } else if (!app->home_idle && now - app->home_activity_ms >= HOME_IDLE_MS) {
        /* Stop animation for a render iteration before switching the panel. */
        app->home_idle = true;
        trace_state(app);
        return;
    }
    sync_panel_aod(app, now);
}

static const char *module_text(factory_module_state_t state)
{
    switch (state) {
    case FACTORY_MODULE_RECOGNIZING: return "· 识别中";
    case FACTORY_MODULE_READY: return "· 已识别";
    case FACTORY_MODULE_ERROR: return "· 识别失败";
    default: return "· 待接入";
    }
}

/* The camera EEPROM reads READY from either connector; the backend's
 * RESET/PWDN proof of the right connector overrides it. */
static bool camera_ready(const factory_snapshot_t *s)
{
    return s->camera_module == FACTORY_MODULE_READY && !s->camera_wrong_slot;
}

static void format_bytes(char *out, size_t capacity, uint64_t bytes)
{
    static const char *const units[] = {"B", "KB", "MB", "GB"};
    uint64_t unit = 1U;
    unsigned index = 0U;
    while (index < 3U && bytes / unit >= 1024U) {
        unit *= 1024U;
        ++index;
    }
    if (index == 0U) {
        snprintf(out, capacity, "%" PRIu64 " B", bytes);
    } else {
        snprintf(out, capacity, "%" PRIu64 ".%" PRIu64 " %s", bytes / unit, (bytes % unit) * 10U / unit, units[index]);
    }
}

static void render_audio(struct app_factory *app)
{
    const factory_audio_state_t *audio = &app->snapshot.audio;
    const bool busy = audio->operation != FACTORY_AUDIO_IDLE;
    text(app, GSP_FACTORY_BIND_AUDIO_TONE_LABEL, audio->operation == FACTORY_AUDIO_TONE ? "停止播放" : "播放提示音");
    text(app, GSP_FACTORY_BIND_AUDIO_RECORD_LABEL, audio->operation == FACTORY_AUDIO_RECORD ? "停止录音" : "录音 3 秒");
    text(app, GSP_FACTORY_BIND_AUDIO_PLAY_LABEL, audio->operation == FACTORY_AUDIO_PLAYBACK ? "停止播放" : "回放录音");
    visible(app, GSP_FACTORY_BIND_AUDIO_PLAY_DISABLED, !audio->recorded || (busy && audio->operation != FACTORY_AUDIO_PLAYBACK));
    visible(app, GSP_FACTORY_BIND_AUDIO_TONE_DISABLED, busy && audio->operation != FACTORY_AUDIO_TONE);
    visible(app, GSP_FACTORY_BIND_AUDIO_RECORD_DISABLED, busy && audio->operation != FACTORY_AUDIO_RECORD);
    const char *failure = audio->error == FACTORY_AUDIO_SETUP_ERROR ? "音频未就绪，请重试" :
                          audio->error == FACTORY_AUDIO_MEMORY_ERROR ? "内存不足，请重试" : "读写失败，请重试";
    const bool speaker_error = audio->error != FACTORY_AUDIO_OK && audio->last_operation == FACTORY_AUDIO_TONE;
    text(app, GSP_FACTORY_BIND_AUDIO_SPEAKER_STATUS, speaker_error ? failure :
         audio->operation == FACTORY_AUDIO_TONE || audio->last_operation == FACTORY_AUDIO_TONE ? "听到提示音了吗？" : "听到声音即可");
    const char *status = "录音 3 秒，仅临时保留";
    if (audio->error != FACTORY_AUDIO_OK && !speaker_error) {
        status = failure;
    } else if (audio->operation == FACTORY_AUDIO_RECORD) {
        status = "正在录音，请说话…";
    } else if (audio->operation == FACTORY_AUDIO_PLAYBACK) {
        status = "正在回放录音…";
    } else if (audio->last_operation == FACTORY_AUDIO_PLAYBACK) {
        status = "听到自己的声音了吗？";
    } else if (audio->recorded) {
        status = "录音完成，点回放试听";
    }
    text(app, GSP_FACTORY_BIND_AUDIO_STATUS, status);
    snprintf(app->text, sizeof(app->text), "%u%%", audio->level);
    text(app, GSP_FACTORY_BIND_AUDIO_LEVEL, app->text);
    scalar(app, GSP_FACTORY_OBJ_KEY_AUDIO_LEVEL_BAR, GSP_FACTORY_PROP_KEY_W,
           audio->level ? (int32_t)audio->level * 396 / 100 : 1);
}

static void update_interact_guide(struct app_factory *app)
{
    const factory_interact_state_t *s = &app->snapshot.interact;
    if (app->guide_step == INTERACT_GUIDE_LED) {
        if (app->guide_led_pending && ((s->leds ^ app->guide_led_expected) & app->guide_led_mask) == 0U) {
            app->guide_led_pending = false;
            app->guide_step = INTERACT_GUIDE_TOUCH;
            /* A held contact must be released before it completes the next step. */
            app->guide_touch_armed = (s->key_l ? 0U : 1U) | (s->key_r ? 0U : 2U);
        }
    } else if (app->guide_step == INTERACT_GUIDE_TOUCH) {
        if (!s->key_l) {
            app->guide_touch_armed |= 1U;
        }
        if (!s->key_r) {
            app->guide_touch_armed |= 2U;
        }
        if ((s->key_l && (app->guide_touch_armed & 1U)) || (s->key_r && (app->guide_touch_armed & 2U))) {
            app->guide_step = INTERACT_GUIDE_DONE;
        }
    }
    text(app, GSP_FACTORY_BIND_INTERACT_GUIDE_COPY, app->guide_step == INTERACT_GUIDE_LED ? "先试一下灯光开关" :
         app->guide_step == INTERACT_GUIDE_TOUCH ? "再操作子板上的触摸片或按键" : "体验完成，继续探索");
    text(app, GSP_FACTORY_BIND_INTERACT_GUIDE_BADGE, app->guide_step == INTERACT_GUIDE_LED ? "1" : "2");
    text(app, GSP_FACTORY_BIND_INTERACT_GUIDE_COUNT, app->guide_step == INTERACT_GUIDE_LED ? "1 / 2" : "2 / 2");
    visible(app, GSP_FACTORY_BIND_INTERACT_GUIDE_COMPLETE, app->guide_step == INTERACT_GUIDE_DONE);
}

typedef enum { MODULE_VIEW_LOADING, MODULE_VIEW_READY, MODULE_VIEW_MISSING, MODULE_VIEW_ERROR } module_view_t;

static module_view_t module_view(factory_module_state_t module, bool available, int error, bool wrong_slot)
{
    if (wrong_slot) return MODULE_VIEW_ERROR;
    if (available) return MODULE_VIEW_READY;
    if (error || module == FACTORY_MODULE_ERROR) return MODULE_VIEW_ERROR;
    if (module == FACTORY_MODULE_MISSING) return MODULE_VIEW_MISSING;
    return MODULE_VIEW_LOADING;
}

static bool module_action_ready(const struct app_factory *app, uint32_t action)
{
    switch (action) {
    case GSP_FACTORY_ACT_ID_CAMERA_DETECTION_EXIT: case GSP_FACTORY_ACT_ID_CAMERA_MODE_MOTION:
    case GSP_FACTORY_ACT_ID_CAMERA_COLOR_RED: case GSP_FACTORY_ACT_ID_CAMERA_COLOR_GREEN:
    case GSP_FACTORY_ACT_ID_CAMERA_COLOR_BLUE: case GSP_FACTORY_ACT_ID_CAMERA_FLIP:
    case GSP_FACTORY_ACT_ID_CAMERA_TOOLS_FLASH: case GSP_FACTORY_ACT_ID_CAMERA_FLASH:
    case GSP_FACTORY_ACT_ID_CAMERA_CAPTURE:
        return app->route == ROUTE_CAMERA && app->snapshot.camera_available;
    case GSP_FACTORY_ACT_ID_LED_0: case GSP_FACTORY_ACT_ID_LED_1: case GSP_FACTORY_ACT_ID_LED_2:
    case GSP_FACTORY_ACT_ID_LED_3: case GSP_FACTORY_ACT_ID_LED_4: case GSP_FACTORY_ACT_ID_LED_5:
    case GSP_FACTORY_ACT_ID_IR_SEND:
        return app->route == ROUTE_INTERACT && app->snapshot.interact_available;
    default:
        return true;
    }
}

static void render_interact(struct app_factory *app)
{
    const factory_snapshot_t *s = &app->snapshot;
    /* A known board keeps its page layout while its page-owned inputs start.
     * Replacing the white cards with a dark waiting page causes a luminance
     * pulse on every warm entry, even when initialization is brief. */
    const module_view_t view = module_view(s->interact_module, s->interact_available, s->interact_error, false);
    const bool content = view == MODULE_VIEW_LOADING || view == MODULE_VIEW_READY;
    const bool available = view == MODULE_VIEW_READY;
    visible(app, GSP_FACTORY_BIND_INTERACT_CONTENT, content);
    visible(app, GSP_FACTORY_BIND_INTERACT_MISSING, !content);
    text(app, GSP_FACTORY_BIND_INTERACT_WAIT_TITLE, s->interact_module == FACTORY_MODULE_READY ? "交互模块已识别" :
         s->interact_module == FACTORY_MODULE_ERROR ? "模块识别异常" : "请将交互模块插在右侧");
    text(app, GSP_FACTORY_BIND_INTERACT_WAITING, s->interact_module == FACTORY_MODULE_ERROR ?
         "识别失败，请到「遇到问题」修复" : s->interact_module == FACTORY_MODULE_MISSING ?
         "插入后自动识别" : s->interact_error ? "连接失败，请重新插入模块" : "正在连接交互模块…");
    if (!content) {
        app->guide_led_pending = false;
        return;
    }
    if (available) {
        update_interact_guide(app);
    } else {
        app->guide_led_pending = false;
        text(app, GSP_FACTORY_BIND_INTERACT_GUIDE_COPY, "正在连接交互模块…");
        text(app, GSP_FACTORY_BIND_INTERACT_GUIDE_BADGE, "…");
        text(app, GSP_FACTORY_BIND_INTERACT_GUIDE_COUNT, "");
        visible(app, GSP_FACTORY_BIND_INTERACT_GUIDE_COMPLETE, false);
    }
    static const uint16_t leds[] = {GSP_FACTORY_BIND_LED_0, GSP_FACTORY_BIND_LED_1, GSP_FACTORY_BIND_LED_2,
                                    GSP_FACTORY_BIND_LED_3, GSP_FACTORY_BIND_LED_4, GSP_FACTORY_BIND_LED_5
                                   };
    static const uint16_t labels[] = {GSP_FACTORY_BIND_LED_STATE_0, GSP_FACTORY_BIND_LED_STATE_1, GSP_FACTORY_BIND_LED_STATE_2,
                                      GSP_FACTORY_BIND_LED_STATE_3, GSP_FACTORY_BIND_LED_STATE_4, GSP_FACTORY_BIND_LED_STATE_5
                                     };
    for (unsigned i = 0; i < 6U; ++i) {
        const bool on = available && (s->interact.leds & (1U << i)) != 0U;
        visible(app, leds[i], on);
        if (i < 4U) {
            text(app, labels[i], on ? "开" : "关");
        } else {
            snprintf(app->text, sizeof(app->text), factory_locale_text(app->language, "灯%u %s"), i,
                     factory_locale_text(app->language, on ? "开" : "关"));
            text(app, labels[i], app->text);
        }
    }
    visible(app, GSP_FACTORY_BIND_KEY_L_ACTIVE, available && s->interact.key_l);
    visible(app, GSP_FACTORY_BIND_KEY_R_ACTIVE, available && s->interact.key_r);
    visible(app, GSP_FACTORY_BIND_PIR_ACTIVE, available && s->interact.pir);
    visible(app, GSP_FACTORY_BIND_KEY_L_IDLE, !available || !s->interact.key_l);
    visible(app, GSP_FACTORY_BIND_KEY_R_IDLE, !available || !s->interact.key_r);
    const bool key_l = s->interact.input.source[0] == FACTORY_INTERACT_KEY;
    const bool key_r = s->interact.input.source[1] == FACTORY_INTERACT_KEY;
    text(app, GSP_FACTORY_BIND_KEY_L_TITLE, key_l ? "左侧按键" : "左侧触摸");
    text(app, GSP_FACTORY_BIND_KEY_R_TITLE, key_r ? "右侧按键" : "右侧触摸");
    text(app, GSP_FACTORY_BIND_KEY_L, !available ? "--" : key_l ? "未按下" : "等待触摸");
    text(app, GSP_FACTORY_BIND_KEY_R, !available ? "--" : key_r ? "未按下" : "等待触摸");
    text(app, GSP_FACTORY_BIND_KEY_L_DOWN, key_l ? "已按下" : "触摸中");
    text(app, GSP_FACTORY_BIND_KEY_R_DOWN, key_r ? "已按下" : "触摸中");
    text(app, GSP_FACTORY_BIND_KEY_L_HINT, key_l ? "按下子板上的机械键" : "轻触子板上的触摸片");
    text(app, GSP_FACTORY_BIND_KEY_R_HINT, key_r ? "按下子板上的机械键" : "轻触子板上的触摸片");
    visible(app, GSP_FACTORY_BIND_TOUCH_ICON_LEFT, !key_l);
    visible(app, GSP_FACTORY_BIND_TOUCH_ICON_RIGHT, !key_r);
    visible(app, GSP_FACTORY_BIND_TOUCH_ACTIVE_ICON_LEFT, !key_l);
    visible(app, GSP_FACTORY_BIND_TOUCH_ACTIVE_ICON_RIGHT, !key_r);
    visible(app, GSP_FACTORY_BIND_KEY_ICON_LEFT, key_l);
    visible(app, GSP_FACTORY_BIND_KEY_ICON_RIGHT, key_r);
    visible(app, GSP_FACTORY_BIND_KEY_ACTIVE_ICON_LEFT, key_l);
    visible(app, GSP_FACTORY_BIND_KEY_ACTIVE_ICON_RIGHT, key_r);
    visible(app, GSP_FACTORY_BIND_PIR_IDLE, !available || !s->interact.pir);
    text(app, GSP_FACTORY_BIND_PIR, available ? "暂无移动" : "--");
    const unsigned light = !available ? 0U : s->interact.light <= 100U ? s->interact.light : 100U;
    if (available) {
        snprintf(app->text, sizeof(app->text), "%u%%", light);
    } else {
        snprintf(app->text, sizeof(app->text), "--%%");
    }
    text(app, GSP_FACTORY_BIND_LIGHT, app->text);
    scalar(app, GSP_FACTORY_OBJ_KEY_INTERACT_LIGHT_PROGRESS, GSP_FACTORY_PROP_KEY_W, light ? (int32_t)light : 1);
    const bool feedback = available && factory_motion_now_ms() < app->ir_until_ms;
    text(app, GSP_FACTORY_BIND_IR_STATUS, feedback ? (!strcmp(s->interact.ir_status, "SENT") ? "已发送" :
                                                      !strcmp(s->interact.ir_status, "FAIL") ? "发送失败" : "发送中…") : "发送红外");
}

static void layout_camera_toolbar(struct app_factory *app)
{
    static const struct {
        gsp_component_key_t icon, label;
        int16_t icon_en, text_en, icon_zh, text_zh;
    } slots[] = {
        {GSP_FACTORY_OBJ_KEY_CAMERA_PICKER_ICON_MOTION, GSP_FACTORY_OBJ_KEY_CAMERA_PICKER_LABEL_MOTION, 8, 40, 22, 54},
        {GSP_FACTORY_OBJ_KEY_CAMERA_PICKER_ICON_RED, GSP_FACTORY_OBJ_KEY_CAMERA_PICKER_LABEL_RED, 32, 50, 38, 56},
        {GSP_FACTORY_OBJ_KEY_CAMERA_PICKER_ICON_GREEN, GSP_FACTORY_OBJ_KEY_CAMERA_PICKER_LABEL_GREEN, 22, 40, 38, 56},
        {GSP_FACTORY_OBJ_KEY_CAMERA_PICKER_ICON_BLUE, GSP_FACTORY_OBJ_KEY_CAMERA_PICKER_LABEL_BLUE, 27, 45, 38, 56},
    };
    const bool english = app->language == FACTORY_LANGUAGE_EN;
    /* Center each icon/text pair once; English words need different offsets. */
    for (unsigned i = 0; i < sizeof(slots) / sizeof(slots[0]); ++i) {
        scalar(app, slots[i].icon, GSP_FACTORY_PROP_KEY_X, english ? slots[i].icon_en : slots[i].icon_zh);
        scalar(app, slots[i].label, GSP_FACTORY_PROP_KEY_X, english ? slots[i].text_en : slots[i].text_zh);
    }
}

/* Setters run directly on the render task, including the first localized
 * frame. Do not fence individual batches of hidden-page labels. */
static void localize(struct app_factory *app)
{
    app->camera_view_valid = app->status_view_valid = false;
    for (size_t i = 0; i < sizeof(locale_bindings) / sizeof(locale_bindings[0]); ++i) {
        text(app, locale_bindings[i].bind, locale_bindings[i].source);
    }
#ifdef ESP_PLATFORM
    text(app, GSP_FACTORY_BIND_HOME_VERSION, esp_app_get_description()->version);
#else
    text(app, GSP_FACTORY_BIND_HOME_VERSION, FACTORY_APP_VERSION);
#endif
    layout_camera_toolbar(app);
    visible(app, GSP_FACTORY_BIND_COMMUNITY_QR_ZH, app->language == FACTORY_LANGUAGE_ZH);
    visible(app, GSP_FACTORY_BIND_COMMUNITY_QR_EN, app->language == FACTORY_LANGUAGE_EN);
}

#ifndef FACTORY_CAMERA_UI_CACHE_ENABLED
#define FACTORY_CAMERA_UI_CACHE_ENABLED 1
#endif

static unsigned camera_facing(const factory_snapshot_t *snapshot)
{
    return factory_camera_facing(&snapshot->activity);
}

static uint64_t camera_view_key(const struct app_factory *app)
{
    const factory_snapshot_t *s = &app->snapshot;
    /* Only inputs to the toolbar/status bindings belong here. Frame pixels,
     * detector boxes, IMU samples and timing telemetry have separate owners. */
    return (uint64_t)s->camera_available | (uint64_t)s->camera_wrong_slot << 1 |
           (uint64_t)s->camera_flash << 2 | (uint64_t)(s->camera_error != 0) << 3 |
           (uint64_t)s->camera_module << 4 | (uint64_t)s->camera_mode << 8 |
           (uint64_t)s->camera_color << 12 | (uint64_t)s->camera_detection.status << 16 |
           (uint64_t)s->camera_detection.count << 20 | (uint64_t)app->language << 28 |
           (uint64_t)s->system.preferences.eco << 32 | (uint64_t)camera_facing(s) << 34;
}

static void render_camera(struct app_factory *app)
{
    const uint64_t key = camera_view_key(app);
    if (FACTORY_CAMERA_UI_CACHE_ENABLED && app->camera_view_valid && app->camera_view_key == key) return;
    const unsigned errors = app->api_errors;
    const factory_snapshot_t *s = &app->snapshot;
    const module_view_t view = module_view(s->camera_module, s->camera_available, s->camera_error, s->camera_wrong_slot);
    const bool content = view == MODULE_VIEW_LOADING || view == MODULE_VIEW_READY;
    const unsigned facing = camera_facing(s);
    text(app, GSP_FACTORY_BIND_CAMERA_FACING, facing == 1U ? "前置" : facing == 2U ? "后置" : "识别中");
    visible(app, GSP_FACTORY_BIND_CAMERA_LOADING, view == MODULE_VIEW_LOADING);
    visible(app, GSP_FACTORY_BIND_CAMERA_CONTENT, content);
    visible(app, GSP_FACTORY_BIND_CAMERA_MISSING, !content);
    /* EEPROM addresses describe identity, not the physical connector; only the
     * backend's pin-response proof reports a wrong port. Keep other connection
     * failures inline and leave navigation available during retry. */
    visible(app, GSP_FACTORY_BIND_CAMERA_WRONG_PORT, s->camera_wrong_slot);
    text(app, GSP_FACTORY_BIND_CAMERA_WAIT_TITLE, s->camera_wrong_slot ? "摄像头插错接口" :
         s->camera_module == FACTORY_MODULE_READY ? (s->camera_error ? "相机连接异常" : "正在连接摄像头") :
         s->camera_module == FACTORY_MODULE_ERROR ? "模块识别异常" :
         s->camera_module == FACTORY_MODULE_MISSING ? "未检测到摄像头" : "正在识别模块");
    text(app, GSP_FACTORY_BIND_CAMERA_WAITING, s->camera_wrong_slot ? "仅可用左侧接口，请插在左侧接口" :
         s->camera_module == FACTORY_MODULE_ERROR ? "识别失败，请到「遇到问题」修复" :
         s->camera_module == FACTORY_MODULE_MISSING ? "使用左侧接口，插入后自动识别" :
         s->camera_error ? "正在自动重连…" : "请稍候");
    text(app, GSP_FACTORY_BIND_CAMERA_LOADING_TITLE,
         s->camera_module == FACTORY_MODULE_RECOGNIZING ? "正在识别模块" : "正在连接摄像头");
    text(app, GSP_FACTORY_BIND_CAMERA_FLASH_LABEL, s->camera_flash ? "补光开" : "补光");
    text(app, GSP_FACTORY_BIND_CAMERA_TOOLS_FLASH_LABEL, s->camera_flash ? "补光开" : "补光");
    visible(app, GSP_FACTORY_BIND_CAMERA_FLASH_ACTIVE, s->camera_flash);
    visible(app, GSP_FACTORY_BIND_CAMERA_TOOLS_FLASH_ACTIVE, s->camera_flash);
    const bool detecting = s->camera_mode != FACTORY_VISION_PREVIEW;
    visible(app, GSP_FACTORY_BIND_CAMERA_DETECTION_EXIT, detecting && view == MODULE_VIEW_READY);
    visible(app, GSP_FACTORY_BIND_CAMERA_DETECTION_CHIP, detecting && view == MODULE_VIEW_READY);
    static const uint16_t tools[] = {GSP_FACTORY_BIND_CAMERA_TOOL_MOTION_ACTIVE, GSP_FACTORY_BIND_CAMERA_TOOL_RED_ACTIVE,
                                    GSP_FACTORY_BIND_CAMERA_TOOL_GREEN_ACTIVE, GSP_FACTORY_BIND_CAMERA_TOOL_BLUE_ACTIVE};
    static const uint16_t dots[] = {GSP_FACTORY_BIND_CAMERA_EXIT_MOTION, GSP_FACTORY_BIND_CAMERA_EXIT_RED,
                                   GSP_FACTORY_BIND_CAMERA_EXIT_GREEN, GSP_FACTORY_BIND_CAMERA_EXIT_BLUE};
    const unsigned color = (unsigned)s->camera_color <= FACTORY_VISION_BLUE ? (unsigned)s->camera_color : 0U;
    const unsigned selected = s->camera_mode == FACTORY_VISION_MOTION ? 0U : 1U + color;
    for (unsigned i = 0; i < 4U; ++i) {
        visible(app, tools[i], detecting && i == selected);
        visible(app, dots[i], detecting && i == selected);
    }
    static const char *const names[] = {"移动", "红色", "绿色", "蓝色"};
    text(app, GSP_FACTORY_BIND_CAMERA_ACTIVE_LABEL, names[selected]);
    const factory_vision_result_t *d = &s->camera_detection;
    if (d->status == FACTORY_VISION_UNAVAILABLE) text(app, GSP_FACTORY_BIND_CAMERA_DETECTION_STATUS, "检测不可用");
    else if (d->status == FACTORY_VISION_LEARNING) text(app, GSP_FACTORY_BIND_CAMERA_DETECTION_STATUS, "保持平稳");
    else if (d->status == FACTORY_VISION_SCENE_CHANGED) text(app, GSP_FACTORY_BIND_CAMERA_DETECTION_STATUS, "请保持平稳");
    else if (!d->count) text(app, GSP_FACTORY_BIND_CAMERA_DETECTION_STATUS,
                             s->camera_mode == FACTORY_VISION_MOTION ? "等待移动" : "未发现色块");
    else {
        snprintf(app->text, sizeof(app->text), factory_locale_text(app->language, "%u 处目标"), (unsigned)d->count);
        text(app, GSP_FACTORY_BIND_CAMERA_DETECTION_STATUS, app->text);
    }
    app->camera_view_valid = app->api_errors == errors;
    app->camera_view_key = key;
}

static void render_eeprom(struct app_factory *app)
{
    const factory_snapshot_t *s = &app->snapshot;
    const factory_eeprom_profile_info_t *info = factory_eeprom_profile_info(s->eeprom_profile);
    text(app, GSP_FACTORY_BIND_EEPROM_PROFILE_NAME, factory_backend_profile_name(s->eeprom_profile));
    visible(app, GSP_FACTORY_BIND_EEPROM_LEFT_SELECTED, s->eeprom_slot == FACTORY_EEPROM_SLOT_LEFT);
    visible(app, GSP_FACTORY_BIND_EEPROM_RIGHT_SELECTED, s->eeprom_slot == FACTORY_EEPROM_SLOT_RIGHT);
    visible(app, GSP_FACTORY_BIND_EEPROM_LEFT_DISABLED, s->eeprom_busy || (info && info->fixed_slot == FACTORY_EEPROM_SLOT_RIGHT));
    visible(app, GSP_FACTORY_BIND_EEPROM_RIGHT_DISABLED, s->eeprom_busy || (info && info->fixed_slot == FACTORY_EEPROM_SLOT_LEFT));
    visible(app, GSP_FACTORY_BIND_EEPROM_CHOOSER_DISABLED, s->eeprom_busy);
    visible(app, GSP_FACTORY_BIND_EEPROM_OPERATIONS_DISABLED, s->eeprom_busy || !factory_eeprom_target_valid(s->eeprom_profile, s->eeprom_slot));
    text(app, GSP_FACTORY_BIND_EEPROM_HINT, s->eeprom_busy && s->eeprom_writing ? "正在烧写，请勿拔出模块" :
         info && info->fixed_slot == FACTORY_EEPROM_SLOT_LEFT ? "摄像头固定使用左侧接口" :
         info && info->fixed_slot == FACTORY_EEPROM_SLOT_RIGHT ? "交互模块固定使用右侧接口" :
         s->eeprom_slot == FACTORY_EEPROM_SLOT_UNSELECTED ? "请按实际插入位置选择接口" : "仅操作所选接口");
    const char *message = "选择模块，确认后再烧写";
    if (s->eeprom_slot == FACTORY_EEPROM_SLOT_UNSELECTED) {
        message = "请先选择实际插入的接口";
    } else if (s->eeprom_busy) {
        message = s->eeprom_writing ? "正在烧写并校验…" : "正在读取识别信息…";
    } else if (s->eeprom_result == FACTORY_EEPROM_OK) {
        message = s->eeprom_writing ? "烧写完成，校验通过" : "读取成功";
    } else if (s->eeprom_result == FACTORY_EEPROM_ERROR) {
        message = "操作失败，请检查对应接口";
    }
    text(app, GSP_FACTORY_BIND_EEPROM_STATUS, message);
}

static void sync_eeprom_view(struct app_factory *app)
{
    factory_backend_snapshot(&app->snapshot);
    render_eeprom(app);
    trace_state(app);
}

static void render_keys(struct app_factory *app)
{
    const factory_keys_state_t *s = &app->snapshot.keys;
    text(app, GSP_FACTORY_BIND_BUTTON_AI, s->ai ? "已按下" : "未按下");
    text(app, GSP_FACTORY_BIND_BUTTON_BOOT, s->boot ? "已按下" : "未按下");
    visible(app, GSP_FACTORY_BIND_BUTTON_AI_ACTIVE, s->ai);
    visible(app, GSP_FACTORY_BIND_BUTTON_BOOT_ACTIVE, s->boot);
    for (unsigned i = 0; i < FACTORY_KEY_COUNT; ++i) {
        text(app, i == FACTORY_KEY_AI ? GSP_FACTORY_BIND_BUTTON_AI_RESULT : GSP_FACTORY_BIND_BUTTON_BOOT_RESULT,
             app->key_test_phase[i] == 2U ? "测试通过" : app->key_test_phase[i] == 1U ? "请放开按键" : "等待测试");
    }
}

static void render_storage(struct app_factory *app)
{
    const factory_snapshot_t *s = &app->snapshot;
    /* Apply geometry on the following tick, after the page/text layout. Fast
     * metadata can arrive while the initial page is still being materialized. */
    app->storage_progress_pending = true;
    if (!s->storage_valid || s->storage_total_bytes == 0U || s->storage_free_bytes > s->storage_total_bytes) {
        text(app, GSP_FACTORY_BIND_STORAGE_USED, "--");
        text(app, GSP_FACTORY_BIND_STORAGE_FREE, "--");
        text(app, GSP_FACTORY_BIND_STORAGE_STATUS, s->storage_checked ? "存储暂不可用，请稍后刷新" : "正在读取存储信息");
        return;
    }
    const uint64_t used = s->storage_total_bytes - s->storage_free_bytes;
    format_bytes(app->text, sizeof(app->text), used);
    text(app, GSP_FACTORY_BIND_STORAGE_USED, app->text);
    format_bytes(app->text, sizeof(app->text), s->storage_free_bytes);
    text(app, GSP_FACTORY_BIND_STORAGE_FREE, app->text);
    char total[40];
    format_bytes(total, sizeof(total), s->storage_total_bytes);
    snprintf(app->text, sizeof(app->text), factory_locale_text(app->language, "总容量 %s"), total);
    text(app, GSP_FACTORY_BIND_STORAGE_STATUS, s->storage_checked ? app->text : "正在读取存储信息");
}

static void render_files(struct app_factory *app, bool refresh_list)
{
    const factory_snapshot_t *s = &app->snapshot;
    text(app, GSP_FACTORY_BIND_NAND_PATH, s->nand_path);
    if (s->files_valid) {
        snprintf(app->text, sizeof(app->text), factory_locale_text(app->language, "%u 项"), (unsigned)s->file_count);
    } else {
        app->text[0] = '\0';
    }
    text(app, GSP_FACTORY_BIND_NAND_STATUS, app->text);
    visible(app, GSP_FACTORY_BIND_FILE_EMPTY, s->file_count == 0U);
    text(app, GSP_FACTORY_BIND_FILE_EMPTY_MESSAGE, app->pending_file || !s->storage_checked ? "正在读取文件夹…" :
         s->files_valid ? "暂无文件" : "暂时无法读取文件");
    if (refresh_list) {
        checked(app, esp_gsp_list_set_total(app->ui, app->file_list, (uint32_t)s->file_count));
        checked(app, esp_gsp_list_refresh(app->ui, app->file_list));
    }
}

static void notice_color(struct app_factory *app, gsp_property_key_t property, uint32_t color)
{
    checked(app, esp_gsp_component_set_property_color_rgb888(app->ui, GSP_FACTORY_THEME_KEY_FACTORY, property, color));
}

static void set_toast_notice(struct app_factory *app, notice_t level)
{
    app->toast_notice = level;
    notice_color(app, GSP_FACTORY_PROP_KEY_NOTICE_TOAST_ICON, notice_styles[level].accent);
    notice_color(app, GSP_FACTORY_PROP_KEY_NOTICE_TOAST_BG,
                 app->eco ? notice_styles[level].toast_oled : notice_styles[level].toast);
    text(app, GSP_FACTORY_BIND_TOAST_GLYPH, notice_styles[level].glyph);
}

/* Both dialogs share one color slot pair; only one is ever visible. */
static void set_dialog_notice(struct app_factory *app, uint16_t glyph, notice_t level)
{
    app->dialog_notice = level;
    notice_color(app, GSP_FACTORY_PROP_KEY_NOTICE_DIALOG_ICON, notice_styles[level].accent);
    notice_color(app, GSP_FACTORY_PROP_KEY_NOTICE_DIALOG_BG, notice_styles[level].panel);
    text(app, glyph, notice_styles[level].glyph);
}

static void apply_theme(struct app_factory *app)
{
    const bool eco = app->snapshot.system.preferences.eco;
    if (app->theme_ready && app->eco == eco) {
        return;
    }
    const bool initial = !app->theme_ready;
    app->eco = eco;
    app->theme_ready = true;
    app->focus.low_power = eco;
    if (initial && !eco) {
        return; /* Authored normal colors and hidden OLED layers already match. */
    }
    for (size_t i = 0; i < sizeof(theme_colors) / sizeof(theme_colors[0]); ++i) {
        checked(app, esp_gsp_component_set_property_color_rgb888(app->ui, GSP_FACTORY_THEME_KEY_FACTORY,
            theme_colors[i].property, eco ? theme_colors[i].eco : theme_colors[i].normal));
    }
    const notice_t level = app->toast_notice;
    notice_color(app, GSP_FACTORY_PROP_KEY_NOTICE_TOAST_BG, eco ? notice_styles[level].toast_oled : notice_styles[level].toast);
    /* Theme restoration runs on the render task, including OLED startup.
     * The creator owns the final startup fence; never wait on this task here. */
    for (size_t i = 0; i < sizeof(oled_text_layers) / sizeof(oled_text_layers[0]); ++i) {
        visible(app, oled_text_layers[i], eco);
    }
    static const gsp_component_key_t touch_art[] = {GSP_FACTORY_OBJ_KEY_TOUCH_ART_LEFT, GSP_FACTORY_OBJ_KEY_TOUCH_ART_RIGHT,
        GSP_FACTORY_OBJ_KEY_TOUCH_ACTIVE_ART_LEFT, GSP_FACTORY_OBJ_KEY_TOUCH_ACTIVE_ART_RIGHT};
    for (unsigned i = 0; i < sizeof(touch_art) / sizeof(touch_art[0]); ++i) {
        opacity(app, touch_art[i], eco ? 199 : 0);
    }
    checked(app, esp_gsp_canvas_invalidate(app->ui, GSP_FACTORY_BIND_HOME_FOCUS));
}

static void animate_home_arrows(struct app_factory *app, uint32_t age);

static void apply_home_modules(struct app_factory *app)
{
    const bool eco = app->snapshot.system.preferences.eco;
    const bool camera = camera_ready(&app->snapshot);
    const bool interact = app->snapshot.interact_module == FACTORY_MODULE_READY;
    if (app->home_theme_ready && app->home_eco == eco &&
            app->home_camera_ready == camera && app->home_interact_ready == interact) {
        return;
    }
    app->home_theme_ready = true;
    app->home_eco = eco;
    app->home_camera_ready = camera;
    app->home_interact_ready = interact;
    for (size_t i = 0; i < sizeof(home_theme_colors) / sizeof(home_theme_colors[0]); ++i) {
        const bool ready = home_theme_colors[i].camera ? camera : interact;
        const uint32_t color = ready ? (eco ? home_theme_colors[i].ready_eco : home_theme_colors[i].ready) :
            (eco ? home_theme_colors[i].inactive_eco : home_theme_colors[i].inactive);
        checked(app, esp_gsp_component_set_property_color_rgb888(app->ui, GSP_FACTORY_THEME_KEY_FACTORY,
            home_theme_colors[i].property, color));
    }
    visible(app, GSP_FACTORY_BIND_CAMERA_ART, camera && !eco);
    visible(app, GSP_FACTORY_BIND_CAMERA_INACTIVE_ART, !camera && !eco);
    visible(app, GSP_FACTORY_BIND_CAMERA_ECO_ART, eco);
    visible(app, GSP_FACTORY_BIND_CAMERA_ARROW, camera && !eco);
    visible(app, GSP_FACTORY_BIND_CAMERA_ECO_ARROW, !camera || eco);
    visible(app, GSP_FACTORY_BIND_MODULE_READY_ART, interact);
    visible(app, GSP_FACTORY_BIND_MODULE_INACTIVE_ART, !interact);
    visible(app, GSP_FACTORY_BIND_MODULE_ARROW, interact && !eco);
    visible(app, GSP_FACTORY_BIND_MODULE_ECO_ARROW, !interact || eco);
    opacity(app, GSP_FACTORY_OBJ_KEY_MODULE_ART, eco ? 163 : 0);
    app->focus.inactive = !camera;
    animate_home_arrows(app, app->origin_ms && !app->home_idle ? (uint32_t)(factory_motion_now_ms() - app->origin_ms) : 0U);
    checked(app, esp_gsp_canvas_invalidate(app->ui, GSP_FACTORY_BIND_HOME_FOCUS));
}

static void render_settings(struct app_factory *app)
{
    const factory_system_state_t *s = &app->snapshot.system;
    snprintf(app->text, sizeof(app->text), "%u%%", s->effective_brightness);
    text(app, GSP_FACTORY_BIND_SETTING_BRIGHTNESS, app->text);
    snprintf(app->text, sizeof(app->text), "%u%%", s->preferences.volume);
    text(app, GSP_FACTORY_BIND_SETTING_VOLUME, app->text);
    text(app, GSP_FACTORY_BIND_SETTING_BRIGHTNESS_HINT, s->preferences.eco ? "关闭低功耗后可调" : "10–100%");
    text(app, GSP_FACTORY_BIND_SETTING_ECO_LABEL, s->preferences.eco ? "开" : "关");
    snprintf(app->text, sizeof(app->text), "%u s", s->preferences.auto_sleep_seconds);
    text(app, GSP_FACTORY_BIND_SETTING_AUTO_SLEEP_VALUE, s->preferences.auto_sleep_seconds ? app->text : "关");
    text(app, GSP_FACTORY_BIND_SETTING_DFS, s->dfs_enabled ? "DFS · 40–320 MHz" : "DFS 未启用");
    text(app, GSP_FACTORY_BIND_SETTING_SAVED, s->settings_error ? "保存失败，请重试" : s->settings_saved ? "已保存" : "正在保存…");
}

static void render_sleep(struct app_factory *app)
{
    const factory_system_state_t *s = &app->snapshot.system;
    const uint32_t seconds = s->elapsed_seconds;
    snprintf(app->text, sizeof(app->text), "%02lu:%02lu:%02lu", (unsigned long)(seconds / 3600U),
             (unsigned long)(seconds / 60U % 60U), (unsigned long)(seconds % 60U));
    text(app, GSP_FACTORY_BIND_SLEEP_TIME, app->text);
    static const char *const modes[] = {"准备休眠…", "USB 供电 · 暗屏", "电池供电 · Light sleep", "电源状态未确认", "休眠暂不可用"};
    text(app, GSP_FACTORY_BIND_SLEEP_MODE, modes[s->sleep_mode <= FACTORY_SLEEP_ERROR ? s->sleep_mode : FACTORY_SLEEP_ERROR]);
    if (s->sleep_mode == FACTORY_SLEEP_LIGHT) {
        snprintf(app->text, sizeof(app->text), factory_locale_text(app->language, "MCU 累计休眠 %lu 秒"), (unsigned long)(s->light_sleep_ms / 1000U));
        text(app, GSP_FACTORY_BIND_SLEEP_DETAIL, app->text);
    } else {
        text(app, GSP_FACTORY_BIND_SLEEP_DETAIL, s->sleep_mode == FACTORY_SLEEP_PREPARING ? "准备中 · 点屏幕可返回" :
             s->sleep_mode == FACTORY_SLEEP_USB ? "USB 连接时仅降低亮度" :
             s->sleep_mode == FACTORY_SLEEP_ERROR ? "请唤醒后重试" : "确认电池供电后才进入低功耗");
    }
}

static void render_idea_dialog(struct app_factory *app);

static void render_status(struct app_factory *app)
{
    const factory_system_state_t *system = &app->snapshot.system;
    const bool show_usb = app->route != ROUTE_CAMERA && app->route != ROUTE_WELCOME && system->usb_known;
    const uint8_t key = (show_usb && system->usb_connected ? 1U : 0U) |
                        (show_usb && !system->usb_connected ? 2U : 0U) |
                        (app->snapshot.idea.saved ? 4U : 0U);
    if (FACTORY_CAMERA_UI_CACHE_ENABLED && app->status_view_valid && app->status_view_key == key) return;
    const unsigned errors = app->api_errors;
    visible(app, GSP_FACTORY_BIND_USB_CONNECTED, (key & 1U) != 0);
    visible(app, GSP_FACTORY_BIND_USB_DISCONNECTED, (key & 2U) != 0);
    visible(app, GSP_FACTORY_BIND_HOME_IDEA_SAVED, (key & 4U) != 0);
    app->status_view_valid = app->api_errors == errors;
    app->status_view_key = key;
}

static void render(struct app_factory *app, bool refresh_list)
{
    apply_theme(app);
    /* The camera toolbar and Vibe Mode's welcome logo occupy the status spot. */
    render_status(app);
    if (app->confirm == CONFIRM_IDEA) render_idea_dialog(app);
    switch (app->route) {
    case ROUTE_HOME:
        apply_home_modules(app);
        visible(app, GSP_FACTORY_BIND_HOME_IMU_READY, app->snapshot.imu_available);
        visible(app, GSP_FACTORY_BIND_HOME_IMU_UNAVAILABLE, !app->snapshot.imu_available);
        text(app, GSP_FACTORY_BIND_HOME_IMU_STATUS, app->snapshot.imu_checked ? "错误" : "--");
        if (app->snapshot.imu_available && !app->home_idle) {
            int16_t x, y;
            factory_imu_update(&app->imu, app->snapshot.accel_mg, app->snapshot.gyro_dps10, factory_motion_now_ms(), &x, &y);
            if (x != app->imu_x || y != app->imu_y) {
                checked(app, esp_gsp_component_set_position(app->ui, GSP_FACTORY_OBJ_KEY_HOME_IMU_BALL, x, y));
                app->imu_x = (int16_t)x;
                app->imu_y = (int16_t)y;
            }
        }
        text(app, GSP_FACTORY_BIND_HOME_CAMERA_STATE, app->snapshot.camera_wrong_slot ? "· 插错接口" :
             module_text(app->snapshot.camera_module));
        text(app, GSP_FACTORY_BIND_HOME_INTERACT_STATE, module_text(app->snapshot.interact_module));
        break;
    case ROUTE_CAMERA: render_camera(app); break;
    case ROUTE_INTERACT: render_interact(app); break;
    case ROUTE_EEPROM: render_eeprom(app); break;
    case ROUTE_KEYS: render_keys(app); break;
    case ROUTE_STORAGE: render_storage(app); break;
    case ROUTE_FILES: render_files(app, refresh_list); break;
    case ROUTE_EEPROM_PICKER:
        if (refresh_list) {
            checked(app, esp_gsp_list_set_total(app->ui, app->profile_list, (uint32_t)factory_backend_profile_count()));
            checked(app, esp_gsp_list_scroll_to(app->ui, app->profile_list, 0));
            checked(app, esp_gsp_list_refresh(app->ui, app->profile_list));
        }
        break;
    case ROUTE_AUDIO: render_audio(app); break;
    case ROUTE_SETTINGS: render_settings(app); break;
    case ROUTE_SLEEP: render_sleep(app); break;
    case ROUTE_LANGUAGE:
        visible(app, GSP_FACTORY_BIND_LANGUAGE_EN_SELECTED, app->language == FACTORY_LANGUAGE_EN);
        visible(app, GSP_FACTORY_BIND_LANGUAGE_ZH_SELECTED, app->language == FACTORY_LANGUAGE_ZH);
        break;
    default: break;
    }
}

static factory_page_t hardware_page(route_t route)
{
    switch (route) {
    case ROUTE_INTERACT: return FACTORY_PAGE_INTERACT;
    case ROUTE_CAMERA: return FACTORY_PAGE_CAMERA;
    case ROUTE_EEPROM: case ROUTE_EEPROM_PICKER: return FACTORY_PAGE_EEPROM;
    case ROUTE_KEYS: return FACTORY_PAGE_KEYS;
    case ROUTE_AUDIO: return FACTORY_PAGE_AUDIO;
    case ROUTE_SETTINGS: case ROUTE_LANGUAGE: case ROUTE_WELCOME: return FACTORY_PAGE_SETTINGS;
    case ROUTE_SLEEP: return FACTORY_PAGE_SLEEP;
    case ROUTE_STORAGE: case ROUTE_FILES: return FACTORY_PAGE_NAND;
    default: return FACTORY_PAGE_HOME;
    }
}

static void key_feedback(struct app_factory *app, unsigned key, const char *copy);

static void activate_route(struct app_factory *app, route_t previous_route)
{
    /* Navigation reveals a prepared page without a full-screen luminance
     * pulse. Cancel an earlier locale animation before clearing its cover. */
    checked(app, esp_gsp_component_stop_animation(app->ui, GSP_FACTORY_OBJ_KEY_PAGE_COVER,
                                                 GSP_FACTORY_PROP_KEY_OPACITY));
    const gsp_component_property_update_t updates[] = {
        {
            .component = page_keys[app->route], .property = GSP_FACTORY_PROP_KEY_VISIBLE,
            .value = {.type = GSP_VALUE_BOOL, .data.boolean = true}
        },
        {
            .component = page_keys[previous_route], .property = GSP_FACTORY_PROP_KEY_VISIBLE,
            .value = {.type = GSP_VALUE_BOOL, .data.boolean = false}
        },
        {
            .component = GSP_FACTORY_OBJ_KEY_PAGE_COVER, .property = GSP_FACTORY_PROP_KEY_OPACITY,
            .value = {.type = GSP_VALUE_I32, .data.i32 = 0}
        },
    };
#ifdef ESP_PLATFORM
    checked(app, esp_gsp_component_set_properties(app->ui, updates, sizeof(updates) / sizeof(updates[0])));
#else
    /* Reveal first so the non-batched bridge never has an empty page set. */
    for (size_t i = 0; i < sizeof(updates) / sizeof(updates[0]); ++i) {
        checked(app, esp_gsp_component_set_property(app->ui, updates[i].component, updates[i].property, &updates[i].value));
    }
#endif
}

static void show(struct app_factory *app, route_t route, bool push)
{
    if (route >= ROUTE_COUNT || route == app->route || app->snapshot.idea.busy) {
        return;
    }
    (void)factory_boot_shortcut(&app->boot_shortcut, &app->snapshot.system.keys[FACTORY_KEY_BOOT],
                                factory_motion_now_ms(), false);
    if (push && app->history_count < HISTORY_MAX) {
        app->history[app->history_count++] = app->route;
    }
    const route_t previous_route = app->route;
    set_panel_route(app, route, factory_motion_now_ms());
    camera_tools_set(app, false);
    factory_backend_set_activity_enabled(route == ROUTE_HOME || route == ROUTE_CAMERA || route == ROUTE_INTERACT);
    app->pending_file = false;
    app->pending_check = false;
    app->confirm = CONFIRM_NONE;
    visible(app, GSP_FACTORY_BIND_CONFIRM_DIALOG, false);
    visible(app, GSP_FACTORY_BIND_IDEA_DIALOG, false);
    visible(app, GSP_FACTORY_BIND_TOAST, false);
    app->toast_until_ms = 0U;
    /* Help is a temporary view of file/interaction state. Keep those owners
     * alive so returning does not rescan the folder or reset the LEDs. */
    factory_page_t mode = hardware_page(route);
    if (route == ROUTE_HELP && (app->snapshot.page == FACTORY_PAGE_NAND || app->snapshot.page == FACTORY_PAGE_INTERACT)) {
        mode = app->snapshot.page;
    }
    if (mode != FACTORY_PAGE_INTERACT) {
        app->guide_led_pending = false;
    }
    factory_backend_set_page(mode);
    factory_backend_snapshot(&app->snapshot);
    app->activity_key_seen = app->snapshot.activity.key_generation;
    app->activity_magnetic_seen = app->snapshot.activity.magnetic_generation;
    if (previous_route == ROUTE_KEYS || route == ROUTE_KEYS) {
        /* Drain test clicks at the route boundary, including releases sampled
         * after a touch exit. A held test press never becomes a shortcut. */
        for (unsigned i = 0; i < FACTORY_KEY_COUNT; ++i) {
            const factory_key_t *key = &app->snapshot.system.keys[i];
            app->key_press[i] = key->press_generation;
            app->key_click[i] = key->click_generation;
            app->key_test_down[i] = key->down;
            if (route == ROUTE_KEYS) {
                app->key_test_phase[i] = key->down ? 1U : 0U;
            }
            app->key_test_release[i] = previous_route == ROUTE_KEYS && (key->raw || key->down);
            app->key_test_last_press[i] = key->press_generation + (key->raw && !key->down ? 1U : 0U);
            app->key_until_ms[i] = 0;
            visible(app, i == FACTORY_KEY_AI ? GSP_FACTORY_BIND_KEY_AI_FEEDBACK : GSP_FACTORY_BIND_KEY_BOOT_FEEDBACK, false);
            if (route == ROUTE_KEYS && key->down) {
                key_feedback(app, i, "已按下");
            }
        }
    }
    /* Prepare the hidden page before the device's atomic visibility swap. */
    render(app, true);
    activate_route(app, previous_route);
    app->nav_until_ms = factory_motion_now_ms() + 100U;
    if (route == ROUTE_HOME) {
        checked(app, esp_gsp_canvas_invalidate(app->ui, GSP_FACTORY_BIND_HOME_FOCUS));
    }
    trace_state(app);
}

static void go_back(struct app_factory *app)
{
    if (app->route == ROUTE_FILES && strcmp(app->snapshot.nand_path, "/nand") != 0) {
        factory_backend_command(FACTORY_CMD_NAND_UP, 0);
        return;
    }
    show(app, app->history_count ? app->history[--app->history_count] : ROUTE_HOME, false);
}

static bool activity_route(struct app_factory *app, const factory_snapshot_t *snapshot, uint64_t now)
{
    const bool key = snapshot->activity.key_generation != app->activity_key_seen &&
                     snapshot->interact_module == FACTORY_MODULE_READY;
    const bool magnetic = snapshot->activity.magnetic_generation != app->activity_magnetic_seen &&
                          snapshot->camera_module == FACTORY_MODULE_READY && !snapshot->camera_wrong_slot;
    /* Consume events in every route. A blocked gesture never becomes a
     * delayed navigation after a dialog, manual action or hardware operation. */
    app->activity_key_seen = snapshot->activity.key_generation;
    app->activity_magnetic_seen = snapshot->activity.magnetic_generation;
    if ((!key && !magnetic) || !app->intro_done ||
            (app->route != ROUTE_HOME && app->route != ROUTE_CAMERA && app->route != ROUTE_INTERACT) ||
            app->confirm != CONFIRM_NONE || snapshot->idea.busy || snapshot->eeprom_busy ||
            app->vibe_pending || app->pointer_down || app->camera_tools || app->boot_shortcut.pending ||
            now < app->nav_until_ms) return false;
    const route_t target = key ? ROUTE_INTERACT : ROUTE_CAMERA;
    if (target == app->route) return false;
    app->history_count = 1;
    app->history[0] = ROUTE_HOME;
    app->snapshot = *snapshot;
    factory_feedback_pulse();
    show(app, target, false);
    return true;
}

static void notify(struct app_factory *app, notice_t level, const char *message, uint32_t ms)
{
    app->usb_power_notice = false;
    set_toast_notice(app, level);
    text(app, GSP_FACTORY_BIND_TOAST_TEXT, message);
    visible(app, GSP_FACTORY_BIND_TOAST, true);
    app->toast_until_ms = factory_motion_now_ms() + ms;
}

/* Fixed copy only: the scene generator derives the toast glyphs from these calls. */
static void toast(struct app_factory *app, notice_t level, const char *message)
{
    notify(app, level, message, 1450U);
}

static void camera_fold_notice(struct app_factory *app, const factory_snapshot_t *snapshot, uint64_t now)
{
    const unsigned facing = camera_facing(snapshot);
    const unsigned previous = app->camera_facing_seen;
    if (facing) app->camera_facing_seen = facing;
    /* Consume orientation outside the camera too; protected pages never queue
     * a notification for later, and initial calibration is not a fold. */
    if (!facing || !previous || facing == previous || app->route != ROUTE_CAMERA ||
            app->confirm != CONFIRM_NONE || snapshot->idea.busy || snapshot->eeprom_busy || app->vibe_pending) return;
    toast(app, NOTICE_INFO, facing == FACTORY_CAMERA_FACING_FRONT ? "已切换为前置相机" : "已切换为后置相机");
    app->toast_until_ms = now + 1500U;
}

static void render_idea_dialog(struct app_factory *app)
{
    const factory_idea_state_t *state = &app->snapshot.idea;
    const bool finished = app->idea_dialog_running && !state->busy;
    const bool can_format = finished && !state->saved && !state->copy_saved && state->phase == FACTORY_IDEA_FAILED &&
        state->error != FACTORY_IDEA_ERR_RECORD;
    visible(app, GSP_FACTORY_BIND_IDEA_FORMAT_BUTTON, can_format);
    visible(app, GSP_FACTORY_BIND_IDEA_CANCEL_BUTTON, !state->busy && !(finished && state->saved));
    visible(app, GSP_FACTORY_BIND_IDEA_DONE_BUTTON, finished && state->saved);
    visible(app, GSP_FACTORY_BIND_IDEA_SAVE_BUTTON, !state->busy && !(finished && state->saved));
    text(app, GSP_FACTORY_BIND_IDEA_CANCEL_COPY, finished ? "完成" : "取消");
    text(app, GSP_FACTORY_BIND_IDEA_SAVE_COPY, finished ? "重试" : "保存");
    const char *body = "将当前 IDEA 保存到 NAND Flash？";
    if (state->busy) {
        const char *phase = state->phase == FACTORY_IDEA_FORMATTING ? "正在格式化…" :
            state->phase == FACTORY_IDEA_COPYING ? "正在保存…" :
            state->phase == FACTORY_IDEA_VERIFYING ? "正在校验…" :
            state->phase == FACTORY_IDEA_COMMITTING ? "正在提交…" : "检查当前版本…";
        body = phase;
        unsigned percent = state->total ? (unsigned)((state->completed >= state->total ? state->total : state->completed) * 90U / state->total) : 0U;
        if (state->total && state->completed >= state->total && state->phase == FACTORY_IDEA_VERIFYING) percent = 95U;
        if (state->phase == FACTORY_IDEA_COMMITTING) percent = 99U;
        if (percent > app->idea_progress) app->idea_progress = percent;
    } else if (finished) {
        body = state->saved ? "已保存到 NAND Flash。\n在 Vibe Mode 的「我的 IDEA」中打开。" :
            state->error == FACTORY_IDEA_ERR_RECORD ? "IDEA 已保存，状态标记失败。\n请重试。" :
            state->error == FACTORY_IDEA_ERR_FULL ? "存储空间不足，请释放空间后重试。" :
            "存储读写失败，请稍后重试。";
    }
    if (finished && state->saved) app->idea_progress = 100U;
    const notice_t level = !finished || state->saved ? NOTICE_INFO :
        state->error == FACTORY_IDEA_ERR_RECORD ? NOTICE_WARNING : NOTICE_ERROR;
    if (level != app->dialog_notice) set_dialog_notice(app, GSP_FACTORY_BIND_IDEA_GLYPH, level);
    visible(app, GSP_FACTORY_BIND_IDEA_METER, (state->busy || finished) && !can_format);
    checked(app, esp_gsp_set_value(app->ui, GSP_FACTORY_BIND_IDEA_PROGRESS, (int32_t)app->idea_progress));
    snprintf(app->text, sizeof(app->text), "%u%%", app->idea_progress);
    text(app, GSP_FACTORY_BIND_IDEA_PERCENT, app->text);
    text(app, GSP_FACTORY_BIND_IDEA_BODY, body);
}

static void set_confirm(struct app_factory *app, confirm_t mode)
{
    (void)factory_boot_shortcut(&app->boot_shortcut, &app->snapshot.system.keys[FACTORY_KEY_BOOT],
                                factory_motion_now_ms(), false);
    app->confirm = mode;
    visible(app, GSP_FACTORY_BIND_CONFIRM_DIALOG, mode == CONFIRM_EEPROM || mode == CONFIRM_NOTICE ||
            mode == CONFIRM_IDEA_FORMAT || mode == CONFIRM_BRIGHTNESS);
    visible(app, GSP_FACTORY_BIND_IDEA_DIALOG, mode == CONFIRM_IDEA);
    if (mode == CONFIRM_NONE) {
        for (unsigned i = 0; i < FACTORY_KEY_COUNT; ++i) {
            const factory_key_t *key = &app->snapshot.system.keys[i];
            app->key_press[i] = key->press_generation;
            app->key_click[i] = key->click_generation;
            app->key_test_release[i] = key->raw || key->down;
            app->key_test_last_press[i] = key->press_generation + (key->raw && !key->down ? 1U : 0U);
        }
        trace_state(app);
        return;
    }
    if (mode == CONFIRM_IDEA) {
        app->idea_dialog_running = false;
        app->idea_progress = 0;
        set_dialog_notice(app, GSP_FACTORY_BIND_IDEA_GLYPH, NOTICE_INFO);
        render_idea_dialog(app);
        trace_state(app);
        return;
    }
    const bool notice = mode == CONFIRM_NOTICE || mode == CONFIRM_BRIGHTNESS;
    set_dialog_notice(app, GSP_FACTORY_BIND_CONFIRM_GLYPH, mode == CONFIRM_BRIGHTNESS ? NOTICE_INFO :
                      notice ? NOTICE_ERROR : NOTICE_WARNING);
    visible(app, GSP_FACTORY_BIND_CONFIRM_CANCEL_BUTTON, !notice);
    visible(app, GSP_FACTORY_BIND_CONFIRM_EEPROM_BUTTON, !notice);
    visible(app, GSP_FACTORY_BIND_CONFIRM_OK_BUTTON, notice);
    if (mode == CONFIRM_IDEA_FORMAT) {
        text(app, GSP_FACTORY_BIND_CONFIRM_CANCEL_COPY, "取消");
        text(app, GSP_FACTORY_BIND_CONFIRM_TITLE, "格式化 NAND Flash？");
        text(app, GSP_FACTORY_BIND_CONFIRM_BODY, "将清空 NAND Flash 的全部文件，\n再自动保存当前 IDEA。");
        text(app, GSP_FACTORY_BIND_CONFIRM_ACTION, "格式化并保存");
        trace_state(app);
        return;
    }
    if (mode == CONFIRM_BRIGHTNESS) {
        text(app, GSP_FACTORY_BIND_CONFIRM_TITLE, "低功耗模式已开启");
        text(app, GSP_FACTORY_BIND_CONFIRM_BODY, "低功耗下亮度锁定，最高 30%。\n关闭后会恢复之前设置的亮度。");
        trace_state(app);
        return;
    }
    if (notice) {
        text(app, GSP_FACTORY_BIND_CONFIRM_TITLE, "摄像头插错接口");
        text(app, GSP_FACTORY_BIND_CONFIRM_BODY, "摄像头仅支持左侧接口。\n请拔出后重新插入左侧接口。");
        trace_state(app);
        return;
    }
    text(app, GSP_FACTORY_BIND_CONFIRM_CANCEL_COPY, "取消");
    text(app, GSP_FACTORY_BIND_CONFIRM_TITLE, "确认烧写？");
    text(app, GSP_FACTORY_BIND_CONFIRM_ACTION, "确认烧写");
    app->confirmed_profile = app->snapshot.eeprom_profile;
    app->confirmed_slot = app->snapshot.eeprom_slot;
    snprintf(app->text, sizeof(app->text), factory_locale_text(app->language, "%s · %s\n将覆盖模块识别信息并校验。"),
             factory_locale_text(app->language, factory_backend_profile_name(app->confirmed_profile)),
             factory_locale_text(app->language, app->confirmed_slot == FACTORY_EEPROM_SLOT_LEFT ? "左侧接口" : "右侧接口"));
    text(app, GSP_FACTORY_BIND_CONFIRM_BODY, app->text);
    trace_state(app);
}

static gsp_err_t bind_file_row(esp_gsp_handle_t ui, esp_gsp_row_t row, uint32_t index, void *ctx)
{
    (void)ctx;
    const struct app_factory *app = atomic_load_explicit(&list_controller, memory_order_acquire);
    if (!app || app->ui != ui) {
        return GSP_ERR_INVALID_ARG;
    }
    if (index >= app->snapshot.file_count) {
        return GSP_ERR_INVALID_ARG;
    }
    const factory_file_t *file = &app->snapshot.files[index];
    char meta[48];
    if (file->directory) {
        snprintf(meta, sizeof(meta), "%s", factory_locale_text(app->language, "文件夹 · 点按查看"));
    } else {
        char bytes[24];
        format_bytes(bytes, sizeof(bytes), file->size);
        snprintf(meta, sizeof(meta), factory_locale_text(app->language, "文件 · %s"), bytes);
    }
    const esp_gsp_err_t first = esp_gsp_row_set_text(ui, row, GSP_FACTORY_TEMPLATE_FILE_ROW_FILE_ROW_TEXT_TEXT_SLOT, file->name);
    const esp_gsp_err_t second = esp_gsp_row_set_text(ui, row, GSP_FACTORY_TEMPLATE_FILE_ROW_FILE_ROW_META_TEXT_SLOT, meta);
    char order[12];
    snprintf(order, sizeof(order), "%02" PRIu32, index + 1U);
    const esp_gsp_err_t third = esp_gsp_row_set_text(ui, row, GSP_FACTORY_TEMPLATE_FILE_ROW_FILE_ROW_INDEX_TEXT_SLOT, order);
    return first == ESP_GSP_OK && second == ESP_GSP_OK && third == ESP_GSP_OK ? GSP_OK : GSP_ERR_INVALID_ARG;
}

static gsp_err_t bind_profile_row(esp_gsp_handle_t ui, esp_gsp_row_t row, uint32_t index, void *ctx)
{
    (void)ctx;
    const struct app_factory *app = atomic_load_explicit(&list_controller, memory_order_acquire);
    if (!app || app->ui != ui) {
        return GSP_ERR_INVALID_ARG;
    }
    const size_t profile = factory_eeprom_profile_at(index);
    const factory_eeprom_profile_info_t *info = factory_eeprom_profile_info(profile);
    if (!info) {
        return GSP_ERR_INVALID_ARG;
    }
    const char *slot = info->fixed_slot == FACTORY_EEPROM_SLOT_LEFT ? "左侧接口" :
                       info->fixed_slot == FACTORY_EEPROM_SLOT_RIGHT ? "右侧接口" : "请按实际插入位置选择接口";
    char meta[128];
    if (profile == app->snapshot.eeprom_profile) {
        snprintf(meta, sizeof(meta), "%s · %s", factory_locale_text(app->language, "已选择"), factory_locale_text(app->language, slot));
    } else {
        snprintf(meta, sizeof(meta), "%s", factory_locale_text(app->language, slot));
    }
    const esp_gsp_err_t first = esp_gsp_row_set_text(ui, row, GSP_FACTORY_TEMPLATE_PROFILE_ROW_PROFILE_ROW_NAME_TEXT_SLOT, factory_locale_text(app->language, info->label));
    const esp_gsp_err_t second = esp_gsp_row_set_text(ui, row, GSP_FACTORY_TEMPLATE_PROFILE_ROW_PROFILE_ROW_SLOT_TEXT_SLOT, meta);
    /* The compact symbol font uses original profile IDs, not visual row IDs. */
    const char icon[2] = {(char)('A' + profile), '\0'};
    const char accent[2] = {(char)('a' + profile), '\0'};
    const esp_gsp_err_t third = esp_gsp_row_set_text(ui, row, GSP_FACTORY_TEMPLATE_PROFILE_ROW_PROFILE_ROW_ICON_TEXT_SLOT, icon);
    const esp_gsp_err_t fourth = esp_gsp_row_set_text(ui, row, GSP_FACTORY_TEMPLATE_PROFILE_ROW_PROFILE_ROW_ICON_ACCENT_TEXT_SLOT, accent);
    return first == ESP_GSP_OK && second == ESP_GSP_OK && third == ESP_GSP_OK &&
           fourth == ESP_GSP_OK ? GSP_OK : GSP_ERR_INVALID_ARG;
}

static float pulse(uint32_t t, uint32_t duration, float begin, float rise, float hold, float end)
{
    const float phase = (float)(t % duration) / (float)duration;
    if (phase < begin || phase >= end) {
        return 0.0f;
    }
    if (phase < rise) {
        return factory_motion_ease((phase - begin) / (rise - begin), 0.42f, 0.58f);
    }
    if (phase < hold) {
        return 1.0f;
    }
    return 1.0f - factory_motion_ease((phase - hold) / (end - hold), 0.42f, 0.58f);
}

static void animate_home_arrows(struct app_factory *app, uint32_t age)
{
    const int nudge = (int)lroundf(8.0f * pulse(age, 1600U, 0.08f, 0.38f, 0.46f, 0.72f));
    const bool ready[] = {camera_ready(&app->snapshot), app->snapshot.interact_module == FACTORY_MODULE_READY};
    static const gsp_component_key_t arrows[] = {
        GSP_FACTORY_OBJ_KEY_HOME_CAMERA_INSERT_ARROW, GSP_FACTORY_OBJ_KEY_HOME_INTERACT_INSERT_ARROW,
    };
    for (unsigned i = 0; i < 2U; ++i) {
        const int offset = ready[i] ? 0 : nudge;
        if (app->home_arrow_offset[i] != offset) {
            scalar(app, arrows[i], GSP_FACTORY_PROP_KEY_X, i == 0U ? 18 - offset : 184 + offset);
            app->home_arrow_offset[i] = (int16_t)offset;
        }
    }
}

static void animate_home(struct app_factory *app, uint64_t now)
{
    const uint32_t age = (uint32_t)(now - app->origin_ms);
    animate_home_arrows(app, age);
    app->focus.cycle_ms = age % 5800U;
    if (app->focus.cycle_ms >= 1392U && app->focus.cycle_ms <= 4466U) {
        checked(app, esp_gsp_canvas_invalidate(app->ui, GSP_FACTORY_BIND_HOME_FOCUS));
    }
    const int dot = 130 + (int)(125.0f * pulse(age, 3000U, 0.7f, 0.8f, 0.83f, 1.0f));
    if (app->motion_values[0] != dot) {
        opacity(app, GSP_FACTORY_OBJ_KEY_AUTO_DOT, dot);
        app->motion_values[0] = (int16_t)dot;
    }
    static const gsp_component_key_t leds[] = {
        GSP_FACTORY_OBJ_KEY_HOME_LED_0, GSP_FACTORY_OBJ_KEY_HOME_LED_1, GSP_FACTORY_OBJ_KEY_HOME_LED_2,
        GSP_FACTORY_OBJ_KEY_HOME_LED_3, GSP_FACTORY_OBJ_KEY_HOME_LED_4, GSP_FACTORY_OBJ_KEY_HOME_LED_5,
    };
    for (unsigned i = 0; i < 6U; ++i) {
        const uint32_t time = age > i * 160U ? age - i * 160U : 0U;
        const int value = (int)(170.0f * pulse(time, 4400U, 0.08f, 0.22f, 0.30f, 0.44f));
        if (app->motion_values[i + 1U] != value) {
            opacity(app, leds[i], value);
            app->motion_values[i + 1U] = (int16_t)value;
        }
    }
    const int touch = (int)(180.0f * pulse(age, 5600U, 0.34f, 0.44f, 0.52f, 0.64f));
    if (app->motion_values[7] != touch) {
        static const gsp_component_key_t edges[] = {GSP_FACTORY_OBJ_KEY_HOME_TOUCH_0, GSP_FACTORY_OBJ_KEY_HOME_TOUCH_1,
                                                    GSP_FACTORY_OBJ_KEY_HOME_TOUCH_2, GSP_FACTORY_OBJ_KEY_HOME_TOUCH_3
                                                   };
        for (unsigned i = 0; i < 4U; ++i) {
            opacity(app, edges[i], touch);
        }
        app->motion_values[7] = (int16_t)touch;
    }
    const int ir = (int)(140.0f * pulse(age, 5600U, 0.65f, 0.70f, 0.76f, 0.85f));
    if (app->motion_values[8] != ir) {
        opacity(app, GSP_FACTORY_OBJ_KEY_HOME_IR, ir);
        app->motion_values[8] = (int16_t)ir;
    }
    if (!app->intro_done) {
        static const gsp_component_key_t groups[] = {
            GSP_FACTORY_OBJ_KEY_HOME_CAMERA, GSP_FACTORY_OBJ_KEY_HOME_INTERACT, GSP_FACTORY_OBJ_KEY_HOME_SUPPORT,
        };
        static const gsp_component_key_t covers[] = {
            GSP_FACTORY_OBJ_KEY_HOME_CAMERA_COVER, GSP_FACTORY_OBJ_KEY_HOME_INTERACT_COVER, GSP_FACTORY_OBJ_KEY_HOME_SUPPORT_COVER,
        };
        const uint32_t delays[] = {0U, 75U, 150U};
        const int32_t xs[] = {16, 246, 16};
        const int32_t ys[] = {64, 64, 350};
        for (unsigned i = 0; i < 3U; ++i) {
            const uint32_t duration = i == 2U ? 430U : 480U;
            float progress = age > delays[i] ? (float)(age - delays[i]) / (float)duration : 0.0f;
            if (progress > 1.0f) {
                progress = 1.0f;
            }
            const float remaining = (1.0f - progress) * (1.0f - progress) * (1.0f - progress);
            checked(app, esp_gsp_component_set_position(app->ui, groups[i], xs[i], ys[i] + (int32_t)(12.0f * remaining)));
            const int cover = (int)(255.0f * remaining);
            if (app->motion_values[9U + i] != cover) {
                opacity(app, covers[i], cover);
                app->motion_values[9U + i] = (int16_t)cover;
            }
        }
        app->intro_done = age >= 850U;
    }
}

static void key_feedback(struct app_factory *app, unsigned key, const char *copy)
{
    const bool ai = key == FACTORY_KEY_AI;
    text(app, ai ? GSP_FACTORY_BIND_KEY_AI_COPY : GSP_FACTORY_BIND_KEY_BOOT_COPY, copy);
    visible(app, ai ? GSP_FACTORY_BIND_KEY_AI_FEEDBACK : GSP_FACTORY_BIND_KEY_BOOT_FEEDBACK, true);
    app->key_until_ms[key] = factory_motion_now_ms() + 750U;
}

static void physical_keys(struct app_factory *app)
{
    const factory_system_state_t *s = &app->snapshot.system;
    bool boot_consumed = false;
    if (s->wake_generation != app->wake_generation) {
        (void)factory_boot_shortcut(&app->boot_shortcut, &s->keys[FACTORY_KEY_BOOT], factory_motion_now_ms(), false);
        app->wake_generation = s->wake_generation;
        const factory_wake_t reason = s->wake_reason;
        const unsigned long seconds = s->elapsed_seconds;
        for (unsigned i = 0; i < FACTORY_KEY_COUNT; ++i) {
            app->key_press[i] = s->keys[i].press_generation;
            app->key_click[i] = s->keys[i].click_generation;
        }
        app->history_count = 0;
        show(app, reason == FACTORY_WAKE_BOOT ? ROUTE_SETTINGS : ROUTE_HOME, false);
        app->nav_until_ms = factory_motion_now_ms() + 400U;
        const char *source = reason == FACTORY_WAKE_AI ? "AI 键唤醒" : reason == FACTORY_WAKE_TOUCH ? "屏幕触摸唤醒" :
            reason == FACTORY_WAKE_BOOT ? "BOOT 键唤醒" : reason == FACTORY_WAKE_USB ? "USB 接入唤醒" : "屏幕已唤醒";
        snprintf(app->text, sizeof(app->text), factory_locale_text(app->language, "已息屏 %lu 秒 · %s"), seconds, factory_locale_text(app->language, source));
        notify(app, NOTICE_INFO, app->text, 3000U);
        if (reason == FACTORY_WAKE_AI) {
            key_feedback(app, FACTORY_KEY_AI, "唤醒屏幕");
        }
        return;
    }
    for (unsigned i = 0; i < FACTORY_KEY_COUNT; ++i) {
        const factory_key_t key = app->snapshot.system.keys[i];
        /* Like Vibe Mode's first run, the language step only leaves by a choice. */
        if (app->confirm != CONFIRM_NONE || app->snapshot.idea.busy || app->snapshot.eeprom_busy ||
                app->route == ROUTE_WELCOME) {
            if (app->snapshot.eeprom_busy && key.press_generation != app->key_press[i]) {
                key_feedback(app, i, "请稍候");
                factory_feedback_pulse();
            }
            app->key_press[i] = key.press_generation;
            app->key_click[i] = key.click_generation;
            app->key_test_release[i] = key.raw || key.down;
            app->key_test_last_press[i] = key.press_generation + (key.raw && !key.down ? 1U : 0U);
            continue;
        }
        if (app->key_test_release[i]) {
            if ((int32_t)(key.press_generation - app->key_test_last_press[i]) <= 0) {
                if (i == FACTORY_KEY_BOOT) boot_consumed = true;
                app->key_press[i] = key.press_generation;
                app->key_click[i] = key.click_generation;
                if (!key.raw && !key.down) {
                    app->key_test_release[i] = false;
                }
                continue;
            }
            /* A fresh press proves the test release already completed, even
             * if both edges arrived between UI snapshots. */
            app->key_test_release[i] = false;
            if (key.down) {
                app->key_click[i] = key.click_generation;
            }
        }
        if (app->route == ROUTE_KEYS) {
            const bool pressed = key.press_generation != app->key_press[i];
            if (pressed || key.down != app->key_test_down[i]) {
                app->key_test_phase[i] = key.down ? 1U : 2U;
            }
            if (pressed || key.down != app->key_test_down[i] || key.click_generation != app->key_click[i]) {
                key_feedback(app, i, key.down ? "已按下" : "未按下");
            }
            if (pressed) {
                factory_feedback_pulse();
            }
            app->key_press[i] = key.press_generation;
            app->key_click[i] = key.click_generation;
            app->key_test_down[i] = key.down;
            continue;
        }
        if (key.press_generation != app->key_press[i]) {
            app->key_press[i] = key.press_generation;
            key_feedback(app, i, app->snapshot.eeprom_busy ? "请稍候" : i == FACTORY_KEY_BOOT ? "打开设置" :
                app->route == ROUTE_HOME ? "进入息屏" : app->route == ROUTE_SLEEP ? "唤醒屏幕" : "返回主页");
            factory_feedback_pulse();
        }
        if (key.click_generation == app->key_click[i]) {
            continue;
        }
        app->key_click[i] = key.click_generation;
        app->key_until_ms[i] = factory_motion_now_ms() + 750U;
        if (app->snapshot.eeprom_busy) {
            continue;
        }
        if (app->route == ROUTE_SLEEP) {
            factory_backend_command(FACTORY_CMD_WAKE, i == FACTORY_KEY_AI ? FACTORY_WAKE_AI : FACTORY_WAKE_BOOT);
            continue;
        }
        if (i == FACTORY_KEY_BOOT) continue;
        app->history_count = 0;
        show(app, app->route == ROUTE_HOME ? ROUTE_SLEEP : ROUTE_HOME, false);
    }
    const bool enabled = app->route != ROUTE_KEYS && app->route != ROUTE_SLEEP && app->route != ROUTE_WELCOME &&
        app->confirm == CONFIRM_NONE && !app->camera_tools && !app->snapshot.eeprom_busy && !app->snapshot.idea.busy &&
        !app->key_test_release[FACTORY_KEY_BOOT] && !boot_consumed;
    const factory_boot_event_t boot = factory_boot_shortcut(&app->boot_shortcut, &s->keys[FACTORY_KEY_BOOT],
                                                           factory_motion_now_ms(), enabled);
    if (boot == FACTORY_BOOT_DOUBLE) set_confirm(app, CONFIRM_IDEA);
    else if (boot == FACTORY_BOOT_SINGLE) {
        app->history_count = 0;
        show(app, ROUTE_SETTINGS, false);
    }
}

static void initialize_ui(struct app_factory *app)
{
    localize(app);
    factory_backend_snapshot(&app->snapshot);
    if (app->snapshot.language_required) {
        app->route = ROUTE_WELCOME;
        factory_backend_set_page(hardware_page(ROUTE_WELCOME));
        visible(app, GSP_FACTORY_BIND_HOME, false);
        visible(app, GSP_FACTORY_BIND_WELCOME_PAGE, true);
    }
    factory_backend_set_activity_enabled(app->route == ROUTE_HOME || app->route == ROUTE_CAMERA || app->route == ROUTE_INTERACT);
    app->activity_key_seen = app->snapshot.activity.key_generation;
    app->activity_magnetic_seen = app->snapshot.activity.magnetic_generation;
    render(app, false);
    app->origin_ms = factory_motion_now_ms();
    app->home_activity_ms = app->origin_ms;
    animate_home(app, app->origin_ms);
    /* Reveal only after localized copy, the correct route and QR are ready. */
    opacity(app, GSP_FACTORY_OBJ_KEY_PAGE_COVER, 0);
    app->initializing = false;
}

static void tick(esp_gsp_handle_t ui, void *ctx)
{
    (void)ui;
    struct app_factory *app = ctx;
#ifdef ESP_PLATFORM
    if (app->initializing) {
        initialize_ui(app);
        xSemaphoreGive(app->initialized);
        return;
    }
#endif
    const uint64_t now = factory_motion_now_ms();
    factory_key_t keys[FACTORY_KEY_COUNT];
    factory_backend_read_keys(keys);
    const bool keys_changed = memcmp(keys, app->snapshot.system.keys, sizeof(keys)) != 0;
    memcpy(app->snapshot.system.keys, keys, sizeof(keys));
    app->snapshot.keys.ai = keys[FACTORY_KEY_AI].down;
    app->snapshot.keys.boot = keys[FACTORY_KEY_BOOT].down;
    if (keys_changed) {
        home_activity(app, now);
    }
    physical_keys(app);
    if (keys_changed) {
        if (app->route == ROUTE_KEYS) render_keys(app);
        trace_state(app);
    }
    for (unsigned i = 0; i < FACTORY_KEY_COUNT; ++i) {
        if (app->key_until_ms[i] && now >= app->key_until_ms[i] && !app->snapshot.system.keys[i].down) {
            app->key_until_ms[i] = 0;
            visible(app, i == FACTORY_KEY_AI ? GSP_FACTORY_BIND_KEY_AI_FEEDBACK : GSP_FACTORY_BIND_KEY_BOOT_FEEDBACK, false);
        }
    }
    if (app->storage_progress_pending) {
        app->storage_progress_pending = false;
        if (app->route == ROUTE_STORAGE) {
            const factory_snapshot_t *s = &app->snapshot;
            int32_t width = 1;
            if (s->storage_valid && s->storage_total_bytes && s->storage_free_bytes <= s->storage_total_bytes) {
                const uint64_t used = s->storage_total_bytes - s->storage_free_bytes;
                width = (int32_t)(384.0 * (double)used / (double)s->storage_total_bytes);
            }
            scalar(app, GSP_FACTORY_OBJ_KEY_STORAGE_PROGRESS, GSP_FACTORY_PROP_KEY_W, width > 0 ? width : 1);
        }
    }
    if (app->pending_file && now >= app->file_until_ms) {
        app->pending_file = false;
        if (app->route == ROUTE_FILES) {
            toast(app, NOTICE_WARNING, "文件夹读取未完成，请刷新后重试");
        }
    }
    if (app->pending_check && now >= app->check_until_ms) {
        app->pending_check = false;
        if (app->route == ROUTE_CAMERA) {
            toast(app, NOTICE_WARNING, "暂时无法确认画面，请重试");
        }
    }
    if (app->toast_until_ms && now >= app->toast_until_ms) {
        app->toast_until_ms = 0U;
        visible(app, GSP_FACTORY_BIND_TOAST, false);
    }
    if (app->ir_until_ms && now >= app->ir_until_ms) {
        app->ir_until_ms = 0U;
        if (app->route == ROUTE_INTERACT) {
            render_interact(app);
        }
    }
    update_home_idle(app, now);
    if (app->route == ROUTE_HOME && !app->home_idle) {
        animate_home(app, now);
    }
    if (app->route == ROUTE_INTERACT && app->snapshot.interact_available) {
        const uint32_t phase = (uint32_t)(now % 1200U);
        const int32_t glow = 195 + (int32_t)((phase < 600U ? phase : 1200U - phase) / 10U);
        if (app->snapshot.interact.key_l) {
            opacity(app, GSP_FACTORY_OBJ_KEY_TOUCH_LEFT_FEEDBACK, 255 - glow);
        }
        if (app->snapshot.interact.key_r) {
            opacity(app, GSP_FACTORY_OBJ_KEY_TOUCH_RIGHT_FEEDBACK, 255 - glow);
        }
    }
    /* Observe startup completion on the next animation tick. Once ready,
     * retain the normal snapshot cadence for steady-state pages. */
    const bool waiting_for_module = (app->route == ROUTE_CAMERA && !app->snapshot.camera_available) ||
                                   (app->route == ROUTE_INTERACT && !app->snapshot.interact_available);
    const uint32_t snapshot_ms = waiting_for_module ? ANIMATION_MS : SNAPSHOT_MS;
    if (now - app->last_snapshot_ms < snapshot_ms && !app->boot_shortcut.pending) {
        return;
    }
    app->last_snapshot_ms = now;
    factory_backend_snapshot(&app->next);
    if (app->route == ROUTE_HOME && app->next.system.source != app->snapshot.system.source) {
        home_activity(app, now);
    }
    const bool navigated = activity_route(app, &app->next, now);
    camera_fold_notice(app, &app->next, now);
    if (navigated) return;
    if (app->pending_file && app->next.file_selection_generation != app->file_generation) {
        app->pending_file = false;
        if (!app->next.file_selection_ok && app->route == ROUTE_FILES) {
            toast(app, NOTICE_ERROR, "无法读取文件夹，请刷新后重试");
        }
    }
    if (app->pending_check && app->next.camera_check_generation != app->check_generation) {
        app->pending_check = false;
        if (app->route == ROUTE_CAMERA) {
            toast(app, app->next.camera_check_ok ? NOTICE_INFO : NOTICE_WARNING,
                  app->next.camera_check_ok ? "画面正常" : "暂时无法读取画面");
        }
    }
    /* Read-only worker telemetry must not invalidate a static UI frame. */
    app->next.hardware_polls = app->snapshot.hardware_polls;
    if (memcmp(&app->snapshot, &app->next, sizeof(app->snapshot)) == 0) {
        if (app->boot_shortcut.pending) physical_keys(app);
        return;
    }
    const bool files_changed = app->snapshot.file_count != app->next.file_count ||
                               memcmp(app->snapshot.files, app->next.files, sizeof(app->next.files)) != 0;
    const bool path_changed = strcmp(app->snapshot.nand_path, app->next.nand_path) != 0;
    app->snapshot = app->next;
    const bool relocalized = app->snapshot.language != app->language;
    if (relocalized) {
        app->language = app->snapshot.language;
        localize(app);
    }
    const bool language_failed = app->snapshot.language_generation != app->language_generation &&
                                 app->snapshot.language_error != 0;
    app->language_generation = app->snapshot.language_generation;
    const bool just_woke = app->snapshot.system.wake_generation != app->wake_generation;
    physical_keys(app);
    render(app, files_changed || path_changed);
    if (app->route == ROUTE_WELCOME && !app->snapshot.language_required) {
        app->history_count = 0;
        show(app, ROUTE_HOME, false);
    } else if (language_failed && (app->route == ROUTE_LANGUAGE || app->route == ROUTE_WELCOME)) {
        toast(app, NOTICE_ERROR, "操作失败，请稍后重试");
    } else if (relocalized) {
        /* On the device, GSP 1.5.1's partial redraw of a reshaped visible label
         * can drop the glyph before a word wrap (「与 Vibe Mod」). Reuse the
         * navigation fade so whole-page frames follow the new copy. */
        opacity(app, GSP_FACTORY_OBJ_KEY_PAGE_COVER, 110);
        tween_opacity(app, GSP_FACTORY_OBJ_KEY_PAGE_COVER, 0, 200U);
    }
    if (app->snapshot.camera_wrong_slot != app->camera_wrong_port) {
        app->camera_wrong_port = app->snapshot.camera_wrong_slot;
        app->wrong_port_pending = app->camera_wrong_port;
        if (!app->camera_wrong_port && app->confirm == CONFIRM_NOTICE) set_confirm(app, CONFIRM_NONE);
    }
    /* Once per misplacement; never over another dialog, the language step,
     * sleep or the key test, which owns the physical keys. */
    if (app->wrong_port_pending && app->confirm == CONFIRM_NONE && !app->snapshot.idea.busy &&
            !app->snapshot.eeprom_busy && app->route != ROUTE_WELCOME && app->route != ROUTE_SLEEP &&
            app->route != ROUTE_KEYS) {
        app->wrong_port_pending = false;
        set_confirm(app, CONFIRM_NOTICE);
    }
    if (app->usb_notice_ready && app->usb_generation != app->snapshot.system.usb_generation && !just_woke) {
        toast(app, NOTICE_INFO, app->snapshot.system.usb_connected ? "USB 数据已连接" : "USB 数据未连接");
    }
    app->usb_generation = app->snapshot.system.usb_generation;
    app->usb_notice_ready = true;
    if (!app->snapshot.system.usb_power_only) {
        app->usb_power_only_generation = app->snapshot.system.usb_power_only_generation;
    } else if (app->usb_power_only_generation != app->snapshot.system.usb_power_only_generation &&
            !just_woke && app->confirm == CONFIRM_NONE && !app->snapshot.idea.busy &&
            !app->snapshot.eeprom_busy && app->route != ROUTE_WELCOME &&
            app->route != ROUTE_SLEEP && app->route != ROUTE_KEYS) {
        toast(app, NOTICE_WARNING, "仅供电，请用数据线连接电脑");
        app->toast_until_ms = 0U;
        app->usb_power_notice = true;
        app->usb_power_only_generation = app->snapshot.system.usb_power_only_generation;
    }
    trace_state(app);
}

static void pointer(esp_gsp_handle_t ui, int32_t x, int32_t y, bool down, void *ctx)
{
    (void)ui;
    struct app_factory *app = ctx;
    if (down || app->pointer_down) {
        home_activity(app, factory_motion_now_ms());
    }
    if (down && !app->pointer_down && app->usb_power_notice) {
        app->usb_power_notice = false;
        app->toast_until_ms = 0U;
        visible(app, GSP_FACTORY_BIND_TOAST, false);
        trace_state(app);
    }
    if (app->confirm != CONFIRM_NONE || app->snapshot.idea.busy) {
        app->pointer_down = down;
        app->pressed = 0U;
        return;
    }
    if (app->route == ROUTE_SLEEP) {
        if (down && !app->pointer_down) {
            factory_backend_command(FACTORY_CMD_WAKE, FACTORY_WAKE_TOUCH);
        }
        app->pointer_down = down;
        app->pressed = 0U;
        return;
    }
    if (app->route != ROUTE_HOME || !app->intro_done || factory_motion_now_ms() < app->nav_until_ms) {
        app->pointer_down = down;
        app->pressed = 0U;
        return;
    }
    const bool camera_card = x >= 16 && x < 234;
    const bool interact_card = x >= 246 && x < 464;
    if (down && !app->pointer_down && y >= 64 && y < 336 && (camera_card || interact_card)) {
        app->pressed = camera_card ? 1U : 2U;
        const gsp_component_key_t key = app->pressed == 1U ? GSP_FACTORY_OBJ_KEY_HOME_CAMERA : GSP_FACTORY_OBJ_KEY_HOME_INTERACT;
        const gsp_component_key_t shade = app->pressed == 1U ? GSP_FACTORY_OBJ_KEY_HOME_CAMERA_PRESS : GSP_FACTORY_OBJ_KEY_HOME_INTERACT_PRESS;
        checked(app, esp_gsp_component_set_position(app->ui, key, app->pressed == 1U ? 16 : 246, 65));
        opacity(app, shade, 18);
    } else if (!down && app->pointer_down && app->pressed) {
        const gsp_component_key_t key = app->pressed == 1U ? GSP_FACTORY_OBJ_KEY_HOME_CAMERA : GSP_FACTORY_OBJ_KEY_HOME_INTERACT;
        const gsp_component_key_t shade = app->pressed == 1U ? GSP_FACTORY_OBJ_KEY_HOME_CAMERA_PRESS : GSP_FACTORY_OBJ_KEY_HOME_INTERACT_PRESS;
        checked(app, esp_gsp_component_set_position(app->ui, key, app->pressed == 1U ? 16 : 246, 64));
        tween_opacity(app, shade, 0, 140U);
        app->pressed = 0U;
    }
    app->pointer_down = down;
}

static void on_event(esp_gsp_handle_t ui, const esp_gsp_event_t *event, void *ctx)
{
    (void)ui;
    struct app_factory *app = ctx;
    const uint64_t now = factory_motion_now_ms();
    if (event->type != ESP_GSP_EVENT_CALL || now < app->nav_until_ms) {
        return;
    }
    home_activity(app, now);
    if (app->usb_power_notice) {
        app->usb_power_notice = false;
        app->toast_until_ms = 0U;
        visible(app, GSP_FACTORY_BIND_TOAST, false);
        trace_state(app);
    }
    if (app->snapshot.idea.busy || app->vibe_pending) return;
    if (app->route == ROUTE_EEPROM || app->route == ROUTE_EEPROM_PICKER) {
        sync_eeprom_view(app);
        if (app->snapshot.eeprom_busy) {
            toast(app, NOTICE_WARNING, "操作进行中，请稍候");
            return;
        }
    }
    if (event->action_id == GSP_FACTORY_ACT_ID_CAMERA_TOOLS_IGNORE) return;
    if (app->camera_tools && event->action_id != GSP_FACTORY_ACT_ID_CAMERA_TOOLS_DISMISS &&
        event->action_id != GSP_FACTORY_ACT_ID_CAMERA_TOOLS_CLOSE &&
        event->action_id != GSP_FACTORY_ACT_ID_CAMERA_TOOLS_FLASH && event->action_id != GSP_FACTORY_ACT_ID_CAMERA_FLIP &&
        event->action_id != GSP_FACTORY_ACT_ID_CAMERA_CAPTURE && event->action_id != GSP_FACTORY_ACT_ID_DETAIL_HELP &&
        event->action_id != GSP_FACTORY_ACT_ID_BACK) return;
    if (!module_action_ready(app, event->action_id)) return;
    factory_feedback_pulse();
    if (app->confirm != CONFIRM_NONE) {
        if (event->action_id == GSP_FACTORY_ACT_ID_CONFIRM_CANCEL || event->action_id == GSP_FACTORY_ACT_ID_BACK) {
            if (app->confirm == CONFIRM_IDEA_FORMAT) {
                set_confirm(app, CONFIRM_IDEA);
                app->idea_dialog_running = true;
                render_idea_dialog(app);
            } else {
                set_confirm(app, CONFIRM_NONE);
            }
        } else if (event->action_id == GSP_FACTORY_ACT_ID_IDEA_FORMAT && app->confirm == CONFIRM_IDEA &&
                   app->idea_dialog_running && app->snapshot.idea.phase == FACTORY_IDEA_FAILED &&
                   !app->snapshot.idea.saved && !app->snapshot.idea.copy_saved &&
                   app->snapshot.idea.error != FACTORY_IDEA_ERR_RECORD) {
            set_confirm(app, CONFIRM_IDEA_FORMAT);
        } else if (event->action_id == GSP_FACTORY_ACT_ID_CONFIRM_EEPROM && app->confirm == CONFIRM_IDEA_FORMAT) {
            if (factory_backend_format_and_save_idea() != 0) {
                toast(app, NOTICE_WARNING, "当前正忙，请稍后重试");
            } else {
                set_confirm(app, CONFIRM_IDEA);
                app->idea_dialog_running = true;
                factory_backend_snapshot(&app->snapshot);
                render_idea_dialog(app);
            }
        } else if (event->action_id == GSP_FACTORY_ACT_ID_CONFIRM_EEPROM && app->confirm == CONFIRM_EEPROM &&
                   app->route == ROUTE_EEPROM && !app->snapshot.eeprom_busy) {
            set_confirm(app, CONFIRM_NONE);
            if (app->snapshot.eeprom_profile != app->confirmed_profile || app->snapshot.eeprom_slot != app->confirmed_slot ||
                    !factory_eeprom_target_valid(app->confirmed_profile, app->confirmed_slot)) {
                toast(app, NOTICE_WARNING, "模块选择已变更，请重新确认");
                return;
            }
            factory_backend_command(FACTORY_CMD_EEPROM_WRITE, factory_eeprom_target_token(app->confirmed_profile, app->confirmed_slot));
            sync_eeprom_view(app);
        } else if (event->action_id == GSP_FACTORY_ACT_ID_CONFIRM_IDEA && app->confirm == CONFIRM_IDEA) {
            if (factory_backend_save_idea() != 0) {
                toast(app, NOTICE_WARNING, "当前正忙，请稍后重试");
            } else {
                app->idea_progress = 0;
                app->idea_dialog_running = true;
                factory_backend_snapshot(&app->snapshot);
                render_idea_dialog(app);
            }
        }
        return;
    }
    switch (event->action_id) {
    case GSP_FACTORY_ACT_ID_HELP_SETTINGS:
        if (app->route == ROUTE_HELP) {
            show(app, ROUTE_SETTINGS, true);
        }
        break;
    case GSP_FACTORY_ACT_ID_SLEEP_WAKE:
        if (app->route == ROUTE_SLEEP) {
            factory_backend_command(FACTORY_CMD_WAKE, FACTORY_WAKE_TOUCH);
        }
        break;
    case GSP_FACTORY_ACT_ID_SETTING_AUTO_SLEEP:
        if (app->route == ROUTE_SETTINGS) {
            const uint8_t seconds = app->snapshot.system.preferences.auto_sleep_seconds;
            const uint8_t next = seconds == 0 ? 15 : seconds == 15 ? 20 : seconds == 20 ? 30 : 0;
            factory_backend_command(FACTORY_CMD_AUTO_SLEEP, next);
        }
        break;
    case GSP_FACTORY_ACT_ID_SETTING_SLEEP:
        if (app->route == ROUTE_SETTINGS) {
            app->history_count = 0;
            show(app, ROUTE_SLEEP, false);
        }
        break;
    case GSP_FACTORY_ACT_ID_SETTING_BRIGHTNESS_DOWN:
    case GSP_FACTORY_ACT_ID_SETTING_BRIGHTNESS_UP:
        if (app->route == ROUTE_SETTINGS) {
            if (app->snapshot.system.preferences.eco) {
                set_confirm(app, CONFIRM_BRIGHTNESS);
                break;
            }
            const int value = app->snapshot.system.preferences.brightness + (event->action_id == GSP_FACTORY_ACT_ID_SETTING_BRIGHTNESS_UP ? 10 : -10);
            factory_backend_command(FACTORY_CMD_BRIGHTNESS, (uint32_t)(value < 10 ? 10 : value > 100 ? 100 : value));
        }
        break;
    case GSP_FACTORY_ACT_ID_SETTING_VOLUME_DOWN:
    case GSP_FACTORY_ACT_ID_SETTING_VOLUME_UP:
        if (app->route == ROUTE_SETTINGS) {
            const int value = app->snapshot.system.preferences.volume + (event->action_id == GSP_FACTORY_ACT_ID_SETTING_VOLUME_UP ? 10 : -10);
            factory_backend_command(FACTORY_CMD_VOLUME, (uint32_t)(value < 0 ? 0 : value > 100 ? 100 : value));
        }
        break;
    case GSP_FACTORY_ACT_ID_SETTING_ECO:
        if (app->route == ROUTE_SETTINGS) {
            factory_backend_command(FACTORY_CMD_ECO, !app->snapshot.system.preferences.eco);
        }
        break;
    case GSP_FACTORY_ACT_ID_SETTING_LANGUAGE:
        if (app->route == ROUTE_SETTINGS || app->route == ROUTE_HELP) {
            show(app, ROUTE_LANGUAGE, true);
        }
        break;
    case GSP_FACTORY_ACT_ID_LANGUAGE_EN:
    case GSP_FACTORY_ACT_ID_LANGUAGE_ZH: {
        const factory_language_t language = event->action_id == GSP_FACTORY_ACT_ID_LANGUAGE_EN ?
            FACTORY_LANGUAGE_EN : FACTORY_LANGUAGE_ZH;
        /* The first-run step saves even the default, as Vibe Mode does. */
        if (app->route == ROUTE_WELCOME || (app->route == ROUTE_LANGUAGE && language != app->language)) {
            factory_backend_command(FACTORY_CMD_LANGUAGE, language);
        }
        break;
    }
    case GSP_FACTORY_ACT_ID_IMU_CENTER:
        if (app->route == ROUTE_HOME && app->snapshot.imu_available) {
            app->imu.initialized = false;
            app->imu.centered = false;
            render(app, false);
            toast(app, NOTICE_INFO, "已归中，请倾斜设备试试");
            trace_state(app);
        }
        break;
    case GSP_FACTORY_ACT_ID_HOME_CAMERA: if (app->route == ROUTE_HOME) {
            show(app, ROUTE_CAMERA, true);
        } break;
    case GSP_FACTORY_ACT_ID_HOME_INTERACT: if (app->route == ROUTE_HOME) {
            show(app, ROUTE_INTERACT, true);
        } break;
    case GSP_FACTORY_ACT_ID_HOME_HELP: if (app->route == ROUTE_HOME) {
            show(app, ROUTE_HELP, true);
        } break;
    case GSP_FACTORY_ACT_ID_HOME_COMMUNITY: if (app->route == ROUTE_HOME) {
            show(app, ROUTE_COMMUNITY, true);
        } break;
    case GSP_FACTORY_ACT_ID_DETAIL_HELP:
        app->question = app->route == ROUTE_AUDIO ? 4U : app->route == ROUTE_KEYS ? 2U :
                        app->route == ROUTE_STORAGE || app->route == ROUTE_FILES ? 3U : 1U;
        show(app, ROUTE_HELP, true);
        break;
    case GSP_FACTORY_ACT_ID_BACK:
        if (app->camera_tools) camera_tools_set(app, false);
        else go_back(app);
        break;
    case GSP_FACTORY_ACT_ID_FAQ_MODULE_OPEN: if (app->route == ROUTE_HELP) {
            app->question = 1U;
            show(app, ROUTE_EEPROM, true);
        } break;
    case GSP_FACTORY_ACT_ID_FAQ_KEYS_OPEN: if (app->route == ROUTE_HELP) {
            app->question = 2U;
            show(app, ROUTE_KEYS, true);
        } break;
    case GSP_FACTORY_ACT_ID_FAQ_STORAGE_OPEN: if (app->route == ROUTE_HELP) {
            app->question = 3U;
            show(app, ROUTE_STORAGE, true);
        } break;
    case GSP_FACTORY_ACT_ID_FAQ_VIBE_OPEN: if (app->route == ROUTE_HELP) {
            show(app, ROUTE_VIBE, true);
        } break;
    case GSP_FACTORY_ACT_ID_VIBE_ENTER:
        if (app->route == ROUTE_VIBE) {
            if (factory_backend_enter_vibe() == 0) {
                app->vibe_pending = true;
                text(app, GSP_FACTORY_BIND_VIBE_ENTER_COPY, "正在进入 Vibe Mode…");
            } else {
                toast(app, NOTICE_ERROR, "操作失败，请稍后重试");
            }
        }
        break;
    case GSP_FACTORY_ACT_ID_FAQ_AUDIO_OPEN: if (app->route == ROUTE_HELP) {
            app->question = 4U;
            show(app, ROUTE_AUDIO, true);
        } break;
    case GSP_FACTORY_ACT_ID_AUDIO_TONE:
    case GSP_FACTORY_ACT_ID_AUDIO_RECORD:
    case GSP_FACTORY_ACT_ID_AUDIO_PLAY:
        if (app->route == ROUTE_AUDIO) {
            factory_backend_snapshot(&app->snapshot);
            const factory_audio_operation_t requested = event->action_id == GSP_FACTORY_ACT_ID_AUDIO_TONE ? FACTORY_AUDIO_TONE :
                                                        event->action_id == GSP_FACTORY_ACT_ID_AUDIO_RECORD ? FACTORY_AUDIO_RECORD : FACTORY_AUDIO_PLAYBACK;
            if (app->snapshot.audio.operation == requested) {
                factory_backend_command(FACTORY_CMD_AUDIO_STOP, 0);
            } else if (app->snapshot.audio.operation == FACTORY_AUDIO_IDLE) {
                factory_backend_command(requested == FACTORY_AUDIO_TONE ? FACTORY_CMD_AUDIO_TONE :
                                        requested == FACTORY_AUDIO_RECORD ? FACTORY_CMD_AUDIO_RECORD : FACTORY_CMD_AUDIO_PLAYBACK, 0);
            }
            factory_backend_snapshot(&app->snapshot);
            render_audio(app);
            trace_state(app);
        }
        break;
    case GSP_FACTORY_ACT_ID_EEPROM_PROFILE_OPEN:
        if (app->route == ROUTE_EEPROM) {
            show(app, ROUTE_EEPROM_PICKER, true);
        }
        break;
    case GSP_FACTORY_ACT_ID_EEPROM_PROFILE_SELECT:
        if (app->route == ROUTE_EEPROM_PICKER && event->item < FACTORY_EEPROM_PROFILE_COUNT) {
            factory_backend_command(FACTORY_CMD_EEPROM_SELECT, (uint32_t)factory_eeprom_profile_at(event->item));
            go_back(app);
        }
        break;
    case GSP_FACTORY_ACT_ID_EEPROM_SLOT_LEFT:
    case GSP_FACTORY_ACT_ID_EEPROM_SLOT_RIGHT:
        if (app->route == ROUTE_EEPROM) {
            factory_backend_command(FACTORY_CMD_EEPROM_SLOT, event->action_id == GSP_FACTORY_ACT_ID_EEPROM_SLOT_LEFT ?
                                    FACTORY_EEPROM_SLOT_LEFT : FACTORY_EEPROM_SLOT_RIGHT);
            sync_eeprom_view(app);
        }
        break;
    case GSP_FACTORY_ACT_ID_EEPROM_READ:
        if (app->route == ROUTE_EEPROM && !app->snapshot.eeprom_busy) {
            if (!factory_eeprom_target_valid(app->snapshot.eeprom_profile, app->snapshot.eeprom_slot)) {
                toast(app, NOTICE_WARNING, "请先选择实际插入的接口");
                break;
            }
            factory_backend_command(FACTORY_CMD_EEPROM_READ, 0);
            sync_eeprom_view(app);
        }
        break;
    case GSP_FACTORY_ACT_ID_EEPROM_WRITE:
        if (app->route == ROUTE_EEPROM && !app->snapshot.eeprom_busy && app->snapshot.eeprom_profile < FACTORY_EEPROM_PROFILE_COUNT) {
            if (!factory_eeprom_target_valid(app->snapshot.eeprom_profile, app->snapshot.eeprom_slot)) {
                toast(app, NOTICE_WARNING, "请先选择实际插入的接口");
                break;
            }
            set_confirm(app, CONFIRM_EEPROM);
        }
        break;
    case GSP_FACTORY_ACT_ID_CAMERA_TOOLS_OPEN:
        if (app->route == ROUTE_CAMERA) camera_tools_set(app, true);
        break;
    case GSP_FACTORY_ACT_ID_CAMERA_TOOLS_DISMISS:
    case GSP_FACTORY_ACT_ID_CAMERA_TOOLS_CLOSE:
        camera_tools_set(app, false);
        break;
    case GSP_FACTORY_ACT_ID_CAMERA_DETECTION_EXIT:
    case GSP_FACTORY_ACT_ID_CAMERA_MODE_MOTION:
        if (app->route == ROUTE_CAMERA) {
            factory_backend_command(FACTORY_CMD_CAMERA_MODE, event->action_id == GSP_FACTORY_ACT_ID_CAMERA_MODE_MOTION ?
                                    FACTORY_VISION_MOTION : FACTORY_VISION_PREVIEW);
        }
        break;
    case GSP_FACTORY_ACT_ID_CAMERA_COLOR_RED:
    case GSP_FACTORY_ACT_ID_CAMERA_COLOR_GREEN:
    case GSP_FACTORY_ACT_ID_CAMERA_COLOR_BLUE:
        if (app->route == ROUTE_CAMERA) {
            const unsigned color = event->action_id == GSP_FACTORY_ACT_ID_CAMERA_COLOR_RED ? FACTORY_VISION_RED :
                event->action_id == GSP_FACTORY_ACT_ID_CAMERA_COLOR_GREEN ? FACTORY_VISION_GREEN : FACTORY_VISION_BLUE;
            factory_backend_command(FACTORY_CMD_CAMERA_COLOR, color);
        }
        break;
    case GSP_FACTORY_ACT_ID_CAMERA_FLIP: if (app->route == ROUTE_CAMERA) {
            camera_tools_set(app, false);
            factory_backend_command(FACTORY_CMD_CAMERA_FLIP, 0);
        } break;
    case GSP_FACTORY_ACT_ID_CAMERA_TOOLS_FLASH:
    case GSP_FACTORY_ACT_ID_CAMERA_FLASH: if (app->route == ROUTE_CAMERA) {
            factory_backend_command(FACTORY_CMD_CAMERA_FLASH, 0);
        } break;
    case GSP_FACTORY_ACT_ID_CAMERA_CAPTURE:
        if (app->route == ROUTE_CAMERA && !app->pending_check) {
            camera_tools_set(app, false);
            app->check_generation = app->snapshot.camera_check_generation;
            app->pending_check = true;
            app->check_until_ms = factory_motion_now_ms() + 2500U;
            factory_backend_command(FACTORY_CMD_CAMERA_CAPTURE, 0);
        }
        break;
    case GSP_FACTORY_ACT_ID_LED_0: case GSP_FACTORY_ACT_ID_LED_1: case GSP_FACTORY_ACT_ID_LED_2:
    case GSP_FACTORY_ACT_ID_LED_3: case GSP_FACTORY_ACT_ID_LED_4: case GSP_FACTORY_ACT_ID_LED_5:
        if (app->route == ROUTE_INTERACT && app->snapshot.interact_available) {
            static const uint16_t ids[] = {GSP_FACTORY_ACT_ID_LED_0, GSP_FACTORY_ACT_ID_LED_1, GSP_FACTORY_ACT_ID_LED_2,
                                           GSP_FACTORY_ACT_ID_LED_3, GSP_FACTORY_ACT_ID_LED_4, GSP_FACTORY_ACT_ID_LED_5
                                          };
            for (unsigned i = 0; i < 6U; ++i) {
                if (event->action_id == ids[i]) {
                    if (app->guide_step == INTERACT_GUIDE_LED) {
                        app->guide_led_pending = true;
                        app->guide_led_mask = (uint8_t)(1U << i);
                        app->guide_led_expected = app->snapshot.interact.leds ^ app->guide_led_mask;
                    }
                    factory_backend_command(FACTORY_CMD_INTERACT_LED, i);
                    break;
                }
            }
        }
        break;
    case GSP_FACTORY_ACT_ID_IR_SEND:
        if (app->route == ROUTE_INTERACT && app->snapshot.interact_available) {
            app->ir_until_ms = factory_motion_now_ms() + 1450U;
            factory_backend_command(FACTORY_CMD_INTERACT_IR, 0);
        }
        break;
    case GSP_FACTORY_ACT_ID_STORAGE_FILES: if (app->route == ROUTE_STORAGE) {
            show(app, ROUTE_FILES, true);
        } break;
    case GSP_FACTORY_ACT_ID_NAND_REFRESH:
        if (app->route == ROUTE_STORAGE || app->route == ROUTE_FILES) {
            factory_backend_command(FACTORY_CMD_NAND_REFRESH, app->route == ROUTE_STORAGE ? 1U : 0U);
        }
        break;
    case GSP_FACTORY_ACT_ID_NAND_UP: if (app->route == ROUTE_FILES) {
            factory_backend_command(FACTORY_CMD_NAND_UP, 0);
        } break;
    case GSP_FACTORY_ACT_ID_FILE_SELECT:
        if (app->route == ROUTE_FILES && !app->pending_file && event->item < app->snapshot.file_count &&
                app->snapshot.files[event->item].directory) {
            app->pending_file = true;
            app->file_generation = app->snapshot.file_selection_generation;
            app->file_until_ms = factory_motion_now_ms() + 5000U;
            factory_backend_command(FACTORY_CMD_NAND_SELECT, event->item);
        }
        break;
    default: break;
    }
    trace_state(app);
}

static esp_gsp_err_t stop_callbacks(struct app_factory *app)
{
    esp_gsp_err_t result = esp_gsp_on_event(app->ui, NULL, NULL);
    if (result != ESP_GSP_OK) {
        return result;
    }
    result = esp_gsp_set_pointer_observer(app->ui, NULL, NULL);
    if (result != ESP_GSP_OK) {
        return result;
    }
    if (app->timer) {
        result = esp_gsp_timer_delete(app->ui, app->timer);
        if (result != ESP_GSP_OK) {
            return result;
        }
        app->timer = NULL;
    }
    result = esp_gsp_canvas_stop(app->ui, GSP_FACTORY_BIND_HOME_FOCUS);
    if (result != ESP_GSP_OK) {
        return result;
    }
    return esp_gsp_flush(app->ui, 1000U);
}

static esp_gsp_err_t cleanup_controller(struct app_factory *app)
{
    /* Clear the stable list lookup before waiting for in-flight callbacks.
     * Failed detach/flush keeps the controller and backend owned for retry. */
    atomic_store_explicit(&list_controller, NULL, memory_order_release);
    factory_feedback_stop();
    const esp_gsp_err_t result = stop_callbacks(app);
    if (result != ESP_GSP_OK) {
        return result;
    }
    if (factory_diagnostics_unregister() != 0) {
        return ESP_GSP_FAIL;
    }
    factory_backend_stop();
#ifdef ESP_PLATFORM
    vSemaphoreDelete(app->initialized);
#endif
#ifndef ESP_PLATFORM
    if (app->trace) {
        fclose(app->trace);
    }
#endif
    controller_owner = NULL;
    free(app);
    return ESP_GSP_OK;
}

esp_gsp_err_t app_factory_create(esp_gsp_handle_t ui, app_factory_handle_t *out_handle)
{
    if (!ui || !out_handle) {
        return ESP_GSP_ERR_INVALID_ARG;
    }
    *out_handle = NULL;
    if (controller_owner) {
        return ESP_GSP_FAIL;
    }
    struct app_factory *app = calloc(1, sizeof(*app));
    if (!app) {
        return ESP_GSP_ERR_NO_MEM;
    }
    app->ui = ui;
#ifdef ESP_PLATFORM
    app->initializing_task = xTaskGetCurrentTaskHandle();
    app->initialized = xSemaphoreCreateBinary();
    if (!app->initialized) {
        free(app);
        return ESP_GSP_ERR_NO_MEM;
    }
#endif
    app->initializing = true;
    app->question = 1U;
    app->guide_step = INTERACT_GUIDE_LED;
    app->snapshot.selected_file = -1;
    for (unsigned i = 0; i < 12U; ++i) {
        app->motion_values[i] = -1;
    }
    app->home_arrow_offset[0] = app->home_arrow_offset[1] = -1;
#ifndef ESP_PLATFORM
    const char *trace_path = getenv("FACTORY_SIM_TRACE_PATH");
    if (trace_path && *trace_path) {
        app->trace = fopen(trace_path, "w");
    }
#endif
    if (factory_backend_start(ui) != 0) {
#ifdef ESP_PLATFORM
        vSemaphoreDelete(app->initialized);
#endif
#ifndef ESP_PLATFORM
        if (app->trace) {
            fclose(app->trace);
        }
#endif
        free(app);
        return ESP_GSP_FAIL;
    }
    controller_owner = app;
    atomic_store_explicit(&list_controller, app, memory_order_release);
    factory_backend_snapshot(&app->snapshot);
    app->language = app->snapshot.language;
    app->language_generation = app->snapshot.language_generation;
    app->file_list = esp_gsp_list_bind_component(ui, GSP_FACTORY_OBJ_KEY_FILE_LIST, bind_file_row, NULL);
    app->profile_list = esp_gsp_list_bind_component(ui, GSP_FACTORY_OBJ_KEY_PROFILE_LIST, bind_profile_row, NULL);
    esp_gsp_err_t result = app->file_list == ESP_GSP_LIST_NONE || app->profile_list == ESP_GSP_LIST_NONE ? ESP_GSP_FAIL :
                           esp_gsp_canvas_set_draw_cb(ui, GSP_FACTORY_BIND_HOME_FOCUS, factory_focus_draw, &app->focus);
    if (result == ESP_GSP_OK) {
        factory_feedback_start();
        result = esp_gsp_on_event(ui, on_event, app);
    }
    if (result == ESP_GSP_OK) {
        result = esp_gsp_set_pointer_observer(ui, pointer, app);
    }
    if (result == ESP_GSP_OK) {
#ifdef ESP_PLATFORM
        /* The first timer callback applies all setters on the render task.
         * One final fence waits for the uncovered frame to finish presenting. */
#else
        initialize_ui(app);
#endif
        app->timer = esp_gsp_timer_create(ui, ANIMATION_MS, tick, app);
        if (!app->timer) {
            result = ESP_GSP_ERR_NO_MEM;
        }
#ifdef ESP_PLATFORM
        else if (xSemaphoreTake(app->initialized, pdMS_TO_TICKS(2000)) != pdTRUE) {
            result = ESP_GSP_ERR_TIMEOUT;
        } else {
            checked(app, esp_gsp_flush(ui, 1000U));
        }
#endif
    }
    if (result != ESP_GSP_OK || app->api_errors) {
        if (cleanup_controller(app) != ESP_GSP_OK) {
            fprintf(stderr, "Factory UI cleanup incomplete; retaining callback state until reboot\n");
        }
        return result == ESP_GSP_OK ? ESP_GSP_FAIL : result;
    }
    trace_state(app);
    factory_diagnostics_register();
    /* All UI registrations and the first uncovered frame are complete before
     * the hardware worker may pause GSP for power/brightness configuration. */
    factory_backend_ui_ready();
    *out_handle = app;
    return ESP_GSP_OK;
}

esp_gsp_err_t app_factory_destroy(app_factory_handle_t *handle)
{
    if (!handle) {
        return ESP_GSP_ERR_INVALID_ARG;
    }
    struct app_factory *app = *handle;
    if (!app) {
        return ESP_GSP_OK;
    }
    if (app != controller_owner) {
        return ESP_GSP_ERR_INVALID_ARG;
    }
    const esp_gsp_err_t result = cleanup_controller(app);
    if (result != ESP_GSP_OK) {
        return result;
    }
    *handle = NULL;
    return ESP_GSP_OK;
}

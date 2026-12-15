#!/usr/bin/env python3
"""Exercise the real home idle transition, first touch, and panel rollback."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

from _support import extract_function, source_file


controller = source_file('app_factory.c').read_text()
display = source_file('app_display.c').read_text()
system = source_file('factory_system.c')
idle_timeout = re.search(r'^#define HOME_IDLE_MS .+$', controller, re.M).group()

STUBS = r'''
#include <assert.h>
#include <stddef.h>
#include "factory_system.h"

typedef void *esp_gsp_handle_t;
typedef void *esp_lcd_panel_io_handle_t;
typedef int gsp_component_key_t;
typedef int esp_err_t;
enum { ESP_OK, ESP_ERR_INVALID_STATE, ESP_ERR_TIMEOUT };
typedef int route_t;
enum { ROUTE_HOME, ROUTE_SLEEP };
enum { CONFIRM_NONE };
enum { GSP_FACTORY_BIND_TOAST, GSP_FACTORY_OBJ_KEY_HOME_CAMERA, GSP_FACTORY_OBJ_KEY_HOME_INTERACT,
       GSP_FACTORY_OBJ_KEY_HOME_CAMERA_PRESS, GSP_FACTORY_OBJ_KEY_HOME_INTERACT_PRESS };
enum { FACTORY_CMD_WAKE };
typedef struct {
    factory_system_state_t system;
    struct { bool busy; } idea;
    bool eeprom_busy;
} factory_snapshot_t;
struct app_factory {
    esp_gsp_handle_t ui;
    factory_snapshot_t snapshot;
    factory_boot_shortcut_t boot_shortcut;
    uint64_t home_activity_ms, aod_retry_ms, nav_until_ms, toast_until_ms;
    bool home_idle, intro_done, pointer_down, vibe_pending, usb_power_notice;
    int route, confirm;
    unsigned pressed, history_count;
};

static unsigned fences, panel_commands, brightness, card_updates, sleep_wakes;
static uint64_t clock_ms;
static bool idle_mode, s_aod_active, s_aod_restore_needed, timeout;
static bool fail_enter, fail_exit, fail_brightness;
static void *s_presenter = (void *)1;

static esp_lcd_panel_io_handle_t bsp_display_get_panel_io(void) { return (void *)1; }
static esp_err_t esp_display_presenter_quiesce(void *presenter, unsigned wait_ms)
{
    assert(presenter == s_presenter && wait_ms > 0);
    ++fences;
    return timeout ? ESP_ERR_TIMEOUT : ESP_OK;
}
static esp_err_t esp_lcd_panel_io_tx_param(void *io, int cmd, const void *param, size_t size)
{
    assert(io == (void *)1 && fences);
    ++panel_commands;
    if (cmd == 0x0200FE00) {
        assert(size == 1 && *(const uint8_t *)param == 0);
        return ESP_OK;
    }
    assert(size == 0 && param == NULL);
    if (cmd == 0x02003900) {
        idle_mode = true;
        return fail_enter ? ESP_ERR_TIMEOUT : ESP_OK;
    }
    assert(cmd == 0x02003800);
    if (fail_exit) return ESP_ERR_TIMEOUT;
    idle_mode = false;
    return ESP_OK;
}
static esp_err_t bsp_display_brightness_set(int level)
{
    if (fail_brightness) return ESP_ERR_TIMEOUT;
    brightness = (unsigned)level;
    return ESP_OK;
}
static uint64_t factory_motion_now_ms(void) { return clock_ms; }
static void trace_state(struct app_factory *app) { (void)app; }
static void set_panel_route(struct app_factory *app, route_t route, uint64_t now);
static void show(struct app_factory *app, int route, bool push)
{
    assert(!push && !app->history_count);
    set_panel_route(app, route, clock_ms);
}
static void visible(struct app_factory *app, int bind, bool setting) { (void)app; (void)bind; (void)setting; }
static void opacity(struct app_factory *app, int bind, int level) { (void)app; (void)bind; (void)level; }
static void tween_opacity(struct app_factory *app, int bind, int level, unsigned ms)
{ (void)app; (void)bind; (void)level; (void)ms; }
static int esp_gsp_component_set_position(void *ui, int key, int x, int y)
{
    (void)ui; (void)key; (void)x; (void)y;
    assert(!idle_mode);
    ++card_updates;
    return 0;
}
static void factory_backend_command(int command, uint32_t arg)
{
    assert(command == FACTORY_CMD_WAKE && arg == FACTORY_WAKE_TOUCH);
    ++sleep_wakes;
}
#define checked(app, result) ((void)(app), assert((result) == 0))
#define ESP_LOGW(...) ((void)0)
'''

TEST = r'''
int main(void)
{
    struct app_factory app = { .intro_done = true, .home_activity_ms = 100 };
    app.snapshot.system.preferences.brightness = 70;
    update_home_idle(&app, 15099);
    assert(!app.home_idle && !fences);
    update_home_idle(&app, 15100);
    assert(app.home_idle && !panel_commands);
    update_home_idle(&app, 15133);
    assert(idle_mode && brightness == 20 && fences == 1);
    update_home_idle(&app, 15166);
    assert(fences == 1);

    clock_ms = 15200;
    pointer(NULL, 100, 110, true, &app);
    assert(!app.home_idle && !idle_mode && brightness == 70);
    assert(app.pressed == 1 && card_updates == 1 && !sleep_wakes);
    update_home_idle(&app, 32000);
    assert(!app.home_idle && !idle_mode);
    clock_ms = 32100;
    pointer(NULL, 100, 110, false, &app);
    assert(!app.pressed && card_updates == 2);
    update_home_idle(&app, 47099);
    assert(!app.home_idle);

    app.snapshot.system.preferences.eco = true;
    update_home_idle(&app, 47100);
    update_home_idle(&app, 47133);
    assert(idle_mode);
    clock_ms = 47200;
    pointer(NULL, 330, 110, true, &app);
    assert(!idle_mode && brightness == 30 && app.pressed == 2);
    set_panel_route(&app, ROUTE_SLEEP, clock_ms);
    update_home_idle(&app, clock_ms + 99);
    assert(!idle_mode);
    update_home_idle(&app, clock_ms + 100);
    assert(idle_mode && brightness == 20);
    const unsigned sleep_fences = fences;
    app.snapshot.system.sleeping = true;
    update_home_idle(&app, clock_ms + 5000);
    assert(idle_mode && fences == sleep_fences);
    pointer(NULL, 330, 110, false, &app);
    pointer(NULL, 330, 110, true, &app);
    assert(sleep_wakes == 1 && idle_mode);
    set_panel_route(&app, ROUTE_HOME, clock_ms + 5100);
    assert(!idle_mode && brightness == 30);

    const unsigned timeouts[] = {15, 20, 30};
    for (unsigned i = 0; i < 3; ++i) {
        app = (struct app_factory){.intro_done = true, .home_activity_ms = 100, .history_count = 1};
        app.snapshot.system.source = FACTORY_POWER_BATTERY;
        app.snapshot.system.preferences = factory_preferences_default();
        assert(factory_preferences_set(&app.snapshot.system.preferences, FACTORY_SETTING_AUTO_SLEEP, timeouts[i]));
        update_home_idle(&app, 99 + timeouts[i] * 1000U);
        assert(app.route == ROUTE_HOME);
        clock_ms = 100 + timeouts[i] * 1000U;
        update_home_idle(&app, clock_ms);
        assert(app.route == ROUTE_SLEEP && !app.home_idle);
    }
    app = (struct app_factory){.intro_done = true};
    app.snapshot.system.source = FACTORY_POWER_BATTERY;
    update_home_idle(&app, 31000);
    assert(app.route == ROUTE_HOME);
    app.snapshot.system.preferences = factory_preferences_default();
    app.snapshot.system.usb_connected = true;
    update_home_idle(&app, 32000);
    assert(app.route == ROUTE_HOME);

    home_activity(&app, 33000);
    timeout = true;
    const unsigned before = panel_commands;
    assert(app_display_set_aod(true, 10) == ESP_ERR_TIMEOUT && panel_commands == before);
    timeout = false;
    assert(app_display_set_aod(true, 10) == ESP_OK && brightness == 10 && idle_mode);
    fail_exit = true;
    assert(app_display_set_aod(false, 10) == ESP_ERR_TIMEOUT && idle_mode);
    fail_exit = false;
    assert(app_display_set_aod(false, 10) == ESP_OK && brightness == 10 && !idle_mode);

    fail_enter = true;
    assert(app_display_set_aod(true, 80) == ESP_ERR_TIMEOUT && !idle_mode && brightness == 80);
    fail_enter = false;
    assert(app_display_set_aod(true, 80) == ESP_OK && idle_mode && brightness == 20);
    fail_brightness = true;
    assert(app_display_set_aod(false, 80) == ESP_ERR_TIMEOUT && !idle_mode && brightness == 20);
    fail_brightness = false;
    assert(app_display_set_aod(false, 80) == ESP_OK && brightness == 80);
    return 0;
}
'''

functions = [extract_function(display, name) for name in ('set_panel_aod', 'app_display_set_aod')]
functions += [extract_function(controller, name) for name in ('sync_panel_aod', 'home_activity', 'set_panel_route', 'update_home_idle', 'pointer')]
with tempfile.TemporaryDirectory(prefix='factory-home-idle-') as directory:
    harness = Path(directory) / 'test.c'
    program = Path(directory) / 'test'
    harness.write_text('\n'.join([idle_timeout, STUBS, *functions, TEST]))
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-DESP_PLATFORM', '-Wall', '-Wextra', '-Werror',
                    '-I' + str(system.parent / 'include'), str(harness), str(system), '-o', str(program)], check=True)
    subprocess.run([str(program)], check=True)
print('PASS home idle: 15 s threshold, first touch, brightness restore, and panel failure recovery')

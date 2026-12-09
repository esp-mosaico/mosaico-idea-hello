#!/usr/bin/env python3
"""Exercise startup queues and callback teardown without a device or renderer."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
from _support import extract_function
from _support import controls_enabled

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'app_factory.c').read_text()


def block(start):
    start = SOURCE.index('{', start)
    depth = 1
    end = start + 1
    while depth:
        depth += (SOURCE[end] == '{') - (SOURCE[end] == '}')
        end += 1
    return start, end


def function(name):
    return extract_function(SOURCE, name)


PRODUCTION = '\n'.join(function(name) for name in (
    'bind_file_row', 'bind_profile_row', 'stop_callbacks',
    'cleanup_controller', 'app_factory_destroy'))
failure_start = SOURCE.index('if (result != ESP_GSP_OK || app->api_errors)')
_, failure_end = block(failure_start)
PRODUCTION += '\nstatic esp_gsp_err_t failed_create(struct app_factory *app, esp_gsp_err_t result) {\n' + SOURCE[failure_start:failure_end] + '\nreturn ESP_GSP_OK;\n}\n'
startup_start = SOURCE.index('static void checked_at(')
startup_end = SOURCE.index('\n#define checked(', startup_start)
PRODUCTION += '\n#define ESP_PLATFORM 1\n#define LOCALE_INIT_BATCH 6\n' + SOURCE[startup_start:startup_end] + '\n#undef ESP_PLATFORM\n'
SHIM = r'''
#include <assert.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <inttypes.h>
typedef void *esp_gsp_handle_t;
typedef int esp_gsp_err_t;
typedef int gsp_err_t;
typedef unsigned esp_gsp_row_t;
enum { ESP_GSP_OK, ESP_GSP_ERR_INVALID_ARG, GSP_ERR_INVALID_ARG = 1, GSP_OK = 0, ESP_GSP_FAIL = -1,
       GSP_FACTORY_BIND_HOME_FOCUS = 17, FACTORY_EEPROM_SLOT_LEFT, FACTORY_EEPROM_SLOT_RIGHT };
typedef struct { bool directory; char name[64]; size_t size; } factory_file_t;
typedef struct { int fixed_slot; const char *label; } factory_eeprom_profile_info_t;
struct app_factory {
    esp_gsp_handle_t ui;
    void *timer;
    FILE *trace;
    int language;
    struct { size_t file_count, eeprom_profile; factory_file_t files[1]; } snapshot;
    unsigned cookie, api_errors, init_commands;
    void *initializing_task;
    bool initializing;
};
typedef struct app_factory *app_factory_handle_t;
static struct app_factory *controller_owner;
static _Atomic(struct app_factory *) list_controller;
static unsigned fail_at, freed, backend_stopped, timer_deleted, row_writes;
static bool fence_complete, diagnostics_stopped;
static void *current_task;
static unsigned pending, fences;
static void *xTaskGetCurrentTaskHandle(void) { return current_task; }
static const int failure = -17;
static int api(unsigned step) { return fail_at == step ? failure : ESP_GSP_OK; }
static int esp_gsp_on_event(void *ui, void *cb, void *ctx)
{ assert(ui && !cb && !ctx); return api(1); }
static int esp_gsp_set_pointer_observer(void *ui, void *cb, void *ctx)
{ assert(ui && !cb && !ctx); return api(2); }
static int esp_gsp_timer_delete(void *ui, void *timer)
{ assert(ui && timer); if (fail_at != 3) ++timer_deleted; return api(3); }
static int esp_gsp_canvas_stop(void *ui, unsigned bind)
{ assert(ui && bind == GSP_FACTORY_BIND_HOME_FOCUS); return api(4); }
static int esp_gsp_flush(void *ui, unsigned timeout)
{ assert(ui && timeout == 1000);
  if (current_task) { assert(current_task == (void *)1); pending = 0; ++fences; return 0; }
  fence_complete = fail_at != 5; return api(5); }
static void factory_feedback_stop(void) {}
static int factory_diagnostics_unregister(void)
{ assert(fence_complete); diagnostics_stopped = fail_at != 6; return api(6); }
static void factory_backend_stop(void)
{ assert(fence_complete && diagnostics_stopped && controller_owner && !atomic_load(&list_controller)); ++backend_stopped; }
static void checked_free(void *ptr)
{ assert(fence_complete && !controller_owner && !atomic_load(&list_controller)); ++freed; free(ptr); }
static void format_bytes(char *out, size_t bytes, uint64_t value)
{ snprintf(out, bytes, "%" PRIu64, value); }
static const char *factory_locale_text(int language, const char *text)
{ (void)language; return text; }
static size_t factory_eeprom_profile_at(uint32_t index) { return index; }
static const factory_eeprom_profile_info_t *factory_eeprom_profile_info(size_t index)
{ static const factory_eeprom_profile_info_t p = { FACTORY_EEPROM_SLOT_LEFT, "Camera" }; return index < 9 ? &p : NULL; }
static int esp_gsp_row_set_text(void *ui, unsigned row, unsigned slot, const char *text)
{ (void)row; (void)slot; assert(ui && text); ++row_writes; return ESP_GSP_OK; }
#define free checked_free
'''
STARTUP_TEST = r'''
static int check_startup_queue(void) {
 struct app_factory app = {.ui=(void *)3, .initializing_task=(void *)1, .initializing=true};
 current_task=(void *)1;
 for (unsigned n=0; n<180; ++n) {
  assert(++pending<=24); checked_at(&app,0,1);
  /* Input callbacks execute setters directly on the render task during boot.
   * They must not consume the startup quota or wait on their own queue. */
  unsigned before=fences, count=app.init_commands;
  current_task=(void *)2; checked_at(&app,0,2);
  assert(fences==before && app.init_commands==count);
  current_task=(void *)1;
 }
 assert(fences==30 && !pending && !app.api_errors);
 app.initializing=false; current_task=(void *)2;
 for (unsigned n=0;n<30;++n) checked_at(&app,0,3);
 assert(fences==30);
 checked_at(&app,0x103,4); assert(app.api_errors==1);
 puts("Startup queue: PASS (bounded 24-slot queue, render-thread reentrancy, runtime setters, errors preserved)");
 current_task = NULL;
 return 0;
}
'''
TEST = STARTUP_TEST + r'''
int main(void)
{
    assert(check_startup_queue() == 0);
    void *ui = (void *)(uintptr_t)1;
    for (unsigned startup = 0; startup < 3; ++startup) {
    for (unsigned has_timer = 0; has_timer < 2; ++has_timer) {
        for (unsigned step = 0; step <= 6; ++step) {
            if (!has_timer && step == 3) continue;
            struct app_factory *app = calloc(1, sizeof(*app));
            assert(app);
            app->ui = ui; app->cookie = 0xcafe;
            app->api_errors = startup == 2;
            app->timer = has_timer ? (void *)(uintptr_t)2 : NULL;
            app->snapshot.file_count = 1;
            strcpy(app->snapshot.files[0].name, "file");
            controller_owner = app; atomic_store(&list_controller, app);
            fail_at = step; freed = backend_stopped = timer_deleted = row_writes = 0;
            fence_complete = diagnostics_stopped = false;
            assert(bind_file_row(ui, 0, 0, NULL) == GSP_OK);
            assert(bind_profile_row(ui, 0, 0, NULL) == GSP_OK);
            const unsigned initial_writes = row_writes;
            app_factory_handle_t handle = app;
            const int result = startup ? failed_create(app, startup == 2 ? ESP_GSP_OK : -23) : app_factory_destroy(&handle);
            if (startup) {
                assert(result == (startup == 2 ? ESP_GSP_FAIL : -23));
                handle = controller_owner;
            }
            if (step) {
                assert((startup || result == (step == 6 ? ESP_GSP_FAIL : failure)) && handle == app && controller_owner == app);
                assert(!freed && !backend_stopped);
                /* A callback already selected before failed synchronization
                 * still owns usable state, including after timer deletion. */
                assert(app->cookie == 0xcafe); ++app->cookie;
                assert(bind_file_row(ui, 0, 0, app) == GSP_ERR_INVALID_ARG);
                assert(bind_profile_row(ui, 0, 0, app) == GSP_ERR_INVALID_ARG);
                assert(row_writes == initial_writes);
                fail_at = 0;
                assert(app_factory_destroy(&handle) == ESP_GSP_OK);
            } else assert(startup || result == ESP_GSP_OK);
            assert(!handle && !controller_owner && !atomic_load(&list_controller));
            assert(freed == 1 && backend_stopped == 1 && timer_deleted == has_timer);
            /* GSP may keep old list bindings until it is itself destroyed. */
            assert(bind_file_row(ui, 0, 0, NULL) == GSP_ERR_INVALID_ARG);
            assert(bind_profile_row(ui, 0, 0, NULL) == GSP_ERR_INVALID_ARG);
            assert(row_writes == initial_writes);
            assert(app_factory_destroy(&handle) == ESP_GSP_OK);
            assert(freed == 1);
        }
    }
    }
    assert(app_factory_destroy(NULL) == ESP_GSP_ERR_INVALID_ARG);
    puts("PASS startup failure and teardown: detach/fence failures retain state; retry releases once; stale lists are safe");
}
'''

definitions = '\n'.join('#define ' + name + ' ' + str(i + 100)
                        for i, name in enumerate(sorted(set(re.findall(r'GSP_FACTORY_TEMPLATE_\w+', PRODUCTION)))))
with tempfile.TemporaryDirectory(prefix='factory-ui-lifecycle-') as temporary:
    path = Path(temporary)
    test = path / 'lifecycle.c'
    test.write_text('#include <stdbool.h>\n' + definitions + '\n' + SHIM + PRODUCTION + TEST)
    binary = path / 'lifecycle'
    llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
    compiler = os.environ.get('CC') or (str(llvm) if llvm.exists() else 'cc')
    sdk_flags = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] if os.uname().sysname == 'Darwin' else []
    subprocess.run([compiler, *sdk_flags, '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-omit-frame-pointer', str(test), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)

# Saved OLED preferences exercise a startup branch that normal colors skip.
# GSP rejects a fence from its render callback even if no queue is pending.
theme = extract_function(SOURCE, 'apply_theme')
theme_definitions = '\n'.join('#define ' + name + ' ' + str(i + 1)
    for i, name in enumerate(sorted(set(re.findall(r'GSP_FACTORY_\w+', theme)))))
theme_shim = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define ESP_PLATFORM 1
#define LOCALE_INIT_BATCH 8
typedef int gsp_component_key_t;
typedef unsigned notice_t;
struct app_factory {
 bool theme_ready,eco;
 struct {bool low_power;} focus;
 struct {struct {struct {bool eco;} preferences;} system;} snapshot;
 notice_t toast_notice;void *ui;
};
static unsigned colors,visible_calls,invalidations;
static const struct {int property;uint32_t normal,eco;} theme_colors[4]={{0}};
static const struct {uint32_t toast_oled,toast;} notice_styles[1]={{0}};
static const uint16_t oled_text_layers[24]={0};
#define checked(app,result) ((void)(app),assert((result)==0))
static int esp_gsp_component_set_property_color_rgb888(void *ui,int key,int property,uint32_t color){
 (void)ui;(void)key;(void)property;(void)color;++colors;return 0;
}
static void notice_color(struct app_factory *app,int key,uint32_t color){(void)app;(void)key;(void)color;}
static void visible(struct app_factory *app,uint16_t bind,bool show){(void)app;(void)bind;(void)show;++visible_calls;}
static void opacity(struct app_factory *app,int key,int value){(void)app;(void)key;(void)value;}
static int esp_gsp_canvas_invalidate(void *ui,int bind){(void)ui;(void)bind;++invalidations;return 0;}
static int __attribute__((unused)) esp_gsp_flush(void *ui,unsigned ms){(void)ui;(void)ms;return 259;}
'''
theme_test = r'''
int main(void){
 struct app_factory app={0};app.snapshot.system.preferences.eco=true;
 apply_theme(&app);
 assert(app.theme_ready&&app.eco&&app.focus.low_power&&colors==4&&visible_calls==24&&invalidations==1);
 apply_theme(&app);assert(colors==4&&invalidations==1);
 app.snapshot.system.preferences.eco=false;apply_theme(&app);
 assert(!app.eco&&!app.focus.low_power&&colors==8&&visible_calls==48&&invalidations==2);
 app=(struct app_factory){0};apply_theme(&app);assert(app.theme_ready&&!app.eco&&colors==8);
}
'''
with tempfile.TemporaryDirectory(prefix='factory-oled-startup-') as temporary:
    path=Path(temporary);test=path/'theme.c';binary=path/'theme'
    for negative in ([False,True] if controls_enabled() else [False]):
        body=theme.replace('    const bool eco', '    checked(app, esp_gsp_flush(app->ui, 1000U));\n    const bool eco',1) if negative else theme
        test.write_text(theme_shim+'\n'+theme_definitions+'\n'+body+'\n'+theme_test)
        subprocess.run([compiler,*sdk_flags,'-std=c11','-Wall','-Wextra','-Werror',str(test),'-o',str(binary)],check=True)
        result=subprocess.run([str(binary)],capture_output=True)
        assert (result.returncode!=0)==negative, 'OLED startup fence must stay outside the render callback'
print('PASS saved OLED startup and normal/eco theme transitions; render callback never waits on its own queue')

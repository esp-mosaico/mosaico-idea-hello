"""Check application quiescence against the pinned SDK's shutdown dispatcher."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
from _support import controls_enabled, extract_function

ROOT = Path(__file__).resolve().parents[4]
source = (ROOT / "main/main.c").read_text()
production = extract_function(source, "application_shutdown")
assert re.search(r"ESP_SHUTDOWN_HANDLER_REGISTER\(application_shutdown_event,\s*0\)", source)
assert "return application_shutdown(user_arg, ctx);" in source
assert source.index("atomic_store(&s_application.ready, true)") > source.index(
    "factory_input_register(s_application.ui)"
)
idf = Path(
    os.environ.get("FACTORY_TEST_IDF_PATH")
    or os.environ.get("IDF_PATH")
    or Path.home() / ".espressif/esp-idf-pinned-7b9"
)
sdk = (idf / "components/esp_system/esp_sys_event.c").read_text()
dispatch = "\n".join(extract_function(sdk, name) for name in ("esp_sys_event_trigger_static", "esp_sys_event_trigger"))
SHIM = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdio.h>
typedef int esp_err_t;
typedef int esp_gsp_err_t;
typedef void *esp_gsp_handle_t;
typedef void *app_factory_handle_t;
typedef unsigned TickType_t;
typedef struct pause {unsigned owned;} esp_gsp_esp_lcd_pause_t;
enum {ESP_OK,ESP_GSP_OK=0,ESP_FAIL=-1,ESP_SYS_EVENT_SHUTDOWN=0,ESP_SYS_EVENT_MAX=1};
#define IRAM_ATTR
#define ESP_LOGW(...) ((void)0)
#ifdef LOW_TICK
#define pdMS_TO_TICKS(ms) 0U
#else
#define pdMS_TO_TICKS(ms) (ms)
#endif
static struct {esp_gsp_handle_t ui;app_factory_handle_t controller;
 esp_gsp_esp_lcd_pause_t *shutdown_pause;atomic_bool ready,stopping;} s_application;
static esp_gsp_esp_lcd_pause_t lease={1};
static unsigned destroys,pauses,waits,usb_stops,destroy_failures,pause_failures;
static bool expected_cleanup;
static bool joining_owner;
static void vTaskDelay(unsigned ms){
 assert(ms>=1&&ms<=10);assert(++waits<=8);
 if(joining_owner){joining_owner=false;atomic_store(&s_application.ready,false);}
}
static int app_factory_destroy(app_factory_handle_t *handle){
 assert(handle==&s_application.controller&&*handle==(void *)1);
 assert(s_application.ui==(void *)2&&!s_application.shutdown_pause);
 ++destroys;if(destroy_failures){--destroy_failures;return ESP_FAIL;}
 *handle=NULL;return ESP_GSP_OK;
}
static int esp_gsp_esp_lcd_pause(esp_gsp_handle_t ui,unsigned timeout,esp_gsp_esp_lcd_pause_t **out){
 assert(ui==(void *)2&&timeout==1000&&out==&s_application.shutdown_pause);
 assert(!s_application.controller);
 ++pauses;if(pause_failures){--pause_failures;return ESP_FAIL;}
 *out=&lease;return ESP_OK;
}
"""
SDK_SHIM = r"""
typedef unsigned esp_sys_event_id_t;
typedef struct {esp_err_t (*handler)(void *,void *);} esp_sys_event_handler_t;
typedef struct {const esp_sys_event_handler_t *start,*end;} esp_sys_event_iter_t;
static const esp_sys_event_handler_t handlers[]={{application_shutdown}};
static esp_sys_event_iter_t esp_sys_event_get_static_handlers(unsigned id){
 assert(id==ESP_SYS_EVENT_SHUTDOWN);return (esp_sys_event_iter_t){handlers,handlers+1};
}
static void esp_sys_event_trigger_dynamic(unsigned id,void *ctx){
 assert(id==ESP_SYS_EVENT_SHUTDOWN&&!ctx);++usb_stops;
 if(expected_cleanup){
  assert(!s_application.controller&&!atomic_load(&s_application.ready));
  assert(s_application.ui==(void *)2&&s_application.shutdown_pause==&lease);
 }
}
"""
TEST = r"""
int main(void){
 /* Partial startup retains the original SDK reset fallback. */
 s_application.ui=(void *)2;s_application.controller=(void *)1;
 esp_sys_event_trigger(ESP_SYS_EVENT_SHUTDOWN,NULL);
 assert(!destroys&&!pauses&&!waits&&usb_stops==1&&s_application.controller==(void *)1);
 atomic_store(&s_application.ready,true);expected_cleanup=true;
 destroy_failures=pause_failures=2;
 esp_sys_event_trigger(ESP_SYS_EVENT_SHUTDOWN,NULL);
 assert(destroys==3&&pauses==3&&waits==4&&usb_stops==2);
 /* Repeated shutdown must not consume a retained lease twice. */
 esp_sys_event_trigger(ESP_SYS_EVENT_SHUTDOWN,NULL);
 assert(destroys==3&&pauses==3&&waits==4&&usb_stops==3);
 s_application.shutdown_pause=NULL;atomic_store(&s_application.stopping,false);atomic_store(&s_application.ready,true);
 esp_sys_event_trigger(ESP_SYS_EVENT_SHUTDOWN,NULL);
 assert(destroys==3&&pauses==4&&waits==4&&usb_stops==4);
 /* A joining caller waits for the single cleanup owner before USB shutdown. */
 atomic_store(&s_application.ready,true);joining_owner=true;
 esp_sys_event_trigger(ESP_SYS_EVENT_SHUTDOWN,NULL);
 assert(!joining_owner&&destroys==3&&pauses==4&&waits==5&&usb_stops==5);
 puts("PASS application drain, retained UI, retry ownership and native static-before-USB dispatch");
}
"""
bodies = [(production, False), (production, True)]
if controls_enabled():
    bodies.extend(
        (
            (
                production.replace("while (s_application.controller)", "while (false && s_application.controller)"),
                False,
            ),
            (production.replace("if (s_application.ui)", "if (false && s_application.ui)"), False),
            (
                production.replace(
                    "while (atomic_load(&s_application.ready))", "while (false && atomic_load(&s_application.ready))"
                ),
                False,
            ),
        )
    )
with tempfile.TemporaryDirectory(prefix="factory-restart-lifecycle-") as directory:
    work = Path(directory)
    for index, (body, low_tick) in enumerate(bodies):
        negative = index >= 2
        assert not negative or body != production
        code = work / "test.c"
        code.write_text(SHIM + body + SDK_SHIM + dispatch + TEST)
        executable = work / "test"
        subprocess.run(
            [
                os.environ.get("CC", "cc"),
                "-std=c11",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                *(["-DLOW_TICK"] if low_tick else []),
                str(code),
                "-o",
                str(executable),
            ],
            check=True,
        )
        result = subprocess.run([str(executable)], capture_output=True, text=True)
        assert (result.returncode != 0) == negative, result.stderr
        print("PASS negative control rejects missing quiescence/owner join" if negative else result.stdout.strip())

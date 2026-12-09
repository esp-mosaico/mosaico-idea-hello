"""Exercise mixed physical input, stale scans, removal, and analog restoration."""

import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from _support import component_includes, extract_function, source_file

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tools"))
from factory_paths import managed_components

COMPONENT = Path(__file__).resolve().parents[2]
CORE = r"""
#include "factory_interact_input.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
static factory_interact_input_t input;
static factory_interact_sample_t sample;
static uint32_t now;
static void step(unsigned ground,unsigned left,unsigned right,unsigned count){
 for(unsigned n=0;n<count;++n){
  now+=20;sample.grounded=ground;
  for(unsigned i=0;i<2;++i){++sample.sequence[i];sample.age_ms[i]=0;
   for(unsigned f=0;f<3;++f)sample.raw[i][f]=i?right:left;}
  factory_interact_input_update(&input,&sample,now);
 }
}
int main(void){
 step(0,5000,5000,6);assert(input.state.ready==3&&!input.state.pressed);
 /* One contact bounce is not a mechanical press. */
 step(2,5000,0,1);step(0,5000,5000,1);assert(!input.state.key_presses[1]);
 step(0,5000,5000,6);
 /* The left finger continues to work while the right contact is grounded. */
 step(2,7000,0,3);assert(input.state.pressed==3);
 assert(input.state.source[0]==FACTORY_INTERACT_TOUCH&&input.state.source[1]==FACTORY_INTERACT_KEY);
 assert(input.state.key_presses[1]==1&&input.state.touch_presses[0]==1);
 step(2,7000,0,150);assert(input.state.pressed==3&&input.state.releases[0]==0);
 step(2,5000,0,10);assert(input.state.pressed==2&&input.state.releases[0]==1);
 assert(input.state.key_presses[1]==1);
 step(0,5000,5000,2);assert(!input.state.pressed&&input.state.releases[1]==1);
 /* A large release transient cannot be mistaken for a fresh touch. */
 step(0,5000,15000,5);assert(!input.state.pressed&&input.state.touch_presses[1]==0);
 step(0,5000,5000,12);
 step(0,5000,7000,2);assert(input.state.pressed==2);
 assert(input.state.source[1]==FACTORY_INTERACT_TOUCH&&input.state.touch_presses[1]==1);
 step(0,5000,5000,3);assert(!input.state.pressed);
 /* A cached frame cannot complete debounce or sustain a stuck finger. */
 step(0,7000,5000,1);
 for(unsigned n=0;n<10;++n)factory_interact_input_update(&input,&sample,now);
 assert(!(input.state.pressed&1));step(0,7000,5000,1);assert(input.state.pressed&1);
 sample.age_ms[0]=101;factory_interact_input_update(&input,&sample,now+101);
 assert(!(input.state.pressed&1));
 /* Mechanical detection still works without any completed capacitive scan. */
 memset(&input,0,sizeof(input));memset(&sample,0,sizeof(sample));sample.age_ms[0]=sample.age_ms[1]=UINT32_MAX;
 sample.grounded=1;factory_interact_input_update(&input,&sample,20);factory_interact_input_update(&input,&sample,40);
 assert(input.state.pressed==1&&input.state.key_presses[0]==1);
 /* Removal and automatic touch recovery also work across uptime wrap. */
 memset(&input,0,sizeof(input));memset(&sample,0,sizeof(sample));now=UINT32_MAX-200;
 step(0,5000,5000,5);assert(input.state.ready==3);
 step(2,5000,0,2);step(0,5000,5000,20);step(0,5000,7000,2);
 assert(input.state.source[1]==FACTORY_INTERACT_TOUCH&&input.state.touch_presses[1]==1);
 /* All three frequencies are required for baseline; a lone noisy frequency
  * must not produce a touch. */
 memset(&input,0,sizeof(input));memset(&sample,0,sizeof(sample));now=0;step(0,5000,5000,6);
 for(unsigned n=0;n<4;++n){++sample.sequence[0];sample.raw[0][0]=12000;factory_interact_input_update(&input,&sample,now+=20);}
 assert(!input.state.pressed);
 char out[1536];memset(&input.state,0xff,sizeof(input.state));
 int size=factory_interact_input_format(&input.state,out,sizeof(out));assert(size>0&&size<(int)sizeof(out));puts(out);
 return 0;
}
"""

PROBE = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef int esp_err_t;typedef int gpio_num_t;
typedef struct {uint64_t pin_bit_mask;int mode,pull_up_en,pull_down_en,intr_type;} gpio_config_t;
typedef struct {bool touch_pad_started,sens_enabled;void *sens_handle;
 struct{unsigned channel_num;uint32_t *channel_list;}config;
 struct{unsigned sample_cfg_num;}runtime_sens_cfg;} touch_lowlevel_t;
static touch_lowlevel_t s_touch_lowlevel;
static volatile bool factory_touch_paused;
static uint16_t factory_touch_disabled_channels;
static unsigned g_touch_spinlock,scan_mask,frame_reads;
#define portENTER_CRITICAL_ISR(lock) ((void)(lock))
#define portEXIT_CRITICAL_ISR(lock) ((void)(lock))
#define portENTER_CRITICAL(lock) ((void)(lock))
#define portEXIT_CRITICAL(lock) ((void)(lock))
#define TOUCH_LL_READ_SMOOTH 3
static void touch_ll_read_chan_data(unsigned channel,uint8_t f,unsigned type,uint32_t *out){assert(channel==4||channel==5);assert(f<3&&type==3);*out=5000+f;++frame_reads;}
static void touch_ll_enable_channel_mask(unsigned mask){scan_mask=mask;}
#define ESP_OK 0
#define ESP_ERR_INVALID_STATE 0x103
#define GPIO_MODE_INPUT 1
#define GPIO_PULLUP_ENABLE 1
#define GPIO_PULLDOWN_DISABLE 0
#define GPIO_INTR_DISABLE 0
static unsigned fault,phase,restored,delays;static bool scanning,enabled,suspended;static int levels[2];
static int factory_touch_controller_suspend(void *h){assert(h&&factory_touch_paused);if(fault==8)return 99;suspended=true;return 0;}
static int factory_touch_controller_resume(void *h){assert(h&&suspended);if(fault==9)return 99;suspended=false;return 0;}
static bool _is_channel_configured(uint32_t channel){return channel==4||channel==5;}
static int touch_sensor_stop_continuous_scanning(void *h){assert(h&&scanning&&suspended);++phase;if(fault==1)return 99;scanning=false;return 0;}
static int touch_sensor_disable(void *h){assert(h&&enabled&&!scanning&&suspended);++phase;if(fault==2)return 99;enabled=false;return 0;}
static int touch_sensor_enable(void *h){assert(h&&!enabled&&!scanning&&restored==2);++phase;if(fault==6)return 99;enabled=true;return 0;}
static int touch_sensor_start_continuous_scanning(void *h){assert(h&&enabled&&!scanning);++phase;if(fault==7)return 99;scanning=true;return 0;}
static int gpio_config(const gpio_config_t *c){assert(!scanning&&!enabled);assert(c->mode==1&&c->pull_up_en==1&&!c->pull_down_en);
 assert(c->pin_bit_mask==((UINT64_C(1)<<11)|(UINT64_C(1)<<10)));return fault==3?99:0;}
static int gpio_get_level(int pin){assert(!enabled&&!scanning&&(pin==10||pin==11));return levels[pin==10];}
static void esp_rom_delay_us(unsigned us){assert(!enabled&&!scanning&&us<=300);delays+=us;}
static int gpio_config_as_analog(int pin){assert(!enabled&&!scanning&&(pin==10||pin==11));++restored;return fault==3+restored?99:0;}
#include "factory_touch_probe.inc"
int main(void){
 const int pins[2]={11,10};
 uint32_t channels[2]={5,4};
 for(fault=0;fault<=9;++fault){
  phase=restored=delays=0;enabled=scanning=true;suspended=false;levels[0]=1;levels[1]=0;
  factory_touch_disabled_channels=0;
  s_touch_lowlevel=(touch_lowlevel_t){.touch_pad_started=true,.sens_enabled=true,.sens_handle=(void*)1,
   .config={2,channels},.runtime_sens_cfg={3}};uint8_t ground=0xa5;
  int err=factory_touch_probe_gpio(pins,&ground);
  if(!fault){assert(!err&&ground==2&&scanning&&enabled&&delays==600);
   assert(scan_mask==(1U<<5)&&factory_touch_disabled_channels==(1U<<4));}
  else{assert(err==99&&ground==0xa5);if(fault<6)assert(scanning&&enabled);}
  if(fault>=3&&fault<=7)assert(restored==2);
  assert(s_touch_lowlevel.touch_pad_started==scanning&&s_touch_lowlevel.sens_enabled==enabled);
  assert(factory_touch_paused==(fault==6||fault==7||fault==9));
  assert(suspended==(fault==6||fault==7||fault==9));
 }
 uint32_t values[3];frame_reads=0;assert(!factory_touch_read_frame(0,values)&&frame_reads==3&&values[2]==5002);
 s_touch_lowlevel.runtime_sens_cfg.sample_cfg_num=251;
 assert(factory_touch_read_frame(0,values)==ESP_ERR_INVALID_STATE&&frame_reads==3);
 return 0;
}
"""

CLEANUP = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef int esp_err_t;
#define ESP_OK 0
#define SOC_TOUCH_SUPPORT_PROX_SENSING 1
typedef struct {bool touch_pad_started,sens_enabled;void *sens_handle;
 struct{unsigned channel_num;}config;struct{void *chan_handle;}channels[2];}touch_lowlevel_t;
static volatile bool factory_touch_paused;
static uint16_t factory_touch_disabled_channels;
static unsigned fault,stage,freed;static bool suspended,scanning,enabled,inflight;
static int factory_touch_controller_suspend(void *h){assert(h&&factory_touch_paused);stage=1;
 if(fault==1)return 99;suspended=true;inflight=false;return 0;}
static int touch_sensor_stop_continuous_scanning(void *h){assert(h&&suspended&&!inflight&&scanning);stage=2;
 if(fault==2)return 99;scanning=false;return 0;}
static int touch_sensor_disable(void *h){assert(h&&suspended&&!inflight&&!scanning&&enabled);stage=3;
 if(fault==3)return 99;enabled=false;return 0;}
static int touch_sensor_config_proximity_sensing(void *h,void *cfg){assert(h&&!cfg&&suspended&&!scanning&&!enabled);stage=4;return fault==4?99:0;}
static int touch_sensor_del_channel(void *h){assert(suspended&&!inflight&&!scanning&&!enabled);stage=(unsigned)(uintptr_t)h;
 if(fault==stage)return 99;assert(!(freed&(1U<<stage)));freed|=1U<<stage;return 0;}
static int touch_sensor_del_controller(void *h){assert(h&&!scanning&&!enabled&&freed==((1U<<5)|(1U<<6)));stage=7;
 return fault==7?99:0;}
#include "factory_touch_cleanup.inc"
int main(void){
 for(unsigned failure=0;failure<=7;++failure){fault=failure;
  touch_lowlevel_t c={.touch_pad_started=true,.sens_enabled=true,.sens_handle=(void*)1,
    .config={2},.channels={{(void*)5},{(void*)6}}};
  suspended=false;inflight=scanning=enabled=true;freed=0;factory_touch_disabled_channels=16;
  int err=_destroy_runtime_hardware(&c);
  assert(c.touch_pad_started==scanning&&c.sens_enabled==enabled);
  if(fault){assert(err==99&&c.sens_handle&&stage==fault);
   if(fault<=5)assert(c.channels[0].chan_handle==(void*)5);
   if(fault==6)assert(!c.channels[0].chan_handle&&c.channels[1].chan_handle==(void*)6);
   fault=0;assert(!_destroy_runtime_hardware(&c));
  }else assert(!err);
  assert(!c.sens_handle&&!c.channels[0].chan_handle&&!c.channels[1].chan_handle);
  assert(!c.touch_pad_started&&!c.sens_enabled&&!factory_touch_disabled_channels);
  assert(!_destroy_runtime_hardware(&c));
 }
 /* A failed start can own an enabled controller without ever starting it. */
 touch_lowlevel_t c={.sens_enabled=true,.sens_handle=(void*)1,.config={2},.channels={{(void*)5},{(void*)6}}};
 fault=0;scanning=false;enabled=inflight=true;suspended=false;freed=0;
 s_touch_lowlevel=c;assert(!touch_sensor_lowlevel_stop()&&!s_touch_lowlevel.sens_handle);
 return 0;
}
"""

LIFECYCLE = r"""
#include "factory_interact_input.h"
#include <assert.h>
#include <limits.h>
#include <string.h>
typedef int gpio_num_t;
typedef int esp_err_t;
typedef int bsp_subboard_slot_t;
typedef int portMUX_TYPE;
typedef void *touch_lowlevel_handle_t;
typedef int touch_lowlevel_state_t;
typedef struct {uint64_t pin_bit_mask;int mode,pull_up_en,pull_down_en,intr_type;} gpio_config_t;
typedef struct {unsigned channel_num;uint32_t *channel_list;} touch_lowlevel_config_t;
enum {BSP_SUBBOARD_SLOT_LEFT,BSP_SUBBOARD_SLOT_RIGHT,BSP_SUBBOARD_SLOT_COUNT};
enum {ESP_OK,ESP_ERR_INVALID_ARG,ESP_ERR_INVALID_STATE,ESP_ERR_NOT_SUPPORTED};
enum {GPIO_NUM_6=6,GPIO_NUM_12=12,GPIO_NUM_13=13,GPIO_NUM_19=19};
#define TOUCH_LOWLEVEL_STATE_NEW_DATA 1
#define GPIO_MODE_INPUT 1
#define GPIO_PULLUP_ENABLE 1
#define GPIO_PULLDOWN_DISABLE 0
#define GPIO_INTR_DISABLE 0
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(lock) ((void)(lock))
#define portEXIT_CRITICAL(lock) ((void)(lock))
#define portENTER_CRITICAL_ISR(lock) ((void)(lock))
#define portEXIT_CRITICAL_ISR(lock) ((void)(lock))
#define ESP_LOGE(...) ((void)TAG)
#define ESP_LOGI(...) ((void)TAG)
static bool native_config,native_hardware,calibrated;
static unsigned maps,creates,calibrations,registrations,unregistrations,deletes,resets,ground,fault;
static uint32_t configured[2];
static int64_t esp_timer_get_time(void){return 100000;}
#define esp_err_to_name(e) "error"
static int bsp_subboard_map_gpio(int slot,int pin){++maps;return slot==1?pin-2:pin;}
static int gpio_config(const gpio_config_t *c){assert(!native_hardware&&c->mode==1);return 0;}
static void esp_rom_delay_us(unsigned us){assert(us==300);}
static int gpio_get_level(int pin){return !(ground&(pin==11||pin==13?1U:2U));}
static int gpio_reset_pin(int pin){assert(!native_hardware);++resets;return fault==(pin==11||pin==13?9U:10U)?99:0;}
int factory_touch_probe_gpio(const int pins[2],uint8_t *out){assert(native_hardware&&pins[0]>pins[1]);*out=ground;return 0;}
static int touch_sensor_lowlevel_create(touch_lowlevel_config_t *c){
 assert(!native_config&&!native_hardware&&c->channel_num==2);++creates;
 if(fault==1)return 99;
 memcpy(configured,c->channel_list,sizeof(configured));native_config=true;calibrated=false;return 0;
}
static int touch_sensor_lowlevel_register(uint32_t channel,void(*cb)(uint32_t,int,void*,void*),void *arg,void **out){
 assert(native_config&&cb&&!arg&&!native_hardware);++registrations;
 if(fault==(channel==configured[0]?2U:3U))return 99;*out=(void*)(uintptr_t)(channel+1);return 0;
}
static int touch_sensor_lowlevel_start(void){
 assert(native_config&&!native_hardware);native_hardware=true;
 if(fault==4)return 99;
 if(!calibrated){++calibrations;calibrated=true;}return 0;
}
static int touch_sensor_lowlevel_stop(void){
 assert(native_config);if(fault==5)return 99;native_hardware=false;return 0;
}
static int touch_sensor_lowlevel_unregister(void *h){
 assert(native_config&&!native_hardware&&h);++unregistrations;
 return fault==((uintptr_t)h==configured[0]+1?6U:7U)?99:0;
}
static int touch_sensor_lowlevel_delete(void){assert(native_config&&!native_hardware);if(fault==8)return 99;++deletes;native_config=calibrated=false;return 0;}
/* adapter implementation */
static void fresh(void){
 fault=0;assert(factory_interact_input_stop()==ESP_OK);
 assert(!native_config&&!native_hardware);memset(&adapter,0,sizeof(adapter));
 maps=creates=calibrations=registrations=unregistrations=deletes=resets=ground=0;
}
int main(void){
 const int invalid[]={-1,BSP_SUBBOARD_SLOT_COUNT,INT_MAX};
 for(unsigned active=0;active<2;++active){
  adapter.active=active;unsigned char before[sizeof(adapter)];memcpy(before,&adapter,sizeof(adapter));
  for(unsigned i=0;i<sizeof(invalid)/sizeof(*invalid);++i){
   assert(factory_interact_input_start(invalid[i])==ESP_ERR_INVALID_ARG);
   assert(!memcmp(before,&adapter,sizeof(adapter))&&!maps&&!creates);
  }
 }
 adapter.active=false;
 for(int slot=0;slot<2;++slot){
  fresh();assert(!factory_interact_input_start(slot));
  assert(adapter.active&&native_hardware&&creates==1&&calibrations==1&&registrations==2);
  assert(adapter.pins[0]==(slot?11:13)&&adapter.pins[1]==(slot?10:12));
  assert(factory_interact_input_start(slot)==ESP_ERR_INVALID_STATE);
  for(unsigned cycle=0;cycle<3;++cycle){
   uint32_t values[3]={5000,5000,5000};sample_callback(adapter.channels[0],1,values,NULL);
   adapter.input.state.pressed=3;adapter.input.state.ready=3;adapter.input.state.baseline[0][0]=5000;
   assert(!factory_interact_input_suspend()&&!native_hardware&&native_config&&!adapter.active);
   assert(!factory_interact_input_suspend());
   unsigned sequence=adapter.sample.sequence[0];sample_callback(adapter.channels[0],1,values,NULL);
   assert(adapter.sample.sequence[0]==sequence);
   assert(!factory_interact_input_start(slot)&&native_hardware&&calibrations==1&&creates==1);
   assert(!adapter.input.state.pressed&&!adapter.input.state.ready&&!adapter.input.state.baseline[0][0]);
   assert(!adapter.sample.sequence[0]&&!adapter.sample.sequence[1]);
   sample_callback(99,1,values,NULL);assert(!adapter.sample.sequence[1]);
  }
  assert(!factory_interact_input_stop()&&!native_config&&!native_hardware&&deletes==1);
  assert(!factory_interact_input_stop());assert(!factory_interact_input_start(slot)&&calibrations==2&&creates==2);
 }
 fresh();assert(!factory_interact_input_start(0));assert(!factory_interact_input_suspend());
 assert(!factory_interact_input_start(1)&&creates==2&&deletes==1&&calibrations==2);
 /* Partial startup, teardown and pause all retain ownership until retry. */
 for(unsigned failure=1;failure<=10;++failure){
  fresh();fault=failure;
  if(failure<=4){assert(factory_interact_input_start(1)==99&&adapter.active);fault=0;}
  else{fault=0;assert(!factory_interact_input_start(1));fault=failure;assert(factory_interact_input_stop()==99&&adapter.active);fault=0;}
  assert(!factory_interact_input_stop()&&!native_config&&!native_hardware&&!adapter.active);
 }
 const unsigned pause_faults[]={5,9,10};
 for(unsigned i=0;i<3;++i){fresh();assert(!factory_interact_input_start(1));fault=pause_faults[i];
  assert(factory_interact_input_suspend()==99&&adapter.active);
  fault=0;assert(!factory_interact_input_suspend()&&!adapter.active&&!native_hardware);
  assert(!factory_interact_input_start(1)&&calibrations==1);
 }
 /* Both held at entry defer calibration until a safe reference is available. */
 fresh();ground=3;assert(!factory_interact_input_start(1)&&!native_config&&!calibrations);
 assert(!factory_interact_input_suspend());ground=1;assert(!factory_interact_input_start(1));
 assert(calibrations==1&&configured[0]==adapter.channels[1]);
 fresh();return 0;
}
"""

DRIVER = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef int esp_err_t;
typedef struct {void *intr_handle;} *touch_sensor_handle_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_ARG 0x102
static unsigned phase,fault;static bool inflight,enabled;
static int esp_intr_get_cpu(void *h){assert(h==(void*)1);return 1;}
static int esp_intr_disable(void *h){assert(h==(void*)1);phase=1;if(fault==1)return 99;enabled=false;return 0;}
static int esp_intr_enable(void *h){assert(h==(void*)1);phase=3;enabled=true;return 0;}
static int esp_ipc_call_blocking(unsigned cpu,void(*cb)(void*),void *arg){assert(cpu==1&&!enabled&&phase==1);phase=2;
 if(fault==2)return 99;inflight=false;cb(arg);return 0;}
#include "factory_touch_driver.inc"
int main(void){
 struct {void *intr_handle;} c={(void*)1};
 for(fault=0;fault<=2;++fault){enabled=inflight=true;phase=0;
  int err=factory_touch_controller_suspend((touch_sensor_handle_t)&c);
  if(fault)assert(err==99&&enabled&&inflight);
  else{assert(!err&&!enabled&&!inflight&&phase==2);assert(!factory_touch_controller_resume((touch_sensor_handle_t)&c)&&enabled);}
 }
 assert(factory_touch_controller_suspend(NULL)==ESP_ERR_INVALID_ARG);
 return 0;
}
"""


def compile_run(root, code, sources=(), expect_failure=False):
    path = root / "test.c"
    path.write_text(code)
    exe = root / "test"
    extra = shlex.split(os.environ.get("CFLAGS", ""))
    subprocess.run(
        [
            os.environ.get("CC", "cc"),
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            *extra,
            "-I" + str(root),
            "-I" + str(source_file("factory_touch_probe.inc").parent),
            "-I" + str(COMPONENT),
            *component_includes(),
            str(path),
            *map(str, sources),
            "-o",
            str(exe),
        ],
        check=True,
    )
    result = subprocess.run([str(exe)], text=True, capture_output=True)
    if expect_failure:
        assert result.returncode != 0, "Mutation was not detected"
    else:
        assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


with tempfile.TemporaryDirectory(prefix="factory-interact-") as directory:
    root = Path(directory)
    state = json.loads(compile_run(root, CORE, [source_file("factory_interact_input.c")]))
    assert state["source"] == [255, 255]
    for header in (
        "driver/gpio.h",
        "esp_private/gpio.h",
        "esp_rom_sys.h",
        "esp_ipc.h",
        "bsp/subboard.h",
        "esp_log.h",
        "esp_timer.h",
        "freertos/FreeRTOS.h",
        "touch_sensor_lowlevel.h",
    ):
        path = root / header
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#pragma once\n")
    compile_run(root, PROBE)
    compile_run(root, DRIVER)
    hardware_source = source_file("factory_interact_input_hw.c").read_text()
    compile_run(
        root,
        LIFECYCLE.replace("/* adapter implementation */", hardware_source),
        [source_file("factory_interact_input.c")],
    )
    project = COMPONENT.parents[1]
    idf = Path(
        os.environ.get("FACTORY_TEST_IDF_PATH")
        or os.environ.get("IDF_PATH")
        or Path.home() / ".espressif/esp-idf-pinned-7b9"
    )
    spec = importlib.util.spec_from_file_location("patch_interact", project / "tools/patch_interact_input.py")
    patcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(patcher)
    original = (managed_components() / "espressif__touch_sensor_lowlevel/touch_sensor_lowlevel.c").read_bytes()
    patched = patcher.patch(original, source_file("factory_touch_probe.inc"))
    stop = extract_function(patched, "touch_sensor_lowlevel_stop")
    macro = patched[
        patched.index("#define FACTORY_TOUCH_CLEANUP") : patched.index("#define MISSING_USER_CONFIG_WARNING")
    ]
    declarations = """static touch_lowlevel_t s_touch_lowlevel;
#define TOUCH_CHECK(ok,msg,err) do {if(!(ok))return(err);}while(0)
#define LOWLEVEL_LOGE(...) ((void)0)
#define LOWLEVEL_LOGI(...) ((void)0)
"""
    cleanup = CLEANUP.replace("int main(void){", declarations + macro + stop + "\nint main(void){")
    compile_run(root, cleanup)
    driver_source = (idf / "components/esp_driver_touch_sens/common/touch_sens_common.c").read_bytes()
    driver_patched = patcher.patch_driver(driver_source, source_file("factory_touch_driver.inc"))
    # Compile the effective allocation policy after the original private header.
    memory = driver_patched[driver_patched.index("#undef TOUCH_MEM_ALLOC_CAPS") :].split("\n\n", 1)[0]
    memory = (
        "#define MALLOC_CAP_INTERNAL 1\n#define MALLOC_CAP_8BIT 2\n#define MALLOC_CAP_DEFAULT 4\n#define TOUCH_MEM_ALLOC_CAPS MALLOC_CAP_DEFAULT\n"
        + memory
    )
    compile_run(
        root,
        memory
        + '\n_Static_assert(TOUCH_MEM_ALLOC_CAPS == 3, "Touch control data must be internal");\nint main(void){return 0;}',
    )
    for source, function, include in (
        (original, patcher.patch, source_file("factory_touch_probe.inc")),
        (driver_source, patcher.patch_driver, source_file("factory_touch_driver.inc")),
    ):
        try:
            function(source + b"\n", include)
            raise AssertionError("Changed dependency accepted")
        except ValueError:
            pass
    if os.environ.get("FACTORY_TEST_CONTROLS") == "1":
        guard = "if ((unsigned)slot >= BSP_SUBBOARD_SLOT_COUNT) { return ESP_ERR_INVALID_ARG; }"
        assert guard in hardware_source
        for before, after in (
            (guard, ""),
            ("if (!adapter.active) { return ESP_OK; }", "return factory_interact_input_stop();"),
            ("memset(&adapter.input, 0, sizeof(adapter.input));", "(void)0;"),
        ):
            assert hardware_source.count(before) == 1
            compile_run(
                root,
                LIFECYCLE.replace("/* adapter implementation */", hardware_source.replace(before, after)),
                [source_file("factory_interact_input.c")],
                expect_failure=True,
            )
        suspend = extract_function(hardware_source, "factory_interact_input_suspend")
        mutated_suspend = suspend.replace("if (err != ESP_OK) { return err; }", "(void)err;")
        compile_run(
            root,
            LIFECYCLE.replace("/* adapter implementation */", hardware_source.replace(suspend, mutated_suspend)),
            [source_file("factory_interact_input.c")],
            expect_failure=True,
        )
        original = (source_file("factory_interact_input.c")).read_text()
        for before, after in (("(sample->grounded & bit) != 0", "false"), ("sample->age_ms[i] > 100U", "false")):
            mutated = root / "mutated.c"
            assert original.count(before) == 1
            mutated.write_text(original.replace(before, after))
            compile_run(root, CORE, [mutated], expect_failure=True)
        probe = (source_file("factory_touch_probe.inc")).read_text()
        before = "const esp_err_t restore = gpio_config_as_analog(pins[i]);"
        assert probe.count(before) == 1
        probe = probe.replace(
            before, "const esp_err_t restore = ret == ESP_OK ? gpio_config_as_analog(pins[i]) : ESP_OK;"
        )
        compile_run(root, PROBE.replace('#include "factory_touch_probe.inc"', probe), expect_failure=True)
        probe = (source_file("factory_touch_probe.inc")).read_text()
        before = "touch_ll_enable_channel_mask(enabled & (uint16_t)~disabled);"
        assert probe.count(before) == 1
        compile_run(
            root,
            PROBE.replace(
                '#include "factory_touch_probe.inc"', probe.replace(before, "touch_ll_enable_channel_mask(enabled);")
            ),
            expect_failure=True,
        )
        for before, after in (
            ("if (err != ESP_OK) { return err; }", "(void)err;"),
            ("ctx->channels[i].chan_handle = NULL;", "(void)ctx;"),
        ):
            source = (source_file("factory_touch_cleanup.inc")).read_text()
            assert before in source
            compile_run(
                root,
                cleanup.replace('#include "factory_touch_cleanup.inc"', source.replace(before, after)),
                expect_failure=True,
            )
        driver = (source_file("factory_touch_driver.inc")).read_text()
        before = "err = esp_ipc_call_blocking(esp_intr_get_cpu(handle->intr_handle), factory_touch_irq_barrier, NULL);"
        assert before in driver
        # Keep calls type-checked but do not actually join the in-flight ISR.
        compile_run(
            root,
            DRIVER.replace(
                '#include "factory_touch_driver.inc"', driver.replace(before, "if (handle == NULL) { " + before + " }")
            ),
            expect_failure=True,
        )
print(
    "Interaction input: PASS (mixed input, rearm, GPIO faults, IRQ barrier, retryable teardown, calibration reuse, pause faults, stale callback rejection, internal control memory)"
)

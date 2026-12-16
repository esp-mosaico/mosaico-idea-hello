#!/usr/bin/env python3
"""Keep worst-case read-only status and render counters within the RPC body."""
import json
import os
from pathlib import Path
from _support import component_includes, read_backend
from _support import controls_enabled, extract_function
import re
import subprocess
import tempfile

component = Path(__file__).resolve().parents[2]
backend_diagnostics = re.search(r'int factory_backend_diagnostics\([\s\S]*?\n}\n', read_backend()).group()
test = r'''
#include "factory_diagnostics.h"
#include <limits.h>
#include <stdio.h>
#include <stdint.h>
uint32_t factory_feedback_count(void){return UINT32_MAX;}
struct {void *lock;factory_snapshot_t state;uint32_t camera_frames,camera_received;unsigned camera_stage;} factory_hw_backend;
static void factory_hw_state_lock(void){} static void factory_hw_state_unlock(void){}
static uint32_t factory_focus_draw_count(void){return UINT32_MAX;}
@BACKEND_DIAGNOSTICS@
int main(void){
 factory_snapshot_t s={0};char json[2048];
 s.camera_mode=FACTORY_VISION_COLOR;s.camera_color=FACTORY_VISION_BLUE;s.camera_detection.count=FACTORY_VISION_BOXES;
 s.camera_detection.status=FACTORY_VISION_UNAVAILABLE;s.camera_detection_us=UINT32_MAX;
 s.hardware_polls=UINT32_MAX;s.camera_error=INT_MIN;s.interact_error=INT_MIN;s.camera_probe_error=INT_MIN;
 s.ui_ready_ms=UINT32_MAX;
 for(unsigned i=0;i<3;++i){s.accel_mg[i]=INT16_MIN;s.gyro_dps10[i]=INT16_MIN;}
 s.system.elapsed_seconds=s.system.light_sleep_ms=s.system.sleep_entries=s.system.wake_generation=UINT32_MAX;
 s.system.settings_error=s.system.error=INT_MIN;s.system.preferences.brightness=s.system.preferences.volume=100;
 s.system.sleep_error_stage=UINT8_MAX;
 s.system.usb_generation=s.system.sleep_rejects=UINT32_MAX;
 s.system.usb_connected=s.system.usb_wake_ready=s.system.usb_wake_native=true;
 s.system.usb_link=UINT8_MAX;s.system.battery_flags=UINT16_MAX;
 s.system.last_wake_pins=UINT8_MAX;s.system.ignored_wakes=UINT32_MAX;
 s.system.battery_mv=s.system.battery_ma=INT16_MIN;
 s.system.keys[FACTORY_KEY_AI].raw=s.system.keys[FACTORY_KEY_AI].inhibited=true;
 s.system.keys[FACTORY_KEY_AI].press_generation=s.system.keys[FACTORY_KEY_AI].click_generation=UINT32_MAX;
 s.system.effective_brightness=100;s.file_count=24;s.interact.light=100;s.interact.leds=63;
 s.activity.key_generation=s.activity.magnetic_generation=UINT32_MAX;
 s.activity.pressed=s.activity.ready=3;s.activity.magnetic_ready=true;s.activity.magnetic_difference_ut[2]=-65534;
 s.camera_facing=2;
 factory_hw_backend.lock=(void*)1;factory_hw_backend.state=s;
 factory_hw_backend.camera_frames=factory_hw_backend.camera_received=UINT32_MAX;factory_hw_backend.camera_stage=UINT8_MAX;
 int size=factory_backend_diagnostics(json,sizeof(json));
 if(size<0||size>=(int)sizeof(json)){fprintf(stderr,"Status needs %d bytes\n",size);return 1;}
 puts(json);return 0;
}
'''
test=test.replace('@BACKEND_DIAGNOSTICS@',backend_diagnostics)
with tempfile.TemporaryDirectory(prefix='factory-diagnostics-') as directory:
    root = Path(directory)
    (root/'esp_gsp.h').write_text('#pragma once\ntypedef void *esp_gsp_handle_t;\n')
    (root/'test.c').write_text(test)
    exe = root/'test'
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-Wall','-Wextra','-Werror',
                    '-I'+str(root),'-I'+str(component), *component_includes(),str(component/'factory_diagnostics.c'),
                    str(root/'test.c'),'-o',str(exe)],check=True)
    state = json.loads(subprocess.check_output([str(exe)],text=True))
assert state['activity']['z']==-65534 and state['activity']['keys']==4294967295 and state['activity']['facing']==2
encoded = json.dumps(state,separators=(',',':')).encode()
config = (component.parents[1]/'sdkconfig.defaults').read_text()
capacity = int(re.search(r'^CONFIG_ESP_IRIS_RPC_BODY_BYTES=(\d+)$',config,re.M)[1])
assert len(encoded) < capacity,(len(encoded),capacity)
print(f'Diagnostics: PASS (worst-case counters/errors {len(encoded)} bytes < {capacity}-byte RPC body)')

registry = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
typedef int esp_err_t;
typedef void (*esp_iris_rpc_handler_t)(void);
enum { ESP_OK, ESP_ERR_NOT_FOUND, ESP_ERR_INVALID_STATE };
static uint8_t registered_methods;
static bool used[9], busy;
static unsigned additions, removals[9], errors;
#define ESP_ERROR_CHECK_WITHOUT_ABORT(error) ((void)((error) && ++errors))
static int esp_iris_rpc_register(uint16_t service, uint16_t method, esp_iris_rpc_handler_t handler, void *ctx) {
    assert(service==0x4641 && method>=1 && method<=8 && handler && !ctx);
    if(used[method])return ESP_ERR_INVALID_STATE;
    used[method]=true; ++additions; return ESP_OK;
}
static int esp_iris_rpc_unregister(uint16_t service, uint16_t method) {
    assert(service==0x4641 && method>=1 && method<=8); ++removals[method];
    if(busy && method==2)return ESP_ERR_INVALID_STATE;
    if(!used[method])return ESP_ERR_NOT_FOUND;
    used[method]=false; return ESP_OK;
}
static void status_rpc(void){} static void power_profile_rpc(void){} static void camera_profile_rpc(void){}
static void sleep_probe_rpc(void){} static void camera_probe_rpc(void){} static void interact_input_rpc(void){}
static void idea_save_rpc(void){} static void camera_observation_rpc(void){}
/* registry implementation */
int main(void) {
    assert(!factory_diagnostics_unregister()); /* Failed create before registration. */
    used[3]=true; /* A registration conflict belongs to another owner. */
    factory_diagnostics_register(); assert(additions==7 && errors==1);
    factory_diagnostics_register(); assert(additions==7 && errors==2);
    busy=true; assert(factory_diagnostics_unregister()==ESP_ERR_INVALID_STATE);
    assert(!used[1] && used[2] && used[3] && used[8] && !removals[3]);
    used[4]=false; /* Already removed by service reset; NOT_FOUND is complete. */
    busy=false; assert(!factory_diagnostics_unregister() && !registered_methods);
    assert(used[3] && !removals[3] && removals[1]==1 && removals[2]==2 && removals[8]==1);
    assert(!factory_diagnostics_unregister() && removals[8]==1);
    used[3]=false; factory_diagnostics_register(); assert(additions==15 && registered_methods==255);
    assert(!factory_diagnostics_unregister() && !registered_methods);
    return 0;
}
'''
source = (component/'factory_diagnostics.c').read_text()
production = '\n'.join(extract_function(source, name) for name in (
    'register_method', 'factory_diagnostics_register', 'factory_diagnostics_unregister'))
with tempfile.TemporaryDirectory(prefix='factory-rpc-lifecycle-') as directory:
    root=Path(directory); binary=root/'registry'; path=root/'registry.c'
    for negative in ([False, True] if controls_enabled() else [False]):
        guard='if (err != ESP_OK && err != ESP_ERR_NOT_FOUND) { return err; }'
        body=production.replace(guard, '(void)err;') if negative else production
        assert not negative or body != production
        path.write_text('#include <stdbool.h>\n'+registry.replace('/* registry implementation */', body))
        subprocess.run([os.environ.get('CC','cc'), '-std=c11', '-Wall', '-Wextra', '-Werror', str(path), '-o', str(binary)], check=True)
        result=subprocess.run([str(binary)], capture_output=True)
        assert (result.returncode != 0) == negative, result.stderr.decode()
print('Diagnostics: PASS (owned registration, busy-executor retry, conflict retention and restart)')

observation = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
typedef int esp_err_t;
typedef struct {size_t payload_size;} esp_iris_rpc_request_t;
enum {ESP_OK,ESP_ERR_INVALID_SIZE};
static unsigned reads;static bool oversized;
static int factory_camera_dvp_signal_diagnostics(char *out,size_t cap){
 ++reads;return oversized ? snprintf(out,cap,"%03000u",0) : snprintf(out,cap,"{\"enabled\":true}");
}
static int factory_camera_sensor_diagnostics(char *out,size_t cap){++reads;return snprintf(out,cap,"{\"enabled\":false}");}
/* observation handler */
int main(void){
 esp_iris_rpc_request_t req={0};uint8_t out[2048];size_t used=99;
 assert(camera_observation_rpc(&req,out,sizeof(out),&used,NULL)==0&&reads==2&&used==strlen((char*)out));
 assert(!strcmp((char*)out,"{\"signals\":{\"enabled\":true},\"sensor\":{\"enabled\":false}}"));
 unsigned before=reads;req.payload_size=1;assert(camera_observation_rpc(&req,out,sizeof(out),&used,NULL)==ESP_ERR_INVALID_SIZE&&reads==before);
 req.payload_size=0;assert(camera_observation_rpc(&req,out,1,&used,NULL)==ESP_ERR_INVALID_SIZE&&reads==before);
 assert(camera_observation_rpc(&req,out,8,&used,NULL)==ESP_ERR_INVALID_SIZE);
 oversized=true;assert(camera_observation_rpc(&req,out,sizeof(out),&used,NULL)==ESP_ERR_INVALID_SIZE);
 return 0;
}
'''
body=extract_function(source,'camera_observation_rpc')
with tempfile.TemporaryDirectory(prefix='factory-camera-observation-rpc-') as directory:
    root=Path(directory);path=root/'test.c';binary=root/'test'
    for negative in ([False,True] if controls_enabled() else [False]):
        code=body.replace('(size_t)amount >= capacity - used', 'false') if negative else body
        assert not negative or code!=body
        path.write_text(observation.replace('/* observation handler */',code))
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',str(path),'-o',str(binary)],check=True)
        result=subprocess.run([str(binary)],capture_output=True)
        assert bool(result.returncode)==negative,result.stderr.decode()
print('Diagnostics: PASS (retained observation RPC, payload rejection, both capacity bounds and negative control)')

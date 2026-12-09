#!/usr/bin/env python3
"""Exercise production discovery across swaps hidden by presence debounce."""
import os
from pathlib import Path
from _support import read_backend
from _support import component_includes
import subprocess
import tempfile
from _support import extract_function
from _support import cases

component = Path(__file__).resolve().parents[2]
source = read_backend()


def function(name):
    return extract_function(source, name)


STUBS = r'''
#include "factory_backend.h"
#include <assert.h>
#include <stdint.h>
typedef uint32_t TickType_t;
typedef int mosaico_module_mgr_slot_t;
typedef struct {int slot,presence,descriptor_state,owner_state,last_error;struct {uint8_t board_type;} eeprom;} mosaico_module_mgr_info_t;
#define ESP_OK 0
#define ESP_ERR_TIMEOUT 0x107
#define MOSAICO_MODULE_MGR_SLOT_LEFT 0
#define MOSAICO_MODULE_MGR_SLOT_RIGHT 1
#define MOSAICO_MODULE_MGR_SLOT_AUTO 2
#define MOSAICO_MODULE_PRESENCE_ABSENT 1
#define MOSAICO_MODULE_PRESENCE_PRESENT 2
#define MOSAICO_MODULE_PRESENCE_UNKNOWN 0
#define MOSAICO_MODULE_DESCRIPTOR_VALID 1
#define MOSAICO_MODULE_DESCRIPTOR_UNKNOWN 0
#define MOSAICO_MODULE_OWNER_FREE 0
#define MOSAICO_MODULE_OWNER_CLAIMED 1
#define MOSAICO_MODULE_OWNER_RESTORING 2
#define MOSAICO_BOARD_TYPE_CAMERA 7
#define MOSAICO_BOARD_TYPE_INTERACT 22
#define pdMS_TO_TICKS(t) (t)
#define CAMERA_STALL_MS 3000
#define INTERACT_PROBE_GRACE_MS 500U
static struct {factory_page_t active_page;bool module_mgr_started;TickType_t module_refresh_at,camera_retry_at;factory_snapshot_t state;mosaico_module_mgr_info_t module_info;
 bool camera_port_candidate,camera_port_checked,camera_right_port,activity_input_claimed,camera_closing;
 bool activity_enabled,activity_input_running,interact_ready,interact_probe_error_pending;
 void *interact,*camera;TickType_t camera_last_frame,interact_probe_error_since;} factory_hw_backend;
static unsigned input_closes;
int factory_interact_input_stop(void){++input_closes;return 0;}
static TickType_t now;static unsigned rescans;static int info_error[2];
static mosaico_module_mgr_info_t slots[2];
static void factory_hw_state_lock(void){}static void factory_hw_state_unlock(void){}
static TickType_t xTaskGetTickCount(void){return now;}
static int mosaico_module_mgr_get_info(int slot,mosaico_module_mgr_info_t *out){if(info_error[slot])return -1;*out=slots[slot];return 0;}
static unsigned rescan_mask;
static int mosaico_module_mgr_request_rescan(int slot){assert(slot>=0&&slot<2);rescan_mask|=1U<<slot;++rescans;return 0;}
'''
TEST = r'''
int main(void){
 factory_hw_modules_poll();assert(!rescans);
 factory_hw_backend.module_mgr_started=true;factory_hw_backend.module_refresh_at=1500;factory_hw_backend.camera_retry_at=9999;
 slots[0]=(mosaico_module_mgr_info_t){.slot=0,.presence=2,.descriptor_state=1,.eeprom={7}};
 slots[1]=(mosaico_module_mgr_info_t){.slot=1,.presence=2,.descriptor_state=1,.eeprom={22}};
 now=1499;factory_hw_modules_poll();assert(!rescans&&factory_hw_backend.state.camera_module==FACTORY_MODULE_READY&&!factory_hw_backend.camera_retry_at);
 now=1500;factory_hw_modules_poll();assert(rescans==2&&factory_hw_backend.module_refresh_at==3000&&!factory_hw_backend.state.camera_wrong_slot);
 now=2999;factory_hw_modules_poll();assert(rescans==2);
 /* Descriptor refresh catches a different board even if ACK stayed present. */
 slots[1].eeprom.board_type=7;now=3000;factory_hw_modules_poll();
 assert(rescans==4&&factory_hw_backend.state.interact_module==FACTORY_MODULE_ERROR&&factory_hw_backend.state.camera_wrong_slot);
 slots[1].last_error=99;factory_hw_modules_poll();assert(!factory_hw_backend.state.camera_wrong_slot);
 slots[1].last_error=0;slots[1].descriptor_state=2;factory_hw_modules_poll();assert(!factory_hw_backend.state.camera_wrong_slot);
 slots[1].descriptor_state=1;info_error[1]=1;factory_hw_modules_poll();assert(!factory_hw_backend.state.camera_wrong_slot);
 info_error[1]=0;slots[1].eeprom.board_type=22;slots[0].presence=1;factory_hw_modules_poll();
 assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_MISSING&&!factory_hw_backend.state.camera_wrong_slot);
 factory_hw_backend.camera_retry_at=9999;slots[0].presence=2;factory_hw_modules_poll();assert(!factory_hw_backend.camera_retry_at);
 /* Deadline arithmetic remains bounded across the RTOS tick wrap. */
 now=UINT32_MAX-100;factory_hw_backend.module_refresh_at=100;unsigned previous=rescans;
 factory_hw_modules_poll();assert(rescans==previous);now=100;factory_hw_modules_poll();assert(rescans==previous+2);
 /* Active clients retain descriptor ownership; ordinary presence probes remain. */
 slots[0].owner_state=MOSAICO_MODULE_OWNER_CLAIMED;previous=rescans;rescan_mask=0;now=1600;factory_hw_modules_poll();assert(rescans==previous+1&&rescan_mask==2);
 slots[1].owner_state=MOSAICO_MODULE_OWNER_CLAIMED;previous=rescans;now=3100;factory_hw_modules_poll();assert(rescans==previous);
 slots[0].owner_state=MOSAICO_MODULE_OWNER_FREE;rescan_mask=0;now=4600;factory_hw_modules_poll();assert(rescans==previous+1&&rescan_mask==1);
 /* Right-port proof needs a module at the left address and an empty right
  * slot; it survives descriptor refreshes and ends on definite presence. */
 slots[0]=(mosaico_module_mgr_info_t){.slot=0,.presence=2,.descriptor_state=1,.eeprom={7}};
 slots[1]=(mosaico_module_mgr_info_t){.slot=1,.presence=1};
 factory_hw_modules_poll();assert(factory_hw_backend.camera_port_candidate&&!factory_hw_backend.state.camera_wrong_slot);
 factory_hw_backend.camera_port_checked=factory_hw_backend.camera_right_port=true;factory_hw_modules_poll();assert(factory_hw_backend.state.camera_wrong_slot);
 slots[0].descriptor_state=0;factory_hw_modules_poll();
 assert(!factory_hw_backend.camera_port_candidate&&factory_hw_backend.camera_right_port&&factory_hw_backend.state.camera_wrong_slot);
 slots[0].descriptor_state=2;factory_hw_modules_poll();assert(factory_hw_backend.camera_port_candidate&&factory_hw_backend.state.camera_wrong_slot);
 slots[1].presence=0;factory_hw_modules_poll();assert(!factory_hw_backend.camera_port_candidate&&factory_hw_backend.camera_right_port);
 slots[1]=(mosaico_module_mgr_info_t){.slot=1,.presence=2,.descriptor_state=1,.eeprom={22}};factory_hw_modules_poll();
 assert(!factory_hw_backend.camera_port_candidate&&!factory_hw_backend.camera_port_checked&&!factory_hw_backend.camera_right_port&&!factory_hw_backend.state.camera_wrong_slot);
 slots[1].presence=1;factory_hw_backend.camera_port_checked=factory_hw_backend.camera_right_port=true;slots[0].presence=1;factory_hw_modules_poll();
 assert(!factory_hw_backend.camera_port_candidate&&!factory_hw_backend.camera_port_checked&&!factory_hw_backend.camera_right_port&&!factory_hw_backend.state.camera_wrong_slot);
 unsigned previous_closes=input_closes;
 factory_hw_backend.active_page=FACTORY_PAGE_INTERACT;factory_hw_modules_poll();assert(input_closes==previous_closes);
 factory_hw_backend.active_page=FACTORY_PAGE_HOME;slots[1].presence=MOSAICO_MODULE_PRESENCE_UNKNOWN;
 factory_hw_modules_poll();assert(input_closes==previous_closes);
 /* A failed probe is an error even before initial presence is established. */
 slots[1].last_error=99;factory_hw_modules_poll();
 assert(factory_hw_backend.state.interact_module==FACTORY_MODULE_ERROR&&input_closes==previous_closes+1);
 slots[1].last_error=0;factory_hw_modules_poll();
 assert(factory_hw_backend.state.interact_module==FACTORY_MODULE_RECOGNIZING);
 previous_closes=input_closes;
 slots[1].presence=MOSAICO_MODULE_PRESENCE_ABSENT;factory_hw_modules_poll();assert(input_closes==previous_closes+1);
 slots[1].presence=MOSAICO_MODULE_PRESENCE_PRESENT;slots[1].eeprom.board_type=7;
 factory_hw_modules_poll();assert(input_closes==previous_closes+2);
 /* Our input owners keep fixed-address probing safe while claimed. */
 slots[0]=(mosaico_module_mgr_info_t){.slot=0,.presence=2,.descriptor_state=1,.owner_state=1,.eeprom={7}};
 slots[1]=(mosaico_module_mgr_info_t){.slot=1,.presence=2,.descriptor_state=1,.owner_state=1,.eeprom={22}};
 info_error[0]=info_error[1]=0;factory_hw_backend.active_page=FACTORY_PAGE_INTERACT;
 factory_hw_backend.activity_input_claimed=true;factory_hw_backend.module_refresh_at=now;rescan_mask=0;
 factory_hw_modules_poll();assert(rescan_mask==2);
 factory_hw_backend.activity_input_claimed=false;factory_hw_backend.interact=(void*)1;
 factory_hw_backend.module_refresh_at=now;rescan_mask=0;factory_hw_modules_poll();assert(rescan_mask==2);
 factory_hw_backend.interact=NULL;factory_hw_backend.module_refresh_at=now;rescan_mask=0;
 factory_hw_modules_poll();assert(rescan_mask==0);
 /* A shared-I2C scan glitch must not replace a healthy DVP stream with an
  * error/reconnect. Identity, ownership and frame progress are all required. */
 slots[0].last_error=99;factory_hw_backend.camera=(void*)2;
 factory_hw_backend.active_page=FACTORY_PAGE_CAMERA;factory_hw_backend.state.camera_available=true;
 for(unsigned i=0;i<100;++i){now+=200;factory_hw_backend.camera_last_frame=now-100;
  factory_hw_modules_poll();assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_READY);}
 factory_hw_backend.camera_last_frame=now-3000;factory_hw_modules_poll();assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_ERROR);
 factory_hw_backend.camera_last_frame=now-100;
 factory_hw_backend.state.camera_available=false;factory_hw_modules_poll();assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_ERROR);
 factory_hw_backend.state.camera_available=true;factory_hw_backend.camera_closing=true;
 factory_hw_modules_poll();assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_ERROR);
 factory_hw_backend.camera_closing=false;slots[0].presence=MOSAICO_MODULE_PRESENCE_ABSENT;
 factory_hw_modules_poll();assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_MISSING);
 slots[0].presence=MOSAICO_MODULE_PRESENCE_PRESENT;slots[0].eeprom.board_type=22;
 factory_hw_modules_poll();assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_ERROR);
 slots[0].eeprom.board_type=7;slots[0].owner_state=MOSAICO_MODULE_OWNER_FREE;
 factory_hw_modules_poll();assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_ERROR);
 slots[0].owner_state=MOSAICO_MODULE_OWNER_CLAIMED;now=50;factory_hw_backend.camera_last_frame=UINT32_MAX-50;
 factory_hw_modules_poll();assert(factory_hw_backend.state.camera_module==FACTORY_MODULE_READY);
 /* One probe timeout preserves the running listener and its calibration. */
 slots[1]=(mosaico_module_mgr_info_t){.slot=1,.presence=2,.descriptor_state=1,.owner_state=1,.eeprom={22},.last_error=ESP_ERR_TIMEOUT};
 factory_hw_backend.active_page=FACTORY_PAGE_CAMERA;
 factory_hw_backend.activity_enabled=factory_hw_backend.activity_input_claimed=factory_hw_backend.activity_input_running=true;
 previous_closes=input_closes;now=1000;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 now=1499;factory_hw_modules_poll();assert(factory_hw_backend.state.interact_module==FACTORY_MODULE_READY&&input_closes==previous_closes);
 now=1500;factory_hw_modules_poll();assert(factory_hw_backend.state.interact_module==FACTORY_MODULE_ERROR&&input_closes==previous_closes+1);
 now=1600;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 /* Recovery restores a new, bounded budget for a later isolated timeout. */
 slots[1].last_error=0;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 slots[1].last_error=ESP_ERR_TIMEOUT;now=1700;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 slots[1].last_error=99;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 slots[1].last_error=ESP_ERR_TIMEOUT;factory_hw_backend.activity_input_running=false;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 factory_hw_backend.activity_input_running=true;factory_hw_backend.activity_enabled=false;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 /* The full interaction page follows the same lease policy. */
 factory_hw_backend.active_page=FACTORY_PAGE_INTERACT;factory_hw_backend.interact=(void*)1;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 factory_hw_backend.interact_ready=true;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 slots[1].owner_state=MOSAICO_MODULE_OWNER_FREE;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 slots[1].owner_state=MOSAICO_MODULE_OWNER_RESTORING;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 slots[1].owner_state=MOSAICO_MODULE_OWNER_CLAIMED;slots[1].descriptor_state=2;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 slots[1].descriptor_state=1;slots[1].eeprom.board_type=7;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 slots[1].eeprom.board_type=22;slots[1].presence=MOSAICO_MODULE_PRESENCE_ABSENT;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_MISSING);
 slots[1].presence=MOSAICO_MODULE_PRESENCE_UNKNOWN;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 slots[1].presence=MOSAICO_MODULE_PRESENCE_PRESENT;info_error[1]=1;
 assert(factory_hw_module_state(1,22)==FACTORY_MODULE_RECOGNIZING);info_error[1]=0;
 /* Zero and wrapped ticks must not restart an expired grace period. */
 now=0;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 now=499;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 now=500;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 slots[1].last_error=0;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 slots[1].last_error=ESP_ERR_TIMEOUT;now=UINT32_MAX-100;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 now=398;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_READY);
 now=399;assert(factory_hw_module_state(1,22)==FACTORY_MODULE_ERROR);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-module-discovery-') as directory:
    work=Path(directory);(work/'esp_gsp.h').write_text('#pragma once\ntypedef void *esp_gsp_handle_t;\n')
    functions=function('factory_hw_module_state')+'\n'+function('factory_hw_modules_poll')
    error_guard = '    if (info->last_error != ESP_OK) {\n        return FACTORY_MODULE_ERROR;\n    }\n'
    assert functions.count(error_guard) == 1
    controls = ((functions.replace('(void)mosaico_module_mgr_request_rescan(slot);','(void)0;'), True),
                (functions.replace(error_guard, ''), True),
                (functions.replace('factory_hw_backend.camera &&', 'false && factory_hw_backend.camera &&'), True),
                (functions.replace('now - factory_hw_backend.interact_probe_error_since < pdMS_TO_TICKS(INTERACT_PROBE_GRACE_MS)', 'false'), True),
                (functions.replace('now - factory_hw_backend.interact_probe_error_since < pdMS_TO_TICKS(INTERACT_PROBE_GRACE_MS)', 'true'), True))
    for body, negative in cases((functions, False), controls=controls):
        (work/'test.c').write_text(STUBS+body+TEST);exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function',
                        '-I'+str(work),'-I'+str(component), *component_includes(),str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==negative,result.stderr.decode()
print('Module discovery: PASS (descriptor refresh, hidden swaps, bounded input timeout grace, ownership, removal and tick wrap)')

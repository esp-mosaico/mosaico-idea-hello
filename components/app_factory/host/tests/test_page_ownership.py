#!/usr/bin/env python3
"""Exercise production page transitions with a finite shared DMA owner."""
import os
from pathlib import Path
from _support import read_backend
from _support import component_includes
import subprocess
import tempfile
from _support import extract_function
from _support import cases

component=Path(__file__).resolve().parents[2]
source=read_backend()
def extract(name):
    return extract_function(source, name)
function=extract('factory_hw_transition_page')
routing=extract('command_page')
power_poll=extract('poll_system_state')
worker=extract('worker')
assert worker.index('poll_system_state(page);') < worker.index('factory_hw_transition_page(page);')
assert worker.index('item.command == FACTORY_CMD_WAKE') < worker.rindex('vTaskDelay(pdMS_TO_TICKS(50));')
STUBS=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "factory_backend.h"
#define ESP_OK 0
static struct {factory_page_t active_page;factory_snapshot_t state;factory_audio_t *audio;
 factory_audio_operation_t audio_requested;bool audio_cancel_requested,eeprom_ready,imu_started,activity_enabled;unsigned camera_retry_at;} factory_hw_backend;
static bool sleep_requested,sleep_allowed;static unsigned system_polls;
static void factory_power_poll(factory_system_state_t *out,bool requested,bool ready){
 sleep_requested=requested;sleep_allowed=ready;memset(out,0,sizeof(*out));
 out->keys[0].down=true;out->usb_generation=++system_polls;out->sleeping=requested;
}
static bool nand_live;static int close_error;static unsigned closes,opens;
static int magnetic_error;static unsigned magnetic_stops;
static bool factory_hw_magnetic_stop(void){++magnetic_stops;return !magnetic_error;}
static int activity_release_error;
static bool factory_hw_activity_release_input(bool retain){(void)retain;return !activity_release_error;}
static int factory_storage_close(void){++closes;if(close_error)return close_error;nand_live=false;return 0;}
static void factory_hw_state_lock(void){}
static void factory_hw_state_unlock(void){}
static int input_error;static unsigned input_closes,input_suspends;
static bool factory_hw_interact_close(void){++input_closes;return !input_error;}
static bool factory_hw_interact_suspend(void){++input_suspends;return !input_error;}
int factory_interact_input_stop(void){++input_closes;return input_error;}
static bool factory_hw_camera_close(bool stop){(void)stop;return true;}
static void factory_hw_ensure_module_manager(void){}
static bool manager_busy;static unsigned manager_stops,imu_stops;static int imu_error;
static bool factory_hw_stop_module_manager(void){++manager_stops;return !manager_busy;}
static int bsp_imu_stop(void){++imu_stops;return imu_error;}
static void factory_hw_set_status(char *s,size_t n,const char *v){snprintf(s,n,"%s",v);}
static bool factory_hw_nand_scan(bool refresh){assert(!refresh);nand_live=true;return true;}
void factory_audio_destroy(factory_audio_t *a){(void)a;}
factory_audio_t *factory_audio_create(void){assert(!nand_live);++opens;return (void*)1;}
'''
TEST=r'''
int main(void){
 factory_hw_backend.active_page=FACTORY_PAGE_HOME;activity_release_error=-1;
 factory_hw_transition_page(FACTORY_PAGE_INTERACT);assert(factory_hw_backend.active_page==FACTORY_PAGE_HOME);
 activity_release_error=0;
 factory_hw_backend.active_page=FACTORY_PAGE_HOME;magnetic_error=-1;
 factory_hw_transition_page(FACTORY_PAGE_SLEEP);
 assert(factory_hw_backend.active_page==FACTORY_PAGE_HOME&&magnetic_stops==1);
 magnetic_error=0;
 factory_hw_backend.active_page=FACTORY_PAGE_INTERACT;input_error=-1;
 factory_hw_transition_page(FACTORY_PAGE_HOME);assert(factory_hw_backend.active_page==FACTORY_PAGE_INTERACT&&input_suspends==1&&!input_closes);
 input_error=0;factory_hw_transition_page(FACTORY_PAGE_HOME);assert(factory_hw_backend.active_page==FACTORY_PAGE_HOME&&input_suspends==2&&!input_closes);
 factory_hw_backend.active_page=FACTORY_PAGE_INTERACT;factory_hw_transition_page(FACTORY_PAGE_CAMERA);
 assert(factory_hw_backend.active_page==FACTORY_PAGE_CAMERA&&input_suspends==3&&!input_closes);
 factory_hw_backend.active_page=FACTORY_PAGE_INTERACT;input_error=-1;factory_hw_transition_page(FACTORY_PAGE_SETTINGS);
 assert(factory_hw_backend.active_page==FACTORY_PAGE_INTERACT&&input_closes==1);
 input_error=0;factory_hw_transition_page(FACTORY_PAGE_SETTINGS);assert(factory_hw_backend.active_page==FACTORY_PAGE_SETTINGS&&input_closes==2);
 factory_hw_backend.active_page=FACTORY_PAGE_HOME;input_error=-1;factory_hw_transition_page(FACTORY_PAGE_SLEEP);
 assert(factory_hw_backend.active_page==FACTORY_PAGE_HOME&&input_closes==3);
 input_error=0;factory_hw_transition_page(FACTORY_PAGE_SETTINGS);assert(factory_hw_backend.active_page==FACTORY_PAGE_SETTINGS&&input_closes==4);
 factory_hw_backend.active_page=FACTORY_PAGE_CAMERA;
 poll_system_state(FACTORY_PAGE_SLEEP);
 assert(sleep_requested&&!sleep_allowed&&factory_hw_backend.state.system.sleeping);
 assert(factory_hw_backend.state.keys.ai&&factory_hw_backend.state.system.usb_generation==1);
 poll_system_state(FACTORY_PAGE_HOME);
 assert(!sleep_requested&&!sleep_allowed&&factory_hw_backend.state.system.usb_generation==2);
 factory_hw_backend.active_page=FACTORY_PAGE_SLEEP;poll_system_state(FACTORY_PAGE_SLEEP);
 assert(sleep_requested&&sleep_allowed&&factory_hw_backend.state.system.usb_generation==3);
 factory_page_t target;
 assert(command_page(FACTORY_CMD_BRIGHTNESS,&target)&&target==FACTORY_PAGE_SETTINGS);
 assert(command_page(FACTORY_CMD_VOLUME,&target)&&target==FACTORY_PAGE_SETTINGS);
 assert(command_page(FACTORY_CMD_ECO,&target)&&target==FACTORY_PAGE_SETTINGS);
 assert(command_page(FACTORY_CMD_WAKE,&target)&&target==FACTORY_PAGE_SLEEP);
 assert(command_page(FACTORY_CMD_CAMERA_PATTERN,&target)&&target==FACTORY_PAGE_CAMERA);
 assert(command_page(FACTORY_CMD_CAMERA_MODE,&target)&&target==FACTORY_PAGE_CAMERA);
 assert(command_page(FACTORY_CMD_CAMERA_COLOR,&target)&&target==FACTORY_PAGE_CAMERA);
 factory_hw_backend.active_page=FACTORY_PAGE_NAND;nand_live=true;close_error=-1;
 factory_hw_backend.state.camera_probe_done=true;factory_hw_backend.state.camera_i2c_mask=15;factory_hw_backend.state.camera_probe_error=99;
 factory_hw_transition_page(FACTORY_PAGE_CAMERA);assert(factory_hw_backend.active_page==FACTORY_PAGE_NAND&&nand_live&&closes==1);
 close_error=0;factory_hw_transition_page(FACTORY_PAGE_CAMERA);assert(factory_hw_backend.active_page==FACTORY_PAGE_CAMERA&&!nand_live&&closes==2);
 assert(!factory_hw_backend.state.camera_probe_done&&!factory_hw_backend.state.camera_i2c_mask&&!factory_hw_backend.state.camera_probe_error);
 factory_hw_backend.imu_started=true;factory_hw_transition_page(FACTORY_PAGE_HOME);factory_hw_transition_page(FACTORY_PAGE_CAMERA);
 assert(factory_hw_backend.imu_started&&!imu_stops);
 factory_hw_backend.imu_started=false;
 factory_hw_backend.active_page=FACTORY_PAGE_NAND;nand_live=true;factory_hw_transition_page(FACTORY_PAGE_AUDIO);
 assert(factory_hw_backend.active_page==FACTORY_PAGE_AUDIO&&!nand_live&&opens==1);
 factory_hw_transition_page(FACTORY_PAGE_NAND);assert(factory_hw_backend.active_page==FACTORY_PAGE_NAND&&nand_live);
 factory_hw_transition_page(FACTORY_PAGE_HOME);assert(factory_hw_backend.active_page==FACTORY_PAGE_HOME&&!nand_live);
 factory_hw_backend.imu_started=true;manager_busy=true;
 factory_hw_transition_page(FACTORY_PAGE_SLEEP);assert(factory_hw_backend.active_page==FACTORY_PAGE_HOME && factory_hw_backend.imu_started);
 manager_busy=false;imu_error=-1;factory_hw_transition_page(FACTORY_PAGE_SLEEP);
 assert(factory_hw_backend.active_page==FACTORY_PAGE_HOME && factory_hw_backend.imu_started);
 poll_system_state(FACTORY_PAGE_SLEEP);assert(sleep_requested&&!sleep_allowed);
 imu_error=0;factory_hw_transition_page(FACTORY_PAGE_SLEEP);
 assert(factory_hw_backend.active_page==FACTORY_PAGE_SLEEP && !factory_hw_backend.imu_started && imu_stops==2 && manager_stops==3);
 factory_hw_backend.active_page=FACTORY_PAGE_NAND;nand_live=true;
 factory_hw_transition_page(FACTORY_PAGE_SLEEP);assert(factory_hw_backend.active_page==FACTORY_PAGE_SLEEP && !nand_live);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-page-ownership-') as directory:
    root=Path(directory);(root/'esp_gsp.h').write_text('#pragma once\ntypedef void *esp_gsp_handle_t;\n')
    for negative in cases(0, controls=(1, 2, 3, 4, 5)):
        body=function.replace('factory_storage_close() != ESP_OK','false') if negative==1 else function
        if negative==3:
            body=body.replace('if (bsp_imu_stop() != ESP_OK) { return; }', '(void)bsp_imu_stop();')
        if negative==4:
            body=body.replace('!retain_input && factory_interact_input_stop() != ESP_OK', 'false')
        if negative==5:
            body=body.replace('!factory_hw_magnetic_stop()', 'false')
        body+=power_poll
        body+=routing.replace('*out_page = FACTORY_PAGE_SETTINGS','*out_page = FACTORY_PAGE_HOME') if negative==2 else routing
        (root/'test.c').write_text(STUBS+body+TEST);exe=root/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function','-I'+str(root),'-I'+str(component), *component_includes(),str(root/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert (result.returncode!=0)==bool(negative),result.stderr.decode()
print('Page ownership: PASS (DMA cleanup, sleep ownership, settings/wake command routing)')

#!/usr/bin/env python3
"""Check background input leases and retryable handoff to active pages."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
from _support import cases, extract_function

root=Path(__file__).resolve().parents[4]
source=(root/'components/app_factory/backend/factory_backend_activity.c').read_text()
bsp_candidates = [Path(os.environ['MOSAICO_BSP_ROOT'])] if os.environ.get('MOSAICO_BSP_ROOT') else []
if os.environ.get('ESP_MOSAICO_VIBE'):
 bsp_candidates.append(Path(os.environ['ESP_MOSAICO_VIBE'])/'submodule/esp-mosaico-bsp')
bsp_candidates.append(root/'../../src/esp-mosaico-vibe/submodule/esp-mosaico-bsp')
manager = next((p/'components/mosaico_module_mgr/mosaico_module_mgr.c' for p in bsp_candidates
                if (p/'components/mosaico_module_mgr/mosaico_module_mgr.c').is_file()), None)
assert manager, 'Set MOSAICO_BSP_ROOT to the pinned BSP checkout for the native lease-contract check'
validation = re.search(r'ESP_RETURN_ON_FALSE\((\(config->flags[\s\S]*?),\s*ESP_ERR_INVALID_ARG,\s*TAG,\s*"invalid claim flags"\);', manager.read_text()).group(1)
production='\n'.join(extract_function(source,name) for name in (
 'publish_activity','factory_hw_activity_input','factory_hw_activity_release_input',
 'factory_hw_activity_enable','factory_hw_activity_watch_poll'))
SHIM=r'''
#include "factory_activity.h"
#include "factory_camera_facing.h"
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef uint32_t TickType_t;typedef int esp_err_t;
enum {ESP_OK=0,FACTORY_PAGE_HOME=0,FACTORY_PAGE_INTERACT=1,FACTORY_MODULE_READY=2,
 MOSAICO_MODULE_MGR_SLOT_RIGHT=1,MOSAICO_MODULE_MGR_SLOT_AUTO=-1,MOSAICO_BOARD_TYPE_INTERACT=3,
 MOSAICO_MODULE_CLAIM_ALLOW_INVALID_DESCRIPTOR=1,MOSAICO_MODULE_CLAIM_USE_SLOT_CONTROL_GPIO=2,MOSAICO_MODULE_CLAIM_PROBE_WHILE_CLAIMED=4};
#define ALL_CLAIM_FLAGS 7U
#define pdMS_TO_TICKS(ms) (ms)
typedef struct {unsigned ready,pressed;} factory_interact_input_state_t;
typedef struct {unsigned token;} mosaico_module_lease_t;
typedef struct {unsigned expected_type,timeout_ms,flags;int slot;} mosaico_module_mgr_claim_config_t;
static struct {factory_activity_t activity;factory_camera_facing_filter_t camera_facing_filter;bool activity_initialized,activity_enabled;
 TickType_t activity_input_at,activity_input_retry_at;int active_page,activity_input_error;
 struct{factory_activity_state_t activity;uint8_t camera_facing;}state;
 mosaico_module_lease_t activity_input_lease;bool activity_input_claimed,activity_input_running;
} factory_hw_backend;
static TickType_t ticks=100;static bool locked,leased,native_running;
static unsigned claims,releases,starts,stops,suspends,magnetic_stops;
static int module_state=2,claim_error,start_error,poll_error,stop_error,suspend_error,release_error;
static factory_interact_input_state_t input={3,0};
static TickType_t xTaskGetTickCount(void){return ticks;}
static uint64_t esp_timer_get_time(void){return (uint64_t)ticks*1000;}
static void factory_hw_state_lock(void){assert(!locked);locked=true;}
static void factory_hw_state_unlock(void){assert(locked);locked=false;}
static int factory_hw_module_state(unsigned slot,unsigned type){assert(slot==1&&type==3&&!locked);return module_state;}
static int mosaico_module_mgr_claim(const mosaico_module_mgr_claim_config_t *c,mosaico_module_lease_t *lease){
 assert(!locked&&!leased&&c->slot==1&&c->expected_type==3&&!c->timeout_ms&&!c->flags);
 assert(native_flags_valid(c));++claims;
 if(claim_error)return claim_error;leased=true;lease->token=17;return 0;
}
static int mosaico_module_mgr_release(const mosaico_module_lease_t *lease){
 assert(!locked&&leased&&!native_running&&lease->token==17);++releases;
 if(release_error)return release_error;leased=false;return 0;
}
static int factory_interact_input_start(unsigned slot){assert(slot==1&&leased&&!locked);++starts;native_running=true;return start_error;}
static int factory_interact_input_poll(factory_interact_input_state_t *out){assert(leased&&native_running&&!locked);*out=input;return poll_error;}
static int factory_interact_input_suspend(void){assert(leased&&!locked);++suspends;if(suspend_error)return suspend_error;native_running=false;return 0;}
static int factory_interact_input_stop(void){assert(leased&&!locked);++stops;if(stop_error)return stop_error;native_running=false;return 0;}
static bool factory_hw_magnetic_stop(void){++magnetic_stops;return true;}
static bool factory_hw_activity_release_input(bool retain);
'''
SHIM = SHIM.replace('static int mosaico_module_mgr_claim(',
 'static bool native_flags_valid(const mosaico_module_mgr_claim_config_t *config){return '+validation+';}\nstatic int mosaico_module_mgr_claim(')
TEST=r'''
int main(void){
 mosaico_module_mgr_claim_config_t invalid={.slot=1,.flags=4};assert(!native_flags_valid(&invalid));
 invalid.flags=0;assert(native_flags_valid(&invalid));
 assert(factory_hw_activity_enable(true));factory_hw_activity_watch_poll();
 assert(claims==1&&starts==1&&leased&&factory_hw_backend.activity_input_running&&factory_hw_backend.state.activity.ready==3);
 ticks=120;input.pressed=1;factory_hw_activity_watch_poll();assert(factory_hw_backend.state.activity.key_generation==1);
 suspend_error=-1;assert(!factory_hw_activity_release_input(true));assert(leased&&!factory_hw_backend.activity_input_running&&!releases);
 suspend_error=0;release_error=-1;assert(!factory_hw_activity_release_input(true));assert(leased&&!native_running);
 release_error=0;assert(factory_hw_activity_release_input(true));assert(!leased&&!factory_hw_backend.activity_input_claimed);
 ticks=140;factory_hw_activity_watch_poll();assert(claims==2&&factory_hw_backend.state.activity.key_generation==1);
 ticks=160;input.pressed=0;factory_hw_activity_watch_poll();ticks=180;input.pressed=2;factory_hw_activity_watch_poll();
 assert(factory_hw_backend.state.activity.key_generation==2);
 module_state=0;stop_error=-1;ticks=200;factory_hw_activity_watch_poll();assert(leased&&!factory_hw_backend.activity_input_running);
 module_state=2;ticks=220;factory_hw_activity_watch_poll();assert(leased&&claims==2);
 stop_error=0;start_error=-1;ticks=240;factory_hw_activity_watch_poll();assert(!leased&&!factory_hw_backend.activity_input_claimed);
 unsigned before=claims;ticks=260;factory_hw_activity_watch_poll();assert(claims==before);
 start_error=0;input.pressed=0;ticks=1300;factory_hw_activity_watch_poll();assert(leased&&factory_hw_backend.activity_input_running);
 stop_error=-1;assert(!factory_hw_activity_enable(false));assert(leased&&!factory_hw_backend.activity_enabled);
 stop_error=0;assert(factory_hw_activity_enable(false));assert(!leased&&!native_running&&magnetic_stops>=2);
 assert(factory_hw_backend.state.activity.key_generation==2&&!factory_hw_backend.state.activity.ready&&!locked);
 return 0;
}
'''
guard='if (err != ESP_OK) return false;'
assert production.count(guard)==1
with tempfile.TemporaryDirectory(prefix='factory-activity-watch-') as directory:
 work=Path(directory)
 for body,negative in cases((production,False),controls=((production.replace(guard,'(void)err;'),True),)):
  (work/'test.c').write_text(SHIM+body+TEST)
  subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
   '-I'+str(root/'components/mosaico_activity/include'),'-I'+str(root/'components/app_factory'),str(root/'components/mosaico_activity/factory_activity.c'),
   str(work/'test.c'),'-o',str(work/'test')],check=True)
  result=subprocess.run([str(work/'test')],capture_output=True)
  assert bool(result.returncode)==negative,result.stderr.decode()
print('Activity watch: PASS (native BSP flag validation, nonblocking shared-I2C lease, held-input arming, handoff failures, backoff and disable cleanup)')

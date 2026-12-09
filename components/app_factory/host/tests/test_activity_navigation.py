#!/usr/bin/env python3
"""Exercise real automatic navigation without delayed or repeated page jumps."""
from pathlib import Path
import os
import subprocess
import tempfile
from _support import extract_function, controls_enabled

root=Path(__file__).resolve().parents[4]
production=extract_function((root/'components/app_factory/app_factory.c').read_text(),'activity_route')
SHIM=r'''
#include "factory_activity.h"
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef int route_t;
enum {ROUTE_HOME,ROUTE_INTERACT,ROUTE_CAMERA,ROUTE_OTHER,CONFIRM_NONE=0,FACTORY_MODULE_READY=2};
typedef struct {factory_activity_state_t activity;int camera_module,interact_module;bool camera_wrong_slot,eeprom_busy;struct{bool busy;}idea;} factory_snapshot_t;
struct app_factory {factory_snapshot_t snapshot;uint32_t activity_key_seen,activity_magnetic_seen;
 bool intro_done,vibe_pending,pointer_down,camera_tools;struct{bool pending;}boot_shortcut;
 int route,confirm;uint64_t nav_until_ms;unsigned history_count;route_t history[12];};
static unsigned shows,haptics;static int target;
static void factory_feedback_pulse(void){++haptics;}
static void show(struct app_factory *a,route_t route,bool push){assert(!push&&a->history_count==1&&a->history[0]==ROUTE_HOME);++shows;target=route;a->route=route;}
'''
TEST=r'''
int main(void){
 struct app_factory a={.route=ROUTE_HOME,.intro_done=true};
 factory_snapshot_t s={.camera_module=2,.interact_module=2};
 s.activity.key_generation=1;assert(activity_route(&a,&s,1000)&&target==ROUTE_INTERACT&&shows==1&&haptics==1);
 assert(!activity_route(&a,&s,1100)&&shows==1);
 s.activity.magnetic_generation=1;assert(activity_route(&a,&s,1200)&&target==ROUTE_CAMERA);
 const unsigned before_fold=shows;
 for(unsigned i=0;i<256;++i){++s.activity.magnetic_generation;
  assert(!activity_route(&a,&s,1201+i)&&shows==before_fold&&a.route==ROUTE_CAMERA);}
 ++s.activity.key_generation;++s.activity.magnetic_generation;assert(activity_route(&a,&s,1300)&&target==ROUTE_INTERACT);
 ++s.activity.key_generation;++s.activity.magnetic_generation;assert(!activity_route(&a,&s,1400)&&a.route==ROUTE_INTERACT);
 for(unsigned block=0;block<11;++block){
  memset(&a,0,sizeof(a));a.route=ROUTE_HOME;a.intro_done=true;
  s.activity.key_generation=20+block;
  switch(block){case 0:a.route=ROUTE_OTHER;break;case 1:a.confirm=1;break;case 2:s.idea.busy=true;break;
   case 3:s.eeprom_busy=true;break;case 4:a.vibe_pending=true;break;case 5:a.pointer_down=true;break;
   case 6:a.camera_tools=true;break;case 7:a.boot_shortcut.pending=true;break;case 8:a.nav_until_ms=2000;break;
   case 9:a.intro_done=false;break;case 10:s.interact_module=0;s.camera_module=0;break;}
  unsigned before=shows;assert(!activity_route(&a,&s,1500)&&shows==before);
  a.route=ROUTE_HOME;a.confirm=0;s.idea.busy=s.eeprom_busy=false;a.vibe_pending=a.pointer_down=a.camera_tools=false;
  a.boot_shortcut.pending=false;a.nav_until_ms=0;a.intro_done=true;s.interact_module=s.camera_module=2;
  assert(!activity_route(&a,&s,1600)&&shows==before);
 }
 memset(&a,0,sizeof(a));a.route=ROUTE_HOME;a.intro_done=true;a.activity_key_seen=UINT32_MAX;
 s.activity.key_generation=0;a.activity_magnetic_seen=s.activity.magnetic_generation;
 assert(activity_route(&a,&s,1700)&&target==ROUTE_INTERACT);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-activity-nav-') as directory:
    work=Path(directory)
    for negative in ([False,True] if controls_enabled() else [False]):
        body=production.replace('if (target == app->route)', 'if (false && target == app->route)') if negative else production
        assert not negative or body!=production
        (work/'test.c').write_text(SHIM+body+TEST)
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        '-I'+str(root/'components/mosaico_activity/include'),str(work/'test.c'),'-o',str(work/'test')],check=True)
        result=subprocess.run([str(work/'test')],capture_output=True,text=True)
        assert (result.returncode!=0)==negative,result.stderr
print('Activity navigation: PASS (two inputs, magnetic switch, key priority, same-route suppression, modal/busy/manual guards and consumed events)')

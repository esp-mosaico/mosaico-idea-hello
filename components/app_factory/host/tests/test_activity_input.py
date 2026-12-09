#!/usr/bin/env python3
"""Run real key debounce and readiness through the automatic route policy."""
import os
from pathlib import Path
import subprocess
import tempfile
from _support import controls_enabled, extract_function

ROOT = Path(__file__).resolve().parents[4]
route = extract_function((ROOT/'components/app_factory/app_factory.c').read_text(), 'activity_route')
input_path = ROOT/'components/mosaico_interact_input/factory_interact_input.c'
source = input_path.read_text()
TEST = r'''
#include "factory_interact_input.h"
#include "factory_activity.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef int route_t;
enum {ROUTE_HOME,ROUTE_INTERACT,ROUTE_CAMERA,CONFIRM_NONE=0,FACTORY_MODULE_READY=2};
typedef struct {factory_activity_state_t activity;int camera_module,interact_module;bool camera_wrong_slot,eeprom_busy;struct{bool busy;}idea;} factory_snapshot_t;
struct app_factory {factory_snapshot_t snapshot;uint32_t activity_key_seen,activity_magnetic_seen;bool intro_done,vibe_pending,pointer_down,camera_tools;struct{bool pending;}boot_shortcut;int route,confirm;uint64_t nav_until_ms;unsigned history_count;route_t history[12];};
static unsigned shows,now;
static factory_interact_input_t input;
static factory_interact_sample_t sample;
static factory_activity_t activity;
static struct app_factory app;
static void factory_feedback_pulse(void){}
static void show(struct app_factory *a,int target,bool push){assert(!push&&target==ROUTE_INTERACT);++shows;a->route=target;}
@ROUTE@
static void step(unsigned grounded,unsigned count){
 for(unsigned n=0;n<count;++n){now+=20;sample.grounded=grounded;
  for(unsigned c=0;c<2;++c){++sample.sequence[c];sample.age_ms[c]=0;for(unsigned f=0;f<3;++f)sample.raw[c][f]=grounded&(1U<<c)?0:5000;}
  factory_interact_input_update(&input,&sample,now);
  factory_activity_keys(&activity,input.state.ready,input.state.pressed,now);
  factory_snapshot_t s={.activity=*factory_activity_state(&activity),.camera_module=2,.interact_module=2};
  activity_route(&app,&s,now);
 }
}
int main(void){
 const factory_activity_config_t config={80,12,400,400,400,600,4};
 for(unsigned held=0;held<4;++held){
  memset(&input,0,sizeof(input));memset(&sample,0,sizeof(sample));memset(&app,0,sizeof(app));
  app.intro_done=true;app.route=ROUTE_CAMERA;shows=now=0;
  assert(factory_activity_init(&activity,&config));step(held,8);
  assert(!activity.state.key_generation&&!shows); /* Held at startup never navigates. */
  step(0,16);assert(input.state.ready==3&&!input.state.pressed);
  step(1,1);step(0,1);assert(!activity.state.key_generation&&!shows); /* Bounce is not a press. */
  for(unsigned key=1;key<=3;++key){
   unsigned before=activity.state.key_generation,visible=shows;
   app.route=ROUTE_CAMERA;step(key,2);
   assert((input.state.ready&key)==key&&(input.state.pressed&key)==key);
   assert(activity.state.key_generation==before+1&&shows==visible+1&&app.route==ROUTE_INTERACT);
   app.route=ROUTE_HOME;step(key,20);assert(shows==visible+1&&app.route==ROUTE_HOME);
   step(0,16);
  }
 }
 puts("PASS real mechanical keys to automatic navigation: left/right/both, debounce, held startup, held manual return and fresh presses");
}
'''.replace('@ROUTE@', route)
with tempfile.TemporaryDirectory(prefix='factory-activity-input-') as directory:
    work=Path(directory);test=work/'test.c';test.write_text(TEST)
    for negative in ([False,True] if controls_enabled() else [False]):
        code=source.replace('if (input->channel[i].key_down) { s->ready |= (uint8_t)bit; }',
                            's->ready &= (uint8_t)~bit;') if negative else source
        assert not negative or code!=source
        unit=work/'input.c';unit.write_text(code);exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
            '-I'+str(ROOT/'components/mosaico_activity/include'),
            '-I'+str(ROOT/'components/mosaico_interact_input/include'),str(test),str(unit),
            str(ROOT/'components/mosaico_activity/factory_activity.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=10)
        assert (result.returncode!=0)==negative,result.stderr
        print('PASS negative control rejects filtering a confirmed mechanical key' if negative else result.stdout.strip())

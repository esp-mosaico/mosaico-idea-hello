#!/usr/bin/env python3
"""Verify portable physical activity rules with measured magnetic contrasts."""
from pathlib import Path
import os
import subprocess
import tempfile
from _support import cases

root = Path(__file__).resolve().parents[4]
component = root / 'components/mosaico_activity'
source = (component / 'factory_activity.c').read_text()
TEST = r'''
#include "factory_activity.h"
#include <assert.h>
#include <limits.h>
#include <string.h>
static const factory_activity_config_t config={80,12,400,200,400,600,4};
static int32_t front[2][3]={{-343,-64,168},{-996,1235,398}};
static int32_t back[2][3]={{-385,-20,198},{-999,-32768,593}};
static void feed(factory_activity_t *a,const int32_t p[2][3],uint32_t start,unsigned count){
 for(unsigned i=0;i<count;++i)factory_activity_magnetic(a,47,p,start+i*100U);
}
int main(void){
 factory_activity_t a;assert(factory_activity_init(&a,&config));
 assert(factory_activity_init(&a,&a.config)&&a.config.magnetic_axes==4&&a.config.magnetic_delta_ut==80);
 assert(!factory_activity_init(NULL,&config));factory_activity_config_t bad=config;bad.magnetic_axes=0;
 assert(!factory_activity_init(&a,&bad));assert(factory_activity_init(&a,&config));
 factory_activity_keys(&a,3,1,0);factory_activity_keys(&a,3,1,100);assert(!a.state.key_generation);
 factory_activity_keys(&a,3,0,200);factory_activity_keys(&a,3,1,220);assert(a.state.key_generation==1);
 factory_activity_keys(&a,3,1,240);assert(a.state.key_generation==1);
 factory_activity_keys(&a,3,3,260);assert(a.state.key_generation==2);
 factory_activity_keys(&a,0,0,280);factory_activity_keys(&a,3,3,300);assert(a.state.key_generation==2);
 factory_activity_keys(&a,3,0,400);
 feed(&a,front,1000,6);assert(a.state.magnetic_ready&&!a.state.magnetic_generation);
 assert(a.state.magnetic_difference_ut[2]==front[1][2]-front[0][2]);
 factory_activity_magnetic(&a,47,back,1600);factory_activity_magnetic(&a,47,back,1700);
 assert(!a.state.magnetic_generation);factory_activity_magnetic(&a,47,back,1800);assert(a.state.magnetic_generation==1);
 assert(a.state.magnetic_difference_ut[2]==back[1][2]-back[0][2]);
 feed(&a,back,1900,10);assert(a.state.magnetic_generation==1);
 feed(&a,front,2900,5);assert(a.state.magnetic_generation==2);
 /* A missing required Z axis resets the baseline instead of emitting a fold. */
 factory_activity_magnetic(&a,15,back,3400);assert(!a.state.magnetic_ready);
 feed(&a,back,3500,6);assert(a.state.magnetic_ready&&a.state.magnetic_generation==2);
 /* A key owns the interaction: a simultaneous magnetic change is absorbed. */
 factory_activity_keys(&a,3,1,4100);feed(&a,front,4100,4);
 factory_activity_keys(&a,3,0,4500);feed(&a,front,4500,10);assert(a.state.magnetic_generation==2);
 assert(a.state.magnetic_difference_ut[2]==front[1][2]-front[0][2]);
 uint32_t keys=a.state.key_generation,magnetic=a.state.magnetic_generation;
 factory_activity_reset(&a);assert(a.state.key_generation==keys&&a.state.magnetic_generation==magnetic&&!a.state.ready);
 /* Body-rotation capture: X contrast spans 211 uT, Z only 16 uT. */
 assert(factory_activity_init(&a,&config));int32_t body[2][3]={{-373,-19,198},{-975,-32768,566}};
 feed(&a,body,0,6);assert(a.state.magnetic_ready);
 for(unsigned i=0;i<50;++i){body[1][0]=(i&1)?-1100:-700;body[1][2]=198+362+(i%17);
  factory_activity_magnetic(&a,47,body,600+i*100U);}
 assert(!a.state.magnetic_generation);
 /* Counter and clock wrap preserve edge semantics. */
 factory_activity_reset(&a);a.state.key_generation=UINT32_MAX;
 factory_activity_keys(&a,3,0,UINT32_MAX-10);factory_activity_keys(&a,3,1,5);assert(a.state.key_generation==0);
 assert(factory_activity_init(&a,&config));feed(&a,front,UINT32_MAX-300,6);
 assert(a.state.magnetic_ready);feed(&a,back,299,3);assert(a.state.magnetic_generation==1);
 assert(factory_activity_state(&a)==&a.state&&factory_activity_state(NULL)==NULL);
 return 0;
}
'''
controls = ((source.replace('pressed & activity->armed_keys &', 'pressed &'), True),
            (source.replace('if (now - activity->candidate_at < config->confirm_ms) return;', ''), True))
with tempfile.TemporaryDirectory(prefix='factory-activity-') as directory:
    work = Path(directory)
    compiler = os.environ.get('CC', 'cc')
    for body, negative in cases((source, False), controls=controls):
        (work / 'activity.c').write_text(body)
        (work / 'test.c').write_text(TEST)
        subprocess.run([compiler, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-I'+str(component/'include'), str(work/'activity.c'), str(work/'test.c'),
                        '-o', str(work/'test')], check=True)
        result = subprocess.run([str(work/'test')], capture_output=True)
        assert bool(result.returncode) == negative, result.stderr.decode()
print('Activity: PASS (held-input arming, partial-axis validity, measured folds/body rotation, confirmation, priority, recovery and wraps)')

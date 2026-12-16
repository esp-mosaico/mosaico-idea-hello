#!/usr/bin/env python3
"""Exercise production magnetic sampling, ownership and sleep cleanup."""
from pathlib import Path
import os
import subprocess
import tempfile
from _support import cases, extract_function

source = (Path(__file__).resolve().parents[2] / 'backend/factory_backend_activity.c').read_text()
production = '\n'.join(extract_function(source, name) for name in (
    'publish_activity', 'factory_hw_magnetic_stop', 'factory_hw_magnetic_poll', 'factory_hw_magnetic_diagnostics'))
activity_component = Path(__file__).resolve().parents[4] / 'components/mosaico_activity'

SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include "factory_activity.h"
#include "factory_camera_facing.h"
typedef uint32_t TickType_t;
typedef unsigned bsp_magnetometer_t;
enum {BSP_MAGNETOMETER_NUM=2,BMM150_POWERMODE_SUSPEND=7,BMM150_OK=0,
 ESP_OK=0,ESP_ERR_TIMEOUT=0x107,ESP_ERR_INVALID_RESPONSE=0x108};
#define BMM150_OVERFLOW_OUTPUT (-32768)
#define BMM150_OVERFLOW_OUTPUT_FLOAT 0.0f
#define pdMS_TO_TICKS(ms) (ms)
struct bmm150_settings {int pwr_mode;};
struct bmm150_dev {unsigned id;};
struct bmm150_mag_data {
#ifdef BMM150_USE_FLOATING_POINT
 float x,y,z;
#else
 int16_t x,y,z;
#endif
};
static struct {
 bool magnetic_owned[2];TickType_t magnetic_sample_at,magnetic_retry_at[2];
 int32_t magnetic_ut[2][3];int magnetic_error[2];uint32_t magnetic_sequence;uint8_t magnetic_valid;
 uint8_t magnetic_valid_axes;bool activity_initialized,activity_enabled;factory_activity_t activity;
 factory_camera_facing_filter_t camera_facing_filter;
 struct{factory_activity_state_t activity;uint8_t camera_facing;int camera_module;bool camera_wrong_slot;}state;
} factory_hw_backend;
enum {FACTORY_MODULE_MISSING=0,FACTORY_MODULE_RECOGNIZING=1,FACTORY_MODULE_READY=2,FACTORY_MODULE_ERROR=3};
static TickType_t ticks=100;
static unsigned locked,reads[2],inits[2],deinits[2],suspends[2],facing_logs;
static bool present[2],initialized[2];
static int init_error[2],read_error[2],stop_error[2],deinit_error[2];
static struct bmm150_dev sensors[2]={{0},{1}};
static struct bmm150_mag_data values[2]={{11,-22,33},{-44,55,-66}};
static TickType_t xTaskGetTickCount(void){return ticks;}
static uint64_t esp_timer_get_time(void){return (uint64_t)ticks*1000;}
static void factory_hw_state_lock(void){assert(!locked);locked=1;}
static void factory_hw_state_unlock(void){assert(locked);locked=0;}
static struct bmm150_dev *bsp_magnetometer_get_handle(unsigned id){assert(!locked&&id<2);return initialized[id]?&sensors[id]:NULL;}
static int bsp_magnetometer_init(unsigned id){
 assert(!locked&&id<2);++inits[id];present[id]=true;initialized[id]=!init_error[id];return init_error[id];
}
static int bsp_magnetometer_read(unsigned id,struct bmm150_mag_data *out){
 assert(!locked&&id<2&&initialized[id]);++reads[id];*out=values[id];return read_error[id];
}
static int bmm150_set_op_mode(struct bmm150_settings *settings,struct bmm150_dev *sensor){
 assert(!locked&&settings->pwr_mode==BMM150_POWERMODE_SUSPEND);++suspends[sensor->id];return stop_error[sensor->id];
}
static int skip_suspend(struct bmm150_settings *settings,struct bmm150_dev *sensor){
 (void)settings;(void)sensor;return BMM150_OK;
}
static void log_camera_facing(unsigned facing,bool s1_valid,bool s0_valid,const int32_t ut[2][3],int32_t med){
 (void)facing;(void)s1_valid;(void)s0_valid;(void)ut;(void)med;++facing_logs;
}
static int bsp_magnetometer_deinit(unsigned id){
 assert(!locked&&id<2);++deinits[id];
 if(initialized[id])assert(suspends[id]);
 if(deinit_error[id])return deinit_error[id];present[id]=initialized[id]=false;return 0;
}
'''

TEST = r'''
int main(void){
 factory_hw_magnetic_poll();
 assert(factory_hw_backend.magnetic_valid==3&&factory_hw_backend.magnetic_sequence==1);
 assert(factory_hw_backend.magnetic_ut[0][1]==-22&&factory_hw_backend.magnetic_ut[1][2]==-66);
 assert(inits[0]==1&&inits[1]==1&&factory_hw_backend.magnetic_owned[0]&&factory_hw_backend.magnetic_owned[1]);
 factory_hw_magnetic_poll();assert(reads[0]==1&&reads[1]==1);
 ticks=200;values[0].x=BMM150_OVERFLOW_OUTPUT;factory_hw_magnetic_poll();
 assert(factory_hw_backend.magnetic_valid==2&&factory_hw_backend.magnetic_error[0]==ESP_ERR_INVALID_RESPONSE);
 values[0].x=11;read_error[1]=-2;ticks=300;factory_hw_magnetic_poll();
 assert(factory_hw_backend.magnetic_valid==1&&factory_hw_backend.magnetic_error[1]==-2);
 read_error[1]=0;ticks=400;factory_hw_magnetic_poll();assert(reads[1]==3);
 ticks=1400;factory_hw_magnetic_poll();assert(factory_hw_backend.magnetic_valid==3);
 char buffer[256];int count=factory_hw_magnetic_diagnostics(buffer,sizeof(buffer));
 assert(count>0&&(unsigned)count<sizeof(buffer)&&strstr(buffer,"\"ut\":[[11,-22,33],[-44,55,-66]]"));
 assert(factory_hw_magnetic_diagnostics(buffer,8)>8);
 stop_error[0]=-1;assert(!factory_hw_magnetic_stop());
 assert(factory_hw_backend.magnetic_owned[0]&&!factory_hw_backend.magnetic_owned[1]&&deinits[0]==0&&deinits[1]==1);
 stop_error[0]=0;deinit_error[0]=-1;assert(!factory_hw_magnetic_stop());
 assert(factory_hw_backend.magnetic_owned[0]&&present[0]);
 deinit_error[0]=0;assert(factory_hw_magnetic_stop());
 assert(!factory_hw_backend.magnetic_owned[0]&&!present[0]&&!factory_hw_backend.magnetic_valid);
 /* Borrowed initialized devices are read, never powered down or deleted. */
 initialized[1]=present[1]=true;unsigned old_deinits=deinits[1],old_suspends=suspends[1];
 init_error[0]=-3;ticks=1500;factory_hw_magnetic_poll();
 assert(factory_hw_backend.magnetic_owned[0]&&!factory_hw_backend.magnetic_owned[1]);
 assert(factory_hw_backend.magnetic_valid==2&&factory_hw_backend.magnetic_error[0]==-3);
 unsigned attempts=inits[0];ticks=1600;factory_hw_magnetic_poll();assert(inits[0]==attempts);
 ticks=2000;factory_hw_magnetic_poll();assert(inits[0]==attempts); /* Init keeps 1000 ms backoff. */
 assert(factory_hw_magnetic_stop());assert(!present[0]&&present[1]&&initialized[1]);
 assert(deinits[1]==old_deinits&&suspends[1]==old_suspends&&!locked);
 /* Facing locks in 2 samples, retains across a 250 ms read retry, and clears on stop. */
 init_error[0]=0;factory_hw_backend.state.camera_module=FACTORY_MODULE_READY;
 values[0]=(struct bmm150_mag_data){-290,64,70};values[1]=(struct bmm150_mag_data){-860,BMM150_OVERFLOW_OUTPUT,570};
 ticks=3000;factory_hw_magnetic_poll();assert(factory_hw_backend.state.camera_facing==FACTORY_CAMERA_FACING_UNKNOWN);
 ticks=3128;factory_hw_magnetic_poll();assert(factory_hw_backend.state.camera_facing==FACTORY_CAMERA_FACING_FRONT&&facing_logs==1);
 read_error[1]=-2;ticks=3256;factory_hw_magnetic_poll();
 assert(factory_hw_backend.state.camera_facing==FACTORY_CAMERA_FACING_FRONT);
 read_error[1]=0;unsigned r1=reads[1];ticks=3384;factory_hw_magnetic_poll();assert(reads[1]==r1);
 ticks=3520;factory_hw_magnetic_poll();assert(reads[1]==r1+1&&factory_hw_backend.state.camera_facing==FACTORY_CAMERA_FACING_FRONT);
 assert(factory_hw_magnetic_stop());assert(factory_hw_backend.state.camera_facing==FACTORY_CAMERA_FACING_UNKNOWN&&!locked);
 /* Missing right sensor falls back to left Z alone and still locks. */
 read_error[0]=-2;values[1]=(struct bmm150_mag_data){-860,-32768,586};
 ticks=5000;factory_hw_magnetic_poll();assert(factory_hw_backend.state.camera_facing==FACTORY_CAMERA_FACING_UNKNOWN);
 ticks=5128;factory_hw_magnetic_poll();assert(factory_hw_backend.state.camera_facing==FACTORY_CAMERA_FACING_FRONT);
 read_error[0]=0;assert(factory_hw_magnetic_stop());assert(factory_hw_backend.state.camera_facing==FACTORY_CAMERA_FACING_UNKNOWN&&!locked);
 return 0;
}
'''

guard = 'if (factory_hw_backend.magnetic_sample_at && (int32_t)(now - factory_hw_backend.magnetic_sample_at) < 0) return;'
assert production.count(guard) == 1
controls = ((production.replace(guard, ''), True),
            (production.replace('bmm150_set_op_mode(&settings, sensor)', 'skip_suspend(&settings, sensor)'), True))
with tempfile.TemporaryDirectory(prefix='factory-magnetic-') as directory:
    root = Path(directory)
    llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
    compiler = os.environ.get('CC') or (str(llvm) if llvm.exists() else 'cc')
    sdk = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] \
        if os.name == 'posix' and os.uname().sysname == 'Darwin' else []
    for body, negative in cases((production, False), controls=controls):
        test = root / 'test.c'
        test.write_text(SHIM + body + TEST)
        binary = root / 'test'
        subprocess.run([compiler, *sdk, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-function', '-Wno-unused-variable', '-fsanitize=address,undefined',
                        '-I'+str(activity_component/'include'), '-I'+str(Path(__file__).resolve().parents[2]),
                        str(activity_component/'factory_activity.c'),
                        str(test), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], capture_output=True)
        assert bool(result.returncode) == negative, result.stderr.decode()
print('Magnetic lifecycle: PASS (cadence, invalid data, backoff, partial init, borrowed handles and retryable suspend/deinit)')

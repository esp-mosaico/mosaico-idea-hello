#!/usr/bin/env python3
"""Keep sensor failure evidence without opening or changing the video stream."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
from _support import cases

component = Path(__file__).resolve().parents[2]
root = component.parents[1]
extension = (component / 'factory_camera_sensor_trace.inc').read_text()
spec = importlib.util.spec_from_file_location('camera_trace_patch', root / 'tools/patch_camera_dma.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
import sys
sys.path.insert(0, str(root / 'tools'))
from factory_paths import managed_components
patched = patcher.patch_video((managed_components() / 'espressif__esp_video/src/device/esp_video_device_common.c').read_bytes())
assert patched.count(extension) == 1
assert 'factory_camera_sensor_started(common->cam.sensor);' in patched
assert 'factory_camera_sensor_stopped(common->cam.sensor);' in patched

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
typedef int esp_err_t;
typedef struct {unsigned generation;} esp_cam_sensor_device_t;
typedef struct {uint16_t pid;} esp_cam_sensor_id_t;
typedef struct {uint32_t regaddr,value;} esp_cam_sensor_reg_val_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_NOT_SUPPORTED 0x106
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_INVALID_RESPONSE 0x108
#define ESP_CAM_SENSOR_IOC_G_CHIP_ID 1
#define ESP_CAM_SENSOR_IOC_G_REG 2
#define ESP_CAM_SENSOR_IOC_S_STREAM 3
#define ESP_LOGW(...) ((void)0)
static unsigned reads,calls,fail_read,stamp;
static uint16_t cached_pid=0xda4a;
static esp_cam_sensor_device_t sensor_a={1},sensor_b={2};
static uint32_t values[]={0xda,0x4a,1,0,2,0xee,0,0x23,0,0x20};
static const uint32_t expected_regs[]={0x31f7,0x31f8,0x3100,0x3640,0x320e,0x320f,0x3e00,0x3e01,0x3e02,0x36e9};
static __attribute__((unused)) int64_t esp_timer_get_time(void){return (int64_t)++stamp*1000;}
static __attribute__((unused)) int esp_cam_sensor_ioctl(esp_cam_sensor_device_t *s,unsigned cmd,void *arg){
 assert(s==&sensor_a||s==&sensor_b);++calls;
 if(cmd==ESP_CAM_SENSOR_IOC_G_CHIP_ID){((esp_cam_sensor_id_t*)arg)->pid=cached_pid;reads=0;return 0;}
 /* Reject every write, stream command, unexpected register or read order. */
 assert(cmd==ESP_CAM_SENSOR_IOC_G_REG);
 esp_cam_sensor_reg_val_t *r=arg;assert(reads<10&&r->regaddr==expected_regs[reads]);++reads;
 if(fail_read==reads)return ESP_ERR_TIMEOUT;
 r->value=values[reads-1];return 0;
}
'''
TEST = r'''
int main(void){
 char out[1024];
 factory_camera_sensor_started(&sensor_a);
#if FACTORY_CAMERA_SIGNAL_TRACE
 assert(factory_camera_sensor_diagnostics(out,sizeof(out))>0&&strstr(out,"\"ready\":0")&&!calls);
 factory_camera_sensor_snapshot(false,1234);
 assert(calls==11&&reads==10&&atomic_load(&factory_sensor_trace.ready[0]));
 assert(factory_sensor_trace.samples[0].valid==1023&&factory_sensor_trace.samples[0].values[2]==1&&!factory_sensor_trace.samples[0].error);
 const unsigned before=calls;factory_camera_sensor_snapshot(false,2345);assert(calls==before);
 factory_camera_sensor_stopped(&sensor_a);factory_camera_sensor_started(&sensor_b);
 values[2]=0;factory_camera_sensor_snapshot(true,3456);
 assert(factory_sensor_trace.samples[1].requested_ms==3456&&factory_sensor_trace.samples[1].values[2]==0);
 assert(factory_sensor_trace.samples[0].values[2]==1&&factory_sensor_trace.samples[1].valid==1023);
 const factory_sensor_sample_t saved=factory_sensor_trace.samples[1];const unsigned captured=calls;
 factory_camera_sensor_stopped(&sensor_b);factory_camera_sensor_started(&sensor_a);
 values[2]=1;factory_camera_sensor_snapshot(true,4567);
 assert(calls==captured&&!memcmp(&saved,&factory_sensor_trace.samples[1],sizeof(saved)));
 assert(factory_camera_sensor_diagnostics(out,sizeof(out))>0&&strstr(out,"\"ready\":3")&&strstr(out,"\"requested_ms\":3456"));
 assert(factory_camera_sensor_diagnostics(out,8)>=8);
 /* A successful first ID request must not mask a later register read failure. */
 memset(&factory_sensor_trace,0,sizeof(factory_sensor_trace));factory_camera_sensor_started(&sensor_a);
 fail_read=1;factory_camera_sensor_snapshot(true,5678);
 assert(factory_sensor_trace.samples[1].cached_pid==0xda4a&&factory_sensor_trace.samples[1].valid==0);
 assert(factory_sensor_trace.samples[1].error==ESP_ERR_TIMEOUT&&reads==1&&factory_sensor_trace.samples[1].values[0]==UINT32_MAX);
 memset(&factory_sensor_trace,0,sizeof(factory_sensor_trace));factory_camera_sensor_started(&sensor_a);
 fail_read=0;cached_pid=0x3640;factory_camera_sensor_snapshot(true,6789);
 assert(factory_sensor_trace.samples[1].error==ESP_ERR_NOT_SUPPORTED&&!reads&&!factory_sensor_trace.samples[1].valid);
 memset(&factory_sensor_trace,0,sizeof(factory_sensor_trace));factory_camera_sensor_snapshot(true,7890);
 assert(factory_sensor_trace.samples[1].error==ESP_ERR_INVALID_STATE&&!factory_sensor_trace.samples[1].valid);
 /* The largest possible snapshot still fits the RPC's local staging buffer. */
 for(unsigned p=0;p<2;++p){
  factory_sensor_trace.samples[p]=(factory_sensor_sample_t){.requested_ms=UINT32_MAX,.at_ms=UINT32_MAX,.elapsed_ms=UINT32_MAX,.valid=UINT32_MAX,.cached_pid=UINT16_MAX,.error=INT32_MIN};
  for(unsigned i=0;i<10;++i)factory_sensor_trace.samples[p].values[i]=UINT32_MAX;
  atomic_store(&factory_sensor_trace.ready[p],true);
 }
 const int n=factory_camera_sensor_diagnostics(out,sizeof(out));assert(n>0&&n<(int)sizeof(out));
#else
 factory_camera_sensor_snapshot(false,1234);factory_camera_sensor_snapshot(true,2345);
 factory_camera_sensor_stopped(&sensor_a);
 assert(!calls&&factory_camera_sensor_diagnostics(out,sizeof(out))>0&&!strcmp(out,"{\"enabled\":false}"));
#endif
 return 0;
}
'''
mutations = (
    ('if (atomic_load_explicit(&factory_sensor_trace.ready[phase], memory_order_acquire)) return;', ''),
    ('esp_cam_sensor_ioctl(sensor, ESP_CAM_SENSOR_IOC_G_REG, &reg)', 'esp_cam_sensor_ioctl(sensor, ESP_CAM_SENSOR_IOC_S_STREAM, &reg)'),
    ('sample.valid |= 1U << i;', 'sample.valid |= 0;'),
)
with tempfile.TemporaryDirectory(prefix='factory-sensor-observation-') as directory:
    work = Path(directory)
    configurations = [(0, None)] + [(1, mutation) for mutation in cases(None, controls=mutations)]
    for enabled, mutation in configurations:
        source = extension.replace(*mutation) if mutation else extension
        assert not mutation or source != extension
        path, executable = work / 'test.c', work / 'test'
        path.write_text(STUBS + source + TEST)
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-function', '-Wno-unused-variable', f'-DFACTORY_CAMERA_SIGNAL_TRACE={enabled}',
                        str(path), '-o', str(executable)], check=True)
        result = subprocess.run([str(executable)], capture_output=True)
        assert bool(result.returncode) == bool(mutation), result.stderr.decode()
print('Sensor observation: PASS (owned sensor only, no stream/VFS writes, physical read failures, retained evidence, default disabled, RPC capacity and negative controls)')

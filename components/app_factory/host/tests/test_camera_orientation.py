#!/usr/bin/env python3
"""Check real frame conversion and non-modal fold notifications together."""
import os
from pathlib import Path
import subprocess
import tempfile
from _support import controls_enabled, extract_function

ROOT = Path(__file__).resolve().parents[4]
app = (ROOT/'components/app_factory/app_factory.c').read_text()
camera = (ROOT/'components/app_factory/backend/factory_backend_camera.c').read_text()
production = '\n'.join(extract_function(app, n) for n in ('camera_facing', 'camera_fold_notice'))
conversion = extract_function(camera, 'camera_tracking_reset') + extract_function(camera, 'camera_convert')
SHIM = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "factory_camera_facing.h"
#include "factory_camera_preview.h"
enum {ESP_OK,ESP_ERR_INVALID_ARG,ESP_ERR_NOT_SUPPORTED,ESP_ERR_INVALID_SIZE,
 ESP_CACHE_MSYNC_FLAG_DIR_M2C=8,ESP_CACHE_MSYNC_FLAG_INVALIDATE=16,ESP_CACHE_MSYNC_FLAG_DIR_C2M=32,
 V4L2_PIX_FMT_UYVY=3,ROUTE_CAMERA=2,CONFIRM_NONE=0,NOTICE_INFO=0};
typedef int esp_err_t,notice_t;
#define TAG "test"
#define CAMERA_BYTES (FACTORY_CAMERA_WIDTH*FACTORY_CAMERA_HEIGHT*2)
#define ESP_RETURN_ON_FALSE(c,e,...) do{if(!(c))return (e);}while(0)
#define ESP_RETURN_ON_ERROR(c,...) do{int e=(c);if(e)return e;}while(0)
typedef struct {const uint8_t *data;size_t size;uint32_t width,height,bytes_per_line,pixel_format;} mosaico_camera_frame_t;
typedef struct {unsigned pattern;} factory_camera_probe_t;
typedef struct {factory_activity_state_t activity;struct{bool busy;}idea;bool eeprom_busy;} factory_snapshot_t;
struct app_factory {unsigned camera_facing_seen,route,confirm;bool vibe_pending;uint64_t toast_until_ms;};
static unsigned notices,resets,processed;static const char *message;
static void toast(struct app_factory *app,notice_t level,const char *copy){assert(app&&level==NOTICE_INFO);++notices;message=copy;}
static struct {factory_snapshot_t state;bool camera_flip,camera_front,camera_preview_mirrored,camera_check_first_frame;factory_camera_probe_t camera_probe;} factory_hw_backend;
static void *camera_vision;
static struct {unsigned samples;} camera_motion;
static void factory_hw_state_lock(void){}
static void factory_hw_state_unlock(void){}
static void factory_vision_reset(void *vision){assert(vision==camera_vision);++resets;}
static int esp_cache_msync(void *p,size_t n,unsigned flags){assert(p&&n&&flags);return 0;}
static void camera_vision_apply(uint16_t *pixels){assert(pixels);++processed;}
static void camera_check_heap(const char *where){assert(where);}
static unsigned xTaskGetTickCount(void){return 0;}
#define portTICK_PERIOD_MS 1
static void factory_camera_probe_observe(factory_camera_probe_t *p,const void *raw,size_t raw_n,const void *rgb,size_t rgb_n,unsigned time){(void)p;(void)raw;(void)raw_n;(void)rgb;(void)rgb_n;(void)time;}
'''
TEST = r'''
int main(void){
 static uint8_t raw[640*480*2];static uint16_t rear[448*320],front[448*320],actual[448*320];
 for(unsigned y=0;y<480;++y)for(unsigned x=0;x<640;x+=2){unsigned i=(y*640+x)*2;
  raw[i]=128;raw[i+1]=(uint8_t)(16+y%180);raw[i+2]=128;raw[i+3]=(uint8_t)(16+(x+y)%180);}
 mosaico_camera_frame_t frame={raw,sizeof(raw),640,480,1280,V4L2_PIX_FMT_UYVY};
 factory_activity_state_t *a=&factory_hw_backend.state.activity;a->magnetic_ready=true;a->magnetic_difference_ut[2]=230;
 assert(camera_convert(&frame,rear)==ESP_OK&&!resets);
 a->magnetic_difference_ut[2]=370;camera_motion.samples=9;
 assert(camera_convert(&frame,front)==ESP_OK&&resets==1&&!camera_motion.samples);
 for(unsigned y=0;y<320;++y)for(unsigned x=0;x<448;++x)assert(front[y*448+x]==rear[y*448+447-x]);
 assert(memcmp(front,rear,sizeof(front)));
 a->magnetic_ready=false;assert(camera_convert(&frame,actual)==ESP_OK&&resets==1&&!memcmp(actual,front,sizeof(front)));
 a->magnetic_ready=true;a->magnetic_difference_ut[2]=300;
 assert(camera_convert(&frame,actual)==ESP_OK&&resets==1&&!memcmp(actual,front,sizeof(front)));
 a->magnetic_difference_ut[2]=370;factory_hw_backend.camera_flip=true;
 assert(camera_convert(&frame,actual)==ESP_OK&&resets==2&&!memcmp(actual,rear,sizeof(rear)));
 factory_hw_backend.camera_flip=false;a->magnetic_difference_ut[2]=230;
 assert(camera_convert(&frame,actual)==ESP_OK&&!memcmp(actual,rear,sizeof(rear)));
 frame.size--;assert(camera_convert(&frame,actual)==ESP_ERR_INVALID_SIZE);
 struct app_factory ui={.route=ROUTE_CAMERA};factory_snapshot_t s={0};s.activity.magnetic_ready=true;s.activity.magnetic_difference_ut[2]=230;
 camera_fold_notice(&ui,&s,1000);assert(!notices);
 s.activity.magnetic_difference_ut[2]=370;camera_fold_notice(&ui,&s,1100);
 assert(notices==1&&!strcmp(message,"已切换为前置相机")&&ui.toast_until_ms==2600&&ui.route==ROUTE_CAMERA);
 camera_fold_notice(&ui,&s,1200);assert(notices==1&&ui.toast_until_ms==2600);
 s.activity.magnetic_ready=false;camera_fold_notice(&ui,&s,1300);assert(notices==1);
 s.activity.magnetic_ready=true;s.activity.magnetic_difference_ut[2]=230;camera_fold_notice(&ui,&s,1400);
 assert(notices==2&&!strcmp(message,"已切换为后置相机")&&ui.toast_until_ms==2900);
 ui.route=8;s.activity.magnetic_difference_ut[2]=370;camera_fold_notice(&ui,&s,1500);
 ui.route=ROUTE_CAMERA;camera_fold_notice(&ui,&s,1600);assert(notices==2);
 ui.confirm=1;s.activity.magnetic_difference_ut[2]=230;camera_fold_notice(&ui,&s,1700);
 ui.confirm=0;camera_fold_notice(&ui,&s,1800);assert(notices==2);
 s.idea.busy=true;s.activity.magnetic_difference_ut[2]=370;camera_fold_notice(&ui,&s,1900);
 s.idea.busy=false;camera_fold_notice(&ui,&s,2000);assert(notices==2);
 assert(processed==6);
 puts("PASS real front/rear conversion pixels, unknown retention, manual mirror, motion reset and 1500ms non-modal notifications");
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-orientation-') as directory:
    work=Path(directory);code=work/'test.c';exe=work/'test'
    for negative in ([False,True] if controls_enabled() else [False]):
        body=conversion.replace('FACTORY_CAMERA_HEIGHT, flip)', 'FACTORY_CAMERA_HEIGHT, false)') if negative else conversion
        assert not negative or body!=conversion
        code.write_text(SHIM+production+body+TEST)
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
            '-I'+str(ROOT/'components/app_factory'),'-I'+str(ROOT/'components/mosaico_activity/include'),
            '-I'+str(ROOT/'components/mosaico_vision/include'),str(code),
            str(ROOT/'components/mosaico_vision/factory_camera_preview.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=10)
        assert (result.returncode!=0)==negative,result.stderr
        print('PASS negative control rejects missing automatic front mirror' if negative else result.stdout.strip())

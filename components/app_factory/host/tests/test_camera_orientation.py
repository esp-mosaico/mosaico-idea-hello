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
typedef struct {factory_activity_state_t activity;uint8_t camera_facing;struct{bool busy;}idea;bool eeprom_busy;} factory_snapshot_t;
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
 factory_snapshot_t *st=&factory_hw_backend.state;st->camera_facing=FACTORY_CAMERA_FACING_REAR;
 assert(camera_convert(&frame,rear)==ESP_OK&&!resets);
 st->camera_facing=FACTORY_CAMERA_FACING_FRONT;camera_motion.samples=9;
 assert(camera_convert(&frame,front)==ESP_OK&&resets==1&&!camera_motion.samples);
 for(unsigned y=0;y<320;++y)for(unsigned x=0;x<448;++x)assert(front[y*448+x]==rear[y*448+447-x]);
 assert(memcmp(front,rear,sizeof(front)));
 st->camera_facing=FACTORY_CAMERA_FACING_UNKNOWN;assert(camera_convert(&frame,actual)==ESP_OK&&resets==1&&!memcmp(actual,front,sizeof(front)));
 st->camera_facing=FACTORY_CAMERA_FACING_FRONT;factory_hw_backend.camera_flip=true;
 assert(camera_convert(&frame,actual)==ESP_OK&&resets==2&&!memcmp(actual,rear,sizeof(rear)));
 factory_hw_backend.camera_flip=false;st->camera_facing=FACTORY_CAMERA_FACING_REAR;
 assert(camera_convert(&frame,actual)==ESP_OK&&!memcmp(actual,rear,sizeof(rear)));
 frame.size--;assert(camera_convert(&frame,actual)==ESP_ERR_INVALID_SIZE);
 struct app_factory ui={.route=ROUTE_CAMERA};factory_snapshot_t s={0};s.camera_facing=FACTORY_CAMERA_FACING_REAR;
 camera_fold_notice(&ui,&s,1000);assert(!notices);
 s.camera_facing=FACTORY_CAMERA_FACING_FRONT;camera_fold_notice(&ui,&s,1100);
 assert(notices==1&&!strcmp(message,"已切换为前置相机")&&ui.toast_until_ms==2600&&ui.route==ROUTE_CAMERA);
 camera_fold_notice(&ui,&s,1200);assert(notices==1&&ui.toast_until_ms==2600);
 s.camera_facing=FACTORY_CAMERA_FACING_UNKNOWN;camera_fold_notice(&ui,&s,1300);assert(notices==1);
 s.camera_facing=FACTORY_CAMERA_FACING_REAR;camera_fold_notice(&ui,&s,1400);
 assert(notices==2&&!strcmp(message,"已切换为后置相机")&&ui.toast_until_ms==2900);
 ui.route=8;s.camera_facing=FACTORY_CAMERA_FACING_FRONT;camera_fold_notice(&ui,&s,1500);
 ui.route=ROUTE_CAMERA;camera_fold_notice(&ui,&s,1600);assert(notices==2);
 ui.confirm=1;s.camera_facing=FACTORY_CAMERA_FACING_REAR;camera_fold_notice(&ui,&s,1700);
 ui.confirm=0;camera_fold_notice(&ui,&s,1800);assert(notices==2);
 s.idea.busy=true;s.camera_facing=FACTORY_CAMERA_FACING_FRONT;camera_fold_notice(&ui,&s,1900);
 s.idea.busy=false;camera_fold_notice(&ui,&s,2000);assert(notices==2);
 assert(processed==5);
 /* Decoupled facing filter: fast initial lock under drift and Y overflow. */
 factory_camera_facing_filter_t f={0};
 int32_t ut[2][3]={{-296,64,72},{-864,-32768,571}}; /* metric=607, Y overflow on sensor 1 */
 assert(factory_camera_facing_update(&f,true,47,ut,0)==FACTORY_CAMERA_FACING_UNKNOWN);
 ut[0][2]=51;ut[1][2]=562; /* metric=605 */
 assert(factory_camera_facing_update(&f,true,47,ut,128)==FACTORY_CAMERA_FACING_FRONT);
 ut[0][2]=180;ut[1][2]=600;assert(factory_camera_facing_update(&f,true,47,ut,256)==FACTORY_CAMERA_FACING_FRONT);
 /* Single- and double-sample rear spikes are rejected by median-of-3 + 2-sample streak. */
 ut[1][2]=280;assert(factory_camera_facing_update(&f,true,47,ut,384)==FACTORY_CAMERA_FACING_FRONT);
 ut[1][2]=280;assert(factory_camera_facing_update(&f,true,47,ut,512)==FACTORY_CAMERA_FACING_FRONT);
 ut[1][2]=600;assert(factory_camera_facing_update(&f,true,47,ut,640)==FACTORY_CAMERA_FACING_FRONT);
 /* Deadband (461..499) keeps current facing instead of flashing unknown. */
 ut[1][2]=480;
 for(unsigned i=0;i<5;++i)assert(factory_camera_facing_update(&f,true,47,ut,768+i*128U)==FACTORY_CAMERA_FACING_FRONT);
 /* Small step out of deadband (480 -> 440, <80 uT) switches to rear without freezing. */
 ut[1][2]=440;assert(factory_camera_facing_update(&f,true,47,ut,1500)==FACTORY_CAMERA_FACING_FRONT);
 assert(factory_camera_facing_update(&f,true,47,ut,1628)==FACTORY_CAMERA_FACING_FRONT);
 assert(factory_camera_facing_update(&f,true,47,ut,1756)==FACTORY_CAMERA_FACING_REAR);
 /* Slow ramp across deadband to front switches cleanly without flashing unknown. */
 ut[1][2]=485;assert(factory_camera_facing_update(&f,true,47,ut,1884)==FACTORY_CAMERA_FACING_REAR);
 ut[1][2]=490;assert(factory_camera_facing_update(&f,true,47,ut,2012)==FACTORY_CAMERA_FACING_REAR);
 ut[1][2]=515;assert(factory_camera_facing_update(&f,true,47,ut,2140)==FACTORY_CAMERA_FACING_REAR);
 ut[1][2]=535;assert(factory_camera_facing_update(&f,true,47,ut,2268)==FACTORY_CAMERA_FACING_REAR);
 ut[1][2]=550;assert(factory_camera_facing_update(&f,true,47,ut,2396)==FACTORY_CAMERA_FACING_FRONT);
 /* Transient missing left Z sample (<2500 ms) retains facing; sustained loss clears it. */
 assert(factory_camera_facing_update(&f,true,15,ut,3000)==FACTORY_CAMERA_FACING_FRONT);
 assert(factory_camera_facing_update(&f,true,15,ut,4895)==FACTORY_CAMERA_FACING_FRONT);
 assert(factory_camera_facing_update(&f,true,15,ut,4896)==FACTORY_CAMERA_FACING_UNKNOWN);
 /* Deadband on startup stays unknown until 2 confirmed samples cross threshold, including clock wrap. */
 factory_camera_facing_reset(&f);
 ut[1][2]=480;assert(factory_camera_facing_update(&f,true,47,ut,UINT32_MAX-200U)==FACTORY_CAMERA_FACING_UNKNOWN);
 ut[1][2]=520;assert(factory_camera_facing_update(&f,true,47,ut,UINT32_MAX-100U)==FACTORY_CAMERA_FACING_UNKNOWN);
 ut[1][2]=530;assert(factory_camera_facing_update(&f,true,47,ut,50U)==FACTORY_CAMERA_FACING_FRONT);
 /* Gap >1500 ms and <2500 ms drops stale window while retaining facing until 2 new samples confirm flip. */
 ut[1][2]=400;assert(factory_camera_facing_update(&f,true,47,ut,2000U)==FACTORY_CAMERA_FACING_FRONT);
 assert(factory_camera_facing_update(&f,true,47,ut,2128U)==FACTORY_CAMERA_FACING_REAR);
 /* Elevated right-sensor stray field, cross-board calibration, docked-magnet clamp, and s0z fallback. */
 const struct { uint8_t axes; int32_t s0a, s1a, s0b, s1b, med; unsigned want; } cases[] = {
  {47, 316, 649, 316, 649, 604, FACTORY_CAMERA_FACING_FRONT},   /* elevated right field (old dz=333) */
  {47, 360, 665, 360, 665, 605, FACTORY_CAMERA_FACING_FRONT},   /* previously stuck (old dz=305) */
  {47, 273, 309, 305, 330, 283, FACTORY_CAMERA_FACING_REAR},    /* rear under elevated right field */
  {47, 168, 398, 168, 398, 402, FACTORY_CAMERA_FACING_REAR},    /* reference board rear */
  {47, 198, 566, 198, 566, 560, FACTORY_CAMERA_FACING_FRONT},   /* reference board front (low) */
  {47, 198, 593, 198, 593, 587, FACTORY_CAMERA_FACING_FRONT},   /* reference board front (high) */
  {47, 1500, 566, 1500, 566, 506, FACTORY_CAMERA_FACING_FRONT}, /* docked +right magnet clamped at +60 */
  {47, -1500, 398, -1500, 398, 458, FACTORY_CAMERA_FACING_REAR},/* docked -right magnet clamped at -60 */
  {43, 1500, 562, 1500, 562, 562, FACTORY_CAMERA_FACING_FRONT}, /* s0z bit cleared -> s1z fallback */
  {47, -32768, 398, -32768, 398, 398, FACTORY_CAMERA_FACING_REAR},/* s0z overflow -> s1z fallback */
 };
 for(size_t i=0;i<sizeof(cases)/sizeof(cases[0]);++i){
  factory_camera_facing_reset(&f);
  ut[0][2]=cases[i].s0a;ut[1][2]=cases[i].s1a;
  assert(factory_camera_facing_update(&f,true,cases[i].axes,ut,100U)==FACTORY_CAMERA_FACING_UNKNOWN);
  ut[0][2]=cases[i].s0b;ut[1][2]=cases[i].s1b;
  assert(factory_camera_facing_update(&f,true,cases[i].axes,ut,200U)==cases[i].want&&f.median_z_ut==cases[i].med);
 }
 /* Detaching camera resets immediately. */
 assert(factory_camera_facing_update(&f,false,47,ut,2200U)==FACTORY_CAMERA_FACING_UNKNOWN);
 puts("PASS real front/rear conversion pixels, facing filter hysteresis/hold, manual mirror, motion reset and 1500ms non-modal notifications");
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

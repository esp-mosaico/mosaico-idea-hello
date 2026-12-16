#!/usr/bin/env python3
"""Compare retained camera/status bindings with uncached production updates."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

from _support import controls_enabled, extract_function

source = (Path(__file__).resolve().parents[2] / 'app_factory.c').read_text()
production = '\n'.join(extract_function(source, name) for name in (
    'module_view', 'camera_facing', 'camera_view_key', 'render_camera', 'render_status'))
definitions = '\n'.join('#define ' + name + ' ' + str(i + 1)
    for i, name in enumerate(sorted(set(re.findall(r'GSP_FACTORY_\w+', production)))))
SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "factory_camera_facing.h"
enum {FACTORY_MODULE_MISSING,FACTORY_MODULE_RECOGNIZING,FACTORY_MODULE_READY,FACTORY_MODULE_ERROR};
typedef int factory_module_state_t;
typedef enum {MODULE_VIEW_LOADING,MODULE_VIEW_READY,MODULE_VIEW_MISSING,MODULE_VIEW_ERROR} module_view_t;
enum {FACTORY_VISION_PREVIEW,FACTORY_VISION_MOTION,FACTORY_VISION_COLOR};
enum {FACTORY_VISION_RED,FACTORY_VISION_GREEN,FACTORY_VISION_BLUE};
enum {FACTORY_VISION_READY,FACTORY_VISION_LEARNING,FACTORY_VISION_SCENE_CHANGED,FACTORY_VISION_UNAVAILABLE};
enum {ROUTE_HOME,ROUTE_CAMERA,ROUTE_WELCOME};
typedef struct {int status;uint8_t count;uint16_t boxes[16];} factory_vision_result_t;
typedef struct {struct {bool eco;} preferences;bool usb_known,usb_connected;} factory_system_state_t;
typedef struct {
 bool camera_available,camera_wrong_slot,camera_flash;
 int camera_error,camera_module,camera_mode,camera_color;
 factory_vision_result_t camera_detection;
 factory_activity_state_t activity;
 uint8_t camera_facing;
 factory_system_state_t system;
 struct {bool saved;} idea;
 uint32_t hardware_polls,camera_detection_us;int16_t accel_mg[3];
} factory_snapshot_t;
struct app_factory {
 factory_snapshot_t snapshot;unsigned language,route,api_errors;
 bool camera_view_valid,status_view_valid;uint64_t camera_view_key;uint8_t status_view_key;
 char text[640],labels[64][192];bool visible[64];unsigned writes,fail_next;
};
static bool cache_enabled;
#define FACTORY_CAMERA_UI_CACHE_ENABLED cache_enabled
static bool fail(struct app_factory *app){
 ++app->writes;if(app->fail_next){app->fail_next=0;++app->api_errors;return true;}return false;
}
static void visible(struct app_factory *app,unsigned bind,bool show){assert(bind<64);if(!fail(app))app->visible[bind]=show;}
static void text(struct app_factory *app,unsigned bind,const char *copy){
 assert(bind<64);if(!fail(app))snprintf(app->labels[bind],sizeof(app->labels[bind]),"%u:%s",app->language,copy);
}
static const char *factory_locale_text(unsigned language,const char *copy){return language?"%u targets":copy;}
'''
TEST = r'''
static void update(struct app_factory *app,bool cached){cache_enabled=cached;render_camera(app);render_status(app);}
static void equal(const struct app_factory *a,const struct app_factory *b){
 assert(!memcmp(a->labels,b->labels,sizeof(a->labels))&&!memcmp(a->visible,b->visible,sizeof(a->visible)));
}
int main(void){
 struct app_factory a={0},b={0};
 a.snapshot.camera_facing=0;assert(!camera_facing(&a.snapshot));
 update(&a,false);assert(!strcmp(a.labels[GSP_FACTORY_BIND_CAMERA_FACING],"0:识别中"));
 a.snapshot.camera_facing=1;assert(camera_facing(&a.snapshot)==1);
 update(&a,false);assert(!strcmp(a.labels[GSP_FACTORY_BIND_CAMERA_FACING],"0:前置"));
 a.snapshot.camera_facing=2;assert(camera_facing(&a.snapshot)==2);
 update(&a,false);assert(!strcmp(a.labels[GSP_FACTORY_BIND_CAMERA_FACING],"0:后置"));
 memset(&a,0,sizeof(a));assert(!camera_facing(&a.snapshot));
 a.snapshot.camera_mode=FACTORY_VISION_COLOR;a.snapshot.camera_detection.count=2;
 for(unsigned i=0;i<1000;i++){
  unsigned before=b.writes;
  if(i%9==0){
   ++a.snapshot.hardware_polls;a.snapshot.camera_detection_us+=37;++a.snapshot.accel_mg[0];
   ++a.snapshot.camera_detection.boxes[0];
  }else{
   switch(i%16){
    case 0:a.snapshot.camera_available^=1;break;
    case 1:a.snapshot.camera_wrong_slot^=1;break;
    case 2:a.snapshot.camera_flash^=1;break;
    case 3:a.snapshot.camera_error=(a.snapshot.camera_error+1)%3;break;
    case 4:a.snapshot.camera_module=(a.snapshot.camera_module+1)%4;break;
    case 5:a.snapshot.camera_mode=(a.snapshot.camera_mode+1)%3;break;
    case 6:a.snapshot.camera_color=(a.snapshot.camera_color+1)%3;break;
    case 7:a.snapshot.camera_detection.status=(a.snapshot.camera_detection.status+1)%4;break;
    case 8:a.snapshot.camera_detection.count=(a.snapshot.camera_detection.count+1)%5;break;
    case 9:a.language^=1;break;
    case 10:a.snapshot.system.preferences.eco^=1;break;
    case 11:a.snapshot.system.usb_known^=1;break;
    case 12:a.snapshot.system.usb_connected^=1;break;
    case 13:a.snapshot.idea.saved^=1;break;
    case 14:a.snapshot.activity.magnetic_ready^=1;break;
    case 15:a.snapshot.camera_facing=(uint8_t)(i%3);break;
   }
   a.route=i/19%3;
  }
  b.snapshot=a.snapshot;b.language=a.language;b.route=a.route;
  update(&a,false);update(&b,true);equal(&a,&b);
  if(i&&i%9==0)assert(b.writes==before);
 }
 /* Localization may rewrite hidden-page defaults; invalidation repaints them. */
 memset(a.labels,0,sizeof(a.labels));memset(b.labels,0,sizeof(b.labels));
 a.camera_view_valid=a.status_view_valid=b.camera_view_valid=b.status_view_valid=false;
 update(&a,false);update(&b,true);equal(&a,&b);
 /* A partial setter failure must leave the view eligible for retry. */
 b.camera_view_valid=false;b.fail_next=1;update(&b,true);assert(!b.camera_view_valid&&b.api_errors==1);
 update(&b,true);assert(b.camera_view_valid);equal(&a,&b);
 assert(b.writes<a.writes);
 puts("PASS retained camera/status bindings equal uncached updates across 1000 states; telemetry stays quiet, UI changes and failed setters repaint");
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-view-') as temporary:
    root=Path(temporary);test=root/'view.c';binary=root/'view'
    llvm=Path('/opt/homebrew/opt/llvm/bin/clang')
    compiler=os.environ.get('CC') or (str(llvm) if llvm.exists() else 'cc')
    sdk_flags=['-isysroot',subprocess.check_output(['xcrun','--show-sdk-path'],text=True).strip()] if os.uname().sysname=='Darwin' else []
    for negative in ([False,True] if controls_enabled() else [False]):
        body=production.replace('(uint64_t)s->camera_color << 12','(uint64_t)0 << 12') if negative else production
        if negative:
            assert body!=production
        test.write_text(SHIM+'\n'+definitions+'\n'+body+'\n'+TEST)
        subprocess.run([compiler,*sdk_flags,'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        '-I'+str(Path(__file__).resolve().parents[2]),
                        '-I'+str(Path(__file__).resolve().parents[4]/'components/mosaico_activity/include'),
                        '-fsanitize=address,undefined',str(test),'-o',str(binary)],check=True)
        result=subprocess.run([str(binary)],capture_output=True,text=True)
        assert (result.returncode!=0)==negative,result.stderr
        if not negative:
            print(result.stdout.strip())
        else:
            print('PASS negative control rejects a cache that ignores selected color')

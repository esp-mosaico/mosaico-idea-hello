#!/usr/bin/env python3
"""Keep a known interaction board's layout stable during input startup."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
from _support import cases, extract_function

source = (Path(__file__).resolve().parents[2] / 'app_factory.c').read_text()
production = '\n'.join(extract_function(source, name) for name in (
    'module_view', 'module_action_ready', 'update_interact_guide', 'render_interact'))
definitions = '\n'.join('#define ' + name + ' ' + str(index + 1)
    for index, name in enumerate(sorted(set(re.findall(r'GSP_FACTORY_\w+', production)))))

SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum {FACTORY_MODULE_MISSING,FACTORY_MODULE_RECOGNIZING,FACTORY_MODULE_READY,FACTORY_MODULE_ERROR};
typedef int factory_module_state_t;
typedef enum {MODULE_VIEW_LOADING,MODULE_VIEW_READY,MODULE_VIEW_MISSING,MODULE_VIEW_ERROR} module_view_t;
enum {ROUTE_CAMERA,ROUTE_INTERACT,ROUTE_OTHER};
enum {FACTORY_INTERACT_TOUCH,FACTORY_INTERACT_KEY};
enum {INTERACT_GUIDE_LED,INTERACT_GUIDE_TOUCH,INTERACT_GUIDE_DONE};
typedef struct {
 bool key_l,key_r,pir;unsigned leds,light;
 struct {unsigned source[2];} input;char ir_status[16];
} factory_interact_state_t;
typedef struct {factory_interact_state_t interact;bool interact_available,camera_available;int interact_module,interact_error;} factory_snapshot_t;
struct app_factory {
 factory_snapshot_t snapshot;unsigned guide_step,guide_touch_armed,guide_led_mask,guide_led_expected,language,route;
 bool guide_led_pending;uint64_t ir_until_ms;char text[640],labels[128][192];bool visible[128];int32_t scalar[128];
};
static void visible(struct app_factory *app,unsigned bind,bool value){assert(bind<128);app->visible[bind]=value;}
static void text(struct app_factory *app,unsigned bind,const char *value){assert(bind<128);snprintf(app->labels[bind],192,"%s",value);}
static void scalar(struct app_factory *app,unsigned bind,unsigned property,int32_t value){(void)property;assert(bind<128);app->scalar[bind]=value;}
static const char *factory_locale_text(unsigned language,const char *value){(void)language;return value;}
static uint64_t factory_motion_now_ms(void){return 100;}
'''

TEST = r'''
#define IS_VISIBLE(bind,value) assert(app.visible[bind]==(value))
#define IS_TEXT(bind,value) assert(!strcmp(app.labels[bind],value))
static void pending(struct app_factory *a){
 struct app_factory app=*a;
 IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_CONTENT,true);IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_MISSING,false);
 IS_VISIBLE(GSP_FACTORY_BIND_KEY_L_ACTIVE,false);IS_VISIBLE(GSP_FACTORY_BIND_KEY_R_ACTIVE,false);
 IS_VISIBLE(GSP_FACTORY_BIND_KEY_L_IDLE,true);IS_VISIBLE(GSP_FACTORY_BIND_KEY_R_IDLE,true);
 IS_VISIBLE(GSP_FACTORY_BIND_PIR_ACTIVE,false);IS_VISIBLE(GSP_FACTORY_BIND_PIR_IDLE,true);
 IS_VISIBLE(GSP_FACTORY_BIND_LED_0,false);IS_VISIBLE(GSP_FACTORY_BIND_LED_5,false);
 IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_GUIDE_COMPLETE,false);
 IS_TEXT(GSP_FACTORY_BIND_INTERACT_GUIDE_COPY,"正在连接交互模块…");
 IS_TEXT(GSP_FACTORY_BIND_INTERACT_GUIDE_BADGE,"…");IS_TEXT(GSP_FACTORY_BIND_INTERACT_GUIDE_COUNT,"");
 IS_TEXT(GSP_FACTORY_BIND_KEY_L,"--");IS_TEXT(GSP_FACTORY_BIND_KEY_R,"--");
 IS_TEXT(GSP_FACTORY_BIND_LIGHT,"--%");IS_TEXT(GSP_FACTORY_BIND_PIR,"--");
 IS_TEXT(GSP_FACTORY_BIND_IR_STATUS,"发送红外");assert(!app.guide_led_pending);
}
int main(void){
 assert(module_view(FACTORY_MODULE_MISSING,false,0,false)==MODULE_VIEW_MISSING);
 assert(module_view(FACTORY_MODULE_RECOGNIZING,false,0,false)==MODULE_VIEW_LOADING);
 assert(module_view(FACTORY_MODULE_READY,false,0,false)==MODULE_VIEW_LOADING);
 assert(module_view(FACTORY_MODULE_READY,false,0x107,false)==MODULE_VIEW_ERROR);
 assert(module_view(FACTORY_MODULE_ERROR,false,0,false)==MODULE_VIEW_ERROR);
 assert(module_view(FACTORY_MODULE_READY,true,0x107,false)==MODULE_VIEW_READY);
 assert(module_view(FACTORY_MODULE_READY,true,0,true)==MODULE_VIEW_ERROR);
 struct app_factory app={0};app.snapshot.interact_module=FACTORY_MODULE_READY;
 const unsigned camera_actions[]={GSP_FACTORY_ACT_ID_CAMERA_DETECTION_EXIT,GSP_FACTORY_ACT_ID_CAMERA_MODE_MOTION,
  GSP_FACTORY_ACT_ID_CAMERA_COLOR_RED,GSP_FACTORY_ACT_ID_CAMERA_COLOR_GREEN,GSP_FACTORY_ACT_ID_CAMERA_COLOR_BLUE,
  GSP_FACTORY_ACT_ID_CAMERA_FLIP,GSP_FACTORY_ACT_ID_CAMERA_TOOLS_FLASH,GSP_FACTORY_ACT_ID_CAMERA_FLASH,GSP_FACTORY_ACT_ID_CAMERA_CAPTURE};
 const unsigned interact_actions[]={GSP_FACTORY_ACT_ID_LED_0,GSP_FACTORY_ACT_ID_LED_1,GSP_FACTORY_ACT_ID_LED_2,
  GSP_FACTORY_ACT_ID_LED_3,GSP_FACTORY_ACT_ID_LED_4,GSP_FACTORY_ACT_ID_LED_5,GSP_FACTORY_ACT_ID_IR_SEND};
 for(unsigned route=0;route<3;++route)for(unsigned ready=0;ready<2;++ready){
  app.route=route;app.snapshot.camera_available=app.snapshot.interact_available=ready;
  for(unsigned i=0;i<sizeof(camera_actions)/sizeof(*camera_actions);++i)
   assert(module_action_ready(&app,camera_actions[i])==(route==ROUTE_CAMERA&&ready));
  for(unsigned i=0;i<sizeof(interact_actions)/sizeof(*interact_actions);++i)
   assert(module_action_ready(&app,interact_actions[i])==(route==ROUTE_INTERACT&&ready));
  assert(module_action_ready(&app,UINT32_MAX));
 }
 app.snapshot.interact_available=false;
 app.snapshot.interact.key_l=app.snapshot.interact.key_r=app.snapshot.interact.pir=true;
 app.snapshot.interact.leds=63;app.snapshot.interact.light=201;
 app.snapshot.interact.input.source[0]=FACTORY_INTERACT_KEY;
 app.guide_step=INTERACT_GUIDE_DONE;app.guide_led_pending=true;
 app.ir_until_ms=200;strcpy(app.snapshot.interact.ir_status,"SENT");
 render_interact(&app);pending(&app);
 app.snapshot.interact_available=true;render_interact(&app);
 IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_CONTENT,true);IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_MISSING,false);
 IS_VISIBLE(GSP_FACTORY_BIND_KEY_L_ACTIVE,true);IS_VISIBLE(GSP_FACTORY_BIND_KEY_R_ACTIVE,true);
 IS_VISIBLE(GSP_FACTORY_BIND_PIR_ACTIVE,true);IS_VISIBLE(GSP_FACTORY_BIND_LED_5,true);
 IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_GUIDE_COMPLETE,true);
 IS_TEXT(GSP_FACTORY_BIND_INTERACT_GUIDE_COPY,"体验完成，继续探索");
 IS_TEXT(GSP_FACTORY_BIND_INTERACT_GUIDE_BADGE,"2");IS_TEXT(GSP_FACTORY_BIND_INTERACT_GUIDE_COUNT,"2 / 2");
 IS_TEXT(GSP_FACTORY_BIND_KEY_L_TITLE,"左侧按键");IS_TEXT(GSP_FACTORY_BIND_KEY_R_TITLE,"右侧触摸");
 IS_TEXT(GSP_FACTORY_BIND_LIGHT,"100%");IS_TEXT(GSP_FACTORY_BIND_PIR,"暂无移动");
 IS_TEXT(GSP_FACTORY_BIND_IR_STATUS,"已发送");
 app.snapshot.interact_available=false;render_interact(&app);pending(&app);
 for(unsigned module=0;module<4;++module){
  if(module==FACTORY_MODULE_READY||module==FACTORY_MODULE_RECOGNIZING)continue;
  app.snapshot.interact_module=module;app.guide_led_pending=true;render_interact(&app);
  IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_CONTENT,false);IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_MISSING,true);
  assert(!app.guide_led_pending);
 }
 app.snapshot.interact_module=FACTORY_MODULE_READY;app.snapshot.interact_error=0x107;render_interact(&app);
 IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_CONTENT,false);IS_VISIBLE(GSP_FACTORY_BIND_INTERACT_MISSING,true);
 IS_TEXT(GSP_FACTORY_BIND_INTERACT_WAITING,"连接失败，请重新插入模块");
 app.snapshot.interact_error=0;render_interact(&app);pending(&app);
 return 0;
}
'''

assert production.count('return MODULE_VIEW_LOADING;') == 1
controls = ((production.replace('return MODULE_VIEW_LOADING;', 'return MODULE_VIEW_MISSING;'), True),
            (production.replace('available && (s->interact.leds', '(s->interact.leds'), True),
            (production.replace('return app->route == ROUTE_CAMERA && app->snapshot.camera_available;',
                                'return app->route == ROUTE_CAMERA;'), True))
with tempfile.TemporaryDirectory(prefix='factory-interact-view-') as directory:
    work = Path(directory)
    llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
    compiler = os.environ.get('CC') or (str(llvm) if llvm.exists() else 'cc')
    sdk_flags = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] \
        if os.name == 'posix' and os.uname().sysname == 'Darwin' else []
    for body, negative in cases((production, False), controls=controls):
        test = work / 'view.c'
        test.write_text(SHIM + '\n' + definitions + '\n' + body + TEST)
        binary = work / 'view'
        subprocess.run([compiler, *sdk_flags, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', str(test), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], capture_output=True)
        assert bool(result.returncode) == negative, result.stderr.decode()
print('Interaction view: PASS (stable startup layout, neutral pending values, readiness recovery and missing/error views)')

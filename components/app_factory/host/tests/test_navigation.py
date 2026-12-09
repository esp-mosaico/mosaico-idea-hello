#!/usr/bin/env python3
"""Exercise the actual page commit without a full-screen brightness pulse."""
from pathlib import Path
import os
import subprocess
import tempfile
from _support import cases, extract_function

root = Path(__file__).resolve().parents[2]
source = (root / 'app_factory.c').read_text()
activate = extract_function(source, 'activate_route')

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
typedef int gsp_component_key_t;
typedef int route_t;
enum {ROUTE_COUNT=16,GSP_FACTORY_OBJ_KEY_PAGE_COVER=50,
      GSP_FACTORY_PROP_KEY_VISIBLE=1,GSP_FACTORY_PROP_KEY_OPACITY=2,
      GSP_VALUE_BOOL=1,GSP_VALUE_I32=2};
typedef struct {int type;union {bool boolean;int32_t i32;} data;} gsp_value_t;
typedef struct {int component,property;gsp_value_t value;} gsp_component_property_update_t;
struct app_factory {void *ui;route_t route;};
static const int page_keys[ROUTE_COUNT]={100,101,102,103,104,105,106,107,108,109,110,111,112,113,114,115};
static bool visible[ROUTE_COUNT],animation;
static unsigned stopped,batches,scalars;
static int cover;
#define checked(a,result) ((void)(a),assert((result)==0))
static void apply(int component,int property,const gsp_value_t *value){
 assert(stopped==1);
 if(property==GSP_FACTORY_PROP_KEY_VISIBLE){
  assert(component>=100&&component<100+ROUTE_COUNT&&value->type==GSP_VALUE_BOOL);
  visible[component-100]=value->data.boolean;
 }else{
  assert(component==GSP_FACTORY_OBJ_KEY_PAGE_COVER&&property==GSP_FACTORY_PROP_KEY_OPACITY&&value->type==GSP_VALUE_I32);
  cover=value->data.i32;
 }
}
static int esp_gsp_component_stop_animation(void *ui,int component,int property){
 assert(ui==(void*)1&&component==GSP_FACTORY_OBJ_KEY_PAGE_COVER&&property==GSP_FACTORY_PROP_KEY_OPACITY);
 assert(!batches&&!scalars);++stopped;animation=false;return 0;
}
static int esp_gsp_component_set_properties(void *ui,const gsp_component_property_update_t *updates,size_t count){
 assert(ui==(void*)1&&count==3);++batches;
 for(size_t i=0;i<count;++i)apply(updates[i].component,updates[i].property,&updates[i].value);
 return 0;
}
static int esp_gsp_component_set_property(void *ui,int component,int property,const gsp_value_t *value){
 assert(ui==(void*)1);++scalars;apply(component,property,value);
 unsigned shown=0;for(unsigned i=0;i<ROUTE_COUNT;++i)shown+=visible[i];
 assert(shown>0);return 0;
}
static void frame(unsigned target){
 /* A locale tween must not darken the newly revealed page on a later tick. */
 if(animation)cover=110;
 assert(cover==0);
 for(unsigned i=0;i<ROUTE_COUNT;++i)assert(visible[i]==(i==target));
}
'''

TEST = r'''
int main(void){
 for(unsigned before=0;before<ROUTE_COUNT;++before)for(unsigned after=0;after<ROUTE_COUNT;++after){
  if(before==after)continue;
  memset(visible,0,sizeof(visible));visible[before]=true;
  stopped=batches=scalars=0;cover=110;animation=true;
  struct app_factory app={.ui=(void*)1,.route=after};
  activate_route(&app,before);
  assert(stopped==1);
#ifdef ESP_PLATFORM
  assert(batches==1&&!scalars);
#else
  assert(!batches&&scalars==3);
#endif
  for(unsigned i=0;i<8;++i)frame(after);
 }
 return 0;
}
'''

stop = '''    checked(app, esp_gsp_component_stop_animation(app->ui, GSP_FACTORY_OBJ_KEY_PAGE_COVER,
                                                 GSP_FACTORY_PROP_KEY_OPACITY));'''
assert activate.count(stop) == 1 and activate.count('.data.i32 = 0') == 1
incoming = '''        {
            .component = page_keys[app->route], .property = GSP_FACTORY_PROP_KEY_VISIBLE,
            .value = {.type = GSP_VALUE_BOOL, .data.boolean = true}
        },
'''
outgoing = '''        {
            .component = page_keys[previous_route], .property = GSP_FACTORY_PROP_KEY_VISIBLE,
            .value = {.type = GSP_VALUE_BOOL, .data.boolean = false}
        },
'''
assert activate.count(incoming + outgoing) == 1
controls = ((activate.replace(stop, ''), True, (0, 1)),
            (activate.replace('.data.i32 = 0', '.data.i32 = 110'), True, (0, 1)),
            (activate.replace(incoming + outgoing, outgoing + incoming), True, (0,)))
with tempfile.TemporaryDirectory(prefix='factory-navigation-') as directory:
    work = Path(directory)
    for body, negative, platforms in cases((activate, False, (0, 1)), controls=controls):
        for platform in platforms:
            test = work / 'test.c'
            test.write_text(STUBS + body + TEST)
            binary = work / 'test'
            subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-function', *(['-DESP_PLATFORM=1'] if platform else []),
                            str(test), '-o', str(binary)], check=True)
            result = subprocess.run([str(binary)], capture_output=True)
            assert bool(result.returncode) == negative, result.stderr.decode()
print('Navigation: PASS (240 route pairs, atomic device activation, no dimming, cancelled locale tween and no empty bridge frames)')

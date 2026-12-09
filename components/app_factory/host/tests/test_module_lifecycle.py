#!/usr/bin/env python3
"""Exercise production module initialization and failure cleanup with BSP fakes."""
import os
import shlex
from pathlib import Path
from _support import read_backend
from _support import component_includes, controls_enabled
import subprocess
import tempfile
from _support import extract_function

COMPONENT = Path(__file__).resolve().parents[2]
source = read_backend()


def function(name):
    return extract_function(source, name)


STUBS = r'''
#include <assert.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "factory_backend.h"
#define FACTORY_CAMERA_FRAME_TIMEOUT_MS 1000U
typedef int esp_err_t;
typedef int gpio_num_t;
typedef void *i2c_master_bus_handle_t;
typedef struct {uint64_t pin_bit_mask;int mode;} gpio_config_t;
typedef void *esp_pm_lock_handle_t;
typedef uint32_t TickType_t;
typedef void *mosaico_interact_handle_t;
typedef void *mosaico_camera_handle_t;
typedef struct {unsigned index;} mosaico_camera_frame_t;
typedef struct {int slot,discovery_timeout_ms,button_mode;} mosaico_interact_config_t;
typedef struct {int slot,discovery_timeout_ms,frame_timeout_ms,width,height,buffer_count;} mosaico_camera_config_t;
typedef struct {bool left_pressed,right_pressed,motion_detected;uint8_t light_level;} mosaico_interact_inputs_t;
typedef struct {uint8_t r,g,b;} mosaico_interact_rgb_t;
typedef struct {uint16_t *pixels;atomic_uint busy;} camera_buffer_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_INVALID_RESPONSE 0x108
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_GSP_ERR_TIMEOUT ESP_ERR_TIMEOUT
#define GPIO_NUM_53 53
#define GPIO_NUM_48 48
#define GPIO_MODE_INPUT_OUTPUT 3
#define BSP_SUBBOARD_SLOT_LEFT 0
#define ESP_PM_CPU_FREQ_MAX 1
#define MOSAICO_MODULE_MGR_SLOT_LEFT 0
#define MOSAICO_MODULE_MGR_SLOT_RIGHT 1
#define MOSAICO_BOARD_TYPE_INTERACT 9
#define MOSAICO_BOARD_TYPE_CAMERA 7
#define MOSAICO_INTERACT_BUTTON_MODE_AUTO 0
#define MOSAICO_INTERACT_BUTTON_MODE_GPIO 1
#define MOSAICO_INTERACT_DEFAULT_CONFIG() ((mosaico_interact_config_t){.discovery_timeout_ms=1500})
#define MOSAICO_CAMERA_DEFAULT_CONFIG() ((mosaico_camera_config_t){.discovery_timeout_ms=1500,.frame_timeout_ms=1000})
#define CAMERA_BUFFERS 2
#define CAMERA_BYTES 128
#define CAMERA_STRIDE 16
#define CAMERA_RETRY_MS 1000
#define CAMERA_STALL_MS 3000
#define PPA_OPERATION_SRM 1
#define GSP_FACTORY_BIND_CAMERA_CANVAS 1
#define MALLOC_CAP_SPIRAM 1
#define MALLOC_CAP_DMA 2
#define MALLOC_CAP_8BIT 4
#define pdMS_TO_TICKS(x) (x)
#define ESP_LOGE(...) ((void)0)
#define ESP_LOGW(...) ((void)0)
#define ESP_RETURN_ON_ERROR(call,tag,...) do {int e=(call);if(e)return e;}while(0)
#define ESP_RETURN_ON_FALSE(ok,error,tag,...) do {if(!(ok))return error;}while(0)
static void factory_hw_camera_vision_close(void) {}
static void camera_check_heap(const char *stage) {(void)stage;}
static struct {int frames;} camera_motion;
static struct {
 factory_snapshot_t state;bool interact_ready,camera_closing,camera_frame_pending,camera_check_first_frame;
 mosaico_interact_handle_t interact;mosaico_camera_handle_t camera;
 esp_pm_lock_handle_t camera_cpu_lock;bool camera_cpu_locked;
 TickType_t interact_retry_at,camera_last_frame,camera_started_at,camera_retry_at,camera_close_retry_at;
 uint32_t camera_frames,camera_received;uint8_t camera_stage;bool camera_port_checked,camera_right_port;
 uint8_t manual_leds;void *ui,*lock;mosaico_camera_frame_t camera_frame;
 camera_buffer_t camera_buffers[CAMERA_BUFFERS];
} factory_hw_backend;
static unsigned now=10000,interact_opens,camera_news,deletes,returns,allocations;
static int close_error,open_error,return_error,delete_error,canvas_error;
static int input_stop_error,input_poll_error;static unsigned interact_closes;
static uint8_t input_pressed=3,led_mask;static unsigned led_writes;static int led_error;
static int pm_create_error,pm_acquire_error,pm_release_error,pm_delete_error,camera_open_error;
static int frame_error,convert_error,push_error;
static bool dvp_halted;static unsigned dvp_resumes,tracking_resets;static int dvp_resume_error;
static unsigned timeout_snapshots;
static int64_t esp_timer_get_time(void){return (int64_t)now*1000;}
static bool factory_camera_dvp_snapshot_timeout(uint32_t ms){assert(ms==now&&factory_hw_backend.camera&&frame_error==ESP_ERR_TIMEOUT);++timeout_snapshots;return true;}
static void factory_camera_dvp_snapshot_signals(bool timeout){assert(!timeout);}
static void factory_camera_sensor_snapshot(bool failed,uint32_t ms){(void)failed;assert(ms==now&&factory_hw_backend.camera);}
static bool factory_camera_dvp_halted(void){return dvp_halted;}
static int factory_camera_dvp_resume_halted(void){assert(factory_hw_backend.camera&&!factory_hw_backend.camera_frame_pending);++dvp_resumes;if(dvp_resume_error)return dvp_resume_error;dvp_halted=false;return ESP_OK;}
static void camera_tracking_reset(void){++tracking_resets;}
static void (*pending_release)(void *);static void *pending_context;
static unsigned pm_handles,pm_held;
static int gpio_error;static unsigned probes,probe_acks,probe_timeout;
static bool shared_bus;static int pin_levels[64];
static int bsp_subboard_map_gpio(int slot,int pin){assert(slot==0);return pin;}
static void *bsp_subboard_get_i2c_bus(void){return (void*)6;}
static void *bsp_i2c_get_handle(void){return shared_bus?(void*)6:(void*)7;}
static int gpio_set_level(int pin,int level){assert(pm_held==1&&(pin==48||pin==53));pin_levels[pin]=level;return 0;}
static int gpio_config(const gpio_config_t *pins){assert(pm_held==1&&pins->mode==3&&pins->pin_bit_mask==((UINT64_C(1)<<53)|(UINT64_C(1)<<48)));return gpio_error;}
static int gpio_get_level(int pin){return pin_levels[pin];}
static void vTaskDelay(unsigned ticks){assert(ticks>=10&&pm_held==1);}
static int i2c_master_probe(void *bus,unsigned addr,int timeout){
 assert(bus==(void*)6&&timeout==25&&pm_held==1&&pin_levels[53]==1&&pin_levels[48]==0);++probes;
 if(probe_timeout==addr)return ESP_ERR_TIMEOUT;
 const unsigned bit=addr==0x21?1:addr==0x30?2:addr==0x3c?4:addr==0x68?8:addr==0x50?16:0;assert(bit);
 return probe_acks&bit?0:ESP_ERR_NOT_FOUND;
}
static int esp_pm_lock_create(int type,int arg,const char *name,void **out){
 assert(type==ESP_PM_CPU_FREQ_MAX&&arg==0&&!strcmp(name,"factory_camera"));
 if(pm_create_error)return pm_create_error;
 ++pm_handles;*out=(void*)5;return 0;
}
static int esp_pm_lock_acquire(void *h){assert(h&&!pm_held);if(pm_acquire_error)return pm_acquire_error;++pm_held;return 0;}
static int esp_pm_lock_release(void *h){assert(h&&pm_held==1&&!factory_hw_backend.camera&&!allocations);if(pm_release_error)return pm_release_error;--pm_held;return 0;}
static int esp_pm_lock_delete(void *h){assert(h&&!pm_held&&pm_handles==1);if(pm_delete_error)return pm_delete_error;--pm_handles;return 0;}
static factory_module_state_t presence=FACTORY_MODULE_READY;
static void factory_hw_state_lock(void){}
static void factory_hw_activity_input(const factory_interact_input_state_t *input){(void)input;}
static void factory_hw_state_unlock(void){}
static void camera_debug_opened(void){}
static void factory_hw_set_status(char *to,size_t n,const char *value){snprintf(to,n,"%s",value);}
static TickType_t xTaskGetTickCount(void){return now;}
static factory_module_state_t factory_hw_module_state(int slot,int type){(void)slot;(void)type;return presence;}
static int mosaico_interact_open(const mosaico_interact_config_t *c,void **out){
 assert(c->discovery_timeout_ms>0&&c->slot==MOSAICO_MODULE_MGR_SLOT_RIGHT);
 ++interact_opens;*out=(void*)1;return open_error;
}
static int mosaico_interact_close(void *h){assert(h);++interact_closes;return close_error;}
int factory_interact_input_start(int slot){assert(slot==MOSAICO_MODULE_MGR_SLOT_RIGHT);return 0;}
int factory_interact_input_stop(void){return input_stop_error;}
int factory_interact_input_suspend(void){return input_stop_error;}
int factory_interact_input_poll(factory_interact_input_state_t *out){*out=(factory_interact_input_state_t){.pressed=input_pressed};return input_poll_error;}
static int mosaico_interact_led_write(void *h,const mosaico_interact_rgb_t *colors,size_t count){
 assert(h==(void*)1&&count==6);++led_writes;if(led_error)return led_error;
 led_mask=0;for(unsigned i=0;i<count;++i)if(colors[i].r||colors[i].g||colors[i].b)led_mask|=1U<<i;
 return 0;
}
static int mosaico_interact_read_inputs(void *h,mosaico_interact_inputs_t *out){
 assert(h);*out=(mosaico_interact_inputs_t){true,true,true,60};return 0;
}
static int mosaico_camera_new(const mosaico_camera_config_t *c,void **out){
 assert(pm_held==1);
 assert(c->discovery_timeout_ms>0&&c->frame_timeout_ms>0&&c->slot==MOSAICO_MODULE_MGR_SLOT_LEFT);
 assert(c->frame_timeout_ms>=1000&&c->width==640&&c->height==480&&c->buffer_count==2);
 ++camera_news;*out=(void*)2;return 0;
}
static int mosaico_camera_open(void *h){assert(h&&pm_held==1);return camera_open_error;}
static int mosaico_camera_start_stream(void *h){assert(h);return 0;}
static int mosaico_camera_return_frame(void *h,const mosaico_camera_frame_t *f){assert(h&&f->index==7);++returns;return return_error;}
static int mosaico_camera_del(void *h){assert(h);++deletes;return delete_error;}
static void *heap_caps_aligned_calloc(size_t align,size_t n,size_t bytes,int caps){(void)align;(void)caps;++allocations;return calloc(n,bytes);}
static void heap_caps_free(void *p){if(p)--allocations;free(p);}
static int esp_gsp_canvas_stop(void *u,int b){(void)u;(void)b;return canvas_error;}
static int esp_gsp_flush(void *u,int timeout){(void)u;(void)timeout;return canvas_error;}
static int mosaico_camera_get_frame(void *h,mosaico_camera_frame_t *f){assert(h&&pm_held==1);f->index=7;return frame_error;}
static int camera_convert(const mosaico_camera_frame_t *f,uint16_t *p){assert(f->index==7&&p&&factory_hw_backend.camera_frame_pending);return convert_error;}
static int esp_gsp_canvas_try_push(void *u,int bind,const void *p,unsigned stride,void (*release)(void *),void *ctx){
 assert(u&&bind==GSP_FACTORY_BIND_CAMERA_CANVAS&&p&&stride==CAMERA_STRIDE);
 if(!push_error){assert(!pending_release);pending_release=release;pending_context=ctx;}return push_error;
}
#define esp_err_to_name(err) "mock error"
#define ESP_LOGI(...) ((void)0)
'''

TESTS = r'''
int main(void){
 factory_hw_interact_poll();assert(interact_opens==1&&factory_hw_backend.state.interact_available&&factory_hw_backend.interact_ready);
 assert(led_mask==48&&factory_hw_backend.state.interact.leds==48);
 /* Left/right hold and release are independent; unrelated manual LEDs stay on. */
 input_pressed=1;factory_hw_interact_poll();assert(led_mask==32);
 unsigned writes=led_writes;factory_hw_interact_poll();assert(led_writes==writes);
 factory_hw_interact_set_led(0);assert(led_mask==33);
 factory_hw_interact_set_led(5);assert(led_mask==33);
 input_pressed=0;factory_hw_interact_poll();assert(led_mask==1&&factory_hw_backend.manual_leds==1);
 input_pressed=2;factory_hw_interact_poll();assert(led_mask==17);
 input_pressed=0;factory_hw_interact_poll();assert(led_mask==1);
 factory_hw_interact_set_led(4);assert(led_mask==17);
 input_pressed=2;factory_hw_interact_poll();input_pressed=0;factory_hw_interact_poll();assert(led_mask==1);
 /* Failed LED writes retain the last committed frame and retry, with input live. */
 input_pressed=1;led_error=ESP_FAIL;factory_hw_interact_poll();
 assert(led_mask==1&&factory_hw_backend.state.interact.leds==1&&factory_hw_backend.state.interact_available);
 assert(factory_hw_backend.state.interact.key_l&&factory_hw_backend.state.interact_error==ESP_FAIL);
 writes=led_writes;factory_hw_interact_poll();assert(led_writes==writes+1);
 led_error=0;factory_hw_interact_poll();assert(led_mask==33&&!factory_hw_backend.state.interact_error);
 input_pressed=0;led_error=ESP_FAIL;factory_hw_interact_poll();assert(led_mask==33);
 led_error=0;factory_hw_interact_poll();assert(led_mask==1);
 led_error=ESP_FAIL;factory_hw_interact_set_led(2);assert(factory_hw_backend.manual_leds==1&&led_mask==1);
 led_error=0;input_pressed=3;factory_hw_interact_poll();assert(led_mask==49&&interact_opens==1);
 presence=FACTORY_MODULE_MISSING;close_error=ESP_FAIL;factory_hw_interact_poll();
 assert(factory_hw_backend.interact&&!factory_hw_backend.interact_ready&&!factory_hw_backend.state.interact_available);
 assert(!factory_hw_backend.state.interact.key_l&&!factory_hw_backend.state.interact.key_r&&!factory_hw_backend.state.interact.pir&&!factory_hw_backend.state.interact.light);
 assert(interact_opens==1);
 close_error=0;factory_hw_interact_poll();assert(!factory_hw_backend.interact);
 presence=FACTORY_MODULE_READY;factory_hw_interact_poll();assert(interact_opens==2&&factory_hw_backend.state.interact_available);
 assert(factory_hw_interact_suspend());
 assert(factory_hw_interact_close());open_error=ESP_FAIL;close_error=ESP_FAIL;factory_hw_interact_poll();
 assert(factory_hw_backend.interact&&!factory_hw_backend.interact_ready&&!factory_hw_backend.state.interact_available&&factory_hw_backend.state.interact_error);
 factory_hw_interact_poll();assert(interact_opens==3);
 close_error=0;open_error=0;now+=1500;factory_hw_interact_poll();assert(interact_opens==4&&factory_hw_backend.interact_ready);
 /* A probe failure cannot release the module lease or reopen on top of
  * an input controller whose stop is still failing. */
 unsigned closed=interact_closes;input_poll_error=ESP_FAIL;input_stop_error=ESP_FAIL;
 factory_hw_interact_poll();assert(factory_hw_backend.interact&&!factory_hw_backend.interact_ready&&!factory_hw_backend.state.interact_available);
 assert(interact_closes==closed&&factory_hw_backend.state.interact_error==ESP_FAIL);
 factory_hw_interact_poll();assert(interact_opens==4&&interact_closes==closed);
 input_poll_error=input_stop_error=0;now+=1500;factory_hw_interact_poll();
 assert(interact_opens==5&&factory_hw_backend.interact_ready&&factory_hw_backend.state.interact_available);
 assert(factory_hw_interact_close());
 assert(camera_open()==ESP_OK&&camera_news==1&&allocations==2);
 assert(pm_held==1&&pm_handles==1);
 factory_hw_backend.ui=(void*)4;factory_hw_backend.state.camera_available=true;factory_hw_backend.camera_frame_pending=true;factory_hw_backend.camera_frame.index=7;
 canvas_error=ESP_FAIL;assert(!factory_hw_camera_close(true));assert(factory_hw_backend.camera&&returns==0&&allocations==2);
 canvas_error=0;factory_hw_backend.camera_buffers[0].busy=true;assert(!factory_hw_camera_close(true));
 assert(factory_hw_backend.camera&&returns==0&&allocations==2);
 factory_hw_backend.camera_buffers[0].busy=false;return_error=ESP_FAIL;assert(!factory_hw_camera_close(true));
 assert(factory_hw_backend.camera&&factory_hw_backend.camera_frame_pending&&factory_hw_backend.camera_frame.index==7&&deletes==0&&allocations==2);
 return_error=0;delete_error=ESP_FAIL;assert(!factory_hw_camera_close(true));
 assert(factory_hw_backend.camera&&!factory_hw_backend.camera_frame_pending&&deletes==1&&allocations==2&&factory_hw_backend.camera_closing);
 delete_error=0;assert(!factory_hw_camera_close(true));now+=250;assert(factory_hw_camera_close(true));
 assert(deletes==2&&!factory_hw_backend.camera&&!factory_hw_backend.camera_closing&&allocations==0&&!factory_hw_backend.state.camera_available);
 assert(factory_hw_camera_close(true)&&allocations==0);
 assert(camera_open()==ESP_OK&&camera_news==2);assert(factory_hw_camera_close(true)&&allocations==0);
 assert(!pm_handles&&!pm_held);
 pm_create_error=ESP_FAIL;assert(camera_open()==ESP_FAIL);assert(factory_hw_camera_close(false)&&!pm_handles&&!pm_held);
 pm_create_error=0;pm_acquire_error=ESP_FAIL;assert(camera_open()==ESP_FAIL);assert(factory_hw_camera_close(false)&&!pm_handles&&!pm_held);
 pm_acquire_error=0;camera_open_error=ESP_FAIL;assert(camera_open()==ESP_FAIL);
 assert(pm_held==1);assert(factory_hw_camera_close(false)&&!pm_handles&&!pm_held);
 camera_open_error=0;assert(camera_open()==ESP_OK);
 pm_release_error=ESP_FAIL;assert(!factory_hw_camera_close(true)&&pm_held==1);
 pm_release_error=0;pm_delete_error=ESP_FAIL;assert(!factory_hw_camera_close(true)&&!pm_held&&pm_handles==1);
 pm_delete_error=0;assert(factory_hw_camera_close(true)&&!pm_handles&&!pm_held);
 assert(probes==0);
 camera_open_error=ESP_ERR_NOT_FOUND;probe_acks=28;
 assert(camera_open()==ESP_ERR_NOT_FOUND&&factory_hw_backend.state.camera_probe_done&&factory_hw_backend.state.camera_i2c_mask==28);
 assert(probes==5&&factory_hw_backend.state.camera_pin_levels==1&&!factory_hw_backend.state.camera_probe_shared_bus&&!factory_hw_backend.state.camera_probe_error);
 assert(pin_levels[48]==1&&pin_levels[53]==0);assert(factory_hw_camera_close(false)&&!pm_held&&!pm_handles);
 assert(camera_open()==ESP_ERR_NOT_FOUND&&probes==5);assert(factory_hw_camera_close(false));
 factory_hw_backend.state.camera_probe_done=false;gpio_error=ESP_FAIL;
 assert(camera_open()==ESP_ERR_NOT_FOUND&&factory_hw_backend.state.camera_probe_error==ESP_FAIL&&probes==5);assert(factory_hw_camera_close(false));
 factory_hw_backend.state.camera_probe_done=false;gpio_error=0;probe_acks=0;probe_timeout=0x3c;
 assert(camera_open()==ESP_ERR_NOT_FOUND&&factory_hw_backend.state.camera_probe_error==ESP_ERR_TIMEOUT&&probes==10);assert(factory_hw_camera_close(false));
 factory_hw_backend.state.camera_probe_done=false;probe_timeout=0;probe_acks=8;shared_bus=true;
 assert(camera_open()==ESP_ERR_NOT_FOUND&&factory_hw_backend.state.camera_probe_shared_bus&&factory_hw_backend.state.camera_i2c_mask==8&&!factory_hw_backend.state.camera_probe_error);
 assert(factory_hw_camera_close(false)&&!pm_held&&!pm_handles);
 camera_open_error=0;factory_hw_backend.lock=(void*)1;now=20000;assert(camera_open()==ESP_OK);
 frame_error=ESP_ERR_TIMEOUT;now+=1000;factory_hw_camera_poll();
 assert(timeout_snapshots==1);
 assert(factory_hw_backend.camera&&pm_held==1&&factory_hw_backend.state.camera_error==ESP_OK&&!factory_hw_backend.state.camera_available&&factory_hw_backend.camera_stage==1);
 now+=1000;factory_hw_camera_poll();assert(factory_hw_backend.camera&&pm_held==1);
 frame_error=ESP_ERR_INVALID_RESPONSE;now+=500;factory_hw_camera_poll();assert(factory_hw_backend.camera);
 frame_error=ESP_ERR_INVALID_SIZE;now+=100;factory_hw_camera_poll();assert(factory_hw_backend.camera);
 dvp_halted=true;factory_hw_camera_poll();assert(dvp_resumes==1&&tracking_resets==1&&!dvp_halted&&factory_hw_backend.camera);
 frame_error=0;factory_hw_camera_poll();assert(factory_hw_backend.state.camera_available&&factory_hw_backend.camera_frames==1&&factory_hw_backend.camera_received==1);
 assert(factory_hw_backend.camera_buffers[0].busy&&pending_release);
 pending_release(pending_context);pending_release=NULL;
 assert(!factory_hw_backend.camera_buffers[0].busy);
 frame_error=ESP_ERR_TIMEOUT;now+=500;factory_hw_camera_poll();
 assert(factory_hw_backend.state.camera_available&&factory_hw_backend.state.camera_error==ESP_OK&&factory_hw_backend.camera);
 frame_error=0;
 /* A short dequeued frame fails conversion, but its return succeeds. This is
  * the same recoverable gap as an invalid frame rejected by the driver. */
 const unsigned same_camera=camera_news,returned_before=returns;
 for(unsigned i=0;i<3;++i){convert_error=i&1?ESP_ERR_INVALID_RESPONSE:ESP_ERR_INVALID_SIZE;
  now+=100;factory_hw_camera_poll();
  assert(factory_hw_backend.camera&&factory_hw_backend.state.camera_available&&!factory_hw_backend.state.camera_error);
  assert(!factory_hw_backend.camera_frame_pending&&camera_news==same_camera&&returns==returned_before+i+1);}
 convert_error=0;
 push_error=ESP_GSP_ERR_TIMEOUT;factory_hw_camera_poll();
 assert(factory_hw_backend.camera&&pm_held==1&&!factory_hw_backend.camera_buffers[0].busy&&factory_hw_backend.camera_frames==1);
 push_error=ESP_ERR_INVALID_STATE;factory_hw_camera_poll();
 assert(!factory_hw_backend.camera&&!pm_held&&!allocations&&factory_hw_backend.camera_stage==3&&factory_hw_backend.state.camera_error==push_error);
 push_error=0;now+=5000;assert(camera_open()==ESP_OK);
 factory_hw_backend.camera_port_checked=true;frame_error=ESP_ERR_TIMEOUT;now+=3000;factory_hw_camera_poll();
 assert(!factory_hw_backend.camera&&!pm_held&&!allocations&&factory_hw_backend.camera_stage==1&&!factory_hw_backend.camera_port_checked);
 frame_error=0;now+=5000;assert(camera_open()==ESP_OK);convert_error=ESP_FAIL;factory_hw_camera_poll();
 assert(!factory_hw_backend.camera&&!pm_held&&!allocations&&factory_hw_backend.camera_stage==2);
 now+=5000;assert(camera_open()==ESP_OK);frame_error=ESP_ERR_INVALID_SIZE;dvp_halted=true;dvp_resume_error=ESP_FAIL;factory_hw_camera_poll();
 assert(!factory_hw_backend.camera&&!pm_held&&!allocations&&factory_hw_backend.camera_stage==5&&factory_hw_backend.state.camera_error==ESP_FAIL);
 frame_error=0;dvp_halted=false;dvp_resume_error=0;
 now+=5000;assert(camera_open()==ESP_OK);convert_error=ESP_ERR_INVALID_SIZE;now+=3000;factory_hw_camera_poll();
 assert(!factory_hw_backend.camera&&!pm_held&&!allocations&&factory_hw_backend.camera_stage==2);
 now+=5000;assert(camera_open()==ESP_OK);return_error=ESP_FAIL;factory_hw_camera_poll();
 assert(factory_hw_backend.camera_closing&&factory_hw_backend.camera_frame_pending&&factory_hw_backend.camera_stage==4);
 assert(factory_hw_backend.state.camera_error==ESP_FAIL);
 return_error=0;factory_hw_camera_poll();assert(!factory_hw_backend.camera&&!pm_held&&!allocations);
 /* A camera proven on the right connector is closed and never reopened. */
 convert_error=0;now+=5000;assert(camera_open()==ESP_OK);factory_hw_backend.camera_right_port=true;
 const unsigned opened=camera_news;factory_hw_camera_poll();assert(!factory_hw_backend.camera&&!pm_held&&!allocations);
 now+=5000;factory_hw_camera_poll();assert(!factory_hw_backend.camera&&camera_news==opened&&!strcmp(factory_hw_backend.state.camera_status,"Connect camera to left slot"));
 factory_hw_backend.camera_right_port=false;now+=5000;factory_hw_camera_poll();
 assert(factory_hw_backend.camera&&factory_hw_backend.state.camera_available&&pending_release);
 pending_release(pending_context);pending_release=NULL;assert(factory_hw_camera_close(true));
 return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="factory-module-lifecycle-") as directory:
    root = Path(directory)
    (root / "esp_gsp.h").write_text("#pragma once\ntypedef void *esp_gsp_handle_t;typedef int esp_gsp_err_t;\n#define ESP_GSP_OK 0\n")
    code = STUBS + "\n" + "\n\n".join(function(name) for name in (
        "interact_close", "factory_hw_interact_close", "factory_hw_interact_suspend", "interact_apply_leds", "factory_hw_interact_poll", "factory_hw_interact_set_led", "camera_probe_sensor", "camera_open", "camera_release_frame", "factory_hw_camera_close",
        "camera_buffer_released", "camera_acquire_buffer", "factory_hw_camera_poll")) + TESTS
    (root / "test.c").write_text(code)
    executable = root / "test"
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    *shlex.split(os.environ.get("CFLAGS", "")),
                    "-I" + str(root), "-I" + str(COMPONENT), *component_includes(), str(root / "test.c"), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)
    if controls_enabled():
        old_flash = code.replace('factory_hw_backend.camera_stage = (uint8_t)stage;',
            'factory_hw_backend.camera_stage = (uint8_t)stage; factory_hw_backend.state.camera_available=false; factory_hw_backend.state.camera_error=err;')
        assert old_flash != code
        (root / "test.c").write_text(old_flash)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                        *shlex.split(os.environ.get("CFLAGS", "")), "-I"+str(root), "-I"+str(COMPONENT),
                        *component_includes(), str(root/"test.c"), "-o",str(executable)],check=True)
        result=subprocess.run([str(executable)],capture_output=True)
        assert result.returncode != 0, 'Premature error/blank preview escaped the transient recovery check'
        print('PASS negative control rejects blanking a healthy preview during the capture grace period')
print("Module lifecycle: PASS (ownership, DMA/CPU-lock cleanup, bounded sensor probe, ACK/timeout/GPIO faults, shared bus, one-shot probe)")

#!/usr/bin/env python3
"""Exercise production DMA setup with ECC-off, byte-aligned GDMA constraints."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from _support import extract_function as extract
from _support import cases

component = Path(__file__).resolve().parents[2]
root = component.parents[1]
spec = importlib.util.spec_from_file_location('camera_dma_patch', root/'tools/patch_camera_dma.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
sdk = Path(os.environ.get('FACTORY_TEST_IDF_PATH') or os.environ.get('IDF_PATH') or Path.home()/'.espressif/esp-idf-pinned-7b9')
original = (sdk/'components/esp_driver_cam/dvp/src/esp_cam_ctlr_dvp_gdma.c').read_bytes()
patched = patcher.patch(original)
try:
    patcher.patch(original+b'\n')
except ValueError:
    pass
else:
    raise AssertionError('Unreviewed SDK source was accepted')




STUBS = r'''
#define _POSIX_C_SOURCE 200112L
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef int esp_err_t;
typedef struct node node_t;
struct node {struct{uint32_t size,length,err_eof,suc_eof,owner;}dw0;uint8_t *buffer;node_t *next;};
typedef node_t esp_cam_ctlr_dvp_dma_desc_t;
typedef struct {void *dma_chan;size_t size;node_t *desc;uint8_t *frame_tail;size_t desc_count,desc_size,int_mem_align,ext_mem_align;} esp_cam_ctlr_dvp_dma_t;
typedef struct {struct{bool isr_cache_safe;}flags;} gdma_channel_alloc_config_t;
typedef struct {bool auto_update_desc,owner_check;} gdma_strategy_config_t;
typedef struct {unsigned max_data_burst_size;bool access_ext_mem;} gdma_transfer_config_t;
typedef struct {unsigned int_mem_alignment,ext_enc_mem_alignment;} gdma_channel_alignment_info_t;
#define CONFIG_IDF_TARGET_ESP32S31 1
#define ESP_OK 0
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_TIMEOUT 0x107
#define GDMA_LL_AXI_GROUP_START_ID 1
typedef struct {uint32_t val;} test_reg_t;
static __attribute__((unused)) struct {struct {struct {test_reg_t in_conf0,in_link1,in_state,infifo_status;}conf;}in[3];test_reg_t infifo_status1_chn[3],wresp_cnt,rresp_cnt;} test_axi;
#define AXI_DMA_LL_GET_HW(i) (&test_axi)
#define IRAM_ATTR
#define TAG "test"
#define ESP_LOGD(...) ((void)0)
#define ESP_RETURN_ON_ERROR(call,...) do{int r=(call);if(r)return r;}while(0)
#define ESP_RETURN_ON_FALSE_ISR(ok,err,...) do{if(!(ok))return err;}while(0)
#define ESP_GOTO_ON_ERROR(call,label,...) do{ret=(call);if(ret)goto label;}while(0)
#define ESP_GOTO_ON_FALSE(ok,err,label,...) do{if(!(ok)){ret=err;goto label;}}while(0)
#define MAX(a,b) ((a)>(b)?(a):(b))
#define MIN(a,b) ((a)<(b)?(a):(b))
#define ESP_ALIGN_UP(a,b) (((a)+(b)-1)/(b)*(b))
#define ESP_ALIGN_DOWN(a,b) ((a)/(b)*(b))
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_DMA 2
#define MALLOC_CAP_SPIRAM 4
#define MALLOC_CAP_CACHE_ALIGNED 8
#define CONFIG_SPIRAM 1
#define SOC_GDMA_BUS_AHB 1
#define SOC_GDMA_BUS_AXI 2
#define SOC_GDMA_TRIG_PERIPH_CAM0_BUS SOC_GDMA_BUS_AXI
#define ESP_CAM_CTLR_DVP_DMA_DESC_BUFFER_MAX_SIZE 4092
#define ESP_CAM_CTLR_DVP_DMA_FRAME_TAIL_SIZE 64
#define DMA_DESCRIPTOR_BUFFER_OWNER_DMA 1
#define GDMA_MAKE_TRIGGER(a,b) 0
#define ESP_CACHE_MSYNC_FLAG_DIR_C2M 1
#define ESP_CACHE_MSYNC_FLAG_INVALIDATE 2
static unsigned burst;
static unsigned waited,ready_after,park_after,residual_bytes;
static int group_id=1,stop_error;
static unsigned safe_resets;
static bool command_disabled;
static bool descriptor_burst_enabled;
static __attribute__((unused)) int gdma_reset(void *h){assert(h&&command_disabled&&waited>=ready_after&&!residual_bytes);++safe_resets;park_after=0;return 0;}
static __attribute__((unused)) void factory_camera_dvp_stop_state(unsigned p,unsigned s,unsigned r){assert(p<=1&&s<=1&&r<=1);}
static __attribute__((unused)) void factory_camera_dvp_stop_registers(unsigned c,uint32_t config,uint32_t link,uint32_t state,uint32_t fifo,uint32_t fifo1,uint32_t writes,uint32_t reads){assert(c<3);(void)config;(void)link;(void)state;(void)fifo;(void)fifo1;(void)writes;(void)reads;}
static int gdma_stop(void *h){assert(h);return stop_error;}
static __attribute__((unused)) int gdma_get_group_channel_id(void *h,int *g,int *c){assert(h);*g=group_id;*c=1;return 0;}
static __attribute__((unused)) void axi_dma_ll_rx_abort(void *h,int c,bool abort){assert(h&&c==1);if(!abort)assert(command_disabled&&waited>=ready_after&&!residual_bytes);command_disabled=abort;}
static __attribute__((unused)) bool axi_dma_ll_rx_is_reset_avail(void *h,int c){assert(h&&c==1);return waited>=ready_after&&!residual_bytes;}
static __attribute__((unused)) bool axi_dma_ll_rx_is_desc_fsm_idle(void *h,int c){assert(h&&c==1);return waited>=park_after;}
static __attribute__((unused)) void axi_dma_ll_rx_enable_descriptor_burst(void *h,int c,bool enable){assert(h&&c==1);descriptor_burst_enabled=enable;}
static __attribute__((unused)) void esp_rom_delay_us(unsigned n){waited+=n;if(!command_disabled)residual_bytes-=MIN(residual_bytes,n);}
static int esp_cache_get_alignment(int caps,size_t *out){assert(caps==(MALLOC_CAP_INTERNAL|MALLOC_CAP_DMA));*out=8;return 0;}
static int DVP_GDMA_NEW_CHANNEL(const gdma_channel_alloc_config_t *c,void *p,void **out){(void)c;(void)p;*out=(void*)1;return 0;}
static int gdma_connect(void *h,int t){assert(h);(void)t;return 0;}
static int gdma_disconnect(void *h){assert(h);return 0;}
static int gdma_del_channel(void *h){assert(h);return 0;}
static int gdma_apply_strategy(void *h,const gdma_strategy_config_t *s){assert(h&&s->owner_check);return 0;}
static int gdma_config_transfer(void *h,const gdma_transfer_config_t *c){assert(h&&c->access_ext_mem);burst=c->max_data_burst_size;descriptor_burst_enabled=true;return 0;}
static int gdma_get_channel_alignment_constraints(void *h,gdma_channel_alignment_info_t *a){assert(h);a->int_mem_alignment=a->ext_enc_mem_alignment=1;return 0;}
static void *heap_caps_aligned_alloc(size_t a,size_t n,int caps){if(n==64)assert((caps&(4|8))==(4|8));void *p=NULL;assert(!posix_memalign(&p,MAX(a,sizeof(void*)),n));memset(p,0,n);return p;}
static void heap_caps_free(void *p){free(p);}
static size_t gdma_get_buffer_alignment_constraint(void *h,const void *p){assert(h&&p);return 1;}
static bool esp_ptr_external_ram(const void *p){return p!=NULL;}
static int esp_cache_msync(void *p,size_t n,int flags){assert(p&&n&&flags==3);return 0;}
static int gdma_start(void *h,intptr_t p){assert(h&&p);return 0;}
'''
TEST = r'''
int main(void){
 const size_t frames[]={640*480*2,1024*768*2,1280*720*2};
 for(unsigned i=0;i<3;++i)for(unsigned b=0;b<2;++b)for(unsigned t=0;t<2;++t){
  esp_cam_ctlr_dvp_dma_t dma={0};
  assert(esp_cam_ctlr_dvp_dma_init(&dma,b?64:32,frames[i],t!=0)==0);
  assert(!descriptor_burst_enabled);
  assert((dma.frame_tail!=NULL)==(t!=0));
  assert(dma.ext_mem_align>=burst);
  uint8_t *pixels=heap_caps_aligned_alloc(64,frames[i],4);
  assert(esp_cam_ctlr_dvp_dma_start(&dma,pixels,frames[i])==0);
  size_t bytes=0,nodes=0;
  for(node_t *node=dma.desc;node;node=node->next){
   assert(node>=dma.desc&&node<dma.desc+dma.desc_count);++nodes;
   assert(node->dw0.owner==1&&node->dw0.size>0&&node->dw0.size<=4092);
   if(node->buffer!=dma.frame_tail){
    assert((uintptr_t)node->buffer%burst==0&&node->dw0.size%burst==0);
    assert(node->buffer==pixels+bytes);bytes+=node->dw0.size;
   }else assert(node->dw0.size==64&&!node->next&&(uintptr_t)node->buffer%burst==0);
  }
  assert(bytes==frames[i]&&nodes==dma.desc_count);
  assert(esp_cam_ctlr_dvp_dma_start(&dma,pixels+1,frames[i])==ESP_ERR_INVALID_ARG);
  assert(esp_cam_ctlr_dvp_dma_start(&dma,pixels,frames[i]+64)==ESP_ERR_INVALID_ARG);
  ready_after=3;park_after=5;waited=0;
  unsigned resets=safe_resets;
  assert(esp_cam_ctlr_dvp_dma_stop(&dma)==ESP_OK&&waited==5&&safe_resets==resets&&!command_disabled);
  /* A short EOF may need further commands to drain already received bytes.
   * Aborting first leaves this model parked but permanently unsafe. */
  ready_after=park_after=waited=0;residual_bytes=5;
  assert(esp_cam_ctlr_dvp_dma_stop(&dma)==ESP_OK&&waited==5&&!residual_bytes&&safe_resets==resets&&!command_disabled);
  ready_after=0;park_after=UINT32_MAX;waited=0;
  assert(esp_cam_ctlr_dvp_dma_stop(&dma)==ESP_OK&&safe_resets==resets+1&&!command_disabled);
  ready_after=401;waited=0;
  assert(esp_cam_ctlr_dvp_dma_stop(&dma)==ESP_ERR_TIMEOUT&&waited==400&&command_disabled);
  group_id=0;
  assert(esp_cam_ctlr_dvp_dma_stop(&dma)==ESP_ERR_INVALID_STATE);group_id=1;
  stop_error=ESP_ERR_INVALID_STATE;
  assert(esp_cam_ctlr_dvp_dma_stop(&dma)==ESP_ERR_INVALID_STATE);stop_error=0;
  ready_after=park_after=waited=0;
  assert(esp_cam_ctlr_dvp_dma_stop(&dma)==ESP_OK&&!command_disabled);
  assert(esp_cam_ctlr_dvp_dma_deinit(&dma)==0);free(pixels);
 }
 return 0;
}
'''
names = ('esp_cam_ctlr_dvp_config_dma_desc','esp_cam_ctlr_dvp_dma_init','esp_cam_ctlr_dvp_dma_deinit','esp_cam_ctlr_dvp_dma_start','esp_cam_ctlr_dvp_dma_stop')
def allocation_macros(source):
    start = source.index('#if defined(SOC_GDMA_TRIG_PERIPH_CAM0_BUS)')
    return source[start:source.index('static const char *TAG', start)]

with tempfile.TemporaryDirectory(prefix='factory-camera-dma-') as directory:
    work = Path(directory)
    for negative in cases(0, controls=(1, 2, 3, 4, 5, 6, 7, 8,)):
        source = patched.replace(patcher.START_REPLACEMENT,patcher.START_ORIGINAL) if negative else patched
        if negative == 1:
            source = source.replace(patcher.REPLACEMENT,patcher.ORIGINAL)
        if negative == 3:
            source = patched.replace(patcher.DESC_REPLACEMENT,patcher.DESC_ORIGINAL)
        if negative == 4:
            source = patched.replace(patcher.STOP_REPLACEMENT,patcher.STOP_ORIGINAL)
        if negative == 5:
            source = patched.replace(patcher.TAIL_REPLACEMENT,patcher.TAIL_ORIGINAL)
        if negative == 6:
            source = patched.replace('    axi_dma_ll_rx_abort(AXI_DMA_LL_GET_HW(0), channel, true);', '')
        if negative == 7:
            source = patched.replace('    axi_dma_ll_rx_enable_descriptor_burst(AXI_DMA_LL_GET_HW(0), descriptor_channel, false);', '')
        if negative == 8:
            source = patched.replace('    for (unsigned wait = 0; wait < 200U; ++wait) {',
                '    axi_dma_ll_rx_abort(AXI_DMA_LL_GET_HW(0), channel, true);\n'
                '    for (unsigned wait = 0; wait < 200U; ++wait) {', 1)
        macros = allocation_macros(source).replace('#define DVP_GDMA_NEW_CHANNEL            gdma_new_axi_channel', '')
        split = STUBS.index('static unsigned burst;')
        (work/'test.c').write_text(STUBS[:split]+macros+STUBS[split:]+'\n'.join(extract(source,name) for name in names)+TEST)
        exe = work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',str(work/'test.c'),'-o',str(exe)],check=True)
        result = subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(negative),result.stderr.decode()
print('Camera DMA: PASS (internal descriptors, ECC-off full-burst nodes, VGA/HD, 32/64-byte bursts, bounds)')

# The native HAL resets the engine but does not acknowledge its IRQ latch.
# Rearming reused descriptors must not inherit the old frame's pending EOF.
RESET_STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define IRAM_ATTR
#define CONFIG_IDF_TARGET_ESP32S31 1
#define ESP_OK 0
#define ESP_ERR_INVALID_STATE 0x103
#define GDMA_LL_AXI_GROUP_START_ID 1
#define GDMA_CHANNEL_DIRECTION_RX 0
typedef int esp_err_t,gdma_channel_direction_t;
typedef struct {void *dma_chan;} esp_cam_ctlr_dvp_dma_t;
typedef struct {void *axi_dma_dev;} gdma_hal_context_t;
static unsigned irq=0x1e,resets,clears;static int reset_error,channel_error,group=1;
#define AXI_DMA_LL_GET_HW(i) ((void*)1)
static void axi_dma_ll_rx_reset_channel(void *hw,int channel){assert(hw==(void*)1&&channel==1);++resets;}
static void axi_dma_ll_tx_reset_channel(void *hw,int channel){(void)hw;(void)channel;assert(false);}
static void axi_dma_ll_rx_clear_interrupt_status(void *hw,int channel,uint32_t mask){
 assert(hw==(void*)1&&channel==1&&resets&&mask==UINT32_MAX);++clears;irq&=~mask;
}
static int gdma_get_group_channel_id(void *c,int *g,int *n){assert(c==(void*)7);*g=group;*n=1;return channel_error;}
'''
RESET_TEST = r'''
static int gdma_reset(void *c){assert(c==(void*)7);if(reset_error)return reset_error;gdma_hal_context_t h={(void*)1};gdma_axi_hal_reset(&h,1,GDMA_CHANNEL_DIRECTION_RX);return 0;}
'''
RESET_MAIN = r'''
int main(void){
 esp_cam_ctlr_dvp_dma_t d={(void*)7};
 assert(!esp_cam_ctlr_dvp_dma_reset(&d)&&resets==1&&clears==1&&!irq);
 irq=0x1e;reset_error=9;assert(esp_cam_ctlr_dvp_dma_reset(&d)==9&&resets==1&&clears==1&&irq==0x1e);
 reset_error=0;channel_error=8;assert(esp_cam_ctlr_dvp_dma_reset(&d)==8&&clears==1&&irq==0x1e);
 channel_error=0;group=0;assert(esp_cam_ctlr_dvp_dma_reset(&d)==ESP_ERR_INVALID_STATE&&clears==1&&irq==0x1e);
 return 0;
}
'''
native_hal_reset=extract((sdk/'components/esp_hal_dma/gdma_hal_axi.c').read_text(),'gdma_axi_hal_reset')
with tempfile.TemporaryDirectory(prefix='factory-camera-rearm-irq-') as directory:
    work=Path(directory)
    for negative in cases(False,controls=(True,)):
        body=extract(patched,'esp_cam_ctlr_dvp_dma_reset')
        if negative:
            body=body.replace('axi_dma_ll_rx_clear_interrupt_status(AXI_DMA_LL_GET_HW(0), channel, UINT32_MAX);','')
        (work/'test.c').write_text(RESET_STUBS+native_hal_reset+RESET_TEST+body+RESET_MAIN)
        exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function',str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(negative),result.stderr.decode()
print('Rearm IRQ state: PASS (native HAL reset, explicit stale IRQ acknowledgement, reset/channel failures and negative control)')

sys.path.insert(0, str(root / 'tools'))
from factory_paths import managed_components
video = managed_components() / 'espressif__esp_video/src/device/esp_video_device_common.c'
video_source = video.read_bytes()
video_patched = patcher.patch_video(video_source)
VIDEO_STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
typedef int esp_err_t;
typedef struct common common_t;
struct iface {int (*stop)(common_t*);};
struct common {void *cam_ctrl_handle;struct {void *sensor;}cam;struct iface *intf;};
typedef common_t esp_video_device_common_t;
struct esp_video {common_t *common;};
#define ESP_LOGW(...) ((void)0)
#define VIDEO_DEVICE_COMMON(v) ((v)->common)
#define ESP_OK 0
#define ESP_CAM_SENSOR_IOC_S_STREAM 1
#define ESP_RETURN_ON_ERROR(call,...) do{int r=(call);if(r)return r;}while(0)
static bool dma_active;
static int stop_error,sensor_error;
static char order[16];static unsigned used,stage;
static void add(char c){assert(used<15);order[used++]=c;order[used]=0;}
static __attribute__((unused)) void factory_camera_dvp_stop_stage(unsigned s){stage=s;}
static int esp_cam_ctlr_stop(void *h){assert(h);add('C');if(stop_error)return stop_error;dma_active=false;return 0;}
static __attribute__((unused)) void factory_camera_sensor_stopped(void *s){assert(s&&!dma_active);add('O');}
static int prepare_stop(common_t *c){assert(c&&!dma_active);add('P');return 0;}
static int esp_cam_sensor_ioctl(void *h,int cmd,int *flags){assert(h&&cmd==1&&*flags==0&&!dma_active);add('S');return sensor_error;}
static int esp_cam_ctlr_disable(void *h){assert(h&&!dma_active);add('D');return 0;}
static int esp_cam_ctlr_del(void *h){assert(h&&!dma_active);add('X');return 0;}
'''
VIDEO_TESTS = r'''
int main(void){
 struct iface iface={prepare_stop};common_t common={.cam_ctrl_handle=(void*)1,.cam={(void*)2},.intf=&iface};
 struct esp_video v={&common};dma_active=true;
 assert(common_video_stop_impl(&v,true)==0&&!strcmp(order,"COPSDX")&&!common.cam_ctrl_handle);
 used=0;order[0]=0;assert(common_video_stop_impl(&v,true)==0&&!used);
 common.cam_ctrl_handle=(void*)1;dma_active=true;stop_error=-3;
 assert(common_video_stop_impl(&v,true)==-3&&!strcmp(order,"C")&&common.cam_ctrl_handle&&dma_active);
 used=0;order[0]=0;stop_error=0;sensor_error=-4;
 assert(common_video_stop_impl(&v,true)==0&&!strcmp(order,"COPSDX")&&!common.cam_ctrl_handle&&!dma_active);
 used=0;order[0]=0;sensor_error=0;common.cam_ctrl_handle=(void*)1;dma_active=true;
 assert(common_video_stop_impl(&v,false)==0&&!strcmp(order,"COPDX")&&!common.cam_ctrl_handle);
 (void)stage;return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-stop-') as directory:
    work = Path(directory)
    for text,negative in cases((video_patched, False), controls=((video_source.decode(), True),)):
        (work/'test.c').write_text(VIDEO_STUBS+extract(text,'common_video_stop_impl')+VIDEO_TESTS)
        exe = work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',str(work/'test.c'),'-o',str(exe)],check=True)
        result = subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==negative,result.stderr.decode()
print('Capture shutdown: PASS (DMA before sensor, unsafe stop retains resources, missing sensor releases controller)')

controller = (sdk/'components/esp_driver_cam/dvp/src/esp_cam_ctlr_dvp_cam.c').read_bytes()
controller_patched = patcher.patch_controller(controller)
start = controller_patched.index('static COREDUMP_DRAM_ATTR volatile struct')
end = controller_patched.index('#ifdef CONFIG_CAM_CTLR_DVP_CAM_ISR_CACHE_SAFE',start)
DIAGNOSTIC_TEST = r'''
int main(void){
 uint32_t *words=(uint32_t*)(void*)&factory_dvp_trace;
 for(unsigned i=0;i<sizeof(factory_dvp_trace)/sizeof(*words);++i)words[i]=UINT32_MAX;
 char out[1536];int n=factory_camera_dvp_diagnostics(out,sizeof(out));
 assert(n>0&&n<(int)sizeof(out));puts(out);return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-diagnostics-') as directory:
    work = Path(directory)
    (work/'test.c').write_text('#include <assert.h>\n#include <stdint.h>\n#include <stdio.h>\n#define COREDUMP_DRAM_ATTR\n#define IRAM_ATTR\n'+controller_patched[start:end]+DIAGNOSTIC_TEST)
    exe=work/'test'
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',str(work/'test.c'),'-o',str(exe)],check=True)
    result=subprocess.run([str(exe)],capture_output=True,text=True,check=True)
    import json
    value=json.loads(result.stdout)
    assert value['frames']==2**32-1 and value['bytes']==[2**32-1]*8
print('Capture diagnostics: PASS (valid JSON and worst-case counters fit the RPC body)')

# Drive the actual EOF handler with the short lengths observed on hot unplug.
EOF_STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#define COREDUMP_DRAM_ATTR
#define IRAM_ATTR
#define ESP_OK 0
#define ESP_CAM_CTLR_DVP_DMA_FRAME_TAIL_SIZE 64
#define MIN(a,b) ((a)<(b)?(a):(b))
#define ESP_ALIGN_UP(a,b) (((a)+(b)-1)/(b)*(b))
#define ESP_CACHE_MSYNC_FLAG_DIR_M2C 1
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_CAM_CTLR_DVP_CAM_FSM_ENABLED 1
#define ESP_CAM_CTLR_DVP_CAM_FSM_STARTED 2
#define portENTER_CRITICAL(x) ((void)(x))
#define portEXIT_CRITICAL(x) ((void)(x))
#define portENTER_CRITICAL_ISR(x) portENTER_CRITICAL(x)
#define portEXIT_CRITICAL_ISR(x) portEXIT_CRITICAL(x)
#define ESP_RETURN_ON_FALSE(x,e,...) do {if(!(x))return e;} while(0)
typedef int esp_err_t;
typedef void *gdma_channel_handle_t;
typedef struct {intptr_t rx_eof_desc_addr;struct {bool abnormal_eof,normal_eof;} flags;} gdma_event_data_t;
typedef struct {void *buffer;size_t buflen,received_size;} esp_cam_ctlr_trans_t;
typedef struct ctlr {
 int base,ctlr_id,dma,spinlock,dvp_fsm;
 bool pic_format_jpeg,bk_buffer_exposed;
 size_t fb_size_in_bytes;
 void *cur_buf,*backup_buffer,*cbs_user_data;
 struct {void *hw;} hal;
 struct {bool (*on_trans_finished)(void*,esp_cam_ctlr_trans_t*,void*);} cbs;
} esp_cam_ctlr_dvp_cam_t;
typedef esp_cam_ctlr_dvp_cam_t *esp_cam_ctlr_handle_t;
static unsigned rearmed,paused,delivered,stops;
static size_t received,last_bytes;
static int stop_error;
static bool capture_gated;
static void (*rearm_source)(void *);
static int esp_cam_ctlr_dvp_dma_stop(int *dma) {assert(dma&&capture_gated);++stops;return stop_error;}
static size_t esp_cam_ctlr_dvp_dma_get_recv_size(int *dma) {assert(dma);return received;}
static int esp_cam_ctlr_dvp_start_trans(esp_cam_ctlr_dvp_cam_t *c) {assert(!c->cur_buf);++rearmed;c->cur_buf=(void*)1;capture_gated=false;if(rearm_source)rearm_source(c->hal.hw);return 0;}
static __attribute__((unused)) void cam_ll_stop(void *hw) {assert(hw);capture_gated=true;++paused;}
static bool esp_ptr_external_ram(const void *p) {assert(p);return true;}
static int esp_cache_msync(void *p,size_t n,int flags) {assert(p&&n<=614400&&flags==1);return 0;}
static uint32_t esp_cam_ctlr_dvp_get_jpeg_size(const uint8_t *p,uint32_t n) {assert(p);return n;}
static bool finished(void *base,esp_cam_ctlr_trans_t *t,void *ctx) {
 assert(base&&t->buffer);(void)ctx;++delivered;last_bytes=t->received_size;return true;
}
'''
EOF_TEST = r'''
int main(void) {
 esp_cam_ctlr_dvp_cam_t c={.fb_size_in_bytes=614400,.hal.hw=(void*)1,
  .backup_buffer=(void*)2,.dvp_fsm=ESP_CAM_CTLR_DVP_CAM_FSM_ENABLED,.cbs.on_trans_finished=finished};
 gdma_event_data_t event={0};
 factory_dvp_trace.valid_mask=factory_dvp_trace.halted_mask=1;
 assert(esp_cam_ctlr_dvp_cam_start(&c)==0);
 assert(!factory_dvp_trace.valid_mask&&!factory_dvp_trace.halted_mask);
 rearmed=0;
 received=14;assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
 assert(rearmed==1&&paused==1&&last_bytes==0); /* Sensor startup is still allowed. */
 received=614400;assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
 assert(rearmed==2&&paused==2&&last_bytes==614400);
 received=599086;assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
 assert(rearmed==2&&paused==3&&last_bytes==0&&factory_dvp_trace.halted_mask==1);
 unsigned old_stops=stops,old_delivered=delivered;
 received=14;assert(!esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
 assert(stops==old_stops&&delivered==old_delivered&&rearmed==2&&paused==3);
 c.dvp_fsm=ESP_CAM_CTLR_DVP_CAM_FSM_ENABLED;
 assert(esp_cam_ctlr_dvp_cam_start(&c)==0&&!factory_dvp_trace.halted_mask);
 received=614400;assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
 assert(last_bytes==614400&&factory_dvp_trace.valid_mask==1);
 c.pic_format_jpeg=true;received=14;
 assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));assert(last_bytes==14&&paused==5);
 old_delivered=delivered;unsigned old_rearmed=rearmed;stop_error=0x107;
 assert(!esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
 assert(delivered==old_delivered&&rearmed==old_rearmed&&factory_dvp_trace.stop_timeouts==1);
 stop_error=0;c.pic_format_jpeg=false;
 const size_t extra[]={614401,614402,614403,614411,614464};
 for (unsigned i=0;i<sizeof(extra)/sizeof(extra[0]);++i) {
  c.dvp_fsm=ESP_CAM_CTLR_DVP_CAM_FSM_ENABLED;
  assert(!esp_cam_ctlr_dvp_cam_start(&c));
  received=614400;assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
  old_rearmed=rearmed;unsigned old_paused=paused;
  received=extra[i];assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
  assert(last_bytes==614400&&paused==old_paused+1&&rearmed==old_rearmed+1);
 }
 old_rearmed=rearmed;unsigned old_paused=paused;received=614465;
 assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&event,&c));
 assert(!last_bytes&&paused==old_paused+1&&rearmed==old_rearmed);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-eof-') as directory:
    work = Path(directory)
    for negative in cases(0, controls=(1, 2,)):
        text = controller_patched.replace(patcher.SHORT_FRAME_GUARD, patcher.REARM_ORIGINAL) if negative else controller_patched
        if negative == 2:
            text = controller_patched.replace(
                'dma_recv_size - ctlr->fb_size_in_bytes > ESP_CAM_CTLR_DVP_DMA_FRAME_TAIL_SIZE',
                'false')
        (work/'test.c').write_text(EOF_STUBS+controller_patched[start:end]+
                                  extract(text,'esp_cam_ctlr_dvp_get_recved_size')+
                                  patcher.CONTROLLER_ISR_FENCE+
                                  extract(text,'esp_cam_ctlr_recv_fault_impl')+
                                  extract(text,'esp_cam_ctlr_recv_frame_done_impl')+
                                  extract(text,'esp_cam_ctlr_dvp_cam_start')+EOF_TEST)
        exe = work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        '-Wno-unused-function',str(work/'test.c'),'-o',str(exe)],check=True)
        result = subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(negative),result.stderr.decode()
print('Frame-boundary recovery: PASS (warmup, complete image, isolated 64-byte tail, invalid bounds, late EOF, restart, JPEG)')

TRANSFER_STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#define IRAM_ATTR
#define ESP_OK 0
#define ESP_CACHE_MSYNC_FLAG_DIR_M2C 1
#define ESP_RETURN_ON_ERROR(call,...) do{int r=(call);if(r)return r;}while(0)
#define ESP_RETURN_ON_ERROR_ISR ESP_RETURN_ON_ERROR
typedef int esp_err_t;
typedef struct {void *buffer;size_t buflen;} esp_cam_ctlr_trans_t;
typedef struct ctlr {
 int base,dma;void *cur_buf,*backup_buffer,*cbs_user_data;bool bk_buffer_dis;
 size_t fb_size_in_bytes;struct {void *hw;} hal;
 struct {void (*on_get_new_trans)(void*,esp_cam_ctlr_trans_t*,void*);} cbs;
} esp_cam_ctlr_dvp_cam_t;
static struct {unsigned starts;} factory_dvp_trace;
static unsigned order;static int stop_error;static bool supply=true;
static bool gated,quiet,frame_fsm_reset;
static void cam_ll_stop(void *hw){assert(hw&&order==0);gated=true;}
static void cam_ll_start(void *hw){assert(hw&&gated&&quiet&&frame_fsm_reset&&order==6);order=7;gated=quiet=frame_fsm_reset=false;}
static int esp_cam_ctlr_dvp_dma_stop(int *d){assert(d&&gated&&order==0);order=1;if(!stop_error)quiet=true;return stop_error;}
static void get_new(void *base,esp_cam_ctlr_trans_t *t,void *ctx){
 assert(base&&order<=1);(void)ctx;order=2;if(supply){t->buffer=(void*)3;t->buflen=614400;}
}
static int esp_cache_msync(void *p,size_t n,int flags){assert(p&&n==614400&&flags==1&&order==2);order=3;return 0;}
static void cam_ll_reset(void *hw){assert(hw&&gated&&quiet&&order==3);frame_fsm_reset=true;}
static void cam_ll_fifo_reset(void *hw){assert(hw&&gated&&quiet&&frame_fsm_reset&&order==3);order=4;}
static int esp_cam_ctlr_dvp_dma_reset(int *d){assert(d&&gated&&quiet&&order==4);order=5;return 0;}
static int esp_cam_ctlr_dvp_dma_start(int *d,void *p,size_t n){assert(d&&p&&n==614400&&order==5);order=6;return 0;}
'''
TRANSFER_TEST = r'''
int main(void){
 esp_cam_ctlr_dvp_cam_t c={.cur_buf=(void*)1,.backup_buffer=(void*)2,
  .fb_size_in_bytes=614400,.hal.hw=(void*)1,.cbs.on_get_new_trans=get_new};
 assert(!esp_cam_ctlr_dvp_start_trans(&c)&&order==7&&c.cur_buf==(void*)3&&!gated);
 order=0;stop_error=0x107;assert(esp_cam_ctlr_dvp_start_trans(&c)==stop_error);
 assert(order==1&&c.cur_buf==(void*)3&&gated&&!quiet);
 order=0;stop_error=0;c.cur_buf=NULL;supply=false;quiet=true;
 assert(!esp_cam_ctlr_dvp_start_trans(&c)&&order==7&&c.cur_buf==c.backup_buffer&&!gated);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-boundary-') as directory:
    work=Path(directory)
    for negative in cases(None, controls=('gate','fsm','fifo','start')):
        body=extract(controller_patched,'esp_cam_ctlr_dvp_start_trans')
        if negative:
            call={'gate':'cam_ll_stop','fsm':'cam_ll_reset','fifo':'cam_ll_fifo_reset','start':'cam_ll_start'}[negative]
            body=body.replace(f'    {call}(ctlr->hal.hw);', '')
        (work/'test.c').write_text(TRANSFER_STUBS+body+TRANSFER_TEST)
        exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        '-Wno-unused-function',str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(negative),result.stderr.decode()
print('Continuous capture: PASS (gate receiver, drain/stop DMA, reset frame FSM/FIFO, arm DMA, start receiver; failure retains ownership)')

# Compile the real worker recovery together with the real native stop/start.
# The shim exposes only capture HAL/DMA operations, so sensor reopen or buffer
# allocation cannot accidentally become part of this recovery path.
import re
RESUME_STUBS = EOF_STUBS.replace('static int stop_error;', 'static int stop_error,start_error;').replace(
    '++rearmed;c->cur_buf=(void*)1;', '++rearmed;if(start_error)return start_error;c->cur_buf=(void*)1;') + r'''
#define CAP_DVP_PERIPH_NUM 1
#define ESP_ERR_NOT_FOUND 0x105
static struct {int mutex;esp_cam_ctlr_dvp_cam_t *ctlrs[1];} s_platform;
static bool locked,source_stopped=true;
static unsigned source_resets,fifo_resets,source_starts,last_started_reset;
static void _lock_acquire(int *lock){assert(lock==&s_platform.mutex&&!locked);locked=true;}
static void _lock_release(int *lock){assert(lock==&s_platform.mutex&&locked);locked=false;}
static void cam_hal_stop_streaming(void *hal){assert(hal);source_stopped=capture_gated=true;}
static void cam_ll_reset(void *hw){assert(hw&&locked&&source_stopped&&s_platform.ctlrs[0]->dvp_fsm==ESP_CAM_CTLR_DVP_CAM_FSM_ENABLED);++source_resets;}
static void cam_ll_fifo_reset(void *hw){assert(hw&&locked&&source_stopped&&source_resets==fifo_resets+1);++fifo_resets;}
static void cam_ll_start(void *hw){assert(hw&&locked&&source_stopped&&source_resets==fifo_resets&&source_resets>last_started_reset);last_started_reset=source_resets;source_stopped=false;++source_starts;}
'''
RESUME_TEST = r'''
int main(void){
 esp_cam_ctlr_dvp_cam_t c={.fb_size_in_bytes=614400,.hal.hw=(void*)1,.dvp_fsm=ESP_CAM_CTLR_DVP_CAM_FSM_STARTED};
 s_platform.ctlrs[0]=&c;
 rearm_source=cam_ll_start;
 assert(!factory_camera_dvp_halted()&&factory_camera_dvp_resume_halted()==ESP_ERR_NOT_FOUND&&!stops&&!locked);
 factory_dvp_trace.halted_mask=factory_dvp_trace.valid_mask=1;c.cur_buf=(void*)1;stop_error=99;
 assert(factory_camera_dvp_halted()&&factory_camera_dvp_resume_halted()==99);
 assert(factory_dvp_trace.halted_mask==1&&factory_dvp_trace.valid_mask==1&&!source_resets&&!fifo_resets&&!rearmed&&!locked);
 stop_error=0;assert(factory_camera_dvp_resume_halted()==0);
 assert(!factory_camera_dvp_halted()&&!factory_dvp_trace.valid_mask&&factory_dvp_trace.resyncs==1);
 assert(c.dvp_fsm==ESP_CAM_CTLR_DVP_CAM_FSM_STARTED&&c.cur_buf==(void*)1&&source_starts==1&&s_platform.ctlrs[0]==&c&&!locked);
 factory_dvp_trace.halted_mask=1;source_stopped=true;start_error=77;
 assert(factory_camera_dvp_resume_halted()==77&&factory_camera_dvp_halted()&&factory_dvp_trace.resyncs==1&&source_starts==1&&!locked);
 start_error=0;assert(factory_camera_dvp_resume_halted()==0&&factory_dvp_trace.resyncs==2&&source_starts==2&&!factory_camera_dvp_halted());
 factory_dvp_trace.halted_mask=1;source_stopped=true;c.dvp_fsm=ESP_CAM_CTLR_DVP_CAM_FSM_ENABLED;
 unsigned before=stops;assert(factory_camera_dvp_resume_halted()==0&&stops==before&&source_starts==3);
 factory_dvp_trace.halted_mask=1;s_platform.ctlrs[0]=NULL;
 assert(factory_camera_dvp_resume_halted()==ESP_ERR_NOT_FOUND&&!locked);
 return 0;
}
'''
trace_type = re.search(r'static COREDUMP_DRAM_ATTR volatile struct \{.*?\} factory_dvp_trace;', controller_patched, re.S).group()
resume = extract(controller_patched, 'factory_camera_dvp_resume_halted')
controls = (('esp_cam_ctlr_dvp_cam_stop(handle)', 'ESP_OK'),
            ('cam_ll_reset(ctlr->hal.hw);', '(void)0;'),
            ('factory_dvp_trace.halted_mask |= bit;', '(void)bit;'))
with tempfile.TemporaryDirectory(prefix='factory-capture-resync-') as directory:
    work=Path(directory)
    for mutation in cases(None, controls=controls):
        body=resume.replace(*mutation) if mutation else resume
        assert not mutation or body!=resume
        unit=work/'test.c';exe=work/'test'
        unit.write_text(RESUME_STUBS+trace_type+
            extract(controller_patched,'esp_cam_ctlr_dvp_cam_start')+
            extract(controller_patched,'esp_cam_ctlr_dvp_cam_stop')+
            extract(controller_patched,'factory_camera_dvp_halted')+body+RESUME_TEST)
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        '-Wno-unused-function',str(unit),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(mutation),result.stderr.decode()
print('Capture resynchronization: PASS (native DMA stop before FIFO reset/rearm/source start, retained sensor/buffers, failures and negative controls)')

# Polling observes activity on the first valid frame and first timeout only.
# It never drives a pin or changes capture; a quiet signal must stay quiet.
SIGNAL_STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#define FACTORY_CAMERA_SIGNAL_TRACE 1
#define COREDUMP_DRAM_ATTR
#define ESP_LOGW(...) ((void)0)
#define GPIO_NUM_17 17
#define GPIO_NUM_55 55
#define GPIO_NUM_19 19
#define GPIO_NUM_53 53
#define GPIO_NUM_48 48
#define GPIO_NUM_60 60
typedef int gpio_num_t;
static struct {struct {uint32_t val;} out1;} GPIO={.out1.val=1U<<21};
static unsigned tick,dumps;static bool quiet;
static int64_t esp_timer_get_time(void){return (int64_t)++tick*1000;}
static int gpio_get_level(int pin){return quiet ? 0 : pin==17 ? tick&1 : pin==55 ? (tick>>5)&1 : 0;}
static int gpio_dump_io_configuration(FILE *out,uint64_t mask){
 assert(out==stdout&&mask==((UINT64_C(1)<<17)|(UINT64_C(1)<<55)|(UINT64_C(1)<<19)|(UINT64_C(1)<<53)|(UINT64_C(1)<<48)|(UINT64_C(1)<<60)));
 ++dumps;return 0;
}
'''
SIGNAL_TEST = r'''
int main(void){
 factory_camera_dvp_snapshot_signals(false);
 assert(factory_dvp_trace.signal_samples[0]>=150&&factory_dvp_trace.signal_us[0]>=150000);
 assert(factory_dvp_trace.signal_edges[0][0]>100&&factory_dvp_trace.signal_edges[0][1]>2);
 assert(factory_dvp_trace.signal_edges[0][2]==0&&factory_dvp_trace.signal_high[0][2]==0&&dumps==1);
 assert(factory_dvp_trace.signal_outputs[0]==1&&GPIO.out1.val==(1U<<21));
 const unsigned before=tick;factory_camera_dvp_snapshot_signals(false);assert(tick==before&&dumps==1);
 quiet=true;factory_camera_dvp_snapshot_signals(true);
 assert(factory_dvp_trace.signal_samples[1]>=150&&factory_dvp_trace.signal_samples[0]>=150&&dumps==2);
 for(unsigned i=0;i<3;++i)assert(!factory_dvp_trace.signal_edges[1][i]&&!factory_dvp_trace.signal_high[1][i]);
 assert(atomic_load(&factory_dvp_trace.signal_ready)==3);
 char json[512];int n=factory_camera_dvp_signal_diagnostics(json,sizeof(json));
 assert(n>0&&n<(int)sizeof(json)&&strstr(json,"\"ready\":3")&&strstr(json,"\"outputs\":[1,1]"));
 assert(factory_camera_dvp_signal_diagnostics(json,8)>=8);
 return 0;
}
'''
signal = extract(controller_patched, 'factory_camera_dvp_snapshot_signals')
mutations = (('level != previous[i]', 'level == previous[i]'),
             ('timeout ? 1U : 0U', 'timeout ? 0U : 1U'),
             ('if (atomic_load_explicit(&factory_dvp_trace.signal_ready, memory_order_acquire) & (1U << index)) return;', ''))
with tempfile.TemporaryDirectory(prefix='factory-camera-signals-') as directory:
    work=Path(directory)
    for mutation in cases(None, controls=mutations):
        body=signal.replace(*mutation) if mutation else signal
        assert not mutation or body!=signal
        (work/'test.c').write_text(SIGNAL_STUBS+trace_type+body+extract(controller_patched,'factory_camera_dvp_signal_diagnostics')+SIGNAL_TEST)
        exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(mutation),result.stderr.decode()
print('Signal observation: PASS (active/quiet inputs, first observation retained, no pin writes and negative controls)')

# A dequeue timeout must preserve the very first transfer's registers even if
# the application later reopens the camera. Observation must not touch HW.
SNAPSHOT_STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define ESP_OK 0
#define CAP_DVP_PERIPH_NUM 1
#define GDMA_LL_AXI_GROUP_START_ID 1
#define COREDUMP_DRAM_ATTR
#define GPIO_NUM_17 17
#define GPIO_NUM_55 55
#define GPIO_NUM_19 19
#define GPIO_NUM_53 53
#define GPIO_NUM_48 48
typedef struct {uint32_t val;} reg_t;
typedef struct {
 struct {struct {reg_t ena;} intr;struct {reg_t in_link1,in_state,infifo_status,in_conf0;} conf;} in[3];
 reg_t infifo_status1_chn[3];
} axi_dma_dev_t;
static axi_dma_dev_t mock_axi;
#define AXI_DMA_LL_GET_HW(i) (&mock_axi)
typedef struct {reg_t cam_ctrl,cam_ctrl1,lc_dma_int_raw,cam_data_dbg;} cam_hw_t;
typedef struct {struct {void *dma_chan;unsigned desc_count;}dma;unsigned fb_size_in_bytes;struct {cam_hw_t *hw;}hal;} esp_cam_ctlr_dvp_cam_t;
static struct {int mutex;esp_cam_ctlr_dvp_cam_t *ctlrs[1];} s_platform;
static bool locked;static unsigned gpio_reads;
static void _lock_acquire(int *m){assert(m==&s_platform.mutex&&!locked);locked=true;}
static void _lock_release(int *m){assert(m==&s_platform.mutex&&locked);locked=false;}
static int gdma_get_group_channel_id(void *c,int *g,int *n){assert(c==(void*)7&&locked);*g=1;*n=1;return 0;}
static unsigned esp_cam_ctlr_dvp_dma_get_recv_size(void *d){assert(d&&locked);return 614464;}
static uint32_t axi_dma_ll_rx_get_interrupt_status(axi_dma_dev_t *d,int c,bool raw){assert(d==&mock_axi&&c==1&&raw&&locked);return 16;}
static bool axi_dma_ll_rx_is_reset_avail(axi_dma_dev_t *d,int c){assert(d==&mock_axi&&c==1&&locked);return true;}
static int gpio_get_level(int p){assert(locked);++gpio_reads;return p==17||p==53;}
static void factory_camera_dvp_snapshot_signals(bool timeout){assert(timeout&&locked);}
'''
SNAPSHOT_TEST = r'''
int main(void){
 cam_hw_t cam={{11},{12},{13},{14}};
 esp_cam_ctlr_dvp_cam_t c={.dma={(void*)7,153},.fb_size_in_bytes=614400,.hal={&cam}};
 s_platform.ctlrs[0]=&c;
 mock_axi.in[1].intr.ena.val=4;mock_axi.in[1].conf.in_link1.val=5;mock_axi.in[1].conf.in_state.val=6;
 mock_axi.in[1].conf.infifo_status.val=7;mock_axi.infifo_status1_chn[1].val=8;mock_axi.in[1].conf.in_conf0.val=9;
 const axi_dma_dev_t before=mock_axi;const cam_hw_t cam_before=cam;
 unsigned skipped=0;
#if FACTORY_CAMERA_SIGNAL_TRACE
 factory_dvp_trace.halted_mask=1;factory_camera_dvp_snapshot_timeout(999);
 assert(factory_dvp_trace.timeout_count==1&&!factory_dvp_trace.timeout_ms&&!gpio_reads&&!locked);
 factory_dvp_trace.halted_mask=0;skipped=1;
#endif
 factory_camera_dvp_snapshot_timeout(1234);
 const uint32_t expected[]={614464,614400,153,16,4,5,6,7,8,9,1,11,12,13,14,9};
 assert(factory_dvp_trace.timeout_count==skipped+1&&factory_dvp_trace.timeout_ms==1234&&gpio_reads==5&&!locked);
 assert(!memcmp((const void*)factory_dvp_trace.timeout_regs,expected,sizeof(expected)));
 assert(!memcmp(&mock_axi,&before,sizeof(mock_axi))&&!memcmp(&cam,&cam_before,sizeof(cam)));
 mock_axi.in[1].conf.in_state.val=55;factory_camera_dvp_snapshot_timeout(2222);
 assert(factory_dvp_trace.timeout_count==skipped+2&&factory_dvp_trace.timeout_ms==1234&&gpio_reads==5&&!locked);
 assert(!memcmp((const void*)factory_dvp_trace.timeout_regs,expected,sizeof(expected)));
 s_platform.ctlrs[0]=NULL;factory_camera_dvp_snapshot_timeout(3333);
 assert(factory_dvp_trace.timeout_count==skipped+2&&!locked);
 return 0;
}
'''
snapshot = extract(controller_patched, 'factory_camera_dvp_snapshot_timeout')
mutations = (('if (factory_dvp_trace.timeout_ms) break;', ''),
             ('= esp_cam_ctlr_dvp_dma_get_recv_size(&ctlr->dma);', '= 0;'),
             ('factory_dvp_trace.timeout_ms = now_ms;', 'hw->in[channel].conf.in_conf0.val = 0; factory_dvp_trace.timeout_ms = now_ms;'))
with tempfile.TemporaryDirectory(prefix='factory-camera-timeout-') as directory:
    work=Path(directory)
    for observation,mutation in [(v,m) for v in (0,1) for m in cases(None,controls=mutations)]:
        body=snapshot.replace(*mutation) if mutation else snapshot
        assert not mutation or body!=snapshot
        (work/'test.c').write_text(SNAPSHOT_STUBS+trace_type+body+SNAPSHOT_TEST)
        exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),f'-DFACTORY_CAMERA_SIGNAL_TRACE={observation}','-std=c11','-O2','-Wall','-Wextra','-Werror',
                        '-Wno-unused-function',str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(mutation),result.stderr.decode()
print('Timeout snapshot: PASS (first failure retained, diagnostic intentional-halt skip, current lengths/interrupts/CAM/pins, read-only hardware and negative controls)')

# Exercise the real SDK interrupt dispatcher with the production registration.
# A full chain without EOF must wake the video consumer with an invalid frame,
# once only, while retaining the sensor/controller and waiting for safe resume.
IRQ_STUBS = r'''
#define GDMA_LL_EVENT_RX_DONE 1
#define GDMA_LL_EVENT_RX_SUC_EOF 2
#define GDMA_LL_EVENT_RX_ERR_EOF 4
#define GDMA_LL_EVENT_RX_DESC_ERROR 8
#define GDMA_LL_EVENT_RX_DESC_EMPTY 16
#define GDMA_CHANNEL_DIRECTION_RX 0
static unsigned irq_pending,irq_enabled,irq_yields;
#define portYIELD_FROM_ISR() (++irq_yields)
typedef bool (*gdma_event_callback_t)(gdma_channel_handle_t,gdma_event_data_t*,void*);
typedef struct {gdma_event_callback_t on_recv_eof,on_descr_err,on_recv_done,on_descr_empty;} gdma_rx_event_callbacks_t;
typedef struct {int unused;} gdma_hal_context_t;
typedef struct {gdma_hal_context_t hal;} gdma_group_t;
typedef struct {gdma_group_t *group;int pair_id;} gdma_pair_t;
typedef struct {gdma_pair_t *pair;} gdma_base_t;
typedef struct {gdma_base_t base;gdma_rx_event_callbacks_t cbs;void *user_data;} gdma_rx_channel_t;
static uint32_t gdma_hal_read_intr_status(gdma_hal_context_t *h,int c,int dir,bool raw){assert(h&&c==1&&dir==0&&raw);return irq_pending;}
static void gdma_hal_clear_intr(gdma_hal_context_t *h,int c,int dir,uint32_t bits){assert(h&&c==1&&dir==0);irq_pending&=~bits;}
static uint32_t gdma_hal_get_eof_desc_addr(gdma_hal_context_t *h,int c,int dir,bool normal){assert(h&&c==1&&dir==0);(void)normal;return 0x1000;}
'''
IRQ_TEST = r'''
static void raise_irq(gdma_rx_channel_t *channel,unsigned bits){
 irq_pending|=bits;if(irq_pending&irq_enabled)gdma_default_rx_isr(channel);
}
static void reset_case(esp_cam_ctlr_dvp_cam_t *c){
 memset((void*)&factory_dvp_trace,0,sizeof(factory_dvp_trace));
 rearmed=paused=delivered=stops=irq_pending=irq_yields=0;stop_error=0;capture_gated=false;
 c->cur_buf=(void*)1;c->pic_format_jpeg=false;c->bk_buffer_exposed=false;
 c->dvp_fsm=ESP_CAM_CTLR_DVP_CAM_FSM_STARTED;
}
int main(void){
 gdma_group_t group={0};gdma_pair_t pair={&group,1};
 esp_cam_ctlr_dvp_cam_t c={.fb_size_in_bytes=614400,.hal.hw=(void*)1,.backup_buffer=(void*)2,.cbs.on_trans_finished=finished};
 gdma_rx_channel_t channel={.base={&pair},.cbs=production_callbacks(),.user_data=&c};
 irq_enabled=(channel.cbs.on_recv_eof?6:0)|(channel.cbs.on_descr_err?8:0)|(channel.cbs.on_descr_empty?16:0);
 assert(irq_enabled==30);
 reset_case(&c);received=614464;raise_irq(&channel,GDMA_LL_EVENT_RX_DESC_EMPTY);
 assert(stops==1&&capture_gated&&factory_dvp_trace.halted_mask==1&&factory_dvp_trace.faulted_mask==1);
 assert(factory_dvp_trace.desc_faults==1&&factory_dvp_trace.desc_bytes==614464&&delivered==1&&!last_bytes&&!rearmed&&irq_yields==1);
 raise_irq(&channel,GDMA_LL_EVENT_RX_DESC_EMPTY|GDMA_LL_EVENT_RX_SUC_EOF);
 assert(stops==1&&delivered==1&&!rearmed&&!irq_pending);
 reset_case(&c);received=123;raise_irq(&channel,GDMA_LL_EVENT_RX_DESC_ERROR|GDMA_LL_EVENT_RX_SUC_EOF);
 assert(stops==1&&delivered==1&&!last_bytes&&factory_dvp_trace.desc_faults==1);
 reset_case(&c);stop_error=0x107;raise_irq(&channel,GDMA_LL_EVENT_RX_DESC_EMPTY|GDMA_LL_EVENT_RX_SUC_EOF);
 assert(stops==1&&!delivered&&!rearmed&&!factory_dvp_trace.halted_mask&&factory_dvp_trace.faulted_mask==1);
 assert(factory_dvp_trace.stop_timeouts==1&&c.cur_buf==(void*)1&&capture_gated);
 reset_case(&c);c.cur_buf=c.backup_buffer;raise_irq(&channel,GDMA_LL_EVENT_RX_DESC_EMPTY);
 assert(factory_dvp_trace.halted_mask==1&&!delivered&&!rearmed);
 reset_case(&c);c.cur_buf=c.backup_buffer;c.bk_buffer_exposed=true;c.pic_format_jpeg=true;
 raise_irq(&channel,GDMA_LL_EVENT_RX_DESC_EMPTY);assert(delivered==1&&!last_bytes&&factory_dvp_trace.halted_mask==1);
 return 0;
}
'''
registration = re.search(r'gdma_rx_event_callbacks_t cbs = \{.*?\n    \};',controller_patched,re.S).group()
dispatch = extract((sdk/'components/esp_driver_dma/src/gdma.c').read_text(),'gdma_default_rx_isr')
fault = extract(controller_patched,'esp_cam_ctlr_recv_fault_impl')
eof = extract(controller_patched,'esp_cam_ctlr_recv_frame_done_impl')
with tempfile.TemporaryDirectory(prefix='factory-camera-terminal-') as directory:
    work=Path(directory)
    for negative in cases(0, controls=(1,2,3,4,5)):
        reg=registration;f=fault;e=eof
        if negative==1:reg=reg.replace('        .on_descr_empty = esp_cam_ctlr_recv_fault_isr,','')
        if negative==2:reg=reg.replace('        .on_descr_err = esp_cam_ctlr_recv_fault_isr,','')
        if negative==3:f=f.replace('.received_size = 0,','.received_size = ctlr->fb_size_in_bytes,')
        if negative==4:e=e.replace(' | factory_dvp_trace.faulted_mask','')
        if negative==5:reg=reg.replace('.on_descr_empty = esp_cam_ctlr_recv_fault_isr,','.on_descr_empty = esp_cam_ctlr_recv_frame_done_isr,')
        unit=EOF_STUBS+IRQ_STUBS+trace_type+patcher.CONTROLLER_ISR_FENCE+f+extract(controller_patched,'esp_cam_ctlr_dvp_get_recved_size')+e+dispatch
        unit+='\nstatic gdma_rx_event_callbacks_t production_callbacks(void){'+reg+'return cbs;}\n'+IRQ_TEST
        (work/'test.c').write_text(unit);exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function',str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(negative),result.stderr.decode()
print('Terminal DMA events: PASS (real SDK dispatcher/registration, NULL events, exhausted chain, descriptor errors, late EOF, safe invalid-frame delivery, unsafe/backup ownership and negative controls)')

# Native stop must wait for a callback already using the controller; after it
# returns, even a pending EOF/fault must not rearm any DMA or receiver.
FENCE_STUBS = r'''
#include <pthread.h>
#include <stdatomic.h>
#include <time.h>
static pthread_mutex_t control_lock=PTHREAD_MUTEX_INITIALIZER;
#undef portENTER_CRITICAL
#undef portEXIT_CRITICAL
#define portENTER_CRITICAL(p) ((void)(p),pthread_mutex_lock(&control_lock))
#define portEXIT_CRITICAL(p) ((void)(p),pthread_mutex_unlock(&control_lock))
static atomic_bool callback_entered,release_callback,stop_attempted,stop_done;
static void pause_ms(unsigned ms){struct timespec t={ms/1000,(long)(ms%1000)*1000000};nanosleep(&t,NULL);}
static void cam_hal_stop_streaming(void *h){assert(h);capture_gated=true;}
static bool blocking_finished(void *b,esp_cam_ctlr_trans_t *t,void *ctx){
 atomic_store(&callback_entered,true);
 while(!atomic_load(&release_callback))pause_ms(1);
 return finished(b,t,ctx);
}
'''
FENCE_TEST = r'''
static void *interrupt_thread(void *arg){gdma_event_data_t e={0};assert(esp_cam_ctlr_recv_frame_done_isr(NULL,&e,arg));return NULL;}
static void *stop_thread(void *arg){atomic_store(&stop_attempted,true);assert(esp_cam_ctlr_dvp_cam_stop(arg)==0);atomic_store(&stop_done,true);return NULL;}
int main(void){
 esp_cam_ctlr_dvp_cam_t c={.fb_size_in_bytes=614400,.hal.hw=(void*)1,.dvp_fsm=ESP_CAM_CTLR_DVP_CAM_FSM_STARTED,
  .cur_buf=(void*)1,.backup_buffer=(void*)2,.cbs.on_trans_finished=blocking_finished};
 received=614400;pthread_t irq,stop;
 assert(!pthread_create(&irq,NULL,interrupt_thread,&c));
 while(!atomic_load(&callback_entered))pause_ms(1);
 assert(!pthread_create(&stop,NULL,stop_thread,&c));
 while(!atomic_load(&stop_attempted))pause_ms(1);
 pause_ms(40);assert(!atomic_load(&stop_done));
 atomic_store(&release_callback,true);assert(!pthread_join(irq,NULL)&&!pthread_join(stop,NULL));
 assert(atomic_load(&stop_done)&&capture_gated&&c.dvp_fsm==ESP_CAM_CTLR_DVP_CAM_FSM_ENABLED);
 const unsigned old_stops=stops,old_rearmed=rearmed,old_delivered=delivered,old_paused=paused;
 gdma_event_data_t e={0};assert(!esp_cam_ctlr_recv_frame_done_isr(NULL,&e,&c));
 assert(!esp_cam_ctlr_recv_fault_isr(NULL,NULL,&c));
 assert(stops==old_stops&&rearmed==old_rearmed&&delivered==old_delivered&&paused==old_paused&&capture_gated);
 return 0;
}
'''
fence=patcher.CONTROLLER_ISR_FENCE
with tempfile.TemporaryDirectory(prefix='factory-camera-stop-fence-') as directory:
    work=Path(directory)
    for negative in cases(0, controls=(1,2)):
        body=fence
        if negative==1:
            body=body.replace('portENTER_CRITICAL_ISR(&ctlr->spinlock);','(void)ctlr;').replace('portEXIT_CRITICAL_ISR(&ctlr->spinlock);','(void)ctlr;')
        if negative==2:body=body.replace('ctlr->dvp_fsm == ESP_CAM_CTLR_DVP_CAM_FSM_STARTED','true')
        unit=EOF_STUBS+FENCE_STUBS+trace_type+body+fault+extract(controller_patched,'esp_cam_ctlr_dvp_get_recved_size')+eof
        unit+=extract(controller_patched,'esp_cam_ctlr_dvp_cam_stop')+FENCE_TEST
        (work/'test.c').write_text(unit);exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread',str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True,timeout=5)
        assert bool(result.returncode)==bool(negative),result.stderr.decode()
print('Capture stop fence: PASS (real callback/stop overlap, no late rearm after stop, mutex/state negative controls)')

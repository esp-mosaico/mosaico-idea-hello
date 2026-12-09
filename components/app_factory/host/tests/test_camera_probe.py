#!/usr/bin/env python3
"""Exercise bounded sensor diagnostics without consuming a capture buffer."""
import os
import re
from pathlib import Path
from _support import read_backend
from _support import component_includes
import subprocess
import tempfile
from _support import cases

component = Path(__file__).resolve().parents[2]
HEADERS = {
    'esp_err.h': '''#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_RESPONSE 0x108
#define ESP_ERR_NOT_SUPPORTED 0x106
''',
    'esp_cam_sensor_types.h': '''#pragma once
#include <stdint.h>
typedef struct {uint16_t pid;} esp_cam_sensor_id_t;
typedef struct {uint32_t regaddr,value;} esp_cam_sensor_reg_val_t;
#define ESP_CAM_SENSOR_IOC_G_CHIP_ID 1
#define ESP_CAM_SENSOR_IOC_G_REG 2
#define ESP_CAM_SENSOR_IOC_S_REG 3
#define ESP_CAM_SENSOR_IOC_S_TEST_PATTERN 4
''',
    'esp_rom_crc.h': '#pragma once\n#include <stdint.h>\nuint32_t esp_rom_crc32_le(uint32_t,const void*,uint32_t);\n',
    'esp_video_device.h': '#pragma once\n#define ESP_VIDEO_DVP_DEVICE_NAME "/dev/video2"\n',
    'esp_video_ioctl.h': '''#pragma once
#define V4L2_CTRL_CLASS_ESP_CAM_IOCTL 100
#define VIDIOC_S_EXT_CTRLS 101
#define VIDIOC_G_EXT_CTRLS 102
#define VIDIOC_S_DQBUF_TIMEOUT 103
struct v4l2_ext_control {unsigned id,size;void *p_u8;};
struct v4l2_ext_controls {unsigned ctrl_class,count;struct v4l2_ext_control *controls;};
''',
}
TEST = r'''
#include <assert.h>
#include <stdarg.h>
#include <string.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <sys/time.h>
#include "factory_camera_probe.h"
#include "factory_camera_preview.h"
#include "esp_cam_sensor_types.h"
#include "esp_video_ioctl.h"
static unsigned opens,closes,ops,fail_at,crc_calls,refs=1;
static unsigned capture_timeout=FACTORY_CAMERA_FRAME_TIMEOUT_MS;
static bool fail_open,bad_readback,pattern;
static uint8_t phase=0xb2;static uint16_t pid=0xda4a;
static uint8_t raw[640*480*2],rgb[FACTORY_CAMERA_WIDTH*FACTORY_CAMERA_HEIGHT*2];
int factory_test_open(const char *path,int flags,...){
 assert(!strcmp(path,"/dev/video2")&&flags==O_RDWR);++opens;
 if(fail_open)return -1;++refs;capture_timeout=UINT32_MAX;return 7;
}
int factory_test_close(int fd){assert(fd==7&&refs==2);assert(fail_at==1||capture_timeout==1000);--refs;++closes;return 0;}
int factory_test_ioctl(int fd,unsigned long request,...){
 assert(fd==7&&refs==2);va_list ap;va_start(ap,request);
 void *arg=va_arg(ap,void*);va_end(ap);++ops;if(ops==fail_at)return -1;
 if(request==VIDIOC_S_DQBUF_TIMEOUT){
  const struct timeval *t=arg;assert(t->tv_sec==1&&t->tv_usec==0);
  capture_timeout=1000;return 0;
 }
 assert(capture_timeout==1000);struct v4l2_ext_controls *cs=arg;
 assert(cs->ctrl_class==100&&cs->count==1);
 struct v4l2_ext_control *c=cs->controls;
 if(c->id==ESP_CAM_SENSOR_IOC_G_CHIP_ID){
  assert(request==VIDIOC_G_EXT_CTRLS&&c->size==sizeof(esp_cam_sensor_id_t));
  ((esp_cam_sensor_id_t*)c->p_u8)->pid=pid;
 }else if(c->id==ESP_CAM_SENSOR_IOC_G_REG){
  esp_cam_sensor_reg_val_t *r=c->p_u8;assert(request==VIDIOC_G_EXT_CTRLS&&r->regaddr==0x3640);
  r->value=bad_readback?phase^1:phase;
 }else if(c->id==ESP_CAM_SENSOR_IOC_S_REG){
  esp_cam_sensor_reg_val_t *r=c->p_u8;assert(request==VIDIOC_S_EXT_CTRLS&&r->regaddr==0x3640&&r->value<=255);
  phase=(uint8_t)r->value;
 }else{
  assert(c->id==ESP_CAM_SENSOR_IOC_S_TEST_PATTERN&&request==VIDIOC_S_EXT_CTRLS&&c->size==sizeof(int));
  int enabled=*(int*)c->p_u8;assert(enabled==0||enabled==1);pattern=enabled!=0;
 }
 return 0;
}
uint32_t esp_rom_crc32_le(uint32_t initial,const void *data,uint32_t bytes){
 assert(initial==0&&((data==raw&&bytes==sizeof(raw))||(data==rgb&&bytes==sizeof(rgb))));
 ++crc_calls;return bytes;
}
static void reset(void){opens=closes=ops=fail_at=0;fail_open=bad_readback=pattern=false;phase=0xb2;pid=0xda4a;assert(refs==1);}
int main(void){
 factory_camera_probe_t p={0};reset();factory_camera_probe_apply(&p,1,1);
 assert(!p.error&&p.pattern&&pattern&&p.saved&&p.original_phase==0xb2&&p.phase==0xb2&&opens==1&&closes==1&&refs==1);
 for(unsigned i=0;i<4;++i)factory_camera_probe_observe(&p,raw,sizeof(raw),rgb,sizeof(rgb),i);
 assert(!p.samples&&!crc_calls);
 factory_camera_probe_observe(&p,raw,sizeof(raw),rgb,sizeof(rgb),4);assert(p.samples==1&&crc_calls==2);
 factory_camera_probe_observe(&p,raw,sizeof(raw),rgb,sizeof(rgb),500);assert(p.samples==1&&crc_calls==2);
 factory_camera_probe_observe(&p,raw,sizeof(raw),rgb,sizeof(rgb),1004);
 factory_camera_probe_observe(&p,raw,sizeof(raw),rgb,sizeof(rgb),2004);
 factory_camera_probe_observe(&p,raw,sizeof(raw),rgb,sizeof(rgb),3004);assert(p.samples==3&&crc_calls==6);
 assert(p.raw_crc[2]==sizeof(raw)&&p.rgb_crc[2]==sizeof(rgb));
 factory_camera_probe_apply(&p,2,1);assert(!p.error&&phase==0xb1&&p.original_phase==0xb2&&p.pattern&&!p.samples);
 factory_camera_probe_apply(&p,3,0);assert(!p.error&&!pattern&&!p.pattern&&phase==0xb2);
 unsigned old=crc_calls;factory_camera_probe_observe(&p,raw,sizeof(raw),rgb,sizeof(rgb),4004);assert(crc_calls==old);
 const unsigned invalid[][2]={{0,0},{1,2},{2,4},{3,1},{255,255}};
 for(unsigned i=0;i<5;++i){reset();factory_camera_probe_apply(&p,invalid[i][0],invalid[i][1]);assert(p.error==ESP_ERR_INVALID_ARG&&!opens);}
 reset();fail_open=true;factory_camera_probe_apply(&p,1,1);assert(p.error==ESP_ERR_INVALID_STATE&&opens==1&&!closes&&refs==1);
 for(unsigned failure=1;failure<=4;++failure){reset();p=(factory_camera_probe_t){0};fail_at=failure;
  factory_camera_probe_apply(&p,1,1);assert(p.error==ESP_FAIL&&opens==1&&closes==1&&refs==1);
 }
 reset();pid=0;factory_camera_probe_apply(&p,1,1);assert(p.error==ESP_ERR_NOT_SUPPORTED&&ops==2&&closes==1);
 reset();p=(factory_camera_probe_t){0};bad_readback=true;factory_camera_probe_apply(&p,2,0);assert(p.error==ESP_ERR_INVALID_RESPONSE&&closes==1&&refs==1);
 char output[256];p=(factory_camera_probe_t){.saved=true,.generation=UINT32_MAX,.error=-123456789,.samples=3,.phase=255,.original_phase=255};
 for(unsigned i=0;i<3;++i)p.raw_crc[i]=p.rgb_crc[i]=UINT32_MAX;
 int n=factory_camera_probe_format(&p,output,sizeof(output));assert(n>0&&n<(int)sizeof(output)&&strstr(output,"4294967295"));
 assert(factory_camera_probe_format(&p,output,8)>=8);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-probe-') as directory:
    work = Path(directory)
    for name, text in HEADERS.items():
        (work/name).write_text(text)
    (work/'test.c').write_text(TEST)
    executable = work/'test'
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                    '-Dopen=factory_test_open','-Dclose=factory_test_close','-Dioctl=factory_test_ioctl',
                    '-I'+str(work),'-I'+str(component), *component_includes(),str(component/'factory_camera_probe.c'),str(work/'test.c'),
                    '-o',str(executable)],check=True)
    subprocess.run([str(executable)],check=True)
print('Camera probe: PASS (sensor allowlist, preserved phase bits, restore, secondary-reference cleanup, bounded CRC samples and JSON capacity)')

# Diagnostic failures must leave capture recovery to the owning worker.
factory_hw_backend=read_backend()
m=re.search(r'^(?:static )?void factory_hw_camera_debug_command\([^;{]*\)\n\{',factory_hw_backend,re.M)
assert m
end,depth=m.end(),1
while depth:
    depth+=(factory_hw_backend[end]=='{')-(factory_hw_backend[end]=='}');end+=1
command=factory_hw_backend[m.start():end]
COMMAND_TEST = r'''
#include <assert.h>
#include "factory_camera_probe.h"
#define FACTORY_PAGE_CAMERA 2
static struct {void *camera;bool camera_closing;unsigned active_page;factory_camera_probe_t camera_probe;} factory_hw_backend;
static int apply_error;static unsigned calls;
static void factory_hw_state_lock(void){}
static void factory_hw_state_unlock(void){}
void factory_camera_probe_apply(factory_camera_probe_t *p,unsigned mode,unsigned value){
 assert(mode==1&&value==1);++p->generation;++calls;p->error=apply_error;
}
'''
COMMAND_MAIN = r'''
int main(void){
 factory_hw_backend.camera=(void*)1;factory_hw_backend.active_page=2;factory_hw_camera_debug_command(0x101);
 assert(calls==1&&!factory_hw_backend.camera_closing&&!factory_hw_backend.camera_probe.error);
 apply_error=ESP_FAIL;factory_hw_camera_debug_command(0x101);
 assert(calls==2&&factory_hw_backend.camera_closing&&factory_hw_backend.camera_probe.error==ESP_FAIL);
 factory_hw_backend.camera_closing=false;factory_hw_backend.camera=0;factory_hw_camera_debug_command(0x101);
 assert(calls==2&&factory_hw_backend.camera_closing&&factory_hw_backend.camera_probe.error==ESP_ERR_INVALID_STATE);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-probe-command-') as directory:
    work=Path(directory)
    (work/'esp_err.h').write_text(HEADERS['esp_err.h'])
    for negative in cases(False, controls=(True,)):
        text=command
        if negative:
            text=text.replace('if (next.error != ESP_OK) { factory_hw_backend.camera_closing = true; }','')
        (work/'test.c').write_text(COMMAND_TEST+text+COMMAND_MAIN);exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        '-I'+str(work),'-I'+str(component), *component_includes(),str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==negative,result.stderr.decode()
print('Camera diagnostic recovery: PASS (worker schedules teardown before capture on control errors)')

source=(component/'factory_diagnostics.c').read_text()
match=re.search(r'^static esp_err_t camera_probe_rpc\([^;{]*\)\n\{',source,re.M)
assert match
end,depth=match.end(),1
while depth:
    depth+=(source[end]=='{')-(source[end]=='}');end+=1
rpc=source[match.start():end]
RPC_TEST=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "esp_err.h"
typedef struct {size_t payload_size;const uint8_t *payload;} esp_iris_rpc_request_t;
#define FACTORY_CMD_CAMERA_PATTERN 99
static unsigned commands,last_arg;
static void factory_backend_command(int cmd,uint32_t arg){assert(cmd==99);++commands;last_arg=arg;}
static int factory_backend_camera_probe_diagnostics(char *out,size_t cap){return snprintf(out,cap,"{\"ok\":1}");}
'''
RPC_MAIN=r'''
int main(void){
 uint8_t out[256],payload[3]={1,1,0};size_t size=0;
 esp_iris_rpc_request_t r={0};assert(!camera_probe_rpc(&r,out,sizeof(out),&size,NULL)&&!commands&&size==8);
 r.payload=payload;r.payload_size=2;assert(!camera_probe_rpc(&r,out,sizeof(out),&size,NULL)&&commands==1&&last_arg==257);
 unsigned before=commands;assert(camera_probe_rpc(&r,out,255,&size,NULL)==ESP_ERR_INVALID_SIZE&&commands==before);
 for(unsigned mode=1;mode<=3;++mode){payload[0]=mode;payload[1]=mode==1?2:mode==2?4:1;
  assert(camera_probe_rpc(&r,out,sizeof(out),&size,NULL)==ESP_ERR_INVALID_ARG&&commands==before);
 }
 payload[0]=255;payload[1]=0;assert(camera_probe_rpc(&r,out,sizeof(out),&size,NULL)==ESP_ERR_INVALID_ARG&&commands==before);
 r.payload_size=1;assert(camera_probe_rpc(&r,out,sizeof(out),&size,NULL)==ESP_ERR_INVALID_SIZE&&commands==before);
 r.payload_size=3;assert(camera_probe_rpc(&r,out,sizeof(out),&size,NULL)==ESP_ERR_INVALID_SIZE&&commands==before);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-probe-rpc-') as directory:
    work=Path(directory);(work/'esp_err.h').write_text(HEADERS['esp_err.h'])
    (work/'test.c').write_text(RPC_TEST+rpc+RPC_MAIN);executable=work/'test'
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                    '-I'+str(work),str(work/'test.c'),'-o',str(executable)],check=True)
    subprocess.run([str(executable)],check=True)
print('Camera probe RPC: PASS (read-only empty payload, bounded control schema, no action for invalid payload/capacity)')

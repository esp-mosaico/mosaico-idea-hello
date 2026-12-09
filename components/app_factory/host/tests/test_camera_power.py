#!/usr/bin/env python3
"""Verify the compiled CameraBoard power sequence and GPIO failure cleanup."""
import os
import importlib.util
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from _support import extract_function as sensor_function
from _support import extract_function as extract
from _support import cases

component = Path(__file__).resolve().parents[2]
stubs = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
typedef int esp_err_t;
typedef struct {uint64_t pin_bit_mask; int mode;} gpio_config_t;
typedef struct {int xclk_pin,xclk_freq_hz,pwdn_pin,reset_pin;} esp_cam_sensor_device_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define GPIO_MODE_OUTPUT 1
#define CONFIG_CAMERA_SC101IOT_POWER_ON_DELAY_US 12000
#define SC101IOT_ENABLE_OUT_XCLK(pin,hz) ((void)0)
#define SC101IOT_DISABLE_OUT_XCLK(pin) ((void)0)
static unsigned calls,fail_at,waited,used;
static int pins[16],values[16],levels[64];
static int gpio_config(const gpio_config_t *c){assert(c->mode==1&&c->pin_bit_mask);return ++calls==fail_at?ESP_FAIL:ESP_OK;}
static int gpio_set_level(int pin,int value){
 assert(pin==48||pin==53);assert(used<16);pins[used]=pin;values[used++]=value;
 if(++calls==fail_at)return ESP_FAIL;
 levels[pin]=value;return ESP_OK;
}
static void delay_ms(unsigned ms){waited+=ms*1000;}
static void esp_rom_delay_us(unsigned us){waited+=us;}
'''
tests = r'''
int main(void){
 esp_cam_sensor_device_t dev={.xclk_pin=-1,.pwdn_pin=48,.reset_pin=53};
 assert(sc101iot_power_on(&dev)==ESP_OK);
 assert(calls==6&&used==4&&waited>=52000);
 assert(pins[0]==48&&values[0]==1&&pins[1]==48&&values[1]==0);
 assert(pins[2]==53&&values[2]==0&&pins[3]==53&&values[3]==1);
 assert(levels[48]==0&&levels[53]==1);
 assert(sc101iot_power_off(&dev)==ESP_OK&&levels[48]==1&&levels[53]==0);
 for(unsigned failure=1;failure<=6;++failure){
  calls=used=waited=0;fail_at=failure;
  assert(sc101iot_power_on(&dev)==ESP_FAIL);
  assert(pins[used-2]==53&&values[used-2]==0&&pins[used-1]==48&&values[used-1]==1);
 }
 for(unsigned failure=1;failure<=2;++failure){
  calls=used=0;fail_at=failure;assert(sc101iot_power_off(&dev)==ESP_FAIL);
  assert(used==2&&pins[0]==53&&pins[1]==48);
 }
 /* The new BSP owns PWDN and passes NC, while sensor RESET stays active. */
 calls=used=waited=0;fail_at=0;dev.pwdn_pin=-1;dev.reset_pin=53;
 assert(sc101iot_power_on(&dev)==ESP_OK&&sc101iot_power_off(&dev)==ESP_OK);
 assert(calls==4&&used==3&&pins[0]==53&&pins[1]==53&&pins[2]==53);
 assert(waited>=32000);
 calls=used=0;fail_at=0;dev.pwdn_pin=dev.reset_pin=-1;
 assert(sc101iot_power_on(&dev)==ESP_OK&&sc101iot_power_off(&dev)==ESP_OK&&!calls);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-power-') as directory:
    root = Path(directory)
    (root/'test.c').write_text(stubs + (component/'factory_camera_power.inc').read_text() + tests)
    exe = root/'test'
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',str(root/'test.c'),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print('Camera power: PASS (active-high PWDN, hardware reset, standby sequence, GPIO failures, optional pins)')

project = component.parents[1]
spec = importlib.util.spec_from_file_location('camera_power_patch', project/'tools/patch_camera_power.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
sys.path.insert(0, str(project / 'tools'))
from factory_paths import managed_components
sc_source = (managed_components() / 'espressif__esp_cam_sensor/sensors/sc101iot/sc101iot.c').read_bytes()
sc_patched = patcher.patch_sc101iot(sc_source, (component / 'factory_camera_power.inc').read_text())
sc_expected = json.loads((project / 'tools/dependency-versions.json').read_text())['source_normalization']['sc101iot']['generated_sha256']
assert hashlib.sha256(sc_patched.encode()).hexdigest() == sc_expected

# Exercise the real detect entry so an overwritten configuration cannot make
# a passing standalone power-sequence test hide a missing board reset.
detect_begin = sc_patched.index('esp_cam_sensor_device_t *sc101iot_detect(')
detect_end = sc_patched.index('\n#if CONFIG_CAMERA_SC101IOT_AUTO_DETECT', detect_begin)
detect = sc_patched[detect_begin:detect_end]
detect_stubs = stubs.replace(
    'typedef struct {int xclk_pin,xclk_freq_hz,pwdn_pin,reset_pin;} esp_cam_sensor_device_t;',
    '''typedef struct {uint16_t pid;} esp_cam_sensor_id_t;
typedef struct {
 char *name;void *sccb_handle;int xclk_pin,xclk_freq_hz,pwdn_pin,reset_pin,sensor_port;
 const void *ops,*cur_format;esp_cam_sensor_id_t id;
} esp_cam_sensor_device_t;
typedef struct {void *sccb_handle;int xclk_pin,xclk_freq_hz,pwdn_pin,reset_pin,sensor_port;} esp_cam_sensor_config_t;''')
detect_stubs += r'''
#include <stdlib.h>
#define ESP_LOGE(...) ((void)0)
#define ESP_LOGI(...) ((void)0)
#define SC101IOT_SENSOR_NAME "SC101IOT"
#define SC101IOT_PID 0xda4a
static const int sc101iot_ops,sc101iot_format_info[1];
static int get_sc101iot_actual_format_index(void){return 0;}
static unsigned allocations;static bool fail_alloc;static int id_error,expected_reset;
static uint16_t sensor_pid=SC101IOT_PID;
static void *test_calloc(size_t n,size_t size){
 if(fail_alloc)return NULL;
 void *p=calloc(n,size);if(p)++allocations;return p;
}
static void test_free(void *p){if(p){assert(allocations);--allocations;free(p);}}
#define calloc test_calloc
#define free test_free
static int sc101iot_get_sensor_id(esp_cam_sensor_device_t *d,esp_cam_sensor_id_t *id){
 assert(d->reset_pin==expected_reset&&d->pwdn_pin==48&&d->sccb_handle==(void*)1);
 assert(levels[48]==0);
 if(expected_reset>=0)assert(levels[expected_reset]==1);
 id->pid=sensor_pid;return id_error;
}
'''
detect_tests = r'''
static void prepare(void){
 calls=used=waited=fail_at=0;fail_alloc=false;id_error=0;
 sensor_pid=SC101IOT_PID;expected_reset=53;memset(levels,0,sizeof(levels));
}
int main(void){
 esp_cam_sensor_config_t config={.sccb_handle=(void*)1,.reset_pin=53,.pwdn_pin=48,.xclk_pin=-1,.sensor_port=7};
 prepare();assert(!sc101iot_detect(NULL)&&!allocations);
 fail_alloc=true;assert(!sc101iot_detect(&config)&&!allocations);
 prepare();esp_cam_sensor_device_t *d=sc101iot_detect(&config);
 assert(d&&allocations==1&&d->reset_pin==53&&d->pwdn_pin==48&&d->sensor_port==7);
 assert(calls==6&&waited>=52000&&levels[53]==1&&levels[48]==0);
 assert(!sc101iot_power_off(d)&&levels[53]==0&&levels[48]==1);free(d);assert(!allocations);
 for(unsigned failure=1;failure<=6;++failure){
  prepare();fail_at=failure;assert(!sc101iot_detect(&config));
  assert(!allocations&&levels[53]==0&&levels[48]==1);
 }
 prepare();id_error=-1;assert(!sc101iot_detect(&config)&&!allocations&&levels[53]==0&&levels[48]==1);
 prepare();sensor_pid=0;assert(!sc101iot_detect(&config)&&!allocations&&levels[53]==0&&levels[48]==1);
 prepare();expected_reset=-1;config.reset_pin=-1;d=sc101iot_detect(&config);
 assert(d&&d->reset_pin==-1&&calls==3&&levels[48]==0);
 assert(!sc101iot_power_off(d));free(d);assert(!allocations);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-detect-') as directory:
    work = Path(directory)
    for negative in cases(False, controls=(True,)):
        body = detect.replace('dev->reset_pin = config->reset_pin;', 'dev->reset_pin = -1;') if negative else detect
        (work/'test.c').write_text('#include <string.h>\n'+detect_stubs+
                                  (component/'factory_camera_power.inc').read_text()+body+detect_tests)
        exe = work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        str(work/'test.c'),'-o',str(exe)],check=True)
        result = subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==negative,result.stderr.decode()
print('Camera detect: PASS (configured RESET reaches power sequence, optional reset, allocation/GPIO/ID failure cleanup)')

REG_STUBS = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
typedef int esp_err_t;typedef void *esp_sccb_io_handle_t;
typedef struct {void *sccb_handle;} esp_cam_sensor_device_t;
typedef struct {uint32_t regaddr,value;} esp_cam_sensor_reg_val_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define SC101IOT_REG_PAGE_SELECT 0xf0
#define ESP_CAM_SENSOR_IOC_SW_RESET 1
#define ESP_CAM_SENSOR_IOC_S_REG 2
#define ESP_CAM_SENSOR_IOC_S_STREAM 3
#define ESP_CAM_SENSOR_IOC_S_TEST_PATTERN 4
#define ESP_CAM_SENSOR_IOC_G_REG 5
#define ESP_CAM_SENSOR_IOC_G_CHIP_ID 6
#define SC101IOT_IO_MUX_LOCK(m) int m=0
#define SC101IOT_IO_MUX_UNLOCK(m) ((void)(m))
static uint8_t registers[65536],page;
static bool page_error;static unsigned data_calls;
static int esp_sccb_transmit_reg_a8v8(void *h,uint8_t reg,uint8_t value){
 assert(h);if(reg==0xf0){if(page_error)return -7;page=value;}
 else{++data_calls;registers[(unsigned)page*256+reg]=value;}return 0;
}
static int esp_sccb_transmit_receive_reg_a8v8(void *h,uint8_t reg,uint8_t *value){
 assert(h);++data_calls;*value=registers[(unsigned)page*256+reg];return 0;
}
static int sc101iot_soft_reset(esp_cam_sensor_device_t *d){assert(d);return 0;}
static int sc101iot_set_stream(esp_cam_sensor_device_t *d,int e){assert(d);(void)e;return 0;}
static int sc101iot_get_sensor_id(esp_cam_sensor_device_t *d,void *id){assert(d&&id);return 0;}
'''
REG_TEST = r'''
int main(void){
 esp_cam_sensor_device_t d={.sccb_handle=(void*)1};
 esp_cam_sensor_reg_val_t reg={.regaddr=0x3640,.value=0xa1};
 assert(!sc101iot_priv_ioctl(&d,ESP_CAM_SENSOR_IOC_S_REG,&reg));
 assert(registers[0x3640]==0xa1&&registers[0x40]==0&&page==0x36);
 page=0;reg.value=0;assert(!sc101iot_priv_ioctl(&d,ESP_CAM_SENSOR_IOC_G_REG,&reg));
 assert(reg.value==0xa1&&page==0x36);
 registers[0x100]=0x41;int enabled=1;
 assert(!sc101iot_priv_ioctl(&d,ESP_CAM_SENSOR_IOC_S_TEST_PATTERN,&enabled)&&registers[0x100]==0xc1);
 enabled=0;assert(!sc101iot_priv_ioctl(&d,ESP_CAM_SENSOR_IOC_S_TEST_PATTERN,&enabled)&&registers[0x100]==0x41);
 page_error=true;data_calls=0;uint8_t read=0;
 assert(sc101iot_read_a16v8(d.sccb_handle,0x3640,&read)==-7&&!data_calls);
 assert(sc101iot_write_a16v8(d.sccb_handle,0x3640,0)==-7&&!data_calls&&registers[0x3640]==0xa1);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-register-') as directory:
    work=Path(directory)
    names=('sc101iot_set_page','sc101iot_read','sc101iot_read_a16v8','sc101iot_write_a16v8',
           'sc101iot_write_reg_bits_a16v8','sc101iot_set_test_pattern','sc101iot_priv_ioctl')
    body='\n'.join(sensor_function(sc_patched,name) for name in names)
    for negative in cases(0, controls=(1, 2,)):
        source=body
        if negative==1:
            source=source.replace('sc101iot_write_a16v8(dev->sccb_handle, sensor_reg->regaddr, sensor_reg->value)',
                                  'esp_sccb_transmit_reg_a8v8(dev->sccb_handle, sensor_reg->regaddr, sensor_reg->value)')
        if negative==2:
            source=source.replace('    if (ret != ESP_OK) { return ret; }','')
        (work/'test.c').write_text(REG_STUBS+source+REG_TEST);exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==bool(negative),result.stderr.decode()
print('Camera register diagnostics: PASS (full page address, pattern bit preservation, failed-page no-transfer)')

# Execute the real mode setup after a table selects the original phase 3.
FORMAT_STUBS = REG_STUBS.replace(
    'typedef struct {void *sccb_handle;} esp_cam_sensor_device_t;',
    'typedef struct {const void *regs;unsigned regs_size;} esp_cam_sensor_format_t;\n'
    'typedef struct {void *sccb_handle;const esp_cam_sensor_format_t *cur_format;} esp_cam_sensor_device_t;') + r'''
#define ESP_CAM_SENSOR_NULL_POINTER_CHECK(t,d) do{if(!(d))return -9;}while(0)
#define ESP_CAM_SENSOR_ERR_FAILED_SET_FORMAT -8
#define SC101IOT_PCLK_DELAY_STEP 0U
#define ESP_LOGE(...) ((void)0)
#define ESP_LOGI(...) ((void)0)
typedef int sc101iot_reginfo_t;
static int format_regs,array_error;
static const esp_cam_sensor_format_t sc101iot_format_info[]={{&format_regs,1}};
static unsigned get_sc101iot_actual_format_index(void){return 0;}
static int sc101iot_write_array(void *h,sc101iot_reginfo_t *regs,unsigned size){
 assert(h&&regs==&format_regs&&size==1);registers[0x3640]=0xb3;return array_error;
}
'''
FORMAT_STUBS = re.sub(r'^static int sc101iot_(?:soft_reset|set_stream|get_sensor_id)[^\n]*\n', '', FORMAT_STUBS, flags=re.M)
FORMAT_TEST = r'''
int main(void){
 esp_cam_sensor_device_t d={.sccb_handle=(void*)1};
 assert(!sc101iot_set_format(&d,NULL)&&d.cur_format==sc101iot_format_info);
 assert(registers[0x3640]==0xb0);
 d.cur_format=NULL;array_error=-1;
 assert(sc101iot_set_format(&d,NULL)==-8&&!d.cur_format&&registers[0x3640]==0xb3);
 array_error=0;page_error=true;data_calls=0;
 assert(sc101iot_set_format(&d,NULL)==-8&&!d.cur_format&&!data_calls);
 page_error=false;assert(!sc101iot_set_format(&d,sc101iot_format_info)&&registers[0x3640]==0xb0);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-phase-') as directory:
    work=Path(directory)
    names=('sc101iot_set_page','sc101iot_read','sc101iot_read_a16v8','sc101iot_write_a16v8',
           'sc101iot_write_reg_bits_a16v8','sc101iot_set_format')
    body='\n'.join(sensor_function(sc_patched,name) for name in names)
    for negative in cases(False, controls=(True,)):
        text=body
        if negative:
            text=text.replace('ret = sc101iot_write_reg_bits_a16v8(dev->sccb_handle, 0x3640, 0, 2, SC101IOT_PCLK_DELAY_STEP);',
                              '(void)sc101iot_write_reg_bits_a16v8; ret = ESP_OK;')
        (work/'test.c').write_text(FORMAT_STUBS+text+FORMAT_TEST);exe=work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',str(work/'test.c'),'-o',str(exe)],check=True)
        result=subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==negative,result.stderr.decode()
print('Camera phase: PASS (real format entry, phase 0 after mode table, other bits preserved, SCCB failure)')

try:
    patcher.patch_sc101iot(sc_source + b'\n', (component / 'factory_camera_power.inc').read_text())
except ValueError:
    pass
else:
    raise AssertionError('Unreviewed SC101IOT source was accepted')
original = managed_components() / 'espressif__esp_cam_sensor/sensors/ov3640/ov3640.c'
source = original.read_bytes()
patched = patcher.patch_ov3640(source)


ov_stubs = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef int esp_err_t;
typedef int ov3640_reginfo_t;
typedef struct {const char *name;const void *regs;} esp_cam_sensor_format_t;
typedef struct {void *sccb_handle;const esp_cam_sensor_format_t *cur_format;int stream_status;} esp_cam_sensor_device_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_CAM_SENSOR_NULL_POINTER_CHECK(tag,p) do{if(!(p))return -2;}while(0)
#define ESP_RETURN_ON_FALSE(ok,err,...) do{if(!(ok))return err;}while(0)
#define ESP_LOGE(...) ((void)0)
#define ESP_LOGD(...) ((void)0)
#define OV3640_STREAM_ON 0
#define OV3640_STREAM_OFF 3
static esp_cam_sensor_format_t ov3640_format_info[]={{"VGA",(void*)1}};
static int array_error,read_error,write_error;
static uint8_t stream_register;
static int get_ov3640_actual_format_index(void){return 0;}
static void delay_ms(unsigned n){assert(n==10);}
static int ov3640_write_array(void *bus,ov3640_reginfo_t *regs){assert(bus&&regs);stream_register=0;return array_error;}
static int ov3640_read(void *bus,int reg,uint8_t *out){assert(bus&&reg==0x3086);*out=stream_register;return read_error;}
static int ov3640_write(void *bus,int reg,uint8_t value){assert(bus&&reg==0x3086);if(!write_error)stream_register=value;return write_error;}
'''
ov_tests = r'''
int main(void){
 esp_cam_sensor_device_t dev={.sccb_handle=(void*)1,.stream_status=1};
 assert(ov3640_set_format(&dev,NULL)==0&&stream_register==3&&dev.stream_status==0);
 assert(dev.cur_format==ov3640_format_info);
 assert(ov3640_set_stream(&dev,1)==0&&stream_register==0&&dev.stream_status==1);
 dev.cur_format=NULL;array_error=-1;assert(ov3640_set_format(&dev,NULL)==-1&&!dev.cur_format);array_error=0;
 read_error=-1;assert(ov3640_set_format(&dev,NULL)==-1&&!dev.cur_format);read_error=0;
 write_error=-1;assert(ov3640_set_format(&dev,NULL)==-1&&!dev.cur_format);write_error=0;
 assert(ov3640_set_format(&dev,NULL)==0&&stream_register==3);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-stream-') as directory:
    work = Path(directory)
    for text,negative in cases((patched, False), controls=((source.decode(), True),)):
        (work/'test.c').write_text(ov_stubs+extract(text,'ov3640_set_stream')+extract(text,'ov3640_set_format')+ov_tests)
        exe = work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',str(work/'test.c'),'-o',str(exe)],check=True)
        result = subprocess.run([str(exe)],capture_output=True)
        assert bool(result.returncode)==negative,result.stderr.decode()
print('OV3640 startup: PASS (format leaves output stopped, explicit stream-on, SCCB failures)')

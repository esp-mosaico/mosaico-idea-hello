#!/usr/bin/env python3
"""Exercise the actual descriptor parser and bounded, read-only CRC recheck."""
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
sys.path.insert(0, str(root/'tools'))
from factory_paths import vibe_root

bsp = Path(os.environ['MOSAICO_BSP_ROOT']) if os.environ.get('MOSAICO_BSP_ROOT') else vibe_root()/'submodule/esp-mosaico-bsp'
directory = bsp/'components/mosaico_module_mgr'
source = (directory/'mosaico_module_mgr.c').read_bytes()
spec = importlib.util.spec_from_file_location('descriptor_patch', root/'tools/patch_module_descriptor.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
patched = patcher.patch(source)
try:
    patcher.patch(source+b'\n')
except ValueError:
    pass
else:
    raise AssertionError('Unreviewed module manager was accepted')
assert patcher.REPLACEMENT in patched and patcher.ORIGINAL not in patched




STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "mosaico_module_mgr.h"
typedef void *i2c_master_dev_handle_t;
typedef uint32_t TickType_t;
#define pdMS_TO_TICKS(ms) (ms)
#define ESP_RETURN_ON_FALSE(ok,error,...) do{if(!(ok))return error;}while(0)
static unsigned reads,full_reads,short_reads,corrupt_reads,corrupt_offset,fail_read,read_cost;
static unsigned transport_failures,transport_error;
static TickType_t ticks;
static TickType_t xTaskGetTickCount(void){return ticks;}
static void vTaskDelay(TickType_t delay){assert(delay==1);ticks+=delay;}
static bool bad_magic,corrupt_short;
static const char *TAG="descriptor";
static void log_warning(const char *tag,const char *format,...){(void)tag;(void)format;}
#define ESP_LOGW log_warning
static uint8_t image[MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE];
static int i2c_master_transmit_receive(void *dev,const uint8_t *tx,size_t tn,uint8_t *rx,size_t rn,int timeout){
 assert(dev==(void*)1&&tn==1&&timeout==100);
 ++reads;ticks+=read_cost;assert(reads<=20);
 if(reads<=transport_failures)return transport_error;
 if(reads==fail_read)return ESP_ERR_NOT_FOUND;
 if(rn==sizeof(image)){
  assert(tx[0]==0);++full_reads;memcpy(rx,image,sizeof(image));
  if(full_reads<=corrupt_reads)rx[corrupt_offset]^=1;
 }else{
  assert(tx[0]==short_reads*8&&rn<=8&&tx[0]+rn<=sizeof(image));
  assert(rn==8||tx[0]+rn==sizeof(image));++short_reads;
  memcpy(rx,image+tx[0],rn);
  if(corrupt_short&&corrupt_offset>=tx[0]&&corrupt_offset<tx[0]+rn)rx[corrupt_offset-tx[0]]^=1;
 }
 if(bad_magic&&tx[0]==0)rx[0]=0;
 return ESP_OK;
}
'''
TEST = r'''
static void put_crc(unsigned offset,unsigned start,unsigned size){
 uint16_t crc=crc16(image+start,size);image[offset]=(uint8_t)crc;image[offset+1]=(uint8_t)(crc>>8);
}
static void prepare(void){
 memset(image,0,sizeof(image));memcpy(image,"ESP",3);image[3]=7;
 image[0x42]=3;image[0x44]=5;
 put_crc(0x34,0,0x34);put_crc(0x3e,0x36,8);put_crc(0x84,0x40,0x44);
 reads=full_reads=short_reads=corrupt_reads=fail_read=0;bad_magic=corrupt_short=false;ticks=0;read_cost=1;
 transport_failures=transport_error=0;
}
int main(void){
 uint8_t raw[sizeof(image)];mosaico_module_mgr_eeprom_v1_t out={0};int read_result=-1;
 prepare();assert(!read_verified_descriptor((void*)1,raw,&out,&read_result));
 assert(reads==1&&!read_result&&out.board_type==7&&out.param_length==3);
 /* A failed I2C transfer may be retried, but it never supplies descriptor
  * bytes. Persistent errors and invalid data after recovery still fail. */
 const unsigned transport_errors[]={ESP_ERR_TIMEOUT,ESP_ERR_INVALID_RESPONSE};
 for(unsigned i=0;i<2;++i){
  prepare();transport_failures=2;transport_error=transport_errors[i];
  assert(!read_verified_descriptor((void*)1,raw,&out,&read_result));
  assert(reads==3&&full_reads==1&&!short_reads&&!read_result&&out.board_type==7);
  prepare();transport_failures=3;transport_error=transport_errors[i];read_cost=100;
  assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==(int)transport_errors[i]);
  assert(reads==3&&!full_reads&&!short_reads&&read_result==(int)transport_errors[i]&&ticks==302);
  prepare();transport_failures=1;transport_error=transport_errors[i];bad_magic=true;
  assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==ESP_ERR_INVALID_RESPONSE);
  assert(reads==3&&full_reads==2&&!short_reads&&!read_result);
 }
 const unsigned offsets[]={0x20,0x3a,0x45};
 for(unsigned i=0;i<3;++i){
  prepare();corrupt_offset=offsets[i];corrupt_reads=2;
  assert(!read_verified_descriptor((void*)1,raw,&out,&read_result));
  assert(reads==3&&!read_result&&out.board_type==7);
  /* Three bad long transfers require an independently addressed, completely
   * CRC-validated short-read image. Persistent bad bytes remain invalid. */
  prepare();corrupt_offset=offsets[i];corrupt_reads=3;
  assert(!read_verified_descriptor((void*)1,raw,&out,&read_result));
  assert(reads==20&&full_reads==3&&short_reads==17&&!read_result);
  prepare();corrupt_offset=offsets[i];corrupt_reads=3;corrupt_short=true;
  assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==ESP_ERR_INVALID_CRC);
  assert(reads==20&&!read_result);
 }
 prepare();corrupt_reads=3;corrupt_offset=0x20;fail_read=4;
 assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==ESP_ERR_NOT_FOUND);
 assert(reads==4&&read_result==ESP_ERR_NOT_FOUND);
 prepare();corrupt_reads=3;corrupt_offset=0x20;read_cost=30;
 assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==ESP_ERR_TIMEOUT);
 assert(reads==12&&short_reads==9&&read_result==ESP_ERR_TIMEOUT);
 prepare();fail_read=1;
 assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==ESP_ERR_NOT_FOUND);
 assert(reads==1&&read_result==ESP_ERR_NOT_FOUND);
 prepare();corrupt_reads=1;corrupt_offset=0x20;fail_read=2;
 assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==ESP_ERR_NOT_FOUND);
 assert(reads==2&&read_result==ESP_ERR_NOT_FOUND);
 prepare();corrupt_reads=1;corrupt_offset=0;
 assert(!read_verified_descriptor((void*)1,raw,&out,&read_result));
 assert(reads==2&&!read_result&&out.board_type==7);
 prepare();bad_magic=true;
 assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==ESP_ERR_INVALID_RESPONSE);
 assert(reads==3&&!read_result);
 prepare();image[0x42]=65;put_crc(0x84,0x40,0x44);
 assert(read_verified_descriptor((void*)1,raw,&out,&read_result)==ESP_ERR_INVALID_SIZE);
 assert(reads==3&&!read_result);
 prepare();image[3]=0x16;put_crc(0x34,0,0x34);
 assert(!read_verified_descriptor((void*)1,raw,&out,&read_result));
 assert(reads==1&&out.board_type==0x16);
 return 0;
}
'''
errors = '''#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_INVALID_RESPONSE 0x108
#define ESP_ERR_INVALID_CRC 0x109
'''
macros = '\n'.join(line for line in patched.splitlines()
                   if line.startswith(('#define EEPROM_', '#define DESCRIPTOR_')))+'\n'
functions = '\n'.join(extract(patched, name) for name in (
    'read_le16', 'read_le32', 'crc16', 'parse_descriptor', 'read_eeprom',
    'read_short_descriptor', 'read_verified_descriptor'))
with tempfile.TemporaryDirectory(prefix='factory-descriptor-') as temporary:
    work = Path(temporary)
    (work/'esp_err.h').write_text(errors)
    controls = (
        ('attempt < 3U', 'attempt < 1U'),
        ('*read_result != ESP_ERR_TIMEOUT && *read_result != ESP_ERR_INVALID_RESPONSE',
         'true'),
        ('*read_result = read_short_descriptor(device, raw);',
         '*read_result = read_short_descriptor(device, raw); *read_result = ESP_ERR_INVALID_CRC;'),
        ('pdMS_TO_TICKS(DESCRIPTOR_SHORT_READ_BUDGET_MS)',
         'pdMS_TO_TICKS(DESCRIPTOR_SHORT_READ_BUDGET_MS * 10U)'),
        ('*read_result = read_short_descriptor(device, raw);\n        result = *read_result == ESP_OK ? parse_descriptor(raw, out) : *read_result;',
         '*read_result = read_short_descriptor(device, raw);\n        result = *read_result;'),
    )
    for control in cases(None, controls=controls):
        body = functions
        if control:
            before, after = control
            assert body.count(before) == 1, before
            body = body.replace(before, after)
        (work/'test.c').write_text(STUBS+macros+body+TEST)
        executable = work/'test'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        '-I'+str(work),'-I'+str(directory/'include'),str(work/'test.c'),'-o',str(executable)],check=True)
        result = subprocess.run([str(executable)],capture_output=True)
        assert bool(result.returncode) == bool(control), result.stderr.decode()
print('Descriptor recheck: PASS (full CRC, bounded short fallback, transport retries, persistent errors, deadline, type replacement)')

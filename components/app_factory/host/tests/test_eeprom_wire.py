#!/usr/bin/env python3
"""Probe the real EEPROM writer at 100Hz and 1000Hz, including a negative control."""
import os
from pathlib import Path
from _support import read_backend
from _support import component_includes
import subprocess
import tempfile
from _support import extract_function
from _support import cases

COMPONENT = Path(__file__).resolve().parents[2]
source = read_backend()


def function(name):
    return extract_function(source, name)


STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "factory_backend.h"
typedef int esp_err_t;
typedef void *i2c_master_dev_handle_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_RESPONSE 0x108
#define FACTORY_EEPROM_PAGE_SIZE 8U
#define EEPROM_PAGE_SIZE FACTORY_EEPROM_PAGE_SIZE
#define MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE 0x86U
#define MOSAICO_MODULE_MGR_EEPROM_MAGIC "ESP"
#define MOSAICO_MODULE_MGR_EEPROM_MAGIC_LEN 3U
#define pdMS_TO_TICKS(ms) ((ms)*TEST_TICK_HZ/1000U)
#define ESP_LOGE(...) ((void)0)
static struct {
 factory_snapshot_t state;factory_page_t active_page;bool eeprom_ready;
 uint8_t eeprom_image[0x86],eeprom_expected[0x86];
} factory_hw_backend;
static uint8_t device_bytes[256];
static bool busy;
static unsigned writes;
static void factory_hw_state_lock(void){}
static void factory_hw_state_unlock(void){}
static const char *esp_err_to_name(int error){(void)error;return "test error";}
static void vTaskDelay(unsigned ticks){
 /* A call just before the next tick can wait one tick less than requested. */
 assert(ticks>0 && (ticks-1U)*1000U/TEST_TICK_HZ>=5U);
 busy=false;
}
static int eeprom_open(size_t profile,factory_eeprom_slot_t slot,void **out,uint8_t *addr){
 assert(factory_eeprom_target_valid(profile,slot));*out=(void*)1;*addr=0x50+slot;return 0;
}
static int i2c_master_transmit(void *device,const uint8_t *page,size_t size,int timeout){
 assert(device&&timeout==100&&size>=2&&size<=9);
 if(busy)return ESP_ERR_INVALID_RESPONSE;
 assert((page[0]%8)+(size-1)<=8);
 memcpy(device_bytes+page[0],page+1,size-1);busy=true;++writes;return 0;
}
static int i2c_master_transmit_receive(void *device,const uint8_t *offset,size_t n,uint8_t *out,size_t size,int timeout){
 assert(device&&n==1&&*offset==0&&size==0x86&&timeout==100&&!busy);
 memcpy(out,device_bytes,size);return 0;
}
static int i2c_master_bus_rm_device(void *device){assert(device);return 0;}
'''

TESTS = r'''
int main(void){
 factory_hw_backend.active_page=factory_hw_backend.state.page=FACTORY_PAGE_EEPROM;factory_hw_backend.eeprom_ready=true;
 for(unsigned p=0;p<9;++p){
  const factory_eeprom_profile_info_t *profile=factory_eeprom_profile_info(p);
  for(unsigned side=0;side<2;++side){
   if(!factory_eeprom_target_valid(p,(factory_eeprom_slot_t)side))continue;
   memset(device_bytes,0xff,sizeof(device_bytes));busy=false;writes=0;
   factory_hw_eeprom_operation(true,factory_eeprom_target_token(p,(factory_eeprom_slot_t)side));
   assert(factory_hw_backend.state.eeprom_result==FACTORY_EEPROM_OK&&writes==17);
   assert(!memcmp(device_bytes,"ESP",3)&&device_bytes[3]==profile->type);
   assert(!strcmp((char*)device_bytes+0x14,profile->name));
   assert(!memcmp(device_bytes,factory_hw_backend.eeprom_expected,0x86));
   factory_hw_eeprom_operation(false,factory_eeprom_target_token(p,(factory_eeprom_slot_t)side));
   assert(factory_hw_backend.state.eeprom_result==FACTORY_EEPROM_OK&&writes==17);
  }
 }
 writes=0;factory_hw_eeprom_operation(true,factory_eeprom_target_token(0,FACTORY_EEPROM_SLOT_RIGHT));assert(!writes);
 factory_hw_backend.state.page=FACTORY_PAGE_HOME;factory_hw_eeprom_operation(true,0);assert(!writes);
 return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="factory-eeprom-wire-") as directory:
    root = Path(directory)
    (root / "esp_gsp.h").write_text("#pragma once\ntypedef void *esp_gsp_handle_t;\n")
    actual = STUBS + "\n" + "\n\n".join(function(name) for name in (
        "write_le16", "update_crc", "build_eeprom_image", "factory_hw_eeprom_operation")) + TESTS
    for rate, negative in cases((100, False), (1000, False), controls=((100, True),)):
        code = actual.replace("pdMS_TO_TICKS(10) + 1U", "pdMS_TO_TICKS(6)") if negative else actual
        (root / "test.c").write_text(code)
        executable = root / "test"
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-DTEST_TICK_HZ=" + str(rate), "-I" + str(root), "-I" + str(COMPONENT), *component_includes(),
                        str(root / "test.c"), str(COMPONENT / "factory_eeprom_profiles.c"), "-o", str(executable)], check=True)
        result = subprocess.run([str(executable)], capture_output=True)
        assert (result.returncode != 0) == negative, result.stderr.decode()
print("EEPROM wire contract: PASS (all 9 profiles, 8-byte pages, full readback, target guards, 100/1000Hz)")

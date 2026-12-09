#!/usr/bin/env python3
"""Run the actual probe through PM failures and a target stuck across reset."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
from _support import cases, extract_function

root = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location('probe_patch', root / 'tools/patch_i2c_lifecycle.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
sdk = Path(os.environ.get('FACTORY_TEST_IDF_PATH', str(Path.home() / '.espressif/esp-idf-pinned-7b9')))
patched = patcher.patch((sdk / 'components/esp_driver_i2c/i2c_master.c').read_bytes())
probe = extract_function(patched, 'i2c_master_probe')

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdatomic.h>
#include <string.h>
#define ESP_OK 0
#define ESP_ERR_INVALID_ARG 1
#define ESP_ERR_TIMEOUT 2
#define ESP_ERR_NOT_FOUND 3
#define ESP_FAIL 4
#define I2C_STATUS_IDLE 0
#define I2C_STATUS_DONE 1
#define I2C_STATUS_ACK_ERROR 2
#define I2C_STATUS_TIMEOUT 3
#define pdTRUE 1
#define portMAX_DELAY 100000
#define pdMS_TO_TICKS(n) (n)
#define DIM(a) (sizeof(a)/sizeof((a)[0]))
#define PERIPH_RCC_ATOMIC() for(int once=1;once;once=0)
#define I2C_TRANS_START_COMMAND {0}
#define I2C_TRANS_STOP_COMMAND {1}
#define I2C_LL_INTR_MASK 31
#define I2C_LL_MASTER_EVENT_INTR 31
#define ESP_LOGE(...) ((void)0)
#define ESP_RETURN_ON_FALSE(c,e,...) do {if(!(c))return (e);}while(0)
typedef int esp_err_t;
typedef int TickType_t;
typedef struct {void *dev;} i2c_hal_context_t;
typedef struct {i2c_hal_context_t hal;void *pm_lock;int clk_src,clk_src_freq_hz;} base_t;
typedef struct {struct {int op;} hw_cmd;} i2c_operation_t;
typedef struct {int device_address; i2c_operation_t *ops;unsigned cmd_count;} i2c_transaction_t;
typedef struct {
 base_t *base;void *bus_lock_mux;unsigned cmd_idx,trans_idx;
 bool trans_done,bypass_nack_log,contains_read;_Atomic int status;
 i2c_transaction_t i2c_trans;
} i2c_master_bus_t;
typedef i2c_master_bus_t *i2c_master_bus_handle_t;
static base_t base;
static i2c_master_bus_t bus;
static unsigned mutex,pm,acquires,releases,resets,sends,hardware_accesses;
static bool busy,target_stuck,deny_mutex;
static int acquire_error,release_error,reset_error,next_status;
static void owned(void){assert(mutex==1);}
static void hardware(void){
 owned();
#if CONFIG_PM_ENABLE
 assert(!base.pm_lock||pm==1);
#endif
 ++hardware_accesses;
}
static int xSemaphoreTake(void *s,int ticks){assert(!mutex);if(deny_mutex)return 0;++mutex;return 1;}
static int xSemaphoreGive(void *s){assert(mutex==1);--mutex;return 1;}
static int esp_pm_lock_acquire(void *lock){owned();++acquires;if(acquire_error)return acquire_error;assert(!pm);++pm;return 0;}
static int esp_pm_lock_release(void *lock){owned();++releases;assert(pm==1);--pm;return release_error;}
static bool i2c_ll_is_bus_busy(void *hw){hardware();return busy;}
static int s_i2c_hw_fsm_reset(i2c_master_bus_handle_t h,bool clear){
 hardware();assert(h==&bus&&clear);++resets;
 if(reset_error)return reset_error;
 busy=target_stuck=false;return ESP_OK;
}
static void i2c_ll_set_source_clk(void *h,int src){hardware();}
static void i2c_hal_set_bus_timing(i2c_hal_context_t *h,int rate,int src,int hz){hardware();assert(rate==100000);}
static void i2c_ll_txfifo_rst(void *h){hardware();}
static void i2c_ll_rxfifo_rst(void *h){hardware();}
static void i2c_ll_master_set_fractional_divider(void *h,int a,int b){hardware();}
static void i2c_ll_clear_intr_mask(void *h,int mask){hardware();}
static void i2c_ll_enable_intr_mask(void *h,int mask){hardware();assert(!bus.contains_read);}
static void i2c_ll_disable_intr_mask(void *h,int mask){hardware();}
static void i2c_hal_master_set_scl_timeout_val(i2c_hal_context_t *h,int us,int hz){hardware();}
static void i2c_ll_update(void *h){hardware();}
static void s_i2c_send_commands(i2c_master_bus_handle_t h,int ticks){
 hardware();assert(h==&bus);++sends;
 /* A target can hold SDA after MCU reset while the new peripheral's BUSY
  * flag is clear. Only advancing the recovery clocks releases the target. */
 bus.status=target_stuck?I2C_STATUS_TIMEOUT:next_status;
}
static void reset(void){
 base=(base_t){.pm_lock=(void*)1};bus=(i2c_master_bus_t){.base=&base,.bus_lock_mux=(void*)2};
 mutex=pm=acquires=releases=resets=sends=hardware_accesses=0;
 busy=target_stuck=deny_mutex=false;acquire_error=release_error=reset_error=0;next_status=I2C_STATUS_DONE;
}
static void closed(void){assert(!mutex&&!pm);}
'''

TEST = r'''
int main(void){
 reset();assert(i2c_master_probe(NULL,0x50,50)==ESP_ERR_INVALID_ARG);closed();
 deny_mutex=true;assert(i2c_master_probe(&bus,0x50,50)==ESP_ERR_TIMEOUT);assert(!hardware_accesses&&!acquires);closed();
 reset();for(int i=0;i<20;++i){assert(i2c_master_probe(&bus,0x50,50)==ESP_OK);closed();}assert(sends==20&&!resets);
#if CONFIG_PM_ENABLE
 assert(acquires==20&&releases==20);
 reset();acquire_error=ESP_FAIL;assert(i2c_master_probe(&bus,0x50,50)==ESP_FAIL);assert(!sends&&!hardware_accesses&&!releases);closed();
 reset();release_error=ESP_FAIL;assert(i2c_master_probe(&bus,0x50,50)==ESP_FAIL);closed();
#endif
 reset();next_status=I2C_STATUS_ACK_ERROR;assert(i2c_master_probe(&bus,0x51,50)==ESP_ERR_NOT_FOUND);assert(!resets);closed();
 reset();busy=true;assert(i2c_master_probe(&bus,0x50,50)==ESP_OK);assert(resets==1&&sends==1);closed();
 reset();busy=true;reset_error=ESP_FAIL;assert(i2c_master_probe(&bus,0x50,50)==ESP_FAIL);assert(resets==1&&!sends);closed();
 reset();target_stuck=true;assert(i2c_master_probe(&bus,0x50,50)==ESP_ERR_TIMEOUT);closed();assert(bus.status==I2C_STATUS_TIMEOUT);
 assert(i2c_master_probe(&bus,0x50,50)==ESP_OK);assert(resets==1&&sends==2&&!target_stuck);closed();
 reset();base.pm_lock=NULL;assert(i2c_master_probe(&bus,0x50,50)==ESP_OK);assert(!acquires&&!releases);closed();
 return 0;
}
'''

controls = [
    probe.replace('ret = esp_pm_lock_acquire(bus_handle->base->pm_lock);', 'ret = ESP_OK;'),
    probe.replace('const esp_err_t released = esp_pm_lock_release(bus_handle->base->pm_lock);',
                  'const esp_err_t released = ESP_OK;'),
    probe.replace('ret = s_i2c_hw_fsm_reset(bus_handle, true);', 'ret = ESP_OK;'),
    probe.replace('ret == ESP_ERR_TIMEOUT ? I2C_STATUS_TIMEOUT : I2C_STATUS_DONE', 'I2C_STATUS_DONE'),
]
assert all(body != probe for body in controls)
with tempfile.TemporaryDirectory(prefix='factory-i2c-probe-') as directory:
    work = Path(directory)
    variants = cases((probe, False), controls=tuple((body, True) for body in controls))
    for body, negative in variants:
        for pm_enabled in ([1] if negative else [0, 1]):
            (work / 'test.c').write_text(STUBS + body + TEST)
            exe = work / 'test'
            subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-function', '-Wno-unused-variable', '-Wno-unused-parameter',
                            '-DCONFIG_PM_ENABLE=' + str(pm_enabled), str(work / 'test.c'), '-o', str(exe)], check=True)
            result = subprocess.run([str(exe)], capture_output=True)
            assert bool(result.returncode) == negative, result.stderr.decode()
print('I2C probe: PASS (balanced PM/mutex ownership, initial busy bus, retained timeout, reset recovery and failures)')

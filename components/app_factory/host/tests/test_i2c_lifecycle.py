#!/usr/bin/env python3
"""Run the pinned ISR with immediate cross-core buffer reuse and stale IRQs."""
import importlib.util
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
from _support import extract_function as function
from _support import cases

root = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location('i2c_lifecycle', root/'tools/patch_i2c_lifecycle.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
sdk = Path(os.environ.get('FACTORY_TEST_IDF_PATH', str(Path.home()/'.espressif/esp-idf-pinned-7b9')))
original = (sdk/'components/esp_driver_i2c/i2c_master.c').read_bytes()
patched = patcher.patch(original)
try:
    patcher.patch(original+b'\n')
except ValueError:
    pass
else:
    raise AssertionError('Unreviewed I2C source was accepted')




STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <stdatomic.h>
#define I2C_MASTER_ISR_ATTR
#define SOC_I2C_STOP_INDEPENDENT 0
#define I2C_STATUS_READ 1
#define I2C_STATUS_ACK_ERROR 2
#define I2C_STATUS_TIMEOUT 3
#define I2C_STATUS_READ_ALL 4
#define I2C_EVENT_ALIVE 0
#define I2C_EVENT_NACK 1
#define I2C_EVENT_TIMEOUT 2
#define I2C_EVENT_DONE 3
#define I2C_NACK_VAL 1
#define I2C_LL_INTR_NACK 1U
#define I2C_LL_INTR_TIMEOUT 2U
#define I2C_LL_INTR_ARBITRATION 4U
#define I2C_LL_INTR_MST_COMPLETE 8U
#define I2C_LL_INTR_END_DETECT 16U
#define I2C_LL_INTR_MASK 31U
#define I2C_LL_MASTER_EVENT_INTR 31U
#define portENTER_CRITICAL_ISR(p) ((void)0)
#define portEXIT_CRITICAL_ISR(p) ((void)0)
#define pdFALSE 0
#define pdTRUE 1
typedef int BaseType_t;
typedef int portBASE_TYPE;
typedef struct {void *dev;} i2c_hal_context_t;
typedef struct {i2c_hal_context_t hal;int spinlock;} base_t;
typedef struct {struct {int ack_val;} hw_cmd;uint8_t *data;unsigned bytes_used,total_bytes;} i2c_operation_t;
typedef struct {i2c_operation_t *ops;unsigned cmd_count;} transaction_t;
typedef struct {
 base_t *base;_Atomic int status;int event;bool trans_done,contains_read;
 void *event_queue;transaction_t i2c_trans;
 unsigned read_buf_pos,trans_idx,rx_cnt,w_r_size,cmd_idx,read_len_static;
} i2c_master_bus_t;
typedef i2c_master_bus_t *i2c_master_bus_handle_t;
static base_t base;
static i2c_master_bus_t bus;
static uint32_t raw_mask;
static unsigned notifications,enables,fifo;
static uint8_t buffer[3];
static bool caller_owns_buffer;
static void i2c_ll_get_intr_mask(void *hw,uint32_t *mask){*mask=raw_mask;}
static void i2c_ll_clear_intr_mask(void *hw,uint32_t mask){raw_mask&=~mask;}
static void i2c_ll_enable_intr_mask(void *hw,uint32_t mask){
 /* A pending STOP must not complete a new address probe before it starts. */
 assert(!raw_mask&&!bus.contains_read);++enables;
}
static void i2c_ll_rxfifo_rst(void *hw){}
static void i2c_ll_master_set_fractional_divider(void *hw,int a,int b){}
static void i2c_ll_read_rxfifo(void *hw,uint8_t *ptr,unsigned len){
 if(!len)return;
 assert(caller_owns_buffer&&ptr>=buffer&&ptr+len<=buffer+sizeof(buffer));
 while(len--)*ptr++=(uint8_t)(0xA0U+fifo++);
}
static int xQueueSendFromISR(void *queue,void *event,int *wake){
 ++notifications;
 /* Model the waiter running immediately on the other core. Its API has
  * returned, so all RX data must be ready and its buffer can be recycled. */
 if(*(int*)event==I2C_EVENT_DONE){
  assert(buffer[0]==0xA0&&buffer[1]==0xA1&&buffer[2]==0xA2);
  caller_owns_buffer=false;
 }
 return 1;
}
'''

TEST = r'''
int main(int argc,char **argv){
 bus.base=&base;
 if(argc>1&&argv[1][0]=='r'){
  i2c_operation_t ops[4]={[1]={.data=buffer,.total_bytes=2},
    [2]={.hw_cmd={.ack_val=I2C_NACK_VAL},.data=buffer+2,.total_bytes=1}};
  memset(buffer,0xFF,sizeof(buffer));caller_owns_buffer=true;
  bus.i2c_trans=(transaction_t){.ops=ops,.cmd_count=4};
  bus.status=I2C_STATUS_READ_ALL;bus.contains_read=true;
  bus.read_buf_pos=1;bus.read_len_static=2;
  raw_mask=I2C_LL_INTR_MST_COMPLETE;
  i2c_master_isr_handler_default(&bus);
  assert(notifications==1&&!caller_owns_buffer&&fifo==3&&!bus.contains_read);
 }else{
  /* Failed reads can leave both software RX ownership and a late hardware
   * STOP completion behind. Exercise each real setup block independently. */
  bus.contains_read=true;raw_mask=I2C_LL_INTR_MST_COMPLETE|I2C_LL_INTR_NACK;
  if(argc>1&&argv[1][0]=='p')probe_setup(&bus);else transaction_setup(&bus);
  assert(enables==1&&!notifications&&!raw_mask&&!bus.contains_read);
 }
 return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='factory-i2c-') as directory:
    work = Path(directory)
    for source, negative in cases((patched, False), controls=((original.decode(), True),)):
        receive = function(source, 'i2c_isr_receive_handler')
        isr = function(source, 'i2c_master_isr_handler_default')
        # This product uses synchronous I2C; retain the complete production
        # dispatch/RX/notification path before the unrelated async scheduler.
        isr = isr[:isr.index('    if (i2c_master->async_trans) {')]+'}\n'
        setups = ''
        for name, exported in (('s_i2c_transaction_start','transaction_setup'), ('i2c_master_probe','probe_setup')):
            text = function(source, name)
            begin = text.index('    i2c_ll_rxfifo_rst(hal->dev);')
            end = text.index('    i2c_ll_enable_intr_mask(hal->dev, I2C_LL_MASTER_EVENT_INTR);', begin)
            end = text.index('\n', end)
            setups += 'static void '+exported+'(i2c_master_bus_t *bus_handle){\n'
            setups += 'i2c_master_bus_t *i2c_master=bus_handle;i2c_hal_context_t *hal=&bus_handle->base->hal;\n'
            setups += text[begin:end]+'\n}\n'
        (work/'test.c').write_text(STUBS+receive+isr+setups+TEST)
        exe = work/'test'
        subprocess.run([os.environ.get('CC','cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-function', '-Wno-unused-variable', '-Wno-unused-parameter',
                        str(work/'test.c'), '-o', str(exe)], check=True)
        for mode in ('read','probe','transaction'):
            result = subprocess.run([str(exe),mode], capture_output=True)
            # The experimental SDK already fixes RX notification ordering;
            # its unpatched probe and transfer setup still expose stale IRQs.
            upstream_rx_fixed = hashlib.sha256(original).hexdigest() == 'a235f01f9bb2dd665624fb0fde57998a1c7446db1aaa32a75c487bba82723e49'
            expected_failure = negative and not (mode == 'read' and upstream_rx_fixed)
            assert bool(result.returncode)==expected_failure, mode+': '+result.stderr.decode()
print('I2C lifecycle: PASS (RX buffer handoff, stale STOP/NACK before probe and transfer, source guard)')

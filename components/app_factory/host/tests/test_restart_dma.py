#!/usr/bin/env python3
"""Check real SDK restart code cannot leave DMA writing into the next boot."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
from _support import cases

root = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location('restart_dma_patch', root/'tools/patch_restart_dma.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
sdk = Path(os.environ.get('FACTORY_TEST_IDF_PATH') or os.environ.get('IDF_PATH') or
           Path.home()/'.espressif/esp-idf-pinned-7b9')
original = (sdk/'components/esp_system/port/soc/esp32s31/system_internal.c').read_bytes()
patched = patcher.patch(original)
try:
    patcher.patch(original+b'\n')
except ValueError:
    pass
else:
    raise AssertionError('Unreviewed SDK source was accepted')

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <string.h>
#define SOC_UART_HP_NUM 3
#define GDMA_LL_GET(x) GDMA_LL_##x
#define GDMA_LL_AXI_PAIRS_PER_GROUP 3
#define DMA2D_LL_GET(x) DMA2D_LL_##x
#define DMA2D_LL_RX_CHANS_PER_INST 3
#define DMA2D_LL_TX_CHANS_PER_INST 4
#define AXI_DMA_LL_GET_HW(i) ((void*)1)
#define DMA2D_LL_GET_HW(i) ((void*)2)
#define HP_SYSTEM_ECC_MEM_LP_CTRL_REG 0
#define HP_SYSTEM_ECC_MEM_LP_EN 0
#define HP_SYSTEM_ECC_MEM_LP_FORCE_CTRL 0
#define SOC_MOD_CLK_XTAL 1
static struct {struct {bool reg_axi_pdma_sys_clk_en;} axi_pdma_ctrl0;} HP_SYS_CLKRST;
static bool clock2d, uart_flushed;
static unsigned aborts[2][4], polls[2][4], resets;
static bool uart_ll_is_enabled(int i) {return i==1;}
static void esp_rom_output_tx_wait_idle(int i) {assert(i==1);uart_flushed=true;}
static bool dma2d_ll_is_bus_clock_enabled(int i) {assert(i==0);return clock2d;}
static bool gdma_ll_is_bus_clock_enabled(int i) {assert(i==1);return HP_SYS_CLKRST.axi_pdma_ctrl0.reg_axi_pdma_sys_clk_en;}
static void abort_dma(void *hw,int ch,bool abort,unsigned bit) {
 assert(uart_flushed&&abort);int group=hw==(void*)1?0:1;
 assert(ch>=0&&ch<(group?4:3));assert(group?clock2d:HP_SYS_CLKRST.axi_pdma_ctrl0.reg_axi_pdma_sys_clk_en);
 assert(!(aborts[group][ch]&bit));aborts[group][ch]|=bit;
}
static bool safe_dma(void *hw,int ch,unsigned bit) {
 int group=hw==(void*)1?0:1;assert(aborts[group][ch]&bit);
 ++polls[group][ch];return polls[group][ch]>=3;
}
#define axi_dma_ll_tx_abort(h,c,v) abort_dma(h,c,v,1)
#define axi_dma_ll_rx_abort(h,c,v) abort_dma(h,c,v,2)
#define dma2d_ll_tx_abort(h,c,v) abort_dma(h,c,v,1)
#define dma2d_ll_rx_abort(h,c,v) abort_dma(h,c,v,2)
#define axi_dma_ll_tx_is_reset_avail(h,c) safe_dma(h,c,1)
#define axi_dma_ll_rx_is_reset_avail(h,c) safe_dma(h,c,2)
#define dma2d_ll_tx_is_reset_avail(h,c) safe_dma(h,c,1)
#define dma2d_ll_rx_is_reset_avail(h,c) safe_dma(h,c,2)
static void assert_quiet(void) {
 if(HP_SYS_CLKRST.axi_pdma_ctrl0.reg_axi_pdma_sys_clk_en)
  for(int i=0;i<3;i++)assert(aborts[0][i]==3&&polls[0][i]>=3);
 if(clock2d)for(int i=0;i<4;i++)assert(aborts[1][i]==(i<3?3U:1U)&&polls[1][i]>=3);
}
static void gdma_ll_reset_register(int group) {
 assert_quiet();assert(group==(resets?2:0));++resets;
}
#define CLEAR_PERI_REG_MASK(r,b) do {assert_quiet();assert(resets==2);} while(0)
#define SET_PERI_REG_MASK(r,b) ((void)0)
static void sec_ll_crypto_clk_src_sel(int src) {assert(src==1);assert_quiet();assert(resets==2);}
'''
TEST = r'''
int main(void) {
 for(unsigned enabled=0;enabled<4;enabled++) {
  HP_SYS_CLKRST.axi_pdma_ctrl0.reg_axi_pdma_sys_clk_en=enabled&1;
  clock2d=enabled&2;uart_flushed=false;resets=0;
  memset(aborts,0,sizeof(aborts));memset(polls,0,sizeof(polls));
  esp_system_reset_modules_on_exit();
  assert(uart_flushed&&resets==2);assert_quiet();
 }
 return 0;
}
'''

def reset_function(text):
    begin = text.index('void esp_system_reset_modules_on_exit(void)')
    return text[begin:text.index('\nstatic void IRAM_ATTR',begin)]

with tempfile.TemporaryDirectory(prefix='factory-restart-dma-') as directory:
    work = Path(directory)
    for text, negative in cases((patched, False), controls=((original.decode(), True),)):
        (work/'test.c').write_text(STUBS+reset_function(text)+TEST)
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra',
                        str(work/'test.c'),'-o',str(work/'test')],check=True,capture_output=True)
        result = subprocess.run([str(work/'test')],capture_output=True)
        expected_failure = negative and patched != original.decode()
        assert bool(result.returncode)==expected_failure,result.stderr.decode()
print('Restart DMA: PASS (all active AXI/DMA2D channels drain before AHB reset and clock changes)')

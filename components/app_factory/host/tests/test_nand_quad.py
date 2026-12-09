#!/usr/bin/env python3
"""Exercise the selected BSP's QE policy and the production bootstrap boundary."""
from pathlib import Path
from _support import source_file, extract_function, cases
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tools'))
from factory_paths import bsp_root

bootstrap = extract_function(source_file('factory_storage.c').read_text(), 'bootstrap_quad_mode')
upstream = bsp_root() / 'components/espressif__spi_nand_flash/src/nand_impl.c'
policy = extract_function(upstream.read_text(), 'mosaico_nand_prepare_quad')
SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef int esp_err_t;typedef void *spi_device_handle_t;
typedef struct {int command_bits,clock_speed_hz;} spi_device_interface_config_t;
typedef struct {int mosi_io_num,miso_io_num,sclk_io_num,quadhd_io_num,quadwp_io_num,max_transfer_sz;} spi_bus_config_t;
typedef struct {struct {void *device_handle;int flags,io_mode;}config;
 struct {bool has_quad_enable_bit;unsigned quad_enable_bit_pos;}chip;} spi_nand_flash_device_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_RESPONSE 0x108
#define SPI_DEVICE_HALFDUPLEX 1
#define SPI_NAND_IO_MODE_SIO 0
#define BSP_NAND_SPI_HOST 1
#define BSP_NAND_D 21
#define BSP_NAND_Q 22
#define BSP_NAND_CLK 20
#define GPIO_NUM_NC -1
#define SPI_DMA_CH_AUTO 1
#define REG_CONFIG 0xb0
#define ESP_RETURN_ON_ERROR(call,tag,...) do{int e=(call);if(e)return e;}while(0)
static struct {bool bus_initialized;void *spi;}storage;
static int init_error,add_error,detect_error,enable_error,read_error,cleanup_error;
static bool has_qe=true,latch=true;static unsigned qe_bit,detects,enables,reads,cleanups;
static uint8_t chip_config;static int expected_clock;
static int spi_bus_initialize(int host,const spi_bus_config_t *bus,int dma){
 assert(host==BSP_NAND_SPI_HOST&&dma==SPI_DMA_CH_AUTO);
 assert(bus->mosi_io_num==21&&bus->miso_io_num==22&&bus->sclk_io_num==20);
 assert(bus->quadhd_io_num==GPIO_NUM_NC&&bus->quadwp_io_num==GPIO_NUM_NC);
 return init_error;
}
static int spi_bus_add_device(int host,const spi_device_interface_config_t *device,void **out){
 assert(host==BSP_NAND_SPI_HOST&&device->command_bits==8&&device->clock_speed_hz==expected_clock);
 if(add_error) { return add_error; }
 *out=(void*)1;return 0;
}
static int factory_storage_close(void){++cleanups;if(cleanup_error) { return cleanup_error; }
 storage.spi=NULL;storage.bus_initialized=false;return 0;}
static int detect_chip(spi_nand_flash_device_t *probe){
 assert(probe->config.device_handle==(void*)1&&probe->config.io_mode==SPI_NAND_IO_MODE_SIO);
 ++detects;probe->chip.has_quad_enable_bit=has_qe;probe->chip.quad_enable_bit_pos=qe_bit;return detect_error;
}
static int enable_quad_io_mode(spi_nand_flash_device_t *probe){++enables;
 if(!enable_error&&latch) { chip_config|=1U<<probe->chip.quad_enable_bit_pos; }
 return enable_error;}
static int spi_nand_read_register(spi_nand_flash_device_t *probe,unsigned reg,uint8_t *value){
 (void)probe;assert(reg==REG_CONFIG);++reads;*value=chip_config;return read_error;
}
'''
TEST = r'''
int main(void){
 spi_device_interface_config_t config={.command_bits=8,.clock_speed_hz=80000000};expected_clock=20000000;
 chip_config=0x10;assert(!bootstrap_quad_mode(&config)&&chip_config==0x11&&detects==1&&enables==1&&reads==1);
 assert(config.clock_speed_hz==80000000&&!storage.spi&&!storage.bus_initialized);
 config.clock_speed_hz=40000000;assert(!bootstrap_quad_mode(&config));
 config.clock_speed_hz=10000000;expected_clock=10000000;assert(!bootstrap_quad_mode(&config));
 unsigned previous=enables;has_qe=false;assert(!bootstrap_quad_mode(&config)&&enables==previous);
 has_qe=true;qe_bit=2;chip_config=0x10;assert(!bootstrap_quad_mode(&config)&&chip_config==0x14);
 latch=false;chip_config=0x10;assert(bootstrap_quad_mode(&config)==ESP_ERR_INVALID_RESPONSE);latch=true;
 detect_error=-7;previous=enables;assert(bootstrap_quad_mode(&config)==-7&&enables==previous);detect_error=0;
 enable_error=-8;assert(bootstrap_quad_mode(&config)==-8);enable_error=0;
 read_error=-9;assert(bootstrap_quad_mode(&config)==-9);read_error=0;
 init_error=-10;previous=cleanups;assert(bootstrap_quad_mode(&config)==-10&&cleanups==previous);init_error=0;
 add_error=-11;assert(bootstrap_quad_mode(&config)==-11&&!storage.bus_initialized);add_error=0;
 cleanup_error=-12;assert(bootstrap_quad_mode(&config)==-12&&storage.bus_initialized);
 detect_error=-13;assert(bootstrap_quad_mode(&config)==-13);detect_error=cleanup_error=0;
 assert(!factory_storage_close());return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-nand-bootstrap-') as directory:
    root = Path(directory)
    for name, body, passing in cases(('production', bootstrap, True), controls=(
            ('unsafe-clock', bootstrap.replace('> 20000000', '> 80000000'), False),
            ('skip-chip-policy', bootstrap.replace('mosaico_nand_prepare_quad(storage.spi)', 'ESP_OK'), False))):
        source = root / f'{name}.c';source.write_text(SHIM + policy + body + TEST)
        exe = root / name
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror',
                        str(source),'-o',str(exe)],check=True)
        result = subprocess.run([str(exe)],capture_output=True,text=True)
        assert (result.returncode == 0) == passing, result.stderr
        print('PASS NAND bootstrap',name)
print('NAND QE: PASS (selected BSP policy, vendor QE position, verified latch, 20 MHz cap, slower overrides, error propagation and cleanup)')

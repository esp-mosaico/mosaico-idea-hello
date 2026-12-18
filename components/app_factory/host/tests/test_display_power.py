#!/usr/bin/env python3
"""Exercise production DMA2D ownership while its submitter is asleep."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
from _support import cases

root = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location('display_power', root/'tools/patch_display_power.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
sdk = Path(os.environ.get('FACTORY_TEST_IDF_PATH') or os.environ.get('IDF_PATH') or Path.home()/'.espressif/esp-idf-pinned-7b9')
original = (sdk/'components/esp_driver_dma/src/async_color_convert_dma2d.c').read_bytes()
patched = patcher.patch(original)
try:
    patcher.patch(original+b'\n')
except ValueError:
    pass
else:
    raise AssertionError('Unreviewed display driver source was accepted')

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stddef.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_GOTO_ON_ERROR(e,label,...) do { if ((e)!=ESP_OK) goto label; } while(0)
static unsigned critical, locks;
static bool fail_acquire;
#define portENTER_CRITICAL_SAFE(m) do { assert(!critical); critical=1; } while(0)
#define portEXIT_CRITICAL_SAFE(m) do { assert(critical); critical=0; } while(0)
#define portENTER_CRITICAL portENTER_CRITICAL_SAFE
#define portEXIT_CRITICAL portEXIT_CRITICAL_SAFE
#define STAILQ_INSERT_TAIL(q,t,field) (++*(q))
static int esp_pm_lock_acquire(void *lock){assert(critical); if(fail_acquire)return 9; ++locks; return 0;}
static int esp_pm_lock_release(void *lock){assert(critical && locks); --locks; return 0;}
typedef int dma2d_channel_handle_t;
typedef int dma2d_event_data_t;
typedef struct {int dummy;} async_color_convert_event_data_t;
typedef struct async_color_convert_dma2d_context_t {
 int spinlock,idle_queue,parent; _Atomic unsigned idle_num; void *factory_pm_lock;
} async_color_convert_dma2d_context_t;
typedef struct async_color_convert_transaction_t {
 bool factory_pm_held; async_color_convert_dma2d_context_t *ctx;
 bool (*cb_isr)(int*,async_color_convert_event_data_t*,void*); void *cb_args;
} async_color_convert_transaction_t;
'''
TEST = r'''
int main(void){
 async_color_convert_dma2d_context_t ctx={0};
 async_color_convert_transaction_t a={.ctx=&ctx},b={.ctx=&ctx};
 assert(submit(&ctx,&a,false)==0 && locks==1); /* Submitter now sleeps. */
 assert(submit(&ctx,&b,false)==0 && locks==2); /* A second queued job owns its own count. */
 async_color_convert_done_cb(0,NULL,&a); assert(locks==1 && ctx.idle_num==1);
 async_color_convert_done_cb(0,NULL,&b); assert(locks==0 && ctx.idle_num==2);
 assert(submit(&ctx,&a,true)==7 && locks==0); /* Cache/enqueue failure releases exactly once. */
 fail_acquire=true; assert(submit(&ctx,&b,false)==9 && locks==0);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-display-power-') as directory:
    work = Path(directory)
    for source, negative in cases((patched, False), controls=((original.decode(), True),)):
        recycle = source[source.index('static void recycle_trans('):source.index('static bool async_color_convert_on_job_picked(')]
        convert = source[source.index('static esp_err_t async_color_convert_dma2d_convert(', source.index('static void recycle_trans(')):]
        begin = convert.index('    ESP_RETURN_ON_FALSE(trans,')
        begin = convert.index('\n', begin) + 1
        acquire = convert[begin:convert.index('    trans->request =')]
        submit = 'static int submit(async_color_convert_dma2d_context_t *color_ctx, async_color_convert_transaction_t *trans, bool fail){int ret=0;\n'+acquire+'''\nif(!fail)return ret;
ret=7; recycle_and_out: recycle_trans(color_ctx,trans); return ret; }\n'''
        (work/'test.c').write_text(STUBS+recycle+submit+TEST)
        exe = work/'test'
        subprocess.run([os.environ.get('CC','cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', '-Wno-unused-function', '-Wno-unused-label',
                        '-DCONFIG_PM_ENABLE=1', str(work/'test.c'), '-o', str(exe)], check=True)
        result = subprocess.run([str(exe)], capture_output=True)
        assert bool(result.returncode) == negative, result.stderr.decode()
print('Display power: PASS (overlapping jobs, delayed EOF, failure cleanup, pinned source)')

dma_spec = importlib.util.spec_from_file_location(
    'display_dma', root / 'components/app_display/tools/patch_display_dma.py')
dma_patcher = importlib.util.module_from_spec(dma_spec)
dma_spec.loader.exec_module(dma_patcher)
paths_spec = importlib.util.spec_from_file_location('factory_paths', root / 'tools/factory_paths.py')
factory_paths = importlib.util.module_from_spec(paths_spec)
paths_spec.loader.exec_module(factory_paths)
bsp_display = (factory_paths.bsp_root() / 'components/esp-mosaico-bsp/onboard/display.c').read_bytes()
bsp_patched = dma_patcher.patch(bsp_display)
assert 'io_config.flags.psram_dma_direct = true;' in bsp_patched
assert 'io_config.trans_queue_depth = 2;' in bsp_patched
assert 'spi_bus_initialize(SPI2_HOST' in bsp_patched
assert '460800' in bsp_patched
spi_common = (sdk / 'components/esp_driver_spi/src/gpspi/spi_common.c').read_bytes()
assert 'lcd_bus ? ESP_PM_CPU_FREQ_MAX : ESP_PM_APB_FREQ_MAX' in dma_patcher.patch_spi_common(spi_common)
try:
    dma_patcher.patch(bsp_display + b'\n')
except ValueError:
    pass
else:
    raise AssertionError('Unreviewed BSP display.c was accepted')
print('Display DMA: PASS (SPI2, full-frame direct PSRAM DMA, pinned CPU_MAX lock)')

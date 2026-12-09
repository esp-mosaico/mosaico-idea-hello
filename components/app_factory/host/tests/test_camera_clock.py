#!/usr/bin/env python3
"""Exercise IDF MSPI hooks across repeated DFS requests and real crossings."""
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import tempfile
from _support import cases

root = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location('camera_dma_patch', root/'tools/patch_camera_dma.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
sdk = Path(os.environ.get('FACTORY_TEST_IDF_PATH') or os.environ.get('IDF_PATH') or Path.home()/'.espressif/esp-idf-pinned-7b9')
original = (sdk/'components/esp_hw_support/clk_utils.c').read_bytes()
patched = patcher.patch_clock(original)
try:
    patcher.patch_clock(original+b'\n')
except ValueError:
    pass
else:
    raise AssertionError('Unreviewed clock source was accepted')

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define CONFIG_IDF_TARGET_ESP32S31 1
#define CONFIG_SPIRAM 1
#define MSPI_TIMING_LL_PSRAM_FREQ_AXI_CONSTRAINED 1
static unsigned changes;
static bool low_mode;
static unsigned mspi_timing_get_psram_low_speed_freq_mhz(void){return 20;}
static void mspi_timing_change_speed_mode_cache_safe(bool low){++changes;low_mode=low;}
'''
TEST = r'''
static void switch_to(unsigned freq){
 esp_clk_utils_mspi_speed_mode_sync_before_cpu_freq_switching(320,freq);
 esp_clk_utils_mspi_speed_mode_sync_after_cpu_freq_switching(320,freq);
}
int main(void){
 unsigned frequencies[]={320,320,40,40,53,53,320,320};
 for(unsigned i=0;i<sizeof(frequencies)/sizeof(frequencies[0]);++i)switch_to(frequencies[i]);
 assert(changes==(CONFIG_SPIRAM_SPEED==40?0U:2U)&&!low_mode);
 unsigned before=changes;
 esp_clk_utils_mspi_speed_mode_sync_before_cpu_freq_switching(320,20);
 assert(changes==before+1&&low_mode);
 switch_to(20);switch_to(20);
 assert(changes==before+1&&low_mode);
 esp_clk_utils_mspi_speed_mode_sync_before_cpu_freq_switching(320,320);
 assert(changes==before+1&&low_mode);
 esp_clk_utils_mspi_speed_mode_sync_after_cpu_freq_switching(320,320);
 assert(changes==before+2&&!low_mode);
 switch_to(320);assert(changes==before+2);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='factory-camera-clock-') as directory:
    work = Path(directory)
    for source, negative in cases((patched, False), controls=((original.decode(), True),)):
        clean = re.sub(r'^#include[^\n]*\n','',source,flags=re.M)
        (work/'test.c').write_text(STUBS+clean+TEST)
        for speed in cases(250, controls=(40, 100)):
            exe = work/'test'
            subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-parameter',
                            f'-DCONFIG_SPIRAM_SPEED={speed}',str(work/'test.c'),'-o',str(exe)],check=True)
            result = subprocess.run([str(exe)],capture_output=True)
            assert bool(result.returncode)==negative,result.stderr.decode()
print('Camera clock: PASS (40/53/320 MHz DFS, idempotent hooks, actual crossings)')

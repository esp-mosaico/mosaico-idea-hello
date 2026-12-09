#!/usr/bin/env python3
"""Check clock changes cannot cross pending external-memory transactions."""
import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from _support import cases, extract_function

ROOT = Path(__file__).resolve().parents[4]
COMPONENT = ROOT / 'components/mosaico_power'
SDK = Path(os.environ.get('FACTORY_TEST_IDF_PATH') or os.environ.get('IDF_PATH') or
           Path.home() / '.espressif/esp-idf-pinned-7b9')
spec = importlib.util.spec_from_file_location('dfs_patch', COMPONENT / 'tools/patch_dfs_cache.py')
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
originals = {
    'pm': (SDK / 'components/esp_pm/pm_impl.c').read_bytes(),
    'mspi': (SDK / 'components/esp_hw_support/mspi/mspi_timing_tuning/mspi_timing_tuning.c').read_bytes(),
}
patched = {kind: patcher.patch(source, kind) for kind, source in originals.items()}
for kind, source in originals.items():
    try:
        patcher.patch(source + b'\n', kind)
    except ValueError:
        pass
    else:
        raise AssertionError('An unreviewed SDK source was accepted')
assert patched['pm'].count('factory_cpu_freq_set_isolated(&new_config);') == 1
assert 'rtc_clk_cpu_freq_set_config_fast(&new_config);' not in patched['pm']

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define IRAM_ATTR
#define CACHE_LL_LEVEL_EXT_MEM 1
#define CACHE_TYPE_ALL 3
#define SOC_CACHE_INTERNAL_MEM_VIA_L1CACHE 0
#define CONFIG_FREERTOS_UNICORE 0
#define SOC_CACHE_FREEZE_SUPPORTED 1
#define ESP_TEE_BUILD 0
#define CONFIG_IDF_TARGET_ESP32C5 0
typedef struct {unsigned freq_mhz;} rtc_cpu_freq_config_t;
static bool enabled,frozen;
static unsigned pending,freezes,drains,changes,unfreezes;
static bool cache_hal_is_cache_enabled(unsigned level,unsigned type){assert(level==1&&type==3);return enabled;}
static void __attribute__((unused)) esp_cache_freeze_ext_mem_cache(void){assert(enabled&&!frozen);frozen=true;++freezes;}
static void __attribute__((unused)) esp_cache_unfreeze_ext_mem_cache(void){assert(enabled&&frozen);frozen=false;++unfreezes;}
static void __attribute__((unused)) psram_ctrlr_ll_wait_all_transaction_done(void){assert(frozen);pending=0;++drains;}
static void switch_clock(void){assert(!enabled||(frozen&&!pending));++changes;}
static void rtc_clk_cpu_freq_set_config_fast(const rtc_cpu_freq_config_t *c){assert(c->freq_mhz==40||c->freq_mhz==320);switch_clock();}
static void mspi_timing_enter_low_speed_mode(bool spi1){assert(!spi1);switch_clock();}
static void mspi_timing_enter_high_speed_mode(bool spi1){assert(!spi1);switch_clock();}
'''
TEST = r'''
int main(void){
 for(unsigned on=0;on<2;++on){
  enabled=on;frozen=false;pending=on?3:0;freezes=drains=changes=unfreezes=0;
  rtc_cpu_freq_config_t c={40};factory_cpu_freq_set_isolated(&c);
  c.freq_mhz=320;factory_cpu_freq_set_isolated(&c);
  assert(changes==2&&!frozen&&enabled==on);
  assert(freezes==on*2&&drains==on*2&&unfreezes==on*2);
 }
 for(unsigned down=0;down<2;++down){
  enabled=true;frozen=false;pending=3;freezes=drains=changes=unfreezes=0;
  mspi_timing_change_speed_mode_cache_safe(down);
  assert(!frozen&&changes==1&&freezes==1&&drains==1&&unfreezes==1);
 }
}
'''
cpu = extract_function(patched['pm'], 'factory_cpu_freq_set_isolated')
mspi = extract_function(patched['mspi'], 'mspi_timing_change_speed_mode_cache_safe')
with tempfile.TemporaryDirectory(prefix='factory-dfs-cache-') as directory:
    work = Path(directory)
    variants = [(cpu + mspi, False)]
    for before, after in (
            ('        esp_cache_freeze_ext_mem_cache();', '        (void)0;'),
            ('        psram_ctrlr_ll_wait_all_transaction_done();', '        (void)0;'),
            ('        esp_cache_unfreeze_ext_mem_cache();', '        (void)0;')):
        assert cpu.count(before) == 1
        variants.extend(cases(controls=((cpu.replace(before, after) + mspi, True),)))
    variants.extend(cases(controls=((cpu + extract_function(originals['mspi'].decode(),
                         'mspi_timing_change_speed_mode_cache_safe'), True),)))
    for body, negative in variants:
        (work / 'test.c').write_text(STUBS + body + TEST)
        binary = work / 'test'
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        *shlex.split(os.environ.get('CFLAGS', '')), str(work / 'test.c'), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], cwd=work, capture_output=True)
        assert (result.returncode != 0) == negative, result.stderr.decode()

    # Configure real targets: repeated inclusion is harmless and a source
    # already replaced by another integration must never be overwritten.
    cmake = '''cmake_minimum_required(VERSION 3.20)
project(dfs_source_contract LANGUAGES C)
set(CONFIG_IDF_TARGET_ESP32S31 ON)
set(CONFIG_SPIRAM ON)
set(CONFIG_RTC_CLK_FUNC_IN_IRAM ON)
function(idf_component_get_property output component property)
    if(property STREQUAL "COMPONENT_LIB")
        set(${output} "__idf_${component}" PARENT_SCOPE)
    elseif(property STREQUAL "COMPONENT_DIR")
        set(${output} "SDK/components/${component}" PARENT_SCOPE)
    endif()
endfunction()
function(idf_build_get_property output property)
    set(${output} "PYTHON" PARENT_SCOPE)
endfunction()
set(pm_source "SDK/components/esp_pm/pm_impl.c")
if(REPLACED)
    set(pm_source "${CMAKE_CURRENT_SOURCE_DIR}/pm_impl.c")
endif()
add_library(__idf_esp_pm STATIC "${pm_source}")
add_library(__idf_esp_hw_support STATIC "SDK/components/esp_hw_support/mspi/mspi_timing_tuning/mspi_timing_tuning.c")
include("INTEGRATION")
include("INTEGRATION")
get_target_property(pm_sources __idf_esp_pm SOURCES)
if(CONFIG_PM_ENABLE AND NOT pm_sources STREQUAL "${CMAKE_BINARY_DIR}/factory_dfs/pm_impl.c")
    message(FATAL_ERROR "Private PM source was not selected exactly once")
endif()
if(NOT CONFIG_PM_ENABLE AND NOT pm_sources STREQUAL pm_source)
    message(FATAL_ERROR "PM-disabled target must remain unchanged")
endif()
'''.replace('SDK', SDK.as_posix()).replace('PYTHON', sys.executable).replace(
        'INTEGRATION', (COMPONENT / 'cmake/dfs_cache.cmake').as_posix())
    (work / 'CMakeLists.txt').write_text(cmake)
    (work / 'pm_impl.c').write_text('void other_integration(void) {}\n')
    for name, enabled, replaced, negative in cases(('enabled', True, False, False),
            controls=(('disabled', False, False, False), ('replaced', True, True, True))):
        build = work / name
        result = subprocess.run(['cmake', '-S', str(work), '-B', str(build),
            '-DCONFIG_PM_ENABLE=' + ('ON' if enabled else 'OFF'),
            '-DREPLACED=' + ('ON' if replaced else 'OFF')], capture_output=True, text=True)
        assert (result.returncode != 0) == negative, result.stdout + result.stderr
        if negative:
            assert 'another integration' in ' '.join(result.stderr.split()), result.stderr
        elif enabled:
            assert (build / 'factory_dfs/pm_impl.c').read_text() == patched['pm']
            assert (build / 'factory_dfs/mspi_timing_tuning.c').read_text() == patched['mspi']
        else:
            assert not (build / 'factory_dfs').exists()
print('DFS cache: PASS (pending transactions, cache-state restoration, SDK pins, isolated and conflicting CMake consumers)')

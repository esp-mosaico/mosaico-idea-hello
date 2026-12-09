#!/usr/bin/env python3
"""Execute the pinned sleep entry with safe/unsafe peer CPU contexts."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
from _support import cases

root = Path(__file__).resolve().parents[4]
sdk = Path(os.environ.get('FACTORY_TEST_IDF_PATH', os.environ.get('IDF_PATH', Path.home()/'.espressif/esp-idf-pinned-7b9')))
spec = importlib.util.spec_from_file_location('sleep_patch', root/'tools/patch_sleep_stall.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = (sdk/'components/esp_hw_support/sleep_modes.c').read_bytes()
patched = module.patch(original)
try:
    module.patch(original + b'\n')
except ValueError:
    pass
else:
    raise AssertionError('Changed SDK source must be rejected')


def function(source):
    start = source.index('static SLEEP_FN_ATTR esp_err_t sleep_smp_cpu_sleep_prepare(void)')
    end = source.index('\nstatic SLEEP_FN_ATTR void sleep_smp_cpu_wakeup_prepare', start)
    return source[start:end]


stub = r'''
#include <assert.h>
typedef int esp_err_t;
#define SLEEP_FN_ATTR
#define ESP_OK 0
#define ESP_ERR_SLEEP_REJECT 259
static int unsafe_peer, blocked, paused;
static void esp_ipc_isr_stall_other_cpu(void) { ++blocked; }
static int esp_ipc_isr_stall_other_cpu_safe(void) { return unsafe_peer ? 259 : 0; }
static void esp_ipc_isr_stall_pause(void) { ++paused; }
'''
main = r'''
int main(void) {
    unsafe_peer = 0;
    assert(sleep_smp_cpu_sleep_prepare() == 0 && paused == 1);
    unsafe_peer = 1;
#if CONFIG_FREERTOS_PORT_THREAD_SAFE_CLAIM
    assert(sleep_smp_cpu_sleep_prepare() == 0 && paused == 2 && blocked == 2);
#else
    assert(sleep_smp_cpu_sleep_prepare() == ESP_ERR_SLEEP_REJECT && paused == 1 && !blocked);
#endif
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    src, binary = Path(tmp)/'sleep.c', Path(tmp)/'sleep'
    for text, claim, expected in cases((patched, 1, True), (patched, 0, True),
                                  controls=((original.decode(), 1, patched == original.decode()),)):
        src.write_text(stub + function(text) + main)
        subprocess.run(['cc', '-std=c11', f'-DCONFIG_FREERTOS_PORT_THREAD_SAFE_CLAIM={claim}', str(src), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert (result.returncode == 0) == expected
print('PASS sleep stall: claimed/unclaimed peer contexts, source guard')

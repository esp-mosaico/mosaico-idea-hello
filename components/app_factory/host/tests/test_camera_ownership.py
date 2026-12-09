#!/usr/bin/env python3
"""Exercise production frame handoff while the hardware state mutex is held."""
import os
from pathlib import Path
from _support import read_backend
import re
import subprocess
import tempfile
from _support import extract_function as extract
from _support import controls_enabled

ROOT = Path(__file__).resolve().parents[4]
source = read_backend()




buffer_type = re.search(r'typedef struct \{\n    uint16_t \*pixels;.*?\} camera_buffer_t;', source, re.S).group()
release = extract(source, 'camera_buffer_released')
acquire = extract(source, 'camera_acquire_buffer')
buffer_count = int(re.search(r'^#define CAMERA_BUFFERS (\d+)$', source, re.M).group(1))
assert buffer_count >= 2
STUBS = r'''
#include <assert.h>
#include <pthread.h>
#include <sched.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#define CAMERA_BUFFERS @BUFFER_COUNT@
_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "Frame handoff must be lock-free");
static bool mutex_available;
static void __attribute__((unused)) factory_hw_state_lock(void) {
    if (!mutex_available) exit(77);
}
static void __attribute__((unused)) factory_hw_state_unlock(void) {}
'''
STUBS = STUBS.replace('@BUFFER_COUNT@', str(buffer_count))
TEST = r'''
static atomic_int mailbox = -1;
static atomic_uint completed;
static void *render_thread(void *unused) {
    (void)unused;
    for (;;) {
        int slot = atomic_load_explicit(&mailbox, memory_order_acquire);
        if (slot == -2) return NULL;
        if (slot < 0) { sched_yield(); continue; }
        assert(factory_hw_backend.camera_buffers[slot].pixels[0] == (uint16_t)atomic_load(&completed));
        camera_buffer_released((void *)(uintptr_t)slot);
        atomic_fetch_add(&completed, 1U);
        atomic_store_explicit(&mailbox, -1, memory_order_release);
    }
}
int main(void) {
    uint16_t pixels[CAMERA_BUFFERS][8] = {{0}};
    factory_hw_backend.lock = (void *)1;
    for (unsigned i = 0; i < CAMERA_BUFFERS; ++i) {
        factory_hw_backend.camera_buffers[i].pixels = pixels[i];
        factory_hw_backend.camera_buffers[i].busy = 1U;
    }
    /* The render callback must complete even while the worker owns its mutex. */
    camera_buffer_released(NULL);
    assert(!factory_hw_backend.camera_buffers[0].busy && factory_hw_backend.camera_buffers[1].busy);
    camera_buffer_released((void *)(uintptr_t)CAMERA_BUFFERS);
    assert(camera_acquire_buffer() == 0);
    assert(camera_acquire_buffer() == -1);
    camera_buffer_released((void *)1);
    assert(camera_acquire_buffer() == 1);
    assert(camera_acquire_buffer() == -1);
    /* Every allocated slot is independently owned, including the third
     * preview that overlaps conversion with the presenter's retained pair. */
    for (unsigned i = 2; i < CAMERA_BUFFERS; ++i) {
        camera_buffer_released((void *)(uintptr_t)i);
        assert(camera_acquire_buffer() == (int)i);
        assert(camera_acquire_buffer() == -1);
    }
    for (unsigned i = 0; i < CAMERA_BUFFERS; ++i) camera_buffer_released((void *)(uintptr_t)i);
    pthread_t render;
    assert(!pthread_create(&render, NULL, render_thread, NULL));
    for (unsigned frame = 0; frame < 10000; ++frame) {
        while (atomic_load_explicit(&mailbox, memory_order_acquire) != -1) sched_yield();
        int slot = camera_acquire_buffer();
        assert(slot >= 0);
        factory_hw_backend.camera_buffers[slot].pixels[0] = (uint16_t)frame;
        atomic_store_explicit(&mailbox, slot, memory_order_release);
    }
    while (atomic_load_explicit(&mailbox, memory_order_acquire) != -1) sched_yield();
    atomic_store_explicit(&mailbox, -2, memory_order_release);
    assert(!pthread_join(render, NULL));
    assert(atomic_load(&completed) == 10000);
    for (unsigned i = 0; i < CAMERA_BUFFERS; ++i) assert(!factory_hw_backend.camera_buffers[i].busy);
    puts("PASS render callback under held mutex and 10000 asynchronous frame handoffs");
}
'''
compiler = os.environ.get('CC') or ('/opt/homebrew/opt/llvm/bin/clang'
    if Path('/opt/homebrew/opt/llvm/bin/clang').exists() else 'cc')
sdk_flags = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] if os.uname().sysname == 'Darwin' else []
with tempfile.TemporaryDirectory(prefix='factory-camera-ownership-') as directory:
    directory = Path(directory)
    program = directory / 'ownership.c'
    harness = STUBS + buffer_type + '\nstatic struct {void *lock; camera_buffer_t camera_buffers[CAMERA_BUFFERS];} factory_hw_backend;\n'
    program.write_text(harness + release + '\n' + acquire + '\n' + TEST)
    executable = directory / 'ownership'
    subprocess.run([compiler, *sdk_flags, '-std=c11', '-O1', '-g', '-pthread', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', str(program), '-o', str(executable)], check=True)
    subprocess.run([str(executable)], check=True, timeout=15)
    if controls_enabled():
        # A blocking callback must fail this harness before any frame is reclaimed.
        blocking = release.replace('    const size_t index', '    factory_hw_state_lock();\n    const size_t index', 1)
        program.write_text(harness + blocking + '\n' + acquire + '\n' + TEST)
        subprocess.run([compiler, *sdk_flags, '-std=c11', '-O1', '-pthread', str(program), '-o', str(executable)], check=True)
        result = subprocess.run([str(executable)], timeout=15, capture_output=True)
        assert result.returncode == 77, 'Negative control did not reject a blocking render callback'
        print('PASS negative control rejects mutex acquisition from the release callback')

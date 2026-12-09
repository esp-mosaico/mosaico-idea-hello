#!/usr/bin/env python3
"""Check the production borrowed cache, including persisted readback boundaries."""
from pathlib import Path
from _support import source_file, component_includes
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[4]
IDF = Path(os.environ.get('FACTORY_TEST_IDF_PATH', os.environ.get('IDF_PATH',
           str(Path.home() / '.espressif/esp-idf-pinned-7b9'))))
ERRORS = '''#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_NOT_SUPPORTED 0x106
'''
HEAP = '''#pragma once
#include <stdlib.h>
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_8BIT 2
#define MALLOC_CAP_SPIRAM 4
extern int fail_alloc;
static inline void *heap_caps_malloc(size_t n, unsigned caps) {
    (void)caps; return fail_alloc ? NULL : malloc(n);
}
static inline void *heap_caps_calloc(size_t n, size_t size, unsigned caps) {
    (void)caps; return fail_alloc ? NULL : calloc(n, size);
}
'''
TEST = r'''
#include "factory_storage_cache.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define PAGE 2048U
static uint8_t medium[PAGE * 130], buffer[PAGE * 2];
static unsigned reads, writes, syncs, releases;
static bool fail_read, fail_mutation;
int fail_alloc;
static int read_raw(esp_blockdev_handle_t dev, uint8_t *out, size_t capacity, uint64_t at, size_t n) {
    assert(dev->ctx == medium && capacity >= n && at + n <= sizeof(medium)); ++reads;
    if (fail_read) return ESP_FAIL;
    memcpy(out, medium + at, n); return ESP_OK;
}
static int write_raw(esp_blockdev_handle_t dev, const uint8_t *data, uint64_t at, size_t n) {
    (void)dev; ++writes; memcpy(medium + at, data, n);
    return fail_mutation ? ESP_FAIL : ESP_OK;
}
static int erase_raw(esp_blockdev_handle_t dev, uint64_t at, size_t n) {
    (void)dev; ++writes; memset(medium + at, 0xff, n);
    return fail_mutation ? ESP_FAIL : ESP_OK;
}
static int sync_raw(esp_blockdev_handle_t dev) {
    (void)dev; ++syncs; return fail_mutation ? ESP_FAIL : ESP_OK;
}
static int ioctl_raw(esp_blockdev_handle_t dev, uint8_t cmd, void *arg) {
    (void)dev; (void)cmd; (void)arg; ++writes; medium[0] ^= 1;
    return fail_mutation ? ESP_FAIL : ESP_OK;
}
static int release_raw(esp_blockdev_handle_t dev) { (void)dev; ++releases; return ESP_OK; }
static const esp_blockdev_ops_t ops = {
    .read=read_raw, .write=write_raw, .erase=erase_raw, .sync=sync_raw,
    .ioctl=ioctl_raw, .release=release_raw,
};
static void read_page(esp_blockdev_handle_t view, uint64_t at) {
    assert(view->ops->read(view, buffer, sizeof(buffer), at, PAGE) == ESP_OK);
    assert(!memcmp(buffer, medium + at, PAGE));
}
int main(void) {
    for (unsigned i = 0; i < sizeof(medium); ++i) medium[i] = (uint8_t)(i / PAGE + i);
    esp_blockdev_t raw = {.ctx=medium, .ops=&ops,
        .geometry={.disk_size=sizeof(medium), .read_size=PAGE, .write_size=PAGE, .erase_size=PAGE}};
    factory_storage_cache_t cache = {0};
    assert(factory_storage_cache_init(&cache, &raw, PAGE * 128) == ESP_OK && cache.count == 64);
    esp_blockdev_handle_t view = &cache.view;
    assert(!view->ops->release && raw.ops->release);
    read_page(view, 0); read_page(view, 0); assert(reads == 1 && cache.hits == 1);
    /* Far CTZ pointer pages remain reusable while sequential payload advances. */
    for (unsigned i = 1; i < 130; ++i) { read_page(view, i * PAGE); read_page(view, 0); }
    assert(reads == 130 && cache.hits == 130);
    cache.clock = UINT64_MAX; read_page(view, 0); assert(reads == 131);
    view->geometry.disk_size = PAGE * 100;
    assert(view->ops->read(view, buffer, sizeof(buffer), PAGE * 100, PAGE) == ESP_ERR_INVALID_ARG);
    assert(raw.geometry.disk_size == sizeof(medium));
    assert(view->ops->read(view, buffer, PAGE - 1, 0, PAGE) == ESP_ERR_INVALID_ARG);
    assert(view->ops->read(view, buffer, sizeof(buffer), 1, PAGE) == ESP_ERR_INVALID_ARG);
    assert(view->ops->read(view, buffer, sizeof(buffer), UINT64_MAX, PAGE) == ESP_ERR_INVALID_ARG);
    /* Write-through never fills the read cache; failed partial mutations also
     * invalidate previously read data before forwarding to the device. */
    memset(buffer, 0x37, PAGE); fail_mutation = true;
    assert(view->ops->write(view, buffer, 0, PAGE) == ESP_FAIL);
    unsigned before = reads; read_page(view, 0); assert(reads == before + 1);
    assert(view->ops->erase(view, 0, PAGE) == ESP_FAIL);
    before = reads; read_page(view, 0); assert(reads == before + 1);
    esp_blockdev_cmd_arg_erase_t trim = {.start_addr=0, .erase_len=PAGE};
    assert(view->ops->ioctl(view, ESP_BLOCKDEV_CMD_MARK_DELETED, &trim) == ESP_FAIL);
    before = reads; read_page(view, 0); assert(reads == before + 1);
    assert(view->ops->sync(view) == ESP_FAIL && syncs == 1);
    before = reads; read_page(view, 0); assert(reads == before + 1);
    fail_mutation = false;
    assert(view->ops->sync(view) == ESP_OK);
    /* Corruption after writing must be observed at the explicit verification
     * boundary, rather than masked by a cached read from allocation. */
    read_page(view, 0); medium[0] ^= 1;
#ifndef OMIT_READBACK_INVALIDATION
    factory_storage_cache_invalidate(&cache);
#endif
    read_page(view, 0);
    view->device_flags.read_only = true;
    before = writes;
    assert(view->ops->write(view, buffer, 0, PAGE) == ESP_ERR_NOT_SUPPORTED);
    assert(view->ops->erase(view, 0, PAGE) == ESP_ERR_NOT_SUPPORTED);
    assert(view->ops->ioctl(view, ESP_BLOCKDEV_CMD_ERASE_CONTENTS, &trim) == ESP_ERR_NOT_SUPPORTED);
    assert(writes == before);
    factory_storage_cache_invalidate(&cache); fail_read = true;
    assert(view->ops->read(view, buffer, sizeof(buffer), 0, PAGE) == ESP_FAIL);
    fail_read = false; read_page(view, 0);
    factory_storage_cache_deinit(&cache); factory_storage_cache_deinit(&cache);
    assert(!releases && !cache.source && !cache.data);
    /* Low PSRAM retains a correct non-owning passthrough. */
    fail_alloc = 1;
    assert(factory_storage_cache_init(&cache, &raw, PAGE * 64) == ESP_OK && !cache.count);
    before = reads; read_page(&cache.view, 0); read_page(&cache.view, 0); assert(reads == before + 2);
    factory_storage_cache_deinit(&cache); assert(!releases);
    puts("NAND cache: PASS (LRU, geometry, ownership, write/erase/ioctl/sync failures, fresh corruption readback, PSRAM fallback)");
}
'''


def main():
    with tempfile.TemporaryDirectory(prefix='factory-nand-cache-') as directory:
        temp = Path(directory)
        (temp / 'esp_err.h').write_text(ERRORS)
        (temp / 'esp_heap_caps.h').write_text(HEAP)
        (temp / 'test.c').write_text(TEST)
        llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
        cc = os.environ.get('CC') or (str(llvm) if llvm.is_file() else 'cc')
        sdk = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] if sys.platform == 'darwin' else []
        component = ROOT / 'components/app_factory'
        binary = temp / 'test'
        flags = [cc, *sdk, '-std=c11', '-Wall', '-Wextra', '-Werror',
                 '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                 f'-I{temp}', f'-I{component}', *component_includes(), f'-I{IDF / "components/esp_blockdev/include"}',
                 str(temp / 'test.c'), str(source_file('factory_storage_cache.c')), '-o', str(binary)]
        subprocess.run(flags, check=True)
        subprocess.run([str(binary)], check=True)
        if os.environ.get('FACTORY_TEST_CONTROLS') == '1':
            subprocess.run([*flags, '-DOMIT_READBACK_INVALIDATION'], check=True)
            rejected = subprocess.run([str(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            assert rejected.returncode != 0, 'Cache test accepted stale verification reads'


if __name__ == '__main__':
    main()

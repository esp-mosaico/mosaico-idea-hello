#!/usr/bin/env python3
"""Run the pinned RTOS hash loop with real SHA and simulated elapsed time."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from test_idea_device import HEADERS

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tools'))
from factory_paths import vibe_mode_root

TEST = r'''
#include "esp_timer.h"
#include "factory_ideas.h"
#include "ideas_package.h"
#include "freertos/task.h"
#include "psa/crypto.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static int64_t elapsed_us;
static unsigned yields, chunks, fail_at;
unsigned crypto_live, crypto_updates, fail_update_at;
int fail_init, fail_setup, fail_finish;
int64_t esp_timer_get_time(void) { return elapsed_us; }
void vTaskDelay(TickType_t n) { assert(n == 1); elapsed_us += 1000; ++yields; }
static int progress(uint32_t bytes, void *ctx) {
    (void)ctx;
    if (bytes) { ++chunks; elapsed_us += 5000; }
    return fail_at && chunks == fail_at ? ESP_FAIL : ESP_OK;
}
int main(int argc, char **argv) {
    assert(argc == 2);
    FILE *file = fopen(argv[1], "wb"); assert(file);
    static unsigned char data[1024 * 1024 + 31];
    for (unsigned i = 0; i < sizeof(data); ++i) data[i] = (unsigned char)(i * 37);
    assert(fwrite(data, 1, sizeof(data), file) == sizeof(data) && !fclose(file));
    char digest[65]; assert(ideas_hash_data(data, sizeof(data), digest) && !crypto_live);
    assert(ideas_hash_file_progress(argv[1], sizeof(data), digest, progress, NULL) == ESP_OK);
    assert(chunks == 65 && yields == 13 && !crypto_live);
    elapsed_us = (int64_t)UINT32_MAX - 1; yields = chunks = 0;
    assert(ideas_hash_file_progress(argv[1], sizeof(data), digest, progress, NULL) == ESP_OK);
    assert(yields == 13 && !crypto_live); /* Timer continues across the 32-bit boundary. */
    digest[0] = digest[0] == 'a' ? 'b' : 'a';
    assert(ideas_hash_file_progress(argv[1], sizeof(data), digest, NULL, NULL) == ESP_ERR_INVALID_CRC);
    assert(ideas_hash_file_progress(argv[1], sizeof(data) - 1, digest, NULL, NULL) == ESP_ERR_INVALID_SIZE);
    assert(ideas_hash_file_progress(argv[1], sizeof(data) + 1, digest, NULL, NULL) == ESP_ERR_INVALID_SIZE);
    fail_at = 3; chunks = 0;
    assert(ideas_hash_file_progress(argv[1], sizeof(data), digest, progress, NULL) == ESP_FAIL);
    fail_at = 0; fail_update_at = crypto_updates + 3;
    assert(ideas_hash_file_progress(argv[1], sizeof(data), digest, NULL, NULL) == FACTORY_IDEAS_ERR_HASH && !crypto_live);
    puts("IDEA integrity: PASS (full bytes/SHA, bounded yielding, wrong length/digest, cancellation and crypto cleanup)");
}
'''


def main():
    upstream = vibe_mode_root() / 'vibe-mode/components/app_ideas'
    original = upstream / 'src/ideas_integrity.c'
    openssl = Path(os.environ.get('OPENSSL_ROOT_DIR', '/opt/homebrew/opt/openssl@3'))
    with tempfile.TemporaryDirectory(prefix='factory-idea-integrity-') as directory:
        temp = Path(directory)
        for name in ('esp_err.h', 'psa/crypto.h', 'freertos/FreeRTOS.h', 'freertos/task.h'):
            path = temp / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(HEADERS[name])
        (temp / 'esp_timer.h').write_text('#include <stdint.h>\nint64_t esp_timer_get_time(void);\n')
        (temp / 'esp_log.h').write_text('#pragma once\n#define ESP_LOGE(...) ((void)0)\n#define ESP_LOGW(...) ((void)0)\n')
        (temp / 'test.c').write_text(TEST)
        llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
        cc = os.environ.get('CC') or (str(llvm) if llvm.is_file() else 'cc')
        sdk = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] if sys.platform == 'darwin' else []
        binary = temp / 'test'
        command = [cc, *sdk, '-std=c11', '-DESP_PLATFORM', '-Wall', '-Wextra', '-Werror',
                   '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                   f'-I{temp}', f'-I{upstream / "include"}', f'-I{upstream / "private"}', f'-I{openssl / "include"}',
                   str(temp / 'test.c'), f'-L{openssl / "lib"}', '-lcrypto', '-o', str(binary)]
        subprocess.run([*command, str(original)], check=True)
        subprocess.run([str(binary), str(temp / 'payload')], check=True)
        if os.environ.get('FACTORY_TEST_CONTROLS') == '1':
            text = original.read_text()
            changed = text.replace('#ifdef ESP_PLATFORM\n        if (esp_timer_get_time() - last_yield >= 25000)',
                                   '#ifdef ESP_PLATFORM\n        if (esp_timer_get_time() >= last_yield)')
            assert changed != text, 'Update the yield regression control for the pinned source'
            control = temp / 'ideas_integrity.c'
            control.write_text(changed)
            subprocess.run([*command, str(control)], check=True)
            rejected = subprocess.run([str(binary), str(temp / 'payload')],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            assert rejected.returncode != 0, 'Timing check accepted per-chunk sleeps'


if __name__ == '__main__':
    main()

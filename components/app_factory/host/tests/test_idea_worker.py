#!/usr/bin/env python3
"""Run the production save worker with unavailable usage and failing storage."""
from pathlib import Path
from _support import read_backend
from _support import component_includes
import os
import re
import subprocess
import tempfile
from _support import extract_function, cases

COMPONENT = Path(__file__).resolve().parents[2]
source = read_backend()
match = re.search(r'^(?:static )?void factory_hw_idea_save_worker\(void\)\n\{', source, re.M)
end, depth = match.end(), 1
while depth:
    depth += (source[end] == '{') - (source[end] == '}')
    end += 1
body = source[match.start():end]
for name in ('request_idea_save', 'factory_backend_save_idea', 'factory_backend_format_and_save_idea'):
    match = re.search(r'^(?:static )?esp_err_t ' + name + r'\([^\n]*\)\n\{', source, re.M)
    end, depth = match.end(), 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    body += '\n' + source[match.start():end]
body += '\n' + extract_function(source, 'factory_backend_idea_diagnostics')

STUBS = r'''
#include "factory_backend.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_PM_NO_LIGHT_SLEEP 1
#define pdMS_TO_TICKS(n) (n)
#define portTICK_PERIOD_MS 1
#define NAND_ROOT "/nand"
#define ESP_LOGI(...) ((void)0)
static struct {
 factory_snapshot_t state;
 factory_page_t active_page;
 unsigned idea_admitted_at;
 unsigned idea_elapsed_ms;
 void *idea_sleep_lock;
 void *lock;
 bool idea_requested, idea_format_requested, idea_cleanup_pending, storage_checked;
} factory_hw_backend;
static bool mounted;
static unsigned locks, releases, saves, closes, info_calls;
static unsigned language_resets;
static int language_reset_error;
static bool save_reused;
static int mount_error, save_error, close_error;
static int format_error;
static unsigned formats;
static unsigned tick;
static bool transition_delayed;
static void factory_hw_state_lock(void) {}
static void factory_hw_state_unlock(void) {}
static int factory_format_idea_snapshot(const factory_idea_state_t *state, uint32_t elapsed,
                                       char *out, size_t capacity) {
 return snprintf(out, capacity, "%u %u", state->busy, elapsed);
}
static void factory_hw_transition_page(factory_page_t page) { assert(!mounted); if (!transition_delayed) factory_hw_backend.active_page = page; }
static unsigned xTaskGetTickCount(void) { return tick; }
static int esp_pm_lock_create(int type, int arg, const char *name, void **lock) {
 (void)type; (void)arg; (void)name; *lock = &factory_hw_backend; return 0;
}
static int esp_pm_lock_acquire(void *lock) { assert(lock); ++locks; return 0; }
static int esp_pm_lock_release(void *lock) { assert(lock); ++releases; return 0; }
static int factory_storage_close(void) {
 ++closes; if (mounted && close_error) return close_error;
 mounted = false; return 0;
}
static int factory_storage_mount_for_idea_save(void) {
 assert(!mounted); mounted = !mount_error; return mount_error;
}
static int factory_storage_format_for_idea_save(void) {
 assert(!mounted); ++formats; mounted = !format_error; return format_error;
}
/* A regression that consults usage must fail even though mounting works. */
int factory_storage_info(uint64_t *total, uint64_t *free_bytes) {
 ++info_calls; *total = *free_bytes = 0; return -84;
}
static void idea_progress(const factory_idea_state_t *state, void *ctx) { (void)state; (void)ctx; }
static const factory_idea_io_t io = {0};
const factory_idea_io_t *factory_idea_device_io(void) { return &io; }
int factory_idea_save(const factory_idea_io_t *input, const char *root, uint64_t free_bytes,
                     factory_idea_state_t *state, factory_idea_progress_fn progress, void *ctx) {
 (void)progress; (void)ctx;
 assert(mounted && input == &io && !strcmp(root, "/nand/ideas"));
 assert(free_bytes == FACTORY_IDEA_FREE_BYTES_UNKNOWN);
 ++saves; state->saved = state->copy_saved = !save_error; state->phase = FACTORY_IDEA_SAVED;
 state->reused = save_reused;
 return save_error;
}
int factory_locale_reset_selection(void) {
 assert(!mounted && locks == releases + 1U);
 ++language_resets; return language_reset_error;
}
static void factory_power_read_keys(factory_key_t keys[FACTORY_KEY_COUNT]) {
 memset(keys, 0, sizeof(factory_key_t) * FACTORY_KEY_COUNT);
}
'''

TEST = r'''
int main(void) {
 factory_hw_backend.state.page = FACTORY_PAGE_HOME;
 factory_hw_backend.lock = &factory_hw_backend;
 factory_hw_backend.state.idea.checked = true;
 factory_hw_backend.state.language = FACTORY_LANGUAGE_ZH;
 assert(factory_backend_format_and_save_idea() == ESP_ERR_INVALID_STATE && !formats);
 factory_hw_backend.state.idea.busy = true; factory_hw_backend.idea_requested = true;
 factory_hw_idea_save_worker();
 assert(saves == 1 && !info_calls && !mounted && closes == 2);
 assert(locks == 1 && releases == 1 && factory_hw_backend.active_page == FACTORY_PAGE_HOME);
 assert(factory_hw_backend.state.idea.saved && !factory_hw_backend.state.idea.busy && !factory_hw_backend.idea_requested);
 assert(language_resets == 1 && factory_hw_backend.state.language == FACTORY_LANGUAGE_ZH && !factory_hw_backend.state.language_required);
 mount_error = -5;
 factory_hw_idea_save_worker();
 assert(saves == 1 && locks == releases && !mounted);
 assert(language_resets == 1);
 assert(factory_hw_backend.state.idea.error == -5 && factory_hw_backend.state.idea.phase == FACTORY_IDEA_FAILED);
 mount_error = 0; save_error = FACTORY_IDEA_ERR_FULL;
 factory_hw_idea_save_worker();
 assert(saves == 2 && !mounted && locks == releases);
 assert(language_resets == 1);
 assert(factory_hw_backend.state.idea.error == FACTORY_IDEA_ERR_FULL && !factory_hw_backend.state.idea.saved);
 assert(factory_hw_backend.active_page == FACTORY_PAGE_HOME);
 save_error = 0; close_error = -5;
 factory_hw_idea_save_worker();
 assert(saves == 3 && mounted && factory_hw_backend.idea_cleanup_pending && locks == releases);
 assert(language_resets == 1);
 assert(factory_hw_backend.active_page == FACTORY_PAGE_SETTINGS && factory_hw_backend.state.idea.error == -5);
 close_error = 0; assert(factory_storage_close() == 0);
 factory_hw_backend.idea_cleanup_pending = false;
 /* A committed copy followed by a cleanup error is never a format reason. */
 assert(factory_hw_backend.state.idea.copy_saved);
 assert(factory_backend_format_and_save_idea() == ESP_ERR_INVALID_STATE && !formats);
 factory_hw_backend.state.idea.copy_saved = false;
 assert(factory_backend_format_and_save_idea() == 0);
 assert(factory_hw_backend.idea_format_requested && factory_hw_backend.state.idea.phase == FACTORY_IDEA_FORMATTING);
 format_error = -5;
 factory_hw_idea_save_worker();
 assert(formats == 1 && saves == 3 && !mounted && !factory_hw_backend.idea_format_requested);
 assert(language_resets == 1);
 assert(factory_backend_format_and_save_idea() == 0);
 format_error = 0;
 factory_hw_idea_save_worker();
 assert(formats == 2 && saves == 4 && factory_hw_backend.state.idea.saved && !mounted);
 assert(language_resets == 2);
 assert(factory_backend_format_and_save_idea() == ESP_ERR_INVALID_STATE);
 factory_hw_backend.state.idea.saved = false;
 factory_hw_backend.state.idea.copy_saved = false;
 factory_hw_backend.state.idea.phase = FACTORY_IDEA_FAILED;
 factory_hw_backend.state.idea.error = FACTORY_IDEA_ERR_RECORD;
 assert(factory_backend_format_and_save_idea() == ESP_ERR_INVALID_STATE && formats == 2);
 factory_hw_backend.state.idea.error = -5;
 assert(factory_backend_format_and_save_idea() == 0);
 transition_delayed = true; tick = 4000;
 factory_hw_idea_save_worker();
 assert(factory_hw_backend.state.idea.error == ESP_ERR_TIMEOUT && !factory_hw_backend.state.idea.busy);
 assert(!factory_hw_backend.idea_requested && !factory_hw_backend.idea_format_requested && formats == 2 && saves == 4);
 assert(language_resets == 2);
 /* A failed preference commit preserves the verified copy and permits only
  * a normal retry, which must also reset language when it reuses that copy. */
 transition_delayed = false; language_reset_error = -9;
 factory_hw_idea_save_worker();
 assert(language_resets == 3 && factory_hw_backend.state.idea.copy_saved && !factory_hw_backend.state.idea.saved);
 assert(factory_hw_backend.state.idea.error == FACTORY_IDEA_ERR_RECORD && factory_hw_backend.state.idea.phase == FACTORY_IDEA_FAILED);
 assert(factory_backend_format_and_save_idea() == ESP_ERR_INVALID_STATE && formats == 2);
 language_reset_error = 0; save_reused = true;
 factory_hw_idea_save_worker();
 assert(language_resets == 4 && factory_hw_backend.state.idea.saved && factory_hw_backend.state.idea.reused);
 assert(factory_hw_backend.state.language == FACTORY_LANGUAGE_ZH && !factory_hw_backend.state.language_required);
 assert(!info_calls);
 /* Ordinary remote admission uses the same guards as the UI. */
 factory_hw_backend.state.idea.checked = false;
 assert(factory_backend_save_idea() == ESP_ERR_INVALID_STATE);
 factory_hw_backend.state.idea.checked = true; factory_hw_backend.state.idea.busy = true;
 assert(factory_backend_save_idea() == ESP_ERR_INVALID_STATE);
 factory_hw_backend.state.idea.busy = false; factory_hw_backend.idea_cleanup_pending = true;
 assert(factory_backend_save_idea() == ESP_ERR_INVALID_STATE);
 factory_hw_backend.idea_cleanup_pending = false; factory_hw_backend.state.eeprom_busy = true;
 assert(factory_backend_save_idea() == ESP_ERR_INVALID_STATE);
 factory_hw_backend.state.eeprom_busy = false; factory_hw_backend.state.page = FACTORY_PAGE_SLEEP;
 assert(factory_backend_save_idea() == ESP_ERR_INVALID_STATE);
 factory_hw_backend.state.page = FACTORY_PAGE_HOME; factory_hw_backend.state.system.sleeping = true;
 assert(factory_backend_save_idea() == ESP_ERR_INVALID_STATE);
 factory_hw_backend.state.system.sleeping = false; factory_hw_backend.idea_elapsed_ms = 73;
 assert(factory_backend_save_idea() == ESP_OK && factory_hw_backend.idea_requested && !factory_hw_backend.idea_format_requested);
 assert(factory_hw_backend.idea_elapsed_ms == 0);
 char timing[32];
 tick += 123;
 assert(factory_backend_idea_diagnostics(timing, sizeof(timing)) > 0 && !strcmp(timing, "1 123"));
 factory_hw_backend.state.idea.busy = false; factory_hw_backend.idea_elapsed_ms = 121; tick += 1000;
 assert(factory_backend_idea_diagnostics(timing, sizeof(timing)) > 0 && !strcmp(timing, "0 121"));
 factory_hw_backend.state.idea.busy = true; factory_hw_backend.idea_admitted_at = UINT32_MAX - 10U; tick = 5;
 assert(factory_backend_idea_diagnostics(timing, sizeof(timing)) > 0 && !strcmp(timing, "1 16"));
 puts("IDEA worker: PASS (unavailable usage does not gate saving; mount/write/cleanup errors and sleep lock)");
 return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='factory-idea-worker-') as name:
    temp = Path(name)
    (temp / 'esp_gsp.h').write_text('#pragma once\ntypedef void *esp_gsp_handle_t;\n')
    mutations = (
        ('skip-language-reset', body.replace('factory_locale_reset_selection()', 'ESP_OK')),
        ('reset-on-save-failure', body.replace('if (err == ESP_OK) {\n        /* NAND commit', 'if (true) {\n        /* NAND commit')),
        ('skip-reused-language-reset', body.replace('if (err == ESP_OK) {\n        /* NAND commit', 'if (err == ESP_OK && !state.reused) {\n        /* NAND commit')),
        ('ignore-language-reset-failure', body.replace('if (reset != ESP_OK) err = FACTORY_IDEA_ERR_RECORD;', '(void)reset;')),
    )
    for label, candidate in cases(('production', body), controls=mutations):
        assert label == 'production' or candidate != body, label
        (temp / 'test.c').write_text(STUBS + candidate + TEST)
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                        '-I' + str(temp), '-I' + str(COMPONENT), *component_includes(), str(temp / 'test.c'),
                        '-o', str(temp / 'test')], check=True)
        result = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
        assert (result.returncode == 0) == (label == 'production'), (label, result.stdout, result.stderr)
        if label == 'production': print(result.stdout, end='')

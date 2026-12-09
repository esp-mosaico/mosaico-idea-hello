#!/usr/bin/env python3
"""Exercise the real save RPC admission, status formatting and invalid requests."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
from _support import component_includes, extract_function

COMPONENT = Path(__file__).resolve().parents[2]
SOURCE = (COMPONENT / 'factory_diagnostics.c').read_text()
STUBS = r'''
#include "factory_diagnostics.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
typedef int esp_err_t;
typedef struct { const uint8_t *payload; size_t payload_size; } esp_iris_rpc_request_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
static factory_idea_state_t state = {.checked=true};
static unsigned admissions;
uint32_t factory_feedback_count(void) { return 0; }
int factory_backend_save_idea(void) {
    if (state.busy) return ESP_ERR_INVALID_STATE;
    ++admissions; state.busy=true; state.phase=FACTORY_IDEA_CHECKING; return 0;
}
int factory_backend_idea_diagnostics(char *out, size_t capacity) {
    return factory_format_idea_snapshot(&state, UINT32_MAX, out, capacity);
}
'''
TEST = r'''
int main(void) {
    char reply[384]; size_t size=0;
    uint8_t payload[]={1,0};
    esp_iris_rpc_request_t request={.payload=payload};
    assert(idea_save_rpc(&request,(uint8_t *)reply,sizeof(reply),&size,NULL)==ESP_OK && !admissions);
    request.payload_size=2;
    assert(idea_save_rpc(&request,(uint8_t *)reply,sizeof(reply),&size,NULL)==ESP_ERR_INVALID_SIZE && !admissions);
    request.payload_size=1;
    for (unsigned value=0; value<256; ++value) {
        if (value==1) continue;
        payload[0]=(uint8_t)value;
        assert(idea_save_rpc(&request,(uint8_t *)reply,sizeof(reply),&size,NULL)==ESP_ERR_INVALID_ARG);
    }
    assert(!admissions); payload[0]=1;
    assert(idea_save_rpc(&request,(uint8_t *)reply,sizeof(reply)-1,&size,NULL)==ESP_ERR_INVALID_SIZE && !admissions);
    assert(idea_save_rpc(&request,(uint8_t *)reply,sizeof(reply),&size,NULL)==ESP_OK && admissions==1);
    assert(state.busy && state.phase==FACTORY_IDEA_CHECKING && size<sizeof(reply));
    assert(idea_save_rpc(&request,(uint8_t *)reply,sizeof(reply),&size,NULL)==ESP_ERR_INVALID_STATE && admissions==1);
    state=(factory_idea_state_t){.phase=FACTORY_IDEA_SAVED,.checked=true,.saved=true,.copy_saved=true,
        .generation=UINT32_MAX,.completed=UINT64_MAX,.total=UINT64_MAX,.error=INT_MIN};
    request.payload_size=0;
    assert(idea_save_rpc(&request,(uint8_t *)reply,sizeof(reply),&size,NULL)==ESP_OK && admissions==1);
    puts(reply);
}
'''


def main():
    with tempfile.TemporaryDirectory(prefix='factory-idea-rpc-') as directory:
        temp = Path(directory)
        (temp / 'esp_gsp.h').write_text('#pragma once\ntypedef void *esp_gsp_handle_t;\n')
        (temp / 'test.c').write_text(STUBS + extract_function(SOURCE, 'idea_save_rpc') + TEST)
        binary = temp / 'test'
        llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
        cc = os.environ.get('CC') or (str(llvm) if llvm.is_file() else 'cc')
        sdk = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] if sys.platform == 'darwin' else []
        subprocess.run([cc, *sdk, '-std=c11', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        f'-I{temp}', f'-I{COMPONENT}', *component_includes(), str(temp / 'test.c'),
                        str(COMPONENT / 'factory_diagnostics.c'), '-o', str(binary)], check=True)
        state = json.loads(subprocess.check_output([str(binary)], text=True))
        assert state['generation'] == state['elapsed_ms'] == 2**32-1
        assert state['completed'] == state['total'] == 2**64-1
        assert state['error'] == -2**31 and state['saved'] == 1 and state['busy'] == 0
        print('IDEA RPC: PASS (read-only status, save callback, busy rejection, all invalid commands, reply bounds, exact 64-bit progress)')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Run the production catalog against real host directories and count volume walks."""
import os
from pathlib import Path
from _support import read_backend
from _support import source_file, component_includes
import re
import subprocess
import tempfile
from _support import controls_enabled, extract_function

component = Path(__file__).resolve().parents[2]
source = read_backend()


def function(name):
    return extract_function(source, name)


STUBS = r'''
#include <assert.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "factory_backend.h"
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_LOGE(...) ((void)0)
#define ESP_LOGW(...) ((void)0)
#define NAND_ROOT filesystem_root
static const char *filesystem_root;
static struct {
 factory_snapshot_t state;bool storage_checked;
 factory_file_t file_scratch[FACTORY_FILE_MAX];
 char current_path[192],scratch_path[256],preview[512];
} factory_hw_backend;
static unsigned capacity_queries;
static void factory_hw_state_lock(void){}
static void factory_hw_state_unlock(void){}
static int nand_mount(void){return 0;}
static int factory_storage_info(uint64_t *total,uint64_t *free_bytes){++capacity_queries;*total=1000000;*free_bytes=900000;return 0;}
'''

TESTS = r'''
int main(int argc,char **argv){
 assert(argc==2);filesystem_root=argv[1];strlcpy(factory_hw_backend.state.nand_path,filesystem_root,sizeof(factory_hw_backend.state.nand_path));
 factory_page_t page;
 assert(!command_page(FACTORY_CMD_NAND_DELETE,&page));
 assert(command_page(FACTORY_CMD_NAND_REFRESH,&page)&&page==FACTORY_PAGE_NAND);
 assert(factory_hw_nand_scan(false)&&capacity_queries==1&&factory_hw_backend.state.files_valid&&factory_hw_backend.state.storage_valid);
 assert(factory_hw_backend.state.storage_checked&&factory_hw_backend.state.file_count==2);
 unsigned regular=0;while(factory_hw_backend.state.files[regular].directory)++regular;
 uint32_t selection=factory_hw_backend.state.file_selection_generation;
 factory_hw_nand_select(regular);
 assert(!factory_hw_backend.state.file_selection_ok&&factory_hw_backend.state.file_selection_generation==selection+1);
 assert(!strcmp(factory_hw_backend.state.nand_path,filesystem_root)&&factory_hw_backend.state.files_valid&&factory_hw_backend.state.file_count==2);
 assert(factory_hw_backend.state.selected_file==-1&&!factory_hw_backend.state.file_content[0]);
 unsigned folder=0;while(!factory_hw_backend.state.files[folder].directory)++folder;
 factory_hw_nand_select(folder);assert(factory_hw_backend.state.files_valid&&factory_hw_backend.state.file_count==1&&capacity_queries==1);
 assert(strstr(factory_hw_backend.state.nand_path,"/child"));
 factory_hw_nand_up();assert(factory_hw_backend.state.files_valid&&factory_hw_backend.state.file_count==2&&capacity_queries==1);
 assert(!strcmp(factory_hw_backend.state.nand_path,filesystem_root));
 assert(factory_hw_nand_scan(false)&&capacity_queries==1);
 assert(factory_hw_nand_scan(true)&&capacity_queries==2);
 factory_hw_backend.state.system.preferences=(factory_preferences_t){.brightness=70,.volume=60,.eco=true};
 factory_hw_backend.state.system.effective_brightness=30;
 strlcat(factory_hw_backend.state.nand_path,"/missing",sizeof(factory_hw_backend.state.nand_path));
 assert(!factory_hw_nand_scan(false)&&capacity_queries==2&&!factory_hw_backend.state.files_valid&&factory_hw_backend.state.storage_valid);
 assert(factory_hw_backend.state.system.preferences.brightness==70&&factory_hw_backend.state.system.preferences.volume==60&&factory_hw_backend.state.system.preferences.eco);
 assert(factory_hw_backend.state.system.effective_brightness==30);
 factory_hw_nand_up();assert(factory_hw_backend.state.files_valid&&factory_hw_backend.state.file_count==2&&capacity_queries==2);
 return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="factory-catalog-") as directory:
    root = Path(directory)
    nand = root / "nand"
    (nand / "child").mkdir(parents=True)
    (nand / "info.txt").write_text("metadata only")
    (nand / "child/log.txt").write_text("entry")
    (nand / ("x" * 80)).write_text("long name is skipped")
    (root / "esp_gsp.h").write_text("#pragma once\ntypedef void *esp_gsp_handle_t;\n")
    names = ("make_path", "factory_hw_file_completion_locked", "factory_hw_file_completion", "invalidate_files_locked",
             "invalidate_files", "factory_hw_nand_scan", "selection_failed", "factory_hw_nand_select", "factory_hw_nand_up", "command_page")
    production = "\n".join(function(n) for n in names)
    binary = root / "test"
    for negative in ([False, True] if controls_enabled() else [False]):
        body = production
        if negative:
            guard = ' ||\n            !factory_hw_backend.state.files[index].directory'
            assert guard in body
            body = body.replace(guard, '', 1)
        (root / "test.c").write_text(STUBS + "\n" + body + TESTS)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-D_DEFAULT_SOURCE", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-I" + str(root), "-I" + str(component), *component_includes(), str(root / "test.c"), "-o", str(binary)], check=True)
        result = subprocess.run([str(binary), str(nand)], capture_output=True)
        assert (result.returncode != 0) == negative, result.stderr
assert not re.search(r'\b(?:remove|rmdir|unlink|fwrite|fopen|fread)\s*\(', source), 'File data access returned to the metadata-only catalog'
storage = (source_file('factory_storage.c')).read_text()
# IDEA saving has a separate writable mount; the catalog mutation guard above
# protects browsing without imposing the retired global read-only policy.
assert re.search(r'\.format_if_mount_failed\s*=\s*false', storage)
assert re.search(r'\.grow_on_mount\s*=\s*false', storage)
print("File catalog: PASS (read-only policy, rejected delete command, real directories, parent navigation, metadata, failure recovery, cached capacity)")

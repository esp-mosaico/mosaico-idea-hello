"""Compare metadata capacity with unmodified LittleFS on real in-memory volumes."""

import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from _support import component_includes, source_file

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tools"))
from extend_littlefs import extend
from factory_paths import managed_components

LFS = managed_components() / "joltwallet__littlefs/src/littlefs"

TEST = r"""
#define factory_lfs_metadata_blocks real_metadata_blocks
#include "lfs.c"
#undef factory_lfs_metadata_blocks
#include "factory_storage_volume.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BLOCK_SIZE 2048u
#define BLOCK_COUNT 16384u
static unsigned char *disk;
static unsigned long reads, writes, comparisons;
static bool fail_reads;
static bool fail_usage;
static unsigned usage_calls;
lfs_ssize_t factory_lfs_metadata_blocks(lfs_t *fs) {
 ++usage_calls;
 return fail_usage ? LFS_ERR_CORRUPT : real_metadata_blocks(fs);
}
static int rd(const struct lfs_config *c,lfs_block_t b,lfs_off_t o,void *p,lfs_size_t n){
 (void)c;assert(b<BLOCK_COUNT&&o+n<=BLOCK_SIZE);reads++;
 if(fail_reads)return LFS_ERR_IO;
 memcpy(p,disk+(size_t)b*BLOCK_SIZE+o,n);return 0;
}
static int wr(const struct lfs_config *c,lfs_block_t b,lfs_off_t o,const void *p,lfs_size_t n){
 (void)c;assert(b<BLOCK_COUNT&&o+n<=BLOCK_SIZE);writes++;
 unsigned char *d=disk+(size_t)b*BLOCK_SIZE+o;const unsigned char *s=p;
 for(unsigned i=0;i<n;i++){assert((d[i]&s[i])==s[i]);d[i]&=s[i];}return 0;
}
static int er(const struct lfs_config *c,lfs_block_t b){
 (void)c;assert(b<BLOCK_COUNT);writes++;memset(disk+(size_t)b*BLOCK_SIZE,255,BLOCK_SIZE);return 0;
}
static int sy(const struct lfs_config *c){(void)c;return 0;}
static int source_read(esp_blockdev_handle_t source,void *dst,size_t capacity,uint64_t offset,size_t length){
 assert(capacity>=length&&offset+length<=source->geometry.disk_size);
 return rd(NULL,(lfs_block_t)(offset/BLOCK_SIZE),(lfs_off_t)(offset%BLOCK_SIZE),dst,(lfs_size_t)length);
}
static unsigned char chunk[4096];
static void put(lfs_t *fs,const char *name,unsigned size){
 lfs_file_t f;assert(!lfs_file_open(fs,&f,name,LFS_O_WRONLY|LFS_O_CREAT|LFS_O_TRUNC));
 for(unsigned off=0;off<size;){unsigned n=lfs_min(size-off,sizeof(chunk));
  assert(lfs_file_write(fs,&f,chunk,n)==(lfs_ssize_t)n);off+=n;}
 assert(!lfs_file_close(fs,&f));
}
static void check_file(lfs_t *fs,const char *name,unsigned size){
 lfs_file_t f;assert(!lfs_file_open(fs,&f,name,LFS_O_RDONLY));
 assert(lfs_file_size(fs,&f)==(lfs_soff_t)size);
 unsigned char data[sizeof(chunk)];
 for(unsigned off=0;off<size;){unsigned n=lfs_min(size-off,sizeof(data));
  assert(lfs_file_read(fs,&f,data,n)==(lfs_ssize_t)n);
  assert(!memcmp(data,chunk,n));off+=n;}
 assert(!lfs_file_close(fs,&f));
}
static void equal(lfs_t *fs,bool large){
 lfs_cache_drop(fs,&fs->rcache);reads=0;
 lfs_ssize_t slow=lfs_fs_size(fs);unsigned long slow_reads=reads;
 lfs_cache_drop(fs,&fs->rcache);reads=0;unsigned long prior_writes=writes;
 lfs_ssize_t fast=factory_lfs_metadata_blocks(fs);unsigned long fast_reads=reads;
 assert(slow>=0&&fast==slow&&writes==prior_writes);comparisons++;
 if(large){assert(slow_reads>fast_reads*15);
  printf("19 MiB volume: blocks=%ld upstream_reads=%lu metadata_reads=%lu\n",(long)fast,slow_reads,fast_reads);}
}
int main(void){
 disk=malloc((size_t)BLOCK_COUNT*BLOCK_SIZE);assert(disk);memset(disk,255,(size_t)BLOCK_COUNT*BLOCK_SIZE);
 for(unsigned i=0;i<sizeof(chunk);i++)chunk[i]=(unsigned char)(i*29u);
 const struct lfs_config cfg={.read=rd,.prog=wr,.erase=er,.sync=sy,
  .read_size=BLOCK_SIZE,.prog_size=BLOCK_SIZE,.block_size=BLOCK_SIZE,.block_count=BLOCK_COUNT,
  .cache_size=BLOCK_SIZE,.lookahead_size=128,.block_cycles=100};
 lfs_t fs;assert(!lfs_format(&fs,&cfg));assert(!lfs_mount(&fs,&cfg));equal(&fs,false);
 assert(factory_lfs_metadata_blocks(NULL)==LFS_ERR_INVAL);
 assert(!lfs_mkdir(&fs,"a"));assert(!lfs_mkdir(&fs,"a/b"));assert(!lfs_mkdir(&fs,"a/b/c"));
 unsigned sizes[]={0,1,255,256,257,2047,2048,2049,4087,4088,4096,4097,8191,8192,65535};
 for(unsigned i=0;i<sizeof(sizes)/sizeof(*sizes);i++){
  char path[64];snprintf(path,sizeof(path),"a/b/c/boundary%u",i);put(&fs,path,sizes[i]);equal(&fs,false);}
 for(unsigned i=0;i<180;i++){char path[64];snprintf(path,sizeof(path),"a/inline%03u",i);put(&fs,path,i%150);}
 equal(&fs,false);
 unsigned seed=1234;
 for(unsigned i=0;i<80;i++){
  seed=seed*1664525u+1013904223u;char path[64];snprintf(path,sizeof(path),"a/b/mut%u",i%12);
  put(&fs,path,seed%100000u);if(i%7==0)assert(!lfs_remove(&fs,path));
  if(i%8==0)equal(&fs,false);
 }
 assert(!lfs_rename(&fs,"a/b/c/boundary1","a/renamed"));equal(&fs,false);
 put(&fs,"large.bin",19u*1024u*1024u);equal(&fs,true);
 assert(!lfs_unmount(&fs));assert(!lfs_mount(&fs,&cfg));equal(&fs,true);
 lfs_dir_t dir;assert(!lfs_dir_open(&fs,&dir,"a"));
 assert(factory_lfs_metadata_blocks(&fs)==LFS_ERR_INVAL);assert(!lfs_dir_close(&fs,&dir));
 fail_reads=true;lfs_cache_drop(&fs,&fs.rcache);
 assert(factory_lfs_metadata_blocks(&fs)==LFS_ERR_IO);fail_reads=false;equal(&fs,false);
 unsigned char *backup=malloc(2*BLOCK_SIZE);assert(backup);memcpy(backup,disk,2*BLOCK_SIZE);
 memset(disk,0,2*BLOCK_SIZE);lfs_cache_drop(&fs,&fs.rcache);
 assert(factory_lfs_metadata_blocks(&fs)<0);memcpy(disk,backup,2*BLOCK_SIZE);free(backup);equal(&fs,false);
 const lfs_ssize_t expected=factory_lfs_metadata_blocks(&fs);assert(expected>0);
 assert(!lfs_unmount(&fs));
 const struct block_ops ops={.read=source_read};
 struct esp_blockdev source={.ops=&ops,.geometry={.read_size=BLOCK_SIZE,.write_size=BLOCK_SIZE,
  .erase_size=BLOCK_SIZE,.disk_size=((uint64_t)BLOCK_COUNT+64)*BLOCK_SIZE}};
 uint64_t total=0,used=0;unsigned long prior_writes=writes;
 assert(!factory_storage_volume_info(&source,&total,&used));
 assert(total==(uint64_t)BLOCK_COUNT*BLOCK_SIZE&&used==(uint64_t)expected*BLOCK_SIZE);
 assert(source.geometry.disk_size==((uint64_t)BLOCK_COUNT+64)*BLOCK_SIZE&&writes==prior_writes);
 assert(!factory_storage_volume_size(&source,&total)&&total==(uint64_t)BLOCK_COUNT*BLOCK_SIZE);
 fail_usage=true;
 assert(factory_storage_volume_info(&source,&total,&used)==ESP_FAIL);
 unsigned prior_usage=usage_calls;
 assert(!factory_storage_volume_size(&source,&total)&&total==(uint64_t)BLOCK_COUNT*BLOCK_SIZE);
 assert(usage_calls==prior_usage&&writes==prior_writes); /* Writable geometry never scans usage. */
 fail_usage=false;
 fail_reads=true;total=used=123;
 assert(factory_storage_volume_info(&source,&total,&used)!=ESP_OK&&total==0&&used==0);fail_reads=false;
 /* A larger current FTL capacity must not resize a pre-existing filesystem.
  * The former writable configuration is the negative control. */
 struct lfs_config expanded=cfg;expanded.block_count+=64;
 lfs_t mismatched;prior_writes=writes;
 assert(lfs_mount(&mismatched,&expanded)==LFS_ERR_INVAL&&writes==prior_writes);
 assert(!factory_storage_volume_size(&source,&total));
 struct lfs_config preserved=expanded;preserved.block_count=(lfs_size_t)(total/BLOCK_SIZE);
 lfs_t writer;assert(!lfs_mount(&writer,&preserved));
 check_file(&writer,"large.bin",19u*1024u*1024u);
 put(&writer,"preserved-write.bin",8193);
 check_file(&writer,"large.bin",19u*1024u*1024u);
 check_file(&writer,"preserved-write.bin",8193);
 assert(!lfs_unmount(&writer));
 assert(source.geometry.disk_size==((uint64_t)BLOCK_COUNT+64)*BLOCK_SIZE);
 source.geometry.read_size=0;assert(factory_storage_volume_info(&source,&total,&used)==ESP_ERR_INVALID_ARG);
 assert(factory_storage_volume_info(NULL,&total,&used)==ESP_ERR_INVALID_ARG);
 assert(factory_storage_volume_info(&source,&total,NULL)==ESP_ERR_INVALID_ARG);free(disk);
 printf("Metadata capacity: PASS (%lu upstream comparisons; empty/inline/CTZ boundaries, nested/split directories, fragmentation, rename/delete/truncate, remount, read/corruption errors, read-only probe, expanded-capacity writable remount with old-file preservation and negative control)\n",comparisons);
 return 0;
}
"""

with tempfile.TemporaryDirectory(prefix="factory-metadata-usage-") as name:
    temp = Path(name)
    extend(LFS / "lfs.c", source_file("factory_lfs_usage.inc"), temp / "lfs.c")
    (temp / "esp_err.h").write_text("""#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_SIZE 0x104
""")
    (temp / "esp_blockdev.h").write_text("""#pragma once
#include <stdint.h>
#include <stddef.h>
#include "esp_err.h"
typedef struct esp_blockdev *esp_blockdev_handle_t;
struct block_ops {esp_err_t (*read)(esp_blockdev_handle_t,void*,size_t,uint64_t,size_t);};
struct esp_blockdev {const struct block_ops *ops;struct {size_t read_size,write_size,erase_size;uint64_t disk_size;} geometry;};
""")
    (temp / "esp_log.h").write_text(
        "#define ESP_LOGE(tag,...) ((void)(tag))\n#define ESP_LOGW(tag,...) ((void)(tag))\n"
    )
    (temp / "test.c").write_text(TEST)
    command = [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-DLFS_NO_DEBUG",
        "-DLFS_NO_WARN",
        "-DLFS_NO_ERROR",
        "-I" + str(temp),
        "-I" + str(LFS),
        *component_includes(),
        str(temp / "test.c"),
        str(LFS / "lfs_util.c"),
        str(source_file("factory_storage_volume.c")),
        "-o",
        str(temp / "test"),
    ]
    command[1:1] = shlex.split(os.environ.get("FACTORY_TEST_CFLAGS", ""))
    subprocess.run(command, check=True)
    subprocess.run([str(temp / "test")], check=True)

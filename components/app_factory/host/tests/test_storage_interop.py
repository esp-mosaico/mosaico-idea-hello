#!/usr/bin/env python3
"""Alternate real LittleFS implementations on one disposable in-memory volume."""
from pathlib import Path
from _support import source_file
import ctypes
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tools'))
from factory_paths import managed_components
from extend_littlefs import extend

LFS = managed_components() / 'joltwallet__littlefs/src/littlefs'
# Point at Utils' resolved LittleFS to check that checkout; the default checks
# our private extension against the pinned, unextended upstream implementation.
PEER = Path(os.environ.get('FACTORY_COMPAT_LITTLEFS', str(LFS))).resolve()

HELPER = r'''
#include "lfs.h"
#include <string.h>
#include <stdint.h>
#define BLOCK_SIZE 2048u
#define BLOCK_COUNT 256u
static unsigned char *disk;
static lfs_t fs;
static int cut_after = -1;
static unsigned operations;
static int power_lost, torn_operation;
void set_power_cut(int after, int torn) {
 cut_after = after; torn_operation = torn; operations = 0; power_lost = 0;
}
unsigned operation_count(void) { return operations; }
static int cut_operation(void) {
 if (power_lost) return 1;
 ++operations;
 if (cut_after < 0) return 0;
 if (!cut_after--) { power_lost = 1; return 1; }
 return 0;
}
static int read_block(const struct lfs_config *c, lfs_block_t b, lfs_off_t o, void *p, lfs_size_t n) {
 (void)c; if (power_lost || b >= BLOCK_COUNT || o + n > BLOCK_SIZE) return LFS_ERR_IO;
 memcpy(p, disk + b * BLOCK_SIZE + o, n); return 0;
}
static int write_block(const struct lfs_config *c, lfs_block_t b, lfs_off_t o, const void *p, lfs_size_t n) {
 (void)c; if (power_lost || b >= BLOCK_COUNT || o + n > BLOCK_SIZE) return LFS_ERR_IO;
 unsigned char *d = disk + b * BLOCK_SIZE + o; const unsigned char *s = p;
 if (cut_operation()) {
  if (torn_operation) for (unsigned i = 0; i < n / 2; ++i) d[i] &= s[i];
  return LFS_ERR_IO;
 }
 for (unsigned i = 0; i < n; ++i) {
  if ((d[i] & s[i]) != s[i]) return LFS_ERR_IO;
  d[i] &= s[i];
 }
 return 0;
}
static int erase_block(const struct lfs_config *c, lfs_block_t b) {
 (void)c; if (power_lost || b >= BLOCK_COUNT) return LFS_ERR_IO;
 if (cut_operation()) {
  if (torn_operation) memset(disk + b * BLOCK_SIZE, 255, BLOCK_SIZE / 2);
  return LFS_ERR_IO;
 }
 memset(disk + b * BLOCK_SIZE, 255, BLOCK_SIZE); return 0;
}
static int sync_disk(const struct lfs_config *c) { (void)c; return cut_operation() ? LFS_ERR_IO : 0; }
static const struct lfs_config cfg = {.read = read_block, .prog = write_block,
 .erase = erase_block, .sync = sync_disk, .read_size = BLOCK_SIZE, .prog_size = BLOCK_SIZE,
 .block_size = BLOCK_SIZE, .block_count = BLOCK_COUNT, .cache_size = BLOCK_SIZE,
 .lookahead_size = 32, .block_cycles = 100};
int volume_open(void *memory, int format) {
 disk = memory; if (format) { int err = lfs_format(&fs, &cfg); if (err) return err; }
 return lfs_mount(&fs, &cfg);
}
int volume_close(void) { return lfs_unmount(&fs); }
int volume_free(void) {
 lfs_ssize_t used = lfs_fs_size(&fs);
 return used < 0 ? used : (int)((BLOCK_COUNT - used) * BLOCK_SIZE);
}
int put_file(const char *path, unsigned size, unsigned seed) {
 lfs_file_t f; int err = lfs_file_open(&fs, &f, path, LFS_O_WRONLY | LFS_O_CREAT | LFS_O_TRUNC);
 if (err) return err;
 unsigned char data[BLOCK_SIZE];
 for (unsigned i = 0; i < sizeof(data); ++i) data[i] = (unsigned char)(seed + i * 29u);
 for (unsigned offset = 0; offset < size;) {
  unsigned n = size - offset < sizeof(data) ? size - offset : sizeof(data);
  lfs_ssize_t result = lfs_file_write(&fs, &f, data, n);
  if (result != (lfs_ssize_t)n) { err = result < 0 ? result : LFS_ERR_IO; break; }
  offset += n;
 }
 if (!err) err = lfs_file_sync(&fs, &f);
 int closed = lfs_file_close(&fs, &f);
 return err ? err : closed;
}
int check_file(const char *path, unsigned size, unsigned seed) {
 lfs_file_t f; int err = lfs_file_open(&fs, &f, path, LFS_O_RDONLY);
 if (err) return err;
 if (lfs_file_size(&fs, &f) != (lfs_soff_t)size) err = LFS_ERR_CORRUPT;
 unsigned char data[BLOCK_SIZE];
 for (unsigned offset = 0; !err && offset < size;) {
  unsigned n = size - offset < sizeof(data) ? size - offset : sizeof(data);
  if (lfs_file_read(&fs, &f, data, n) != (lfs_ssize_t)n) { err = LFS_ERR_IO; break; }
  for (unsigned i = 0; i < n; ++i)
   if (data[i] != (unsigned char)(seed + i * 29u)) { err = LFS_ERR_CORRUPT; break; }
  offset += n;
 }
 int closed = lfs_file_close(&fs, &f);
 return err ? err : closed;
}
int move_file(const char *from, const char *to) { return lfs_rename(&fs, from, to); }
int remove_file(const char *path) { return lfs_remove(&fs, path); }
int commit_generation(void) {
 int err = put_file(".incoming", 24576, 29);
 if (!err) err = lfs_rename(&fs, "current.bin", ".previous");
 if (!err) err = lfs_rename(&fs, ".incoming", "current.bin");
 if (!err) err = lfs_remove(&fs, ".previous");
 return err;
}
'''


def library(temp, name, directory, source):
    output = temp / (name + '.so')
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-shared', '-fPIC',
                    '-DLFS_NO_DEBUG', '-DLFS_NO_WARN', '-DLFS_NO_ERROR',
                    '-I' + str(directory), str(source), str(directory / 'lfs_util.c'),
                    str(temp / 'helper.c'), '-o', str(output)], check=True)
    lib = ctypes.CDLL(str(output))
    lib.volume_open.argtypes = [ctypes.c_void_p, ctypes.c_int]
    for operation in ('put_file', 'check_file'):
        getattr(lib, operation).argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_uint]
    lib.move_file.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    lib.remove_file.argtypes = [ctypes.c_char_p]
    lib.set_power_cut.argtypes = [ctypes.c_int, ctypes.c_int]
    lib.operation_count.restype = ctypes.c_uint
    return lib


with tempfile.TemporaryDirectory(prefix='factory-storage-interop-') as name:
    temp = Path(name)
    (temp / 'helper.c').write_text(HELPER)
    extend(LFS / 'lfs.c', source_file('factory_lfs_usage.inc'), temp / 'lfs.c')
    factory = library(temp, 'factory', LFS, temp / 'lfs.c')
    peer = library(temp, 'peer', PEER, PEER / 'lfs.c')
    for creator, other in ((peer, factory), (factory, peer)):
        disk = ctypes.create_string_buffer(b'\xff' * (2048 * 256))
        assert creator.volume_open(disk, 1) == 0
        assert creator.put_file(b'original.bin', 16384, 7) == 0
        assert creator.put_file(b'occupied.bin', 300 * 1024, 11) == 0
        assert 65536 < creator.volume_free() < 256 * 1024
        assert creator.volume_close() == 0
        assert other.volume_open(disk, 0) == 0
        assert other.check_file(b'original.bin', 16384, 7) == 0
        assert other.put_file(b'.incoming', 16384, 13) == 0
        assert other.move_file(b'.incoming', b'saved.bin') == 0
        # Real block allocation exhaustion, not an injected return code.
        assert other.put_file(b'exhaust.bin', 512 * 1024, 19) == -28
        assert other.check_file(b'original.bin', 16384, 7) == 0
        assert other.check_file(b'saved.bin', 16384, 13) == 0
        assert other.volume_close() == 0
        assert creator.volume_open(disk, 0) == 0
        assert creator.check_file(b'original.bin', 16384, 7) == 0
        assert creator.check_file(b'saved.bin', 16384, 13) == 0
        assert creator.remove_file(b'exhaust.bin') == 0
        assert creator.put_file(b'retry.bin', 8192, 23) == 0
        assert creator.volume_close() == 0
        assert other.volume_open(disk, 0) == 0
        assert other.check_file(b'retry.bin', 8192, 23) == 0
        assert other.volume_close() == 0
    # Crash at every physical program/erase/sync boundary, including a torn
    # operation. Remount through the other implementation without flushing RAM.
    # The foreign file and at least one complete committed generation survive.
    power_cuts = 0
    for writer, reader in ((factory, peer), (peer, factory)):
        disk = ctypes.create_string_buffer(b'\xff' * (2048 * 256))
        writer.set_power_cut(-1, 0)
        assert writer.volume_open(disk, 1) == 0
        assert writer.put_file(b'foreign.bin', 16384, 7) == 0
        assert writer.put_file(b'current.bin', 32768, 11) == 0
        assert writer.volume_close() == 0
        baseline = disk.raw
        assert writer.volume_open(disk, 0) == 0
        writer.set_power_cut(-1, 0)
        assert writer.commit_generation() == 0
        boundaries = writer.operation_count()
        assert boundaries > 0
        assert writer.volume_close() == 0
        for torn in (0, 1):
            for boundary in range(boundaries):
                disk = ctypes.create_string_buffer(baseline, len(baseline))
                writer.set_power_cut(-1, 0)
                assert writer.volume_open(disk, 0) == 0
                writer.set_power_cut(boundary, torn)
                assert writer.commit_generation() != 0, (boundary, torn)
                assert writer.volume_close() == 0  # Unmount frees caches; it does not sync.
                writer.set_power_cut(-1, 0)
                reader.set_power_cut(-1, 0)
                assert reader.volume_open(disk, 0) == 0, (boundary, torn)
                assert reader.check_file(b'foreign.bin', 16384, 7) == 0, (boundary, torn)
                old = reader.check_file(b'current.bin', 32768, 11) == 0
                new = reader.check_file(b'current.bin', 24576, 29) == 0
                previous = reader.check_file(b'.previous', 32768, 11) == 0
                assert old or new or previous, (boundary, torn)
                assert reader.volume_close() == 0
                power_cuts += 1
    print(f'Power-cut recovery: PASS ({power_cuts} cuts, every program/erase/sync boundary, torn operations, foreign files and old/new generations)')
print(f'Storage interop: PASS (both format directions, shared volume, <256 KiB free, real ENOSPC, remount/retry); peer={PEER}')

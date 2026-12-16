#!/usr/bin/env python3
"""Exercise production mount routing and cleanup without a physical device."""
from pathlib import Path
from _support import source_file
import os
import re
import subprocess
import sys
import tempfile
from _support import extract_function

COMPONENT = Path(__file__).resolve().parents[2]
source = (source_file('factory_storage.c')).read_text()


def function(name):
    return extract_function(source, name)


STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
typedef int esp_err_t;
typedef void *spi_device_handle_t;
typedef struct device *esp_blockdev_handle_t;
typedef struct { int (*release)(esp_blockdev_handle_t); } esp_blockdev_ops_t;
typedef struct device { struct { uint64_t disk_size; unsigned read_size; } geometry;
 struct { bool read_only; } device_flags; const esp_blockdev_ops_t *ops; } esp_blockdev_t;
typedef struct { esp_blockdev_t view; esp_blockdev_handle_t source; size_t count, page_size;
 uint64_t hits, misses; } factory_storage_cache_t;
#define FACTORY_NAND_PERF_BASELINE 0
static int factory_storage_cache_init(factory_storage_cache_t *cache, esp_blockdev_handle_t dev, size_t bytes) {
 (void)bytes; cache->source = dev; cache->view = *dev; return 0;
}
static void factory_storage_cache_deinit(factory_storage_cache_t *cache) { memset(cache, 0, sizeof(*cache)); }
typedef struct { int command_bits, clock_speed_hz, mode, spics_io_num, queue_size, flags; } spi_device_interface_config_t;
typedef struct { int mosi_io_num, miso_io_num, sclk_io_num, quadhd_io_num, quadwp_io_num, max_transfer_sz;
 bool data_io_default_level; } spi_bus_config_t;
typedef struct { void *device_handle; int gc_factor, io_mode, flags; bool poll_short_commands; } spi_nand_flash_config_t;
typedef struct { const char *base_path; esp_blockdev_handle_t blockdev;
 bool format_if_mount_failed, read_only, dont_mount, grow_on_mount; } esp_vfs_littlefs_conf_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define BSP_NAND_SPI_HOST 1
#define GPIO_NUM_NC -1
#define BSP_NAND_HOLD 2
#define BSP_NAND_WP 3
#define BSP_NAND_D 4
#define BSP_NAND_Q 5
#define BSP_NAND_CLK 6
#define BSP_NAND_CS 7
#define BSP_NAND_FLASH_DEFAULT_CLOCK_HZ 80000000
#define BSP_NAND_FLASH_DEFAULT_QUEUE_SIZE 1
#define SPI_DEVICE_HALFDUPLEX 1
#define SPI_DMA_CH_AUTO 1
#define SPI_NAND_IO_MODE_QIO 1
#define SPI_NAND_IO_MODE_SIO 0
#define ESP_RETURN_ON_ERROR(call,tag,...) do { int e = (call); if (e) return e; } while (0)
#define ESP_LOGI(tag,...) do { (void)(tag); if (0) printf(__VA_ARGS__); } while (0)
#define ESP_LOGW(tag,...) ESP_LOGI(tag,__VA_ARGS__)
static const char *TAG = "storage-test";
static bool live, vfs_live, vfs_read_only;
static int geometry_error, usage_error, mount_error, unmount_error, format_error;
static bool mount_retains_device;
static int release_error;
static unsigned format_calls;
static unsigned geometry_calls, usage_calls, mount_calls, releases;
static uint64_t reported_usage;
static uint64_t expected_mount_bytes = 524288;
static int release_device(esp_blockdev_handle_t dev);
static esp_blockdev_ops_t ops = {.release = release_device};
static struct device device = {.ops = &ops};
static int release_device(esp_blockdev_handle_t dev) {
 assert(dev == &device && live && !vfs_live); live = false; ++releases; return release_error;
}
static int release_pin(int pin) { (void)pin; return 0; }
static int bootstrap_quad_mode(const spi_device_interface_config_t *cfg) { (void)cfg; return 0; }
static void trace_nand_head(void) {}
static int spi_bus_initialize(int host, const spi_bus_config_t *cfg, int dma) {
 assert(host == BSP_NAND_SPI_HOST && cfg->data_io_default_level); (void)dma; return 0;
}
static int spi_bus_add_device(int host, const spi_device_interface_config_t *cfg, void **spi) {
 assert(host == BSP_NAND_SPI_HOST && cfg->command_bits == 8);
 assert(cfg->clock_speed_hz == BSP_NAND_FLASH_DEFAULT_CLOCK_HZ); *spi = &device; return 0;
}
static int spi_bus_remove_device(void *spi) { assert(spi); return 0; }
static int spi_bus_free(int host) { (void)host; return 0; }
static int spi_nand_flash_init_with_layers(const spi_nand_flash_config_t *cfg, esp_blockdev_handle_t *out) {
 assert(!live && cfg->gc_factor == 0 && cfg->io_mode == SPI_NAND_IO_MODE_QIO && cfg->poll_short_commands); live = true;
 device.geometry.disk_size = 1048576; *out = &device; return 0;
}
static int factory_storage_volume_size(esp_blockdev_handle_t dev, uint64_t *bytes) {
 assert(live && !vfs_live && dev == &device); ++geometry_calls; *bytes = 524288; return geometry_error;
}
static int factory_storage_volume_info(esp_blockdev_handle_t dev, uint64_t *bytes, uint64_t *used) {
 ++usage_calls; *used = reported_usage; int err = factory_storage_volume_size(dev, bytes);
 return err ? err : usage_error;
}
static int esp_vfs_littlefs_register(const esp_vfs_littlefs_conf_t *cfg) {
 assert(live && !vfs_live && cfg->blockdev != &device);
 assert(!cfg->blockdev->ops->release && cfg->blockdev->device_flags.read_only == cfg->read_only);
 assert(cfg->blockdev->geometry.disk_size == expected_mount_bytes);
 assert(device.geometry.disk_size == 1048576); /* Driver geometry stays intact. */
 assert(!cfg->grow_on_mount && !cfg->format_if_mount_failed);
 ++mount_calls; vfs_read_only = cfg->read_only;
 if (mount_error) {
  if (!mount_retains_device && cfg->blockdev->ops->release) cfg->blockdev->ops->release(cfg->blockdev);
  return mount_error;
 }
 vfs_live = true; return 0;
}
static int esp_littlefs_format_blockdev(esp_blockdev_handle_t dev) {
 assert(live && !vfs_live && dev != &device && !dev->ops->release);
 /* EFS initialization may fail after adoption, before its format wrapper can
  * detach the handle. Its cleanup must never free the physical NAND here. */
 if (format_error && dev->ops->release) dev->ops->release(dev);
 ++format_calls; return format_error;
}
static int esp_vfs_littlefs_unregister_blockdev(esp_blockdev_handle_t dev) {
 assert(vfs_live && live && dev != &device && !dev->ops->release);
 if (unmount_error) return unmount_error;
 vfs_live = false; return 0;
}
'''

TEST = r'''
int main(void) {
 uint64_t total = 1, free_bytes = 1;
 /* A browser usage failure cannot poison a subsequent writable mount. */
 usage_error = -84;
 assert(factory_storage_mount() == -84 && !live && !vfs_live);
 assert(usage_calls == 1 && mount_calls == 0 && releases == 1);
 assert(factory_storage_mount_for_idea_save() == 0 && vfs_live && !vfs_read_only);
 assert(usage_calls == 1 && geometry_calls == 2);
 assert(factory_storage_info(&total, &free_bytes) == ESP_ERR_INVALID_STATE);
 assert(total == 0 && free_bytes == 0); /* Unknown is never advertised as empty. */
 assert(factory_storage_mount() == ESP_ERR_INVALID_STATE);
 assert(factory_storage_close() == 0 && !live);
 /* release consumes a layered handle even if a lower layer reports failure. */
 assert(factory_storage_mount_for_idea_save() == 0);
 release_error = -5;
 assert(factory_storage_close() == -5 && !live && !storage.blockdev && storage.spi);
 release_error = 0;
 assert(factory_storage_close() == 0 && !storage.spi && !storage.bus_initialized);
 /* Even a successful but exaggerated usage result is irrelevant to writes. */
 usage_error = 0; reported_usage = UINT64_MAX;
 assert(factory_storage_mount_for_idea_save() == 0 && usage_calls == 1);
 assert(factory_storage_close() == 0);
 geometry_error = ESP_ERR_INVALID_SIZE;
 expected_mount_bytes = 1048576;
 unsigned before = mount_calls;
 unsigned before_geometry = geometry_calls;
 assert(factory_storage_mount_for_idea_save() == 0 && mount_calls == before + 1);
 assert(geometry_calls == before_geometry + 1 && usage_calls == 1);
 /* A failed geometry probe falls back to the standard mount, never a format. */
 assert(factory_storage_close() == 0 && !live && !storage.spi);
 before = mount_calls;
 assert(factory_storage_mount() == ESP_ERR_INVALID_SIZE && mount_calls == before && !live);
 geometry_error = 0; expected_mount_bytes = 524288;
 mount_error = -5; mount_retains_device = true;
 assert(factory_storage_mount_for_idea_save() == -5 && !live && !storage.spi);
 mount_retains_device = false;
 assert(factory_storage_mount_for_idea_save() == -5 && !live && !storage.spi);
 mount_error = 0; reported_usage = 131072;
 assert(factory_storage_mount() == 0 && vfs_read_only);
 assert(factory_storage_info(&total, &free_bytes) == 0 && total == 524288 && free_bytes == 393216);
 before = usage_calls;
 assert(factory_storage_info(&total, &free_bytes) == 0 && usage_calls == before + 1);
 unmount_error = -5;
 assert(factory_storage_close() == -5 && live && vfs_live);
 unmount_error = 0;
 assert(factory_storage_close() == 0 && !live && !storage.bus_initialized);
 assert(format_calls == 0); /* Ordinary mount failures never erase the volume. */
 format_error = -5;
 assert(factory_storage_format_for_idea_save() == -5 && format_calls == 1 && !live && !storage.spi);
 format_error = 0;
 expected_mount_bytes = 1048576;
 before_geometry = geometry_calls;
 assert(factory_storage_format_for_idea_save() == 0 && format_calls == 2 && vfs_live && !vfs_read_only);
 assert(geometry_calls == before_geometry); /* A new format uses its new size. */
 assert(factory_storage_close() == 0 && !live);
 puts("Storage mount: PASS (stored geometry for writes, no usage scan, failed-probe fallback, early/late mount and format failures, borrowed VFS ownership, consuming release errors, unknown capacity, cleanup)");
 return 0;
}
'''

state = re.search(r'static struct \{.*?\} storage;', source, re.S).group(0)
body = '\n'.join(function(name) for name in (
    'factory_storage_close', 'open_nand_bus', 'mount_volume', 'factory_storage_mount',
    'factory_storage_mount_for_idea_save', 'factory_storage_format_for_idea_save', 'factory_storage_info'))
with tempfile.TemporaryDirectory(prefix='factory-storage-mount-') as name:
    temp = Path(name)
    (temp / 'test.c').write_text(STUBS + state + body + TEST)
    llvm = Path('/opt/homebrew/opt/llvm/bin/clang')
    compiler = os.environ.get('CC') or (str(llvm) if llvm.is_file() else 'cc')
    sdk_flags = ['-isysroot', subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()] if sys.platform == 'darwin' else []
    subprocess.run([compiler, *sdk_flags, '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    str(temp / 'test.c'), '-o', str(temp / 'test')], check=True)
    subprocess.run([str(temp / 'test')], check=True)

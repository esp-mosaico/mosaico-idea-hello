// SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
// SPDX-License-Identifier: Apache-2.0
#include "factory_storage.h"
#include "factory_storage_volume.h"
#include "factory_storage_cache.h"
#include "factory_nand_options.h"
#include "bsp/esp_mosaico.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_check.h"
#include "esp_littlefs.h"
#include "esp_log.h"
#include "esp_nand_blockdev.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_heap_caps.h"
#include "spi_nand_flash.h"
#include "mosaico_nand_extension.h"

#define FACTORY_NAND_SPI_HOST SPI3_HOST

static const char *TAG = "factory_storage";
static struct {
    esp_blockdev_handle_t blockdev;
    factory_storage_cache_t cache;
    esp_blockdev_t volume;
    esp_blockdev_ops_t volume_ops;
    spi_device_handle_t spi;
    bool bus_initialized;
    bool mounted;
    bool writable;
    bool fresh_info;
    bool usage_valid;
    uint64_t total_bytes;
    uint64_t used_bytes;
} storage;

static esp_err_t release_pin(gpio_num_t pin)
{
    const gpio_config_t config = {
        .pin_bit_mask = 1ULL << pin, .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE, .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_RETURN_ON_ERROR(gpio_set_level(pin, 1), TAG, "Preload NAND control pin");
    ESP_RETURN_ON_ERROR(gpio_config(&config), TAG, "Configure NAND control pin");
    return gpio_set_level(pin, 1);
}

esp_err_t factory_storage_close(void)
{
    storage.fresh_info = false;
    storage.usage_valid = false;
    if (storage.mounted) {
        ESP_RETURN_ON_ERROR(esp_vfs_littlefs_unregister_blockdev(&storage.volume), TAG, "Unmount NAND");
        storage.mounted = false;
    }
    if (storage.cache.source && storage.writable)
        ESP_LOGI(TAG, "NAND logical reads: hit=%llu miss=%llu", (unsigned long long)storage.cache.hits,
                 (unsigned long long)storage.cache.misses);
    factory_storage_cache_deinit(&storage.cache);
    if (storage.blockdev) {
        /* The pinned layered driver consumes its handle even on an error. */
        esp_blockdev_handle_t owned = storage.blockdev;
        storage.blockdev = NULL;
        ESP_RETURN_ON_ERROR(owned->ops->release(owned), TAG, "Release NAND");
    }
    if (storage.spi) {
        ESP_RETURN_ON_ERROR(spi_bus_remove_device(storage.spi), TAG, "Release NAND SPI device");
        storage.spi = NULL;
    }
    if (storage.bus_initialized) {
        ESP_RETURN_ON_ERROR(spi_bus_free(FACTORY_NAND_SPI_HOST), TAG, "Release NAND SPI bus");
        storage.bus_initialized = false;
    }
    return ESP_OK;
}

static esp_err_t bootstrap_quad_mode(const spi_device_interface_config_t *device)
{
    /* WP/HOLD are GPIOs until the chip's own QE policy is applied. */
    spi_device_interface_config_t bootstrap = *device;
    if (bootstrap.clock_speed_hz > 20000000) bootstrap.clock_speed_hz = 20000000;
    const spi_bus_config_t bus = {
        .mosi_io_num = BSP_NAND_D, .miso_io_num = BSP_NAND_Q, .sclk_io_num = BSP_NAND_CLK,
        .quadhd_io_num = GPIO_NUM_NC, .quadwp_io_num = GPIO_NUM_NC, .max_transfer_sz = 4096,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(FACTORY_NAND_SPI_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "Initialize NAND bootstrap bus");
    storage.bus_initialized = true;
    esp_err_t err = spi_bus_add_device(FACTORY_NAND_SPI_HOST, &bootstrap, &storage.spi);
    if (err == ESP_OK) {
        err = mosaico_nand_prepare_quad(storage.spi);
    }
    const esp_err_t cleanup = factory_storage_close();
    return err == ESP_OK ? cleanup : err;
}

static void trace_nand_head(void)
{
    const size_t page = storage.blockdev->geometry.read_size;
    if (page < 16 || page > 4096) return;
    uint8_t *buffer = heap_caps_malloc(page, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (!buffer) return; /* Diagnostics must never gate the save. */
    for (unsigned block = 0; block < 2; ++block) {
        const esp_err_t err = storage.blockdev->ops->read(storage.blockdev, buffer, page,
                                                         (uint64_t)block * page, page);
        if (err != ESP_OK) {
            ESP_LOGI(TAG, "NAND head[%u] read=0x%x", block, (unsigned)err);
            continue;
        }
        unsigned nonff = 0;
        uint32_t hash = 2166136261U;
        for (size_t i = 0; i < page; ++i) {
            nonff += buffer[i] != 0xff;
            hash = (hash ^ buffer[i]) * 16777619U;
        }
        ESP_LOGI(TAG, "NAND head[%u] nonff=%u fnv=%08x first=%02x%02x%02x%02x%02x%02x%02x%02x",
                 block, nonff, (unsigned)hash, buffer[0], buffer[1], buffer[2], buffer[3],
                 buffer[4], buffer[5], buffer[6], buffer[7]);
    }
    heap_caps_free(buffer);
}

static esp_err_t open_nand_bus(spi_nand_flash_config_t *nand)
{
    ESP_RETURN_ON_ERROR(factory_storage_close(), TAG, "Clean up previous NAND attempt");
    ESP_RETURN_ON_ERROR(release_pin(BSP_NAND_HOLD), TAG, "Release NAND HOLD");
    ESP_RETURN_ON_ERROR(release_pin(BSP_NAND_WP), TAG, "Release NAND WP");
    /* Match Vibe Mode's transport and logical geometry. */
    const int io_mode = SPI_NAND_IO_MODE_QIO;
    const bool quad = io_mode == SPI_NAND_IO_MODE_QIO;
    const spi_device_interface_config_t device = {
        .command_bits = 8, .clock_speed_hz = BSP_NAND_FLASH_DEFAULT_CLOCK_HZ, .mode = 0, .spics_io_num = BSP_NAND_CS,
        .queue_size = BSP_NAND_FLASH_DEFAULT_QUEUE_SIZE, .flags = SPI_DEVICE_HALFDUPLEX,
    };
    if (quad) ESP_RETURN_ON_ERROR(bootstrap_quad_mode(&device), TAG, "Enable NAND quad mode");
    const spi_bus_config_t bus = {
        .mosi_io_num = BSP_NAND_D, .miso_io_num = BSP_NAND_Q, .sclk_io_num = BSP_NAND_CLK,
        .quadhd_io_num = quad ? BSP_NAND_HOLD : GPIO_NUM_NC,
        .quadwp_io_num = quad ? BSP_NAND_WP : GPIO_NUM_NC, .max_transfer_sz = 4096,
        .data_io_default_level = true,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(FACTORY_NAND_SPI_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "Initialize NAND SPI bus");
    storage.bus_initialized = true;
    ESP_RETURN_ON_ERROR(spi_bus_add_device(FACTORY_NAND_SPI_HOST, &device, &storage.spi),
                        TAG, "Add NAND SPI device");
    *nand = (spi_nand_flash_config_t) {
        .device_handle = storage.spi, .gc_factor = 0,
        .io_mode = io_mode, .flags = SPI_DEVICE_HALFDUPLEX, .poll_short_commands = true,
    };
    return ESP_OK;
}

static esp_err_t mount_volume(bool writable, bool format)
{
    if (storage.mounted && !format) {
        return storage.writable == writable ? ESP_OK : ESP_ERR_INVALID_STATE;
    }
    spi_nand_flash_config_t nand;
    esp_err_t err = open_nand_bus(&nand);
    if (err == ESP_OK) {
        err = spi_nand_flash_init_with_layers(&nand, &storage.blockdev);
    }
    uint64_t volume_bytes = 0, used_bytes = 0;
    if (err == ESP_OK) {
        /* LittleFS releases adopted handles on late failures, but not on
         * early allocation/validation failures. Lend a non-owning view so
         * every mount/format path leaves physical ownership with this worker. */
        err = factory_storage_cache_init(&storage.cache, storage.blockdev,
                                         FACTORY_NAND_PERF_BASELINE ? 0 : 128U * 1024U);
    }
    if (err == ESP_OK) {
        storage.volume = storage.cache.view;
        storage.volume_ops = *storage.cache.view.ops;
        storage.volume_ops.release = NULL;
        storage.volume.ops = &storage.volume_ops;
        storage.volume.device_flags.read_only = !writable;
        volume_bytes = storage.blockdev->geometry.disk_size;
        if (writable) {
            ESP_LOGI(TAG, "NAND save transport: mode=%d hz=%d bytes=%llu page=%u", nand.io_mode,
                     BSP_NAND_FLASH_DEFAULT_CLOCK_HZ, (unsigned long long)volume_bytes,
                     (unsigned)storage.blockdev->geometry.read_size);
            ESP_LOGI(TAG, "NAND logical cache: pages=%u bytes=%u", (unsigned)storage.cache.count,
                     (unsigned)(storage.cache.count * storage.cache.page_size));
            trace_nand_head();
        }
        if (format) {
            /* Explicit confirmation only, including retries after failure. */
            err = esp_littlefs_format_blockdev(&storage.volume);
            ESP_LOGI(TAG, "NAND format result=0x%x", (unsigned)err);
        }
        if (!writable) {
            /* This exclusive read-only probe ends before VFS takes ownership. */
            err = factory_storage_volume_info(storage.blockdev, &volume_bytes, &used_bytes);
        } else if (!format) {
            /* Preserve an existing filesystem's block count when the current
             * FTL reports a larger capacity. Read only the superblock geometry,
             * without scanning usage or changing the physical device size. */
            uint64_t stored_bytes = 0;
            const esp_err_t size_err = factory_storage_volume_size(storage.blockdev, &stored_bytes);
            if (size_err == ESP_OK) {
                volume_bytes = stored_bytes;
            } else {
                /* A missing/damaged header still goes through the standard
                 * mount; this probe never formats or vetoes a write attempt. */
                ESP_LOGW(TAG, "NAND geometry probe result=0x%x; trying standard mount", (unsigned)size_err);
            }
        }
    }
    if (err == ESP_OK) {
        /* Both mount modes preserve stored geometry when it can be read.
         * Neither mount may grow or format the existing volume. */
        storage.volume.geometry.disk_size = volume_bytes;
        const esp_vfs_littlefs_conf_t mount = {
            .base_path = "/nand", .blockdev = &storage.volume,
            .format_if_mount_failed = false, .read_only = !writable,
            .dont_mount = false, .grow_on_mount = false,
        };
        err = esp_vfs_littlefs_register(&mount);
        ESP_LOGI(TAG, "NAND VFS mount: write=%d result=0x%x", writable, (unsigned)err);
    }
    if (err != ESP_OK) {
        (void)factory_storage_close();
        return err;
    }
    storage.mounted = true;
    storage.writable = writable;
    storage.fresh_info = true;
    storage.usage_valid = !writable;
    storage.total_bytes = volume_bytes;
    storage.used_bytes = used_bytes;
    return ESP_OK;
}

esp_err_t factory_storage_mount(void)
{
    return mount_volume(false, false);
}

esp_err_t factory_storage_mount_for_idea_save(void)
{
    return mount_volume(true, false);
}

/* Probe physical data and the driver's OOB page-used marker. Dhara returns
 * all-FF for unmapped sectors, including after losing a damaged map. */
static esp_err_t verify_erased_nand(esp_blockdev_handle_t raw,
                                    factory_storage_cancel_fn_t cancel, void *ctx)
{
    const size_t page = raw->geometry.read_size;
    const size_t block = raw->geometry.erase_size;
    const uint64_t size = raw->geometry.disk_size;
    if (!page || !block || block % page || !size || size % block || size / page > UINT32_MAX) {
        return ESP_ERR_INVALID_SIZE;
    }
    uint8_t *data = heap_caps_malloc(page, MALLOC_CAP_DMA);
    if (!data) return ESP_ERR_NO_MEM;

    esp_err_t err = ESP_OK;
    bool checked = false;
    for (uint64_t base = 0; base < size && err == ESP_OK; base += block) {
        if (cancel && cancel(ctx)) {
            err = ESP_ERR_NOT_FINISHED;
            break;
        }
        esp_blockdev_cmd_arg_is_bad_block_t bad = {.num = (uint32_t)(base / block)};
        err = raw->ops->ioctl(raw, ESP_BLOCKDEV_CMD_IS_BAD_BLOCK, &bad);
        if (err == ESP_OK && !bad.status) {
            for (uint64_t offset = base; offset < base + block && err == ESP_OK; offset += page) {
                esp_blockdev_cmd_arg_is_free_page_t free_page = {.num = (uint32_t)(offset / page)};
                err = raw->ops->ioctl(raw, ESP_BLOCKDEV_CMD_IS_FREE_PAGE, &free_page);
                if (err == ESP_OK && !free_page.status) err = ESP_ERR_INVALID_STATE;
                if (err == ESP_OK) err = raw->ops->read(raw, data, page, offset, page);
                if (err != ESP_OK) break;
                checked = true;
                for (size_t i = 0; i < page; ++i) {
                    if (data[i] != 0xff) {
                        err = ESP_ERR_INVALID_STATE;
                        break;
                    }
                }
            }
        }
        vTaskDelay(1);
    }
    heap_caps_free(data);
    return err == ESP_OK && !checked ? ESP_ERR_NOT_FOUND : err;
}

esp_err_t factory_storage_initialize_blank(factory_storage_cancel_fn_t cancel, void *ctx)
{
    if (cancel && cancel(ctx)) return ESP_ERR_NOT_FINISHED;
    if (factory_storage_mount_for_idea_save() == ESP_OK) return ESP_OK;
    if (cancel && cancel(ctx)) return ESP_ERR_NOT_FINISHED;

    spi_nand_flash_config_t nand;
    esp_err_t err = open_nand_bus(&nand);
    if (err == ESP_OK) err = nand_flash_get_blockdev(&nand, &storage.blockdev);
    if (err == ESP_OK) err = verify_erased_nand(storage.blockdev, cancel, ctx);
    const esp_err_t closed = factory_storage_close();
    if (err != ESP_OK) return err;
    if (closed != ESP_OK) return closed;
    if (cancel && cancel(ctx)) return ESP_ERR_NOT_FINISHED;
    return mount_volume(true, true);
}

esp_err_t factory_storage_prepare_readback(void)
{
    if (!storage.mounted || !storage.writable) return ESP_ERR_INVALID_STATE;
    /* All staged files were closed and fsynced. Discard previous reads before
     * authenticating the new generation, including any reads during allocation. */
    factory_storage_cache_invalidate(&storage.cache);
    return ESP_OK;
}

esp_err_t factory_storage_format_for_idea_save(void)
{
    return mount_volume(true, true);
}

esp_err_t factory_storage_info(uint64_t *total, uint64_t *free_bytes)
{
    if (!total || !free_bytes || !storage.mounted) {
        return ESP_ERR_INVALID_STATE;
    }
    *total = 0;
    *free_bytes = 0;
    if (!storage.usage_valid) {
        return ESP_ERR_INVALID_STATE;
    }
    /* No file/dir handles are open here: the serialized worker asks for capacity
     * before scanning. An explicit refresh re-probes only after releasing VFS;
     * the raw API is never used while the VFS owns the device. */
    if (!storage.fresh_info && !storage.writable) {
        ESP_RETURN_ON_ERROR(factory_storage_close(), TAG, "Close NAND before metadata refresh");
        ESP_RETURN_ON_ERROR(factory_storage_mount(), TAG, "Refresh NAND metadata");
    }
    if (!storage.total_bytes || storage.used_bytes > storage.total_bytes) {
        return ESP_ERR_INVALID_SIZE;
    }
    *total = storage.total_bytes;
    *free_bytes = storage.total_bytes - storage.used_bytes;
    storage.fresh_info = false;
    return ESP_OK;
}

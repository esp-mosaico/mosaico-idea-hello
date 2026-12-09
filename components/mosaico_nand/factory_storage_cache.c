// SPDX-License-Identifier: Apache-2.0
#include "factory_storage_cache.h"
#include "esp_heap_caps.h"
#include <stdlib.h>
#include <string.h>

void factory_storage_cache_invalidate(factory_storage_cache_t *cache)
{
    if (cache->entries) memset(cache->entries, 0, cache->count * sizeof(*cache->entries));
    cache->clock = 0;
}

static bool valid_range(esp_blockdev_handle_t view, uint64_t address, size_t bytes)
{
    factory_storage_cache_t *cache = view->ctx;
    return address <= view->geometry.disk_size && bytes <= view->geometry.disk_size - address &&
        address % cache->page_size == 0 && bytes % cache->page_size == 0;
}

static esp_err_t read_pages(esp_blockdev_handle_t view, uint8_t *out, size_t capacity,
                            uint64_t address, size_t bytes)
{
    factory_storage_cache_t *cache = view->ctx;
    if (!out || capacity < bytes || !valid_range(view, address, bytes)) return ESP_ERR_INVALID_ARG;
    for (size_t pos = 0; pos < bytes; pos += cache->page_size) {
        if (cache->clock == UINT64_MAX) factory_storage_cache_invalidate(cache);
        size_t victim = 0, hit = cache->count;
        for (size_t i = 0; i < cache->count; ++i) {
            if (cache->entries[i].age && cache->entries[i].address == address + pos) {
                hit = i;
                break;
            }
            if (cache->entries[i].age < cache->entries[victim].age) victim = i;
        }
        if (hit < cache->count) {
            memcpy(out + pos, cache->data + hit * cache->page_size, cache->page_size);
            cache->entries[hit].age = ++cache->clock;
            ++cache->hits;
            continue;
        }
        ++cache->misses;
        uint8_t *buffer = cache->count ? cache->data + victim * cache->page_size : out + pos;
        if (cache->count) cache->entries[victim].age = 0;
        esp_err_t err = cache->source->ops->read(cache->source, buffer, cache->page_size,
                                               address + pos, cache->page_size);
        if (err != ESP_OK) {
            factory_storage_cache_invalidate(cache);
            return err;
        }
        if (cache->count) {
            cache->entries[victim] = (factory_storage_cache_entry_t){address + pos, ++cache->clock};
            memcpy(out + pos, buffer, cache->page_size);
        }
    }
    return ESP_OK;
}

static esp_err_t write_pages(esp_blockdev_handle_t view, const uint8_t *data,
                             uint64_t address, size_t bytes)
{
    factory_storage_cache_t *cache = view->ctx;
    if (view->device_flags.read_only) return ESP_ERR_NOT_SUPPORTED;
    if (!data || !valid_range(view, address, bytes)) return ESP_ERR_INVALID_ARG;
    /* Invalidate before even a failed/partial mutation. Never cache writes. */
    factory_storage_cache_invalidate(cache);
    return cache->source->ops->write ? cache->source->ops->write(cache->source, data, address, bytes)
                                     : ESP_ERR_NOT_SUPPORTED;
}

static esp_err_t erase_pages(esp_blockdev_handle_t view, uint64_t address, size_t bytes)
{
    factory_storage_cache_t *cache = view->ctx;
    if (view->device_flags.read_only) return ESP_ERR_NOT_SUPPORTED;
    if (!valid_range(view, address, bytes)) return ESP_ERR_INVALID_ARG;
    factory_storage_cache_invalidate(cache);
    return cache->source->ops->erase ? cache->source->ops->erase(cache->source, address, bytes)
                                     : ESP_ERR_NOT_SUPPORTED;
}

static esp_err_t sync_pages(esp_blockdev_handle_t view)
{
    factory_storage_cache_t *cache = view->ctx;
    /* A subsequent readback must fetch from the persisted medium. */
    factory_storage_cache_invalidate(cache);
    return cache->source->ops->sync ? cache->source->ops->sync(cache->source) : ESP_OK;
}

static esp_err_t ioctl_pages(esp_blockdev_handle_t view, uint8_t command, void *arg)
{
    factory_storage_cache_t *cache = view->ctx;
    if (view->device_flags.read_only && (command == ESP_BLOCKDEV_CMD_MARK_DELETED ||
            command == ESP_BLOCKDEV_CMD_ERASE_CONTENTS)) return ESP_ERR_NOT_SUPPORTED;
    factory_storage_cache_invalidate(cache);
    return cache->source->ops->ioctl ? cache->source->ops->ioctl(cache->source, command, arg)
                                    : ESP_ERR_NOT_SUPPORTED;
}

static const esp_blockdev_ops_t cache_ops = {
    .read = read_pages, .write = write_pages, .erase = erase_pages,
    .sync = sync_pages, .ioctl = ioctl_pages, .release = NULL,
};

void factory_storage_cache_deinit(factory_storage_cache_t *cache)
{
    free(cache->data);
    free(cache->entries);
    memset(cache, 0, sizeof(*cache));
}

esp_err_t factory_storage_cache_init(factory_storage_cache_t *cache,
                                     esp_blockdev_handle_t source, size_t bytes)
{
    if (!cache || !source || !source->ops || !source->ops->read ||
            !source->geometry.read_size || !source->geometry.disk_size ||
            source->geometry.disk_size % source->geometry.read_size) return ESP_ERR_INVALID_ARG;
    memset(cache, 0, sizeof(*cache));
    cache->source = source;
    cache->page_size = source->geometry.read_size;
    cache->count = bytes / cache->page_size;
    if (cache->count > 64) cache->count = 64;
    if (cache->count) {
        cache->entries = heap_caps_calloc(cache->count, sizeof(*cache->entries), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
        cache->data = heap_caps_malloc(cache->count * cache->page_size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!cache->entries || !cache->data) {
            free(cache->entries); free(cache->data);
            cache->entries = NULL; cache->data = NULL; cache->count = 0;
        }
    }
    cache->view = *source;
    cache->view.ctx = cache;
    cache->view.ops = &cache_ops;
    return ESP_OK;
}

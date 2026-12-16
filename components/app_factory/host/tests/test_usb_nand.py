#!/usr/bin/env python3
"""Exercise USB volume ownership and fail-closed physical blank detection."""
import os
from pathlib import Path
import subprocess
import tempfile

from _support import controls_enabled, extract_function, source_file

component = Path(__file__).resolve().parents[2]
usb = (component / "backend/factory_usb_nand.c").read_text()
storage = source_file("factory_storage.c").read_text()

USB_SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum {ESP_OK, ESP_FAIL, ESP_ERR_INVALID_STATE, ESP_ERR_INVALID_SIZE, ESP_ERR_INVALID_ARG,
      ESP_ERR_NOT_FINISHED, ESP_IRIS_TRANSPORT_KIND_USB};
#define NAND_ROOT "/nand"
#define ESP_IRIS_FILE_VOLUME_READ 1U
#define ESP_IRIS_FILE_VOLUME_LIST 2U
#define ESP_IRIS_FILE_VOLUME_MTIME 4U
#define ESP_IRIS_FILE_VOLUME_WRITE 8U
#define ESP_IRIS_FILE_VOLUME_DELETE 16U
#define ESP_IRIS_FILE_VOLUME_MKDIR 32U
#define ESP_IRIS_FILE_VOLUME_RENAME 64U
#define ESP_IRIS_FILE_VOLUME_ATOMIC_REPLACE 128U
typedef int esp_err_t;
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define taskENTER_CRITICAL(lock) assert((*lock)++ == 0)
#define taskEXIT_CRITICAL(lock) assert(--(*lock) == 0)
typedef struct {bool session_ready; int transport; uint32_t session_id;} esp_iris_status_t;
typedef struct {size_t payload_size; const uint8_t *payload;} esp_iris_rpc_request_t;
typedef int (*rpc_t)(const esp_iris_rpc_request_t *, uint8_t *, size_t, size_t *, void *);
typedef struct {const char *id, *base_path; uint32_t capabilities;} esp_iris_file_volume_config_t;
static rpc_t rpc;
static int (*volume_check)(void *);
typedef bool (*factory_storage_cancel_fn_t)(void *);
static bool connected = true, iris_running = true, mounted, queue_during_mount, file_handle, allowed_now = true;
static unsigned mounts, inits, stops, starts, closes;
static int mount_error, init_error, close_error, stop_error, start_error;
static uint32_t session = 1;

static int call_rpc(int payload, unsigned phase)
{
    const uint8_t command = (uint8_t)payload;
    const esp_iris_rpc_request_t req = {.payload_size = payload < 0 ? 0 : 1, .payload = &command};
    uint8_t reply[128];
    size_t size = 0;
    int err = rpc(&req, reply, sizeof(reply), &size, NULL);
    if (!err) {
        unsigned reported;
        assert(sscanf((char *)reply, "{\"phase\":%u", &reported) == 1 && reported == phase);
        assert(size == strlen((char *)reply));
    }
    return err;
}

static int esp_iris_file_volume_register_deferred(const esp_iris_file_volume_config_t *cfg,
                                                   int (*status)(void *), void *ctx)
{
    assert(!strcmp(cfg->id, "nand") && !strcmp(cfg->base_path, "/nand") && cfg->capabilities == 255);
    assert(!ctx && status(NULL) == ESP_ERR_INVALID_STATE);
    volume_check = status;
    return ESP_OK;
}
static int esp_iris_file_volume_unregister(const char *id) { assert(!strcmp(id, "nand")); return ESP_OK; }
static int esp_iris_rpc_register(unsigned service, unsigned method, rpc_t callback, void *ctx)
{
    assert(service == 0x4642 && method == 1 && !ctx);
    rpc = callback;
    return ESP_OK;
}
static int esp_iris_get_status(esp_iris_status_t *status)
{
    *status = (esp_iris_status_t){connected && iris_running, ESP_IRIS_TRANSPORT_KIND_USB, session};
    return ESP_OK;
}
static int esp_iris_stop(void)
{
    assert(iris_running && volume_check(NULL) == ESP_ERR_INVALID_STATE);
    ++stops;
    if (!stop_error) { iris_running = false; file_handle = false; }
    return stop_error;
}
static int esp_iris_start(void)
{
    assert(!iris_running && !mounted);
    ++starts;
    if (!start_error) iris_running = true;
    return start_error;
}
static int factory_storage_mount_for_idea_save(void)
{
    assert(iris_running && !mounted);
    ++mounts;
    if (queue_during_mount) assert(call_rpc(1, 1) == ESP_OK);
    mounted = !mount_error;
    return mount_error;
}
bool factory_usb_nand_busy(void);
static bool factory_hw_usb_nand_allowed_now(void) { return allowed_now; }
static int factory_storage_initialize_blank(factory_storage_cancel_fn_t cancel, void *ctx)
{
    assert(iris_running && !mounted && volume_check(NULL) != ESP_OK && cancel && ctx);
    assert(factory_usb_nand_busy());
    if (cancel(ctx)) return ESP_ERR_NOT_FINISHED;
    ++inits;
    assert(call_rpc(1, 2) == ESP_OK);
    mounted = !init_error;
    return init_error;
}
static int factory_storage_close(void)
{
    assert(!file_handle);
    ++closes;
    if (!close_error) mounted = false;
    return close_error;
}
#define pdMS_TO_TICKS(ms) (ms)
static void vTaskDelay(unsigned ms) { assert(ms == 50); close_error = ESP_OK; }
'''

USB_TEST = r'''
int main(void)
{
    assert(factory_usb_nand_register() == ESP_OK);
    assert(call_rpc(2, 0) == ESP_ERR_INVALID_ARG);
    assert(call_rpc(1, 0) == ESP_ERR_INVALID_STATE);
    assert(factory_hw_usb_nand_poll(false) && !mounts);
    mount_error = ESP_FAIL;
    assert(factory_hw_usb_nand_poll(true) && mounts == 1 && !inits && !mounted);
    assert(factory_hw_usb_nand_poll(true) && mounts == 1);
    assert(call_rpc(1, INIT_QUEUED) == ESP_OK && !inits);
    assert(factory_usb_nand_busy());
    assert(call_rpc(1, INIT_QUEUED) == ESP_OK && init.generation == 1);
    ++session;
    assert(factory_hw_usb_nand_poll(true) && !inits);
    assert(call_rpc(-1, INIT_FAILED) == ESP_OK && init.error == ESP_ERR_INVALID_STATE);
    assert(call_rpc(1, INIT_QUEUED) == ESP_OK);
    init_error = ESP_FAIL;
    assert(factory_hw_usb_nand_poll(true) && inits == 1 && !mounted);
    assert(call_rpc(-1, INIT_FAILED) == ESP_OK && init.error == ESP_FAIL);
    init_error = ESP_OK;
    allowed_now = false;
    assert(call_rpc(1, INIT_QUEUED) == ESP_OK);
    assert(factory_hw_usb_nand_poll(true) && inits == 1 && !mounted);
    assert(!factory_usb_nand_busy() && call_rpc(-1, INIT_FAILED) == ESP_OK && init.error == ESP_ERR_NOT_FINISHED);
    allowed_now = true;
    assert(call_rpc(1, INIT_QUEUED) == ESP_OK);
    assert(factory_hw_usb_nand_poll(true) && inits == 2 && mounted);
    assert(!factory_usb_nand_busy() && call_rpc(1, INIT_READY) == ESP_OK && init.generation == 4 && inits == 2);
    assert(volume_check(NULL) == ESP_OK);
    file_handle = true;

    stop_error = ESP_FAIL;
    unsigned cleanup = closes;
    assert(!factory_hw_usb_nand_poll(false) && stops == 1 && closes == cleanup);
    stop_error = ESP_OK;
    close_error = ESP_FAIL;
    assert(!factory_hw_usb_nand_poll(true) && stops == 2 && closes == cleanup + 1 && !starts);
    close_error = ESP_OK;
    start_error = ESP_FAIL;
    assert(!factory_hw_usb_nand_poll(false) && stops == 2 && closes == cleanup + 2 && starts == 1);
    start_error = ESP_OK;
    assert(factory_hw_usb_nand_poll(false) && stops == 2 && starts == 2 && !mounted);
    assert(call_rpc(1, 0) == ESP_ERR_INVALID_STATE);

    mount_error = ESP_OK;
    queue_during_mount = true;
    assert(factory_hw_usb_nand_poll(true) && mounted);
    assert(factory_hw_usb_nand_poll(true) && call_rpc(-1, INIT_READY) == ESP_OK && inits == 2);
    assert(factory_hw_usb_nand_poll(false) && !mounted && stops == 2 && iris_running);
    queue_during_mount = false;
    assert(factory_hw_usb_nand_poll(true) && mounted && volume_check(NULL) == ESP_OK);
    file_handle = true;

    connected = false;
    assert(factory_hw_usb_nand_poll(true) && !mounted && iris_running);
    connected = true;
    queue_during_mount = false;
    ++session;
    assert(factory_hw_usb_nand_poll(true) && mounted && volume_check(NULL) == ESP_OK);
    file_handle = true;
    const unsigned stops_before = stops, closes_before = closes;
    assert(factory_hw_usb_nand_shutdown());
    assert(iris_running && mounted && stops == stops_before && closes == closes_before);
    assert(volume_check(NULL) == ESP_ERR_INVALID_STATE);
    assert(!factory_hw_usb_nand_shutdown());

    /* Reset and verify shutdown with no admitted file closes NAND without stopping Iris. */
    file_handle = false;
    files_admitted = false;
    mounted = true;
    worker.owns_storage = true;
    worker.published = false;
    atomic_store(&registered, true);
    atomic_store(&available_session, session);
    atomic_store(&access_status, ESP_OK);
    init.phase = INIT_QUEUED;
    close_error = ESP_FAIL;
    assert(!factory_hw_usb_nand_shutdown());
    assert(iris_running && !mounted && stops == stops_before && closes == closes_before + 2);
    assert(init.phase == INIT_FAILED && init.error == ESP_ERR_INVALID_STATE);
    assert(volume_check(NULL) == ESP_ERR_INVALID_STATE);
}
'''

RAW_SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
enum {ESP_OK, ESP_FAIL, ESP_ERR_INVALID_SIZE, ESP_ERR_NO_MEM, ESP_ERR_INVALID_STATE,
      ESP_ERR_NOT_FOUND, ESP_ERR_NOT_FINISHED, ESP_BLOCKDEV_CMD_IS_BAD_BLOCK,
      ESP_BLOCKDEV_CMD_IS_FREE_PAGE, MALLOC_CAP_DMA};
typedef int esp_err_t;
typedef struct {uint32_t num; bool status;} esp_blockdev_cmd_arg_is_bad_block_t, esp_blockdev_cmd_arg_is_free_page_t;
typedef struct dev *esp_blockdev_handle_t;
typedef struct {
    int (*ioctl)(esp_blockdev_handle_t, int, void *);
    int (*read)(esp_blockdev_handle_t, uint8_t *, size_t, uint64_t, size_t);
} ops_t;
struct dev {struct {size_t read_size, erase_size; uint64_t disk_size;} geometry; ops_t *ops;};
static struct {esp_blockdev_handle_t blockdev;} storage;
typedef int spi_nand_flash_config_t;
typedef bool (*factory_storage_cancel_fn_t)(void *);
static unsigned reads, formats, closes, raw_opens, yield_count, cancel_after, cancel_polls;
static bool cancel_probe(void *ctx)
{
    assert(ctx == &cancel_after);
    return cancel_after && ++cancel_polls >= cancel_after;
}
static bool valid_fs, marker, data, all_bad, read_error;
static int mount_error, close_error;
static inline void *heap_caps_malloc(size_t bytes, int caps) { assert(caps == MALLOC_CAP_DMA); return malloc(bytes); }
#define heap_caps_free free
static void vTaskDelay(int ticks) { assert(ticks == 1); ++yield_count; }

static int status(esp_blockdev_handle_t dev, int command, void *argument)
{
    assert(dev == storage.blockdev);
    esp_blockdev_cmd_arg_is_free_page_t *arg = argument;
    if (command == ESP_BLOCKDEV_CMD_IS_BAD_BLOCK) {
        assert(arg->num < 3);
        arg->status = all_bad || arg->num == 1;
    } else {
        assert(command == ESP_BLOCKDEV_CMD_IS_FREE_PAGE && (arg->num < 2 || arg->num >= 4));
        arg->status = !marker || arg->num != 5;
    }
    return ESP_OK;
}
static int read_page(esp_blockdev_handle_t dev, uint8_t *buffer, size_t cap, uint64_t offset, size_t size)
{
    assert(dev == storage.blockdev && cap == 16 && size == cap && offset % cap == 0 && offset != 32 && offset != 48);
    ++reads;
    memset(buffer, 0xff, cap);
    if (offset == 80 && data) buffer[15] = 0xf0;
    return offset == 80 && read_error ? ESP_FAIL : ESP_OK;
}
static ops_t ops = {status, read_page};
static struct dev raw = {{16, 32, 96}, &ops};
static int factory_storage_mount_for_idea_save(void) { return valid_fs ? ESP_OK : ESP_FAIL; }
static int open_nand_bus(spi_nand_flash_config_t *nand) { *nand = 1; return ESP_OK; }
static int nand_flash_get_blockdev(spi_nand_flash_config_t *nand, esp_blockdev_handle_t *dev)
{
    assert(*nand == 1);
    ++raw_opens;
    *dev = &raw;
    return ESP_OK;
}
static int factory_storage_close(void) { ++closes; storage.blockdev = NULL; return close_error; }
static int mount_volume(bool writable, bool format)
{
    assert(writable && format && !storage.blockdev);
    ++formats;
    return mount_error;
}
'''

RAW_TEST = r'''
int main(void)
{
    valid_fs = true;
    assert(factory_storage_initialize_blank(NULL, NULL) == ESP_OK && !raw_opens && !formats);
    valid_fs = false;
    assert(factory_storage_initialize_blank(NULL, NULL) == ESP_OK && reads == 4 && yield_count == 3 && formats == 1);
    cancel_after = 4; cancel_polls = 0; reads = 0;
    assert(factory_storage_initialize_blank(cancel_probe, &cancel_after) == ESP_ERR_NOT_FINISHED && formats == 1 && reads == 2);
    cancel_after = 6; cancel_polls = 0;
    assert(factory_storage_initialize_blank(cancel_probe, &cancel_after) == ESP_ERR_NOT_FINISHED && formats == 1);
    cancel_after = 0;
    marker = true;
    assert(factory_storage_initialize_blank(NULL, NULL) == ESP_ERR_INVALID_STATE && formats == 1);
    marker = false;
    data = true;
    assert(factory_storage_initialize_blank(NULL, NULL) == ESP_ERR_INVALID_STATE && formats == 1);
    data = false;
    read_error = true;
    assert(factory_storage_initialize_blank(NULL, NULL) == ESP_FAIL && formats == 1);
    read_error = false;
    all_bad = true;
    assert(factory_storage_initialize_blank(NULL, NULL) == ESP_ERR_NOT_FOUND && formats == 1);
    all_bad = false;
    close_error = ESP_FAIL;
    assert(factory_storage_initialize_blank(NULL, NULL) == ESP_FAIL && formats == 1);
    close_error = ESP_OK;
    mount_error = ESP_FAIL;
    assert(factory_storage_initialize_blank(NULL, NULL) == ESP_FAIL && formats == 2);
    assert(raw_opens == closes);
}
'''

with tempfile.TemporaryDirectory(prefix="factory-usb-nand-") as directory:
    path = Path(directory)
    usb_body = "\n".join(line for line in usb.splitlines() if not line.startswith("#include"))
    raw_body = "\n".join(extract_function(storage, name) for name in (
        "verify_erased_nand", "factory_storage_initialize_blank"))
    programs = (
        ("usb", USB_SHIM + usb_body + USB_TEST, ("if (drain) {", "if (drain && false) {")),
        ("raw", RAW_SHIM + raw_body + RAW_TEST, ("if (data[i] != 0xff) {", "if (data[i] != 0xff && false) {")),
    )
    for name, source, guard in programs:
        for bypassed in ([False, True] if controls_enabled() else [False]):
            c_file = path / f"{name}.c"
            body = source.replace(*guard, 1) if bypassed else source
            assert not bypassed or body != source
            c_file.write_text(body)
            binary = path / name
            subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(c_file), "-o", str(binary)], check=True)
            result = subprocess.run([str(binary)], cwd=path, capture_output=True)
            assert (result.returncode != 0) == bypassed, result.stderr
print("USB NAND: PASS (compatible volume, asynchronous init, ownership and cleanup, blank-only formatting)")

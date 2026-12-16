// SPDX-License-Identifier: Apache-2.0
#include "factory_usb_nand.h"
#include "factory_backend_internal.h"
#include "factory_storage.h"
#include "esp_iris.h"
#include "sdkconfig.h"
#include <stdatomic.h>
#include <stdio.h>

#define NAND_SERVICE_ID 0x4642U
#define NAND_INIT_METHOD_ID 1U

#ifdef ESP_PLATFORM
_Static_assert(CONFIG_ESP_IRIS_MAX_RPC_HANDLERS >= 13,
               "Hello Mosaico needs at least 13 Iris RPC slots (14 in sdkconfig.defaults)");
#endif

static atomic_bool registered;
static atomic_uint available_session;
static atomic_int access_status = ESP_ERR_INVALID_STATE;

typedef enum {
    INIT_IDLE,
    INIT_QUEUED,
    INIT_RUNNING,
    INIT_READY,
    INIT_FAILED,
} init_phase_t;

static portMUX_TYPE init_lock = portMUX_INITIALIZER_UNLOCKED;
static struct {
    init_phase_t phase;
    esp_err_t error;
    unsigned generation;
    uint32_t session;
} init;
static bool files_admitted;

/* Only the hardware worker can change the mount or restart the file service. */
static struct {
    bool owns_storage;
    bool published;
    bool restart_iris;
    bool closing;
    bool attempted;
    uint32_t session;
} worker;

static esp_err_t volume_status(void *ctx)
{
    (void)ctx;
    taskENTER_CRITICAL(&init_lock);
    const esp_err_t status = atomic_load(&access_status);
    if (status == ESP_OK) files_admitted = true;
    taskEXIT_CRITICAL(&init_lock);
    return status;
}

static esp_err_t initialization_rpc(const esp_iris_rpc_request_t *request, uint8_t *response,
                                    size_t capacity, size_t *size, void *ctx)
{
    (void)ctx;
    if (capacity < 128U || request->payload_size > 1U) return ESP_ERR_INVALID_SIZE;
    const bool start = request->payload_size != 0;
    if (start && request->payload[0] != 1U) return ESP_ERR_INVALID_ARG;

    esp_iris_status_t iris = {0};
    if (start && (esp_iris_get_status(&iris) != ESP_OK || !iris.session_ready ||
                  iris.transport != ESP_IRIS_TRANSPORT_KIND_USB)) {
        return ESP_ERR_INVALID_STATE;
    }

    taskENTER_CRITICAL(&init_lock);
    if (start && (!iris.session_id || iris.session_id != atomic_load(&available_session))) {
        taskEXIT_CRITICAL(&init_lock);
        return ESP_ERR_INVALID_STATE;
    }
    const bool busy = init.phase == INIT_QUEUED || init.phase == INIT_RUNNING;
    if (start && !busy) {
        if (atomic_load(&access_status) == ESP_OK) {
            if (init.phase != INIT_READY) ++init.generation;
            init.phase = INIT_READY;
        } else {
            ++init.generation;
            init.phase = INIT_QUEUED;
            init.session = iris.session_id;
        }
        init.error = ESP_OK;
    }
    const init_phase_t phase = init.phase;
    const esp_err_t error = init.error;
    const unsigned generation = init.generation;
    taskEXIT_CRITICAL(&init_lock);

    const int written = snprintf((char *)response, capacity,
                                 "{\"phase\":%u,\"generation\":%u,\"error\":%d,\"mounted\":%u}",
                                 (unsigned)phase, generation, error,
                                 atomic_load(&access_status) == ESP_OK ? 1U : 0U);
    if (written < 0 || (size_t)written >= capacity) return ESP_ERR_INVALID_SIZE;
    *size = (size_t)written;
    return ESP_OK;
}

esp_err_t factory_usb_nand_register(void)
{
    static const esp_iris_file_volume_config_t volume = {
        .id = "nand",
        .base_path = NAND_ROOT,
        .capabilities = ESP_IRIS_FILE_VOLUME_READ | ESP_IRIS_FILE_VOLUME_LIST |
                        ESP_IRIS_FILE_VOLUME_MTIME | ESP_IRIS_FILE_VOLUME_WRITE |
                        ESP_IRIS_FILE_VOLUME_DELETE | ESP_IRIS_FILE_VOLUME_MKDIR |
                        ESP_IRIS_FILE_VOLUME_RENAME | ESP_IRIS_FILE_VOLUME_ATOMIC_REPLACE,
    };
    esp_err_t err = esp_iris_file_volume_register_deferred(&volume, volume_status, NULL);
    if (err != ESP_OK) return err;
    err = esp_iris_rpc_register(NAND_SERVICE_ID, NAND_INIT_METHOD_ID, initialization_rpc, NULL);
    if (err != ESP_OK) {
        (void)esp_iris_file_volume_unregister(volume.id);
        return err;
    }
    atomic_store(&registered, true);
    return ESP_OK;
}

static bool close_volume(bool restart)
{
    worker.closing = true;
    taskENTER_CRITICAL(&init_lock);
    atomic_store(&access_status, ESP_ERR_INVALID_STATE);
    const bool drain = files_admitted;
    taskEXIT_CRITICAL(&init_lock);
    if (drain) {
        /* Deferred status gates new opens only. Existing streams must drain. */
        if (esp_iris_stop() != ESP_OK) return false;
        taskENTER_CRITICAL(&init_lock);
        files_admitted = false;
        taskEXIT_CRITICAL(&init_lock);
        worker.restart_iris = true;
    }
    worker.published = false;
    if (worker.owns_storage) {
        if (factory_storage_close() != ESP_OK) return false;
        worker.owns_storage = false;
    }
    if (restart && worker.restart_iris) {
        if (esp_iris_start() != ESP_OK) return false;
        worker.restart_iris = false;
    }
    worker.closing = false;
    return true;
}

static bool init_cancelled(void *ctx)
{
    const uint32_t expected = *(const uint32_t *)ctx;
    if (!atomic_load(&registered) || !factory_hw_usb_nand_allowed_now()) return true;
    esp_iris_status_t iris = {0};
    return esp_iris_get_status(&iris) != ESP_OK || !iris.session_ready ||
           iris.transport != ESP_IRIS_TRANSPORT_KIND_USB || iris.session_id != expected;
}

bool factory_usb_nand_busy(void)
{
    taskENTER_CRITICAL(&init_lock);
    const bool busy = init.phase == INIT_QUEUED || init.phase == INIT_RUNNING;
    taskEXIT_CRITICAL(&init_lock);
    return busy;
}

bool factory_hw_usb_nand_poll(bool allowed)
{
    if (!atomic_load(&registered)) return true;
    esp_iris_status_t iris = {0};
    const bool connected = allowed && !worker.closing && esp_iris_get_status(&iris) == ESP_OK &&
                           iris.session_ready && iris.transport == ESP_IRIS_TRANSPORT_KIND_USB;
    const uint32_t session = connected ? iris.session_id : 0;
    const uint32_t previous = atomic_exchange(&available_session, session);
    if (!session && !previous && !worker.closing && !worker.owns_storage && !worker.attempted) {
        return true;
    }
    if (!session) {
        taskENTER_CRITICAL(&init_lock);
        if (init.phase == INIT_QUEUED) {
            init.phase = INIT_FAILED;
            init.error = ESP_ERR_INVALID_STATE;
        }
        taskEXIT_CRITICAL(&init_lock);
        worker.attempted = false;
        return close_volume(true);
    }
    taskENTER_CRITICAL(&init_lock);
    if (init.phase == INIT_QUEUED && session != init.session) {
        init.phase = INIT_FAILED;
        init.error = ESP_ERR_INVALID_STATE;
    }
    if (worker.published && init.phase == INIT_QUEUED) init.phase = INIT_READY;
    taskEXIT_CRITICAL(&init_lock);
    if (worker.published) return true;
    if (worker.owns_storage && factory_storage_close() != ESP_OK) return false;
    worker.owns_storage = false;

    taskENTER_CRITICAL(&init_lock);
    const bool initialize = init.phase == INIT_QUEUED;
    if (initialize) init.phase = INIT_RUNNING;
    taskEXIT_CRITICAL(&init_lock);

    if (worker.session != iris.session_id) {
        worker.session = iris.session_id;
        worker.attempted = false;
    }
    if (!initialize && worker.attempted) return true;

    worker.attempted = true;
    worker.owns_storage = true;
    uint32_t init_session = session;
    const esp_err_t err = initialize ? factory_storage_initialize_blank(init_cancelled, &init_session)
                                     : factory_storage_mount_for_idea_save();
    worker.published = err == ESP_OK;
    atomic_store(&access_status, err == ESP_ERR_INVALID_STATE ? ESP_FAIL : err);
    if (initialize) {
        taskENTER_CRITICAL(&init_lock);
        init.error = err;
        init.phase = err == ESP_OK ? INIT_READY : INIT_FAILED;
        taskEXIT_CRITICAL(&init_lock);
    }
    /* Retry partial cleanup before the worker may switch to a local NAND user. */
    if (err != ESP_OK) {
        if (factory_storage_close() != ESP_OK) return false;
        worker.owns_storage = false;
    }
    return true;
}

bool factory_hw_usb_nand_shutdown(void)
{
    if (!atomic_exchange(&registered, false)) return false;
    atomic_store(&available_session, 0);
    taskENTER_CRITICAL(&init_lock);
    atomic_store(&access_status, ESP_ERR_INVALID_STATE);
    const bool drain = files_admitted;
    if (init.phase == INIT_QUEUED) {
        init.phase = INIT_FAILED;
        init.error = ESP_ERR_INVALID_STATE;
    }
    taskEXIT_CRITICAL(&init_lock);
    if (drain) {
        /* Shutdown may run on the Iris protocol worker (blocked waiting for this
         * task in factory_backend_stop) or from the USB auto-download timer
         * (where esp_iris_stop clears the download-boot request). Skip stopping
         * Iris and keep the volume alive for any active iris_files handle until
         * the imminent digital reset. */
        worker.published = false;
        return true;
    }
    while (!close_volume(false)) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    return false;
}

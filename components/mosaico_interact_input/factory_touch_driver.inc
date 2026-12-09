// SPDX-License-Identifier: Apache-2.0
/* Included in the SHA-pinned IDF touch driver, which owns the opaque handle. */
#include "esp_ipc.h"

static void factory_touch_irq_barrier(void *arg)
{
    (void)arg;
}

esp_err_t factory_touch_controller_suspend(touch_sensor_handle_t handle)
{
    if (!handle) { return ESP_ERR_INVALID_ARG; }
    esp_err_t err = esp_intr_disable(handle->intr_handle);
    if (err != ESP_OK) { return err; }
    /* Disabling the interrupt matrix does not join an ISR already executing
     * on the other core. An IPC callback on its core runs only after it exits.
     * Never hold a peripheral/sample lock while waiting for this barrier. */
    err = esp_ipc_call_blocking(esp_intr_get_cpu(handle->intr_handle), factory_touch_irq_barrier, NULL);
    if (err != ESP_OK) { (void)esp_intr_enable(handle->intr_handle); }
    return err;
}

esp_err_t factory_touch_controller_resume(touch_sensor_handle_t handle)
{
    return handle ? esp_intr_enable(handle->intr_handle) : ESP_ERR_INVALID_ARG;
}

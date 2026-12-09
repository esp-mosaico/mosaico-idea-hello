// SPDX-License-Identifier: Apache-2.0
#pragma once

#include "esp_gsp.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Opaque handle to the application controller. */
typedef struct app_factory *app_factory_handle_t;

/**
 * @brief Bind the application's single controller to a running GSP UI.
 *
 * The controller borrows the UI until destruction. Call from the task that manages startup, outside GSP callbacks.
 *
 * @param[in] ui Running GSP handle with the Hello Mosaico scene.
 * @param[out] out_handle Controller handle on success. Cleared before attempting setup with a valid UI.
 * @return ESP_GSP_OK on success, or a GSP argument, allocation, setup, or timeout error.
 */
esp_gsp_err_t app_factory_create(esp_gsp_handle_t ui, app_factory_handle_t *out_handle);

/**
 * @brief Detach controller callbacks and stop its hardware worker.
 *
 * Call from outside GSP callbacks and keep the GSP handle valid through cleanup.
 *
 * @param[in,out] handle Controller handle to clear on success. A null stored handle is already closed.
 * @return ESP_GSP_OK on success, ESP_GSP_ERR_INVALID_ARG for an invalid handle, or a cleanup error.
 *         On a cleanup error the caller retains the handle and can retry before shutting down GSP.
 */
esp_gsp_err_t app_factory_destroy(app_factory_handle_t *handle);

#ifdef __cplusplus
}
#endif

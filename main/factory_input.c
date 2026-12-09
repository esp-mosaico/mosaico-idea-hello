// SPDX-License-Identifier: Apache-2.0
#include "factory_input.h"
#include <string.h>
#include "esp_gsp_debug.h"
#include "esp_iris.h"
#include "esp_iris_service_profiles.h"

static esp_err_t pointer(const esp_iris_rpc_request_t *request, uint8_t *response,
                         size_t capacity, size_t *size, void *ctx)
{
    if (request->payload_size != ESP_IRIS_POINTER_MESSAGE_SIZE || capacity < ESP_IRIS_POINTER_MESSAGE_SIZE) {
        return ESP_ERR_INVALID_SIZE;
    }
    const uint8_t *p = request->payload;
    if (p[0] > 2U || p[1] || p[6] || p[7]) {
        return ESP_ERR_INVALID_ARG;
    }
    const int16_t x = (int16_t)((uint16_t)p[2] | (uint16_t)p[3] << 8U);
    const int16_t y = (int16_t)((uint16_t)p[4] | (uint16_t)p[5] << 8U);
    if (x < 0 || y < 0) {
        return ESP_ERR_INVALID_ARG;
    }
    if (esp_gsp_inject_touch(ctx, x, y, p[0] != 2U) != ESP_GSP_OK) {
        return ESP_FAIL;
    }
    memcpy(response, p, ESP_IRIS_POINTER_MESSAGE_SIZE);
    *size = ESP_IRIS_POINTER_MESSAGE_SIZE;
    return ESP_OK;
}

esp_err_t factory_input_register(esp_gsp_handle_t ui)
{
    return esp_iris_rpc_register(ESP_IRIS_POINTER_SERVICE_ID, ESP_IRIS_POINTER_METHOD_ID, pointer, ui);
}

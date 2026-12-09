// SPDX-License-Identifier: Apache-2.0
#include "app_factory.h"
#include "gsp_sim_bridge.h"

/* The bridge ABI has no caller context. Keep only its owned opaque handle here. */
static struct {
    app_factory_handle_t controller;
} backend;

esp_gsp_err_t gsp_bridge_app_init(esp_gsp_handle_t ui)
{
    return app_factory_create(ui, &backend.controller);
}

void gsp_bridge_app_deinit(esp_gsp_handle_t ui)
{
    (void)ui;
    (void)app_factory_destroy(&backend.controller);
}

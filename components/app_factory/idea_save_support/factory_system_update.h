// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "esp_err.h"
/* Adapter used only by the pinned Vibe Ideas store, not an update backend. */
esp_err_t factory_system_update_check_idea(const char *manifest, const char *directory);

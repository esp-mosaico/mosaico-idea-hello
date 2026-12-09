// SPDX-License-Identifier: Apache-2.0
#include "factory_locale.h"

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifdef ESP_PLATFORM
#include "nvs.h"
#include "nvs_flash.h"
#else
#include <stdlib.h>
static bool selection_reset;
#endif

typedef struct {
    const char *source;
    const char *english;
} translation_t;

#include "factory_locale_catalog.inc"

#ifdef ESP_PLATFORM
/* vibe_onboarding_marker_t in Vibe Mode 0.3.0. */
#define ONBOARDING_LANGUAGE_REQUIRED 0U
#define ONBOARDING_WIFI_REQUIRED 1U
#define ONBOARDING_DONE 2U

/* Vibe Mode's load(): typed preference, legacy migration, English default.
 * Without a valid stored marker, a language means DONE and none means
 * LANGUAGE_REQUIRED; product_init() shows the step only without a language. */
static factory_language_t read_preference(bool *required, bool *marker_pending)
{
    nvs_handle_t handle;
    uint32_t preference = 0, marker = 0;
    bool chosen = false, marker_loaded = false;
    factory_language_t language = FACTORY_LANGUAGE_EN;
    if (nvs_open_from_partition("sysmeta", "vibe_prefs", NVS_READONLY, &handle) == ESP_OK) {
        if (nvs_get_u32(handle, "lang", &preference) == ESP_OK && preference >= 1U && preference <= 2U) {
            language = preference == 1U ? FACTORY_LANGUAGE_EN : FACTORY_LANGUAGE_ZH;
            chosen = true;
        }
        marker_loaded = nvs_get_u32(handle, "onboarding", &marker) == ESP_OK && marker <= ONBOARDING_DONE;
        nvs_close(handle);
    }
    uint8_t legacy = 1;
    if (!chosen && nvs_open_from_partition("sysmeta", "settings", NVS_READONLY, &handle) == ESP_OK) {
        if (nvs_get_u8(handle, "language", &legacy) == ESP_OK && legacy <= 1U) {
            language = legacy ? FACTORY_LANGUAGE_EN : FACTORY_LANGUAGE_ZH;
            chosen = true;
        }
        nvs_close(handle);
    }
    if (!marker_loaded) {
        marker = chosen ? ONBOARDING_DONE : ONBOARDING_LANGUAGE_REQUIRED;
    }
    *marker_pending = marker == ONBOARDING_LANGUAGE_REQUIRED;
    *required = *marker_pending && !chosen;
    return language;
}
#endif

factory_language_t factory_locale_load(bool *required)
{
    bool pending = false;
    factory_language_t language = FACTORY_LANGUAGE_EN;
#ifdef ESP_PLATFORM
    /* A failed init must never trigger an erase of shared system metadata,
     * and a language step that cannot be saved is not offered. */
    bool marker_pending;
    if (nvs_flash_init_partition("sysmeta") == ESP_OK) {
        language = read_preference(&pending, &marker_pending);
    }
#else
    /* Host-only fixture; "none" models a reset Vibe Mode. */
    const char *value = getenv("FACTORY_SIM_LANGUAGE");
    if (selection_reset) value = "none";
    pending = value && !strcmp(value, "none");
    if (value && (!strcmp(value, "zh") || !strcmp(value, "zh-CN"))) {
        language = FACTORY_LANGUAGE_ZH;
    }
#endif
    if (required) {
        *required = pending;
    }
    return language;
}

int factory_locale_save(factory_language_t language)
{
#ifdef ESP_PLATFORM
    /* Vibe Mode's VIBE_SETTINGS_LANGUAGE request, including its onboarding step. */
    bool required, marker_pending;
    (void)read_preference(&required, &marker_pending);
    nvs_handle_t handle;
    esp_err_t err = nvs_open_from_partition("sysmeta", "vibe_prefs", NVS_READWRITE, &handle);
    if (err != ESP_OK) {
        return err;
    }
    err = nvs_set_u32(handle, "lang", language == FACTORY_LANGUAGE_EN ? 1U : 2U);
    if (err == ESP_OK && marker_pending) {
        err = nvs_set_u32(handle, "onboarding", ONBOARDING_WIFI_REQUIRED);
    }
    if (err == ESP_OK) {
        err = nvs_commit(handle);
    }
    nvs_close(handle);
    return err;
#else
    (void)language;
    if (getenv("FACTORY_SIM_LANGUAGE_ERROR")) return -1;
    selection_reset = false;
    return 0;
#endif
}

int factory_locale_reset_selection(void)
{
#ifdef ESP_PLATFORM
    nvs_handle_t handle;
    /* Remove the legacy fallback first, while the typed choice still wins. */
    esp_err_t err = nvs_open_from_partition("sysmeta", "settings", NVS_READWRITE, &handle);
    if (err != ESP_OK) return err;
    err = nvs_erase_key(handle, "language");
    if (err == ESP_ERR_NVS_NOT_FOUND) err = ESP_OK;
    if (err == ESP_OK) err = nvs_commit(handle);
    nvs_close(handle);
    if (err != ESP_OK) return err;

    err = nvs_open_from_partition("sysmeta", "vibe_prefs", NVS_READWRITE, &handle);
    if (err != ESP_OK) return err;
    err = nvs_erase_key(handle, "lang");
    if (err == ESP_ERR_NVS_NOT_FOUND) err = ESP_OK;
    if (err == ESP_OK) err = nvs_set_u32(handle, "onboarding", ONBOARDING_LANGUAGE_REQUIRED);
    if (err == ESP_OK) err = nvs_commit(handle);
    nvs_close(handle);
    return err;
#else
    if (getenv("FACTORY_SIM_LANGUAGE_RESET_ERROR")) return -1;
    selection_reset = true;
    return 0;
#endif
}

const char *factory_locale_text(factory_language_t language, const char *source)
{
    if (language != FACTORY_LANGUAGE_EN || !source) {
        return source;
    }
    size_t low = 0;
    size_t high = sizeof(translations) / sizeof(translations[0]);
    while (low < high) {
        const size_t middle = low + (high - low) / 2U;
        const int order = strcmp(source, translations[middle].source);
        if (!order) {
            return translations[middle].english;
        }
        if (order < 0) {
            high = middle;
        } else {
            low = middle + 1U;
        }
    }
    return source;
}

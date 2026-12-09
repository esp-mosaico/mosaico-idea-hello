// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>

typedef enum {
    FACTORY_LANGUAGE_ZH,
    FACTORY_LANGUAGE_EN,
} factory_language_t;

/* Read Vibe Mode preferences once at app startup; never erase NVS. When
 * required is non-NULL it reports Vibe Mode's pending first-run language
 * step: no typed or legacy language and an onboarding marker that is absent
 * or LANGUAGE_REQUIRED (e.g. after Vibe Mode's preference reset). */
factory_language_t factory_locale_load(bool *required);
/* Vibe Mode's language save: sysmeta/vibe_prefs/lang (1 EN / 2 ZH) and, while
 * its effective onboarding marker is LANGUAGE_REQUIRED, onboarding =
 * WIFI_REQUIRED in the same commit so Vibe Mode resumes at its Wi-Fi step.
 * Zero on success. Blocking flash work: call only from the hardware worker. */
int factory_locale_save(factory_language_t language);
/* Clear typed/legacy language choices and request first-run language on the
 * next boot. Keep other preferences and the current UI language unchanged.
 * Zero on success. Call only from the serialized hardware worker. */
int factory_locale_reset_selection(void);
/* Returned strings are immutable; unknown data is preserved verbatim. */
const char *factory_locale_text(factory_language_t language, const char *source);

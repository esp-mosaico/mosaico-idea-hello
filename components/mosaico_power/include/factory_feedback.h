// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Start controller-owned haptic feedback when enabled by the saved Vibe Mode preference. */
void factory_feedback_start(void);

/** Request a short haptic pulse. Requests are dropped while busy or within the pulse interval. */
void factory_feedback_pulse(void);

/** Disable haptic feedback and turn the motor off before destroying the controller. */
void factory_feedback_stop(void);

/**
 * @brief Read the diagnostic haptic pulse count.
 * @return Number of accepted pulse requests in this runtime.
 */
uint32_t factory_feedback_count(void);

#ifdef __cplusplus
}
#endif

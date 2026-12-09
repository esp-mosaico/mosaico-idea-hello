// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
    FACTORY_EEPROM_PROFILE_CAMERA,
    FACTORY_EEPROM_PROFILE_BUTTON_LED,
    FACTORY_EEPROM_PROFILE_SENSOR,
    FACTORY_EEPROM_PROFILE_TOF,
    FACTORY_EEPROM_PROFILE_MATRIX,
    FACTORY_EEPROM_PROFILE_THERMAL,
    FACTORY_EEPROM_PROFILE_RELAY,
    FACTORY_EEPROM_PROFILE_IO_TEST,
    FACTORY_EEPROM_PROFILE_INTERACT,
    FACTORY_EEPROM_PROFILE_COUNT,
} factory_eeprom_profile_t;

typedef enum {
    FACTORY_EEPROM_SLOT_LEFT,
    FACTORY_EEPROM_SLOT_RIGHT,
    FACTORY_EEPROM_SLOT_UNSELECTED,
} factory_eeprom_slot_t;

typedef struct {
    const char *label;
    uint8_t type;
    const char *name;
    factory_eeprom_slot_t fixed_slot;
} factory_eeprom_profile_info_t;

const factory_eeprom_profile_info_t *factory_eeprom_profile_info(size_t profile);
const char *factory_backend_profile_name(size_t profile);
size_t factory_backend_profile_count(void);
/* Display order is independent of immutable EEPROM profile/confirmation IDs. */
size_t factory_eeprom_profile_at(size_t row);
bool factory_eeprom_target_valid(size_t profile, factory_eeprom_slot_t slot);

/* Confirmation and queue admission capture both fields, never the live selection. */
static inline uint32_t factory_eeprom_target_token(size_t profile, factory_eeprom_slot_t slot)
{
    return (uint32_t)profile | ((uint32_t)slot << 8U);
}

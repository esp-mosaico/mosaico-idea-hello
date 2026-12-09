// SPDX-License-Identifier: Apache-2.0
#include "factory_eeprom_profiles.h"

/* Preserve the original nine factory templates and their on-wire identities. */
static const factory_eeprom_profile_info_t profiles[] = {
    {"摄像头模块", 0x07, "CameraBoard", FACTORY_EEPROM_SLOT_LEFT},
    {"按键灯模块", 0x14, "ButtonLedBoard", FACTORY_EEPROM_SLOT_UNSELECTED},
    {"传感器模块", 0x08, "SensorBoard", FACTORY_EEPROM_SLOT_UNSELECTED},
    {"TOF 测距模块", 0x10, "TofBoard", FACTORY_EEPROM_SLOT_UNSELECTED},
    {"点阵 LED 模块", 0x11, "MatrixLedBoard", FACTORY_EEPROM_SLOT_UNSELECTED},
    {"热成像模块", 0x12, "ThermalBoard", FACTORY_EEPROM_SLOT_UNSELECTED},
    {"继电器模块", 0x13, "RelayBoard", FACTORY_EEPROM_SLOT_UNSELECTED},
    {"IO 测试模块", 0x15, "IoTestBoard", FACTORY_EEPROM_SLOT_UNSELECTED},
    {"交互模块", 0x16, "InteractionBoard", FACTORY_EEPROM_SLOT_RIGHT},
};

_Static_assert(sizeof(profiles) / sizeof(profiles[0]) == FACTORY_EEPROM_PROFILE_COUNT,
               "EEPROM templates must match selection indices");

size_t factory_backend_profile_count(void)
{
    return sizeof(profiles) / sizeof(profiles[0]);
}

size_t factory_eeprom_profile_at(size_t row)
{
    static const uint8_t order[] = {
        FACTORY_EEPROM_PROFILE_CAMERA, FACTORY_EEPROM_PROFILE_INTERACT,
        FACTORY_EEPROM_PROFILE_BUTTON_LED, FACTORY_EEPROM_PROFILE_SENSOR,
        FACTORY_EEPROM_PROFILE_TOF, FACTORY_EEPROM_PROFILE_MATRIX,
        FACTORY_EEPROM_PROFILE_THERMAL, FACTORY_EEPROM_PROFILE_RELAY,
        FACTORY_EEPROM_PROFILE_IO_TEST,
    };
    _Static_assert(sizeof(order) / sizeof(order[0]) == FACTORY_EEPROM_PROFILE_COUNT,
                   "Display order must preserve every EEPROM template");
    return row < FACTORY_EEPROM_PROFILE_COUNT ? order[row] : FACTORY_EEPROM_PROFILE_COUNT;
}

const factory_eeprom_profile_info_t *factory_eeprom_profile_info(size_t profile)
{
    return profile < factory_backend_profile_count() ? &profiles[profile] : NULL;
}

const char *factory_backend_profile_name(size_t profile)
{
    const factory_eeprom_profile_info_t *info = factory_eeprom_profile_info(profile);
    return info ? info->label : "Unknown module";
}

bool factory_eeprom_target_valid(size_t profile, factory_eeprom_slot_t slot)
{
    const factory_eeprom_profile_info_t *info = factory_eeprom_profile_info(profile);
    return info && (unsigned)slot < FACTORY_EEPROM_SLOT_UNSELECTED &&
           (info->fixed_slot == FACTORY_EEPROM_SLOT_UNSELECTED || info->fixed_slot == slot);
}

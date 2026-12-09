// SPDX-License-Identifier: Apache-2.0
#include "factory_backend_internal.h"
#include <stdio.h>
#include <string.h>
#include "bsp/esp_mosaico.h"
#include "driver/i2c_master.h"
#include "esp_check.h"
#include "esp_log.h"


static void write_le16(uint8_t *dest, uint16_t value)
{
    dest[0] = value & 0xFFU;
    dest[1] = value >> 8;
}

static void update_crc(uint8_t *image, size_t start, size_t end)
{
    uint16_t crc = 0xFFFFU;
    for (size_t i = start; i < end; ++i) {
        crc ^= image[i];
        for (int bit = 0; bit < 8; ++bit) {
            crc = (crc & 1U) ? (uint16_t)((crc >> 1) ^ 0xA001U) : (uint16_t)(crc >> 1);
        }
    }
    write_le16(image + end, crc);
}

static void build_eeprom_image(size_t profile_index)
{
    const factory_eeprom_profile_info_t *profile = factory_eeprom_profile_info(profile_index);
    uint8_t *image = factory_hw_backend.eeprom_image;
    memset(image, 0, MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE);
    memcpy(image, MOSAICO_MODULE_MGR_EEPROM_MAGIC, MOSAICO_MODULE_MGR_EEPROM_MAGIC_LEN);
    image[0x03] = profile->type;
    write_le16(image + 0x04, 1);
    write_le16(image + 0x06, 0x0102);
    write_le16(image + 0x08, 0x0100);
    write_le16(image + 0x0A, 1);
    image[0x10] = 1;
    snprintf((char *)image + 0x14, 32, "%s", profile->name);
    write_le16(image + 0x40, 1);
    update_crc(image, 0, 0x34);
    update_crc(image, 0x36, 0x3E);
    update_crc(image, 0x40, 0x84);
}

static esp_err_t eeprom_open(size_t profile_index, factory_eeprom_slot_t slot, i2c_master_dev_handle_t *out_device, uint8_t *out_addr)
{
    ESP_RETURN_ON_FALSE(factory_eeprom_target_valid(profile_index, slot), ESP_ERR_INVALID_ARG, TAG, "Invalid EEPROM target");
    i2c_master_bus_handle_t bus = bsp_subboard_get_i2c_bus();
    ESP_RETURN_ON_FALSE(bus && out_device && out_addr, ESP_ERR_INVALID_STATE, TAG, "Subboard I2C unavailable");
    const uint8_t addr = slot == FACTORY_EEPROM_SLOT_LEFT ?
                         BSP_SUBBOARD_EEPROM_ADDR_LEFT : BSP_SUBBOARD_EEPROM_ADDR_RIGHT;
    ESP_RETURN_ON_ERROR(i2c_master_probe(bus, addr, 100), TAG, "Target EEPROM unavailable");
    const i2c_device_config_t config = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = addr, .scl_speed_hz = 100000
    };
    ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(bus, &config, out_device), TAG, "Register EEPROM");
    *out_addr = addr;
    return ESP_OK;
}

void factory_hw_eeprom_operation(bool write, uint32_t target)
{
    const size_t profile = target & 0xFFU;
    const factory_eeprom_slot_t slot = (factory_eeprom_slot_t)(target >> 8U);
    factory_hw_state_lock();
    const bool requested = factory_hw_backend.state.page == FACTORY_PAGE_EEPROM;
    factory_hw_state_unlock();
    if (!requested || factory_hw_backend.active_page != FACTORY_PAGE_EEPROM || !factory_hw_backend.eeprom_ready ||
            !factory_eeprom_target_valid(profile, slot)) {
        factory_hw_state_lock();
        factory_hw_backend.state.eeprom_busy = false;
        factory_hw_backend.state.eeprom_result = FACTORY_EEPROM_ERROR;
        snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "EEPROM operation cancelled");
        factory_hw_state_unlock();
        return;
    }
    i2c_master_dev_handle_t device = NULL;
    uint8_t addr = 0;
    esp_err_t err = eeprom_open(profile, slot, &device, &addr);
    if (err == ESP_OK && write) {
        build_eeprom_image(profile);
        for (size_t offset = 0; offset < sizeof(factory_hw_backend.eeprom_image) && err == ESP_OK; offset += EEPROM_PAGE_SIZE) {
            const size_t count = sizeof(factory_hw_backend.eeprom_image) - offset < EEPROM_PAGE_SIZE ?
                                 sizeof(factory_hw_backend.eeprom_image) - offset : EEPROM_PAGE_SIZE;
            uint8_t page[1 + EEPROM_PAGE_SIZE];
            page[0] = (uint8_t)offset;
            memcpy(page + 1, factory_hw_backend.eeprom_image + offset, count);
            err = i2c_master_transmit(device, page, count + 1U, 100);
            /* At 100Hz a 6ms conversion is zero. An extra tick after 10ms
             * also covers a call just before a tick boundary (tWR <= 5ms). */
            vTaskDelay(pdMS_TO_TICKS(10) + 1U);
        }
    }
    if (err == ESP_OK) {
        const uint8_t offset = 0;
        uint8_t *image = factory_hw_backend.eeprom_image;
        if (!write) {
            memset(image, 0, sizeof(factory_hw_backend.eeprom_image));
        } else {
            memcpy(factory_hw_backend.eeprom_expected, image, sizeof(factory_hw_backend.eeprom_expected));
        }
        err = i2c_master_transmit_receive(device, &offset, 1, image, sizeof(factory_hw_backend.eeprom_image), 100);
        if (err == ESP_OK && write && memcmp(image, factory_hw_backend.eeprom_expected, sizeof(factory_hw_backend.eeprom_expected))) {
            err = ESP_ERR_INVALID_RESPONSE;
        }
    }
    if (device) {
        const esp_err_t remove_err = i2c_master_bus_rm_device(device);
        if (err == ESP_OK) {
            err = remove_err;
        }
    }
    factory_hw_state_lock();
    factory_hw_backend.state.eeprom_busy = false;
    factory_hw_backend.state.eeprom_result = err == ESP_OK ? FACTORY_EEPROM_OK : FACTORY_EEPROM_ERROR;
    if (err == ESP_OK) {
        snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "%s OK at 0x%02X", write ? "Write and verify" : "Read", addr);
        snprintf(factory_hw_backend.state.eeprom_data, sizeof(factory_hw_backend.state.eeprom_data),
                 "Magic: %.3s\nType: 0x%02X\nBoard ID: %u\nHW: %u.%u\nSW: %u.%u\nName: %.32s",
                 factory_hw_backend.eeprom_image, (unsigned)factory_hw_backend.eeprom_image[3], (unsigned)(factory_hw_backend.eeprom_image[4] | (factory_hw_backend.eeprom_image[5] << 8)),
                 (unsigned)factory_hw_backend.eeprom_image[7], (unsigned)factory_hw_backend.eeprom_image[6],
                 (unsigned)factory_hw_backend.eeprom_image[9], (unsigned)factory_hw_backend.eeprom_image[8],
                 (char *)factory_hw_backend.eeprom_image + 0x14);
    } else {
        snprintf(factory_hw_backend.state.eeprom_status, sizeof(factory_hw_backend.state.eeprom_status), "%s failed: %s", write ? "Write" : "Read", esp_err_to_name(err));
        factory_hw_backend.state.eeprom_data[0] = '\0';
    }
    factory_hw_state_unlock();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "EEPROM %s failed: %s", write ? "write" : "read", esp_err_to_name(err));
    }
}

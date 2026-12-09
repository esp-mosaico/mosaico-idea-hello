#!/usr/bin/env python3
"""Recheck transient descriptor validation failures in a pinned private BSP copy."""
import argparse
import hashlib
from pathlib import Path

PINNED_SHA256 = '3278642055523d1c191b2d0dcfca76ea60a745cd801f6ca3e9cbc59aeb5812bb'
ANCHOR = 'static void log_scan_change('
ORIGINAL = '''    const esp_err_t read_ret = read_eeprom(device, raw);
    const esp_err_t descriptor_ret = read_ret == ESP_OK ? parse_descriptor(raw, &descriptor) : read_ret;'''
REPLACEMENT = '''    esp_err_t read_ret = ESP_OK;
    const esp_err_t descriptor_ret = read_verified_descriptor(device, raw, &descriptor, &read_ret);'''
HELPER = '''#define DESCRIPTOR_SHORT_READ_BYTES 8U
#define DESCRIPTOR_SHORT_READ_BUDGET_MS 250U

static esp_err_t read_short_descriptor(i2c_master_dev_handle_t device,
                                      uint8_t raw[MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE])
{
    const TickType_t started = xTaskGetTickCount();
    for (size_t offset = 0; offset < MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE;
            offset += DESCRIPTOR_SHORT_READ_BYTES) {
        if (xTaskGetTickCount() - started >= pdMS_TO_TICKS(DESCRIPTOR_SHORT_READ_BUDGET_MS)) {
            return ESP_ERR_TIMEOUT;
        }
        const uint8_t address = (uint8_t)offset;
        const size_t remaining = MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE - offset;
        const size_t amount = remaining < DESCRIPTOR_SHORT_READ_BYTES ? remaining : DESCRIPTOR_SHORT_READ_BYTES;
        const esp_err_t err = i2c_master_transmit_receive(device, &address, sizeof(address),
                                                        raw + offset, amount, EEPROM_I2C_TIMEOUT_MS);
        if (err != ESP_OK) return err;
    }
    return ESP_OK;
}

static esp_err_t read_verified_descriptor(i2c_master_dev_handle_t device,
                                          uint8_t raw[MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE],
                                          mosaico_module_mgr_eeprom_v1_t *out, esp_err_t *read_result)
{
    esp_err_t result = ESP_ERR_INVALID_CRC;
    for (unsigned attempt = 0; attempt < 3U; ++attempt) {
        /* Restart the read at address zero; never accept a partial or stale
         * descriptor after connector bounce. Persistent corruption still
         * fails all CRC checks and follows the original invalidation path. */
        *read_result = read_eeprom(device, raw);
        result = *read_result == ESP_OK ? parse_descriptor(raw, out) : *read_result;
        if (result == ESP_OK || (*read_result != ESP_OK &&
                *read_result != ESP_ERR_TIMEOUT && *read_result != ESP_ERR_INVALID_RESPONSE)) {
            break;
        }
        if (*read_result != ESP_OK) {
            ESP_LOGW(TAG, "Descriptor transport failure: result=0x%x attempt=%u/3",
                     (unsigned)*read_result, attempt + 1U);
            /* A NACK/timeout is a failed transfer, not an invalid descriptor.
             * Retry from address zero before publishing an error. Persistent
             * failures still finish after three native 100 ms transactions. */
            if (attempt + 1U < 3U) vTaskDelay(1);
        }
    }
    if (*read_result == ESP_OK && result == ESP_ERR_INVALID_CRC) {
        /* A complete long read can still contain corrupt bytes. Re-address
         * every short transaction, then validate all original CRC regions;
         * never publish the bad long-read data or bypass persistent errors. */
        uint8_t previous[MOSAICO_MODULE_MGR_EEPROM_IMAGE_SIZE];
        memcpy(previous, raw, sizeof(previous));
        *read_result = read_short_descriptor(device, raw);
        result = *read_result == ESP_OK ? parse_descriptor(raw, out) : *read_result;
        unsigned changed = 0;
        size_t first = sizeof(previous);
        if (*read_result == ESP_OK) {
            for (size_t i = 0; i < sizeof(previous); ++i) {
                if (previous[i] != raw[i]) {
                    if (first == sizeof(previous)) first = i;
                    ++changed;
                }
            }
        }
        ESP_LOGW(TAG, "Descriptor short recheck: result=0x%x changed=%u first=%u crc=%04x/%04x,%04x/%04x,%04x/%04x",
                 (unsigned)result, changed, (unsigned)first,
                 read_le16(previous + EEPROM_DESC_CRC_OFFSET), crc16(previous, EEPROM_DESC_CRC_OFFSET),
                 read_le16(previous + EEPROM_MFG_CRC_OFFSET),
                 crc16(previous + EEPROM_MFG_DATA_OFFSET, EEPROM_MFG_CRC_OFFSET - EEPROM_MFG_DATA_OFFSET),
                 read_le16(previous + EEPROM_PARAM_CRC_OFFSET),
                 crc16(previous + EEPROM_PARAM_DATA_OFFSET, EEPROM_PARAM_CRC_OFFSET - EEPROM_PARAM_DATA_OFFSET));
    }
    return result;
}

'''


def patch(source):
    if hashlib.sha256(source).hexdigest() != PINNED_SHA256:
        raise ValueError('Module manager changed; review the bounded descriptor recheck')
    text = source.decode()
    if text.count(ANCHOR) != 1 or text.count(ORIGINAL) != 1:
        raise ValueError('Descriptor validation anchors are no longer unique')
    return text.replace(ANCHOR, HELPER + ANCHOR).replace(ORIGINAL, REPLACEMENT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = patch(args.source.read_bytes())
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not args.output.exists() or args.output.read_text() != result:
        args.output.write_text(result)


if __name__ == '__main__':
    main()

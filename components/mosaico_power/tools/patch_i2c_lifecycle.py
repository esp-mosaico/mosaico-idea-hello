#!/usr/bin/env python3
"""Protect I2C RX ownership, probe power locks and timeout recovery privately."""
import argparse
import hashlib
import os
from pathlib import Path

PINNED_SHA256 = '3ebaeee176e2ff731d15c69a7629c32c0339817afcd31e93da167f4f6b9d9ca0'
# ESP-IDF 4118f4f72d7983063490cc1981aced0273df602d and
# 83b6b87669e4caf54dde9f641d64f9afebc563c2; no public ABI changes.


def patch_probe(text):
    start = text.index('esp_err_t i2c_master_probe(')
    end = text.index('esp_err_t i2c_master_device_change_address(', start)
    probe = text[start:end]

    def replace(before, after):
        nonlocal probe
        if probe.count(before) != 1:
            raise ValueError('I2C probe ownership/recovery anchor changed')
        probe = probe.replace(before, after)

    replace('    i2c_hal_context_t *hal = &bus_handle->base->hal;\n', '')
    replace('    esp_err_t ret = ESP_OK;\n\n', '''    esp_err_t ret = ESP_OK;
    i2c_hal_context_t *hal = &bus_handle->base->hal;
#if CONFIG_PM_ENABLE
    bool pm_locked = false;
    if (bus_handle->base->pm_lock) {
        ret = esp_pm_lock_acquire(bus_handle->base->pm_lock);
        if (ret != ESP_OK) { goto probe_unlock; }
        pm_locked = true;
    }
#endif
    /* A reset can interrupt an external target while it owns SDA. Use the
     * driver's normal bus/FSM recovery before sending another address. */
    if (atomic_load(&bus_handle->status) == I2C_STATUS_TIMEOUT || i2c_ll_is_bus_busy(hal->dev)) {
        ret = s_i2c_hw_fsm_reset(bus_handle, true);
        if (ret != ESP_OK) { goto probe_unlock; }
    }

''')
    replace('    // Reset the status to done, in order not influence next time transaction.\n'
            '    bus_handle->status = I2C_STATUS_DONE;', '''    /* Keep a failed probe visible to the next probe or data transfer. */
    bus_handle->status = ret == ESP_ERR_TIMEOUT ? I2C_STATUS_TIMEOUT : I2C_STATUS_DONE;''')
    replace('    xSemaphoreGive(bus_handle->bus_lock_mux);\n', '''probe_unlock:
#if CONFIG_PM_ENABLE
    if (pm_locked) {
        const esp_err_t released = esp_pm_lock_release(bus_handle->base->pm_lock);
        if (ret == ESP_OK) { ret = released; }
    }
#endif
    xSemaphoreGive(bus_handle->bus_lock_mux);
''')
    return text[:start] + probe + text[end:]


def patch(source):
    digest = hashlib.sha256(source).hexdigest()
    if digest == 'eca4d8ab16edbacc454d04a08cd69da6430831b88ba51fa9cbe4523f3e02662d':
        return patch_probe(source.decode())
    experimental = os.environ.get('FACTORY_EXPERIMENTAL_IDF') == '1'
    # 0dbf385b4a1c already moves RX notification and allocates atomics in
    # internal RAM. Keep those changes and still clear stale transfer state.
    if digest != PINNED_SHA256 and not (experimental and digest ==
            'a235f01f9bb2dd665624fb0fde57998a1c7446db1aaa32a75c487bba82723e49'):
        raise ValueError('I2C source changed; review the upstream lifecycle backports')
    text = source.decode()
    notify = '''    if (i2c_master->event != I2C_EVENT_ALIVE) {
        xQueueSendFromISR(i2c_master->event_queue, (void *)&i2c_master->event, &HPTaskAwoken);
    }
'''
    if text.count(notify) != 1:
        raise ValueError('I2C completion notification anchor is no longer unique')
    text = text.replace(notify, '')
    replacements = {
        '    if (i2c_master->async_trans) {':
            '    /* RX must finish before the other core can reuse its buffer or start a probe. */\n'
            + notify + '\n    if (i2c_master->async_trans) {',
        '    i2c_ll_rxfifo_rst(hal->dev);\n    i2c_ll_enable_intr_mask(hal->dev, I2C_LL_MASTER_EVENT_INTR);':
            '    i2c_ll_rxfifo_rst(hal->dev);\n'
            '    /* Discard read ownership and late STOP/NACK events from the previous transfer. */\n'
            '    i2c_master->contains_read = false;\n'
            '    i2c_ll_clear_intr_mask(hal->dev, I2C_LL_INTR_MASK);\n'
            '    i2c_ll_enable_intr_mask(hal->dev, I2C_LL_MASTER_EVENT_INTR);',
        '    i2c_ll_master_set_fractional_divider(hal->dev, 0, 0);\n'
        '    i2c_ll_enable_intr_mask(hal->dev, I2C_LL_MASTER_EVENT_INTR);':
            '    i2c_ll_master_set_fractional_divider(hal->dev, 0, 0);\n'
            '    /* A probe has no RX buffer, even if the preceding read failed. */\n'
            '    bus_handle->contains_read = false;\n'
            '    i2c_ll_clear_intr_mask(hal->dev, I2C_LL_INTR_MASK);\n'
            '    i2c_ll_enable_intr_mask(hal->dev, I2C_LL_MASTER_EVENT_INTR);',
    }
    for before, after in replacements.items():
        if text.count(before) != 1:
            raise ValueError('I2C lifecycle anchor is no longer unique')
        text = text.replace(before, after)
    return patch_probe(text)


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

#!/usr/bin/env python3
"""Keep mixed input probing and bounded ISR capture in a pinned private copy."""
import argparse
import hashlib
from pathlib import Path

PINNED_SHA256 = 'c69e3f1a44de9bc7d317c8a82b637068fa6ced53f72449dfaa65b1c6d895a2c2'
DRIVER_SHA256 = '4d54f45fbb5b5fa59dca2d246bef938260b63927d56dc85289aeba461d469f84'


def patch_driver(source, include):
    if hashlib.sha256(source).hexdigest() not in (
            DRIVER_SHA256, '1fbd040514dc43a50f5df5edbd9045a4d5e2d6a00bcb8498cdeee2298f14dda8'):
        raise ValueError('IDF Touch source changed; review IRQ and control-memory ownership')
    text = source.decode()
    anchor = '#include "touch_sens_private.h"'
    assert text.count(anchor) == 1
    # WithCaps(MALLOC_CAP_DEFAULT) bypasses malloc's small-allocation policy.
    # Controller/channel state is ISR-visible; its mutex contains a CAS lock.
    text = text.replace(anchor, anchor + '''
#undef TOUCH_MEM_ALLOC_CAPS
#define TOUCH_MEM_ALLOC_CAPS (MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)
''')
    return text + '\n#include "' + str(include.resolve()) + '"\n'


def patch(source, probe):
    if hashlib.sha256(source).hexdigest() != PINNED_SHA256:
        raise ValueError('Touch source changed; review capture and probe ownership')
    text = source.decode()
    replacements = {
        'static const char *TAG = "touch_lowlevel";': '''static volatile bool factory_touch_paused;
static uint16_t factory_touch_disabled_channels;
static esp_err_t factory_touch_read_frame(uint32_t index, uint32_t *data);
esp_err_t factory_touch_controller_suspend(touch_sensor_handle_t handle);
esp_err_t factory_touch_controller_resume(touch_sensor_handle_t handle);
static const char *TAG = "touch_lowlevel";
#define FACTORY_TOUCH_CLEANUP(ctx) do { \\
    esp_err_t factory_cleanup_err = _destroy_runtime_hardware(ctx); \\
    if (factory_cleanup_err != ESP_OK) { \\
        LOWLEVEL_LOGE(TAG, "Touch cleanup retained ownership: %s", esp_err_to_name(factory_cleanup_err)); \\
        return factory_cleanup_err; \\
    } \\
} while (0)''',
        'static bool _on_scan_done(touch_sensor_handle_t sens_handle, const touch_scan_done_event_data_t *event, void *user_ctx)\n{':
            'static bool _on_scan_done(touch_sensor_handle_t sens_handle, const touch_scan_done_event_data_t *event, void *user_ctx)\n{\n    if (__atomic_load_n(&factory_touch_paused, __ATOMIC_ACQUIRE)) { return false; }',
        '        esp_err_t read_ret = touch_channel_read_data(s_touch_lowlevel.channels[index].chan_handle, data_type, data);': '''        if (factory_touch_disabled_channels & (1U << s_touch_lowlevel.config.channel_list[index])) {
            continue;
        }
        (void)data_type;
        esp_err_t read_ret = factory_touch_read_frame(index, data);''',
        '    esp_err_t ret = touch_sensor_new_controller(&ctx->runtime_sens_cfg, &ctx->sens_handle);': '''    /* A failed cleanup must be retried, never overwritten by a new controller. */
    if (ctx->sens_handle) { return ESP_ERR_INVALID_STATE; }
    factory_touch_disabled_channels = 0;
    __atomic_store_n(&factory_touch_paused, false, __ATOMIC_RELEASE);
    esp_err_t ret = touch_sensor_new_controller(&ctx->runtime_sens_cfg, &ctx->sens_handle);''',
        '    TOUCH_CHECK(!s_touch_lowlevel.touch_pad_started, "Cannot delete config while touch pad is running", ESP_ERR_INVALID_STATE);':
            '    TOUCH_CHECK(s_touch_lowlevel.sens_handle == NULL, "Cannot delete config while hardware is owned", ESP_ERR_INVALID_STATE);',
        '    TOUCH_CHECK(s_touch_lowlevel.touch_pad_started, "Touch lowlevel not started", ESP_OK);':
            '    TOUCH_CHECK(s_touch_lowlevel.sens_handle != NULL, "Touch lowlevel has no hardware", ESP_OK);',
    }
    for before, after in replacements.items():
        if text.count(before) != 1:
            raise ValueError('Touch capture anchor is no longer unique')
        text = text.replace(before, after)
    start = text.index('static void _destroy_runtime_hardware(touch_lowlevel_t *ctx)\n{')
    end = text.index('\n/* Apply current runtime config to hardware', start)
    text = text[:start] + '#include "' + str(probe.with_name('factory_touch_cleanup.inc').resolve()) + '"\n' + text[end:]
    text = text.replace('    _destroy_runtime_hardware(ctx);', '    FACTORY_TOUCH_CLEANUP(ctx);')
    text = text.replace('    _destroy_runtime_hardware(&s_touch_lowlevel);', '    FACTORY_TOUCH_CLEANUP(&s_touch_lowlevel);')
    return text + '\n#include "' + str(probe.resolve()) + '"\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--probe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--driver-source', type=Path, required=True)
    parser.add_argument('--driver-output', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = patch(args.source.read_bytes(), args.probe)
        driver = patch_driver(args.driver_source.read_bytes(), args.probe.with_name('factory_touch_driver.inc'))
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not args.output.exists() or args.output.read_text() != result:
        args.output.write_text(result)
    args.driver_output.parent.mkdir(parents=True, exist_ok=True)
    if not args.driver_output.exists() or args.driver_output.read_text() != driver:
        args.driver_output.write_text(driver)

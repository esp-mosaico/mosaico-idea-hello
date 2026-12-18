#!/usr/bin/env python3
"""Protect S31 clock transitions in build-private ESP-IDF sources."""
import argparse
import hashlib
from pathlib import Path

PINNED = {
    'pm': '2561c6958871e85516550b8a428351d509fac7d804c39a91ea6bb734e0bbd250',
    'mspi': 'ddcadae967e9729c14d0b45579dbca36430f2515cdd8b4a3ab20830d2cfa7ea1',
}

CLAW_IDF = {
    'pm': '7d4c82c0e50fabdff67dc58c70eae379eee0e247b5fc334429f848029c1fc5f9',
    'mspi': '304844ffa0a0f5b8064b0092efa469f99390f6a4f6232f0d0b5363b777606f67',
}

CPU_GUARD = '''/* Keep pending cache writebacks out of the CPU/AXI clock transition.
 * The surrounding IDF mode switch serializes frequency changes. */
static void IRAM_ATTR factory_cpu_freq_set_isolated(const rtc_cpu_freq_config_t *config)
{
    const bool enabled = cache_hal_is_cache_enabled(CACHE_LL_LEVEL_EXT_MEM, CACHE_TYPE_ALL);
    if (enabled) {
        esp_cache_freeze_ext_mem_cache();
        psram_ctrlr_ll_wait_all_transaction_done();
    }
    rtc_clk_cpu_freq_set_config_fast(config);
    if (enabled) {
        esp_cache_unfreeze_ext_mem_cache();
    }
}

'''


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError('S31 DFS anchors changed; review the cache isolation patch')
    return text.replace(before, after)


def patch(source, kind):
    if kind not in PINNED or hashlib.sha256(source).hexdigest() not in (PINNED[kind], CLAW_IDF[kind]):
        raise ValueError('S31 DFS source changed; review the pinned cache isolation patch')
    text = source.decode()
    if kind == 'pm':
        text = replace_once(text, '#include "esp_memory_utils.h"',
            '#include "esp_memory_utils.h"\n#include "hal/cache_hal.h"\n'
            '#include "hal/cache_ll.h"\n#include "hal/psram_ctrlr_ll.h"\n'
            '#include "esp_private/esp_cache_private.h"')
        anchor = 'static void IRAM_ATTR do_switch(pm_mode_t new_mode)\n{'
        text = replace_once(text, anchor, CPU_GUARD + anchor)
        return replace_once(text, '        rtc_clk_cpu_freq_set_config_fast(&new_config);',
                            '        factory_cpu_freq_set_isolated(&new_config);')
    text = replace_once(text, '#include "sdkconfig.h"',
                        '#include "sdkconfig.h"\n#include "hal/psram_ctrlr_ll.h"')
    anchor = '    if (switch_down) {\n        //enter MSPI low speed mode'
    return replace_once(text, anchor,
        '''    /* Cache freeze blocks new CPU traffic; also drain requests accepted
     * before the freeze before changing the MSPI clock dividers. */
    psram_ctrlr_ll_wait_all_transaction_done();

''' + anchor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kind', choices=PINNED, required=True)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = patch(args.source.read_bytes(), args.kind)
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not args.output.exists() or args.output.read_text() != result:
        args.output.write_text(result)


if __name__ == '__main__':
    main()

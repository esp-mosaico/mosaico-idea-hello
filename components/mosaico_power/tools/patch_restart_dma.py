#!/usr/bin/env python3
"""Backport ESP-IDF cf9d5f1 into a project-private S31 restart source."""
import argparse
import hashlib
import os
from pathlib import Path

PINNED_SHA256 = 'a5d03ba9051313e8a41f688befe783378d1b916013d22247fa488f8a87a4b891'
INCLUDES = '#include "hal/sec_ll.h"'
ANCHOR = '    CLEAR_PERI_REG_MASK(HP_SYSTEM_ECC_MEM_LP_CTRL_REG, HP_SYSTEM_ECC_MEM_LP_EN);'
DMA_STOP = '''    /* Backport cf9d5f1cf934cd08a237fe20b43576252662340f. AXI masters
     * must finish outstanding transactions before CPU clocks or RAM change.
     * Inline the upstream clock query: this SDK lacks its new LL helper. */
    if (HP_SYS_CLKRST.axi_pdma_ctrl0.reg_axi_pdma_sys_clk_en) {
        for (int i = 0; i < GDMA_LL_GET(AXI_PAIRS_PER_GROUP); i++) {
            axi_dma_ll_tx_abort(AXI_DMA_LL_GET_HW(0), i, true);
            axi_dma_ll_rx_abort(AXI_DMA_LL_GET_HW(0), i, true);
            while (!axi_dma_ll_tx_is_reset_avail(AXI_DMA_LL_GET_HW(0), i)) {}
            while (!axi_dma_ll_rx_is_reset_avail(AXI_DMA_LL_GET_HW(0), i)) {}
        }
    }
    if (dma2d_ll_is_bus_clock_enabled(0)) {
        for (int i = 0; i < DMA2D_LL_GET(RX_CHANS_PER_INST); i++) {
            dma2d_ll_rx_abort(DMA2D_LL_GET_HW(0), i, true);
            while (!dma2d_ll_rx_is_reset_avail(DMA2D_LL_GET_HW(0), i)) {}
        }
        for (int i = 0; i < DMA2D_LL_GET(TX_CHANS_PER_INST); i++) {
            dma2d_ll_tx_abort(DMA2D_LL_GET_HW(0), i, true);
            while (!dma2d_ll_tx_is_reset_avail(DMA2D_LL_GET_HW(0), i)) {}
        }
    }
    /* AHB can be reset directly; AXI has already been drained above.
     * Keep the SDK restart watchdog active if hardware cannot quiesce. */
    gdma_ll_reset_register(0);
    gdma_ll_reset_register(2);

'''


def patch(source):
    if hashlib.sha256(source).hexdigest() == '135794f425a332c877bc76e257fdafee81eb6c813d793e1496fceeadc043a7f4':
        return source.decode()
    # This reviewed SDK already includes cf9d5f1 with the upstream clock helper.
    if (os.environ.get('FACTORY_EXPERIMENTAL_IDF') == '1' and
            hashlib.sha256(source).hexdigest() ==
            'bd700ed875137fa5d17e3264fdf64f4c19b8c262ef83596a1ad5f24faed1aeae'):
        return source.decode()
    if hashlib.sha256(source).hexdigest() != PINNED_SHA256:
        raise ValueError('S31 restart source changed; review the pinned DMA shutdown backport')
    text = source.decode()
    if text.count(INCLUDES) != 1 or text.count(ANCHOR) != 1:
        raise ValueError('S31 restart anchors are not unique')
    return text.replace(INCLUDES, INCLUDES + '\n#include "hal/gdma_ll.h"\n'
                        '#include "hal/axi_dma_ll.h"\n#include "hal/dma2d_ll.h"').replace(
                            ANCHOR, DMA_STOP + ANCHOR)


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

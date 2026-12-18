#!/usr/bin/env python3
"""Keep CO5300 QSPI transfers staged in internal DMA bounce buffers on S31 DFS."""
import argparse
import hashlib
from pathlib import Path

PINNED_SHA256 = '85fed07fb47c8ae38f1f457e448097fefd756b6abddff309ceadcdfef126af94'
ORIGINAL = '    io_config.flags.psram_dma_direct = true;'
REPLACEMENT = '    io_config.flags.psram_dma_direct = false;'


def patch(source):
    if hashlib.sha256(source).hexdigest() != PINNED_SHA256:
        raise ValueError('BSP display.c changed; review CO5300 psram_dma_direct under S31 DFS')
    text = source.decode()
    if text.count(ORIGINAL) != 1:
        raise ValueError('BSP display.c psram_dma_direct anchor is no longer unique')
    return text.replace(ORIGINAL, REPLACEMENT)


def patch_spi_lock(source):
    if hashlib.sha256(source).hexdigest() != '6c5afa1d55581616404461ec8a23f5e551dada1cb8ed2aa3f7eabe838a795313':
        raise ValueError('SPI common source changed; review the display power lock')
    original = 'err = esp_pm_lock_create(ESP_PM_APB_FREQ_MAX, 0, "spi_master",'
    replacement = (
        'const bool display_bus = host_id == FACTORY_LCD_SPI_HOST;\n'
        '    err = esp_pm_lock_create(display_bus ? ESP_PM_CPU_FREQ_MAX : ESP_PM_APB_FREQ_MAX,\n'
        '                             0, display_bus ? "lcd_spi" : "spi_master",'
    )
    text = source.decode()
    if text.count(original) != 1:
        raise ValueError('SPI bus power lock anchor is no longer unique')
    return text.replace(original, replacement)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spi-lock', action='store_true')
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        patch_source = patch_spi_lock if args.spi_lock else patch
        result = patch_source(args.source.read_bytes())
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not args.output.exists() or args.output.read_text() != result:
        args.output.write_text(result)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Configure the CO5300 SPI2 direct PSRAM DMA path and CPU_MAX lock."""
import argparse
import hashlib
from pathlib import Path

PINNED_SHA256 = '85fed07fb47c8ae38f1f457e448097fefd756b6abddff309ceadcdfef126af94'
ORIGINAL = 'BSP_LCD_H_RES * BSP_LCD_DMA_CHUNK_LINES * BSP_LCD_BITS_PER_PIXEL / 8'
REPLACEMENT = '460800'
DIRECT = '    io_config.flags.psram_dma_direct = true;'
QUEUE_DEPTH = '    io_config.trans_queue_depth = 2;'
SPI_COMMON_SHA256 = '039e27bd29077eded1f477fa137020c07f672c586334d4052a08fd889c9c9d7a'
SPI_APB_LOCK = '''    err = esp_pm_lock_create(ESP_PM_APB_FREQ_MAX, 0, "spi_master",
                             &bus_attr->pm_lock);'''
SPI_LCD_LOCK = '''    /* SPI2 is dedicated to the CO5300. Hold CPU_MAX while acquiring the
     * bus and while a transaction is pending, through the DMA completion ISR. */
    const bool lcd_bus = host_id == SPI2_HOST;
    err = esp_pm_lock_create(lcd_bus ? ESP_PM_CPU_FREQ_MAX : ESP_PM_APB_FREQ_MAX,
                             0, lcd_bus ? "lcd_spi2" : "spi_master",
                             &bus_attr->pm_lock);'''


def patch(source):
    if hashlib.sha256(source).hexdigest() != PINNED_SHA256:
        raise ValueError('BSP display.c changed; review CO5300 SPI bus sizing')
    text = source.decode()
    if text.count(ORIGINAL) != 1:
        raise ValueError('BSP display.c SPI transfer size anchor is no longer unique')
    if text.count(DIRECT) != 1:
        raise ValueError('BSP display.c direct DMA anchor is no longer unique')
    text = text.replace('BSP_LCD_SPI_HOST', 'SPI2_HOST')
    text = text.replace(ORIGINAL, REPLACEMENT)
    return text.replace(DIRECT, DIRECT + '\n' + QUEUE_DEPTH)


def patch_spi_common(source):
    if hashlib.sha256(source).hexdigest() != SPI_COMMON_SHA256:
        raise ValueError('Patched SPI common source changed; review the LCD CPU_MAX lock')
    text = source.decode()
    if text.count(SPI_APB_LOCK) != 1:
        raise ValueError('SPI bus power lock anchor is no longer unique')
    return text.replace(SPI_APB_LOCK, SPI_LCD_LOCK)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spi-common', action='store_true')
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        apply = patch_spi_common if args.spi_common else patch
        result = apply(args.source.read_bytes())
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not args.output.exists() or args.output.read_text() != result:
        args.output.write_text(result)


if __name__ == '__main__':
    main()

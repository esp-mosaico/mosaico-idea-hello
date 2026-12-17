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

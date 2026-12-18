#!/usr/bin/env python3
"""Backport ESP-IDF b78696f1 into a SHA-guarded private sleep source."""
import argparse
import hashlib
import os
from pathlib import Path

PINNED_SHA256 = '7eede581b2eb98f0d95a2e25d07aae88c1c0d289000548ff31b666a3532e67e9'


def patch(source):
    if hashlib.sha256(source).hexdigest() == 'adb723aebd066447c91837f9fba78f701ed3734cacf272478dbfdeca3c4486d6':
        return source.decode()
    # This reviewed SDK already includes b78696f1; do not nest the backport.
    if (os.environ.get('FACTORY_EXPERIMENTAL_IDF') == '1' and
            hashlib.sha256(source).hexdigest() ==
            'aef2e1ef9c09c41fa1e8f3705b6d7b7a86c03fc93da430f2992cfea1b8803c2a'):
        return source.decode()
    if hashlib.sha256(source).hexdigest() != PINNED_SHA256:
        raise ValueError('Sleep source changed; review the upstream CPU-stall backport')
    text = source.decode()
    before = '    esp_err_t ipc_isr_err = esp_ipc_isr_stall_other_cpu_safe();'
    after = '''#if CONFIG_FREERTOS_PORT_THREAD_SAFE_CLAIM
    esp_err_t ipc_isr_err = ESP_OK;
    esp_ipc_isr_stall_other_cpu();
#else
    /* Without thread-safe claim, preserve rejection for an unsafe peer. */
    esp_err_t ipc_isr_err = esp_ipc_isr_stall_other_cpu_safe();
#endif'''
    if text.count(before) != 1:
        raise ValueError('Sleep CPU-stall anchor is no longer unique')
    return text.replace(before, after)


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

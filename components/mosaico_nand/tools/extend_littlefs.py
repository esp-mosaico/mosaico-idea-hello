#!/usr/bin/env python3
"""Append our private read-only statistic to a pinned, unmodified LittleFS copy."""
import argparse
import hashlib
from pathlib import Path

EXPECTED = 'a36d6a095785ddea9571d541d68d3e4ef01d5b255a99d17d3f07fb6ea60ea132'


def extend(source, extension, output):
    original = source.read_bytes()
    if hashlib.sha256(original).hexdigest() != EXPECTED:
        raise RuntimeError('LittleFS source changed; review metadata statistic against the pinned upstream implementation')
    # Embed the extension, rather than a live include, in the generated source.
    content = original + b'\n' + extension.read_bytes() + b'\n'
    output.parent.mkdir(parents=True, exist_ok=True)
    if not output.exists() or output.read_bytes() != content:
        output.write_bytes(content)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'extension', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    extend(args.source, args.extension, args.output)

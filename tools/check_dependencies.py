#!/usr/bin/env python3
"""Verify the pinned external checkouts, SDK prerequisite and resolved versions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from factory_paths import ROOT, vibe_root, bsp_root, vibe_mode_root


def revision(path):
    return subprocess.check_output(['git', '-C', str(path), 'rev-parse', 'HEAD'], text=True).strip()


def verify_bundled_components(source_pin, root, dependencies, lock_parent, dependency='BSP'):
    for name, pin in source_pin.get('bundled_components', {}).items():
        item = dependencies.get(name, {})
        source = item.get('source', {})
        expected = (root / pin['path']).resolve()
        selected = (lock_parent / source.get('path', '')).resolve()
        if (item.get('version') != pin['version'] or source.get('type') != 'local' or
                selected != expected):
            raise ValueError(f'Bundled {dependency} component source/version differs: {name}')


def verify(args):
    pins = json.loads((ROOT / 'tools/dependency-versions.json').read_text())
    vibe = args.vibe.expanduser().resolve() if args.vibe else vibe_root()
    locations = {
        'framework': vibe,
        'utils': Path(os.environ.get('MOSAICO_UTILS_ROOT', str(vibe / 'submodule/esp-mosaico-utils'))),
        'bsp': bsp_root(vibe),
    }
    if 'vibe_mode' in pins:
        locations['vibe_mode'] = vibe_mode_root()
    for name, path in locations.items():
        if revision(path) != pins[name]['commit']:
            raise ValueError(f'{name}: checkout differs from tools/dependency-versions.json')
        dirty = subprocess.check_output(['git', '-C', str(path), 'diff', 'HEAD', '--name-only'], text=True)
        if dirty.strip():
            raise ValueError(f'{name}: tracked dependency files are modified')
    if not args.idf_path:
        raise ValueError('Set IDF_PATH or pass --idf-path; see docs/build.md')
    sdk = args.idf_path.expanduser().resolve()
    if revision(sdk) != pins['idf']['commit']:
        raise ValueError('ESP-IDF commit differs from the pinned SDK')
    expected = pins['idf']['files']
    dirty = set(subprocess.check_output(['git', '-C', str(sdk), 'diff', 'HEAD', '--name-only'], text=True).splitlines())
    if dirty != set(expected):
        raise ValueError('ESP-IDF must contain exactly the documented camera and SPI SCT prerequisite patch')
    for name, item in expected.items():
        if hashlib.sha256((sdk / name).read_bytes()).hexdigest() != item['required_sha256']:
            raise ValueError(f'ESP-IDF prerequisite mismatch: {name}')
    patch = ROOT / pins['idf']['prerequisite_patch']
    if hashlib.sha256(patch.read_bytes()).hexdigest() != pins['idf']['patch_sha256']:
        raise ValueError('The recorded SDK prerequisite patch is stale')
    if args.lock:
        import yaml  # Available in the ESP-IDF Python environment.
        dependencies = yaml.safe_load(args.lock.read_text())['dependencies']
        for name, label in (('bsp', 'BSP'), ('utils', 'Vibe Mode')):
            verify_bundled_components(pins[name], locations[name], dependencies, args.lock.resolve().parent, label)
        resolved = {name: {'version': item['version'], 'component_hash': item['component_hash']}
                    for name, item in dependencies.items() if item.get('source', {}).get('type') == 'service'}
        if resolved != pins['registry']:
            changed = sorted(name for name in resolved.keys() | pins['registry'].keys()
                             if resolved.get(name) != pins['registry'].get(name))
            raise ValueError('Resolved registry versions/hashes differ: ' + ', '.join(changed))
    print('PASS dependency commits, SDK prerequisite' + (' and registry versions/hashes' if args.lock else ''))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vibe', type=Path)
    parser.add_argument('--idf-path', type=Path, default=os.environ.get('IDF_PATH'))
    parser.add_argument('--lock', type=Path, help='Check a locally generated dependencies.lock as well')
    try:
        verify(parser.parse_args())
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Dependency check failed: {error}\n')

#!/usr/bin/env python3
"""Enforce byte budgets for actual installable application and UI images."""
import argparse
import hashlib
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir', type=Path)
    parser.add_argument('--app', type=Path)
    parser.add_argument('--ui', type=Path)
    parser.add_argument('--policy', type=Path, default=Path(__file__).with_name('firmware-size-budget.json'))
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    if args.build_dir is None and (args.app is None or args.ui is None):
        parser.error('Supply --build-dir or both --app and --ui')
    policy = json.loads(args.policy.read_text())
    if policy.get('schema_version') != 1:
        parser.error('Unsupported firmware size policy')
    entries = {}
    failed = []
    for key, path in [('application', args.app or args.build_dir / 'hello_mosaico.bin'),
                      ('ui', args.ui or args.build_dir / 'ui_apps.bin')]:
        maximum = policy[key + '_max_bytes']
        if not isinstance(maximum, int) or maximum <= 0:
            parser.error('Size budgets must be positive byte counts')
        if not path.is_file():
            failed.append(f'{key}: missing image {path}')
            continue
        data = path.read_bytes()
        entries[key] = {'path': str(path.resolve()), 'bytes': len(data), 'maximum_bytes': maximum,
                        'sha256': hashlib.sha256(data).hexdigest()}
        if len(data) > maximum:
            failed.append(f'{key}: {len(data)} bytes exceeds {maximum}')
    total = sum(item['bytes'] for item in entries.values())
    if total > policy['total_max_bytes']:
        failed.append(f'total: {total} bytes exceeds {policy["total_max_bytes"]}')
    report = {'status': 'failed' if failed else 'passed', 'images': entries,
              'total_bytes': total, 'maximum_total_bytes': policy['total_max_bytes'], 'errors': failed}
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n')
    print('Firmware size budget: ' + report['status'].upper() +
          ' ' + ', '.join(f'{key}={value["bytes"] / 1024:.1f}/{value["maximum_bytes"] / 1024:.0f} KiB'
                         for key, value in entries.items()))
    for error in failed:
        print(error)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())

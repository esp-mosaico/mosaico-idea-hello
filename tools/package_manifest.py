#!/usr/bin/env python3
"""Write or verify the portable source manifest; never include ignored build data."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'PACKAGE_MANIFEST.json'
PROJECT_SLUG = 'hello-mosaico'


def inventory(root=ROOT):
    root = root.resolve()
    manifest = root / MANIFEST.name
    result = None
    # An export may live inside an unrelated repository. Only this project's
    # own Git metadata (including worktree .git files) defines source inputs.
    if (root / '.git').exists():
        try:
            result = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'],
                                    cwd=root, capture_output=True)
        except FileNotFoundError:
            pass
    if result is not None and result.returncode == 0:
        names = {name.decode() for name in result.stdout.split(b'\0') if name and name.decode() != MANIFEST.name}
    elif manifest.is_file() and not (root / '.git').exists():
        # An exported archive has no ignore rules. Its existing inventory is
        # the source boundary; never collect unrelated local files or secrets.
        declared = json.loads(manifest.read_text()).get('files')
        if not isinstance(declared, dict):
            raise ValueError('Source archive has no valid file inventory')
        names = set(declared)
    else:
        raise ValueError('Source inventory requires Git or the exported PACKAGE_MANIFEST.json')
    files = {}
    for name in sorted(names):
        path = root / name
        if Path(name).is_absolute() or '..' in Path(name).parts or not path.resolve().is_relative_to(root):
            raise ValueError(f'Source path is outside the project: {name}')
        # Git's cached list includes deletions until staged. Inventory the
        # working tree; check mode still detects a stale manifest after deletion.
        if not path.exists() and not path.is_symlink():
            continue
        if not path.is_file() or path.is_symlink():
            raise ValueError(f'Missing or unsupported source: {name}')
        if '.local' in Path(name).parts:
            raise ValueError(f'Local tooling in source list: {name}')
        if any(part in {'.git', '.codex-runs', 'managed_components', '__pycache__', '.gateway', 'node_modules'}
               or part.startswith(('build', '.venv', 'cmake-build-')) for part in Path(name).parts[:-1]):
            raise ValueError(f'Generated data in source list: {name}')
        if path.name in {'dependencies.lock', 'sdkconfig', 'sdkconfig.old'} or path.name.startswith('.env'):
            raise ValueError(f'Local configuration in source list: {name}')
        data = path.read_bytes()
        files[name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    return {'schema': 1, 'project': PROJECT_SLUG, 'files': files}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    try:
        value = inventory()
    except ValueError as error:
        parser.exit(1, str(error) + '\n')
    if args.write:
        encoded = json.dumps(value, indent=2) + '\n'
        if not MANIFEST.exists() or MANIFEST.read_text() != encoded:
            MANIFEST.write_text(encoded)
    elif not MANIFEST.exists() or json.loads(MANIFEST.read_text()) != value:
        parser.exit(1, 'Source manifest is stale; run python3 tools/package_manifest.py --write\n')
    print(f'PASS source manifest: {len(value["files"])} files, {sum(item["bytes"] for item in value["files"].values())} bytes')

#!/usr/bin/env python3
"""Incrementally synchronize sources without invalidating unchanged build inputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
from factory_paths import vibe_root

SOURCE = Path(__file__).resolve().parents[1]
IGNORED = {'.git', '.local', 'docs', 'app', 'website', 'build', 'build-sim', 'managed_components',
           '__pycache__', '.codex-runs', '.gateway', '.venv', '.pytest_cache',
           '.ruff_cache', '.mypy_cache', '.cache', 'CMakeFiles', 'node_modules'}
IGNORED_FILES = {'dependencies.lock', 'sdkconfig', 'sdkconfig.old', 'sdkconfig.backup',
                 'sdkconfig.local.defaults', 'compile_commands.json', 'PACKAGE_MANIFEST.json',
                 'CMakeCache.txt', '.ninja_deps', '.ninja_log', '.DS_Store'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def synchronize(source, target, manifest, check=False):
    prior = json.loads(manifest.read_text()) if manifest.exists() else {}
    previous = {item['path']: item['sha256'] for item in prior.get('files', [])}
    records, changed, removed = [], [], []
    unchanged = 0
    paths = []
    for directory, folders, files in os.walk(source):
        folders[:] = [name for name in folders if name not in IGNORED and not name.startswith(('build-', 'build_', 'cmake-build-', '.venv'))]
        paths.extend(Path(directory) / name for name in files)
    for path in sorted(paths):
        relative = path.relative_to(source)
        if any(p in IGNORED or p.startswith(('build-', 'build_', 'cmake-build-', '.venv')) for p in relative.parts):
            continue
        if path.name in IGNORED_FILES or path.name.startswith('.env') or path.suffix in {'.log', '.tmp', '.key', '.pem'}:
            continue
        if path.is_symlink():
            raise RuntimeError(f'Source symlinks are unsupported: {relative}')
        if not path.is_file() or path.suffix == '.pyc':
            continue
        name = relative.as_posix()
        sha = digest(path)
        records.append({'path': name, 'sha256': sha})
        destination = target / relative
        if destination.is_symlink():
            raise RuntimeError(f'Refusing to overwrite a target symlink: {name}')
        destination_hash = digest(destination) if destination.is_file() else None
        if destination_hash == sha:
            unchanged += 1
            continue
        if destination.exists() and (destination_hash is None or destination_hash != previous.get(name)):
            raise RuntimeError(f'Work copy has local changes or an unmanaged path: {name}')
        changed.append((path, destination, sha))
    current = {item['path'] for item in records}
    for name, sha in previous.items():
        relative = PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise RuntimeError('Invalid path in previous source manifest')
        destination = target / relative
        if name not in current and destination.exists():
            if destination.is_symlink() or not destination.is_file() or digest(destination) != sha:
                raise RuntimeError(f'Removed source has local target changes: {name}')
            removed.append(destination)
    if not check:
        for path, destination, sha in changed:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
            shutil.copymode(path, destination)
            if digest(destination) != sha:
                raise RuntimeError(f'Changed source or copy verification failed: {path}')
        for path in removed:
            path.unlink()
        value = json.dumps({'canonical': str(source), 'generated': str(target), 'files': records}, indent=2) + '\n'
        if not manifest.exists() or manifest.read_text() != value:
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(value)
    return {'changed': len(changed), 'unchanged': unchanged, 'removed': len(removed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Check parity without writing files')
    parser.add_argument('--target', type=Path, help='Generated work copy (default: ESP_MOSAICO_VIBE/projects/hello_mosaico)')
    args = parser.parse_args()
    target = (args.target or vibe_root() / 'projects/hello_mosaico').expanduser().resolve()
    if target == SOURCE or target.is_relative_to(SOURCE) or SOURCE.is_relative_to(target):
        parser.error('The generated work copy must be separate from the source tree')
    result = synchronize(SOURCE, target, target / '.codex-runs/factory-source-manifest.json', args.check)
    print(('CHECK' if args.check else 'SYNC') + ': ' + ', '.join(f'{k}={v}' for k, v in result.items()))
    return int(args.check and bool(result['changed'] or result['removed']))


if __name__ == '__main__':
    raise SystemExit(main())

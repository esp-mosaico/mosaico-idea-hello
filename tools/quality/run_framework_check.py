#!/usr/bin/env python3
"""Run optional framework checks against this application's Git root."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from factory_paths import utils_root


if __name__ == '__main__':
    checker = utils_root() / 'mosaico-tools/tools/quality/check_project.py'
    raise SystemExit(subprocess.call([sys.executable, str(checker), *sys.argv[1:]], cwd=ROOT))

#!/usr/bin/env python3
"""Compatibility entry point; implementation travels with the reusable component."""
from pathlib import Path
import runpy

globals().update(runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "components/mosaico_interact_input/tools/patch_interact_input.py"),
    run_name="__main__" if __name__ == "__main__" else __name__))

"""Resolve external development inputs without depending on a checkout location."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def vibe_root():
    explicit = os.environ.get('ESP_MOSAICO_VIBE')
    candidates = [Path(explicit)] if explicit else [
        ROOT.parents[1],
        ROOT.parents[1] / 'src/esp-mosaico-vibe',
        ROOT.parent / 'esp-mosaico-vibe',
    ]
    for path in candidates:
        path = path.expanduser().resolve()
        if (path / 'submodule/esp-mosaico-utils/mosaico-tools/cmake/gsp_compiler.cmake').is_file():
            return path
    raise RuntimeError('Set ESP_MOSAICO_VIBE to the pinned framework checkout; see docs/build.md')


def utils_root():
    explicit = os.environ.get('MOSAICO_UTILS_ROOT')
    return Path(explicit).expanduser().resolve() if explicit else vibe_root() / 'submodule/esp-mosaico-utils'


def vibe_mode_root():
    explicit = os.environ.get('MOSAICO_VIBE_MODE_ROOT')
    if explicit:
        path = Path(explicit).expanduser().resolve()
    else:
        utils = utils_root()
        candidates = [
            utils,
            vibe_root().parent / 'esp-mosaico-vibe-mode',
            ROOT.parents[1] / 'src/esp-mosaico-vibe-mode',
            ROOT.parent / 'esp-mosaico-vibe-mode',
        ]
        path = next(
            (p.expanduser().resolve() for p in candidates
             if (p.expanduser().resolve() / 'vibe-mode/components/app_ideas/src/ideas_store.c').is_file()),
            utils,
        )
    if not (path / 'vibe-mode/components/app_ideas/src/ideas_store.c').is_file():
        raise RuntimeError('Set MOSAICO_VIBE_MODE_ROOT to the pinned esp-mosaico-vibe-mode checkout; see docs/build.md')
    return path


def bsp_root(vibe=None):
    explicit = os.environ.get('MOSAICO_BSP_ROOT')
    path = Path(explicit) if explicit else (vibe or vibe_root()) / 'submodule/esp-mosaico-bsp'
    path = path.expanduser().resolve()
    if not (path / 'components/espressif__spi_nand_flash/include/mosaico_nand_extension.h').is_file():
        raise RuntimeError('Set MOSAICO_BSP_ROOT to the pinned BSP with its Mosaico NAND driver; see docs/build.md')
    return path


def managed_components():
    explicit = os.environ.get('FACTORY_MANAGED_COMPONENTS')
    if explicit:
        path = Path(explicit).expanduser().resolve()
    elif (ROOT / 'managed_components').is_dir():
        path = ROOT / 'managed_components'
    else:
        projects = vibe_root() / 'projects'
        path = projects / 'hello_mosaico/managed_components'
        if not path.is_dir():
            path = projects / 'mosaico_factory_test/managed_components'
    if not path.is_dir():
        raise RuntimeError('Resolve IDF dependencies first, or set FACTORY_MANAGED_COMPONENTS')
    return path

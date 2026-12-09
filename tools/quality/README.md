# Code quality checks

The repository pins AStyle and Ruff in [`.pre-commit-config.yaml`](../../.pre-commit-config.yaml). Run the hooks from the Hello Mosaico Git root. Use a Python virtual environment for the hook tools.

```sh
python -m pip install -r tools/quality/requirements.txt
pre-commit install
```

The artifact and component hooks use the Utils checker. Set `ESP_MOSAICO_VIBE` to the pinned workspace with its public Utils submodule initialized. To use that Utils checkout directly for the hooks, pass its path as `MOSAICO_UTILS_ROOT` for the check command. The firmware build uses the separate pinned source checkout described in the [build guide](../../docs/build.md#required-checkouts).

```sh
MOSAICO_UTILS_ROOT=/absolute/path/to/esp-mosaico-utils pre-commit run --files README.md README_CN.md
```

Select the files you changed. The formatter hooks can edit those files. If a hook changes a tracked source, regenerate `PACKAGE_MANIFEST.json` after reviewing the diff.

The component hook validates both the `app_*` application components and the reusable `mosaico_*` components as ESP-IDF components. For generated assets, run `pre-commit run --hook-stage manual mosaico-generated` in the same setup to check the native scene and the IDEA presentation inputs.

C/C++ static analysis uses a compilation database from a matching firmware build. Point it at an existing compatible build with `--compile-commands` when using the framework checker directly. Use the [contribution guide](../../CONTRIBUTING.md#verify-the-change) to choose the appropriate build and behavioral checks.

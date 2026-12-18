# Build and install Hello Mosaico

The source repository is [esp-mosaico/mosaico-idea-hello](https://github.com/esp-mosaico/mosaico-idea-hello). ESP-IDF and the Vibe workspace use `hello_mosaico`. The firmware build produces `hello_mosaico.elf`, `hello_mosaico.bin`, and `ui_apps.bin`. The update target produces `hello_mosaico-system-update.irisfw`.

## Required checkouts

Use Python 3.10 or later and the ESP-IDF toolchain for **ESP32-S31**. The exact revisions, registry component checksums, and prerequisite patch hashes are in [dependency-versions.json](../tools/dependency-versions.json).

| Environment variable | Checkout |
| --- | --- |
| `IDF_PATH` | [ESP-IDF](https://github.com/espressif/esp-idf) at `2b10d1278a547f5dc92efbe516144b4ae85f80cb` with the camera and SPI SCT patch below |
| `ESP_MOSAICO_VIBE` | [ESP-Mosaico Vibe workspace](https://github.com/esp-mosaico/esp-mosaico-vibe) at `9c647e224a7afd3c61de50a2c947eb2331ea1395` |
| `MOSAICO_BSP_ROOT` | [ESP-Mosaico BSP](https://github.com/esp-mosaico/esp-mosaico-bsp) at `92216013548b15d39ee760a7fe7cd3d86a55f2f3` |
| `MOSAICO_UTILS_ROOT` | ESP-Mosaico Utils at `6dd96954673960832a04c0d0b315a72cff4a69e6`, including `mosaico-tools/` and `ESP-Iris/` |
| `MOSAICO_VIBE_MODE_ROOT` | Vibe Mode source at `4e09cedbc2a650a4ab81b7cb2eaad1c3fb2af5fd`, including `vibe-mode/components/app_ideas/` |

The pinned Vibe Mode source provides the Recovery adapter, Iris and IDEA save implementation. Building the IDEA requires access to this checkout. The browser preview and public CI checks run without it.

From the Hello Mosaico root, apply the prerequisite patch once in a dedicated, clean checkout of the pinned SDK. An already prepared checkout can go straight to dependency verification.

```sh
git -C "$IDF_PATH" apply --check "$PWD/tools/patches/esp-idf-2b10-camera-sct.patch"
git -C "$IDF_PATH" apply "$PWD/tools/patches/esp-idf-2b10-camera-sct.patch"
```

## Build firmware

Set the paths above to absolute checkout paths and initialize the Vibe workspace's Utils and BSP submodules (or let `MOSAICO_UTILS_ROOT` and `MOSAICO_BSP_ROOT` resolve from `ESP_MOSAICO_VIBE`). Run from this repository:

```sh
. "$IDF_PATH/export.sh"
python -B tools/check_dependencies.py
idf.py --preview -B build build
python -B tools/check_dependencies.py --lock dependencies.lock
```

Reuse the build directory and resolved components for incremental builds. Configuration defaults are in `sdkconfig.defaults` and `sdkconfig.application.defaults`. A reused `build/sdkconfig` can override them. Check that it targets ESP32-S31, uses `CONFIG_BOOTLOADER_LOG_LEVEL_NONE=y`, sets `CONFIG_ESP_IRIS_MAX_RPC_HANDLERS=14` (required for the USB NAND RPC), and leaves `CONFIG_APP_PROJECT_VER_FROM_CONFIG` disabled. When changing checkout paths, rerun `idf.py --preview -B build update-dependencies`.

The build places verified driver backports in the build directory. See [component integration](components.md) for the hardware and lifecycle requirements. The application uses SPI2 for the 40 MHz QSPI LCD with direct PSRAM DMA, and SPI3 for 40 MHz NAND. The checked-in UI and IDEA assets are validated during the build. Set `-DFACTORY_ENFORCE_SIZE_BUDGET=ON` to check image size budgets.

Use a freshly built ELF and update bundle after the project rename. Existing build directories can still contain files under the old name. The default on-device project identity stays stable across clones so Recovery can recognize IDEA copies previously saved by this application.

## Build the IDEA bundle

```sh
idf.py --preview -B build -DESP_IRIS_PYTHON="$(command -v python)" system-update-bundle
```

The System Update bundle carries the application, the UI resources, and the standard ESP-Mosaico partition table. Both `idf.py flash` and `idf.py merge-bin` depend on `gsp-ui-apps-image` so `ui_apps.bin` is generated and included automatically. This repository's `partitions.csv` matches the template pinned by ESP-Mosaico Vibe byte for byte. It places `main_app` at `0x210000` with a size of `0xcf0000` and `ui_apps` at `0xf00000` with a size of `0x100000`. Installing on a device with this layout preserves the space available to other IDEAs. [Pinned ESP-Mosaico Vibe Hello World template](https://github.com/esp-mosaico/esp-mosaico-utils/blob/be151ae047014e79a9c7ae0092dd203844499003/mosaico-tools/templates/hello_world/partitions.csv)

The update target requires a Python environment that can run the Iris CLI. If the ESP-IDF environment lacks those dependencies, install the pinned requirements from `$MOSAICO_UTILS_ROOT/ESP-Iris/components/esp_iris/tools/requirements.lock` in a separate environment and use its interpreter for `ESP_IRIS_PYTHON`.

## Install a System Update

Use a device with compatible Vibe Mode and a USB data cable. Run these commands from the Hello Mosaico repository after building the update bundle. Set `DEVICE_ID` to the live ID of your test device from `iris list` before sending the update.

```sh
python "$ESP_MOSAICO_VIBE/mosaico.py" --workspace "$ESP_MOSAICO_VIBE" iris list
```

```sh
: "${DEVICE_ID:?Set DEVICE_ID to the verified ID from iris list}"
python "$ESP_MOSAICO_VIBE/mosaico.py" --workspace "$ESP_MOSAICO_VIBE" iris system-update \
  --project "$PWD" --device-id "$DEVICE_ID" --skip-build
python "$ESP_MOSAICO_VIBE/mosaico.py" --workspace "$ESP_MOSAICO_VIBE" iris logs \
  --project "$PWD" --device-id "$DEVICE_ID" --timeout 20
```

After the update, confirm the language picker or home screen appears. The application logs `Hello Mosaico UI ready` when the controller is running. For a device that needs base firmware first, see the [Vibe workspace update methods](https://github.com/esp-mosaico/esp-mosaico-vibe/blob/9c647e224a7afd3c61de50a2c947eb2331ea1395/docs/mosaico-cli.md#select-an-update-method).

## Vibe workspace and Ideas listing

The repository is the editable source. When Vibe workspace tooling needs a managed project, run:

```sh
python3 -B tools/sync_factory_workcopy.py
python3 -B tools/sync_factory_workcopy.py --check
```

The default destination is `$ESP_MOSAICO_VIBE/projects/hello_mosaico`. Use `--target` for a different work copy. Sync skips caches, docs, and the web preview. It checks for conflicting edits before copying or removing files.

The published download is available in the [IDEA Center](https://mosaico.ai/en/software/TzQdDX46DmsB). The repository stores the listing configuration in [mosaico-ideas.json](../mosaico-ideas.json). Pass the exact verified update bundle with `--bundle` when the selected build directory differs from the default in that file.

```sh
python "$ESP_MOSAICO_VIBE/mosaico.py" --workspace "$ESP_MOSAICO_VIBE" project package \
  --project "$PWD" --bundle "$PWD/build/hello_mosaico-system-update.irisfw" \
  --output "$PWD/build/hello-mosaico.zip"
python "$ESP_MOSAICO_VIBE/mosaico.py" --workspace "$ESP_MOSAICO_VIBE" project validate \
  "$PWD/build/hello-mosaico.zip"
```

## Check changes

Run the public CI checks with Python 3.10 or later, Clang, CMake, Git and OpenSSL development headers. These tools are available on the [GitHub-hosted Ubuntu 24.04 image](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md).

```sh
python3 -B tools/package_manifest.py
python3 -B tools/generate_idea_presentation.py --check
CC=clang CXX=clang++ python3 -B tools/check.py ci
```

For code changes, select the checks for the affected files or behavior using the [contribution guide](../CONTRIBUTING.md#verify-the-change). Tests that compile SDK or registry code use `IDF_PATH` and `FACTORY_MANAGED_COMPONENTS` when set.

For the native simulator, use a Python environment with [esp-gsp-tools](https://pypi.org/project/esp-gsp-tools/) and obtain the `espressif/esp-gsp` 1.12.1 component. The project pins compiler 0.13.0 and runtime 1.12.1. With the component resolved under `managed_components/`, run:

```sh
python -B tools/verify_factory_ui.py --project . --scenario smoke --build
```

## Regenerate UI assets

| Change | Generator |
| --- | --- |
| Native UI layout or strings | `tools/generate_factory_scene.py` and `components/app_factory/ui/locales/strings.json` |
| Captured UI images and fonts | `tools/generate_factory_assets.py` |
| Home module state backgrounds | `tools/generate_factory_assets.py --module-states-only` |
| IDEA icon | `tools/generate_hello_mosaico_icons.py` |
| Device title, description or icon | `mosaico-ideas.json` and `tools/generate_idea_presentation.py` |

Full UI asset regeneration requires Pillow, fontTools, zxing-cpp, Node.js with Playwright and Chromium, and the Noto TTC faces recorded in the font manifest. The image and font interpreters can be selected with `FACTORY_IMAGE_PYTHON` and `FACTORY_FONT_PYTHON`. Use `--font-only` for font updates. For hardware-specific behavior and optional quality hooks, see [Components](components.md) and [Quality checks](../tools/quality/README.md).

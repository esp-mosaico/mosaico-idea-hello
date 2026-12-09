# Contributing to Hello Mosaico

Open a GitHub pull request for one focused change. Explain the behavior you changed, why it changed, and how you verified it. Use English commit messages. For a bug fix, include the setup and steps that showed the failure. For a new device feature, document the required hardware and how the user can tell it is working.

## Code and documentation

- Follow the [ESP-IDF style guide](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/contribute/style-guide.html). Use four spaces, LF line endings, and component prefixes on public C symbols. Keep file-local symbols `static`. Keep headers self-contained and usable from C++.
- Use native ESP-IDF APIs and return errors the caller can handle. For driver changes, review initialization, failure cleanup, shutdown, and concurrent access. Document who owns peripherals, buffers, and handles when adding or changing public APIs.
- Use clear English comments. Describe parameters, results, units, and caller obligations with Doxygen in public headers. Keep the English and Chinese READMEs aligned when updating user-facing information. See the [ESP-IDF documentation guide](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/contribute/documenting-code.html).
- Reuse the project's existing Python helpers and support Python 3.10 or newer. Keep generated code and assets in sync with their authored inputs. See [the asset generators](docs/build.md#regenerate-ui-assets).
- Preserve existing copyright and SPDX notices. For original or imported material, verify the owner, license, and redistribution rights before adding notices. See [NOTICE](NOTICE.md) and the [ESP-IDF copyright guide](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/contribute/copyright-guide.html).

## Verify the change

Install the repository's [pre-commit tools](tools/quality/README.md) in a Python environment and run the hooks on the changed files. The framework hooks can use the public Utils submodule of the pinned Vibe workspace.

```sh
pre-commit run --files path/to/changed-file
python3 -B tools/check.py --files path/to/changed-file
python3 -B tools/package_manifest.py --write
python3 -B tools/package_manifest.py
```

The filename above is a placeholder. Use `tools/check.py --list` to find named checks and `--test` to select a behavior. For changes to fault handling or a backport, include the relevant negative controls with `--controls`.

[GitHub Actions](.github/workflows/ci.yml) verifies the source inventory and generated IDEA assets, then runs `tools/check.py ci` with negative controls on pushes and pull requests. See [Check changes](docs/build.md#check-changes) to reproduce the job locally. Run firmware builds and device checks in the pinned ESP32-S31 environment.

| Change | Evidence to include |
| --- | --- |
| README or other documentation | Open the rendered pages, follow the language and local links, and verify any commands or paths you changed. |
| Shared component or public API | Run the affected host checks and the `component_reuse` check where applicable. Build with the pinned ESP32-S31 toolchain if you changed firmware code. |
| Native UI or asset | Verify the affected screen in the [native simulator](docs/build.md#check-changes). For changed hardware interactions, verify the expected behavior on the device. |
| Hardware, startup, or firmware layout | Use the [build guide](docs/build.md) and record build and device results separately. Follow the [device acceptance steps](docs/verification.md#device-acceptance) for a release candidate. |

Report which checks ran and any checks still pending. Include the board, modules, SDK revision, and relevant error messages in device reports. Keep local credentials, logs with device identifiers, and build outputs out of the change.

Changes intended for ESP-IDF itself follow the [upstream contribution process](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/contribute/index.html), including the contributor agreement when prompted by the upstream pull request.

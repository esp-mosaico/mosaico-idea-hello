# Hello Mosaico

* [中文版](./README_CN.md)

| Supported board | Chip target |
| --- | --- |
| ESP-Mosaico | `esp32s31` |

Hello Mosaico is a starter IDEA for [ESP-Mosaico](https://github.com/esp-mosaico). Explore the display, motion sensors, microphone, and speaker, then connect modules to try the camera and more inputs.

<img src="website/images/01-home-en.png" width="240" alt="Hello Mosaico home screen"> <img src="website/images/02-interaction-en.png" width="240" alt="Interaction screen with LEDs and sensor readings">

## Run on ESP-Mosaico

Select **Download IDEA** to get the published package. [Hello Mosaico in the IDEA Center](https://mosaico.ai/en/software/TzQdDX46DmsB)

Use a USB data cable to install from source or collect logs. [Build and installation guide](docs/build.md#install-a-system-update)

| Optional module | Connector | What to try |
| --- | --- | --- |
| Camera | Left | Live preview, motion detection, and color detection |
| Interaction | Right | Touch, keys, LEDs, ambient light, presence sensing, and infrared transmission |

Select a language if prompted at boot. The home screen shows **Camera** and **Interaction**. A successful startup logs `Hello Mosaico UI ready`. Press **AI** to return home or turn off the display from home. Press **BOOT** to open settings.

## Try it in a browser

From the repository root, start a static server and open the preview in your browser. The preview uses simulated hardware inputs.

```sh
python3 -m http.server 8080 --bind 127.0.0.1
```

[Open the browser preview](http://127.0.0.1:8080/app/?lang=en)

## Develop

- [Build and install the IDEA](docs/build.md) · The `hello_mosaico` project targets ESP32-S31 and uses the pinned Vibe Mode source.
- [Components and reuse](docs/components.md) · Public headers, dependencies, and resource ownership.
- [Contributing](CONTRIBUTING.md) · Code style, pull requests, and checks.
- [Verification](docs/verification.md) · Hardware checks and release status.
- [Changelog](CHANGELOG.md) · [0.1.6 release notes](docs/releases/0.1.6.md)
- [Device guide (Chinese)](website/readme.md)

## Troubleshooting

- If a module is not detected, check its connector in the table above and open **Help** on the device.
- If the device powers on but the workspace cannot see it, try a USB data cable and run `python mosaico.py iris list` from the Vibe workspace.
- If CMake cannot find `MOSAICO_UTILS_ROOT`, verify the checkout and revision in the [build guide](docs/build.md#required-checkouts).

## License

See [Apache License 2.0](LICENSE) for source carrying that license and [NOTICE](NOTICE.md) for included materials and their attributions.

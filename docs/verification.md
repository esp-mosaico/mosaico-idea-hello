# Verification

## Release status

Hello Mosaico 0.1.4 is a release candidate for boards running compatible Vibe Mode. Results apply to the exact tested application, partition table and UI resource image.

Hello Mosaico builds with the pinned ESP32-S31 toolchain and Vibe Mode source. The IDEA bundle, size budgets, and standalone source archive passed offline checks. Public CI runs 34 host check groups with negative controls on Ubuntu 24.04, including an exact match against the partition table pinned by ESP-Mosaico Vibe.

## Device smoke test

On 2026-12-09, one ESP-Mosaico updated from Stick Wall 0.22.0 to Hello Mosaico 0.1.4 via Vibe Mode and displayed the Home screen. The Hello Mosaico update used the partition table already on the device, which matched the pinned ESP-Mosaico Vibe Hello World template.

- A fresh Gateway opened the USB serial link after the first Gateway released its ports. The device reported the same Boot ID.
- A software restart produced a new Boot ID and a new USB session in macOS. The device reconnected and displayed Home again.
- A second System Update restored Stick Wall. The original firmware, bootloader, and partition-table hashes matched the pre-installation readings. The device reported zero crashes throughout the test.

| Verified artifact | SHA-256 |
| --- | --- |
| Application ELF | `6c3c63e8faba78cf5a78b30b771e2181a2be3bc5d87ed72e0fcbd2f715443ac1` |
| Installed partition-table sector | `3c26b245870110b955f490e07fe047309b44b098c5adce18a449b1010bb2fd12` |
| UI resource image | `97c164d817f4f839a06d47b82f19923d5d0f427c15a8ff579558ea67de0343f7` |

## Update and reconnect findings

Vibe Mode 0.4.1 wrote and verified a 6,384,640-byte application and its expanded partition table, then returned `ESP_ERR_OTA_VALIDATE_FAILED` at boot selection. The image validator still used the running Recovery session's 2,031,616-byte application partition. Restarting Recovery after the readback checks let the board boot the restored application from the expanded layout. A separate run kept the existing layout and verified System Update in both directions with the same Hello Mosaico ELF.

During the first restore attempt, macOS continued to enumerate the device. Iris identity negotiation timed out and one subsequent exclusive serial open returned `EAGAIN`. Reconnecting USB also power-cycled the test board and restored the Iris session. Each application passed three connection checks, including two after the preceding Gateway had released the port. A project Gateway switch after a screen capture also passed. The first negotiation timeout was intermittent and its trigger remains unconfirmed.

## Previous hardware results

An earlier compact-layout candidate passed Home, Help, language selection, Camera, Interaction, and Community navigation using injected pointer input. Chinese and English selections persisted across their respective restarts. Both community QR codes decoded to the source payloads. The camera and interaction modules were detached during that run.

| Candidate | Observed result |
| --- | --- |
| Compact-layout candidate with Vibe Mode 0.4.1, 2026-11-23 | Offline image checks passed. The application had shown an intermittent loss of right-side input readiness during earlier sampling. |
| Compact-layout candidate with development Vibe Mode, 2026-11-20 | First application boot, camera and interaction navigation, IDEA save and reuse, and 12 normal or low-power restarts passed. The long-run input check stopped when the right-side input became unready. |
| BSP `5674ab1` with the older UI layout, 2026-11-19 | Save and reuse both triggered language selection after restart. Other display and audio preferences persisted. The language-reset candidate accumulated 30.72 minutes of observation across several sampling windows. |
| Frozen 0.1.4 candidate with BSP `5f88b91`, 2026-11-16 | Host checks, independent component builds, automated device navigation and 12 software restarts passed. The device completed 30.21 minutes of observation. A separate candidate with a replacement camera passed ten physical flips. |

Repeated long-read CRC failures could invalidate the right-side module descriptor and restart touch calibration. The application now retries with individually addressed short reads and verifies the complete descriptor and CRC before accepting it. Sustained errors still lead to normal module recovery. Verify stable input readiness again on the release candidate.

A previous camera module stopped producing PCLK, VSYNC and HREF transitions even with a dedicated capture program. A replacement module passed the same flip test. The failed module's precise fault and the earlier GSP crash's root cause remain unresolved.

## Device acceptance

Record the ELF SHA-256, partition-table SHA-256 and `ui_apps.bin` SHA-256 with results.

- Boot normally and select a language. Verify it persists across restart. Save and reopen the current IDEA, then confirm that the next boot presents the language picker.
- Connect the camera on the left. Check preview and motion detection, flip the lens repeatedly and confirm the front-facing mirror, orientation indicator and continuing frames.
- Connect the interaction module on the right. Verify press, hold, release, the corresponding LEDs and reinsert the module three times. Verify automatic routing from home and that settings, help and recording keep their current page.
- Test AI and BOOT, USB and battery wake, speaker playback, recording, and the file browser. Scan the group QR codes from the device display in both languages.

For source and simulator checks see [Build and install](build.md). The [release notes](releases/0.1.4.md) summarize the feature changes.

## Public repository

Public CI runs the IDEA host checks. Building the installable IDEA also requires the pinned Vibe Mode application dependency described in the [build guide](build.md). See [NOTICE](../NOTICE.md) for the project and third-party attributions.

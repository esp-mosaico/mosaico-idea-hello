# Verification

## Release status

Hello Mosaico 0.1.7 is the current release candidate for boards running compatible Vibe Mode (`>= 0.3.0`). Results apply to the exact tested application, partition table and UI resource image.

Hello Mosaico builds with the pinned ESP32-S31 toolchain and Vibe Mode source. The IDEA bundle, size budgets, and standalone source archive passed offline checks. Public CI runs 36 host check groups with negative controls on Ubuntu 24.04, including an exact match against the partition table pinned by ESP-Mosaico Vibe.

## Device smoke test

### 2026-12-17 (0.1.7, esp-mosaico-vibe upgrade and CO5300 DMA staging fix)

On 2026-12-17, one ESP-Mosaico (no optional side modules attached, USB-powered) updated to Hello Mosaico 0.1.7 (`esp-mosaico-vibe` `9c647e2`, `esp-mosaico-utils` `6dd9695`, `esp-mosaico-bsp` `9221601`, `MOSAICO_VIBE_MODE_ROOT` `4e09cedb`, `esp-gsp` `1.12.1`, `gspc` `0.13.0`, `esp_display_present` `1.2.4`, `esp_codec_dev` `2.0.0-rc1`) via `iris system-update` (28.9 s device operation, 2,477,120 bytes written across `0x8000`, `0x210000`, and `0xf00000`) with the standard Vibe Hello World partition table and passed target health validation (`first_ui=949 ms`, `services=1160 ms`, `crash_count=0`, `invalid_frames=0`). `tools/check_dependencies.py --lock dependencies.lock`, `tools/check_firmware_size.py --build-dir build` (`application=1665.2/1792 KiB`, `ui=749.9/832 KiB`), all 56/56 host checks (`tools/check.py ci --controls` plus directed controls, including `display_power` after adding `patch_display_dma.py`), and native `esp-gsp` `1.12.1` simulator scenarios (`smoke`, `camera-vision`, `interact-input`, `settings`, `audio`) passed.

- **CO5300 panel fix (`patch_display_dma.py`):** The initial 0.1.7 candidate with upstream BSP `psram_dma_direct = true` produced irregular `<= 8`-line magenta/green horizontal bands and row shifts on the physical CO5300 panel while pre-presenter Iris framebuffer captures (`home`, `help`, `settings`, `audio`, `interact`) remained spotless (matching RGB565 byte-parity shift from direct PSRAM QSPI DMA underflow under ESP32-S31 DFS 40–320 MHz, where `spi_master` holds `ESP_PM_APB_FREQ_MAX` rather than `ESP_PM_CPU_FREQ_MAX`). Restoring `io_config.flags.psram_dma_direct = false` in a hash-pinned build-private copy of `onboard/display.c` completely eliminated the banding (visually confirmed on the physical panel; `free_internal=113,527–119,799 B`, `min_free_internal=79,492–81,716 B`, `free_spiram=12,936,780–12,941,012 B`, `task_stack_free_min_bytes=1,060–1,064 B`).
- **AOD, logs, and NAND restart regression:** Across 333 s of runtime on the final 0.1.7 build, boot and runtime logs showed zero `E (` lines, `NAND VFS mount: write=1 result=0x0`, and clean CO5300 Idle/AOD transition (`80% → 20%`, `present_te` rescheduled to `lead/start` `Tf=33538 µs`, `Ttx=26549 µs`). Immediately after listing `/nand` over USB (HTTP 200), `iris restart` completed cleanly in 9.47 s with a new Boot ID, `app_version=0.1.7`, exact ELF SHA-256 match, `crash_count=0`, and `invalid_frames=0`.
- **Audio (`esp_codec_dev 2.0.0-rc1`):** On the immediately preceding 0.1.7 build (differing only in `psram_dma_direct`), speaker tone playback, microphone recording (`recorded=1`), and recording playback all completed via RPC `0x4641/1` with `audio_error=0` and `audio_progress=100` (with `ADEV_CODEC: Opened Output/Input codec device` and zero `E (` lines).
- **Host-side note:** One transient macOS `HELLO` handshake timeout occurred while pre-claiming the second USB CDC interface prior to the final `iris system-update`; `iris system-update` then completed cleanly.
- **Not re-run on this build:** Camera module (and physical front↔rear flip), interaction module, re-running audio on the post-patch `psram_dma_direct = false` build, blank-NAND formatting, offline IDEA save, USB NAND file upload/delete, and battery light-sleep checks.

| Verified artifact | SHA-256 |
| --- | --- |
| Application ELF (`hello_mosaico.elf`) | `5f3002d8521698a48c4a8f25fbc5760eb293feb5b477f1fe6eda79412faf0b55` |
| Application binary (`hello_mosaico.bin`, 1,705,136 B) | `44ef4897305751022784f66546296781f9128c74388ed2fe0f191efb20d94898` |
| Installed partition-table sector (4,096 B) | `3c26b245870110b955f490e07fe047309b44b098c5adce18a449b1010bb2fd12` |
| UI resource image (`ui_apps.bin`, 767,888 B) | `8d5c0d2c1884d3415787c5e334b911f51458c5d14707b53e2251beb084351858` |
| System Update bundle (`hello_mosaico-system-update.irisfw`, 1,388,434 B) | `e21489f98cb7fdf3ef93f449a544e302a773de19cd04158f20da874c62cd884e` |

### 2026-12-16 (0.1.6, camera-facing compensation update)

On 2026-12-16, one ESP-Mosaico (camera module attached on the left slot, USB-powered) updated from the prior 0.1.6 candidate via `iris system-update` (20.9 s device operation, 2,250,960 bytes written across `0x8000`, `0x210000`, and `0xf00000`) with the standard Vibe Hello World partition table and passed target health validation (`first_ui=1207 ms`, `services=1418 ms`, `crash_count=0`, `invalid_frames=0`). Host `tools/check.py ci --controls` (36 checks), directed controls (`camera_orientation`, `magnetic_lifecycle`, `activity_watch`, `camera_view`, `diagnostics`, `activity`), and `tools/check_firmware_size.py --build-dir build` (`application=1399.0/1536 KiB`, `ui=795.2/832 KiB`) passed; `components/app_factory/host/factory_backend_host.c` compiled cleanly on host with `-std=c11 -Wall -Wextra -Werror -O2`.

- `device-status` reported `app_version=0.1.6` and matched the exact built ELF SHA-256 (`free_internal=120,975 B`, `min_free_internal=82,684 B`, `free_spiram=13,206,644 B`, `task_stack_free_min_bytes=1,652 B`).
- Boot logs recorded `Camera facing: front (med=615 s0z=83 s1z=583 s0ok=1)` 80 ms after `BMM150[1]` initialized (`3255 ms` → `3335 ms`), with zero `E (` lines across the new boot.
- Under left-sensor Y-axis saturation (`0x4641/6` reporting `valid=1`, `axes=47`, `error=[0, 264]`, `ut=[[-233, 162, 81], [-885, -32768, 587]]` on Home and `s0z=61..64`, `s1z=573..576` while streaming), RPC `0x4641/1` steadily reported `activity.facing=1` across Home and across a `Home → Camera` transition (170 ms claim-to-stream, `camera_frames` `0 → 128`, up to `15.1` rendered fps, zero `unknown` drop logged).
- Two transient macOS `HELLO` handshake timeouts occurred while pre-claiming the second USB CDC interface prior to the update; `iris system-update` then completed cleanly.
- Not re-run on this build: physical rear↔front flips after flashing (the elevated right-sensor stray-field readings captured on the prior candidate are regression-tested in `test_camera_orientation.py`), blank-NAND formatting, offline IDEA save, USB NAND file operations, interaction module, and English Settings-page / battery light-sleep checks.

| Verified artifact | SHA-256 |
| --- | --- |
| Application ELF (`hello_mosaico.elf`) | `b2d4ce9f8f38e1df33c4cad448b9d49c50b0e44328fa28bc34e97ccd62c18c52` |
| Application binary (`hello_mosaico.bin`, 1,432,576 B) | `6c6e6f5a241ff51f17d1217c0cb775c3b9daf9cda4e1888f190d7ed8217e5c9c` |
| Installed partition-table sector (4,096 B) | `3c26b245870110b955f490e07fe047309b44b098c5adce18a449b1010bb2fd12` |
| UI resource image (`ui_apps.bin`, 814,288 B) | `135df396b22577825fd8bfda8a2769402fbfac27ec0f9faa694fafccee82a376` |
| System Update bundle (`hello_mosaico-system-update.irisfw`, 1,220,517 B) | `68e0df33091fdae9515476aacbb8d65bcb2242736a80f187fb1addae1b9a08de` |

### 2026-12-16 (0.1.6, camera-facing update)

On 2026-12-16, one ESP-Mosaico (camera module attached on the left slot, USB-powered) updated from the earlier 0.1.6 candidate via `iris system-update` (21.1 s device operation, 2,250,960 bytes written across `0x8000`, `0x210000`, and `0xf00000`) with the standard Vibe Hello World partition table and passed target health validation (`ui_ms=1207`, `crash_count=0`). `tools/check.py ci` (36 checks), `activity_watch`, and `tools/check_firmware_size.py` (`application=1399.0/1536 KiB`, `ui=795.2/832 KiB`) passed; `components/app_factory/host/factory_backend_host.c` compiled cleanly on host with `-std=c11 -Wall -Wextra -Werror -O2`.

- `device-status` reported `app_version=0.1.6` and matched the exact built ELF SHA-256 (`free_internal=114,719 B`, `min_free_internal=82,700 B`, `free_spiram=13,206,644 B`, `task_stack_free_min_bytes=1,516 B`).
- Boot logs recorded `Camera facing: front (med=436 dz=436 s0z=150 s1z=586)` 80 ms after `BMM150[1]` initialized (`3256 ms` → `3336 ms`), with zero `E (` lines during startup.
- Under left-sensor Y-axis saturation (`0x4641/6` reporting `valid=1`, `axes=47`, `error=[0, 264]`), RPC `0x4641/1` steadily reported `activity.facing=1` across Home and across a `Home → Camera` transition (420 ms to first frame, zero `unknown` drop logged).
- Over a subsequent ~20-minute run (`18,189` camera frames, `activity.magnetic=4` after user handling/flips), one transient subboard I2C scan timeout recovered in ~140 ms and the camera stayed streaming at `activity.facing=1` (`dz=388 µT`); individual mid-run transition log lines were not captured while the Gateway was disconnected.
- Not re-run on this build: blank-NAND formatting, offline IDEA save, USB NAND file upload/delete (covered on the earlier 0.1.6 candidate below), interaction module, and English Settings-page / battery light-sleep checks.

| Verified artifact | SHA-256 |
| --- | --- |
| Application ELF (`hello_mosaico.elf`) | `cd1c6712b11b9c9ea0b3b9b8d30b11bec279a158fc5acbb2e6f99c9ee4ce5368` |
| Application binary (`hello_mosaico.bin`, 1,432,576 B) | `723bb356070334d48970d7e820bbfa1cf4e1c169a4fb1bfbafd2df0b916ea698` |
| Installed partition-table sector (4,096 B) | `3c26b245870110b955f490e07fe047309b44b098c5adce18a449b1010bb2fd12` |
| UI resource image (`ui_apps.bin`, 814,288 B) | `135df396b22577825fd8bfda8a2769402fbfac27ec0f9faa694fafccee82a376` |
| System Update bundle (`hello_mosaico-system-update.irisfw`, 1,220,483 B) | `8b077d73682420ebf6c27b82093ee332d05634260d30fc8984f883cb37fb57f7` |

### 2026-12-16 (0.1.6, earlier candidate)

On 2026-12-16, one ESP-Mosaico (no optional modules attached, USB-powered) updated from Hello Mosaico 0.1.5 to Hello Mosaico 0.1.6 via `iris system-update` (29.6 s, 2,250,032 bytes written across `0x8000`, `0x210000`, and `0xf00000`) with the standard Vibe Hello World partition table and passed target health validation (`ui_ms=1230`, `crash_count=0`, `invalid_frames=0`). Host `tools/check.py ci` passed all 36 checks with negative controls enabled, plus `nand_quad` and `restart_lifecycle`.

- `device-status` reported `app_version=0.1.6` and matched the exact built ELF SHA-256 (`free_internal` 121–126 KB, `min_free_internal` 81–85 KB, `free_spiram` ~13.2 MB, `task_stack_free_min_bytes=1052–1056`).
- RPC `0x4642/1` returned `{"phase":0,"generation":0,"error":0,"mounted":1}` on an empty payload, rejected `0x02` with `0x102` (`ESP_ERR_INVALID_ARG`), and returned `{"phase":3,"generation":1,"error":0,"mounted":1}` idempotently on `0x01`.
- With both USB CDC interfaces claimed, `GET /v2/.../files/volumes` exposed `nand` (`capabilities=511`) and root listing returned HTTP 200 with all 9 pre-existing entries intact.
- Two 480×480 screenshots over the Iris data link confirmed the Chinese Home screen rendered with version `0.1.6` and the Settings screen rendered cleanly with the updated subtitle and `电池自动休眠` (`20 s`) label bounds (no overlap, clipping, missing glyphs, or tearing). Navigating Home → Help → Settings retained `mounted=1` with no USB reconnect (`usb_generation` unchanged).
- Switching Home → Camera drained and unmounted the USB volume (`mounted=0`, `usb_generation` incremented from 2 to 4, file listing returned HTTP 409 `file_busy`); tapping Back returned to Home without another reconnect and restored `mounted=1`.
- Shutdown-deadlock regression: immediately after listing `/nand` over USB (HTTP 200, admitting a file request), `iris restart` completed cleanly in 7.74 s without hanging, producing a new Boot ID, `crash_count=0`, `app_version=0.1.6`, `mounted=1`, and HTTP 200 root listing with the same 9 entries.
- Not yet covered in this run: blank-NAND first-time formatting and mid-scan cancellation on hardware (the test board carried a valid non-empty volume), offline IDEA save, attached camera or interaction modules, English Settings-page screenshot, and battery-only automatic light sleep / visual CO5300 Idle-mode panel check. Intermittent macOS `HELLO` handshake timeouts occurred on initial endpoint claims after reboot and cleared on retry.

| Verified artifact | SHA-256 |
| --- | --- |
| Application ELF (`hello_mosaico.elf`) | `f94b5f0d838f808d344d2bf78ba6157c4456797866ee0b25f097e7d0050a5686` |
| Application binary (`hello_mosaico.bin`, 1,431,648 B) | `edda82ca7e40ee946006f7cd9a15d86a347b64491eed510f2294bd2932e56a3a` |
| Installed partition-table sector (4,096 B) | `3c26b245870110b955f490e07fe047309b44b098c5adce18a449b1010bb2fd12` |
| UI resource image (`ui_apps.bin`, 814,288 B) | `135df396b22577825fd8bfda8a2769402fbfac27ec0f9faa694fafccee82a376` |
| System Update bundle (`hello-mosaico-v0.1.6.irisfw`, 1,219,783 B) | `2e88077ef515a0ff8bbc39e864029924d78ee1ad20dbdd499f8b3496058bf994` |

### 2026-12-16 (0.1.5)

On 2026-12-16, one ESP-Mosaico running Vibe Mode 0.4.1 (no optional modules attached, USB-powered) updated to Hello Mosaico 0.1.5 (commit `669374f`) via `iris system-update` with the standard Vibe Hello World partition table and booted into the Chinese Home screen (`first_ui=1220 ms`, `services=1431 ms`, zero `E (` log lines, `crash_count=0`). `build.ninja` confirmed `merge-bin` depends on `gsp-ui-apps-image`, and `sdkconfig` confirmed `CONFIG_ESP_IRIS_MAX_RPC_HANDLERS=14`.

- `system-inventory` matched the installed partition-table sector SHA-256 with `last_result=0`, and `device-status` reported the exact built ELF SHA-256 (`free_internal` 102–125 KB, `free_spiram` ~13.2 MB, `task_stack_free_min_bytes=1064`; `ctl memory` returned `501 not_supported`).
- A software restart produced a new Boot ID, reconnected cleanly with `crash_count=0`, and automatically remounted the existing NAND volume (`mode=4` QIO 80 MHz, 120,002,560 bytes, `write=1`, `result=0x0`). A 480×480 screenshot over the Iris data link confirmed the Home screen rendered with version `0.1.5` and no blanking, tearing, or missing glyphs.
- With both USB CDC interfaces claimed (control and Iris 0.2 data link), `GET /v2/.../files/volumes` exposed `nand` (`capabilities=511`). Listing root and `ideas/` returned HTTP 200. A 4,096-byte temporary file passed upload (`PUT`), `stat`, download (`GET`) byte-for-byte SHA-256 verification, and `DELETE` (all HTTP 200), leaving all 9 pre-existing root entries unchanged.
- RPC `0x4642/1` returned `{"phase":0,"generation":0,"error":0,"mounted":1}` on an empty payload, rejected `0x02` with `0x102` (`ESP_ERR_INVALID_ARG`), and returned `{"phase":3,"generation":1,"error":0,"mounted":1}` idempotently on `0x01` while the valid volume was already mounted.
- After accessing `nand` over USB, injecting a pointer tap to open the Camera page drained and restarted Iris without rebooting (same Boot ID, new Iris session, incremented `usb_generation`, `crash_count=0`), set `0x4642/1` to `mounted=0`, and caused file listing to return HTTP 409 `file_busy`. Tapping Back returned to Home without another USB reconnect, restored `mounted=1`, and resumed HTTP 200 file listing.
- Not yet covered in this run: blank-NAND first-time formatting (the test board carried a valid non-empty volume), Settings-page mount retention, offline IDEA save, attached camera or interaction modules, and battery-only automatic light sleep. On the first claim of the second USB CDC interface immediately after booting into Hello Mosaico, one `HELLO` handshake timed out; re-claiming succeeded cleanly.

| Verified artifact | SHA-256 |
| --- | --- |
| Application ELF (`hello_mosaico.elf`) | `2bef2be283be006b3e7fe4a38d013cc3acbb971470c029674e7ff4d3aaf2b63f` |
| Application binary (`hello_mosaico.bin`, 1,431,136 B) | `a04d1fcbef1192e2b3947e691d273f973426958e6b840ef0020a5659a2520b8f` |
| Installed partition-table sector (4,096 B) | `3c26b245870110b955f490e07fe047309b44b098c5adce18a449b1010bb2fd12` |
| UI resource image (`ui_apps.bin`, 814,288 B) | `214c7e316766e88044d363d4f2db0f7a72492a5e6f759000ba81c38f8ea71a06` |
| System Update bundle (1,219,453 B) | `532eb396dfa65b0e2c4efeeba88e1dfdc33b5f758a08f35169da1cde103ec7b9` |

### 2026-12-09 (0.1.4)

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

For source and simulator checks see [Build and install](build.md). The [release notes](releases/0.1.6.md) summarize the feature changes.

## Public repository

Public CI runs the IDEA host checks. Building the installable IDEA also requires the pinned Vibe Mode application dependency described in the [build guide](build.md). See [NOTICE](../NOTICE.md) for the project and third-party attributions.

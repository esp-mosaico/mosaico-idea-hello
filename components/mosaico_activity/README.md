# Physical activity events

`mosaico_activity` is an allocation-free C component for two input edges and a
stable change in a pair of magnetometers. It has no BSP, UI, RTOS or storage
dependency. Both ESP-IDF and ordinary CMake/C++ callers use
`include/factory_activity.h`.

Initialize caller-owned `factory_activity_t` with an explicit configuration,
then serialize `factory_activity_keys()` and `factory_activity_magnetic()`.
Read `factory_activity_state()` and compare the two lifetime generation counters
to consume events. An application owns route selection, busy/modal guards and
feedback. `factory_activity_reset()` clears baselines and input arming while
preserving those counters; it does not replay blocked events.

Inputs use two ready/pressed bits. A contact already held at startup or after
readiness loss must be released before it produces a new edge. Magnetic data is
compensated integer microtesla, with one validity bit per axis. The detector
compares sensor 1 minus sensor 0 on configured axes, establishes a stable
baseline, confirms a changed stable state and applies a cooldown. Missing
required axes or a sample gap reset the baseline without emitting an event.
Pressed inputs have priority over magnetic activity.
When `magnetic_ready` is true, `magnetic_difference_ut` contains the confirmed
reference difference on selected axes. A consumer can map its calibrated
endpoint bands to physical positions without treating a saturated axis as data.

For ESP-IDF, copy the component directory into `components/` and add
`PRIV_REQUIRES mosaico_activity` to the consumer. For a PC library, use
`add_subdirectory(path/to/mosaico_activity)` and link `mosaico_activity`.
A minimal initialization for the measured factory profile is:

```c
#include "factory_activity.h"

factory_activity_t detector;
const factory_activity_config_t config = {
    .magnetic_delta_ut = 80, .magnetic_noise_ut = 12,
    .baseline_ms = 400, .confirm_ms = 400, .cooldown_ms = 400,
    .max_sample_gap_ms = 600, .magnetic_axes = 4,
};
if (!factory_activity_init(&detector, &config)) {
    /* Reject invalid configuration before starting the sampling loop. */
}
```

Feed both APIs with the same monotonic millisecond clock, truncated to `uint32_t`;
normal clock wrap is supported. Sample faster than `max_sample_gap_ms` and keep
the clock advancing while disabled. Pass zero validity/readiness on sensor or
input loss. A consumer compares counters for inequality, including counter wrap,
and records them even while navigation is blocked. The returned state pointer is
borrowed from `detector`; copy it under the same serialization used for updates.
Destroying the component needs no cleanup; the caller still owns hardware and
must release it separately.

The factory application uses right BMM150 `0x11` as sensor 0 and left `0x12` as
sensor 1. Its measured camera profile uses the Z difference: ordinary body
rotation spanned about 16 µT in the captured setup, while the two camera endpoint
bands were separated by over 120 µT. The configured change threshold is 80 µT,
noise allowance 12 µT, initial baseline 400 ms, confirmation 400 ms and cooldown
400 ms. The camera can saturate the left Y axis; that axis is explicitly excluded
and remains invalid in diagnostics. These values belong to this mechanical
setup; other magnet arrangements need their own captures and configuration.

The application backend owns sensor initialization, sleep, cleanup and a
probe-enabled module lease for background input. It releases that lease before
the full interaction driver opens. Other consumers can use different sensors
and input drivers without copying the factory backend or its private headers.

Run `python3 -B tools/check.py --test activity activity_navigation activity_watch magnetic_lifecycle component_reuse --controls` from the application root for the
algorithm, navigation guards, hardware lifecycle mocks and isolated C++ consumers.

# app_display

Adapts the BSP panel and optional touch to GSP (RGB565, byte order, rotation,
TE and alignment). `app_display_init(&display)` fills the caller's
`esp_gsp_esp_lcd_config_t` only on success, before GSP starts. Call once from task
context; no concurrent calls or ISR use.

BSP owns the panel and touch handles until reboot. The adapter owns the
presenter, which GSP borrows. Optional touch failure permits
`ESP_OK` with `touch == NULL`; panel errors propagate. NULL output returns
`ESP_ERR_INVALID_ARG`; missing panel/IO returns `ESP_ERR_INVALID_STATE`.
Partial BSP initialization is not rolled back; keep Recovery reachable on error.

CO5300 QSPI partial refresh requires both X origin and width aligned to four
pixels: keep `render_alignment.x_pixels = 4` and `width_pixels = 4`.
GSP defaults and the BSP's LVGL rounder do not enforce this for GSP.
After display changes, test repeated partial updates and animations on the
physical panel for shifted/corrupt/stale pixels; Iris captures the buffer before
panel transfer, so host simulation and screenshots cannot verify alignment.

The home controller stops animation after 15 seconds of inactivity and calls
`app_display_set_aod()` on the GSP render task. The adapter drains pending
transfers before switching the CO5300 to Idle mode and caps brightness at 20%.
The sleep page also uses Idle mode, which stays enabled while the clock is
refreshed and during MCU light sleep. Leaving the sleep page or interacting
with the idle Home screen restores normal mode and the effective brightness
before drawing the active page. Verify clock updates, text legibility, TE,
normal and Eco brightness restoration, and the first touch on the device.

For standalone reuse, keep this complete component and set `MOSAICO_BSP_ROOT`.
After the consumer's top-level `project(...)`, resolve this component's
`COMPONENT_DIR` and include `cmake/display_power.cmake`. The component-owned
tool verifies the pinned DMA2D source and generates a private build copy with
power locks; it never edits the shared SDK. Pair it with `mosaico_power`'s
`cmake/power.cmake` when using the sleep service.

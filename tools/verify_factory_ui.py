#!/usr/bin/env python3
"""Walk the real native GSP factory UI through API pointer input.

The simulator API exposes compiled object metadata but does not expose live
binding/text reads on its control channel. Read-only host JSONL telemetry is
therefore supplemental state evidence; native PNGs remain the visual evidence.
No device transport or EEPROM hardware is opened by this tool.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse


PAGE_LAYERS = {
    "audio": "audio_page",
    "settings": "settings_page", "language": "language_page", "welcome": "welcome_page", "sleep": "sleep_page",
    "vibe": "vibe_page",
    "home": "home",
    "help": "help_page",
    "community": "community_page",
    "camera": "camera_page",
    "interact": "interact_page",
    "eeprom": "eeprom_page",
    "keys": "keys_page",
    "storage": "storage_page",
    "files": "nand_page",
    "eeprom_picker": "eeprom_picker_page",
}
REQUIRED_CALLBACKS = {
    "home_camera", "home_interact", "home_help", "home_community", "help_settings", "back",
    "faq_module_open", "faq_keys_open", "faq_storage_open", "faq_audio_open", "faq_vibe_open", "vibe_enter", "audio_tone", "audio_record", "audio_play",
    "eeprom_profile_open", "eeprom_profile_select", "eeprom_slot_left", "eeprom_slot_right", "eeprom_read", "eeprom_write",
    "confirm_eeprom", "confirm_cancel", "storage_files", "nand_refresh",
    "nand_up", "file_select", "detail_help", "setting_language", "language_en", "language_zh",
}


def number(value):
    """Resolve authored bounded coordinates without copying layout logic."""
    if isinstance(value, dict):
        value = value.get("default")
    if not isinstance(value, (int, float)):
        raise ValueError(f"Unsupported authored coordinate: {value!r}")
    return float(value)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def reserve_port():
    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0))
        return endpoint.getsockname()[1]


def clear_owned_output(output):
    """Replace generated results without accumulating previous runs."""
    names = {"report.json", "native-simulator.log", "native-backend.log", "native-build.log", "native-trace.jsonl", "frame-review.json", "insertion-arrows.gif", ".arrow-frame.png", "system-input.txt", "module-input.txt", "camera-link.txt"}
    files = [path for path in output.iterdir() if path.is_file() and (path.name in names or re.fullmatch(r"\d{2}-.+\.png", path.name))]
    for path in files:
        path.unlink()


class NativeScene:
    def __init__(self, project, scene_path, api_path):
        self.project = project
        self.path = scene_path
        self.source = json.loads(scene_path.read_text())
        self.objects = self.source["objects"]
        sidecar = json.loads(api_path.read_text())
        self.api_scene = sidecar["scenes"][0]
        self.callback_names = {
            int(item["action_id"]): item["name"]
            for item in self.api_scene.get("callbacks", [])
        }
        self.named = {
            item["name"]: item for item in self.api_scene.get("objects", [])
        }

    def chain(self, index):
        seen = set()
        while index >= 0:
            if index in seen or index >= len(self.objects):
                raise ValueError("Invalid parent graph in native scene")
            seen.add(index)
            yield self.objects[index]
            index = int(self.objects[index].get("parent", -1))

    def bounds(self, index):
        node = self.objects[index]
        chain = list(self.chain(index))
        x = sum(number(item.get("x", 0)) for item in chain)
        y = sum(number(item.get("y", 0)) for item in chain)
        return [x, y, number(node.get("w", 0)), number(node.get("h", 0))]

    def callback_bounds(self, callback, route, trace=None, item=None, list_offset=0):
        # Live read-only bounds come from the same native layout that rendered
        # the page. They are needed for rearranged accordion rows, not browser
        # coordinates or a second implementation of the accordion algorithm.
        targets = (trace or {}).get("targets", {})
        target = targets.get(callback) if isinstance(targets, dict) and item is None else None
        if target is not None:
            if isinstance(target, dict):
                if target.get("visible") is False:
                    raise AssertionError(f"Native target is hidden: {callback}")
                target = target.get("bounds", target.get("rect", target))
                if isinstance(target, dict):
                    target = [target[k] for k in ("x", "y", "w", "h")]
            if isinstance(target, list) and len(target) == 4:
                return [float(value) for value in target], "native_trace"
            raise AssertionError(f"Invalid native target bounds for {callback}: {target}")

        wanted = PAGE_LAYERS.get(route)
        candidates = []
        template = None
        for index, node in enumerate(self.objects):
            if node.get("callback") != callback:
                continue
            chain = list(self.chain(index))
            declared_template = next((n.get("template") for n in chain if n.get("template")), None)
            if declared_template:
                template = declared_template
                continue
            pages = {
                n.get("name", n.get("bind")) for n in chain
                if n.get("name", n.get("bind")) in PAGE_LAYERS.values()
            }
            if pages and wanted not in pages:
                continue
            priority = {"button": 0, "container": 1, "image": 2, "label": 3}.get(node.get("type"), 4)
            candidates.append((priority, index))
        if item is not None and template:
            for index, node in enumerate(self.objects):
                if node.get("type") == "list" and node.get("row_template") == template:
                    bounds = self.bounds(index)
                    row_height = number(node.get("item_height", 0))
                    if row_height <= 0 or item * row_height - list_offset < 0 or (item + 1) * row_height - list_offset > bounds[3]:
                        raise AssertionError(f"Requested list item {item} is outside the visible native viewport")
                    return [bounds[0], bounds[1] + item * row_height - list_offset, bounds[2], row_height], "native_list_row"
        if not candidates:
            raise AssertionError(f"No authored callback target {callback!r} on {route!r}")
        candidates.sort()
        best = [index for priority, index in candidates if priority == candidates[0][0]]
        if len(best) != 1:
            raise AssertionError(f"Ambiguous native callback {callback}: object indices {best}")
        return self.bounds(best[0]), "native_scene_default"

    def image_bounds(self, bind):
        for index, node in enumerate(self.objects):
            if node.get("bind") == bind:
                return self.bounds(index)
        raise AssertionError(f"Missing native image bind: {bind}")


class TraceReader:
    def __init__(self, path):
        self.path = path
        self.states = []

    def refresh(self):
        if self.path.is_file():
            states = []
            for line in self.path.read_text(errors="replace").splitlines():
                try:
                    state = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(state, dict):
                    states.append(state)
            self.states = states
        return self.states[-1] if self.states else {}

    def wait(self, predicate, description, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = self.refresh()
            if predicate(value):
                return value
            time.sleep(0.04)
        raise AssertionError(f"Timed out waiting for {description}; last native trace: {self.refresh()}")


def stop_owned(process, child_pid=None):
    if process is None:
        return

    def own_group_alive():
        if process.poll() is None:
            return True
        if child_pid and os.name != "nt":
            try:
                return os.getpgid(int(child_pid)) == process.pid
            except ProcessLookupError:
                pass
        return False

    if own_group_alive():
        if os.name == "nt":
            process.terminate()
        else:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=6)
        if child_pid and os.name != "nt" and own_group_alive():
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


class Walkthrough:
    def __init__(self, api, scene, trace, output, report):
        self.api = api
        self.scene = scene
        self.trace = trace
        self.output = output
        self.report = report
        self.route = "home"
        self.capture_index = 0

    def call(self, method, params=None):
        response = self.api.call(method, params)
        self.report["api_calls"].append({"method": method, "params": params or {}, "response": response})
        if "error" in response:
            raise AssertionError(f"Native API {method} failed: {response['error']}")
        result = response.get("result", {})
        if isinstance(result, dict) and result.get("result_code", 0) != 0:
            raise AssertionError(f"Native API {method} returned a failure: {result}")
        return result

    def settle(self, frames=22):
        if frames > 0:
            self.call("wait", {"frames": frames})

    def expect(self, route=None, *, settle_frames=22, **values):
        def matches(state):
            return (route is None or state.get("route") == route) and all(state.get(key) == value for key, value in values.items())
        state = self.trace.wait(matches, f"route={route}, values={values}")
        if route:
            self.route = route
        self.report["state_assertions"].append({"route": route, "values": values, "observed": state})
        self.settle(settle_frames)
        return state

    def tap_callback(self, name, item=None, settle_frames=22, list_offset=0, expected_callback=None, point_offset=(0, 0)):
        self.settle(min(16, settle_frames))
        state = self.trace.refresh()
        route = state.get("route", self.route)
        if route == "camera" and name in ("camera_flip", "camera_capture", "detail_help", "camera_tools_flash") and not state.get("camera_tools"):
            self.tap_callback("camera_tools_open")
            state = self.expect("camera", camera_tools=True)
        bounds, origin = self.scene.callback_bounds(name, route, state, item, list_offset)
        x, y, width, height = bounds
        if width <= 0 or height <= 0:
            raise AssertionError(f"Empty native tap target: {name}, {bounds}")
        point = {"x": round(x + width / 2 + point_offset[0]), "y": round(y + height / 2 + point_offset[1])}
        if not (x <= point["x"] < x + width and y <= point["y"] < y + height):
            raise AssertionError(f"Tap outside native target: {name}, {bounds}, {point}")
        if not (0 <= point["x"] < 480 and 0 <= point["y"] < 480):
            raise AssertionError(f"Native target outside the screen: {name}, {bounds}")
        self.call("tap", point)
        event = self.api.notification("callback", timeout=5)
        observed = event.get("callback") or self.scene.callback_names.get(event.get("action_id"))
        self.report["taps"].append({"callback": name, "item": item, "bounds": bounds, "bounds_source": origin, "point": point, "event": event})
        if observed != (expected_callback or name):
            raise AssertionError(f"Tap {name} activated {observed}: {event}; native bounds={bounds}")
        if item is not None and int(event.get("item", -1)) != item:
            raise AssertionError(f"List tap expected item {item}, observed {event}")
        self.settle(settle_frames)
        return event

    def screenshot(self, name):
        self.capture_index += 1
        path = self.output / f"{self.capture_index:02d}-{name}.png"
        response = self.call("screenshot", {"path": str(path), "format": "png"})
        if response.get("width") != 480 or response.get("height") != 480:
            raise AssertionError(f"Unexpected native screenshot size: {response}")
        self.report["screenshots"].append({"name": name, "path": str(path), "sha256": digest(path)})
        return path

    def back(self, expected):
        self.tap_callback("back")
        return self.expect(expected)

    def settings_entry(self):
        self.expect('home')
        self.screenshot('home-header')
        self.tap_callback('home_help')
        self.expect('help')
        self.screenshot('help-settings-entry')
        self.tap_callback('help_settings')
        self.expect('settings')
        self.screenshot('touch-settings')
        self.expect('settings', auto_sleep_seconds=20)
        for seconds in (30, 0, 15, 20):
            self.tap_callback('setting_auto_sleep', settle_frames=4)
            self.expect('settings', auto_sleep_seconds=seconds)
        self.tap_callback('setting_brightness_down', settle_frames=4)
        self.expect('settings', brightness=70, saved_brightness=70, eco=False)
        self.tap_callback('setting_eco', settle_frames=4)
        self.expect('settings', brightness=30, saved_brightness=70, eco=True)
        for name in ('setting_brightness_up', 'setting_brightness_down'):
            self.tap_callback(name, settle_frames=3)
            self.expect('settings', confirm='brightness', dialog_notice=0,
                        brightness=30, saved_brightness=70, eco=True)
            self.screenshot('eco-brightness-' + name.rsplit('_', 1)[1])
            self.tap_callback('confirm_cancel', settle_frames=3)
            self.expect('settings', confirm='none', brightness=30, saved_brightness=70)
        self.tap_callback('setting_eco', settle_frames=4)
        self.expect('settings', brightness=70, saved_brightness=70, eco=False)
        self.screenshot('brightness-restored')
        self.tap_callback('setting_brightness_up', settle_frames=4)
        self.expect('settings', brightness=80, saved_brightness=80)
        self.back('help')
        self.back('home')
        self.report['touch_settings_entry'] = {'opens_settings': True, 'back_preserves_history': True,
            'eco_edits_explained_and_blocked': True, 'normal_brightness_restored': True}

    def camera_vision(self):
        self.expect('home')
        self.tap_callback('home_camera')
        self.expect('camera', camera_available=True, camera_mode=1, camera_tools=False)
        self.trace.wait(lambda state: state.get('camera_regions', 0) > 0, 'default motion confirmed')
        self.screenshot('camera-default-motion')
        self.tap_callback('camera_detection_exit')
        self.expect('camera', camera_mode=0, camera_regions=0)
        self.screenshot('camera-preview')
        self.tap_callback('camera_flash')
        self.expect('camera', camera_light=True, camera_tools=False)
        self.tap_callback('camera_mode_motion')
        self.expect('camera', camera_mode=1)
        self.trace.wait(lambda state: state.get('camera_regions', 0) > 0, 'motion region confirmed')
        self.screenshot('motion')
        for index, color in enumerate(('red', 'green', 'blue')):
            self.tap_callback('camera_color_' + color)
            self.expect('camera', camera_mode=2, camera_color=index)
            self.trace.wait(lambda state: state.get('camera_regions') == 1, color + ' region confirmed')
            self.settle(8)
            self.screenshot('color-' + color)
        self.tap_callback('camera_tools_open')
        self.expect('camera', camera_tools=True)
        self.screenshot('camera-tools')
        self.tap_callback('camera_tools_flash')
        self.expect('camera', camera_tools=True, camera_light=False)
        self.tap_callback('camera_flip')
        self.expect('camera', camera_tools=False, camera_mode=2, camera_color=2)
        self.trace.wait(lambda state: state.get('camera_regions') == 1, 'flipped region confirmed')
        self.settle(12)
        self.screenshot('color-flipped')
        self.tap_callback('camera_detection_exit')
        self.expect('camera', camera_mode=0, camera_regions=0)
        self.tap_callback('camera_capture')
        self.expect('camera', camera_tools=False)
        self.tap_callback('detail_help')
        self.expect('help', camera_tools=False)
        self.back('camera')
        self.expect('camera', camera_tools=False, camera_mode=1)
        self.tap_callback('camera_tools_open')
        self.expect('camera', camera_tools=True)
        self.tap_callback('camera_tools_dismiss')
        self.expect('camera', camera_tools=False)
        self.tap_callback('camera_tools_open')
        self.tap_callback('camera_tools_close')
        self.expect('camera', camera_tools=False)
        self.back('home')
        self.tap_callback('home_camera')
        self.expect('camera', camera_mode=1)
        self.back('home')
        self.report['camera_vision'] = {'motion': True, 'default_motion_on_entry': True, 'colors': ['red', 'green', 'blue'],
                                      'front_light': True, 'tools_and_dismissal': True, 'flip_and_flash': True,
                                      'preview_check_and_navigation': True,
                                      'input': 'native simulated camera; production detector'}

    def camera_port(self):
        control = self.output / 'camera-link.txt'

        def link(state):
            temporary = control.with_suffix('.tmp')
            temporary.write_text(str(state))
            temporary.replace(control)

        self.expect('home')
        # Fixture 3 stands for the backend's RESET/PWDN proof of the right
        # connector: one error dialog, then inline guidance only.
        link(3)
        self.expect('home', camera_wrong_slot=True, interact_module=0, confirm='notice', dialog_notice=2)
        self.screenshot('wrong-port-dialog')
        self.tap_callback('confirm_cancel')
        self.expect('home', camera_wrong_slot=True, confirm='none')
        self.settle(30)
        self.screenshot('wrong-port-home')
        self.tap_callback('home_help')
        self.expect('help', confirm='none')
        self.back('home')
        self.tap_callback('home_camera')
        self.expect('camera', camera_wrong_slot=True, camera_available=False, confirm='none')
        self.settle(30)
        self.screenshot('wrong-port-camera')
        # Moving the camera left clears the warning and its dialog unprompted.
        link(1)
        self.expect('camera', camera_wrong_slot=False, camera_available=True)
        link(3)
        self.expect('camera', camera_wrong_slot=True, confirm='notice')
        link(1)
        self.expect('camera', camera_wrong_slot=False, camera_available=True, confirm='none')
        self.back('home')
        link(0)
        self.expect('home', camera_module=0, camera_wrong_slot=False)
        link(1)
        self.expect('home', camera_module=2)
        self.tap_callback('home_camera')
        self.expect('camera', camera_available=True)
        link(0)
        self.expect('camera', camera_available=False, camera_module=0)
        self.screenshot('camera-unplugged')
        link(1)
        self.expect('camera', camera_available=True)
        link(2)
        self.expect('camera', camera_available=False, camera_error=0x107)
        self.settle(100)
        self.screenshot('camera-reconnecting')
        self.back('home')
        self.tap_callback('home_camera')
        self.expect('camera', camera_available=False, camera_error=0x107)
        link(1)
        self.expect('camera', camera_available=True, camera_error=0)
        self.back('home')
        self.report['camera_port'] = {'wrong_port_error_dialog_once': True, 'wrong_port_inline_home_and_camera': True,
            'wrong_port_clears_on_move': True,
            'connection_failure_stays_inline': True, 'navigation_works_during_failure': True,
            'auto_recovers_without_confirmation': True, 'hotplug_simulated': True,
            'physical_hotplug_test_required': True}

    def system(self):
        from PIL import Image, ImageStat
        control = self.output / 'system-input.txt'
        source = 1

        def inputs(ai=0, boot=0, wake=0):
            temporary = control.with_suffix('.tmp')
            temporary.write_text(f'{ai} {boot} {wake} {source}\n')
            temporary.replace(control)

        def key(name, route, frame=None):
            # A bridge frame wait is not a debounced release barrier. The
            # preceding wake press must be observed up before a new click.
            inputs()
            self.expect(settle_frames=0, **{name: False})
            inputs(**{name: 1})
            self.expect(settle_frames=0, **{name: True})
            if frame:
                self.screenshot(frame)
            inputs()
            self.expect(route, settle_frames=6, **{name: False})

        self.expect('home', brightness=80, volume=100, eco=False, dfs=True)
        normal = self.screenshot('normal-home')
        key('ai', 'sleep', 'ai-red-feedback')
        self.expect('sleep', brightness=20, sleep_mode=1, light_sleep_ms=0)
        self.screenshot('usb-sleep')
        self.tap_callback('sleep_wake', settle_frames=3)
        self.expect('home', brightness=80, sleeping=False)
        key('boot', 'settings', 'boot-white-feedback')
        self.tap_callback('setting_brightness_down', settle_frames=4)
        self.expect('settings', brightness=70)
        self.tap_callback('setting_volume_down', settle_frames=4)
        self.expect('settings', volume=90)
        self.tap_callback('setting_eco', settle_frames=4)
        self.expect('settings', brightness=30, saved_brightness=70, eco=True)
        self.screenshot('settings-eco')
        key('ai', 'home')
        self.settle(35)
        eco = self.screenshot('oled-home')
        def luminance(path):
            with Image.open(path) as frame:
                return ImageStat.Stat(frame.convert('L').crop((20, 70, 460, 330))).mean[0]
        before, after = luminance(normal), luminance(eco)
        if after >= before * .55:
            raise AssertionError(f'OLED cards are insufficiently dark: {before}, {after}')
        self.tap_callback('home_interact', settle_frames=4)
        self.expect('interact', interact_available=True)
        self.screenshot('oled-interact')
        key('ai', 'home')
        # Model battery admission and movement; this is not physical sleep evidence.
        source = 2
        key('ai', 'sleep')
        self.expect('sleep', sleep_mode=2, brightness=20)
        self.settle(35)
        self.trace.wait(lambda s: s.get('light_sleep_ms', 0) > 0, 'simulated battery sleep counter')
        self.screenshot('battery-sleep-simulated')
        inputs(wake=3)
        self.settle(15)
        self.expect('sleep', sleeping=True)
        self.tap_callback('sleep_wake', settle_frames=3)
        self.expect('home', sleeping=False, wake_reason=2)
        inputs()
        self.settle(15)
        key('ai', 'sleep')
        self.settle(25)
        # The wake press must be consumed, including its later release.
        inputs(ai=1)
        self.expect('home', sleeping=False, wake_reason=1, settle_frames=3)
        inputs()
        self.settle(35)
        self.expect('home', sleeping=False)
        # Reenter with AI after every wake source, including after AI itself.
        # Input-policy coverage only; the device RTC pad lifecycle is separate.
        for reason in (2, 1, 5, 2, 1, 5):
            key('ai', 'sleep')
            self.expect('sleep', sleeping=True)
            self.settle(25)
            if reason == 1:
                inputs(ai=1)
                self.expect('home', sleeping=False, wake_reason=1, settle_frames=3)
            elif reason == 2:
                self.tap_callback('sleep_wake', settle_frames=3)
                self.expect('home', sleeping=False, wake_reason=2)
            else:
                source = 1
                inputs()
                self.expect('home', sleeping=False, wake_reason=5, usb_connected=True)
                self.screenshot('usb-connected')
                source = 2
            inputs()
            self.expect('home', sleeping=False, ai=False, settle_frames=15)
        source = 1
        inputs()
        self.expect('home', usb_connected=True)
        key('boot', 'settings')
        self.tap_callback('setting_eco', settle_frames=4)
        self.expect('settings', brightness=70, eco=False)
        self.tap_callback('setting_brightness_up', settle_frames=4)
        self.tap_callback('setting_volume_up', settle_frames=4)
        self.expect('settings', brightness=80, volume=100)
        self.screenshot('settings-restored')
        key('ai', 'home')
        self.report['system'] = {'physical_keys_simulated': True, 'wake_release_consumed': True, 'consecutive_sleep_wake_cycles': 6,
            'usb_never_claims_light_sleep': True, 'brightness_cap_and_restore': True,
            'normal_card_luminance': before, 'eco_card_luminance': after, 'hardware_sleep_test_required': True}

    def usb_power(self):
        self.expect('home', power_source=1, usb_connected=False, usb_power_only=True)
        self.settle(120)
        self.expect('home', usb_connected=False, usb_power_only_generation=1, toast_notice=1, usb_power_notice=True)
        self.screenshot('power-only-hint')
        self.settle(150)
        self.expect('home', usb_connected=False, usb_power_only_generation=1, usb_power_notice=True)
        self.screenshot('power-only-persistent')
        self.tap_callback('home_help')
        self.expect('help', usb_power_notice=False)
        self.back('home')
        self.settle(60)
        self.expect('home', usb_power_only_generation=1, usb_power_notice=False)
        self.screenshot('power-only-dismissed')
        self.report['usb_power'] = {'data_icon_off_while_powered': True,
            'power_only_hint_once': True, 'persistent_until_touch': True, 'physical_charger_test_required': True}

    def interact_input(self):
        from PIL import Image, ImageChops
        control = self.output / 'interact-input.txt'
        self.tap_callback('home_interact')
        self.expect('interact', interact_available=True, touch_left=False, touch_right=False, leds=0)
        self.tap_callback('led_0')
        self.expect('interact', leds=1)

        def inputs(left, right, leds, sources=(0, 0)):
            pending = control.with_suffix('.next')
            pending.write_text(f'{left} {right} 0 50 {sources[0]} {sources[1]}\n')
            pending.replace(control)
            self.expect('interact', touch_left=bool(left), touch_right=bool(right), leds=leds,
                        input_left_source=sources[0], input_right_source=sources[1])

        inputs(1, 0, 33)
        self.screenshot('touch-left-on')
        self.settle(90)
        self.expect('interact', touch_left=True, leds=33)
        inputs(0, 1, 17)
        self.screenshot('touch-right-on')
        inputs(1, 1, 49)
        self.screenshot('touch-both-on')
        inputs(0, 0, 1)
        self.screenshot('touch-released')
        inputs(1, 1, 49, (0, 1))
        self.screenshot('touch-and-mechanical-held')
        inputs(0, 0, 1, (0, 1))
        mixed = self.screenshot('touch-and-mechanical-released')
        with Image.open(mixed) as frame:
            left = frame.crop((51, 248, 199, 316)).convert('RGB')
            right = frame.crop((281, 248, 429, 316)).convert('RGB')
            assert ImageChops.difference(left, right).getbbox(), 'Touch and mechanical key must have distinct icons'
        self.tap_callback('led_4')
        self.expect('interact', leds=17)
        inputs(0, 1, 17, (0, 1))
        inputs(0, 0, 1, (0, 1))
        self.tap_callback('back', point_offset=(32, 0))
        self.expect('home')
        self.tap_callback('home_interact')
        self.expect('interact', leds=0)
        self.tap_callback('back', point_offset=(0, -32))
        self.expect('home')
        self.tap_callback('home_camera')
        self.expect('camera', camera_available=True)
        self.tap_callback('back', point_offset=(-32, 0))
        self.expect('home')
        self.report['interact_input'] = {'left_led': 5, 'right_led': 4,
            'hold_and_release': True, 'independent_and_simultaneous': True,
            'manual_led_preserved': True, 'mixed_touch_key': True, 'distinct_touch_key_icons': True,
            'expanded_back_edges': True, 'release_clears_manual_pad_led': True}

    def feedback(self):
        from PIL import Image
        control = self.output / 'system-input.txt'

        def inputs(ai=0, boot=0):
            temporary = control.with_suffix('.tmp')
            temporary.write_text(f'{ai} {boot} 0 1\n')
            temporary.replace(control)

        def marker(path, rect, white=False):
            with Image.open(path) as frame:
                pixels = list(frame.convert('RGB').crop(rect).getdata())
                if white:
                    matches = sum(min(pixel) > 220 for pixel in pixels)
                else:
                    matches = sum(r > 220 and 60 < g < 150 and b < 100 for r, g, b in pixels)
                assert matches > len(pixels) * .85, (path, matches, len(pixels))

        inputs(ai=1)
        self.expect('home', ai=True, settle_frames=0)
        marker(self.screenshot('ai-marker'), (344, 6, 400, 10))
        inputs()
        self.expect('sleep', ai=False, settle_frames=3)
        self.tap_callback('sleep_wake', settle_frames=3)
        self.expect('home', sleeping=False, settle_frames=5)
        inputs(boot=1)
        self.expect('home', boot=True, settle_frames=0)
        boot_frame = self.screenshot('boot-marker')
        marker(boot_frame, (80, 470, 136, 474), white=True)
        with Image.open(boot_frame) as frame:
            assert max(frame.convert('RGB').getpixel((372, 472))) < 30, 'BOOT marker is on the wrong side'
        inputs()
        self.expect('settings', boot=False, settle_frames=35)
        path = self.screenshot('markers-dismissed')
        with Image.open(path) as frame:
            for xy in ((372, 8), (108, 472)):
                assert max(frame.convert('RGB').getpixel(xy)) < 30, (xy, frame.getpixel(xy))
        self.report['feedback'] = {'ai_marker': [340, 4, 64, 8], 'boot_marker': [76, 468, 64, 8],
            'ai_color': 'orange-red', 'boot_color': 'white', 'automatic_dismissal': True}

    def home_colors(self):
        """Check discovery colors only; do not repeat navigation/power tours."""
        from PIL import Image
        control = self.output / 'module-input.txt'
        cases = [(0, 0, 'missing'), (2, 0, 'camera-only'), (0, 2, 'interact-only'),
                 (1, 3, 'recognizing-error'), (2, 2, 'ready'),
                 (0, 0, 'unplugged'), (2, 2, 'restored')]
        for camera, interact, name in cases:
            temporary = control.with_suffix('.tmp')
            temporary.write_text(f'{camera} {interact}\n')
            temporary.replace(control)
            self.expect('home', camera_module=camera, interact_module=interact,
                        camera_available=False, interact_available=False, settle_frames=6)
            path = self.screenshot(name)
            with Image.open(path) as frame:
                for x, state, normal, dim in [(24, camera, (244, 244, 242), (146, 146, 145)),
                                               (450, interact, (255, 100, 57), (153, 60, 34))]:
                    expected = normal if state == 2 else dim
                    assert max(abs(a-b) for a,b in zip(frame.convert('RGB').getpixel((x,180)), expected)) <= 7, (name,x)
        self.report['home_colors'] = {'only_unrecognized_backgrounds_dimmed': True,
            'recognized_white_and_FF6439_restored': True, 'independent_cards': True,
            'recognizing_and_error_stay_dim': True, 'hotplug_restores_colors': True}

    def small_fixes(self):
        self.home_colors()
        self.tap_callback("home_camera", settle_frames=5)
        self.expect("camera", camera_available=True, settle_frames=5)
        self.screenshot("camera-caption-check")
        self.tap_callback("back", settle_frames=5)
        self.expect("home", settle_frames=5)
        defaults={node.get("text") for node in self.scene.objects}
        assert {"LED 0","LED 1","LED 2","LED 3","灯4 关","灯5 关"} <= defaults
        assert "LED 4" not in defaults and "灯6 关" not in defaults
        self.tap_callback("home_interact", settle_frames=5)
        self.expect("interact", interact_available=True, settle_frames=5)
        for index in range(6):
            self.tap_callback("led_"+str(index), settle_frames=3)
            self.expect("interact", leds=1<<index, settle_frames=3)
            self.tap_callback("led_"+str(index), settle_frames=3)
            self.expect("interact", leds=0, settle_frames=3)
        self.screenshot("led-zero-based")
        self.tap_callback("back", settle_frames=5)
        self.expect("home", settle_frames=5)
        self.tap_callback("home_help", settle_frames=5)
        self.expect("help", settle_frames=5)
        self.screenshot("help-five-entries")
        self.tap_callback("faq_vibe_open", settle_frames=5)
        self.expect("vibe", confirm="none", eeprom_busy=False, idea_busy=False, settle_frames=5)
        self.screenshot("help-switch-idea")
        self.tap_callback("back", settle_frames=5)
        self.expect("help", confirm="none", settle_frames=5)
        for callback, route in (("faq_module_open","eeprom"),("faq_keys_open","keys"),
                                ("faq_audio_open","audio"),("faq_storage_open","storage")):
            self.tap_callback(callback, settle_frames=5)
            self.expect(route, settle_frames=5)
            self.tap_callback("back", settle_frames=5)
            self.expect("help", settle_frames=5)
        self.report["small_fixes"]={"zero_based_led_channels":[0,1,2,3,4,5],
            "six_leds_toggle_independently":True,"vibe_help_opens_and_closes":True,
            "help_does_not_write_or_save":True,"existing_help_entries_reachable":True}

    def language(self, fault=None):
        start = self.expect("home")["language"]
        other = "en" if start == "zh" else "zh"
        self.tap_callback("home_help", settle_frames=5)
        self.expect("help", settle_frames=5)
        self.screenshot("help-language-entry")
        self.tap_callback("setting_language", settle_frames=5)
        self.expect("language", language=start, settle_frames=5)
        self.back("help")
        self.tap_callback("help_settings", settle_frames=5)
        self.expect("settings", settle_frames=5)
        self.screenshot("settings-" + start)
        self.tap_callback("setting_language", settle_frames=5)
        generation = self.expect("language", language=start, settle_frames=5)["language_generation"]
        self.screenshot("language-" + start)
        self.tap_callback("language_" + start, settle_frames=5)
        self.expect("language", language=start, language_generation=generation, settle_frames=5)
        self.tap_callback("language_" + other, settle_frames=5)
        if fault:
            self.trace.wait(lambda state: state.get("language_generation") == generation + 1 and state.get("language_error"),
                            "failed language save reported")
            self.expect("language", language=start, toast_notice=2, settle_frames=3)
            self.screenshot("language-save-failed")
            self.back("settings")
            self.report["language"] = {"failed_save_keeps": start, "toast": True}
            return
        self.expect("language", language=other, language_generation=generation + 1, language_error=0)
        self.screenshot("language-" + other)
        self.back("settings")
        self.screenshot("settings-" + other)
        self.back("help")
        self.back("home")
        self.screenshot("home-" + other)
        self.tap_callback("home_help", settle_frames=5)
        self.expect("help", language=other, settle_frames=5)
        self.tap_callback("setting_language", settle_frames=5)
        self.expect("language", language=other, settle_frames=5)
        self.tap_callback("language_" + start, settle_frames=5)
        self.expect("language", language=start, language_generation=generation + 2, language_error=0)
        self.back("help")
        self.back("home")
        self.report["language"] = {"switched": [start, other, start], "entries": ["help", "settings"],
                                  "selected_noop": True, "back_preserves_history": True}

    def welcome(self, choice, fault=None):
        """Reset Vibe Mode: its first-run language step opens and only a choice leaves it."""
        self.expect("welcome", language="en", language_required=True, language_generation=0, settle_frames=5)
        self.screenshot("welcome")
        control = self.output / "system-input.txt"
        for name in ("ai", "boot"):
            for down in (1, 0):
                temporary = control.with_suffix(".tmp")
                temporary.write_text(f"{down if name == 'ai' else 0} {down if name == 'boot' else 0} 0 1\n")
                temporary.replace(control)
                self.expect("welcome", settle_frames=0, **{name: bool(down)})
        time.sleep(0.6)
        assert self.trace.refresh().get("route") == "welcome", "physical keys left the language step"
        self.tap_callback("language_" + choice, settle_frames=5)
        if fault:
            self.trace.wait(lambda state: state.get("language_generation") == 1 and state.get("language_error"),
                            "failed first-run language save reported")
            self.expect("welcome", language="en", language_required=True, settle_frames=3)
            self.screenshot("welcome-save-failed")
            self.report["welcome"] = {"keys_blocked": True, "failed_save_stays": True, "toast": True}
            return
        self.expect("home", language=choice, language_required=False, language_generation=1, language_error=0)
        self.screenshot("home-" + choice)
        self.tap_callback("home_help", settle_frames=5)
        self.expect("help", settle_frames=5)
        self.tap_callback("help_settings", settle_frames=5)
        self.expect("settings", settle_frames=5)
        self.tap_callback("setting_language", settle_frames=5)
        self.expect("language", language=choice, language_required=False, settle_frames=5)
        self.screenshot("language-" + choice)
        self.back("settings")
        self.back("help")
        self.back("home")
        self.report["welcome"] = {"starts_on_language_step": True, "keys_blocked": True, "choice": choice,
                                  "saved_and_home": True, "settings_shows_choice": True}

    def vibe(self):
        self.tap_callback("home_help", settle_frames=5)
        self.expect("help", settle_frames=5)
        self.screenshot("help-switch-icon")
        self.tap_callback("faq_vibe_open", settle_frames=5)
        self.expect("vibe", confirm="none", vibe_pending=False, settle_frames=5)
        self.screenshot("switch-idea-page")
        self.tap_callback("back", settle_frames=5)
        self.expect("help", settle_frames=5)
        self.tap_callback("faq_vibe_open", settle_frames=5)
        self.expect("vibe", settle_frames=12)
        self.tap_callback("vibe_enter", settle_frames=5)
        self.expect("vibe", vibe_pending=not bool(os.environ.get("FACTORY_SIM_VIBE_ERROR")), settle_frames=5)
        self.screenshot("vibe-switch-result")
        self.report["vibe"] = {"full_page": True, "back_to_help": True, "restart_simulated": True}

    def idea(self, fault=None):
        control = self.output / 'system-input.txt'

        def inputs(ai=0, boot=0):
            temporary = control.with_suffix('.tmp')
            temporary.write_text(f'{ai} {boot} 0 1\n')
            temporary.replace(control)

        def click(name='boot'):
            inputs(**{name: 1})
            self.expect(settle_frames=0, **{name: True})
            inputs()
            self.expect(settle_frames=0, **{name: False})

        def double_boot():
            # Real raw edges, sampled by the host's independent input thread;
            # never wait for a slow bridge draw between the two clicks.
            inputs(boot=1); time.sleep(0.10)
            inputs(); time.sleep(0.10)
            inputs(boot=1); time.sleep(0.10)
            inputs()

        initial = self.expect('home', idea_saved=False, settle_frames=0)
        click()
        self.expect('settings', confirm='none', settle_frames=0)
        double_boot()
        self.expect('settings', confirm='idea', idea_busy=False, dialog_notice=0, settle_frames=0)
        self.screenshot('idea-confirm')
        self.tap_callback('confirm_cancel', settle_frames=0)
        self.expect('settings', confirm='none', idea_saved=False, settle_frames=0)
        double_boot()
        self.expect('settings', confirm='idea', settle_frames=0)
        self.tap_callback('confirm_idea', settle_frames=0)
        self.expect('settings', idea_busy=True, settle_frames=0)
        self.screenshot('idea-saving-progress')
        click('ai')
        inputs(boot=1)
        self.expect('settings', boot=True, settle_frames=0)
        self.expect('settings', confirm='idea', settle_frames=0)
        saved = not bool(fault)
        if fault:
            self.expect('settings', idea_busy=False, idea_saved=False, idea_phase=6,
                        dialog_notice=1 if fault == 'record' else 2, settle_frames=0)
            self.screenshot('idea-error')
            self.tap_callback('confirm_idea', settle_frames=0)
            self.expect('settings', idea_busy=True, settle_frames=0)
            self.screenshot('idea-retry-progress')
            self.expect('settings', idea_busy=False, idea_saved=False, idea_phase=6, settle_frames=0)
            if fault in {'record', 'close'}:
                # The hidden format target falls through to the settings
                # control below it; the modal must ignore that event too.
                self.tap_callback('idea_format', settle_frames=0, expected_callback='setting_eco')
                self.expect('settings', confirm='idea', idea_busy=False, idea_saved=False, settle_frames=0)
                self.screenshot('idea-committed-copy-protected')
            if fault == 'io':
                self.tap_callback('idea_format', settle_frames=0)
                self.expect('settings', confirm='idea-format', dialog_notice=1, idea_busy=False, settle_frames=0)
                self.screenshot('idea-format-confirm')
                self.tap_callback('confirm_cancel', settle_frames=0)
                self.expect('settings', confirm='idea', idea_busy=False, idea_saved=False, settle_frames=0)
                self.tap_callback('idea_format', settle_frames=0)
                self.expect('settings', confirm='idea-format', settle_frames=0)
                self.tap_callback('confirm_eeprom', settle_frames=0)
                self.expect('settings', confirm='idea', idea_busy=True, settle_frames=0)
                self.screenshot('idea-format-save-progress')
                self.expect('settings', idea_busy=False, idea_saved=True, idea_phase=5, dialog_notice=0, settle_frames=0)
                self.screenshot('idea-format-saved')
                saved = True
        else:
            self.expect('settings', idea_busy=False, idea_saved=True, idea_phase=5, dialog_notice=0, settle_frames=0)
            self.screenshot('idea-saved-dialog')
        self.expect('settings', language=initial['language'], language_required=False, settle_frames=0)
        self.tap_callback('confirm_cancel', settle_frames=0)
        self.expect('settings', confirm='none', settle_frames=0)
        # Keep BOOT held across completion, modal dismissal and a touch/AI
        # navigation; its eventual release must not become a new shortcut.
        inputs(ai=1, boot=1)
        self.expect(ai=True, settle_frames=0)
        inputs(boot=1)
        self.expect('home', boot=True, settle_frames=0)
        inputs()
        self.expect('home', boot=False, settle_frames=0)
        time.sleep(0.5)
        self.expect('home', idea_saved=saved, settle_frames=5)
        time.sleep(0.9)  # Let the existing AI feedback chip uncover the badge.
        self.screenshot('idea-home-badge')
        self.report['idea'] = {'single_boot_settings': True, 'double_boot_confirmation': True,
            'cancel_preserves_page': True, 'busy_keys_consumed': True, 'held_modal_release_consumed': True,
            'saved_badge': saved, 'retry_after_failure': bool(fault), 'hardware_save_test_required': True}

    def keys(self):
        from PIL import Image
        control = self.output / 'system-input.txt'

        def inputs(ai=0, boot=0):
            temporary = control.with_suffix('.tmp')
            temporary.write_text(f'{ai} {boot} 0 1\n')
            temporary.replace(control)

        def enter():
            self.tap_callback('home_help')
            self.tap_callback('faq_keys_open')
            self.expect('keys', ai=False, boot=False, key_ai_test=0, key_boot_test=0)

        def press(name, route='keys', capture=False):
            inputs(**{name: 1})
            values = {name: True}
            if route == 'keys':
                values['key_' + name + '_test'] = 1
            self.expect(route, settle_frames=0, **values)
            if capture:
                path = self.screenshot(name + '-test-pressed')
                rect = (344, 6, 400, 10) if name == 'ai' else (80, 470, 136, 474)
                with Image.open(path) as frame:
                    pixels = list(frame.convert('RGB').crop(rect).getdata())
                    matches = sum(r > 220 and 60 < g < 150 and b < 100 for r, g, b in pixels) if name == 'ai' else sum(min(p) > 220 for p in pixels)
                    assert matches > len(pixels) * .85, (path, 'test feedback marker missing')
        def release(name, route='keys', capture=False):
            inputs()
            values = {name: False}
            if route == 'keys':
                values['key_' + name + '_test'] = 2
            self.expect(route, settle_frames=3, **values)
            if capture:
                self.screenshot(name + '-test-released')

        assert not any(str(n.get('bind', '')).startswith(('io_left_', 'io_right_')) for n in self.scene.objects)
        assert not any(n.get('text') == '扩展接口电平' for n in self.scene.objects)
        enter()
        self.screenshot('keys-idle')
        for name in ('ai', 'boot'):
            press(name, capture=True)
            release(name, capture=True)
            for _ in range(3):
                press(name)
                release(name)
        inputs(ai=1, boot=1)
        self.expect('keys', ai=True, boot=True, key_ai_test=1, key_boot_test=1, settle_frames=3)
        self.screenshot('both-test-pressed')
        inputs()
        self.expect('keys', ai=False, boot=False, key_ai_test=2, key_boot_test=2, settle_frames=3)
        self.settle(35)
        dismissed = self.screenshot('test-markers-dismissed')
        with Image.open(dismissed) as frame:
            for xy in ((372, 8), (108, 472)):
                assert max(frame.convert('RGB').getpixel(xy)) < 30, (xy, frame.getpixel(xy))
        # A release can be sampled during the touch navigation transaction.
        press('ai')
        inputs()
        self.back('help')
        self.expect('help', ai=False, settle_frames=8)
        self.back('home')
        # A held press belongs to the test page through its eventual release.
        for name in ('ai', 'boot'):
            enter()
            press(name)
            self.back('help')
            self.expect('help', **{name: True})
            release(name, 'help')
            self.expect('help', sleeping=False, settle_frames=8)
            self.back('home')
        # Both shortcuts resume immediately after the consumed test releases.
        press('boot', 'home')
        release('boot', 'settings')
        press('ai', 'settings')
        release('ai', 'home')
        press('ai', 'home')
        release('ai', 'sleep')
        self.expect('sleep', brightness=20, sleep_mode=1)
        self.tap_callback('sleep_wake', settle_frames=3)
        self.expect('home', sleeping=False)
        self.report['keys'] = {'test_press_release_and_repeated_clicks_stay_on_page': True,
            'raw_connector_panel_removed': True, 'each_key_requires_press_and_release_to_pass': True,
            'test_results_reset_on_reentry': True,
            'both_keys_together_consumed': True, 'feedback_markers_and_dismissal': True,
            'pending_release_on_touch_exit_consumed': True, 'held_test_release_consumed': True,
            'ai_home_and_sleep_restored': True, 'boot_settings_restored': True,
            'physical_keys_test_required': True}

    def question(self, number, name):
        # All four question/answer summaries are visible; actions open tools directly.
        self.expect("help")

    def imu(self, missing=False, haptics=True):
        self.expect("home", imu_available=not missing)
        positions = []
        for i in range(4):
            self.settle(20)
            state = self.trace.refresh()
            positions.append((state.get("imu_ball_x"), state.get("imu_ball_y")))
            if i in (0, 3):
                self.screenshot("imu-" + str(i))
        if not missing and len(set(positions)) < 2:
            raise AssertionError("Simulated acceleration did not move the home indicator")
        if not missing:
            self.tap_callback("imu_center", settle_frames=0)
            self.expect("home", settle_frames=0, imu_ball_x=19, imu_ball_y=19)
            self.screenshot("imu-centered")
        self.tap_callback("home_help")
        self.expect("help")
        count = self.trace.refresh().get("haptic_count", 0)
        if (count > 0) != haptics:
            raise AssertionError(f"Haptic preference mismatch: count={count}, enabled={haptics}")
        self.back("home")
        self.report["imu"] = {"missing":missing,"positions":positions,"haptics_enabled":haptics,"haptic_count":count}

    def audio(self, fault=False):
        self.expect("home")
        self.tap_callback("home_help")
        self.expect("help")
        self.screenshot("help-overview")
        self.tap_callback("faq_audio_open")
        self.expect("audio", audio_operation=0, audio_recorded=False)
        self.screenshot("audio-idle")
        self.tap_callback("audio_tone", settle_frames=0)
        if fault:
            self.trace.wait(lambda s: s.get("audio_error", 0) != 0 and s.get("audio_operation") == 0, "audio failure is reported")
            self.settle(30)
            self.screenshot("audio-error")
            self.back("help")
            return
        self.expect("audio", settle_frames=0, audio_operation=1)
        self.tap_callback("audio_record", settle_frames=0)
        self.expect("audio", settle_frames=0, audio_operation=1, audio_recorded=False)
        self.screenshot("speaker-playing")
        self.trace.wait(lambda s: s.get("audio_operation") == 0 and s.get("audio_last") == 1, "test tone completes")
        self.tap_callback("audio_record", settle_frames=0)
        self.expect("audio", settle_frames=0, audio_operation=2)
        self.trace.wait(lambda s: s.get("audio_level", 0) > 0, "live microphone level")
        self.settle(18)
        self.screenshot("microphone-recording")
        self.tap_callback("audio_tone", settle_frames=0)
        self.expect("audio", settle_frames=0, audio_operation=2)
        self.tap_callback("audio_record", settle_frames=0)
        partial = self.expect("audio", audio_operation=0, audio_recorded=True, audio_last=2)
        assert 0 < partial['audio_progress'] < 100, 'Stop must preserve a partial capture'
        self.screenshot("partial-recording-ready")
        self.tap_callback("audio_play", settle_frames=0)
        self.expect("audio", settle_frames=0, audio_operation=3, audio_recorded=True)
        self.screenshot("partial-recording-playback")
        self.trace.wait(lambda s: s.get("audio_operation") == 0 and s.get("audio_last") == 3, "partial recording playback completes")
        self.tap_callback("audio_record", settle_frames=0)
        self.expect("audio", settle_frames=0, audio_operation=2)
        self.trace.wait(lambda s: s.get("audio_operation") == 0 and s.get("audio_recorded"), "three-second recording completes")
        self.settle(25)
        self.screenshot("recording-ready")
        self.tap_callback("audio_play", settle_frames=0)
        self.expect("audio", settle_frames=0, audio_operation=3, audio_recorded=True)
        self.screenshot("recording-playback")
        self.trace.wait(lambda s: s.get("audio_operation") == 0 and s.get("audio_last") == 3, "recording playback completes")
        self.tap_callback("audio_play", settle_frames=0)
        self.expect("audio", settle_frames=0, audio_operation=3)
        self.back("help")
        self.expect("help", audio_operation=0, audio_recorded=False)
        self.tap_callback("faq_audio_open")
        self.expect("audio", audio_operation=0, audio_recorded=False)
        self.screenshot("audio-reentered")
        self.tap_callback("audio_record", settle_frames=0)
        self.expect("audio", settle_frames=0, audio_operation=2)
        self.back("help")
        self.expect("help", audio_operation=0, audio_recorded=False)
        self.back("home")
        self.report["audio"] = {"speaker_tone":True,"live_input":True,"record_and_playback":True,"stop_preserves_and_plays_partial":True,"leaving_stops_audio_and_discards_recording":True,"busy_commands_rejected":True}

    def eeprom_completed(self, starting_record, description):
        def completed(state):
            progress = self.trace.states[starting_record:]
            busy_seen = any(s.get("eeprom_busy") or s.get("eeprom_result") in (1, "BUSY", "busy") for s in progress)
            success = not state.get("eeprom_busy") and state.get("eeprom_result") in (2, "OK", "ok", "success")
            return busy_seen and success
        state = self.trace.wait(completed, description)
        self.report.setdefault("eeprom_operations", []).append({"description": description, "busy_observed": True, "completed": state})
        self.settle()
        return state

    def check_focus_motion(self, bind):
        from PIL import Image
        x, y, width, height = self.scene.image_bounds(bind)
        crop = (round(x), round(y), round(x + width), round(y + height))
        hashes = []
        paths = []
        for sample in range(7):
            path = self.screenshot(f"focus-{sample}")
            with Image.open(path) as image:
                region = image.convert('RGB').crop(crop)
                pixels = list(region.getdata())
                red = sum(r > 140 and r > g * 1.6 and r > b * 1.6 for r, g, b in pixels)
                ink = sum(max(pixel) < 90 for pixel in pixels)
                if red < 20 or ink < 250:
                    raise AssertionError(f'Focus lens is missing: frame={path}, red={red}, ink={ink}')
                hashes.append(hashlib.sha256(region.tobytes()).hexdigest())
            paths.append(str(path))
            self.settle(33)
        if len(set(hashes)) < 2:
            raise AssertionError(f"Focus region did not animate: bind={bind}, crop={crop}")
        self.report["motion"] = {"bind": bind, "native_crop": crop, "distinct_frames": len(set(hashes)), "hashes": hashes, "frames": paths}

    def full(self, focus_bind, reference_qr):
        self.expect("home", profile_count=9, profile_order=[0, 8, 1, 2, 3, 4, 5, 6, 7])
        self.trace.wait(lambda s: s.get("camera_module") == 2 and s.get("interact_module") == 2, "both simulated module descriptors recognized")
        self.settle(30)
        self.screenshot("home")
        self.check_focus_motion(focus_bind)

        self.tap_callback("home_help")
        self.expect("help")
        self.screenshot("faq")
        self.question(1, "module")
        self.tap_callback("faq_module_open")
        self.expect("eeprom", profile_count=9)
        self.screenshot("eeprom")
        for profile, fixed_slot in ((8, 1), (0, 0), (7, 2), (1, 2)):
            self.tap_callback("eeprom_profile_open")
            self.expect("eeprom_picker")
            offset = 0
            if profile == 7:
                self.screenshot("eeprom-nine-profiles-top")
                self.call("drag", {"x1": 240, "y1": 430, "x2": 240, "y2": 100})
                self.settle(45)
                # A genuine drag clamps to the authored end of the list; the
                # callback item below independently proves the touched row.
                offset = 9 * 62 - 376
                self.screenshot("eeprom-nine-profiles-bottom")
            self.tap_callback("eeprom_profile_select", item=[0, 8, 1, 2, 3, 4, 5, 6, 7].index(profile), list_offset=offset)
            self.expect("eeprom", eeprom_profile=profile, eeprom_slot=fixed_slot)
            if fixed_slot == 2:
                self.tap_callback("eeprom_read")
                self.expect("eeprom", confirm="none", eeprom_busy=False, eeprom_slot=2)
                self.tap_callback("eeprom_write")
                self.expect("eeprom", confirm="none", eeprom_busy=False, eeprom_slot=2)
                self.screenshot("eeprom-interface-required")
                self.tap_callback("eeprom_slot_left")
                self.expect("eeprom", eeprom_slot=0)
                self.tap_callback("eeprom_slot_right")
                fixed_slot = 1
                self.expect("eeprom", eeprom_slot=1)
            else:
                self.tap_callback("eeprom_slot_right" if fixed_slot == 0 else "eeprom_slot_left")
                self.expect("eeprom", eeprom_slot=fixed_slot)
            self.trace.refresh()
            first_record = len(self.trace.states)
            self.tap_callback("eeprom_write", settle_frames=0)
            confirmed = self.expect("eeprom", settle_frames=0, eeprom_profile=profile, confirmed_profile=profile,
                                    eeprom_slot=fixed_slot, confirmed_slot=fixed_slot, confirm="eeprom", dialog_notice=1)
            self.screenshot(f"eeprom-confirm-{profile}")
            self.tap_callback("confirm_cancel", settle_frames=0)
            cancelled = self.expect("eeprom", confirm="none", eeprom_busy=False)
            recent = self.trace.states[first_record:]
            if any(state.get("eeprom_busy") for state in recent):
                raise AssertionError("Cancelling confirmation started an EEPROM operation")
            self.report.setdefault("eeprom_target_confirmations", []).append({"profile": profile, "slot": fixed_slot,
                "confirmed": confirmed, "cancelled": cancelled})
        self.trace.refresh()
        starting_record = len(self.trace.states)
        self.tap_callback("eeprom_read")
        self.eeprom_completed(starting_record, "host EEPROM read result")
        self.screenshot("eeprom-read")
        self.tap_callback("eeprom_write")
        self.expect("eeprom", confirm="eeprom")
        self.trace.refresh()
        starting_record = len(self.trace.states)
        self.tap_callback("confirm_eeprom", settle_frames=0)
        busy = self.expect("eeprom", settle_frames=0, eeprom_busy=True, eeprom_writing=True)
        self.tap_callback("back", settle_frames=0)
        after_back = self.expect("eeprom", settle_frames=0, eeprom_busy=True, eeprom_writing=True)
        self.tap_callback("eeprom_read", settle_frames=0)
        after_read = self.expect("eeprom", settle_frames=0, eeprom_busy=True, eeprom_writing=True, toast_notice=1)
        self.tap_callback("eeprom_slot_left", settle_frames=0)
        after_slot = self.expect("eeprom", settle_frames=0, eeprom_busy=True, eeprom_slot=1)
        self.tap_callback("eeprom_profile_open", settle_frames=0)
        after_picker = self.expect("eeprom", settle_frames=0, eeprom_busy=True, eeprom_profile=1)
        self.report["eeprom_busy_guards"] = {"confirmed": busy, "back_rejected": after_back,
            "read_rejected": after_read, "slot_rejected": after_slot, "picker_rejected": after_picker}
        self.screenshot("eeprom-writing-safety")
        self.eeprom_completed(starting_record, "host-only EEPROM write/readback result")
        self.expect("eeprom", eeprom_busy=False, eeprom_writing=True, eeprom_result=2)
        self.screenshot("eeprom-written-host-only")
        self.back("help")

        self.question(2, "keys")
        self.tap_callback("faq_keys_open")
        self.expect("keys")
        self.screenshot("keys")
        deadline = time.monotonic() + 5
        sequence = []
        while time.monotonic() < deadline:
            value = self.trace.refresh()
            sequence.append((bool(value.get("ai")), bool(value.get("boot"))))
            if any(a for a, _ in sequence) and any(b for _, b in sequence) and len(set(sequence)) > 1:
                break
            self.settle(12)
        else:
            raise AssertionError(f"Simulated AI/BOOT input sequence did not update: {sequence}")
        self.report["key_sequence"] = sequence
        self.screenshot("keys-active")
        self.back("help")

        self.question(3, "storage")
        self.tap_callback("faq_storage_open")
        value = self.expect("storage", storage_valid=True)
        total, free = int(value.get("storage_total", 0)), int(value.get("storage_free", -1))
        if not (total > 0 and 0 <= free <= total):
            raise AssertionError(f"Invalid native storage totals: total={total}, free={free}")
        self.screenshot("storage")
        self.tap_callback("storage_files")
        self.expect("files")
        self.screenshot("files")
        self.tap_callback("file_select", item=1)
        untouched = self.expect("files", selected_file=-1, file_count=3)
        self.tap_callback("file_select", item=2)
        self.expect("files", selected_file=-1, file_count=3)
        self.report["files_are_information_only"] = untouched
        self.screenshot("files-information-only")
        self.tap_callback("file_select", item=0)
        self.expect("files", selected_file=-1, file_count=1)
        self.screenshot("files-folder")
        self.tap_callback("file_select", item=0)
        self.expect("files", selected_file=-1, file_count=1)
        self.tap_callback("detail_help")
        self.expect("help", question=3, file_count=1)
        self.back("files")
        self.expect("files", selected_file=-1, file_count=1)
        self.screenshot("files-folder-after-help")
        self.tap_callback("back")
        self.expect("files", file_count=3, selected_file=-1)
        self.tap_callback("nand_refresh")
        self.expect("files", file_count=3, selected_file=-1)
        self.tap_callback("nand_up")
        self.expect("files", file_count=3, selected_file=-1)
        self.back("storage")
        self.back("help")
        self.back("home")

        self.tap_callback("home_community")
        self.expect("community")
        qr_frame = self.screenshot("community")
        if reference_qr:
            from PIL import Image
            import zxingcpp
            original = zxingcpp.read_barcodes(Image.open(reference_qr))
            rendered = zxingcpp.read_barcodes(Image.open(qr_frame))
            if not original or not rendered or rendered[0].text != original[0].text:
                raise AssertionError("Native community QR does not match the supplied reference")
            self.report["qr"] = {"reference": str(reference_qr), "native_frame": str(qr_frame), "same_payload": True, "payload_sha256": hashlib.sha256(original[0].text.encode()).hexdigest()}
        self.back("home")

        self.tap_callback("home_camera")
        self.expect("camera")
        self.trace.wait(lambda s: s.get("camera_available") is True, "simulated camera preview ready")
        self.settle()
        self.screenshot("camera")
        for name in ("camera_flip", "camera_flash", "camera_capture"):
            self.tap_callback(name)
        self.screenshot("camera-controls")
        self.back("home")
        self.tap_callback("home_interact")
        start = self.expect("interact")
        self.trace.wait(lambda s: s.get("interact_available") is True, "simulated interaction module ready")
        leds = int(start.get("leds", 0))
        for index in range(6):
            self.tap_callback(f"led_{index}")
            leds ^= 1 << index
            self.expect("interact", leds=leds)
        self.screenshot("six-led-controls")
        self.tap_callback("detail_help")
        self.expect("help", leds=leds, interact_available=True)
        self.screenshot("interact-help")
        self.back("interact")
        restored_interact = self.expect("interact", leds=leds, interact_available=True)
        self.screenshot("interact-after-help")
        self.report["interact_help_restoration"] = restored_interact
        self.tap_callback("ir_send")
        self.screenshot("infrared-feedback")
        self.back("home")
        self.screenshot("home-returned")

    def missing(self, modules):
        self.expect("home", profile_count=9, profile_order=[0, 8, 1, 2, 3, 4, 5, 6, 7])
        self.settle(75)
        state = self.trace.refresh()
        expected_camera = 3 if modules == "error" else 2 if modules in {"camera", "both"} else 0
        expected_interact = 3 if modules == "error" else 2 if modules in {"interact", "both"} else 0
        if (state.get("camera_module"), state.get("interact_module")) != (expected_camera, expected_interact):
            raise AssertionError(f"Unexpected recognition state for FACTORY_SIM_MODULES={modules}: {state}")
        self.screenshot("home-module-state")
        for callback, route in (("home_camera", "camera"), ("home_interact", "interact")):
            self.tap_callback(callback)
            self.expect(route)
            self.screenshot(route + "-module-state")
            self.tap_callback("detail_help")
            self.expect("help")
            self.screenshot(route + "-unready-help")
            self.back(route)
            self.screenshot(route + "-after-help")
            self.back("home")
        self.tap_callback("home_help")
        self.expect("help")
        self.screenshot("faq-with-missing-module")
        self.back("home")
        self.report["module_state"] = state

    def storage(self):
        from PIL import Image
        self.tap_callback("home_help")
        self.expect("help")
        self.tap_callback("faq_storage_open")
        self.expect("storage", storage_valid=True)
        index = next(i for i, obj in enumerate(self.scene.objects) if obj.get("name") == "storage_progress")
        x, y, _, height = self.scene.bounds(index)
        span = self.scene.objects[index]["w"]["max"]
        for name in ("storage-first", "storage-refreshed"):
            state = self.trace.refresh()
            expected = max(1, int(span * (state["storage_total"] - state["storage_free"]) / state["storage_total"]))
            frame = Image.open(self.screenshot(name)).convert("RGB")
            pixels = [frame.getpixel((int(x) + i, int(y + height / 2))) for i in range(span)]
            actual = sum(r > 220 and g < 140 and b < 100 for r, g, b in pixels)
            if abs(actual - expected) > 1:
                raise AssertionError(f"Capacity bar mismatch: {actual} vs {expected}")
            self.tap_callback("nand_refresh")
            self.expect("storage", storage_valid=True)
        self.report["storage_progress_matches_capacity"] = True

    def storage_error(self):
        self.expect("home")
        self.tap_callback("home_help")
        self.expect("help")
        self.question(3, "storage")
        self.tap_callback("faq_storage_open")
        self.expect("storage", storage_valid=True)
        self.tap_callback("storage_files")
        self.expect("files", file_count=0, selected_file=-1)
        self.screenshot("files-read-error")
        self.tap_callback("nand_refresh")
        self.expect("files", file_count=0, selected_file=-1)
        self.screenshot("files-refresh-error")
        self.back("storage")
        self.screenshot("storage-capacity-after-scan-error")

    def first_use(self, input_sequence):
        self.expect("home", guide_step=1)
        self.tap_callback("home_interact")
        self.expect("interact", guide_step=1, interact_available=True)
        self.settle(70)
        self.expect("interact", guide_step=1)
        self.screenshot("guide-step-1")
        self.tap_callback("ir_send")
        self.expect("interact", guide_step=1)

        def tap_status(expected_step, leds):
            x, y, width, height = self.scene.image_bounds("key_l")
            point = {"x": round(x + width / 2), "y": round(y + height / 2)}
            self.call("tap", point)
            self.report["taps"].append({"callback": None, "point": point, "bounds_source": "native_scene", "purpose": "read-only touch status must not act as physical touch"})
            self.settle(22)
            self.expect("interact", guide_step=expected_step, leds=leds)

        leds = int(self.trace.refresh().get("leds", 0))
        tap_status(1, leds)
        self.trace.refresh()
        start = len(self.trace.states)
        self.tap_callback("led_5", settle_frames=0)
        self.trace.wait(lambda state: state.get("route") == "interact" and state.get("guide_step", 0) >= 2, "acknowledged LED operation advances first-use guide")
        self.trace.refresh()
        if not any(state.get("guide_step") == 2 for state in self.trace.states[start:]):
            raise AssertionError("First-use guide skipped the touch instruction")
        if input_sequence:
            self.expect("interact", guide_step=3)
            self.screenshot("guide-complete")
            expected = 3
        else:
            self.expect("interact", guide_step=2, leds=leds ^ 32)
            self.screenshot("guide-step-2")
            tap_status(2, leds ^ 32)
            self.screenshot("screen-tap-keeps-step-2")
            expected = 2
        self.tap_callback("detail_help")
        self.expect("help", guide_step=expected)
        self.back("interact")
        self.expect("interact", guide_step=expected)
        self.screenshot("guide-after-help")
        self.back("home")
        self.tap_callback("home_interact")
        self.expect("interact", guide_step=expected)
        self.screenshot("guide-after-home")
        self.tap_callback("led_4")
        self.expect("interact", guide_step=expected)
        self.report["first_use"] = {"simulated_physical_inputs": bool(input_sequence), "final_step": expected, "progress_preserved": True, "screen_touch_does_not_complete_guide": not input_sequence}


def load_client(component):
    path = component / "tools/sim_bridge/rpc_client.py"
    specification = importlib.util.spec_from_file_location("factory_gsp_rpc_client", path)
    if not specification or not specification.loader:
        raise RuntimeError(f"Cannot load official GSP RPC client: {path}")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


@contextmanager
def launch(args, manifest, component, output, report, environment):
    run_context = tempfile.TemporaryDirectory(prefix="factory-ui-")
    run = Path(run_context.name)
    ready = run / "ready.json"
    api_port, backend_port = reserve_port(), reserve_port()
    api_sidecar = Path(manifest["bundle"]).parent / "bundle_gsp.api.json"
    command = [
        str(args.python), "-m", "gsp.execute", "--version", "1.12.1", "sim",
        "--bundle", manifest["bundle"], "--frames", "0", "--headless",
        "--backend-required",
        "--backend-listen", f"tcp://127.0.0.1:{backend_port}",
        "--api-listen", f"tcp://127.0.0.1:{api_port}",
        "--api-json", str(api_sidecar), "--ready-file", str(ready),
    ]
    trace = output / "native-trace.jsonl"
    if trace.exists():
        trace.unlink()
    environment["FACTORY_SIM_TRACE_PATH"] = str(trace)
    host_log = (output / "native-simulator.log").open("w")
    backend_log = (output / "native-backend.log").open("w")
    host = backend = None
    info = {}
    report["launch"] = {"host": command, "environment": {key: value for key, value in environment.items() if key.startswith("FACTORY_SIM_")}, "host_pid": None, "backend_pid": None}
    try:
        host = subprocess.Popen(command, env=environment, stdout=host_log, stderr=subprocess.STDOUT, start_new_session=True)
        report["launch"]["host_pid"] = host.pid
        deadline = time.monotonic() + args.startup_timeout
        while time.monotonic() < deadline:
            if host.poll() is not None:
                raise RuntimeError(f"Native host exited {host.returncode}; inspect {output / 'native-simulator.log'}")
            try:
                info = json.loads(ready.read_text())
            except (FileNotFoundError, json.JSONDecodeError):
                pass
            if info.get("backend") and info.get("api"):
                break
            time.sleep(0.05)
        else:
            raise RuntimeError(f"Native host readiness timed out; inspect {output / 'native-simulator.log'}")
        backend_command = [manifest["executable"], "--endpoint", info["backend"], "--duration-ms", str(round(args.backend_duration * 1000))]
        backend = subprocess.Popen(backend_command, env=environment, stdout=backend_log, stderr=subprocess.STDOUT, start_new_session=True)
        report["launch"].update({"backend": backend_command, "backend_pid": backend.pid, "ready": info, "backend_duration_seconds": args.backend_duration})
        endpoint = urlparse(info["api"])
        client = load_client(component)
        reader = TraceReader(trace)
        with client.connect(host=endpoint.hostname, port=endpoint.port) as api:
            reader.wait(lambda state: state.get("route"), "native controller startup", timeout=args.startup_timeout)
            backend_ready = time.monotonic()
            yield api, reader
        # The published 1.5.1 bridge can classify SIGTERM-interrupted select()
        # as a transport failure. A successful walkthrough uses its supported
        # duration limit, keeping the simulator alive through native deinit.
        # Signals remain emergency cleanup for failed/interrupted tests only.
        deadline = backend_ready + args.backend_duration + 10
        while backend.poll() is None:
            if time.monotonic() >= deadline:
                raise RuntimeError("Native backend exceeded its configured duration and deinit allowance")
            time.sleep(0.1)
        report["launch"]["backend_natural_exit"] = True
    finally:
        stop_owned(backend)
        stop_owned(host, info.get("pid"))
        host_log.close()
        backend_log.close()
        report["launch"].update({"host_exit": host.returncode if host else None, "backend_exit": backend.returncode if backend else None})
        run_context.cleanup()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True, help="Generated native work-copy root")
    parser.add_argument("--output", type=Path, help="Reusable output directory (default: .codex-runs/ui-current/SCENARIO-LANGUAGE)")
    parser.add_argument("--python", type=Path, default=Path(sys.executable), help="Python with pinned esp-gsp-tools installed")
    parser.add_argument("--component-dir", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--scene", type=Path)
    parser.add_argument("--env", action="append", default=[], metavar="KEY=VALUE", help="Repeatable FACTORY_SIM_* host-only mock configuration")
    parser.add_argument("--scenario", choices=("auto", "full", "missing", "storage", "storage-error", "first-use", "audio", "imu", "system", "settings", "feedback", "keys", "idea", "home-colors", "home-idle", "camera-port", "camera-vision", "small-fixes", "vibe", "language", "welcome", "usb-power", "interact-input", "smoke"), default="smoke")
    parser.add_argument("--welcome-choice", choices=("zh", "en"), default="zh", help="Card tapped on the first-run language step")
    parser.add_argument("--focus-bind", default="home_focus")
    parser.add_argument("--reference-qr", type=Path)
    parser.add_argument("--startup-timeout", type=float, default=45)
    parser.add_argument("--backend-duration", type=float, help="Natural native backend lifetime in seconds (default: full120, missing30, smoke5)")
    parser.add_argument("--build", action="store_true", help="Build the native backend before walking it; never flashes")
    args = parser.parse_args()
    project = args.project.resolve()
    component = (args.component_dir or project / "managed_components/espressif__esp-gsp").resolve()
    manifest_path = (args.manifest or project / "build-sim/factory_backend-Release.json").resolve()
    scene_path = (args.scene or project / "components/app_factory/ui/main.json").resolve()
    environment = dict(os.environ)
    environment.update({"FACTORY_SIM_MODULES": "both", "FACTORY_SIM_INPUT_SEQUENCE": "1",
                        "FACTORY_SIM_LANGUAGE": "none" if args.scenario == "welcome" else "en"})
    for pair in args.env:
        key, separator, value = pair.partition("=")
        if not separator or not re.fullmatch(r"FACTORY_SIM_[A-Z0-9_]+", key):
            parser.error("--env accepts FACTORY_SIM_* KEY=VALUE pairs")
        environment[key] = value
    locale = environment["FACTORY_SIM_LANGUAGE"]
    if locale not in {"zh", "zh-CN", "en", "en-US", "none"}:
        parser.error("FACTORY_SIM_LANGUAGE must be zh, zh-CN, en, en-US or none")
    if (locale == "none") != (args.scenario == "welcome"):
        parser.error("FACTORY_SIM_LANGUAGE=none (reset Vibe Mode) belongs to the welcome scenario only")
    language = "zh" if locale.startswith("zh") else "en"
    modules = environment["FACTORY_SIM_MODULES"]
    if modules not in {"none", "camera", "interact", "both", "error"}:
        parser.error("FACTORY_SIM_MODULES must be none, camera, interact, both or error")
    scenario = args.scenario if args.scenario != "auto" else ("full" if modules == "both" else "missing")
    if scenario == "home-idle":
        environment["FACTORY_SIM_INPUT_SEQUENCE"] = "0"
    if scenario == 'full':
        # Keep the simulated write busy until all real pointer guard probes
        # have reached the backend, including on a loaded development host.
        environment.setdefault('FACTORY_SIM_EEPROM_DELAY_MS', '3000')
    if args.backend_duration is None:
        args.backend_duration = {"full": 120, "missing": 30, "storage": 20, "storage-error": 30, "first-use": 30, "audio": 55, "imu": 20, "system": 40, "camera-port": 35, "camera-vision": 45, "settings": 30, "feedback": 15, "keys": 55, "idea": 35, "home-colors": 15, "home-idle": 25, "small-fixes": 60, "vibe": 15, "language": 20, "welcome": 20, "usb-power": 20, "interact-input": 60, "smoke": 5}[scenario]
    if args.backend_duration <= 0:
        parser.error("--backend-duration must be positive")
    if scenario in {"full", "storage", "system", "feedback", "keys", "home-colors", "small-fixes", "camera-port"}:
        try:
            importlib.import_module("PIL.Image")
            if scenario == "full":
                importlib.import_module("zxingcpp")
        except ImportError as error:
            parser.error(f"UI prerequisites unavailable: {error}. No simulator was started.")
    output_language = args.welcome_choice if scenario == "welcome" else language
    output = (args.output or Path(__file__).resolve().parents[1] / ".codex-runs/ui-current" / f"{scenario}-{output_language}").resolve()
    output.mkdir(parents=True, exist_ok=True)
    clear_owned_output(output)
    if scenario in {'system', 'feedback', 'keys', 'idea', 'welcome'}:
        control = output / 'system-input.txt'
        control.write_text('0 0 0 1\n')
        environment['FACTORY_SIM_SYSTEM_INPUT'] = str(control)
    if scenario in {'home-colors', 'small-fixes'}:
        environment['FACTORY_SIM_INPUT_SEQUENCE'] = '0'
        control = output / 'module-input.txt'
        control.write_text('0 0\n')
        environment['FACTORY_SIM_MODULE_INPUT'] = str(control)
    if scenario == 'camera-port':
        control = output / 'camera-link.txt'
        control.write_text('1')
        environment['FACTORY_SIM_CAMERA_LINK'] = str(control)
    if scenario == 'usb-power':
        environment['FACTORY_SIM_USB_POWER_ONLY'] = '1'
    if scenario in {'interact-input', 'full'}:
        # Manual LED assertions require released pads. Keep full's separate
        # AI/BOOT sequence while pinning only the interaction-board inputs;
        # timed pad releases otherwise clear LED 4/5 during Help restoration.
        if scenario == 'interact-input':
            environment['FACTORY_SIM_INPUT_SEQUENCE'] = '0'
        control = output / 'interact-input.txt'
        control.write_text('0 0 0 50 0 0\n')
        environment['FACTORY_SIM_INTERACT_INPUT'] = str(control)
    report = {"language": language, "scope": "Native host simulator; no device or hardware EEPROM writes", "scenario": scenario, "status": "running", "api_readback_limit": "Control channel inspect_object is compiled metadata; state assertions use read-only native host trace and visual evidence uses native 480x480 PNGs", "api_calls": [], "taps": [], "state_assertions": [], "screenshots": []}
    report_path = output / "report.json"
    try:
        version = re.search(r"^version:\s*['\"]?([^\s'\"]+)", (component / "idf_component.yml").read_text(), re.MULTILINE)
        if not version or version.group(1) != "1.12.1":
            raise AssertionError("This walkthrough requires the application's pinned GSP 1.12.1")
        if args.build:
            command = [str(args.python), str(component / "tools/sim_bridge/build.py"), "--project", str(project / "components/app_factory/host"), "--component-dir", str(component), "--build-dir", str(project / "build-sim")]
            with (output / "native-build.log").open("w") as log:
                subprocess.run(command, env=environment, stdout=log, stderr=subprocess.STDOUT, check=True)
            report["build_command"] = command
        manifest = json.loads(manifest_path.read_text())
        api_path = Path(manifest["bundle"]).parent / "bundle_gsp.api.json"
        scene = NativeScene(project, scene_path, api_path)
        callbacks = set(scene.callback_names.values())
        if scenario != "smoke":
            absent = REQUIRED_CALLBACKS - callbacks
            if absent:
                raise AssertionError(f"Updated UI is not ready or native bundle is stale; missing callbacks: {sorted(absent)}")
            forbidden = {"file_delete", "confirm_delete", "eeprom_prev", "eeprom_next"} & callbacks
            if forbidden or "file" in PAGE_LAYERS:
                raise AssertionError(f"Removed preview/delete or cycling controls remain: {sorted(forbidden)}")
        report["artifacts"] = {"project": str(project), "scene": str(scene_path), "scene_sha256": digest(scene_path), "manifest": str(manifest_path), "bundle": manifest["bundle"], "bundle_sha256": digest(manifest["bundle"]), "backend": manifest["executable"], "backend_sha256": digest(manifest["executable"])}
        with launch(args, manifest, component, output, report, environment) as (api, trace):
            walk = Walkthrough(api, scene, trace, output, report)
            capabilities = walk.call("capabilities")
            report["capabilities"] = capabilities
            if capabilities.get("runtime_version") != "1.12.1" or (capabilities.get("width"), capabilities.get("height")) != (480, 480):
                raise AssertionError(f"Incorrect native runtime: {capabilities}")
            walk.call("subscribe", {"events": ["callback", "log", "wasi_log"]})
            walk.settle(60)
            walk.expect("welcome" if scenario == "welcome" else "home", language=language)
            if scenario == "smoke":
                walk.screenshot("smoke-home")
            elif scenario == "home-idle":
                walk.expect("home", home_idle=False, sleeping=False)
                trace.wait(lambda state: state.get("home_idle"), "home idle after 15 seconds", timeout=20)
                walk.expect("home", home_idle=True, sleeping=False, settle_frames=0)
                walk.tap_callback("home_help")
                walk.expect("help", home_idle=False, sleeping=False)
            elif scenario == "missing":
                walk.missing(modules)
            elif scenario == "storage":
                walk.storage()
            elif scenario == "storage-error":
                walk.storage_error()
            elif scenario == "imu":
                walk.imu(environment.get("FACTORY_SIM_IMU") == "missing", environment.get("FACTORY_SIM_HAPTICS") != "0")
            elif scenario == "system":
                walk.system()
            elif scenario == "usb-power":
                walk.usb_power()
            elif scenario == "interact-input":
                walk.interact_input()
            elif scenario == "camera-vision":
                walk.camera_vision()
            elif scenario == "camera-port":
                walk.camera_port()
            elif scenario == "settings":
                walk.settings_entry()
            elif scenario == "feedback":
                walk.feedback()
            elif scenario == "keys":
                walk.keys()
            elif scenario == "idea":
                fault = environment.get("FACTORY_SIM_IDEA_ERROR")
                if not fault and environment.get("FACTORY_SIM_LANGUAGE_RESET_ERROR"):
                    fault = "record"
                walk.idea(fault)
            elif scenario == "vibe":
                walk.vibe()
            elif scenario == "language":
                walk.language(environment.get("FACTORY_SIM_LANGUAGE_ERROR"))
            elif scenario == "welcome":
                walk.welcome(args.welcome_choice, environment.get("FACTORY_SIM_LANGUAGE_ERROR"))
            elif scenario == "small-fixes":
                walk.small_fixes()
            elif scenario == "home-colors":
                walk.home_colors()
            elif scenario == "audio":
                walk.audio(bool(environment.get("FACTORY_SIM_AUDIO_ERROR")))
            elif scenario == "first-use":
                walk.first_use(environment.get("FACTORY_SIM_INPUT_SEQUENCE") == "1")
            else:
                reference_qr = args.reference_qr.resolve() if args.reference_qr else scene_path.parent / (
                    "assets/first_use/support-qr-original.png" if language == "zh" else "assets/community-qr-en-original.png")
                if not reference_qr.is_file():
                    raise AssertionError("Full walkthrough needs the original QR; supply --reference-qr")
                walk.full(args.focus_bind, reference_qr)
            report["unconsumed_notifications"] = api.notifications
        if report["launch"].get("backend_exit") != 0:
            raise AssertionError(f"Native backend did not shut down cleanly: {report['launch']}")
        report["status"] = "passed"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "scenario": scenario, "taps": len(report["taps"]), "screenshots": len(report["screenshots"]), "report": str(report_path)}))


if __name__ == "__main__":
    main()

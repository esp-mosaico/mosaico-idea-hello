#!/usr/bin/env python3
"""Run checks for named files or one behavior; keep full acceptance explicit."""
import argparse
from collections import deque
from fnmatch import fnmatchcase
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TEST_DIR = Path('components/app_factory/host/tests')
GROUPS = {
    # Keep the public runner independent of ESP-IDF, external components and hardware.
    'ci': [
        'activity', 'activity_input', 'activity_navigation', 'audio', 'build_metadata',
        'camera_orientation', 'camera_ownership', 'camera_port', 'camera_preview', 'camera_probe',
        'camera_view', 'component_reuse', 'diagnostics', 'eeprom_wire', 'files_catalog', 'home_idle', 'idea_device',
        'idea_rpc', 'idea_worker', 'imu', 'interact_view', 'locale', 'magnetic_lifecycle',
        'module_discovery', 'module_lifecycle', 'navigation', 'page_ownership', 'scene', 'shutdown',
        'sleep_lifecycle', 'startup_gate', 'storage_mount', 'system', 'ui_lifecycle', 'usb_nand', 'vision',
    ],
    'vision': ['vision'], 'keys': ['system'],
    'power': ['system', 'sleep_lifecycle', 'home_idle'], 'i2c': ['i2c_lifecycle', 'i2c_probe'],
    'display': ['display_power', 'home_idle'],
    'modules': ['module_descriptor', 'module_discovery', 'module_lifecycle'],
    'capacity': ['storage_usage'], 'storage': ['storage_usage', 'storage_mount', 'usb_nand'],
    'files': ['files_catalog'], 'idea': ['idea_save', 'idea_device', 'idea_worker'],
    'camera': ['camera_power', 'camera_probe', 'camera_preview', 'camera_ownership', 'camera_port', 'camera_view', 'camera_orientation', 'camera_sensor_trace'],
    'audio': ['audio'], 'imu': ['imu'], 'eeprom': ['eeprom_wire'],
    'locale': ['locale'], 'system': ['system'], 'ui': ['scene', 'navigation', 'interact_view'],
    'startup': ['startup_gate', 'ui_lifecycle', 'restart_lifecycle'],
    'activity': ['activity', 'activity_input', 'activity_navigation', 'activity_watch', 'magnetic_lifecycle'],
}
BACKEND = 'camera_ownership camera_port camera_probe diagnostics eeprom_wire files_catalog idea_worker module_discovery module_lifecycle page_ownership startup_gate shutdown'.split()
# Component-relative paths below become rooted patterns; shared inputs retain
# all consumers. Use --test for a known smaller change in a shared source file.
COMPONENT_INPUTS = {
    'factory_backend.*': BACKEND,
    'app_factory.c': ['locale', 'ui_lifecycle', 'camera_view', 'camera_orientation', 'navigation', 'interact_view', 'activity_navigation', 'home_idle'],
    'factory_camera_facing.h': ['camera_view', 'camera_orientation'],
    'include/app_factory.h': ['ui_lifecycle'],
    'factory_audio.*': ['audio'], 'factory_imu.*': ['imu'],
    'factory_system.*': ['system', 'sleep_lifecycle'],
    'factory_power.*': ['system', 'sleep_lifecycle'],
    'factory_camera_power.inc': ['camera_power'],
    'factory_camera_preview.*': ['camera_preview'],
    'factory_camera_probe.*': ['camera_probe'],
    'factory_camera_sensor_trace.inc': ['camera_sensor_trace', 'camera_dma'],
    'factory_interact_input*': ['interact_input', 'module_lifecycle'],
    'factory_touch_probe.inc': ['interact_input'],
    'factory_touch_driver.inc': ['interact_input'],
    'factory_touch_cleanup.inc': ['interact_input'],
    'factory_diagnostics.*': ['diagnostics', 'camera_probe', 'idea_rpc', 'ui_lifecycle'],
    'factory_eeprom_profiles.*': ['eeprom_wire', 'locale'],
    'factory_storage.*': ['storage_mount', 'nand_quad', 'files_catalog', 'usb_nand'],
    'factory_storage_volume.*': ['storage_usage'],
    'factory_storage_cache.*': ['storage_cache', 'storage_mount'],
    'factory_nand_options.h': ['storage_cache', 'idea_save', 'idea_device'],
    'factory_lfs_usage.inc': ['storage_usage', 'storage_interop'],
    'factory_idea_device.c': ['idea_device'],
    'factory_idea_save.*': ['idea_save', 'idea_device', 'idea_worker'],
    'factory_idea_assets.inc': ['idea_save'],
    'factory_idea_stream.h': ['idea_save'],
    'factory_identity.h': ['idea_save', 'idea_device', 'locale'],
    'factory_locale*': ['locale'], 'factory_theme.inc': ['scene'],
    'factory_motion_bg.*': ['vision'], 'factory_vision.*': ['vision'],
    'ui/locales/*': ['locale', 'scene'], 'ui/main.json': ['scene', 'locale'],
    'ui/fonts/*': ['locale'], 'ui/assets/*': ['scene'],
}
TOOL_INPUTS = {
    '.github/workflows/ci.yml': GROUPS['ci'],
    'CMakeLists.txt': ['build_metadata'],
    'sdkconfig*.defaults': ['build_metadata'],
    'partitions.csv': ['build_metadata'],
    'main/main.c': ['restart_lifecycle', 'startup_gate', 'build_metadata'],
    'main/CMakeLists.txt': ['restart_lifecycle', 'build_metadata'],
    'tools/package_manifest.py': ['build_metadata'],
    'tools/sync_factory_workcopy.py': ['build_metadata'],
    'tools/check_firmware_size.py': ['build_metadata'],
    'tools/factory_paths.py': ['build_metadata', 'component_reuse', 'module_descriptor', 'nand_quad'],
    'tools/cmake/interact_input.*': ['interact_input'],
    'tools/check.py': ['build_metadata'],
    'tools/generate_factory_scene.py': ['scene', 'locale'],
    'tools/generate_factory_assets.py': ['locale', 'scene'],
    'tools/generate_module_icons.py': ['locale'],
    'tools/generate_idea_presentation.py': ['idea_save'],
    'tools/extend_littlefs.py': ['storage_usage', 'storage_interop'],
    'tools/cmake/littlefs_metadata.cmake': ['storage_usage', 'storage_interop'],
    'tools/check_dependencies.py': ['build_metadata'],
    'tools/cmake/dependencies.cmake': ['build_metadata'],
    'tools/cmake/version.cmake': ['build_metadata'],
    'mosaico-ideas.json': ['idea_save', 'locale'],
    'assets/idea-icons/*': ['idea_save'],
}
SERVICE_INPUTS = {
    'components/mosaico_vision/*': ['camera_preview', 'vision', 'imu', 'component_reuse'],
    'components/mosaico_audio/*': ['audio'],
    'components/mosaico_activity/*': ['activity', 'component_reuse'],
    'components/mosaico_interact_input/*': ['interact_input', 'activity_input', 'module_lifecycle', 'component_reuse'],
    'components/mosaico_nand/*': ['storage_mount', 'storage_usage', 'storage_cache', 'storage_interop', 'nand_quad', 'files_catalog', 'usb_nand'],
    'components/mosaico_power/*': ['system', 'sleep_lifecycle', 'home_idle', 'component_reuse', 'shutdown'],
    'components/mosaico_power/cmake/*': ['i2c_lifecycle', 'i2c_probe', 'sleep_stall', 'restart_dma', 'dfs_cache'],
    'components/mosaico_power/tools/*': ['i2c_lifecycle', 'i2c_probe', 'sleep_stall', 'restart_dma', 'dfs_cache'],
    'components/app_display/*': ['display_power', 'home_idle'],
    'components/app_factory/CMakeLists.txt': ['component_reuse', 'idea_save', 'idea_integrity'],
    'components/app_factory/host/CMakeLists.txt': ['component_reuse'],
    'components/app_factory/backend/factory_backend_internal.h': BACKEND,
    'components/app_factory/backend/factory_backend_camera.c': ['camera_ownership', 'camera_port', 'camera_probe', 'camera_orientation', 'module_lifecycle'],
    'components/app_factory/backend/factory_backend_modules.c': ['module_discovery', 'module_lifecycle'],
    'components/app_factory/backend/factory_backend_activity.c': ['activity', 'activity_watch', 'magnetic_lifecycle', 'module_lifecycle', 'page_ownership', 'shutdown', 'diagnostics'],
    'components/app_factory/backend/factory_backend_eeprom.c': ['eeprom_wire'],
    'components/app_factory/backend/factory_backend_files.c': ['files_catalog', 'page_ownership'],
    'components/app_factory/backend/factory_backend_idea.c': ['idea_worker'],
    'components/app_factory/backend/factory_usb_nand.c': ['usb_nand'],
    'components/app_factory/include/factory_usb_nand.h': ['usb_nand'],
}
PATCH_CHECKS = {
    'interact_input': ['interact_input'],
    'camera_dma': ['camera_dma', 'camera_clock', 'camera_sensor_trace'], 'camera_power': ['camera_power'],
    'display_power': ['display_power'], 'i2c_lifecycle': ['i2c_lifecycle', 'i2c_probe'],
    'module_descriptor': ['module_descriptor'], 'restart_dma': ['restart_dma'],
    'sleep_stall': ['sleep_stall'],
}


def available_checks():
    return sorted(['scene', *(p.stem[5:] for p in (ROOT / TEST_DIR).glob('test_*.py'))])


def checks_for_files(paths, available):
    selected, unknown, controls = set(), [], False
    routes = {**{f'components/app_factory/{p}': names for p, names in COMPONENT_INPUTS.items()},
              **TOOL_INPUTS, **SERVICE_INPUTS}
    for patch, names in PATCH_CHECKS.items():
        routes[f'tools/patch_{patch}.py'] = names
        routes[f'tools/cmake/{patch}.cmake'] = names
    for value in paths:
        path = Path(value).expanduser()
        path = (path if path.is_absolute() else ROOT / path).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError(f'Path is outside this project: {value}')
        name = path.relative_to(ROOT).as_posix()
        if path.suffix == '.md' or name in {'PACKAGE_MANIFEST.json', '.ignore', '.gitignore', '.gitattributes', '.editorconfig'} or name.startswith(('docs/', 'website/')):
            continue
        matches = {test for pattern, names in routes.items() if fnmatchcase(name, pattern) for test in names}
        if path.parent == ROOT / TEST_DIR and path.stem[5:] in available and path.name.startswith('test_'):
            matches.add(path.stem[5:])
            controls = True
        elif name == f'{TEST_DIR}/_support.py':
            matches.update(p.stem[5:] for p in (ROOT / TEST_DIR).glob('test_*.py') if 'from _support import' in p.read_text())
            controls = True
        if name in {'tools/dependency-versions.json', 'main/idf_component.yml'}:
            matches.update(available)
            controls = True
        controls |= Path(name).name.startswith('patch_')
        if matches:
            selected.update(matches)
        else:
            unknown.append(name)
    if unknown:
        raise ValueError('No check owner for: ' + ', '.join(unknown) + '; choose --test NAME or verify the owning tool/build directly')
    return sorted(selected), controls


def main():
    available = available_checks()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('group', nargs='?', choices=[*GROUPS, 'all'])
    parser.add_argument('--test', nargs='+', choices=available, metavar='NAME')
    parser.add_argument('--files', nargs='+', metavar='PATH', help='Select owners of these specific edited files')
    parser.add_argument('--plan', action='store_true', help='Print the selection without running checks')
    parser.add_argument('--controls', action='store_true', help='Also compile mutation controls; automatic for ci, all, test files and patch scripts')
    parser.add_argument('--list', action='store_true', help='List groups and standalone checks')
    args = parser.parse_args()
    if args.list:
        for name, tests in GROUPS.items():
            print(f'{name} ({len(tests)}): ' + ', '.join(tests))
        grouped = {test for tests in GROUPS.values() for test in tests}
        print('direct (--test): ' + ', '.join(sorted(set(available) - grouped)))
        return 0
    if sum(bool(value) for value in (args.group, args.test, args.files)) != 1:
        parser.error('Choose one group, --test NAME, or --files PATH')
    controls = args.controls or args.group in {'all', 'ci'}
    try:
        if args.files:
            selected, file_controls = checks_for_files(args.files, available)
            controls |= file_controls
        else:
            selected = list(dict.fromkeys(args.test or (available if args.group == 'all' else GROUPS[args.group])))
        missing = set(selected) - set(available)
        if missing:
            raise ValueError('Missing checks: ' + ', '.join(sorted(missing)))
    except ValueError as error:
        parser.error(str(error))
    if not selected:
        print('SKIP documentation/metadata: no host checks required')
        return 0
    mode = 'on' if controls else 'off'
    if args.plan:
        print(f'PLAN {len(selected)} check(s), controls={mode}: ' + ', '.join(selected))
        return 0
    if controls and os.name == 'posix':
        # Some negative controls deliberately abort. Keep their crash output in the test log.
        import resource
        _, hard_core_limit = resource.getrlimit(resource.RLIMIT_CORE)
        resource.setrlimit(resource.RLIMIT_CORE, (0, hard_core_limit))
    log_path = ROOT / '.codex-runs' / f'check-{args.group or "directed"}.log'
    log_path.parent.mkdir(exist_ok=True)
    started = time.monotonic()
    test_env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1',
                'FACTORY_TEST_CONTROLS': '1' if controls else '0'}
    if not test_env.get('FACTORY_TEST_IDF_PATH') and test_env.get('IDF_PATH'):
        test_env['FACTORY_TEST_IDF_PATH'] = test_env['IDF_PATH']
    with log_path.open('w') as log:
        for name in selected:
            path = ROOT / ('tools/generate_factory_scene.py' if name == 'scene' else TEST_DIR / f'test_{name}.py')
            command = [sys.executable, '-B', str(path)]
            if name == 'scene':
                command.append('--check')
            log.write(' '.join(command) + '\n'); log.flush()
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                    env=test_env)
            if result.returncode:
                log.flush()
                with log_path.open() as failed:
                    print(''.join(deque(failed, maxlen=24)).rstrip())
                return result.returncode
    print(f'PASS {args.group or "directed"}: {len(selected)} check(s), controls={mode}, {time.monotonic() - started:.2f}s; {log_path.relative_to(ROOT)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

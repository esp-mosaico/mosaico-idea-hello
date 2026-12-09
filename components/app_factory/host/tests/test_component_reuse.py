#!/usr/bin/env python3
"""Build isolated C++ consumers using only each component's public interface."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from _support import controls_enabled

ROOT = Path(__file__).resolve().parents[4]
CONSUMERS = {
    'activity': r'''
#include "factory_activity.h"
int main() {
    factory_activity_t detector = {};
    const factory_activity_config_t config = {80,12,400,200,400,600,4};
    if (!factory_activity_init(&detector, &config)) return 1;
    const int32_t field[2][3] = {{-343,-64,168},{-996,1235,398}};
    factory_activity_keys(&detector, 3, 0, 100);
    factory_activity_magnetic(&detector, 63, field, 100);
    factory_activity_reset(&detector);
    return !factory_activity_state(&detector) || factory_activity_state(&detector)->pressed;
}
''',
    'vision': r'''
#include "factory_camera_preview.h"
#include "factory_vision.h"
#include "factory_imu.h"
int main() {
    const uint8_t source[] = {128, 16, 128, 16};
    uint16_t output[2] = {1, 1};
    return !(factory_camera_preview_convert(source, sizeof(source), 2, 1, 4,
        output, 2, 1, 2, false) && output[0] == 0 && output[1] == 0 &&
        factory_vision_workspace_size() <= 256 * 1024);
}
''',
    'interact_input': r'''
#include "factory_interact_input.h"
int main() {
    factory_interact_input_t input = {};
    factory_interact_sample_t sample = {};
    factory_interact_input_update(&input, &sample, 0);
    char json[1536];
    return !(factory_interact_input_format(&input.state, json, sizeof(json)) > 0 &&
             input.state.pressed == 0);
}
''',
    'power': r'''
#include "factory_system.h"
#include "factory_feedback.h"
int main() {
    factory_preferences_t prefs = factory_preferences_default();
    factory_feedback_start();
    factory_feedback_stop();
    return !factory_preferences_valid(&prefs);
}
''',
}

with tempfile.TemporaryDirectory(prefix='mosaico-component-reuse-') as temporary:
    work = Path(temporary)
    cmake = ['cmake_minimum_required(VERSION 3.20)', 'project(reuse LANGUAGES C CXX)']
    for name, program in CONSUMERS.items():
        component = 'mosaico_' + name
        vendor = work / 'vendor' / component
        shutil.copytree(ROOT / 'components' / component, vendor)
        # A consumer cannot accidentally resolve private factory application data.
        for file in vendor.rglob('*'):
            if file.suffix in {'.c', '.h', '.cmake'} or file.name == 'CMakeLists.txt':
                assert not any(value in file.read_text() for value in (
                    'factory_backend.h', 'bundle_gsp.h', 'factory_identity.h', 'app_factory/'))
        (work / f'{name}.cpp').write_text(program)
        cmake.extend((f'add_subdirectory(vendor/{component})',
                      f'add_executable(reuse_{name} {name}.cpp)',
                      f'target_compile_features(reuse_{name} PRIVATE cxx_std_11)',
                      f'target_link_libraries(reuse_{name} PRIVATE {component})'))
    (work / 'CMakeLists.txt').write_text('\n'.join(cmake) + '\n')
    build = work / 'build'
    for command in (['cmake', '-S', str(work), '-B', str(build)],
                    ['cmake', '--build', str(build), '--parallel', '2']):
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
    for name in CONSUMERS:
        subprocess.run([str(build / f'reuse_{name}')], check=True)
    if controls_enabled():
        header = work / 'vendor/mosaico_power/include/factory_system.h'
        header.write_text(header.read_text().replace('#ifdef __cplusplus', '#if 0'))
        result = subprocess.run(['cmake', '--build', str(build), '--target', 'reuse_power'],
                                capture_output=True, text=True)
        assert result.returncode != 0, 'Missing C linkage escaped the standalone consumer gate'
        print('PASS negative control rejects a public header with broken C++ linkage')
print('PASS standalone component reuse: activity, vision, mixed input and power policies; isolated public includes and C++ linkage')

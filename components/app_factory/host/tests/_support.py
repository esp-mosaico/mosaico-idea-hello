"""Keep mutation sensitivity checks opt-in; production fault cases always run."""
import os
import re


def controls_enabled():
    return os.environ.get('FACTORY_TEST_CONTROLS') == '1'


def cases(*regular, controls=()):
    return (*regular, *controls) if controls_enabled() else regular


def extract_function(source, name):
    """Extract a production C function for a small compiled host harness."""
    match = re.search(r'^\w[\w \t*]*\b' + re.escape(name) + r'\([^;{}]*\)\s*\{', source, re.M)
    assert match, f'Production function not found: {name}'
    end, depth = match.end(), 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[match.start():end]


def source_file(name):
    """Resolve one production file after component extraction; reject ambiguity."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[4]
    paths = [path for component in (root / 'components').iterdir() if component.is_dir()
             for path in (component / name, component / 'include' / name, component / 'backend' / name) if path.is_file()]
    assert len(paths) == 1, f'Expected one production source for {name}: {paths}'
    return paths[0]


def component_includes():
    """Public includes only; private application headers stay harness-local."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[4]
    return ['-I' + str(path) for path in sorted((root / 'components').glob('*/include'))]


def read_backend():
    """Read the worker and its private modules for existing fault harnesses."""
    files = ('factory_backend_internal.h', 'factory_backend.c',
             'factory_backend_camera.c', 'factory_backend_modules.c', 'factory_backend_activity.c',
             'factory_backend_eeprom.c', 'factory_backend_files.c', 'factory_backend_idea.c')
    return '\n'.join(source_file(name).read_text() for name in files)

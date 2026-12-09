#!/usr/bin/env python3
"""Check build resolution, generated inputs, and source exports."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]


class BuildMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def test_idea_layout_matches_vibe_hello_world_template(self):
        # Hello World template at the esp-mosaico-vibe utils pin documented in docs/build.md.
        layout = (ROOT / 'partitions.csv').read_bytes()
        self.assertEqual(
            hashlib.sha256(layout).hexdigest(),
            'dc953c10520066b84fdb344f2e3774ce005b4b513d2ce957f7419197a50d3516',
        )

    def version(self, source, no_git=False, fallback='1.2.3'):
        script = self.directory / 'version.cmake'
        result = self.directory / 'version.txt'
        script.write_text(
            'cmake_minimum_required(VERSION 3.16)\n'
            + ('set(CMAKE_DISABLE_FIND_PACKAGE_Git TRUE)\n' if no_git else '')
            + f'include("{ROOT}/tools/cmake/version.cmake")\n'
            + f'factory_resolve_version(version "{source}" "{fallback}")\n'
            + f'file(WRITE "{result}" "${{version}}")\n')
        subprocess.run(['cmake', '-P', str(script)], check=True, capture_output=True, text=True)
        return result.read_text()

    def repository(self):
        source = self.directory / 'source'
        source.mkdir()
        def git(*args):
            return subprocess.check_output(['git', '-C', str(source), '-c', 'user.name=Release Test',
                                            '-c', 'user.email=release-test@example.invalid', *args],
                                           text=True, stderr=subprocess.PIPE).strip()
        git('init', '--quiet')
        (source / 'input').write_text('first\n')
        git('add', 'input')
        git('commit', '--quiet', '-m', 'Initialize release test')
        return source, git

    def test_pending_release_does_not_inherit_an_older_tag(self):
        source, git = self.repository()
        git('tag', 'v0.1.2')
        self.assertEqual(self.version(source, fallback='0.1.3'), '0.1.3')

    def test_current_release_keeps_commit_identity_after_its_tag(self):
        source, git = self.repository()
        git('tag', 'v0.1.3')
        self.assertEqual(self.version(source, fallback='0.1.3'), '0.1.3')
        (source / 'input').write_text('second\n')
        git('commit', '--quiet', '-a', '-m', 'Change release test input')
        self.assertEqual(self.version(source, fallback='0.1.3'), git('describe', '--tags').removeprefix('v'))

    def test_repository_without_release_tags_uses_source_version(self):
        source, _ = self.repository()
        self.assertEqual(self.version(source, fallback='0.1.3'), '0.1.3')

    def test_missing_git_executable_uses_cmake_fallback(self):
        self.assertEqual(self.version(ROOT, no_git=True), '1.2.3')

    def test_source_export_does_not_inherit_workspace_git(self):
        self.assertEqual(self.version(ROOT / 'components'), '1.2.3')

    def test_bsp_override_and_explicit_framework_are_respected(self):
        spec = importlib.util.spec_from_file_location('factory_paths_probe', ROOT / 'tools/factory_paths.py')
        paths = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(paths)
        vibe = self.directory / 'framework'
        default = vibe / 'submodule/esp-mosaico-bsp'
        explicit = self.directory / 'selected-bsp'
        header = 'components/espressif__spi_nand_flash/include/mosaico_nand_extension.h'
        for root in (default, explicit):
            target = root / header
            target.parent.mkdir(parents=True)
            target.write_text('/* Selected BSP fixture. */\n')
        with patch.dict(os.environ, {'MOSAICO_BSP_ROOT': ''}):
            self.assertEqual(paths.bsp_root(vibe), default.resolve())
        with patch.dict(os.environ, {'MOSAICO_BSP_ROOT': str(explicit)}):
            self.assertEqual(paths.bsp_root(vibe), explicit.resolve())
        with patch.dict(os.environ, {'MOSAICO_BSP_ROOT': str(self.directory / 'old-bsp')}):
            with self.assertRaisesRegex(RuntimeError, 'MOSAICO_BSP_ROOT'):
                paths.bsp_root(vibe)

    def test_bsp_bundled_drivers_reject_foreign_or_registry_sources(self):
        spec = importlib.util.spec_from_file_location('dependency_probe', ROOT / 'tools/check_dependencies.py')
        module = importlib.util.module_from_spec(spec)
        # The checker and path helpers share the same tools import boundary.
        with patch.object(sys, 'path', [str(ROOT / 'tools'), *sys.path]):
            spec.loader.exec_module(module)
        bsp = self.directory / 'bsp'
        component = bsp / 'components/espressif__spi_nand_flash'
        pin = {'bundled_components': {'espressif/spi_nand_flash':
               {'version': '1.4.4', 'path': 'components/espressif__spi_nand_flash'}}}
        item = {'version': '1.4.4', 'source': {'type': 'local', 'path': str(component)}}
        module.verify_bundled_components(pin, bsp, {'espressif/spi_nand_flash': item}, self.directory)
        for changed in (
                {'version': '1.4.4', 'source': {'type': 'service'}},
                {'version': '1.4.4', 'source': {'type': 'local', 'path': 'other-driver'}},
                {'version': '1.3.0', 'source': item['source']}):
            with self.assertRaisesRegex(ValueError, 'Bundled BSP component'):
                module.verify_bundled_components(pin, bsp, {'espressif/spi_nand_flash': changed}, self.directory)

    def test_cmake_requires_the_bsp_with_its_bundled_nand_driver(self):
        utils = self.directory / 'utils'
        for name in ('mosaico-tools/cmake/mosaico_idf_project.cmake', 'vibe-mode/components/app_ideas/src/ideas_store.c'):
            entry = utils / name
            entry.parent.mkdir(parents=True)
            entry.touch()
        bsp = self.directory / 'bsp'
        component = bsp / 'components/esp-mosaico-bsp/idf_component.yml'
        component.parent.mkdir(parents=True)
        component.write_text('version: 1.0.0\n')
        command = ['cmake', f'-DMOSAICO_UTILS_ROOT={utils}', f'-DMOSAICO_BSP_ROOT={bsp}',
                   '-P', str(ROOT / 'tools/cmake/dependencies.cmake')]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Set MOSAICO_BSP_ROOT', result.stderr)
        header = bsp / 'components/espressif__spi_nand_flash/include/mosaico_nand_extension.h'
        header.parent.mkdir(parents=True)
        header.write_text('/* Bundled driver fixture. */\n')
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_scene_check_rejects_stale_files_without_rewriting_them(self):
        inputs = (
            'tools/check.py', 'tools/generate_factory_scene.py',
            'components/app_factory/app_factory.c',
            'components/app_factory/ui/locales/strings.json',
            'components/app_factory/ui/locales/data-charsets.json',
            'components/app_factory/ui/assets/first_use/manifest.json',
        )
        for name in inputs:
            target = self.directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        subprocess.run([sys.executable, '-B', 'tools/generate_factory_scene.py'],
                       cwd=self.directory, check=True, capture_output=True)
        scene = self.directory / 'components/app_factory/ui/main.json'
        scene.write_bytes(scene.read_bytes() + b'\n')
        outputs = [scene, *(self.directory / 'components/app_factory').glob('*.inc')]
        before = {path: path.read_bytes() for path in outputs}
        result = subprocess.run([sys.executable, '-B', 'tools/check.py', '--test', 'scene'],
                                cwd=self.directory, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Stale generated UI/locale file', result.stdout + result.stderr)
        self.assertEqual(before, {path: path.read_bytes() for path in outputs})

    def test_source_archive_can_verify_and_update_its_declared_inventory_without_git(self):
        tool=self.directory/'tools/package_manifest.py'
        tool.parent.mkdir();shutil.copyfile(ROOT/'tools/package_manifest.py',tool)
        readme=self.directory/'README.md';readme.write_text('exported source\n')
        files={name:dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
               for name,data in (('tools/package_manifest.py',tool.read_bytes()),('README.md',readme.read_bytes()))}
        manifest=self.directory/'PACKAGE_MANIFEST.json'
        manifest.write_text(json.dumps(dict(schema=1,project='hello-mosaico',files=files)))
        def run(*args):
            return subprocess.run([sys.executable,'-B',str(tool),*args],cwd=self.directory,
                                  capture_output=True,text=True)
        result=run();self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        # An archive has no Git ignore rules: do not discover unrelated local files.
        (self.directory/'private.key').write_text('local-only fixture\n')
        readme.write_text('changed exported source\n')
        self.assertNotEqual(run().returncode,0)
        result=run('--write');self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        updated=json.loads(manifest.read_text())
        self.assertEqual(set(updated['files']),set(files))
        self.assertEqual(updated['files']['README.md']['sha256'],hashlib.sha256(readme.read_bytes()).hexdigest())
        self.assertEqual(run().returncode,0)
        updated['files']['../outside-source.c']=dict(bytes=0,sha256='')
        manifest.write_text(json.dumps(updated))
        result=run('--write');self.assertNotEqual(result.returncode,0)
        self.assertIn('outside',result.stderr.lower())

    def test_source_manifest_excludes_local_production_tooling(self):
        source, git = self.repository()
        tool = source / 'tools/package_manifest.py'
        tool.parent.mkdir()
        shutil.copyfile(ROOT / 'tools/package_manifest.py', tool)
        (source / '.gitignore').write_text('/.local/\n')
        private_tool = source / '.local/production/local-tool.py'
        private_tool.parent.mkdir(parents=True)
        private_tool.write_text('# Local-only fixture.\n')
        command = [sys.executable, '-B', str(tool), '--write']

        subprocess.run(command, cwd=source, check=True, capture_output=True)
        manifest = json.loads((source / 'PACKAGE_MANIFEST.json').read_text())
        self.assertNotIn(private_tool.relative_to(source).as_posix(), manifest['files'])

        git('add', '-f', private_tool.relative_to(source).as_posix())
        result = subprocess.run(command, cwd=source, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Local tooling in source list', result.stderr)

    def test_source_archive_does_not_collect_files_from_parent_git(self):
        subprocess.run(['git', 'init', '--quiet', str(self.directory)], check=True)
        exported = self.directory / 'exported'
        tool = exported / 'tools/package_manifest.py'
        tool.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / 'tools/package_manifest.py', tool)
        (exported / 'README.md').write_text('declared source\n')
        files = {name: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                 for name, data in (('tools/package_manifest.py', tool.read_bytes()),
                                    ('README.md', (exported / 'README.md').read_bytes()))}
        manifest = exported / 'PACKAGE_MANIFEST.json'
        manifest.write_text(json.dumps(dict(schema=1, project='hello-mosaico', files=files)))
        (exported / 'unlisted-local-data.txt').write_text('must remain outside the archive\n')
        for arguments in ([], ['--write'], []):
            result = subprocess.run([sys.executable, '-B', str(tool), *arguments], cwd=exported,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(manifest.read_text())['files'], files)

    def test_sync_refuses_an_unmanaged_file_before_copying(self):
        source = self.directory / 'source'
        target = self.directory / 'target'
        source.mkdir()
        target.mkdir()
        tool = source / 'tools/sync_factory_workcopy.py'
        tool.parent.mkdir()
        for name in ('sync_factory_workcopy.py', 'factory_paths.py'):
            shutil.copyfile(ROOT / 'tools' / name, tool.parent / name)
        (source / 'CMakeLists.txt').write_text('canonical\n')
        (source / 'README.md').write_text('source documentation\n')
        conflict = target / 'README.md'
        conflict.write_text('local work\n')
        command = [sys.executable, '-B', str(tool), '--target', str(target)]

        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('README.md', result.stderr)
        self.assertEqual(conflict.read_text(), 'local work\n')
        self.assertFalse((target / 'CMakeLists.txt').exists())

        conflict.write_text('source documentation\n')
        subprocess.run(command, capture_output=True, check=True)
        self.assertEqual((target / 'CMakeLists.txt').read_text(), 'canonical\n')
        subprocess.run([*command, '--check'], capture_output=True, check=True)


if __name__ == '__main__':
    unittest.main()

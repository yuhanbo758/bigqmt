# -*- coding: utf-8 -*-
"""生成行为回归：临时目录，无网络或真实大QMT调用。"""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bridge_generator', ROOT / 'scripts' / 'generate_bridge.py')
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


class GeneratorTests(unittest.TestCase):
    def test_generates_complete_independent_files_without_network(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch('socket.socket', side_effect=AssertionError('network forbidden')):
            target = Path(folder) / 'generated'
            report = g.generate(target)
            self.assertEqual(len(report['files']), 14)
            self.assertTrue((target / 'GENERATED_MANIFEST.json').exists())
            for name, expected in report['files'].items():
                self.assertEqual(hashlib.sha256((target / name).read_bytes()).hexdigest(), expected)

    def test_nonempty_target_and_existing_file_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'user'
            target.mkdir()
            source = target / 'custom.py'
            source.write_text('preserve')
            for path in (target, source):
                with self.assertRaises(ValueError): g.generate(path)
            self.assertEqual(source.read_text(), 'preserve')
            self.assertEqual(list(target.iterdir()), [source])

    def test_empty_target_supported(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(len(g.generate(folder)['files']), 14)

    def test_output_inside_skill_rejected(self):
        with self.assertRaises(ValueError): g.generate(ROOT / 'do_not_create')
        self.assertFalse((ROOT / 'do_not_create').exists())

    def test_changed_template_fails_before_creating_target(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fake = root / 'templates'
            shutil.copytree(g.TEMPLATE_ROOT, fake)
            (fake / 'example_order.py').write_text('changed')
            with mock.patch.object(g, 'TEMPLATE_ROOT', fake), self.assertRaises(ValueError):
                g.generate(root / 'output')
            self.assertFalse((root / 'output').exists())

    def test_manifest_cannot_add_runtime_files(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'manifest.json'
            d = json.loads(g.MANIFEST_PATH.read_text(encoding='utf-8'))
            d['files']['runtime.sqlite3'] = 'fake'
            p.write_text(json.dumps(d), encoding='utf-8')
            with mock.patch.object(g, 'MANIFEST_PATH', p), self.assertRaises(ValueError):
                g.load_templates()

    def test_configured_or_live_template_rejected_even_if_hash_updated(self):
        for before, after in [('NORMAL_ACCOUNT_ID = ""','NORMAL_ACCOUNT_ID = "FAKE_CONFIGURED"'),
                              ('BRIDGE_ALLOW_LIVE_ORDERS = False','BRIDGE_ALLOW_LIVE_ORDERS = True')]:
            with self.subTest(after=after), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                fake = root / 'templates'
                shutil.copytree(g.TEMPLATE_ROOT, fake)
                server = fake / 'qmt_bridge_server.py'
                source = server.read_text(encoding='utf-8')
                self.assertIn(before, source)
                server.write_text(source.replace(before, after), encoding='utf-8')
                d = json.loads(g.MANIFEST_PATH.read_text(encoding='utf-8'))
                d['files'][server.name] = hashlib.sha256(server.read_bytes()).hexdigest()
                manifest = root / 'manifest.json'
                manifest.write_text(json.dumps(d), encoding='utf-8')
                with mock.patch.object(g,'TEMPLATE_ROOT',fake), mock.patch.object(g,'MANIFEST_PATH',manifest):
                    with self.assertRaises(ValueError): g.generate(root / 'output')
                self.assertFalse((root / 'output').exists())


if __name__ == '__main__':
    unittest.main()

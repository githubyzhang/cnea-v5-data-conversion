import copy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
import hashlib
import io
import json
import tempfile

spec = importlib.util.spec_from_file_location('verify_index', Path(__file__).resolve().parents[1] / 'verify_index.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class IndexChecks(unittest.TestCase):
    def setUp(self):
        self.expected = {module.WHEEL: 'a' * 64, module.SDIST: 'b' * 64}
        self.data = {'info': {'version': '2.0.1'}, 'urls': [
            {'filename': name, 'digests': {'sha256': sha}, 'yanked': False}
            for name, sha in self.expected.items()]}

    def test_matching_release(self):
        module.check_metadata(self.data, self.expected)

    def test_wrong_hash_yanked_missing_extra_duplicate_and_version_rejected(self):
        for mode in ('hash', 'yanked', 'missing', 'extra', 'duplicate', 'version'):
            with self.subTest(mode=mode):
                data = copy.deepcopy(self.data)
                if mode == 'hash': data['urls'][0]['digests']['sha256'] = 'c' * 64
                if mode == 'yanked': data['urls'][0]['yanked'] = True
                if mode == 'missing': data['urls'].pop()
                if mode == 'extra': data['urls'].append({'filename': 'unexpected.whl'})
                if mode == 'duplicate': data['urls'][1] = data['urls'][0]
                if mode == 'version': data['info']['version'] = '1.0.0'
                with self.assertRaises(ValueError):
                    module.check_metadata(data, self.expected)

    def test_main_installs_hash_pinned_wheel_from_selected_index(self):
        for index, host in [('testpypi', 'test.pypi.org'), ('pypi', 'pypi.org')]:
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                for name in (module.WHEEL, module.SDIST):
                    Path(directory, name).write_bytes(name.encode())
                data = copy.deepcopy(self.data)
                for row in data['urls']:
                    row['digests']['sha256'] = hashlib.sha256(row['filename'].encode()).hexdigest()

                def check_install(command, **kwargs):
                    self.assertIn(f'https://{host}/simple/', command)
                    self.assertIn('--require-hashes', command)
                    self.assertIn('--force-reinstall', command)
                    self.assertIn('--no-deps', command)
                    self.assertIn('--only-binary=:all:', command)
                    self.assertNotIn('--extra-index-url', command)
                    requirements = Path(command[-1]).read_text()
                    self.assertIn(hashlib.sha256(module.WHEEL.encode()).hexdigest(), requirements)

                with patch.object(module.sys, 'argv', ['verify', index, directory]), \
                     patch.object(module.urllib.request, 'urlopen', return_value=io.StringIO(json.dumps(data))) as fetch, \
                     patch.object(module.subprocess, 'run', side_effect=check_install) as install:
                    module.main()
                self.assertEqual(fetch.call_args.args[0], f'https://{host}/pypi/{module.NAME}/2.0.1/json')
                install.assert_called_once()

    def test_main_never_installs_when_index_hashes_differ(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in (module.WHEEL, module.SDIST):
                Path(directory, name).write_bytes(b'fixture')
            with patch.object(module.sys, 'argv', ['verify', 'pypi', directory]), \
                 patch.object(module.urllib.request, 'urlopen', side_effect=lambda *a, **kw: io.StringIO(json.dumps(self.data))), \
                 patch.object(module.time, 'sleep'), patch.object(module.subprocess, 'run') as install:
                with self.assertRaises(ValueError):
                    module.main()
                install.assert_not_called()

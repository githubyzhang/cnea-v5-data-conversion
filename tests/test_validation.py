from pathlib import Path
import tempfile
import unittest
import subprocess
import sys
import json

import h5py

from cnea_v5_data_conversion import verify_raw


class RawValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'raw.h5'

    def write(self, shape, dtype):
        with h5py.File(self.path, 'w') as f:
            f.create_dataset('signals', shape=shape, dtype=dtype)

    def test_valid_structure_without_scanning_or_modifying_source(self):
        for dtype in ('<u2', '>u2'):
            with self.subTest(dtype=dtype):
                self.write((4096, 3), dtype)
                before = self.path.read_bytes(), self.path.stat().st_mtime_ns
                report = verify_raw(self.path)
                self.assertTrue(report['valid'])
                self.assertEqual(report['shape'], [4096, 3])
                self.assertFalse(report['samples_scanned'])
                self.assertEqual(before, (self.path.read_bytes(), self.path.stat().st_mtime_ns))

    def test_wrong_shape_or_dtype_rejected(self):
        for shape, dtype in [((2048, 3), 'u2'), ((3, 4096), 'u2'),
                             ((4096, 0), 'u2'), ((4096,), 'u2'),
                             ((4096, 1, 1), 'u2'), ((4096, 3), 'i2'),
                             ((4096, 3), 'f4'), ((4096, 3), 'u4')]:
            with self.subTest(shape=shape, dtype=dtype):
                self.write(shape, dtype)
                with self.assertRaises(ValueError):
                    verify_raw(self.path)

    def test_missing_dataset_and_group_rejected(self):
        with h5py.File(self.path, 'w') as f:
            f.create_group('group')
        with self.assertRaisesRegex(ValueError, 'not found'):
            verify_raw(self.path)
        with self.assertRaisesRegex(ValueError, 'not a group'):
            verify_raw(self.path, dataset='group')

    def test_cli_valid_and_invalid_exit_status(self):
        self.write((4096, 2), 'u2')
        command = [sys.executable, '-m', 'cnea_v5_data_conversion', str(self.path), '--verify-raw']
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['valid'])
        self.write((2, 4096), 'u2')
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn('(4096, N)', result.stderr)

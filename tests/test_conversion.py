import hashlib
from pathlib import Path
import tempfile
import unittest

import h5py
import numpy as np

from cnea_v5_data_conversion import convert_adc, inspect_source


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.src = Path(self.temp.name) / 'raw.h5'
        self.dst = Path(self.temp.name) / 'converted.h5'

    def write(self, data):
        with h5py.File(self.src, 'w') as f:
            raw = f.create_dataset('adc', shape=(4096, data.shape[1]), dtype=data.dtype)
            raw[:data.shape[0]] = data
        self.selected_channels = data.shape[0]

    def run_conversion(self, **kwargs):
        return convert_adc(self.src, self.dst, dataset='adc',
                           layout=kwargs.pop('layout', 'channels-samples'),
                           channel_stop=kwargs.pop('channel_stop', self.selected_channels), **kwargs)

    def test_every_code_exact_float32_source_unchanged(self):
        codes = np.arange(4096, dtype=np.uint16).reshape(2, 2048)
        self.write(codes)
        before = hashlib.sha256(self.src.read_bytes()).hexdigest(), self.src.stat().st_mtime_ns
        self.run_conversion(block_samples=317, block_channels=1)
        with h5py.File(self.dst, 'r') as f:
            d = f['signals']
            np.testing.assert_array_equal(d[:], (codes.astype(np.float64) * (3.3/4096)).astype(np.float32))
            self.assertEqual(np.unique(d[:]).size, 4096)
            self.assertEqual(d.dtype, np.dtype('float32'))
            self.assertEqual(d.compression, 'gzip')
            self.assertTrue(d.shuffle and d.fletcher32)
            self.assertTrue(f.attrs['conversion_complete'])
            self.assertEqual(f.attrs['samples_verified'], 4096)
            self.assertEqual(f.attrs['signed_amplifier_gain'], -36)
            self.assertEqual(f.attrs['raw_code_max'], 4095)
        self.assertEqual(before, (hashlib.sha256(self.src.read_bytes()).hexdigest(), self.src.stat().st_mtime_ns))

    def test_selection_big_endian_and_extracellular(self):
        codes = np.arange(60, dtype='>u2').reshape(6, 10)
        self.write(codes)
        self.run_conversion(channel_start=1, channel_stop=4,
                            adc_range_v=1., gain=-400., input_referred=True, compression='lzf', block_samples=3)
        with h5py.File(self.dst, 'r') as f:
            np.testing.assert_array_equal(f['signals'][:], (codes[1:4].astype(float)/4096/-400).astype('f4'))
            np.testing.assert_array_equal(f['source_channel_indices'][:], [1, 2, 3])
            self.assertEqual(f['signals'].compression, 'lzf')

    def test_float_input_rejected(self):
        self.write(np.zeros((2, 3), dtype='f2'))
        with self.assertRaisesRegex(ValueError, 'uint16'):
            self.run_conversion()
        self.assertFalse(self.dst.exists())

    def test_out_of_range_marks_incomplete(self):
        self.write(np.array([[0, 4096]], dtype='u2'))
        with self.assertRaisesRegex(ValueError, 'exceeds'):
            self.run_conversion(block_samples=1)
        with h5py.File(self.dst, 'r') as f:
            self.assertFalse(f.attrs['conversion_complete'])
            self.assertIn('no mask', f.attrs['conversion_error'])

    def test_no_overwrite_or_source_alias(self):
        self.write(np.zeros((2, 3), dtype='u2'))
        for target in (self.src, self.dst):
            if target == self.dst:
                target.symlink_to(self.src)
            with self.assertRaises(FileExistsError):
                convert_adc(self.src, target, dataset='adc', layout='channels-samples')
        self.dst.unlink()
        self.run_conversion()
        before = self.dst.read_bytes()
        with self.assertRaises(FileExistsError):
            self.run_conversion()
        self.assertEqual(self.dst.read_bytes(), before)

    def test_inspection_and_invalid_parameters(self):
        self.write(np.zeros((2, 3), dtype='u2'))
        self.assertEqual(inspect_source(self.src)[0]['shape'], (4096, 3))
        for options in ({'gain': 0}, {'fs': float('nan')}, {'adc_bits': 17},
                        {'channel_stop': 4097}, {'block_samples': 0}, {'layout': 'unknown'}):
            with self.assertRaises(ValueError):
                self.run_conversion(**options)
            self.assertFalse(self.dst.exists())

    def test_interruption_preserves_incomplete_marker(self):
        self.write(np.zeros((2, 3), dtype='u2'))
        def interrupt(*args):
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_conversion(progress=interrupt)
        with h5py.File(self.dst, 'r') as f:
            self.assertFalse(f.attrs['conversion_complete'])


if __name__ == '__main__':
    unittest.main()

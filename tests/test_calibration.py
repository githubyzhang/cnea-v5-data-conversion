"""Contract tests for ADC volts, optional gain referral, precision and v3 resume."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import h5py
import numpy as np

from cnea_v5_data_conversion import convert_adc


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.src = Path(self.temp.name) / 'raw.h5'
        self.dst = Path(self.temp.name) / 'output.h5'
        self.codes = np.array([[0, 1, 2048, 4095]], dtype='u2')
        with h5py.File(self.src, 'w') as f:
            raw = f.create_dataset('signals', shape=(4096, 4), dtype='u2')
            raw[:1] = self.codes
        self.settings = dict(dataset='signals', layout='channels-samples',
                             channel_stop=1, block_channels=1, block_samples=2)

    def run_it(self, **kwargs):
        return convert_adc(self.src, self.dst, **(self.settings | kwargs))

    def interrupt(self, **kwargs):
        def stop(*args):
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_it(progress=stop, **kwargs)

    def test_default_is_adc_volts_and_gzip4(self):
        self.run_it()
        with h5py.File(self.dst, 'r') as f:
            np.testing.assert_array_equal(f['signals'][:], (self.codes.astype('f8') * (3.3/4096)).astype('f4'))
            self.assertEqual(f['signals'].compression, 'gzip')
            self.assertEqual(f['signals'].compression_opts, 4)
            self.assertEqual(f.attrs['voltage_reference'], 'adc')
            self.assertFalse(f.attrs['input_referred'])
            self.assertEqual(f.attrs['applied_amplifier_gain'], 1.)
            self.assertEqual(f.attrs['adc_offset_v'], 0.)
            self.assertEqual(f.attrs['converter_version'], '3.0.0')
            self.assertEqual(f.attrs['checkpoint_schema_version'], 3)

    def test_offset_is_adc_volts_before_gain_and_custom_gains_allowed(self):
        for dtype in ('float32', 'float64'):
            for gain in (-36., -400., 123.5):
                with self.subTest(dtype=dtype, gain=gain):
                    self.dst = Path(self.temp.name) / f'{dtype}-{gain}.h5'
                    self.run_it(output_dtype=dtype, input_referred=True, gain=gain, offset=1.65)
                    expected = ((self.codes.astype('f8') * (3.3/4096) - 1.65) / gain).astype(dtype)
                    with h5py.File(self.dst, 'r') as f:
                        np.testing.assert_array_equal(f['signals'][:], expected)
                        self.assertEqual(f['signals'].dtype, np.dtype(dtype))
                        self.assertEqual(f.attrs['adc_offset_v'], 1.65)
                        self.assertEqual(f.attrs['voltage_reference'], 'amplifier_input')
                        self.assertEqual(f['signals'].attrs['voltage_reference'], 'amplifier_input')
                        self.assertEqual(f.attrs['applied_amplifier_gain'], gain)
                        self.assertEqual(f['signals'][0, 2], 0.)

    def test_gain_is_not_applied_without_opt_in(self):
        self.run_it(gain=-400., offset=0.25, output_dtype='float64')
        with h5py.File(self.dst, 'r') as f:
            np.testing.assert_array_equal(f['signals'][:], self.codes.astype('f8') * (3.3/4096) - .25)

    def test_float64_retains_precision_beyond_float32(self):
        self.run_it(output_dtype='float64')
        with h5py.File(self.dst, 'r') as f:
            values = f['signals'][:]
            self.assertTrue(np.any(values != values.astype('f4').astype('f8')))

    def test_invalid_calibration_rejected_before_output(self):
        for kwargs in [dict(offset=float('nan')), dict(offset=float('inf')),
                       dict(offset='1'), dict(offset=True), dict(output_dtype='float16'),
                       dict(output_dtype=np.dtype('f4')), dict(input_referred='yes'),
                       dict(gain=0), dict(gain=float('inf')), dict(gain=True),
                       dict(offset=1e20), dict(offset=1e20, output_dtype='float64'),
                       dict(adc_range_v=1e40)]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.run_it(**kwargs)
            self.assertFalse(self.dst.exists())

    def test_resume_matches_fresh_conversion_for_all_modes_and_dtypes(self):
        before = self.src.read_bytes()
        for dtype in ('float32', 'float64'):
            for referred in (False, True):
                with self.subTest(dtype=dtype, referred=referred):
                    self.dst = Path(self.temp.name) / f'{dtype}-{referred}.h5'
                    kwargs = dict(output_dtype=dtype, input_referred=referred, gain=-400., offset=1.65)
                    self.interrupt(**kwargs)
                    self.run_it(resume=True, **kwargs)
                    fresh = Path(self.temp.name) / f'fresh-{dtype}-{referred}.h5'
                    convert_adc(self.src, fresh, **self.settings, **kwargs)
                    with h5py.File(self.dst, 'r') as actual, h5py.File(fresh, 'r') as expected:
                        np.testing.assert_array_equal(actual['signals'][:], expected['signals'][:])
                        self.assertEqual(actual.attrs['raw_blocks_sha256'], expected.attrs['raw_blocks_sha256'])
                        self.assertTrue(actual.attrs['conversion_complete'])
        self.assertEqual(self.src.read_bytes(), before)

    def test_changed_new_settings_cannot_resume_or_mutate_output(self):
        self.interrupt()
        for kwargs in [dict(offset=.1), dict(output_dtype='float64'), dict(input_referred=True)]:
            before = self.dst.read_bytes()
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, 'mismatch'):
                self.run_it(resume=True, **kwargs)
            self.assertEqual(self.dst.read_bytes(), before)

    def test_legacy_v2_and_wrong_schema_rejected_without_mutation(self):
        self.interrupt()
        for version, schema in [('2.0.0', 2), ('3.0.0', 2)]:
            with h5py.File(self.dst, 'r+') as f:
                f.attrs['converter_version'] = version
                f.attrs['checkpoint_schema_version'] = schema
            before = self.dst.read_bytes()
            with self.assertRaises(ValueError):
                self.run_it(resume=True)
            self.assertEqual(self.dst.read_bytes(), before)

    def test_conversion_enforces_raw_structure_before_output(self):
        for shape, dtype in [((2, 4), 'u2'), ((4, 4096), 'u2'), ((4096, 0), 'u2'),
                             ((4096, 4), 'i2'), ((4096, 4), 'f4')]:
            with h5py.File(self.src, 'w') as f:
                f.create_dataset('signals', shape=shape, dtype=dtype)
            with self.subTest(shape=shape, dtype=dtype), self.assertRaises(ValueError):
                self.run_it()
            self.assertFalse(self.dst.exists())

    def test_transposed_layout_is_not_accepted(self):
        with self.assertRaisesRegex(ValueError, 'channels-samples'):
            self.run_it(layout='samples-channels')
        self.assertFalse(self.dst.exists())

    def test_cli_calibration_options(self):
        command = [sys.executable, '-m', 'cnea_v5_data_conversion', str(self.src),
                   '--dataset', 'signals', '--layout', 'channels-samples', '--output', str(self.dst),
                   '--channel-stop', '1', '--offset', '1.65', '--input-referred',
                   '--gain', '-400', '--output-dtype', 'float64']
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        with h5py.File(self.dst, 'r') as f:
            np.testing.assert_array_equal(f['signals'][:], (self.codes.astype('f8') * (3.3/4096) - 1.65) / -400)

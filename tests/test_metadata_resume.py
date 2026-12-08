"""Reject corrupted public dataset metadata before mutating resume outputs."""
import tempfile
from pathlib import Path
import unittest
import h5py
import numpy as np
from cnea_v5_data_conversion import convert_adc


class DatasetMetadataTests(unittest.TestCase):
    def test_resume_checks_dataset_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            source, output = [Path(directory)/name for name in ('raw.h5','out.h5')]
            with h5py.File(source, 'w') as h:
                h['signals'] = np.zeros((4096, 2), dtype='u2')
            settings = dict(dataset='signals', layout='channels-samples', channel_stop=1)
            convert_adc(source, output, **settings)
            for key, invalid in [('units', 'mV'), ('sampling_rate_hz', 1),
                                 ('axis_order', 'samples,channels'),
                                 ('voltage_reference', 'amplifier_input')]:
                with self.subTest(key=key):
                    with h5py.File(output, 'r+') as h:
                        original = h['signals'].attrs[key]
                        h['signals'].attrs[key] = invalid
                    with self.assertRaisesRegex(ValueError, 'signals metadata'):
                        convert_adc(source, output, resume=True, **settings)
                    with h5py.File(output, 'r+') as h:
                        self.assertEqual(h['signals'].attrs[key], invalid)
                        self.assertTrue(h.attrs['conversion_complete'])
                        h['signals'].attrs[key] = original
            convert_adc(source, output, resume=True, **settings)

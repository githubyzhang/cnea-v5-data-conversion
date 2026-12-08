"""Synthetic binary contract, routing, failure and restart coverage."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import h5py
import numpy as np

from cnea_v5_data_conversion import export_kilosort, probe_geometry


class KilosortTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'raw.h5'
        self.raw = ((np.arange(4096)[:, None]*7 + np.arange(9)[None, :]*13) % 4096).astype('>u2')
        with h5py.File(self.source, 'w') as h:
            h['signals'] = self.raw
        self.original = self.source.read_bytes()

    def export(self, name='out', **kwargs):
        return export_kilosort(self.source, self.root/name, fs=10000,
                               block_samples=4, **kwargs)

    def test_vitro_geometry(self):
        ids, p = probe_geometry('in-vitro')
        self.assertEqual(ids, list(range(4096)))
        self.assertEqual((p['xc'][65], p['yc'][65]), (20, 20))
        self.assertEqual((p['xc'][-1], p['yc'][-1]), (1260, 1260))
        self.assertEqual(len(set(zip(p['xc'], p['yc']))), 4096)

    def test_vivo_routing_and_inverse(self):
        ids, p = probe_geometry('in-vivo')
        self.assertEqual(len(set(zip(p['xc'], p['yc']))), 2048)
        # Independent inverse: each physical pad maps to the expected ADC channel.
        for shank in range(4):
            for row in range(128):
                for col in range(4):
                    global_col = shank*4+col
                    routing_row = 127-row if global_col >= 11 else row
                    vertical = global_col*128+routing_row
                    channel = (vertical % 32)*64+vertical//32
                    self.assertEqual((p['xc'][channel], p['yc'][channel]),
                                     (350*shank+30*col, 30*row))
                    self.assertEqual(p['kcoords'][channel], shank)
        for shank in range(1,5):
            selected, probe = probe_geometry('in-vivo', shank)
            self.assertEqual(len(selected), 512)
            self.assertEqual(selected, sorted(selected))
            self.assertEqual(probe['chanMap'], list(range(512)))
            self.assertEqual(set(probe['kcoords']), {shank-1})

    def check_bundle(self, directory, name, ids):
        path = directory/(name+'.bin')
        self.assertEqual(path.stat().st_size, len(ids)*9*2)
        actual = np.fromfile(path, dtype='<i2').reshape(9, len(ids))
        np.testing.assert_array_equal(actual, self.raw[ids, :].T)
        p = json.loads((directory/(name+'.probe.json')).read_text())
        self.assertEqual(p['chanMap'], list(range(len(ids))))
        self.assertEqual(p['n_chan'], len(ids))

    def test_all_export_modes_and_source_unchanged(self):
        for array in ('in-vitro', 'in-vivo'):
            output = self.export(array, array=array, gain=-400, offset=1.65)
            self.check_bundle(output, 'recording', probe_geometry(array)[0])
            manifest = json.loads((output/'export.json').read_text())
            self.assertTrue(manifest['export_complete'])
            self.assertEqual(manifest['verified_samples'], 9)
            self.assertEqual(manifest['contract']['signed_gain'], -400)
            self.assertEqual(manifest['contract']['count_offset'], 0)
        output = self.export('split', array='in-vivo', split_shanks=True)
        for shank in range(1,5):
            self.check_bundle(output, f'shank-{shank}', probe_geometry('in-vivo', shank)[0])
        output = self.export('single', array='in-vivo', shank=3)
        self.check_bundle(output, 'shank-3', probe_geometry('in-vivo', 3)[0])
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_resume_split_with_uncommitted_tail(self):
        def stop(done, total):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.export(array='in-vivo', split_shanks=True, progress=stop)
        output = self.root/'out'
        for file in output.glob('*.bin'):
            with file.open('ab') as f:
                f.write(b'UNCOMMITTED')
        self.export(array='in-vivo', split_shanks=True, resume=True)
        for shank in range(1,5):
            self.check_bundle(output, f'shank-{shank}', probe_geometry('in-vivo', shank)[0])
        self.export(array='in-vivo', split_shanks=True, resume=True)

    def test_corrupt_committed_data_rejected_without_mutation(self):
        self.export(array='in-vivo')
        path = self.root/'out/recording.bin'
        data = bytearray(path.read_bytes()); data[0] ^= 1; path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.export(array='in-vivo', resume=True)
        self.assertEqual(path.read_bytes(), data)

    def test_resume_settings_and_probe_rejected(self):
        self.export(array='in-vivo')
        with self.assertRaisesRegex(ValueError, 'settings'):
            self.export(array='in-vivo', resume=True, gain=-36)
        p = self.root/'out/recording.probe.json'; p.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Probe'):
            self.export(array='in-vivo', resume=True)

    def test_invalid_codes_and_unused_channels(self):
        with h5py.File(self.source, 'r+') as h:
            h['signals'][3000, 0] = 65535
        self.export('allowed', array='in-vivo')
        with self.assertRaisesRegex(ValueError, '0..4095'):
            self.export(array='in-vitro')
        self.assertFalse(json.loads((self.root/'out/export.json').read_text())['export_complete'])

    def test_validation_and_overwrite(self):
        for settings in [dict(array='bad'), dict(array='in-vitro', shank=1),
                         dict(array='in-vivo', shank=0),
                         dict(array='in-vivo', shank=1, split_shanks=True),
                         dict(array='in-vivo', gain=0)]:
            with self.assertRaises(ValueError):
                self.export(**settings)
        self.assertFalse((self.root/'out').exists())
        self.export(array='in-vivo')
        with self.assertRaises(FileExistsError):
            self.export(array='in-vivo')
        with h5py.File(self.source, 'w') as h:
            h['signals'] = np.zeros((2048,9), dtype='u2')
        with self.assertRaises(ValueError):
            self.export('invalid', array='in-vivo')

    def test_cli_export(self):
        result = subprocess.run([sys.executable, '-m', 'cnea_v5_data_conversion',
                                 'export-kilosort', str(self.source), '--output',
                                 str(self.root/'cli'), '--array', 'in-vivo',
                                 '--fs', '10000', '--shank', '2'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.check_bundle(self.root/'cli', 'shank-2', probe_geometry('in-vivo', 2)[0])

    def test_resume_rejects_truncation_and_source_change(self):
        self.export(array='in-vivo')
        path = self.root/'out/recording.bin'
        path.write_bytes(path.read_bytes()[:-2])
        with self.assertRaisesRegex(ValueError, 'Truncated'):
            self.export(array='in-vivo', resume=True)
        with h5py.File(self.source, 'r+') as h:
            h['signals'][0,0] = 1
        with self.assertRaisesRegex(ValueError, 'source/settings'):
            self.export(array='in-vivo', resume=True)

    def test_resume_never_truncates_source_alias(self):
        import os
        def stop(done, total):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.export(array='in-vivo', progress=stop)
        path = self.root/'out/recording.bin'
        path.unlink()
        os.link(self.source, path)
        with self.assertRaisesRegex(ValueError, 'aliases source'):
            self.export(array='in-vivo', resume=True)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_cli_signal_then_resume(self):
        # Signal synchronously after the real export CLI verifies its first block.
        # This is portable and deterministic; it does not emulate Windows console events.
        wrapper = '''import signal, sys
import cnea_v5_data_conversion.kilosort as k
original = k.export_kilosort
def interrupting(**kwargs):
    callback = kwargs['progress']
    def progress(done, total):
        signal.raise_signal(signal.SIGINT)
        callback(done, total)
    kwargs['progress'] = progress
    return original(**kwargs)
k.export_kilosort = interrupting
k.main(sys.argv[1:])
'''
        args = [str(self.source), '--output', str(self.root/'signal'), '--array',
                'in-vivo', '--fs', '10000', '--block-samples', '4', '--split-shanks']
        result = subprocess.run([sys.executable, '-c', wrapper, *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, 130, result.stderr)
        manifest = json.loads((self.root/'signal/export.json').read_text())
        self.assertEqual(manifest['verified_samples'], 4)
        self.assertFalse(manifest['export_complete'])
        result = subprocess.run([sys.executable, '-m', 'cnea_v5_data_conversion',
                                 'export-kilosort', *args, '--resume'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for shank in range(1,5):
            self.check_bundle(self.root/'signal', f'shank-{shank}', probe_geometry('in-vivo', shank)[0])

    def test_invalid_calibration_before_output_creation(self):
        for key, values in [('fs', [True, '10000', None, float('nan'), 0]),
                            ('gain', [False, '36', 1e-320]),
                            ('adc_range_v', [True, 5e-324]),
                            ('offset', [False, float('inf')])]:
            for value in values:
                kwargs = dict(array='in-vivo', fs=10000)
                kwargs[key] = value
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ValueError):
                        export_kilosort(self.source, self.root/'bad', **kwargs)
                    self.assertFalse((self.root/'bad').exists())

    def test_invalid_manifest_rejected_without_mutation(self):
        output = self.export(array='in-vivo')
        path = output/'export.json'
        valid = json.loads(path.read_text())
        binary = (output/'recording.bin').read_bytes()
        for invalid in [[], dict(valid, export_complete='false'),
                        dict(valid, export_complete=None),
                        dict(valid, verified_samples=True)]:
            path.write_text(json.dumps(invalid))
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                self.export(array='in-vivo', resume=True)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual((output/'recording.bin').read_bytes(), binary)

    def test_little_endian_source(self):
        with h5py.File(self.source, 'w') as h:
            h['signals'] = self.raw.astype('<u2')
        output = self.export(array='in-vitro')
        self.check_bundle(output, 'recording', list(range(4096)))

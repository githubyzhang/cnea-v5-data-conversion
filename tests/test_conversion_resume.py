import hashlib
from pathlib import Path
import tempfile
import unittest
import os
import subprocess
import sys
import signal
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO

import h5py
import numpy as np
from cnea_v5_data_conversion import convert_adc


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name)/'raw.h5'
        self.dst = Path(self.tmp.name)/'out.h5'
        self.codes = np.arange(120, dtype='u2').reshape(4,30)
        with h5py.File(self.src,'w') as f:
            raw = f.create_dataset('adc', shape=(4096, 30), dtype='u2')
            raw[:4] = self.codes
        self.kw = dict(dataset='adc', layout='channels-samples', block_channels=2, block_samples=7, channel_stop=4)

    def run_it(self, **kw):
        return convert_adc(self.src, self.dst, **(self.kw | kw))

    def interrupt(self):
        def stop(done,total):
            if done >= 28:
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_it(progress=stop)

    def test_resume_equals_uninterrupted(self):
        self.interrupt()
        with h5py.File(self.dst,'r') as f:
            self.assertEqual(np.count_nonzero(f['_checkpoints'][:]),2)
            self.assertFalse(f.attrs['conversion_complete'])
        self.run_it(resume=True)
        reference = Path(self.tmp.name)/'ref.h5'
        convert_adc(self.src,reference,**self.kw)
        with h5py.File(self.dst,'r') as f, h5py.File(reference,'r') as r:
            np.testing.assert_array_equal(f['signals'][:],r['signals'][:])
            self.assertEqual(f.attrs['raw_blocks_sha256'],r.attrs['raw_blocks_sha256'])
            self.assertTrue(f.attrs['conversion_complete'])
            self.assertNotIn('conversion_error',f.attrs)
        self.run_it(resume=True)  # completed outputs are reverified, not truncated

    def test_uncommitted_tail_rewritten(self):
        self.interrupt()
        with h5py.File(self.dst,'r+') as f:
            f['signals'][0:2,14:21] = 999  # simulated interrupted/uncommitted write
        self.run_it(resume=True)
        with h5py.File(self.dst,'r') as f:
            np.testing.assert_array_equal(f['signals'][:],(self.codes.astype('f8')*(3.3/4096)).astype('f4'))

    def test_settings_rejected_without_output_change(self):
        self.interrupt()
        for kw in [dict(gain=36),dict(fs=20000),dict(block_samples=8),dict(channel_start=1),dict(compression='lzf')]:
            before=self.dst.read_bytes()
            with self.assertRaisesRegex(ValueError,'mismatch'):
                self.run_it(resume=True,**kw)
            self.assertEqual(self.dst.read_bytes(),before)

    def test_modified_source_rejected(self):
        self.interrupt()
        with h5py.File(self.src,'r+') as f:
            f['adc'][0,0]=500
        with self.assertRaisesRegex(ValueError,'source_mtime'):
            self.run_it(resume=True)

    def test_source_hash_detects_change_with_restored_mtime(self):
        self.interrupt()
        stamp=self.src.stat()
        with h5py.File(self.src,'r+') as f:
            f['adc'][0,0]=500
        os.utime(self.src, ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        with self.assertRaisesRegex(IOError,'Checkpoint verification'):
            self.run_it(resume=True)

    def test_committed_output_corruption_rejected(self):
        self.interrupt()
        with h5py.File(self.dst,'r+') as f:
            f['signals'][0,0]=999
        with self.assertRaisesRegex(IOError,'Checkpoint verification'):
            self.run_it(resume=True)

    def test_missing_legacy_and_mapping_rejected(self):
        with self.assertRaises(FileNotFoundError):
            self.run_it(resume=True)
        self.interrupt()
        with h5py.File(self.dst,'r+') as f:
            f.attrs['converter_version']='1.0.0'
        with self.assertRaisesRegex(ValueError,'Legacy'):
            self.run_it(resume=True)
        with h5py.File(self.dst,'r+') as f:
            f.attrs['converter_version']='3.0.0'
            f['source_channel_indices'][0]=9
        with self.assertRaisesRegex(ValueError,'mapping'):
            self.run_it(resume=True)

    def test_noncontiguous_checkpoint_rejected(self):
        self.interrupt()
        with h5py.File(self.dst,'r+') as f:
            f['_checkpoints'][3]=b'a'*64
        with self.assertRaisesRegex(ValueError,'Noncontiguous'):
            self.run_it(resume=True)

    def test_resume_raw_alias_rejected(self):
        with self.assertRaises(FileExistsError):
            convert_adc(self.src,self.src,**self.kw,resume=True)

    def test_source_unchanged_after_interrupt_resume(self):
        before=hashlib.sha256(self.src.read_bytes()).hexdigest()
        self.interrupt()
        self.run_it(resume=True)
        self.assertEqual(hashlib.sha256(self.src.read_bytes()).hexdigest(),before)

    def test_cli_cooperative_stop_then_resume(self):
        # Deliver SIGINT from the conversion callback after a committed block.
        # Deterministic on all platforms; not a Windows console-event test.
        from cnea_v5_data_conversion import cli
        before = self.src.read_bytes()
        previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
        args = ['converter', str(self.src), '--dataset', 'adc', '--layout',
                'channels-samples', '--block-channels', '2', '--block-samples', '7',
                '--channel-stop', '4', '--output', str(self.dst)]

        def interrupt_conversion(*args, **kwargs):
            progress = kwargs['progress']
            def interrupt(done, total):
                signal.raise_signal(signal.SIGINT)
                progress(done, total)
            kwargs['progress'] = interrupt
            return convert_adc(*args, **kwargs)

        output = StringIO()
        with patch.object(sys, 'argv', args), patch.object(cli, 'convert_adc', interrupt_conversion):
            with redirect_stdout(output), self.assertRaises(SystemExit) as stopped:
                cli.main()
        self.assertEqual(stopped.exception.code, 130)
        self.assertIn('Stopped.', output.getvalue())
        for sig, handler in previous.items():
            self.assertEqual(signal.getsignal(sig), handler)
        with h5py.File(self.dst, 'r') as f:
            self.assertFalse(f.attrs['conversion_complete'])
            self.assertEqual(np.count_nonzero(f['_checkpoints'][:]), 1)
        with patch.object(sys, 'argv', args + ['--resume']), redirect_stdout(StringIO()):
            cli.main()
        with h5py.File(self.dst, 'r') as f:
            self.assertTrue(f.attrs['conversion_complete'])
            np.testing.assert_array_equal(f['signals'][:],
                (self.codes.astype('f8') * (3.3/4096)).astype('f4'))
        self.assertEqual(self.src.read_bytes(), before)

    @unittest.skipIf(sys.platform == 'win32', 'Windows terminate() is a hard kill, not SIGTERM delivery')
    def test_cli_sigterm_then_resume(self):
        with h5py.File(self.src, 'w') as f:
            f.create_dataset('adc', shape=(4096, 200000), dtype='u2', chunks=(16, 1000))
        command = [sys.executable, '-u', '-m', 'cnea_v5_data_conversion', str(self.src), '--dataset', 'adc',
                   '--layout', 'channels-samples', '--channel-stop', '2', '--block-channels', '2', '--block-samples', '1000',
                   '--output', str(self.dst)]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertIn('verified', process.stdout.readline())
            process.terminate()
            stdout, stderr = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 130, stderr)
            self.assertIn('Stopped.', stdout)
            with h5py.File(self.dst, 'r') as f:
                self.assertFalse(f.attrs['conversion_complete'])
            subprocess.run(command + ['--resume'], check=True, capture_output=True, timeout=20)
            with h5py.File(self.dst, 'r') as f:
                self.assertTrue(f.attrs['conversion_complete'])
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

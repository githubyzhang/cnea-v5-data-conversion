"""Verified, resumable raw-count binary export. No Kilosort dependency required."""
import json
import math
from pathlib import Path

import h5py
import numpy as np

from .validation import validate_raw_dataset

EXPORT_SCHEMA = 1


def probe_geometry(array, shank=None):
    """Return (source channel IDs, Kilosort4 probe). Public shanks are 1..4.

    Coordinates are micrometers. In vivo row zero is at the tip; y increases
    toward the base. Preserve the hardware routing correction for columns >10.
    """
    if array not in ('in-vitro', 'in-vivo'):
        raise ValueError('array must be in-vitro or in-vivo')
    if shank is not None and (type(shank) is not int or not 1 <= shank <= 4):
        raise ValueError('shank must be an integer from 1 to 4')
    if array == 'in-vitro' and shank is not None:
        raise ValueError('shank selection is only available for in-vivo')
    channels, x, y, groups = [], [], [], []
    for ch in range(4096 if array == 'in-vitro' else 2048):
        if array == 'in-vitro':
            xx, yy, group = (ch % 64)*20, (ch // 64)*20, 0
        else:
            vertical = (ch % 64)*32 + ch//64
            group = vertical//512
            col, row = vertical//128, vertical % 128
            if col > 10:
                row = 127-row
            if shank is not None and group != shank-1:
                continue
            xx, yy = group*350 + (col % 4)*30, row*30
        channels.append(ch)
        x.append(xx)
        y.append(yy)
        groups.append(group)
    return channels, dict(chanMap=list(range(len(channels))), xc=x, yc=y,
                          kcoords=groups, n_chan=len(channels))


def _json_write(path, value):
    temporary = path.with_suffix('.json.tmp')
    with temporary.open('w', encoding='utf-8') as handle:
        json.dump(value, handle, indent=2, allow_nan=False)
        handle.write('\n')
    temporary.replace(path)


def export_kilosort(source, output, *, array, fs, dataset='signals', shank=None,
                    split_shanks=False, adc_range_v=3.3, gain=None, offset=0.,
                    block_samples=1024, resume=False, progress=None):
    """Export raw uint16 (4096,N) codes 0..4095 to new directory of bundles.

    Counts are unchanged, not centered or sign-inverted. gain is optional signed
    calibration metadata, never applied to binary values. fs must be explicit.
    Resume rechecks every committed byte against the source before writing.
    One writer only; do not consume files until export_complete is true.
    progress(done_samples, total_samples) runs after each verified time block.
    """
    source, output = Path(source).expanduser().resolve(), Path(output).expanduser().resolve()
    if type(split_shanks) is not bool or type(resume) is not bool:
        raise ValueError('split_shanks and resume must be bool')
    if type(block_samples) is not int or block_samples < 1:
        raise ValueError('block_samples must be a positive integer')
    for name, value in [('fs', fs), ('adc_range_v', adc_range_v), ('offset', offset),
                        *([] if gain is None else [('gain', gain)])]:
        if (isinstance(value, (bool, np.bool_)) or
                not isinstance(value, (int, float, np.integer, np.floating)) or
                not math.isfinite(value)):
            raise ValueError(f'{name} must be a finite real number')
    fs, adc_range_v, offset = float(fs), float(adc_range_v), float(offset)
    gain = None if gain is None else float(gain)
    if fs <= 0 or adc_range_v <= 0:
        raise ValueError('fs and adc_range_v must be positive')
    if gain == 0:
        raise ValueError('gain must be finite and nonzero')
    adc_scale = adc_range_v / 4096
    input_scale = None if gain is None else adc_scale / gain
    endpoints = [code * adc_scale - offset for code in (0, 4095)]
    if gain is not None:
        endpoints += [value / gain for value in endpoints]
    if (adc_scale == 0 or (input_scale is not None and
            (input_scale == 0 or not math.isfinite(input_scale))) or
            not all(math.isfinite(value) for value in endpoints)):
        raise ValueError('Calibration overflows or underflows float64 metadata')
    probe_geometry(array, shank)  # Validate even for split mode.
    if split_shanks and (array != 'in-vivo' or shank is not None):
        raise ValueError('split_shanks requires in-vivo with no shank selection')
    selections = list(range(1, 5)) if split_shanks else [shank]
    bundles = []
    for selected in selections:
        channels, probe = probe_geometry(array, selected)
        name = f'shank-{selected}' if selected is not None else 'recording'
        bundles.append(dict(name=name, source_channel_indices=channels, probe=probe))
    stat = source.stat()
    with h5py.File(source, 'r') as h5:
        if dataset not in h5:
            raise ValueError(f'Raw dataset not found: {dataset}')
        raw = h5[dataset]
        validate_raw_dataset(raw)
        total = raw.shape[1]
        contract = dict(schema=EXPORT_SCHEMA, source=str(source), source_size=stat.st_size,
                        source_mtime_ns=stat.st_mtime_ns, dataset=dataset,
                        source_shape=list(raw.shape), source_dtype=str(raw.dtype),
                        array=array, fs=float(fs), adc_bits=12,
                        adc_range_v=float(adc_range_v), signed_gain=None if gain is None else float(gain),
                        adc_offset_v=float(offset), block_samples=block_samples,
                        dtype='<i2', units='ADC counts', layout='samples-channels C order',
                        count_offset=0, polarity='unchanged ADC polarity',
                        adc_volts_per_count=adc_scale,
                        input_volts_per_count=input_scale,
                        input_voltage_formula=None if gain is None else
                        '(stored_count * adc_range_v / 4096 - adc_offset_v) / signed_gain',
                        bundles=bundles)
        manifest_path = output/'export.json'
        if resume:
            for name in ['export.json', 'export.json.tmp'] + [b['name']+suffix for b in bundles
                    for suffix in ('.bin', '.probe.json')]:
                path = output/name
                if path.is_symlink() or (path.exists() and path.samefile(source)):
                    raise ValueError('Export path aliases source or is a symlink')
            manifest = json.loads(manifest_path.read_text())
            if not isinstance(manifest, dict) or type(manifest.get('export_complete')) is not bool:
                raise ValueError('Invalid export manifest/completion flag')
            if manifest.get('contract') != contract:
                raise ValueError('Export source/settings do not match')
            done = manifest.get('verified_samples')
            if type(done) is not int or not 0 <= done <= total or (done != total and done % block_samples):
                raise ValueError('Invalid export checkpoint')
            for bundle in bundles:
                path = output/bundle['name']
                if json.loads(path.with_suffix('.probe.json').read_text()) != bundle['probe']:
                    raise ValueError('Probe metadata mismatch')
                if path.with_suffix('.bin').stat().st_size < done*len(bundle['source_channel_indices'])*2:
                    raise ValueError('Truncated committed binary')
        else:
            output.mkdir(parents=True, exist_ok=False)
            manifest = dict(contract=contract, verified_samples=0, export_complete=False)
            done = 0
            for bundle in bundles:
                path = output/bundle['name']
                with path.with_suffix('.bin').open('xb'):
                    pass
                _json_write(path.with_suffix('.probe.json'), bundle['probe'])
            _json_write(manifest_path, manifest)

        def encoded(start, stop):
            # All active raw channels are checked; unused in-vivo channels excluded.
            count = 4096 if array == 'in-vitro' else 2048
            block = raw[:count, start:stop]
            if np.any(block > 4095):
                raise ValueError('Raw ADC codes must be in 0..4095')
            return [(block[b['source_channel_indices'], :].T.astype('<i2').tobytes())
                    for b in bundles]

        # Revalidate all committed data before any mutation, including on complete exports.
        for start in range(0, done, block_samples):
            stop = min(start+block_samples, done)
            for bundle, data in zip(bundles, encoded(start, stop)):
                with (output/(bundle['name']+'.bin')).open('rb') as handle:
                    handle.seek(start*len(bundle['source_channel_indices'])*2)
                    if handle.read(len(data)) != data:
                        raise ValueError('Committed binary does not match raw source')
            if progress is not None:
                progress(stop, total)
        if manifest.get('export_complete'):
            if done != total or any((output/(b['name']+'.bin')).stat().st_size != total*len(b['source_channel_indices'])*2 for b in bundles):
                raise ValueError('Invalid completed export size/checkpoint')
            return output
        for bundle in bundles:
            with (output/(bundle['name']+'.bin')).open('r+b') as handle:
                handle.truncate(done*len(bundle['source_channel_indices'])*2)
        for start in range(done, total, block_samples):
            stop = min(start+block_samples, total)
            for bundle, data in zip(bundles, encoded(start, stop)):
                with (output/(bundle['name']+'.bin')).open('r+b') as handle:
                    handle.seek(start*len(bundle['source_channel_indices'])*2)
                    handle.write(data)
                    handle.flush()
                    handle.seek(start*len(bundle['source_channel_indices'])*2)
                    if handle.read(len(data)) != data:
                        raise OSError('Binary read-back verification failed')
            manifest['verified_samples'] = stop
            _json_write(manifest_path, manifest)
            if progress is not None:
                progress(stop, total)
        if source.stat().st_size != stat.st_size or source.stat().st_mtime_ns != stat.st_mtime_ns:
            raise ValueError('Source changed during export')
        manifest['export_complete'] = True
        _json_write(manifest_path, manifest)
    return output


def main(argv=None):
    """CLI for the export-kilosort subcommand."""
    import argparse
    import signal
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--output', required=True, help='New export directory')
    parser.add_argument('--array', required=True, choices=['in-vitro', 'in-vivo'])
    parser.add_argument('--fs', required=True, type=float, help='Actual sample rate in Hz')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--shank', type=int, choices=range(1, 5))
    group.add_argument('--split-shanks', action='store_true')
    parser.add_argument('--dataset', default='signals')
    parser.add_argument('--adc-range-v', type=float, default=3.3)
    parser.add_argument('--gain', type=float, help='Signed calibration metadata only')
    parser.add_argument('--offset', type=float, default=0., help='ADC volts; metadata only')
    parser.add_argument('--block-samples', type=int, default=1024)
    parser.add_argument('--resume', action='store_true')
    args = vars(parser.parse_args(argv))
    stopped = False
    def stop(signum, frame):
        nonlocal stopped
        stopped = True
    def progress(done, total):
        print(f'{done}/{total} samples verified', flush=True)
        if stopped:
            raise KeyboardInterrupt
    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        print(f'Complete: {export_kilosort(**args, progress=progress)}')
    except KeyboardInterrupt:
        print('Stopped. Repeat the identical command with --resume.', flush=True)
        raise SystemExit(130)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

"""Bounded-memory, read-only-source ADC conversion; no detector preprocessing."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json

import h5py
import numpy as np
from .validation import validate_raw_dataset

VERSION = '3.0.0'
CHECKPOINT_SCHEMA_VERSION = 3


def inspect_source(path):
    """List datasets without reading waveforms or guessing axes."""
    rows = []
    with h5py.File(path, 'r') as source:
        def visit(name, obj):
            if isinstance(obj, h5py.Dataset):
                rows.append(dict(dataset=name, shape=obj.shape, dtype=str(obj.dtype),
                                 chunks=obj.chunks, compression=obj.compression))
        source.visititems(visit)
    return rows


def convert_adc(source_path, output_path, *, dataset, layout, fs=10000.,
                adc_bits=12, adc_range_v=3.3, gain=-36., channel_start=0,
                channel_stop=None, compression='gzip', gzip_level=4,
                block_channels=16, block_samples=16384, progress=None, resume=False,
                output_dtype='float32', offset=0., input_referred=False):
    """Convert CNEA v5 (4096, N) uint16 ADC codes to float32/float64 volts.

    Subtract offset in ADC volts, then divide by gain only if input_referred=True.
    Codes must already be right-aligned: no implicit masks or bit shifts.
    Source is read-only. Exclusive output creation prevents overwriting any file.
    On failure an incomplete file remains; resume=True verifies committed blocks
    and rewrites the uncommitted tail. Legacy v1/v2 outputs are not resumable.
    """
    src, dst = Path(source_path).expanduser().resolve(), Path(output_path).expanduser().resolve()
    if src == dst or (dst.exists() and src.samefile(dst)) or (dst.exists() and not resume):
        raise FileExistsError('Output must be a new file, distinct from the source.')
    if resume and not dst.is_file():
        raise FileNotFoundError('Resume requires an existing v3 output file.')
    for name, value in dict(adc_bits=adc_bits, channel_start=channel_start, block_channels=block_channels, block_samples=block_samples, gzip_level=gzip_level).items():
        if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
            raise ValueError(f'{name} must be an integer.')
    if channel_stop is not None and (isinstance(channel_stop, bool) or not isinstance(channel_stop, (int, np.integer))):
        raise ValueError('channel_stop must be an integer.')
    if layout != 'channels-samples':
        raise ValueError('CNEA v5 raw data requires channels-samples layout and shape (4096, N).')
    if not (1 <= adc_bits <= 16) or int(adc_bits) != adc_bits:
        raise ValueError('adc_bits must be an integer from 1 to 16.')
    if not isinstance(input_referred, bool):
        raise ValueError('input_referred must be a bool.')
    for name, value in dict(fs=fs, adc_range_v=adc_range_v, gain=gain, offset=offset).items():
        if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.integer, np.floating)) or not np.isfinite(value):
            raise ValueError(f'{name} must be a finite real number.')
    if fs <= 0 or adc_range_v <= 0 or gain == 0:
        raise ValueError('fs and ADC range must be positive; signed gain must be nonzero.')
    if compression not in ('gzip', 'lzf') or not 0 <= gzip_level <= 9:
        raise ValueError('Use lossless gzip (level 0–9) or lzf.')
    if block_channels <= 0 or block_samples <= 0:
        raise ValueError('Block sizes must be positive.')
    if not isinstance(output_dtype, str) or output_dtype not in ('float32', 'float64'):
        raise ValueError('output_dtype must be float32 or float64.')
    storage_dtype = np.dtype('<f4' if output_dtype == 'float32' else '<f8')
    stat_before = src.stat()
    adc_scale = adc_range_v / (2 ** adc_bits)
    applied_gain = gain if input_referred else 1.
    scale = adc_scale / applied_gain
    def voltage(codes):
        # Keep operation order explicit: offset is in ADC volts, before gain.
        return ((codes.astype(np.float64) * adc_scale - offset) / applied_gain).astype(storage_dtype)
    # Prove the requested scale is representable and retains every ADC code.
    with np.errstate(over='ignore', invalid='ignore'):
        levels = voltage(np.arange(2 ** adc_bits, dtype=np.float64))
    if not np.all(np.isfinite(levels)) or np.unique(levels).size != levels.size:
        raise ValueError(f'Calibration does not preserve all ADC levels in {output_dtype}.')
    digest = hashlib.sha256()
    with h5py.File(src, 'r') as source:
        if dataset not in source:
            raise ValueError(f'Raw dataset not found: {dataset}')
        raw = source[dataset]
        validate_raw_dataset(raw)
        n_channels, n_samples = raw.shape
        stop = n_channels if channel_stop is None else channel_stop
        if not 0 <= channel_start < stop <= n_channels or n_samples == 0:
            raise ValueError('Invalid channel range or empty recording.')
        count = stop - channel_start
        dst.parent.mkdir(parents=True, exist_ok=True)
        with h5py.File(dst, 'r+' if resume else 'x') as output:
            metadata = dict(converter_version=VERSION, checkpoint_schema_version=CHECKPOINT_SCHEMA_VERSION,
                            source_path=str(src), source_dataset=dataset,
                            source_shape=json.dumps(raw.shape), source_dtype=str(raw.dtype),
                            source_layout=layout, source_size_bytes=stat_before.st_size,
                            source_mtime_ns=stat_before.st_mtime_ns,

                            sampling_rate_hz=fs, units='V', axis_order='channels,samples',
                            adc_bits=adc_bits, adc_range_v=adc_range_v, signed_amplifier_gain=gain,
                            adc_offset_v=offset, input_referred=input_referred,
                            voltage_reference='amplifier_input' if input_referred else 'adc',
                            applied_amplifier_gain=applied_gain, conversion_factor_v_per_code=scale,
                            formula=f'{output_dtype}((float64(code) * (adc_range_v / 2**adc_bits) - adc_offset_v) / applied_amplifier_gain)',
                            calculation_dtype='float64', stored_dtype=output_dtype,
                            source_channel_start=channel_start, source_channel_stop_exclusive=stop,
                            source_sample_start=0, source_sample_stop_exclusive=n_samples,
                            compression=compression, shuffle=True, fletcher32=True,
                            block_channels=block_channels, block_samples=block_samples,
                            verification=f'every stored block read back and compared exactly to expected {output_dtype}')
            if compression == 'gzip':
                metadata['gzip_level'] = gzip_level
            shape = (count, n_samples)
            chunks = (min(block_channels, count), min(block_samples, n_samples))
            n_blocks = ((count + block_channels - 1)//block_channels) * ((n_samples + block_samples - 1)//block_samples)
            if resume:
                if output.attrs.get('converter_version') != VERSION or '_checkpoints' not in output:
                    raise ValueError('No compatible v3 checkpoints. Legacy v1/v2 files cannot be resumed; start a new output.')
                for key, value in metadata.items():
                    if key not in output.attrs or output.attrs[key] != value:
                        raise ValueError(f'Resume metadata mismatch: {key}')
                signals = output['signals']
                for key, value in dict(units='V', sampling_rate_hz=fs,
                                       axis_order='channels,samples',
                                       voltage_reference=metadata['voltage_reference']).items():
                    if signals.attrs.get(key) != value:
                        raise ValueError(f'Resume signals metadata mismatch: {key}')
                if (signals.shape != shape or signals.dtype != storage_dtype or
                    signals.chunks != chunks or signals.compression != compression or
                    not signals.shuffle or not signals.fletcher32 or
                    (compression == 'gzip' and signals.compression_opts != gzip_level)):
                    raise ValueError('Resume output schema mismatch.')
                if not np.array_equal(output['source_channel_indices'][:], np.arange(channel_start, stop)):
                    raise ValueError('Resume channel mapping mismatch.')
                checkpoints = output['_checkpoints']
                if checkpoints.shape != (n_blocks,) or checkpoints.dtype != np.dtype('S64'):
                    raise ValueError('Invalid checkpoint schema.')
                marks = checkpoints[:]
                missing = np.flatnonzero(marks == b'')
                committed = int(missing[0]) if len(missing) else n_blocks
                if np.any(marks[committed:] != b''):
                    raise ValueError('Noncontiguous checkpoints; refusing resume.')
                if output.attrs.get('conversion_complete', False) and committed != n_blocks:
                    raise ValueError('Complete marker conflicts with checkpoints.')
            else:
                output.attrs.update(metadata)
                output.attrs.update(conversion_complete=False, created_utc=datetime.now(timezone.utc).isoformat())
                kwargs = dict(compression=compression, shuffle=True, fletcher32=True)
                if compression == 'gzip':
                    kwargs['compression_opts'] = gzip_level
                signals = output.create_dataset('signals', shape, dtype=storage_dtype, chunks=chunks, **kwargs)
                signals.attrs.update(units='V', sampling_rate_hz=fs, axis_order='channels,samples',
                                     voltage_reference=metadata['voltage_reference'])
                output.create_dataset('source_channel_indices', data=np.arange(channel_start, stop, dtype=np.int64))
                checkpoints = output.create_dataset('_checkpoints', (n_blocks,), dtype='S64',
                                                    chunks=(min(n_blocks, 1024),), fletcher32=True)
                checkpoints.attrs['meaning'] = 'SHA256 of canonical little-endian uint16 source block; empty means uncommitted'
                output.flush()
                committed = 0
            block_index = 0
            lo, hi, done = 65535, 0, 0
            try:
                for c in range(channel_start, stop, block_channels):
                    end = min(c + block_channels, stop)
                    for t in range(0, n_samples, block_samples):
                        te = min(t + block_samples, n_samples)
                        codes = raw[c:end, t:te]
                        bmin, bmax = int(codes.min()), int(codes.max())
                        if bmax >= 2 ** adc_bits:
                            raise ValueError(f'ADC code {bmax} exceeds {adc_bits}-bit range at channels {c}:{end}, samples {t}:{te}; no mask applied.')
                        lo, hi = min(lo, bmin), max(hi, bmax)
                        raw_bytes = np.ascontiguousarray(codes, dtype='<u2').tobytes()
                        block_hash = hashlib.sha256(raw_bytes).hexdigest().encode('ascii')
                        digest.update(raw_bytes)
                        values = voltage(codes)
                        target = np.s_[c-channel_start:end-channel_start, t:te]
                        if block_index < committed:
                            # Revalidate raw identity and persisted values before trusting a checkpoint.
                            if checkpoints[block_index] != block_hash or not np.array_equal(signals[target], values):
                                raise IOError(f'Checkpoint verification failed at block {block_index}; no repair attempted.')
                        else:
                            signals[target] = values
                            output.flush()
                            if not np.array_equal(signals[target], values):
                                raise IOError('Read-back verification failed.')
                            # Commit only after values have been written, flushed and verified.
                            checkpoints[block_index] = block_hash
                            output.flush()
                        block_index += 1
                        done += codes.size
                        if progress:
                            progress(done, count * n_samples)
                stat_after = src.stat()
                if (stat_after.st_size, stat_after.st_mtime_ns) != (stat_before.st_size, stat_before.st_mtime_ns):
                    raise IOError('Source file changed during conversion.')
                if 'conversion_error' in output.attrs:
                    del output.attrs['conversion_error']
                output.attrs.update(raw_code_min=lo, raw_code_max=hi,
                    raw_blocks_sha256=digest.hexdigest(),
                    raw_hash_order='channel blocks outer, sample blocks inner; each block C-order little-endian uint16; selected data only, not whole source file',
                    block_channels=block_channels, block_samples=block_samples,
                    samples_verified=done, completed_utc=datetime.now(timezone.utc).isoformat(),
                    conversion_complete=True)
                output.flush()
            except BaseException as exc:
                output.attrs['conversion_complete'] = False
                output.attrs['conversion_error'] = f'{type(exc).__name__}: {exc}'
                output.flush()
                raise
    return dst

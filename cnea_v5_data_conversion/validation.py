"""Read-only structural validation of CNEA v5 raw HDF5 datasets."""
import h5py


def validate_raw_dataset(raw):
    """Require channels-first (4096, N), N > 0, unsigned 16-bit data."""
    if not isinstance(raw, h5py.Dataset):
        raise ValueError('Raw data must be an HDF5 dataset, not a group.')
    if raw.dtype.kind != 'u' or raw.dtype.itemsize != 2:
        raise ValueError(f'Raw data must have dtype uint16; found {raw.dtype}.')
    if raw.ndim != 2 or raw.shape[0] != 4096 or raw.shape[1] <= 0:
        raise ValueError(f'Raw data must have shape (4096, N) with N > 0; found {raw.shape}.')


def verify_raw(path, *, dataset='signals'):
    """Check shape and dtype only, without scanning samples or writing any file.

    Return a JSON-compatible report on success; raise ValueError for invalid
    structure or a missing dataset. HDF5/file access errors propagate unchanged.
    Both little- and big-endian uint16 are accepted. This does not establish
    ADC-code range, waveform validity or full-file integrity.
    """
    with h5py.File(path, 'r') as source:
        if dataset not in source:
            raise ValueError(f'Raw dataset not found: {dataset}')
        raw = source[dataset]
        validate_raw_dataset(raw)
        return dict(valid=True, dataset=dataset, shape=list(raw.shape),
                    dtype=str(raw.dtype), checks=['shape', 'dtype'],
                    samples_scanned=False)

"""Optional CPU reader smoke check; install this package and kilosort==4.1.7 first.

Runs synthetic exports only. Does not sort spikes, download templates or use a GPU.
Not part of the lightweight dependency/test suite; reports the installed version.
"""
import json
import os
from pathlib import Path
import tempfile
from importlib.metadata import version


def main():
    with tempfile.TemporaryDirectory(prefix='cnea-kilosort-') as directory:
        work = Path(directory)
        os.environ['MPLCONFIGDIR'] = str(work/'matplotlib')
        os.environ['KILOSORT_LOCAL_DOWNLOADS_PATH'] = str(work/'kilosort')
        import h5py
        import numpy as np
        import torch
        from kilosort.io import BinaryRWFile, load_probe
        from cnea_v5_data_conversion import export_kilosort

        source = work/'raw.h5'
        raw = ((np.arange(4096)[:, None]*7 + np.arange(512)[None, :]*13) % 4096).astype('uint16')
        with h5py.File(source, 'w') as h:
            h['signals'] = raw
        modes = [dict(array='in-vitro'), dict(array='in-vivo'),
                 dict(array='in-vivo', shank=3), dict(array='in-vivo', split_shanks=True)]
        checked = 0
        for index, settings in enumerate(modes):
            output = export_kilosort(source, work/str(index), fs=10000, **settings)
            manifest = json.loads((output/'export.json').read_text())
            assert manifest['export_complete']
            for bundle in manifest['contract']['bundles']:
                probe = load_probe(output/(bundle['name']+'.probe.json'))
                ids = bundle['source_channel_indices']
                assert probe['n_chan'] == len(ids)
                np.testing.assert_array_equal(probe['chanMap'], np.arange(len(ids)))
                for key in ('xc', 'yc', 'kcoords'):
                    np.testing.assert_array_equal(probe[key], bundle['probe'][key])
                reader = BinaryRWFile(output/(bundle['name']+'.bin'), len(ids),
                                      dtype='int16', fs=10000, NT=256,
                                      device=torch.device('cpu'))
                assert reader.shape == (512, len(ids)), reader.shape
                actual = np.array(reader[:], copy=True)
                np.testing.assert_array_equal(actual, raw[ids, :].T)
                del reader
                checked += 1
        print(f'Kilosort {version("kilosort")}: {checked} binary/probe pairs passed CPU reader checks.')
        print('No spike sorting, GPU or biological-quality validation performed.')


if __name__ == '__main__':
    main()

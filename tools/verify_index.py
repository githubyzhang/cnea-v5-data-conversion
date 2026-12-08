"""Verify index hashes, then install only the expected wheel with pip hash checking."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

NAME = 'cnea-v5-data-conversion'
VERSION = '2.0.0'
WHEEL = 'cnea_v5_data_conversion-2.0.0-py3-none-any.whl'
SDIST = 'cnea_v5_data_conversion-2.0.0.tar.gz'


def check_metadata(data, expected):
    if data['info']['version'] != VERSION:
        raise ValueError('Index version mismatch')
    rows = data['urls']
    if len(rows) != len(expected) or {row['filename'] for row in rows} != set(expected):
        raise ValueError('Index artifact set mismatch')
    for row in rows:
        if row.get('yanked') or row['digests']['sha256'] != expected[row['filename']]:
            raise ValueError('Index hash mismatch or yanked file: ' + row['filename'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('index', choices=['testpypi', 'pypi'])
    parser.add_argument('artifacts', type=Path)
    args = parser.parse_args()
    expected = {name: hashlib.sha256((args.artifacts / name).read_bytes()).hexdigest()
                for name in (WHEEL, SDIST)}
    host = 'test.pypi.org' if args.index == 'testpypi' else 'pypi.org'
    for attempt in range(6):
        try:
            with urllib.request.urlopen(f'https://{host}/pypi/{NAME}/{VERSION}/json', timeout=20) as response:
                check_metadata(json.load(response), expected)
            break
        except (urllib.error.URLError, ValueError, KeyError) as error:
            if attempt == 5:
                raise
            print(f'Waiting for index visibility: {error}', flush=True)
            time.sleep(10)
    with tempfile.TemporaryDirectory(prefix='cnea-index-') as directory:
        requirements = Path(directory) / 'requirements.txt'
        requirements.write_text(f'{NAME}=={VERSION} --hash=sha256:{expected[WHEEL]}\n')
        subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-cache-dir', '--force-reinstall',
                        '--index-url', f'https://{host}/simple/', '--no-deps',
                        '--only-binary=:all:', '--require-hashes', '-r', str(requirements)],
                       cwd=directory, check=True, timeout=120)
    print(f'{host}: exact release hashes verified and wheel installed.')


if __name__ == '__main__':
    main()

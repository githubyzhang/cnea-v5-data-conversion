"""Build and test wheel/sdist installations in fresh environments; no uploads."""
import argparse
from email.parser import BytesParser
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile


def inspect_artifact(path, root):
    """Reject unexpected archive files and compare packaged sources to this tree."""
    package_files = {str(p.relative_to(root)).replace(os.sep, '/')
                     for package in ('cnea_v5_data_conversion',)
                     for p in (root / package).iterdir()
                     if p.suffix == '.py' or p.name == 'README.md'}
    if path.suffix == '.whl':
        with zipfile.ZipFile(path) as archive:
            content = {name: archive.read(name) for name in archive.namelist()}
        prefix = 'cnea_v5_data_conversion-2.0.1.dist-info/'
        generated = {prefix + name for name in
                     ('METADATA', 'WHEEL', 'entry_points.txt', 'top_level.txt', 'RECORD')}
        expected = package_files | generated | {prefix + 'licenses/LICENSE'}
        metadata = content[prefix + 'METADATA']
        license_data = content[prefix + 'licenses/LICENSE']
        source_files = package_files
    else:
        with tarfile.open(path) as archive:
            content = {}
            for member in archive.getmembers():
                if member.isdir():
                    continue
                if not member.isfile() or not member.name.startswith('cnea_v5_data_conversion-2.0.1/'):
                    raise ValueError(f'Unexpected source archive member: {member.name}')
                name = str(PurePosixPath(member.name).relative_to('cnea_v5_data_conversion-2.0.1'))
                content[name] = archive.extractfile(member).read()
        source_files = package_files | {'LICENSE', 'MANIFEST.in', 'pyproject.toml'} | {
            'tests/' + p.name for p in (root / 'tests').glob('*.py')}
        generated = {'PKG-INFO', 'setup.cfg'} | {'cnea_v5_data_conversion.egg-info/' + name
            for name in ('PKG-INFO', 'SOURCES.txt', 'dependency_links.txt', 'entry_points.txt',
                         'requires.txt', 'top_level.txt')}
        expected = source_files | generated
        metadata = content['PKG-INFO']
        license_data = content['LICENSE']
    if set(content) != expected:
        raise ValueError(f'{path.name}: extra={set(content)-expected}, missing={expected-set(content)}')
    for name in source_files:
        if content[name] != (root / name).read_bytes():
            raise ValueError(f'Packaged source differs: {name}')
    if license_data != (root / 'LICENSE').read_bytes():
        raise ValueError('Packaged license differs')
    metadata = BytesParser().parsebytes(metadata)
    for key, value in {'Name': 'cnea-v5-data-conversion', 'Version': '2.0.1',
                       'License-Expression': 'MIT', 'Requires-Python': '>=3.10'}.items():
        if metadata[key] != value:
            raise ValueError(f'Unexpected {key}: {metadata[key]}')
    return {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'files': sorted(content)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New artifact directory')
    parser.add_argument('--dependencies', choices=['current', 'minimum'], default='current')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    env = {key: value for key, value in os.environ.items()
           if key not in ('PYTHONPATH', 'PYTHONHOME')}
    env.update(PIP_DISABLE_PIP_VERSION_CHECK='1', PIP_NO_CACHE_DIR='1')

    def run(*command, cwd=root):
        subprocess.run([str(x) for x in command], cwd=cwd, env=env, check=True, timeout=600)

    run(sys.executable, '-m', 'build', '--outdir', output)
    artifacts = [output / 'cnea_v5_data_conversion-2.0.1-py3-none-any.whl',
                 output / 'cnea_v5_data_conversion-2.0.1.tar.gz']
    evidence = {p.name: inspect_artifact(p, root) for p in artifacts}
    run(sys.executable, '-m', 'twine', 'check', '--strict', *artifacts)
    for artifact in artifacts:
        with tempfile.TemporaryDirectory(prefix='cnea-ci-') as directory:
            install = Path(directory)
            venv.EnvBuilder(with_pip=True).create(install / 'venv')
            python = install / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
            constraints = []
            if args.dependencies == 'minimum':
                constraint_file = install / 'constraints.txt'
                constraint_file.write_text('numpy==1.24.0\nh5py==3.10.0\n')
                constraints = ['--constraint', constraint_file]
            run(python, '-m', 'pip', 'install', *constraints, artifact, cwd=install)
            run(python, root / 'tools/check_installed.py', cwd=install)
            run(python, '-m', 'pip', 'freeze', cwd=install)
    (output / 'verified-artifacts.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print('Wheel and source archive installation checks passed.', flush=True)


if __name__ == '__main__':
    main()

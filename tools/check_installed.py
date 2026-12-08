"""Run synthetic tests and all entry points outside the checkout.

Usage: /absolute/path/to/clean/venv/bin/python tools/check_installed.py
Install the candidate wheel into that environment first.
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import os

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="cnea-installed-") as directory:
    work = Path(directory)
    shutil.copytree(root / "tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    def run(*args):
        env = {key: value for key, value in os.environ.items()
               if key not in ('PYTHONPATH', 'PYTHONHOME')}
        subprocess.run(args, cwd=work, env=env, check=True, timeout=120)
    run(sys.executable, "-I", "-c", "import cnea_v5_data_conversion as c; "
        "from importlib.metadata import version, distribution; "
        "from cnea_v5_data_conversion.conversion import VERSION; "
        "assert {e.name for e in distribution('cnea-v5-data-conversion').entry_points} == {'cnea-v5-data-conversion'}; "
        "assert c.__version__ == version('cnea-v5-data-conversion'); "
        "print('Installed:', c.__file__, 'distribution:', version('cnea-v5-data-conversion'), "
        "'converter:', VERSION)")
    run(sys.executable, "-I", "-m", "unittest", "discover", "-s", str(work / "tests"), "-v")
    for module in ("cnea_v5_data_conversion",):
        run(sys.executable, "-I", "-m", module, "--help")
    for command in ("cnea-v5-data-conversion",):
        suffix = ".exe" if sys.platform == "win32" else ""
        run(str(Path(sys.executable).parent / (command + suffix)), "--help")
    run(sys.executable, "-I", "-m", "cnea_v5_data_conversion", "export-kilosort", "--help")
    run(sys.executable, "-m", "pip", "check")

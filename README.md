# cnea-v5-data-conversion

Convert CNEA v5 uint16 HDF5 recordings into float32 or float64 volts with
read-back verification, bounded-memory processing and resumable checkpoints.
Original recordings are opened read-only.

**Version 2.0.1 is available on [PyPI](https://pypi.org/project/cnea-v5-data-conversion/2.0.1/).**
This documentation update clarifies calibration, channel mappings and export usage;
conversion behavior and checkpoint compatibility are unchanged.

Requires Python 3.10+; NumPy and h5py are installed automatically. Install in a
virtual environment:

```sh
python -m pip install cnea-v5-data-conversion
python -m cnea_v5_data_conversion --help
```

To pin this release, use `python -m pip install cnea-v5-data-conversion==2.0.1`.
See [release details and verification](PUBLISHING.md#release-201).

## Verify and convert

Raw data must be a uint16 dataset with shape **(4096, N)**, N > 0, channels first.
Every conversion enforces this requirement. A separate read-only check is available:

```sh
cnea-v5-data-conversion raw.h5 --inspect
cnea-v5-data-conversion raw.h5 --verify-raw --dataset signals
cnea-v5-data-conversion raw.h5 --dataset signals --layout channels-samples --output adc_volts.h5
```

Verification checks shape/type only, not every sample's integrity or ADC range.
During conversion, selected samples are checked against the configured bit range.
Choose an explicit dataset name from inspection; do not assume it is always signals.

```python
from cnea_v5_data_conversion import verify_raw, convert_adc

print(verify_raw("raw.h5", dataset="signals"))
convert_adc(
    "raw.h5", "adc_volts.h5",
    dataset="signals", layout="channels-samples",
    offset=0.0, output_dtype="float32", input_referred=False,
)
```

## Voltage reference and calibration

Default output is **voltage measured at the ADC**, with no gain division:

```text
ADC voltage = raw_code × (adc_range_v / 2**adc_bits) − offset
Input-referred voltage = ADC voltage / gain   (only when enabled)
```

Offset is in **ADC volts**, subtracted before gain division; default 0. ADC defaults
are 12 bits and 3.3 V; sampling metadata defaults to 10 kHz. There is no filtering,
automatic baseline correction, bit masking or resampling. Confirm calibration for
your recording. `output_dtype` accepts float32 (default) or float64; float64 doubles
uncompressed bytes/value and retains more numerical precision, not more ADC resolution.

To obtain amplifier-input-referred voltages, enable `input_referred=True` and
supply the signed gain. Common CNEA v5 values are **-36** for intracellular/low-gain
recordings and **-400** for extracellular/high-gain recordings. Other finite nonzero
gains are allowed. Default gain -36 is used only when input-referred mode is enabled.

```sh
cnea-v5-data-conversion raw.h5 --dataset signals --layout channels-samples --output input_volts.h5 --input-referred --gain -400 --output-dtype float64
```

Add `--offset VALUE` for a known ADC voltage offset. Output signals are channels ×
samples in volts. Channel selection is allowed after validating the full 4096-channel
source. Gzip level **4**, shuffle and Fletcher32 remain the defaults.

### Check your acquisition settings

The **3.3 V range and ADC-referred output are defaults**, not settings detected
from the recording. A 1 V acquisition needs `adc_range_v=1.0` (`--adc-range-v 1.0`).
For amplifier-input voltage, explicitly enable input referral and supply the signed
gain. `fs` records metadata only: set the actual rate (for example, 10,080 Hz when
that is the physical rate), and do not confuse it with a historical 10,000 Hz
analysis axis. No resampling is performed. See the
[calibration checklist](cnea_v5_data_conversion/README.md#choose-calibration-for-your-recording).

## Kilosort export

Export unchanged 12-bit ADC counts as little-endian int16, with JSON probe
geometry and calibration/source metadata. In vitro uses 4096 sites on a 64x64
20 um grid. In vivo uses 2048 sites on four shanks, with combined, individual
(`--shank 1` through `4`), or split-all output:

```sh
cnea-v5-data-conversion export-kilosort raw.h5 --output kilosort_export --array in-vivo --fs 10000 --split-shanks --gain -400
```

Supply the actual sample rate. Gain records calibration only; binary values remain
ADC counts with unchanged ADC polarity. Only raw HDF5 input is accepted.
Each binary has its own probe JSON; export.json records source channel IDs and
completion. Repeat identical settings with `--resume` after interruption; only
consume files when `export_complete` is true. See the [package guide](cnea_v5_data_conversion/README.md#kilosort-int16-export)
for all modes, geometry, Kilosort settings and recovery limits.

Public shank selections and `shank-N` filenames use **1–4**; probe `kcoords`
uses **0–3**. Source channel IDs are original acquisition rows; binary columns
are positions in the selected export. They are not interchangeable when using
per-shank files or migrating from spatially ordered data. Translate exclusion
lists via source IDs. See [mapping examples](cnea_v5_data_conversion/README.md#source-ids-binary-columns-and-shank-numbering).

**Int16 exports preserve nonnegative ADC-count polarity.** They do not apply
negative-gain inversion, centering or filtering. Kilosort does not automatically
read the calibration from `export.json`; reassess scale/sign settings when
migrating from float-voltage input. See [sorter migration guidance](cnea_v5_data_conversion/README.md#adc-count-polarity-and-sorter-migration).

## Block sizes and performance

Use `--inspect` to see source chunk sizes. Sample blocks matching chunk lengths
(or multiples) and larger channel blocks can reduce repeated chunk access, within
RAM limits. For `(4096,1000)` source chunks and channels `0:2048`, consider testing
voltage blocks `(2048,1000)` and export `block_samples=1000`. The selected channels
cover only half a source chunk; this is not a universal optimum. Defaults are
unchanged. See [chunk-aware guidance](cnea_v5_data_conversion/README.md#choosing-blocks-for-chunked-hdf5-input)
for memory, compression, interruption and resume tradeoffs.

## Resume and limits

Use a new output path. After interruption, repeat the identical command/settings
with `--resume` (or resume=True in Python). Source identity, calibration, offset,
voltage reference, dtype, block sizes and compression must match. Only use a full
recording downstream when `conversion_complete` is true.

Use the **package version** for installation and support. Output metadata retains
internal resume identifiers, including the legacy `converter_version=3.0.0` field;
this is not another package or a separately released engine. They are unchanged
between packages 2.0.0 and 2.0.1. See [compatibility identifiers](cnea_v5_data_conversion/README.md#output-compatibility-identifiers).
Old converter v1/v2 output files cannot resume; preserve them and start fresh. Resume cannot repair damaged HDF5 files or guarantee
recovery after power loss/hard termination. Keep HDF5 locking enabled and use one
writer per output. Resume after reboot is explicit.

See the [package guide](cnea_v5_data_conversion/README.md) for the full API,
calibration formula, output metadata and recovery contract.

## Tests and publishing

For development, clone this repository and run the following from its root:

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python -m unittest discover -s tools/tests -v
python -m pip install build twine
python tools/ci_check.py --output dist/local-check
```

Use a fresh output directory. Tests use synthetic data and fresh outputs; artifact
checks install outside the checkout. Local checks cover macOS ARM64/Python 3.11.
Release CI passed all seven jobs: Python 3.10/3.14 on Linux, macOS and Windows,
plus minimum dependencies on Linux. Fresh installations from both PyPI and
TestPyPI passed all 50 package tests, CLI checks and `pip check`. Four offline
publishing-helper tests also passed. POSIX SIGTERM is skipped on Windows;
deterministic signal tests do not prove real Windows console-event behavior.

Kilosort 4.1.7's actual CPU reader and probe loader passed seven binary/probe
checks across all export modes. To repeat this optional check, install this package and Kilosort 4.1.7
in a separate environment and run `python tools/check_kilosort.py` from a clone
of this repository. GPU sorting, biological sorting quality and full-recording
performance are not established by these checks.

The test workflow never publishes. The separate [manual publishing workflow](PUBLISHING.md)
uses TestPyPI verification and independent environment approvals before PyPI upload.

## Author and license

Author and maintainer: Yuchang Zhang.
Contact: yuchang.zhang6@gmail.com.

[MIT License](LICENSE). Copyright (c) 2026 Yuchang Zhang.

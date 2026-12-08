# cnea-v5-data-conversion — CNEA v5 ADC conversion

Read-only-source conversion of CNEA v5 uint16 HDF5 recordings to float32 or
float64 volts, with bounded-memory processing, compression, read-back verification
and resumable checkpoints. NumPy and h5py are the only runtime dependencies.

## Installation and versioning

Requires Python 3.10+. Install in a virtual environment:

```sh
python -m pip install cnea-v5-data-conversion
```

This guide describes distribution **2.0.1**. The command above installs the latest
published release. To select this version once it is available, use
`python -m pip install cnea-v5-data-conversion==2.0.1`. For an unpublished candidate,
install its reviewed local wheel instead. From a development checkout, use
`python -m pip install .` in the directory containing pyproject.toml.
The Python import is `cnea_v5_data_conversion`; the command is
`cnea-v5-data-conversion`. No alternative import or command names are installed.
**2.0.1 is the package version to use for installation and support requests.**
Output files also carry internal compatibility identifiers; these are not additional
packages to install. See [output compatibility identifiers](#output-compatibility-identifiers)
when inspecting metadata or resuming an existing output.

## Verify raw data

Every conversion first requires the selected raw dataset to have:

- Shape **(4096, N)** with N > 0: channels first, samples second.
- Dtype **uint16** (either byte order).

Verification also has a standalone API and CLI, both read-only:

```python
from cnea_v5_data_conversion import inspect_source, verify_raw

print(inspect_source("raw.h5"))  # List datasets without guessing which to convert.
print(verify_raw("raw.h5", dataset="signals"))
```

```sh
cnea-v5-data-conversion raw.h5 --inspect
cnea-v5-data-conversion raw.h5 --verify-raw --dataset signals
```

`--verify-raw` defaults to dataset `signals`; it prints a report and exits 0 for
qualified structure, or exits nonzero for invalid structure/access errors. The API
raises ValueError for invalid structure or missing dataset; file/HDF5 access errors
propagate. A successful structural check does **not** scan all samples, establish
ADC-code range or prove full-file integrity. During conversion, each selected block
is read and checked against the configured ADC bit range. No masks or bit shifts
are applied. Transposed or reduced-channel raw files are rejected; select channels
from the qualified 4096-channel source using channel_start/channel_stop instead.

## Conversion and calibration

```python
from cnea_v5_data_conversion import convert_adc

convert_adc(
    "raw.h5", "adc_volts.h5",
    dataset="signals", layout="channels-samples",
    fs=10000, adc_bits=12, adc_range_v=3.3,
    offset=0.0, output_dtype="float32", input_referred=False,
    channel_start=0, channel_stop=2048,
    block_channels=16, block_samples=16384,
)
```

### Choose calibration for your recording

**Defaults are a 3.3 V ADC range and ADC-referred volts.** They are not inferred
from the file, array type or recording mode. Before converting, confirm:

| Setting | Default | What to check |
| --- | --- | --- |
| `adc_range_v` | `3.3` V | Use the acquisition's actual full-scale range; set `1.0` explicitly for a 1 V recording. |
| `input_referred` | `False` | Enable only when amplifier-input voltage is wanted. |
| `gain` | `-36` | Used only for input referral; e.g. `-400` for high gain. Confirm signed gain. |
| `offset` | `0.0` ADC V | Subtracted before gain division; agreement with a historical formula does not establish hardware offset calibration. |
| `fs` | `10000` Hz | Set the actual sampling rate; this only records metadata and does not resample data. |

For example, **only if your acquisition used a 1 V range and 10,080 Hz**, set
`adc_range_v=1.0, fs=10080`; for input-referred high-gain voltage also set
`input_referred=True, gain=-400`. With zero offset, leaving 3.3 V for that 1 V recording scales the
result by 3.3, so this is a calibration choice, not an automatic correction.
A prior nominal 10,000 Hz analysis axis is not interchangeable with 10,080 Hz:
keep sampling-rate assumptions matched when comparing time axes or sorter runs.

Default output is **ADC voltage**, not amplifier-input-referred voltage.
Arithmetic is performed in float64, in this order:

```text
adc_voltage = float64(raw_code) * (adc_range_v / 2**adc_bits) - offset
voltage = adc_voltage / gain    if input_referred=True
voltage = adc_voltage           otherwise
stored_value = output_dtype(voltage)
```

`offset` is a finite scalar in **ADC volts**, default 0; it is subtracted before
any gain division. For example, offset=1.65 subtracts 1.65 V at the ADC, not 1.65
codes and not 1.65 V at the amplifier input. There is no automatic offset estimate,
baseline subtraction, filtering or resampling.

`output_dtype` accepts exactly `"float32"` (default) or `"float64"`. Float64 retains
more numerical precision but uses 8 bytes/value before compression, versus 4 for
float32. It does not increase the original ADC's measurement resolution. Both
modes reject calibration that produces nonfinite or merged ADC levels in the
selected storage type. All possible codes for the chosen adc_bits are checked.

`input_referred` is a bool, default False. Gain is not applied unless enabled:

```python
convert_adc(
    "raw.h5", "input_volts.h5",
    dataset="signals", layout="channels-samples",
    input_referred=True, gain=-36, offset=0.0, output_dtype="float64",
)
```

Common CNEA v5 signed gains supplied for this project:

| Recording mode | Gain |
| --- | --- |
| Intracellular / low gain | -36 |
| Extracellular / high gain | -400 |

Other finite, nonzero positive or negative gains are allowed. The gain parameter
retains default -36 for intracellular convenience, but is ignored arithmetically
unless input_referred=True. It is still validated and recorded in both modes;
resume requires the original gain setting even when not applied. The negative
sign matters: division reverses voltage polarity.

Defaults for ADC calibration are 12 bits and a 3.3 V span; fs=10000 records the
sampling rate as metadata only. Check settings against the acquisition system.
Channels are zero-based and channel_stop is exclusive; all time samples are kept.

## CLI

```sh
# ADC volts, float32, zero offset, gzip level 4:
cnea-v5-data-conversion raw.h5 --dataset signals --layout channels-samples --output adc_volts.h5

# Input-referred extracellular volts with an explicitly chosen ADC offset:
cnea-v5-data-conversion raw.h5 --dataset signals --layout channels-samples --output input_volts.h5 --input-referred --gain -400 --offset 1.65 --output-dtype float64
```

The second offset is an example, not a universal CNEA calibration. Use your own
measured/known value. `python -m cnea_v5_data_conversion` is equivalent. `--help`
lists all settings. After interruption, repeat the **identical original command**
with `--resume` added. The API uses resume=True with identical keyword arguments.
CLI Ctrl-C/SIGTERM requests a stop after a verified block; Windows forced process
termination is not cooperative SIGTERM delivery.

## Output, compression and provenance

Output `signals` is channels × samples in volts, float32 or float64. Output paths
must be new and distinct from the source, except for explicit resume. Raw files
are opened read-only. `source_channel_indices` maps output rows to source channels.

Gzip level **4** remains the default, with shuffle and Fletcher32 checksums. LZF
is also available. Compression preserves the stored float bytes exactly; numerical
rounding comes from arithmetic/casting. Output arrays require channels × samples ×
4 or 8 bytes before compression, plus HDF5 metadata. Working RAM additionally holds
raw blocks, float64 intermediate arrays and verification buffers; use smaller
blocks to reduce memory. Compressed file size depends on data; no fixed ratio is
promised. Match blocks to source chunks where practical.

### Choosing blocks for chunked HDF5 input

Use `inspect_source(path)` or `--inspect` to see each dataset's `chunks`, shape,
dtype and compression. Chunk shape is `(channels, samples)` for qualified inputs.
HDF5 accesses whole chunks internally; small channel slices can revisit large
chunks and repeat I/O/decompression, depending on source compression and cache.
The defaults (`block_channels=16`, `block_samples=16384`) prioritize bounded memory;
they are not tuned to every acquisition layout.

- Align sample blocks with the source sample-chunk length or an integer multiple
  when practical. The final block may be shorter.
- Consider larger channel blocks, up to the selected channel count, if memory
  permits. Channel selection boundaries may still cut through source chunks.
- Larger blocks use more RAM for raw samples, float64 intermediates, output and
  read-back buffers. They can also increase the time before cooperative stopping.
- For contiguous input (`chunks=None`), there is no chunk grid to align with;
  choose bounded blocks based on memory and measured throughput.

For a source chunked `(4096, 1000)` with channels `0:2048` selected, a reasonable
configuration to evaluate is `block_channels=2048, block_samples=1000` for voltage
conversion and `block_samples=1000` for Kilosort export. The 2048-channel selection
covers **half** a source chunk, not a fully aligned channel chunk. This reduces
channel slicing relative to 16-channel blocks, but is not a universal optimum.
Benchmark representative data on your storage using fresh outputs. Keep compression
settings fixed when comparing block sizes; gzip level 4 remains the default and
LZF is an optional lossless alternative. No default-block performance guarantee
or automatic chunk tuning is implied. Resume requires the original block settings.

Root metadata records source identity, axes, calibration, `adc_offset_v`,
`input_referred`, `signed_amplifier_gain`, `applied_amplifier_gain`, `stored_dtype`,
formula, versions, chunks, filters and verification counts. `voltage_reference` is
`adc` or `amplifier_input`, also stored on the signals dataset. Check the root
`conversion_complete` flag before downstream use of a full recording.

## Output compatibility identifiers

The package version identifies the software release. File compatibility identifiers
answer a different question: can this release safely interpret and resume an output?
They do not need to match the package version.

| Identifier | Value retained in package 2.0.1 | Meaning |
| --- | --- | --- |
| Package version (`__version__`, pip metadata) | `2.0.1` | User-facing software release |
| HDF5 `converter_version` | `3.0.0` | Legacy implementation identifier used in the exact-match resume check |
| HDF5 `checkpoint_schema_version` | `3` | HDF5 checkpoint structure |
| Binary export `contract.schema` | `1` | Export metadata/checkpoint contract |

The name `converter_version` predates this clarification. It is still written and
checked exactly as before; it is not a separately installed or independently
released engine. Both package 2.0.0 and 2.0.1 use that same `3.0.0` identifier.
Consequently, this field alone does not identify which package release wrote a
file. Record the installed package version separately if exact release provenance
is required; no new provenance field is added in this documentation-only update.

A documentation patch changes the package version without changing these resume
identifiers. Do not edit identifiers inside an output to force compatibility.
Old converter v1/v2 outputs still cannot resume: preserve them and start a new
output. Any future separation of implementation provenance from compatibility
checks requires an explicit, tested migration; this release does not change them.

## Checkpoint and resume contract

Each `_checkpoints` entry contains SHA-256 of one canonical little-endian uint16
raw block and is committed only after output flush and exact read-back verification.
An empty entry is uncommitted. Resume:

1. Requires converter 3.0.0/schema 3 and the same source path/size/mtime, dataset,
   calibration, offset, input-referred flag, gain, output dtype, selection, block
   sizes and compression. Mismatches are rejected before conversion writes.
2. Checks the signals dataset units, sampling rate, axes and voltage reference,
   then revalidates committed blocks against raw hashes and expected stored voltages.
3. Rewrites the uncommitted tail and marks completion after all blocks pass.

Corrupt or noncontiguous checkpoints cause an error; no silent repair. A completed
compatible output is reverified when resumed. The full raw-block digest describes
selected blocks in channel-block then sample-block order, not the whole raw file.

Resume is not HDF5 repair or guaranteed crash recovery. Power loss, hard kills,
unplugging or filesystem damage may leave an unreadable file. Flush is not a
power-loss durability guarantee. Keep HDF5 locking enabled, use one writer per
output, keep the source immutable and rerun explicitly after reboot. Do not clear
consistency flags or disable locks to force access. An interruption during initial
file creation may require a new output.

## Kilosort int16 export

Export raw **12-bit ADC counts** directly to uncompressed, little-endian int16
binary files. No voltage conversion, midpoint subtraction, polarity inversion,
filtering or resampling is performed. Codes 0..4095 are preserved exactly.
Only raw uint16 (4096, N) HDF5 input is accepted; converted voltage files are not
inputs to this exporter. The HDF5 voltage converter and its schema are unchanged.

```sh
# All 4096 in vitro channels; specify the recording's actual sample rate:
cnea-v5-data-conversion export-kilosort raw.h5 --output vitro_export --array in-vitro --fs 10000
# Combined 2048-channel in vivo export:
cnea-v5-data-conversion export-kilosort raw.h5 --output vivo_export --array in-vivo --fs 10000 --gain -400
# One shank (public numbering 1..4):
cnea-v5-data-conversion export-kilosort raw.h5 --output shank3_export --array in-vivo --fs 10000 --shank 3
# Four independent binaries and matching probe files in one export directory:
cnea-v5-data-conversion export-kilosort raw.h5 --output split_export --array in-vivo --fs 10000 --split-shanks
```

```python
from cnea_v5_data_conversion import export_kilosort, probe_geometry
export_kilosort('raw.h5', 'split_export', array='in-vivo', fs=10000,
                split_shanks=True, gain=-400, offset=0.0)
source_channels, probe = probe_geometry('in-vivo', shank=3)
```

`--dataset` defaults to signals. `--fs` is required; gain is optional (unknown by
default) and never inferred from array type. `--adc-range-v` defaults to 3.3;
`--gain` and `--offset` (ADC volts) record calibration only, never change binary
counts. When gain is supplied, physical input voltage can be recovered using
`(count * adc_range_v / 4096 - offset) / gain`. Negative gains reverse physical
polarity relative to the stored ADC counts; configure polarity deliberately in
the downstream sorter. Do not apply the gain twice or interpret counts as uV.

Outputs are `recording.bin` and `recording.probe.json` for combined arrays, or
`shank-N.bin` and `shank-N.probe.json` for individual shanks. Shared `export.json`
contains the exact source-channel list and probe for each binary, sample rate,
shape, dtype, calibration, source identity, export schema and completion state.
Keep this metadata with all binaries; when moving one shank, retain export.json
as well. Kilosort does not automatically consume this custom metadata file.

Binary order is all selected channels at time 0, then time 1, etc. Read using
`np.memmap(path, dtype='<i2', mode='r', shape=(n_samples, n_channels))`.
For Kilosort4, select dtype int16, set `n_chan_bin` to 4096, 2048 or 512 as
appropriate, supply the actual `fs`, and load the matching JSON probe. The probe's
`chanMap` indexes binary columns, while `source_channel_indices` in export.json
preserves original acquisition IDs. Binary channel order is ascending source ID;
shanks are selected by wiring lookup, not contiguous 512-channel slices.

### Source IDs, binary columns and shank numbering

| Identifier | Meaning | Range/convention |
| --- | --- | --- |
| Source channel ID | Original HDF5 row/acquisition channel | 0..4095; in vivo uses 0..2047 |
| Binary column / `chanMap` | Position in this specific exported file | 0..4095 in vitro; 0..2047 combined in vivo; 0..511 per shank |
| API/CLI `shank`, filename `shank-N` | User-facing shank selection | **1..4** |
| Probe `kcoords` | Physical shank ID | **0..3**, retained even in a single-shank file |

For example, `--shank 1` produces `shank-1.bin` with `kcoords=0`; source ID 64
is binary column 16 there. `--shank 2` produces `shank-2.bin` with `kcoords=1`;
its first binary column is source ID 16. These are wiring-mapping examples, not
contiguous 512-channel slices or spatial ordering. `probe_geometry` returns source
IDs and a probe whose `chanMap` is already local to the selected binary.

If an older pipeline uses zero-based shanks, translate its shank index to the
public argument by adding one. If it uses spatially ordered binary columns,
translate its exclusions through the **old source-ID mapping** before looking up
new binary columns. Never reuse old column numbers directly. For one bundle:

```python
import json
from pathlib import Path

metadata = json.loads(Path('split_export/export.json').read_text())
bundle = next(b for b in metadata['contract']['bundles'] if b['name'] == 'shank-1')
source_to_column = {source_id: column for column, source_id
                    in enumerate(bundle['source_channel_indices'])}
excluded_source_ids = [64]  # Example only; derive real exclusions from your old map.
excluded_columns = [source_to_column[ch] for ch in excluded_source_ids]
# [16]; an absent source ID raises KeyError rather than excluding a wrong channel.
```

### ADC-count polarity and sorter migration

Int16 files contain unchanged, nonnegative codes **0..4095**. They are neither
microvolts nor centered signed voltage. A negative amplifier gain reverses the
physical voltage polarity relative to these counts, but the exporter does not
perform that inversion. `gain`, `adc_range_v` and `offset` in `export.json` are
provenance/calibration metadata, **not automatically applied by Kilosort**.

When migrating from float32 input-voltage files, explicitly review dtype, channel
count, sample rate, probe mapping, scale and polarity settings. Do not copy a
voltage-file scaling factor or sign inversion blindly; avoid applying a gain or
inversion twice. Choose filtering/centering in the downstream pipeline deliberately.
This exporter preserves raw counts and does not prescribe universal sorter settings.

Geometry uses micrometers: in vitro is 64x64 at 20 um pitch (x=column, y=row).
In vivo is four 4x128 shanks, 30 um site pitch, 350 um shank pitch; row 0 is the
tip and increasing y points toward the base. The intentional routing correction
reverses rows in the last column of shank 3 and all columns of shank 4.
Per-shank probes retain global x coordinates and zero-based physical shank IDs
in `kcoords`. Channels 2048..4095 are unused in vivo and are never exported.

Use a new output directory and one writer per export. `--block-samples` defaults
to 1024; memory is bounded by a time block, including all active array channels.
All active array channels in each block are range-checked, even when selecting
one shank; unused in-vivo channels are excluded. Each binary block is read back
and checked byte-for-byte before advancing the shared checkpoint. No hashes are
required for resume: every committed byte is compared against freshly encoded
raw samples. Source files must remain immutable throughout export and resume.

After interruption, repeat identical settings with `--resume`. It verifies source
identity/settings, probe metadata and every committed binary block before removing
uncommitted tails and continuing. A completed export is also reverified on resume.
Only consume outputs when `export_complete` is true in export.json. Do not rename
files before resume. Missing/invalid manifests require a fresh output directory;
malformed completion/checkpoint metadata is rejected. Resume is not a general repair tool or power-loss durability guarantee. Export
schema 1 is independent of HDF5 converter schema 3. Progress reports sample frames,
including revalidation when resuming. Existing output directories are never
silently overwritten.

Tests validate binary layout, values and probe geometry using synthetic data.
They do not establish sorting quality, GPU capacity or Kilosort drift-correction
suitability for a 64x64 planar array; choose sorter parameters for your experiment.


An optional Kilosort4 reader integration check is available from the repository:

```sh
# Use a separate environment; Kilosort/PyTorch are not converter dependencies.
python -m pip install . 'kilosort==4.1.7'
python tools/check_kilosort.py
```

This creates synthetic exports for all four modes and checks seven binary/probe
pairs using Kilosort's real CPU reader and probe loader. It does not run sorting,
fetch templates or use a GPU. Keep the larger Kilosort dependency stack separate
from the lightweight converter installation.

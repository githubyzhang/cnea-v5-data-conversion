# cnea-v5-data-conversion — CNEA v5 ADC conversion

Read-only-source conversion of CNEA v5 uint16 HDF5 recordings to float32 or
float64 volts, with bounded-memory processing, compression, read-back verification
and resumable checkpoints. NumPy and h5py are the only runtime dependencies.

## Installation and versioning

Requires Python 3.10+. From the directory containing pyproject.toml:

```sh
python -m pip install .
```

Distribution version **2.0.0** is prepared locally, not published to PyPI.
The Python import is `cnea_v5_data_conversion`; the command is
`cnea-v5-data-conversion`. No alternative import or command names are installed.
The converter implementation is **3.0.0**, checkpoint schema **3**. These are
separate from the distribution version. Old v1/v2 outputs cannot resume with this
implementation: preserve those files and start a new output. No silent migration.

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

Root metadata records source identity, axes, calibration, `adc_offset_v`,
`input_referred`, `signed_amplifier_gain`, `applied_amplifier_gain`, `stored_dtype`,
formula, versions, chunks, filters and verification counts. `voltage_reference` is
`adc` or `amplifier_input`, also stored on the signals dataset. Check the root
`conversion_complete` flag before downstream use of a full recording.

## Checkpoint and resume contract

Each `_checkpoints` entry contains SHA-256 of one canonical little-endian uint16
raw block and is committed only after output flush and exact read-back verification.
An empty entry is uncommitted. Resume:

1. Requires converter 3.0.0/schema 3 and the same source path/size/mtime, dataset,
   calibration, offset, input-referred flag, gain, output dtype, selection, block
   sizes and compression. Mismatches are rejected before conversion writes.
2. Revalidates committed blocks against raw hashes and expected stored voltages.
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

#!/usr/bin/env python3
"""Convert CNEA v5 (4096, N) uint16 ADC data to float32/float64 voltage HDF5."""
import argparse
import json
import signal
import sys
from .conversion import convert_adc, inspect_source
from .validation import verify_raw


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "export-kilosort":
        from .kilosort import main as export_main
        return export_main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__, epilog="For int16 binary export: cnea-v5-data-conversion export-kilosort --help")
    parser.add_argument('source', help='Original uint16 HDF5 file (opened read-only)')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--inspect', action='store_true', help='List dataset metadata only; no conversion')
    action.add_argument('--verify-raw', action='store_true', help='Check raw shape (4096, N) and uint16 dtype only; default dataset signals')
    parser.add_argument('--output', help='New output HDF5 path, on any mounted volume')
    parser.add_argument('--dataset', help='Exact source dataset name')
    parser.add_argument('--layout', choices=['channels-samples'])
    parser.add_argument('--fs', type=float, default=10000.)
    parser.add_argument('--adc-bits', type=int, default=12)
    parser.add_argument('--adc-range-v', type=float, default=3.3)
    parser.add_argument('--gain', type=float, default=-36., help='Signed nonzero gain; used only with --input-referred. Common gains: intracellular -36, extracellular -400; other values allowed')
    parser.add_argument('--input-referred', action='store_true', help='Divide offset-corrected ADC volts by gain; default outputs ADC volts')
    parser.add_argument('--offset', type=float, default=0., help='Offset to subtract in ADC volts before optional gain division (default 0)')
    parser.add_argument('--output-dtype', choices=['float32', 'float64'], default='float32',
                        help='Stored voltage precision (default float32)')
    parser.add_argument('--channel-start', type=int, default=0)
    parser.add_argument('--channel-stop', type=int, help='Exclusive end; omit to convert all channels')
    parser.add_argument('--compression', choices=['gzip', 'lzf'], default='gzip')
    parser.add_argument('--gzip-level', type=int, default=4)
    parser.add_argument('--block-channels', type=int, default=16)
    parser.add_argument('--block-samples', type=int, default=16384)
    parser.add_argument('--resume', action='store_true', help='Verify checkpoints and continue an existing v3 output with identical settings')
    args = vars(parser.parse_args())
    source = args.pop('source')
    if args.pop('inspect'):
        print(json.dumps(inspect_source(source), indent=2))
        return
    if args.pop('verify_raw'):
        try:
            print(json.dumps(verify_raw(source, dataset=args['dataset'] or 'signals'), indent=2))
        except (ValueError, OSError) as error:
            parser.error(str(error))
        return
    output = args.pop('output')
    if not output or not args['dataset'] or not args['layout']:
        parser.error('Conversion requires --output, --dataset and --layout; use --inspect first.')
    stop_requested = False
    last_percent = -1
    def progress(done, total):
        nonlocal last_percent
        if stop_requested:
            raise KeyboardInterrupt("Stop requested after verified block")
        percent = int(done * 100 / total)
        if percent != last_percent:
            print(f'{percent}%: {done:,}/{total:,} values verified', flush=True)
            last_percent = percent
    def stop(signum, frame):
        nonlocal stop_requested
        stop_requested = True
    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        if args['resume']:
            print('Resume: checking source/settings and revalidating saved blocks before continuing.', flush=True)
        result = convert_adc(source, output, progress=progress, **args)
    except KeyboardInterrupt:
        print('Stopped. Use the identical command with --resume to continue a readable v3 output.', flush=True)
        raise SystemExit(130)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    print(f'Complete: {result}')


if __name__ == '__main__':
    main()

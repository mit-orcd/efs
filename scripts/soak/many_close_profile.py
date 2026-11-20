#!/usr/bin/env python3
"""Aggregate existing CLOSE-PROF in an explicitly selected monotonic window.

Use only a dedicated diagnostic client's bounded logs. EFS_RPC_PROF must have
been enabled at client startup. These >=100ms samples are not all close calls.
No paths, inode IDs or individual operation records are returned.
"""
import argparse
import json
import re

KEYS = ('total_ms', 'wb_ms', 'append_lock_ms', 'put_ms', 'report_ms')


def summarize(streams, start_ms, end_ms):
    if not 0 <= start_ms < end_ms:
        raise ValueError('explicit increasing monotonic window required')
    result = dict(samples=0, errors=0, invalid=0, outside_window=0,
                  oversized_lines=0, start_ms=start_ms, end_ms=end_ms,
                  sums=dict.fromkeys(KEYS, 0), maxima=dict.fromkeys(KEYS, 0),
                  scope='CLOSE-PROF >=100ms completed calls in selected client/window; not a complete close denominator')
    for stream in streams:
        while True:
            line = stream.readline(4097)
            if not line:
                break
            if len(line) > 4096:
                result['oversized_lines'] += 1
                while line and not line.endswith('\n'):
                    line = stream.readline(4097)
                continue
            if 'CLOSE-PROF ' not in line:
                continue
            try:
                fields = dict(re.findall(r'(\w+)=(-?\d+)', line))
                end = int(fields['mono_ms'])
                if not start_ms <= end <= end_ms:
                    result['outside_window'] += 1
                    continue
                values = {key: int(fields[key]) for key in KEYS}
                rc = int(fields['rc'])
                if (any(not 0 <= value <= 120000 for value in values.values()) or
                        sum(values[key] for key in KEYS[1:]) != values['total_ms']):
                    raise ValueError('phase bounds or sum')
                # Exclude a call that started before the selected window.
                if end - values['total_ms'] < start_ms:
                    result['outside_window'] += 1
                    continue
                result['samples'] += 1
                result['errors'] += rc != 0
                for key, value in values.items():
                    result['sums'][key] += value
                    result['maxima'][key] = max(result['maxima'][key], value)
            except (ValueError, KeyError):
                result['invalid'] += 1
    return result


def main():
    from contextlib import ExitStack
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start-ms', type=int, required=True)
    parser.add_argument('--end-ms', type=int, required=True)
    parser.add_argument('logs', nargs='+')
    args = parser.parse_args()
    with ExitStack() as stack:
        streams = [stack.enter_context(open(path, errors='replace')) for path in args.logs]
        print(json.dumps(summarize(streams, args.start_ms, args.end_ms), indent=2))


if __name__ == '__main__':
    main()

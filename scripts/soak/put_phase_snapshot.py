#!/usr/bin/env python3
"""Read one bounded PUT phase snapshot; never contact or pause the producer.

The fixed mmap is process-lifetime cumulative. A coherent row is not a globally
atomic snapshot: report the reader's scan window. Keep both boundary snapshots
and in-flight counts; do not subtract totals as an exact per-case denominator.
"""
import argparse
import json
import os
import re
import stat
import subprocess

MAGIC = 0x4546535055543031
SLOTS, ROW_WORDS, HEADER_WORDS, METRICS = 256, 128, 16, 20
SIZE = (HEADER_WORDS + SLOTS * ROW_WORDS) * 8
PHASES = ('body', 'admit', 'run', 'attempt', 'pause', 'stripe')
RESULTS = ('ok', 'busy', 'quota', 'stale', 'fenced', 'other')
BOUNDS_NS = (100000, 1000000, 10000000, 50000000, 100000000, 500000000, 1000000000)
OUTPUT_CAP = 65536
MAX_U64 = (1 << 64) - 1


def read_snapshot(fd, expected_pid, reader):
    if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_size != SIZE:
        raise ValueError('wrong snapshot type/size')
    # Native reader performs every shared-word access with lock-free atomics.
    # Python only formats its bounded, immutable result; pread/seqlock alone
    # would not supply a C-memory-model proof for concurrent payload reads.
    proc = subprocess.run([str(reader), str(fd), str(expected_pid)], pass_fds=(fd,),
                          capture_output=True, timeout=10)
    if proc.returncode or len(proc.stdout) > 4096:
        raise ValueError('native snapshot unavailable or output exceeds cap')
    result = json.loads(proc.stdout)
    totals = result.pop('metrics')
    if (len(totals) != len(PHASES) or any(len(row) != METRICS for row in totals) or
            any(type(value) is not int or not 0 <= value <= MAX_U64 for row in totals for value in row)):
        raise ValueError('invalid native aggregate')
    phases = {}
    for name, values in zip(PHASES, totals):
        phases[name] = dict(entered=values[0], completed=values[1], in_flight=values[2],
                            total_ns=values[3], max_ns=values[4],
                            results=dict(zip(RESULTS, values[5:11])),
                            histogram=values[11:19], flags=values[19])
    complete = not (result['flags'] or result['skipped_rows'] or result['invalid_rows'] or any(t[19] for t in totals))
    quiescent = not any(t[2] for t in totals)
    residual = totals[0][3] - totals[1][3] - totals[2][3] - totals[5][3]
    result.update(schema=1, complete=complete, quiescent=quiescent,
                  histogram_upper_exclusive_ns=BOUNDS_NS, phases=phases,
                  other_body_ns=residual if complete and quiescent and residual >= 0 else None,
                  scope='process-lifetime cumulative; per-row consistent, not one global instant; nested phases must not be summed')
    return result


def encode(result, cap=OUTPUT_CAP):
    if not 0 < cap <= OUTPUT_CAP:
        raise ValueError('invalid output cap')
    output = json.dumps(result, sort_keys=True, separators=(',', ':')) + '\n'
    if len(output.encode()) > cap:
        raise ValueError('snapshot exceeds output cap')
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path')
    parser.add_argument('--pid', type=int, required=True)
    parser.add_argument('--reader', required=True, help='verified native put-phase-read executable')
    parser.add_argument('--source', required=True)
    parser.add_argument('--binary-sha256', required=True)
    args = parser.parse_args()
    if not re.fullmatch('[0-9a-f]{40}', args.source) or not re.fullmatch('[0-9a-f]{64}', args.binary_sha256):
        parser.error('exact source commit and binary SHA256 required')
    fd = os.open(args.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        result = read_snapshot(fd, args.pid, args.reader)
    finally:
        os.close(fd)
    result.update(source=args.source, binary_sha256=args.binary_sha256,
                  provenance='caller-supplied hashes; verify against running executable before collection')
    print(encode(result), end='')


if __name__ == '__main__':
    main()

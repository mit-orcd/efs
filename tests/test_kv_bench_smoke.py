#!/usr/bin/env python3
"""efs-kv-bench runs its phases on a small store and every operation succeeds (K361).

No daemon, no socket. The store lives in a temporary directory. `make tsan-check` builds the binary
with TSan; a report makes it exit non-zero.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from sanitize_env import timeout, wrap

BENCH = str(Path(__file__).resolve().parent.parent / 'efs-kv-bench')


def run(args):
    r = subprocess.run(wrap() + [BENCH] + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=timeout(25))
    if r.returncode != 0:
        sys.exit('FAIL efs-kv-bench %s: rc=%d\n%s' % (' '.join(args), r.returncode, r.stdout[-4000:]))
    return r.stdout


def main():
    with tempfile.TemporaryDirectory(prefix='kvbench-') as d:
        store = os.path.join(d, 'store')
        # one writer fills (a fsync per 256); two writers, each operation durable, then do a little of everything
        out = run(['--path', store, '--settle', '0', '--add-entries', '10K', '--threads', '2',
                   '--read-random-entries', '2K', '--edit-random-entries', '200',
                   '--delete-random-entries', '200', '--read-random-entries', '2K',
                   '--export', os.path.join(d, 'x')])
        phases = [l for l in out.splitlines() if l.startswith('PHASE')]
        if len(phases) != 5 or any(' errors=0 ' not in l for l in phases) or ' misses=0' in phases[-1]:
            sys.exit('FAIL phases (the last read must miss deleted files):\n' + '\n'.join(phases))
        out = run(['--path', store, '--readers', '4', '--seconds', '1', '--export-every', '1',
                   '--order', 'interleaved=4', '--model', 'efsd'])
        model = [l for l in out.splitlines() if l.startswith('MODEL')]
        if len(model) != 1 or ' errors=0' not in model[0] or ' applied_per_s=0 ' in model[0]:
            sys.exit('FAIL model:\n' + out[-2000:])
        if not any(l.startswith('MHOLD') for l in out.splitlines()):
            sys.exit('FAIL model stall line:\n' + out[-2000:])
        # idle readers: no create is applied
        out = run(['--path', store, '--readers', '4', '--seconds', '1', '--apply-rate', '0',
                   '--export-every', '0', '--model', 'efsd'])
        if not any(l.startswith('MODEL') and ' errors=0' in l for l in out.splitlines()):
            sys.exit('FAIL idle model:\n' + out[-2000:])
    print('PASS efs-kv-bench smoke')


if __name__ == '__main__':
    main()

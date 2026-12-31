#!/usr/bin/env python3
"""D173 direct metadata smoke test. No throughput comparison on shared hosts."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TREE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(TREE / 'tests'))
from test_d173_cycle import Cycle, NODES, GROUPS  # noqa: E402
from k33_daemons import kv_digest  # noqa: E402
from store_root import store_root  # noqa: E402


def run(c, args, expect=0):
    p = subprocess.run([TREE / 'efs-bench', '--meta', *args, c.ep(1)], capture_output=True,
                       text=True, timeout=300)
    assert p.returncode == expect, (args, p.returncode, p.stderr[-1500:])
    return p.stdout + p.stderr


def counts(c):
    c.same_rows()
    return [kv_digest(c, i, g)['keys'] for g in GROUPS for i in NODES]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=int, required=True)
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(dir=store_root(), prefix='bench-'))
    os.environ['EFS_TRANSPORT'] = 'tcp'
    c = Cycle(work, args.base)
    try:
        c.bring_up()
        # Populate with management RPCs so the reader cannot inherit a session.
        c.populate('saved')
        names = {ino: name for (parent, name), ino in c.names.items() if parent == 1}
        paths = [f'/{name}' for name in names.values()]
        paths += [f'/{names[ino]}/{name}' for ino, name in c.names if ino != 1]
        manifest = work / 'paths'
        manifest.write_text(''.join(p + '\n' for p in paths))
        before = counts(c)
        out = run(c, ['--read-only', manifest])
        print(out.strip(), flush=True)
        assert f'stat={len(paths)} getattr={len(paths)} readdir={len(names)} errors=0' in out, out
        assert before == counts(c), 'reader changed member row counts'
        assert 'needs fragment storage' in run(c, ['--size', '4k'], 1)
        out = run(c, ['--files', '16', '--dirs', '2', '--workers', '2', '--rate', '12'])
        seen = set()
        for line in out.splitlines():
            if line.startswith('BENCH_OK kind=meta'):
                parts = dict(re.findall(r'(\w+)=(\S+)', line))
                assert parts['fail'] == '0' and int(parts['calls']) > 0 and 'p99_us' in parts, parts['phase']
                print(parts['phase'], 'calls', parts['calls'], 'errors', parts['fail'])
                seen.add(parts['phase'])
        assert seen == {'mkdir','create','stat','getattr','readdir','setattr','rename','unlink'}, seen
    finally:
        c.stop_members()
    print('D173 direct metadata PASS')


if __name__ == '__main__':
    main()

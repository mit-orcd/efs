#!/usr/bin/env python3
"""K249 guard (wired): the slot flush's failed foreign upload is not a false 0, through fsync(2) and through close(2).

Runs tests/test_k249_slot_put_mounted.py twice, --call close and --call fsync, 3 iterations each, each with fresh
work and out directories under TMPDIR. Exit 0 only when both exit 0 (every reached iteration stored the byte);
77 when the driver reports NOTRUN and nothing failed (no Linux FUSE or no EFS_FAULTS client); 1 otherwise.
Requires an EFS_FAULTS=1 build, as the driver does."""
import os, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRIVER = HERE / 'test_k249_slot_put_mounted.py'
# an archived tree has no .git: EFS_SOURCE_ID names the commit for the driver's identity record
SOURCE = ['--source-id', os.environ['EFS_SOURCE_ID']] if os.environ.get('EFS_SOURCE_ID') else []


def main():
    rcs = {}
    for call in ('close', 'fsync'):
        # the driver wants --work directly under TMPDIR (a fresh efs-K249-* name) and --out fresh and external
        work = Path(tempfile.mkdtemp(prefix=f'efs-K249-{call}-'))
        work.rmdir()
        out = Path(tempfile.mkdtemp(prefix='k249-out-'))
        out.rmdir()
        rcs[call] = subprocess.call([sys.executable, str(DRIVER), '--work', str(work), '--out', str(out),
                                     '--iterations', '3', '--call', call] + SOURCE)
        print(f'K249 {call}: driver exit {rcs[call]}', flush=True)
    if all(rc == 0 for rc in rcs.values()):
        print('K249 close and fsync slot flush: PASS', flush=True)
        return 0
    if any(rc not in (0, 77) for rc in rcs.values()):
        print(f'K249 close and fsync slot flush: FAIL {rcs}', flush=True)
        return 1
    print('K249: NOTRUN (driver exit 77); not a pass', flush=True)
    return 77


if __name__ == '__main__':
    sys.exit(main())

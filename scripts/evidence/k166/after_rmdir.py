#!/usr/bin/env python3
"""K166 gap cell (review-2447/568): after rmdir() returns 0, link() and symlink() under that name must not add an entry.

From the root of a built tree (tests/faults/efsd, efs-fuse, make libfuse): python3 scripts/evidence/k166/after_rmdir.py
Three loopback members (tests/k33_daemons.py), one mount. Sequential, no hook, no race:
  mkdir d/B; rmdir d/B (must return 0); then link(d/src, d/B/x) and symlink('k166', d/B/y) must each fail ENOENT
  (the directory is gone; no entry is added under it); stat(d/B) must be ENOENT; d/B/x and d/B/y must not exist.
POSIX terms: rmdir(2) returns 0 and removes the directory; a later link(2) or symlink(2) whose parent path names no directory
fails ENOENT (path resolution). Linux on xfs does exactly that. Any call that returns 0, or any errno other than ENOENT, or an
entry that appears, is a FAIL (exit 1). NOTRUN (no FUSE) exits 77, never a pass.
Usage (the row's line is the assertion; a fail here is a finding for K166, not a test problem)."""
import errno, os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402


def main():
    if not k.fuse_ok():
        print('K166 after rmdir: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse): not a pass'); return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k166a-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    m = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'm')
        d = m.path / 'd'
        d.mkdir()
        (d / 'src').write_bytes(b'k166')
        B = d / 'B'
        B.mkdir()
        os.rmdir(B)   # must return 0
        out = {}
        for name, op in (('link', lambda: os.link(d / 'src', B / 'x')),
                         ('symlink', lambda: os.symlink('k166', B / 'y'))):
            try:
                op(); out[name] = '0'
            except OSError as e:
                out[name] = errno.errorcode.get(e.errno, str(e.errno))
        try:
            os.stat(B); out['stat_B'] = 'ok'
        except OSError as e:
            out['stat_B'] = errno.errorcode.get(e.errno, str(e.errno))
        present = sorted(p for p in (B / 'x', B / 'y') if os.path.lexists(p))
        print(f'K166 after rmdir: {out}; entries under B: {[p.name for p in present]}', flush=True)
        bad = [n for n in ('link', 'symlink') if out[n] != 'ENOENT']
        if bad or out['stat_B'] != 'ENOENT' or present:
            print(f'K166 after rmdir FAIL: {bad}, stat_B {out["stat_B"]}, entries {[p.name for p in present]}', flush=True)
            return 1
        print('K166 after rmdir: PASS (link and symlink ENOENT, nothing added)', flush=True)
        return 0
    finally:
        if m:
            m.close()
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())

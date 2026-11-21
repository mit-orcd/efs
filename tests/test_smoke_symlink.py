#!/usr/bin/env python3
"""Y1: the symlink part of tests/stress/raft_host_smoke.sh (`check_symlink`) runs unchanged on a
private three-daemon cluster (tests/k33_daemons.py, no mount): CREATE with a target, READLINK
returns it, a targetless symlink CREATE, a publish and a chunk read on the link are refused,
the duplicate is EXIST. Needs the built efs-mgmt and the fault efsd; NOTRUN without FUSE."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    text = (root / 'tests/stress/raft_host_smoke.sh').read_text()
    a = text.index('check_symlink() {')
    fn = text[a:text.index('\n}\n', a) + 3].replace('cd /tmp/efs && ./efs-mgmt', f'cd {root} && ./efs-mgmt')
    work = Path(tempfile.mkdtemp(prefix='efs-smoke-sym-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        host, port = c.ep(3).rsplit(':', 1)
        script = f'''
HOSTS=(x x); ADDRS=(x {host}); PORT={port}; fails=0
ssh_to() {{ shift 2; bash -c "$1"; }}
say() {{ echo "$*"; }}
bad() {{ echo "BAD: $*"; fails=$((fails+1)); }}
{fn}
check_symlink 1 live
echo fails=$fails
[ $fails -eq 0 ]
'''
        r = subprocess.run(['bash', '-c', script], capture_output=True, text=True, env=env, timeout=120)
        print(r.stdout + r.stderr)
        assert r.returncode == 0 and 'fails=0' in r.stdout, 'check_symlink reported failures'
        print('PASS: smoke check_symlink on the new symlink model')
        return 0
    finally:
        c.close()


if __name__ == '__main__':
    sys.exit(main())

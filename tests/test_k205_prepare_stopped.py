#!/usr/bin/env python3
"""K205/K204: a shrinking ftruncate() succeeds when the leader that holds its forwarded PREPARE stops.

Runs scripts/evidence/k205/forced_prepare.py <tree> stopped-truncate: six loopback daemons (the EFS_FAULTS efsd), two
mounts. Member 3, which leads group 2, holds the PREPARE batch member 2 forwards to it and gets SIGSTOP until the call
has returned. PASS: ftruncate() returns 0 and a new mount reads the file cut. Without the resend ftruncate() fails
EBUSY when the mount's 8 s are over. EFS_K205_PORTS=lo-hi bounds the listeners.
"""
import json, os, shutil, subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402


def main(case='stopped-truncate', passed='ftruncate() succeeded'):
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    env = dict(os.environ)
    env.setdefault('EFS_TRANSPORT', 'tcp')
    p = subprocess.run([sys.executable, str(root / 'scripts/evidence/k205/forced_prepare.py'), str(root),
                        case], env=env, stdout=subprocess.PIPE, text=True)
    said = [x for x in p.stdout.splitlines() if x.startswith('K205 forced ')]
    if p.returncode or not said:
        print(p.stdout, flush=True)
        return p.returncode or 1
    r = json.loads(said[-1][len('K205 forced '):])
    print('first call %s; %s' % (r['first'], r['cuts'][:1]))
    shutil.rmtree(r['work'], ignore_errors=True)
    print('K205 prepare resend: %s with the group leader stopped on its forwarded PREPARE PASS' % passed)
    return 0


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/env python3
"""python3 suite.py <built tree> <out dir> <runs>

The whole two-mount suite (tests/posix/posix_2client.py --local), the setting in which rename() returning ENOENT in
peer_rename_vs_unlink_dst was seen: for every run a new three-member loopback TCP cluster (product efsd, leaders as
elected), mount a on member 1, mount b on member 2. The member and mount logs of every run are kept in <out>/run-N/,
its stores deleted (EFS_RUN_RM, default `rm -rf`). EFS_EVIDENCE_PORTS=lo-hi is required. With a tree
patched by trace.py (then `make efsd`) a failed rename's steps are in the member logs (lines `rn-trace:`), and
result.json says for the case's own rename(a,b) each request's rc and whether the leader was also inside unlink(b)
(`dst`: [rc, overlapped] per request; the case's directory is the one with that rename, an unlink of b and no unlink of a
before it).
"""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

tree, OUT, RUNS = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int(sys.argv[3])
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402
k33_daemons.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build

assert 'EFS_EVIDENCE_PORTS' in os.environ
assert fuse_ok(), 'FUSE unavailable'
OUT.mkdir(parents=True)
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'


def dst_requests(logs):
    """[rc, was an unlink of b in progress at any time during it] for each RENAME_AT of peer_rename_vs_unlink_dst."""
    for log in logs:
        ev = re.findall(r'rn-trace: (rename begin t=(\w+) (\d+)/a -> \3/b|rename_done t=(\w+) rc=(-?\d+)|'
                        r'unlink (begin|answered) parent=(\d+) name=(\w+))', log)
        b = {e[6] for e in ev if e[7] == 'b'}
        parents = set()
        for i, e in enumerate(ev):  # an unlink of a after the rename is the suite's cleanup of a failed case
            if e[2] in b and not any(x[6] == e[2] and x[7] == 'a' for x in ev[:i]):
                parents.add(e[2])
        if not parents:
            continue
        assert len(parents) == 1, parents
        p, out, open_, in_unlink = parents.pop(), [], {}, False
        for e in ev:
            if e[2] == p:
                open_[e[1]] = in_unlink
            elif e[3] in open_:
                out.append([int(e[4]), open_.pop(e[3])])
            elif e[6] == p and e[7] == 'b':
                in_unlink = e[5] == 'begin'
                if in_unlink:
                    open_ = dict.fromkeys(open_, True)
        return out


runs = []
for n in range(1, RUNS + 1):
    work = Path(tempfile.mkdtemp(prefix='efs-suite-', dir=os.environ.get('TMPDIR')))
    # the helper hands out each port of the range once per process; the previous cluster is gone
    k33_daemons.PORTS = iter(range(k33_daemons.LOW, k33_daemons.HIGH + 1))
    c = Cluster(work, 'c', [1, 2, 3], env)
    r = {'n': n, 'rc': None}
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        a, b = Mount(c, 1, 'mnta'), Mount(c, 2, 'mntb')
        r['leaders'] = c.leader_placement(1)
        p = subprocess.run([sys.executable, '-u', str(tree / 'tests/posix/posix_2client.py'), '--local', str(a.path),
                            str(b.path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        lines = p.stdout.decode(errors='replace').splitlines()
        r.update(rc=p.returncode, fails=[x for x in lines if x.startswith('FAIL ')],
                 total=next((x for x in lines if x.startswith('POSIX 2-client:')), lines[-1:]))
    finally:
        c.stop_all()
        keep = OUT / ('run-%d' % n)
        keep.mkdir()
        for f in list(c.mount_logs) + sorted(c.dir.glob('n*.log')):
            shutil.copy(f, keep / f.name)
        r['dst'] = dst_requests([f.read_text(errors='replace') for f in sorted(keep.glob('n*.log'))])
        runs.append(r)
        (OUT / 'result.json').write_text(json.dumps(runs, indent=1))
        print('run', n, r['rc'], r.get('total'), r.get('leaders'), 'dst', r.get('dst'), ' | '.join(r.get('fails', []))[:300],
              flush=True)
    assert subprocess.run(os.environ.get('EFS_RUN_RM', 'rm -rf') + ' "%s"' % work, shell=True,
                          stdout=subprocess.DEVNULL).returncode == 0
print('DONE', sum(r['rc'] == 0 for r in runs), 'of', len(runs), 'runs with every case passing')

# Connections an idle mount holds to each member (K387). Run from the root of a built tree, stock cap, on a private
# three-member cluster: EFS_STORE_ROOT=<run>/s TMPDIR=<run>/t python3 scripts/evidence/conn-cap/idle.py
import collections, os, re, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

work = Path(tempfile.mkdtemp(prefix='idle-'))
c = k.Cluster(work, 'c', (1, 2, 3), dict(os.environ))


def held(m):
    """Established TCP connections of one efs-fuse process, per member."""
    out = subprocess.run(['ss', '-Htnp', 'state', 'established'], capture_output=True, text=True).stdout
    n = collections.Counter(x.split()[3].rsplit(':', 1)[1] for x in out.splitlines() if f'pid={m.p.pid},' in x)
    return [n[str(c.ports[i])] for i in (1, 2, 3)]


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='2G')
        if i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=60)
    for leader in (1, 2):
        k.place_leaders(c, leader, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, f'L{leader}', path_name=f'L{leader}')
        at = time.monotonic()
        print(f'leaders on member {leader}; mounted through member 1')
        seen = []  # (second, per-member counts), once a second for 120 s without a call
        while time.monotonic() - at < 120:
            seen.append((round(time.monotonic() - at), held(m)))
            time.sleep(1)
        changes = [x for n, x in enumerate(seen) if n == 0 or x[1] != seen[n - 1][1]]
        late = [v for t, v in seen if t >= 40]
        print(f'  idle changes (second, members 1,2,3): {changes[:30]}')
        print(f'  from 40 s: min {[min(x) for x in zip(*late)]} max {[max(x) for x in zip(*late)]}')
        (m.path / f'f{leader}').write_bytes(os.urandom(1 << 20))
        print(f'  one 1 MiB write: {held(m)}')
        time.sleep(45)
        print(f'  45s after it: {held(m)}')
        m.close()
finally:
    c.stop_all()

# K341 counts need EFS_READ_PROF=1 on the members: does it cost measurable time? Uncached lookups (names that do not
# exist), 8 processes, both metadata leaders on member 1, the variable off and on in alternating order.
# Usage: EFS_STORE_ROOT=... TMPDIR=... python3 read_prof_cost.py TREE
from pathlib import Path
import os, statistics, sys, tempfile, time
root = Path(sys.argv[1]); sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k
PROCS, EACH, PAIRS = 8, 4000, 6

def run(on, tag):
    env = {key: v for key, v in os.environ.items() if key != 'EFS_READ_PROF' and not key.startswith('EFS_FAULT_')}
    c = k.Cluster(Path(tempfile.mkdtemp(prefix='efs-prof-')), 'cluster', (1, 2, 3), env)
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, extra_env={'EFS_READ_PROF': '1'} if on else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'a')
        t0 = time.monotonic(); kids = []
        for p in range(PROCS):
            pid = os.fork()
            if pid == 0:
                for i in range(EACH):
                    try:
                        os.stat(m.path / f'no-{tag}-{p}-{i}')
                    except FileNotFoundError:
                        continue
                    os._exit(1)
                os._exit(0)
            kids.append(pid)
        assert all(os.waitpid(pid, 0)[1] == 0 for pid in kids), 'a stat() did not answer ENOENT'
        seconds = time.monotonic() - t0
        lines = sum(c.log(n).count('read-prof') + c.log(n).count('lk_total') for n in (1, 2, 3))
        return seconds, lines
    finally:
        c.stop_all()

got = {False: [], True: []}
for r in range(PAIRS):
    for on in ((False, True) if r % 2 == 0 else (True, False)):
        s, lines = run(on, f'{r}{int(on)}')
        got[on].append(s)
        print('pair %d prof=%s seconds=%.2f us_per_stat=%.0f prof_lines=%d' % (r + 1, 'on' if on else 'off', s, s / (PROCS * EACH) * 1e6 * PROCS, lines), flush=True)
off, on = (statistics.median(got[x]) for x in (False, True))
print('median off=%.2f on=%.2f difference=%+.1f%% off_range=%.2f-%.2f on_range=%.2f-%.2f' % (
    off, on, (on - off) / off * 100, min(got[False]), max(got[False]), min(got[True]), max(got[True])))

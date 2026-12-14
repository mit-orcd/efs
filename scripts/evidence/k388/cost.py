#!/usr/bin/env python3
# K388 cost, the "before": Raft commits per 1 MiB pwrite() today, one mount writing a file alone and two mounts
# writing it (disjoint halves, strictly in turn). The idle rate is measured and subtracted. With kinds.py applied, the
# entries member 1 applied in each phase are also counted by command kind (include/efs: EFS_MD_CMD_*), idle included.
import collections, os, re, shutil, time
from pathlib import Path
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)
c, work, env, Mount, MIB, k = (ns[n] for n in ('c', 'work', 'env', 'Mount', 'MIB', 'k33_daemons'))
N = int(os.environ.get('K388_N', '200'))


def commits():
    out = k.mgmt(c.env, 'raft-status', c.ep(1))[1]
    return {int(g): int(x) for g, x in re.findall(r'group (\d+) hosted=\d+ .*?commit=(\d+)', out)}


def count(fn, label=None):
    time.sleep(3)
    seen = len(c.log(1))
    a, t = commits(), time.monotonic()
    fn()
    time.sleep(3)
    kinds = collections.Counter(re.findall(r'K388 apply g=(\d+) cmd=(\d+)', c.log(1)[seen:]))
    if label and kinds:
        print(f'KINDS {label}: ' + ', '.join(f'g{g} cmd{k}={n}' for (g, k), n in sorted(kinds.items(), key=lambda x: -x[1])), flush=True)
    return {g: n - a[g] for g, n in commits().items()}, time.monotonic() - t


mounts = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    mounts = [Mount(c, 1, 'a-1', env=env), Mount(c, 2, 'a-2', env=env)]
    A, B = mounts
    (A.path / 'f').write_bytes(b'x' * N * MIB)
    fa, buf = os.open(A.path / 'f', os.O_WRONLY), b'a' * MIB
    idle, idle_s = count(lambda: time.sleep(10))

    def solo():
        for i in range(N):
            os.pwrite(fa, buf, i * MIB)
        os.fsync(fa)

    alone = count(solo, 'one mount')
    fb = os.open(B.path / 'f', os.O_WRONLY)
    os.pwrite(fb, buf, (N - 1) * MIB)

    def both():
        for i in range(N // 2):
            os.pwrite(fa, buf, i * MIB)
            os.pwrite(fb, buf, (N // 2 + i) * MIB)
        os.fsync(fa)
        os.fsync(fb)

    two = count(both, 'two mounts')
    for name, (n, s) in (('one mount', alone), ('two mounts', two)):
        above = {g: round((v - idle[g] / idle_s * s) / N, 2) for g, v in n.items()}
        print(f'CELL cost {name} N={N}: commit index rose {n} in {s:.1f} s; per write above idle, by group {above}, '
              f'all {sum(above.values()):.2f} (idle {idle} in {idle_s:.0f} s)', flush=True)
    os.close(fa)
    os.close(fb)
finally:
    for m in mounts:
        m.closing = True
        try:
            m.close()
        except Exception as e:
            print('close', e)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)

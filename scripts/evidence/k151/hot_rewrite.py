#!/usr/bin/env python3
"""K151 blocker scenario: hot files rewritten every second fill the candidate index with young keys.

    TMPDIR=<work>/tmp python3 scripts/evidence/k151/hot_rewrite.py OUT [HOT] [HOT_S] [COLD] [WAIT_S]

Three members (tests/faults/efsd), a 1 s candidate epoch (EFS_FAULT_PACK_EPOCH_S=1: every rewrite of a
file in a new second adds a candidate key) and a 10 s quiet age. HOT files (default 40) are rewritten in
place once a second for HOT_S seconds (default 150: more than 4,096 keys, the old scan window, plus the
quiet age); then COLD files (default 100) are created and left alone. The scenario passes when every cold
file packs within WAIT_S seconds (default 90) of its creation. Prints one line per 10 s with the index
size and the files packed, then a verdict line; exit 0 = cold files packed, 1 = they did not.
Same script on the base build and on the branch; the kept key count shows whether superseded keys go.
"""
import os, re, shutil, sys, tempfile, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, MGMT, Mount, mgmt, payload  # noqa: E402

out = Path(sys.argv[1]).resolve()
HOT = int(sys.argv[2]) if len(sys.argv) > 2 else 40
HOT_S = int(sys.argv[3]) if len(sys.argv) > 3 else 150
COLD = int(sys.argv[4]) if len(sys.argv) > 4 else 100
WAIT_S = int(sys.argv[5]) if len(sys.argv) > 5 else 90
out.mkdir(parents=True, exist_ok=True)
work = Path(tempfile.mkdtemp(prefix='efs-k151h-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
env.update(EFS_FAULT_PACK_EPOCH_S='1', EFS_FAULT_PACK_MIN_AGE_MS='10000')
c = Cluster(work, 'k151h', [1, 2, 3], env)
mounts, rc, lines = [], 1, []


def stat(cl):
    r, o = mgmt(cl.env, 'pack-compact', cl.ep(1), '0')
    assert r == 0, o
    backlog = sum(int(n) for n in re.findall(r'backlog group=\d+ candidates=(\d+)', o))
    packed = sum(int(x) for x in re.findall(r'\bfiles_packed=(\d+)', o))
    return backlog, packed


def note(s):
    print(s, flush=True)
    lines.append(s)


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    (out / 'uptime.txt').write_text(open('/proc/loadavg').read())
    m = Mount(c, 1, 'mnt')
    mounts.append(m)
    d = m.path / 'd'
    d.mkdir()
    hot = [d / f'hot{i}' for i in range(HOT)]
    t0, v, last = time.time(), 0, 0
    while time.time() - t0 < HOT_S:
        start = time.time()
        v += 1
        for p in hot:                      # in place after the first write: no O_TRUNC
            with open(p, 'r+b' if v > 1 else 'wb') as f:
                f.write(payload(f'{p.name}.v{v}', 2048))
        if time.time() - t0 >= last + 10:
            last += 10
            b, pk = stat(c)
            note(f't={time.time() - t0:5.0f}s hot rewrite round {v}: candidate entries {b}, files packed {pk}')
        time.sleep(max(0.0, start + 1.0 - time.time()))
    b0, pk0 = stat(c)
    for i in range(COLD):
        (d / f'cold{i}').write_bytes(payload(f'cold{i}', 2048))
    t_cold = time.time()
    note(f'cold files created: candidate entries {b0} before, files packed {pk0}')
    packed_cold, nxt = 0, 0
    while time.time() - t_cold < WAIT_S:
        v += 1
        for p in hot:                      # the hot files stay hot
            with open(p, 'r+b') as f:
                f.write(payload(f'{p.name}.v{v}', 2048))
        b, pk = stat(c)
        packed_cold = pk - pk0
        if time.time() - t_cold >= nxt:
            nxt += 10
            note(f'cold+{time.time() - t_cold:4.0f}s: candidate entries {b}, files packed since creation {packed_cold}')
        if packed_cold >= COLD:
            break
        time.sleep(0.5)
    ok = packed_cold >= COLD
    note(f'HOT_REWRITE {"PASS" if ok else "FAIL"}: {packed_cold} of {COLD} cold files packed {time.time() - t_cold:.0f} s '
         f'after creation (bound {WAIT_S} s), {HOT} hot files rewritten {v} times')
    rc = 0 if ok else 1
finally:
    for mo in mounts:
        mo.close()
    c.stop_all()
    for i in (1, 2, 3):
        for p in work.rglob(f'n{i}.log'):
            shutil.copy(p, out / f'n{i}.log')
            break
    (out / 'hot_rewrite.txt').write_text('\n'.join(lines) + '\n')
    shutil.rmtree(work, ignore_errors=True)
sys.exit(rc)

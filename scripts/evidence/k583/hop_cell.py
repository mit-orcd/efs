"""(d) K583 on a mount: leaders of group 0 and 2 on members 1 and 2, each behind (held apply) in the other's group;
member 3 current and leading nothing, with a mount that keeps writing. stat() and open(O_CREAT) on member 1's mount.
The files are 8 MiB, so their lanes are in both groups and stat() needs both. Counted per member from private prints:
forwards sent (k583-fwd) and second forwards refused (k583-hop). Run from the built tree."""
import os, re, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k  # noqa: E402

work = Path(sys.argv[1]); work.mkdir(parents=True)
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
hold = {i: work / f'hold{i}' for i in (1, 2)}
CALL = r'''
import os, sys, time
t = time.monotonic()
try:
    if sys.argv[1] == 'stat': os.stat(sys.argv[2])
    else: os.close(os.open(sys.argv[2], os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
    e = 0
except OSError as x:
    e = x.errno
print(e, int((time.monotonic() - t) * 1000))
'''
CHURN = r'''
import os, sys, itertools
for i in itertools.count():
    try:
        with open(f'{sys.argv[1]}/churn{i % 200}', 'w') as f: f.write('x'); f.flush(); os.fsync(f.fileno())
    except OSError:
        pass
'''


def count(what):
    return {i: len(re.findall(what, c.last_run(i))) for i in (1, 2, 3)}


churn = None
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G',
                extra_env={'EFS_FAULT_GROUP_APPLY_FILE': str(hold[i])} if i in hold else None)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0,))
    k.place_leaders(c, 2, groups=(2,))
    s = k.Mount(c, 3, 'setup')
    for i in range(40):
        (s.path / f'old{i}').write_bytes(b'x' * (8 << 20))
    s.close()
    m, w = k.Mount(c, 1, 'ma'), k.Mount(c, 3, 'mc')
    fwd0, hop0 = count('k583-fwd'), count('k583-hop')
    hold[1].write_text('2'); hold[2].write_text('0')
    churn = subprocess.Popen([sys.executable, '-c', CHURN, str(w.path)], **k.NO_COPY)
    k.guard('pid', churn.pid)
    print('leaders', c.leader_placement(3))
    bad = 0
    for i in range(20):
        for op, name in (('stat', f'old{i}'), ('open-creat', f'new{i}')):
            p = subprocess.run([sys.executable, '-c', CALL, op, str(m.path / name)], capture_output=True, text=True,
                               timeout=120, **k.NO_COPY)
            print(op, name, 'errno/ms', p.stdout.strip(), 'fwd', count('k583-fwd'), 'hop', count('k583-hop'), flush=True)
            bad += p.stdout.split()[:1] != ['0']
        if bad >= 3:
            break
    print('leaders after', c.leader_placement(3))
    f = {i: count('k583-fwd')[i] - fwd0[i] for i in fwd0}
    h = {i: count('k583-hop')[i] - hop0[i] for i in hop0}
    print(f'SUMMARY calls failed={bad} forwards sent by member {f} second forwards refused {h}')
finally:
    if churn:
        churn.kill()
    for h in hold.values():
        h.unlink(missing_ok=True)
    c.stop_all()

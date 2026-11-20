#!/usr/bin/env python3
"""K127 live check, leader-change shape: a member whose applied index is above the new leader's.

Three members. Member 2's apply of group 2 is held (EFS_FAULT_GROUP_APPLY_FILE, a faults build), writes through
member 1 raise members 1 and 3 above it, leadership of group 2 moves to member 2 (applied k, commit N), member 1
stops. Member 3 (applied N > k) then gets `raft-resync`; with member 1 gone no commit is possible until member 3
accepts an image. Observed for OBS seconds: import starts, drops, install line, then member 2's hold is released and
the two live replicas must be identical.
usage: below_applied_live.py <tree> <name> [OBS]  (tree = a build with tests/faults/efsd; logs to ~/efs-artifacts/k127c-20261119/live/<name>)"""
import os, re, shutil, sys, tempfile, time
from pathlib import Path
tree = Path(sys.argv[1]).resolve(); name = sys.argv[2]
OBS = float(sys.argv[3]) if len(sys.argv) > 3 else 60.0
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402
from k33_daemons import mgmt as _mgmt, kv_position, assert_replicas_identical  # noqa: E402
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-k127c-live-', dir=os.environ.get('TMPDIR')))
out_dir = Path.home() / 'efs-artifacts/k127c-20261119/live' / name
hold = work / 'hold2'
G = 2
c = k.Cluster(work, 'k127c', (1, 2, 3), env)
rc_out = 1
try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1, quota='8G',
                extra_env={'EFS_FAULT_GROUP_APPLY_FILE': str(hold)} if n == 2 else None)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0, 2), timeout=30)
    m = k.Mount(c, 1, 'ma')
    for i in range(8):
        (m.path / f'a{i}').write_text('x')
    hold.write_text(str(G))
    time.sleep(1)
    p2 = kv_position(c, 2, G)[0]
    i = 0
    end = time.monotonic() + 120
    while True:
        (m.path / f'b{i}').write_text('y'); i += 1
        a3 = kv_position(c, 3, G)[0]
        if a3 >= p2 + 6:
            break
        assert time.monotonic() < end, f'member 3 never got above member 2 ({a3} vs {p2})'
    k.place_leaders(c, 2, groups=(G,), timeout=30)
    c.stop(1)
    live = [2, 3]
    before = {j: kv_position(c, j, G) for j in live}
    print('leader of group', G, 'is member 2; positions (applied, commit) before the resync:', before, flush=True)
    rc, out = _mgmt(env, 'raft-resync', c.ep(3), str(G))
    t0 = time.time()
    print('raft-resync on member 3:', rc, out.strip(), flush=True)
    clean_at = None
    while time.time() - t0 < OBS:
        if clean_at is None and re.search(r'raft: group=%d resync: installed snapshot incl=\d+' % G, c.last_run(3)):
            clean_at = time.time() - t0
        time.sleep(0.05)
    txt = c.last_run(3)
    kq = txt.find('raft: group=%d resync requested' % G)
    post = txt[kq:] if kq >= 0 else txt
    drops = len(re.findall(r'raft-snap: import dropped group=%d ' % G, post))
    starts = len(re.findall(r'raft-snap: import start group=%d ' % G, post))
    inst = re.findall(r'raft: group=%d resync: installed snapshot incl=(\d+)/(\d+) \(applied was (\d+)\)' % G, post)
    rejects = len(re.findall(r'resync-requested', post))
    mid = {j: kv_position(c, j, G) for j in live}
    hold.unlink()
    end = time.monotonic() + 60
    while True:
        after = {j: kv_position(c, j, G) for j in live}
        if after[2][0] == after[3][0] and after[2][0] >= before[3][0]:
            break
        assert time.monotonic() < end, f'replicas never converged: {after}'
        time.sleep(0.2)
    print('RESULT name=%s obs_s=%.0f imports(start)=%d drops=%d clean_s=%s install=%s ae_rejected_lines=%d before=%s mid=%s after=%s'
          % (name, OBS, starts, drops, 'none' if clean_at is None else '%.2f' % clean_at, inst, rejects, before, mid, after), flush=True)
    imp = [l for l in post.splitlines() if 'raft-snap' in l and 'group=%d' % G in l]
    print('member 3 host lines (first 8):', *imp[:8], sep='\n  ', flush=True)
    try:
        assert_replicas_identical(c, nodes=live, groups=(G,))
        print('replicas identical (live, members 2 and 3, group %d): yes' % G, flush=True)
    except AssertionError as e2:
        print('replicas identical check FAILED:', str(e2)[:400], flush=True)
    if clean_at is not None and inst and int(inst[-1][2]) > int(inst[-1][0]):
        print('VERDICT CLEAN below_applied=True', flush=True); rc_out = 0
    else:
        print('VERDICT STILL_PENDING', flush=True); rc_out = 3
finally:
    c.stop_all()
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in work.glob('*/n*.log'):
        shutil.copy(p, out_dir / p.name)
    print('logs in', work, 'copied to', out_dir, flush=True)
sys.exit(rc_out)

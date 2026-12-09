#!/usr/bin/env python3
"""K263 step 2 (a) gate: stop (SIGSTOP) the very member the mount routes this file's GETATTR to, before the mount knows,
and time the next pread()s. Three members, one mount; EFS_TRANSPORT (default tcp), EFS_K263_IP, ROUNDS (8) per leader
placement (both groups on one member, or split). Needs a scratch tree edited by `route_silent.py --probe TREE` before `make all tests/faults/efsd`: the mount
then logs every GETATTR and GETCHUNKS target. Never commit that edit. Exit 1 on a wrong byte or an errno."""
import os, re, signal, sys, tempfile, threading, time
from pathlib import Path

if sys.argv[1:2] == ['--probe']:
    p = Path(sys.argv[2]) / 'src/client/inode_rpc.c'
    s = p.read_text()
    for anchor, what in (('    if (conn && efs_conn_send_msg(conn, EFS_MSG_INODE_GETATTR', 'getattr nid=%u\\n", (unsigned)*nid'),
                         ('        if (!conn || efs_conn_send_msg(conn, EFS_MSG_INODE_GETCHUNKS', 'getchunks nid=%u\\n", (unsigned)nid')):
        assert s.count(anchor) == 1, anchor
        s = s.replace(anchor, f'    if (conn) fprintf(stderr, "gateroute {what});\n{anchor}')
    p.write_text(s)
    sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount, HOST, place_leaders  # noqa: E402

M, STEP = 1 << 20, 1 << 17
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
IP = env.get('EFS_K263_IP', HOST)
data = os.urandom(64 * M)
work = Path(tempfile.mkdtemp(prefix='k263s-', dir=os.environ.get('TMPDIR')))
bad, first = [], []
c = Cluster(work, 'c', [1, 2, 3], env, hosts={i: IP for i in (1, 2, 3)})
try:
    c.start(1, quota='4G')
    for i in (2, 3):
        c.start(i, join=1, quota='4G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    w = Mount(c, 1, 'w')
    (w.path / 'f').write_bytes(data)
    w.close()
    # (member leading group 0, member leading group 2): together, then split
    places = [(1, 1), (2, 2), (3, 3), (1, 2), (2, 3), (3, 1)]
    for n, (g0, g2) in ((n, p) for n in range(int(os.environ.get('ROUNDS', '8'))) for p in places):
        place_leaders(c, g0, groups=(0,))
        place_leaders(c, g2, groups=(2,))
        m = Mount(c, 1, f's-{n}-{g0}{g2}')
        fd = os.open(m.path / 'f', os.O_RDONLY | os.O_DIRECT)
        import mmap
        buf = mmap.mmap(-1, STEP)

        def read(j):
            got = os.preadv(fd, [buf], j * STEP)
            return got == STEP and buf[:] == data[j * STEP:(j + 1) * STEP]

        for j in range(64):
            assert read(j), j
        routed = int(re.findall(r'gateroute getattr nid=(\d+)', m.text())[-1])
        victim = next(i for i in (1, 2, 3) if c.node_id(i) == routed)
        leaders = c.leader_placement(1)
        before, out = len(m.text()), []
        c.procs[victim].send_signal(signal.SIGSTOP)

        def reads():
            for j in range(64, 68):
                t0 = time.monotonic()
                try:
                    res = 'ok' if read(j) else 'WRONG'
                except OSError as e:
                    res = f'errno={e.errno}'
                out.append((round(time.monotonic() - t0, 2), res))

        t = threading.Thread(target=reads)
        t.start()
        t.join(120)
        c.procs[victim].send_signal(signal.SIGCONT)
        t.join(120)
        sent = re.findall(r'gateroute (get\w+) nid=(\d+)', m.text()[before:])[:6]
        to_victim = [k for k, i in sent if int(i) == routed]
        print(f'round={n} lead_members={g0},{g2} stopped_node={routed} leads={[g for g, i in leaders.items() if i == routed]} '
              f'reads={out} first_sends={sent}', flush=True)
        first.append(out[0][0] if out else None)
        if t.is_alive() or len(out) != 4 or any(r != 'ok' for _, r in out):
            bad.append((n, g0, g2, out))
        os.close(fd)
        m.close()
        c.wait_members([1, 2, 3], 3)
        end = time.monotonic() + 60
        while time.monotonic() < end and any(s != 'up' for _, s in c.members(1).values()):
            time.sleep(0.3)
    said = sorted({x for f in c.mount_logs for x in f.read_text(errors='replace').splitlines() if ': transport ' in x})
    print('transport lines:', said[:1])
finally:
    c.stop_all()
print('first read seconds, sorted:', sorted(x for x in first if x is not None))
print('RESULT', 'FAIL' if bad else 'PASS', bad[:5])
sys.exit(1 if bad else 0)

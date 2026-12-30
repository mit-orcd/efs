#!/usr/bin/env python3
"""K550: one FUSE worker, two outages of the same member: the worker's wait is cut in both.

    EFS_TRANSPORT=rdma EFS_TEST_HOST=<IB address> EFS_RDMA_DEV=mlx5_2 python3 scripts/evidence/k550/twice.py

Three members, one efs-fuse mount with max_threads=1. Member 3 leads both metadata groups; in each outage it is
stopped, its listen queue is filled, and one stat() of an absent name is timed. It is resumed and leads again before
the next outage. Exit 1: a call took 10 s or more. Exit 2 (NOTRUN): a call ended sooner without a node-noconn-cut line, so
the cut was not reached (seen on the second outage over TCP, with and without the repair). Exit 0: both were cut."""
import os, re, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402


def fill(port):
    held = []
    while True:
        s = socket.socket()
        s.settimeout(0.5)
        try:
            s.connect((k.HOST, port))
        except socket.timeout:
            s.close()
            return held
        held.append(s)
        assert len(held) < 6000, 'the backlog did not fill'


def timed(path):
    began = time.monotonic()
    try:
        os.stat(path)
        rc = 'ok'
    except OSError as e:
        rc = os.strerror(e.errno)
    return time.monotonic() - began, rc


def main():
    work = Path(tempfile.mkdtemp(prefix='k550-twice-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = os.environ.get('EFS_TRANSPORT') or 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    took, cut, held = [], [], []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt', env=env, options=('-omax_threads=1',))
        for line in m.text().splitlines():
            if re.search(r'transport |workers max=', line):
                print('  ' + line[25:], flush=True)
        for outage in (1, 2):
            k.place_leaders(c, 3, groups=(0, 2), timeout=30)
            for n in range(8):
                timed(m.path / ('warm%d-%d' % (outage, n)))
                time.sleep(0.5)
            conns = subprocess.run(['ss', '-tnp', 'dport = :%d' % c.ports[3]], capture_output=True, text=True).stdout
            conns = sum('pid=%d,' % m.p.pid in x for x in conns.splitlines())
            print('  outage %d: the mount has %d connections to member 3, leaders placed there' % (outage, conns), flush=True)
            pos = len(m.text())
            c.procs[3].send_signal(signal.SIGSTOP)
            held = fill(c.ports[3])
            dt, rc = timed(m.path / ('absent%d' % outage))
            cuts = m.text()[pos:].count('node-noconn-cut')
            print('  outage %d: stat() %.2f s, %s; node-noconn-cut lines %d' % (outage, dt, rc, cuts), flush=True)
            took.append(dt)
            cut.append(cuts)
            for s in held:
                s.close()
            c.procs[3].send_signal(signal.SIGCONT)
            time.sleep(10)
    finally:
        if 3 in c.procs:
            c.procs[3].send_signal(signal.SIGCONT)
        c.stop_all()
    if len(took) != 2 or max(took) >= 10:
        return 1
    return 0 if all(cut) else 2


if __name__ == '__main__':
    sys.exit(main())

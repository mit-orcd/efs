#!/usr/bin/env python3
"""link_replay.py <tree> probed|looked|control: what link() returns when the mount sends it a second time while the
first copy has not run yet, and the first copy then commits while the second is inside the handler. Evidence for K205;
runs on devel, no product change.

The first copy is held before dispatch on the leader (node 3, EFS_FAULT_HOLD_REQUEST_FILE); that member is SIGSTOPped,
the mount cuts its reply wait and sends the request again; the second copy is held inside the handler:
  probed   between the op-id receipt probe and the name lookup (needs link_probe_hold.py applied to <tree>);
  looked   between the name lookup and the entry capture (the existing EFS_FAULT_LINK_HOLD_TXN_FILE);
  control  as probed, but the second copy is released first and the first copy runs afterwards.
In probed and looked, leadership goes back to node 3, the first copy runs to its end, every member applies it, and only
then is the second copy released. Holds are fifos the script opens: no timer.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount. Linux, FUSE.
Build first: make all tests/faults/efsd. EFS_K205_PORTS=lo-hi bounds the listeners."""
import errno, os, re, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
assert mode in ('probed', 'looked', 'control')
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

if os.environ.get('EFS_K205_PORTS'):
    first, last = (int(x) for x in os.environ['EFS_K205_PORTS'].split('-'))
    pool = iter(range(first, last + 1))

    def free_port(host=k.HOST, udp=False):
        for port in pool:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((host, port))
                except OSError:
                    continue
            return port
        raise AssertionError('EFS_K205_PORTS exhausted')

    k.free_port = free_port

assert k.fuse_ok(), 'FUSE unavailable'
work = Path(tempfile.mkdtemp(prefix=f'efs-k205link-{mode}-', dir=os.environ.get('TMPDIR')))
src = work / 'layout.c'
src.write_text('#include <stdio.h>\n#include "efs/protocol.h"\n'
               'int main(void){printf("%u",(unsigned)EFS_MSG_INODE_LINK);return 0;}\n')
subprocess.run(['cc', '-std=gnu11', '-I' + str(tree / 'include'), str(src), '-o', str(work / 'layout')], check=True)
LINK = int(subprocess.run([str(work / 'layout')], check=True, capture_output=True, text=True).stdout)

arm, first_fifo = work / 'hold', work / 'first'
os.mkfifo(first_fifo)
HOOK = 'EFS_FAULT_LINK_HOLD_TXN_FILE' if mode == 'looked' else 'EFS_FAULT_LINK_HOLD_PROBED_FILE'
second, second_taken = work / 'second', work / 'second.taken'
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
ok = False


def open_fifo(path):
    os.close(os.open(path, os.O_WRONLY))


def held_on():
    return [i for i in (1, 2, 3) if f'host-fault: {HOOK} held' in c.log(i)]


try:
    for i in (1, 2, 3):
        extra = {HOOK: str(second)}
        if i == 3:
            extra['EFS_FAULT_HOLD_REQUEST_FILE'] = str(arm)
        c.start(i, join=None if i == 1 else 1, extra_env=extra)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'mnt')
    d = m.path / 'd'
    d.mkdir()
    f, g = d / 'f', d / 'g'
    f.write_bytes(b'L' * 300)

    arm.write_text(f'{LINK} -1 0 {first_fifo}\n')
    os.mkfifo(second)
    res = {}

    def body():
        t0 = time.monotonic()
        try:
            os.link(f, g)
            res['errno'] = None
        except OSError as e:
            res['errno'] = errno.errorcode[e.errno]
        res['seconds'] = round(time.monotonic() - t0, 2)

    t = threading.Thread(target=body, daemon=True)
    t.start()
    c.wait_log(3, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=')
    c.procs[3].send_signal(signal.SIGSTOP)
    try:
        m.wait_log(r'node-waiter-cut: node=%d ' % c.node_id(3), timeout=40)
    finally:
        c.procs[3].send_signal(signal.SIGCONT)
    end = time.monotonic() + 30
    while not held_on():
        assert t.is_alive(), f'link() ended before a second copy reached the hold: {res}'
        assert time.monotonic() < end, 'no second copy reached the hold'
        time.sleep(.05)
    where = held_on()
    assert len(where) == 1, where
    second.rename(second_taken)  # the held open keeps the fifo; the first copy finds no gate

    if mode == 'control':
        open_fifo(second_taken)
        t.join(timeout=30)
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        open_fifo(first_fifo)
        c.wait_log(3, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=')
    else:
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        assert t.is_alive(), f'link() ended before the first copy ran: {res}'
        open_fifo(first_fifo)
        c.wait_log(3, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=')
        for group in (0, 2):
            want = k.kv_position(c, 3, group)[1]
            end = time.monotonic() + 15
            while k.kv_position(c, where[0], group)[0] < want:
                assert time.monotonic() < end, f'node {where[0]} did not apply group {group} to {want}'
                time.sleep(.05)
        assert t.is_alive(), f'link() ended while the second copy was held: {res}'
        open_fifo(second_taken)
        t.join(timeout=60)
    assert not t.is_alive(), 'link() did not return'

    fresh = k.Mount(c, 2, 'fresh')
    names = sorted(os.listdir(fresh.path / 'd'))
    a = os.stat(fresh.path / 'd' / 'f')
    b = os.stat(fresh.path / 'd' / 'g') if 'g' in names else None
    print(f'K205-LINK {mode}: second copy held on node {where[0]}; link() errno={res["errno"]} after {res["seconds"]} s; '
          f'new mount: names={names} nlink={a.st_nlink} same_inode={b is not None and a.st_ino == b.st_ino}', flush=True)
    ok = True
finally:
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    for path in (first_fifo, second, second_taken):
        try:
            os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
    c.stop_all()
    if ok:
        subprocess.run(['rm', '-rf', str(work)])
    else:
        print(f'kept {work}', flush=True)
sys.exit(0 if ok else 1)

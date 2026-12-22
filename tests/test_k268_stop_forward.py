#!/usr/bin/env python3
"""K268 mounted: SIGTERM ends a member at once although one of its requests waits for a hung leader's answer.

Three members, the two metadata groups led by different ones, both mounts on the third. The creating mount's worker
is held (fault client), so a new file's rights row is still to be told to the other group. That group's leader is
stopped (SIGSTOP: connections stay open, nothing answers). fsync() of the new file and stat() of it from the second
mount then make the home leader forward to the stopped member and wait. SIGTERM to the home leader must end it in
under BOUND_S seconds (before the fix: about 29.5 s, the forward's 30 s receive wait), with an orderly exit record,
and neither call may succeed: stat() is -1 EIO, fsync() fails or is still blocked when the cluster is torn down.

That is the `three` case (forward through host_rpc_submit). The `six` case is the same stop for a member that hosts
neither group and forwards an inode request (host_inode_rpc_peer); it needs no FUSE client.

Needs `make EFS_FAULTS=1 all tests/faults/efsd tests/faults/fullwait-client`, FUSE and EFS_STORE_ROOT.
EFS_TRANSPORT defaults to tcp; for rdma also set EFS_RDMA_DEV and EFS_TEST_HOST (that device's IPv4 address, the
members listen on it). Arguments: rounds (default 1), then the cases (default: three six). NOTRUN without FUSE.
"""
import errno, os, re, shutil, signal, socket, struct, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons as k
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders, voters_ok
sys.path.insert(0, str(Path(__file__).resolve().parent / 'live'))
import query_rpc  # noqa: E402

BOUND_S = 10   # a stop beside healthy members takes about 1 s; the wait this guards against 29.5 s


def call(out, name, fn):
    try:
        fn()
        out[name] = 'ok'
    except OSError as e:
        out[name] = errno.errorcode.get(e.errno, e.errno)


def sigterm(c, n):
    """SIGTERM member n: (seconds to exit, exit status, its efsd.exit record)."""
    member = c.procs.pop(n)
    print(f'SIGTERM pid={member.pid}', flush=True)
    start = time.monotonic()
    member.send_signal(signal.SIGTERM)
    try:
        rc = member.wait(timeout=90)
    finally:
        if member.poll() is None:
            member.kill()
            member.wait()
    return time.monotonic() - start, rc, (c.dir / f'n{n}/log/efsd.exit').read_text()


def getlk_root(c, n):
    """F_GETLK on the root inode sent to member n itself, as the status byte it answers (0 OK, 7 NOT_PRIMARY), or
    'closed'. A mount cannot be used: its client learns the leader and asks it directly. F_GETLK because the heartbeat
    cuts do not cover it (host_inode_resendable): a GETATTR's forward is ended by them."""
    host, port = c.ep(n).rsplit(':', 1)
    # struct efs_msg_inode_flock {export, ino, op GETLK|FCNTL|EX, owner}, the range (start, end), an empty session
    body = struct.pack('=I4xQI4xQQQ20x', 1, 1, 32 | 16 | 2, 1, 0, 1)
    try:
        with socket.create_connection((host, int(port)), 60) as sock:
            query_rpc.declare(sock)
            sock.sendall(struct.pack('!IB', len(body) + 1, 85) + body)
            reply = query_rpc.receive(sock, struct.unpack('!I', query_rpc.receive(sock, 4))[0])
        assert reply[0] == 86, reply[0]
        return reply[1]
    except (OSError, EOFError):
        return 'closed'


def six(work, env):
    """Six members: group 0 on 1-3, group 2 on 2-4, so member 5 forwards every inode request (host_inode_rpc_peer).
    Member 2, made leader of both groups, is stopped; an F_GETLK sent to member 5 then waits on its forward to it.
    SIGTERM must end member 5 in under BOUND_S seconds, and the request must not be answered OK."""
    ids = (1, 2, 3, 4, 5, 6)
    c = Cluster(work, 'c', ids, env)
    lost, thread, out = None, None, {}
    try:
        for n in ids:
            c.start(n, join=None if n == 1 else 1)
            if n == 3:
                c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
            if n > 3:
                c.wait_log(n, r'raft-host: up raft_id=%d n=%d formed' % (n - 1, n), timeout=60)
        c.wait_members(ids, 6, timeout=120)
        c.wait_voters(ids, lambda i, v: voters_ok(i, v, 6), timeout=90)
        place_leaders(c, 2, groups=(0,))
        place_leaders(c, 2, groups=(2,))
        # the first goes to any replica and learns the leader; the next leaves a pooled connection to it, without
        # which the forward below would wait in a dial, which its own 2 s bound already ends
        warm = [getlk_root(c, 5) for _ in range(3)]
        assert warm == [0, 0, 0], f'member 5 did not forward F_GETLK to the healthy leader: {warm}'
        lost = c.procs.pop(2)
        lost.send_signal(signal.SIGSTOP)
        thread = threading.Thread(target=lambda: out.update(getlk=getlk_root(c, 5)), daemon=True)
        thread.start()
        time.sleep(0.5)
        assert thread.is_alive(), f'the request did not wait for the stopped leader: {out}'
        took, rc, record = sigterm(c, 5)
        thread.join(60)
        transport = sorted(set(re.findall(r'transport (\w+)', c.last_run(5))))
        print(f'six members: exit after SIGTERM {took:.2f} s rc={rc} calls={out} transport={transport}', flush=True)
        assert took < BOUND_S, f'the member took {took:.2f} s to exit'
        assert rc == 0 and 'outcome=orderly' in record, (rc, record)
        assert out.get('getlk') != 0, out
    finally:
        if lost:
            lost.kill()
            lost.wait()
        c.stop_all()
        if thread:
            thread.join(30)


def once(work, env):
    """One round; None when one member leads both groups (nothing would be forwarded)."""
    c = Cluster(work, 'c', (1, 2, 3), env)
    lost = worker = fd = None
    threads, mounts, out = [], [], {}
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        led = c.leader_placement(1)
        if led[0] == led[2]:
            return None
        third = ({1, 2, 3} - {led[0], led[2]}).pop()
        control, held = work / 'hold', work / 'worker'
        os.mkfifo(held)
        normal = k.FUSE
        try:
            k.FUSE = k.root / 'tests/faults/fullwait-client'
            mounts.append(Mount(c, third, 'creator', env=dict(env, EFS_FAULT_U1_HOLD=str(control))))
        finally:
            k.FUSE = normal
        mounts.append(Mount(c, third, 'other'))
        creator, other = mounts
        worker = os.open(held, os.O_RDWR | os.O_NONBLOCK)
        control.write_text(f'created-view 0 {held}\n')
        fd = os.open(creator.path / 'f', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        creator.wait_log(r'u1-held phase=created-view ')
        home = 0 if os.fstat(fd).st_ino & 1 else 2   # odd inode: group 0 (efs_raft_shard_group)
        assert os.pwrite(fd, b'A' * 4096, 0) == 4096
        lost = c.procs.pop(led[home ^ 2])
        lost.send_signal(signal.SIGSTOP)
        for name, fn in (('fsync', lambda: os.fsync(fd)), ('stat', lambda: os.stat(other.path / 'f'))):
            threads.append(threading.Thread(target=call, args=(out, name, fn), daemon=True))
            threads[-1].start()
            time.sleep(0.3)
        assert all(t.is_alive() for t in threads), f'a call did not wait for the stopped leader: {out}'
        took, rc, record = sigterm(c, led[home])
        os.write(worker, b'G')
        threads[1].join(45)
        transport = sorted(set(re.findall(r'transport (\w+)', c.last_run(third))))
        print(f'exit after SIGTERM {took:.2f} s rc={rc} calls={out} transport={transport}', flush=True)
        assert took < BOUND_S, f'the member took {took:.2f} s to exit'
        assert rc == 0 and 'outcome=orderly' in record, (rc, record)
        assert out.get('stat') == 'EIO', out
        assert out.get('fsync') != 'ok', out
        return out
    finally:
        if lost:
            lost.kill()   # SIGTERM stays pending on a stopped process
            lost.wait()
        for t in threads:
            t.join(5)
        for m, t in zip(mounts, threads):   # fsync() is on the first mount, stat() on the second
            if t.is_alive():   # a blocked call ends only with its mount
                m.closing = True
                m.p.kill()
                m.p.wait()
                t.join(30)
        if fd is not None:   # an open file keeps the mount busy, and stop_all() unmounts it
            try:
                os.close(fd)
            except OSError:
                pass   # killed mount (ENOTCONN) or no quorum left for the flush
        if worker is not None:
            os.close(worker)
        c.stop_all()


def main():
    if not fuse_ok():
        print('NOTRUN: no FUSE')
        return
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    k.HOST = env.get('EFS_TEST_HOST', k.HOST)
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    cases = sys.argv[2:] or ['three', 'six']
    for _ in range(rounds if 'six' in cases else 0):
        work = Path(tempfile.mkdtemp(prefix='efs-k268-'))
        try:
            six(work, env)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    if 'three' not in cases:
        return
    done = 0
    for _ in range(rounds * 8):
        work = Path(tempfile.mkdtemp(prefix='efs-k268-'))
        try:
            done += once(work, env) is not None
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if done == rounds:
            print(f'K268 stop beside a hung leader: {done} rounds, exit under {BOUND_S} s, no call succeeded PASS')
            return
    raise AssertionError(f'one member led both groups too often: {done} of {rounds} rounds in {rounds * 8} clusters')


if __name__ == '__main__':
    main()

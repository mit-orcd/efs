#!/usr/bin/env python3
"""K268 mounted: SIGTERM ends a member at once although one of its requests waits for a hung leader's answer.

Three members, the two metadata groups led by different ones, both mounts on the third. The creating mount's worker
is held (fault client), so a new file's rights row is still to be told to the other group. That group's leader is
stopped (SIGSTOP: connections stay open, nothing answers). fsync() of the new file and stat() of it from the second
mount then make the home leader forward to the stopped member and wait. SIGTERM to the home leader must end it in
under BOUND_S seconds (before the fix: about 29.5 s, the forward's 30 s receive wait), with an orderly exit record,
and neither call may succeed: stat() is -1 EIO, fsync() fails or is still blocked when the cluster is torn down.

Needs `make EFS_FAULTS=1 all tests/faults/efsd tests/faults/fullwait-client`, FUSE and EFS_STORE_ROOT.
EFS_TRANSPORT defaults to tcp; for rdma also set EFS_RDMA_DEV and EFS_TEST_HOST (that device's IPv4 address, the
members listen on it). Argument: rounds (default 1). NOTRUN without FUSE.
"""
import errno, os, re, shutil, signal, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons as k
from k33_daemons import Cluster, Mount, fuse_ok

BOUND_S = 10   # a stop beside healthy members takes about 1 s; the wait this guards against 29.5 s


def call(out, name, fn):
    try:
        fn()
        out[name] = 'ok'
    except OSError as e:
        out[name] = errno.errorcode.get(e.errno, e.errno)


def once(work, env):
    """One round; None when one member leads both groups (nothing would be forwarded)."""
    c = Cluster(work, 'c', (1, 2, 3), env)
    lost = worker = None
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
        member = c.procs.pop(led[home])
        start = time.monotonic()
        member.send_signal(signal.SIGTERM)
        try:
            rc = member.wait(timeout=90)
        finally:
            if member.poll() is None:
                member.kill()
                member.wait()
        took = time.monotonic() - start
        record = (c.dir / f'n{led[home]}/log/efsd.exit').read_text()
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
        for m in mounts:   # a blocked fsync() ends only with its mount
            m.p.kill()
        for t in threads:
            t.join(30)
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

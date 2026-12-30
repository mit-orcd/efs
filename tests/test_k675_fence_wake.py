#!/usr/bin/env python3
"""K675 cell: a reachable mount learns of its session's fence from the recall request it has parked.

One mount of three loopback members (TCP). The mount takes a file, then read()s past its end in a loop (never answered
from what it remembers, so only the refusal stops it). The operator fences its session. On each member that answered the
mount's holder poll (EFS_FAULT_DELEG_POLL_TRACE): no poll of the mount answers ok after the member logged the refusal
applied, the first answer after it is FENCED, and the first failing read() is within 200 ms of that line.
Red before K675: the parked request answers ok when its 0.9 s run out, and only the next one is refused.
Then two guards, one new mount each (A, with a second mount B writing): all of A's metadata requests are cut, or only
its recall poll, A is fenced and B writes without fsync() or close(): no read() on A that began more than 1 s after B's
write() returned gives the old bytes.
The guards are red for a wrong build: EFS_READ_KEPT_PROOF_MS 10000 in include/efs/common.h.
usage: test_k675_fence_wake.py. Needs FUSE and tests/faults/flock-client.
"""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k33
from k33_daemons import MGMT, NO_COPY, Cluster, Mount, fuse_ok

SIZE, FENCED = 128 * 1024, -27
CUT_CLIENT = Path(__file__).resolve().parent / 'faults/flock-client'  # inode_rpc.c with EFS_FAULTS


def cut_off(c, env, work, name, hook):
    """Guard: A is cut off (hook), fenced, and B writes. None, or how long A went on serving the old bytes."""
    gate = work / f'{name}.cut'
    plain, k33.FUSE = k33.FUSE, CUT_CLIENT # the hooks exist only in a client built with EFS_FAULTS
    try:
        a = Mount(c, 1, name, env=dict(env, **{hook: str(gate)}))
    finally:
        k33.FUSE = plain
    b = Mount(c, 2, f'{name}-b', env=env)
    fence = subprocess.Popen(['sh', '-c', 'read u && exec "$0" raft-session "$1" fence "$u"', str(MGMT), c.ep(2)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **NO_COPY)
    fa = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
    assert os.pwrite(fa, b'o' * SIZE, 0) == SIZE
    os.fsync(fa)
    session = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
    reads, stop = [], threading.Event()

    def read():
        while not stop.is_set():
            at = time.monotonic()
            try:
                reads.append((at, 'old' if os.pread(fa, 4096, 0) == b'o' * 4096 else 'new'))
            except OSError as e:
                reads.append((at, f'errno {e.errno}'))
            time.sleep(0.01)
    t = threading.Thread(target=read, daemon=True)
    t.start()
    time.sleep(1.5)
    assert reads and reads[-1][1] == 'old', f'{name}: A does not read its own file before the cut: {reads[-3:]}'
    ino = os.fstat(fa).st_ino
    before = a.text().count(f'read kept ino={ino} ')
    time.sleep(0.5)
    print(f'REC: {name}: {a.text().count(f"read kept ino={ino} ") - before} read()s from the kept view in 0.5 s '
          f'before the cut; own right: {[l for l in a.text().splitlines() if f"ino={ino} " in l and "phase=" in l][-1:]}', flush=True)
    gate.touch()
    cut = time.monotonic()
    fb = None
    try:
        out = fence.communicate(session + '\n', timeout=120)[0]
        assert fence.returncode == 0, out
        fb = os.open(b.path / name, os.O_RDWR)
        assert os.pwrite(fb, b'n' * SIZE, 0) == SIZE
        written = time.monotonic()
        time.sleep(4)
    finally:
        stop.set()
        t.join(60)
        gate.unlink()
        if fb is not None:
            os.close(fb)
    os.close(fa)
    assert f'host-fault: {hook} taken' in a.text(), f'{name}: mount A never met its cut'
    late = max((at - written for at, what in reads if what == 'old' and at > written), default=0.0)
    last = max((at - cut for at, what in reads if what == 'old'), default=0.0)
    print(f'REC: {name}: the write() returned {written - cut:.3f} s after the cut, the last old read() started '
          f'{last:.3f} s after it', flush=True)
    print(f'REC: {name}: longest old read() started {late:.3f} s after the write() returned; reads after it: '
          f'{sorted({what for at, what in reads if at > written})}', flush=True)
    return None if late <= 1.0 else f'{name}: old bytes {late:.3f} s after mount B stored new ones'


def main():
    if not fuse_ok():
        print('NOTRUN: K675 fence-wake cell needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k675-', dir=os.environ.get('TMPDIR')))
    stores = Path(tempfile.mkdtemp(prefix='efs-k675-n-', dir=os.environ.get('EFS_STORE_ROOT') or work))
    env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp', EFS_DCACHE_TRACE='1',
               EFS_FAULT_DELEG_POLL_TRACE='1')
    k33.HOST = env.get('EFS_TEST_HOST', k33.HOST)
    c = Cluster(work, 'c', [1, 2, 3], env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=1 if i > 1 else None, store=str(stores / f'n{i}'))
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        a = Mount(c, 1, 'a', env=env)
        fence = subprocess.Popen(['sh', '-c', 'read u && exec "$0" raft-session "$1" fence "$u"', str(MGMT), c.ep(2)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 **NO_COPY)
        fd = os.open(a.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
        assert os.pwrite(fd, b'x' * SIZE, 0) == SIZE
        os.fsync(fd)
        session = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
        uuid, failed, stop = session[:16], [], threading.Event()

        def read():
            while not stop.is_set() and not failed:
                try:
                    os.pread(fd, 4096, SIZE + 4096)
                except OSError as e:
                    failed.append((time.monotonic() * 1000, e.errno))
                time.sleep(0.01)

        def answers():
            return any(f'deleg-poll answer uuid={uuid} ' in c.log(i) for i in (1, 2, 3))
        end = time.time() + 15
        while not answers():
            assert time.time() < end, 'no holder poll of the mount was answered in 15 s'
            os.pread(fd, 4096, 0)
            time.sleep(0.1)
        t = threading.Thread(target=read, daemon=True)
        t.start()
        time.sleep(1.5)
        assert not failed, f'read() failed before the fence: {failed}'
        out = fence.communicate(session + '\n', timeout=120)[0]
        assert fence.returncode == 0, out
        time.sleep(3)
        stop.set()
        t.join(30)
        assert failed, 'no read() failed after the fence'
        bad, served = [], 0
        for i in (1, 2, 3):
            lines = re.findall(rf'deleg-poll (answer|refusal applied) uuid={uuid}(?: group=\d+ rc=(-?\d+))? ms=(\d+)',
                               c.log(i))
            applied = next((n for n, x in enumerate(lines) if x[0] == 'refusal applied'), None)
            if applied is None or not any(x[0] == 'answer' for x in lines[:applied]):
                continue
            served += 1
            after = [int(x[1]) for x in lines[applied + 1:] if x[0] == 'answer']
            late = failed[0][0] - int(lines[applied][2])
            print(f'REC: member {i}: answers after the refusal applied: {after[:5]}; first failing read() '
                  f'(errno {failed[0][1]}) {late:.0f} ms after it', flush=True)
            if not after or after[0] != FENCED or 0 in after:
                bad.append(f'member {i}: answers after the apply {after[:5]}, want FENCED first and no ok')
            if late > 200:
                bad.append(f'member {i}: first failing read() {late:.0f} ms after the apply')
        assert served, 'no member both answered the holder poll and applied the refusal'
        os.close(fd)
        bad += [x for x in (cut_off(c, env, work, 'cut', 'EFS_FAULT_CLIENT_CUT_FILE'),
                            cut_off(c, env, work, 'poll', 'EFS_FAULT_CLIENT_POLL_CUT_FILE')) if x]
        for line in bad:
            print(f'FAIL: {line}', flush=True)
        if not bad:
            print(f'PASS: K675 fence wake: {served} serving member(s); cut-off guards')
        return 1 if bad else 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())

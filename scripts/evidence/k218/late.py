#!/usr/bin/env python3
"""K218: utimens() on a member that is more than 5 s late between its transaction's PREPAREs and its DECIDE.

    python3 late.py patch <throwaway copy of the tree>   add the hold hook; then make efs-fuse efs-mgmt tests/faults/efsd
    python3 late.py run <that tree> [runs]               default 10 runs

Each run: three members on loopback TCP, member 1 leads both groups, the hook armed after the setup. utimens() on a
written file is held after its PREPAREs applied; the hold ends when a member has logged a recovery ABORT (or after
13 s). Printed: what utime() returned and after how long, the times a mount that has cached nothing then reads, the
recovery lines, and a second utime() on the same file. Exit 0 when every run held, saw the ABORT and reached its end;
an errno is a result. EFS_EVIDENCE_PORTS=lo-hi bounds the listeners. Linux, FUSE."""
import errno, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

HOOK = 'EFS_FAULT_MTIME_HOLD_DECIDE_FILE'
ANCHOR = '    int rc = host_resize_decide(&ctx->base, t, parts, decision);\n    /* K205: a resent PREPARE'
tree = Path(sys.argv[2]).resolve()

if sys.argv[1] == 'patch':
    source = tree / 'src/server/raft_host.c'
    text = source.read_text()
    assert text.count(ANCHOR) == 1, 'raft_host.c changed: anchor gone'
    source.write_text(text.replace(ANCHOR, f'''#if EFS_FAULTS
    if (decision == EFS_TXN_COMMIT && ctx->once) host_fault_hold_file("{HOOK}"); /* sync: test-only fault or debug hook */
#endif
''' + ANCHOR))
    sys.exit(0)

sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

assert k.fuse_ok(), 'FUSE unavailable'
if os.environ.get('EFS_EVIDENCE_PORTS'):
    import socket
    first, last = (int(x) for x in os.environ['EFS_EVIDENCE_PORTS'].split('-'))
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
        raise AssertionError('EFS_EVIDENCE_PORTS exhausted')

    k.free_port = free_port

T = [1700000000000000000 + n * 10 ** 9 for n in range(3)]


def utime(path, value):
    start = time.monotonic()
    try:
        os.utime(path, ns=(value, value))
        got = '0'
    except OSError as e:
        got = errno.errorcode.get(e.errno, str(e.errno))
    return got, time.monotonic() - start


def one(n):
    work = Path(tempfile.mkdtemp(prefix='efs-k218l-', dir=os.environ.get('TMPDIR')))
    gate = work / 'gate'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update({'EFS_TRANSPORT': 'tcp', HOOK: str(gate)})
    c, mounts, fd = k.Cluster(work, 'c', [1, 2, 3], env), [], None
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        k.place_leaders(c, 1)
        mounts.append(k.Mount(c, 2, 'mntA'))
        path = mounts[0].path / 'f.dat'
        with open(path, 'wb') as f:
            f.write(b'x' * (1 << 20))
            f.flush()
            os.fsync(f.fileno())
        assert utime(path, T[0])[0] == '0'
        marks = {i: len(c.log(i)) for i in (1, 2, 3)}
        os.mkfifo(gate)
        fd = os.open(gate, os.O_RDWR)
        said = []
        call = threading.Thread(target=lambda: said.append(utime(path, T[1])), daemon=True)
        call.start()

        def seen(pattern):
            return [(i, m) for i in (1, 2, 3) for m in re.findall(pattern, c.log(i)[marks[i]:])]
        end = time.monotonic() + 30
        while not seen(HOOK + ' held') and time.monotonic() < end:
            time.sleep(0.005)
        held, began = seen(HOOK + ' held'), time.monotonic()
        abort = r'txn-recover shard=\d+ coord=\d+ parts=\d+ age=[0-9.]+s -> ABORT[^\n]*'
        while held and not seen(abort) and time.monotonic() < began + 13:
            time.sleep(0.01)
        aborted, early, released = seen(abort), bool(said), time.monotonic() - began
        os.unlink(gate)  # the next attempt must not hold
        os.write(fd, b'x' * 64)
        call.join(timeout=120)
        assert said, 'utime() still running after 120 s'

        def stored(name):
            mounts.append(k.Mount(c, 3, name))
            st = os.stat(mounts[-1].path / 'f.dat')
            return {(T[i], T[i]): f'T{i}' for i in range(3)}.get(
                (st.st_atime_ns, st.st_mtime_ns), f'{st.st_atime_ns}/{st.st_mtime_ns}')
        after = stored('mntR')
        again = utime(path, T[2])
        print(f'run {n}: held by {[i for i, _ in held]}, released after {released:.2f} s, returned while held: {early}; '
              f'utime(T1) {said[0][0]} after {said[0][1]:.2f} s, stored {after}; utime(T2) {again[0]}, stored '
              f'{stored("mntS")}', flush=True)
        print(f'       recovery: {["n%d %s" % a for a in aborted] or "no ABORT seen"}', flush=True)
        assert held and aborted, 'the hold or the recovery ABORT was not reached'
    finally:
        if fd is not None:
            gate.unlink(missing_ok=True)
            os.write(fd, b'x' * 64)
        for m in mounts:
            m.close()
        c.stop_all()
        if fd is not None:
            os.close(fd)
        shutil.rmtree(work, ignore_errors=True)


runs = int(sys.argv[3]) if len(sys.argv) > 3 else 10
bad = 0
for n in range(1, runs + 1):
    try:
        one(n)
    except Exception as e:  # say so and go on
        bad += 1
        print(f'run {n} NOT COMPLETED: {str(e)[:600]}', flush=True)
print(f'late: {runs - bad} of {runs} runs reached their end')
sys.exit(1 if bad else 0)

#!/usr/bin/env python3
"""K171 step 2: SIGKILL a process blocked in write() or fsync() on a mount whose cluster cannot answer.

    python3 interrupt_mounted.py <built tree> <down|silent|slow|signal> <op> [<op> ...]      op: osync fsync append

Three loopback daemons and one efs-fuse mount (the tree's tests/k33_daemons.py; TCP). For each op a writer
process makes the call on its own thread after the cluster stopped answering: `down` SIGKILLs members 2 and 3
(they refuse), `silent` SIGSTOPs all three (they say nothing), `slow` leaves metadata answering and makes every
member answer a fragment PUT only after 20 s (EFS_FAULT_DEST_FILE). 2 s later the writer gets SIGKILL. Printed,
from that signal: `call_ended`, when the writing thread left the kernel's wait for the reply (its memory is
released, seen as VmSize gone from its status file), and `reaped`, which also holds the exit's close().
`signal` instead sends SIGUSR1 (handled) at 1 s to a thread in the call, resumes the members at 5 s and wants
the call to succeed. After each case the members are brought back, a new file is written, synced and read, and then
another process opens the writer's own file, writes more (appends, for `append`), calls fsync() and reads: what the
writer's calls that returned had written must be there. A failure of either is printed, not asserted.
Works under $TMPDIR (deleted at the end); needs /dev/fuse, fusermount3 and built efsd, efs-mgmt, efs-fuse.
"""
import ctypes
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

LEN = 1 << 20
LIMIT_S = 100
# What the writer writes before the cluster stops answering, in calls that return.
FIRST = {'osync': b'', 'fsync': bytes(range(251)) * (4 * LEN // 251), 'append': b'first'}


def writer(path, op):
    flags = os.O_WRONLY | os.O_CREAT | {'osync': os.O_SYNC, 'fsync': 0, 'append': os.O_APPEND}[op]
    fd = os.open(path, flags, 0o644)
    if FIRST[op]:
        assert os.write(fd, FIRST[op]) == len(FIRST[op])
    signal.signal(signal.SIGUSR1, lambda *_: None)
    data = os.urandom(LEN)

    def call():
        sys.stdin.readline()
        try:
            rc = os.fsync(fd) if op == 'fsync' else os.write(fd, data)
            print(f'returned {rc}', flush=True)
        except OSError as e:
            print(f'failed errno={e.errno}', flush=True)

    t = threading.Thread(target=call)
    t.start()
    print(f'tid {t.native_id}', flush=True)
    t.join()
    os.close(fd)


def in_call(pid, tid):
    """The thread still has its memory: it has not begun to exit."""
    try:
        return 'VmSize:' in Path(f'/proc/{pid}/task/{tid}/status').read_text()
    except (FileNotFoundError, ProcessLookupError):
        return False


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'writer':
        return writer(*sys.argv[2:])
    tree, mode, ops = Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3:]
    assert mode in ('down', 'silent', 'slow', 'signal') and ops
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    assert k.fuse_ok(), 'no /dev/fuse, fusermount3 or efs-fuse'
    work = Path(tempfile.mkdtemp(prefix='efs-k171-int-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)

    faults = {i: work / f'fault-n{i}' for i in (1, 2, 3)}

    def fault(members, line):
        for i in members:
            tmp = faults[i].with_suffix('.tmp')
            tmp.write_text(line + '\n')
            tmp.rename(faults[i])

    def voters():
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
        voters()
        m = k.Mount(c, 1, 'mnt', env=c.env)
        for n, op in enumerate(ops):
            p = subprocess.Popen([sys.executable, __file__, 'writer', str(m.path / f'{op}{n}'), op],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            tid = int(p.stdout.readline().split()[1])
            if mode == 'slow':
                fault((1, 2, 3), 'slow:20000 put')
            elif mode == 'down':
                for i in (2, 3):
                    c.stop(i, signal.SIGKILL)
            else:
                for i in (1, 2, 3):
                    c.procs[i].send_signal(signal.SIGSTOP)

            def resume():
                if mode == 'slow':
                    for f in faults.values():
                        f.unlink(missing_ok=True)
                elif mode == 'down':
                    for i in (2, 3):
                        c.start(i, join=1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
                else:
                    for i in (1, 2, 3):
                        c.procs[i].send_signal(signal.SIGCONT)

            seen = len(m.text())
            p.stdin.write('go\n')
            p.stdin.flush()
            start = time.monotonic()
            if mode == 'signal':
                time.sleep(1)
                assert in_call(p.pid, tid), 'setup: the call ended before the signal'
                nr = {'x86_64': 234, 'aarch64': 131}[os.uname().machine]
                assert ctypes.CDLL(None).syscall(nr, p.pid, tid, int(signal.SIGUSR1)) == 0
                time.sleep(4)
                assert in_call(p.pid, tid), 'the call ended while the cluster could not answer'
                resume()
                out = p.communicate(timeout=LIMIT_S)[0].strip()
                print(f'{mode} {op}: {out!r} {time.monotonic() - start:.2f} s after the call began, exit {p.returncode}', flush=True)
                assert out.startswith('returned') and p.returncode == 0
            else:
                time.sleep(2)
                assert in_call(p.pid, tid), 'setup: the call ended before the kill'
                os.kill(p.pid, signal.SIGKILL)
                killed = time.monotonic()
                ended = None
                while p.poll() is None:
                    if ended is None and not in_call(p.pid, tid):
                        ended = time.monotonic() - killed
                    assert time.monotonic() - killed < LIMIT_S, f'not reaped {LIMIT_S} s after SIGKILL'
                    time.sleep(0.01)
                reaped = time.monotonic() - killed
                said = m.text()[seen:]
                print(f'{mode} {op}: call_ended={reaped if ended is None else ended:.2f} reaped={reaped:.2f} '
                      f'exit {p.returncode} said {p.stdout.read().strip()!r}', flush=True)
                resume()
                # What the mount said about the call, until it was reaped.
                for line in [x for x in said.splitlines() if 'retry-stop' in x or 'write-admission-fail' in x][:8]:
                    print(f'    {line[:230]}', flush=True)
            voters()
            after = m.path / f'after{n}'
            data = os.urandom(LEN)
            try:
                with open(after, 'wb') as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                assert after.read_bytes() == data
                print(f'{mode} {op}: afterwards a new file was written, synced and read', flush=True)
            except OSError as e:
                # Seen on builds without the interrupt too: the mount still holds the members that came back as down.
                print(f'{mode} {op}: afterwards a new file failed errno={e.errno}', flush=True)
            began, step = time.monotonic(), 'open'
            try:
                fd = os.open(m.path / f'{op}{n}', os.O_RDWR | (os.O_APPEND if op == 'append' else 0))
                step, at = 'write', 16 * LEN
                if op == 'append':
                    assert os.write(fd, data[:4096]) == 4096
                else:
                    assert os.pwrite(fd, data[:4096], at) == 4096
                step = 'fsync'
                os.fsync(fd)
                step = 'read'
                size = os.fstat(fd).st_size
                at = size - 4096 if op == 'append' else at
                assert os.pread(fd, len(FIRST[op]), 0) == FIRST[op] and os.pread(fd, 4096, at) == data[:4096]
                os.close(fd)
                print(f'{mode} {op}: afterwards its own file was written, synced and read, size {size}, '
                      f'{time.monotonic() - began:.2f} s', flush=True)
            except (OSError, AssertionError) as e:
                print(f'{mode} {op}: afterwards its own file failed at {step} errno={getattr(e, "errno", None)} '
                      f'{time.monotonic() - began:.2f} s', flush=True)
        for line in m.text().splitlines():
            if 'progress-contract' in line or 'AddressSanitizer' in line:
                raise AssertionError(line)
    finally:
        for p_ in list(c.procs.values()):
            p_.send_signal(signal.SIGCONT)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()

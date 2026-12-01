#!/usr/bin/env python3
"""K171 step 2: SIGKILL one writer of a file in its write(); the other writer's fsync() and close() succeed.

    python3 two_writers_mounted.py <tree built with make EFS_FAULTS=1> [rounds]

Three loopback daemons and one efs-fuse mount (the tree's tests/k33_daemons.py; TCP). Each round, two processes
hold one new file open. The live writer pwrite()s 4096 bytes in each of three chunks (they stay in the mount's
cache). A third process dirties 32 chunks of another file; then every member answers a fragment PUT only after 20 s
(EFS_FAULT_DEST_FILE) and that process calls fsync(), which puts a job on each of the 32 upload threads. The victim
pwrite()s 1 MiB at 16 MiB of the shared file; the mount refuses its cache patch once (EFS_FAULT_U1_PATCH_REFUSE),
so the call goes through the write-back pool and its 8 uploads queue behind those. The live writer calls fsync(),
the slow answers are turned off for later requests, and the victim gets SIGKILL. Asserted: the live writer's
fsync(), its next pwrite() and fsync() and its close() return 0, and another mount reads its bytes. Printed first:
the results, and the mount's lines about the file (`cancelled` is the write-back job the kill ended).
Works under $TMPDIR (deleted at the end); needs /dev/fuse, fusermount3 and built efsd, efs-mgmt, efs-fuse.
"""
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CS = 128 << 10
VICTIM_AT, VICTIM_LEN = 16 << 20, 1 << 20


def writer(path):
    """One command a line: `write <at> <len> <byte>`, `fsync`, `close`. Answers `<command> ok` or its errno."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    print('open ok', flush=True)
    for line in sys.stdin:
        cmd, *a = line.split()
        try:
            if cmd == 'write':
                at, n, byte = map(int, a)
                assert os.pwrite(fd, bytes([byte]) * n, at) == n
            else:
                {'fsync': os.fsync, 'close': os.close}[cmd](fd)
            print(f'{cmd} ok', flush=True)
        except OSError as e:
            print(f'{cmd} errno={e.errno}', flush=True)


class Writer:
    def __init__(self, path):
        self.p = subprocess.Popen([sys.executable, __file__, 'writer', str(path)], bufsize=0,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        assert self.answer() == 'open ok'

    def send(self, line):
        self.p.stdin.write((line + '\n').encode())

    def silent(self):
        return not select.select([self.p.stdout], [], [], 0)[0]

    def answer(self, timeout=60):
        assert select.select([self.p.stdout], [], [], timeout)[0], 'no answer'
        return self.p.stdout.readline().decode().strip()

    def ask(self, line):
        self.send(line)
        return self.answer()

    def end(self):
        self.p.stdin.close()
        self.p.wait(timeout=60)


def main():
    if sys.argv[1] == 'writer':
        return writer(sys.argv[2])
    tree = Path(sys.argv[1]).resolve()
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    assert k.fuse_ok(), 'no /dev/fuse, fusermount3 or efs-fuse'
    work = Path(tempfile.mkdtemp(prefix='efs-k171-two-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    faults = [work / f'fault-n{i}' for i in (1, 2, 3)]
    refuse = work / 'refuse'
    procs, failed = [], 0
    try:
        for i, fault in zip((1, 2, 3), faults):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(fault)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'mnt', env=dict(c.env, EFS_FAULT_U1_PATCH_REFUSE=str(refuse)))
        other = k.Mount(c, 2, 'other')
        assert 'u1-mounted callback=write' in m.text(), 'the tree was not built with EFS_FAULTS=1'
        for n in range(rounds):
            shared, filler = m.path / f'shared{n}', m.path / f'filler{n}'
            live, victim, fill = Writer(shared), Writer(shared), Writer(filler)
            procs += [live, victim, fill]
            ino = shared.stat().st_ino
            mine = [(ci * CS, 4096, 65 + ci) for ci in range(3)]
            for at, size, byte in mine:
                assert live.ask(f'write {at} {size} {byte}') == 'write ok'
            for ci in range(32):
                assert fill.ask(f'write {ci * CS} 4096 70') == 'write ok'
            for fault in faults:
                tmp = fault.with_suffix('.tmp')
                tmp.write_text('slow:20000 put\n')
                tmp.rename(fault)
            seen = len(m.text())
            fill.send('fsync')
            time.sleep(1)
            refuse.write_text(f'{VICTIM_AT // CS}\n')
            victim.send(f'write {VICTIM_AT} {VICTIM_LEN} 86')
            m.wait_log(r'u1-patch-refused ino=%d ' % ino, timeout=10)
            time.sleep(0.5)
            began = time.monotonic()
            live.send('fsync')
            time.sleep(1)
            for fault in faults:
                fault.unlink()
            assert live.silent() and victim.silent() and fill.silent(), 'setup: a call ended before the kill'
            os.kill(victim.p.pid, signal.SIGKILL)
            killed = time.monotonic()
            victim.p.wait(timeout=60)
            reaped = time.monotonic() - killed
            got = [live.answer()]
            took = time.monotonic() - began
            mine.append((3 * CS, 4096, 90))
            got += [live.ask(f'write {3 * CS} 4096 90'), live.ask('fsync'), live.ask('close'), fill.answer()]
            live.end()
            fill.end()
            fd = os.open(other.path / f'shared{n}', os.O_RDONLY)
            try:
                bad = [at for at, size, byte in mine if os.pread(fd, size, at) != bytes([byte]) * size]
            finally:
                os.close(fd)
            said = [x for x in m.text()[seen:].splitlines()
                    if re.search(rf'\bino={ino}\b', x) and re.search('writeback|flush-prepare|sync-fail', x)]
            ok = got == ['fsync ok', 'write ok', 'fsync ok', 'close ok', 'fsync ok'] and not bad
            failed += not ok
            print(f'round {n}: {"PASS" if ok else "FAIL"} live fsync/write/fsync/close, filler fsync: {got}; '
                  f'live fsync {took:.2f} s, victim reaped {reaped:.2f} s after SIGKILL, '
                  f'live ranges wrong at {bad}', flush=True)
            for line in said[:8]:
                print(f'    {line[:200]}', flush=True)
        for line in m.text().splitlines():
            if 'progress-contract' in line or 'AddressSanitizer' in line:
                raise AssertionError(line)
        assert not failed, f'{failed} of {rounds} rounds failed'
    finally:
        for fault in faults:
            fault.unlink(missing_ok=True)
        for w in procs:
            if w.p.poll() is None:
                w.p.kill()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()

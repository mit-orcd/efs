#!/usr/bin/env python3
"""Does an idle file's REPORT leave the client? One mount, devel; run on the client host.

usage: pair_idle_run.py SEED CLIENT OUT
  CLIENT  an efs-fuse (plain devel, or built with pair_idle.py's prints)
  OUT     the members' run directory (tests/faults/efsd with EFS_FAULT_REPORT_PAUSE_FILE=OUT/pause), shared
Seven pauses of 15 s, each after 20 s of rewriting the whole 1 MiB; the first six with a reader that stops with the
writer, the seventh with no reader at all. No fsync() until the end. The member consumes OUT/pause.<ino> for the first
REPORT of the file that carries a chunk record; no .held file is made, so nothing is held. The gate is put down 0.5 s
before the pause (a rewriter sends none that would consume it) and looked at 15 s later."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

SIZE = 1 << 20


def main():
    seed, exe, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    name = f'idle-{os.getpid()}'
    mnt, log, dump = Path('/tmp/efs/mounts') / name, out / f'{name}.log', Path('/tmp/efs') / f'{name}-dump'
    mnt.mkdir(parents=True)
    f = open(log, 'ab')
    p = subprocess.Popen([exe, seed, str(mnt), '-f'], stdin=subprocess.DEVNULL, stdout=f, stderr=f,
                         env=dict(os.environ, EFS_IDLE_DUMP=str(dump)))
    end = time.monotonic() + 30
    while not os.path.ismount(mnt):
        assert p.poll() is None and time.monotonic() < end, f'no mount, see {log}'
        time.sleep(0.1)
    stop, resting, writing, errs = threading.Event(), threading.Event(), threading.Lock(), []
    fa = os.open(mnt / name, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    assert os.pwrite(fa, b'0' * SIZE, 0) == SIZE
    os.fsync(fa)
    ino = os.fstat(fa).st_ino
    reading = threading.Event()
    reading.set()

    def storm():
        n = 0
        while not stop.is_set():
            n += 1
            try:
                with writing:
                    os.pwrite(fa, (b'%08d' % (n % 10 ** 8)) * (SIZE // 8), 0)
            except OSError as e:
                errs.append(('write', e.errno))
                time.sleep(0.01)

    def reader():
        fr = os.open(mnt / name, os.O_RDONLY)
        while not stop.is_set() and reading.is_set():
            if resting.is_set():
                time.sleep(0.01)
                continue
            try:
                os.pread(fr, SIZE, 0)
            except OSError as e:
                errs.append(('read', e.errno))
                time.sleep(0.01)
        try:
            os.close(fr)
        except OSError as e:
            errs.append(('reader close', e.errno))

    ts = threading.Thread(target=storm, daemon=True)
    tr = threading.Thread(target=reader, daemon=True)
    ts.start()
    tr.start()
    gate = out / f'pause.{ino}'
    try:
        for k in range(1, 8):
            if k == 7:
                reading.clear()
                tr.join(60)
            time.sleep(20)
            gate.write_text('')
            time.sleep(0.5)
            if gate.name not in os.listdir(out):
                print(f'PAUSE {k} void: the gate was consumed while the writer ran', flush=True)
                continue
            resting.set()
            with writing:
                t0 = time.time()
                print(f'PAUSE {k} begin {t0:.3f} reader={"no" if k == 7 else "yes"}', flush=True)
                dump.write_text(str(ino))
                time.sleep(15)
                left = gate.name in os.listdir(out)
                dump.unlink()
                print(f'PAUSE {k} end {time.time():.3f} report={"no" if left else "yes"}', flush=True)
                gate.unlink(missing_ok=True)
            resting.clear()
    finally:
        stop.set()
        gate.unlink(missing_ok=True)
        dump.unlink(missing_ok=True)
        ts.join(120)
        tr.join(120)
        for call in (os.fsync, os.close):
            try:
                call(fa)
            except OSError as e:
                errs.append((call.__name__, e.errno))
        subprocess.run(['fusermount3', '-u', str(mnt)], timeout=600)
        print(f'client exit {p.wait(600)} ino={ino} errors={sorted(set(errs))} log={log.name}', flush=True)


main()

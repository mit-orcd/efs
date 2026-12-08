#!/usr/bin/env python3
"""K236 owed: another mount's first stat() after a writer is killed took 60 s where D78 says 30 s. By hand, not a gate
line (it waits for minutes by design).

Three loopback members (TCP). Mount A writes 3 MiB to a new file and fsync()s, then overwrites it chunk by chunk;
then, by variant:
  refused-look     a member refuses chunk 7 every time, so A's fsync() fails (D86 discards); B stat()s; A is SIGKILLed
  refused-nolook   the same, B does not stat() before the kill (the control: dead-single's order)
  healthy-look     nothing is refused: A's fsync() returns 0; B stat()s; A is SIGKILLed
  dirty-look       nothing is refused and no second fsync(): B stat()s A's unflushed overwrite; A is SIGKILLed
A variant name with a suffix -back: after B's look A writes eight more chunks (a mount asks for the file's cache rights
again after a few data calls) before it is killed; -read: B's look also read()s the file.
After the kill: three stat() calls in a row on B, then one on mount C, started after them. Prints each result and time.
Needs tests/faults/efsd; EFS_TREE names another tree, KEEP=1 keeps the run directory, B_DEBUG=1 prints mount B's FUSE requests. Usage: dead_after_look.py VARIANT...
"""
import errno, hashlib, os, shutil, sys, tempfile, threading, time
from pathlib import Path

root = Path(os.environ.get('EFS_TREE') or Path(__file__).resolve().parents[3])
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, Mount  # noqa: E402

CHUNK, CHUNKS, REFUSED = 128 * 1024, 24, 7
VARIANTS = ('refused-look', 'refused-nolook', 'healthy-look', 'dirty-look', 'refused-look-back', 'healthy-look-back',
            'refused-look-read-back', 'healthy-look-read-back')


def timed_stat(label, path):
    start = time.monotonic()
    try:
        got = f'size {os.stat(path).st_size}'
    except OSError as e:
        got = f'-1 {errno.errorcode.get(e.errno, e.errno)}'
    print(f'  {label}: stat() {got} after {time.monotonic() - start:.2f} s', flush=True)


def one(variant, c, env, refuse):
    print(variant, flush=True)
    A = Mount(c, 1, f'a-{variant}', env=env)
    B = Mount(c, 2, f'b-{variant}', extra_args=('-d',) if os.environ.get('B_DEBUG') else ())
    fd = os.open(A.path / variant, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    old = hashlib.shake_256(b'old').digest(CHUNKS * CHUNK)
    new = hashlib.shake_256(b'new').digest(CHUNKS * CHUNK)
    assert os.pwrite(fd, old, 0) == len(old)
    os.fsync(fd)
    if variant.startswith('refused'):
        refuse.write_text(f'{os.fstat(fd).st_ino} {REFUSED}\n')
    for at in range(0, len(new), CHUNK):
        assert os.pwrite(fd, new[at:at + CHUNK], at) == CHUNK
    if variant != 'dirty-look':
        try:
            os.fsync(fd)
            print('  A fsync() 0', flush=True)
        except OSError as e:
            print(f'  A fsync() -1 {errno.errorcode.get(e.errno, e.errno)}', flush=True)
    if not variant.endswith('nolook'):
        timed_stat('B before the kill', B.path / variant)
        if '-read' in variant:
            with open(B.path / variant, 'rb') as f:
                print(f'  B read() {len(f.read())} bytes', flush=True)
        if variant.endswith('-back'):
            for i in range(8, 16):
                assert os.pwrite(fd, new[i * CHUNK:(i + 1) * CHUNK], i * CHUNK) == CHUNK
            print('  A wrote 8 more chunks', flush=True)
    A.closing = True   # the harness: this death is the script's doing
    A.p.kill()
    A.p.wait()
    killed = time.monotonic()
    for i in (1, 2, 3):
        timed_stat(f'B after the kill, call {i}', B.path / variant)
    C = Mount(c, 3, f'c-{variant}')
    timed_stat(f'C, new mount, {time.monotonic() - killed:.0f} s after the kill', C.path / variant)
    refuse.unlink(missing_ok=True)


def main():
    chosen = sys.argv[1:] or VARIANTS
    assert set(chosen) <= set(VARIANTS), __doc__
    work = Path(tempfile.mkdtemp(prefix='dead-look-', dir=os.environ.get('TMPDIR'))).resolve()
    refuse = work / 'refuse'
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_REPORT_REFUSE_FILE=str(refuse))
    c = Cluster(work, 'dead', [1, 2, 3], env)
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        for variant in chosen:
            one(variant, c, env, refuse)
    finally:
        c.stop_all()
        if os.environ.get('KEEP'):
            print('kept', work)
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""fork_read.py [SECONDS]: can a fork() in the reading process make a read() through a mount leave old bytes at the start
of the caller's buffer? Run from the root of a built tree (efs-fuse, efs-mgmt, tests/faults/efsd). Linux, FUSE.
Three members, one mount, two files with the names and sizes of the Nov 30 K144 hit (E3 payloads).

forced   a private anonymous buffer filled with random bytes the file system never saw; one thread preadv()s the second
         file into it at byte 1200 while efs-fuse is stopped by SIGSTOP, so the read is in flight; the main thread then,
         by variant: starts a child (fork() | posix_spawn(), the latter by the C library from a thread of its own: on
         some kernels the child's exec closes the file and waits for the stopped efs-fuse, and Python's own
         posix_spawn would hold the interpreter lock meanwhile) and/or stores one byte into the buffer: before (in the
         first page, below the read range) | after (the first byte past the range, in its last page) | inside (inside
         the range, in a middle page: an application bug); SIGCONT; the read range is compared. TRIALS (env, 20) of each
         variant. A wrong result names the byte ranges of the read, cut at the buffer's page boundaries, and whether they
         hold the old bytes (the stored byte excepted).
natural  one thread loops Path.read_bytes() over the two files and compares, as the E3 prober does; THREADS (env, 3)
         threads allocate and drop heap buffers (the E3 writers' role); the main thread runs the E3 test's own
         efs-mgmt raft-status command in a loop (subprocess.run, copying the process as it does for the test on
         Python 3.9) for SECONDS (default 60), then
         the same command by os.posix_spawn for SECONDS (0 skips this part). A wrong read is cut at the page
         boundaries of the returned buffer and counted by which pieces differ (first, middle, last) and whether each of
         them holds the other file's bytes.

Prints one JSON line per variant. Exit 0 when it ran (wrong reads are its result); the work directory is removed."""
import collections, ctypes, json, mmap, os, random, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

PAGE, AT = 4096, 1200
SYS_PREADV = ('295 ', '327 ')  # x86_64 preadv, preadv2
SYS_CLONE = ('56 ', '58 ', '435 ')  # x86_64 clone, vfork, clone3
VARIANTS = ('none', 'fork', 'store-before', 'store-after', 'store-inside', 'fork+store-before', 'spawn+store-before',
            'fork+store-after', 'spawn+store-after', 'fork+store-inside', 'spawn+store-inside')


def size(name):
    return 4096 + (sum(name.encode()) * 7919) % (300 * 1024)


def wrong_pieces(addr, got, want, old):
    """[where, 'old' | 'other', start, end] of every piece between 4096 boundaries of addr + offset that differs"""
    cuts = [0] + list(range(PAGE - addr % PAGE, len(want), PAGE)) + [len(want)]
    out = []
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        if got[a:b] != want[a:b]:
            where = 'first' if i == 0 else 'last' if b == len(want) else 'middle'
            out.append([where, 'old' if got[a:b] == old[a:b] else 'other', a, b])
    return out


_w, _o = b'w' * 9000, b'o' * 9000
assert wrong_pieces(4000, _w, _w, _o) == []
assert wrong_pieces(4000, _o[:96] + _w[96:], _w, _o) == [['first', 'old', 0, 96]]
assert wrong_pieces(0, _w[:8192] + _o[8192:], _w, _o) == [['last', 'old', 8192, 9000]]
assert wrong_pieces(0, b'x' + _w[1:], _w, _o) == [['first', 'other', 0, 4096]]


def spawn_sleeper(box, path=b'/usr/bin/sleep'):
    """posix_spawn(PATH 60) by the C library, which releases the interpreter lock; box gets the pid or -errno"""
    libc = ctypes.CDLL(None)
    pid = ctypes.c_int()
    argv = (ctypes.c_char_p * 3)(path, b'60', None)
    env = (ctypes.c_char_p * 1)(None)
    rc = libc.posix_spawn(ctypes.byref(pid), path, None, None, argv, env)
    box.append(pid.value if rc == 0 else -rc)


def stopped(pid):
    return Path('/proc/%d/stat' % pid).read_text().rsplit(') ', 1)[1][0] in 'Tt'


def describe(got, want, old, at, stored=None):
    """'right', or the wrong ranges of a read made at buffer offset `at` (the buffer starts on a page): per page, 'old'
    where it holds the old bytes (the byte the program stored, if any, aside), else 'other'; neighbours merged"""
    if got == want:
        return 'right'
    if stored is not None:
        got = got[:stored] + old[stored:stored + 1] + got[stored + 1:]
    cuts = [0] + list(range(PAGE - at % PAGE, len(want), PAGE)) + [len(want)]
    out = []
    for a, b in zip(cuts, cuts[1:]):
        if got[a:b] == want[a:b]:
            continue
        kind = 'old' if got[a:b] == old[a:b] else 'other'
        if out and out[-1][1] == a and out[-1][2] == kind:
            out[-1][1] = b
        else:
            out.append([a, b, kind])
    return 'wrong: ' + ', '.join('bytes %d to %d %s' % (a, b - 1, kind) for a, b, kind in out)


_w, _o = b'w' * 9000, b'o' * 9000
assert describe(_w, _w, _o, 1200) == 'right'
assert describe(_o[:2896] + _w[2896:], _w, _o, 1200) == 'wrong: bytes 0 to 2895 old'
assert describe(_w[:6992] + _o[6992:], _w, _o, 1200) == 'wrong: bytes 6992 to 8999 old'
assert describe(_o[:5000] + b'!' + _o[5001:], _w, _o, 0, 5000) == 'wrong: bytes 0 to 8999 old'
assert describe(b'x' + _w[1:], _w, _o, 0) == 'wrong: bytes 0 to 4095 other'


def thread_in(tid, calls):
    try:
        return Path('/proc/self/task/%d/syscall' % tid).read_text().startswith(calls)
    except OSError:
        return False


def forced(path, daemon, want, variant, at=AT, flags=0, look=None):
    """One trial. daemon: the pid to stop while the read is in flight, or None (the read's own duration holds it open).
    look(buffer) is called after the child and the store, before the stopped process goes on."""
    n = len(want)
    room = n if not flags else (n + 511) // 512 * 512  # O_DIRECT reads whole blocks
    buf = mmap.mmap(-1, (at + room) // PAGE * PAGE + 2 * PAGE, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
    buf[:] = os.urandom(len(buf))
    old = bytes(buf[at:at + n])
    view = memoryview(buf)[at:at + room]
    fd = os.open(path, os.O_RDONLY | flags)
    child, pipe, spawner, tid, res, box = None, None, None, [], [], []
    stored = None

    def reader():
        tid.append(threading.get_native_id())
        res.append(os.preadv(fd, [view], 0))

    t = threading.Thread(target=reader)
    if daemon:
        os.kill(daemon, signal.SIGSTOP)
    try:
        while daemon and not stopped(daemon):
            time.sleep(0.001)
        t.start()
        end = time.monotonic() + 20
        while not (tid and thread_in(tid[0], SYS_PREADV)):  # until the reader is inside the call
            assert time.monotonic() < end and not (daemon and res), 'the read did not block'
            if res:
                break
            time.sleep(0 if not daemon else 0.001)
        if variant.startswith('fork'):
            r, pipe = os.pipe()
            child = os.fork()
            if child == 0:
                os.close(pipe)
                os.read(r, 1)  # hold the shared pages until the parent has its result
                os._exit(0)
            os.close(r)
        elif variant.startswith('spawn'):
            spawner = threading.Thread(target=spawn_sleeper, args=(box,))
            spawner.start()
            while spawner.is_alive() and not thread_in(spawner.native_id, SYS_CLONE):
                assert time.monotonic() < end, 'posix_spawn did not start'
                time.sleep(0.001)
        if '+store-' in variant or variant.startswith('store-'):
            where = variant.rsplit('-', 1)[1]
            if where == 'before':
                assert at > 0
                buf[0] = buf[0] ^ 255
            elif where == 'after':
                assert (at + n) % PAGE, 'the range ends on a page boundary'
                buf[at + n] = buf[at + n] ^ 255
            else:
                stored = 5 * PAGE - at + 10
                buf[at + stored] = old[stored] ^ 255
        if look:
            look(buf)
    finally:
        if daemon:
            os.kill(daemon, signal.SIGCONT)
    t.join()
    got = bytes(buf[at:at + n])
    if pipe is not None:
        os.close(pipe)
    if spawner:
        spawner.join()
        child = box[0]
        assert child > 0, 'posix_spawn: errno %d' % -child
        os.kill(child, signal.SIGKILL)
    if child:
        os.waitpid(child, 0)
    os.close(fd)
    view.release()
    buf.close()
    assert res == [n], res
    return describe(got, want, old, at, stored)


def natural(k, c, m, names, want, seconds, spawn):
    stop, counts, wrong = threading.Event(), collections.Counter(), []

    def reader():
        while not stop.is_set():
            for i, name in enumerate(names):
                got = (m.path / name).read_bytes()
                counts['reads'] += 1
                if got != want[name]:
                    counts['wrong'] += 1
                    if len(got) != len(want[name]):
                        wrong.append('length %d' % len(got))
                        continue
                    pieces = wrong_pieces(id(got) + bytes.__basicsize__ - 1, got, want[name], want[names[1 - i]])
                    wrong.append('%s%s' % ('+'.join(sorted({x[0] for x in pieces})),
                                           ', other file\'s bytes' if all(x[1] == 'old' for x in pieces) else ''))
                del got

    def allocator():
        while not stop.is_set():
            keep = [bytes(random.randrange(600, 60000)) for _ in range(8)]
            del keep
            stop.wait(0.001)

    threads = [threading.Thread(target=reader)]
    threads += [threading.Thread(target=allocator) for _ in range(int(os.environ.get('THREADS', '3')))]
    [t.start() for t in threads]
    argv = [str(k.MGMT), 'raft-status', c.ep(1)]
    # a copying fork() in either case: Python 3.9 does that by itself, from 3.10 subprocess vforks unless given a
    # preexec_fn. Not k33_daemons.mgmt, which no longer copies the process.
    copy = {} if sys.version_info < (3, 10) else {'preexec_fn': lambda: None}
    null = [(os.POSIX_SPAWN_OPEN, fd, '/dev/null', os.O_WRONLY, 0) for fd in (1, 2)]
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            if spawn:
                os.waitpid(os.posix_spawn(argv[0], argv, c.env, file_actions=null), 0)
            else:
                subprocess.run(argv, env=c.env, capture_output=True, timeout=60, **copy)
            counts['children'] += 1
    finally:
        stop.set()
        [t.join() for t in threads]
    return dict(counts), wrong


def main():
    root = Path.cwd()
    sys.path.insert(0, str(root / 'tests'))
    import k33_daemons as k
    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    trials = int(os.environ.get('TRIALS', '20'))
    work = Path(tempfile.mkdtemp(prefix='efs-k144f-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    names = ['r3/w2-00000', 'r3/w0-00001']
    want = {n: k.payload(n, size(n)) for n in names}
    try:
        c.start(1, quota='4G')
        for i in (2, 3):
            c.start(i, join=1, quota='4G')
        c.wait_voters((1, 2, 3), lambda i, v: k.voters_ok(c.node_id(i), v, 3), timeout=90)
        m = k.Mount(c, 1, 'm')
        (m.path / 'r3').mkdir()
        for n in names:
            with open(m.path / n, 'xb') as f:
                f.write(want[n])
                f.flush()
                os.fsync(f.fileno())
        print(json.dumps(dict(kernel=os.uname().release, python=sys.version.split()[0],
                              sizes=[len(want[n]) for n in names], trials=trials, seconds=seconds)), flush=True)
        for variant in os.environ.get('VARIANTS', ','.join(VARIANTS)).split(','):
            got = collections.Counter(forced(m.path / names[1], m.p.pid, want[names[1]], variant)
                                      for _ in range(trials))
            print(json.dumps(dict(forced=variant, results=got)), flush=True)
        for spawn in (False, True) if seconds else ():
            counts, wrong = natural(k, c, m, names, want, seconds, spawn)
            print(json.dumps(dict(natural='posix_spawn' if spawn else 'subprocess.run', **counts,
                                  wrong_by_pieces=collections.Counter(wrong))), flush=True)
        m.close()
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()

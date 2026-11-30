#!/usr/bin/env python3
"""fork_read.py [SECONDS]: can a fork() in the reading process make a read() through a mount leave old bytes at the start
of the caller's buffer? Run from the root of a built tree (efs-fuse, efs-mgmt, tests/faults/efsd). Linux, FUSE.
Three members, one mount, two files with the names and sizes of the Nov 30 K144 hit (E3 payloads).

forced   a private anonymous buffer filled with random bytes the file system never saw; one thread preadv()s the second
         file into it at byte 1200 while efs-fuse is stopped by SIGSTOP, so the read is in flight; the main thread then
         does, by variant: nothing | fork() | one byte stored in the buffer's first page, below the read range | fork()
         and then that store | posix_spawn() and then that store; SIGCONT; the buffer is compared. TRIALS (env, 20) each.
natural  one thread loops Path.read_bytes() over the two files and compares, as the E3 prober does; THREADS (env, 3)
         threads allocate and drop heap buffers (the E3 writers' role); the main thread runs the E3 test's own
         efs-mgmt raft-status call in a loop (subprocess.run, as its wait_until does) for SECONDS (default 60), then
         the same command by os.posix_spawn for SECONDS. For a wrong read: the length of the wrong start, whose bytes
         it is, and 4096 minus the page offset of the returned buffer.

Prints one JSON line per variant. Exit 0 when it ran (wrong reads are its result); the work directory is removed."""
import collections, json, mmap, os, random, shutil, signal, sys, tempfile, threading, time
from pathlib import Path

PAGE, AT = 4096, 1200
SYS_PREADV = ('295 ', '327 ')  # x86_64 preadv, preadv2


def size(name):
    return 4096 + (sum(name.encode()) * 7919) % (300 * 1024)


def stale_start(got, want, old):
    """(L, ok): got[:L] is wrong and got[L:] == want[L:]; ok if got[:L] == old[:L] too"""
    if len(got) != len(want):
        return None, False
    lo, hi = 0, len(got)
    while lo < hi:  # smallest L with got[L:] == want[L:]
        mid = (lo + hi) // 2
        if got[mid:] == want[mid:]:
            hi = mid
        else:
            lo = mid + 1
    return lo, got[:lo] == old[:lo]


assert stale_start(b'xxcd', b'abcd', b'xxxx') == (2, True)
assert stale_start(b'abcd', b'abcd', b'') == (0, True)
assert stale_start(b'qxcd', b'abcd', b'xxxx') == (2, False)


def stopped(pid):
    return Path('/proc/%d/stat' % pid).read_text().rsplit(') ', 1)[1][0] in 'Tt'


def forced(k, path, daemon, want, variant):
    n = len(want)
    buf = mmap.mmap(-1, 16 * PAGE, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
    old = os.urandom(n)
    buf[AT:AT + n] = old
    view = memoryview(buf)[AT:AT + n]
    fd = os.open(path, os.O_RDONLY)
    child, pipe, tid, res = None, None, [], []

    def reader():
        tid.append(threading.get_native_id())
        res.append(os.preadv(fd, [view], 0))

    t = threading.Thread(target=reader)
    os.kill(daemon, signal.SIGSTOP)
    try:
        while not stopped(daemon):
            time.sleep(0.001)
        t.start()
        end = time.monotonic() + 20
        while True:  # until the reader is blocked inside the call
            if tid:
                try:
                    if Path('/proc/self/task/%d/syscall' % tid[0]).read_text().startswith(SYS_PREADV):
                        break
                except OSError:
                    pass
            assert time.monotonic() < end and not res, 'the read did not block'
            time.sleep(0.001)
        if variant.startswith('fork'):
            r, pipe = os.pipe()
            child = os.fork()
            if child == 0:
                os.close(pipe)
                os.read(r, 1)  # hold the shared pages until the parent has its result
                os._exit(0)
            os.close(r)
        elif variant.startswith('spawn'):
            child = os.posix_spawn('/usr/bin/sleep', ['sleep', '60'], {})
        if variant.endswith('store'):
            buf[0] = 1
    finally:
        os.kill(daemon, signal.SIGCONT)
    t.join()
    got = bytes(buf[AT:AT + n])
    if pipe is not None:
        os.close(pipe)
    if child:
        if variant.startswith('spawn'):
            os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)
    os.close(fd)
    view.release()
    buf.close()
    assert res == [n], res
    if got == want:
        return 'right'
    length, is_old = stale_start(got, want, old)
    return 'wrong: first %d bytes %s, rest right' % (length, 'are the buffer\'s old bytes' if is_old else 'are neither')


def natural(k, c, m, names, want, seconds, spawn):
    stop, counts, wrong = threading.Event(), collections.Counter(), []

    def reader():
        while not stop.is_set():
            for i, name in enumerate(names):
                got = (m.path / name).read_bytes()
                counts['reads'] += 1
                if got != want[name]:
                    length, is_other = stale_start(got, want[name], want[names[1 - i]])
                    counts['wrong'] += 1
                    wrong.append(dict(name=name, returned=len(got), wrong_start=length, is_other_files=is_other,
                                      page_minus_offset=PAGE - (id(got) + bytes.__basicsize__ - 1) % PAGE))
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
    null = [(os.POSIX_SPAWN_OPEN, fd, '/dev/null', os.O_WRONLY, 0) for fd in (1, 2)]
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            if spawn:
                os.waitpid(os.posix_spawn(argv[0], argv, c.env, file_actions=null), 0)
            else:
                k.mgmt(c.env, *argv[1:])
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
        for variant in ('none', 'fork', 'store', 'fork+store', 'spawn+store'):
            got = collections.Counter(forced(k, m.path / names[1], m.p.pid, want[names[1]], variant)
                                      for _ in range(trials))
            print(json.dumps(dict(forced=variant, results=got)), flush=True)
        for spawn in (False, True):
            counts, wrong = natural(k, c, m, names, want, seconds, spawn)
            lengths = collections.Counter((w['wrong_start'], w['page_minus_offset'], w['is_other_files'], w['name'])
                                          for w in wrong)
            print(json.dumps(dict(natural='posix_spawn' if spawn else 'subprocess.run', **counts,
                                  wrong_start_page_remainder_is_other_name_count=[[*x, n] for x, n in lengths.most_common(20)])),
                  flush=True)
        m.close()
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()

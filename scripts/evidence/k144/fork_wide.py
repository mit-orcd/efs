#!/usr/bin/env python3
"""fork_wide.py [READS]: fork_read.py's question with no store written into the buffer's page on purpose, and the read held
in flight by the other members. Run from the root of a built tree. Three members, a mount on member 1, the two files.

Each read: open(), SIGSTOP members 2 and 3, os.readv() into the buffer (filled with the OTHER file's bytes), SIGCONT
HOLD (env, 1.0) seconds later, compare. A second thread starts children in a loop meanwhile. Cells (buffer, children):
  heap     a new bytearray per read (glibc heap); nothing stores near it on purpose        with fork, posix_spawn, none
  header   a new bytearray per read, the file read in behind a 64-byte header whose first byte a third thread keeps
           storing (an ordinary program: a status byte beside the data)                     with fork, posix_spawn, none
  aligned  one private mmap(), page aligned, the read filling it from the start             with fork
fork is subprocess.run(['/usr/bin/true']) below Python 3.10 (a real fork there) and os.fork() + _exit() from 3.10 on.
CELLS (env, "heap:fork,...") selects cells. One JSON line per cell. A wrong read is cut at the 4096 boundaries of the
buffer's address: it counts under stale_<where> (first, middle, last piece) when every wrong piece holds the buffer's
earlier bytes, else under other_<where>."""
import collections, ctypes, json, mmap, os, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fork_read import PAGE, size, spawn_sleeper, stopped, wrong_pieces  # noqa: E402

CELLS = 'heap:fork,heap:spawn,heap:none,header:fork,header:spawn,header:none,aligned:fork'
HEADER = 64


def start_children(mode, stop, counts):
    while not stop.is_set():
        if mode == 'spawn':
            box = []
            spawn_sleeper(box, b'/usr/bin/true')
            assert box[0] > 0, box
            os.waitpid(box[0], 0)
        elif sys.version_info < (3, 10):
            subprocess.run(['/usr/bin/true'])
        else:
            pid = os.fork()
            if pid == 0:
                os._exit(0)
            os.waitpid(pid, 0)
        counts['children'] += 1


def address(buf):
    return ctypes.addressof(ctypes.c_char.from_buffer(buf))


def cell(c, mount, names, want, kind, mode, reads, hold):
    others = [c.procs[i].pid for i in (2, 3)]
    stop, counts, current, wrong = threading.Event(), collections.Counter(), [None], []
    aligned = mmap.mmap(-1, 32 * PAGE, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS) if kind == 'aligned' else None
    longest = max(len(w) for w in want.values())

    def storer():
        while not stop.is_set():
            b = current[0]
            if b is not None:
                b[0] = 1
            time.sleep(0.0002)

    def cont():
        for pid in others:
            os.kill(pid, signal.SIGCONT)

    threads = []
    if mode != 'none':
        threads.append(threading.Thread(target=start_children, args=(mode, stop, counts)))
    if kind == 'header':
        threads.append(threading.Thread(target=storer))
    [t.start() for t in threads]
    try:
        for i in range(reads):
            name, other = names[i % 2], names[1 - i % 2]
            at = HEADER if kind == 'header' else 0
            buf = aligned if kind == 'aligned' else bytearray(at + longest + 1)
            buf[at:at + len(want[other])] = want[other]
            old = bytes(buf[at:at + len(want[name])])
            addr = address(buf) + at
            view = memoryview(buf)[at:at + len(want[name])]
            fd = os.open(mount / name, os.O_RDONLY)
            timer = threading.Timer(hold, cont)
            try:
                for pid in others:
                    os.kill(pid, signal.SIGSTOP)
                while not all(stopped(pid) for pid in others):
                    time.sleep(0.001)
                current[0] = buf if kind == 'header' else None
                timer.start()
                t0 = time.monotonic()
                try:
                    n = os.readv(fd, [view])
                except OSError as e:
                    counts['errno %d' % e.errno] += 1
                    continue
                finally:
                    took = time.monotonic() - t0
                    current[0] = None
                got = bytes(view[:n])
                counts['reads'] += 1
                counts['held'] += took >= 0.9 * hold
                if got != want[name]:
                    if n != len(want[name]):
                        counts['short'] += 1
                        wrong.append([name, n])
                        continue
                    pieces = wrong_pieces(addr, got, want[name], old)
                    stale = all(p[1] == 'old' for p in pieces)
                    counts['wrong'] += 1
                    counts[('stale_' if stale else 'other_') + '+'.join(sorted({p[0] for p in pieces}))] += 1
                    wrong.append([name, addr % PAGE, pieces[:4]])
            finally:
                if timer.ident:
                    timer.join()
                cont()
                os.close(fd)
                view.release()
                del buf
    finally:
        stop.set()
        [t.join() for t in threads]
    return dict(counts), wrong[:12]


def main():
    root = Path.cwd()
    sys.path.insert(0, str(root / 'tests'))
    import k33_daemons as k
    reads = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    hold = float(os.environ.get('HOLD', '1.0'))
    work = Path(tempfile.mkdtemp(prefix='efs-k144w-', dir=os.environ.get('TMPDIR')))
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
        print(json.dumps(dict(kernel=os.uname().release, python=sys.version.split()[0], reads=reads, hold_s=hold)),
              flush=True)
        for spec in os.environ.get('CELLS', CELLS).split(','):
            kind, mode = spec.split(':')
            counts, wrong = cell(c, m.path, names, want, kind, mode, reads, hold)
            print(json.dumps(dict(buffer=kind, children_by=mode, **counts,
                                  first_wrong_name_pageoffset_pieces=wrong[:6])), flush=True)
        m.close()
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Evidence only (K191 C2): can two write()s that append to one file be inside one efs-fuse at the same time?

Run it in a throwaway tree (git archive; it refuses a checkout): it adds a counter around the two write entries
of efs_fuse/write.c, rebuilds efs-fuse, starts three members and one mount over loopback TCP and appends from
many threads: one file (own descriptors, one shared descriptor, O_DIRECT), one file through Linux AIO, and, as
the control that the counter can see overlap, one file per thread. Prints the most requests of one inode seen at
once per case. Exit 0 when every one-file case saw 1 and the control saw more.
usage (after make): python3 scripts/evidence/k171/append_serial.py
"""
import ctypes, mmap, os, re, shutil, struct, subprocess, sys, tempfile, threading
from pathlib import Path

root = Path(__file__).resolve().parents[3]
if (root / '.git').exists():
    sys.exit('refusing to patch a checkout: run it in a git archive tree')
src = root / 'src/client/efs_fuse/write.c'
text = src.read_text()
if 'probe_in[' not in text:
    probe = '''static int probe_in[4096];
static void probe_enter(struct fuse_file_info *fi) {
    efs_ino_t ino = efs_file_ino(fi, 0);
    fprintf(stderr, "probe-in ino=%llu n=%d append=%d\\n", (unsigned long long)ino,
            __atomic_add_fetch(&probe_in[ino % 4096], 1, __ATOMIC_SEQ_CST), !!(fi && (fi->flags & O_APPEND)));
}
static void probe_leave(struct fuse_file_info *fi) {
    __atomic_sub_fetch(&probe_in[efs_file_ino(fi, 0) % 4096], 1, __ATOMIC_SEQ_CST);
}
'''
    for name in ('efs_fuse_write_run', 'efs_fuse_write_buf_run'):
        at = text.index('static int %s(' % name)
        brace = text.index('{\n', at) + 2
        end = text.index('    return rc;\n}\n', brace)
        text = (text[:at] + (probe if name == 'efs_fuse_write_run' else '') + text[at:brace]
                + '    probe_enter(fi);\n' + text[brace:end] + '    probe_leave(fi);\n' + text[end:])
    src.write_text(text)
subprocess.run(['make', '-j16', 'efs-fuse'], cwd=root, check=True, stdout=subprocess.DEVNULL)

sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402

THREADS, EACH, REC = 16, 100, 4096
libc = ctypes.CDLL(None, use_errno=True)


def sys_(*a):
    r = libc.syscall(*[ctypes.c_long(x) if isinstance(x, int) else x for x in a])
    if r < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return r


def page(i):
    b = mmap.mmap(-1, REC)
    b.write(bytes([65 + i % 26]) * REC)
    return b


def threads(fds):
    errors = []

    def run(i):
        b = page(i)
        for _ in range(EACH):
            try:
                assert os.write(fds[i], b) == REC
            except (OSError, AssertionError) as e:
                errors.append(repr(e))
                return
    t = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    assert not errors, errors[:3]


def aio(fd, n=64):
    """x86-64 io_setup/io_submit/io_getevents: n appends of one descriptor outstanding at once."""
    ctx = ctypes.c_ulong(0)
    sys_(206, n, ctypes.byref(ctx))
    bufs = [page(i) for i in range(n)]
    cbs = [ctypes.create_string_buffer(struct.pack(
        '=QIIHhIQQqQII', i, 0, 0, 1, 0, fd, ctypes.addressof(ctypes.c_char.from_buffer(bufs[i])), REC, 0, 0, 0, 0))
        for i in range(n)]
    ptrs = (ctypes.c_void_p * n)(*[ctypes.addressof(c) for c in cbs])
    assert sys_(209, ctx, n, ptrs) == n, 'short io_submit'
    events = ctypes.create_string_buffer(32 * n)
    got = 0
    while got < n:
        m = sys_(208, ctx, 1, n - got, ctypes.byref(events, 32 * got), None)
        got += m
    res = [struct.unpack_from('=QQqq', events, 32 * i)[2] for i in range(n)]
    sys_(207, ctx)
    assert res == [REC] * n, res
    return n


work = Path(tempfile.mkdtemp(prefix='efs-k191-serial-'))
env = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'serial', [1, 2, 3], env)
bad = []
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    m = k.Mount(c, 1, 'a', env=env)
    print('kernel', os.uname().release, flush=True)
    for case in ('own-fd', 'shared-fd', 'o-direct', 'aio', 'control-one-file-per-thread'):
        names = ['%s-%d' % (case, i) for i in range(THREADS if case.startswith('control') else 1)]
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        if case in ('o-direct', 'aio'):
            flags |= os.O_DIRECT
        if case.startswith('control'):
            fds = [os.open(m.path / n, flags, 0o644) for n in names]
        elif case in ('shared-fd', 'aio'):
            fds = [os.open(m.path / names[0], flags, 0o644)] * THREADS
        else:
            fds = [os.open(m.path / names[0], flags, 0o644) for _ in range(THREADS)]
        want = REC * (aio(fds[0]) if case == 'aio' else (threads(fds) or THREADS * EACH))
        inos = {os.fstat(fd).st_ino for fd in fds}
        for fd in set(fds):
            os.close(fd)
        size = sum((m.path / n).stat().st_size for n in names)
        seen = [(int(i), int(n), int(a)) for i, n, a in re.findall(r'probe-in ino=(\d+) n=(\d+) append=(\d)', m.text())
                if int(i) in inos]
        most = max((n for _, n, _ in seen), default=0)
        print('%-28s requests=%d append-flagged=%d most-at-once=%d size=%d want=%d'
              % (case, len(seen), sum(a for _, _, a in seen), most, size, want), flush=True)
        ok = size == want and seen and (most > 1 if case.startswith('control') else most == 1)
        if not ok:
            bad.append(case)
    m.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
print('append serialization probe:', 'FAIL ' + ' '.join(bad) if bad else
      'PASS (one file: one request at a time; one file per thread: overlap)')
sys.exit(1 if bad else 0)

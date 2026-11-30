#!/usr/bin/env python3
"""Evidence only (K191): one unanswered append abandon and the mount's identity window, on a real mount.

Run it in a throwaway tree (git archive; it refuses a checkout): it patches efs_client_rpc_append_abandon to log
every send and to drop it (EFS_ERR_NET, nothing sent) while a file exists, builds the client fault build with that,
and starts three members and one mount of it over loopback TCP. A give-up is made on a healthy cluster by the fault
build's lost reservation answer (EFS_FAULT_APPEND_LOSE_EVERY=1 for the first 41 grants): the member granted, the
write() returns EIO and the mount abandons the reservation.

healthy: 40 such writes (more than the window of 16) with nothing dropped: each abandon takes one send, none is left
         owed, and creates go on.
held:    one with the sends dropped; creates until one no longer returns (the window), then each call below once, at
         the same time, each in a directory of its own: its errno and time are printed, none may take longer than its
         30 s. queue: three creates of one directory beside them, each ending within 30 s of the one before.
released: the same calls on other files while still pinned, the drop removed 0.3 s in: all must succeed, no remount.
readback: a second mount of the fault build: a record, then a write() whose answer and abandon are lost (EIO), then a
         second thread appends: the mount's file hold keeps it (a line the script adds says so) and it still waits 2 s
         later; the drop removed, it succeeds, and a mount of the plain efs-fuse of this tree reads the first record and
         the second with nothing between them.

usage (after make efs-fuse efs-mgmt efsd tests/faults/efsd): python3 scripts/evidence/k171/window_probe.py
"""
import errno, fcntl, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
if (root / '.git').exists():
    sys.exit('refusing to patch a checkout: run it in a git archive tree')
src = root / 'src/client/inode_rpc.c'
text = src.read_text()
if 'probe-abandon' not in text:
    old = '    return append_flagged(export_id, ino, len, EFS_APPEND_ABANDON, q, retired);\n'
    assert text.count(old) == 1
    text = text.replace(old, '''    const char *drop = getenv("EFS_PROBE_DROP");
    int rc = drop && access(drop, F_OK) == 0 ? EFS_ERR_NET
             : append_flagged(export_id, ino, len, EFS_APPEND_ABANDON, q, retired);
    fprintf(stderr, "probe-abandon seq=%llu rc=%d\\n", (unsigned long long)q->id.seq, rc);
    return rc;
''')
    src.write_text(text)
held_src = root / 'src/client/efs_fuse/append.c'
text = held_src.read_text()
if 'probe-held' not in text: # a write the file hold keeps back says so, in the daemon
    old = '    while (rc == EFS_OK && append_owed_locked(ino, 1))\n'
    assert text.count(old) == 1
    held_src.write_text(text.replace(old, '''    if (append_owed_locked(ino, 1))
        fprintf(stderr, "probe-held ino=%llu\\n", (unsigned long long)ino);
''' + old))
FAULTY = 'tests/faults/symlink-replay-client'
subprocess.run(['make', '-j16', FAULTY], cwd=root, check=True, stdout=subprocess.DEVNULL)

sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402

work = Path(tempfile.mkdtemp(prefix='efs-k191-window-'))
drop = work / 'drop'
env = dict({n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}, EFS_TRANSPORT='tcp')
mount_env = dict(env, EFS_PROBE_DROP=str(drop), EFS_FAULT_APPEND_LOSE_EVERY='1', EFS_FAULT_APPEND_LOSE_MAX='41')
fds = []
bad = []


def call(fn):
    t = time.monotonic()
    try:
        fn()
        got = 'ok'
    except OSError as e:
        got = errno.errorcode.get(e.errno, str(e.errno))
    return got, time.monotonic() - t


class Running(threading.Thread):
    def __init__(self, name, fn):
        super().__init__(daemon=True)
        self.name, self.fn, self.got = name, fn, None
        self.start()

    def run(self):
        self.got = call(self.fn)


def make(path, data=b'x'):
    with open(path, 'wb') as f:
        f.write(data)


def prepare(d, tag):
    """The calls of one batch, everything they need made now. Each call has a directory of its own: the kernel lets
    one create, unlink or rename of a directory in at a time, which would measure that queue instead (case queue)."""
    def p(name):
        sub = d / tag / name.split('.')[0]
        sub.mkdir(parents=True, exist_ok=True)
        return sub / name
    for n in ('unlink', 'rename', 'link', 'truncate', 'chmod', 'utime', 'setx', 'rmx', 'openw', 'openr'):
        make(p(n))
    os.setxattr(p('rmx'), 'user.k', b'v')
    os.mkdir(p('rmdir'))
    ap = os.open(p('append'), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    pw = os.open(p('pwrite'), os.O_WRONLY | os.O_CREAT, 0o644)
    cl = os.open(p('close'), os.O_WRONLY | os.O_CREAT, 0o644)
    os.write(cl, b'dirty')
    fl = os.open(p('flock'), os.O_RDWR | os.O_CREAT, 0o644)
    pl = os.open(p('fcntl'), os.O_RDWR | os.O_CREAT, 0o644)
    fds.extend((ap, pw, fl, pl))
    create, mkdir, symlink, listed = p('create'), p('mkdir'), p('symlink'), p('listdir').parent

    def written_and_synced():
        os.pwrite(pw, b'y' * 4096, 0)
        os.fsync(pw)
    paths = {n: p(n) for n in ('unlink', 'rename', 'renamed', 'link', 'linked', 'rmdir', 'truncate', 'chmod', 'utime',
                               'setx', 'rmx', 'openw', 'openr')}
    paths['linked'] = paths['link'].parent / 'linked'
    paths['renamed'] = paths['rename'].parent / 'renamed'
    q = paths
    return [
        ('create', lambda: os.close(os.open(create, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))),
        ('mkdir', lambda: os.mkdir(mkdir)),
        ('symlink', lambda: os.symlink('t', symlink)),
        ('link', lambda: os.link(q['link'], q['linked'])),
        ('unlink', lambda: os.unlink(q['unlink'])),
        ('rmdir', lambda: os.rmdir(q['rmdir'])),
        ('rename', lambda: os.rename(q['rename'], q['renamed'])),
        ('truncate', lambda: os.truncate(q['truncate'], 100)),
        ('chmod', lambda: os.chmod(q['chmod'], 0o600)),
        ('utime', lambda: os.utime(q['utime'], (1, 1))),
        ('setxattr', lambda: os.setxattr(q['setx'], 'user.k', b'v')),
        ('removexattr', lambda: os.removexattr(q['rmx'], 'user.k')),
        ('open(O_WRONLY)', lambda: os.close(os.open(q['openw'], os.O_WRONLY))),
        ('open(O_RDONLY)', lambda: os.close(os.open(q['openr'], os.O_RDONLY))),
        ('write(O_APPEND)', lambda: os.write(ap, b'a' * 4096)),
        ('pwrite+fsync', written_and_synced),
        ('close(written)', lambda: os.close(cl)),
        ('flock', lambda: fcntl.flock(fl, fcntl.LOCK_EX)),
        ('fcntl(F_SETLK)', lambda: fcntl.lockf(pl, fcntl.LOCK_EX | fcntl.LOCK_NB)),
        ('stat', lambda: os.stat(q['openr'])),
        ('listdir', lambda: os.listdir(listed)),
    ]


def batch(label, calls, release_after=None):
    running = [Running(n, f) for n, f in calls]
    if release_after is not None:
        time.sleep(release_after)
        drop.unlink()
    end = time.monotonic() + 120
    for t in running:
        t.join(max(0, end - time.monotonic()))
    for t in running:
        got = t.got or ('STILL RUNNING', 120.0)
        print('%-9s %-18s %-14s %7.2f s' % (label, t.name, got[0], got[1]), flush=True)
    return {t.name: (t.got or ('STILL RUNNING', 120.0)) for t in running}


c = k.Cluster(work, 'window', [1, 2, 3], env)
ok = False
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    k.FUSE = k.root / FAULTY
    m = k.Mount(c, 1, 'a', env=mount_env)
    d = m.path
    print('kernel', os.uname().release, flush=True)
    lost = os.open(d / 'lost', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)

    def sends():
        return re.findall(r'probe-abandon seq=(\d+) rc=(-?\d+)', m.text())

    results = [call(lambda: os.write(lost, b'z' * 4096))[0] for _ in range(40)]
    s = sends()
    owed = len(re.findall(r'append-abandon-(?:owed|answered)', m.text()))
    made = [call(lambda i=i: make(d / ('after-%d' % i)))[0] for i in range(20)]
    size = os.stat(d / 'lost').st_size
    print('healthy: 40 given-up appends: write() %s; %d abandon sends for %d identities, results %s; owed lines %d; '
          '20 creates after: %s; file size %d' % (sorted(set(results)), len(s), len({q for q, _ in s}),
                                                  sorted({r for _, r in s}), owed, sorted(set(made)), size),
          flush=True)
    if not (len(s) == 40 and len({q for q, _ in s}) == 40 and {r for _, r in s} == {'0'} and owed == 0
            and set(made) == {'ok'} and results == ['EIO'] * 40 and size == 0):
        bad.append('healthy')

    first, second = prepare(d, 'held'), prepare(d, 'released')
    (d / 'fill').mkdir()
    (d / 'queue').mkdir()
    drop.touch()
    got = call(lambda: os.write(lost, b'z' * 4096))
    print('held: the write() whose abandon is dropped: %s after %.2f s' % got, flush=True)
    n = 0
    while True:
        t = Running('create-%d' % n, lambda n=n: os.close(os.open(d / 'fill' / str(n), os.O_WRONLY | os.O_CREAT, 0o644)))
        t.join(3)
        if t.is_alive() or t.got[0] != 'ok' or n > 40:
            break
        n += 1
    print('held: %d creates returned, the next did not within 3 s' % n, flush=True)
    # Three creates of one directory, at once: the kernel hands them to the mount one after another.
    queue = [Running('queued-%d' % i, lambda i=i: os.close(os.open(d / 'queue' / str(i), os.O_WRONLY | os.O_CREAT, 0o644)))
             for i in range(3)]
    held = batch('held', first)
    for x in [t] + queue:
        x.join(120)
        print('held      %-18s %-14s %7.2f s' % ((x.name,) + (x.got or ('STILL RUNNING', 120.0))), flush=True)
    ends = sorted((x.got or ('', 999.0))[1] for x in queue)
    if any(v[1] > 31.5 for v in held.values()) or t.is_alive() or not n or n > 40 \
            or any(e > 30 * (i + 1) + 5 for i, e in enumerate(ends)):
        bad.append('held')
    resent = len(sends()) - 40
    print('held: %d abandon sends so far for the owed identity; %s' % (
        resent, (re.findall(r'append-abandon-owed .*', m.text()) or ['no owed line'])[-1]), flush=True)
    released = batch('released', second, release_after=0.3)
    if any(v[0] != 'ok' for v in released.values()):
        bad.append('released')
    print('released: %s' % (re.findall(r'append-abandon-answered .*', m.text()) or ['no answered line']), flush=True)
    if resent < 2 or not re.findall(r'append-abandon-answered ', m.text()) or m.p.poll() is not None:
        bad.append('retried')
    print('after: size of the file of the failed writes %d' % os.stat(d / 'lost').st_size, flush=True)
    for fd in fds + [lost]:
        os.close(fd)
    m.close()
    for line in sorted(set(re.sub(r'\d+', 'N', x) for x in re.findall(r'opid-admission: .*', m.text()))):
        print('log:', line)

    a = k.Mount(c, 1, 'r', env=dict(mount_env, EFS_FAULT_APPEND_LOSE_EVERY='2', EFS_FAULT_APPEND_LOSE_MAX='1'))
    first_rec, lost_rec, second_rec = b'1' * 131072, b'x' * 131072, b'2' * 131072
    ap = [os.open(a.path / 'readback', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644) for _ in range(2)]
    assert os.write(ap[0], first_rec) == len(first_rec)
    os.fsync(ap[0])
    drop.touch()
    got = call(lambda: os.write(ap[0], lost_rec))
    out = []
    t = Running('second appender', lambda: out.append(os.write(ap[1], second_rec)))
    t.join(2)
    waited = t.is_alive()
    # held by the mount's own file hold, not queued in the kernel behind the first write (that one has returned)
    held_in = 'probe-held ino=%d' % os.fstat(ap[1]).st_ino in a.text()
    drop.unlink()
    t.join(40)
    for fd in ap:
        os.close(fd)
    k.FUSE = k.root / 'efs-fuse'
    b = k.Mount(c, 2, 'b', env=env)
    data = (b.path / 'readback').read_bytes()
    answered = re.findall(r'append-abandon-answered .*', a.text())
    print('readback: lost write() %s; second appender held in the daemon: %s; waiting after 2 s: %s, then %s %.2f s, %s bytes; another mount '
          'reads %d bytes, first+second: %s, NUL bytes: %d; %s'
          % (got[0], held_in, waited, t.got[0] if t.got else 'STILL RUNNING', t.got[1] if t.got else 0, out, len(data),
             data == first_rec + second_rec, data.count(0), answered or 'no answered line'), flush=True)
    if not (got[0] == 'EIO' and held_in and waited and t.got and t.got[0] == 'ok' and out == [len(second_rec)]
            and data == first_rec + second_rec and answered):
        bad.append('readback')
    b.close()
    a.close()
    ok = not bad
finally:
    c.stop_all()
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('fixture kept:', work)
print('identity window probe:', 'FAIL ' + ' '.join(bad) if bad else 'PASS')
sys.exit(1 if bad else 0)

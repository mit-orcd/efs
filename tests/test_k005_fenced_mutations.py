#!/usr/bin/env python3
"""K005 mounted cell: every session-owned mutating syscall of a mount whose session an operator fenced is refused.

POSIX terms. Three loopback members (tests/k33_daemons.py), mount A. Before each fence the mount opens descriptors and lstat()s every
name it will use, so the kernel's cached entries let each mutation reach the mount's RPC. `efs-mgmt raft-session fence <uuid>`
fences A's session (as tests/test_k431_fenced_stop.py). Each syscall below runs on its own fenced mount (the first refusal latches a mount) and must fail with EIO (the client
maps EFS_ERR_FENCED and EFS_ERR_UNREGISTERED to EIO, src/client/efs_fuse/namespace.c efs_rc_to_errno): create, mkdir, mknod,
symlink, link, unlink, rmdir, rename, chmod, chown, utimensat, truncate, ftruncate, posix_fallocate, setxattr, removexattr,
pwrite+fsync, flock, fcntl lock (F_SETLK). A call that returns 0 is a finding (the server accepted a fenced epoch); another errno
is recorded and fails the cell. Then a NEW mount C (new session) lists and reads the tree: it must equal what mount B saw before
the fence (no name made, none removed or renamed, same mode, owner, size, link count, bytes, xattrs). `--no-fence` is the control (every syscall returns 0). `--only name,name` limits
the syscalls.
write() and pwrite() are recorded apart from fsync() (REC lines): a fenced mount refuses at write() (EIO); fsync() then has nothing
pending and returns 0; close() of every fenced descriptor returns 0 (asserted), since no deferred write error is left.
After each refused call (K446, D92) the other mount overwrites a range and syncs, and read() on a descriptor opened before the fence
(cached, and O_DIRECT) must return EIO: the refused call must have told the mount it is fenced. `healthy-recover`: a healthy mount B recovers
the fenced mount's file (chmod, open, read succeed) and B itself must not latch. Locks: after `flock-held` / `setlk-held` fence the mount
that holds a lock, the other mount's blocking lock on that file is granted and the delay since the fence is printed.
UNREGISTERED is not driven by a syscall here: a mount that gets it drops its session cache, re-establishes and resends
(src/client/inode_rpc.c:1660-1675). It is covered below the mount, by units that put an unregistered epoch into the apply
entry point: create (tests/test_namespace_session.c:41), append reserve/complete/catch-up (tests/test_append_transaction.c),
publication admit/publish (tests/test_publication_session.c), locks and lock waits (tests/test_lock.c), truncate
(tests/test_meta_apply.c, efs_meta_apply_truncate_checked), the opid probe of namespace transactions (tests/test_txn.c,
tests/test_meta_apply.c), setxattr/removexattr at the host dispatch (tests/test_u4_xattr_receipt.c:82), the client's one re-admission (tests/test_mount_identity_rpc.py) and the session executors (tests/test_session_owned_capture.c, tests/test_session.c). No unit puts an
UNREGISTERED epoch into setattr (chmod/chown), utimens, or unlink/rmdir/rename/link by name: none found
by search. scripts/evidence/k05/k05_session_fence_gate.sh and tests/test_k05_mount_gate.py cover FENCED only.
NOTRUN (77) without FUSE or as root."""
import mmap, threading, errno, fcntl, hashlib, os, re, shutil, stat, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ONLY = sys.argv[sys.argv.index('--only') + 1].split(',') if '--only' in sys.argv else None
CASES = ('create', 'mkdir', 'mknod', 'symlink', 'link', 'unlink', 'rmdir', 'rename', 'chmod', 'chown', 'utimensat', 'truncate',
         'ftruncate', 'posix_fallocate', 'setxattr', 'removexattr', 'pwrite+fsync', 'flock', 'fcntl-setlk', 'append', 'flock-held', 'setlk-held', 'chmod-dir', 'healthy-recover')
MISSING = ('mk', 'mkn', 'sl', 'hl', 'cr', 'ren2')   # names that must not exist afterwards
NOFENCE = '--no-fence' in sys.argv   # control: nothing is fenced, every syscall must return 0
CLOSE_WANT = 'ok'   # recorded on fcstor005 at 8bbecf97a: write() is refused at the call, so no deferred error is left for close()
WANT = 'ok' if NOFENCE else 'EIO'
bad = []


def code(fn, *a):
    try:
        r = fn(*a)
        return 'ok'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def fd_of(fds, n):
    return dict(fds)[n]


def snap(root):
    out = {}
    for p in sorted(root.rglob('*')):
        rel = str(p.relative_to(root))
        try:
            st = os.lstat(p)
        except OSError as e:
            out[rel] = ('lstat', e.errno)
            continue
        item = [stat.S_IFMT(st.st_mode), st.st_mode & 0o7777, st.st_uid, st.st_size, st.st_nlink]
        if stat.S_ISREG(st.st_mode):
            item.append(hashlib.md5(p.read_bytes()).hexdigest())
            item.append(sorted(os.listxattr(p)))
            item.append(int(st.st_mtime))
        elif stat.S_ISLNK(st.st_mode):
            item.append(os.readlink(p))
        out[rel] = tuple(item)
    return out


def main():
    if os.getuid() == 0 or not k.fuse_ok():
        print('NOTRUN: needs FUSE as non-root')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k005-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    fds = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_members((1, 2, 3), 3, timeout=120)
        me = os.getuid()
        for n_case, name in enumerate(CASES):
            if ONLY and name not in ONLY:
                continue
            # one mount, one syscall: the first refusal latches a mount's session as fenced, so a later syscall of the
            # same mount may be refused by the client and never reach the server entry point under test
            a = k.Mount(c, 1 + n_case % 3, f'a{n_case}')
            a.wait_log(r'session uuid=[0-9a-f]{32}')
            uuid = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
            d = a.path / f'd{n_case}'
            d.mkdir()
            for n in ('w', 'unl', 'ren', 'src', 'attr', 'xa', 'tr', 'ft', 'lk', 'fa', 'own', 'tim', 'ap', 'l2', 'ro'):
                (d / n).write_bytes(os.urandom(16384))
            (d / 'rm').mkdir()
            os.setxattr(d / 'xa', 'user.k', b'1')
            os.sync()
            fds = [(n, os.open(d / n, os.O_RDWR)) for n in ('w', 'ft', 'lk', 'fa', 'ap', 'l2')] + [('ro', os.open(d / 'ro', os.O_RDONLY)), ('rd', os.open(d / 'ro', os.O_RDONLY | os.O_DIRECT))]
            if name == 'flock-held':   # a lock this mount holds before the fence
                fcntl.flock(fd_of(fds, 'lk'), fcntl.LOCK_EX)
            if name == 'setlk-held':
                fcntl.lockf(fd_of(fds, 'lk'), fcntl.LOCK_EX)
            fd = dict(fds)
            fd['ap'] = os.open(d / 'ap', os.O_WRONLY | os.O_APPEND)
            fds.append(('ap2', fd['ap']))
            for n in MISSING:   # negative lookups before the fence
                code(os.lstat, d / n)
            old = os.pread(fd['ro'], 4096, 0)   # the cached copy a later read could return
            if name == 'healthy-recover':   # unflushed bytes of this mount, then the fence: a healthy peer must recover the file
                os.pwrite(fd['w'], b'Q' * 4096, 0)
            before = snap(d)
            assert len(before) > 12, before
            if not NOFENCE:
                rc = subprocess.run([str(k.MGMT), 'raft-session', c.ep(1), 'fence', uuid], capture_output=True, text=True, timeout=120, **k.NO_COPY)
                assert rc.returncode == 0, rc.stdout + rc.stderr
            t_fence = time.monotonic()

            def write_then_fsync(f, off):   # write() and fsync() recorded apart; the case fails if neither is refused
                w = code(lambda: os.pwrite(f, b'Z' * 4096, off) if off is not None else os.write(f, b'A' * 4096))
                y = code(os.fsync, f)
                print(f'REC {name}: write {w}, fsync {y}', flush=True)
                if w == y == 'ok':
                    return
                raise OSError(errno.EIO if 'EIO' in (w, y) else getattr(errno, w if w != 'ok' else y), 'refused')

            fn = {
                'create': lambda: os.close(os.open(d / 'cr', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)),
                'mkdir': lambda: os.mkdir(d / 'mk'),
                'mknod': lambda: os.mknod(d / 'mkn', stat.S_IFREG | 0o644),
                'symlink': lambda: os.symlink('x', d / 'sl'),
                'link': lambda: os.link(d / 'src', d / 'hl'),
                'unlink': lambda: os.unlink(d / 'unl'),
                'rmdir': lambda: os.rmdir(d / 'rm'),
                'rename': lambda: os.rename(d / 'ren', d / 'ren2'),
                'chmod': lambda: os.chmod(d / 'attr', 0o600),
                'chown': lambda: os.chown(d / 'own', me, os.getgid()),
                'utimensat': lambda: os.utime(d / 'tim', (1, 1)),
                'truncate': lambda: os.truncate(d / 'tr', 100),
                'ftruncate': lambda: os.ftruncate(fd['ft'], 100),
                'posix_fallocate': lambda: os.posix_fallocate(fd['fa'], 0, 1 << 20),
                'setxattr': lambda: os.setxattr(d / 'xa', 'user.k2', b'2'),
                'removexattr': lambda: os.removexattr(d / 'xa', 'user.k'),
                'pwrite+fsync': lambda: write_then_fsync(fd['w'], 0),
                'flock': lambda: fcntl.flock(fd['lk'], fcntl.LOCK_EX | fcntl.LOCK_NB),
                'fcntl-setlk': lambda: fcntl.lockf(fd['lk'], fcntl.LOCK_EX | fcntl.LOCK_NB),
                'append': lambda: write_then_fsync(fd['ap'], None),
                'chmod-dir': lambda: os.chmod(d / 'rm', 0o700),   # a directory: no delegation barrier on this path
                'healthy-recover': lambda: None,
                'flock-held': lambda: fcntl.flock(fd['l2'], fcntl.LOCK_EX | fcntl.LOCK_NB),
                'setlk-held': lambda: fcntl.lockf(fd['l2'], fcntl.LOCK_EX | fcntl.LOCK_NB),
            }[name]
            got = code(fn)
            print(f'REC {name}: {got}; client latched fenced: {bool(re.search(r"session [0-9a-f]+ epoch [0-9]+ fenced", a.text()))}', flush=True)
            want = 'ok' if NOFENCE or name == 'healthy-recover' else WANT
            if got != want :
                bad.append(f'{name}: returned {got}, want {want} (ok = the fenced epoch was accepted)')
                print('FAIL', bad[-1], flush=True)
            cm = k.Mount(c, 1 + (n_case + 1) % 3, f'c{n_case}')   # a new session, on another member
            after = snap(cm.path / f'd{n_case}')
            for key in [] if NOFENCE or name == 'healthy-recover' else sorted(set(before) | set(after)):
                if before.get(key) != after.get(key):
                    bad.append(f'{name}: new mount sees {key}: before {before.get(key)}, after {after.get(key)}')
                    print('FAIL', bad[-1], flush=True)
            if not NOFENCE and not name.endswith('-held') and name != 'healthy-recover':
                # K5/D92 (Dec 8): once the mount knows it is fenced, read() returns EIO, also on a descriptor opened before the fence.
                # The other mount overwrites the range and syncs; the fenced mount must not serve its old bytes or the new ones.
                fo = os.open(cm.path / f'd{n_case}' / 'ro', os.O_WRONLY)
                os.pwrite(fo, b'N' * 4096, 0)
                os.fsync(fo)
                os.close(fo)
                def read_direct():
                    buf = mmap.mmap(-1, 4096)   # O_DIRECT needs an aligned buffer
                    os.preadv(fd['rd'], [buf], 0)
                    return buf[:4096]

                for variant, rd in (('cached', lambda: os.pread(fd['ro'], 4096, 0)), ('direct', read_direct)):
                    try:
                        data = rd()
                        res = 'bytes ' + ('OLD' if data == old else 'NEW' if data == b'N' * 4096 else 'other')
                    except OSError as e:
                        res = errno.errorcode.get(e.errno, str(e.errno))
                    print(f'REC {name} read {variant}: {res}', flush=True)
                    if res != 'EIO':   # K446: D92, the refused call of this kind must have told the mount it is fenced
                        bad.append(f'{name}: read() ({variant}) after the refused call returned {res}, want EIO (D92)')
                        print('FAIL', bad[-1], flush=True)
            if name == 'healthy-recover':   # B recovers fenced A's file: it succeeds, and B itself is not fenced (K446: latch only for the sender)
                rb = code(os.chmod, cm.path / f'd{n_case}' / 'w', 0o600)
                rd_ = code(lambda: os.close(os.open(cm.path / f'd{n_case}' / 'w', os.O_RDONLY)))
                rr = code(lambda: (lambda f: (os.pread(f, 4096, 0), os.close(f)))(os.open(cm.path / f'd{n_case}' / 'src', os.O_RDONLY)))
                lat = bool(re.search(r'session [0-9a-f]+ epoch [0-9]+ fenced', cm.text()))
                print(f'REC {name}: B chmod {rb}, open {rd_}, read {rr}; B latched fenced: {lat}', flush=True)
                if rb != 'ok' or rd_ != 'ok' or rr != 'ok' or lat:
                    bad.append(f'{name}: healthy mount B: chmod {rb}, open {rd_}, read {rr}, latched {lat}; want ok, ok, ok, False')
                    print('FAIL', bad[-1], flush=True)
            if name.endswith('-held') and not NOFENCE:   # the fenced mount's lock must be grantable from the other mount, and how soon
                lockfn = fcntl.flock if name == 'flock-held' else fcntl.lockf
                f2 = os.open(cm.path / f'd{n_case}' / 'lk', os.O_RDWR)
                res = {}
                th = threading.Thread(target=lambda: res.update(r=code(lockfn, f2, fcntl.LOCK_EX), t=time.monotonic() - t_fence))
                th.start()
                th.join(60)
                print(f'REC {name}: other mount granted {res.get("t", 0):.2f}s after the fence returned ({res.get("r", "not granted in 60 s")})', flush=True)
                if res.get('r') != 'ok':
                    bad.append(f'{name}: the other mount did not get the lock the fenced mount held: {res.get("r", "waiting after 60 s")}')
                    print('FAIL', bad[-1], flush=True)
                os.close(f2)
            for n, f in fds:   # close() of each fenced descriptor: recorded, and asserted below
                got_close = code(os.close, f)
                print(f'REC {name}: close({n}) {got_close}', flush=True)
                if CLOSE_WANT is not None and got_close != CLOSE_WANT:
                    bad.append(f'{name}: close({n}) returned {got_close}, want {CLOSE_WANT}')
                    print('FAIL', bad[-1], flush=True)
            fds.clear()
            cm.close()
            a.close()
    finally:
        for _, f in fds:
            try:
                os.close(f)
            except OSError:
                pass
        c.stop_all()
        shutil.rmtree(c.dir.resolve(), ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    print(f'FAIL: {len(bad)} checks' if bad else 'PASS')
    return 1 if bad else 0


sys.exit(main())

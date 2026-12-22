#!/usr/bin/env python3
"""K5-read-stale: a fenced mount that is cut off from the members must not serve old bytes (D92, K236 Dec 8 addendum).

POSIX terms. Three loopback members on 10.77.0.1 inside a user+network+mount namespace (`unshare -rnm`, no root; re-executed
like scripts/evidence/k05/partition_client.py --partition netns), mount B on member 2 beside them, mount A on member 1 inside a
child network namespace behind a veth pair (10.77.0.2). A creates a 16 KiB file, reads its first 4096 bytes (they are now cached),
and keeps two descriptors opened before the fence: `cached` (plain) and `direct` (O_DIRECT, the read reaches the mount). The
operator fences A's session (`efs-mgmt raft-session fence`), A's chmod() is refused (EIO: A now knows it is fenced), the link is cut
(`ip link set vh down`: every packet either way dropped, A's sockets stay open), B overwrites bytes 0-4095 and fsync()s. Then A's
read() of that range, both descriptors, at once after the cut and again 35 s later (past the D64 30 s no-progress budget): each
prints what it returned (EIO, bytes OLD, bytes NEW, or still waiting after 45 s). D92 says EIO; anything else fails the cell
(K5-read-stale). Measured on fcstor005: EIO after 16.00 s in every slot. `--no-fence` is the control (same cut, no fence, recorded
only): it shows whether that EIO comes from the fence or from the cut. The link is healed before A's descriptors are closed.
NOTRUN (77) without unshare/ip/FUSE, or as root."""
import errno, mmap, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

if os.environ.get('K005_IN_NETNS') != '1':   # become root of a fresh user, network and mount namespace
    if os.getuid() == 0 or not shutil.which('unshare') or not shutil.which('ip'):
        print('NOTRUN: needs a non-root user with unshare and ip')
        sys.exit(77)
    os.environ['K005_IN_NETNS'] = '1'
    os.execvp('unshare', ['unshare', '-rnm', sys.executable, *sys.argv])
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

HOST = '10.77.0.1'
SLOTS = (('at once', 0), ('35 s after the cut', 35))
WAIT_S = 45
CONTROL = '--no-fence' in sys.argv


def ip(*args, ns=None):
    subprocess.run((['nsenter', '-t', str(ns), '-n'] if ns else []) + ['ip', *args], check=True)


def attempt(fn):
    out = {}

    def run():
        try:
            out['r'] = fn()
        except OSError as e:
            out['e'] = errno.errorcode.get(e.errno, str(e.errno))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(WAIT_S)
    return out if not t.is_alive() else {'e': f'still waiting after {WAIT_S} s'}


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k005stale-', dir=os.environ.get('TMPDIR')))
    ip('link', 'set', 'lo', 'up')
    holder = subprocess.Popen(['unshare', '-n', 'sleep', 'infinity'])   # keeps A's network namespace alive
    ip('link', 'add', 'vh', 'type', 'veth', 'peer', 'name', 'vc')
    ip('link', 'set', 'vc', 'netns', str(holder.pid))
    ip('addr', 'add', f'{HOST}/24', 'dev', 'vh')
    ip('link', 'set', 'vh', 'up')
    ip('link', 'set', 'lo', 'up', ns=holder.pid)
    ip('addr', 'add', '10.77.0.2/24', 'dev', 'vc', ns=holder.pid)
    ip('link', 'set', 'vc', 'up', ns=holder.pid)
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env, hosts={1: HOST, 2: HOST, 3: HOST})
    fds, bad, cut = {}, [], False
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_members((1, 2, 3), 3, timeout=120)
        b = k.Mount(c, 2, 'b')
        wrapper = work / 'efs-fuse-in-ns'
        wrapper.write_text(f'#!/bin/sh\nexec nsenter -t {holder.pid} -n {k.FUSE} "$@"\n')
        wrapper.chmod(0o700)
        real, k.FUSE = k.FUSE, wrapper
        try:
            a = k.Mount(c, 1, 'a')
        finally:
            k.FUSE = real
        a.wait_log(r'session uuid=[0-9a-f]{32}')
        uuid = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
        f = a.path / 'ro'
        f.write_bytes(os.urandom(16384))
        os.sync()
        fds = {'cached': os.open(f, os.O_RDONLY), 'direct': os.open(f, os.O_RDONLY | os.O_DIRECT)}
        old = os.pread(fds['cached'], 4096, 0)
        if not CONTROL:
            rc = subprocess.run([str(k.MGMT), 'raft-session', c.ep(2), 'fence', uuid], capture_output=True, text=True, timeout=120, **k.NO_COPY)
            assert rc.returncode == 0, rc.stdout + rc.stderr
            try:
                os.chmod(f, 0o600)
                bad.append('chmod on the fenced mount returned 0')
            except OSError as e:
                print('REC chmod after the fence:', errno.errorcode.get(e.errno), flush=True)
            print('REC client latch (mount log "fenced"):', bool(re.search(r'session [0-9a-f]+ epoch \d+ fenced', a.text())), flush=True)
        ip('link', 'set', 'vh', 'down')
        cut, t_cut = True, time.monotonic()
        fo = os.open(b.path / 'ro', os.O_WRONLY)
        os.pwrite(fo, b'N' * 4096, 0)
        os.fsync(fo)
        os.close(fo)

        def direct():
            buf = mmap.mmap(-1, 4096)   # O_DIRECT needs an aligned buffer
            os.preadv(fds['direct'], [buf], 0)
            return buf[:4096]
        for slot, after in SLOTS:
            time.sleep(max(0, t_cut + after - time.monotonic()))   # a measurement point, not a wait for a race
            for variant, rd in (('cached', lambda: os.pread(fds['cached'], 4096, 0)), ('direct', direct)):
                t0 = time.monotonic()
                got = attempt(rd)
                what = got['e'] if 'e' in got else 'bytes ' + ('OLD' if got['r'] == old else 'NEW' if got['r'] == b'N' * 4096 else 'other')
                print(f'REC read {variant}, {slot}: {what} ({time.monotonic() - t0:.2f}s)', flush=True)
                if what != 'EIO' and not CONTROL:
                    bad.append(f'K5-read-stale ({variant}, {slot}): want EIO (D92), got {what}')
    finally:
        if cut:
            ip('link', 'set', 'vh', 'up')   # heal before A's descriptors are closed
        for fd in fds.values():
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            c.stop_all()
        finally:
            holder.kill()
            shutil.rmtree(c.dir.resolve(), ignore_errors=True)
            shutil.rmtree(work, ignore_errors=True)
    for m in bad:
        print('FAIL', m)
    print(f'FAIL: {len(bad)} checks' if bad else 'PASS')
    return 1 if bad else 0


sys.exit(main())

#!/usr/bin/env python3
"""K432 and K425 mounted cells: the safe-stop control socket of efs-fuse.

K432 (default, or `k432`): efs-fuse binds $TMPDIR/efs-control-<16 hex>.sock (34 bytes after TMPDIR), and sun_path holds
107 bytes, so TMPDIR may be 73 bytes. A mount with a 73-byte TMPDIR must come up (bind(2) succeeds). A mount with a
74-byte TMPDIR cannot bind; efs-fuse must exit non-zero, mount nothing, and say the path, its length and the limit
(not only "cannot establish safe-stop control channel").
K425 (`k425 [rounds]`): a loop of mount, `fusermount3 -u` returning 0, and a mount of the same mount point at once, while
the previous efs-fuse may still be exiting. Every mount must come up; the number of failures is printed.
Exits strict: any failure is 1; NOTRUN is 77."""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

LIMIT = 107  # sun_path 108 with its NUL
SUFFIX = len('/efs-control-') + 16 + len('.sock')


def start(c, path, env):
    return subprocess.Popen([str(k.FUSE), c.ep(1), str(path), '-f', '-ofsname=none,subtype=efs-fuse'],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, **k.NO_COPY)


def up(p, path, secs=30):
    end = time.time() + secs * k.SLOW
    while time.time() < end and not os.path.ismount(path) and p.poll() is None:
        time.sleep(0.05)
    return os.path.ismount(path)


def unmount(p, path):
    assert subprocess.run([k.tool('fusermount3'), '-u', str(path)], **k.NO_COPY).returncode == 0
    try:
        p.wait(timeout=30 * k.SLOW)
    except subprocess.TimeoutExpired:
        p.kill(); p.wait()
    return p.stdout.read().decode(errors='replace')


def cell_k432(c, work, env):
    bad = []
    for length in (LIMIT - SUFFIX, LIMIT - SUFFIX + 1):
        base = str(work)
        if len(base) + 2 > length:
            print(f'NOTRUN: work dir {base} ({len(base)} bytes) is longer than the {length}-byte TMPDIR needed')
            return 77
        tmp = Path(base + '/' + 'd' * (length - len(base) - 1))
        tmp.mkdir()
        assert len(str(tmp)) == length
        mnt = c.mnt / f't{length}'
        mnt.mkdir(parents=True)
        p = start(c, mnt, dict(env, TMPDIR=str(tmp)))
        ok = up(p, mnt)
        if ok:
            out = unmount(p, mnt)
        else:
            if p.poll() is None:
                p.kill()
            p.wait()
            out = p.stdout.read().decode(errors='replace')
        want_ok = length <= LIMIT - SUFFIX
        if ok != want_ok:
            bad.append(f'TMPDIR {length} bytes: mounted={ok}, want {want_ok}\n{out[-1500:]}')
        elif not ok:
            sock = f'{tmp}/efs-control-'
            n = length + SUFFIX
            if p.returncode == 0 or sock not in out or str(n) not in out or str(LIMIT) not in out:
                bad.append(f'TMPDIR {length} bytes: refusal must exit non-zero naming the path ({sock}...), its length '
                           f'{n} and the limit {LIMIT}; got rc {p.returncode}:\n{out[-1500:]}')
        print(f'TMPDIR {length} bytes (socket path {length + SUFFIX}): mounted={ok}', flush=True)
    return bad


def cell_k425(c, rounds, env):
    mnt = c.mnt / 'loop'
    mnt.mkdir(parents=True)
    fails, olds = [], []
    p = start(c, mnt, env)
    assert up(p, mnt), p.stdout.read()
    data = os.urandom(1 << 20)           # written and closed through the first mount, read back through each next one
    with open(mnt / 'data', 'wb') as f:
        f.write(data)
    for i in range(rounds):
        assert subprocess.run([k.tool('fusermount3'), '-u', str(mnt)], **k.NO_COPY).returncode == 0
        olds.append(p)                      # not waited for: the next mount follows umount at once
        t_new = time.time()
        p = start(c, mnt, env)
        if not up(p, mnt):
            if p.poll() is None:
                p.kill()
            p.wait()
            old = olds[-1]
            old_alive = old.poll() is None
            old.wait()
            fails.append(f'round {i}: new mount started at {t_new:.3f}, rc {p.returncode}, old pid {old.pid} '
                         f'{"still running" if old_alive else "already exited"} when the new mount gave up '
                         f'(old exited by {time.time():.3f}); new: {p.stdout.read().decode(errors="replace")[-300:]} '
                         f'old: {old.stdout.read().decode(errors="replace")[-300:]}')
            p = None
            for o in olds:
                o.wait()
            p = start(c, mnt, env)          # a clean start for the next round
            assert up(p, mnt)
        elif (mnt / 'data').read_bytes() != data:
            fails.append(f'DATA round {i}: bytes read back through the new mount differ')
    unmount(p, mnt)
    for o in olds:
        o.wait(timeout=30 * k.SLOW)
    print(f'K425: {len(fails)} failures in {rounds} umount-then-mount rounds (mounts and data read-back)')
    return fails


def main(args):
    if os.getuid() == 0 or not k.fuse_ok():
        print('NOTRUN: needs FUSE as non-root')
        return 77
    which = args[0] if args else 'k432'
    work = Path(tempfile.mkdtemp(prefix='k432-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    bad = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='256M')
        c.wait_members((1, 2, 3), 3, timeout=120)
        if which == 'k432':
            bad = cell_k432(c, work, env)
        else:
            bad = cell_k425(c, int(args[1]) if len(args) > 1 else 50, env)
    finally:
        c.stop_all()
    if bad == 77:
        return 77
    for b in bad:
        print('FAIL', b)
    if not bad:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

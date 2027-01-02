#!/usr/bin/env python3
"""K429: how often a mount retries a flush when every PUT admission is refused for good.

usage: k429_rate.py TREE WINDOW_S
TREE is a built source tree with its k429_refuse.<sha>.patch applied (`make efs-fuse efs-mgmt tests/faults/efsd`). Needs FUSE,
EFS_STORE_ROOT, TMPDIR and, on a fcstor host, EFS_MOUNT_ROOT. Three members, one mount with a 4 MiB flush limit; one
writer writes 1 MiB at a time until refused, then fsync() and holds the fd for WINDOW_S. The patched client appends one
byte to <flag>.count per refused admission. Exit 77 (NOTRUN) when no admission was refused in the window or the writer
did not get more than the limit accepted."""
import errno, os, subprocess, sys, tempfile, time
from pathlib import Path

tree, window = Path(sys.argv[1]).resolve(), float(sys.argv[2])
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

LIMIT, MIB = 4 << 20, 1 << 20


def call(name, fn):
    t = time.monotonic()
    try:
        out, err = fn(), 'ok'
    except OSError as e:
        out, err = None, errno.errorcode[e.errno]
    print(f'K429 {name} -> {err if out is None else out} {time.monotonic() - t:.3f}s', flush=True)
    return out, err


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k429-', dir=os.environ['TMPDIR']))
    flag = work / 'refuse'
    count = Path(f'{flag}.count')
    refused = lambda: count.stat().st_size if count.exists() else 0
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'mnt', env=dict(env, EFS_K429_REFUSE=str(flag), EFS_DCACHE_BYTES=str(LIMIT)))
        flag.touch()
        fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        accepted, data = 0, os.urandom(MIB)
        for _ in range(64):
            n, err = call('write(1 MiB)', lambda: os.write(fd, data))
            if err != 'ok':
                break
            accepted += n
        print(f'K429 accepted={accepted} limit={LIMIT}', flush=True)
        call('fsync', lambda: os.fsync(fd) or 'ok')
        before, t0 = refused(), time.monotonic()
        time.sleep(window)
        after, dt = refused(), time.monotonic() - t0
        print(f'K429 refused before_window={before} in_window={after - before} window_s={dt:.3f} '
              f'per_s={(after - before) / dt:.1f}', flush=True)
        call('write after window', lambda: os.write(fd, data))
        call('close', lambda: os.close(fd) or 'ok')
        for extra in ([], ['--force-discard']):
            t = time.monotonic()
            r = subprocess.run([str(k.FUSE), '--stop', str(m.path), *extra], capture_output=True, text=True,
                               timeout=700)
            print(f'K429 --stop {" ".join(extra)} rc={r.returncode} {time.monotonic() - t:.1f}s '
                  f'{(r.stdout + r.stderr).strip()[-300:]}', flush=True)
            if not r.returncode:
                break
        m.p.wait(timeout=120)
        print(f'K429 efs-fuse exit={m.p.returncode} mounted={m.mounted()} mount log {m.logp}', flush=True)
        for line in m.text().splitlines():
            if 'stop-refused' in line or 'UNMOUNT DATA LOSS' in line:
                print(f'K429 log: {line[-300:]}', flush=True)
        if after == before or accepted <= LIMIT:
            print('K429 NOTRUN: no admission refused in the window, or not more than the limit unsaved')
            return 77
        assert not m.mounted(), 'still mounted'
        return 0
    finally:
        c.stop_all()


sys.exit(main())

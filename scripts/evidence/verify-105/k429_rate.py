#!/usr/bin/env python3
"""K429: how often a mount retries a flush when every PUT admission is refused for good.

usage: k429_rate.py TREE WINDOW_S
TREE is a built source tree with its k429_refuse.<sha>.patch applied (`make efs-fuse efs-mgmt tests/faults/efsd`). Needs
FUSE, EFS_STORE_ROOT, TMPDIR and, on a fcstor host, EFS_MOUNT_ROOT. Three members with both metadata leaders placed on
member 3, one mount on member 1 with a 4 MiB flush limit. One file is written and fsync()ed without error, then the
refusal starts: one writer writes 1 MiB at a time until refused, fsync()s and holds the fd for WINDOW_S, then close()s.
The refusal is lifted, the mount stopped and the accepted bytes read back through a new mount. The patched client prints
its count of refused admissions once a second. Exit 77 (NOTRUN) when no admission was refused at all, the window holds fewer than two counts, or the
writer did not get more than the limit accepted. A window count of 0 after refusals is a result."""
import errno, os, re, subprocess, sys, tempfile, time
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
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        print(f'K429 leaders before={c.leader_placement(1)} mount_member={c.node_id(1)}', flush=True)
        menv = dict(env, EFS_K429_REFUSE=str(flag), EFS_DCACHE_BYTES=str(LIMIT))
        m = k.Mount(c, 1, 'mnt', env=menv)
        good = os.open(m.path / 'good', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.write(good, os.urandom(MIB)) == MIB
        os.fsync(good)
        os.close(good)
        assert 'k429-count' not in m.text()
        flag.touch()
        fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        accepted, data, kept = 0, os.urandom(MIB), []
        for _ in range(64):
            n, err = call('write(1 MiB)', lambda: os.write(fd, data))
            if err != 'ok':
                break
            accepted += n
            kept.append(data[:n])
        print(f'K429 accepted={accepted} limit={LIMIT}', flush=True)
        call('fsync', lambda: os.fsync(fd) or 'ok')
        counts = lambda: [(float(t), int(n), int(ch)) for t, n, ch in
                          re.findall(r'k429-count t=([\d.]+) total=(\d+) chunks=(\d+)', m.text())]
        time.sleep(1.1)   # one print after fsync() returned
        print(f'K429 refused by the end of fsync: {counts()[-1][1] if counts() else 0}', flush=True)
        t0 = time.monotonic()
        time.sleep(window)
        t1 = time.monotonic()
        inside = [x for x in counts() if t0 <= x[0] <= t1]
        got = inside[-1][1] - inside[0][1] if len(inside) > 1 else 0
        dt = inside[-1][0] - inside[0][0] if len(inside) > 1 else 0
        print(f'K429 window first_total={inside[0][1] if inside else None} in_window={got} span_s={dt:.3f} '
              f'per_s={got / dt if dt else 0:.1f} distinct_chunks={inside[-1][2] if inside else 0}', flush=True)
        print(f'K429 leaders after={c.leader_placement(1)}', flush=True)
        call('write after window', lambda: os.write(fd, data))
        call('close', lambda: os.close(fd) or 'ok')
        flag.unlink()
        lifted = len(m.text())
        time.sleep(5)
        print(f'K429 refusal lifted; last counts: {re.findall(r"k429-count.*", m.text()[lifted:])[-1:]}', flush=True)
        for extra in ([], ['--force-discard']):
            t = time.monotonic()
            r = subprocess.run(['bash', 'scripts/client.sh', 'stop', *extra, str(m.path)], cwd=tree, env=menv,
                               capture_output=True, text=True, timeout=700)
            print(f'K429 client.sh stop {" ".join(extra)} rc={r.returncode} {time.monotonic() - t:.1f}s '
                  f'{(r.stdout + r.stderr).strip()[-400:]}', flush=True)
            if not r.returncode:
                break
        m.p.wait(timeout=120)
        print(f'K429 efs-fuse exit={m.p.returncode} mounted={m.mounted()} mount log {m.logp}', flush=True)
        for line in m.text().splitlines():
            if 'stop-refused' in line or 'UNMOUNT DATA LOSS' in line or 'batch' in line.lower():
                print(f'K429 log: {line[-300:]}', flush=True)
        want = b''.join(kept)
        m2 = k.Mount(c, 1, 'mnt2', env=env)
        call('read back', lambda: (lambda got_: f'size={len(got_)} accepted={len(want)} prefix_equal={got_[:len(want)] == want}')(
            (m2.path / 'f').read_bytes()))
        total = counts()[-1][1] if counts() else 0
        print(f'K429 refused in all={total}', flush=True)
        if not total or len(inside) < 2 or accepted <= LIMIT:
            print('K429 NOTRUN: no admission refused, no count in the window, or not more than the limit unsaved')
            return 77
        assert not m.mounted(), 'still mounted'
        return 0
    finally:
        c.stop_all()


sys.exit(main())

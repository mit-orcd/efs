#!/usr/bin/env python3
"""K432 and K425 mounted cells: the safe-stop control socket of efs-fuse.

K432 (default, or `k432`): efs-fuse binds $TMPDIR/efs-control-<16 hex>.sock (34 bytes after TMPDIR), and sun_path holds
107 bytes, so TMPDIR may be 73 bytes. A mount with a 73-byte TMPDIR must come up (bind(2) succeeds). A mount with a
74-byte TMPDIR cannot bind; efs-fuse must exit non-zero, mount nothing, and say the path, its length and the limit
(not only "cannot establish safe-stop control channel").
K425 (`k425 [rounds]`): a loop of mount, `fusermount3 -u` returning 0, and a mount of the same mount point at once, while
the previous efs-fuse may still be exiting. Every mount must come up; the number of failures is printed.
K425 prints, per round, how long the new mount waited for the old process's control connection to close (the line
"previous efs-fuse ... ended after N ms") and the maximum.
`lazy`: after `fusermount3 -uz` with a file still open, a start on the same mount point is refused (non-zero, naming the
socket and the old pid, no takeover) and the old efs-fuse is left serving. `race [rounds]`: two starts on one mount point
after an unmount; exactly one mounts, the other refuses.
Exits strict: any failure is 1; NOTRUN is 77."""
import os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

LIMIT = 107  # sun_path 108 with its NUL
SUFFIX = len('/efs-control-') + 16 + len('.sock')


LOGS = []
PROCS = []


def start(c, path, env):
    log = tempfile.TemporaryFile()
    LOGS.append(log)
    p = subprocess.Popen([str(k.FUSE), c.ep(1), str(path), '-f', '-ofsname=none,subtype=efs-fuse'],
                         stdout=log, stderr=subprocess.STDOUT, env=env, **k.NO_COPY)
    p.log = log
    PROCS.append(p)
    return p


def out(p):
    p.log.flush()
    p.log.seek(0)
    return p.log.read().decode(errors='replace')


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
    return out(p)


def cleanup(mnt_root):
    """End every efs-fuse this run started and unmount what is left, also after a cell raised."""
    for p in PROCS:
        if p.poll() is None:
            p.kill()
            p.wait()
    for line in reversed(Path('/proc/self/mounts').read_text().splitlines()):   # stacked mounts: newest first
        path = line.split()[1]
        if path.startswith(os.path.realpath(mnt_root) + '/'):   # /proc lists resolved paths
            subprocess.run([k.tool('fusermount3'), '-u', '-z', path], **k.NO_COPY)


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
            text = unmount(p, mnt)
        else:
            if p.poll() is None:
                p.kill()
            p.wait()
            text = out(p)
        want_ok = length <= LIMIT - SUFFIX
        if ok != want_ok:
            bad.append(f'TMPDIR {length} bytes: mounted={ok}, want {want_ok}\n{text[-1500:]}')
        elif not ok:
            sock = f'{tmp}/efs-control-'
            n = length + SUFFIX
            if p.returncode == 0 or sock not in text or str(n) not in text or str(LIMIT) not in text:
                bad.append(f'TMPDIR {length} bytes: refusal must exit non-zero naming the path ({sock}...), its length '
                           f'{n} and the limit {LIMIT}; got rc {p.returncode}:\n{text[-1500:]}')
        print(f'TMPDIR {length} bytes (socket path {length + SUFFIX}): mounted={ok}', flush=True)
    return bad


def cell_k425(c, rounds, env):
    mnt = c.mnt / 'loop'
    mnt.mkdir(parents=True)
    fails, olds, waits = [], [], []
    p = start(c, mnt, env)
    assert up(p, mnt), out(p)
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
                         f'(old exited by {time.time():.3f}); new: {out(p)[-300:]} '
                         f'old: {out(old)[-300:]}')
            p = None
            for o in olds:
                o.wait()
            p = start(c, mnt, env)          # a clean start for the next round
            assert up(p, mnt)
        else:
            m = re.search(r'ended after (\d+) ms', out(p))
            waits.append(int(m.group(1)) if m else 0)   # 0: the old process had already gone
            if (mnt / 'data').read_bytes() != data:
                fails.append(f'DATA round {i}: bytes read back through the new mount differ')
    unmount(p, mnt)
    for o in olds:
        o.wait(timeout=30 * k.SLOW)
    print(f'K425: {len(fails)} failures in {rounds} umount-then-mount rounds (mounts and data read-back); '
          f'new mount waited for the old close in {sum(1 for w in waits if w)} rounds, max {max(waits or [0])} ms, '
          f'all waits (ms) {sorted(waits)[-10:]} (largest ten)')
    return fails


def cell_lazy(c, env):
    """A lazily unmounted efs-fuse keeps serving its open file: a start on the same mount point must refuse, naming
    the socket and the old pid, and leave the old process untouched."""
    mnt = c.mnt / 'lazy'
    mnt.mkdir(parents=True)
    old = start(c, mnt, env)
    assert up(old, mnt), out(old)
    held = open(mnt / 'held', 'wb')
    held.write(b'x' * 4096)
    held.flush()
    assert subprocess.run([k.tool('fusermount3'), '-uz', str(mnt)], **k.NO_COPY).returncode == 0
    bad = []
    t0 = time.time()
    new = start(c, mnt, env)
    try:
        new.wait(timeout=30 * k.SLOW)
    except subprocess.TimeoutExpired:
        new.kill()
        new.wait()
        bad.append('the start on a lazily unmounted mount point did not end')
    took = time.time() - t0
    text = out(new)
    if new.returncode in (0, None) or os.path.ismount(mnt):
        bad.append(f'start was not refused: rc {new.returncode}\n{text[-600:]}')
    if f'pid {old.pid} ' not in text or 'efs-control-' not in text or 'still serving' not in text:
        bad.append(f'refusal must name the socket and old pid {old.pid}:\n{text[-600:]}')
    if old.poll() is not None:
        bad.append(f'the old efs-fuse was disturbed: exited rc {old.returncode}')
    else:
        try:
            held.write(b'y' * 4096)         # the old process still serves its open file
            held.flush()
        except OSError as e:
            bad.append(f'old process no longer serves its open file: {e}')
    print(f'lazy: new start refused rc {new.returncode} after {took:.2f} s; old pid {old.pid} '
          f'{"still serving" if old.poll() is None else "gone"}', flush=True)
    try:
        held.close()
    except OSError:
        pass
    try:
        old.wait(timeout=30 * k.SLOW)   # the last close ends the lazily detached connection and the old process
    except subprocess.TimeoutExpired:
        old.kill()
        old.wait()
        bad.append(f'the old efs-fuse did not end after its last file was closed; its log:\n{out(old)[-4000:]}')
    return bad


def refusal(p):
    """The line of a start's whole output that says why it refused; the tails below are cut short."""
    rows = out(p).splitlines()
    for w in ('cannot establish safe-stop control channel', 'another efs-fuse is starting', 'still serving',
              'Permission denied', 'in use'):
        for r in rows:
            if w in r:
                return r.strip()
    return 'no line that says why'


def cell_race(c, rounds, env):
    """Two starts on one mount point after an unmount: exactly one mounts, the other refuses."""
    mnt = c.mnt / 'race'
    mnt.mkdir(parents=True)
    bad, reasons = [], {}
    p = start(c, mnt, env)
    assert up(p, mnt), out(p)
    for i in range(rounds):
        assert subprocess.run([k.tool('fusermount3'), '-u', str(mnt)], **k.NO_COPY).returncode == 0
        a, b = start(c, mnt, env), start(c, mnt, env)
        end = time.time() + 30 * k.SLOW
        while time.time() < end and not os.path.ismount(mnt) and (a.poll() is None or b.poll() is None):
            time.sleep(0.05)
        end = time.time() + 30 * k.SLOW        # the loser refuses once its 1 s wait ends
        while time.time() < end and a.poll() is None and b.poll() is None:
            time.sleep(0.05)
        alive = [q for q in (a, b) if q.poll() is None]
        dead = [q for q in (a, b) if q.poll() is not None]
        if len(alive) != 1 or len(dead) != 1 or not os.path.ismount(mnt) or dead[0].returncode == 0:
            bad.append(f'round {i}: want one mounted and one refused: alive {[q.pid for q in alive]}, dead rc '
                       f'{[q.returncode for q in dead]}\n'
                       + ''.join(f'refusal {n} (rc {q.returncode}): {refusal(q)}\n'
                                 for n, q in (('a', a), ('b', b)) if q.poll() is not None)
                       + f'a: {out(a)[-300:]}\nb: {out(b)[-300:]}')
            print('FAIL', bad[-1], flush=True)
            for q in alive:
                q.kill()
                q.wait()
            p = start(c, mnt, env)
            assert up(p, mnt)
            continue
        text = out(dead[0])
        why = next((w for w in ('another efs-fuse is starting', 'still serving', 'Permission denied', 'in use') if w in text), None)
        reasons[why] = reasons.get(why, 0) + 1
        if why == 'Permission denied':          # K535: refused by fusermount3, so two starts both got to mount
            bad.append(f'round {i}: the refused start got as far as mounting:\n{text[-4000:]}')
        if why is None:
            bad.append(f'round {i}: the refused start did not say why:\n{text[-300:]}')
        p = alive[0]
    unmount(p, mnt)
    print(f'race: {len(bad)} failures in {rounds} rounds; why the loser refused: {reasons}')
    return bad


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
        elif which == 'lazy':
            bad = cell_lazy(c, env)
        elif which == 'race':
            bad = cell_race(c, int(args[1]) if len(args) > 1 else 20, env)
        else:
            bad = cell_k425(c, int(args[1]) if len(args) > 1 else 50, env)
    finally:
        cleanup(c.mnt)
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

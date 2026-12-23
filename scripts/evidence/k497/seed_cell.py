#!/usr/bin/env python3
"""A member restarts with its storage root replaced by an empty directory (a drive missing at boot, fstab nofail).

Arm B: identity on --meta-storage, which survives. Arm A: identity under the storage root (default), lost with it.
Three members on one host. The old root is renamed aside, nothing is deleted. Prints what happens; no asserts on
the outcome; exit 1 if any call failed or an arm did not finish. Run from a built tree: EFS_STORE_ROOT=<dir on the data volume> EFS_MOUNT_ROOT=<mount dir>
python3 <this file>.
"""
import collections, concurrent.futures, os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

DATA = (bytes(range(1, 252)) * 523)[:128 * 1024]
work = Path(tempfile.mkdtemp(prefix='efs-emptyroot-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
mounts = [0]
bad = []


def mount(c, node):
    mounts[0] += 1
    return k.Mount(c, node, f'm{mounts[0]}', env=env)


def frags(d):
    return sorted(p.name for p in d.rglob('0.*.*'))


def write(c, name):
    m = mount(c, 1)
    with open(m.path / name, 'wb') as f:
        f.write(DATA)
        f.flush()
        os.fsync(f.fileno())
    m.close()


def read(c, name):
    m = mount(c, 3)
    try:
        return 'the written bytes' if (m.path / name).read_bytes() == DATA else 'OTHER bytes'
    except OSError as e:
        return f'errno {e.errno}'
    finally:
        m.close()


def said(c, i, pattern):
    return [x for x in c.last_run(i).splitlines() if re.search(pattern, x)]


def form(name, meta):
    c = k.Cluster(work, name, [1, 2, 3], env)
    args = {i: ('--meta-storage', str(c.dir / f'meta{i}')) if meta else () for i in (1, 2, 3)}
    c.start(1, args=args[1])
    c.start(2, join=1, args=args[2])
    c.start(3, join=1, args=args[3])
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    write(c, 'before')
    return c, args


def empty(c, i):
    c.stop(i)
    old = c.dir / f'n{i}'
    had = frags(old)
    old.rename(c.dir / f'n{i}.aside')
    print(f'  member {i} stopped; root renamed aside (it held {len(had)} fragment files)', flush=True)
    return had


FILES = 100  # more than the 64 absent-file repairs a member queues per minute


def read_all(c, label):
    m = mount(c, 1)
    def one(n):
        t = time.monotonic()
        try:
            got = 'ok' if (m.path / f'f{n}').read_bytes() == DATA else 'wrong'
        except OSError as e:
            got = f'errno{e.errno}'
        return got, time.monotonic() - t
    t = time.monotonic()
    try:
        with concurrent.futures.ThreadPoolExecutor(20) as ex:
            res = list(ex.map(one, range(FILES)))
    finally:
        m.close()
    got = collections.Counter(r for r, _ in res)
    print(f'  {label}: {dict(got)} of {FILES} files ({(FILES - got["ok"]) * len(DATA)} bytes not read), '
          f'{time.monotonic() - t:.1f} s, slowest file {max(d for _, d in res):.1f} s', flush=True)


def status(c, label, full=False):
    rc, out = k.mgmt(env, 'status', c.ep(1))
    lines = out.splitlines() if full else [x for x in out.splitlines() if re.search(r'damaged:|degraded|DOWN', x)]
    print(f'  efs-mgmt status {label} (exit {rc}):', flush=True)
    for x in lines:
        print('    |', x[:200])


def arm_b():
    print('ARM B: --meta-storage survives, storage root empty', flush=True)
    c, args = form('b', True)
    try:
        m = mount(c, 1)
        for n in range(FILES):
            with open(m.path / f'f{n}', 'wb') as f:
                f.write(DATA)
                f.flush()
                os.fsync(f.fileno())
        m.close()
        had = empty(c, 2)
        c.start(2, join=1, args=args[2])
        c.wait_log(2, r'listening on ', timeout=60)
        c.wait_members([1, 2, 3], 3)
        time.sleep(15)
        for x in c.last_run(2).splitlines()[1:40]:
            print('  member 2 |', x[25:230])
        status(c, 'after the restart', full=True)
        d = c.dir / 'n2'
        print(f'  fragment files on member 2 before any read: {len(frags(d))} (it held {len(had)})')
        read_all(c, 'read pass 1, three members up')
        time.sleep(30)
        now = frags(d)
        print(f'  30 s later: old fragment files back on member 2: {len(set(now) & set(had))} of {len(had)}')
        status(c, 'after read pass 1')
        write(c, 'between')
        print(f'  write+fsync, three up: ok; new fragment files on the empty root: {len(set(frags(d)) - set(had))}')
        c.stop(3)
        print('  member 3 stopped', flush=True)
        read_all(c, 'read pass 2, members 1 and 2')
        n0 = len(set(frags(d)) - set(had))
        try:
            write(c, 'degraded')
            print(f'  write+fsync, member 3 down: ok; new fragment files on the empty root: {len(set(frags(d)) - set(had)) - n0}')
        except OSError as e:
            print(f'  write+fsync, member 3 down: errno {e.errno}')
        status(c, 'with member 3 stopped')
    finally:
        c.stop_all()


def arm_a():
    print('ARM A: identity under the storage root, all of it gone', flush=True)
    c, args = form('a', False)
    try:
        empty(c, 2)
        c.start(2, join=1, extra_env={'EFS_FAULT_UNUSED_EXIT': '1'})
        try:
            print('  joiner restart: exit', c.wait_exit(2, timeout=60))
        except Exception as e:
            print('  joiner restart: still running after 60 s', str(e)[:200])
        for x in said(c, 2, r'joining|refus|store ')[:6]:
            print('  member 2 says:', x[:220])
        print('  member 2 new root after the refusal:', sorted(str(p.relative_to(c.dir / 'n2')) for p in (c.dir / 'n2').rglob('*')))
        for i in (1, 3):
            for x in [x for x in c.log(i).splitlines() if 'refused' in x][:2]:
                print(f'  member {i} says:', x[:220])
    finally:
        c.stop_all()


def seed(new_seed):
    """Seed stopped; with new_seed, restarted on an empty root. Then a mount through healthy member 2."""
    print('ARM', 'new seed at the old address' if new_seed else 'CONTROL: seed only stopped', flush=True)
    c, args = form('s' if new_seed else 'n', False)
    try:
        empty(c, 1)
        if new_seed:
            # K498: an emptied first server exits; the operator re-running --init-cluster is what still reaches the loop.
            c._first.discard(1)
            c.start(1)
            c.wait_log(1, r'listening on ', timeout=60)
        time.sleep(10)
        t = time.monotonic()
        m = mount(c, 2)
        print(f'  mount through member 2: up after {time.monotonic() - t:.1f} s', flush=True)
        for n in (1, 2):
            f = None
            for step, fn in (('open', lambda: open(m.path / f'x{n}', 'wb', buffering=0)), ('write', lambda: f.write(DATA)),
                             ('fsync', lambda: os.fsync(f.fileno())), ('close', lambda: f.close())):
                t = time.monotonic()
                try:
                    got = fn()
                    if step == 'open':
                        f = got
                    print(f'  file {n} {step}: ok ({time.monotonic() - t:.1f} s)', flush=True)
                except OSError as e:
                    bad.append(step)
                    print(f'  file {n} {step}: errno {e.errno} ({time.monotonic() - t:.1f} s)', flush=True)
                    if step == 'open':
                        break
        m.close()
    finally:
        c.stop_all()


for x in (False, True):
    try:
        seed(x)
    except BaseException as e:
        bad.append('unfinished')
        print('  did not finish:', type(e).__name__, str(e)[:200], flush=True)
print('K497 seed cell', 'FAIL' if bad else 'PASS')
sys.exit(bool(bad))

#!/usr/bin/env python3
"""K498/K495: a member's store is lost; what the cluster does then, walked to the end on private stores.

Three members and a mount; files are fsync()ed; member 3 stops and its store is removed; a new store is refused without --join-with-member-down and joins with it as node 4; then one more member stops.
It prints what is seen at each step. After the join `status` must show the lost member DOWN and not say `Protection:
full`. That holds since K475, for any listed member that is down. It does NOT show that the lost member's copies are
missing or restored (K495: nothing rebuilds them and no command removes the member), and no assert here covers that.

Needs a build (efsd, efs-fuse, efs-mgmt, tests/faults/efsd), FUSE and EFS_STORE_ROOT.
python3 tests/test_k498_lost_member.py [SECONDS to watch for a rebuild, default 60] [MEMBER lost after node 4, default 2]
"""
import errno, hashlib, os, re, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

watch = float(sys.argv[1]) if len(sys.argv) > 1 else 60
second = int(sys.argv[2]) if len(sys.argv) > 2 else 2   # the further member to lose
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k498-lost-', dir=os.environ.get('TMPDIR'))).resolve()
c = k.Cluster(work, 'lost', [1, 2, 3, 4], env)
t0 = time.monotonic()


def say(*words):
    print(f'[{time.monotonic() - t0:6.1f}]', *words, flush=True)


def status():
    rc, out = k.mgmt(env, 'status', c.ep(1))
    keep = re.findall(r'(?m)^.*(?:Cluster state|Degraded chunks|Degraded segments|Protection).*$', out)
    return f'rc={rc} ' + ' | '.join(line.strip()[:110] for line in keep)


def voters():
    out = {}
    for i in sorted(c.procs):
        if c.alive(i):
            try:
                out[i] = {g: f'{v:#x}' for g, (serves, v) in c.status(i).items() if serves}
            except AssertionError as e:
                out[i] = str(e)[-100:]
    return out


def fragments():
    return {i: sum(1 for p in (c.dir / f'n{i}' / 'data').rglob('*') if p.is_file()) for i in (1, 2, 3, 4)
            if (c.dir / f'n{i}' / 'data').is_dir()}


def timed(what, fn):
    s = time.monotonic()
    try:
        got = fn()
        say(f'{what}: ok in {time.monotonic() - s:.1f} s', '' if got is None else got)
        return True
    except OSError as e:
        say(f'{what}: -1 {errno.errorcode.get(e.errno, e.errno)} after {time.monotonic() - s:.1f} s')
        return False


def write(path, data):
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)


def read_all(mnt, sums):
    bad = []
    for name, want in sums.items():
        try:
            if hashlib.sha256((mnt / name).read_bytes()).hexdigest() != want:
                bad.append((name, 'other bytes'))
        except OSError as e:
            bad.append((name, errno.errorcode.get(e.errno, e.errno)))
            if len(bad) >= 3:
                break            # each failing read can wait 30 s
    return f'{len(sums) - len(bad)} of {len(sums)} exact' if not bad else f'FAILED {bad[:3]}'


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    due = time.monotonic() + 60
    while (got := k.mgmt(env, 'raft-mkfs', c.ep(1)))[0] != 0:
        assert time.monotonic() < due, got[1]
        time.sleep(0.5)
    m = k.Mount(c, 1, 'a')
    sums = {}
    for n in range(24):
        name, data = f'f{n:02}', os.urandom(3 * 1024 * 1024 if n % 2 else 4096)
        write(m.path / name, data)
        sums[name] = hashlib.sha256(data).hexdigest()
    say('written and fsync()ed: 12 files of 3 MiB and 12 of 4 KiB; fragment files per member', fragments())
    say('before:', status(), 'voters', voters())
    m.close()

    c.stop(3)
    shutil.rmtree(c.dir / 'n3')
    c.expected.add(3)
    c.expected.add(4)
    c.start(4, join=2)
    hellos = sum(c.log(i).count('joining store') for i in (1, 2))
    c.wait_log(4, r'join waits: .*member 3 at ')
    time.sleep(3)
    assert sum(c.log(i).count('joining store') for i in (1, 2)) == hellos
    c.expected.add(4)
    c.stop(4)
    say('a plain join waits')
    c.start(4, join=2, args=('--join-with-member-down',))
    c.wait_log(4, r'Joined cluster \w+ as node 4', timeout=120)
    say('node 4 joined; members', c.members(1))
    due, last = time.monotonic() + watch, None
    while time.monotonic() < due:
        now = (status(), voters(), fragments())
        if now != last:
            say('status', now[0])
            say('  voters', now[1], 'fragment files', now[2])
            last = now
        time.sleep(5)
    rc, after = k.mgmt(env, 'status', c.ep(1))
    say(f'after {watch:.0f} s: voters', voters(), 'fragment files', fragments())
    for i in (1, 2, 4):
        lines = re.findall(r'(?m)^.*(?:rebuil|degraded).*$', c.log(i))
        say(f'node {i} log, rebuild/degraded lines: {len(lines)}', lines[-2:])

    m = k.Mount(c, 1, 'b')
    held = k.Mount(c, 1, 'c')      # mounted before the second loss, nothing read through it yet
    say('read with member 3 lost and node 4 joined:', read_all(m.path, sums))
    timed('a new 3 MiB file written and fsync()ed', lambda: write(m.path / 'after-join', os.urandom(3 << 20)))
    say('fragment files', fragments())
    m.close()

    c.expected.add(second)
    c.stop(second)
    say(f'one more member down (node {second}); status', status(), 'voters', voters())
    m = held
    say(f'read with 3 lost and {second} down, a mount from before:', read_all(m.path, sums))
    timed(f'create and fsync() with 3 lost and {second} down', lambda: write(m.path / 'two-down', b'x' * 4096))
    timed('listing', lambda: f'{len(os.listdir(m.path))} names')
    say('status', status(), 'voters', voters())
    try:
        k.Mount(c, 1, 'd').close()
        say('a new mount comes up')
    except AssertionError as e:
        say('a new mount does not come up:', [l[25:200] for l in str(e).splitlines()[-3:]])
    held.lazy('two members down')
    third = [l for l in after.splitlines() if c.ep(3) in l]
    assert third and 'DOWN' in third[0] and 'DEGRADED' in after, after
    assert 'Protection: full' not in after, 'K475: status says full with member 3 listed and down'
finally:
    c.stop_all()

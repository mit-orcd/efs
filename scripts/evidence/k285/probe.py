#!/usr/bin/env python3
"""K285/K286: print what each call returns beside a mount's refused flush. An observation, not a gate: it asserts
only the set-up. Reuses tests/test_k236_cross_mount.py --quota-observation (member 3 with a 4 MiB quota).
Build `make EFS_FUSE_PREFIX=... all tests/faults/efsd tests/faults/fullwait-client`, then, with EFS_STORE_ROOT set:
python3 scripts/evidence/k285/probe.py"""
import errno, os, re, shutil, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..', 'tests'))
import test_k236_cross_mount as m

k, CHUNK, PART = m.k, m.CHUNK, m.PART


LOGS = []  # mount logs: each call is marked in them, for a run with EFS_DCACHE_TRACE=1


def call(label, fn):
    for log in LOGS:
        log.write(f'PROBE {label}\n')
        log.flush()
    began = time.time()
    try:
        out = fn()
    except OSError as e:
        out = f'-1 {errno.errorcode[e.errno]}'
    print(f'{label}: {out} ({time.time() - began:.1f} s)', flush=True)


def opened(path, flags):
    os.close(os.open(path, flags, 0o600))
    return 'open ok'


def stat(path):
    s = os.stat(path)
    return f'size={s.st_size} mtime_ns={s.st_mtime_ns}'


def read(path, off=0):
    fd = os.open(path, os.O_RDONLY)
    try:
        return f'{len(os.pread(fd, 1 << 21, off))} bytes'
    finally:
        os.close(fd)


def probe(cluster):
    quota = 4 << 20
    env = dict(cluster.env, EFS_FAULT_FULL_WAIT_MS='1000')
    k.FUSE = k.root / 'tests/faults/fullwait-client'
    a = m.mount(cluster, 1, 'owner', env=env)
    b = m.mount(cluster, 2, 'peer', env=env)
    LOGS[:] = [a.log, b.log]

    def used():
        rc, reply = k.mgmt(env, 'gc-status', cluster.ep(3))
        return int(re.search(r'\bdata_usage_bytes=(\d+)', reply)[1])

    def held(name):  # stored file the owner keeps open with its cache rights
        fd = os.open(a.path / name, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        os.pwrite(fd, k.payload(name, CHUNK), 0)
        os.fsync(fd)
        for _ in range(3):
            os.pwrite(fd, k.payload(name, CHUNK)[:PART], 0)
            os.fsync(fd)
        return fd

    over, ext = held('over'), held('ext')
    prior, charge = used(), 0
    for i in range(16):
        if charge and quota - prior < charge:
            break
        with (a.path / f'fill-{i}').open('xb') as f:
            f.write(k.payload(f'fill-{i}', 1 << 20))
            f.flush()
            os.fsync(f.fileno())
        now = used()
        charge, prior = max(charge, now - prior), now
    assert charge and quota - prior < charge

    def refused_new(name):
        fd = os.open(a.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.pwrite(fd, k.payload(name, 1 << 20), 0)
        call(f'A close({name}) first', lambda: os.close(fd))

    print('--- new file, never stored; B looks first (K286, K285 case 1)', flush=True)
    refused_new('new')
    call('B stat(new)', lambda: stat(b.path / 'new'))
    call('B read(new) from 0', lambda: read(b.path / 'new'))
    call('B read(new) from 4096', lambda: read(b.path / 'new', 4096))
    call('B stat(new) after read', lambda: stat(b.path / 'new'))
    call('B ls -l size', lambda: {e.name: e.stat().st_size for e in os.scandir(b.path) if e.name == 'new'})
    for label, flags in (('O_RDONLY', os.O_RDONLY), ('O_RDWR', os.O_RDWR), ('O_WRONLY', os.O_WRONLY),
                         ('O_WRONLY|O_APPEND', os.O_WRONLY | os.O_APPEND), ('O_RDWR|O_TRUNC', os.O_RDWR | os.O_TRUNC),
                         ('O_RDWR|O_CREAT', os.O_RDWR | os.O_CREAT),
                         ('O_RDONLY|O_CREAT', os.O_RDONLY | os.O_CREAT)):
        call(f'B open(new, {label})', lambda: opened(b.path / 'new', flags))
    call('B truncate(new, 0)', lambda: os.truncate(b.path / 'new', 0))
    call('B chmod(new)', lambda: os.chmod(b.path / 'new', 0o640))

    print('--- owner reopens, a peer recall pending (K285 case 2)', flush=True)
    call('A stat(new)', lambda: stat(a.path / 'new'))
    call('A open(new, O_RDONLY)', lambda: opened(a.path / 'new', os.O_RDONLY))
    call('A read(new)', lambda: read(a.path / 'new'))
    call('A open(new, O_RDWR)', lambda: opened(a.path / 'new', os.O_RDWR))

    print('--- owner reopens, no other mount ever touched the file', flush=True)
    refused_new('alone')
    call('A stat(alone)', lambda: stat(a.path / 'alone'))
    call('A open(alone, O_RDONLY)', lambda: opened(a.path / 'alone', os.O_RDONLY))
    call('A read(alone)', lambda: read(a.path / 'alone'))

    print('--- owner holds a descriptor; overwrite refused, then B reads', flush=True)
    call('A pwrite(over)', lambda: os.pwrite(over, k.payload('x', PART), PART))
    call('A fsync(over)', lambda: os.fsync(over))
    call('A pread(over) before B', lambda: len(os.pread(over, PART, PART)))
    call('B read(over)', lambda: read(b.path / 'over'))
    call('A pread(over) after B read', lambda: len(os.pread(over, PART, PART)))
    call('A pwrite(over) after B read', lambda: os.pwrite(over, k.payload('y', PART), 0))
    call('A open(over, O_RDONLY) after B read', lambda: opened(a.path / 'over', os.O_RDONLY))

    print('--- stored file, owner extends it, refused (K286 on a stored file)', flush=True)
    call('A pwrite(ext) past EOF', lambda: os.pwrite(ext, k.payload('z', CHUNK), CHUNK))
    call('A fsync(ext)', lambda: os.fsync(ext))
    call('B stat(ext)', lambda: stat(b.path / 'ext'))
    call('B read(ext) from 0', lambda: read(b.path / 'ext'))
    call(f'B read(ext) from {CHUNK}', lambda: read(b.path / 'ext', CHUNK))
    call('B stat(ext) after read', lambda: stat(b.path / 'ext'))
    call('B open(ext, O_RDWR)', lambda: opened(b.path / 'ext', os.O_RDWR))

    print('--- room is back', flush=True)
    cluster.stop(3)
    cluster.start(3, quota='1G')
    cluster.wait_members([1, 2, 3], 3)
    for name, fd in (('over', over), ('ext', ext)):
        call(f'A fsync({name})', lambda: os.fsync(fd))
    for name in ('new', 'alone'):
        def sync():
            f = os.open(a.path / name, os.O_RDONLY)
            try:
                os.fsync(f)
            finally:
                os.close(f)
            return 'ok'
        call(f'A open+fsync({name})', sync)
    for name in ('new', 'alone', 'over', 'ext'):
        call(f'B stat({name})', lambda: stat(b.path / name))
        call(f'B read({name})', lambda: read(b.path / name))
        call(f'B open({name}, O_RDWR)', lambda: opened(b.path / name, os.O_RDWR))
    os.close(over)
    os.close(ext)
    if os.environ.get('K285_KEEP_LOGS'):
        for mnt in (a, b):
            shutil.copy(mnt.logp, os.environ['K285_KEEP_LOGS'])
    print('PROBE DONE', flush=True)


m.quota_observation = probe
sys.argv = [sys.argv[0], '--quota-observation']
m.main()

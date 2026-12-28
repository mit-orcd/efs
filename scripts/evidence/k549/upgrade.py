#!/usr/bin/env python3
"""K549, the upgrade from the released 1.0.1: three members, one mount, this tree's binaries after OLD_TREE's.

  upgrade.py OLD_TREE LOAD ARM     LOAD: long | deletes | churn     ARM: clean | upgrade | two

1.0.1 writes the store under load until every member lists three level 1 segments, then starts once more on it.
clean:   the trial starts on those stores: no halt, no "cover one key range".
upgrade: member 3 gets a hand-made pair; 1.0.1 prints its line at both of two starts; then the trial on members 1 and
         2, `efsd --rebuild-kv` on 3, start: the three hold the same rows and the files read back.
two:     members 2 and 3 get the pair; what stat, create, read, write+fsync and raft-status answer under the trial,
         then whether 1.0.1 still starts on the three stores.
pair (next to this script's tree) is built by the caller as OLD_TREE/k549-pair. Needs EFS_STORE_ROOT, EFS_MOUNT_ROOT."""
import os, re, subprocess, sys, tempfile, time
from multiprocessing import get_context
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

old, load, arm = Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3]
BINS = {'1.0.1': (old / 'efsd', old / 'efs-mgmt', old / 'efs-fuse'),
        'trial': (root / 'efsd', root / 'efs-mgmt', root / 'efs-fuse')}
LINE = 'cover one key range'
NEED = int(os.environ.get('K549_L1', '3'))
MAX_S = int(os.environ.get('K549_LOAD_S', '1500'))


def use(v):
    k.EFSD, k.MGMT, k.FUSE = BINS[v]
    print(f'--- {v} binaries', flush=True)


def up(members=(1, 2, 3)):
    for i in members:
        c.start(i, join=1 if i > 1 else None, quota='4G')
    for i in members:
        c.wait_log(i, r'raft-host: up ', timeout=300)


def formed():
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=300)


def down():
    for i in list(c.procs):
        c.stop(i)


def kvdir(i):
    return next((c.dir / f'n{i}').rglob('MANIFEST')).parent


def level1(i):
    return sum(1 for x in (kvdir(i) / 'MANIFEST').read_text().splitlines() if x.startswith('1 '))


def status(i):
    return k.mgmt(c.env, 'raft-status', c.ep(i))[1]


def said(i, what=LINE):
    return [x for x in c.last_run(i).splitlines() if what in x]


def name(n):
    return f'{n:08d}-' + 'n' * (8 if load == 'churn' else 240)


def writer(base, w, stride, stop):
    d = Path(base) / f'd{w}'
    d.mkdir(exist_ok=True)
    n = w
    while time.time() < stop.value:
        p = d / name(n)
        p.touch()
        if load == 'deletes' and n % (stride * 4) // stride:     # three of four go away again
            p.unlink()
        if load == 'churn':
            p.write_bytes(b'x')
            p.rename(d / ('r' + name(n)))
        n += stride


def fill(m):
    ctx = get_context('fork')
    stop = ctx.Value('d', time.time() + MAX_S)
    ws = [ctx.Process(target=writer, args=(str(m.path), w, 32, stop)) for w in range(32)]
    for p in ws:
        p.start()
    t0 = time.time()
    while time.time() < stop.value:
        time.sleep(20)
        n = [level1(i) for i in (1, 2, 3)]
        print(f'load {time.time() - t0:.0f} s: level 1 segments per member {n}', flush=True)
        c.check_alive()
        if min(n) >= NEED:
            stop.value = 0
    for p in ws:
        p.join(120)
        assert p.exitcode == 0, f'writer exit {p.exitcode}'


def marks(m):
    (m.path / 'marks').mkdir(exist_ok=True)
    for n in range(50):
        (m.path / 'marks' / f'f{n}').write_bytes(f'{arm}-{n}'.encode())


def inject(i):
    subprocess.run([str(old / 'k549-pair'), str(kvdir(i))], check=True)
    print(f'member {i}: pair added', flush=True)


def halted(i):
    return [x.strip() for x in status(i).splitlines() if 'halted' in x]


def probe(path, label, code):
    t0 = time.time()
    p = subprocess.Popen([sys.executable, '-c', 'import os,sys\n' + code, str(path)], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    try:
        out = p.communicate(timeout=120)[0].strip().splitlines()
        print(f'{label}: rc={p.returncode} after {time.time() - t0:.1f} s: {out[-1] if out else ""}', flush=True)
    except subprocess.TimeoutExpired:
        print(f'{label}: no answer in 120 s', flush=True)
        return p


work = Path(tempfile.mkdtemp(prefix=f'efs-k549-{load}-{arm}-'))
env = dict(os.environ)
env['EFS_TRANSPORT'] = k.run_transport(env)
c = k.Cluster(work, 'k549u', [1, 2, 3], env)
ok = False
try:
    use('1.0.1')
    up()
    formed()
    m = k.Mount(c, 1, 'm')
    fill(m)
    marks(m)
    m.close()
    down()
    print('written by 1.0.1: level 1 segments', [level1(i) for i in (1, 2, 3)], flush=True)
    assert min(level1(i) for i in (1, 2, 3)) >= 2, 'one level 1 segment proves nothing'
    up()
    formed()
    assert not any(said(i) for i in (1, 2, 3)), '1.0.1 prints the line on a sound store'
    print('1.0.1 again on them: no line', flush=True)
    down()
    if arm == 'clean':
        use('trial')
        up()
        formed()
        for i in (1, 2, 3):
            assert not said(i) and not halted(i), (said(i), halted(i))
        m = k.Mount(c, 1, 'm2')
        assert all((m.path / 'marks' / f'f{n}').read_bytes() == f'{arm}-{n}'.encode() for n in range(50))
        m.close()
        print(f'PASS clean {load}: trial starts, 0 halts, 0 lines, 50 files read back', flush=True)
    elif arm == 'upgrade':
        inject(3)
        for turn in (1, 2):
            up()
            time.sleep(10)
            print(f'1.0.1 start {turn} of member 3:', said(3)[:1], flush=True)
            assert said(3) and not said(1) and not said(2)
            down()
        use('trial')
        up((1, 2))
        for i in (1, 2):
            assert not said(i) and not halted(i)
        m = k.Mount(c, 1, 'm2')
        for n in range(50):
            (m.path / 'marks' / f'f{n}').write_bytes(f'newer-{n}'.encode())
        print('members 1 and 2 serve without 3', flush=True)
        r = subprocess.run([str(k.EFSD), '--rebuild-kv', str(c.dir / 'n3')], env=env, capture_output=True, text=True,
                           timeout=900)
        print(f'efsd --rebuild-kv n3: rc={r.returncode} {r.stderr.strip().splitlines()[-1]}', flush=True)
        assert r.returncode == 0
        c.start(3, join=1, quota='4G')
        end = time.time() + 900
        while not all(f'import installed group={g} ' in c.last_run(3) for g in (0, 2)):
            assert time.time() < end, c.last_run(3)[-3000:]
            c.check_alive()
            time.sleep(1)
        k.assert_replicas_identical(c, nodes=[1, 2, 3], timeout=300)
        assert not said(3) and not halted(3), (said(3), halted(3))
        assert all((m.path / 'marks' / f'f{n}').read_bytes() == f'newer-{n}'.encode() for n in range(50))
        m.close()
        print('PASS upgrade: member 3 serves, the three hold the same rows, 50 files read their newer bytes', flush=True)
    else:
        inject(2)
        inject(3)
        use('trial')
        up()
        time.sleep(30)
        for i in (1, 2, 3):
            print(f'member {i} raft-status:', halted(i) or status(i)[-400:], flush=True)
            print(f'member {i} log:', [x[:220] for x in said(i)[:1] + said(i, 'INCOMPATIBLE')[:1]], flush=True)
        print('member 1 before the mount:', [x.strip()[:200] for x in status(1).splitlines() if x.startswith('group')], flush=True)
        try:
            m = k.Mount(c, 1, 'm2')
        except AssertionError as e:
            print('the mount does not come up:', str(e)[-600:], flush=True)
        else:
            f = m.path / 'marks' / 'f1'
            stuck = [probe(f, 'stat', 'os.stat(sys.argv[1]); print("ok")'),
                     probe(m.path / 'new', 'create', 'os.close(os.open(sys.argv[1], os.O_CREAT|os.O_WRONLY)); print("ok")'),
                     probe(f, 'read', 'print(open(sys.argv[1],"rb").read())'),
                     probe(f, 'write+fsync', 'fd=os.open(sys.argv[1],os.O_WRONLY); os.write(fd,b"z"); os.fsync(fd); print("ok")')]
            m.close()
            for p in filter(None, stuck):
                p.kill()
                p.wait(60)
        down()
        use('1.0.1')
        for i in (1, 2, 3):     # 1.0.2 has served these stores: a start may end at once, which is what is observed
            c.start(i, init=False, quota='4G')
            c.expect_exit(i)
        time.sleep(30)
        for i in (1, 2, 3):
            print(f'1.0.1 member {i}: alive={c.procs[i].poll() is None} exit={c.procs[i].poll()} line={len(said(i))}', flush=True)
        print('DONE two (observed, no verdict)', flush=True)
    ok = True
finally:
    c.stop_all()
    print(f'{"done" if ok else "failed"}; directory kept: {c.dir.resolve()}', file=sys.stderr)

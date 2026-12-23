#!/usr/bin/env python3
"""1.0 stores opened by devel: private three-member TCP cluster on one host (docs/status/2026-12/compat-1.0-to-1.0.1-20261223.md).

cell.py populate | copy NAME [FROM] | control | a | c2 | b | d | snap | rev | finish CELL | down
Trees: ~/orcd/scratch/efs/<commit>-compat101, built by build.sh. Every line names the build in use.
Contents are judged against a local mirror that took the same calls; stat fields against 1.0's own remount."""
import errno, hashlib, json, os, random, shutil, subprocess, sys, threading, time
from multiprocessing import get_context

OLD, NEW = 'd6c2a095ec2a', '5d9f52c40'
HOME = os.path.expanduser('~/orcd/scratch/efs')
W = HOME + '/compat101'
RUN = '/data1/13/compat101'
MNT = '/tmp/efs/mounts/compat101'
ADDR, PORTS = os.environ.get('CELL_ADDR', '10.1.223.57'), (23601, 23602, 23603)
MIR = RUN + '/mirror'
ENV = dict(os.environ, EFS_TRANSPORT='tcp')
T0 = time.time()
bad = []


def say(*a):
    print('%7.1f' % (time.time() - T0), *a, flush=True)


def check(ok, what):
    say('PASS' if ok else 'FAIL', what)
    if not ok:
        bad.append(what)
    return ok


def sh(ver, *cmd, timeout=150, env=None):
    p = subprocess.run(cmd, cwd='%s/%s-compat101' % (HOME, ver), env=env or ENV, stdin=subprocess.DEVNULL, timeout=timeout,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, start_new_session=True)
    return p.returncode, p.stdout


def server(ver, cell, i, join=False):
    args = ['./scripts/server.sh', '%s:%d' % (ADDR, PORTS[i]), '%s/%s/s%d:500G' % (RUN, cell, i + 1)]
    if join:
        args.append('%s:%d' % (ADDR, PORTS[0]))
    rc, out = sh(ver, *args, '--discovery-port', '0')
    say('[%s] start s%d rc=%d' % (ver, i + 1, rc), '' if rc == 0 else out[-1500:])
    return rc


def stop_server(ver, cell, i):
    rc, out = sh(ver, './scripts/server.sh', 'stop', '%s/%s/s%d' % (RUN, cell, i + 1))
    say('[%s] stop s%d rc=%d %s' % (ver, i + 1, rc, out.strip().splitlines()[-1:]))
    return rc


def status(ver, i=0):
    try:
        return sh(ver, './efs-mgmt', 'status', '%s:%d' % (ADDR, PORTS[i]), timeout=20)[1]
    except subprocess.TimeoutExpired:
        return 'status: no answer in 20 s'


def wait_ok(ver, secs=60):
    t = time.time()
    while time.time() - t < secs:
        s = status(ver)
        if 'Cluster state: OK' in s and 'Protection: full' in s:
            return check(True, '[%s] status OK, protection full after %.1f s' % (ver, time.time() - t))
        time.sleep(1)
    say(s)
    return check(False, '[%s] status not OK in %d s' % (ver, secs))


def up(ver, cell, fresh=False):
    ok = all([server(ver, cell, i, fresh and i > 0) == 0 for i in range(3)])
    return check(ok, '[%s] all three servers start on %s' % (ver, cell)) and wait_ok(ver)


def down(ver, cell):
    return check(all([stop_server(ver, cell, i) == 0 for i in range(3)]), '[%s] servers stop orderly' % ver)


def mount(ver, name='m', cell=''):
    m = '%s/%s' % (MNT, name)
    rc, out = sh(ver, './scripts/client.sh', '%s:%d' % (ADDR, PORTS[0]), m,
                 env=dict(ENV, EFS_FUSE_LOG='%s/fuse-%s-%s-%s.log' % (W, cell, name, ver)))
    check(rc == 0, '[%s] mount %s' % (ver, name)) or say(out[-2000:])
    return m if rc == 0 else None


def umount(ver, name='m'):
    rc, out = sh(ver, './scripts/client.sh', 'stop', '%s/%s' % (MNT, name), timeout=300)
    return check(rc == 0, '[%s] clean unmount %s' % (ver, name)) or say(out[-2000:])


def row(arg):
    root, rel = arg
    p = os.path.join(root, rel)
    try:
        st = os.lstat(p)
        r = dict(mode=st.st_mode, nlink=st.st_nlink, uid=st.st_uid, gid=st.st_gid, size=st.st_size, mtime=st.st_mtime_ns,
                 ctime=st.st_ctime_ns, ino=st.st_ino, blocks=st.st_blocks)
        kind = st.st_mode & 0o170000
        if kind == 0o120000:
            r['data'] = os.readlink(p)
            return rel, r
        r['xattr'] = {k: os.getxattr(p, k).hex() for k in sorted(os.listxattr(p)) if k.startswith('user.')}
        if kind == 0o040000:
            del r['size'], r['blocks']
        else:
            h = hashlib.sha256()
            with open(p, 'rb', buffering=0) as f:
                while True:
                    b = f.read(1 << 20)
                    if not b:
                        break
                    h.update(b)
            r['data'] = h.hexdigest()
        return rel, r
    except OSError as e:
        return rel, dict(error='%s %s' % (e.errno, errno.errorcode.get(e.errno)))


def manifest(root):
    rels = ['.']
    for d, ds, fs in os.walk(root, onerror=lambda e: bad.append('walk %s' % e)):
        rels += [os.path.relpath(os.path.join(d, x), root) for x in ds + fs]
    with get_context('fork').Pool(20) as pool:
        return dict(pool.imap_unordered(row, [(root, r) for r in rels], 32))


CONTENT = ('mode', 'nlink', 'uid', 'gid', 'size', 'mtime', 'data', 'xattr', 'error')


def compare(what, want, got, fields=None):
    diff = {}
    for rel in set(want) | set(got):
        a, b = want.get(rel), got.get(rel)
        if a is None or b is None:
            diff.setdefault('missing' if b is None else 'extra', []).append(rel)
            continue
        for f in fields or set(a) | set(b):
            if a.get(f) != b.get(f):
                diff.setdefault(f, []).append('%s: %s -> %s' % (rel, a.get(f), b.get(f)))
    errs = sum('error' in r for r in got.values())
    check(not diff and not errs, '%s: %d entries, %d read errors, differences %s' % (what, len(got), errs, {k: len(v) for k, v in diff.items()}))
    for k, v in diff.items():
        say('   ', k, v[:4])


def mirror_check(what, root):
    a, b = manifest(MIR), manifest(root)
    for m in (a, b):
        m.pop('.', None)
        for r in m.values():
            if r.get('mode', 0) & 0o170000 == 0o040000:
                r.pop('nlink', None), r.pop('mtime', None)
    compare(what + ' vs mirror', a, b, ('mode', 'nlink', 'size', 'data', 'xattr', 'error'))


def both(m, fn):
    for root in (MIR, m):
        fn(root)


def put(root, rel, data, off=None, sync=False):
    fd = os.open(os.path.join(root, rel), os.O_CREAT | os.O_WRONLY, 0o640)
    try:
        while data:
            n = os.write(fd, data) if off is None else os.pwrite(fd, data, off)
            data, off = data[n:], None if off is None else off + n
        if sync:
            os.fsync(fd)
    finally:
        os.close(fd)


def files_of(d):
    """Directory d's files: 360 small, 40 medium, 2 large; about 48 MB."""
    r = random.Random(d)
    return ([('s%03d' % i, r.choice((r.randint(1, 4096), r.randint(4097, 16384), r.randint(16385, 60000)))) for i in range(360)] +
            [('m%02d' % i, r.randint(65536, 524288)) for i in range(40)] +
            [('l%d' % i, r.randint(8 << 20, 24 << 20)) for i in range(2)])


def fill(arg):
    m, d = arg
    r = random.Random(1000 + d)
    for root in (MIR, m):
        os.makedirs('%s/d%02d' % (root, d), exist_ok=True)
    n = 0
    for name, size in files_of(d):
        data = r.getrandbits(8 * size).to_bytes(size, 'little')
        both(m, lambda root: put(root, 'd%02d/%s' % (d, name), data))
        n += size
    return n


def patch(m, rels, seed):
    r = random.Random(seed)
    for rel in rels:
        size = os.path.getsize('%s/%s' % (MIR, rel))
        off = r.randrange(0, max(1, size // 4096)) * 4096
        data = bytes([r.randrange(1, 256)]) * 4096
        both(m, lambda root: put(root, rel, data, off, True))


def packed(ver):
    try:
        return ' '.join(sh(ver, './efs-mgmt', 'pack-compact', '%s:%d' % (ADDR, PORTS[0]), '0', timeout=30)[1].split())[:700]
    except subprocess.TimeoutExpired:
        return 'no answer'


def populate():
    for p in (W, MNT, MIR):
        os.makedirs(p, exist_ok=True)
    if not up(OLD, 'base', fresh=True):
        return
    m = mount(OLD, cell='base')
    with get_context('fork').Pool(16) as pool:
        total = sum(pool.imap_unordered(fill, [(m, d) for d in range(50)]))
    say('wrote %d files, %.2f GB' % (50 * 402, total / 1e9))
    patch(m, ['d%02d/%s' % (d, f) for d in range(20) for f in ('l0', 'm00', 's000')], 1)

    def names(root):
        j = lambda *a: os.path.join(root, *a)
        os.mkdir(j('links'))
        for i in range(50):
            os.link(j('d%02d/s010' % i), j('links/h%02d' % i))
            os.symlink('../d%02d/s011' % i, j('links/y%02d' % i))
            os.rename(j('d%02d/s012' % i), j('d%02d/moved%02d' % ((i + 1) % 50, i)))
            os.setxattr(j('d%02d/s013' % i), 'user.compat', b'value-%d' % i)
        os.rename(j('d49/m01'), j('d00/s014'))             # over an existing name
        os.setxattr(j('d00'), 'user.dir', b'x' * 900)
        os.chmod(j('d01/s015'), 0o755)
        os.utime(j('d01/s016'), ns=(1500000000123456789, 1400000000987654321))
        os.truncate(j('d02/l1'), 3 * 131072 + 777)
        os.truncate(j('d03/m02'), 5 << 20)
        put(root, 'sparse', b'head' * 1024)
        put(root, 'sparse', b'tail' * 1024, (300 << 20) + 12345)
    both(m, names)
    os.sync()
    say('waiting for the packer (minimum age 60 s)')
    for _ in range(12):
        time.sleep(15)
        say(packed(OLD))
        if time.time() - T0 > 170:
            break
    patch(m, ['d%02d/s%03d' % (d, k) for d in range(20, 40) for k in (20, 21)], 2)   # packed files changed in place
    both(m, lambda root: [os.unlink('%s/d%02d/s%03d' % (root, d, k)) for d in range(50) for k in range(30, 34)])
    umount(OLD)
    m = mount(OLD, cell='base')                            # a fresh client: every byte from the servers
    mirror_check('1.0 after a remount', m)
    json.dump(manifest(m), open(W + '/manifest.json', 'w'))
    umount(OLD)
    say(status(OLD))
    down(OLD, 'base')


def copy(name, src='base'):
    check(not os.path.exists('%s/%s' % (RUN, name)), 'copy target %s is new' % name)
    if bad:
        return
    os.mkdir('%s/%s' % (RUN, name))
    ps = [subprocess.Popen(['cp', '-a', '%s/%s/s%d' % (RUN, src, i), '%s/%s/' % (RUN, name)]) for i in (1, 2, 3)]
    check(all([p.wait() == 0 for p in ps]), 'stores of %s copied to %s' % (src, name))
    for i in (1, 2, 3):                                    # the copy's logs start empty; no pid of the source
        shutil.rmtree('%s/%s/s%d/log' % (RUN, name, i))


def opened(ver, client, cell):
    """Open 1.0's stores with ver and compare everything."""
    if not up(ver, cell):
        return None
    m = mount(client, cell=cell)
    if m:
        compare('[%s client, %s servers] all entries, all stat fields' % (client, ver), json.load(open(W + '/manifest.json')), manifest(m))
    return m


def work(m, tag, seed):
    """New files, changes to old ones (packed ones too), unlink; the mirror takes the same."""
    r = random.Random(seed)

    def one(root):
        r.seed(seed)
        os.mkdir('%s/new-%s' % (root, tag))
        for i in range(300):
            n = r.choice((r.randint(1, 9000), 131072, r.randint(200000, 900000)))
            put(root, 'new-%s/f%03d' % (tag, i), r.getrandbits(8 * n).to_bytes(n, 'little'), sync=i % 10 == 0)
        fd = os.open('%s/d10/s050' % root, os.O_WRONLY | os.O_APPEND)
        os.write(fd, b'appended ' * 5000)
        os.close(fd)
        for d in range(50):
            os.unlink('%s/d%02d/s%03d' % (root, d, seed))
            os.rename('%s/d%02d/s%03d' % (root, d, seed + 1), '%s/new-%s/r%02d' % (root, tag, d))
    both(m, one)
    patch(m, ['d%02d/%s' % (d, f) for d in range(40, 50) for f in ('l1', 'm05', 's%03d' % (seed + 2))], seed)


def snapshot_mirror(name):
    """Each writing cell starts from the mirror populate() left."""
    global MIR
    dst = '%s/mirror-%s' % (RUN, name)
    subprocess.check_call(['cp', '-a', MIR, dst])
    MIR = dst


def cell_a():
    snapshot_mirror('a')
    m = opened(NEW, NEW, 'a')
    if not m:
        return
    work(m, 'devel', 60)
    umount(NEW)
    down(NEW, 'a')
    if not up(NEW, 'a'):
        return
    m = mount(NEW, cell='a')
    mirror_check('[devel] after writes, unlink and restart', m)
    m1 = mount(OLD, 'm1', cell='a')                        # (c) a 1.0 client on devel servers
    if m1:
        mirror_check('(c) [1.0 client, devel servers]', m1)
        work(m1, 'oldclient', 70)
        umount(OLD, 'm1')
        mirror_check('(c) what the 1.0 client wrote, read by devel', m)
    umount(NEW)
    say(status(NEW))
    down(NEW, 'a')


def cell_c2():
    snapshot_mirror('c2')
    m = opened(OLD, NEW, 'c2')
    if m:
        work(m, 'newclient', 60)
        umount(NEW)
        m = mount(OLD, cell='c2')
        mirror_check('(c) what the devel client wrote on 1.0 servers, read by 1.0', m)
        umount(OLD)
    down(OLD, 'c2')


def cell_d():
    """Back to 1.0 on a copy of (a)'s stores: only what happens."""
    global MIR
    MIR = RUN + '/mirror-a'
    if up(OLD, 'd'):
        m = mount(OLD, cell='d')
        if m:
            mirror_check('(d) [1.0 on devel-written stores]', m)
            umount(OLD)
    say(status(OLD))
    down(OLD, 'd')


def cell_b():
    """One server after another to devel under a 1.0 mount that writes."""
    if not up(OLD, 'b'):
        return
    m = mount(OLD, cell='b')
    base, stop, log, good, lock = json.load(open(W + '/manifest.json')), threading.Event(), [], {}, threading.Lock()
    os.mkdir(m + '/roll')

    def writer(w):
        r, i = random.Random(w), 0
        while not stop.is_set():
            i += 1
            rel, call, t = 'roll/w%d-%05d' % (w, i), 'open', time.time()
            data = r.getrandbits(8 * 40000).to_bytes(40000, 'little')
            err = None
            try:
                fd = os.open('%s/%s' % (m, rel), os.O_CREAT | os.O_WRONLY, 0o600)
                try:
                    call = 'write'
                    os.write(fd, data)
                    call = 'fsync'
                    os.fsync(fd)
                finally:
                    os.close(fd)
                call = 'read'
                with open('%s/%s' % (m, rel), 'rb') as f:
                    if f.read() != data:
                        err = 'WRONG CONTENT'
                with lock:
                    good[rel] = hashlib.sha256(data).hexdigest()
            except OSError as e:
                err = errno.errorcode.get(e.errno, e.errno)
            with lock:
                log.append((t - T0, time.time() - t, call, err))
            time.sleep(0.05)
    ts = [threading.Thread(target=writer, args=(w,), daemon=True) for w in range(4)]
    [t.start() for t in ts]

    def phase(name, a):
        with lock:
            rows = [x for x in log if x[0] >= a]
        errs = {}
        for x in rows:
            if x[3]:
                errs['%s:%s' % (x[2], x[3])] = errs.get('%s:%s' % (x[2], x[3]), 0) + 1
        say('PHASE %s: %d rounds, errors %s, slowest call round %.1f s' % (name, len(rows), errs or 'none', max([x[1] for x in rows] or [0])))
    time.sleep(8)
    phase('all 1.0', 0)
    for i in (2, 1, 0):
        a = time.time() - T0
        stop_server(OLD, 'b', i)
        rc = server(NEW, 'b', i)
        time.sleep(25)
        phase('s%d now devel (start rc %d)' % (i + 1, rc), a)
        for j in range(3):
            say('status at s%d:' % (j + 1), ' | '.join(x for x in status(NEW, j).splitlines() if x.startswith(('Cluster state', 'Protection', 'Degraded'))))
    stop.set()
    [t.join(60) for t in ts]
    say('writers still blocked: %d; files fsynced: %d' % (sum(t.is_alive() for t in ts), len(good)))
    a = time.time() - T0
    wait_ok(NEW, 30)
    got = manifest(m)
    wrong = [k for k, v in good.items() if got.get(k, {}).get('data') != v]
    check(not wrong, '(b) fsynced files read back through the 1.0 mount: %d of %d wrong or unreadable %s' % (
        len(wrong), len(good), [(k, got.get(k)) for k in wrong[:3]]))
    old = {k: v for k, v in got.items() if not k.startswith('roll') and k != '.'}
    base.pop('.')
    compare('(b) old files through the 1.0 mount', base, old)
    json.dump(good, open(W + '/b-good.json', 'w'))
    umount(OLD)
    down(NEW, 'b')


def resync(cell, i, frm, what):
    """Make follower i ask its leader for a group image and say what its log and the leader's log show."""
    logs = ['%s/%s/s%d/log/efsd.log' % (RUN, cell, k + 1) for k in range(3)]
    at = [os.path.getsize(p) for p in logs]
    say('--', what, '|', sh(frm, './efs-mgmt', 'raft-resync', '%s:%d' % (ADDR, PORTS[i]), '0', timeout=40)[1].strip())
    lines = []
    for n in range(20):
        for k in range(5):                                 # group traffic, so the follower meets a frame
            put(MNT + '/m', 'snap-%d-%d-%d' % (i, int(time.time()), k), b'x' * 5000, sync=True)
        time.sleep(1)
        lines = []
        for k, p in enumerate(logs):
            with open(p, errors='replace') as f:
                f.seek(at[k])
                lines += ['s%d: %s' % (k + 1, x.strip()[:230]) for x in f if 'snap' in x or 'reject' in x]
        if any('installed' in x for x in lines):
            break
    say('installed' if any('installed' in x for x in lines) else 'NOT installed', 'after %d s; %d lines' % (n + 1, len(lines)))
    print('\n'.join('      ' + x for x in lines[:14] + ['...'] * (len(lines) > 20) + lines[14:][-6:]), flush=True)
    for k in range(3):
        print('      raft-status s%d: %s' % (k + 1, sh(frm, './efs-mgmt', 'raft-status', '%s:%d' % (ADDR, PORTS[k]), timeout=20)[1].strip()[:420]))


def lead(to):
    """Group 0 is led by member `to` (0-based)."""
    for _ in range(20):
        for k in range(3):
            if k != to:
                sh(NEW, './efs-mgmt', 'raft-step-down', '%s:%d' % (ADDR, PORTS[k]), '0', str(to + 1), timeout=20)
        time.sleep(1)
        if 'node %d: leads group 0' % (to + 1) in status(NEW):
            return check(True, 'group 0 led by s%d' % (to + 1))
    return check(False, 'group 0 led by s%d' % (to + 1))


def cell_snap():
    """The group image between builds: 1.0 to 1.0 (control), 1.0 to devel, devel to 1.0."""
    if not up(OLD, 'snap') or not mount(OLD, cell='snap'):
        return
    lead(0)
    resync('snap', 2, OLD, 'control: 1.0 follower s3, 1.0 leader s1')
    stop_server(OLD, 'snap', 2)
    server(NEW, 'snap', 2)
    wait_ok(NEW)
    lead(0)
    resync('snap', 2, NEW, 'devel follower s3, 1.0 leader s1')
    say(status(NEW)[-900:])
    stop_server(NEW, 'snap', 2)                            # a restart alone does not cure it
    server(NEW, 'snap', 2)
    wait_ok(NEW, 20)
    compare('(snap) old files through the 1.0 mount', {k: v for k, v in json.load(open(W + '/manifest.json')).items() if k != '.'},
            {k: v for k, v in manifest(MNT + '/m').items() if k != '.' and not k.startswith('snap-')})
    umount(OLD)
    down(NEW, 'snap')


def cell_rev():
    """The other direction: a healthy devel leader s3 and a 1.0 follower s2 that asks for the image."""
    if not all([server(OLD, 'rev', 0) == 0, server(OLD, 'rev', 1) == 0, server(NEW, 'rev', 2) == 0]) or not wait_ok(NEW):
        return
    if mount(OLD, cell='rev') and lead(2):
        resync('rev', 1, NEW, '1.0 follower s2, devel leader s3')
        say([x for x in status(NEW).splitlines() if x.startswith(('Cluster state', 'Protection'))])
        umount(OLD)
    down(NEW, 'rev')


def cell_finish(cell):
    """The stores the snap or rev cell left, one member stuck behind: all three on devel. Does it catch up?"""
    def rows():
        out = []
        for k in range(3):
            o = sh(NEW, './efs-mgmt', 'raft-status', '%s:%d' % (ADDR, PORTS[k]), timeout=20)[1]
            out += [' '.join(x.split()[:9]) for x in o.splitlines() if x.strip().startswith('group 0')]
        return out
    if not up(NEW, cell):
        return
    m = mount(NEW, cell='finish')
    for n in range(20):
        put(m, 'finish-%d' % n, b'y' * 5000, sync=True)
        time.sleep(1)
        r = rows()
        if len({x.split('applied=')[-1].split()[0] for x in r}) == 1:
            break
    say('after %d s:' % (n + 1), r)
    check(len({x.split('applied=')[-1].split()[0] for x in r}) == 1, '(finish) all three members applied the same index')
    compare('(finish) old files', {k: v for k, v in json.load(open(W + '/manifest.json')).items() if k != '.'},
            {k: v for k, v in manifest(m).items() if k != '.' and not k.startswith(('snap-', 'finish-'))})
    umount(NEW)
    for g in ('0', '2'):                                   # no mount: compare the key spaces at one applied index
        for _ in range(15):
            d = [sh(NEW, './efs-mgmt', 'kvdigest', '%s:%d' % (ADDR, p), g, timeout=30)[1].strip() for p in PORTS]
            if len({x.split(' keys=')[0] for x in d}) == 1:
                break
            time.sleep(1)
        check(len(set(d)) == 1 and 'digest=' in d[0], '(finish) group %s: same key-space digest on all three members at %s' % (g, d[0].splitlines()[0]))
    down(NEW, cell)


def all_down():
    for cell in sorted(os.listdir(RUN)):
        if os.path.exists('%s/%s/s1/log/efsd.pid' % (RUN, cell)):
            down(NEW, cell)


step, args = sys.argv[1], sys.argv[2:]
try:
    {'populate': populate, 'copy': lambda: copy(*args), 'a': cell_a, 'b': cell_b, 'c2': cell_c2, 'd': cell_d, 'snap': cell_snap, 'rev': cell_rev, 'finish': lambda: cell_finish(*args), 'down': all_down,
     'control': lambda: (opened(OLD, OLD, 'control') and umount(OLD), down(OLD, 'control'))}[step]()
except Exception as e:
    import traceback
    traceback.print_exc()
    bad.append('%s: %r' % (step, e))
say('STEP %s %s' % (step, 'FAIL: %s' % bad if bad else 'PASS'))

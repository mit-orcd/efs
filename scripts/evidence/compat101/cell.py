#!/usr/bin/env python3
"""1.0.1 stores opened by devel: private three-member TCP cluster on one host (docs/status/2026-12/compat-1.0-to-1.0.1-20261223.md).

cell.py populate | copy NAME [FROM] | control | a | c2 | b | d | snap | rev | finish CELL | down
cell.py mpopulate | copy {mclean,mkill,mid} mbase | mclean [CELL [COMMIT]] | mkill | mstat CELL COMMIT [KILLED-CELL] | mid       (three storage roots per member)
Trees: ~/orcd/scratch/efs/<commit>-compat101, built by build.sh. Every line names the build in use.
Servers on three hosts: CELL_HOSTS, CELL_ADDRS, CELL_TRANSPORT=tcp|rdma, CELL_RPC and one `cell.py agent INDEX` per host (gate.sh
starts them). Then only populate, copy, dnew, kill9, refuse, joiner and redcheck run, and each checks build ids and transport.
Contents are judged against a local mirror that took the same calls; stat fields against 1.0.1's own remount."""
import errno, glob, hashlib, json, os, random, re, shutil, socket, subprocess, sys, threading, time
from multiprocessing import get_context

OLD, NEW = '156e831bb7bd', os.environ.get('CELL_NEW', 'a3cb44c19')   # the first seven cells ran with 5d9f52c40
HOME = os.path.expanduser('~/orcd/scratch/efs')
SUF = os.environ.get('CELL_SUF', 'compat101')                    # trees are <commit>-<SUF>
W = os.environ.get('CELL_W', HOME + '/compat101')
RUN = os.environ.get('CELL_RUN', '/data1/13/compat101')
MNT = os.environ.get('CELL_MNT', '/tmp/efs/mounts/compat101')
ADDR, PORTS = os.environ.get('CELL_ADDR', '10.1.223.57'), (23601, 23602, 23603)
MIR = RUN + '/mirror'
MAN = W + '/manifest.json'
HOSTS = [h for h in os.environ.get('CELL_HOSTS', '').split(',') if h]   # server hosts; empty: all three members here
ADDRS = os.environ['CELL_ADDRS'].split(',') if HOSTS else [ADDR] * 3
TRANSPORT = os.environ.get('CELL_TRANSPORT', 'tcp')
assert TRANSPORT in ('tcp', 'rdma') and (not HOSTS or len(HOSTS) == len(ADDRS) == 3)
RPC = os.environ.get('CELL_RPC', W + '/rpc')                              # on the shared disk; the hosts cannot ssh to each other
OLDTREE = os.environ.get('CELL_OLD_TREE', '%s/%s-%s' % (HOME, OLD, SUF))
ENV = dict(os.environ, EFS_TRANSPORT=TRANSPORT)
T0 = time.time()
bad, served = [], []                                                      # served: logs of the mounts that came up
AGENT = sys.argv[1:2] == ['agent']


def ap(i=0):
    return '%s:%d' % (ADDRS[i], PORTS[i])


def send(i, verb, *args):
    """One request to member i's host; returns the reply's path."""
    send.n = getattr(send, 'n', 0) + 1
    req = '%s/%d/%d-%04d' % (RPC, i, os.getpid(), send.n)
    with open(req + '.tmp', 'w') as f:
        json.dump([verb, args], f)
    os.rename(req + '.tmp', req + '.req')
    return req + '.rep'


def reply(rep, secs=240):
    t = time.time()
    while time.time() - t < secs:
        try:
            with open(rep) as f:
                ok, value = json.load(f)
            if not ok:
                raise RuntimeError('agent: %s' % value)
            return value
        except FileNotFoundError:
            os.listdir(os.path.dirname(rep))                               # NFS: look at the directory again
            time.sleep(0.1)
    raise RuntimeError('no reply from the agent in %d s: %s' % (secs, rep))


def member(i, verb, *args):
    """Run m_<verb>(i, ...) where member i's stores are."""
    if HOSTS and not AGENT:
        return reply(send(i, verb, *args))
    return globals()['m_' + verb](i, *args)


def say(*a):
    print('%7.1f' % (time.time() - T0), *a, flush=True)


def check(ok, what):
    say('PASS' if ok else 'FAIL', what)
    if not ok:
        bad.append(what)
    return ok


def sh(ver, *cmd, timeout=150, env=None):
    p = subprocess.run(cmd, cwd=OLDTREE if ver == OLD else '%s/%s-%s' % (HOME, ver, SUF), env=env or ENV, stdin=subprocess.DEVNULL, timeout=timeout,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, start_new_session=True)
    return p.returncode, p.stdout


def roots(cell, i):
    """Storage roots of member i (0-based): three each in the cells named m*, else one."""
    s = '%s/%s/s%d' % (RUN, cell, i + 1)
    return ['%s/r%d' % (s, k) for k in (1, 2, 3)] if cell.startswith('m') else [s]


def m_server(i, ver, cell, join):
    args = ['./scripts/server.sh', ap(i), ','.join(roots(cell, i)) + ':500G']
    if join == 'init':                     # 1.0.1: a new cluster's first member is initialised once, then started
        for r in roots(cell, i):
            os.makedirs(r, exist_ok=True)
        rc, out = sh(ver, './scripts/server.sh', 'init', *args[1:3])
        if rc:
            return rc, out
    elif join:
        args.append(ap(0))
    return sh(ver, *args, '--discovery-port', '0')


def server(ver, cell, i, join=False):
    rc, out = member(i, 'server', ver, cell, join)
    say('[%s] start s%d rc=%d' % (ver, i + 1, rc), '' if rc == 0 else out[-1500:])
    return rc


def m_stop(i, ver, cell):
    return sh(ver, './scripts/server.sh', 'stop', roots(cell, i)[0])


def stop_server(ver, cell, i):
    rc, out = member(i, 'stop', ver, cell)
    say('[%s] stop s%d rc=%d %s' % (ver, i + 1, rc, out.strip().splitlines()[-1:]))
    return rc


def status(ver, i=0):
    try:
        return sh(ver, './efs-mgmt', 'status', ap(i), timeout=20)[1]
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
    ok = all([server(ver, cell, i, fresh and (i > 0 or 'init')) == 0 for i in range(3)])
    if not (check(ok, '[%s] all three servers start on %s' % (ver, cell)) and wait_ok(ver)):
        return False
    if HOSTS:
        for i in range(3):
            build_check(ver, member(i, 'log', cell), 's%d' % (i + 1))
    return True


def build_check(ver, log, who):
    """The build the running process says it is, from its own log; another one stops the step."""
    got = re.findall(r'build=([0-9a-f]+)', log)[-1:]
    want = os.environ.get('CELL_FORCE_BUILD', ver)                        # set only to see this stop happen
    if not check(got == [want], '[%s] %s runs build %s, expected %s' % (ver, who, got, want)):
        raise RuntimeError('build ids differ')


def down(ver, cell):
    return check(all([stop_server(ver, cell, i) == 0 for i in range(3)]), '[%s] servers stop orderly' % ver)


def mount(ver, name='m', cell=''):
    m, log = '%s/%s' % (MNT, name), '%s/fuse-%s-%s-%s.log' % (W, cell, name, ver)
    rc, out = sh(ver, './scripts/client.sh', ap(0), m, env=dict(ENV, EFS_FUSE_LOG=log))
    check(rc == 0, '[%s] mount %s' % (ver, name)) or say(out[-2000:])
    if rc == 0 and HOSTS:
        served.append(log)
        build_check(ver, open(log, errors='replace').read(), 'the mount ' + name)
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


NSMALL = 360


def files_of(d):
    """Directory d's files: 360 small, 40 medium, 2 large; about 48 MB."""
    r = random.Random(d)
    return ([('s%03d' % i, r.choice((r.randint(1, 4096), r.randint(4097, 16384), r.randint(16385, 60000)))) for i in range(NSMALL)] +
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
        return ' '.join(sh(ver, './efs-mgmt', 'pack-compact', ap(0), '0', timeout=30)[1].split())[:700]
    except subprocess.TimeoutExpired:
        return 'no answer'


def populate(base='base'):
    for p in (W, MNT, MIR):
        os.makedirs(p, exist_ok=True)
    if not up(OLD, base, fresh=True):
        return
    m = mount(OLD, cell=base)
    with get_context('fork').Pool(16) as pool:
        total = sum(pool.imap_unordered(fill, [(m, d) for d in range(50)]))
    say('wrote %d files, %.2f GB' % (50 * (NSMALL + 42), total / 1e9))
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
    m = mount(OLD, cell=base)                            # a fresh client: every byte from the servers
    mirror_check('1.0.1 after a remount', m)
    json.dump(manifest(m), open(MAN, 'w'))
    umount(OLD)
    say(status(OLD))
    down(OLD, base)


def m_copy(i, name, src):
    dst, frm = '%s/%s/s%d' % (RUN, name, i + 1), '%s/%s/s%d' % (RUN, src, i + 1)
    if os.path.exists(dst):
        return '%s is not new' % dst
    os.makedirs(dst)                                       # not the source's log/: the copy's logs start empty, with no pid
    ps = [subprocess.Popen(['cp', '-a', '%s/%s' % (frm, x), dst + '/']) for x in os.listdir(frm) if x != 'log']
    return '' if all([p.wait() == 0 for p in ps]) else 'cp failed'


def copy(name, src='base'):
    if HOSTS:
        got = [reply(r, 600) for r in [send(i, 'copy', name, src) for i in range(3)]]
    else:
        got = [m_copy(i, name, src) for i in range(3)]
    check(not any(got), 'stores of %s copied to %s %s' % (src, name, [x for x in got if x]))


def opened(ver, client, cell):
    """Open 1.0.1's stores with ver and compare everything."""
    if not up(ver, cell):
        return None
    m = mount(client, cell=cell)
    if m:
        compare('[%s client, %s servers] all entries, all stat fields' % (client, ver), json.load(open(MAN)), manifest(m))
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
    m1 = mount(OLD, 'm1', cell='a')                        # (c) a 1.0.1 client on devel servers
    if m1:
        mirror_check('(c) [1.0.1 client, devel servers]', m1)
        work(m1, 'oldclient', 70)
        umount(OLD, 'm1')
        mirror_check('(c) what the 1.0.1 client wrote, read by devel', m)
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
        mirror_check('(c) what the devel client wrote on 1.0.1 servers, read by 1.0.1', m)
        umount(OLD)
    down(OLD, 'c2')


def cell_d():
    """Back to 1.0.1 on a copy of (a)'s stores: only what happens."""
    global MIR
    MIR = RUN + '/mirror-a'
    if up(OLD, 'd'):
        m = mount(OLD, cell='d')
        if m:
            mirror_check('(d) [1.0.1 on devel-written stores]', m)
            umount(OLD)
    say(status(OLD))
    down(OLD, 'd')


def cell_b():
    """One server after another to devel under a 1.0.1 mount that writes."""
    if not up(OLD, 'b'):
        return
    m = mount(OLD, cell='b')
    base, stop, log, good, lock = json.load(open(MAN)), threading.Event(), [], {}, threading.Lock()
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
    phase('all 1.0.1', 0)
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
    check(not wrong, '(b) fsynced files read back through the 1.0.1 mount: %d of %d wrong or unreadable %s' % (
        len(wrong), len(good), [(k, got.get(k)) for k in wrong[:3]]))
    old = {k: v for k, v in got.items() if not k.startswith('roll') and k != '.'}
    base.pop('.')
    compare('(b) old files through the 1.0.1 mount', base, old)
    json.dump(good, open(W + '/b-good.json', 'w'))
    umount(OLD)
    down(NEW, 'b')


def resync(cell, i, frm, what):
    """Make follower i ask its leader for a group image and say what its log and the leader's log show."""
    logs = [roots(cell, k)[0] + '/log/efsd.log' for k in range(3)]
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
    """The group image between builds: 1.0.1 to 1.0.1 (control), 1.0.1 to devel, devel to 1.0."""
    if not up(OLD, 'snap') or not mount(OLD, cell='snap'):
        return
    lead(0)
    resync('snap', 2, OLD, 'control: 1.0.1 follower s3, 1.0.1 leader s1')
    stop_server(OLD, 'snap', 2)
    server(NEW, 'snap', 2)
    wait_ok(NEW)
    lead(0)
    resync('snap', 2, NEW, 'devel follower s3, 1.0.1 leader s1')
    say(status(NEW)[-900:])
    stop_server(NEW, 'snap', 2)                            # a restart alone does not cure it
    server(NEW, 'snap', 2)
    wait_ok(NEW, 20)
    compare('(snap) old files through the 1.0.1 mount', {k: v for k, v in json.load(open(MAN)).items() if k != '.'},
            {k: v for k, v in manifest(MNT + '/m').items() if k != '.' and not k.startswith('snap-')})
    umount(OLD)
    down(NEW, 'snap')


def cell_rev():
    """The other direction: a healthy devel leader s3 and a 1.0.1 follower s2 that asks for the image."""
    if not all([server(OLD, 'rev', 0) == 0, server(OLD, 'rev', 1) == 0, server(NEW, 'rev', 2) == 0]) or not wait_ok(NEW):
        return
    if mount(OLD, cell='rev') and lead(2):
        resync('rev', 1, NEW, '1.0.1 follower s2, devel leader s3')
        say([x for x in status(NEW).splitlines() if x.startswith(('Cluster state', 'Protection'))])
        umount(OLD)
    down(NEW, 'rev')


def cell_finish(cell, links=0):
    """The stores the snap or rev cell left, one member stuck behind: all three on devel. Does it catch up?"""
    def rows():
        out = []
        for k in range(3):
            o = sh(NEW, './efs-mgmt', 'raft-status', ap(k), timeout=20)[1]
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
    compare('(finish) old files', {k: v for k, v in json.load(open(MAN)).items() if k != '.'},
            {k: v for k, v in manifest(m).items() if k != '.' and not k.startswith(('snap-', 'finish-'))})
    if links:
        check(len(os.listdir(m + '/snap-mid')) == links, '(finish) all %d symlinks made while s3 was behind are there' % links)
    umount(NEW)
    for g in ('0', '2'):                                   # no mount: compare the key spaces at one applied index
        for _ in range(15):
            d = [sh(NEW, './efs-mgmt', 'kvdigest', ap(k), g, timeout=30)[1].strip() for k in range(3)]
            if len({x.split(' keys=')[0] for x in d}) == 1:
                break
            time.sleep(1)
        check(len(set(d)) == 1 and 'digest=' in d[0], '(finish) group %s: same key-space digest on all three members at %s' % (g, d[0].splitlines()[0]))
    down(NEW, cell)


def all_down():
    for cell in sorted(os.listdir(RUN)):
        if os.path.exists(roots(cell, 0)[0] + '/log/efsd.pid'):
            down(NEW, cell)


def m_pids(i, cell, name='efsd'):
    """Member i's server processes on this host, by their storage argument."""
    return [p for p in pids(cell, name, True) if any(x == roots(cell, i)[0] or x.startswith((roots(cell, i)[0] + ':', roots(cell, i)[0] + '/'))
                                                     for x in open('/proc/%d/cmdline' % p, 'rb').read().decode(errors='replace').split('\0'))]


def m_kill9(i, cell, at):
    ps = m_pids(i, cell)
    time.sleep(max(0, at - time.time()))
    t = time.time()
    [os.kill(p, 9) for p in ps]
    return len(ps), t, time.time()


def m_log(i, cell):
    return open(roots(cell, i)[0] + '/log/efsd.log', errors='replace').read()


def m_hello(i):
    base = os.path.dirname(RUN)
    assert os.path.ismount(base) and os.access(base, os.W_OK), '%s is not a writable data slot' % base
    with socket.socket() as k:
        k.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)          # a just stopped member's port; a listener still refuses
        k.bind((ADDRS[i], PORTS[i]))                       # the member's address is this host's and its port is free
    for ver in (OLD, NEW):
        assert sh(ver, './efsd', '--help')[0] not in (126, 127), '%s efsd does not start here' % ver
    os.makedirs(RUN, exist_ok=True)
    return [socket.gethostname().split('.')[0], TRANSPORT]


def agent(i):
    """Serve member i's requests from RPC/i until RPC/done, or 30 idle minutes."""
    d, last = '%s/%s' % (RPC, i), time.time()
    while not os.path.exists(RPC + '/done') and time.time() - last < 1800:
        for x in sorted(os.listdir(d)):
            if not x.endswith('.req'):
                continue
            req, last = '%s/%s' % (d, x[:-4]), time.time()
            with open(req + '.req') as f:
                verb, args = json.load(f)
            os.rename(req + '.req', req + '.taken')
            try:
                assert verb in ('server', 'stop', 'copy', 'pids', 'kill9', 'log', 'logs', 'stores', 'hello'), verb
                out = [True, member(int(i), verb, *args)]
            except Exception as e:
                out = [False, '%s %s: %r' % (socket.gethostname(), verb, e)]
            with open(req + '.tmp', 'w') as f:
                json.dump(out, f)
            os.rename(req + '.tmp', req + '.rep')
        time.sleep(0.1)


def transport_check(cell, members=True):
    """Every server and mount log of this step: the chosen transport came up, and nothing shows the other."""
    want = os.environ.get('CELL_CHECK_TRANSPORT', TRANSPORT)              # set only to see the check fail
    logs = [(p, open(p, errors='replace').read(), 3 if p in served else 0)
            for p in glob.glob(W + '/fuse-*.log') if os.path.getmtime(p) >= T0]
    if members:
        logs += [('s%d %s' % (i + 1, cell), member(i, 'log', cell), 2) for i in range(3)]
    check(len(logs) >= (3 if members else 1), '%d server and mount logs to check for transport %s' % (len(logs), want))
    for who, text, links in logs:
        ups = text.count('RDMA transport up')
        said = re.findall(r'transport (?:tcp \(EFS_TRANSPORT=tcp\)|auto: .*|rdma: rdma on \S+)', text)
        if want == 'tcp':
            ok = bool(said) and all(x.startswith('transport tcp') for x in said) and not ups
        else:
            ok = bool(said) and all(x.startswith('transport rdma') for x in said) and ups >= links
        check(ok and 'uses tcp' not in text, 'transport %s: %s: said %s, %d RDMA connections up' % (want, os.path.basename(who), sorted(set(said)), ups))


def cell_kill9(cell):
    """kill -9 of all three 1.0.1 servers and the mount under writes; devel takes over; the operator's fence."""
    if not up(OLD, cell) or not mount(OLD, cell=cell):
        return
    m = MNT + '/m'
    os.mkdir(m + '/live')
    logs = ['%s/live-%s-%02d.log' % (W, cell, w) for w in range(12)]
    ws = [get_context('fork').Process(target=live_writer, args=(m, w, logs[w])) for w in range(12)]
    [w.start() for w in ws]
    time.sleep(12)
    at = time.time() + 5
    got = [reply(r) for r in [send(i, 'kill9', cell, at) for i in range(3)]]
    check([g[0] for g in got] == [1, 1, 1], 'kill -9 of one server on each host, within %.0f ms by the hosts\' own clocks'
          % (1000 * (max(g[2] for g in got) - min(g[1] for g in got))))
    os.kill(int(open(served[-1], errors='replace').read().split('daemon pid=')[-1].split()[0]), 9)
    subprocess.call(['fusermount3', '-uz', m])
    for w in ws:
        w.join(20)
        w.is_alive() and w.kill()
    if not up(NEW, cell) or not mount(NEW, cell=cell):
        return
    compare('[%s] entries 1.0.1 made, content and stat' % NEW, {k: v for k, v in json.load(open(MAN)).items() if k != '.'},
            {k: v for k, v in manifest(m).items() if k != '.' and k != 'live' and not k.startswith('live/')}, CONTENT)
    fence(cell, NEW)                                       # first: until then a file the dead mount held may answer EIO (P25)
    live_check(m, logs)
    unlink_live(m)
    umount(NEW)
    down(NEW, cell)


def pids(cell, name='efsd', here=False):
    """This cell's own server processes by their storage argument."""
    if HOSTS and not here:
        return [p for i in range(3) for p in member(i, 'pids', cell, name)]
    out = []
    for d in os.listdir('/proc'):
        try:
            with open('/proc/%s/cmdline' % d, 'rb') as f:
                a = f.read().decode(errors='replace').split('\0')
        except OSError:
            continue
        if os.path.basename(a[0]) == name and any(x.startswith('%s/%s/' % (RUN, cell)) for x in a):
            out.append((sorted(x for x in a if x.startswith(RUN))[0], int(d)))
    return [p for _, p in sorted(out)]


def raft(ver, k):
    """{group: (applied, commit, last)} of member k."""
    out = {}
    for x in sh(ver, './efs-mgmt', 'raft-status', ap(k), timeout=20)[1].splitlines():
        w = x.split()
        if w[:1] == ['group'] and 'hosted=1' in w:
            kv = dict(y.split('=', 1) for y in w[2:] if '=' in y)
            out[int(w[1])] = tuple(int(kv[y]) for y in ('applied', 'commit', 'last'))
    return out


def live_writer(m, w, path):
    """Creates, whole-file overwrites, renames and unlinks, each made durable by fsync() before its D line is logged.
    A B line (begun) without its D line is the one operation the kill cut: either outcome is right."""
    log = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_APPEND)
    r, d, i = random.Random(w), '%s/live/w%02d' % (m, w), 0
    os.mkdir(d)
    dfd = os.open(d, os.O_RDONLY)

    def step(*op):
        line = json.dumps(op)
        os.write(log, ('B %s\n' % line).encode())
        kind, a, b = op
        if kind == 'put':
            put(d, a, random.Random(b).getrandbits(8 * (b % 50000 + 1)).to_bytes(b % 50000 + 1, 'little'), 0, True)
        elif kind == 'mv':
            os.rename('%s/%s' % (d, a), '%s/%s' % (d, b))
        else:
            os.unlink('%s/%s' % (d, a))
        os.fsync(dfd)
        os.write(log, ('D %s\n' % line).encode())
    try:
        while True:
            i += 1
            step('put', 'f%d' % i, r.getrandbits(40))
            if i % 3 == 0:
                step('put', 'same', r.getrandbits(40) // 50000 * 50000 + 40000)     # one size, new content
            if i % 5 == 0:
                step('mv', 'f%d' % (i - 1), 'g%d' % (i - 1))
            if i % 7 == 0 and i % 5 != 4:                  # not the file the next round renames
                step('rm', 'f%d' % i, '')
    except OSError as e:
        os.write(log, ('E %s\n' % errno.errorcode.get(e.errno, e.errno)).encode())


def live_check(m, logs):
    ops = wrong = checked = cut = 0
    seen = []
    for w, path in enumerate(logs):
        want, begun = {}, None
        for line in open(path):
            k, _, x = line.partition(' ')
            if k == 'B':
                begun = json.loads(x)
            elif k == 'D':
                kind, a, b = json.loads(x)
                begun, ops = None, ops + 1
                if kind == 'put':
                    want[a] = b
                elif kind == 'mv':
                    want[b] = want.pop(a)
                else:
                    want.pop(a)
        free = set(begun[1:]) if begun else set()
        cut += bool(begun)
        d = '%s/live/w%02d' % (m, w)
        have = set(os.listdir(d))
        for a in (have | set(want)) - free:
            checked += 1
            try:
                with open('%s/%s' % (d, a), 'rb') as f:
                    data = f.read()
                b = want[a]
                ok = data == random.Random(b).getrandbits(8 * (b % 50000 + 1)).to_bytes(b % 50000 + 1, 'little')
            except (OSError, KeyError) as e:
                ok, data = False, repr(e)
            if not ok:
                wrong += 1
                seen.append((w, a, data if isinstance(data, str) else len(data)))
    check(checked > 100 and not wrong, '%d operations whose fsync() returned 0; %d names checked, %d wrong or unreadable %s; %d operations cut by the kill'
          % (ops, checked, wrong, seen[:5], cut))


def fence(cell, ver):
    """The operator's step after a mount was killed (limit P25: no session ends by itself): its files answer EIO until then."""
    names = sorted(glob_(MNT + '/m/live'))
    with get_context('fork').Pool(64) as pool:
        eio = [x for e, _, x in pool.map(stat_one, names, 1) if e]
    say('[%s] before the fence: stat() fails for %d of %d files the killed mount wrote: %s' % (ver, len(eio), len(names), eio))
    log = open('%s/fuse-%s-m-%s.log' % (W, cell, OLD), errors='replace').read()
    uuid = log.split('session uuid=')[-1].split()[0]
    for k in range(3):
        rc, out = sh(ver, './efs-mgmt', 'raft-session', ap(k), 'fence', uuid, timeout=60)
        say('fence of the killed 1.0.1 mount\'s session %s, asked of s%d: rc=%s %s' % (uuid, k + 1, rc, ' | '.join(out.splitlines())[:300]))
        if rc == 0:
            break
    t = time.time()
    with get_context('fork').Pool(64) as pool:
        got = pool.map(stat_one, names, 1)
    check(rc == 0 and not any(e for e, _, _ in got), '[%s] after the fence: %d stat() calls, failed %s, slowest %.2f s, all in %.1f s'
          % (ver, len(got), [(x, e) for e, _, x in got if e], max(q for _, q, _ in got), time.time() - t))


def glob_(top):
    return [os.path.join(d, x) for d, _, fs in os.walk(top) for x in fs]


def cut_check(m, logs):
    """The one operation of each writer the kill cut: its file has the old content, the new one, or (put only) neither."""
    def body(b):
        return random.Random(b).getrandbits(8 * (b % 50000 + 1)).to_bytes(b % 50000 + 1, 'little')
    wrong = []
    for w, path in enumerate(logs):
        want, begun = {}, None
        for line in open(path):
            k, _, x = line.partition(' ')
            if k == 'B':
                begun = json.loads(x)
            elif k == 'D':
                (kind, a, b), begun = json.loads(x), None
                if kind == 'put':
                    want[a] = b
                elif kind == 'mv':
                    want[b] = want.pop(a)
                else:
                    want.pop(a)
        if not begun:
            continue
        kind, a, b = begun
        got = {}
        for n in {a, b} if kind == 'mv' else {a}:
            try:
                with open('%s/live/w%02d/%s' % (m, w, n), 'rb') as f:
                    got[n] = f.read()
            except FileNotFoundError:
                pass
            except OSError as e:
                got[n] = repr(e)
        old = body(want[a]) if a in want else None
        if kind == 'put':
            x = got.get(a)
            what = 'absent' if x is None else x if isinstance(x, str) else 'new content' if x == body(b) else 'old content' if x == old else 'neither, %d bytes' % len(x)
            ok = not isinstance(x, str) and (old is None or x in (old, body(b)))
        else:
            what = {n: x if isinstance(x, str) else x == old for n, x in got.items()}
            ok = all(x == old for x in got.values()) and len(got) == 1 if kind == 'mv' else all(x == old for x in got.values())
        say('    cut operation of writer %d: %s %s, durable before: %s, now: %s' % (w, kind, a, a in want, what))
        ok or wrong.append((w, kind, a, what))
    check(not wrong, 'the cut operations: every file fsynced before them has its old or its new content %s' % wrong)


def frags(cell):
    """Every fragment and segment file on every root: (member, root, path) -> bytes."""
    out = {}
    for i in range(3):
        for k, top in enumerate(roots(cell, i)):
            for d, _, fs in os.walk(top + '/data'):
                for x in fs:
                    try:
                        out[(i + 1, k + 1, os.path.relpath(os.path.join(d, x), top + '/data'))] = os.path.getsize(os.path.join(d, x))
                    except OSError:
                        pass
    return out


_by = {}


def by_frag(now):
    if _by.get('of') is not now:
        _by.clear()
        _by['of'] = now
        for q in now:
            _by.setdefault((q[0], q[2].rsplit('.', 1)[0]), []).append(q)
    return _by


def row_gens(arg):
    """((ino, ci), the generations the live row of the chunk names: base, object, spans)"""
    ver, ino, ci = arg
    for port in PORTS:
        out = sh(ver, './efs-mgmt', 'raft-getchunks', '%s:%d' % (ADDR, port), str(ino), str(ci), timeout=30, env=dict(ENV, EFS_MGMT_CHUNKS='1'))[1]
        if 'status=0' in out and '  ci=%d ' % ci in out:
            return (ino, ci), {w.split('=')[1] for w in out.split() if w.startswith(('base_gen=', 'obj_gen=', 'gen='))}
    return (ino, ci), set()


def rewrite(arg):
    m, rel, how = arg
    data = random.Random(rel).getrandbits(8 * os.path.getsize('%s/%s' % (MIR, rel))).to_bytes(os.path.getsize('%s/%s' % (MIR, rel)), 'little')
    if how:
        both(m, lambda root: os.truncate('%s/%s' % (root, rel), 0))
    both(m, lambda root: put(root, rel, data, 0, True))


def leftovers(ver, cell, m, was):
    """Overwrite half of 1.0.1's files and delete the rest under ver; none of 1.0.1's fragments may stay on any root."""
    names = sorted(os.path.relpath(os.path.join(d, x), MIR) for d, _, fs in os.walk(MIR) for x in fs)
    names = [x for x in names if not os.path.islink('%s/%s' % (MIR, x))]
    keep = [x for x in names if hash_(x) % 2 and x != 'sparse' and not x.startswith('links/') and os.path.getsize('%s/%s' % (MIR, x))]
    with get_context('fork').Pool(16) as pool:
        pool.map(rewrite, [(m, x, hash_(x) % 4 == 1) for x in keep], 8)
        gone = sorted(set(names) - set(keep))
        for root in (MIR, m):
            pool.map(os.unlink, ['%s/%s' % (root, x) for x in gone], 32)
    say('[%s] %d files overwritten (pwrite in place or truncate and write), %d deleted' % (ver, len(keep), len(gone)))
    by = lambda f: 'segments %d, fragments %d, per root %s' % (sum('segments' in k[2] for k in f), sum('segments' not in k[2] for k in f),
                                                              {'s%d/r%d' % (a, b): sum(k[:2] == (a, b) for k in f) for a in (1, 2, 3) for b in (1, 2, 3)})

    def wait(what, left, secs):
        t = time.time()
        while time.time() - t < secs:
            f = left()
            if not f:
                return check(True, '[%s] %s: none left after %.0f s' % (ver, what, time.time() - t))
            if int(time.time() - t) % 30 < 5:
                say('    %s left:' % what, by(f))
            time.sleep(5)
        check(False, '[%s] %s: %d left after %d s: %s; %s' % (ver, what, len(f), secs, by(f), sorted(f)[:6]))
    say('1.0.1 wrote:', by(was))
    in_use = set()

    def left():
        f = {k: 0 for k in frags(cell) if k in was}
        if len(f) < 200 and not any('segments' in k[2] for k in f):   # few: leave out what the chunk's live row still names (a base under newer spans)
            named = {}
            for k in f:
                w = k[2].split('/')
                ci, fi, gen = w[-1].split('.')
                key = (int(''.join(w[2:7])), int(ci))
                if key not in named:
                    named[key] = row_gens((ver,) + key)[1]
                if gen in named[key]:
                    in_use.add(k)
            f = {k: 0 for k in f if k not in in_use}
        return f
    wait('files written by 1.0.1 that no live row names', left, 150)
    say('    files written by 1.0.1 still in use as the base under newer spans:', by(in_use))
    mirror_check('[%s] after overwriting and deleting' % ver, m)
    now, ino = frags(cell), {}
    for d, ds, fs in os.walk(m):
        for x in fs:
            ino[os.lstat(os.path.join(d, x)).st_ino] = os.path.relpath(os.path.join(d, x), m)
    kinds, shown = {}, {}
    for a, b, path in now:
        w = path.split('/')
        if w[0] != 'exports':
            continue
        name = ino.get(int(''.join(w[2:7])), 'no file')
        gens = {(q[1], q[2].split('.')[-1]) for q in by_frag(now).get((a, path.rsplit('.', 1)[0]), [])}
        k = '%s, %s, %s' % ('of 1.0.1' if (a, b, path) in was else 'of this build', 'alone' if len(gens) == 1 else 'beside another generation',
                            'no file' if name == 'no file' else ('truncate+write' if hash_(name) % 4 == 1 else 'pwrite in place'))
        kinds[k] = kinds.get(k, 0) + 1
        shown.setdefault(k, set()).add('%s(%s)' % (name, os.path.getsize('%s/%s' % (MIR, name)) if name != 'no file' else ''))
    for k in sorted(kinds):
        say('    fragments %s: %d, of %d files, e.g. %s' % (k, kinds[k], len(shown[k]), sorted(shown[k])[:4]))
    say([x for x in status(ver).splitlines() if x.startswith(('Degraded', 'Abandoned', 'Protection'))])
    t = time.time()                                        # a chunk keeps its base and up to 8 spans, so two generations can both be live
    while True:
        per = {}
        for a, b, path in frags(cell):
            w = path.split('/')
            if w[0] == 'exports':
                ci, fi, gen = w[-1].split('.')
                per.setdefault((int(''.join(w[2:7])), int(ci), fi), []).append((a, b, gen))
        twice = {k: v for k, v in per.items() if len({a for a, _, _ in v}) < len(v)}
        rootsx2 = [(k, v) for k, v in twice.items() if len({(a, g) for a, _, g in v}) < len(v)]
        with get_context('fork').Pool(16) as pool:
            live = dict(pool.map(row_gens, sorted({(ver, k[0], k[1]) for k in twice}), 1))
        dead = [(k, v, sorted(live[k[:2]])) for k, v in twice.items() if {g for _, _, g in v} - live[k[:2]]]
        if not dead and not rootsx2 or time.time() - t > 90:
            break
        time.sleep(5)
    say('    fragment positions with more than one generation on one member: %d; generations named by the live rows of these chunks, e.g. %s'
        % (len(twice), [(k, v, sorted(live[k[:2]])) for k, v in list(twice.items())[:2]]))
    check(not dead and not rootsx2, '[%s] every generation of them is named by the chunk\'s live row, none is on two roots (after %.0f s): unnamed %d %s, two roots %d %s'
          % (ver, time.time() - t, len(dead), dead[:3], len(rootsx2), rootsx2[:3]))
    for d, ds, fs in os.walk(m, topdown=False):
        for x in fs + ds:
            q = os.path.join(d, x)
            os.rmdir(q) if x in ds and not os.path.islink(q) else os.unlink(q)
    wait('files of an empty file system', lambda: frags(cell), 300)


def hash_(x):
    return int(hashlib.md5(x.encode()).hexdigest()[:8], 16)


def old_files(what, m, *new):
    drop = lambda x: {k: v for k, v in x.items() if k != '.' and not k.startswith(new or ('\0',))}
    compare(what, drop(json.load(open(MAN))), drop(manifest(m)))


def own_mirror(cell):
    global MIR
    dst = RUN + '/mirror-' + cell
    check(subprocess.call(['cp', '-a', MIR, dst]) == 0, 'mirror copied')
    MIR = dst


def cell_mclean(cell='mclean', ver=None):
    """Orderly stop of 1.0.1, all on devel, three roots per member; then the leftovers."""
    ver = ver or NEW
    was = frags(cell)
    if not up(ver, cell) or not mount(ver, cell=cell):
        return
    old_files('[%s] every stat field and content' % ver, MNT + '/m')
    own_mirror(cell)
    leftovers(ver, cell, MNT + '/m', was)
    umount(ver)
    down(ver, cell)


def unlink_one(p):
    """unlink(), repeated while it fails: a file the killed mount held may answer EIO for a time."""
    t, seen = time.time(), []
    while time.time() - t < 240:
        try:
            os.unlink(p)
            return time.time() - t, seen, p
        except OSError as x:
            seen.append((errno.errorcode.get(x.errno), round(time.time() - t, 1)))
            time.sleep(0.2)
    return None, seen, p


def unlink_live(m):
    names = [os.path.join(d, x) for d, _, fs in os.walk(m + '/live') for x in fs]
    with get_context('fork').Pool(32) as pool:
        got = pool.map(unlink_one, names, 1)
    bad_ = [(os.path.relpath(p, m), t and round(t, 1), seen) for t, seen, p in got if seen]
    say('unlink() of the %d files the killed mount wrote: %d failed at least once, (name, seconds until it worked, failures): %s' % (len(names), len(bad_), bad_[:12]))
    check(all(t is not None for t, _, _ in got), 'every one of them can be deleted within 240 s')
    shutil.rmtree(m + '/live', ignore_errors=True)


def cell_mkill(cell='mkill'):
    """kill -9 of all three 1.0.1 servers under a writing mount, then devel."""
    if not up(OLD, cell) or not mount(OLD, cell=cell):
        return
    m = MNT + '/m'
    os.mkdir(m + '/live')
    logs = ['%s/live-%s-%02d.log' % (W, cell, w) for w in range(12)]
    [os.path.exists(x) and os.unlink(x) for x in logs]
    ws = [get_context('fork').Process(target=live_writer, args=(m, w, logs[w])) for w in range(12)]
    [w.start() for w in ws]
    time.sleep(12)
    ps = pids(cell)
    t = time.time()
    [os.kill(p, 9) for p in ps]
    check(len(ps) == 3, 'kill -9 of %d servers within %.1f ms' % (len(ps), 1000 * (time.time() - t)))
    for d in os.listdir('/proc'):                          # then the 1.0.1 mount of this cell, so that no call waits on
        try:
            a = open('/proc/%s/cmdline' % d).read()
        except OSError:
            continue
        if 'efs-fuse' in a.split('\0')[0] and m in a:
            os.kill(int(d), 9)
    subprocess.call(['fusermount3', '-uz', m])
    for w in ws:
        w.join(20)
        w.is_alive() and w.kill()
    time.sleep(1)
    copy(cell + 'p', cell)                                # each member alone, on a copy: no majority, so nothing commits
    n = {}
    for k in range(3):
        if server(OLD, cell + 'p', k) == 0:
            n[k + 1] = raft(OLD, k)
            say('s%d alone on a copy, 1.0.1: {group: (applied, commit, last)} %s, unapplied %s' % (k + 1, n[k + 1], {g: x[2] - x[0] for g, x in n[k + 1].items()}))
        [os.kill(p, 9) for p in pids(cell + 'p')]
        time.sleep(0.5)
    check(all(any(x[2] > x[0] for x in v.values()) for v in n.values()) and len(n) == 3, 'every member holds entries it had not applied durably')
    was = frags(cell)
    server(NEW, cell, 0)
    say('s1 on devel, before the others start:', raft(NEW, 0))
    server(NEW, cell, 1), server(NEW, cell, 2)
    if not wait_ok(NEW) or not mount(NEW, cell=cell):
        return
    say('all on devel:', [raft(NEW, k) for k in range(3)])
    old_files('[%s] old files, every stat field and content' % NEW, m, 'live')
    live_check(m, logs)
    fence(cell, NEW)
    cut_check(m, logs)
    own_mirror(cell)
    unlink_live(m)
    leftovers(NEW, cell, m, was)
    umount(NEW)
    down(NEW, cell)


def stat_one(p):
    t = time.time()
    try:
        os.stat(p)
        e = None
    except OSError as x:
        e = errno.errorcode.get(x.errno)
    return e, time.time() - t, os.path.relpath(p, MNT + '/m')


def cell_mstat(cell, ver, of='mkill'):
    """Copies of cell `of`'s killed stores under ver: how long stat() of the killed mount's own files waits, and with what end."""
    if not up(ver, cell) or not mount(ver, cell=cell):
        return
    m = MNT + '/m'
    t0 = time.time()
    names = ['%s/live/%s/%s' % (m, d, x) for d in sorted(os.listdir(m + '/live')) for x in sorted(os.listdir('%s/live/%s' % (m, d)))]
    with get_context('fork').Pool(64) as pool:
        for n in range(4):
            got = pool.map(stat_one, names, 1)
            errs = {}
            for e, _, _ in got:
                errs[e] = errs.get(e, 0) + (e is not None)
            slow = sorted(((t, e, x) for e, t, x in got if t > 1), reverse=True)
            say('[%s] pass %d, begun %.0f s after the mount: %d stat() calls, errors %s, slower than 1 s: %d, e.g. %s'
                % (ver, n + 1, time.time() - t0 - max(t for _, t, _ in got), len(got), {k: v for k, v in errs.items() if k}, len(slow), [(round(t, 1), e, x) for t, e, x in slow[:8]]))
            if not slow and not any(errs.values()):
                break
    live_check(m, ['%s/live-%s-%02d.log' % (W, of, w) for w in range(12)])
    umount(ver)
    down(ver, cell)


def link_many(arg):
    m, w = arg
    for k in range(1000):
        os.symlink('t%d' % k, '%s/snap-mid/%02d-%04d' % (m, w, k))
    return 1000


def images(cell):
    out = {}
    for i in range(3):
        d = roots(cell, i)[0] + '/mdraft'
        for x in os.listdir(d):
            if x.startswith('snap-'):
                out['s%d/%s' % (i + 1, x)] = (os.path.getsize('%s/%s' % (d, x)), open('%s/%s' % (d, x), 'rb').read(8))
    return out


def cell_mid(cell='mid'):
    """kill -9 a 1.0.1 follower while it applies a 1.0.1 image, stop the rest, take over with devel."""
    if not up(OLD, cell) or not mount(OLD, cell=cell) or not lead(0):
        return
    m, log = MNT + '/m', roots(cell, 2)[0] + '/log/efsd.log'
    os.mkdir(m + '/snap-mid')
    s3, was = pids(cell)[2], raft(OLD, 0)
    os.kill(s3, 19)                                        # SIGSTOP: s3 falls behind, so the image differs a lot
    with get_context('fork').Pool(16) as pool:
        n = sum(pool.map(link_many, [(m, w) for w in range(16)]))
    now = raft(OLD, 0)
    g = max(now, key=lambda k: now[k][2] - was.get(k, now[k])[2])  # the group that took the new names
    say('entries added while s3 was stopped: %s; image of group %d' % ({k: now[k][2] - was.get(k, now[k])[2] for k in now}, g))
    at = os.path.getsize(log)
    q = subprocess.Popen(['./efs-mgmt', 'raft-resync', '%s:%d' % (ADDR, PORTS[2]), str(g)], cwd='%s/%s-compat101' % (HOME, OLD), env=ENV)
    time.sleep(0.5)
    os.kill(s3, 18)
    t, new = time.time(), ''
    while time.time() - t < 30 and 'import open group=%d rc=0' % g not in new:
        time.sleep(0.001)
        with open(log, errors='replace') as f:
            f.seek(at)
            new = f.read()
    time.sleep(float(os.environ.get('CELL_KILL_AFTER', '0')))
    os.kill(s3, 9)
    new = open(log, errors='replace').read()[at:]
    q.wait(30)
    print('\n'.join('      ' + x[:200] for x in new.splitlines() if 'snap' in x), flush=True)
    check('import open group=%d rc=0' % g in new and 'import applied group=%d' % g not in new, 's3 killed between opening the image and the end of its installation')
    say('image files on disk after the kill:', images(cell))
    umount(OLD)
    stop_server(OLD, cell, 0), stop_server(OLD, cell, 1)
    say('image files on disk when devel starts:', images(cell))
    at = os.path.getsize(log)
    cell_finish(cell, n)
    new = open(log, errors='replace').read()[at:]
    print('\n'.join('      s3: ' + x[:200] for x in new.splitlines() if 'snap' in x or 'resync' in x), flush=True)
    check('an import was cut off' in new, 'devel found the mark of the cut import on s3')
    say('image files on disk at the end:', images(cell))


# --- the refusals the 1.0.1 cut asks for, and a 1.0.1 cluster taken over whole -------------------------------------------

def m_stores(i, cell):
    root, f = roots(cell, i)[0], {}
    for d, _, fs in os.walk(root):
        for x in fs:
            try:
                st = os.lstat(os.path.join(d, x))
                f[os.path.relpath(os.path.join(d, x), root)] = [st.st_size, st.st_mtime_ns]
            except OSError:
                pass
    return f


def stores(cell):
    """{member: {file: (size, mtime_ns)}} of the cell's three stores, server logs included."""
    return {i: member(i, 'stores', cell) for i in range(3)}


def changes(what, a, b, members=(0, 1, 2)):
    """Every changed file outside log/ by name; returns how many there were."""
    total = 0
    for i in members:
        d = ['%s %s -> %s' % (k, a[i].get(k, ('new',))[0], b[i].get(k, ('gone',))[0]) for k in sorted(set(a[i]) | set(b[i]))
             if a[i].get(k) != b[i].get(k)]
        kept = [x for x in d if not x.startswith('log/')]
        say('   %s s%d: %d files; changed outside log/ %d, under log/ %d' % (what, i + 1, len(b[i]), len(kept), len(d) - len(kept)))
        for x in kept:
            say('      ', x)
        total += len(kept)
    return total


def m_logs(i, cell, at):
    """{log file: (size, the lines written since at[file])}; without at, sizes only."""
    out = {}
    for d, _, fs in os.walk(roots(cell, i)[0] + '/log'):
        for x in fs:
            p = os.path.join(d, x)
            with open(p, errors='replace') as f:
                f.seek(at.get(p, 0) if at is not None else os.path.getsize(p))
                out[p] = [os.path.getsize(p), f.read().splitlines()]
    return out


def loglines(cell, at=None):
    """Sizes of every server log, or with them the lines written since."""
    got = {p: v for i in range(3) for p, v in member(i, 'logs', cell, at).items()}
    if at is None:
        return {p: n for p, (n, _) in got.items()}
    refused = {}                                           # {member's s<N>: refusal lines its server log gained}
    for p, (_, new) in sorted(got.items()):
        if p.endswith('/efsd.log'):
            who = p.split('/')[-3]
            refused[who] = refused.get(who, 0) + sum('refused declaration of protocol' in x for x in new)
        hit = [x for x in new if 'refus' in x or 'declar' in x or 'protocol' in x]
        say('   log %s: %d new lines, %d about the declaration' % (os.path.relpath(p, RUN), len(new), len(hit)))
        for x in hit[:3]:
            say('      ', x[:400])
    return refused


def state(ver, members=(0, 1, 2)):
    r = {'s%d' % (k + 1): raft(ver, k) for k in members}
    for g in ('0', '2'):
        r['kvdigest %s' % g] = [sh(ver, './efs-mgmt', 'kvdigest', ap(k), g, timeout=30)[1].strip() for k in members]
    return r


def quiet(cell, ver, members=(0, 1, 2)):
    """Wait out the servers' own work (packing starts 60 s after a write) so that a later change has one cause."""
    time.sleep(90)
    def look():
        s = stores(cell)
        return ({i: {k: v for k, v in s[i].items() if not k.startswith('log/')} for i in members},
                [raft(ver, k) for k in members])
    t, was = time.time(), look()
    while time.time() - t < 600:
        time.sleep(30)
        now = look()
        if now == was:
            return check(True, '[%s] stores and raft indices stood still for 30 s' % ver)
        was = now
    return check(False, '[%s] the servers never stood still in 600 s' % ver)


def refused_mount(cli, name, cell):
    """One mount that has to fail: efs-fuse in the foreground for its own exit code, client.sh for what the script says."""
    m = '%s/%s' % (MNT, name)
    os.makedirs(m, exist_ok=True)
    try:
        rc, out = sh(cli, './efs-fuse', ap(0), m, '-f', timeout=90)
    except subprocess.TimeoutExpired:
        rc, out = None, 'still running after 90 s'
    return rc, out, os.path.ismount(m)


def cell_refuse(cell, srv, cli):
    """Ten mounts by a cli binary on srv servers, on a copy of the 1.0.1-made stores."""
    if not up(srv, cell):
        return
    if not quiet(cell, srv):
        return
    s0, st0 = stores(cell), state(srv)
    time.sleep(20)
    s1, at = stores(cell), loglines(cell)
    t, got = time.time(), [refused_mount(cli, 'r%d' % k, cell) for k in range(10)]
    s2, secs = stores(cell), time.time() - t
    say('[%s mount, %s servers] ten attempts in %.1f s; exit codes %s' % (cli, srv, secs, [g[0] for g in got]))
    print('----- what efs-fuse printed, attempt 1\n%s-----' % got[0][1], flush=True)
    check(all(g[0] not in (0, None) and not g[2] for g in got), 'every attempt failed and nothing is mounted')
    changes('control, 20 s without a mount:', s0, s1)
    check(changes('the %.0f s of the ten attempts:' % secs, s1, s2) == 0, 'the refused mounts changed no file outside log/')
    check(all('Could not discover cluster from any bootstrap node' in g[1] for g in got), 'every attempt says it could not discover the cluster')
    if cli == NEW:
        said = 'declaration: refused the server at %s: ' % ap(0)
        check(all(said in g[1] and 'upgrade the servers' in g[1] for g in got),
              'every attempt names the server it refused and says to upgrade the servers')
    n = loglines(cell, at)
    check(n.get('s1', 0) > 0, 'the server asked (s1) logged the refusal of the declaration: %s' % n)
    st1 = state(srv)
    say('raft and kvdigest before:', {k: str(v)[:300] for k, v in st0.items()})
    check(st0 == st1, 'raft indices and the whole kvdigest text of every member are the same before and after')
    m = '%s/sh' % MNT
    rc, out = sh(cli, './scripts/client.sh', ap(0), m, env=dict(ENV, EFS_FUSE_LOG='%s/fuse-%s-sh.log' % (W, cell)))
    say('client.sh exit code %d, mounted %s' % (rc, os.path.ismount(m)))
    print('----- what client.sh printed\n%s-----' % out[-3000:], flush=True)
    check(rc != 0 and not os.path.ismount(m), 'client.sh fails and nothing is mounted')
    check('Could not discover cluster from any bootstrap node' in out and
          (cli != NEW or 'declaration: refused the server at %s: ' % ap(0) in out), 'what client.sh prints has the refusal')
    down(srv, cell)


def cell_joiner(cell):
    """A 1.0.1 server started while the two others of its cluster run the new build, a new mount writing through it."""
    if not check(all([server(NEW, cell, i) == 0 for i in (0, 1)]), '[%s] s1 and s2 start on %s' % (NEW, cell)):
        return
    time.sleep(30)
    m = mount(NEW, cell=cell)
    if not m:
        return
    put(m, 'finish-mix-first', b'z' * 5000, sync=True)
    if not quiet(cell, NEW, (0, 1)):
        return
    s0 = stores(cell)
    time.sleep(20)
    s1, at = stores(cell), loglines(cell)
    changes('control, 20 s with two members and an idle mount:', s0, s1, (0, 1, 2))
    rc, out = member(2, 'server', OLD, cell, False)
    mine = lambda: member(2, 'pids', cell)
    say('[%s] server.sh start of s3: exit code %d, s3 efsd alive: %d' % (OLD, rc, len(mine())))
    print('----- what server.sh printed\n%s-----' % out, flush=True)
    r0 = raft(OLD, 2) if mine() else None
    time.sleep(30)
    s2 = stores(cell)
    say('30 s later s3 efsd alive: %d; s3 raft at start %s, 30 s later %s' % (len(mine()), r0, raft(OLD, 2) if mine() else None))
    changes('30 s with the 1.0.1 member:', s1, s2, (0, 1, 2))
    n = loglines(cell, at)
    check(all(n.get(x, 0) > 0 for x in ('s1', 's2', 's3')), 'both sides logged a refused declaration: %s' % n)
    check(r0 is not None and mine() and raft(OLD, 2) == r0, 'the 1.0.1 member\'s applied index did not move in 30 s: %s' % (r0,))
    check(not [k for k in s2[2] if k.startswith('data/') and s2[2][k] != s1[2].get(k)], 'the 1.0.1 member got no fragment: nothing changed under data/')
    check(all(s1[i].keys() - s2[i].keys() == set() and not [k for k in s2[i] if not k.startswith('log/') and s2[i][k] != s1[i].get(k)]
              for i in (0, 1)), 'the two new members changed no file outside log/')
    say('s1/s2:', {k: str(v)[:300] for k, v in state(NEW, (0, 1)).items()})
    say('s3 status from its own build:', raft(OLD, 2) if mine() else None)
    for n in range(20):
        put(m, 'finish-mix-%d' % n, b'z' * 5000, sync=True)
    check(all(open('%s/finish-mix-%d' % (m, n), 'rb').read() == b'z' * 5000 for n in range(20)), 'a mount made before the 1.0.1 member started writes, fsyncs and reads')
    s3 = stores(cell)
    changes('s3 while s1 and s2 took 20 files:', s2, s3, (2,))
    check(not [k for k in s3[2] if k.startswith('data/') and s3[2][k] != s2[2].get(k)] and raft(OLD, 2) == r0,
          'the 1.0.1 member got no fragment and no entry from the 20 writes')
    rc, out, up_ = refused_mount(NEW, 'joiner', cell)
    check(rc not in (0, None) and not up_ and 'refused protocol' in out,
          'a mount STARTED while the 1.0.1 member is up fails and names the refusal: exit code %s, mounted %s' % (rc, up_))
    print('----- what it printed\n%s-----' % out[-3000:], flush=True)
    check(bool(re.search(r'node %s refused protocol \d+' % re.escape(ap(2)), out) and
               re.search(r'Cluster does not support client protocol \d+: upgrade the daemons before this client', out)),
          'the mount names the old server and says to upgrade the daemons')
    if up_:
        umount(NEW, 'joiner')
    umount(NEW)
    stop_server(OLD, cell, 2), stop_server(NEW, cell, 0), stop_server(NEW, cell, 1)
    cell_finish(cell)                                      # all three on the new build: does s3 catch up?


def cell_alone(cell):
    """What an operator sees with one server still on 1.0.1: what it writes alone, status with it beside two new ones,
    status with it down, and a new mount given its address."""
    s0 = stores(cell)
    check(server(OLD, cell, 2) == 0, '[%s] s3 starts alone' % OLD)
    time.sleep(30)
    changes('30 s alone:', s0, stores(cell), (2,))
    check(all([server(NEW, cell, i) == 0 for i in (0, 1)]), '[%s] s1 and s2 start beside it' % NEW)
    reason = 'declaration: refused the server at %s: ' % ap(2)

    def judged(when, more):
        t = time.time()
        while True:
            out = status(NEW)
            want = [bool(re.search(r'node \d+: %s +DOWN' % re.escape(ap(2)), out)), 'Cluster state: DEGRADED' in out] + [x in out for x in more]
            if all(want) or time.time() - t > 90:
                break
            time.sleep(5)
        print('----- efs-mgmt status of the new build, %s\n%s-----' % (when, out), flush=True)
        check(all(want), 'status, %s: the old server DOWN, cluster DEGRADED%s: %s' % (when, ''.join(', "%s"' % x for x in more), want))

    time.sleep(30)
    judged('the old server up', [reason, 'upgrade the servers'])
    m = '%s/oldaddr2' % MNT
    os.makedirs(m, exist_ok=True)
    rc, out = sh(NEW, './efs-fuse', ap(2), m, '-f', timeout=90)
    print('----- a new mount given the old server\'s address, exit %d\n%s-----' % (rc, out[-3000:]), flush=True)
    check(rc != 0 and not os.path.ismount(m) and reason in out and 'upgrade the servers' in out and
          'Could not discover cluster from any bootstrap node' in out,
          'a mount given the old server\'s address fails and says it refused %s' % ap(2))
    check(stop_server(OLD, cell, 2) == 0, '[%s] s3 stops' % OLD)
    judged('the old server stopped', [])
    stop_server(NEW, cell, 0), stop_server(NEW, cell, 1)


def cell_dnew(cell):
    """The 1.0.1-made stores under the new build: plain starts, no init."""
    snapshot_mirror(cell)
    m = opened(NEW, NEW, cell)
    if not m:
        return
    work(m, 'devel', 60)
    mirror_check('[new] after new writes', m)
    umount(NEW)
    down(NEW, cell)
    if not up(NEW, cell):
        return
    m = mount(NEW, cell=cell)
    mirror_check('[new] after writes, unlink and restart', m)
    umount(NEW)
    down(NEW, cell)


step, args = sys.argv[1], sys.argv[2:]
if AGENT:
    agent(args[0])
    sys.exit()
assert HOSTS or step != 'kill9', 'kill9 is for servers on three hosts; on one host use mkill'
if HOSTS:
    assert step in ('populate', 'copy', 'dnew', 'kill9', 'refuse', 'joiner', 'alone', 'redcheck'), '%s runs on one host only' % step
    for i in range(3):
        h, t = reply(send(i, 'hello'), 120)
        assert (h, t) == (HOSTS[i], TRANSPORT), 'agent %d is %s %s' % (i, h, t)
if step.startswith('m') or args[:1] and args[0].startswith('m'):
    MIR, MAN, NSMALL = RUN + '/mirror-m', W + '/manifest-m.json', 120
try:
    {'populate': populate, 'mpopulate': lambda: populate('mbase'), 'mclean': lambda: cell_mclean(*args), 'mkill': lambda: cell_mkill(*args), 'mstat': lambda: cell_mstat(*args), 'mid': lambda: cell_mid(*args), 'copy': lambda: copy(*args), 'a': cell_a, 'b': cell_b, 'c2': cell_c2, 'd': cell_d, 'snap': cell_snap, 'rev': cell_rev, 'finish': lambda: cell_finish(*args), 'down': all_down,
     'refuse': lambda: cell_refuse(args[0], {'old': OLD, 'new': NEW}[args[1]], {'old': OLD, 'new': NEW}[args[2]]),
     'joiner': lambda: cell_joiner(*args), 'kill9': lambda: cell_kill9(*args), 'redcheck': lambda: transport_check(*args), 'alone': lambda: cell_alone(*args), 'dnew': lambda: cell_dnew(*args), 'control': lambda: (opened(OLD, OLD, 'control') and umount(OLD), down(OLD, 'control'))}[step]()
    if HOSTS and step not in ('copy', 'redcheck'):
        transport_check(args[0] if args else 'base')
except Exception as e:
    import traceback
    traceback.print_exc()
    bad.append('%s: %r' % (step, e))
if bad and step != 'copy':                                 # leave nothing running for the next cell; stores and logs stay
    if os.path.ismount(MNT + '/m'):
        umount(NEW)
    for c in (args[:1] or ['base']) if HOSTS else sorted(os.listdir(RUN)):   # the stores are on the other hosts
        if (HOSTS or not c.startswith('mirror')) and pids(c):
            down(NEW, c)
say('STEP %s %s' % (step, 'FAIL: %s' % bad if bad else 'PASS'))

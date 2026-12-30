#!/usr/bin/env python3
"""K550: what a program gets from calls under way to a member that stops answering, with and without a full listen backlog.

Three loopback members (tests/k33_daemons.py) and one mount; both groups led by member 3. Each call has its own
process, set up before the fault. Then member 3 is stopped (SIGSTOP); arm `full` also fills its listen backlog with
this driver's connects until one times out, arm `room` does not. Then every call is released at once. Printed per
call: seconds until it returned and its result or errno. Also: member 3's sockets with unread request bytes, the
mount's new connections to member 3 (ss, sampled every 50 ms) and the mount log's node lines, all from the release.
With a fourth argument `held` each round makes one call, whose request the leader holds (EFS_FAULT_HOLD_REQUEST_FILE)
before the stop, so it is under way inside the member; seconds then run from the stop, not from the release.
Usage (repo root, built tree; EFS_STORE_ROOT, TMPDIR, EFS_MOUNT_ROOT as for the tests): cell.py full|room|kill|all [rounds] [held]   (kill: the member is killed, not stopped;
    all: all three members are stopped with full queues, so every voter takes no connect)
"""
import errno, os, resource, re, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402
from test_k106_inflight_live import msg_type  # noqa: E402
from test_k457_eio_mounted import degraded_chunks  # noqa: E402

SIZE = 276100
CHILD = r'''
import errno, hashlib, os, sys, time
kind, d = sys.argv[1], sys.argv[2]
data = bytes(range(251)) * 1100
fd = None
if kind in ('fsync', 'fsync-commit'):
    fd = os.open(d + '/w', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644); os.write(fd, data)
if kind == 'write-put':
    fd = os.open(d + '/wp', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
if kind == 'read':
    fd = os.open(d + '/r.bin', os.O_RDONLY); os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
call = {'stat-absent': lambda: os.stat(d + '/nothing').st_size,
        'mkdir': lambda: os.mkdir(d + '/newdir'),
        'open-creat': lambda: os.close(os.open(d + '/new', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)),
        'rename': lambda: os.rename(d + '/a', d + '/b'),
        'unlink': lambda: os.unlink(d + '/u'),
        'fsync': lambda: os.fsync(fd),
        'fsync-commit': lambda: os.fsync(fd),
        'write-put': lambda: (os.write(fd, data), os.fsync(fd))[0],
        'read': lambda: (lambda b: '%d sha256 %s written %s %s' % (len(b), hashlib.sha256(b).hexdigest()[:16], hashlib.sha256(data).hexdigest()[:16],
                                                       'same' if b == data else 'DIFFERENT BYTES'))(os.pread(fd, len(data), 0))}[kind]
print('ready', flush=True)
sys.stdin.readline()
t = time.monotonic()
try:
    out = 'returned %r' % call()
except OSError as e:
    out = 'returned -1 %s' % errno.errorcode.get(e.errno, e.errno)
print('%.2f %s' % (time.monotonic() - t, out), flush=True)
'''
KINDS = ('stat-absent', 'mkdir', 'open-creat', 'rename', 'unlink', 'fsync', 'read')
# the request each held round stops the member on
HELD = {'mkdir': 'EFS_MSG_INODE_CREATE', 'open-creat': 'EFS_MSG_CREATE_RETAINED', 'rename': 'EFS_MSG_INODE_RENAME_AT',
        'unlink': 'EFS_MSG_INODE_UNLINK', 'fsync': 'EFS_MSG_REPORT_CHUNKS', 'write-put': 'EFS_MSG_PUT_CHUNK',
        'read': 'EFS_MSG_INODE_GETATTR',
        'fsync-commit': 'EFS_MSG_DATA_COMMIT'}


def prepare(d):
    subprocess.run([sys.executable, '-c',
                    'import os,sys;d=sys.argv[1];os.mkdir(d);'
                    'fd=os.open(d+"/r.bin",os.O_WRONLY|os.O_CREAT,0o644);os.write(fd,bytes(range(251))*1100);os.fsync(fd);os.close(fd);'
                    'open(d+"/a","w").close();open(d+"/u","w").close()', str(d)], check=True, timeout=60)


def spawn(d, kinds=KINDS):
    kids = {n: subprocess.Popen([sys.executable, '-c', CHILD, n, str(d)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                text=True) for n in kinds}
    for n, p in kids.items():
        assert p.stdout.readline() == 'ready\n', n
    return kids


def release(kids):
    for p in kids.values():
        p.stdin.write('go\n'); p.stdin.flush()


def collect(kids, limit):
    end = time.monotonic() + limit
    out = {}
    for n, p in kids.items():
        try:
            out[n] = p.communicate(timeout=max(0.1, end - time.monotonic()))[0].strip()
        except subprocess.TimeoutExpired:
            out[n] = 'no return within %d s' % limit
            p.kill()
    return out


def ss(*args):
    return subprocess.run(['ss', '-Htanp', *args], capture_output=True, text=True).stdout.splitlines()


def fill(port):
    held = []
    while True:
        s = socket.socket()
        s.settimeout(0.5)
        try:
            s.connect((k.HOST, port))
        except socket.timeout:
            s.close()
            return held
        held.append(s)
        assert len(held) < 6000, 'the backlog did not fill'


def one(arm, rnd, kind=None):
    work = Path(tempfile.mkdtemp(prefix='k550-%s%d-' % (arm, rnd), dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = os.environ.get('EFS_TRANSPORT') or 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    hold = {i: work / ('hold%d' % i) for i in (1, 2, 3)}
    fifo = work / 'fifo'
    os.mkfifo(fifo)
    mtype = msg_type(work, HELD[kind]) if kind else None
    held, kids = [], {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(hold[i])} if kind else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        nid, port = c.node_id(3), c.ports[3]
        m = k.Mount(c, 1, 'mnt', env=dict(env, EFS_K550_SEND='1'))  # prints only on a send_print.py build
        # the same calls once with every member live: they leave open connections to member 3
        prepare(m.path / 'warm')
        kids = spawn(m.path / 'warm'); release(kids)
        warm = collect(kids, 60)
        assert all(('returned -1' not in v) or 'ENOENT' in v for v in warm.values()), warm
        prepare(m.path / 'go')
        kids = spawn(m.path / 'go', (kind,) if kind else KINDS)
        mine = 'pid=%d,' % m.p.pid
        before = {x.split()[3] for x in ss('dport = :%d' % port) if mine in x}
        at_start = len(m.text())
        if kind:
            hold[3].write_text('%d -1 0 %s\n' % (mtype, fifo))  # member 3 only: a first try elsewhere is redirected to it
            release(kids)
            end = time.monotonic() + 20
            while 'holds type=%d' % mtype not in c.last_run(3):
                assert time.monotonic() < end, 'member 3 never held the %s request' % kind
                time.sleep(0.02)
        if arm == 'kill':
            c.expect_exit(3)
        c.procs[3].send_signal(signal.SIGKILL if arm == 'kill' else signal.SIGSTOP)
        t0 = time.monotonic()
        if arm == 'full':
            held = fill(port)
        if arm == 'all':
            for i in (1, 2):
                c.procs[i].send_signal(signal.SIGSTOP)
            held = [s for i in (1, 2, 3) for s in fill(c.ports[i])]
        filled = time.monotonic() - t0
        if not kind and arm != 'all':
            t0 = time.monotonic()
            release(kids)
        dials, seen, stop, unread = {}, [], threading.Event(), []

        def watch():
            pos, pending = at_start, True
            while not stop.is_set():
                now = time.monotonic() - t0
                for x in ss('dport = :%d' % port):
                    f = x.split()
                    if mine in x and f[3] not in before:
                        dials.setdefault(f[3], (round(now, 2), f[0]))
                if pending and now >= 0.5:
                    pending = False
                    mountside = {x.split()[3] for x in ss('dport = :%d' % port) if mine in x}
                    unread.extend(int(f[1]) for f in (x.split() for x in ss('sport = :%d' % port))
                                  if f[4] in mountside and int(f[1]) > 0)
                text = m.text()
                for line in text[pos:].splitlines():
                    if re.search(r'node-dial-silent|node-waiter-cut|node-noconn-cut|did not answer|marked down|reply-eio|efs_rc=|-eio ', line):
                        seen.append((round(now, 2), line[:150]))
                pos = text.rfind('\n') + 1 if '\n' in text else pos
                time.sleep(0.05)
        w = threading.Thread(target=watch); w.start()
        if arm == 'all':  # one at a time: calls in one directory queue in the kernel behind each other
            res = {}
            for n, p in kids.items():
                release({n: p})
                res.update(collect({n: p}, 100))
        else:
            res = collect(kids, 90)
        total = time.monotonic() - t0
        stop.set(); w.join()
        if kind:  # a call's own seconds started at the release, before the stop: the stop-to-return time is `total`
            print('  held %s: returned %.2f s after the stop' % (kind, total))
        if kind:  # sends of the held type from the stop on, as the mount printed them
            port_of = {v: n for n, v in c.ports.items()}
            for ms, ty, to, size, rc in re.findall(r'k550-send ms=(\d+) type=(\d+) port=(\d+) bytes=(\d+) rc=(-?\d+)', m.text()):
                at = int(ms) / 1000 - t0
                if int(ty) == mtype and at >= -2:
                    print('  sent %s at %+.2f s to member %s, %s bytes, rc %s' % (kind, at, port_of.get(int(to), to), size, rc))
        for s in held:
            s.close()
        if arm == 'all':
            for p in c.procs.values():
                p.send_signal(signal.SIGCONT)
            marks = 0
        elif arm == 'kill':
            c.procs[3].wait()
            marks = degraded_chunks(c)
            c.start(3, join=1)
        else:
            marks = degraded_chunks(c)
            c.procs[3].send_signal(signal.SIGCONT)
        back = time.monotonic()
        seen_marks = [marks]
        while time.monotonic() - back < 90:
            now = degraded_chunks(c)
            seen_marks.append(now)
            if now == 0:
                break
            time.sleep(1)
        print('  degraded chunks: %s with member 3 out, %s after %.0f s back (all seen %s)' %
              (marks, seen_marks[-1], time.monotonic() - back, sorted({x for x in seen_marks if x is not None})))
        if kind:
            os.close(os.open(fifo, os.O_WRONLY))  # the held first copy runs late
            c.wait_log(3, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=', timeout=30)
        print('  mount point %s' % m.path)
        print('== %s%s round %d: member 3 node=%s port=%d; fillers %d, filled in %.2f s; mount connections before %d' %
              (arm, ' held ' + kind if kind else '', rnd, nid, port, len(held), filled, len(before)))
        print('  member-3 sockets with unread bytes from the mount at 0.5 s: %d (bytes %s)' % (len(unread), unread))
        for n in res:
            print('  call %-12s %s' % (n, res[n]))
        print('  new connections of the mount to member 3 (at s, state first seen): %s' % sorted(dials.values()))
        print('  marked (a log line says so; a count-of-failures mark prints none): %s' % (bool([x for x in seen if 'marked down' in x[1] or 'node-waiter-cut' in x[1] or 'node-noconn-cut' in x[1]])))
        for at, line in seen:
            print('  mount at %.2f s: %s' % (at, line))
        print('  all calls done after %.1f s; store %s' % (total, c.dir), flush=True)
        if arm == 'all':  # nothing to cut to: every request runs its own bound and every call ends EIO
            for n, v in res.items():
                assert v.endswith('returned -1 EIO'), ('all voters unreachable', n, v)
            ended = [(c_, int(ms)) for c_, ms in re.findall(r'reply-eio call=(\w+) ms=(\d+)', m.text()[at_start:])]
            print('  requests ended EIO: %s' % ended)
            assert ended, 'no request of the mount ended EIO'
            for c_, ms in ended:  # read: K684's 16 s
                low, high = (15500, 22000) if c_.startswith('ll_read') else (29500, 36000)
                assert low <= ms <= high, ('all voters unreachable', c_, ms)
            print('  all voters unreachable: every call EIO, every request at its bound: PASS', flush=True)
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        for s in held:
            s.close()
        try:  # a failed held round: release the held copy and end the calls so the unmount is not busy
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
        for p in kids.values():
            if p.poll() is None:
                p.kill()
                p.wait()
        c.stop_all()


arm = sys.argv[1]
assert arm in ('full', 'room', 'kill', 'all'), arm
if arm == 'all':  # three full queues are about 1,500 sockets
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
for r in range(1, int(sys.argv[2]) + 1 if len(sys.argv) > 2 else 4):
    for kind in (os.environ.get('K550_KINDS', ' '.join(HELD)).split() if 'held' in sys.argv[3:] else (None,)):
        one(arm, r, kind)

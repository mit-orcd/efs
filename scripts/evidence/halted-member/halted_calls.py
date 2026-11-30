#!/usr/bin/env python3
"""python3 halted_calls.py <built tree> <members 3|6> <N|I|O|D> <out dir> [call ...]

What one ordinary call costs on a mount while one member is halted (SIGSTOP). One private cluster on one host, used
for one halt. The halted member is always member 2 (member 5 for D) and the group leaders are placed around it:

  N  it leads no group          I  it leads group 0, the group of every test file and directory (odd inode numbers)
  O  it leads group 2           D  (6 members) member 5, which has no metadata vote

Before the halt each call gets its own mount, through member 1: warmed by one 4 MiB write, fsync and read in its own
directory; the descriptors of read(), write() and ftruncate() are opened then. 1 s after the SIGSTOP all calls start
together (pass 1: the first thing that mount does in the halt); 20 s after the SIGSTOP, or when pass 1 has ended, they
run again on other targets (pass 2). Two further calls are new mounts: `mount` with the endpoints in member order and
with the halted member first, each followed by a first stat(). The member is resumed after every call has returned, or
after CAP seconds (such a call is reported as blocked). Naming calls runs only those (the solo control).

Per call: start (seconds after the SIGSTOP), seconds, errno, a check of what it returned, the lines its mount logged
while it ran and, when it was still running after 3.5 s and 12 s, its threads' stacks (eu-stack).
EFS_EVIDENCE_PORTS=lo-hi, EFS_TRANSPORT=tcp|rdma and EFS_RDMA_DEV are required. Linux, FUSE.
Build first: make all. The store tree (`work` in result.json) is left for the caller to delete.
"""
import errno, json, os, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
N, COND, OUT = int(sys.argv[2]), sys.argv[3], Path(sys.argv[4]).resolve()
sys.path.insert(0, str(tree / 'tests'))
from k33_daemons import FUSE, Cluster, Mount, NO_COPY, fuse_ok, payload, place_leaders, voters_ok  # noqa: E402

MB, CAP, SECOND = 1 << 20, 120.0, 20.0
CALLS = ['open', 'creat', 'stat', 'readdir', 'read_cold', 'read_cached', 'write_fsync', 'unlink', 'rename', 'ftruncate']
FRESH = ['mount', 'mount_halted_first']
only = sys.argv[5:] or CALLS + FRESH
assert set(only) <= set(CALLS + FRESH), only
HALT = 5 if COND == 'D' else 2
LEADERS = {'N': (1, 3), 'I': (2, 3), 'O': (1, 2), 'D': (1, 3)}[COND]  # leader of group 0, of group 2
assert N in (3, 6) and (COND != 'D' or N == 6)
TRANSPORT = os.environ['EFS_TRANSPORT']
assert TRANSPORT in ('tcp', 'rdma') and 'EFS_EVIDENCE_PORTS' in os.environ
assert fuse_ok(), 'FUSE unavailable'

OUT.mkdir(parents=True)
work = Path(tempfile.mkdtemp(prefix='efs-halt-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
ids = list(range(1, N + 1))
c = Cluster(work, 'c', ids, env)
res = {'members': N, 'cond': COND, 'halted': HALT, 'want_leaders': LEADERS, 'transport': TRANSPORT, 'work': str(work),
       'only': only, 'inodes': {}, 'calls': [], 'verdict': 'NOTRUN'}
fresh_mounts, fds, stopped = [], {}, None


def body(call, p, size):
    return payload('%s%d' % (call, p), size)


def odd(parent, stem, make, drop):
    """A new entry under parent with an odd inode number (group 0)."""
    for k in range(64):
        path = parent / ('%s.%d' % (stem, k))
        make(path)
        if os.stat(path).st_ino & 1:
            return path
        drop(path)
    raise AssertionError('no odd inode for %s/%s' % (parent, stem))


def write_file(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)


def new_file(parent, stem, data):
    return odd(parent, stem, lambda path: write_file(path, data), os.unlink)


def read_all(fd, size):
    got = b''
    while len(got) < size:
        piece = os.pread(fd, size - len(got), len(got))
        if not piece:
            break
        got += piece
    return got


SIZES = {'open': 4096, 'stat': 4096, 'read_cold': 4 * MB, 'read_cached': 4 * MB, 'write_fsync': 0, 'unlink': MB,
         'rename': MB, 'ftruncate': 4 * MB, 'mount': 4096, 'mount_halted_first': 4096, 'creat': 0}


def setup(mnt):
    """Directories and targets of both passes, through a mount that is gone before the halt. Names are relative."""
    targets = {}
    for call in only:
        d = odd(mnt, call, os.mkdir, os.rmdir)
        res['inodes'][call] = {'dir': os.stat(d).st_ino}
        for p in (1, 2):
            if call == 'creat':
                t = d / ('new%d' % p)
            elif call == 'readdir':
                t = odd(d, 'list%d' % p, os.mkdir, os.rmdir)
                for k in range(50):
                    write_file(t / ('e%02d' % k), b'x')
            else:
                t = new_file(d, 'p%d' % p, body(call, p, SIZES[call]))
            targets[call, p] = t.relative_to(mnt)
            if call != 'creat':
                res['inodes'][call]['p%d' % p] = os.stat(t).st_ino
    return targets


def timed(fn):
    """(seconds, errno name or '', result) of one system call."""
    t = time.monotonic()
    try:
        value, err = fn(), ''
    except OSError as e:
        value, err = None, errno.errorcode.get(e.errno, str(e.errno))
    return time.monotonic() - t, err, value


def one(call, p, mnt, targets):
    """The measured system call(s) of `call`: a list of (part, seconds, errno, checked)."""
    path = mnt / targets[call, p]
    if call == 'open':
        s, e, fd = timed(lambda: os.open(path, os.O_RDONLY))
        if not e:
            fds['opened', p] = fd
        return [('open', s, e, not e)]
    if call == 'creat':
        s, e, fd = timed(lambda: os.open(path, os.O_WRONLY | os.O_CREAT, 0o644))
        if not e:
            fds['created', p] = fd
        return [('open_creat', s, e, not e)]
    if call == 'stat':
        s, e, st = timed(lambda: os.stat(path))
        return [('stat', s, e, bool(st) and st.st_size == SIZES[call])]
    if call == 'readdir':
        s, e, names = timed(lambda: os.listdir(path))
        return [('readdir', s, e, names is not None and sorted(names) == ['e%02d' % k for k in range(50)])]
    if call in ('read_cold', 'read_cached'):
        s, e, got = timed(lambda: os.pread(fds[call, p], MB, 0))
        want = body(call, 1 if call == 'read_cached' else p, SIZES[call])[:MB]
        return [(call, s, e, got is not None and got == want[:len(got)] and len(got) == MB)]
    if call == 'write_fsync':
        data = body(call, p, MB)
        s, e, n = timed(lambda: os.pwrite(fds[call, p], data, 0))
        s2, e2, _ = timed(lambda: os.fsync(fds[call, p]))
        return [('write', s, e, n == MB), ('fsync', s2, e2, not e2)]
    if call == 'unlink':
        s, e, _ = timed(lambda: os.unlink(path))
        return [('unlink', s, e, not e)]
    if call == 'rename':
        s, e, _ = timed(lambda: os.rename(path, path.parent / ('renamed%d' % p)))
        return [('rename', s, e, not e)]
    s, e, _ = timed(lambda: os.ftruncate(fds[call, p], MB + 100))
    return [('ftruncate', s, e, not e)]


class Fresh:
    """A new mount made during the halt, and the first stat() on it."""

    def __init__(self, call, p):
        self.path = work / ('c/%s-%d' % (call, p))
        self.path.mkdir()
        self.logp = work / ('c/%s-%d.log' % (call, p))
        order = [HALT] + [i for i in ids if i != HALT] if call == 'mount_halted_first' else ids
        self.endpoints = [c.ep(i) for i in order]
        self.p = None

    def run(self, call, p, targets):
        t = time.monotonic()
        with open(self.logp, 'w') as log:
            self.p = subprocess.Popen([str(FUSE), *self.endpoints, str(self.path), '-f'], stdout=log,
                                      stderr=subprocess.STDOUT, env=env, **NO_COPY)
        up = False
        while time.monotonic() - t < CAP + 30 and self.p.poll() is None:
            text = self.logp.read_text(errors='replace')
            if 'fuse serving' in text and ' %s fuse' % self.path in Path('/proc/mounts').read_text():
                up = True
                break
            time.sleep(0.01)
        parts = [('mount', time.monotonic() - t, '' if up else 'exit=%s' % self.p.poll(), up)]
        if up:
            s, e, st = timed(lambda: os.stat(self.path / targets[call, p]))
            parts.append(('first_stat', s, e, bool(st) and st.st_size == SIZES[call]))
        return parts


def stacks(pid):
    try:
        out = subprocess.run([shutil.which('eu-stack') or 'eu-stack', '-p', str(pid)], capture_output=True, text=True,
                             timeout=20, **NO_COPY)
        return out.stdout[-20000:] or out.stderr[-2000:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return repr(e)


def run_pass(p, mounts, targets, halted_at, resume):
    jobs = []
    for call in only:
        rec = {'call': call, 'pass': p}
        if call in FRESH:
            m = Fresh(call, p)
            fresh_mounts.append(m)
            logp, off = m.logp, 0
            fn = (lambda m=m, call=call: m.run(call, p, targets))
        else:
            m = mounts[call]
            logp, off = m.logp, m.logp.stat().st_size
            fn = (lambda m=m, call=call: one(call, p, m.path, targets))
        go = threading.Event()

        def work_one(rec=rec, fn=fn, go=go):
            go.wait()
            rec['start_after_stop'] = round(time.monotonic() - halted_at, 3)
            rec['wall_start'] = time.time()
            try:
                rec['parts'] = [{'part': a, 's': round(b, 4), 'errno': d, 'ok': bool(e)} for a, b, d, e in fn()]
            except Exception as e:
                rec['harness_error'] = repr(e)
            rec['wall_end'] = time.time()

        t = threading.Thread(target=work_one, daemon=True)
        t.start()
        jobs.append({'rec': rec, 'thread': t, 'go': go, 'mount': m, 'logp': logp, 'off': off, 'sampled': 0})
        res['calls'].append(rec)
    for job in jobs:
        job['go'].set()
    t0 = time.monotonic()
    while any(j['thread'].is_alive() for j in jobs):
        el = time.monotonic() - t0
        for j in jobs:
            if j['thread'].is_alive() and j['sampled'] < 2 and el > (3.5, 12.0)[j['sampled']]:
                proc = j['mount'].p
                if proc:
                    (OUT / ('stack-%s-p%d-%d.txt' % (j['rec']['call'], p, j['sampled']))).write_text(stacks(proc.pid))
                j['sampled'] += 1
        if el > CAP:
            for j in jobs:
                if j['thread'].is_alive():
                    j['rec']['blocked_over_s'] = round(el, 1)
            resume('cap')
            break
        time.sleep(0.05)
    for j in jobs:
        j['thread'].join(timeout=CAP)
        if j['thread'].is_alive():
            j['rec']['never_returned'] = True
    for j in jobs:
        with open(j['logp'], 'rb') as f:
            f.seek(j['off'])
            j['rec']['log'] = f.read().decode(errors='replace').splitlines()[:150]


def resume(why):
    global stopped
    if stopped:
        os.kill(stopped, signal.SIGCONT)
        res['resumed'] = {'why': why, 'wall': time.time()}
        stopped = None


mounts = {}
try:
    for i in ids:
        c.start(i, join=None if i == 1 else 1, quota='8G')
        if N == 6 and i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
        if N == 6 and i > 3:
            c.wait_log(i, r'raft-host: up raft_id=%d n=%d formed' % (i - 1, i), timeout=60)
    (OUT / 'pids.json').write_text(json.dumps({i: c.procs[i].pid for i in ids}))
    c.wait_members(ids, N, timeout=120)
    assert all(c.node_id(i) == i for i in ids)
    if N == 6:
        c.wait_voters(ids, lambda i, v: voters_ok(i, v, 6), timeout=90)
    place_leaders(c, LEADERS[0], groups=(0,))
    place_leaders(c, LEADERS[1], groups=(2,))
    s = Mount(c, 1, 'setup')
    targets = setup(s.path)
    s.close()
    for call in only:
        if call in FRESH:
            continue
        m = mounts[call] = Mount(c, 1, 'm-' + call)
        warm = (m.path / targets[call, 1]).parent / 'warm'
        write_file(warm, payload('warm', 4 * MB))
        fd = os.open(warm, os.O_RDONLY)
        assert read_all(fd, 4 * MB) == payload('warm', 4 * MB)
        os.close(fd)
        for p in (1, 2):
            if call in ('read_cold', 'write_fsync', 'ftruncate') or (call == 'read_cached' and p == 1):
                flags = os.O_RDONLY if call.startswith('read') else os.O_WRONLY
                fds[call, p] = os.open(m.path / targets[call, p], flags)
        if call == 'read_cached':
            # both passes read the same file again, through the descriptor that has read it
            assert read_all(fds[call, 1], 4 * MB) == body(call, 1, 4 * MB)
            fds[call, 2] = fds[call, 1]
    time.sleep(3)  # let the setup's reports and session traffic finish before the halt
    placed = c.leader_placement(1)
    res['leaders_before'] = placed
    assert placed == {0: LEADERS[0], 2: LEADERS[1]}, placed
    stopped = c.procs[HALT].pid
    os.kill(stopped, signal.SIGSTOP)
    halted_at = time.monotonic()
    res['stop_wall'] = time.time()
    res['halted_state'] = Path('/proc/%d/stat' % stopped).read_text().rsplit(')', 1)[1].split()[0]
    time.sleep(1.0)
    run_pass(1, mounts, targets, halted_at, resume)
    if stopped:
        time.sleep(max(0.0, halted_at + SECOND - time.monotonic()))
        run_pass(2, mounts, targets, halted_at, resume)
    else:
        res['pass2'] = 'NOTRUN: the member was resumed at the cap'
    resume('end')
    res['verdict'] = 'RUN'
except Exception as e:
    res['error'] = repr(e)[-3000:]
finally:
    resume('finally')
    for key, fd in list(fds.items()):
        if key[0] == 'created':
            try:
                res['inodes']['creat']['new%d' % key[1]] = os.fstat(fd).st_ino
            except OSError:
                pass
    for fd in set(fds.values()):
        try:
            os.close(fd)
        except OSError as e:
            res.setdefault('close_errors', []).append(errno.errorcode.get(e.errno, str(e.errno)))
    for m in fresh_mounts:
        if m.p:
            subprocess.run([shutil.which('fusermount3'), '-u', str(m.path)], capture_output=True, **NO_COPY)
            try:
                m.p.wait(timeout=40)
            except subprocess.TimeoutExpired:
                m.p.kill()
                m.p.wait()
            if ' %s fuse' % m.path in Path('/proc/mounts').read_text():
                subprocess.run([shutil.which('fusermount3'), '-uz', str(m.path)], capture_output=True, **NO_COPY)
    try:
        c.stop_all()
    except Exception as e:
        res['stop_error'] = repr(e)[-2000:]
    res['notes'] = c.notes
    want = 'transport tcp (EFS_TRANSPORT=tcp)' if TRANSPORT == 'tcp' else 'transport rdma: rdma on'
    logs = sorted((work / 'c').glob('*.log'))
    res['transport_lines'] = {p.name: want in p.read_text(errors='replace') for p in logs}
    if res['verdict'] == 'RUN' and not (logs and all(res['transport_lines'].values())):
        res['verdict'] = 'NOTRUN'
        res['error'] = 'a log lacks the line: ' + want
    for p in logs:
        shutil.copy(p, OUT / p.name)
    (OUT / 'result.json').write_text(json.dumps(res, indent=1))
    if ' %s/' % work in Path('/proc/mounts').read_text():
        print('MOUNT LEFT under', work)

slow = sum(1 for r in res['calls'] for q in r.get('parts', []) if q['s'] > 3)
bad = sum(1 for r in res['calls'] for q in r.get('parts', []) if q['errno'] or not q['ok'])
print('%s %d %s %s calls=%d over3s=%d errno_or_wrong=%d %s %s'
      % (TRANSPORT, N, COND, res['verdict'], len(res['calls']), slow, bad, work, res.get('error', '')[:400]))

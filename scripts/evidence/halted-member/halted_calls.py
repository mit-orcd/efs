#!/usr/bin/env python3
"""python3 halted_calls.py <built tree> <members 3|6> <N1|N2|I1|I2|O1|O2|O3|D5> <out dir> [call ...]

What one ordinary call costs on a mount while one member is halted (SIGSTOP). One private cluster on one host, used
for one halt. The condition is the halted member's role and its number, and the group leaders are placed around it:

  N  it leads no group          I  it leads group 0, the group of every test file and directory (odd inode numbers)
  O  it leads group 2 (O3: 6 members only)   D5 (6 members) member 5, which has no metadata vote

The number matters: a client that has noted no leader asks member 1 first. With 6 members, member 1 has no vote in
group 2, so O1 does not exist.

Before the halt each call gets its own mount, through member 1: warmed by one 4 MiB write, fsync and read in its own
directory; the descriptors of read(), write(), ftruncate(), futimens() (utimens) and of the O_APPEND write() (append, on
a 1 MiB file, its fsync() timed apart) are opened then. 1 s after the SIGSTOP (EFS_HALT_FIRST_AT) all calls start
together (pass 1: the first call that mount's application makes in the halt); 20 s after the SIGSTOP, or when its
pass 1 has returned if that is later, each runs again on other targets (pass 2, same mount). The member is resumed
after every call has returned, or when one has run for CAP seconds (it is reported as blocked). Naming calls runs only
those.

Two further calls make new mounts: `mount` with the endpoints in member order and `mount_halted_first` with the halted
member first, each followed by a first stat(), at 1 s and again at 20 s. They run only when named, and never beside the
calls above: a process started while the harness holds descriptors on a stopped mount closes them in its exec, and the
flush each close sends waits on that mount, which delayed the new mount by seconds. For the same reason the stacks are
taken by a shell started before the first mount.

`election` is a control without mounts: after the stop each running member's raft-status is asked in turn, and the first
second at which one reports itself leader of a group in a term above the one before the stop is recorded (the member
logs rate-limit their election lines).

Per call: start (seconds after the SIGSTOP), seconds, errno, a check of what it returned, the lines its mount logged
while it ran and, when it was still running after 3.5 s and 12 s, its threads' stacks (eu-stack).
EFS_HALT_MEMBER_STACKS=1 samples the running members at the same moments (a control run, not a timed one).
EFS_HALT_SAMPLE_AT=a,b,... moves those moments (default 3.5,12).
EFS_HALT_ALSO=<2|3> halts that member too (3 members, not member 1): no quorum, the calls on member 1's mount.
EFS_HALT_LOOKUP_BYTES sets the size of the files open() and stat() are timed on (default 4096).
EFS_EVIDENCE_PORTS=lo-hi, EFS_TRANSPORT=tcp|rdma and EFS_RDMA_DEV are required. Linux, FUSE.
Build first: make all. The store tree (`work` in result.json) is left for the caller to delete.
"""
import errno, json, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
N, COND, OUT = int(sys.argv[2]), sys.argv[3], Path(sys.argv[4]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import FUSE, Cluster, Mount, NO_COPY, fuse_ok, payload, place_leaders, voters_ok  # noqa: E402
k33_daemons.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build

MB, CAP, SECOND = 1 << 20, 120.0, 20.0
FIRST = float(os.environ.get('EFS_HALT_FIRST_AT', '1'))  # seconds after the stop at which pass 1 starts
SAMPLE_AT = [float(x) for x in os.environ.get('EFS_HALT_SAMPLE_AT', '3.5,12').split(',')]  # call age, seconds
CALLS = ['open', 'creat', 'stat', 'readdir', 'read_cold', 'read_cached', 'write_fsync', 'unlink', 'rename', 'ftruncate',
         'utimens', 'append']
FRESH = ['mount', 'mount_halted_first']
only = sys.argv[5:] or CALLS
assert set(only) <= set(CALLS) or set(only) <= set(FRESH) or only == ['election'], only
ROLE, HALT = COND[0], int(COND[1:])
assert N in (3, 6) and (COND in ('D5', 'O3') and N == 6 or ROLE in 'NIO' and HALT in (1, 2))
assert not (N == 6 and COND == 'O1')
if N == 3:
    a, b = [i for i in (1, 2, 3) if i != HALT]
else:
    a, b = (2, 3) if HALT == 1 else (1, 3)
# leader of group 0, of group 2
LEADERS = {'N': (a, b), 'I': (HALT, b), 'O': (a, HALT), 'D': (1, 3)}[ROLE]
TRANSPORT = os.environ['EFS_TRANSPORT']
ALSO = int(os.environ.get('EFS_HALT_ALSO', '0'))  # a second member halted with the first: no quorum
assert not ALSO or (N == 3 and ALSO not in (HALT, 1))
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
         'rename': MB, 'ftruncate': 4 * MB, 'utimens': MB, 'append': MB, 'mount': 4096, 'mount_halted_first': 4096,
         'creat': 0}
SIZES['open'] = SIZES['stat'] = int(os.environ.get('EFS_HALT_LOOKUP_BYTES', '4096'))
res['sizes'] = {k: SIZES[k] for k in only if k in SIZES}


def setup(mnt):
    """Directories and targets of both passes, through a mount that is gone before the halt. Names are relative."""
    targets = {}
    for call in only if only != ['election'] else []:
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
    if call == 'utimens':  # futimens(): no name lookup in the timed call
        want = (1_000_000_000 + p) * 1_000_000_000
        s, e, _ = timed(lambda: os.utime(fds[call, p], ns=(want, want)))
        st = os.fstat(fds[call, p])
        return [('futimens', s, e, not e and st.st_mtime_ns == want)]
    if call == 'append':
        s, e, n = timed(lambda: os.write(fds[call, p], body('tail', p, MB)))
        s2, e2, _ = timed(lambda: os.fsync(fds[call, p]))
        size = os.fstat(fds[call, p]).st_size
        return [('append_write', s, e, n == MB), ('append_fsync', s2, e2, not e2 and size == 2 * MB)]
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


# Started before any descriptor on a mount exists, so nothing the harness starts during the halt inherits one.
sampler = subprocess.Popen(['/bin/sh', '-c', 'while read -r pid file; do timeout 20 eu-stack -p "$pid" > "$file" 2>&1 & '
                            'done; wait'], stdin=subprocess.PIPE, text=True, **NO_COPY)


def sample(pid, name):
    sampler.stdin.write('%d %s\n' % (pid, OUT / name))
    sampler.stdin.flush()


def leading(i):
    """{group: term} of the groups member i reports itself leader of."""
    rc, out = k33_daemons.mgmt(c.env, 'raft-status', c.ep(i))
    return {int(g): int(t) for g, t in re.findall(r'group (\d+) hosted=1 role=LEADER leader=-?\d+ term=(\d+)', out)}


def election(before, halted_at, seconds=12.0):
    """{group: [seconds after the stop, new leader]} for each group the halted member led."""
    lost = {g: t for g, (m, t) in before.items() if m == HALT}
    found, asked = {}, 0
    while lost.keys() - found.keys() and time.monotonic() - halted_at < seconds:
        for i in ids:
            if i == HALT:
                continue
            led = leading(i)
            asked += 1
            for g, t in led.items():
                if g in lost and t > lost[g] and g not in found:
                    found[g] = [round(time.monotonic() - halted_at, 3), i]
        time.sleep(0.05)
    return {'led_by_halted': sorted(lost), 'new_leader': found, 'asked': asked}


def run_calls(mounts, targets, halted_at, offsets):
    """Start each call when it is due (pass 1: 1 s after the stop; pass 2: 20 s after it, and for a call on an old
    mount after its pass 1 returned), sample the slow ones, and resume the member when the last one has returned."""
    waiting = [(due, p, call) for p, due in ((1, FIRST), (2, SECOND)) for call in only]
    running, first_done = [], set()
    while waiting or running:
        el = time.monotonic() - halted_at
        for job in list(waiting):
            due, p, call = job
            if el < due or (p == 2 and call not in FRESH and call not in first_done):
                continue
            waiting.remove(job)
            rec = {'call': call, 'pass': p}
            res['calls'].append(rec)
            if call in FRESH:
                m = Fresh(call, p)
                fresh_mounts.append(m)
                logp, off, fn = m.logp, 0, (lambda m=m, call=call, p=p: m.run(call, p, targets))
            else:
                m = mounts[call]
                logp, off = m.logp, m.logp.stat().st_size
                fn = (lambda m=m, call=call, p=p: one(call, p, m.path, targets))
                if p == 1:
                    rec['log_stop_to_start'] = slice_of(logp, offsets[call], off)[-20:]

            def work_one(rec=rec, fn=fn):
                rec['start_after_stop'] = round(time.monotonic() - halted_at, 3)
                rec['wall_start'] = time.time()
                try:
                    rec['parts'] = [{'part': a, 's': round(b, 4), 'errno': d, 'ok': bool(e)} for a, b, d, e in fn()]
                except Exception as e:
                    rec['harness_error'] = repr(e)
                rec['wall_end'] = time.time()

            t = threading.Thread(target=work_one, daemon=True)
            running.append({'rec': rec, 'thread': t, 'mount': m, 'logp': logp, 'off': off, 'sampled': 0,
                            'began': time.monotonic()})
            t.start()
        for j in list(running):
            age = time.monotonic() - j['began']
            if not j['thread'].is_alive():
                running.remove(j)
                j['rec']['log'] = slice_of(j['logp'], j['off'])[:150]
                if j['rec']['pass'] == 1:
                    first_done.add(j['rec']['call'])
                continue
            if j['sampled'] < len(SAMPLE_AT) and age > SAMPLE_AT[j['sampled']]:
                if j['mount'].p:
                    name = 'stack-%s-p%d-%d.txt' % (j['rec']['call'], j['rec']['pass'], j['sampled'])
                    pids = [(name, j['mount'].p.pid)]
                    if os.environ.get('EFS_HALT_MEMBER_STACKS'):
                        pids += [(name.replace('stack-', 'member%d-' % i), c.procs[i].pid) for i in ids if i != HALT]
                    for n, pid in pids:
                        sample(pid, n)
                j['sampled'] += 1
            if age > CAP and 'blocked_over_s' not in j['rec']:
                j['rec']['blocked_over_s'] = round(age, 1)
                resume('cap')
                res['not_started_at_cap'] = [(p, call) for _, p, call in waiting]
                waiting = []
            elif age > 2 * CAP:
                running.remove(j)
                j['rec']['never_returned'] = True
        time.sleep(0.01)
    resume('end')


def slice_of(logp, off, end=None):
    with open(logp, 'rb') as f:
        f.seek(off)
        return f.read(None if end is None else end - off).decode(errors='replace').splitlines()


def resume(why):
    global stopped
    if stopped:
        os.kill(stopped, signal.SIGCONT)
        if ALSO:
            os.kill(c.procs[ALSO].pid, signal.SIGCONT)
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
        if call in FRESH or call == 'election':
            continue
        m = mounts[call] = Mount(c, 1, 'm-' + call)
        warm = (m.path / targets[call, 1]).parent / 'warm'
        write_file(warm, payload('warm', 4 * MB))
        fd = os.open(warm, os.O_RDONLY)
        assert read_all(fd, 4 * MB) == payload('warm', 4 * MB)
        os.close(fd)
        for p in (1, 2):
            if call in ('read_cold', 'write_fsync', 'ftruncate', 'utimens', 'append') or (call == 'read_cached' and p == 1):
                flags = os.O_RDONLY if call.startswith('read') else os.O_WRONLY | (os.O_APPEND if call == 'append' else 0)
                fds[call, p] = os.open(m.path / targets[call, p], flags)
        if call == 'read_cached':
            # both passes read the same file again, through the descriptor that has read it
            assert read_all(fds[call, 1], 4 * MB) == body(call, 1, 4 * MB)
            fds[call, 2] = fds[call, 1]
    time.sleep(3)  # let the setup's reports and session traffic finish before the halt
    placed = c.leader_placement(1)
    res['leaders_before'] = placed
    assert placed == {0: LEADERS[0], 2: LEADERS[1]}, placed
    offsets = {call: m.logp.stat().st_size for call, m in mounts.items()}
    if only == ['election']:
        before = {g: (i, t) for i in ids for g, t in leading(i).items()}
        assert {g: i for g, (i, t) in before.items()} == placed, before
    stopped = c.procs[HALT].pid
    os.kill(stopped, signal.SIGSTOP)
    if ALSO:  # K204: a second member too, so that no quorum runs (3 members: the voters left are one of three)
        os.kill(c.procs[ALSO].pid, signal.SIGSTOP)
    halted_at = time.monotonic()
    res['stop_wall'] = time.time()
    res['halted_state'] = Path('/proc/%d/stat' % stopped).read_text().rsplit(')', 1)[1].split()[0]
    if only == ['election']:
        res['election'] = election(before, halted_at)
        resume('end')
        print('election', COND, res['election'])
    else:
        run_calls(mounts, targets, halted_at, offsets)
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
    sampler.stdin.close()
    sampler.wait(timeout=60)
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

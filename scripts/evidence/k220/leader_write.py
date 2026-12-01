#!/usr/bin/env python3
"""python3 leader_write.py <built tree> <stop|kill> <out dir>

K220: what each write() returns while the metadata leader of the file's group is stopped (SIGSTOP) or killed (SIGKILL).
One private three-member TCP cluster on one host: group 0 (the file's, odd inode) led by member 2, group 2 by member 3,
the mount through member 1. The caller's uid is whatever this process runs as: as is for a non-root writer, under
`unshare -Urm` for uid 0 inside the mount's user namespace.

One child process opens the file and write()s 4096 bytes in a loop, sequentially, going on after an error (a short
write() is followed by lseek() back to the last whole block). 3 s after its first write() the leader gets the signal.
The loop runs 45 s more; then (stop) the member is resumed, and 3 s later the writer is told to end: it calls fsync()
and close() and the file is read back through a new mount, where it must hold exactly the blocks whose write() returned
4096. If the writer has not ended 90 s after that, it is reported as blocked, the member is resumed or restarted, and
killed after another 60 s. The parent holds no descriptor on the mount.

New leader: the first time a running member reports itself leader of group 0 in a higher term (`efs-mgmt raft-status`,
asked every 50 ms). All times in result.json are seconds after the signal. calls.bin holds every call (see CALL).
EFS_K220_PACE_MS=n (the paced control): the writer pauses n ms after every write(), so that it never fills the client's
data cache and its write() has no data path to wait for.
EFS_EVIDENCE_PORTS=lo-hi is required. Linux, FUSE. Build first: make all. The store tree (`work`) is left to delete.
"""
import errno, json, mmap, multiprocessing, os, re, shutil, signal, struct, sys, tempfile, threading, time
from collections import Counter
from pathlib import Path

tree, FAULT, OUT = Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402
k33_daemons.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build

assert FAULT in ('stop', 'kill') and 'EFS_EVIDENCE_PORTS' in os.environ
assert fuse_ok(), 'FUSE unavailable'
B, MAGIC, VICTIM, QUOTA = 4096, 0x4b323230, 2, '32G'
BEFORE, AFTER, TAIL, CAP = 3.0, 45.0, 3.0, 90.0
MAX_BLOCKS = (24 << 30) // B  # keeps an unhindered writer inside the quota
CALL = struct.Struct('<ddi')  # start (monotonic s), seconds, bytes returned or -errno
PACE = float(os.environ.get('EFS_K220_PACE_MS', '0')) / 1000


def block(tail, n):
    return struct.pack('<QQ', MAGIC, n) + tail


def writer(path, tail, now, done, stop, calls_path, out):
    page = mmap.mmap(-1, B)  # page-aligned buffer: one FUSE write per write()
    page[:] = block(tail, 0)
    calls, n, r = bytearray(), 0, {}
    fd = os.open(path, os.O_WRONLY)
    while not stop.value and n < MAX_BLOCKS:
        struct.pack_into('<Q', page, 8, n)
        s = now.value = time.monotonic()
        try:
            got = os.write(fd, page)
        except OSError as e:
            got = -e.errno
        t = time.monotonic()
        now.value = 0.0
        calls += CALL.pack(s, t - s, got)
        if got == B:
            n += 1
            done.value = n
        elif got >= 0:
            os.lseek(fd, n * B, os.SEEK_SET)
        if PACE:
            time.sleep(PACE)
    r['blocks'], r['capped'] = n, n >= MAX_BLOCKS
    for name, fn in (('fsync', lambda: os.fsync(fd)), ('close', lambda: os.close(fd))):
        r[name + '_at'] = s = time.monotonic()
        try:
            fn()
            r[name] = [0, time.monotonic() - s]
        except OSError as e:
            r[name] = [errno.errorcode.get(e.errno, e.errno), time.monotonic() - s]
    Path(calls_path).write_bytes(calls)
    out.put(r)


def new_odd(parent, stem, is_dir):
    """A new entry with an odd inode number (group 0); a file inherits its directory's parity."""
    for k in range(64):
        p = parent / ('%s.%d' % (stem, k))
        if is_dir:
            os.mkdir(p)
        else:
            os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        st = os.stat(p)
        if st.st_ino & 1:
            return p, st
        os.rmdir(p) if is_dir else os.unlink(p)
    raise AssertionError('no odd inode')


def leading(i):
    """{group: term} of the groups member i reports itself leader of."""
    rc, out = k33_daemons.mgmt(c.env, 'raft-status', c.ep(i))
    return {int(g): int(t) for g, t in re.findall(r'group (\d+) hosted=1 role=LEADER leader=-?\d+ term=(\d+)', out)}


def watch(term, t0, ended):
    while not ended.is_set():
        for i in (1, 3):
            now = leading(i).get(0, 0)
            if now > term:
                res['new_leader'] = {'s': round(time.monotonic() - t0, 3), 'member': i, 'term': now}
                return
        time.sleep(0.05)


def summarize(calls, t0, marks, fsync_at):
    rows = [(s - t0, d, got) for s, d, got in CALL.iter_unpack(calls)]
    name = lambda got: 'ok' if got == B else errno.errorcode.get(-got, str(got)) if got < 0 else 'short'
    short = lambda x: {'start': round(x[0], 3), 's': round(x[1], 4), 'result': name(x[2])}
    ok_ends = [s + d for s, d, got in rows if got == B]
    out = {'calls': len(rows), 'results': dict(Counter(name(x[2]) for x in rows))}
    pre = [x for x in rows if x[0] + x[1] <= 0]
    last2 = [x for x in pre if x[0] >= -2]
    out['before'] = {'calls_per_s': round(len(last2) / 2.0, 1), 'longest_s': round(max(x[1] for x in pre), 4),
                     'results': dict(Counter(name(x[2]) for x in pre))}
    out['in_progress_at_signal'] = [short(x) for x in rows if x[0] <= 0 < x[0] + x[1]]
    after = [x for x in rows if x[0] + x[1] > 0]
    out['not_ok_or_over_100ms'] = [short(x) for x in after if x[2] != B or x[1] >= 0.1][:200]
    out['not_ok_or_over_100ms_count'] = sum(1 for x in after if x[2] != B or x[1] >= 0.1)
    out['longest_after'] = short(max(after, key=lambda x: x[1])) if after else None
    # the longest time with no write() returning 4096, among returns from the signal to the resume or window end
    pts = [max([0.0] + [e for e in ok_ends if e <= 0])] + [e for e in ok_ends if 0 < e <= AFTER] + [AFTER]
    gap, at = max((b - a, a) for a, b in zip(pts, pts[1:]))
    out['longest_without_an_ok_return'] = {'s': round(gap, 3), 'from': round(at, 3)}
    for label, (a, b) in marks.items():
        part = [x for x in rows if a <= x[0] < b]
        out[label] = {'from': round(a, 3), 'to': round(b, 3), 'calls_started': len(part),
                      'results': dict(Counter(name(x[2]) for x in part)),
                      'longest_s': round(max((x[1] for x in part), default=0), 4)}
    secs = {}
    for s, d, got in rows:
        k = int((s + d) // 1)
        secs.setdefault(k, [0, 0])[got != B] += 1
    out['returned_per_second'] = {k: secs.get(k, [0, 0]) for k in range(-3, int(fsync_at - t0) + 1)}
    return out


def check_file(path, tail, blocks):
    """The file holds exactly the blocks acknowledged, read through another mount."""
    r = {'size': os.stat(path).st_size, 'want_size': blocks * B}
    bad = n = 0
    with open(path, 'rb') as f:
        while True:
            got = f.read(1 << 20)
            if not got:
                break
            want = b''.join(block(tail, n + k) for k in range((len(got) + B - 1) // B))
            if got != want[:len(got)]:
                bad += 1
            n += len(got) // B
    r.update(blocks_read=n, wrong_mib=bad, ok=r['size'] == blocks * B and n == blocks and not bad)
    return r


OUT.mkdir(parents=True)
work = Path(tempfile.mkdtemp(prefix='efs-k220-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
res = {'fault': FAULT, 'uid': os.getuid(), 'pace_ms': PACE * 1000, 'tree': str(tree), 'work': str(work), 'verdict': 'NOTRUN'}
c = Cluster(work, 'c', [1, 2, 3], env)
proc = stopped = None
ended = threading.Event()
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota=QUOTA)
    c.wait_members((1, 2, 3), 3, timeout=120)
    assert all(c.node_id(i) == i for i in (1, 2, 3))
    place_leaders(c, VICTIM, groups=(0,))
    place_leaders(c, 3, groups=(2,))
    m = Mount(c, 1, 'm')
    d = new_odd(m.path, 'd', True)[0]
    path, st = new_odd(d, 'f', False)
    res.update(inode=st.st_ino, file_uid=st.st_uid)
    time.sleep(2)  # the setup's reports finish before the writer starts
    ctx = multiprocessing.get_context('fork')
    now, done, stop = (ctx.Value(kind, 0, lock=False) for kind in ('d', 'q', 'i'))
    out = ctx.Queue()
    tail = os.urandom(B - 16)
    proc = ctx.Process(target=writer, args=(path, tail, now, done, stop, OUT / 'calls.bin', out))
    proc.start()
    end = time.monotonic() + 30
    while not done.value:
        assert proc.is_alive() and time.monotonic() < end, 'no first write()'
        time.sleep(0.01)
    first = time.monotonic()
    placed = c.leader_placement(1)
    res['leaders_before'] = placed
    assert placed == {0: VICTIM, 2: 3}, placed
    term = leading(VICTIM)[0]
    time.sleep(max(0.0, first + BEFORE - time.monotonic()))
    pid = c.procs[VICTIM].pid
    if FAULT == 'kill':
        c.expect_exit(VICTIM)
    t0 = time.monotonic()
    os.kill(pid, signal.SIGSTOP if FAULT == 'stop' else signal.SIGKILL)
    if FAULT == 'stop':
        stopped = pid
    res.update(signal_wall=time.time(), blocks_at_signal=done.value, term_before=term)
    watcher = threading.Thread(target=watch, args=(term, t0, ended), daemon=True)
    watcher.start()
    time.sleep(max(0.0, t0 + 0.2 - time.monotonic()))
    res['victim_state'] = Path('/proc/%d/stat' % pid).read_text().rsplit(')', 1)[1].split()[0]
    time.sleep(max(0.0, t0 + AFTER - time.monotonic()))
    res['writer_running_at_window_end'] = now.value and round(now.value - t0, 3)  # start of a call still running
    if stopped:
        os.kill(stopped, signal.SIGCONT)
        stopped = None
        res['resumed_s'] = round(time.monotonic() - t0, 3)
    time.sleep(TAIL)
    stop.value = 1
    try:
        w = out.get(timeout=CAP)
    except Exception:
        res['blocked'] = {'s': round(time.monotonic() - t0, 3), 'in_call_since': now.value and round(now.value - t0, 3),
                          'stat': Path('/proc/%d/stat' % proc.pid).read_text().rsplit(')', 1)[1].split()[0]}
        if FAULT == 'kill':
            c.restart(VICTIM, quota=QUOTA)
        w = out.get(timeout=60)
    proc.join(30)
    ended.set()
    watcher.join(5)
    fsync_at = w.pop('fsync_at')
    w.pop('close_at')
    res['writer'] = dict(w, fsync_started_s=round(fsync_at - t0, 3))
    marks = {}
    if 'new_leader' in res:
        n = res['new_leader']['s']
        marks['signal_to_new_leader'] = (0.0, n)
        marks['new_leader_to_window_end'] = (n, AFTER)
    marks['after_window'] = (AFTER, fsync_at - t0)
    res.update(summarize((OUT / 'calls.bin').read_bytes(), t0, marks, fsync_at))
    res['verdict'] = 'RUN'
    try:
        r = Mount(c, 1, 'r')
        res['on_disk'] = check_file(r.path / path.relative_to(m.path), tail, w['blocks'])
    except (OSError, AssertionError) as e:
        res['on_disk'] = {'ok': False, 'error': repr(e)[-1500:]}
except BaseException as e:
    res['error'] = repr(e)[-3000:]
finally:
    ended.set()
    if stopped:
        os.kill(stopped, signal.SIGCONT)
    if proc and proc.is_alive():
        proc.kill()
    try:
        c.stop_all()
    except Exception as e:
        res['stop_error'] = repr(e)[-2000:]
    res['notes'] = c.notes
    logs = sorted((work / 'c').glob('*.log'))
    res['tcp_in_every_log'] = bool(logs) and all('transport tcp (EFS_TRANSPORT=tcp)' in p.read_text(errors='replace')
                                                 for p in logs)
    if not res['tcp_in_every_log'] and res['verdict'] == 'RUN':
        res['verdict'] = 'NOTRUN'
    for p in logs:
        shutil.copy(p, OUT / p.name)
    if ' %s/' % work in Path('/proc/mounts').read_text():
        res['mount_left'] = True
        print('MOUNT LEFT under', work)
    (OUT / 'result.json').write_text(json.dumps(res, indent=1))
print(res['verdict'], res.get('error', ''), 'leader', res.get('new_leader', {}).get('s'), res.get('results'),
      'gap', res.get('longest_without_an_ok_return'), 'longest', res.get('longest_after'),
      'fsync', res.get('writer', {}).get('fsync'), 'disk', res.get('on_disk', {}).get('ok'),
      'blocked' if 'blocked' in res else '')
sys.exit(0 if res['verdict'] == 'RUN' and res['on_disk']['ok'] else 1)  # 1 also keeps the stores

#!/usr/bin/env python3
"""python3 forced_prepare.py <built tree> after-abort-write | after-abort-truncate | after-abort-utimens |
after-abort-append | after-commit-write | stopped-write | stopped-truncate | stopped-utimens | stopped-append | stopped-scatter | list-utimens
| list-append [second | held]

K205: the two orders of a PREPARE sent twice, forced on six members (group 0 votes on 1,2,3 and group 2 on 2,3,4),
on one host, two mounts through member 1. Group 0 is led by member 2, which coordinates a REPORT and a truncate of
the file and forwards the other lanes' PREPAREs to member 3, the leader of group 2.

after-abort-*   B after ABORT. Member 3 applies the forwarded PREPARE and holds its reply; it is stopped; member 2 cuts
                the wait at the new leader and holds the second copy until recovery has recorded ABORT; the second copy
                then runs, and at the moment it has applied the second mount makes the same call on the same file.
after-abort-utimens is the same order for utimens(): the second copy writes its intent although ABORT is recorded
                (group 2 cannot read the verdict), the COMMIT meets the ABORT and the call runs again; both calls must
                return 0.
after-commit-*  A after COMMIT. Member 3 holds the forwarded PREPARE before dispatch and is stopped; the second copy
                commits at the new leader; member 3 resumes, leads group 2 again, and the held copy is released.
                A tree without the refusal in handler.c (the mutant) then applies it; this script runs both and prints
                which one happened.

stopped-*       The pair for before and after: member 3 holds the forwarded PREPARE before dispatch and is stopped until
                the call has returned. Needs no hook this change adds, so it runs on the tree without it. PASS: full
                count or 0, a new mount reads what that call wrote or cut, and member 2 cut a forwarded batch to member 3
                (without that cut the run proves nothing and fails); the duration is recorded.

stopped-utimens, stopped-append: the same pair for utimens() and for one 1 MiB write() on an O_APPEND descriptor
followed by fsync(). stopped-utimens requires the same cut as stopped-write, so on a tree without the utimens resend it
FAILs and still records the call. stopped-append requires none (nothing resends its reservation): what the call waited
on is read from the forward-slow lines (a tree patched by trace_forward.py). With `second` as third argument the second mount makes the
same call (utimens(), or a 4 KiB append and fsync()) again and again, 0.25 s apart, from the stop until the first call
has returned; every sample's start, errno and duration is printed. `held` is `second` with the other mount's
descriptor opened before the stop (futimens(); an O_APPEND descriptor), so no sample waits on a name lookup. list-*: the same call with no member stopped.
stopped-scatter: 4 KiB pwrite()s into chunks 0, 1 and 3 and one fsync(): a size report of three records, one for the
coordinator's group and two in one forwarded command.
EFS_K205_EVEN_INODE=1 makes f a file whose inode shard is even, so its append state is in group 2 (TARGET's).
EFS_K205_LATE=follower|leader (stopped-*) releases the held request later than the resume; EFS_K205_AFTER=<regex>
waits for a line member 3 logs after the release.
EFS_K205_HOLD=<offset>:<byte> (stopped-utimens, stopped-append, stopped-scatter) holds another forwarded request than the first batch:
1:41 REPORT_PUBLISH, 1:6 DECIDE, 2:7 a RESOLVE batch, 8:11 a publication PREPARE batch; the run is only that case if the
coordinator's forward-slow or forward-any line names that command, because another request can carry the byte.
The append cases' 1 MiB goes out as one request; EFS_K205_UNALIGNED=1 leaves the buffer as Python allocates it.
With EFS_K205_ALL_FORWARD=1 in the environment of a traced build, `forwards` lists every command a member forwarded
from the start of the measured call.

Every hold is a fifo; every wait is for a log line, a status answer or a returned call, except one: after-commit
takes the rows "before" the release once four samples a second apart agree. Prints one JSON line
`K205 forced {...}`: each call's count or errno and duration, the held and recovery lines, and for after-commit the
kinds of group 2's rows on member 3 that the release changed (kind 46 left out). verdict PASS: the second mount's
calls (and for after-commit the refusal, with no row changed and no recovery of that transaction) are as the
acceptance asks. EFS_K205_PORTS=lo-hi bounds
the listeners. Linux, FUSE. Build first: make all tests/faults/efsd."""
import faulthandler, json, os, re, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
case = sys.argv[2]
assert case in ('after-abort-write', 'after-abort-truncate', 'after-abort-utimens', 'after-abort-append',
                'after-commit-write', 'stopped-write', 'stopped-truncate',
                'stopped-utimens', 'stopped-append', 'list-utimens', 'list-append', 'stopped-scatter')
HELD = sys.argv[3:] == ['held']
SECOND = HELD or sys.argv[3:] == ['second']
assert not sys.argv[3:] or SECOND and case in ('stopped-utimens', 'stopped-append')
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

if os.environ.get('EFS_K205_PORTS'):
    first, last = (int(x) for x in os.environ['EFS_K205_PORTS'].split('-'))
    pool = iter(range(first, last + 1))

    def free_port(host=k.HOST, udp=False):
        for port in pool:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((host, port))
                except OSError:
                    continue
            return port
        raise AssertionError('EFS_K205_PORTS exhausted')

    k.free_port = free_port

assert k.fuse_ok(), 'FUSE unavailable'
IDS = (1, 2, 3, 4, 5, 6)
COORD, TARGET, THIRD = 2, 3, 4
MB, SIZE = 1 << 20, 8 << 20
SCATTER = tuple(i * MB // 8 + 4096 for i in (0, 1, 3))  # stopped-scatter's pwrite()s: chunk 0 in group 0, 1 and 3 in group 2
REPLY, RESEND = 'EFS_FAULT_PREPARE_HOLD_REPLY_FILE', 'EFS_FAULT_FWD_HOLD_RESEND_FILE'
MKFS_TYPE = 95  # EFS_MSG_RAFT_MKFS
SET_NS, SAMPLE_NS, REC = 1700000000000000001, 1600000000000000000, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k205f-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'c', IDS, env)
out = {'case': case, 'work': str(work)}
bad, armed, procs = [], [], []


def step(what):
    """Progress on stderr, so a run that stops short says where."""
    now = time.time()
    print(f'step {time.strftime("%H:%M:%S", time.gmtime(now))}.{int(now % 1 * 1000):03d} {what}', file=sys.stderr, flush=True)


def path(env_name, i):
    return work / f'{env_name.lower()}-{i}'


def arm(env_name, i):
    os.mkfifo(path(env_name, i))
    armed.append(path(env_name, i))


def release(fifo):
    """The writer's open returns once the held thread has the fifo open (it logs `held` just before it opens);
    the path goes before the close that lets the thread on, so a later PREPARE finds no gate."""
    step(f'release {fifo.name}')
    fd = os.open(fifo, os.O_WRONLY)
    fifo.unlink()
    os.close(fd)
    if fifo in armed:
        armed.remove(fifo)


def line(i, pattern, timeout=40):
    step(f'wait node {i}: {pattern}')
    c.wait_log(i, pattern, timeout=timeout)
    return re.search(r'[^\n]*(?:' + pattern + r')[^\n]*', c.last_run(i)).group(0)[:300]


def held_tx(i, env_name):
    line(i, f'host-fault: {env_name} held')
    return re.search(f'host-fault: {env_name} tx=([0-9a-f]{{32}})', c.last_run(i)).group(1)


def anywhere(pattern, timeout=40):
    step(f'wait any: {pattern}')
    end = time.monotonic() + timeout
    while True:
        for i in IDS:
            m = re.search(r'[^\n]*(?:' + pattern + r')[^\n]*', c.last_run(i))
            if m:
                return i, m.group(0)[:300]
        assert time.monotonic() < end, f'no member logged {pattern!r}'
        time.sleep(.05)


def leader(g, asked):
    rc, text = k.mgmt(c.env, 'raft-status', c.ep(asked))
    m = re.search(rf'group {g} hosted=1 role=\w+ leader=(-?\d+)', text)
    assert rc == 0 and m, text
    return int(m.group(1)) + 1  # raft id -> node id; 0: none


def lead(g, node, running):
    """Move group g to `node` with a member stopped: `status` needs every member, so ask the voters that run."""
    end = time.monotonic() + 30
    while True:
        step(f'leader of group {g}')
        now = leader(g, node)
        step(f'  it is {now}')
        if now == node:
            return
        if now in running:
            k.mgmt(c.env, 'raft-step-down', c.ep(now), str(g), str(node))
        assert time.monotonic() < end, f'group {g} did not move to {node}'
        time.sleep(.2)


# The measured call runs in a process of its own: this one must hold no descriptor on a mount, because each child it
# starts (efs-mgmt) closes its copy at exec, and that close waits for the very publication a hold keeps open.
CHILD = r'''
import errno, hashlib, json, mmap, os, sys, time
path, op, arg = sys.argv[1], sys.argv[2], sys.argv[3]
data = op in ('write', 'append', 'scatter')
body = hashlib.shake_256(arg.encode()).digest({'write': SIZE, 'scatter': REC}.get(op, 1 << 20)) if data else b''
# An unaligned 1 MiB buffer reaches the mount as two requests, so two appends, and another mount's record can land
# between them (one request is the atomicity unit). The append cases write from a page-aligned one.
if op == 'append' and not os.environ.get('EFS_K205_UNALIGNED'):
    page = mmap.mmap(-1, len(body))
    page.write(body)
    body = page
r = {}
t = time.monotonic()
fd = -1 if op == 'utimens' else os.open(path, os.O_WRONLY | (os.O_APPEND if op == 'append' else 0))
r['open_s'] = round(time.monotonic() - t, 3)
t = time.monotonic()
try:
    if data:
        if op == 'scatter':
            r['write'] = sum(os.pwrite(fd, body, at) for at in SCATTER)
        else:
            r['write'] = os.write(fd, body) if op == 'append' else os.pwrite(fd, body, 0)
        r['write_s'] = round(time.monotonic() - t, 3)
        os.fsync(fd)
        r['fsync'] = 0
    elif op == 'utimens':
        os.utime(path, ns=(int(arg), int(arg)))
        r['utimens'] = 0
    else:
        os.ftruncate(fd, int(arg))
        r['ftruncate'] = 0
except OSError as e:
    r['errno'] = errno.errorcode.get(e.errno, e.errno)
r['seconds'] = round(time.monotonic() - t, 3)
try:
    if fd >= 0:
        os.close(fd)
except OSError as e:
    r['close_errno'] = errno.errorcode.get(e.errno, e.errno)
print(json.dumps(r))
'''.replace('SIZE', str(SIZE)).replace('REC', str(REC)).replace('SCATTER', str(SCATTER))

# The second mount's calls while the first one waits, until `stop` exists; one JSON line each.
SAMPLER = r'''
import errno, hashlib, json, os, sys, time
path, op, stop = sys.argv[1:4]
held = None
if len(sys.argv) > 4:  # open now, start the samples when argv[4] appears
    held = os.open(path, os.O_WRONLY | (os.O_APPEND if op == 'append' else 0))
    open(sys.argv[4] + '.ready', 'w').close()
    while not os.path.exists(sys.argv[4]):
        time.sleep(.01)
start, n = time.monotonic(), 0
while not os.path.exists(stop):
    n += 1
    t = time.monotonic()
    r = {'n': n, 'at': round(t - start, 3)}
    try:
        if op == 'utimens':
            os.utime(path if held is None else held, ns=(SAMPLE_NS + n, SAMPLE_NS + n))
        else:
            fd = held
            if fd is None:
                fd = os.open(path, os.O_WRONLY | os.O_APPEND)
                r['open_s'] = round(time.monotonic() - t, 3)
            try:
                r['write'] = os.write(fd, hashlib.shake_256(b's%d' % n).digest(REC))
                os.fsync(fd)
            finally:
                if held is None:
                    os.close(fd)
    except OSError as e:
        r['errno'] = errno.errorcode.get(e.errno, e.errno)
    r['seconds'] = round(time.monotonic() - t, 3)
    print(json.dumps(r), flush=True)
    time.sleep(.25)
'''.replace('SAMPLE_NS', str(SAMPLE_NS)).replace('REC', str(REC))


def call(name, mount, op, arg):
    """One write()+fsync() of payload `arg` (append: on an O_APPEND descriptor), utimens() to `arg` ns, or
    ftruncate() to `arg`, on f from `mount`."""
    out[name] = {'returned': False}
    step(f'start {name}: {op} {arg}')
    p = subprocess.Popen([sys.executable, '-c', CHILD, str(mount.path / 'f'), op, str(arg)],
                         stdout=subprocess.PIPE, text=True)
    procs.append(p)
    return p


def done(p, name, timeout=90):
    step(f'join {name}')
    text, _ = p.communicate(timeout=timeout)
    assert p.returncode == 0, f'{name} child: exit {p.returncode}'
    out[name] = dict(json.loads(text), returned=True)


op_key = {'truncate': 'ftruncate', 'utimens': 'utimens'}


def full(name, op, want):
    r = out[name]
    count = {'write': want, 'append': MB, 'scatter': len(SCATTER) * REC}.get(op)
    ok = 'errno' not in r and 'close_errno' not in r and (r.get('write') == count and r.get('fsync') == 0
                                                          if count else r.get(op_key[op]) == 0)
    if not ok:
        bad.append(f'{name}: {r}')


def caught_up(i, g=2):
    """Member i has applied all that the group's leader, as the coordinator names it, had committed when asked."""
    end, want = time.monotonic() + 40, None
    while want is None or k.kv_position(c, i, g)[0] < want:
        led = leader(g, COORD) if want is None else 0  # 0: no leader named yet
        want = k.kv_position(c, led, g)[1] if led else want
        assert time.monotonic() < end, f'member {i} did not apply group {g} up to {want}'
        time.sleep(.05)


def rows(i, g=2):
    """{kind: 'count=.. digest=..'} of group g on member i, without kind 46: the background packing pass applies one
    entry a second to it on an idle cluster."""
    rc, text = k.mgmt(c.env, 'kvdigest', c.ep(i), str(g))
    assert rc == 0, text
    return {x.split()[1]: x.split(' ', 2)[2] for x in text.splitlines() if x.startswith('kind ') and x.split()[1] != '46'}


def settled(i, g=2):
    """rows() once four samples a second apart agree (the recovery pass runs once a second)."""
    end, last, same = time.monotonic() + 40, None, 0
    while same < 3:
        now = rows(i, g)
        same = same + 1 if now == last else 0
        last = now
        assert time.monotonic() < end, f'group {g} never stood still: {now}'
        time.sleep(1)
    return last


def changed(before, after):
    return {x: [before.get(x), after.get(x)] for x in sorted(set(before) | set(after), key=int)
            if before.get(x) != after.get(x)}


faulthandler.dump_traceback_later(180, repeat=True)
try:
    for i in IDS:
        extra = {REPLY: str(path(REPLY, i)), RESEND: str(path(RESEND, i))}
        if i == TARGET:
            extra['EFS_FAULT_HOLD_REQUEST_FILE'] = str(work / 'gate')
        c.start(i, join=None if i == 1 else 1, quota='4G', extra_env=extra)
        if i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
        if i > 3:
            c.wait_log(i, r'raft-host: up raft_id=%d n=%d formed' % (i - 1, i), timeout=60)
    c.wait_members(IDS, 6, timeout=120)
    assert all(c.node_id(i) == i for i in IDS)
    c.wait_voters(IDS, lambda i, v: k.voters_ok(i, v, 6), timeout=90)
    k.place_leaders(c, COORD, groups=(0,))
    k.place_leaders(c, TARGET, groups=(2,))
    a, b = k.Mount(c, 1, 'mnt'), k.Mount(c, 1, 'mnt2')
    first_body, base, second_body = k.payload('a', SIZE), k.payload('b', SIZE), k.payload('c', SIZE)
    if os.environ.get('EFS_K205_EVEN_INODE'):  # f is a symlink to a file in an even inode shard: group 2, led by TARGET
        for n in range(64):
            (a.path / f'd{n}').mkdir()
            (a.path / f'd{n}' / 'f').write_bytes(b'')
            if os.stat(a.path / f'd{n}' / 'f').st_ino & 1 == 0:
                os.symlink(f'd{n}/f', a.path / 'f')
                break
        else:
            raise AssertionError('no even inode in 64 directories')
    with open(a.path / 'f', 'wb') as f:
        f.write(base)
        f.flush()
        os.fsync(f.fileno())
    os.stat(b.path / 'f')
    placed = c.leader_placement(1)
    assert placed == {0: COORD, 2: TARGET}, placed
    op = case.rsplit('-', 1)[1]
    first_arg = {'write': 'a', 'append': 'a', 'scatter': 'a', 'truncate': 100, 'utimens': SET_NS}[op]
    base_mtime = os.stat(a.path / 'f').st_mtime_ns
    seen = {i: len(c.last_run(i)) for i in IDS}

    if case.startswith('after-abort'):
        arm(REPLY, TARGET)
        arm(RESEND, COORD)
        t1 = call('first', a, op, first_arg)
        tx = held_tx(TARGET, REPLY)
        c.procs[TARGET].send_signal(signal.SIGSTOP)
        out['tx'] = tx
        out['cut'] = line(COORD, r'forward-cut cmd=(5|88) .*why=\w+')
        assert held_tx(COORD, RESEND) == tx, 'the second copy held is another transaction'
        out['abort'] = anywhere(rf'txn-recover .*-> ABORT .*tx={tx}')
        lead(2, THIRD, (COORD, THIRD))
        arm(REPLY, THIRD)
        release(path(RESEND, COORD))
        assert held_tx(THIRD, REPLY) == tx, 'the copy that applied is another transaction'
        applied = time.monotonic()
        out['b_applied'] = line(THIRD, f'host-fault: {REPLY} held')
        t2 = call('second', b, op, {'write': 'c', 'append': 'c', 'truncate': 50, 'utimens': SET_NS + 1}[op])
        release(path(REPLY, THIRD))
        done(t2, 'second')
        out['second_done_after_apply_s'] = round(time.monotonic() - applied, 3)
        done(t1, 'first')
        if op in ('utimens', 'append'):  # its resent copy met the ABORT, so the call runs again and returns 0
            full('first', op, SIZE)
        full('second', op, SIZE)
        c.procs[TARGET].send_signal(signal.SIGCONT)
        release(path(REPLY, TARGET))
        out['holds'] = {i: len(re.findall(r'host-fault: EFS_FAULT_\w+ held', c.last_run(i))) for i in IDS}
        out['recovery_lines'] = [anywhere_line[:300] for i in IDS for anywhere_line in
                                 re.findall(rf'[^\n]*txn-recover [^\n]*{tx}[^\n]*', c.last_run(i))]
    elif case.startswith('list'):
        t1 = call('first', a, op, first_arg)
        done(t1, 'first')
        full('first', op, SIZE)
    else:
        gate_fifo = work / 'first-copy'
        os.mkfifo(gate_fifo)
        # Byte 1 is the command tag, 88 for a batch. Not byte 2 (the inner tag 5): in a mount's own PUT-ticket
        # admission to this member it is the first byte of the session id, so one mount in 128 was held there.
        held = os.environ.get('EFS_K205_HOLD') if op in ('utimens', 'append', 'scatter') else None
        offset, byte = (held or '1:88').split(':')
        out['hold'] = f'{offset}:{byte}'
        if SECOND:
            stop, go = work / 'second-stop', work / 'second-go'
            argv = [sys.executable, '-c', SAMPLER, str(b.path / 'f'), op, str(stop)]
            if HELD:
                sampler = subprocess.Popen(argv + [str(go)], stdout=subprocess.PIPE, text=True)
                procs.append(sampler)
                end = time.monotonic() + 30
                while not os.path.exists(str(go) + '.ready'):
                    assert sampler.poll() is None and time.monotonic() < end, 'the second mount did not open f'
                    time.sleep(.01)
        (work / 'gate').write_text(f'{MKFS_TYPE} {offset} {byte} {gate_fifo}\n')
        t1 = call('first', a, op, first_arg)
        line(TARGET, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=%d' % MKFS_TYPE)
        armed.append(gate_fifo)
        c.procs[TARGET].send_signal(signal.SIGSTOP)
        if os.environ.get('EFS_K205_NO_QUORUM'):  # the second group-2 member too: no quorum, resumed after the call
            c.procs[THIRD].send_signal(signal.SIGSTOP)
        if HELD:
            go.touch()
        elif SECOND:
            sampler = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True)
            procs.append(sampler)
        if case.startswith('after-commit'):
            out['cut'] = line(COORD, r'forward-cut cmd=88 sub=5 group=2 to=%d .*why=\w+' % (TARGET - 1))
        done(t1, 'first')
        full('first', op, SIZE)
        if SECOND:
            stop.touch()  # the sample in flight may wait on the stopped member: it ends after SIGCONT
        if case.startswith('stopped'):
            out['cuts'] = [x[:200] for x in re.findall(r'[^\n]*forward-cut [^\n]*', c.last_run(COORD))]
            # The hold takes the first batch of any inner tag: only a cut PREPARE batch shows the call waited on it.
            if op in ('write', 'truncate', 'utimens') and not any(f'forward-cut cmd=88 sub=5 group=2 to={TARGET - 1} ' in x for x in out['cuts']):
                bad.append('no forward of a held batch was cut: nothing shows the call waited on it')
        c.procs[TARGET].send_signal(signal.SIGCONT)
        if os.environ.get('EFS_K205_NO_QUORUM'):
            c.procs[THIRD].send_signal(signal.SIGCONT)
    if case.startswith('stopped'):
        late = os.environ.get('EFS_K205_LATE')
        if late:  # release only once member 3 applied what group 2 committed; `leader`: and leads group 2 again
            caught_up(TARGET)
            if late == 'leader':
                lead(2, TARGET, (COORD, TARGET, THIRD))
        mark = len(c.last_run(TARGET))
        release(gate_fifo)
        after = os.environ.get('EFS_K205_AFTER')
        if after:  # wait for a line member 3 logs after the release, about the released copy
            step(f'wait node {TARGET} after the release: {after}')
            end = time.monotonic() + 30
            while not (m := re.search(r'[^\n]*(?:' + after + r')[^\n]*', c.last_run(TARGET)[mark:])):
                assert time.monotonic() < end, f'member {TARGET} logged no {after!r} after the release'
                time.sleep(.02)
            out['after'] = m.group(0)[:300]
        if SECOND:
            text, _ = sampler.communicate(timeout=90)
            assert sampler.returncode == 0, f'second mount sampler: exit {sampler.returncode}'
            out['samples'] = [json.loads(x) for x in text.splitlines()]
    elif case.startswith('after-commit'):
        caught_up(TARGET)
        lead(2, TARGET, (COORD, TARGET, THIRD))
        before = settled(TARGET)
        arm(REPLY, TARGET)  # only a copy that is dispatched and applies reaches it
        recovered = lambda tx: [m for i in IDS for m in re.findall(rf'[^\n]*txn-recover [^\n]*tx={tx}', c.last_run(i))]
        everyone = lambda: [m for i in IDS for m in re.findall(r'[^\n]*txn-recover [^\n]*', c.last_run(i))]
        earlier = set(everyone())
        release(gate_fifo)
        end = time.monotonic() + 30
        while not re.search(rf'forwarded PREPARE refused|host-fault: {REPLY} held', c.last_run(TARGET)):
            assert time.monotonic() < end, 'the held copy was neither refused nor applied'
            time.sleep(.02)
        refused = re.search(r'[^\n]*forwarded PREPARE refused[^\n]*tx=([0-9a-f]{32})', c.last_run(TARGET))
        out['refused'] = refused.group(0)[:300] if refused else None
        if refused:
            tx = out['tx'] = refused.group(1)
            path(REPLY, TARGET).unlink()
            armed.remove(path(REPLY, TARGET))
            out['rows_changed'] = changed(before, settled(TARGET))
            out['new_recovery_lines'] = [x[:300] for x in set(recovered(tx)) - earlier]
            if out['rows_changed'] or out['new_recovery_lines']:
                bad.append('the group changed after a refused copy')
            t2 = call('second', b, op, 'c')
            done(t2, 'second')
        else:
            tx = out['tx'] = held_tx(TARGET, REPLY)
            out['rows_changed'] = changed(before, rows(TARGET))
            t2 = call('second', b, op, 'c')
            release(path(REPLY, TARGET))
            done(t2, 'second')
            # A late copy of a published record writes no stage (K209), so recovery may have nothing to do: recorded.
            out['rows_left'] = changed(before, settled(TARGET))
            out['new_recovery_lines'] = [x[:300] for x in set(recovered(tx)) - earlier]
            bad.append('the held copy was dispatched: no refusal')
        full('second', op, SIZE)
    out['forwards'] = [f'n{i} {x}'[:200] for i in IDS for x in
                       re.findall(r'[^\n]*forward-any [^\n]*', c.last_run(i)[seen[i]:])]
    step('read back')
    if case.startswith('stopped') and op in ('write', 'truncate'):
        # no second call: a call that failed may leave the old bytes, one that succeeded may not
        second_body = first_body if out['first'].get('fsync') == 0 else base
    check = k.Mount(c, 1, 'fresh')
    data = (check.path / 'f').read_bytes()
    out['size'] = len(data)
    samples = out.get('samples', [])
    if op == 'utimens':
        out['mtime_ns'], out['base_mtime_ns'] = os.stat(check.path / 'f').st_mtime_ns, base_mtime
        asked = {SAMPLE_NS + x['n'] for x in samples} | {SET_NS, base_mtime} | ({SET_NS + 1} if case == 'after-abort-utimens' else set())
        done_ok = 'errno' not in out['first'] or any('errno' not in x for x in samples)
        if data != base or out['mtime_ns'] not in asked or done_ok and out['mtime_ns'] == base_mtime:
            bad.append(f'read-back: size {len(data)}, mtime {out["mtime_ns"]}')
    elif op == 'append':
        records = {k.payload('a', MB): 'first'}
        records.update({k.payload(f's{x["n"]}', REC): x['n'] for x in samples})
        if case == 'after-abort-append':
            records[k.payload('c', MB)] = 'second'
        at, found = SIZE, []
        while at < len(data):
            for rec, name in records.items():
                if data[at:at + len(rec)] == rec:
                    found.append(name)
                    at += len(rec)
                    break
            else:
                zeros = len(data) - at - len(data[at:].lstrip(b'\0'))
                found.append(f'zeros:{zeros}' if zeros else f'unknown@{at}')
                at += zeros or len(data)
        out['appended'] = found
        if any(str(x).startswith(('zeros', 'unknown')) for x in found):  # where each record is, and the bytes past base
            out['record_at'] = {str(name): [data.find(rec[:64], SIZE), data.find(rec[-64:], SIZE)]
                                for rec, name in records.items()}
            (c.dir / 'tail.log').write_bytes(data[SIZE:])
        must = [x['n'] for x in samples if 'errno' not in x] + (['first'] if out['first'].get('fsync') == 0 else [])
        if case == 'after-abort-append':
            must.append('second')
        if data[:SIZE] != base or any(found.count(x) != 1 for x in must) or \
                any(str(x).startswith(('zeros', 'unknown')) or found.count(x) > 1 for x in found):
            bad.append(f'read-back: size {len(data)}, appended {found}, acknowledged {must}')
        # What the call stored beyond base: whether it is the head of what was written, and whether it changes once the
        # writer's mount has revoked its session (a failed part of the call taking effect later, D53).
        out['stored_beyond_base'] = len(data) - SIZE
        out['stored_is_head_of_first'] = k.payload('a', MB).startswith(data[SIZE:])
        if case.startswith('stopped'):
            a.close()
            b.close()
            later = (check.path / 'f').read_bytes()
            out['size_after_unmount'] = len(later)
            if later != data:
                bad.append(f'read-back: the file changed after the writer unmounted: {len(data)} -> {len(later)} bytes')
    elif op == 'scatter':
        want = bytearray(base)
        for at in SCATTER:
            want[at:at + REC] = k.payload('a', REC)
        if data != want and (out['first'].get('fsync') == 0 or len(data) != SIZE):
            bad.append(f'read-back: size {len(data)}, differs from every pwrite() applied')
    elif op == 'write':
        wrong = [n for n in range(len(data) // MB) if data[n * MB:(n + 1) * MB] not in
                 (first_body[n * MB:(n + 1) * MB], second_body[n * MB:(n + 1) * MB])]
        if len(data) != SIZE or wrong:
            bad.append(f'read-back: size {len(data)}, MiB neither writer wrote: {wrong}')
    elif data not in (((base[:100],) if out['first'].get('ftruncate') == 0 else (base[:100], base))
                      if case.startswith('stopped') else (base[:50], base[:100])):
        bad.append(f'read-back: size {len(data)}')
finally:
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    for fifo in list(armed):
        try:
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
    for p in procs:
        try:
            p.wait(timeout=45)
        except subprocess.TimeoutExpired:
            p.kill()
    keep = re.compile(r'forward-cut |forward-slow|forward-refused |forwarded PREPARE refused|host-fault: |txn-recover '
                      r'|report-receipt .*rc=-|became leader|leader steps down|marked down|inode-rpc-error|EFS_FAULT_HOLD')
    out['member_lines'] = {i: [x[:260] for x in (c.dir / f'n{i}.log').read_text(errors='replace').splitlines()
                               if keep.search(x)][-80:] for i in IDS if (c.dir / f'n{i}.log').exists()}
    done_all = 'size' in out
    out['verdict'] = 'BROKEN' if not done_all else 'FAIL' if bad else 'PASS'
    out['bad'] = bad
    print('K205 forced', json.dumps(out), flush=True)
    c.stop_all()
sys.exit(0 if out['verdict'] == 'PASS' else 1)

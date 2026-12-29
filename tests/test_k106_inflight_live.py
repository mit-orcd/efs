#!/usr/bin/env python3
"""K106 (a), live: how long does one request already in flight to a halted member wait before the client serves it elsewhere?

Per KIND: three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd) and a mount on node 1. Every daemon carries the
hold hook (EFS_FAULT_HOLD_REQUEST_FILE) for the KIND's request type: the first request of that type, wherever the client sent it, is held
inside the member before it is dispatched. The test stops that member with SIGSTOP (the connection stays open and silent, as for a
hung host), keeps it stopped until the operation returns or K106_MAXWAIT seconds (45, longer than the 30 s transport timeout) have passed,
then resumes it and lets the held first copy run late. Per kind it prints one line:
  K106 inflight KIND type=N node=M seconds=S result=ok|error:<what>|still-waiting|not-triggered
and, on result ok, checks the effect happened once (the late first copy meets the op-id receipt or is a read).
Usage: test_k106_inflight_live.py KIND... (no argument: every kind); with K106_EXPECT_VERDICTS=<n> a kind fails when it waited longer than n node-waiter verdicts.
Not in `make test-long` as a table run; the narrow gate scenarios are tests/test_k114_read_sites_live.py (getchunks, query, mkdir) and
`commit`, `report` and `reportrewrite` here with K106_EXPECT_VERDICTS=2. `reportlate` (by hand): as `report`, but the member
stays live with the REPORT held for K106_LATE seconds (3.5) before it stops. `reportlate` holds the first REPORT of any kind,
`reportlatesync` the first synchronous one (the caller with 8 s, past 3 s of which no verdict fits)."""
import os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]
MAXWAIT = float(os.environ.get('K106_MAXWAIT', 45))
# The node-waiter verdict (EFS_NODE_PROBE_MS + EFS_NODE_ADMISSION_MS, read from the source) is the longest the client waits on a silent
# member before it declares it down; the cut and the repeat's one reprobe are two such bounds, so n=2 is the gate, never a literal seconds.
_nc = (root / 'src/client/node_cache.c').read_text()
VERDICT = sum(int(re.search(r'#define\s+%s\s+(\d+)' % n, _nc).group(1)) for n in ('EFS_NODE_PROBE_MS', 'EFS_NODE_ADMISSION_MS')) / 1000
EXPECT_MAX = VERDICT * int(os.environ['K106_EXPECT_VERDICTS']) if os.environ.get('K106_EXPECT_VERDICTS') else None
DATA = bytes(range(251)) * 1100  # 276,100 bytes: a stripe with a fragment on every member

# kind -> (message type name, setup(m, rd) -> None, op(m, rd) -> value, check(m, rd, value) -> None)
KINDS = {}
# A data request goes to every member of the stripe at once: hold it on one member only (node 1, which leads no metadata group), so
# the other two answer and the stripe has its two fragments. A metadata request goes to one member, found by holding on all three.
SINGLE_HOLD = {'putchunk', 'putsegment', 'commit', 'read', 'readsegment', 'readpack'}


def kind(name, msg):
    def deco(f):
        KINDS[name] = (msg, f)
        return f
    return deco


@kind('stat', 'EFS_MSG_INODE_LOOKUP')
def k_stat(m, rd):
    (m.path / 'd').mkdir()
    (m.path / 'd' / 'f.txt').write_bytes(DATA)
    return lambda: os.stat(rd.path / 'd' / 'f.txt').st_size, lambda v: v == len(DATA)


@kind('readdir', 'EFS_MSG_INODE_READDIR')
def k_readdir(m, rd):
    (m.path / 'd').mkdir()
    for i in range(5):
        (m.path / 'd' / f'n{i}').write_bytes(b'x')
    return lambda: sorted(os.listdir(rd.path / 'd')), lambda v: v == [f'n{i}' for i in range(5)]


@kind('readlink', 'EFS_MSG_INODE_READLINK')
def k_readlink(m, rd):
    os.symlink('target-name', m.path / 'l')
    return lambda: os.readlink(rd.path / 'l'), lambda v: v == 'target-name'


@kind('create', 'EFS_MSG_INODE_CREATE')
def k_create(m, rd):  # mkdir(): a regular file's create is CREATE_RETAINED (createfile below)
    return lambda: (os.mkdir(m.path / 'new'), sorted(os.listdir(m.path)))[1], lambda v: v == ['new']


@kind('unlink', 'EFS_MSG_INODE_UNLINK')
def k_unlink(m, rd):
    (m.path / 'u').write_bytes(b'u')
    return lambda: (os.unlink(m.path / 'u'), sorted(os.listdir(m.path)))[1], lambda v: v == []


@kind('rename', 'EFS_MSG_INODE_RENAME_AT')
def k_rename(m, rd):
    (m.path / 'a').write_bytes(b'a')
    return lambda: (os.rename(m.path / 'a', m.path / 'b'), sorted(os.listdir(m.path)))[1], lambda v: v == ['b']


@kind('chmod', 'EFS_MSG_INODE_SETATTR')
def k_chmod(m, rd):
    (m.path / 'c').write_bytes(b'c')
    return lambda: (os.chmod(m.path / 'c', 0o600), os.stat(m.path / 'c').st_mode & 0o777)[1], lambda v: v == 0o600


@kind('createfile', 'EFS_MSG_CREATE_RETAINED')
def k_createfile(m, rd):
    def op():
        fd = os.open(m.path / 'new', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        os.close(fd)
        return sorted(os.listdir(m.path))
    return op, lambda v: v == ['new']


@kind('xattr', 'EFS_MSG_XATTR')
def k_xattr(m, rd):
    (m.path / 'x').write_bytes(b'x')
    return lambda: (os.setxattr(m.path / 'x', 'user.k', b'v'), os.getxattr(m.path / 'x', 'user.k'))[1], lambda v: v == b'v'


@kind('append', 'EFS_MSG_INODE_APPEND')
def k_append(m, rd):
    (m.path / 'ap').write_bytes(b'0123456789')

    def op():
        fd = os.open(m.path / 'ap', os.O_WRONLY | os.O_APPEND)
        try:
            os.write(fd, b'abc')
            os.fsync(fd)
        finally:
            os.close(fd)
        return (m.path / 'ap').read_bytes()
    return op, lambda v: v == b'0123456789abc'


@kind('link', 'EFS_MSG_INODE_LINK')
def k_link(m, rd):
    (m.path / 'h').write_bytes(b'h')
    return lambda: (os.link(m.path / 'h', m.path / 'h2'), os.stat(m.path / 'h').st_nlink)[1], lambda v: v == 2


def write_op(m, name, sync=True):
    def op():
        fd = os.open(m.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            os.write(fd, DATA)
            if sync:
                os.fsync(fd)
        finally:
            os.close(fd)
        return (m.path / name).read_bytes() == DATA
    return op


for _n, _t in (('ticket', 'EFS_MSG_RAFT_MKFS'), ('report', 'EFS_MSG_REPORT_CHUNKS'), ('commit', 'EFS_MSG_DATA_COMMIT'),
               ('putchunk', 'EFS_MSG_PUT_CHUNK')):
    def _mk(n=_n):
        def f(m, rd):
            return write_op(m, 'w-' + n), lambda v: v is True
        return f
    KINDS[_n] = (_t, _mk())


@kind('read', 'EFS_MSG_GET_CHUNK')
def k_read(m, rd):
    (m.path / 'r.bin').write_bytes(DATA)
    return lambda: (rd.path / 'r.bin').read_bytes() == DATA, lambda v: v is True


# GET_SEGMENT is the read of a file the packer has moved into a segment. The hold is on node 1 only and a read asks two of
# the three members, so several segments are built (a batch at a time): placement puts a data fragment of one of them on node 1.
SMALL = {f's{i}': DATA[i:i + 16384] for i in range(12)}
BATCH = 2


@kind('readsegment', 'EFS_MSG_GET_SEGMENT')
def k_readsegment(m, rd):
    def packed():  # the last packed_total of each (member, group, term)
        return sum({(i, g, t): int(n) for i in (1, 2, 3)
                    for g, t, n in re.findall(r'packer: group=(\d+) term=(\d+) .*?packed_total=(\d+)', m.cluster.last_run(i))}.values())
    names = list(SMALL)
    for at in range(0, len(names), BATCH):
        for n in names[at:at + BATCH]:
            (m.path / n).write_bytes(SMALL[n])
        end = time.monotonic() + 60
        while packed() < at + BATCH:  # this batch is in a segment before the next one is written
            assert time.monotonic() < end, 'the packer did not pack the small files'
            time.sleep(0.2)
    return (lambda: all((rd.path / n).read_bytes() == d for n, d in SMALL.items())), lambda v: v is True


# Sent only between members (the packer and the segment rebuild; a member that reads another's pack object): no mount call
# waits on one, so these two stay not-triggered here.
for _n, _t in (('putsegment', 'EFS_MSG_PUT_SEGMENT'), ('readpack', 'EFS_MSG_PACK_OBJECT_READ')):
    KINDS[_n] = (_t, lambda m, rd, n=_n: (write_op(m, 'w-' + n), lambda v: v is True))


# K106: the first REPORT with chunk records is held in a member, the member stops, the client cuts and repeats it; with the member
# still stopped the file is rewritten; the member resumes, is made leader again and runs the held first copy, which so reaches
# the publish path. The newer bytes must stand (K122).
NEWER = bytes(reversed(DATA))
NREC = 3  # chunk records DATA's REPORT carries: the hold matches this count, not an earlier REPORT without records
KINDS['reportrewrite'] = ('EFS_MSG_REPORT_CHUNKS', lambda m, rd: (write_op(m, 'w-reportrewrite'), lambda v: v is True))


LATE = float(os.environ.get('K106_LATE', 3.5))
for _n in ('reportlate', 'reportlatesync'):
    KINDS[_n] = ('EFS_MSG_REPORT_CHUNKS', lambda m, rd, n=_n: (write_op(m, 'w-' + n), lambda v: v is True))


def rewrite(m):
    fd = os.open(m.path / 'w-reportrewrite', os.O_WRONLY)
    try:
        os.pwrite(fd, NEWER, 0)
        os.fsync(fd)
    finally:
        os.close(fd)


def late_copy_ran(c, held):
    """The held REPORT reached the publish path after the resume: the same publication id has a receipt on the held member,
    past the release, with OK (ticket already published: no effect) or STALE (refused), and on the member that served the repeat."""
    pat = r'report-receipt id=(\S+) ino=\d+ nrec=\d+ how=\w+ rc=(-?\d+)'
    c.wait_log(held, r'EFS_FAULT_HOLD_REQUEST_FILE released[\s\S]*' + pat, timeout=30)
    late = re.findall(pat, c.last_run(held).split('EFS_FAULT_HOLD_REQUEST_FILE released')[-1])
    repeat = {i for n in (1, 2, 3) if n != held for i, _ in re.findall(pat, c.last_run(n))}
    hits = [(i, int(rc)) for i, rc in late if i in repeat]
    print(f'K106 late copy on node {held}: {hits or late}', flush=True)
    assert hits and all(rc in (0, -14) for _, rc in hits), ('the held REPORT did not reach apply', late, repeat)


def msg_type(work, name):
    """The value of a protocol.h constant expression, from the compiler."""
    src = work / 'layout.c'
    src.write_text('#include <stddef.h>\n#include <stdio.h>\n#include "efs/protocol.h"\n'
                   f'int main(void){{printf("%u",(unsigned)({name}));return 0;}}\n')
    subprocess.run(['cc', '-std=gnu11', '-I' + str(root / 'include'), str(src), '-o', str(work / 'layout')], check=True)
    return int(subprocess.run([str(work / 'layout')], check=True, capture_output=True, text=True).stdout)


def run(name):
    msg, setup = KINDS[name]
    work = Path(tempfile.mkdtemp(prefix=f'efs-k106i-{name}-', dir=os.environ.get('TMPDIR')))
    mtype = msg_type(work, msg)
    fifo = work / 'release'
    os.mkfifo(fifo)
    holds = {i: work / f'hold{i}' for i in (1, 2, 3)}
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_QUERY_REFRESH_MS'] = '2000'
    if name == 'reportrewrite':
        env['EFS_RECEIPT_TRACE'] = '1'  # a receipt line for every REPORT: late_copy_ran reads them
    if name == 'readsegment':
        env.update(EFS_FAULT_PACK_MIN_AGE_MS='500', EFS_FAULT_PACK_INTERVAL_MS='200')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    line = f'K106 inflight {name} type={mtype} node=- seconds=- result=not-triggered'
    ok = False
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(holds[i])})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        rd = k.Mount(c, 1, 'rd')  # a second mount: nothing cached, so a read goes to a member
        m.cluster = c
        op, check = setup(m, rd)
        at = '-1 0'  # any body
        if name == 'reportrewrite':
            at = f'{msg_type(work, "offsetof(struct efs_msg_report_chunks, count)")} {NREC}'
        if name == 'reportlatesync':  # the low byte of the flags word
            flags = msg_type(work, 'EFS_REPORT_F_SYNC | EFS_REPORT_F_SESSION | EFS_REPORT_F_PUBID')
            at = f'{msg_type(work, "offsetof(struct efs_msg_report_chunks, sync)")} {flags}'
        for i in ((1,) if name in SINGLE_HOLD else (1, 2, 3)):
            holds[i].write_text(f'{mtype} {at} {fifo}\n')
        res = {}

        def body():
            t0 = time.monotonic()
            try:
                res['value'] = op()
            except BaseException as e:  # noqa: BLE001 - reported below
                res['error'] = repr(e)
            res['seconds'] = time.monotonic() - t0
        t = threading.Thread(target=body)
        t.start()
        held = None
        end = time.monotonic() + 20
        while held is None and time.monotonic() < end and t.is_alive():
            for i in (1, 2, 3):
                if f'EFS_FAULT_HOLD_REQUEST_FILE holds type={mtype}' in c.last_run(i):
                    held = i
                    break
            time.sleep(0.05)
        if held is None:
            t.join(timeout=60)
            line = f'K106 inflight {name} type={mtype} node=- seconds={res.get("seconds", 0):.2f} result=not-triggered'
        else:
            for i in (1, 2, 3):
                if i != held:
                    holds[i].unlink(missing_ok=True)  # the other members must not hold a retry
            if name.startswith('reportlate'):
                time.sleep(LATE)  # the scenario's input: the halt comes this long after the member took the request
            c.procs[held].send_signal(signal.SIGSTOP)
            t0 = time.monotonic()
            t.join(timeout=MAXWAIT)
            if name == 'reportrewrite' and not t.is_alive() and 'error' not in res:
                rewrite(m)
            c.procs[held].send_signal(signal.SIGCONT)
            if name == 'reportrewrite':
                k.place_leaders(c, held, groups=(0, 2), timeout=30)  # a follower would only bounce the late copy
            if t.is_alive():
                t.join(timeout=60)
                result = 'still-waiting'
                secs = MAXWAIT
            else:
                secs = res['seconds']
                result = 'ok' if 'error' not in res and check(res.get('value')) else 'error:' + str(res.get('error', res.get('value')))
            line = f'K106 inflight {name} type={mtype} node={held} seconds={secs:.2f} result={result}'
            fd = os.open(fifo, os.O_WRONLY)  # let the held first copy run late
            os.close(fd)
            # the held copy's dispatch line is printed after its handler returned: the late copy has run (or met its receipt)
            c.wait_log(held, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=', timeout=30)
            if result == 'ok':
                if name == 'reportrewrite':
                    late_copy_ran(c, held)
                assert late_state_ok(name, rd, check), f'{name}: state wrong after the late first copy'
        ok = True
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        c.stop_all()
        if ok and not os.environ.get('K106_KEEP'):
            subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
        else:
            print(f'kept {work}', file=sys.stderr, flush=True)
    print(line, flush=True)
    if EXPECT_MAX is not None and (' result=ok' not in line or float(line.split('seconds=')[1].split()[0]) > float(EXPECT_MAX)):
        return 1
    return 0


WRITE_KINDS = ('ticket', 'report', 'reportlate', 'reportlatesync', 'commit', 'putchunk', 'putsegment')
META_KINDS = ('create', 'createfile', 'xattr', 'append', 'unlink', 'rename', 'chmod', 'link')


def late_state_ok(name, rd, check):
    """Read back through the second mount after the late first copy ran: a mutation applied once, written data intact."""
    if name in META_KINDS:
        return check(op_state(name, rd))
    if name == 'reportrewrite':
        return (rd.path / ('w-' + name)).read_bytes() == NEWER
    if name in WRITE_KINDS:
        return (rd.path / ('w-' + name)).read_bytes() == DATA
    return True


def op_state(name, m):
    if name in ('create', 'createfile'):
        return sorted(os.listdir(m.path))
    if name == 'xattr':
        return os.getxattr(m.path / 'x', 'user.k')
    if name == 'append':
        return (m.path / 'ap').read_bytes()
    if name == 'unlink':
        return sorted(os.listdir(m.path))
    if name == 'rename':
        return sorted(os.listdir(m.path))
    if name == 'chmod':
        return os.stat(m.path / 'c').st_mode & 0o777
    return os.stat(m.path / 'h').st_nlink


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    names = sys.argv[1:] or list(KINDS)
    rc = 0
    for n in names:
        assert n in KINDS, n
        rc |= run(n)
    return rc


if __name__ == '__main__':
    sys.exit(main())

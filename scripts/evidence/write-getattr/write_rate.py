#!/usr/bin/env python3
"""python3 write_rate.py <built tree> <out.json> <rate|count>

write() rate, and the GETATTR requests behind it, on one private three-member TCP cluster on one host. The caller's uid
is whatever this process runs as: run it as is for a non-root writer, under `unshare -Urm` for uid 0 inside the mount's
user namespace (members, mount and writers all inside).

Five cells, each on a new mount through member 1: 4 KiB x 1 process (25000 writes), 4 KiB x 8 (5000 each), 1 MiB x 1
(1024), 1 MiB x 8 (192 each), and 1 MiB x 1 from a buffer 16 bytes past a page boundary (`1mu`). The other buffers
start on a page boundary. Every process write()s sequentially to its own new file (odd inode: group 0, led by
member 1; group 2 led by member 2). Timed: from the first process's first write() to the last process's last return
(`write_s`), and to the last close() after fsync() (`total_s`). The first 16 bytes of each block name process and index.

`count` sets EFS_RPC_PROF=1 on the mount and EFS_READ_PROF=1 on the members, and reads the mount's counters before and
after the write() phase (it waits 2.1 s and stat()s a name that does not exist, which makes the mount print a line),
once more with the writers idle (what one probe costs), and each member's `ga=`/`ga_fwd=` line (printed every 1000
lookups plus GETATTRs) at the same moments. It also writes to a file that was unlinked while open. Rates of a `count`
run are not compared.

EFS_WR_REMOTE=<address:port> (K220): no cluster is made here; the mounts go to the member at that address, of a cluster
scripts/evidence/k220/net_members.py runs on another host (group 0 led by member 1, group 2 by member 2, checked).
EFS_TRANSPORT is then required, every mount log must name it, no member counter is read, and each cell records the bytes
this host's EFS_WR_NETDEV and EFS_RDMA_DEV port sent and received. EFS_WR_CELLS=4k:1,1m:8 picks cells.

EFS_WR_PERF=stat writes <out.json>.<size>-<procs>.stat (task-clock and context switches of the mount's process while
the write()s ran); =record writes .perf.data (cpu-clock at 4999 Hz and every 5th context switch, with call chains),
read by scripts/evidence/k220/perf_write.py. Rates of such a run are not compared.

EFS_EVIDENCE_PORTS=lo-hi is required. Linux, FUSE. Build first: make all. The store tree (`work`) is left to delete.
"""
import errno, json, mmap, multiprocessing, os, re, select, signal, socket, struct, subprocess, sys, tempfile, time
from pathlib import Path

tree, OUT, MODE = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402
k33_daemons.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build

assert MODE in ('rate', 'count') and 'EFS_EVIDENCE_PORTS' in os.environ
assert fuse_ok(), 'FUSE unavailable'
REMOTE = os.environ.get('EFS_WR_REMOTE')
PERF = os.environ.get('EFS_WR_PERF')  # stat or record: perf on the mount during each write() phase, files by <out.json>
assert PERF in (None, '', 'stat', 'record')
SWITCH_PERIOD = 5
# name, bytes per write(), processes, writes per process, buffer offset from a page boundary
CELLS = [('4k', 4096, 1, 25000, 0), ('4k', 4096, 8, 5000, 0), ('1m', 1 << 20, 1, 1024, 0),
         ('1m', 1 << 20, 8, 192, 0), ('1mu', 1 << 20, 1, 1024, 16)]
if os.environ.get('EFS_WR_CELLS'):
    pick = os.environ['EFS_WR_CELLS'].split(',')
    CELLS = [x for x in CELLS if '%s:%d' % (x[0], x[2]) in pick]
    assert len(CELLS) == len(pick), pick


class Remote:
    """A cluster on another host, as far as Mount and leader_placement() need one."""
    leader_placement = Cluster.leader_placement

    def __init__(self, work, endpoint, env):
        self.dir = work / 'c'
        self.dir.mkdir()
        self.endpoint, self.env, self.mounts, self.mount_logs, self.notes = endpoint, env, [], [], []

    def ep(self, i):
        assert i == 1
        return self.endpoint

    def check_alive(self):
        pass

    def stop_all(self):
        for m in self.mounts:
            m.close()


def wire():
    """Bytes sent and received since boot: the network device (not RDMA traffic) and the RDMA port (RDMA only)."""
    r = {}
    dev, ib = os.environ.get('EFS_WR_NETDEV'), os.environ.get('EFS_RDMA_DEV')
    if dev:
        for k in ('tx_bytes', 'rx_bytes'):
            r['net_' + k] = int(Path('/sys/class/net/%s/statistics/%s' % (dev, k)).read_text())
    if ib:
        for k in ('port_xmit_data', 'port_rcv_data'):  # in units of 4 bytes
            r['ib_' + k] = 4 * int(Path('/sys/class/infiniband/%s/ports/1/counters/%s' % (ib, k)).read_text())
    return r


def writer(path, size, count, off, k, gates, out):
    page = mmap.mmap(-1, size + 4096)
    buf = memoryview(page)[off:off + size]
    buf[:] = os.urandom(size)
    r = {'proc': k, 'written': 0}
    fd = os.open(path, os.O_WRONLY)
    try:
        gates[0].wait()
        gates[1].wait()
        r['t0'] = time.monotonic()
        for n in range(count):
            struct.pack_into('<QQ', buf, 0, k, n)
            got = os.write(fd, buf)
            if got != size:
                r['short'] = (n, got)
                break
            r['written'] += 1
        r['t1'] = time.monotonic()
        gates[2].wait()
        gates[3].wait()
        r['t2'] = time.monotonic()
        os.fsync(fd)
        os.close(fd)
        r['t3'] = time.monotonic()
    except OSError as e:
        r['errno'] = errno.errorcode.get(e.errno, str(e.errno))
        for g in gates:
            g.abort()
    out.put(r)


def new_odd(parent, stem, is_dir=False):
    """A new entry with an odd inode number (group 0); a file inherits its directory's parity."""
    for n in range(64):
        p = parent / ('%s.%d' % (stem, n))
        if is_dir:
            os.mkdir(p)
        else:
            os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        st = os.stat(p)
        if st.st_ino & 1:
            return p, st
        os.rmdir(p) if is_dir else os.unlink(p)
    raise AssertionError('no odd inode')


def probe(m, c, tag):
    """The mount's counters and each member's, now."""
    for n in range(10):
        before = m.text().count('RPC-PROF calls=')
        time.sleep(2.1)
        try:
            os.stat(m.path / ('absent-%s-%d' % (tag, n)))
        except FileNotFoundError:
            pass
        lines = re.findall(r'RPC-PROF calls=.*', m.text())
        if len(lines) > before:
            break
    else:
        raise AssertionError('no RPC-PROF line')
    got = {k: int(v) for k, v in re.findall(r'\b(\w+)=(\d+)', lines[-1])}
    got.update({k + '_us': int(v) for k, v in re.findall(r'\b(\w+)=\d+/(\d+)us', lines[-1])})
    members = {}
    for i in () if REMOTE else (1, 2, 3):
        prof = re.findall(r'read-prof:.*? ga=(\d+)/.*? ga_fwd=(\d+)', c.log(i))
        members[i] = [int(x) for x in prof[-1]] if prof else [0, 0]
    got['members_ga_gafwd'] = members
    return got


def perf(pid, out):
    """perf on the mount's process, enabled only between this call and the returned stop()."""
    rctl, wctl = os.pipe()
    rack, wack = os.pipe()
    if PERF == 'stat':
        what = ['stat', '-x,', '-o', out + '.stat', '-e', 'task-clock,context-switches']
    else:
        what = ['record', '-q', '-o', out + '.perf.data', '--call-graph=dwarf,8192', '-e', 'cpu-clock/freq=4999/',
                '-e', 'context-switches/period=%d/' % SWITCH_PERIOD]
    p = subprocess.Popen(['perf', *what, '-D', '-1', '--control=fd:%d,%d' % (rctl, wack), '-p', str(pid)],
                         pass_fds=(rctl, wack), stdout=open(out + '.perf.log', 'w'), stderr=subprocess.STDOUT)
    os.close(rctl)
    os.close(wack)

    def tell(word):
        os.write(wctl, word)
        assert select.select([rack], [], [], 60)[0] and os.read(rack, 64).startswith(b'ack'), (word, p.poll())

    tell(b'enable\n')

    def stop():
        tell(b'disable\n')
        p.send_signal(signal.SIGINT)
        p.wait(120)
        os.close(wctl)
        os.close(rack)
        assert os.path.getsize(out + ('.stat' if PERF == 'stat' else '.perf.data')) > 0, p.returncode
    return stop


def cell(c, name, size, procs, count, off):
    r = {'cell': '%s:%d' % (name, procs), 'size': size, 'procs': procs, 'per_proc': count, 'buffer_offset': off}
    m = Mount(c, 1, 'm-%s-%d' % (name, procs),
              env=dict(c.env, EFS_RPC_PROF='1') if MODE == 'count' else None)
    try:
        # a remote cluster outlives the run, so the directory's name is the run's own
        d = new_odd(m.path, 'd-%s-%d-%x' % (name, procs, time.time_ns()), True)[0]
        files = [new_odd(d, 'f%d' % k) for k in range(procs)]
        r['file_uid'], r['file_mode'] = files[0][1].st_uid, oct(files[0][1].st_mode)
        ctx = multiprocessing.get_context('fork')
        gates = [ctx.Barrier(procs + 1, timeout=600) for _ in range(4)]
        out = ctx.Queue()
        ps = [ctx.Process(target=writer, args=(f[0], size, count, off, k, gates, out)) for k, f in enumerate(files)]
        for p in ps:
            p.start()
        try:
            gates[0].wait()
            a = probe(m, c, 'a') if MODE == 'count' else None
            sent = wire()
            stop = perf(m.p.pid, '%s.%s-%d' % (OUT, name, procs)) if PERF else None
            gates[1].wait()
            gates[2].wait()
            if stop:
                stop()
            if MODE == 'count':
                b = probe(m, c, 'b')
                idle = probe(m, c, 'c')
                r['probe'] = {'before': a, 'after': b, 'idle': idle}
            gates[3].wait()
            after_writes = wire()
        finally:
            res = [out.get(timeout=700) for _ in ps]
            for p in ps:
                p.join(30)
        r['writers'] = sorted(res, key=lambda w: w['proc'])
        bad = [w for w in res if 'errno' in w or 'short' in w]
        assert not bad, bad
        writes = procs * count
        w_s = max(w['t1'] for w in res) - min(w['t0'] for w in res)
        # fsync()+close() of all processes, without the probes' waiting between the two phases
        t_s = w_s + max(w['t3'] for w in res) - min(w['t2'] for w in res)
        r.update(writes=writes, write_s=round(w_s, 4), writes_per_s=round(writes / w_s, 1),
                 mb_per_s=round(writes * size / w_s / 1e6, 2), total_s=round(t_s, 4),
                 mb_per_s_with_fsync=round(writes * size / t_s / 1e6, 2))
        for k, (p, _) in enumerate(files):
            assert os.stat(p).st_size == size * count, (p, os.stat(p).st_size)
            with open(p, 'rb') as f:
                f.seek(size * (count - 1))
                assert struct.unpack('<QQ', f.read(16)) == (k, count - 1), p
            os.unlink(p)
        r['content'] = 'size and last block of every file as written'
        # from before the first write() to the end of the write() phase (a count run: also its probes)
        r['wire_write_phase'] = {k: after_writes[k] - sent[k] for k in sent}
    finally:
        m.close()
    return r


def unlinked(c):
    """write(), fsync() and pread() on a descriptor whose only name was removed."""
    m = Mount(c, 1, 'm-unlinked')
    r = {}
    try:
        fd = os.open(m.path / 'gone', os.O_RDWR | os.O_CREAT, 0o644)
        os.unlink(m.path / 'gone')
        for call, fn in (('write', lambda: os.write(fd, b'x' * 4096)), ('fsync', lambda: os.fsync(fd)),
                         ('pread', lambda: os.pread(fd, 8192, 0) == b'x' * 4096), ('close', lambda: os.close(fd))):
            try:
                r[call] = fn()
            except OSError as e:
                r[call] = errno.errorcode.get(e.errno, str(e.errno))
    finally:
        m.close()
    return r


work = Path(tempfile.mkdtemp(prefix='efs-wr-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
if REMOTE:
    assert env.get('EFS_TRANSPORT') in ('tcp', 'rdma')
else:
    env['EFS_TRANSPORT'] = 'tcp'
if MODE == 'count':
    env['EFS_READ_PROF'] = '1'
res = {'mode': MODE, 'uid': os.getuid(), 'tree': str(tree), 'work': str(work), 'cells': [], 'verdict': 'NOTRUN'}
c = Remote(work, REMOTE, env) if REMOTE else Cluster(work, 'c', [1, 2, 3], env)
if REMOTE:
    res.update(remote=REMOTE, client_host=socket.gethostname(), transport=env['EFS_TRANSPORT'])
try:
    if not REMOTE:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_members((1, 2, 3), 3, timeout=120)
        place_leaders(c, 1, groups=(0,))
        place_leaders(c, 2, groups=(2,))
    res['leaders_before'] = c.leader_placement(1)
    assert res['leaders_before'] == {0: 1, 2: 2}, res['leaders_before']
    for spec in CELLS:
        res['cells'].append(cell(c, *spec))
        time.sleep(1)
    if MODE == 'count':
        res['unlinked_open'] = unlinked(c)
    res['leaders_after'] = c.leader_placement(1)
    if REMOTE:
        want = 'transport tcp (EFS_TRANSPORT=tcp)' if env['EFS_TRANSPORT'] == 'tcp' else 'transport rdma: rdma on'
        assert c.mount_logs and all(want in p.read_text(errors='replace') for p in c.mount_logs), want
        assert res['leaders_after'] == {0: 1, 2: 2}, res['leaders_after']
    res['verdict'] = 'RUN'
except BaseException as e:
    res['error'] = repr(e)[-3000:]
finally:
    c.stop_all()
    OUT.write_text(json.dumps(res, indent=1))
print(res['verdict'], res.get('error', ''), ' '.join('%s=%s' % (x['cell'], x.get('writes_per_s')) for x in res['cells']))
sys.exit(0 if res['verdict'] == 'RUN' else 1)

#!/usr/bin/env python3
"""K183 memory runs on one host, reusing scripts/soak.py unchanged.

    run.py long   TREE HELPERS WORK OUT SOURCE HOURS
    run.py stops  TREE HELPERS WORK OUT SOURCE HOURS
    run.py massif TREE HELPERS WORK OUT SOURCE SECONDS VG_EFSD
    run.py mount  TREE HELPERS WORK OUT SOURCE HOURS

TREE is the built source tree; HELPERS holds heapstat.so. Both modes drive the
soak's two writers and verifies, plus one rename/delete lane the soak lacks,
on ports 18600-18606. `long` is the soak's own run (five members, two mounts)
with a schedule scale that leaves no event: no server is ever stopped.
`stops` is the same run on ports 18700-18706 with members 1 and 4 stopped
alternately every K183_STOP_EVERY seconds (default 1200), clean stop and
SIGKILL in turn. There each rename/delete cycle runs in its own process with
the soak's 180 s churn deadline, and a failed cycle is recorded
(rename-delete-error) without ending the run.
`massif` is three members with member 1 (the build in VG_EFSD) under
valgrind massif and the soak's 180 s churn deadlines.
`mount` (K198) is the `long` run that watches mount 0, on port K183_PORT
(default 18700) onwards: its memory maps every 60 s. With K198_VG_FUSE (a
baseline-ISA efs-fuse) that mount runs under valgrind massif, with 180 s
deadlines and a snapshot every 10 minutes. Otherwise it runs natively; with
K198_META_MB its EFS_CLIENT_META_MB is lowered and EFS_STAGE_DBG set, and every
10 minutes gdb records the staging table's counts in OUT/table.log.

Added beside the soak's output: OUT/k183.jsonl (every 60 s each process's
VmRSS, VmHWM, VmSwap, threads, anonymous memory; each member's raft.log size and inode;
each member's raft-status), OUT/heap/<pid>.tsv (heapstat.c) and, every 10
minutes, each process's /proc smaps in OUT/smaps/<role>-<epoch>.gz.
"""
import gzip, json, os, re, signal, subprocess, sys, threading, time, traceback
from pathlib import Path

BODY = bytes(range(256)) * 16


def cycle(a, b):
    """create, write, fsync, rename, read back, delete."""
    fd = os.open(a, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        assert os.write(fd, BODY) == len(BODY)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.rename(a, b)
    assert b.read_bytes() == BODY, f'{b}: read back differs'
    os.unlink(b)
    assert not os.path.lexists(a) and not os.path.lexists(b)


def stop_schedule(seconds, every):
    """1 clean, 4 clean, 1 SIGKILL, 4 SIGKILL, ... one every `every` s, the
    last at least half an interval before the end."""
    return [dict(at=every * k, kind=('clean', 'clean', 'crash', 'crash')[(k - 1) % 4], victim=(1, 4)[(k - 1) % 2])
            for k in range(1, int((seconds - every / 2) // every) + 1)]


if sys.argv[1] == 'cycle':
    cycle(Path(sys.argv[2]), Path(sys.argv[3]))
    sys.exit(0)

mode, tree, helpers, work, out, source, length = sys.argv[1:8]
tree, helpers, work, out = (Path(p).resolve() for p in (tree, helpers, work, out))
PORT = int(os.environ.get('K183_PORT', 18600 if mode in ('long', 'massif') else 18700))
VG_FUSE = os.environ.get('K198_VG_FUSE') if mode == 'mount' else None
META_MB = os.environ.get('K198_META_MB') if mode == 'mount' else None
sys.path.insert(0, str(tree / 'scripts'))
import soak
import k33_daemons as K


def wrapper(name, real, massif=None):
    """A script that execs the real binary (same PID) with the heap helper,
    or the baseline-ISA build under massif for member 1."""
    path = work.with_name(work.name + f'.{name}.sh')
    text = '#!/bin/sh\n'
    if massif:
        text += ('case "$*" in *"/cluster/n1 "*) exec valgrind --tool=massif --fair-sched=try --time-unit=ms '
                 '--detailed-freq=5 --max-snapshots=200 --threshold=0.1 --depth=24 '
                 f'--massif-out-file={out}/massif.out.final --log-file={out}/valgrind.log {massif} "$@" ;; esac\n')
    if name == 'fuse' and VG_FUSE:
        text += ('case "$*" in *"/mnt-0 -f") exec valgrind --tool=massif --fair-sched=try --time-unit=ms '
                 '--detailed-freq=5 --max-snapshots=200 --threshold=0.1 --depth=24 '
                 f'--massif-out-file={out}/massif.out.final --log-file={out}/valgrind.log {VG_FUSE} "$@" ;; esac\n')
    if name == 'fuse' and META_MB:
        text += f'case "$*" in *"/mnt-0 -f") export EFS_CLIENT_META_MB={int(META_MB)} EFS_STAGE_DBG=1 ;; esac\n'
    text += f'exec env LD_PRELOAD={helpers}/heapstat.so HEAPSTAT_DIR={out}/heap {real} "$@"\n'
    path.write_text(text)
    path.chmod(0o755)
    return path


class Run(soak.Soak):
    def __init__(self, a):
        a.port_base = PORT  # soak.main() accepts only 19000-19993; this task's ports are 18600-18699
        super().__init__(a)
        (self.out / 'heap').mkdir()
        (self.out / 'smaps').mkdir()
        self.ticks = 0
        K.EFSD = wrapper('efsd', K.EFSD, massif=sys.argv[8] if mode == 'massif' else None)
        K.FUSE = wrapper('fuse', K.FUSE)
        if VG_FUSE:
            self.churning = True  # 180 s per operation: the profiled mount is many times slower
        self.ended = threading.Event()
        self.record = open(self.out / 'k183.jsonl', 'a', buffering=1)
        threading.Thread(target=self.observe, daemon=True).start()

    def observe(self):
        due = time.time()
        while not self.ended.wait(max(0, due - time.time())):
            due += 60
            try:
                self.observe_once()
            except Exception:
                self.record.write(json.dumps(dict(t=time.time(), kind='error', trace=traceback.format_exc())) + '\n')

    def put(self, **row):
        self.record.write(json.dumps(dict(t=round(time.time(), 1), **row)) + '\n')

    def observe_once(self):
        if not self.c:
            return
        procs = [(f'node-{i}', p) for i, p in list(self.c.procs.items())]
        procs += [(f'client-{i}', m.p) for i, m in enumerate(list(self.mounts))]
        maps, self.ticks = self.ticks % 10 == 0, self.ticks + 1
        if mode == 'mount' and maps and self.mounts:
            self.sample_table(self.mounts[0].p.pid)
        for role, p in procs:
            try:
                if maps or (mode == 'mount' and role == 'client-0'):
                    (self.out / 'smaps' / f'{role}-{time.time():.0f}.gz').write_bytes(
                        gzip.compress(Path(f'/proc/{p.pid}/smaps').read_bytes()))
                status = dict(re.findall(r'^(VmRSS|VmHWM|VmSwap|Threads):\s+(\d+)', Path(f'/proc/{p.pid}/status').read_text(), re.M))
                anon = re.search(r'^Anonymous:\s+(\d+)', Path(f'/proc/{p.pid}/smaps_rollup').read_text(), re.M)
                self.put(kind='proc', role=role, pid=p.pid, rss=int(status['VmRSS']), hwm=int(status['VmHWM']),
                         threads=int(status['Threads']), anon=int(anon[1]), swap=int(status['VmSwap']))
            except (FileNotFoundError, ProcessLookupError, KeyError):
                self.put(kind='gone', role=role, pid=p.pid)
        for i, p in list(self.c.procs.items()):
            try:
                st = (self.c.dir / f'n{i}/mdraft/log/raft.log').stat()
                self.put(kind='raftlog', node=i, size=st.st_size, ino=st.st_ino)
            except FileNotFoundError:
                self.put(kind='raftlog', node=i, size=None, ino=None)
            try:
                r = subprocess.run([str(soak.MGMT), 'raft-status', self.c.ep(i)], capture_output=True, text=True,
                                   timeout=30, env=self.env)
                self.put(kind='raft', node=i, rc=r.returncode, text=r.stdout + r.stderr)
            except subprocess.TimeoutExpired:
                self.put(kind='raft', node=i, rc=None, text='no answer in 30 s')

    def sample_table(self, pid):
        """A massif snapshot, or the staging table's counts read by gdb."""
        if VG_FUSE:
            cmd = ['vgdb', f'--pid={pid}', 'detailed_snapshot', f'{self.out}/massif.vgdb.{self.ticks // 10:02}']
        else:
            cmd = ['gdb', '-q', '-batch', '-p', str(pid), '-x', str(Path(__file__).with_name('table.gdb'))]
        began = time.time()
        q = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        with open(self.out / 'table.log', 'a') as f:
            f.write(json.dumps(dict(t=round(began, 1), seconds=round(time.time() - began, 2), rc=q.returncode,
                                    text=(q.stdout + q.stderr)[-1500:])) + '\n')

    def churn_lane(self):
        """cycle() on 64 names, mount 0."""
        k = 0
        try:
            while not self.stop.is_set():
                with self.mount_mu[0]:
                    if self.stop.is_set():
                        break
                    d = self.mounts[0].path
                    a, b = d / f'k183-new-{k % 64}', d / f'k183-ren-{k % 64}'
                    if mode == 'stops':
                        self.bounded_cycle(k, a, b)
                    else:
                        cycle(a, b)
                k += 1
                if k % 500 == 0:
                    self.note('rename-delete', cycles=k)
                self.stop.wait(self.a.pace)
        except BaseException:
            with self.mu:
                self.errors.append(traceback.format_exc())
            self.stop.set()
            self.note('first-failure', worker='rename-delete', trace=self.errors[-1])
        finally:
            self.note('rename-delete-end', cycles=k)

    def bounded_cycle(self, k, a, b):
        """cycle() in a child with a deadline, since a stop can hold a call. A
        failed cycle is recorded, its names removed, and the run goes on."""
        try:
            rc, text = self.command([sys.executable, __file__, 'cycle', str(a), str(b)],
                                    self.a.churn_deadline, 'rename-delete')
        except AssertionError as e:  # deadline
            rc, text = None, str(e)
        if rc == 0 or self.stop.is_set():
            return
        self.note('rename-delete-error', cycle=k, rc=rc, output=text[-3000:], churning=self.churning)
        try:
            rc, text = self.command(['rm', '-f', '--', str(a), str(b)], self.a.churn_deadline, 'rename-delete-clean')
        except AssertionError as e:
            rc, text = None, str(e)
        if rc != 0:
            self.note('rename-delete-clean-error', cycle=k, rc=rc, output=text[-3000:])

    def worker(self, idx):
        if idx != 0:
            return super().worker(idx)
        lane = threading.Thread(target=self.churn_lane, daemon=True)
        lane.start()
        super().worker(idx)
        lane.join(timeout=self.a.churn_deadline)  # before the soak unmounts the client
        if lane.is_alive():
            self.errors.append('rename/delete lane did not finish')


def massif(r):
    """Three members, member 1 under massif; the soak's writers and verifies."""
    r.env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_', 'LD_PRELOAD'))}
    r.env['EFS_TRANSPORT'] = 'tcp'
    r.c = K.Cluster(r.work, 'cluster', [1, 2, 3], r.env)
    for held in r.c.held:
        held.close()
    r.c.ports = {i: PORT + i - 1 for i in (1, 2, 3)}
    r.c.held = [K.hold_port('127.0.0.1', p) for p in r.c.ports.values()]
    assert all(r.c.held), 'private port occupied'
    r.churning = True  # 180 s per operation: the profiled member is many times slower
    r.threads = []
    try:
        for i in (1, 2, 3):
            r.start_node(i, join=None if i == 1 else 1, quota=r.a.quota)
        for i in (2, 3, 1):
            r.c.wait_log(i, r'raft-host: formed: 3 members', timeout=900)
        r.mounts = [K.Mount(r.c, 2, 'mnt-0'), K.Mount(r.c, 3, 'mnt-1')]
        rc, text = r.command([str(soak.MGMT), 'commands-policy', r.c.ep(2), 'get'], 60, 'commands-policy')
        assert rc == 0, text
        r.commands_enabled = False  # the .efs/stats query lane is a client-side check, not needed here
        r.phase = 'load'
        for i in range(2):
            t = threading.Thread(target=r.worker, args=(i,), daemon=True)
            r.threads.append(t)
            t.start()
        began = time.monotonic()
        verify_at, snap_at, n = r.a.verify_seconds, 600, 0
        while time.monotonic() - began < r.a.seconds and not r.stop.is_set():
            elapsed = time.monotonic() - began
            if elapsed >= snap_at:
                n, snap_at = n + 1, snap_at + 600
                q = subprocess.run(['vgdb', f'--pid={r.c.procs[1].pid}', 'detailed_snapshot',
                                    f'{r.out}/massif.vgdb.{n:02}'], capture_output=True, text=True, timeout=600)
                r.note('massif-snapshot', n=n, rc=q.returncode, output=q.stdout + q.stderr)
            if elapsed >= verify_at and len(r.manifest) >= r.a.slots * 2:
                r.verify()
                verify_at = elapsed + r.a.verify_seconds
            r.stop.wait(1)
        failed = bool(r.errors)
        r.stop.set()
        for t in r.threads:
            t.join(timeout=r.a.churn_deadline + 5)
        r.note('end', failed=failed, errors=r.errors, files=len(r.manifest), seconds=time.monotonic() - began)
        return 1 if r.errors else 0
    finally:
        r.stop.set()
        for m in r.mounts:
            m.close()
        # The profiled member writes its massif file while exiting: far longer than the harness's stop bound.
        p = r.c.procs.pop(1, None) if r.c else None
        if p and p.poll() is None:
            r.c.expect_exit(1)
            p.send_signal(signal.SIGTERM)
            p.wait(timeout=900)
        r.c.stop_all()
        (r.out / 'logs').mkdir(exist_ok=True)
        for path in r.c.dir.glob('*.log'):
            (r.out / 'logs' / path.name).write_bytes(path.read_bytes())


if __name__ == '__main__':
    argv = ['--work', str(work), '--out', str(out), '--source', source]
    made = []
    if mode in ('long', 'stops', 'mount'):
        argv += ['--hours', length, '--profile', 'endurance', '--schedule-scale', '1000']
        if mode == 'stops':
            every = int(os.environ.get('K183_STOP_EVERY', '1200'))
            soak.schedule = lambda seconds, seed=0, scale=1: stop_schedule(seconds, every)
        else:
            assert not soak.schedule(float(length) * 3600, 12345, 1000), 'schedule must be empty'
        soak.Soak = lambda a: made.append(Run(a)) or made[-1]
        rc = soak.main(argv)
        for r in made:
            r.ended.set()
    else:
        assert mode == 'massif'
        import argparse
        a = argparse.Namespace(work=work, out=out, source=source, seconds=float(length), seed=12345, slots=256,
                               pace=.1, quota='8G', verify_seconds=900, recovery_bound=300, io_deadline=60,
                               meta_deadline=10, churn_deadline=180, transport='tcp', port_base=PORT)
        r = Run(a)
        rc = massif(r)
        r.ended.set()
    sys.exit(rc)

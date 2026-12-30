"""K33 test helper: private efsd daemons on loopback with the positional CLI.

Used by tests/test_w153_formation.py, tests/test_k33_growth.py and
tests/test_k33_autoid.py. Every daemon gets a free loopback port (never
17xxx), a store under EFS_STORE_ROOT (tests/store_root.py) and a discovery port that
is 0 (off) unless the test names a private one; discovery probes only `lo`.
The seed starts as `efsd ADDR:PORT STORAGE`; a joiner as `efsd --join
[SEED] --listen ADDR:PORT STORAGE`. Ports are handed out in increasing
order, so the formation proposal (endpoint order) gives node ids that match
the logical numbers of the nodes that formed, and an addition started on its
own gets the next id.

The daemon is tests/faults/efsd (`make tests/faults/efsd`): every server
source built with EFS_FAULTS, so the tests can interrupt a handoff
(EFS_FAULT_MEMBER_EXIT) and stop GC (EFS_FAULT_GC_DISABLE). ./efsd carries
neither hook.
"""
import _thread, codecs, errno, os, re, shutil, signal, socket, subprocess, sys, threading, time
from pathlib import Path

from store_root import mount_path, store_dir, store_root

root = Path(__file__).resolve().parents[1]
EFSD, MGMT, FUSE = root / 'tests/faults/efsd', root / 'efs-mgmt', root / 'efs-fuse'
HOST = '127.0.0.1'
# Every process start below passes NO_COPY and an absolute path: a fork() that copies the test process while one of
# its threads reads a mount can leave old bytes in that read's buffer (K10/W121, K144). Python 3.9 uses posix_spawn()
# only then; from 3.10 subprocess uses vfork itself, and its posix_spawn path would hold the interpreter lock.
NO_COPY = {} if sys.version_info >= (3, 10) else {'close_fds': False}


def tool(name):
    return shutil.which(name) or name


# A killed test (a caller's subprocess timeout, the runner's killpg) runs no finally. This child, in its own session,
# is told each daemon, mount process and mount point as it is made; when the test's end of its pipe closes, however
# the test ended, it kills those processes by pidfd and unmounts what is still mounted.
JANITOR = r'''
import os, select, signal, subprocess, sys
print(flush=True)   # in its own session now: a kill of the test's process group no longer reaches it
procs, mounts, exited = {}, [], select.poll()
for line in sys.stdin:
    kind, value = line.rstrip('\n').split(' ', 1)
    if kind == 'mount':
        mounts.append(value)
        continue
    for fd, _ in exited.poll(0):   # a pidfd of an exited process: close it, a run guards thousands
        exited.unregister(fd)
        os.close(fd)
        del procs[fd]
    try:
        fd = os.pidfd_open(int(value))
    except ProcessLookupError:
        continue
    procs[fd] = None
    exited.register(fd, select.POLLIN)
for fd in procs:
    try:
        signal.pidfd_send_signal(fd, signal.SIGKILL)
    except ProcessLookupError:
        pass
for path in mounts:
    subprocess.run([sys.argv[1], sys.argv[2], path], capture_output=True)
'''
_janitor = None


def guard(kind, value):
    """Hand `value` (kind 'pid' or 'mount') to the janitor."""
    global _janitor
    if _janitor is None:
        unmount = '-u' if os.environ.get('EFS_TEST_NORMAL_UNMOUNT') == '1' else '-uz'
        _janitor = subprocess.Popen([tool('setsid'), sys.executable, '-c', JANITOR,
                                     tool('fusermount3'), unmount],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,   # stderr: the test's own log
                                    text=True, **NO_COPY)
        _janitor.stdout.readline()   # until setsid has run, killing the test's group kills the janitor too
    _janitor.stdin.write(f'{kind} {value}\n')
    _janitor.stdin.flush()


# EFS_EVIDENCE_PORTS=LOW-HIGH keeps the ports of a test, and of the drivers it starts, in that range (shared hosts).
# shortcut: one test at a time per range, since two processes can pick the same port; unset, the kernel picks.
# EFS_EVIDENCE_REUSE=1 also takes a port of the range that only has TIME_WAIT connections.
LOW, HIGH = map(int, os.environ.get('EFS_EVIDENCE_PORTS', '0-0').split('-'))
if 'EFS_EVIDENCE_PORTS' in os.environ and LOW < 1:
    raise ValueError(f"EFS_EVIDENCE_PORTS={os.environ['EFS_EVIDENCE_PORTS']}: LOW must be at least 1")
PORTS = iter(range(LOW, HIGH + 1) if LOW else ())


def free_port(host=HOST, udp=False):
    for port in PORTS if LOW else (0,):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            if LOW and os.environ.get('EFS_EVIDENCE_REUSE'):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
            except OSError as e:
                if not LOW or e.errno != errno.EADDRINUSE:
                    raise
                continue
            return s.getsockname()[1]
    raise AssertionError(f'no free port left in {LOW}..{HIGH}')


def cached(fd):
    """The fd again, once its mount holds cache rights on the file: it asks for them at the third use (K236)."""
    r = os.open(f'/proc/self/fd/{fd}', os.O_RDONLY)
    try:
        for _ in range(3):
            os.pread(r, 1, 0)
    finally:
        os.close(r)
    return fd


def free_ports(n):
    ports = set()
    while len(ports) < n:
        ports.add(free_port())
    return sorted(ports)


def claim_port(host='', port=None):
    """(port, socket): a port and the socket that keeps it, taken by one bind, so no other test can get the number
    between the pick and the hold. The bind is made without SO_REUSEADDR (a second claim then fails) and the option
    is set afterwards: efsd, which sets it too (src/common/network.c), binds and listens beside the claim. port=None
    takes a free one (the confined range when EFS_EVIDENCE_PORTS is set); a named port that is taken raises OSError.
    host='' claims the number on every address."""
    for p in (port,) if port else PORTS if LOW else (0,):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if LOW and os.environ.get('EFS_EVIDENCE_REUSE'):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, p))
        except OSError as e:
            s.close()
            if port or not LOW or e.errno != errno.EADDRINUSE:
                raise
            continue
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return s.getsockname()[1], s
    raise AssertionError(f'no free port left in {LOW}..{HIGH}')


_OWN_PICKERS = free_port, free_ports


def hold_port(host, port):
    """For a port the caller names (Cluster() takes its own with claim_port).
    A socket bound (not listening) to host:port with SO_REUSEADDR, kept
    for the life of a Cluster. The kernel never hands the port to another
    test's `bind(0)` (free_port) while it is held, and efsd, which binds
    its listener with SO_REUSEADDR too (src/common/network.c), binds and
    listens beside it. Without the hold a port picked at Cluster() for a
    node that starts minutes later (B geometry node 8) was taken by a
    concurrent test in the parallel pool: `bind failed ... Address already
    in use`."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((host, port))
    except OSError:
        s.close()
        return None
    return s


def mgmt(env, *args):
    # A full kvdigest can wait five minutes for a large pinned image.
    scan = args[:1] == ('kvdigest',) and (len(args) < 4 or args[3] != 'position')
    p = subprocess.run([str(MGMT), *args], capture_output=True, text=True, env=env,
                       timeout=315 if scan else 60, **NO_COPY)
    return p.returncode, p.stdout + p.stderr


class Cluster:
    poll_max = 1.0   # longest sleep between two looks in the formation and placement waits; a test may lower its own

    def __init__(self, work, name, ids, env, disc_port=0, hosts=None, *, evidence_mount_root=None):
        # Stores (and the logs beside them) go on the data volume; work/name links there. Without EFS_STORE_ROOT
        # nothing can start (start() refuses), which is enough for the units that drive a Cluster with stubs.
        if evidence_mount_root is not None:
            self.dir = work / name
            self.dir.mkdir()
            self.store = store_dir(self.dir / 'store')
            self.mnt = evidence_mount_root / work.name / name
        elif os.environ.get('EFS_STORE_ROOT'):
            self.dir = store_dir(work / name)
        else:
            self.dir = work / name
            self.dir.mkdir()
        if evidence_mount_root is None:
            self.store = self.dir
            self.mnt = mount_path(work) / '.m' / name
        self.env = env
        self.disc_port = disc_port
        self.hosts = hosts or {}
        if (free_port, free_ports) == _OWN_PICKERS:
            claims = sorted((claim_port() for _ in ids), key=lambda c: c[0])
            self.ports = dict(zip(ids, (p for p, _ in claims)))
            self.held = [s for _, s in claims]
        else:   # a script names the ports by replacing a picker
            self.ports = dict(zip(ids, free_ports(len(ids))))
            self.held = [h for h in (hold_port(self.hosts.get(i, HOST), p) for i, p in self.ports.items()) if h]
        self.procs = {}
        self._log_starts = {}
        self.mounts = []      # live Mounts of this cluster, unmounted by stop_all
        self.mount_logs = []  # every mount ever made, for stop_all's transport lines
        self.expected = set() # nodes whose death the test arranged (expect_exit)
        self.dead = None      # message once the watchdog saw an unexpected death
        self.notes = []       # what stop_all had to clean up
        self.unmount_failures = []   # Mount.close() refusals: stop_all fails the run
        self._wd = None
        self._wd_stop = threading.Event()

    def expect_exit(self, i):
        """The test makes node i end (fault exit, kill): its death is not a
        failure. stop(), wait_exit() and procs.pop() expect it too."""
        self.expected.add(i)

    def check_alive(self):
        """Fail at once, naming daemon, status and log, if a started daemon
        or mount process died unexpectedly (Popen.poll() also reaps zombies).
        Called from the wait loops; the watchdog calls it for everything else."""
        if self.dead:
            raise AssertionError(self.dead)

    def _watch(self):
        seen = set()   # dead on one tick: a test that waits and pops is given the next
        while not self._wd_stop.wait(0.25):
            procs = [(i, f'efsd node {i}', p, self.dir / f'n{i}.log') for i, p in list(self.procs.items())
                     if i not in self.expected]
            procs += [(m, f'efs-fuse {m.path.name}', m.p, m.logp) for m in list(self.mounts) if not m.closing]
            for key, name, p, logp in procs:
                rc = p.poll()
                # Exit 0 is a clean stop; an efs-fuse that ended and left no mount was
                # unmounted by the test. A crash leaves the dead mount behind.
                if rc is None or rc == 0 or (isinstance(key, Mount) and not key.mounted()):
                    seen.discard(key)
                    continue
                if key not in seen:
                    seen.add(key)
                elif not self.dead:
                    how = f'signal {signal.Signals(-rc).name}' if rc < 0 else f'status {rc}'
                    self.dead = f'{name} died unexpectedly: exit {how}; log {logp}'
                    if isinstance(key, int):
                        self.dead += self.port_holder(key)
                    print(f'[harness] {self.dead}', file=sys.stderr, flush=True)
                    # The fixture may be deleted by whoever ran the test (a parallel runner's
                    # TMPDIR): the reason an efsd exited must survive in the test's own output.
                    try: tail = Path(logp).read_text(errors='replace')[-1500:]
                    except OSError as e: tail = f'(log unreadable: {e})'
                    print(f'[harness] end of {logp}:\n{tail}', file=sys.stderr, flush=True)
                    _thread.interrupt_main()
                    # The main thread may sit in a call that ignores the interrupt
                    # (a hung FUSE read): tear down here and exit instead of waiting.
                    if not self._wd_stop.wait(15):
                        self._cleanup_mounts()
                        for q in list(self.procs.values()):
                            q.kill()
                        self._report()
                        os._exit(1)

    def _cleanup_mounts(self):
        for m in list(self.mounts):
            try:
                m.close()
            except AssertionError as e:   # keep stopping the others; stop_all raises at the end
                print(f'[harness] {e}', file=sys.stderr, flush=True)
                self.unmount_failures.append(str(e))

    def ep(self, i):
        return f'{self.hosts.get(i, HOST)}:{self.ports[i]}'

    def init_cluster(self, i, store, args=(), extra_env=None):
        """K498: the one-time step, for a first node whose store names no member yet. start() runs it on a
        node's first start only (a later start on an emptied store must meet the refusal), without the start's
        extra_env; a test that faults the step itself passes extra_env here and reads the returned process."""
        meta = str(args[list(args).index('--meta-storage') + 1]) if '--meta-storage' in args else \
            str(store).split(',')[0]
        if (Path(meta) / 'mdraft' / 'identity.bin').exists():
            return
        r = subprocess.run([str(EFSD), '--init-cluster', self.ep(i), str(store), *args],
                           env=dict(self.env, **(extra_env or {})),
                           capture_output=True, text=True, timeout=60 * SLOW, **NO_COPY)
        with open(self.dir / f'n{i}.log', 'a') as log:
            log.write(r.stdout + r.stderr)
        assert extra_env or r.returncode == 0, f'--init-cluster of node {i}: exit {r.returncode}:\n{r.stderr[-1500:]}'
        return r

    def start(self, i, join=None, store=None, extra_env=None, listen=True, args=(), quota='1G', init=True):
        """join: None (seed / restart by endpoint), a node number, 'discover'
        (no SEED: local-subnet discovery on lo) or an ADDR:PORT string."""
        store_root()
        store = getattr(self, 'store', self.dir) / (store or f'n{i}')   # tests that skip __init__ set only dir
        store.mkdir(exist_ok=True)
        # A new store that asks its seed before the seed listens loses a whole join retry.
        if (isinstance(join, int) and not any(store.iterdir()) and self.alive(join) and
                join not in self.expected and '--join' not in self.procs[join].args):
            self.wait_log(join, r'raft-host: up ')
        if join is None:
            if not hasattr(self, '_first'):
                self._first = set()
            if init and i not in self._first:
                self.init_cluster(i, store, args)
                self._first.add(i)
            argv = [str(EFSD), self.ep(i), str(store)]
        else:
            argv = [str(EFSD), '--join']
            if join == 'discover':
                argv += ['--discover-on', 'lo']
            else:
                argv += [self.ep(join) if isinstance(join, int) else join]
            if listen:
                argv += ['--listen', self.ep(i)]
            argv += [str(store)]
        if quota:
            argv += ['--quota', quota]
        if '--metadata-only' not in args:   # D173: it takes no storage option
            argv += ['--writers', '2']
        argv += ['--discovery-port', str(self.disc_port), *args]
        if any(re.search(r'EFS_FAULT_.*(EXIT|CRASH|DIE)', k) and v not in ('', '0')
               for k, v in dict(self.env, **(extra_env or {})).items()):
            self.expected.add(i)   # a fault hook is armed: its exit is the test's doing
        else:
            self.expected.discard(i)
        if self._wd is None:
            self._wd = threading.Thread(target=self._watch, daemon=True)
            self._wd.start()
        with open(self.dir / f'n{i}.log', 'a') as log:
            before = os.fstat(log.fileno())
            marker = f'\n==== start {time.time():.3f} {" ".join(argv)}\n'
            log.write(marker)
            log.flush()
            if not hasattr(self, '_log_starts'):
                self._log_starts = {}
            self._log_starts[i] = before, marker.replace('\r\n', '\n').replace('\r', '\n')
            self.procs[i] = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT,
                                             env=dict(self.env, **(extra_env or {})), **NO_COPY)
        guard('pid', self.procs[i].pid)
        return self.procs[i]

    def log(self, i):
        return (self.dir / f'n{i}.log').read_text(errors='replace')

    def last_run(self, i):
        start = getattr(self, '_log_starts', {}).get(i)
        if start is not None:
            before, marker = start
            with (self.dir / f'n{i}.log').open(errors='replace') as log:
                # The marker starts with a newline, a decoder boundary for these
                # encodings. Other locales still get the full-file text semantics.
                if (os.path.samestat(before, os.fstat(log.fileno())) and
                        codecs.lookup(log.encoding).name in ('ascii', 'utf-8')):
                    log.seek(before.st_size)
                    text = log.read()
                    # A truncate and regrow may preserve both the inode and size.
                    if text.startswith(marker):
                        return text.rsplit('==== start', 1)[-1]
        return self.log(i).rsplit('==== start', 1)[-1]

    def port_holder(self, i):
        """'' unless node i's last start could not bind its port; then who has it, as ss shows it now (own user's
        processes are named), said once per cluster and node. A socket that is only bound is not listed."""
        m = re.search(r'bind failed for [\d.]+:(\d+): Address already in use', self.last_run(i))
        said = self.__dict__.setdefault('_port_said', set())
        if not m or i in said:
            return ''
        said.add(i)
        try:
            out = subprocess.run(['ss', '-tanp', f'( sport = :{m[1]} or dport = :{m[1]} )'],
                                 capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError) as e:
            out = f'ss did not run: {e}\n'
        return f'\n[harness] port {m[1]}, ss -tanp:\n{out}'

    def wait_log(self, i, pattern, timeout=30, run=True, count=1):
        """Wait until node i's log has pattern count times. (Count here: a pattern that chains count copies with
        '.*' takes time that doubles with each copy.)"""
        def seen(text):
            if count == 1:
                return re.search(pattern, text)
            return sum(1 for _ in re.finditer(pattern, text)) >= count
        end = time.time() + timeout * SLOW
        while time.time() < end:
            if seen(self.last_run(i) if run else self.log(i)):
                return
            self.check_alive()
            if i in self.procs and self.procs[i].poll() is not None and run:
                if seen(self.last_run(i)):
                    return
                break
            time.sleep(0.05)
        raise AssertionError(f'node {i}: {pattern!r} not seen{self.port_holder(i)}\n{self.last_run(i)[-3000:]}\n' +
                             self.others(i))

    def others(self, i):
        """State and log tail of every other daemon, for a failure message."""
        out = []
        for k in sorted(self.ports):
            if k == i or not (self.dir / f'n{k}.log').exists():
                continue
            p = self.procs.get(k)
            st = 'not running' if p is None else ('running' if p.poll() is None
                                                  else f'exited {p.returncode}')
            tail = self.last_run(k).strip().splitlines()[-4:]
            out.append(f'-- node {k} ({st}):\n' + '\n'.join(t[:300] for t in tail))
        return '\n'.join(out)

    def wait_exit(self, i, timeout=30):
        rc = self.procs[i].wait(timeout=timeout * SLOW)
        self.procs.pop(i)
        return rc

    def alive(self, i):
        return i in self.procs and self.procs[i].poll() is None

    def node_id(self, i):
        """The node id the cluster gave the daemon started as logical node i."""
        self.wait_log(i, r'node \d+ listening on ')   # printed after "raft-host: up", which a test may have waited for
        m = re.findall(r'node (\d+) listening on ', self.last_run(i))
        assert m, self.last_run(i)[-2000:]
        return int(m[-1])

    def cluster_id(self, i):
        m = re.findall(r'cluster ([0-9a-f]{16})', self.last_run(i))
        assert m, self.last_run(i)[-2000:]
        return m[-1]

    def stop(self, i, sig=signal.SIGTERM):
        p = self.procs.pop(i, None)
        if p and p.poll() is None:
            p.send_signal(sig)
            self._reap(p, time.monotonic() + 30 * SLOW)

    def _reap(self, p, due):
        """Wait until `due` for a signalled process, then kill it."""
        try:
            p.wait(timeout=max(0, due - time.monotonic()))
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()

    def stop_all(self):
        self._cleanup_mounts()
        # Signal every member before waiting for any, so their shutdowns overlap; each still has 30 s from its signal.
        live = [p for p in (self.procs.pop(i) for i in list(self.procs)) if p.poll() is None]
        for p in live:
            p.send_signal(signal.SIGTERM)
        due = time.monotonic() + 30 * SLOW
        for p in live:
            self._reap(p, due)
        for h in self.held:
            h.close()
        self.held = []
        self._wd_stop.set()
        self._report()
        # K395: a request type a member sent that efsd does not list; the test deletes these logs, so say it here.
        for f in (self.dir / f'n{i}.log' for i in self.ports):
            if f.exists():
                for x in re.findall(r'member-pool: unlisted .*', f.read_text(errors='replace')):
                    print(f'[harness] {f.name}: {x}', file=sys.stderr, flush=True)
        self._transport_proof()
        if self.unmount_failures:
            failed, self.unmount_failures = self.unmount_failures, []
            raise AssertionError('; '.join(failed))

    def _transport_proof(self):
        """run_cmds.sh sets MEMBER_PROOF: the test deletes the work directory, so every member's and mount's own
        transport lines go to its output first (the proof an rdma batch repetition is judged by). A run that asks for
        rdma prints them too, and fails on a line that is not rdma, or on none: a test that set TCP itself, or lost the
        setting, cannot pass as an rdma run."""
        asked = os.environ.get('EFS_TRANSPORT') == 'rdma'
        if asked or os.environ.get('MEMBER_PROOF'):
            self.unmount_failures += transport_lines([self.dir / f'n{i}.log' for i in self.ports] + self.mount_logs, asked)

    def _report(self):
        for n in self.notes:
            print(f'[harness] cleanup: {n}', file=sys.stderr, flush=True)
        self.notes = []

    def status(self, i):
        out = ''
        for _ in range(3):
            rc, out = mgmt(self.env, 'raft-status', self.ep(i))
            self.check_alive()
            if rc == 0:
                # (serves, voters): a retired replica (K33 M6) does not serve.
                return {int(g): (int(h) and not int(r), int(v, 16)) for g, h, v, r in
                        re.findall(r'group (\d+) hosted=(\d+) .*?voters=(0x[0-9a-f]+) joint=\d+ '
                                   r'retired=(\d+)', out)}
            time.sleep(0.5)
        raise AssertionError(out)

    def wait_voters(self, ids, want, timeout=60):
        end, got = time.time() + timeout * SLOW, {}
        while time.time() < end:
            # Ask only after each member's own readiness line: before that it can refuse the connection.
            if all(re.search(r'node \d+ listening on ', self.last_run(i)) for i in ids):
                got = {i: self.status(i) for i in ids}
                if all(want(i, got[i]) for i in ids):
                    return got
            self.check_alive()
            time.sleep(min(0.3, self.poll_max))
        raise AssertionError(f'voters never settled: {got}\n' +
                             '\n'.join(self.last_run(i)[-1500:] for i in ids))

    def restart(self, i, extra_env=None, quota='1G'):
        """Start logical node i again from its store: the seed store by its
        endpoint, a joined store with --join through a live member."""
        seed = None if i == 1 else next((k for k in sorted(self.procs)
                                          if k != i and self.alive(k)), 1)
        return self.start(i, join=seed, extra_env=extra_env, quota=quota)

    def wait_any_exit(self, ids, timeout=60):
        """The first of ids whose daemon ends; returns (node, status)."""
        end = time.time() + timeout * SLOW
        while time.time() < end:
            for i in ids:
                if i in self.procs and self.procs[i].poll() is not None:
                    return i, self.wait_exit(i)
            time.sleep(0.05)
        raise AssertionError(f'none of {ids} ended\n' +
                             '\n'.join(self.last_run(i)[-1500:] for i in ids))

    def members(self, i):
        """{node id: (endpoint, 'up'|'down')} from `efs-mgmt status` on node i."""
        rc, out = mgmt(self.env, 'status', self.ep(i))
        # status exits non-zero while a member is down; the table still counts.
        assert re.search(r'Cluster nodes \(\d+\)', out), out
        n = int(re.search(r'Cluster nodes \((\d+)\)', out).group(1))
        rows = re.findall(r'^\s+node (\d+): (\S+)\s+(up|DOWN)\b', out, re.M)
        assert len(rows) == n, out
        return {int(k): (ep, st.lower()) for k, ep, st in rows}

    def leader_placement(self, i, timeout=30):
        """A9/D42: {group: leader node id} from the placement section of
        `efs-mgmt status` on node i, once every member reported and each
        group has exactly one self-reported leader."""
        end, out = time.time() + timeout * SLOW, ''
        while time.time() < end:
            rc, out = mgmt(self.env, 'status', self.ep(i))
            m = re.search(r'leaders: (\d+)/(\d+) groups on (\d+) distinct node\(s\); '
                          r'(\d+)/(\d+) members reported', out)
            if m and m.group(1) == m.group(2) and m.group(4) == m.group(5):
                led = {}
                for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M):
                    for g in re.findall(r'group (\d+) \(term \d+\)', rest):
                        assert int(g) not in led, out
                        led[int(g)] = int(nid)
                assert len(led) == int(m.group(2)) and len(set(led.values())) == int(m.group(3)), out
                return led
            self.check_alive()
            time.sleep(min(0.5, self.poll_max))
        raise AssertionError('leader placement never settled:\n' + out)

    def wait_members(self, ids, count, timeout=60):
        """Every node in ids reports the same `count` members: ids 1..count,
        distinct endpoints (no duplicate identity). Returns the table."""
        end, last = time.time() + timeout * SLOW, {}
        while time.time() < end:
            try:
                last = {i: self.members(i) for i in ids}
            except AssertionError as e:
                last = {'error': str(e)}
                self.check_alive()
                time.sleep(min(0.3, self.poll_max))
                continue
            tabs = [{k: v[0] for k, v in t.items()} for t in last.values()]
            if all(t == tabs[0] for t in tabs) and sorted(tabs[0]) == list(range(1, count + 1)):
                assert len(set(tabs[0].values())) == count, tabs[0]
                return tabs[0]
            time.sleep(min(0.3, self.poll_max))
        raise AssertionError(f'members never settled at {count}: {last}')


def fence_exited_mount(c, mount, member=1, deadline=None):
    """Model the operator after an unmount that discarded acknowledged data (D92: the fence is all it takes)."""
    assert mount.p.poll() is not None and not os.path.ismount(mount.path)
    incarnation = re.search(r'session uuid=([0-9a-f]{32}) epoch=(\d+)', mount.text())
    assert incarnation, mount.text()[-1500:]
    uuid, epoch = incarnation.groups()
    # Even an unclean unmount attempts the regular fencing ladder on exit.
    # Query the exact incarnation to avoid fencing a second epoch.
    def command(op, *args):
        argv = ('raft-session', c.ep(member), op, uuid, *args)
        if deadline is None:
            return mgmt(c.env, *argv)
        remaining = deadline - time.monotonic()
        assert remaining > 0, 'owner recovery exceeded the existing recovery deadline'
        p = subprocess.run([str(MGMT), *argv], capture_output=True, text=True,
                           env=c.env, timeout=min(60, remaining), **NO_COPY)
        assert time.monotonic() < deadline, 'owner recovery exceeded the existing recovery deadline'
        return p.returncode, p.stdout + p.stderr
    status, out = command('termination-status', epoch)
    if status == 1 and 'rc=-3 ' in out:
        rc, out = command('fence')
        assert rc == 0, out
        status, out = command('termination-status', epoch)
    assert status == 0 and f'uuid={uuid} old_epoch={epoch} rc=0' in out, out


def place_leaders(c, target, groups=(0, 2), timeout=30):
    """Deterministic fault setup via the existing operator transfer, not an
    assumption about which member wins the first election. Wait for both
    formed groups before arming a pressure/authority fault."""
    by_id = {c.node_id(i): i for i in c.ports}
    wanted = c.node_id(target)
    for group in groups:
        end = time.monotonic() + timeout * SLOW
        while True:
            placement = c.leader_placement(target)
            if placement[group] == wanted:
                break
            rc, out = mgmt(c.env, 'raft-step-down', c.ep(by_id[placement[group]]),
                           str(group), str(wanted))
            if rc != 0:
                # The transfer checks match/commit before handoff. A newly
                # formed voter may still be catching up under the test pool.
                # Retry only this documented pre-fault BUSY, never an unknown
                # management error or an application outcome.
                assert re.search(r'\brc=-13\b', out), out
                assert time.monotonic() < end, f'group {group}: transfer stayed BUSY: {out}'
                time.sleep(.1)
                continue
            while time.monotonic() < end:
                if c.leader_placement(target)[group] == wanted:
                    break
                time.sleep(.1)
            assert time.monotonic() < end, f'group {group} did not move to node {wanted}'
    return c.leader_placement(target)


def voters_ok(nid, v, count):
    """raft-status of member nid (`Cluster.status`) under `count` members:
    group 0 votes on {1,2,3}; group 2 on {1,2,3} at three and {2,3,4} from
    four, served exactly by its voters. Node 1's group-2 replica is retired
    from four members: it never serves and may never learn the COLD that
    removed it (protocol M6), so its own voter view is not checked."""
    if count >= 4 and nid == 1:
        return v[0] == (1, 7) and v[2][0] == 0
    g2 = 0xe if count >= 4 else 7
    return (v[0][1] == 7 and (v[0][0] == 1) == (nid <= 3) and v[2][1] == g2 and
            (v[2][0] == 1) == (nid in ((2, 3, 4) if count >= 4 else (1, 2, 3))))


def transport_lines(files, asked):
    """Print each member or mount log's transport lines. Asked for rdma, return why they do not show it: any other line,
    or a log without one (a member that never made a log is named too). Else []."""
    bad = []
    for f in files:
        text = f.read_text(errors='replace') if f.exists() else ''
        said = sorted(set(re.findall(r'(?:efsd|efs-fuse): transport .*', text)))
        lines = [f'MEMBER-TRANSPORT {f.name} {x}' for x in said] or [f'MEMBER-TRANSPORT-NONE {f.name}']
        print('\n'.join(lines), file=sys.stderr, flush=True)
        if asked:
            bad += [f'rdma asked, not shown: {x}' for x in lines if ': transport rdma: rdma on ' not in x]
    return bad


def run_transport(env):
    """The transport of a test's daemons: the run's EFS_TRANSPORT (an RDMA batch sets it), TCP when it sets none."""
    return env.get('EFS_TRANSPORT') or 'tcp'


def fuse_ok():
    import shutil
    if not (os.access('/dev/fuse', os.R_OK | os.W_OK) and shutil.which('fusermount3')):
        return False
    if not FUSE.exists() and FUSE != root / 'efs-fuse':  # a client the test named: left out of the build, not missing FUSE
        sys.exit(f'SETUP: {FUSE} is not built')
    return FUSE.exists()


# Sanitizer builds (make tsan-check / asan-check) start and answer several
# times slower: every wait here is scaled by SLOW (tests/sanitize_env.py).
import sys  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import timeout as _san_timeout  # noqa: E402
SLOW = _san_timeout(1)


def client_cut_re(node_id):
    """K106: the client log line that says a member's replay-safe waits were ended because it is marked silent. Two threads can
    make the mark, and each prints its own line: the waiter whose exchange ran the whole bound (node-waiter-cut) and a dial that
    found the member silent (node-dial-silent, only when it ended a wait: waits ended=1 or more). For the caller it is one event:
    the wait ends, the request is repeated (inode-rpc: retry ... cut=conn)."""
    return r'node-waiter-cut: node=%d |node-dial-silent: node=%d marked down, other dials ended=\d+ waits ended=[1-9]' % (node_id, node_id)


class Mount:
    def __init__(self, c, node, name, env=None, extra_args=(), *, options=(), path_name=None):
        # A desktop host reaches into test mounts. The dot directory hides one from the volume monitor (it holds
        # the root open: fusermount3 -u returns EBUSY) and the file indexer; fsname=none below from gvfsd-trash.
        c.mnt.mkdir(parents=True, exist_ok=True)
        self.path = c.mnt / (name if path_name is None else path_name)
        self.path.mkdir()
        self.logp = c.dir / f'{name}.log'
        self.log = open(self.logp, 'w')
        self.c = c
        c.mount_logs.append(self.logp)
        self.closing = False
        guard('mount', self.path)
        self.p = subprocess.Popen([str(FUSE), c.ep(node), str(self.path), '-f', '-ofsname=none,subtype=efs-fuse', *extra_args, *options],
                                  stdout=self.log, stderr=subprocess.STDOUT,
                                  env=env or c.env, **NO_COPY)
        guard('pid', self.p.pid)
        c.mounts.append(self)
        try:
            end = time.time() + 30 * SLOW
            while time.time() < end and not os.path.ismount(self.path):
                if self.p.poll() is not None:
                    break
                time.sleep(0.1)
            assert os.path.ismount(self.path), \
                f'{self.path}: EFS mount did not come up (efs-fuse exit {self.p.poll()})\n' + self.logp.read_text()[-2000:]
        except BaseException:
            # A failed constructor never reaches its caller's mount list.
            # Keep its log/fixture, but do not orphan a live FUSE process.
            self.close()
            self.log.close()
            raise

    def mounted(self):
        """In /proc/mounts: os.path.ismount() is False for a dead FUSE mount
        (ENOTCONN), which is the one left behind that must be found."""
        try:
            return f' {self.path} fuse' in Path('/proc/mounts').read_text().replace('\\040', ' ')
        except OSError:
            return os.path.ismount(self.path)

    def text(self):
        return self.logp.read_text(errors='replace')

    def wait_log(self, pattern, timeout=30):
        end = time.time() + timeout * SLOW
        while time.time() < end:
            if re.search(pattern, self.text()):
                return
            time.sleep(0.05)
        raise AssertionError(f'{self.path.name}: {pattern!r} not seen\n{self.text()[-3000:]}')

    def lazy(self, why):
        """Say who still uses the mount (`fuser -m`), then lazy-unmount it."""
        try:
            users = subprocess.run([tool('fuser'), '-m', str(self.path)], capture_output=True, text=True,
                                   timeout=10, **NO_COPY).stdout.split()
        except (OSError, subprocess.TimeoutExpired):
            users = ['unknown']
        subprocess.run([tool('fusermount3'), '-uz', str(self.path)], capture_output=True, **NO_COPY)
        self.c.notes.append(f'{self.path}: {why} (efs-fuse exit {self.p.returncode}, users '
                            f'{users or "none"}): lazy unmount, now {"MOUNTED" if self.mounted() else "gone"}')

    def holders(self):
        """`fuser -m` pids with their /proc/<pid>/cmdline, for the failure text."""
        try:
            out = subprocess.run([tool('fuser'), '-m', str(self.path)], capture_output=True, text=True,
                                 timeout=10, **NO_COPY).stdout.split()
        except (OSError, subprocess.TimeoutExpired):
            return ['fuser failed']
        named = []
        for pid in out:
            pid = ''.join(c for c in pid if c.isdigit())
            try:
                cmd = Path(f'/proc/{pid}/cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace').strip()
            except OSError:
                cmd = '(gone)'
            named.append(f'pid {pid}: {cmd}')
        return named or ['no user pid found by fuser -m']

    def close(self):
        self.closing = True
        failed = None
        um = subprocess.run([tool('fusermount3'), '-u', str(self.path)], capture_output=True, **NO_COPY)
        busy = um.returncode
        if busy and self.mounted():
            # no lazy unmount (D-ruling): name who holds it, then fail once efs-fuse is stopped
            said = um.stderr.decode(errors='replace').strip()
            hint = '; busy: another process may be looking at /proc/PID/fd' if 'busy' in said else ''
            failed = f'{self.path}: fusermount3 -u failed and the path is still mounted; fusermount3: {said!r}{hint}; users: {"; ".join(self.holders())}'
        try:
            self.p.wait(timeout=(5 if busy else 30) * SLOW)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        if self.mounted() and not failed:
            failed = (f'{self.path}: still mounted after efs-fuse ended (exit {self.p.returncode}); '
                      f'users: {"; ".join(self.holders())}')
        if self in self.c.mounts:
            self.c.mounts.remove(self)
        self.log.close()
        if failed:
            raise AssertionError('UNMOUNT FAILED: ' + failed)


def give_up_held(m):
    """Unmount `m` while its member is still full and prove it held nothing.

    K90: a write refused with ENOSPC leaves its chunk dirty in the mount, and
    the mount PUTs it again the moment room appears, ahead of any new write
    (tests/test_k90_unmount_enospc.py, mount B). A test that frees room for
    one new write must first end that hold. The unmount does: a fresh ENOSPC
    gives the chunks up, names them (`force-discard ... cause=unmount-enospc`)
    and exits 1; exit 0 means none was held. Anything else is a failed stop.
    Returns (exit status, number of chunks named)."""
    m.close()
    rc, text = m.p.returncode, m.text()
    named = len(re.findall(r'force-discard ino=\d+ ci=\d+ .* cause=unmount-enospc', text))
    assert (rc == 0 and not named) or (rc == 1 and named), \
        f'{m.path.name}: exit {rc}, {named} chunks named\n{text[-3000:]}'
    return rc, named


def payload(name, size):
    """`size` bytes that depend on every byte of `name`: SHAKE-256 of the
    name, one C call (about 2 ms per MiB). The sha256-per-32-bytes Python
    loop it replaces cost 6 ms per file in tests/test_k33_payload.py's
    verification of 10,000 files and a third of its wall time."""
    import hashlib
    return hashlib.shake_256(name.encode()).digest(size) if size else b''


def fragments(store):
    """Fragment files (<chunk>.<fragment>.<generation>) under one store,
    metadata (Raft, KV) excluded."""
    n = 0
    for dirpath, dirnames, files in os.walk(store):
        if '/mdraft/' in dirpath + '/' or '/meta/' in dirpath + '/':
            continue
        n += sum(1 for f in files if re.match(r'^\d+\.\d+\.\d+$', f))
    return n


def kv_digest(c, i, group, kind=None, after=''):
    """efs-mgmt kvdigest on member i: None when the member does not host the group (the server says so:
    rc NOT_FOUND), else dict(applied, commit, keys, kinds={kind: (count, digest)}, listed=[(keyhex, vhash)], more).
    Raises when the member does not answer, or refuses (a row the digest cannot cover)."""
    args = ['kvdigest', c.ep(i), str(group)] + ([] if kind is None else [str(kind)] + ([after] if after else []))
    rc, out = mgmt(c.env, *args)
    m = re.search(r'kvdigest group=\d+ applied=(\d+) commit=(\d+) keys=(\d+)', out)
    if rc and 'not hosted' in out:
        return None
    if rc or not m:
        raise RuntimeError(f'member {i} gave no digest for group {group}: {out.strip()[-300:]}')
    return dict(applied=int(m.group(1)), commit=int(m.group(2)), keys=int(m.group(3)),
                kinds={int(k): (int(n), d) for k, n, d in re.findall(r'^kind (\d+) count=(\d+) digest=(\w+)$', out, re.M)},
                listed=re.findall(r'^key (\w+) (\w+)$', out, re.M), more='\nmore' in out)


def kv_position(c, i, group):
    """(applied, commit) of group on member i from `kvdigest position` (no scan, so it does not hold the host lock
    for the whole KV); None when the member does not host the group; raises when it does not answer."""
    rc, out = mgmt(c.env, 'kvdigest', c.ep(i), str(group), 'position')
    m = re.search(r'kvdigest group=\d+ applied=(\d+) commit=(\d+)', out)
    if rc and 'not hosted' in out:
        return None
    if rc or not m:
        raise RuntimeError(f'member {i} gave no position for group {group}: {out.strip()[-300:]}')
    return int(m.group(1)), int(m.group(2))


def digest_verdict(ds):
    """Compare digests of one group taken on several members. ('wait', why) when the members are not
    at one applied index yet; ('same', None); ('differ', kinds) when they sit at the same
    index and the key spaces still differ: the kinds whose count or digest differ."""
    idx = {d['applied'] for d in ds.values()}
    if len(ds) < 2 or len(idx) != 1:
        return 'wait', f'indexes {sorted(idx)}'
    ref = next(iter(ds.values()))['kinds']
    bad = sorted(k for d in ds.values() for k in set(d['kinds']) | set(ref)
                 if d['kinds'].get(k) != ref.get(k))
    if not bad and len({d['keys'] for d in ds.values()}) > 1:
        return 'differ', ['keys total']
    return ('differ', sorted(set(bad))) if bad else ('same', None)


def first_differing_keys(c, nodes, group, kinds, limit=3):
    """The first keys (per kind, in key order) that are present on one member or hold another value."""
    out = []
    for kind in kinds:
        cur = {i: '' for i in nodes}
        done = {i: False for i in nodes}
        seen = {i: {} for i in nodes}
        for _ in range(400):
            for i in nodes:
                if done[i]:
                    continue
                d = kv_digest(c, i, group, kind, cur[i])
                if d is None:
                    done[i] = True
                    continue
                for k, v in d['listed']:
                    seen[i][k] = v
                if d['listed']:
                    cur[i] = d['listed'][-1][0]
                done[i] = not d['more']
            if all(done.values()):
                break
        keys = sorted(set().union(*[set(v) for v in seen.values()]))
        for k in keys:
            vals = {i: seen[i].get(k) for i in nodes}
            if len(set(vals.values())) > 1:
                out.append(f'kind {kind} key {k}: {vals}')
                if len([o for o in out if o.startswith(f'kind {kind} ')]) >= limit:
                    break
    return out


def assert_replicas_identical(c, nodes=None, groups=(0, 2), timeout=60):
    """K136 detector: after the writers stopped, wait until every member that hosts a group reads the same
    applied index (the same log prefix, so the digests compare), then require
    equal key-space digests. On a difference raise with the kinds and the first differing keys.
    A member that hosts the group and does not answer is a failure at the deadline, never left out of the
    comparison; so is a group fewer than two members host. A member that is down on purpose is left out by the
    caller, by name (`nodes`); the detector never drops one. Passes back off 50 ms doubling to 1 s on a timed
    wait of one Event nobody sets (no sleep): each pass costs one efs-mgmt process per member, and the 60 s deadline
    is unchanged."""
    nodes = nodes or sorted(c.ports)
    for group in groups:
        end, why = time.time() + timeout * SLOW, ''
        pace, backoff = threading.Event(), 0.05
        while True:
            ds, dead, pos = {}, {}, {}
            for i in nodes:   # cheap pass first: scan the key spaces only once every member sits at one applied == commit
                try:
                    p = kv_position(c, i, group)
                except (RuntimeError, subprocess.TimeoutExpired) as e:
                    dead[i] = str(e)
                    continue
                if p:
                    pos[i] = p
            if not dead and len(pos) > 1 and len(set(pos.values())) == 1 and all(a == b for a, b in pos.values()):
                for i in pos:
                    try:
                        if d := kv_digest(c, i, group):
                            ds[i] = d
                    except (RuntimeError, subprocess.TimeoutExpired) as e:
                        dead[i] = str(e)
            elif not dead:
                why = f'positions {pos}'
                if time.time() > end:
                    raise AssertionError(f'group {group}: members never settled at one applied index ({why})')
                pace.wait(backoff)
                backoff = min(backoff * 2, 1.0)
                continue
            verdict, info = digest_verdict(ds) if not dead else ('wait', f'no answer from {sorted(dead)}: {dead}')
            if verdict == 'same':
                break
            if verdict == 'differ':   # equal applied index = the same log prefix, so the digests are comparable
                keys = first_differing_keys(c, sorted(ds), group, [k for k in info if isinstance(k, int)])
                raise AssertionError(f'group {group}: replicas differ at applied '
                                     f'{ {i: d["applied"] for i, d in ds.items()} } in kinds {info}\n' + '\n'.join(keys))
            why = info
            if time.time() > end:
                raise AssertionError(f'group {group}: members never settled at one applied index ({why})')
            pace.wait(backoff)
            backoff = min(backoff * 2, 1.0)

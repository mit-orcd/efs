#!/usr/bin/env python3
"""D48 / H6: ior throughput against the member count, N efsd on one host.

  run:       ior_scaling.py run --tree T --ior IOR --mpiexec MPIEXEC --out DIR [--members 3,6,9] [--runs 3]
  summarize: ior_scaling.py summarize --out DIR
  selftest:  ior_scaling.py selftest

One run = fresh stores, N members on 127.0.0.1 private ports, M client mounts, the four
ior phases (easy write, easy read, hard write, hard read), unmount, stop. Writes
DIR/<tag>-n<N>-r<K>/{result.json,ior-*.log,efsd-*.log} and per-phase CPU/disk/memory
samples of our own processes. Waits are events, never polls or sleeps: a member's own log
line ("listening on", "raft-host: formed:") read from its pipe with the run's deadline, and
client.sh returning only when the mount serves. The 1 s sampler tick is a measurement interval.
Throughput of a phase = total bytes / (last job end - first job start), wall clock including
ior start and close, so it is a lower bound; the sum of the jobs' own rates is kept beside it.
A run counts (`valid`) only if no phase failed, every member was alive at the end, every
efsd stopped with rc 0 and every unmount was clean. ior WARNING/ERROR lines fail a phase.
Refuses to start with any inherited EFS_* variable. SIGTERM/SIGHUP clean up like Ctrl-C.
"""
import argparse, hashlib, json, os, re, shutil, signal, statistics, subprocess, sys, threading, time
from pathlib import Path

RESERVED = {17432, 17433, 17434, 17435, 27432, 27433}
GATE_RE = 'make_test_summary|sanitizer_check|qualify.py'


def phases(a):
    """(name, kind, ior argv). No -C: on one node ior's task reordering shifts by tasks-per-node, i.e. onto
    itself; the remount before each read phase is what defeats the client cache. easy: file per process, 2 MiB sequential (IO500 ior-easy).
    hard: one shared file, 47008-byte transfers, block = transfer, interleaved segments (IO500 ior-hard)."""
    easy = ['-a', 'POSIX', '-F', '-e', '-i', '1', '-t', a.easy_t, '-b', a.easy_b, '-o', 'D/easy/f']
    hard = ['-a', 'POSIX', '-e', '-i', '1', '-t', '47008', '-b', '47008', '-s', str(a.hard_s), '-o', 'D/hard/f']
    return [('easy_write', 'write', easy + ['-w', '-k']), ('easy_read', 'read', easy + ['-r', '-k']),
            ('hard_write', 'write', hard + ['-w', '-k']), ('hard_read', 'read', hard + ['-r', '-k'])]


def parse_bw(text, kind):
    """ior 4.0 'Summary of all tests' table: 'write  Max(MiB) Min Mean ...'; with -i 1 Max is the run."""
    tail = text.split('Summary of all tests:', 1)
    if len(tail) == 2:
        for line in tail[1].splitlines():
            f = line.split()
            if len(f) > 3 and f[0] == kind:
                return float(f[1])
    raise ValueError('no %s row in the ior summary table' % kind)


def to_bytes(v):
    return int(v[:-1]) * {'k': 2**10, 'm': 2**20, 'g': 2**30}[v[-1].lower()] if v[-1].isalpha() else int(v)


def phase_bytes(a, name):
    validate_ranks(a.np, a.mounts)
    return a.np * (to_bytes(a.easy_b) if name.startswith('easy') else 47008 * a.hard_s)


def validate_ranks(np, mounts):
    if np <= 0 or mounts <= 0 or np % mounts:
        raise ValueError('np and mounts must be positive and np must be divisible by mounts')


def measurement_config(a):
    """Immutable comparison identity; member count and repeat are the only varying axes."""
    keys = ('tag', 'np', 'mounts', 'easy_t', 'easy_b', 'hard_s', 'quota', 'remount', 'rdma_dev', 'efsd_arg')
    config = {k: getattr(a, k) for k in keys}
    config['host'] = os.uname().nodename
    config['binaries'] = {}
    for name, path in [('efsd', Path(a.tree) / 'efsd'), ('efs-fuse', Path(a.tree) / 'efs-fuse'),
                       ('efs-mgmt', Path(a.tree) / 'efs-mgmt'), ('ior', Path(a.ior)), ('mpiexec', Path(a.mpiexec))]:
        config['binaries'][name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return config


def comparison_key(r):
    config = r.get('comparison_config')
    required = {'tag', 'np', 'mounts', 'easy_t', 'easy_b', 'hard_s', 'quota', 'remount', 'rdma_dev', 'efsd_arg', 'host', 'binaries'}
    if not isinstance(config, dict) or set(config) != required:
        raise ValueError('missing complete comparison_config; historical runs require a separate reviewed summary')
    validate_ranks(config['np'], config['mounts'])
    binaries = config['binaries']
    if not isinstance(binaries, dict) or set(binaries) != {'efsd', 'efs-fuse', 'efs-mgmt', 'ior', 'mpiexec'} or any(
            not isinstance(v, str) or not re.fullmatch('[0-9a-f]{64}', v) for v in binaries.values()):
        raise ValueError('missing binary hashes in comparison_config')
    return json.dumps(config, sort_keys=True)


def ior_complaints(text):
    return [l.strip()[:160] for l in text.splitlines() if re.search(r'\b(WARNING|ERROR)\b|Abort', l)]


FOREIGN_RE = re.compile(r'efsd|efs-fuse|/bin/ior|make_test_summary|sanitizer_check|qualify\.py|tsan|asan')


def foreign_procs(work):
    """Command lines of other sessions' EFS/gate/ior processes: anything matching, except ours (under our work
    directory, this harness) and the live orcd-mini client mount."""
    out = set()
    for p in os.listdir('/proc'):
        if p.isdigit() and int(p) != os.getpid():
            try:
                c = open(f'/proc/{p}/cmdline', 'rb').read().decode(errors='replace').replace('\0', ' ').strip()
            except OSError:
                continue
            if c and FOREIGN_RE.search(c) and str(work) not in c and 'ior_scaling.py' not in c and '/data1/efs/orcd-mini-mnt' not in c \
                    and not c.startswith(('pgrep', 'ps ', 'grep')):
                out.add(c[:200])
    return out


def comm(pid):
    try:
        return open(f'/proc/{pid}/comm').read().strip()
    except OSError:  # exited between listing and read
        return ''


def pids_with(sub):
    out = []
    for p in os.listdir('/proc'):
        if p.isdigit():
            try:
                if sub in open(f'/proc/{p}/cmdline', 'rb').read().decode(errors='replace'):
                    out.append(int(p))
            except OSError:
                pass
    return out


def ticks(pid):
    try:
        f = open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()
        return int(f[11]) + int(f[12])
    except (OSError, IndexError):
        return None


def disk_dev(path):
    st = os.stat(path)
    name = open(f'/sys/dev/block/{os.major(st.st_dev)}:{os.minor(st.st_dev)}/uevent').read()
    return re.search(r'^DEVNAME=(\S+)', name, re.M).group(1)


class Monitor(threading.Thread):
    """1 s samples: cpu cores used by our efsd / efs-fuse / ior, host busy cores, disk MB/s, mem used GiB."""
    def __init__(self, groups, dev):
        super().__init__(daemon=True)
        self.groups, self.dev, self.stop_ev, self.rows = groups, dev, threading.Event(), []
        self.hz = os.sysconf('SC_CLK_TCK')

    def host(self):
        f = open('/proc/stat').readline().split()[1:]
        v = list(map(int, f))
        busy = sum(v) - v[3] - v[4]
        disk = [l.split() for l in open('/proc/diskstats') if l.split()[2] == self.dev][0]
        mem = {l.split(':')[0]: int(l.split()[1]) for l in open('/proc/meminfo')}
        return busy, int(disk[5]), int(disk[9]), (mem['MemTotal'] - mem['MemAvailable']) / 2**20

    def snap(self):
        g = {name: {p: t for p in fn() if (t := ticks(p)) is not None} for name, fn in self.groups.items()}
        return time.time(), g, self.host()

    def run(self):
        prev = self.snap()
        while not self.stop_ev.wait(1.0):
            cur = self.snap()
            dt = cur[0] - prev[0]
            row = {'t': cur[0], 'host_cores': (cur[2][0] - prev[2][0]) / self.hz / dt,
                   'disk_read_MBs': (cur[2][1] - prev[2][1]) * 512 / 1e6 / dt,
                   'disk_write_MBs': (cur[2][2] - prev[2][2]) * 512 / 1e6 / dt, 'mem_used_GiB': cur[2][3]}
            for n in self.groups:
                row[n + '_cores'] = sum(max(0, t - prev[1][n][p]) for p, t in cur[1][n].items() if p in prev[1][n]) / self.hz / dt
            self.rows.append(row)
            prev = cur

    def window(self, t0, t1):
        rs = [r for r in self.rows if t0 <= r['t'] <= t1] or [{}]
        keys = [k for k in rs[0] if k != 't']
        return {'samples': len([r for r in self.rows if t0 <= r['t'] <= t1]), **{k: {'mean': round(statistics.mean(r[k] for r in rs), 2), 'max': round(max(r[k] for r in rs), 2)} for k in keys}}


def sh(argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw)


class Cell:
    def __init__(self, a, n, rundir):
        self.a, self.n, self.d = a, n, rundir
        self.tree = Path(a.tree).resolve()
        self.addrs = [f'127.0.0.1:{a.port_base + i}' for i in range(n)]
        if RESERVED & {a.port_base + i for i in range(n)}:
            raise SystemExit('reserved ports')
        self.work = Path(a.work) / rundir.name
        self.mnts = [self.work / f'mnt{j}' for j in range(a.mounts)]
        self.env = dict(os.environ, EFS_TRANSPORT='rdma' if a.rdma_dev else 'tcp', TMPDIR=str(self.work / 'tmp'))
        self.argvs, self.jobs, self.events = [], [], []
        if a.rdma_dev:
            self.env['EFS_RDMA_DEV'] = a.rdma_dev
        self.procs = []

    def mgmt(self, *args):
        try:
            return sh([str(self.tree / 'efs-mgmt'), *map(str, args)], env=self.env, timeout=30)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(args, 124, '', 'timeout')

    def watch(self, i, p, log):
        """Copy the member's output to its log and set an event per ready line."""
        ev = {'listening': threading.Event(), 'formed': threading.Event()}
        self.events.append(ev)

        def pump():
            for line in iter(p.stdout.readline, b''):
                log.write(line)
                log.flush()
                if b' listening on ' in line:
                    ev['listening'].set()
                if b'raft-host: formed:' in line:
                    ev['formed'].set()
            log.close()
            for e in ev.values():  # the member exited: release the waiter, which then sees poll()
                e.set()
        threading.Thread(target=pump, daemon=True).start()

    def wait_event(self, i, name, deadline):
        ok = self.events[i][name].wait(max(0, deadline - time.time()))
        if self.procs[i].poll() is not None or not ok:
            raise RuntimeError(f'efsd n{i + 1} {"exited rc=%s" % self.procs[i].returncode if ok else "not " + name + " in time"}')

    def start(self):
        (self.work / 'tmp').mkdir(parents=True)
        deadline = time.time() + self.a.start_deadline
        for i in range(self.n):
            store = self.work / f'n{i + 1}'
            store.mkdir()
            argv = [str(self.tree / 'efsd')] + (['--join', self.addrs[0], '--listen', self.addrs[i]] if i else [self.addrs[0]])
            argv += [str(store), '--quota', self.a.quota, '--discovery-port', '0']
            if self.a.efsd_arg:
                argv += self.a.efsd_arg
            self.argvs.append(argv)
            p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.env)
            self.procs.append(p)
            self.watch(i, p, open(self.d / f'efsd-n{i + 1}.log', 'wb'))
            if i == 0:  # the seed must listen before a joiner starts; a joiner prints it only after formation
                self.wait_event(0, 'listening', deadline)
        for i in range(self.n):
            self.wait_event(i, 'formed', deadline)

    def mount(self):
        for m in self.mnts:
            m.mkdir(exist_ok=True)
            r = sh(['scripts/client.sh', self.addrs[0], str(m)], cwd=self.tree, env=self.env, timeout=120)
            if r.returncode:
                raise RuntimeError('mount failed: ' + r.stdout + r.stderr)

    def unmount(self):
        rc = 0
        for m in self.mnts:
            if os.path.ismount(m):
                r = sh(['scripts/client.sh', 'stop', str(m)], cwd=self.tree, env=self.env, timeout=700)
                if r.returncode and os.path.ismount(m):
                    sh(['fusermount3', '-uz', str(m)])
                rc = rc or r.returncode
        return rc

    def stop(self):
        rcs = []
        for p in self.procs:
            if p.poll() is None:
                p.terminate()
                try:
                    rcs.append(p.wait(timeout=120))
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                    rcs.append(124)
            else:
                rcs.append(p.returncode)
        return rcs

    def remove_tree(self):
        w = str(self.work)
        if any(w in l for l in open('/proc/mounts')):
            print(f'not deleting {w}: a mount is still live under it', file=sys.stderr)
            return
        subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', w], capture_output=True)

    def groups(self):
        return {'efsd': lambda: [p.pid for p in self.procs if p.poll() is None],
                'fuse': lambda: [q for q in pids_with(f'{self.work}/mnt') if comm(q) == 'efs-fuse'],
                'ior': lambda: [q for q in pids_with(f'{self.work}/') if comm(q) == 'ior']}


def run_ior(cell, name, kind, argv, a):
    """One ior job per mount, run concurrently, np/M tasks each. Returns the aggregate MiB/s =
    total bytes / (last job end - first job start) and the detail (jobs' own rates, overlap)."""
    m = len(cell.mnts)
    validate_ranks(a.np, m)
    res = [None] * m

    def job(j):
        mnt = cell.mnts[j]
        av = [x.replace('D/', str(mnt / f'ior{j}') + '/') for x in argv]
        cmd = [a.mpiexec, '-n', str(a.np // m), a.ior] + av
        t0 = time.time()
        p = subprocess.Popen(cmd, env=cell.env, cwd=cell.work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True)
        cell.jobs.append(p)
        out, er = p.communicate()
        res[j] = (cmd, p.returncode, out, er, t0, time.time())
    ts = [threading.Thread(target=job, args=(j,)) for j in range(m)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    err, own = [], 0.0
    for j, (cmd, rc, out, er, t0, t1) in enumerate(res):
        (cell.d / (f'ior-{name}.log' if m == 1 else f'ior-{name}-m{j}.log')).write_text(' '.join(cmd) + '\n' + out + '\n--- stderr\n' + er)
        bad = ior_complaints(out + er)
        if rc or bad:
            err.append(f'rc={rc} {"; ".join(bad[:3]) or (er or out)[-200:]}')
        else:
            own += parse_bw(out, kind)
    if err:
        raise RuntimeError(f'{name}: ior ' + ' | '.join(err))
    first, last = min(r[4] for r in res), max(r[5] for r in res)
    both = min(r[5] for r in res) - max(r[4] for r in res)
    wall = last - first
    return phase_bytes(a, name) / 2**20 / wall, {'wall_s': round(wall, 2), 'overlap_s': round(max(0, both), 2),
                                                 'jobs_own_sum_MiBs': round(own, 1)}


def one_run(a, n, k, tag):
    validate_ranks(a.np, a.mounts)
    config = measurement_config(a)
    rundir = Path(a.out) / f'{tag}-n{n}-r{k}'
    rundir.mkdir(parents=True, exist_ok=True)
    cell = Cell(a, n, rundir)
    res = {'comparison_config': config, 'tag': tag, 'members': n, 'run': k, 'np': a.np, 'mounts': a.mounts, 'transport': 'rdma' if a.rdma_dev else 'tcp',
           'easy_t': a.easy_t, 'easy_b': a.easy_b, 'hard_s': a.hard_s, 'quota': a.quota,
           'start': time.strftime('%Y-%m-%d %H:%M:%S %z'), 'loadavg_before': open('/proc/loadavg').read().strip(),
           'other_gate_procs': sh(['pgrep', '-af', GATE_RE]).stdout.strip(),
           'host': os.uname().nodename, 'MBs': {}, 'detail': {}, 'cpu': {}, 'errors': [], 'remount': a.remount,
           'ior': a.ior, 'mpiexec': a.mpiexec, 'tree': str(cell.tree), 'efs_env': {k: v for k, v in cell.env.items() if k.startswith('EFS_')},
           'other_procs_seen': sh(['pgrep', '-af', GATE_RE + '|efsd|efs-fuse']).stdout.strip().count('\n') + 1}
    mon, seen = None, set()
    try:
        seen |= foreign_procs(cell.work)
        cell.start()
        res['members_up'] = n
        res['efsd_argv'] = cell.argvs
        cell.mount()
        for j, mnt in enumerate(cell.mnts):  # one namespace: each job gets its own directory
            (mnt / f'ior{j}' / 'easy').mkdir(parents=True)
            (mnt / f'ior{j}' / 'hard').mkdir(parents=True)
        mon = Monitor(cell.groups(), disk_dev(cell.work))
        mon.start()
        for name, kind, argv in phases(a):
            if kind == 'read' and a.remount:
                if cell.unmount():
                    res['errors'].append('unmount before ' + name)
                cell.mount()
            if kind == 'read' and name.replace('read', 'write') not in res['MBs']:
                res['errors'].append(name + ': skipped, its write phase failed')
                continue
            t0 = time.time()
            try:
                res['MBs'][name], res['detail'][name] = run_ior(cell, name, kind, argv, a)
            except Exception as e:
                res['errors'].append(f'{name}: {e}')
            res['cpu'][name] = mon.window(t0, time.time())
            seen |= foreign_procs(cell.work)
    except Exception as e:
        res['errors'].append(str(e))
    finally:
        for p in cell.jobs:  # stop ior before unmount (an interrupt may land mid-phase)
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait()
        if mon:
            mon.stop_ev.set()
            mon.join()
            (rundir / 'samples.json').write_text(json.dumps(mon.rows))
        seen |= foreign_procs(cell.work)
        res['foreign_procs'] = sorted(seen)[:20]
        res['members_alive_at_end'] = [p.poll() is None for p in cell.procs]
        res['unmount_rc'] = cell.unmount()
        res['efsd_rc'] = cell.stop()
        res['loadavg_after'] = open('/proc/loadavg').read().strip()
        res['end'] = time.strftime('%Y-%m-%d %H:%M:%S %z')
        res['valid'] = bool(not res['errors'] and len(res['MBs']) == 4 and len(cell.procs) == n
                            and not seen and all(res['members_alive_at_end']) and res['efsd_rc'] == [0] * n and res['unmount_rc'] == 0)
        (rundir / 'result.json').write_text(json.dumps(res, indent=1))
        for lg in cell.work.glob('*.log'):
            shutil.copy(lg, rundir / lg.name)
        if not a.keep:
            cell.remove_tree()
    return res


def summarize(out):
    allruns = [json.loads(p.read_text()) for p in sorted(Path(out).glob('*/result.json'))]
    runs = [r for r in allruns if r.get('valid')]
    if len({comparison_key(r) for r in runs}) > 1:
        raise ValueError('incompatible comparison configurations; summarize each frozen configuration separately')
    cats = ['easy_write', 'easy_read', 'hard_write', 'hard_read']
    ns = sorted({r['members'] for r in runs})
    lines = ['| category | ' + ' | '.join(f'{n} members MiB/s (median, min..max, runs)' for n in ns) + ' | D48 rule check |', '|' + '---|' * (len(ns) + 2)]
    for c in cats:
        cells, st = [], []
        for n in ns:
            v = [r['MBs'][c] for r in runs if r['members'] == n]
            st.append((statistics.median(v), max(v) - min(v), len(v)))
            cells.append(f'{st[-1][0]:.0f} ({min(v):.0f}..{max(v):.0f}, n={len(v)})')
        lines.append(f'| {c} | ' + ' | '.join(cells) + f' | {rises(st)} |')
    lines.append(f'\n{len(runs)} of {len(allruns)} runs counted (valid: no phase error or ior WARNING/ERROR, no other session efsd/efs-fuse/ior/gate process seen at any phase boundary, every member alive at the end, every efsd stopped rc 0, clean unmounts); dropped: '
                 + (', '.join(p.parent.name for p in sorted(Path(out).glob('*/result.json')) if not json.loads(p.read_text()).get('valid')) or 'none'))
    return '\n'.join(lines)


def rises(st):
    """D48: the median is higher at each step by more than the run-to-run spread (max-min; the larger of the two cells)."""
    if any(s is None or s[2] < 3 for s in st) or len(st) < 2:
        return 'NOT ENOUGH RUNS'
    ok = all(b[0] - a[0] > max(a[1], b[1]) for a, b in zip(st, st[1:]))
    return 'rule met' if ok else 'rule not met'


def selftest():
    t = 'x\nSummary of all tests:\nOperation Max(MiB) Min(MiB) Mean(MiB)\nwrite 1234.50 1 2 3\nread 7.0 1 2 3\n'
    assert parse_bw(t, 'read') == 7.0 and parse_bw(t, 'write') == 1234.5
    assert rises([(100, 5, 3), (200, 10, 3), (300, 5, 3)]) == 'rule met'
    assert rises([(100, 60, 3), (150, 10, 3)]) == 'rule not met'
    assert rises([(100, 5, 2), (200, 5, 3)]) == 'NOT ENOUGH RUNS'
    ns = argparse.Namespace(easy_t='2m', easy_b='1g', hard_s=10)
    assert [p[0] for p in phases(ns)] == ['easy_write', 'easy_read', 'hard_write', 'hard_read']
    assert to_bytes('2g') == 2**31 and to_bytes('512m') == 2**29 and to_bytes('47008') == 47008
    assert ior_complaints('ok\nWARNING: task 3, partial write()\nERROR: x\nfine') == ['WARNING: task 3, partial write()', 'ERROR: x']
    assert ior_complaints('Max Write: 1') == []
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        for i, ok in enumerate((True, False, True, True)):
            os.makedirs(f'{d}/r{i}')
            config = dict(tag='test', np=4, mounts=1, easy_t='2m', easy_b='1g', hard_s=10, quota='200G', remount=True,
                          rdma_dev=None, efsd_arg=None, host='fixture', binaries={k: '0'*64 for k in ('efsd', 'efs-fuse', 'efs-mgmt', 'ior', 'mpiexec')})
            json.dump({'comparison_config': config, 'members': 3, 'valid': ok, 'MBs': {c: 100.0 + i for c in ('easy_write', 'easy_read', 'hard_write', 'hard_read')}}, open(f'{d}/r{i}/result.json', 'w'))
        out = summarize(d)
        assert '3 of 4 runs counted' in out and 'dropped: r1' in out, out
    print('selftest ok')


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    r = sp.add_parser('run')
    r.add_argument('--tree', required=True, help='built tree: efsd, efs-fuse, efs-mgmt, scripts/client.sh (production build)')
    r.add_argument('--ior', required=True)
    r.add_argument('--mpiexec', required=True)
    r.add_argument('--out', required=True)
    r.add_argument('--work', default='/tmp/efs-p1-work')
    r.add_argument('--tag', default='tcp')
    r.add_argument('--members', default='3,6,9')
    r.add_argument('--runs', type=int, default=3)
    r.add_argument('--np', type=int, default=16, help='ior tasks, identical for every member count')
    r.add_argument('--mounts', type=int, default=1, help='control: M concurrent ior jobs, one per mount, np/M tasks each')
    r.add_argument('--easy-t', default='2m')
    r.add_argument('--easy-b', default='512m', help='bytes per task per easy file')
    r.add_argument('--hard-s', type=int, default=4000, help='segments per task, 47008 bytes each')
    r.add_argument('--quota', default='200G')
    r.add_argument('--port-base', type=int, default=18900)
    r.add_argument('--rdma-dev')
    r.add_argument('--efsd-arg', action='append')
    r.add_argument('--no-remount', dest='remount', action='store_false', help='default remounts before each read phase (client caches)')
    r.add_argument('--start-deadline', type=float, default=180, help='seconds for all members to listen and form')
    r.add_argument('--pause-file', help='when this file exists, stop after the run in flight')
    r.add_argument('--resume', action='store_true', help='skip cells whose result.json is already valid')
    r.add_argument('--keep', action='store_true')
    s = sp.add_parser('summarize')
    s.add_argument('--out', required=True)
    sp.add_parser('selftest')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'summarize':
        print(summarize(a.out))
        return
    validate_ranks(a.np, a.mounts)
    inherited = sorted(k for k in os.environ if k.startswith('EFS_'))
    if inherited:
        raise SystemExit('refusing to run with inherited ' + ', '.join(inherited))
    for sig in (signal.SIGTERM, signal.SIGHUP):  # clean up like Ctrl-C
        signal.signal(sig, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    # interleave members within each repeat so a slow hour hits every size alike
    for k in range(1, a.runs + 1):
        for n in map(int, a.members.split(',')):
            if a.pause_file and Path(a.pause_file).exists():
                print('pause file present: stopping before the next run', flush=True)
                return
            old = Path(a.out) / f'{a.tag}-n{n}-r{k}' / 'result.json'
            if a.resume and old.exists():
                previous = json.loads(old.read_text())
                if previous.get('valid'):
                    if comparison_key(previous) != comparison_key({'comparison_config': measurement_config(a)}):
                        raise ValueError('resume configuration differs from saved run')
                    continue
            r_ = one_run(a, n, k, a.tag)
            print(f'n={n} run={k} {r_["MBs"]} valid={r_["valid"]} errors={r_["errors"]}', flush=True)


if __name__ == '__main__':
    main()

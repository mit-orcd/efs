#!/usr/bin/env python3
"""D48 / H6: ior throughput against the member count, N efsd on one host.

  run:       ior_scaling.py run --tree T --ior IOR --mpiexec MPIEXEC --out DIR [--members 3,6,9] [--runs 3]
  summarize: ior_scaling.py summarize --out DIR
  selftest:  ior_scaling.py selftest

One run = fresh stores, N members on 127.0.0.1 private ports, one client mount, the four
ior phases (easy write, easy read, hard write, hard read), unmount, stop. Writes
DIR/<tag>-n<N>-r<K>/{result.json,ior-*.log,efsd-*.log} and per-phase CPU/disk/memory
samples of our own processes. Waits only on the conditions qualify.py waits on (member
answers raft-getattr, mount serves); the 1 s sampler tick is a measurement interval.
The ior options are in PHASES below; the page ior-scaling-baseline-20261124.md says why.
"""
import argparse, json, os, re, shutil, socket, statistics, subprocess, sys, threading, time
from pathlib import Path

RESERVED = {17432, 17433, 17434, 17435, 27432, 27433}
GATE_RE = 'make_test_summary|sanitizer_check|qualify.py'


def phases(a):
    """(name, kind, ior argv). easy: file per process, 2 MiB sequential (IO500 ior-easy).
    hard: one shared file, 47008-byte transfers, block = transfer, interleaved segments (IO500 ior-hard)."""
    easy = ['-a', 'POSIX', '-F', '-e', '-C', '-i', '1', '-t', a.easy_t, '-b', a.easy_b, '-o', 'D/easy/f']
    hard = ['-a', 'POSIX', '-e', '-C', '-i', '1', '-t', '47008', '-b', '47008', '-s', str(a.hard_s), '-o', 'D/hard/f']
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
        return {k: {'mean': round(statistics.mean(r[k] for r in rs), 2), 'max': round(max(r[k] for r in rs), 2)} for k in keys}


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
        if a.rdma_dev:
            self.env['EFS_RDMA_DEV'] = a.rdma_dev
        self.procs = []

    def mgmt(self, *args):
        try:
            return sh([str(self.tree / 'efs-mgmt'), *map(str, args)], env=self.env, timeout=30)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(args, 124, '', 'timeout')

    def wait_listening(self, i, p):
        host, port = self.addrs[i].split(':')
        while p.poll() is None:
            try:
                socket.create_connection((host, int(port)), timeout=1).close()
                return
            except OSError:
                pass
        raise RuntimeError(f'efsd n{i + 1} exited rc={p.returncode}')

    def wait_ready(self):
        """Every member answers raft-getattr, as qualify.py wait_ready (the cluster forms when all N joined)."""
        for i, p in enumerate(self.procs):
            while self.mgmt('raft-getattr', self.addrs[i], 1).returncode:
                if p.poll() is not None:
                    raise RuntimeError(f'efsd n{i + 1} exited rc={p.returncode}')

    def start(self):
        (self.work / 'tmp').mkdir(parents=True)
        for i in range(self.n):
            store = self.work / f'n{i + 1}'
            store.mkdir()
            argv = [str(self.tree / 'efsd')] + (['--join', self.addrs[0], '--listen', self.addrs[i]] if i else [self.addrs[0]])
            argv += [str(store), '--quota', self.a.quota, '--discovery-port', '0']
            if self.a.efsd_arg:
                argv += self.a.efsd_arg
            log = open(self.d / f'efsd-n{i + 1}.log', 'wb')
            p = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, env=self.env)
            self.procs.append(p)
            self.wait_listening(i, p)  # the seed must listen before a joiner starts
        self.wait_ready()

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

    def groups(self):
        return {'efsd': lambda: [p.pid for p in self.procs if p.poll() is None],
                'fuse': lambda: [q for q in pids_with(f'{self.work}/mnt') if open(f'/proc/{q}/comm').read().strip() == 'efs-fuse'],
                'ior': lambda: [q for q in pids_with(f'{self.work}/') if open(f'/proc/{q}/comm').read().strip() == 'ior']}


def run_ior(cell, name, kind, argv, a, np_):
    """One ior job per mount (default one mount: all tasks share it); with --mounts M the M jobs
    run concurrently, np/M tasks each, and the throughputs add (each job times its own window)."""
    m = len(cell.mnts)
    jobs = []
    for j, mnt in enumerate(cell.mnts):
        av = [x.replace('D/', str(mnt / f'ior{j}') + '/') for x in argv]
        cmd = [a.mpiexec, '-n', str(np_ // m), a.ior] + av
        jobs.append((cmd, subprocess.Popen(cmd, env=cell.env, cwd=cell.work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)))
    total, err = 0.0, []
    for j, (cmd, p) in enumerate(jobs):
        out, er = p.communicate()
        (cell.d / (f'ior-{name}.log' if m == 1 else f'ior-{name}-m{j}.log')).write_text(' '.join(cmd) + '\n' + out + '\n--- stderr\n' + er)
        if p.returncode:
            err.append(f'rc={p.returncode}: {(er or out)[-300:]}')
        else:
            total += parse_bw(out, kind)
    if err:
        raise RuntimeError(f'{name}: ior ' + ' | '.join(err))
    return total


def one_run(a, n, k, tag):
    rundir = Path(a.out) / f'{tag}-n{n}-r{k}'
    rundir.mkdir(parents=True, exist_ok=True)
    cell = Cell(a, n, rundir)
    res = {'tag': tag, 'members': n, 'run': k, 'np': a.np, 'mounts': a.mounts, 'transport': 'rdma' if a.rdma_dev else 'tcp',
           'easy_t': a.easy_t, 'easy_b': a.easy_b, 'hard_s': a.hard_s, 'quota': a.quota,
           'start': time.strftime('%Y-%m-%d %H:%M:%S %z'), 'loadavg_before': open('/proc/loadavg').read().strip(),
           'other_gate_procs': sh(['pgrep', '-u', str(os.getuid()), '-af', GATE_RE]).stdout.strip(),
           'host': os.uname().nodename, 'MBs': {}, 'cpu': {}, 'errors': []}
    mon = None
    try:
        cell.start()
        res['members_up'] = n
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
                res['MBs'][name] = run_ior(cell, name, kind, argv, a, a.np)
            except Exception as e:
                res['errors'].append(f'{name}: {e}')
            res['cpu'][name] = mon.window(t0, time.time())
    except Exception as e:
        res['errors'].append(str(e))
    finally:
        if mon:
            mon.stop_ev.set()
            mon.join()
            (rundir / 'samples.json').write_text(json.dumps(mon.rows))
        res['unmount_rc'] = cell.unmount()
        res['efsd_rc'] = cell.stop()
        res['loadavg_after'] = open('/proc/loadavg').read().strip()
        res['end'] = time.strftime('%Y-%m-%d %H:%M:%S %z')
        res['mem_used_GiB_end'] = None
        (rundir / 'result.json').write_text(json.dumps(res, indent=1))
        for lg in cell.work.glob('*.log'):
            shutil.copy(lg, rundir / lg.name)
        if not a.keep:
            shutil.rmtree(cell.work, ignore_errors=True)
    return res


def summarize(out):
    runs = [json.loads(p.read_text()) for p in sorted(Path(out).glob('*/result.json'))]
    cats = ['easy_write', 'easy_read', 'hard_write', 'hard_read']
    ns = sorted({r['members'] for r in runs})
    med = {}
    lines = ['| category | ' + ' | '.join(f'{n} members MiB/s (median, min..max, runs)' for n in ns) + ' | verdict |', '|' + '---|' * (len(ns) + 2)]
    for c in cats:
        cells, st = [], []
        for n in ns:
            v = [r['MBs'][c] for r in runs if r['members'] == n and c in r['MBs']]
            if v:
                st.append((statistics.median(v), max(v) - min(v), len(v)))
                cells.append(f'{st[-1][0]:.0f} ({min(v):.0f}..{max(v):.0f}, n={len(v)})')
            else:
                st.append(None)
                cells.append('-')
        v = rises(st)
        lines.append(f'| {c} | ' + ' | '.join(cells) + f' | {v} |')
    return '\n'.join(lines)


def rises(st):
    """D48: the median is higher at each step by more than the run-to-run spread (max-min; the larger of the two cells)."""
    if any(s is None or s[2] < 3 for s in st) or len(st) < 2:
        return 'NOT ENOUGH RUNS'
    ok = all(b[0] - a[0] > max(a[1], b[1]) for a, b in zip(st, st[1:]))
    return 'RISES' if ok else 'DOES NOT RISE'


def selftest():
    t = 'x\nSummary of all tests:\nOperation Max(MiB) Min(MiB) Mean(MiB)\nwrite 1234.50 1 2 3\nread 7.0 1 2 3\n'
    assert parse_bw(t, 'read') == 7.0 and parse_bw(t, 'write') == 1234.5
    assert rises([(100, 5, 3), (200, 10, 3), (300, 5, 3)]) == 'RISES'
    assert rises([(100, 60, 3), (150, 10, 3)]) == 'DOES NOT RISE'
    assert rises([(100, 5, 2), (200, 5, 3)]) == 'NOT ENOUGH RUNS'
    ns = argparse.Namespace(easy_t='2m', easy_b='1g', hard_s=10)
    assert [p[0] for p in phases(ns)] == ['easy_write', 'easy_read', 'hard_write', 'hard_read']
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
    Path(a.out).mkdir(parents=True, exist_ok=True)
    # interleave members within each repeat so a slow hour hits every size alike
    for k in range(1, a.runs + 1):
        for n in map(int, a.members.split(',')):
            r_ = one_run(a, n, k, a.tag)
            print(f'n={n} run={k} {r_["MBs"]} errors={r_["errors"]}', flush=True)


if __name__ == '__main__':
    main()

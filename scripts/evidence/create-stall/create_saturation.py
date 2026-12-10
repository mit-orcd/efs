#!/usr/bin/env python3
"""Devel create stall: new files per second and per-call latency under a parallel create load, on the tree this
file sits in. Adapted from the K236 saturation script (claude/k236-finish ad2bedd77,
scripts/evidence/k236/create_saturation.py).

Three loopback members over TCP. Each thread loops open(O_CREAT|O_EXCL) [+ pwrite(SIZE)] [+ fsync()] + close() in a
directory of its own for SECONDS. Mount i attaches to member 1 + i % 3 (as the K236 script), or to member 1 for
every mount with --one-member.

Prints one JSON line per shape: files per second (total, per mount, per thread min/max), per-second completions,
open/pwrite/fsync/close latency (median, p99, max, in ms), errors by call and errno, calls still running at the
end, and the members' commit growth per file.

Usage: create_saturation.py [--seconds S] [--size BYTES] [--fsync] [--one-member] SHAPE...
  SHAPE is MOUNTSxTHREADS:WRITES, e.g. 1x8:1 4x8:0 (WRITES is 0 or 1).
Ports: set EFS_EVIDENCE_PORTS=LOW-HIGH (tests/k33_daemons.py) to keep the members' ports in a range."""
import argparse, errno, json, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k


def commits(cluster):
    rc, out = k.mgmt(cluster.env, 'raft-status', cluster.ep(1))
    return sum(int(c) for c in re.findall(r'group \d+ hosted=\d+ .*?commit=(\d+)', out))


def space(cluster):
    """The status lines that name quota, used or free space (the members' own words)."""
    rc, out = k.mgmt(cluster.env, 'status', cluster.ep(1))
    return [l.strip() for l in out.splitlines() if re.search(r'quota|used|free', l, re.I)][:6]


def snapshot(cluster, mounts, pool, out, tag):
    """Stall evidence, once per shape: who waits in which call, the members' own status, and gdb backtraces of
    every member and mount (gdb attaches for a moment). Files go to OUT, named TAG-*."""
    import collections, subprocess
    waiting = collections.Counter(w.in_call[0] for w in pool if w.in_call)
    longest = max((time.monotonic() - w.in_call[1] for w in pool if w.in_call), default=0)
    out.mkdir(parents=True, exist_ok=True)
    for cmd in ('status', 'raft-status'):
        rc, text = k.mgmt(cluster.env, cmd, cluster.ep(1))
        (out / f'{tag}-{cmd}.txt').write_text(text)
    pids = {f'member{i}': p.pid for i, p in cluster.procs.items()}
    pids.update({f'mount{i}': m.p.pid for i, m in enumerate(mounts)})
    for name, pid in pids.items():
        r = subprocess.run(['gdb', '-p', str(pid), '-batch', '-ex', 'thread apply all bt 12'],
                           capture_output=True, text=True, timeout=120)
        (out / f'{tag}-{name}.bt').write_text(r.stdout + r.stderr)
    return {'waiting_in': dict(waiting), 'longest_wait_s': round(longest, 1), 'used_bytes': used_bytes(cluster)}


def k_quota(text):
    return int(text[:-1]) * {'K': 1 << 10, 'M': 1 << 20, 'G': 1 << 30}[text[-1].upper()] if text[-1].isalpha() else int(text)


def host_info(path):
    """Free space of the file system holding PATH and the host's available memory, in MiB."""
    st = os.statvfs(path)
    mem = {l.split(':')[0]: int(l.split()[1]) for l in open('/proc/meminfo')}
    return {'fs_free_mib': st.f_bavail * st.f_frsize >> 20, 'fs_total_mib': st.f_blocks * st.f_frsize >> 20,
            'mem_available_mib': mem['MemAvailable'] >> 10, 'mem_total_mib': mem['MemTotal'] >> 10}


def parse_status(out):
    """The members' used bytes (in the node list's order) and the answering member's own reclaim fields."""
    kv = dict(re.findall(r'(phys_refused|phys_avail_bytes|reclaim_pending_bytes|reclaim_credited_bytes|data_usage_bytes|unlinked_file_bytes)=(\d+)', out))
    return [int(x) for x in re.findall(r'^\s+bytes: used=(\d+) ', out, re.M)], {k_: int(v) for k_, v in kv.items()}


def probe(cluster, member, wall_start, stop, rows, period=0.1):
    """Member MEMBER's own `efs-mgmt status` and `gc-status`, back to back with PERIOD as the shortest gap: [seconds since WALL_START,
    used bytes of the three members, phys_refused, phys_avail_bytes, reclaim_pending_bytes, reclaim_credited_bytes]."""
    while not stop.is_set():
        t0 = time.time()
        rc, out = k.mgmt(cluster.env, 'status', cluster.ep(member))
        used = parse_status(out)[0]
        rc, out = k.mgmt(cluster.env, 'gc-status', cluster.ep(member))   # phys_refused is in the member's own gc-status
        kv = parse_status(out)[1]
        rows.append([round(t0 - wall_start, 3), used, kv.get('phys_refused'), kv.get('phys_avail_bytes'),
                     kv.get('reclaim_pending_bytes'), kv.get('reclaim_credited_bytes')])
        stop.wait(max(0.0, period - (time.time() - t0)))


def probe_summary(rows_by_member, quota, degraded_at):
    """Per member: sample count and gaps, phys_refused maximum, the first sample at or above the quota, and at the first
    `written degraded` line (member's own log, seconds since the shape start) the last sample before it."""
    out = {}
    for mem, rows in rows_by_member.items():
        gaps = sorted(b[0] - a[0] for a, b in zip(rows, rows[1:]))
        own = lambda r: r[1][mem - 1] if len(r[1]) >= mem else None
        refused = [r[2] for r in rows if r[2] is not None]
        full = next((r[0] for r in rows if own(r) is not None and own(r) >= quota), None)
        d = {'samples': len(rows), 'gap_median_ms': round(gaps[len(gaps) // 2] * 1000) if gaps else None,
             'gap_max_ms': round(gaps[-1] * 1000) if gaps else None, 'phys_refused_max': max(refused) if refused else None,
             'first_used_at_quota_s': full, 'used_max': max((own(r) for r in rows if own(r) is not None), default=None),
             'degraded_at_s': degraded_at.get(mem, [])[:3], 'before_first_degraded': None}
        if d['degraded_at_s']:
            t = d['degraded_at_s'][0]
            before = [r for r in rows if r[0] <= t]
            if before:
                r = before[-1]
                d['before_first_degraded'] = {'sample_s': r[0], 'used': own(r), 'used_all': r[1], 'phys_refused': r[2],
                                              'phys_avail': r[3], 'pending': r[4], 'credited': r[5]}
        out[f'member{mem}'] = d
    return out


def degraded_times(cluster, wall_start):
    """Per member: seconds since WALL_START of every `written degraded` line."""
    import datetime
    out = {}
    for i in cluster.ports:
        ts = []
        for l in (cluster.dir / f'n{i}.log').read_text(errors='replace').splitlines():
            m = re.match(r'(\S+Z) packer:.*written degraded', l)
            if m:
                ts.append(round(datetime.datetime.strptime(m[1], '%Y-%m-%dT%H:%M:%S.%fZ').replace(
                    tzinfo=datetime.timezone.utc).timestamp() - wall_start, 3))
        out[i] = ts
    return out


def recover(directory, seconds, size):
    """After the shape: create one new file after another (open, pwrite, close) for up to SECONDS; [seconds since the
    start, errno of the first failing call or 0, seconds the attempt took]. Stops after three successes in a row."""
    t0, rows, ok, n = time.monotonic(), [], 0, 0
    while time.monotonic() - t0 < seconds and ok < 3:
        n += 1
        t, e, fd = time.monotonic(), 0, None
        try:
            fd = os.open(directory / f'r{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.pwrite(fd, b'd' * size, 0)
        except OSError as ex:
            e = 'open:' + errno.errorcode.get(ex.errno, str(ex.errno)) if fd is None else 'pwrite:' + errno.errorcode.get(ex.errno, str(ex.errno))
        if fd is not None:
            try:
                os.close(fd)
            except OSError as ex:
                e = e or errno.errorcode.get(ex.errno, ex.errno)
        rows.append([round(t - t0, 1), e, round(time.monotonic() - t, 2)])
        ok = ok + 1 if e == 0 else 0
    return rows


def used_bytes(cluster):
    rc, out = k.mgmt(cluster.env, 'status', cluster.ep(1))
    return [int(x) for x in re.findall(r'^\s+bytes: used=(\d+) ', out, re.M)]   # the members' lines, not 'Usable bytes:'


def pack_counters(cluster):
    """Per member, in the node list's order: [put_errors, degraded, admit_errors, files_packed] since its start."""
    rc, out = k.mgmt(cluster.env, 'pack-compact', cluster.ep(1))
    return [[int(re.search(rf'\b{n}=(\d+)', l)[1]) for n in ('put_errors', 'degraded', 'admit_errors', 'files_packed')]
            for l in out.splitlines() if l.lstrip().startswith('packer:')]


def sampler(cluster, start, stop, samples, counters):
    """Once a second: seconds since START, every member's used bytes, and (apart) its packer counters."""
    while not stop.is_set():
        samples.append([round(time.monotonic() - start, 1)] + used_bytes(cluster))
        counters.append([samples[-1][0]] + pack_counters(cluster))
        stop.wait(1)


def log_lines(path, n=12):
    """The mount's own lines about full members, first and last few."""
    lines = [l for l in Path(path).read_text(errors='replace').splitlines() if re.search(r'full|quota|reclaim|accepted', l, re.I)]
    return lines[:n] + (['...'] + lines[-n:] if len(lines) > n else [])


def member_lines(cluster, pattern, n=6):
    """Per member: the first and last N log lines that match PATTERN (the packer's telemetry line, say)."""
    out = {}
    for i in cluster.ports:
        lines = [l for l in (cluster.dir / f'n{i}.log').read_text(errors='replace').splitlines() if re.search(pattern, l)]
        out[f'member{i}'] = lines[:n] + (['...'] + lines[-n:] if len(lines) > n else [])
    return out


def verify(dirs, size, writes):
    """After the shape: read back the first and last 10 files of every directory; what a program sees after close()."""
    checked, bad, errs = 0, 0, {}
    for m, d in dirs:
        names = sorted(os.listdir(d), key=lambda n: int(n[1:]))
        for name in names[:10] + names[-10:]:
            try:
                with open(d / name, 'rb') as f:
                    data = f.read()
                checked += 1
                bad += data != (b'd' * size if writes else b'')
            except OSError as e:
                errs[errno.errorcode.get(e.errno, e.errno)] = errs.get(errno.errorcode.get(e.errno, e.errno), 0) + 1
    return {'checked': checked, 'wrong_content': bad, 'errors': errs}


def packer_series(cluster, wall_start, seconds):
    """Member 1's packer telemetry per second since WALL_START (epoch): [second, used_pct, files packed in that second
    (both groups), lag_s, rate]. The line is written about every 20 ms while the packer packs."""
    import datetime
    packed, last, rows = {}, {}, {}
    for l in (cluster.dir / 'n1.log').read_text(errors='replace').splitlines():
        m = re.match(r'(\S+Z) packer: group=(\d+) .*?busy=(\d) .*?lag_s=(\d+) rate=(\d+) .*?used_pct=([\d.]+) .*?packed_total=(\d+)', l)
        if not m:
            continue
        t = datetime.datetime.strptime(m[1], '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=datetime.timezone.utc).timestamp() - wall_start
        if t < 0 or t > seconds + 40:
            continue
        sec, g, total = int(t), m[2], int(m[7])
        prev = last.get(g, total if not packed else 0)
        packed[sec] = packed.get(sec, 0) + max(0, total - last.get(g, total))
        last[g] = total
        rows[sec] = [sec, float(m[6]), None, int(m[4]), int(m[5])]
    return [[r[0], r[1], packed.get(r[0], 0), r[3], r[4]] for r in (rows[k] for k in sorted(rows))]


def packer_counts(cluster):
    """Per member: how many packer failure lines ('written degraded', and every other packer line that is not routine
    telemetry) its log holds so far, and the last two 'packer: segments' lines."""
    out = {}
    other = re.compile(r'packer: (?!group=|segments group|started|backfill)')
    for i in cluster.ports:
        lines = (cluster.dir / f'n{i}.log').read_text(errors='replace').splitlines()
        out[f'member{i}'] = {'written_degraded': sum('written degraded' in l for l in lines),
                             'other_failure_lines': sum(bool(other.search(l)) and 'written degraded' not in l for l in lines),
                             'other_lines': [l[l.find('packer:'):][:200] for l in lines if other.search(l) and 'written degraded' not in l][:3],
                             'segments_last': [l[l.find('packer:'):] for l in lines if 'packer: segments group' in l][-2:]}
    return out


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))] * 1000, 2)


class Worker(threading.Thread):
    def __init__(self, directory, args, writes, start, until):
        super().__init__(daemon=True)
        self.d, self.a, self.writes, self.start_t, self.until = directory, args, writes, start, until
        self.count, self.lat, self.errors, self.done_at = 0, {'open': [], 'pwrite': [], 'fsync': [], 'close': []}, {}, []
        self.samples, self.failed, self.failed_flag = [], [], False
        self.in_call = None   # (call name, monotonic start) while a call runs

    def call(self, name, fn, *a):
        t = time.monotonic()
        self.in_call = (name, t)
        self.failed_flag = False
        try:
            return fn(*a)
        except OSError as e:
            self.failed_flag = True
            key = f'{name}:{errno.errorcode.get(e.errno, e.errno)}'
            self.errors[key] = self.errors.get(key, 0) + 1
            if len(self.samples) < 400:
                self.samples.append([key, round(time.monotonic() - t, 1), round(t - self.start_t, 1)])   # call, s waited, s into the shape
            return None
        finally:
            self.lat[name].append(time.monotonic() - t)
            self.in_call = None

    def run(self):
        data = b'd' * self.a.size
        n = 0
        while time.monotonic() < self.until:
            fd = self.call('open', os.open, self.d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            n += 1
            if fd is None:
                continue
            if self.writes:
                n_written = self.call('pwrite', os.pwrite, fd, data, 0)
                if n_written is not None and n_written != len(data):
                    self.errors['pwrite:short'] = self.errors.get('pwrite:short', 0) + 1
            if self.a.fsync:
                self.call('fsync', os.fsync, fd)
            self.call('close', os.close, fd)
            if self.failed_flag:
                self.failed.append(f'f{n - 1}')
            self.count += 1
            self.done_at.append(time.monotonic() - self.start_t)


def shape(cluster, mounts, threads, writes, tag, idle_per_s, a):
    dirs = []
    for m, mount in enumerate(mounts):
        for t in range(threads):
            d = mount.path / f'{tag}-{m}-{t}'
            os.mkdir(d)
            dirs.append((m, d))
    time.sleep(1)   # the mkdirs and the last shape's releases are not counted
    space_before = space(cluster)
    samples, counters, stop = [], [], threading.Event()
    sampler_thread = threading.Thread(target=sampler, args=(cluster, time.monotonic(), stop, samples, counters), daemon=True)
    sampler_thread.start()
    host_start = host_info(str(cluster.dir))
    before, start, wall_start = commits(cluster), time.monotonic(), time.time()
    rows = {i: [] for i in cluster.ports} if a.probe else {}
    probes = [threading.Thread(target=probe, args=(cluster, i, wall_start, stop, rows[i]), daemon=True) for i in rows]
    for t_ in probes:
        t_.start()
    pool = [Worker(d, a, writes, start, start + a.seconds) for m, d in dirs]
    for w in pool:
        w.start()
    # A call that never returns is a finding, not a reason to hang the run: wait at most GRACE past the end.
    snap, last_total, last_change = None, 0, time.monotonic()
    while any(w.is_alive() for w in pool) and time.monotonic() < start + a.seconds + a.grace:
        time.sleep(0.25)
        total = sum(w.count for w in pool)
        if total != last_total:
            last_total, last_change = total, time.monotonic()
        elif snap is None and (a.snapshot or a.probe) and time.monotonic() - last_change > 2:
            snap = {'at_s': round(time.monotonic() - start, 1), 'host': host_info(str(cluster.dir))}
            if a.snapshot:
                snap.update(snapshot(cluster, mounts, pool, Path(a.snapshot), tag))
            else:
                snap['used_bytes'] = used_bytes(cluster)
            last_change = time.monotonic()
    took = time.monotonic() - start
    stuck = [{'call': w.in_call[0], 'running_s': round(time.monotonic() - w.in_call[1], 1)}
             for w in pool if w.is_alive() and w.in_call]
    recovery = recover(dirs[0][1], a.recover, a.size) if a.recover and writes else None
    stop.set(); sampler_thread.join()
    for t_ in probes:
        t_.join()
    time.sleep(1)
    grown = commits(cluster) - before - idle_per_s * (took + 1)
    files = sum(w.count for w in pool)
    per_mount = [round(sum(w.count for (m, _), w in zip(dirs, pool) if m == i) / a.seconds) for i in range(len(mounts))]
    per_thread = sorted(w.count for w in pool)
    secs = int(a.seconds) + 1
    timeline = [0] * secs
    for w in pool:
        for t in w.done_at:
            timeline[min(secs - 1, int(t))] += 1
    lat = {}
    for call in ('open', 'pwrite', 'fsync', 'close'):
        xs = [x for w in pool for x in w.lat[call]]
        if xs:
            lat[call] = {'n': len(xs), 'p50_ms': pct(xs, .5), 'p99_ms': pct(xs, .99), 'max_ms': pct(xs, 1)}
    errors = {}
    for w in pool:
        for key, n in w.errors.items():
            errors[key] = errors.get(key, 0) + n
    failed = [(d, name) for (m, d), w in zip(dirs, pool) for name in w.failed]
    failed_check = None
    if failed:
        size_counts, wrong, missing = {}, 0, 0
        for d, name in failed:
            try:
                with open(d / name, 'rb') as f:
                    data = f.read()
                size_counts[len(data)] = size_counts.get(len(data), 0) + 1
                wrong += data != b'd' * a.size
            except FileNotFoundError:
                missing += 1
            except OSError as e:
                size_counts[errno.errorcode.get(e.errno, e.errno)] = size_counts.get(errno.errorcode.get(e.errno, e.errno), 0) + 1
        failed_check = {'close_failed_files': len(failed), 'missing': missing, 'sizes': size_counts, 'wrong_content': wrong}
    degraded = degraded_times(cluster, wall_start) if a.probe else {}
    return {'host_start': host_start, 'failed_check': failed_check, 'recovery': recovery,
            'probe': probe_summary(rows, k_quota(a.quota), degraded) if a.probe else None,
            'probe_rows': {f'member{i}': r for i, r in rows.items()} if a.probe_rows else None,
            'commits_per_s': round((grown + idle_per_s * (took + 1)) / (took + 1)), 'space_before': space_before,
            'space_after': space(cluster), 'files_per_s': round(files / a.seconds), 'per_mount_per_s': per_mount,
            'per_thread_files_min_max': [per_thread[0], per_thread[-1]], 'per_second': timeline,
            'latency': lat, 'errors': errors, 'stuck': stuck, 'snapshot': snap, 'packer_counts': packer_counts(cluster),
            'live_file_bytes': files * a.size if writes else 0, 'error_samples': sorted([x for w in pool for x in w.samples], key=lambda x: x[2])[:400], 'packer_per_s': packer_series(cluster, wall_start, a.seconds) if snap else None, 'readback': verify(dirs, a.size, writes) if a.verify else None, 'used_bytes_per_s': samples, 'pack_counters_per_s': counters,
            'packer_log': member_lines(cluster, r'packer: group') if snap else None,
            'packer_failures': member_lines(cluster, r'packer: (?!group=)', 4) if snap else None,
            'mount_log': {f'mount{i}': log_lines(m.logp) for i, m in enumerate(mounts)} if snap else None, 'loop_s': round(took, 1),
            'commits_per_file': round(grown / files, 2) if files else None}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--seconds', type=float, default=4)
    p.add_argument('--grace', type=float, default=60)
    p.add_argument('--size', type=int, default=4096)
    p.add_argument('--fsync', action='store_true')
    p.add_argument('--quota', default='1G', help='per-member quota (k33_daemons default 1G)')
    p.add_argument('--snapshot', help='DIR: when no file completes for 2 s, save status and gdb backtraces there')
    p.add_argument('--verify', action='store_true', help='read back 20 files per directory after each shape')
    p.add_argument('--env', action='append', default=[], help='KEY=VALUE for the members and mounts (repeatable)')
    p.add_argument('--probe', action='store_true', help='sample each member\'s own status every 100 ms (phys_refused, used bytes)')
    p.add_argument('--probe-rows', action='store_true', help='also print every probe sample')
    p.add_argument('--recover', type=float, default=0, help='after the shape, create new files for up to S s until three close() succeed')
    p.add_argument('--one-member', action='store_true')
    p.add_argument('shapes', nargs='+')
    a = p.parse_args()
    shapes = []
    for s in a.shapes:
        m = re.fullmatch(r'(\d+)x(\d+):([01])', s)
        if not m:
            p.error(f'bad shape {s!r}')
        shapes.append((s, int(m[1]), int(m[2]), int(m[3])))
    work = Path(tempfile.mkdtemp(prefix='efs-createstall-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env.update(kv.split('=', 1) for kv in a.env)   # after the EFS_FAULT_ strip: --env EFS_FAULT_PACK_FAIL_BACKOFF_MS=3000
    cluster = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1, quota=a.quota)
        cluster.wait_members([1, 2, 3], 3)
        need = max(s[1] for s in shapes)
        mounts = [k.Mount(cluster, 1 if a.one_member else 1 + i % 3, f'm{i}') for i in range(need)]
        time.sleep(2)
        idle0 = commits(cluster); time.sleep(2); idle = (commits(cluster) - idle0) / 2
        print(json.dumps({'work': str(work), 'ports': cluster.ports, 'size': a.size, 'fsync': a.fsync,
                          'one_member': a.one_member, 'seconds': a.seconds, 'quota': a.quota, 'env': a.env,
                          'member_pids': {i: pr.pid for i, pr in cluster.procs.items()},
                          'mount_pids': [m.p.pid for m in mounts]}), flush=True)
        for i, (name, nm, threads, writes) in enumerate(shapes):
            r = shape(cluster, mounts[:nm], threads, writes, f's{i}', idle, a)
            print(json.dumps({'shape': name, **r}), flush=True)
            if r['stuck']:
                break   # a stuck call poisons later shapes; CREATESTALL_KEEP=1 holds the cluster instead
        if os.environ.get('CREATESTALL_KEEP'):
            print(json.dumps({'keep': str(work)}), flush=True)
            input()   # hold the cluster until stdin closes or a line arrives
    finally:
        cluster.stop_all()
    shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()

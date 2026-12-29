"""D173. Fill empty files on three private loopback members on fcstor011.

Run in a screen from a fresh astra102 directory. The first argument names
the directory holding efsd-meta, efs-mgmt and efs-bench. Keep every run.
"""
import json
import hashlib
import os
from pathlib import Path
import re
import signal
import socket
import subprocess as sp
import sys
import time

from d173_formation_sample import listening, ready, wait_for

UNIT = 1 << 20
ROOT = Path.cwd()
BIN = Path(sys.argv[1]).resolve(strict=True)
DAEMON, MGMT, BENCH = [BIN / name for name in ('efsd-meta', 'efs-mgmt', 'efs-bench')]
clock = time.monotonic


def record(event, **data):
    line = json.dumps(dict(event=event, time=time.time(), **data))
    with (ROOT / 'events.jsonl').open('a') as out:
        print(line, file=out)
    print(line, flush=True)


def status(endpoint):
    return sp.run([MGMT, 'raft-status', endpoint], text=True, capture_output=True, timeout=180)


def cpu(pid):
    fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf('SC_CLK_TCK')


def rss(pid):
    pages = int(Path(f'/proc/{pid}/statm').read_text().split()[1])
    return pages * os.sysconf('SC_PAGE_SIZE')


class Cluster:
    def __init__(self, label, cap, base, resume=False):
        self.label, self.cap, self.base = label, cap, base
        self.work = ROOT / label
        self.work.mkdir(exist_ok=resume)
        self.eps = [f'127.0.0.1:{base+i}' for i in range(3)]
        self.members = [None] * 3
        self.paths = [Path('/data1') / slot / ROOT.name / label / f'n{i+1}'
                      for i, slot in enumerate(('07', '08', '09'))]
        if not resume:
            for path in self.paths:
                path.mkdir(parents=True)
        self.total = 0

    def start(self, i, first):
        ep = self.eps[i]
        opts = ['--metadata-only', '--discovery-port', '0']
        args = [ep] if not i else ['--join', self.eps[0], '--listen', ep]
        with (self.work / f'n{i+1}.log').open('a') as out:
            if not i and first:
                sp.run([DAEMON, '--init-cluster', ep, self.paths[i], *opts],
                       stdout=out, stderr=sp.STDOUT, timeout=60, check=True)
            self.members[i] = sp.Popen([DAEMON, *args, self.paths[i], *opts], stdout=out, stderr=sp.STDOUT)

    def stop(self, ids):
        active = [(i, self.members[i]) for i in ids if self.members[i] is not None]
        for _, p in active:
            if p.poll() is None:
                p.terminate()
        failed = []
        for i, p in active:
            rc = p.wait(timeout=110)
            self.members[i] = None
            exit_file = self.paths[i] / 'mdraft/log/efsd.exit'
            required = {f'pid={p.pid}', 'outcome=orderly', 'rc=0', 'metadata_persist=done'}
            if rc or not exit_file.exists() or not required.issubset(exit_file.read_text().splitlines()):
                failed.append((i+1, p.pid, rc))
        record('stop', cluster=self.label, pids=[p.pid for _, p in active], failed=failed)
        if failed:
            raise RuntimeError(f'bad stop {failed}')

    def check(self):
        return wait_for(self.members, 'formation', lambda: ready(MGMT, self.eps, self.work, stored=True))

    def leaders(self):
        result = status(self.eps[0])
        result.check_returncode()
        leaders = {int(g): int(n) for g, n in re.findall(r'group([02])=node([123])\b', result.stdout)}
        if set(leaders) != {0, 2}:
            raise RuntimeError(result.stdout[:200])
        return leaders

    def open(self, resume=False):
        listeners = sp.check_output(['ss', '-ltn'], text=True)
        (self.work / ('continue-ports.log' if resume else 'ports.log')).write_text(listeners)
        for line in listeners.splitlines()[1:]:
            if self.base <= int(line.split()[3].rsplit(':', 1)[-1]) < self.base + 3:
                raise RuntimeError(f'busy endpoint {line}')
        if resume:
            self.continue_after_24()
        else:
            for i in range(3):
                self.start(i, True)
                wait_for(self.members[:i+1], self.eps[i], lambda: listening(self.base+i))
        if self.check() != list('123'):
            raise RuntimeError('member numbering differs from start order')
        record('open', cluster=self.label, leaders=self.leaders(), paths=list(map(str, self.paths)))

    def continue_after_24(self):
        """Continue a completed 16th batch after an orderly stop, without repeating it."""
        events = [json.loads(line) for line in (ROOT / 'events.jsonl').read_text().splitlines()]
        batches = [e for e in events if e['event'] == 'batch']
        if (events[0]['paths'] != list(map(str, self.paths)) or events[-1]['event'] != 'stop' or
                events[-1]['failed'] or len(events[-1]['pids']) != 3 or
                [e['files'] for e in batches] != [i*UNIT for i in range(1, 17)] or
                any(e['event'] == 'projection26' for e in events) or
                (self.work / 'create-17.log').exists()):
            raise RuntimeError('expected exactly 16 complete batches and three orderly stops')
        for line in (ROOT / 'binaries.sha256').read_text().splitlines():
            digest, name = line.split()
            if hashlib.sha256((BIN / name).read_bytes()).hexdigest() != digest:
                raise RuntimeError('changed binary')
        previous = next(e['disk'] for e in events if e['event'] == 'row' and e['files'] == 4*UNIT)
        disk = []
        for path in self.paths:
            exit_info = (path / 'mdraft/log/efsd.exit').read_text().splitlines()
            if not {'outcome=orderly', 'rc=0', 'metadata_persist=done'}.issubset(exit_info):
                raise RuntimeError('member did not stop normally')
            disk.append(int(sp.check_output(['du', '-s', '-B1', path], text=True).split()[0]))
        projected = [max(4*n, n+4*(n-old)) for n, old in zip(disk, previous)]
        seconds = 48*max(e['wall'] for e in batches)
        self.total = 16*UNIT
        self.limit = 64 if seconds < 21600 and max(projected) < 100 * (1<<30) else 16
        record('projection26', seconds=seconds, stopped_disk=disk, disk=projected, limit=self.limit*UNIT)
        for i in range(3):
            self.start(i, False)
        for i in range(3):
            wait_for(self.members, self.eps[i], lambda: status(self.eps[i]).returncode == 0)

    def batch(self):
        log = self.work / f'create-{self.total // UNIT + 1:02d}.log'
        cmd = [BENCH, '--meta-fill', self.eps[0], str(self.cap), str(self.total), str(UNIT), '32']
        start = clock()
        with log.open('x') as out:
            sp.run(cmd, stdout=out, stderr=sp.STDOUT, check=True)
        elapsed = clock() - start
        match = re.search(r'^created (\d+) seconds ([0-9.]+)', log.read_text(), re.M)
        if not match or int(match[1]) != UNIT:
            raise RuntimeError('incomplete batch')
        self.total += UNIT
        seconds = float(match[2])
        record('batch', cluster=self.label, files=self.total, create_seconds=seconds, wall=elapsed,
               rate=UNIT/seconds)
        return seconds, elapsed

    def checkpoint(self, elapsed):
        self.check()
        leaders = self.leaders()
        memory = [rss(p.pid) for p in self.members]
        storage, counts, timings = [], [], []
        for path, ep in zip(self.paths, self.eps):
            storage.append(int(sp.check_output(['du', '-s', '-B1', path], text=True).split()[0]))
            counts.append(sum(1 for d, _, names in os.walk(path) for n in names
                              if not (Path(d) / n).is_symlink()))
            t = clock()
            result = status(ep)
            timings.append(clock()-t)
            result.check_returncode()
        i = next(i for i in range(3) if i+1 not in leaders.values())
        record('before_restart', cluster=self.label, files=self.total, disk=storage,
               rss=memory, status=timings, regular_files=counts, restarting=i+1)
        self.stop([i])
        start = clock()
        self.start(i, False)
        while clock() - start < 180:
            if self.members[i].poll() is not None:
                raise RuntimeError('restarted member exited')
            response = status(self.eps[i])
            if response.returncode == 0 and f'node {i+1} ' in response.stdout:
                break
            time.sleep(.05)
        else:
            raise TimeoutError('no reply from restarted member')
        restart = clock() - start
        self.check()
        record('row', cluster=self.label, files=self.total, cap=self.cap, rate=UNIT/elapsed,
               disk=storage, bytes_per_file=[n/self.total for n in storage], rss=memory,
               restarted=i+1, restart=restart, status=timings, regular_files=counts)
        return storage

    def fill(self):
        limit = self.limit if self.total else (16 if self.label == 'A' else 4)
        worst = 0
        previous = None
        while self.total < limit * UNIT:
            elapsed, wall = self.batch()
            worst = max(worst, elapsed, wall)
            if self.total // UNIT not in (1, 4, 16, 64):
                continue
            storage = self.checkpoint(elapsed)
            if self.label == 'A' and self.total == UNIT:
                estimate = 16 * elapsed
                if estimate > 4 * 3600:
                    limit = 4
                record('projection24', seconds=estimate, from_create_seconds=16*elapsed, limit=limit*UNIT)
            if self.label == 'A' and self.total == 16*UNIT:
                expected = [max(4*n, n + 4*(n-old)) for n, old in zip(storage, previous)]
                if max(expected) < 100 * (1<<30) and 48*worst < 6*3600:
                    limit = 64
                record('projection26', seconds=48*worst, disk=expected, limit=limit*UNIT)
            previous = storage

    def profile(self, workers):
        leaders = self.leaders()
        pids = [p.pid for p in self.members]
        prefix = self.work / f'profile-{workers}'
        trace = []
        cmd = [BENCH, '--meta-fill', self.eps[0], str(self.cap), '0', '0', str(workers)]
        with prefix.with_suffix('.log').open('x') as log:
            child = sp.Popen(cmd, stdout=sp.PIPE, stderr=log, text=True)
            samples, windows = [], []
            try:
                for line in child.stdout:
                    print(line, file=log, end='', flush=True)
                    fields = line.split()
                    if fields[0] == 'start':
                        start = float(fields[1])
                        initial = [cpu(pid) for pid in pids]
                    elif fields[0] == 'sample':
                        t, n = float(fields[1]), int(fields[2])
                        samples.append((t, n))
                        if not trace and t - start >= 20:
                            for i, pid in enumerate(pids):
                                out = f'{prefix}-n{i+1}.txt'
                                proc = sp.Popen(['strace', '-c', '-f', '-e', 'trace=pwrite64,fdatasync,fsync',
                                                 '-o', out, '-p', str(pid)], stdout=log, stderr=log)
                                trace.append(proc)
                                windows.append([t, n])
                        if trace and len(windows[0]) == 2 and t - windows[0][0] >= 10:
                            for proc, window in zip(trace, windows):
                                if proc.poll() is None:
                                    proc.send_signal(signal.SIGINT)
                                window.extend([t, n, proc.wait(timeout=10)])
                    elif fields[0] == 'created':
                        count, seconds = int(fields[1]), float(fields[3])
                        used = [cpu(pid)-v for pid, v in zip(pids, initial)]
                if child.wait(timeout=60) or not samples or len(windows) != 3:
                    raise RuntimeError(f'profile incomplete, see {prefix}.log')
                record('profile', cluster=self.label, files=self.total, workers=workers, count=count,
                       seconds=seconds, cpu=used, windows=windows, leaders=leaders, final_leaders=self.leaders())
            finally:
                for proc in trace:
                    if proc.poll() is None:
                        proc.send_signal(signal.SIGINT)
                        proc.wait(timeout=10)
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=90)


def main():
    resume = sys.argv[2:] == ['--continue-after-24']
    if len(sys.argv) != 2 and not resume:
        raise SystemExit('use a binary directory and optionally --continue-after-24')
    if (socket.gethostname().split('.')[0] != 'fcstor011' or os.geteuid() == 0 or
            not re.fullmatch('/data1/09/astra102-[^/]+', str(ROOT)) or
            any(k.startswith('EFS_FAULT_') for k in os.environ)):
        raise SystemExit('requires a private fcstor011 run without test hooks')
    for slot in ('07', '08', '09'):
        volume = Path('/data1') / slot
        if not volume.is_mount() or (slot != '09' and (volume / ROOT.name).exists() != resume):
            raise SystemExit(f'check volume or existing run at {volume}')
    os.environ['EFS_TRANSPORT'] = 'tcp'

    def interrupted(signum, frame):
        raise InterruptedError(f'signal {signum}')
    signal.signal(signal.SIGTERM, interrupted)
    failed = False
    for label, cap, base in [('A', 50000, 24200), ('B', 200000, 24220)]:
        continuing = resume and label == 'A'
        cluster = Cluster(label, cap, base, continuing)
        try:
            cluster.open(continuing)
            cluster.fill()
            if label == 'A':
                for workers in (1, 32):
                    try:
                        cluster.profile(workers)
                    except (OSError, sp.SubprocessError, RuntimeError) as exc:
                        failed = True
                        record('incomplete_profile', workers=workers, reason=str(exc))
        except (OSError, sp.SubprocessError, RuntimeError) as exc:
            failed = True
            record('incomplete', cluster=label, files=cluster.total, reason=str(exc))
        finally:
            cluster.stop(range(3))
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""One original default-profile C7 cycle, with optional target-case sampling."""
import argparse
import json
import os
from pathlib import Path
import pwd
import selectors
import socket
import subprocess
import sys
import threading
import time

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests/live'))
import posix_low_cache as gate

TARGET = 'mtime_monotonic_many_writes'


def sample_tasks(pid, incarnation):
    if gate.start_ticks(pid) != incarnation:
        return []
    tasks = []
    for task in (Path('/proc') / str(pid) / 'task').iterdir():
        try:
            fields = (task / 'stat').read_text().rsplit(')', 1)[1].split()
            tasks.append(dict(tid=int(task.name), start_ticks=int(fields[19]),
                              state=fields[0], cpu_ticks=int(fields[11])+int(fields[12]),
                              schedstat=(task / 'schedstat').read_text().strip(),
                              wchan=(task / 'wchan').read_text().strip()))
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return tasks if gate.start_ticks(pid) == incarnation else []


class ComparisonRound(gate.Round):
    def launch(self, name, args, *, unprivileged=False):
        if name not in ('basic-a', 'basic-b'):
            return super().launch(name, args, unprivileged=unprivileged)
        env = self.env
        self.env = dict(env, EFS_POSIX_MTIME_RECEIPT='1', **self.trace_environment(name))
        try:
            return super().launch(name, args, unprivileged=unprivileged)
        finally:
            self.env = env

    def trace_environment(self, name):
        return {}


class TracedRound(ComparisonRound):
    def trace_environment(self, name):
        return dict(EFS_POSIX_PHASE_SOCKET=str(self.trace_socket),
                    EFS_POSIX_PHASE_CLIENT=name,
                    EFS_POSIX_MTIME_STRACE=str(self.trace_dir / name))

    def io_receipt(self, phase, stamp):
        path = self.out / f'mtime-io-{stamp}-{phase}.txt'
        with path.open('x') as log:
            for node in (1, 2, 3):
                print(f'{phase} node={node} mono_ns={time.monotonic_ns()}', file=log, flush=True)
                try:
                    result = subprocess.run([str(root / 'efs-mgmt'), 'io-stats', self.cluster.ep(node)],
                                            stdout=log, stderr=subprocess.STDOUT, timeout=1,
                                            env=self.env)
                    print(f'exit={result.returncode}', file=log, flush=True)
                except subprocess.TimeoutExpired:
                    print('timeout', file=log, flush=True)

    def observe(self, listener, logfile, stopping):
        active = {}
        next_sample = 0.0
        io_jobs = []
        stamp = None
        with selectors.DefaultSelector() as selector:
            selector.register(listener, selectors.EVENT_READ)
            while not stopping.is_set():
                for key, _ in selector.select(timeout=0.1):
                    raw = key.fileobj.recv(1024).decode().strip()
                    fields = dict(pair.split('=', 1) for pair in raw.split())
                    if fields['test'] != TARGET:
                        continue
                    pid = int(fields['worker'])
                    if fields['event'] in ('spawned', 'worker-entry'):
                        start = gate.start_ticks(pid)
                        if start is not None and fields['client'] not in active:
                            active[fields['client']] = (pid, start, time.monotonic()+15.5)
                    logfile.write(json.dumps(dict(kind='phase', **fields)) + '\n')
                now = time.monotonic()
                active = {lane: item for lane, item in active.items()
                          if now < item[2] and gate.start_ticks(item[0]) == item[1]}
                if active and stamp is None:
                    stamp = time.monotonic_ns()
                    job = threading.Thread(target=self.io_receipt, args=('begin', stamp))
                    job.start()
                    io_jobs.append(job)
                elif not active and stamp is not None:
                    job = threading.Thread(target=self.io_receipt, args=('end', stamp))
                    job.start()
                    io_jobs.append(job)
                    stamp = None
                if active and now >= next_sample:
                    observed = [(proc.pid, ticks, role) for proc, ticks, role in tuple(self.owned)
                                if role.startswith(('node', 'main-'))]
                    observed += [(pid, ticks, lane + '-case')
                                 for lane, (pid, ticks, _) in active.items()]
                    for pid, ticks, role in observed:
                        try:
                            tasks = sample_tasks(pid, ticks)
                        except (FileNotFoundError, ProcessLookupError, PermissionError):
                            continue
                        logfile.write(json.dumps(dict(kind='scheduler', mono=now, pid=pid,
                                                     start_ticks=ticks, role=role, tasks=tasks)) + '\n')
                    logfile.flush()
                    next_sample = now + 0.2
        for job in io_jobs:
            job.join()

    def run(self):
        self.trace_dir = self.out / 'mtime-trace'
        self.trace_dir.mkdir()
        os.chown(self.trace_dir, self.uid.pw_uid, self.uid.pw_gid)
        self.trace_dir.chmod(0o750)
        self.trace_socket = self.work / 'mtime.sock'
        stopping = threading.Event()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener, \
             (self.out / 'mtime-scheduler.jsonl').open('x') as log:
            listener.bind(str(self.trace_socket))
            os.chmod(self.trace_socket, 0o666)
            thread = threading.Thread(target=self.observe, args=(listener, log, stopping))
            thread.start()
            try:
                return super().run()
            finally:
                stopping.set()
                thread.join()
                self.trace_socket.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('control', 'traced'))
    parser.add_argument('--candidate', required=True)
    parser.add_argument('--work', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--as-user', required=True)
    args = parser.parse_args()
    pwd.getpwnam(args.as_user)
    gate.PROFILES = {'default': gate.PROFILES['default']}
    gate.Round = ComparisonRound
    if args.mode == 'traced':
        if not os.access('/usr/bin/strace', os.X_OK):
            parser.error('/usr/bin/strace is required for the traced cycle')
        gate.Round = TracedRound
    return gate.main(['--candidate', args.candidate, '--work', args.work,
                      '--out', args.out, '--as-user', args.as_user])


if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/env python3
"""Bounded diagnostic observer; original POSIX cases/deadlines stay unchanged.

ROOT/many-observer/posix_suite.py contains opt-in bounded many-files phase markers.
This is profiling-ON attribution, never release acceptance or a product fix.
"""
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from continuous_coverage import parse_results

CASES = ('dir_many_files',)
EVENTS = {'create-write-close', 'list-created', 'unlink', 'list-empty', 'case-complete'} | {
    '%s-%03d' % (phase, count) for phase in ('created', 'unlinked') for count in range(25, 301, 25)}

class Summary:
    def __init__(self):
        self.phases = []; self.invalid = 0; self.dropped = 0; self.operations = {}

    def add(self, data):
        try:
            if len(data) > 512: raise ValueError('oversize')
            words = data.decode('ascii').split()
            if words and words[0] == 'manyop':
                fields = dict(word.split('=', 1) for word in words[1:])
                op = fields['op']
                row = {key: int(fields[key]) for key in ('count', 'errors', 'total_ns', 'max_ns')}
                if (op not in ('open', 'write', '__exit__') or
                        not 1 <= row['count'] <= 300 or
                        not 0 <= row['errors'] <= row['count'] or
                        not 0 <= row['max_ns'] <= row['total_ns'] <= 120 * 10**9):
                    raise ValueError('operation bounds')
                previous = self.operations.get(op)
                if previous and any(row[key] < previous[key] for key in row):
                    raise ValueError('nonmonotonic aggregate')
                self.operations[op] = row
                return
            fields = dict(word.split('=', 1) for word in words)
            if fields['test'] not in CASES or fields['event'] not in EVENTS:
                raise ValueError('case or phase')
            row = dict(event=fields['event'], mono_ns=int(fields['mono_ns']))
            if len(self.phases) < 29: self.phases.append(row)
            else: self.dropped += 1
        except (ValueError, KeyError, UnicodeError):
            self.invalid += 1

    def result(self):
        return dict(phases=self.phases, operations=self.operations, invalid_datagrams=self.invalid,
                    dropped_phases=self.dropped,
                    interpretation='Nonblocking markers may be lost; last marker is a lower bound on progress, not proof of a stuck syscall.')


def cleanup_process_group(proc):
    """Reap the leader and signal its group even after the leader has exited."""
    if proc is None: return
    if proc.poll() is None:
        try: os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError: pass
        try: proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try: os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            proc.wait(timeout=3)
    try: os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError: pass


def run(root, start_at=None):
    root=Path(root).resolve()
    observer = root/'many-observer/sitecustomize.py'
    label = 'diag-many-native' if observer.exists() else 'diag-many'
    out=root/(label+'.json'); tsv=root/(label+'.tsv'); address=root/(label+'.sock')
    if out.exists() or tsv.exists() or address.exists():raise ValueError('existing diagnostic; inspect instead of rerunning')
    if start_at is not None:
        if start_at-time.time()>60:raise ValueError('diagnostic start too far away')
        while time.time()<start_at:time.sleep(max(0,min(.2,start_at-time.time())))
    lease=json.loads((root/'lease.json').read_text())
    if lease['allow_write'] is not True or lease['valid_until']<=time.time():raise ValueError('lease denies diagnostic')
    manifest=json.loads((root/'run.json').read_text())
    if manifest['remote_root']!=str(root):raise ValueError('foreign fixture')
    suite=root/'many-observer/posix_suite.py'; digest=hashlib.sha256(suite.read_bytes()).hexdigest()
    observer_digest = hashlib.sha256(observer.read_bytes()).hexdigest() if observer.exists() else None
    with (root/(label+'-attempt.json')).open('x') as f:
        json.dump(dict(source=manifest['source'],suite_sha256=digest,observer_sha256=observer_digest,time=time.time()),f)
    summary=Summary(); proc=None; timed_out=False
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as receiver:
        receiver.bind(str(address));receiver.settimeout(.1)
        try:
            env=dict(os.environ,EFS_POSIX_PHASE_SOCKET=str(address),EFS_POSIX_PHASE_CLIENT='qualification-diag')
            if observer_digest:
                env['PYTHONPATH'] = str(observer.parent)
            cmd=[sys.executable,str(suite),str(root/'mount-b'),'--filter','dir_many_files','--jobs','1','--results',str(tsv)]
            proc=subprocess.Popen(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            deadline=time.monotonic()+90
            while True:
                try:summary.add(receiver.recv(513))
                except socket.timeout:
                    if proc.poll() is not None:break
                if time.monotonic()>deadline:
                    timed_out=True;break
        finally:
            try: cleanup_process_group(proc)
            finally: address.unlink(missing_ok=True)
    result=dict(source=manifest['source'],suite_sha256=digest,observer_sha256=observer_digest,diagnostic=True,
                outer_timeout=timed_out,exit=None if proc is None else proc.returncode,summary=summary.result())
    try:
        result['cases']=parse_results(tsv)
        if set(result['cases']) != set(CASES):raise ValueError('wrong case denominator')
        result['complete'] = True
    except (OSError,ValueError) as exc:
        result['complete'] = False
        result['incomplete']=str(exc)[:200]
    out.write_text(json.dumps(result,indent=2)+'\n')
    tsv.unlink(missing_ok=True)
    return result


def interrupted(signum, frame):
    raise SystemExit(128 + signum)  # unwind run() and clean the owned group/socket


if __name__=='__main__':
    signal.signal(signal.SIGTERM, interrupted)
    print(json.dumps(run(sys.argv[1],float(sys.argv[2]) if len(sys.argv)>2 else None)))

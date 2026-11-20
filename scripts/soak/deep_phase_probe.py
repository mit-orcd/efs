#!/usr/bin/env python3
"""Bounded diagnostic observer; original POSIX cases/deadlines stay unchanged.

ROOT/observer/sitecustomize.py is a separately hashed transparent observer.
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
from continuous_coverage import parse_results, run_suite

CASES = ('dir_deep_nesting', 'dir_deep_nesting_beyond_64')
OPS = ('mkdir','stat','open','lstat','fstat','rmdir','unlink','scandir_open')


class Summary:
    def __init__(self):
        self.groups = {}; self.phases = []; self.invalid = 0; self.dropped = 0

    def add(self, data):
        try:
            if len(data)>512:raise ValueError('oversize')
            words=data.decode('ascii').strip().split()
            deep=words[0]=='deepstep'
            fields=dict(w.split('=',1) for w in words[1:] if '=' in w) if deep else dict(w.split('=',1) for w in words)
            case=fields['test']; event=fields['event']
            if case not in CASES:raise ValueError('case')
            if not deep:
                if event not in ('spawned','worker-entry','setup','setup-complete','create','leaf-write','leaf-read','recursive-cleanup','absence-check','case-complete'):
                    raise ValueError('phase')
                row=dict(test=case,event=event,pid=int(fields['pid']),mono_ns=int(fields['mono_ns']))
                if len(self.phases)<32:self.phases.append(row)
                else:self.dropped+=1
                return
            op=fields['op']; depth=int(fields['depth']); duration=int(fields['elapsed_ns'])
            if op not in OPS or event not in ('enter','exit','error') or not 1<=depth<=128 or not 0<=duration<=120*10**9:
                raise ValueError('operation bounds')
            # Fixed 2 cases x8 operations x4 depth buckets; never retain paths,
            # individual operations or unbounded process identifiers.
            bucket=(depth-1)//32
            key=case+'/'+op+'/'+str(bucket)
            g=self.groups.setdefault(key,dict(enter=0,exit=0,error=0,total_ns=0,max_ns=0))
            g[event]+=1
            if event!='enter':g['total_ns']+=duration;g['max_ns']=max(g['max_ns'],duration)
        except (ValueError,KeyError,IndexError,UnicodeError):
            self.invalid+=1

    def result(self):
        return dict(groups=self.groups,phases=self.phases,invalid_datagrams=self.invalid,
                    dropped_phases=self.dropped,interpretation='nonblocking datagrams may be lost; enters minus completions is not proof of an outstanding syscall')


def run(root, start_at=None):
    root=Path(root).resolve(); out=root/'diag-deep.json'; tsv=root/'diag-deep.tsv'; address=root/'diag-deep.sock'
    if out.exists() or tsv.exists() or address.exists():raise ValueError('existing diagnostic; inspect instead of rerunning')
    if start_at is not None:
        if start_at-time.time()>60:raise ValueError('diagnostic start too far away')
        while time.time()<start_at:time.sleep(max(0,min(.2,start_at-time.time())))
    lease=json.loads((root/'lease.json').read_text())
    if lease['allow_write'] is not True or lease['valid_until']<=time.time():raise ValueError('lease denies diagnostic')
    manifest=json.loads((root/'run.json').read_text())
    if manifest['remote_root']!=str(root):raise ValueError('foreign fixture')
    if manifest.get('diagnostic', True) is False:
        if any(os.environ.get(k) for k in ('PYTHONPATH','EFS_POSIX_PHASE_SOCKET','EFS_READ_PROF','EFS_RPC_PROF','EFS_WRITE_PROF','EFS_DEEP_PATH_PROF')):
            raise ValueError('acceptance must run without diagnostic environment')
        with (root/'diag-deep-attempt.json').open('x') as f:
            json.dump(dict(source=manifest['source'],diagnostic=False,time=time.time()),f)
        cmd=[sys.executable,str(root/'posix/posix_suite.py'),str(root/'mount-b'),
             '--filter','dir_deep_nesting','--jobs','1','--results',str(tsv)]
        rc=run_suite(cmd,timeout=75)
        result=dict(source=manifest['source'],diagnostic=False,outer_timeout=rc is None,exit=rc)
        try:
            result['cases']=parse_results(tsv)
            if set(result['cases'])!=set(CASES):raise ValueError('unexpected selected cases')
        except (OSError,ValueError) as exc:result['incomplete']=str(exc)[:200]
        out.write_text(json.dumps(result,indent=2)+'\n');tsv.unlink(missing_ok=True)
        return result
    observer=root/'observer/sitecustomize.py'; digest=hashlib.sha256(observer.read_bytes()).hexdigest()
    with (root/'diag-deep-attempt.json').open('x') as f:
        json.dump(dict(source=manifest['source'],observer_sha256=digest,time=time.time()),f)
    summary=Summary(); proc=None; timed_out=False
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as receiver:
        receiver.bind(str(address));receiver.settimeout(.1)
        try:
            env=dict(os.environ,EFS_POSIX_PHASE_SOCKET=str(address),EFS_POSIX_PHASE_CLIENT='qualification-diag',PYTHONPATH=str(observer.parent))
            cmd=[sys.executable,str(root/'posix/posix_suite.py'),str(root/'mount-b'),'--filter','dir_deep_nesting','--jobs','1','--results',str(tsv)]
            proc=subprocess.Popen(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            deadline=time.monotonic()+75
            while True:
                try:summary.add(receiver.recv(513))
                except socket.timeout:
                    if proc.poll() is not None:break
                if time.monotonic()>deadline:
                    timed_out=True;break
        finally:
            if proc is not None and proc.poll() is None:
                os.killpg(proc.pid,signal.SIGTERM)
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
            address.unlink(missing_ok=True)
    result=dict(source=manifest['source'],observer_sha256=digest,diagnostic=True,
                outer_timeout=timed_out,exit=None if proc is None else proc.returncode,summary=summary.result())
    try:result['cases']=parse_results(tsv)
    except (OSError,ValueError) as exc:result['incomplete']=str(exc)[:200]
    out.write_text(json.dumps(result,indent=2)+'\n')
    tsv.unlink(missing_ok=True)
    return result


if __name__=='__main__':
    print(json.dumps(run(sys.argv[1],float(sys.argv[2]) if len(sys.argv)>2 else None)))

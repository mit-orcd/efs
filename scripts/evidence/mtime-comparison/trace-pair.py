#!/usr/bin/env python3
"""Target-window FUSE, publication and sync trace for one owned C7 pair."""
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import threading
import sys
import time

src = Path(sys.argv.pop(1)).resolve()
mod = runpy.run_path(str(src / 'scripts/evidence/mtime-comparison/run.py'))
gate = mod['gate']
from check_library import install
sys.argv[0] = str(src / 'scripts/evidence/mtime-comparison/run.py')
tracefs = Path('/sys/kernel/tracing')
OPS = (('efs-fuse', 'll_open_run', 'req=+8(%di):u64 ino=%si:u64'),
       ('efs-fuse', 'll_flush_run', 'req=+8(%di):u64 ino=%si:u64'),
       ('efs-fuse', 'll_release', 'req=+8(%di):u64 ino=%si:u64'),
       ('efs-fuse', 'efs_delegation_enter', ''),
       ('efs-fuse', 'efs_client_rpc_report_dirty_pub', 'data_ino=+0(%si):u64 size_ino=+0(%cx):u64 n=%dx:u32 sync=%r9:u32 pub_mint=+0($stack1):u64 pub_seq=+8($stack1):u64'),
       ('efs-fuse', 'efs_client_rpc_report_resolve', 'data_ino=+0(%si):u64 size_ino=+0(%cx):u64'),
       ('efs-fuse', 'efs_client_rpc_publication', 'query=%si:u32'),
       ('efsd', 'server_raft_host_report_receipted', 'data_ino=+0(%di):u64 size_ino=+0(%dx):u64 n=%si:u32 pub_mint=+0($stack1):u64 pub_seq=+8($stack1):u64'),
       ('efsd', 'server_raft_host_publication', 'query=%si:u32'),
       ('efsd', 'efs_raft_disk_sync_hold', 'disk=%di:u64'),
       ('efsd', 'host_apply', 'index=%si:u64 term=%dx:u64'),
       ('efsd', 'host_propose_wait', 'host=%di:u64'),
       ('efsd', 'host_read_index', 'host=%di:u64'))
EVENTS = ('fuse/fuse_request_send', 'fuse/fuse_request_end',
          'syscalls/sys_enter_fsync', 'syscalls/sys_exit_fsync',
          'syscalls/sys_enter_fdatasync', 'syscalls/sys_exit_fdatasync')


def write(path, value, append=False):
    if append:
        # Tracefs command files are not seekable. Do not request truncation,
        # which would remove probes owned by other sessions.
        fd=os.open(path,os.O_WRONLY|os.O_CLOEXEC)
        try:
            os.write(fd,(str(value)+'\n').encode())
        finally:
            os.close(fd)
    else:
        with path.open('w') as stream:
            stream.write(str(value)+'\n')


def symbol_offsets(binary):
    symbols = {}
    for line in subprocess.check_output(['nm', '-an', str(binary)], text=True).splitlines():
        if match := re.fullmatch(r'([0-9a-f]+) [Tt] (\w+)', line):
            symbols[match[2]] = int(match[1], 16)
    segments = []
    for line in subprocess.check_output(['readelf', '-lW', str(binary)], text=True).splitlines():
        fields = line.split()
        if fields and fields[0] == 'LOAD':
            start, address, _, length = (int(x, 16) for x in fields[1:5])
            segments.append((start, address, length))
    return {name: offset + value - address for name, value in symbols.items()
            for offset, address, size in segments if address <= value < address + size}


class KernelTrace:
    def __init__(self, out):
        name = f'efsmtime_{os.getpid()}'
        self.path = tracefs / 'instances' / name
        self.out = out
        self.name = name
        self.probes = []
        self.created = False
        self.on = False
        self.bound = 0
        self.tids = set()
        self.expired = False

    def setup(self):
        self.path.mkdir()
        self.created = True
        write(self.path/'tracing_on', 0)
        write(self.path/'trace_clock', 'mono')
        write(self.path/'buffer_size_kb', 2048)
        offsets = {name: symbol_offsets(src/name) for name in ('efs-fuse','efsd')}
        with (self.out/'trace-probes.jsonl').open('x') as evidence:
            for binary, name, attrs in OPS:
                if name not in offsets[binary]:
                    evidence.write(json.dumps(dict(missing=name))+'\n')
                    continue
                for kind in ('p', 'r'):
                    key = f'{kind}_{name}'
                    command = f'{kind}:{self.name}/{key} {src/binary}:0x{offsets[binary][name]:x}'
                    command += f' {attrs}' if kind == 'p' and attrs else ' retval=$retval:s64' if kind == 'r' else ''
                    # The registered group is unique and enabled only in this instance.
                    try:
                        write(tracefs/'uprobe_events', command, append=True)
                    except OSError as error:
                        evidence.write(json.dumps(dict(command=command, error=str(error)))+'\n')
                        continue
                    self.probes.append(key)
                    evidence.write(json.dumps(dict(command=command))+'\n')
    def enable(self, value):
        for event in (*EVENTS, *(f'{self.name}/{name}' for name in self.probes)):
            write(self.path/'events'/event/'enable', value)

    def update(self, active, rows):
        tids = {pid for pid, _ in active.values()}
        tids.update(int(task.name) for pid, ticks, _ in rows if gate.start_ticks(pid)==ticks
                    for task in (Path('/proc')/str(pid)/'task').glob('[0-9]*'))
        if active and tids != self.tids and not self.expired:
            self.tids=tids
            write(self.path/'set_event_pid', ' '.join(map(str, sorted(tids))))
        if active and not self.on and not self.expired:
            with (self.out/'trace-windows.jsonl').open('a') as log:
                log.write(json.dumps(dict(active=active,tids=sorted(tids),
                                          realtime_ns=time.time_ns(),mono_ns=time.monotonic_ns()))+'\n')
            self.bound = time.monotonic() + 16
            self.enable(1)
            write(self.path/'tracing_on', 1)
            self.on = True
        if not active:
            self.expired = False
        if self.on and (not active or time.monotonic() >= self.bound):
            self.expired = bool(active)
            write(self.path/'tracing_on', 0)
            self.enable(0)
            self.on=False

    def finish(self):
        if not self.created:
            return
        try:
            write(self.path/'tracing_on',0)
            (self.out/'kernel-trace.txt').write_text((self.path/'trace').read_text())
            with (self.out/'trace-buffer-stats.txt').open('x') as log:
                for cpu in sorted((self.path/'per_cpu').glob('cpu*')):
                    print(cpu.name,(cpu/'stats').read_text(),file=log)
        finally:
            for name in self.probes:
                write(self.path/'events'/self.name/name/'enable',0)
            for event in EVENTS:
                write(self.path/'events'/event/'enable',0)
            self.path.rmdir()
            for name in self.probes:
                write(tracefs/'uprobe_events', f'-:{self.name}/{name}', append=True)


base = mod['TracedRound']


class CorrelatedRound(base):
    def cluster_receipt(self, token, owned):
        self.io_receipt('window', token)
        with (self.out/f'mtime-status-{token}.txt').open('x') as log:
            for node in (1,2,3):
                print(f'node={node} mono_ns={time.monotonic_ns()}',file=log,flush=True)
                try:
                    subprocess.run([str(src/'efs-mgmt'),'status',self.cluster.ep(node)],
                                   stdout=log,stderr=subprocess.STDOUT,timeout=1,env=self.env)
                except subprocess.TimeoutExpired:
                    print('status timeout',file=log)
            for pid, ticks, role in owned:
                if gate.start_ticks(pid)!=ticks:
                    continue
                for fd in (Path('/proc')/str(pid)/'fd').glob('[0-9]*'):
                    try:
                        name = str(fd.readlink())
                    except OSError:
                        continue
                    if name.startswith(str(self.work)):
                        print(f'{role} pid={pid} ticks={ticks} fd={fd.name} {name}',file=log)

    def observe(self, listener, logfile, stopping):
        trace = KernelTrace(self.out)
        workers = {}
        tracked = {}
        next_sample = 0.0
        receipts = []
        try:
            trace.setup()
            listener.settimeout(0.1)
            while not stopping.is_set():
                try:
                    fields = dict(item.split('=',1) for item in listener.recv(1024).decode().split())
                except TimeoutError:
                    fields = {}
                if fields.get('test') == mod['TARGET']:
                    lane = fields['client']
                    pid = int(fields['worker'])
                    if lane not in tracked and fields['event'] in ('spawned','worker-entry'):
                        parent = next((p.pid for p, ticks, role in self.owned
                                       if role==lane and gate.start_ticks(p.pid)==ticks),None)
                        try:
                            proc = Path('/proc')/str(pid)
                            status=(proc/'stat').read_text().rsplit(')',1)[1].split()
                            own = bool(parent == int(status[1]))
                        except (OSError,ValueError,IndexError):
                            own = False
                        if own and fields['pid'] in (str(pid),str(parent)):
                            tracked[lane]=pid
                            workers[lane]=(pid,int(status[19]))
                    if tracked.get(lane)==pid:
                        logfile.write(json.dumps(dict(kind='phase',**fields))+'\n')
                workers={lane:(pid,start) for lane,(pid,start) in workers.items()
                         if gate.start_ticks(pid)==start}
                owned=[(p.pid,ticks,role) for p,ticks,role in self.owned
                       if role.startswith(('node','main-')) and ticks is not None]
                if workers or trace.on:
                    before = trace.on
                    trace.update(workers,owned)
                    if trace.on and not before:
                        job=threading.Thread(target=self.cluster_receipt,
                                             args=(time.monotonic_ns(),owned))
                        job.start()
                        receipts.append(job)
                now=time.monotonic()
                if workers and now>=next_sample:
                    for pid,ticks,role in owned:
                        try:
                            tasks=mod['sample_tasks'](pid,ticks)
                        except OSError:
                            continue
                        logfile.write(json.dumps(dict(kind='scheduler',mono=now,pid=pid,
                                                     start_ticks=ticks,role=role,tasks=tasks))+'\n')
                    logfile.flush()
                    next_sample=now+0.25
        except BaseException as error:
            (self.out/'trace-error.txt').write_text(repr(error)+'\n')
        finally:
            trace.finish()
            for job in receipts:
                job.join()


if sys.argv[1] == '--probe-check':
    out=Path(sys.argv[2])
    out.mkdir()
    trace=KernelTrace(out)
    try:
        trace.setup()
        trace.enable(1)
        trace.enable(0)
    finally:
        trace.finish()
else:
    install(gate.k,src,sys.argv.pop(1),'3.18.3')
    mod['main'].__globals__['TracedRound'] = CorrelatedRound
    raise SystemExit(mod['main']())

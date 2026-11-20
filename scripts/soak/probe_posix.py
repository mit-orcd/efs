#!/usr/bin/env python3
"""Bounded isolated POSIX timeout diagnosis; never changes soak gate budgets.
Usage: TMPDIR=owned-scratch python3 scripts/soak/probe_posix.py CASE
Optional --load adds four bounded deleting/reusing workers on two mounts.
Runs default budget and a separately labelled 60s diagnostic allowance.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import threading
import collections
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'tests'))
import k33_daemons as k


def main():
    case=sys.argv[1]
    assert case in ('mtime_monotonic_many_writes','names_crazy_dirs','concurrent_creates_same_dir','dir_many_files')
    k.EFSD=root/'efsd'
    assert k.fuse_ok(), 'FUSE required'
    work=Path(tempfile.mkdtemp(prefix='efs-posix-probe-',dir=os.environ.get('TMPDIR')))
    env={n:v for n,v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT']='tcp'
    c=k.Cluster(work,'c',(1,2,3),env);m=None;peer=None
    loaded='--load' in sys.argv
    halt=threading.Event();threads=[];counts=collections.Counter();failures=[];lock=threading.Lock()
    result={'case':case,'runs':[],'background_workers':4 if loaded else 0}
    def background(worker):
        seq=0
        while not halt.is_set():
            available=int(next(x.split()[1] for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')))
            if shutil.disk_usage(work).free<=5*1024**3 or shutil.disk_usage('/').free<=1024**3 or available<=200*1024:
                with lock: counts['safety_refusals']+=1
                halt.wait(1);continue
            profile=('publish','overwrite','namespace','attributes','sparse','unlink_open')[seq%6]
            cmd=[sys.executable,str(root/'scripts/soak/workload.py'),'op',str(m.path),str(peer.path),'probe-load',str(worker),str(seq*4+worker),profile]
            try:
                p=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=45)
                r=json.loads(p.stdout) if p.returncode==0 else {'ok':False,'error':'child_exit','message':p.stderr[-200:]}
            except subprocess.TimeoutExpired:r={'ok':False,'error':'timeout'}
            except Exception as e:r={'ok':False,'error':type(e).__name__}
            with lock:
                counts['attempts']+=1;counts['pass' if r.get('ok') else 'fail']+=1
                if not r.get('ok') and len(failures)<16:failures.append({'worker':worker,'seq':seq,'profile':profile,'result':r})
            seq+=1;halt.wait(2)
    try:
        for i in (1,2,3): c.start(i,join=None if i==1 else 1,quota='1G')
        c.wait_voters((1,2,3),lambda i,v:v=={0:(1,7),2:(1,7)})
        m=k.Mount(c,1,'mnt')
        if loaded:
            peer=k.Mount(c,2,'peer')
            for w in range(4):
                t=threading.Thread(target=background,args=(w,));t.start();threads.append(t)
        for budget in (None,60):
            tsv=work/'result.tsv'
            cmd=[sys.executable,str(root/'tests/posix/posix_suite.py'),str(m.path),'--filter',case,'--jobs','1','--results',str(tsv)]
            if budget:cmd+=['--timeout-s',str(budget)]
            start=time.monotonic()
            p=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=120)
            result['runs'].append({'budget':'original' if budget is None else 'diagnostic minimum60s; not original gate','exit':p.returncode,'seconds':round(time.monotonic()-start,3),'results':tsv.read_text()[-2000:] if tsv.exists() else None,'output_tail':p.stdout[-1000:],'stderr_tail':p.stderr[-500:]})
    finally:
        halt.set()
        for t in threads:t.join(timeout=50)
        assert all(not t.is_alive() for t in threads),'load workers did not stop'
        result.update(background=dict(counts),background_failures=failures)
        if peer:peer.close();result.update(peer_exit=peer.p.returncode,peer_unmounted=not peer.mounted())
        ps=list(c.procs.values())
        if m:
            m.close();result.update(client_exit=m.p.returncode,unmounted=not m.mounted(),cleanup_notes=list(c.notes))
        c.stop_all()
        closed=all(p.poll() is not None for p in ps) and (m is None or not m.mounted()) and (peer is None or not peer.mounted())
        result['closed']=closed
        print(json.dumps(result,sort_keys=True),flush=True)
        if closed:shutil.rmtree(work)
        assert closed, f'fixture still live: {work}'
        if m:assert m.p.returncode==0 and not result['cleanup_notes'],result

if __name__=='__main__':main()

#!/usr/bin/env python3
"""Owned production-binary rewrite experiment; run under host cooperative gate.
Usage: raft_rewrite_measure.py NEW_WORKDIR OUTDIR [--seconds 900]
Three private TCP members, 16 GiB/member quota, two mounts, four writers sharing
eight 128 KiB chunks. 120s mounted idle +180s unmounted tail. No faults.
Preserves logs and fixture on failure; never removes any store itself.
"""
import argparse, hashlib, json, os, platform, signal, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'tests'))
import k33_daemons as k
from raft_growth_sample import layout
from raft_log_readonly import LogReader

def emit(kind,**row):
    print(json.dumps(dict(kind=kind,wall_ns=time.time_ns(),mono=time.monotonic(),**row),sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('work',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--seconds',type=int,default=900);a=p.parse_args()
    assert 0<a.seconds<=900
    a.work.mkdir(parents=True,exist_ok=False);a.out.mkdir(parents=True,exist_ok=True)
    k.EFSD=k.root/'efsd'  # real production binary; no test hooks/build
    env={n:v for n,v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT']='tcp';env.pop('EFS_RAFT_APPLIED_INTERVAL_MS',None)
    c=k.Cluster(a.work,'c',(1,2,3),env)
    fds=[];mounts=[];threads=[];stop=threading.Event();res=[dict(acked=0,bytes=0,errors={}) for _ in range(4)]
    readers={n:LogReader() for n in (1,2,3)}
    def status(n):
        try:
            r=subprocess.run([str(k.MGMT),'raft-status',c.ep(n)],env=env,capture_output=True,text=True,timeout=5)
            return dict(rc=r.returncode,out=r.stdout,err=r.stderr)
        except subprocess.TimeoutExpired:return dict(timeout=True)
    def sample(phase):
        begun=time.monotonic(); emit('workload',phase=phase,results=res)
        for n in (1,2,3):
            node=c.dir/f'n{n}';t=time.monotonic()
            try: log=readers[n].sample(node/'mdraft/log/raft.log')
            except (OSError,ValueError,struct_error) as e: log=dict(error=str(e))
            emit('sample',phase=phase,node=n,elapsed=time.monotonic()-t,layout=layout(node),log=log,status=status(n))
        emit('sample-cost',phase=phase,seconds=time.monotonic()-begun)
        c.check_alive()
    def tail(phase,seconds):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            time.sleep(min(30,max(0,deadline-time.monotonic())));sample(phase)
    def writer(w):
        body=bytes([w+1])*(128*1024*8)
        while not stop.is_set() and time.monotonic()<deadline:
            try:
                n=os.pwrite(fds[w],body,0)
                if n!=len(body):raise OSError(5,f'short pwrite {n}')
                os.fsync(fds[w]);res[w]['acked']+=1;res[w]['bytes']+=n
            except OSError as e:
                code=str(e.errno);res[w]['errors'][code]=res[w]['errors'].get(code,0)+1;time.sleep(.05)
    try:
        emit('identity',system=platform.uname()._asdict(),work=str(a.work),quota='16G',transport='tcp',
             seconds=a.seconds,source=(k.root/'SOURCE_COMMIT').read_text().strip(),
             binaries={x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in (k.EFSD,k.MGMT,k.FUSE)},
             configuration={x:v for x,v in env.items() if x.startswith('EFS_')})
        for n in (1,2,3):c.start(n,join=None if n==1 else 1,quota='16G')
        c.wait_voters((1,2,3),lambda n,v:v=={0:(1,7),2:(1,7)})
        k.place_leaders(c,3,groups=(0,2),timeout=15)
        mounts=[k.Mount(c,1,'ma'),k.Mount(c,2,'mb')]
        fds=[os.open(mounts[w%2].path/'f',os.O_WRONLY|os.O_CREAT,0o644) for w in range(4)]
        sample('before-writers');deadline=time.monotonic()+a.seconds;emit('writers-start',deadline=deadline)
        threads=[threading.Thread(target=writer,args=(w,),daemon=True) for w in range(4)]
        for t in threads:t.start()
        while time.monotonic()<deadline:
            time.sleep(min(30,max(0,deadline-time.monotonic())));sample('writing')
        stop.set()
        for t in threads:t.join(timeout=45)
        assert not any(t.is_alive() for t in threads),'writer failed to finish in 45s'
        for fd in fds:
            try:os.close(fd)
            except OSError as e:emit('close-error',errno=e.errno)
        fds=[];sample('writers-done-mounted');tail('mounted-idle',120)
        for m in mounts:m.close()
        sample('just-unmounted');tail('unmounted-idle',180)
        emit('verdict',workload='FAIL' if any(r['errors'] for r in res) else 'PASS',results=res)
    finally:
        stop.set();owned_procs=dict(c.procs);c.stop_all()
        cleanup=dict(processes={str(n):p.poll() for n,p in owned_procs.items()},
                     owned_mounts=[str(m.path) for m in mounts if m.mounted()],notes=c.notes)
        emit('cleanup',**cleanup)
        for path in c.dir.glob('*.log'):
            (a.out/path.name).write_bytes(path.read_bytes())
        assert not cleanup['owned_mounts'],'owned mount remains; preserve fixture'
        assert all(rc is not None for rc in cleanup['processes'].values()),'owned daemon remains'

# Allows the parser's struct validation to surface as a logged sample error.
from struct import error as struct_error
if __name__=='__main__':main()

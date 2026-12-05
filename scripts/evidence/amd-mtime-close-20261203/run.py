#!/usr/bin/env python3
import os,sys,json,time,subprocess,signal
from pathlib import Path
import argparse
ap=argparse.ArgumentParser(description='Fixed three-case AMD close profile; preserves fixtures and failures.')
ap.add_argument('--build',type=Path,required=True)
ap.add_argument('--out',type=Path,required=True)
ap.add_argument('--efsd-sha256',required=True)
ap.add_argument('--unprofiled',action='store_true')
args=ap.parse_args()
root=args.build.resolve()
sys.path.insert(0,str(root/'tests'))
import k33_daemons as k
k.EFSD=root/'efsd'
out=args.out.resolve()
assert __import__('hashlib').sha256((root/'efsd').read_bytes()).hexdigest() == args.efsd_sha256
out.mkdir()
env={a:b for a,b in os.environ.items() if not a.startswith('EFS_')}
env['EFS_TRANSPORT']='tcp'
c=k.Cluster(out,'cluster',[1,2,3],env)
perf=None
bpf=None
bpf_pid=None
background=[]
try:
    c.start(1,quota='2G'); c.start(2,join=1,quota='2G'); c.start(3,join=1,quota='2G')
    c.wait_members([1,2,3],3)
    c.wait_log(1,r'raft-host: formed: 3 members')
    k.place_leaders(c,1,groups=(0,))
    k.place_leaders(c,2,groups=(2,))
    (out/'leader-placement.json').write_text(json.dumps(c.leader_placement(1)))
    store_dir=c.dir
    c.dir=Path('/tmp')/(out.name+'-mounts');c.dir.mkdir()
    m=k.Mount(c,1,'target')
    peers=[k.Mount(c,2,'peer'),k.Mount(c,2,'other'),k.Mount(c,1,'other-peer')]
    c.dir=store_dir
    (out/'lease.json').write_text(json.dumps({'valid_until':time.time()+240,'allow_write':True}))
    for i,(a,b) in enumerate([(m,peers[0]),(peers[1],peers[2])]):
        log=open(out/f'background{i}.log','w')
        background.append(subprocess.Popen([sys.executable,str(root/'scripts/soak/workload.py'),'run',str(a.path),str(b.path),f'pressure{i}',str(out/f'background{i}'),str(time.time()),'120'],env=env,stdout=log,stderr=log))
    pids=[p.pid for p in c.procs.values()]+[m.p.pid]
    (out/'owned-pids.json').write_text(json.dumps(pids))
    if not args.unprofiled:
        with open(out/'perf.log','w') as log:
            perf=subprocess.Popen(['perf','record','-F','99','-g','-p',','.join(map(str,pids)),'-o',str(out/'perf.data')],stdout=log,stderr=log)
        import shlex, resource
        script=Path(__file__).with_name('close.bt').read_text()
        script=script.replace('OWNED_INIT',' '.join('@owned[%d]=1;'%pid for pid in pids)).replace('BIN',str(root/'efsd')).replace('FUSE',str(root/'efs-fuse'))
        (out/'trace.bt').write_text(script)
        (out/'clock-before.json').write_text(json.dumps({'realtime_ns':time.time_ns(),'monotonic_ns':time.monotonic_ns()}))
        def bounded_output(): resource.setrlimit(resource.RLIMIT_FSIZE,(64*1024*1024,64*1024*1024))
        with open(out/'offcpu.txt','w') as log, open(out/'offcpu.stderr','w') as err:
            shell='echo $$ > '+shlex.quote(str(out/'bpf.pid'))+'; exec bpftrace -q -B line '+shlex.quote(str(out/'trace.bt'))
            bpf=subprocess.Popen(['sudo','-n','su','-c',shell],stdout=log,stderr=err,preexec_fn=bounded_output)
        deadline=time.monotonic()+30
        while 'TRACE_READY' not in (out/'offcpu.txt').read_text():
            if bpf.poll() is not None: raise RuntimeError('bpf trace failed before cases; see offcpu.stderr')
            if time.monotonic()>deadline: raise RuntimeError('bpf readiness deadline')
            time.sleep(.1)
        bpf_pid=int((out/'bpf.pid').read_text())
        def savefds(name):
            fds={}
            for pid in pids:
                for fd in Path('/proc/%d/fd'%pid).iterdir():
                    try: fds[str(pid)+'/'+fd.name]={'path':os.readlink(fd),'dev':fd.stat().st_dev,'ino':fd.stat().st_ino}
                    except OSError: pass
            (out/name).write_text(json.dumps(fds,indent=2))
        savefds('fdmap-before.json')
    cmd=['strace','-v','-ff','-ttt','-T','-o',str(out/'trace'),'-e','trace=openat,close,write,newfstatat,statx,fsync,fdatasync',sys.executable,str(root/'tests/posix/posix_suite.py'),str(m.path),'--suite','all','--filter','mtime_monotonic_many_writes','--jobs','1','--timeout-s','15','--tag','amd-profile-alone','--keep','--results',str(out/'result.tsv')]
    if args.unprofiled: cmd=cmd[cmd.index(sys.executable):]
    (out/'argv.json').write_text(json.dumps(cmd))
    time.sleep(20)
    start=time.monotonic()
    case_results=[]
    for ordinal in range(3):
        casecmd=[x.replace('result.tsv',f'result-{ordinal}.tsv').replace('/trace',f'/trace-{ordinal}').replace('amd-profile-alone',f'amd-pressure-{ordinal}') for x in cmd]
        with open(out/f'case-{ordinal}.log','w') as log:
            rc=subprocess.run(casecmd,env=env,stdout=log,stderr=log,timeout=90).returncode
        case_results.append({'ordinal':ordinal,'returncode':rc})
    (out/'case-results.json').write_text(json.dumps(case_results))
    (out/'result.json').write_text(json.dumps({'returncode':rc,'elapsed':time.monotonic()-start}))
finally:
    if bpf:
        if bpf_pid is None and (out/'bpf.pid').exists(): bpf_pid=int((out/'bpf.pid').read_text())
        if bpf.poll() is None and bpf_pid:
            subprocess.run(['sudo','-n','su','-c','kill -INT '+str(bpf_pid)],check=True)
        bpf_rc=bpf.wait(timeout=20)
        (out/'bpf-exit.json').write_text(json.dumps({'returncode':bpf_rc,'pid':bpf_pid}))
        (out/'clock-after.json').write_text(json.dumps({'realtime_ns':time.time_ns(),'monotonic_ns':time.monotonic_ns()}))
    if perf:
        perf.send_signal(signal.SIGINT); perf.wait(timeout=15)
    (out/'drain.request').touch()
    for p in background:
        try:p.wait(timeout=55)
        except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=5)
    c.stop_all()
    (out/'closure.json').write_text(json.dumps({'remaining_mounts':[str(m.path) for m in c.mounts], 'remaining_processes':list(c.procs)}))

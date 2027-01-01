from config import *
from contextlib import contextmanager,ExitStack
from types import SimpleNamespace
mnt=Path('/tmp/efs/mounts/astra2-f3')
mpi=Path('/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430')
ior=Path.home()/'efs-tools/ior-4.0.0-ompi/bin'
clientdir=Path.cwd()
assert host=='fcstor003'
sys.path.insert(0,str(B/'scripts/evidence/ior'))
import ior_scaling as harness
env=dict(os.environ,TMPDIR=str(clientdir),EFS_RDMA_DEV='mlx5_2',PATH=str(mpi/'bin')+':'+os.environ['PATH'],LD_LIBRARY_PATH=str(mpi/'lib')+':'+str(mpi/'lib64')+':'+str(Path.home()/'efs/libfuse/3.18.3/lib')+':'+os.getenv('LD_LIBRARY_PATH',''))
def log(**values):
    record=json.dumps(dict(t=time.time(),tag=tag,**values))
    print(record,flush=True)
    with (clientdir/'events.jsonl').open('a') as f:print(record,file=f)
def run(name,cmd,timeout=45,strict=True):
    cmd=list(map(str,cmd))
    with Path(name+'.log').open('xb') as f:
        print('RUN',name,cmd,flush=True)
        p=sp.run(cmd,env=env,stdout=f,stderr=f,stdin=sp.DEVNULL,timeout=timeout)
    data=Path(name+'.log').read_text(errors='replace')
    if p.returncode:
        log(failure=name,rc=p.returncode,tail=data[-600:])
        if strict:raise RuntimeError(name+' failed')
    return data,p.returncode

def view(label,soft=False):
    states=[]
    for i,e in enumerate(ep,1):
        text,rc=run(label+'-s'+str(i),[B/'efs-mgmt','raft-status',e],strict=False)
        if rc:
            if soft:return None
            raise RuntimeError('raft-status '+label)
        match=re.search(r'^node (\d+) root=(\d+) salt=(\d+)',text,re.M)
        if not match or 'formation_complete=1' not in text:return None
        groups={}
        for k,row in re.findall(r'^\s*group (\d+) (.*)$',text,re.M):
            groups[k]=dict(re.findall(r'(\w+)=(\S+)',row))
        if set(groups)!=set(['0','2']):return None
        states.append((int(match[1]),match[3],groups))
    if states[0][0]!=1 or {v[0] for v in states}!={1,2,3} or len({v[1] for v in states})!=1:return None
    leaders=[];terms=[]
    for k in ('0','2'):
        l=[ix for ix,(nid,s,g) in enumerate(states) if g[k]['role']=='LEADER']
        if len(l)!=1:return None
        ix=l[0];node=states[ix][0]
        if any(g[k]['leader']!=str(node-1) or g[k]['voters']!='0x7' or g[k]['term']!=states[ix][2][k]['term'] for nid,s,g in states):return None
        leaders.append(ix)
        terms.append(int(states[ix][2][k]['term']))
    return dict(leaders=leaders,terms=terms,ids=[s[0] for s in states])
def pin():
    moved=set();stable=None
    for num in range(100):
        state=view('pin-%03d'%num,True)
        if state:
            log(pin=state)
            if state['leaders']==[0,0]:
                if state==stable:return state
                stable=state
            else:
                stable=None
                for k,ix in zip([0,2],state['leaders']):
                    if ix and k not in moved:
                        moved.add(k)
                        cmd=[B/'efs-mgmt','raft-step-down',ep[ix],str(k),'1']
                        run('move-'+str(k),cmd)
                        log(move=k,source=ep[ix],target=1)
                        break
        time.sleep(1)
    raise RuntimeError('both groups must be led by fcstor007')
def status(label):
    for i,e in enumerate(ep,1):
        text,rc=run(label+'-s'+str(i),[B/'efs-mgmt','status',e])
        assert 'OK (3 up, 0 down)' in text and all(a in text for a in ep)
        used=[int(x) for x in re.findall(r'bytes: used=(\d+) quota=68719476736',text)]
        assert len(used)==3
        if label=='final':
            assert all(a in text for a in ('Protection: full','Degraded chunks: 0','Degraded segments: 0'))
        log(status=label,endpoint=e,used=used)
def checkleader(label):
    state=view(label)
    assert state and state==pinned,('placement/term change',label,pinned,state)
    return state
@contextmanager
def case(name):
    before=checkleader(name+'-before')
    log(begin=name,view=before,load=os.getloadavg())
    try:yield
    finally:
        after=checkleader(name+'-after')
        log(end=name,view=after)
def mountpoint():
    assert mnt.resolve()==mnt and mnt.is_dir() and not mnt.is_mount() and mnt.stat().st_uid==os.getuid()
    assert os.access(mnt,os.W_OK) and not any(mnt.iterdir())
@contextmanager
def mount(name):
    mountpoint()
    cmd=[str(B/'efs-fuse'),ep[0],str(mnt),'-f']
    with open(name+'.mount.log','xb') as f:
        m_env=env
        proc=sp.Popen(cmd,env=m_env,stdout=f,stderr=f,stdin=sp.DEVNULL)
        try:
            def mounted():
                if proc.poll() is not None:raise RuntimeError('mount exited')
                return mnt.is_mount()
            wait_until(mounted,120,'attach')
            assert (Path('/proc')/str(proc.pid)/'exe').samefile(B/'efs-fuse')
            text=Path(name+'.mount.log').read_text(errors='replace')
            assert ('transport tcp' if tr=='tcp' else 'transport rdma: rdma on mlx5_2') in text
            assert '3 members' in text
            mnt.stat()
            log(attach=name,pid=proc.pid)
            yield proc.pid
        finally:
            stop_begin=time.monotonic()
            if mnt.is_mount() and proc.poll() is None:run(name+'-stop',['fusermount3','-u',mnt],90)
            try:rc=proc.wait(timeout=150)
            except sp.TimeoutExpired:
                proc.terminate();rc=proc.wait(timeout=120)
            log(detach=name,detach_ms=round((time.monotonic()-stop_begin)*1000,3),rc=rc,detached=not mnt.is_mount())
            assert not mnt.is_mount() and rc==0
def direct():
    complete=[]
    for workers in (1,8):
        ident=263000+10*legs.index(tag)+workers
        for kind in ('write','read'):
            name='bench-%d-%s'%(workers,kind)
            cmd=[B/'efs-bench',ep[0]]+(['--read'] if kind=='read' else [])+['--size','128M','--io-size','4M','--workers',workers,'--id',ident]
            with case(name):
                text,rc=run(name,cmd,480,False)
                ok=re.search(r'BENCH_OK kind=(\w+) logical_bytes=134217728 wall_s=([\d.]+) logical_GiB_s=([\d.]+) workers=(\d+) id=(\d+) rc=0',text)
                if rc or not ok or ok[1]!=kind or int(ok[4])!=workers or int(ok[5])!=ident:
                    log(invalid=name,rc=rc,tail=text[-500:])
                    break
                log(bench=name,rc=rc,mibs=float(ok[3])*1024,wall=float(ok[2]),ident=ident)
                if kind=='read':complete.append((workers,ident))
    return complete
def ior_phase():
    a=SimpleNamespace(np=16,mounts=1,easy_t='2m',easy_b='512m',hard_s=4000,phase_deadline=1800,mpiexec=str(mpi/'bin'/'mpirun'),ior=str(ior/'ior'))
    cell=SimpleNamespace(d=Path.cwd(),work=Path.cwd(),mnts=[mnt],jobs=[],cleanup_errors=[],env=env)
    match=len(harness.foreign_procs(R))
    if match:
        log(other_processes=match,at='preliminary')
        for _ in range(24):
            time.sleep(5)
            if not harness.foreign_procs(R):break
    log(other_processes=len(harness.foreign_procs(R)),at='ior-start')
    with ExitStack() as stack:
        stack.enter_context(mount('ior-start'))
        for sub in ('easy','hard'):(mnt/'ior0'/sub).mkdir(parents=True)
        failed=set()
        for name,kind,argv in harness.phases(a):
            if kind=='read':
                if name.split('_')[0] in failed:continue
                stack.close()
                stack.enter_context(mount('ior-'+name))
            assert mnt.is_mount()
            with case('ior-'+name):
                try:
                    bw,info=harness.run_ior(cell,name,kind,argv,a)
                except harness.IorFailed as e:
                    failed.add(name.split('_')[0]);log(invalid='ior-'+name,error=str(e));continue
                text=Path('ior-'+name+'.log').read_text(errors='replace')
                assert 'Finished' in text and 'Summary of all tests:' in text
                log(ior=name,mibs=bw,phase=harness.parse_bw(text,kind),rc=0,details=info)
    log(other_processes=len(harness.foreign_procs(R)),at='ior-end')
def series():
    global tag,tr,pinned,B
    assert len(os.sched_getaffinity(0))==24
    wait_until(lambda:all(has(h,'ready') for h in hosts),1510,'servers',hosts)
    mountpoint()
    for tag in legs:
        tr=tag.split('-')[1]
        choose(tag)
        B=binary(tag)
        verify_build(tag)
        runpath=clientdir/tag
        runpath.mkdir()
        os.chdir(runpath)
        checkdev()
        env['EFS_TRANSPORT']=tr
        announce('start-'+tag)
        try:
            wait_until(lambda:all(has(h,'formed-'+tag) for h in hosts),440,'formation',hosts)
            pinned=pin()
            status('initial')
            time.sleep(8)
            checkleader('settled')
            try:
                assert len(direct())==2
                ior_phase()
            except Exception as e:
                log(invalid=tag,error=repr(e),trace=traceback.format_exc()[-550:])
                os.chdir(runpath)
                mountpoint()
            else:log(completed=tag)
            status('final')
            mountpoint()
        finally:
            announce('stop-'+tag)
            wait_until(lambda:all(has(h,'stopped-'+tag) for h in hosts),320,'stop',hosts)
            os.chdir(clientdir)
try:
    series()
except BaseException:
    announce('failed')
    raise
announce('done')

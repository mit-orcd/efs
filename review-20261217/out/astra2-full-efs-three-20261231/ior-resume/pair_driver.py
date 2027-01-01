"""Repeat easy writes and mixed traffic on the same production builds and diagnostic controls."""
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
        assert not settings
        m_env = dict(env)
        if profile:
            m_env['EFS_BUF_BUDGET_TRACE'] = '1'
            if name in ('write', 'mixed-run'):
                m_env['EFS_PUT_PHASE_PATH'] = str(Path.cwd()/'put.map')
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
def client_snapshot(pid):
    with open('put.map','rb') as src:
        line=sp.check_output([str(B/'read-phase'),str(src.fileno()),str(pid)],pass_fds=(src.fileno(),))
    Path('phase.json').write_bytes(line)
    snap=json.loads(line)
    if snap['flags'] or snap['skipped_rows'] or snap['invalid_rows']:return dict(problem='incomplete snapshot')
    metrics=snap['metrics']
    for m in metrics[:3]:
        if not (m[0]==m[1] and m[0]>0 and m[2]==0):return dict(problem='incomplete counts')
    return dict(body=metrics[0][0],admission=metrics[1][0],runs=metrics[2][0],ns=[m[3] for m in metrics[:3]],failed=[m[0]-m[5] for m in metrics[:3]])

def digest(directory):
    import hashlib
    sha=hashlib.sha256()
    for rank in range(16):
        with (directory/'ior0'/'easy'/('f.%08d'%rank)).open('rb') as f:
            for pos in (0,256*2**20-32768,512*2**20-65536):
                f.seek(pos)
                data=f.read(65536)
                assert len(data)==65536
                sha.update(data)
    return sha.hexdigest()

def net():
    devices=['ibs1f0','ens10f0np0']
    return {dev:{stat:int((Path('/sys/class/net')/dev/'statistics'/stat).read_text()) for stat in ['tx_bytes','tx_packets','rx_bytes','rx_packets']} for dev in devices}
def cpu(pid):
    fields=Path('/proc/%d/stat'%pid).read_text().rsplit(')',1)[1].split()
    return (int(fields[11])+int(fields[12]))/os.sysconf('SC_CLK_TCK')

def mixed_trial(rep):
    w=Path.cwd()/('mixed-%d'%rep)
    w.mkdir()
    os.chdir(w)
    for mode in ['run','verify']:
        label='mixed-'+mode
        with mount(label) as pid:
            with case(label):
                start=cpu(pid)
                text,rc=run(label,[sys.executable,'-B',R/'mixed.py',mode,mnt/w.name],timeout=240)
                data=json.loads(text)
                assert data['ok'] and data['mode']==mode
                if mode=='verify':assert data['verified_files']==12
                log(mixed_rep=rep,mixed=data,mount_cpu_s=cpu(pid)-start)
        if profile and mode=='run':
            log(mixed_rep=rep,mixed_snap=client_snapshot(pid))
    log(mixed_ok=rep)
    os.chdir(w.parent)

def trial(rep):
    w=Path.cwd()/('r%d'%rep)
    w.mkdir()
    os.chdir(w)
    a=SimpleNamespace(np=16,mounts=1,easy_t='2m',easy_b='512m',hard_s=4000,phase_deadline=240,mpiexec=str(mpi/'bin'/'mpirun'),ior=str(ior/'ior'))
    directory=mnt/('r%d'%rep)
    cell=SimpleNamespace(d=w,work=w,mnts=[directory],jobs=[],cleanup_errors=[],env=env)
    common=['-G',str(271828+rep)]
    log(rep=rep,foreign=len(harness.foreign_procs(R)))
    with mount('write') as pid:
        (directory/'ior0'/'easy').mkdir(parents=True)
        name,kind,args=harness.phases(a)[0]
        with case('write'):
            tx0=net()
            cpu0=cpu(pid)
            bw,info=harness.run_ior(cell,name,kind,args+common,a)
            cpu1=cpu(pid)
            tx1=net()
            log(rep=rep,mount_cpu_s=round(cpu1-cpu0,4),network={d:{field:tx1[d][field]-tx0[d][field] for field in tx0[d]} for d in tx0})
        text=Path('ior-easy_write.log').read_text(errors='replace')
        assert 'Finished' in text and 'Summary of all tests:' in text and '8192.0' in text
        phase=harness.parse_bw(text,kind)
        sample=digest(directory)
        log(rep=rep,sample=sample,ior='easy_write',mibs=bw,phase=phase,details=info)
    if profile:
        log(rep=rep,snap=client_snapshot(pid))
    with mount('verify'):
        files=sorted((directory/'ior0'/'easy').glob('f.*'))
        assert len(files)==16 and all(f.stat().st_size==512*2**20 for f in files)
        name,kind,args=harness.phases(a)[1]
        with case('verify'):
            readbw,_=harness.run_ior(cell,name,kind,args+common+['-R'],a)
        text=Path('ior-easy_read.log').read_text(errors='replace')
        assert 'Finished' in text and '8192.0' in text and not re.search('incorrect|mismatch|data errors|check failed',text,re.I)
        with files[0].open('rb') as f:
            header=f.read(64).hex()
        assert sample==digest(directory)
        assert bytes.fromhex(header)==b''.join((271828+rep+i).to_bytes(8,'little') for i in range(8))
        log(rep=rep,verified_sample=sample,verify=readbw,header=header,files=len(files))
    log(rep=rep,success=True,foreign=len(harness.foreign_procs(R)))
    os.chdir(w.parent)
def series():
    global tag,tr,pinned,B,profile
    assert len(os.sched_getaffinity(0))==24
    wait_until(lambda:all(has(h,'ready') for h in hosts),1510,'servers',hosts)
    if after:
        previous=R.parent/after
        wait_until(lambda:(previous/'captured').is_file(),2300,'preceding run',hosts)
        for h in hosts+[host]:
            assert (previous/h/'run.exit').read_text().strip()=='0'
            assert (previous/(h+'.steps')).read_text().splitlines()[-1]=='done'
    # Pending variants are built serially after the earlier run has exited.
    # No new deployment until every build and focused test succeeds.
    import shutil
    for build_name in sorted(set(builds.values())):
        source = R.parent / build_name
        wait_until(lambda:(source/'build.exit').is_file(),1800,'build',hosts)
        assert (source/'build.exit').read_text().strip()=='0', build_name
        sp.run(['sha256sum','-c','binary.sha256'],cwd=source,check=True)
        target = R / build_name
        target.mkdir(mode=0o700)
        for file in ('build.log','build.exit','binary.sha256','probe.py','instrument.py','expected.sha256','candidate.patch'):
            if file=='candidate.patch' and not (source/file).exists():continue
            shutil.copyfile(source/file,target/file)
    mountpoint()
    for tag in legs:
        tr=tag.split('-')[1]
        choose(tag)
        variant = tag.split('-')[3]
        assert variant in ('prod', 'prod2', 'base', 'cueread')
        profile = variant in ('base', 'cueread')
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
                for rep in range(1,reps+1):
                    trial(rep)
                for rep in range(1,mixed+1):
                    mixed_trial(rep)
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

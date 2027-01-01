"""Slot 09, one fresh three-member cluster per transport, production binaries."""
from config import *
from contextlib import contextmanager
from array import array
from concurrent.futures import ThreadPoolExecutor
import hashlib
from types import SimpleNamespace
mnt=Path('/tmp/efs/mounts/astra2-f3')
mpi=Path('/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430')
ior=Path.home()/'efs-tools/ior-4.0.0-ompi/bin'
clientdir=Path.cwd()
assert host=='fcstor003' and sys.byteorder=='little'
if not __debug__:raise RuntimeError('Assertions required')
assert legs==['128-rdma-alt857','128-tcp-alt857-ib'] and reps==3 and mixed==1
assert all(p==dict.fromkeys(hosts,9) for p in (placements[t] for t in legs))
assert not any(writers.values()) and not settings and not builds
sys.path.insert(0,str(B/'scripts/evidence/ior'))
import ior_scaling as harness
env=dict(os.environ,TMPDIR=str(clientdir),EFS_RDMA_DEV='mlx5_2',PATH=str(mpi/'bin')+':'+os.environ['PATH'],LD_LIBRARY_PATH=str(mpi/'lib')+':'+str(mpi/'lib64')+':'+str(Path.home()/'efs/libfuse/3.18.3/lib')+':'+os.getenv('LD_LIBRARY_PATH',''))
def log(**values):
    record=json.dumps(dict(t=time.time(),tag=tag,folder=str(Path.cwd().relative_to(clientdir/tag)),**values))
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
    log(mixed_rep=rep,foreign=len(harness.foreign_procs(R)))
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
    log(mixed_ok=rep,foreign=len(harness.foreign_procs(R)))
    os.chdir(w.parent)


def packet(rank, signature, size):
    # tests/tools/hardscan.c describes the IOR timestamp record format.
    start = (rank << 32) + signature
    return array('Q', range(start, start + size // 8)).tobytes()


def scan_file(path, offset, count, block):
    with path.open('rb', buffering=0) as stream:
        stream.seek(offset)
        for i in range(count):
            data = stream.read(len(block))
            if data != block:
                raise IOError(f'IOR record mismatch {path}, offset {offset + i * len(block)}, '
                              f'read {len(data)}, expected {len(block)}')
    return count * len(block)


def readback(directory, mode, signature):
    # Scan outside both benchmark clocks on the fresh read mount. Verify every
    # word independently. Each transfer from one rank repeats its own pattern.
    start = time.monotonic()
    path = directory / 'ior0' / mode
    if mode == 'easy':
        files = [path / f'f.{r:08d}' for r in range(16)]
        size = 512 * 2**20
        blocks = [packet(r, signature, 2**21) for r in range(16)]
        scans = [(f, 0, 256, block) for f, block in zip(files, blocks)]
    else:
        assert mode == 'hard'
        files = [path / 'f']
        size = 16 * 4000 * 47008
        blocks = [packet(r, signature, 47008) for r in range(16)]
        segment = b''.join(blocks)
        scans = [(files[0], i * 500 * len(segment), 500, segment) for i in range(8)]
    assert sorted(path.iterdir()) == files
    assert all(f.is_file() and not f.is_symlink() and f.stat().st_size == size for f in files)
    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = [pool.submit(scan_file, *args) for args in scans]
        n = sum(j.result() for j in jobs)
    assert n == len(files) * size
    return dict(checked_bytes=n, signature=signature, files=len(files),
                pattern_sha256=hashlib.sha256(b''.join(blocks)).hexdigest(),
                scan_s=time.monotonic()-start)


def trial(rep):
    w = Path.cwd() / f'r{rep}'
    w.mkdir()
    os.chdir(w)
    directory = mnt / w.name
    a = SimpleNamespace(np=16, mounts=1, easy_t='2m', easy_b='512m', hard_s=4000,
                        phase_deadline=1800, mpiexec=str(mpi/'bin'/'mpirun'), ior=str(ior/'ior'))
    cell = SimpleNamespace(d=w, work=w, mnts=[directory], jobs=[], cleanup_errors=[], env=env)
    signature = 271828 + rep
    phases = harness.phases(a)
    log(rep=rep, foreign=len(harness.foreign_procs(R)))
    # Keep the historical three-mount schedule. The hard write shares the
    # easy read's mount. A read never shares its own write's mount.
    for label, group in [('write', phases[:1]), ('easy_read', phases[1:3]), ('hard_read', phases[3:])]:
        with mount(label) as pid:
            if label == 'write':
                directory.mkdir()
                for sub in ('easy', 'hard'):
                    (directory / 'ior0' / sub).mkdir(parents=True)
            for name, kind, argv in group:
                assert mnt.is_mount()
                with case('ior-'+name):
                    tx0 = net()
                    cpu0 = cpu(pid)
                    bw, info = harness.run_ior(cell, name, kind, argv+['-G', str(signature)], a)
                    cpu1 = cpu(pid)
                    tx1 = net()
                    text = Path('ior-'+name+'.log').read_text(errors='replace')
                    assert 'Finished' in text and 'Summary of all tests:' in text
                    delta = {d: {k: tx1[d][k]-tx0[d][k] for k in tx0[d]} for d in tx0}
                    log(rep=rep, ior=name, mibs=bw, phase=harness.parse_bw(text, kind), rc=0,
                        details=info, mount_cpu_s=round(cpu1-cpu0, 4), network=delta)
                if kind == 'read':
                    mode = name.split('_')[0]
                    with case('verify-'+mode):
                        log(rep=rep, verify=mode, **readback(directory, mode, signature))
    log(rep=rep, success=True, foreign=len(harness.foreign_procs(R)))
    os.chdir(w.parent)


def series():
    global tag,tr,pinned,B
    assert len(os.sched_getaffinity(0))==24
    wait_until(lambda:all(has(h,'ready') for h in hosts),1510,'servers',hosts)
    if after:
        previous=R.parent/after
        wait_until(lambda:(previous/'captured').is_file(),2300,'preceding run',hosts)
        for h in hosts+[host]:
            assert (previous/h/'run.exit').read_text().strip()=='0'
            assert (previous/(h+'.steps')).read_text().splitlines()[-1]=='done'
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
                log(direct_start=len(harness.foreign_procs(R)))
                assert len(direct())==2
                log(direct_end=len(harness.foreign_procs(R)))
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

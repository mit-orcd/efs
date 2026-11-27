#!/usr/bin/env python3
"""Bounded fresh-Cell integrity workload; outer owner must verify unit closure.
A passing data run does not establish that K170 drain-scratch exhaustion occurred.
"""
import argparse, concurrent.futures, hashlib, importlib.util, json, os, re
import shutil, signal, socket, subprocess, sys, threading, time
from pathlib import Path

def normalize_log(text):
    # Strip only the daemon's exact UTC millisecond prefix, once per line.
    prefix=r'^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d\.\d{3}Z '
    return '\n'.join(re.sub(prefix,'',line,count=1) for line in text.splitlines())

def valid_budgets(records):
    if not records:return False
    for line in records:
        match=re.fullmatch(r'buf-budget hard=(\d+) drain=(\d+) slab=(\d+)',line)
        if not match or tuple(map(int,match.groups()))!=(268435456,67108864,33554432):return False
    return True

p=argparse.ArgumentParser()
p.add_argument('--tree');p.add_argument('--root',required=True);p.add_argument('--out',required=True)
p.add_argument('--tag',required=True);p.add_argument('--port',type=int,default=19860)
p.add_argument('--worker',action='store_true');p.add_argument('--writers',type=int,default=32)
p.add_argument('--blocks',type=int,default=8);p.add_argument('--phase',choices=['write','verify','both'],default='both')
a=p.parse_args()
if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',a.tag):p.error('tag must be one safe path component')
if not 1<=a.writers<=64 or not 1<=a.blocks<=64:p.error('writers and blocks must be in 1..64')
if not 1024<=a.port<=65533:p.error('invalid three-port range')
R=Path(a.root).resolve();O=Path(a.out).resolve();O.mkdir(parents=True,exist_ok=True)
BLOCK=2*1024*1024

def block(writer,index):
    # Different bytes for every writer and offset; detects swaps/repeated chunks.
    return hashlib.shake_256(f'k170-v2:{writer}:{index}'.encode()).digest(BLOCK)

def save(path,value):
    with path.open('x') as f:json.dump(value,f,indent=2);f.write('\n')

if a.worker:
    if not R.is_dir():p.error('worker root must already exist')
    gate=threading.Barrier(a.writers)
    def one(i):
        path=R/('file-'+str(i));start=time.monotonic();accepted=verified=0
        try:
            gate.wait(timeout=30)
            if a.phase in ('write','both'):
                with path.open('xb',buffering=0) as f:
                    for b in range(a.blocks):
                        view=memoryview(block(i,b))
                        while view:
                            n=f.write(view)
                            if not n:raise RuntimeError('zero write')
                            accepted+=n;view=view[n:]
                    os.fsync(f.fileno())
            if a.phase in ('verify','both'):
                with path.open('rb',buffering=0) as f:
                    if os.fstat(f.fileno()).st_size!=a.blocks*BLOCK:raise RuntimeError('wrong file size')
                    for b in range(a.blocks):
                        expected=block(i,b);got=bytearray()
                        while len(got)<BLOCK:
                            part=f.read(BLOCK-len(got))
                            if not part:raise RuntimeError('early EOF')
                            got.extend(part)
                        if got!=expected:raise RuntimeError(f'data mismatch at block {b}')
                        verified+=len(got)
                    if f.read(1):raise RuntimeError('trailing data')
            row={'writer':i,'accepted':accepted,'verified':verified,'status':'PASS'}
        except Exception as e:
            row={'writer':i,'accepted':accepted,'verified':verified,'status':'FAIL','error':repr(e),'errno':getattr(e,'errno',None)}
        row['seconds']=time.monotonic()-start
        save(O/f'{a.tag}-{a.phase}-writer-{i}.json',row)
        return row
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.writers) as pool:
        rows=list(pool.map(one,range(a.writers)))
    save(O/(a.tag+('-data.json' if a.phase=='both' else '-'+a.phase+'-data.json')),rows)
    print(json.dumps(rows),flush=True)
    sys.exit(any(r['status']!='PASS' for r in rows))

if not a.tree:p.error('--tree required')
if (R/a.tag).exists() or (R/a.tag).is_symlink():p.error('refuse existing work tree')
D=O/a.tag
D.mkdir(exist_ok=False)
for port in range(a.port,a.port+3):
    with socket.socket() as s:s.bind(('127.0.0.1',port))
spec=importlib.util.spec_from_file_location('ior',Path(a.tree)/'scripts/evidence/ior/ior_scaling.py')
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
args=argparse.Namespace(tree=a.tree,port_base=a.port,work=str(R),mounts=1,rdma_dev=None,efsd_arg=None,quota='4G',start_deadline=180,set_env=[])
cell=h.Cell(args,3,D)
cell.env={k:v for k,v in cell.env.items() if not k.startswith('EFS_')}
cell.env.update(EFS_TRANSPORT='tcp',EFS_BUF_BUDGET_TRACE='1',EFS_DCACHE_HARD_BYTES=str(256*1024*1024))
result={'tag':a.tag,'source_build_hashes':{f:hashlib.sha256((Path(a.tree)/f).read_bytes()).hexdigest() for f in ('efsd','efs-fuse','efs-mgmt')},
        'launcher_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'cell_sha256':hashlib.sha256((Path(a.tree)/'scripts/evidence/ior/ior_scaling.py').read_bytes()).hexdigest(),
        'writers':a.writers,'blocks':a.blocks,'block_bytes':BLOCK,'data_pattern':'shake256-writer-block-v2',
        'transport':'tcp','io':'buffered POSIX, fsync+close, fresh-client remount verification',
        'requested_hard_bytes':256*1024*1024,'environment':{k:v for k,v in cell.env.items() if k.startswith('EFS_')},
        'errors':[],'k170_scratch_exhaustion_proven':False,'outer_unit_closure':'REQUIRED_BY_PARENT'}

def interrupted(signum,frame):raise InterruptedError(f'signal {signum}')
for sig in (signal.SIGTERM,signal.SIGHUP,signal.SIGINT):signal.signal(sig,interrupted)

def worker(phase,target):
    cmd=[sys.executable,str(Path(__file__).resolve()),'--worker','--root',str(target),'--out',str(D),
         '--tag',a.tag,'--writers',str(a.writers),'--blocks',str(a.blocks),'--phase',phase]
    proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True,env=cell.env)
    out=err=''
    try:
        out,err=proc.communicate(timeout=180)
        result[phase+'_exit']=proc.returncode
        if proc.returncode:raise RuntimeError(phase+' worker failed')
        if h.group_present(proc):raise RuntimeError(phase+' worker descendants survived leader')
        rows=json.loads((D/f'{a.tag}-{phase}-data.json').read_text())
        field='accepted' if phase=='write' else 'verified'
        if len(rows)!=a.writers or {r['writer'] for r in rows}!=set(range(a.writers)) or any(r['status']!='PASS' or r[field]!=a.blocks*BLOCK for r in rows):
            raise RuntimeError(phase+' incomplete worker accounting')
    finally:
        result['errors'].extend(h.terminate_owned(proc))
        proc.stdout.close();proc.stderr.close()
        (D/(phase+'.stdout')).write_text(out);(D/(phase+'.stderr')).write_text(err)

try:
    cell.start();cell.mount();target=cell.mnts[0]/'k170-data';target.mkdir()
    worker('write',target)
    if any(proc.poll() is not None for proc in cell.procs):raise RuntimeError('member exited during write')
    result['remount_unmount_rc']=cell.unmount()
    if result['remount_unmount_rc'] or cell.cleanup_errors or any(os.path.ismount(m) for m in cell.mnts):
        raise RuntimeError('interphase unmount incomplete')
    cell.mount();worker('verify',target)
    if any(proc.poll() is not None for proc in cell.procs):raise RuntimeError('member exited during verify')
except BaseException as e:
    result['errors'].append(repr(e))
finally:
    # Independent attempts: a failure in one cleanup operation must not skip others.
    result['unmount_rc']=None;result['member_rc']=[]
    for name,action in [('unmount_rc',cell.unmount),('member_rc',cell.stop)]:
        try:result[name]=action()
        except BaseException as e:result['errors'].append(name+': '+repr(e))
    result['cleanup_errors']=list(cell.cleanup_errors)
    result['mounts_present']=[str(m) for m in cell.mnts if os.path.ismount(m)]
    result['member_groups_present']=[]
    for proc in cell.procs:
        try:
            if h.group_present(proc):result['member_groups_present'].append(proc.pid)
        except OSError as e:result['errors'].append('member group absence uncertain: '+repr(e))
    log=cell.work/'efs-fuse-mnt0.log'
    try:
        text=log.read_text(errors='replace') if log.exists() else ''
        if log.exists():shutil.copyfile(log,D/'efs-fuse.log')
        text=normalize_log(text)
        result['budget_records']=[x for x in text.splitlines() if x.startswith('buf-budget ')]
        result['pressure_counts']={key:text.count(key) for key in ('failed=body','failed=metadata','failed=high-water','write-pressure-exhausted','write-admission-fail')}
        result['admission_pressure_observed']=bool(sum(result['pressure_counts'][k] for k in ('failed=body','failed=metadata','failed=high-water')))
        if not valid_budgets(result['budget_records']):result['errors'].append('missing, malformed or unexpected effective budget; require hard=268435456 drain=67108864 slab=33554432')
    except Exception as e:result['errors'].append('client log capture: '+repr(e))
    result['status']='PASS' if not result['errors'] and not cell.cleanup_errors and not result['mounts_present'] and not result['member_groups_present'] and result['unmount_rc']==0 and result['member_rc']==[0]*3 and result.get('verify_exit')==0 else 'FAIL'
    save(D/'case.json',result);print(json.dumps(result),flush=True)
# Keep owned scratch/evidence for parent unit closure; no pruning or broad cleanup.
sys.exit(result['status']!='PASS')

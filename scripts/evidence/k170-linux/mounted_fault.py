#!/usr/bin/env python3
"""Two strict charged-drain fault cases. No natural-cause/malloc/fairness claim.
Parent must admit, contain and verify closure of the entire run's cgroup.
"""
import argparse
import concurrent.futures
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

BLOCK = 2 * 1024 * 1024
BINARIES = ('efsd', 'efs-fuse', 'efs-mgmt')
class Incomplete(RuntimeError): pass
class LimitExpired(Incomplete): pass

def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def block(writer, index): return hashlib.shake_256(f'k170-fault-v1:{writer}:{index}'.encode()).digest(BLOCK)
def control_bytes(tag): return hashlib.sha256(('k170-trigger:'+tag).encode()).digest()
def read_json(path): return json.loads(Path(path).read_text())

def save(path, value):
    """Atomic, exclusive final receipt; a reader never sees partial JSON."""
    path = Path(path)
    tmp = path.with_name(path.name+'.tmp')
    with tmp.open('x') as f:
        json.dump(value, f, indent=2); f.write('\n'); f.flush(); os.fsync(f.fileno())
    os.link(tmp, path)  # refuse a pre-existing receipt
    tmp.unlink()

def wait_for(fn, end, what):
    while True:
        value = fn()
        if value is not None: return value
        if time.monotonic() >= end: raise LimitExpired(what)
        time.sleep(.05)  # bounded event/receipt observation, not a workload retry

def alarm(signum, frame): raise LimitExpired('controller operation deadline')
def interrupted(signum, frame): raise InterruptedError(f'signal {signum}')

def bounded(end, seconds, fn):
    remaining = min(seconds, end-time.monotonic())
    if remaining <= 0: raise LimitExpired('whole-case budget exhausted')
    signal.setitimer(signal.ITIMER_REAL, remaining)
    try: return fn()
    finally: signal.setitimer(signal.ITIMER_REAL, 0)


def worker(a):
    root, out = Path(a.root), Path(a.out)
    if a.mode == 'trigger':
        payload = control_bytes(a.tag)
        with (root/'control.bin').open('xb', buffering=0) as f:
            view = memoryview(payload)
            while view:
                n = f.write(view)
                if not n: raise RuntimeError('zero trigger write')
                view = view[n:]
            os.fsync(f.fileno())
        save(out/'trigger.json', {'accepted':len(payload),'fsync':True,'closed':True})
        return 0
    if a.mode == 'verify':
        rows = load_rows(out, a.writers, 'write')
        verified = []
        for row in rows:
            accepted = row['accepted']; i = row['writer']
            with (root/f'file-{i}').open('rb', buffering=0) as f:
                if os.fstat(f.fileno()).st_size != accepted: raise RuntimeError(f'writer {i}: size differs from accepted prefix')
                left, b = accepted, 0
                while left:
                    size = min(BLOCK,left); expected = block(i,b)[:size]; got = bytearray()
                    while len(got) < size:
                        part = f.read(size-len(got))
                        if not part: raise RuntimeError('early EOF')
                        got.extend(part)
                    if got != expected: raise RuntimeError(f'writer {i}: prefix corrupt at block {b}')
                    left -= size; b += 1
                if f.read(1): raise RuntimeError('unacknowledged trailing bytes')
            verified.append({'writer':i,'bytes':accepted})
        if (root/'control.bin').read_bytes() != control_bytes(a.tag): raise RuntimeError('trigger file corrupt')
        save(out/'verify.json', {'status':'PASS','prefixes':verified,'control_verified':True})
        return 0
    gate = threading.Barrier(a.writers)
    resume_end = time.monotonic()+a.worker_seconds
    def one(i):
        fd = None; accepted = 0; calls = []; stage = 'open'; problem = None; ino = None
        try:
            fd = os.open(root/f'file-{i}',os.O_RDWR|os.O_CREAT|os.O_EXCL,0o600)
            ino = os.fstat(fd).st_ino; stage = 'barrier'; gate.wait(timeout=30); stage = 'write'
            for b in range(a.blocks):
                view = memoryview(block(i,b))
                while view:
                    if len(calls) >= 4096: raise RuntimeError('write call receipt bound exceeded')
                    call = {'offset':accepted,'requested':len(view),'start':time.monotonic()}
                    try:
                        n = os.pwrite(fd,view,accepted)
                        call.update(end=time.monotonic(),returned=n,errno=None)
                    except OSError as e:
                        call.update(end=time.monotonic(),returned=None,errno=e.errno)
                        calls.append(call); raise
                    calls.append(call)
                    if not n: raise RuntimeError('zero write')
                    accepted += n; view = view[n:]
        except Exception as e:
            problem = {'stage':stage,'errno':getattr(e,'errno',None),'error':repr(e)}
        row = {'writer':i,'ino':ino,'accepted':accepted,'requested':a.blocks*BLOCK,'error':problem,'calls':calls,'finished':time.monotonic()}
        save(out/f'write-{i}.json',row)
        recovery = {'writer':i,'accepted':accepted,'fsync':False,'closed':False,'error':None}
        try:
            token = wait_for(lambda: read_json(out/'resume.json') if (out/'resume.json').exists() else None,resume_end,'resume token missing')
            if token != {'tag':a.tag,'marker_removed':True}: raise RuntimeError('wrong resume token')
            if fd is None: raise RuntimeError('writer never opened its file')
            os.fsync(fd); recovery['fsync']=True
        except Exception as e: recovery['error']=repr(e)
        finally:
            if fd is not None:
                try: os.close(fd); recovery['closed']=True
                except OSError as e: recovery['error']=repr(e)
            save(out/f'recovery-{i}.json',recovery)
        return recovery['error'] is None
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.writers) as pool:
        recovered = list(pool.map(one,range(a.writers)))
    # Write errors are NOT converted into PASS here. Controller classifies their
    # complete receipts against the chosen case after recovery and verification.
    return 0 if all(recovered) else 1


def load_rows(out, writers, prefix):
    rows = [read_json(Path(out)/f'{prefix}-{i}.json') for i in range(writers)]
    if [r.get('writer') for r in rows] != list(range(writers)): raise RuntimeError('writer accounting mismatch')
    return rows

def write_rows_ready(out, writers):
    return load_rows(out,writers,'write') if all((Path(out)/f'write-{i}.json').exists() for i in range(writers)) else None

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

def log_evidence(text):
    text=normalize_log(text)
    held = [int(x) for x in re.findall(r'^buf-fault drain held=(\d+)\b',text,re.M)]
    released = [int(x) for x in re.findall(r'^buf-fault drain released=(\d+)\b',text,re.M)]
    pressure = re.findall(r'^dcache-pressure .*failed=(body|high-water)\b.*$',text,re.M)
    expired=[]
    for line in text.splitlines():
        if not line.startswith('write-admission-fail '): continue
        fields=dict(re.findall(r'(\w+)=([^ ]+)',line))
        try:
            if int(fields['rc']) == -errno.EAGAIN and int(fields['deadline_ms'])>0 and int(fields['now_ms'])>=int(fields['deadline_ms']):
                expired.append({'ino':int(fields['ino']),'now_ms':int(fields['now_ms']),'deadline_ms':int(fields['deadline_ms'])})
        except (KeyError,ValueError): continue
    return {'held':held,'released':released,'pressure_events':len(pressure),'expired':expired,
            'budgets':[line for line in text.splitlines() if line.startswith('buf-budget ')]}

def validate_write_rows(rows, writers, blocks, case, evidence):
    if len(rows)!=writers or [r.get('writer') for r in rows]!=list(range(writers)): raise RuntimeError('missing/duplicate writer receipts')
    eagain=[]
    for row in rows:
        if type(row.get('ino')) is not int or row['ino']<=0: raise RuntimeError('missing writer inode')
        if type(row.get('accepted')) is not int or not 0<=row['accepted']<=blocks*BLOCK: raise RuntimeError('invalid accepted prefix')
        if row.get('requested')!=blocks*BLOCK: raise RuntimeError('wrong request accounting')
        offset=0; failed=False
        for c in row['calls']:
            if failed or c['offset']!=offset or not 0<c['requested']<=BLOCK or c['end']<c['start']: raise RuntimeError('invalid ordered call accounting')
            if c['errno'] is None:
                if type(c['returned']) is not int or not 0<c['returned']<=c['requested']: raise RuntimeError('invalid write return')
                offset+=c['returned']
            else:
                if c['returned'] is not None: raise RuntimeError('failed write with return count')
                failed=True
        if offset!=row['accepted']: raise RuntimeError('prefix differs from successful syscall sum')
        error=row['error']
        if error is None:
            if failed or row['accepted']!=blocks*BLOCK: raise RuntimeError('incomplete success')
        elif case=='deadline' and error.get('stage')=='write' and error.get('errno')==errno.EAGAIN:
            if not failed or row['calls'][-1]['errno']!=errno.EAGAIN: raise RuntimeError('missing EAGAIN syscall')
            eagain.append(row['ino'])
        else: raise RuntimeError('unexpected writer error: '+repr(error))
    if case=='deadline':
        if not eagain: raise Incomplete('no pressured write returned EAGAIN')
        if not any(r['ino'] in eagain and r['accepted']>0 for r in rows):
            raise Incomplete('no EAGAIN writer has a nonempty acknowledged prefix')
        observed={r['ino'] for r in evidence['expired']}
        if not set(eagain)<=observed: raise Incomplete('missing same-inode EAGAIN admission log at unchanged deadline')
    return eagain


def validate_hook(evidence, released=False):
    if len(evidence['held'])!=1 or evidence['held'][0]<=0: raise Incomplete('exactly one positive held-scratch marker required')
    if not evidence['pressure_events']: raise Incomplete('body/high-water admission pressure not observed')
    if not valid_budgets(evidence['budgets']): raise Incomplete('missing, malformed or unexpected effective budget; require hard=268435456 drain=67108864 slab=33554432')
    if released and evidence['released']!=evidence['held']: raise Incomplete('released-scratch count does not match held count')

def validate_release_timing(started,observed,evidence,text):
    # The worker cannot issue a write before its parent launches it. Observe
    # actual hook release within 25s of launch: conservative 5s margin before
    # the unchanged 30s request deadline, not a marker-unlink timestamp.
    if observed < started or observed >= started+25:
        raise Incomplete('actual release not observed within pre-deadline window')
    if evidence['expired'] or any(line.startswith('write-pressure-exhausted ') for line in normalize_log(text).splitlines()):
        raise Incomplete('release case reached a product write deadline')

class Jobs:
    def __init__(self,h,out,env): self.h,self.out,self.env=h,out,env; self.items=[]
    def start(self,name,argv):
        stdout=(self.out/(name+'.stdout')).open('x');stderr=(self.out/(name+'.stderr')).open('x')
        try: proc=subprocess.Popen(argv,stdout=stdout,stderr=stderr,env=self.env,start_new_session=True)
        except BaseException: stdout.close();stderr.close();raise
        item=(name,proc,stdout,stderr);self.items.append(item);return proc
    def finish(self,proc,end,seconds):
        rc=bounded(end,seconds,lambda:proc.wait(timeout=min(seconds,max(.01,end-time.monotonic()))))
        if self.h.group_present(proc): raise RuntimeError('worker group survived leader')
        if rc: raise RuntimeError(f'worker exited {rc}')
    def cleanup(self,end):
        errors=[]
        for name,proc,out,err in self.items:
            try: errors.extend(bounded(end,12,lambda:self.h.terminate_owned(proc,term_seconds=5,kill_seconds=5)))
            except BaseException as e: errors.append(name+': '+repr(e))
            finally:
                for stream in (out,err):
                    try:stream.close()
                    except OSError as e:errors.append(name+': log close: '+repr(e))
        return errors


def close_cell(h,cell,end):
    result={'unmount_rc':None,'member_rc':[],'errors':[],'member_groups_present':[]}
    try: result['unmount_rc']=bounded(end,120,cell.unmount)
    except BaseException as e: result['errors'].append('unmount: '+repr(e))
    for proc in cell.procs:
        try: result['errors'].extend(bounded(end,27,lambda:h.terminate_owned(proc,term_seconds=20,kill_seconds=5)))
        except BaseException as e: result['errors'].append('member stop: '+repr(e))
        result['member_rc'].append(proc.returncode)
        try:
            if h.group_present(proc): result['member_groups_present'].append(proc.pid)
        except OSError as e: result['errors'].append('absence uncertain: '+repr(e))
    for t in cell.pumps:
        try:
            t.join(timeout=max(0,min(1,end-time.monotonic())))
            if t.is_alive(): result['errors'].append('member log reader alive')
        except BaseException as e:result['errors'].append('log reader cleanup: '+repr(e))
    result['errors'].extend(cell.cleanup_errors)
    result['mounts_present']=[]
    for mount in cell.mnts:
        try:
            if os.path.ismount(mount):result['mounts_present'].append(str(mount))
        except BaseException as e:result['errors'].append('mount absence uncertain: '+repr(e))
    return result


def run_case(a):
    if a.case=='release' and a.writers>16:raise RuntimeError('release case requires at most 16 writers to leave control capacity')
    start=time.monotonic();end=start+a.case_seconds;work_end=end-300
    root,out,tree=Path(a.root).resolve(),Path(a.out).resolve(),Path(a.tree).resolve()
    out.mkdir(parents=True,exist_ok=True);d=out/a.tag;d.mkdir(exist_ok=False)
    if (root/a.tag).exists() or (root/a.tag).is_symlink(): raise RuntimeError('refuse existing owned Cell work path')
    manifest=read_json(a.fault_manifest)
    hashes={name:digest(tree/name) for name in BINARIES}
    if manifest.get('source_id')!=a.source_id or type(manifest.get('efs_faults')) is not int or manifest['efs_faults']!=1 or manifest.get('binaries')!=hashes:
        raise RuntimeError('fault manifest/source/exact binary hashes mismatch')
    for port in range(a.port,a.port+3):
        with socket.socket() as s:s.bind(('127.0.0.1',port))
    spec=importlib.util.spec_from_file_location('k170_cell',tree/'scripts/evidence/ior/ior_scaling.py')
    h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
    args=argparse.Namespace(tree=str(tree),port_base=a.port,work=str(root),mounts=1,rdma_dev=None,efsd_arg=None,quota='4G',start_deadline=180,set_env=[])
    cell=h.Cell(args,3,d)
    cell.env={k:v for k,v in cell.env.items() if not k.startswith('EFS_')}
    marker=d/'charged-drain.marker'
    nonce=hashlib.sha256((a.tag+str(time.monotonic_ns())).encode()).hexdigest()
    with marker.open('x') as f:f.write(nonce)
    marker_id=(marker.stat().st_dev,marker.stat().st_ino)
    removed=False
    def remove_marker():
        nonlocal removed
        if removed:return
        st=marker.lstat()
        if (st.st_dev,st.st_ino)!=marker_id or not marker.is_file() or marker.read_text()!=nonce: raise RuntimeError('owned marker identity changed')
        marker.unlink();removed=True
    cell.env.update(EFS_TRANSPORT='tcp',EFS_BUF_BUDGET_TRACE='1',EFS_DCACHE_HARD_BYTES=str(256*1024*1024),EFS_DCACHE_DRAIN_BYTES=str(64*1024*1024),EFS_DCACHE_READ_BYTES=str(64*1024*1024),EFS_FAULT_DRAIN_FILE=str(marker))
    result={'case':a.case,'tag':a.tag,'source_id':a.source_id,'fault_manifest':manifest,'fault_manifest_sha256':digest(a.fault_manifest),
            'binary_hashes':hashes,'launcher_sha256':digest(__file__),'cell_sha256':digest(tree/'scripts/evidence/ior/ior_scaling.py'),
            'writers':a.writers,'blocks':a.blocks,'block_bytes':BLOCK,'io':'POSIX pwrite without O_DIRECT; fsync after release, fresh-client remount verification','pattern':'shake256-writer-block-v1','requested_environment':{k:v for k,v in cell.env.items() if k.startswith('EFS_')},
            'case_seconds':a.case_seconds,'cleanup_reserve_seconds':300,'write_deadline':'unchanged product deadline; no override',
            'status':'INCOMPLETE','errors':[],'natural_cause_proven':False,'malloc_failure_tested':False,'foreign_progress_isolated':False,'outer_cgroup_closure':'PARENT_REQUIRED'}
    jobs=Jobs(h,d,cell.env);app=None;target=None;triggered=False
    log=cell.work/'efs-fuse-mnt0.log'
    def text():return log.read_text(errors='replace') if log.exists() else ''
    def command(mode):return [sys.executable,str(Path(__file__).resolve()),'_worker','--mode',mode,'--root',str(target),'--out',str(d),'--tag',a.tag,'--writers',str(a.writers),'--blocks',str(a.blocks),'--worker-seconds','300']
    def trigger():
        nonlocal triggered
        proc=jobs.start('trigger',command('trigger'));triggered=True
        return proc
    def finish_trigger(proc):
        jobs.finish(proc,work_end,60)
        if read_json(d/'trigger.json')!={'accepted':32,'fsync':True,'closed':True}: raise RuntimeError('incomplete trigger receipt')
    def resume():
        if not removed:raise RuntimeError('cannot resume before owned marker removal')
        if not (d/'resume.json').exists():save(d/'resume.json',{'tag':a.tag,'marker_removed':True})
    try:
        bounded(work_end,185,cell.start);bounded(work_end,125,cell.mount)
        target=cell.mnts[0]/'k170-fault-data';bounded(work_end,15,lambda:target.mkdir())
        result['writers_started_at']=time.monotonic()
        app=jobs.start('writers',command('writes'))
        def exercised():
            e=log_evidence(text())
            return e if e['held'] and e['pressure_events'] else None
        result['hold_evidence']=bounded(work_end,65,lambda:wait_for(exercised,min(work_end,time.monotonic()+60),'hook/pressure not exercised'))
        validate_hook(result['hold_evidence'])
        result['hold_observed_at']=time.monotonic()
        if a.case=='release':
            if write_rows_ready(d,a.writers) is not None: raise Incomplete('all writes finished before controlled release')
        else:
            rows=bounded(work_end,95,lambda:wait_for(lambda:write_rows_ready(d,a.writers),min(work_end,time.monotonic()+90),'writers did not reach unchanged deadline'))
            result['eagain_inodes']=validate_write_rows(rows,a.writers,a.blocks,a.case,log_evidence(text()))
            if not marker.exists():raise RuntimeError('marker removed before deadline case completed')
        remove_marker();result['marker_removed_at']=time.monotonic()
        trigger_proc=trigger()
        def released():
            e=log_evidence(text());return e if e['released'] else None
        release_end=min(work_end,time.monotonic()+10)
        if a.case=='release':release_end=min(release_end,result['writers_started_at']+25)
        result['release_evidence']=bounded(release_end,10,lambda:wait_for(released,release_end,'allocation-triggered release not observed before bound'))
        result['release_observed_at']=time.monotonic()
        validate_hook(result['release_evidence'],released=True)
        if a.case=='release':
            validate_release_timing(result['writers_started_at'],result['release_observed_at'],result['release_evidence'],text())
        finish_trigger(trigger_proc)
        rows=bounded(work_end,95,lambda:wait_for(lambda:write_rows_ready(d,a.writers),min(work_end,time.monotonic()+90),'write receipts incomplete'))
        result['eagain_inodes']=validate_write_rows(rows,a.writers,a.blocks,a.case,log_evidence(text()))
        result['write_receipts']=rows;resume();jobs.finish(app,work_end,120)
        recovery=load_rows(d,a.writers,'recovery')
        if any(r['error'] is not None or not r['fsync'] or not r['closed'] or r['accepted']!=rows[i]['accepted'] for i,r in enumerate(recovery)):raise RuntimeError('prefix recovery/close incomplete')
        result['recovery_receipts']=recovery
        if any(proc.poll() is not None for proc in cell.procs):raise RuntimeError('member exited during workload')
        result['remount_unmount_rc']=bounded(work_end,120,cell.unmount)
        if result['remount_unmount_rc'] or cell.cleanup_errors or any(os.path.ismount(m) for m in cell.mnts):raise RuntimeError('interphase unmount incomplete')
        bounded(work_end,125,cell.mount)
        verify=jobs.start('verify',command('verify'));jobs.finish(verify,work_end,120)
        result['verification']=read_json(d/'verify.json')
        if result['verification']['status']!='PASS':raise RuntimeError('prefix verification failed')
        if any(proc.poll() is not None for proc in cell.procs):raise RuntimeError('member exited during verification')
        result['status']='PASS'
    except Incomplete as e:result['errors'].append({'kind':'INCOMPLETE','error':repr(e)})
    except BaseException as e:result['status']='FAIL';result['errors'].append({'kind':'FAIL','error':repr(e)})
    finally:
        # Release only this controller's marker before attempting writer recovery.
        try:remove_marker()
        except BaseException as e:result['status']='FAIL';result['errors'].append({'kind':'cleanup','error':repr(e)})
        if app is not None and app.poll() is None:
            try:
                if not removed:raise RuntimeError('owned marker removal not established')
                if not triggered and target is not None:
                    proc=jobs.start('cleanup-trigger',command('trigger'));jobs.finish(proc,end,30)
                resume();jobs.finish(app,end,30)
            except BaseException as e:result['errors'].append({'kind':'cleanup','error':repr(e)});result['status']='FAIL'
        try:job_errors=jobs.cleanup(end)
        except BaseException as e:job_errors=['worker cleanup: '+repr(e)]
        try:result['closure']=close_cell(h,cell,end)
        except BaseException as e:
            result['closure']={'unmount_rc':None,'member_rc':[],'errors':['Cell closure incomplete: '+repr(e)],'mounts_present':[],'member_groups_present':[]}
        result['closure']['errors'].extend(job_errors)
        closure=result['closure']
        if closure['errors'] or closure['unmount_rc']!=0 or closure['member_rc']!=[0]*3 or closure['mounts_present'] or closure['member_groups_present']:result['status']='FAIL'
        if result['errors'] and result['status']=='PASS':result['status']='FAIL'
        try:
            if log.exists():shutil.copyfile(log,d/'efs-fuse.log')
            result['final_hook_evidence']=log_evidence(text())
        except BaseException as e:
            result['status']='FAIL';result['errors'].append({'kind':'capture','error':repr(e)})
        result['elapsed_seconds']=time.monotonic()-start
        if result['elapsed_seconds']>a.case_seconds:result['status']='FAIL';result['errors'].append({'kind':'limit','error':'whole-case deadline exceeded'})
        save(d/'case.json',result);print(json.dumps(result),flush=True)
    return {'PASS':0,'FAIL':1,'INCOMPLETE':3}[result['status']]


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    run=sub.add_parser('run');worker_p=sub.add_parser('_worker')
    for parser in (run,worker_p):
        for key in ('root','out','tag'):parser.add_argument('--'+key,required=True)
        parser.add_argument('--writers',type=int,default=16);parser.add_argument('--blocks',type=int,default=16)
    run.add_argument('--case',choices=['release','deadline'],required=True)
    for key in ('tree','source-id','fault-manifest'):run.add_argument('--'+key,required=True)
    run.add_argument('--port',type=int,default=19920);run.add_argument('--case-seconds',type=int,default=1200)
    worker_p.add_argument('--mode',choices=['writes','trigger','verify'],required=True);worker_p.add_argument('--worker-seconds',type=int,default=300)
    a=p.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',a.tag):p.error('tag must be one safe component')
    if not 2<=a.writers<=32 or not 1<=a.blocks<=16:p.error('writers 2..32, blocks 1..16 required')
    if a.action=='_worker':return worker(a)
    if not re.fullmatch('[0-9a-f]{40}',a.source_id):p.error('full lowercase source ID required')
    if not 600<=a.case_seconds<=1800 or not 1024<=a.port<=65533:p.error('case-seconds 600..1800 and private three-port range required')
    for sig in (signal.SIGTERM,signal.SIGHUP,signal.SIGINT):signal.signal(sig,interrupted)
    signal.signal(signal.SIGALRM,alarm)
    return run_case(a)

if __name__=='__main__':sys.exit(main())

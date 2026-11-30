"""Scoped timing overlay for the unchanged persistence 500-file prepare case.

No flush/fsync is inserted. Buffered write and implicit-flush/context-close are
separate Python boundaries. Fixed shared mmap records survive worker os._exit
or existing timeout cancellation without per-operation trace-file syscalls.
"""
import errno
import functools
import hashlib
import json
import mmap
import os
from pathlib import Path
import struct
import sys
import time

MAGIC=b'EFS500V1'; VERSION=1; CAPACITY=16384; HEADER_BYTES=4096
HEADER=struct.Struct('<8sIIQQQQQ'); RECORD=struct.Struct('<QIIIIQQQ')
STAGES={'install':1,'case_body':2,'mkdir_sub':3,'payload':4,'open':5,
        'buffered_write':6,'context_close':7,'ancestry':8,'dir_open':9,
        'dir_fsync':10,'dir_close':11,'result_publish':12,'run_pool':13,
        'spawn':14,'finish_reap':15,'case_verdict':16}
BEGIN=1; END=2; ERROR=3; NOTE=4; NONE_INDEX=0xffffffff

class Trace:
    def __init__(self, root, role, metadata):
        root=Path(root).resolve();root.mkdir(parents=True,exist_ok=True)
        self.pid=os.getpid();self.count=0;self.overflow=False
        self.mono0=time.monotonic_ns();self.epoch0=time.time_ns()
        stem=f'{role}-{self.pid}'
        fd=os.open(str(root/(stem+'.bin')),os.O_RDWR|os.O_CREAT|os.O_EXCL,0o600)
        try:
            os.ftruncate(fd,HEADER_BYTES+CAPACITY*RECORD.size)
            self.mm=mmap.mmap(fd,0,access=mmap.ACCESS_WRITE)
        finally:os.close(fd)
        HEADER.pack_into(self.mm,0,MAGIC,VERSION,CAPACITY,0,self.pid,self.mono0,self.epoch0,0)
        metadata.update(version=VERSION,role=role,pid=self.pid,mono0_ns=self.mono0,
                        epoch0_ns=self.epoch0,record_bytes=RECORD.size,capacity=CAPACITY,
                        stages=STAGES,events={'BEGIN':BEGIN,'END':END,'ERROR':ERROR,'NOTE':NOTE},
                        helper_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        (root/(stem+'.json')).write_text(json.dumps(metadata,indent=2)+'\n')
        self.emit('install',NOTE)
    def emit(self,stage,event,index=NONE_INDEX,aux=0,start=0,end=0):
        if self.count>=CAPACITY:
            if not self.overflow:struct.pack_into('<Q',self.mm,48,1);self.overflow=True
            return
        when=time.monotonic_ns()
        RECORD.pack_into(self.mm,HEADER_BYTES+self.count*RECORD.size,self.count,
                         STAGES[stage],event,index,aux&0xffffffff,when,start,end)
        self.count+=1
        struct.pack_into('<Q',self.mm,16,self.count) # commit last; no fsync per event
    def call(self,stage,index,fn,*args,aux=0,**kwargs):
        self.emit(stage,BEGIN,index,aux)
        start=time.monotonic_ns()
        try:value=fn(*args,**kwargs)
        except BaseException as exc:
            end=time.monotonic_ns();self.emit(stage,ERROR,index,getattr(exc,'errno',0) or 0,start,end)
            raise
        end=time.monotonic_ns();self.emit(stage,END,index,aux,start,end)
        return value


def install(ns):
    root=os.environ.get('EFS_500_TIMING_DIR')
    if not root:return
    args=sys.argv[1:]
    worker=len(args)>=6 and args[0]=='--worker'
    if worker and (args[1]!='many_files_in_one_dir' or args[3]!='prepare'):return
    mount=os.path.abspath(args[4] if worker else args[0])
    target=os.path.abspath(root)
    if os.path.commonpath([mount,target])==mount:raise ValueError('timing evidence must be outside the FUSE mount')
    role='worker' if worker else 'parent'
    trace=Trace(root,role,{'argv':sys.argv,'mount':mount,'scope':'many_files_in_one_dir prepare only',
                          'semantics':'default buffered open/write/context-close; no inserted flush/fsync',
                          'POSIX_TEST_SEC':os.environ.get('POSIX_TEST_SEC'),'EFS_RPC_PROF':os.environ.get('EFS_RPC_PROF')})
    if worker:
        tdir=os.path.abspath(args[2]);file_index=[0];dir_index=[0]
        original_wr=ns['wr'];original_rand=ns['rand_bytes'];original_mkdir=os.makedirs
        class TimedContext:
            def __init__(self,f,index):self.f=f;self.index=index
            def __enter__(self):return self.f.__enter__()
            def __exit__(self,*exc):return trace.call('context_close',self.index,self.f.__exit__,*exc)
        def wr(path,data):
            index=file_index[0];file_index[0]+=1
            f=trace.call('open',index,open,path,'wb',aux=len(data))
            with TimedContext(f,index) as output:
                trace.call('buffered_write',index,output.write,data,aux=len(data))
        def rand_bytes(tag,n):
            if isinstance(tag,str) and tag.startswith('many:'):
                return trace.call('payload',int(tag.split(':',1)[1]),original_rand,tag,n,aux=n)
            return original_rand(tag,n)
        def makedirs(path,*a,**kw):
            if os.fspath(path)==os.path.join(tdir,'many'):
                return trace.call('mkdir_sub',NONE_INDEX,original_mkdir,path,*a,**kw)
            return original_mkdir(path,*a,**kw)
        def fsync_dir(path):
            index=dir_index[0];dir_index[0]+=1
            fd=trace.call('dir_open',index,os.open,path,os.O_RDONLY)
            try:trace.call('dir_fsync',index,os.fsync,fd)
            finally:trace.call('dir_close',index,os.close,fd)
        ns['wr']=wr;ns['rand_bytes']=rand_bytes;os.makedirs=makedirs;ns['_fsync_dir']=fsync_dir
        original_ancestry=ns['_fsync_ancestry'];original_status=ns['_write_status']
        ns['_fsync_ancestry']=lambda *a,**kw:trace.call('ancestry',NONE_INDEX,original_ancestry,*a,**kw)
        ns['_write_status']=lambda *a,**kw:trace.call('result_publish',NONE_INDEX,original_status,*a,**kw)
        wrapped=[]
        for name,fn in ns['TESTS']:
            if name=='many_files_in_one_dir':
                @functools.wraps(fn)
                def timed_case(*a,_fn=fn,**kw):return trace.call('case_body',NONE_INDEX,_fn,*a,**kw)
                wrapped.append((name,timed_case))
            else:wrapped.append((name,fn))
        ns['TESTS'][:]=wrapped
    else:
        # Wrap callbacks only; the existing runner retains its60s timer,
        # process-group cancellation, wait/reap and original verdict logic.
        original_pool=ns['_run_pool'];suite=sys.modules['posix_suite'];original_finish=suite._finish_worker
        def finish(proc,result,kill_group):
            return trace.call('finish_reap',NONE_INDEX,original_finish,proc,result,kill_group,aux=proc.pid)
        suite._finish_worker=finish
        def run_pool(items,jobs,spawn,on_done,**kw):
            test_ids={name:i for i,(name,*_) in enumerate(items)}
            def timed_spawn(name,payload):
                index=test_ids[name];trace.emit('spawn',BEGIN,index)
                start=time.monotonic_ns();proc,result=spawn(name,payload);end=time.monotonic_ns()
                trace.emit('spawn',END,index,proc.pid,start,end)
                return proc,result
            def timed_done(name,status,detail):
                trace.emit('case_verdict',NOTE,test_ids[name],{'PASS':1,'FAIL':2,'NOTRUN':3}.get(status,0))
                return on_done(name,status,detail)
            return trace.call('run_pool',NONE_INDEX,original_pool,items,jobs,timed_spawn,timed_done,**kw)
        ns['_run_pool']=run_pool

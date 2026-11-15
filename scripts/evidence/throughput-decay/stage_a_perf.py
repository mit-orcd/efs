"""Task-only Linux/x86-64 perf rings. Fixed TIDs, cpu=-1, inherit=0.
No sched_switch tracepoint, global/UID/device target, user stack or BPF.
Loss is read from every event FD using PERF_FORMAT_LOST after disable.
"""
import ctypes
import fcntl
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import struct
import time

IDENTIFIER=1<<16;IP=1;TID=2;TIME=4;CALLCHAIN=32;ID=64;CPU=128;PERIOD=256;RAW=1024
BASE=IDENTIFIER|IP|TID|TIME|CALLCHAIN|ID|CPU|PERIOD
READ_FORMAT=1|2|4|16
WB_FIELDS={'common_type','common_flags','common_preempt_count','common_pid','bdi','limit','setpoint','dirty','bdi_setpoint','bdi_dirty','dirty_ratelimit','task_ratelimit','dirtied','dirtied_pause','paused','pause','period','think','cgroup_ino'}


class ScopeError(RuntimeError):pass


def identity(pid,tid):
    p=Path(f'/proc/{pid}/task/{tid}')
    st=p.stat();status={l.split(':',1)[0]:l.split(':',1)[1].strip() for l in (p/'status').read_text().splitlines() if ':' in l}
    return dict(tid=tid,starttime=int((p/'stat').read_text().rsplit(')',1)[1].split()[19]),
                uid=st.st_uid,tgid=int(status['Tgid']))


def attest(ready,pid,nonce,target):
    target=Path(target).resolve()
    if ready['pid']!=pid or ready['uid']!=os.getuid() or ready['nonce']!=nonce:
        raise ScopeError('PID/UID/nonce mismatch')
    if ready['target']!=str(target) or ready['target_sha256']!=hashlib.sha256(target.read_bytes()).hexdigest():
        raise ScopeError('target source identity mismatch')
    if ready['executable']!=os.readlink(f'/proc/{pid}/exe'):
        raise ScopeError('executable changed')
    expected={r['tid'] for r in ready['tasks']}
    actual={int(p.name) for p in Path(f'/proc/{pid}/task').iterdir()}
    if expected!=actual or len(expected)!=13:
        raise ScopeError(f'thread set changed: expected {expected}, actual {actual}')
    for r in ready['tasks']:
        now=identity(pid,r['tid'])
        if now['uid']!=os.getuid() or now['tgid']!=pid or now['starttime']!=r['starttime']:
            raise ScopeError('thread ownership/starttime changed')
    cmd=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
    if str(target).encode() not in cmd or nonce.encode() not in cmd:
        raise ScopeError('target command line mismatch')
    return sorted(expected)


def wb_format():
    import re
    base=Path('/sys/kernel/tracing/events/writeback/balance_dirty_pages')
    text=(base/'format').read_text();fields={}
    for line in text.splitlines():
        m=re.search(r'field:(.+);\s*offset:(\d+);\s*size:(\d+);\s*signed:(\d+);',line)
        if m:
            name=m[1].split()[-1].split('[')[0]
            fields[name]=dict(offset=int(m[2]),size=int(m[3]),signed=bool(int(m[4])))
    if set(fields)!=WB_FIELDS or fields['common_pid']!={'offset':4,'size':4,'signed':True}:
        raise ScopeError('unreviewed writeback payload layout')
    return dict(config=int((base/'id').read_text()),text=text,fields=fields)


def attr_bytes(kind,config):
    b=bytearray(128)
    flags=1|(1<<4)|(1<<6)|(1<<18)|(1<<20)|(1<<22)|(1<<25)
    if kind=='context':flags|=1<<26
    stype=BASE|(RAW if kind=='writeback' else 0)
    struct.pack_into('<IIQQQQQ',b,0,1 if kind=='context' else 2,128,config,1,stype,READ_FORMAT,flags)
    struct.pack_into('<I',b,48,64)
    struct.pack_into('<i',b,92,1) # CLOCK_MONOTONIC
    struct.pack_into('<H',b,108,64)
    assert not(flags&(1<<1)) and not(flags&(1<<27))
    return bytes(b),stype,flags


def sample_tail(body,stype):
    # TID,TIME,ID,CPU,IDENTIFIER; IP/CALLCHAIN/PERIOD are not in sample_id.
    if len(body)<40:raise ScopeError('short sample_id trailer')
    pid,tid,ts,eid,cpu,res,identifier=struct.unpack_from('<IIQQIIQ',body,len(body)-40)
    if eid!=identifier:raise ScopeError('trailer event IDs differ')
    return dict(pid=pid,tid=tid,time_ns=ts,event_id=eid,cpu=cpu)


def decode_record(record,events,expected_tid,pid,wb):
    if len(record)<8:raise ScopeError('short record')
    typ,misc,size=struct.unpack_from('<IHH',record)
    if size!=len(record):raise ScopeError('record size mismatch')
    body=record[8:]
    if typ==15:raise ScopeError('CPU-wide switch record forbidden')
    if typ==9:
        eid=struct.unpack_from('<Q',body)[0]
        if eid not in events:raise ScopeError('unknown sample event')
        e=events[eid];stype=e['sample_type'];off=8
        ip=struct.unpack_from('<Q',body,off)[0];off+=8
        spid,tid=struct.unpack_from('<II',body,off);off+=8
        ts,sid=struct.unpack_from('<QQ',body,off);off+=16
        cpu,_=struct.unpack_from('<II',body,off);off+=8
        period=struct.unpack_from('<Q',body,off)[0];off+=8
        n=struct.unpack_from('<Q',body,off)[0];off+=8
        if n>66 or off+n*8>len(body):raise ScopeError('bad callchain length')
        ips=list(struct.unpack_from('<'+'Q'*n,body,off));off+=n*8
        if spid!=pid or tid!=expected_tid or e['tid']!=tid or sid!=eid:
            raise ScopeError('sample outside fixed task lineage')
        if 0xfffffffffffffe00 in ips:raise ScopeError('user callchain forbidden')
        result=dict(event='sample',kind=e['kind'],pid=spid,tid=tid,time_ns=ts,event_id=eid,
                    ip=ip,kernel_ips=ips,period=period,cpu=cpu)
        if stype&RAW:
            rawsize=struct.unpack_from('<I',body,off)[0];off+=4
            raw=body[off:off+rawsize]
            if len(raw)!=rawsize:raise ScopeError('short raw payload')
            vals={}
            for name,f in wb['fields'].items():
                value=raw[f['offset']:f['offset']+f['size']]
                if len(value)!=f['size']:raise ScopeError('short writeback field')
                vals[name]=value.split(b'\0')[0].decode() if name=='bdi' else int.from_bytes(value,'little',signed=f['signed'])
            if vals['common_pid']!=tid or vals['common_type']!=wb['config']:
                raise ScopeError('raw payload ownership/type mismatch')
            result['writeback']=vals
        return result
    if typ in (2,5,6,13,14):
        tail=sample_tail(body,BASE)
        if tail['pid']!=pid or tail['tid']!=expected_tid or tail['event_id'] not in events or events[tail['event_id']]['tid']!=expected_tid:
            raise ScopeError('non-sample outside fixed lineage')
        if typ==14:
            if len(body)!=40:raise ScopeError('unexpected switch payload')
            return dict(event='switch',out=bool(misc&(1<<13)),preempt=bool(misc&(1<<14)),**tail)
        if typ==2:return dict(event='lost',count=struct.unpack_from('<Q',body,8)[0],**tail)
        if typ==13:return dict(event='lost',count=struct.unpack_from('<Q',body)[0],**tail)
        return dict(event='throttle' if typ==5 else 'unthrottle',**tail)
    raise ScopeError(f'unrequested record type {typ}')


class Capture:
    def __init__(self,ready,pid,nonce,target,out):
        if platform.machine()!='x86_64' or platform.system()!='Linux':
            raise ScopeError('perf ring memory ordering reviewed only for Linux/x86-64')
        self.ready,self.pid,self.nonce,self.target=ready,pid,nonce,target
        self.out=Path(out);self.out.mkdir(exist_ok=False)
        self.wb=wb_format();self.events={};self.rings=[];self.fds=[];self.closed=False
        self.counts={};self.bytes=0;self.cap=128*1024*1024
        self.libc=ctypes.CDLL(None,use_errno=True);self.libc.syscall.restype=ctypes.c_long
        tids=attest(ready,pid,nonce,target)
        try:
            for tid in tids:
                leader=None
                for kind,config in [('context',3),('writeback',self.wb['config'])]:
                    ab,stype,flags=attr_bytes(kind,config);buf=ctypes.create_string_buffer(ab)
                    fd=self.libc.syscall(ctypes.c_long(298),ctypes.byref(buf),ctypes.c_int(tid),ctypes.c_int(-1),ctypes.c_int(-1),ctypes.c_ulong(8))
                    if fd<0:raise OSError(ctypes.get_errno(),f'perf_event_open {kind} tid {tid}')
                    self.fds.append(fd)
                    raw=os.read(fd,40)
                    if len(raw)!=40:raise ScopeError('PERF_FORMAT_LOST read unsupported')
                    value,enabled,running,eid,lost=struct.unpack('<QQQQQ',raw)
                    if lost:raise ScopeError('new disabled event already lost samples')
                    self.events[eid]=dict(kind=kind,tid=tid,fd=fd,sample_type=stype,flags=flags,
                        attr_hex=ab.hex(),syscall_pid=tid,syscall_cpu=-1,syscall_group_fd=-1)
                    if leader is None:
                        leader=fd
                        mm=mmap.mmap(fd,65*mmap.PAGESIZE,flags=mmap.MAP_SHARED,prot=mmap.PROT_READ|mmap.PROT_WRITE)
                        offset=ctypes.c_uint64.from_buffer(mm,1040).value
                        length=ctypes.c_uint64.from_buffer(mm,1048).value
                        if offset!=mmap.PAGESIZE or length!=64*mmap.PAGESIZE:raise ScopeError('unexpected ring geometry')
                        self.rings.append(dict(tid=tid,fd=fd,mm=mm,offset=offset,length=length,tail=0))
                    else:
                        fcntl.ioctl(fd,0x2405,leader) # SET_OUTPUT, same TID only
            attest(ready,pid,nonce,target) # all FDs are disabled until this check
            self.file=(self.out/'records.bin').open('xb',buffering=1024*1024)
            for fd in self.fds:fcntl.ioctl(fd,0x2400,0)
            self.begin=time.monotonic()
        except BaseException:
            self.close_on_error();raise
    def drain(self):
        for index,r in enumerate(self.rings):
            mm=r['mm'];head=ctypes.c_uint64.from_buffer(mm,1024).value;tail=r['tail'];length=r['length'];base=r['offset']
            if head-tail>length:raise ScopeError('ring overrun')
            def readat(pos,n):
                off=pos%length;first=min(n,length-off)
                return mm[base+off:base+off+first]+(mm[base:base+n-first] if n>first else b'')
            while tail<head:
                if head-tail<8:raise ScopeError('incomplete ring header')
                header=readat(tail,8);typ,misc,n=struct.unpack('<IHH',header)
                if n<8 or n>length or n>head-tail:raise ScopeError('invalid/uncommitted ring record')
                record=readat(tail,n)
                row=decode_record(record,self.events,r['tid'],self.pid,self.wb)
                key=row['event']+':'+row.get('kind','')
                self.counts[key]=self.counts.get(key,0)+1
                self.bytes+=n+8
                if self.bytes>self.cap:raise ScopeError('128 MiB capture cap reached')
                self.file.write(struct.pack('<II',index,n));self.file.write(record)
                tail+=n
            r['tail']=tail
            ctypes.c_uint64.from_buffer(mm,1032).value=tail
    def finish(self):
        for fd in self.fds:fcntl.ioctl(fd,0x2401,0)
        self.end=time.monotonic();self.drain();self.file.close()
        reads=[]
        for eid,e in self.events.items():
            raw=os.read(e['fd'],40)
            if len(raw)!=40:raise ScopeError('final PERF_FORMAT_LOST read missing')
            value,enabled,running,sid,lost=struct.unpack('<QQQQQ',raw)
            if sid!=eid:raise ScopeError('final read event ID mismatch')
            reads.append(dict(event_id=eid,tid=e['tid'],kind=e['kind'],value=value,enabled_ns=enabled,running_ns=running,lost=lost))
        meta=dict(pid=self.pid,tasks=self.ready['tasks'],begin=self.begin,end=self.end,
                  ring_pages_per_thread=64,total_ring_bytes=len(self.rings)*65*mmap.PAGESIZE,
                  file_cap_bytes=self.cap,bytes=self.bytes,events={str(k):{x:y for x,y in v.items() if x!='fd'} for k,v in self.events.items()},
                  wb=self.wb,counts=self.counts,final_reads=reads,lost_total=sum(r['lost'] for r in reads),
                  scope='fixed task TIDs; cpu=-1; inherit=0; kernel callchains only; no scheduler raw payload')
        (self.out/'capture.json').write_text(json.dumps(meta,indent=2)+'\n')
        self.close_on_error()
        if meta['lost_total']:raise ScopeError('lost events: capture incomplete')
        return meta
    def close_on_error(self):
        if self.closed:return
        for fd in self.fds:
            try:fcntl.ioctl(fd,0x2401,0)
            except OSError:pass
        for r in self.rings:
            try:r['mm'].close()
            except (OSError,BufferError):pass
        for fd in self.fds:
            try:os.close(fd)
            except OSError:pass
        if hasattr(self,'file') and not self.file.closed:self.file.close()
        self.closed=True


def load_records(directory):
    directory=Path(directory);meta=json.loads((directory/'capture.json').read_text())
    events={int(k):v for k,v in meta['events'].items()};rings=sorted({r['tid'] for r in meta['tasks']})
    rows=[]
    with (directory/'records.bin').open('rb') as f:
        while header:=f.read(8):
            if len(header)!=8:raise ScopeError('short frame')
            index,n=struct.unpack('<II',header)
            if index>=len(rings):raise ScopeError('bad ring index')
            record=f.read(n)
            rows.append(decode_record(record,events,rings[index],meta['pid'],meta['wb']))
    return meta,sorted(rows,key=lambda r:r['time_ns'])

#!/usr/bin/env python3
"""Local diagnostic primitives only; no launcher or service lifecycle.
Requires callback end_ns from a future reviewed producer. No product fix.
"""
import concurrent.futures, fcntl, json, os, threading, time

def classify_unlock_failure(workload_rows, records):
 """Fail closed: signature qualification is separate from workload success.

 Correlate the same-host monotonic syscall interval with one callback, then
 require the acquisition and unlock to name the same inode and OFD owner.
 Any loss, malformed pairing or ambiguous match invalidates qualification.
 """
 result={'natural_failure_reproduced':False,'matching_unlock_ids':[]}
 try:
  def integer(value):
   return type(value) is int
  if not isinstance(workload_rows,list) or not isinstance(records,list):raise ValueError('invalid containers')
  if len(workload_rows)>128 or len(records)>2048:raise ValueError('capture bound')
  paired={}
  for record in records:
   if type(record['schema']) is not int or record['schema']!=1 or record['kind'] not in ('begin','end'):
    raise ValueError('invalid trace schema')
   for key in ('id','phase','ino','owner','begin_ns'):
    if not integer(record[key]) or record[key]<0:raise ValueError('invalid trace identity')
   if not record['id'] or not record['begin_ns'] or not record['ino'] or record['phase'] not in (1,2,3):raise ValueError('invalid trace identity')
   pair=paired.setdefault(record['id'],{})
   if record['kind'] in pair:raise ValueError('duplicate trace record')
   if record['kind']=='end' and 'begin' not in pair:raise ValueError('completion before begin record')
   pair[record['kind']]=record
  ends=[]
  for pair in paired.values():
   if set(pair)!={'begin','end'}:raise ValueError('missing trace record')
   start,end=pair['begin'],pair['end']
   if any(start[k]!=end[k] for k in ('id','phase','ino','owner','begin_ns')):
    raise ValueError('mismatched trace pair')
   if any(type(end[k]) is not int or end[k]!=0 for k in ('overflow','dropped_before')):raise ValueError('trace loss')
   if not integer(end['rc']) or not integer(end['flags']):raise ValueError('invalid trace result')
   for key in ('sent_mask','flock_sent_mask'):
    if not integer(end[key]) or not 0<=end[key]<2**64:raise ValueError('invalid send metadata')
   if not isinstance(end['events'],list) or len(end['events'])>24:raise ValueError('invalid trace events')
   if any(not isinstance(e,list) or len(e)!=5 or not all(integer(v) for v in e) for e in end['events']):
    raise ValueError('invalid trace events')
   if end['phase']==2 and end['rc'] in (-13,-18) and not end['events']:
    raise ValueError('missing refusal metadata')
   if not integer(end['end_ns']) or end['end_ns']<end['begin_ns']:raise ValueError('invalid callback completion')
   ends.append(end)
  used=set();matches=[]
  for row in workload_rows:
   if type(row['ino']) is not int or row['ino']<=0:raise ValueError('invalid workload inode')
   mapped={}
   for event in row['events']:
    phase={'acquire':1,'explicit-unlock':2}.get(event['phase'])
    if phase is None:continue
    if phase in mapped:raise ValueError('duplicate workload phase')
    lo,hi=event['at_ns'],event['done_ns']
    if not integer(lo) or not integer(hi) or not 0<lo<=hi:raise ValueError('missing syscall interval')
    candidates=[r for r in ends if r['phase']==phase and r['ino']==row['ino'] and lo<=r['begin_ns']<=r['end_ns']<=hi]
    if len(candidates)!=1 or candidates[0]['id'] in used:raise ValueError('missing or ambiguous callback')
    callback=candidates[0];used.add(callback['id']);mapped[phase]=(event,callback)
   if 1 in mapped and 2 in mapped:
    acquire,acq_trace=mapped[1];unlock,un_trace=mapped[2]
    if (type(acquire.get('rc')) is int and acquire.get('rc')==0 and 'errno' not in acquire and acq_trace['rc']==0
        and type(unlock.get('errno')) is int and unlock.get('errno')==11 and 'rc' not in unlock
        and un_trace['rc'] in (-13,-18) and un_trace['flags']==fcntl.LOCK_UN
        and acq_trace['flags']==fcntl.LOCK_EX|fcntl.LOCK_NB
        and acq_trace['owner']>0 and acq_trace['owner']==un_trace['owner']
        and acquire['done_ns']<=unlock['at_ns']):
     matches.append(un_trace['id'])
  if {r['id'] for r in ends if r['phase'] in (1,2)}!=used:
   raise ValueError('unmatched callback')
  result.update(natural_failure_reproduced=bool(matches),matching_unlock_ids=matches,
                classification='matched_unlock_eagain' if matches else 'signature_not_observed')
 except Exception as error:
  result.update(classification='unqualified_trace',reason=str(error))
 return result


def workload(mount,out):
 rows=[];mu=threading.Lock()
 def one(i):
  p=mount/('attributes-%02d'%i)
  with p.open('wb') as f:f.write(bytes([i])*262144);f.flush();os.fsync(f.fileno())
  for n in range(8):
   fd=None;ino=None;phase='open';events=[];t=time.monotonic_ns()
   try:
    fd=os.open(p,os.O_RDWR);ino=os.fstat(fd).st_ino
    phase='acquire';t=time.monotonic_ns();fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);events.append(dict(phase=phase,at_ns=t,done_ns=time.monotonic_ns(),rc=0))
    phase='attributes';t=time.monotonic_ns();os.fchmod(fd,0o600);os.fstat(fd)
    phase='explicit-unlock';t=time.monotonic_ns();fcntl.flock(fd,fcntl.LOCK_UN);events.append(dict(phase=phase,at_ns=t,done_ns=time.monotonic_ns(),rc=0))
   except OSError as e:events.append(dict(phase=phase,at_ns=t,done_ns=time.monotonic_ns(),errno=e.errno))
   finally:
    if fd is not None:
     try:os.close(fd);events.append(dict(phase='close',at_ns=time.monotonic_ns(),rc=0))
     except OSError as e:events.append(dict(phase='close',at_ns=time.monotonic_ns(),errno=e.errno))
   with mu:rows.append(dict(worker=i,trial=n,ino=ino if fd is not None else None,events=events))
 with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:list(pool.map(one,range(16)))
 (out/'workload.json').write_text(json.dumps(rows,indent=2)+'\n')
 # Every primary and close error remains a failure, even if a later call works.
 return int(any('errno' in event for r in rows for event in r['events']))


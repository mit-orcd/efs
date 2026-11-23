#!/usr/bin/env python3
"""Diagnostic 80-append syscall timing; 60s bound is not the POSIX gate.
Keeps only aggregate timing, removes its one-file fixture on success/failure.
"""
import json,os,signal,statistics,sys,tempfile,time
from pathlib import Path
mount=Path(sys.argv[1]);d=Path(tempfile.mkdtemp(prefix='mtime-timing-',dir=mount));p=d/'f'
samples={k:[] for k in ('open','write','buffer_flush','close','stat')}
def timed(k,fn):
 t=time.monotonic()
 try:return fn()
 finally:samples[k].append((time.monotonic()-t)*1000)
def expired(*args):raise TimeoutError('diagnostic60s')
signal.signal(signal.SIGALRM,expired);signal.alarm(60)
result={'purpose':'split Python buffer flush from close; diagnostic60s, not original15s gate','iterations':0};f=None;t=time.monotonic()
try:
 with open(p,'wb') as initial:initial.write(b'x')
 first=os.stat(p);result['inode']=first.st_ino;last=first.st_mtime_ns
 for i in range(80):
  f=timed('open',lambda:open(p,'ab'))
  timed('write',lambda:f.write(b'y'))
  timed('buffer_flush',f.flush)
  timed('close',f.close);f=None
  now=timed('stat',lambda:os.stat(p).st_mtime_ns)
  assert now>=last,'mtime backwards'
  last=now;result['iterations']+=1
 result['completed']=True
except Exception as e:result.update(completed=False,error=type(e).__name__,detail=str(e)[:150])
finally:
 signal.alarm(0)
 if f:f.close()
 try:p.unlink(missing_ok=True);d.rmdir();result['cleaned']=True
 except Exception as e:result['cleanup_error']=str(e)[:150]
 result['seconds']=time.monotonic()-t
 result['timings_ms']={k:{'count':len(v),'total':round(sum(v),3),'median':round(statistics.median(v),3) if v else 0,'max':round(max(v),3) if v else 0} for k,v in samples.items()}
 print(json.dumps(result,sort_keys=True))

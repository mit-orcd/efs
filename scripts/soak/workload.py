#!/usr/bin/env python3
"""Bounded deleting/reusing workload. Fixed namespaces; deletes every transaction; no cluster reset.
Repro: workload.py op MOUNT PEER PREFIX SLOT SEED PROFILE
Run: workload.py run MOUNT PEER PREFIX OUTPUT START_EPOCH DURATION_OR_continuous
"""
import os,sys,time,json,hashlib,subprocess,collections,concurrent.futures,fcntl,errno,shutil
from pathlib import Path
from retry_tracker import RetryTracker
PROFILES=('publish','overwrite','namespace','attributes','sparse','unlink_open')
FILES=('a','b','hard','sym')
def clean(d):
    if d.exists():
        for n in FILES:
            try:(d/n).unlink()
            except FileNotFoundError:pass
        d.rmdir()
def operation(m,p,prefix,slot,seed,profile):
    d=Path(m)/prefix/str(slot); q=Path(p)/prefix/str(slot)
    d.parent.mkdir(exist_ok=True)
    clean(d); d.mkdir()
    payload=hashlib.sha256(str(seed).encode()).digest()*8192
    written=0; result=None
    try:
        with open(d/'a','xb',buffering=0) as f:
            view=memoryview(payload)
            while view:
                n=f.write(view)
                assert n is not None and n>0, f'write made no progress: returned {n!r}, requested {len(view)}'
                written+=n; view=view[n:]
            os.fsync(f.fileno())
        assert (q/'a').read_bytes()==payload,'peer content mismatch'
        if profile=='publish':
            os.rename(d/'a',d/'b')
            fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
            assert (q/'b').read_bytes()==payload,'published content mismatch'
        elif profile=='overwrite':
            with open(d/'a','r+b',buffering=0) as f:
                n=os.pwrite(f.fileno(),b'updated',4096)
                assert n==7, f'overwrite pwrite returned {n!r}, requested 7 at offset 4096'
                f.truncate(16384); os.fdatasync(f.fileno())
            expected=payload[:4096]+b'updated'+payload[4103:16384]
            assert (q/'a').read_bytes()==expected,'truncate/overwrite mismatch'
        elif profile=='namespace':
            os.link(d/'a',d/'hard')
            os.symlink('hard',d/'sym')
            (d/'a').unlink()
            assert (q/'sym').read_bytes()==payload,'link content mismatch'
            assert os.readlink(q/'sym')=='hard','symlink target mismatch'
            assert set(os.listdir(q))=={'hard','sym'},'directory listing mismatch'
        elif profile=='attributes':
            os.chmod(d/'a',0o640); os.setxattr(d/'a','user.soak',b'bounded')
            assert os.getxattr(q/'a','user.soak')==b'bounded'
            assert (q/'a').stat().st_mode&0o777==0o640
            os.removexattr(d/'a','user.soak')
            with open(d/'a','r+b') as f:
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
                fcntl.flock(f,fcntl.LOCK_UN)
                fcntl.lockf(f,fcntl.LOCK_EX|fcntl.LOCK_NB,32)
                fcntl.lockf(f,fcntl.LOCK_UN,32)
        elif profile=='sparse':
            with open(d/'a','r+b',buffering=0) as f:
                f.truncate(0)
                n=os.pwrite(f.fileno(),b'end',1048576)
                assert n==3, f'sparse pwrite returned {n!r}, requested 3 at offset 1048576'
                os.fsync(f.fileno())
            with open(q/'a','rb',buffering=0) as f:
                assert f.read(4096)==bytes(4096),'hole not zero'; f.seek(1048576); assert f.read()==b'end','sparse tail mismatch'
        elif profile=='unlink_open':
            with open(d/'a','r+b',buffering=0) as f:
                (d/'a').unlink(); assert f.read()==payload,'unlinked descriptor content mismatch'
                f.seek(0)
                n=f.write(b'last')
                assert n==4, f'unlink-open write returned {n!r}, requested 4'
                os.fsync(f.fileno())
        result={'ok':True,'written':written,'deleted':True}
    except Exception as e:
        result={'ok':False,'error':type(e).__name__,'errno':getattr(e,'errno',None),'message':str(e)[:250],'written':written}
        # Error-only observer; workload operations and original result unchanged.
        try:
            import traceback
            frames=traceback.extract_tb(e.__traceback__)
            event={'time':time.time(),'seed':seed,'slot':slot,'profile':profile,
                   'error':type(e).__name__,'errno':getattr(e,'errno',None),
                   'line':frames[-1].lineno,'statement':frames[-1].line,
                   'written':written}
            eroot=Path(__file__).parent
            with open(eroot/'failure-detail.lock','a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                ep=eroot/'failure-detail.json'
                try: history=json.loads(ep.read_text())
                except FileNotFoundError: history={'total':0,'events':[]}
                history['total']+=1;history['events']=(history['events']+[event])[-64:]
                tmp=ep.with_suffix('.tmp');tmp.write_text(json.dumps(history));os.replace(tmp,ep)
        except Exception: pass
    finally:
        try:clean(d)
        except Exception as e:
            if result is None:result={}
            result.update(ok=False,cleanup_error=type(e).__name__,cleanup_errno=getattr(e,'errno',None))
    return result

def atomic(path,obj):
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(obj,sort_keys=True)); os.replace(tmp,path)
def run(m,p,prefix,out,start,duration):
    out=Path(out); out.mkdir(exist_ok=False)
    stop=None if duration is None else start+duration; drain=out.parent/'drain.request'; stats=collections.Counter(); profiles={x:collections.Counter() for x in PROFILES}; issues={}; lat={x:[0]*25 for x in PROFILES}
    state={'start':start,'end':stop,'prefix':prefix,'profiles':profiles,'issues':issues,'stats':stats,'latency_ms_log2':lat,'simulated_sessions':100,'workers':4}
    def job(w,seq,replay=False):
        slot=w*25+seq%25; profile=PROFILES[seq%len(PROFILES)]; seed=seq*4+w
        cmd=[sys.executable,__file__,'op',m,p,prefix,str(slot),str(seed),profile]
        before=time.monotonic()
        try:
            r=subprocess.run(cmd,capture_output=True,text=True,timeout=45)
            result=json.loads(r.stdout) if r.returncode==0 else {'ok':False,'error':'child_exit','message':r.stderr[-250:]}
        except subprocess.TimeoutExpired:result={'ok':False,'error':'timeout'}
        except Exception as e:result={'ok':False,'error':type(e).__name__,'message':str(e)[:250]}
        return profile,seed,slot,result,time.monotonic()-before
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        seq=[0]*4; active={}; next_at=[start]*4; retries=RetryTracker()
        while True:
            now=time.time()
            draining=drain.exists() or (stop is not None and now>=stop)
            if draining and not active:break
            try:
                lease=json.loads((out.parent/'lease.json').read_text()); healthy=lease['valid_until']>now and lease['allow_write']
            except Exception:healthy=False
            free=shutil.disk_usage(out).free
            healthy=healthy and free>4*1024**3
            for w in range(4):
                if w not in active and not draining and healthy and now>=next_at[w]:
                    active[w]=pool.submit(job,w,seq[w]);seq[w]+=1
            for w,f in list(active.items()):
                if not f.done():continue
                profile,seed,slot,r,elapsed=f.result(); del active[w]; next_at[w]=now+2
                stats['transactions']+=1;
                profiles[profile]['attempts']+=1
                bucket=min(24,max(0,int((elapsed*1000+1)).bit_length()-1));lat[profile][bucket]+=1
                stats['written_bytes']+=r.get('written',0)
                if r.get('ok'):
                    exact, same, again = retries.complete(w,seed,slot,profile)
                    if exact: stats['exact_retry_attempts']+=1
                    stats['pass']+=1; profiles[profile]['pass']+=1; stats['cleaned_transactions']+=1
                else:
                    stats['fail']+=1; profiles[profile]['fail']+=1
                    sig=hashlib.sha256(json.dumps([profile,r.get('error'),r.get('errno'),r.get('cleanup_error'),r.get('message') if r.get('error')=='AssertionError' else None],sort_keys=True).encode()).hexdigest()[:16]
                    exact, same, again = retries.complete(w,seed,slot,profile,sig)
                    if exact: stats['exact_retry_attempts']+=1
                    if sig not in issues and len(issues)<64:issues[sig]={'profile':profile,'first':now,'count':0,'seed':seed,'slot':slot,'example':r,'repeated_same_slot':0}
                    if sig in issues:
                        issues[sig]['count']+=1;issues[sig]['last']=now
                        if same:issues[sig]['repeated_same_slot']+=1
                    else:stats['issue_signature_overflow']+=1
                    # One exact seed/slot retry next, counted separately by ordinal.
                    if again:seq[w]-=1
                    next_at[w]=now+10
            state.update(now=now,status='DRAINING' if draining else ('RUNNING' if healthy else 'DRAIN_ONLY'),free_bytes=free)
            atomic(out/'status.json',state)
            time.sleep(1)
    terminal='STOPPED' if duration is None or drain.exists() else 'COMPLETE'
    state.update(now=time.time(),status=terminal+'_WITH_ISSUES' if stats['fail'] else terminal);atomic(out/'status.json',state)
if __name__=='__main__':
    if sys.argv[1]=='op':print(json.dumps(operation(*sys.argv[2:5],int(sys.argv[5]),int(sys.argv[6]),sys.argv[7])))
    else:run(*sys.argv[2:6],float(sys.argv[6]),None if sys.argv[7]=='continuous' else float(sys.argv[7]))

#!/usr/bin/env python3
"""Check identified WAIT queue joins/lifetime using actual host functions.

Deterministic scheduling seams; no real socket, Raft quorum or live claim.
Usage: python3 scripts/evidence/u4/wait_queue_witness.py NEW_RAW_DIRECTORY
Default checks the shared-queue fix, while still observing the missing socket
cancellation contract. EFS_U4_WAIT_HOST_SOURCE selects a baseline or mutant.
"""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,sys
root=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(root/'tests'))
from sanitize_env import cflags,wrap
def fn(source,signature):
 a=source.rindex(signature);b=source.index('{',a);depth=1;i=b+1
 while depth:
  if source[i]=='{':depth+=1
  elif source[i]=='}':depth-=1
  i+=1
 return source[a:i]+'\n'

out=Path(sys.argv[1]).resolve()
if out.exists() or out==root or root in out.parents:raise SystemExit('new raw directory outside repository required')
out.mkdir(parents=True)
host=Path(os.environ.get('EFS_U4_WAIT_HOST_SOURCE',root/'src/server/raft_host.c')).read_text()
a=host.index('struct host_lock_wait {');b=host.index('\n};',a)+3
code=r'''
#include "efs/lock.h"
#include "efs/kv_key.h"
#include "efs/meta_cmd.h"
#include <pthread.h>
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <time.h>
#include <limits.h>
#define HOST_LOCK_LEN 65
#define HOST_LOCK_IDENT_LEN 81
#define HOST_LOCK_WAIT_MS 50
'''+host[a:b]+r'''
struct efs_raft_host {int running;pthread_mutex_t wait_mu;struct host_lock_wait *wait_head,*wait_tail;uint64_t wait_grants;struct efs_kv *kv;};
static void lock_wait_publish_locked(struct efs_raft_host*h){(void)h;} /* the EFS_FAULTS queue-state hook (K120) */
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv=PTHREAD_COND_INITIALIZER;
static pthread_t seen[2];static int nseen,blocked=1,proposals,socket_alive=1,late;
static uint64_t proved_seq,granted_seq;static int prove_grant=1,late_fence,proved_rc;
static int host_is_leader(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return 1;}
static void efs_telemetry_log(int c,const char*f,...){(void)c;(void)f;}
static int host_leader_hint(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return 1;}
static int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;return 0;}
/* Lock state must not be read after the owner's own GRANT proved the request. A CANCEL receipt
 * arrives from another thread, so it may land between the owner's probe and this read. */
int efs_lock_blocked(struct efs_kv*k,const struct efs_lock_req*r,struct efs_lock_owner*by){(void)k;(void)r;(void)by;assert(__atomic_load_n(&granted_seq,__ATOMIC_ACQUIRE)!=r->request.id.seq);return __atomic_load_n(&blocked,__ATOMIC_ACQUIRE);}
static int pack_lock_cmd(uint8_t*c,uint32_t*n,uint8_t kind,const struct efs_lock_req*r){(void)kind;memcpy(c,&r->request.id.seq,8);*n=8;return 0;}

int efs_meta_apply_opid_probe(struct efs_kv*k,uint32_t shard,const struct efs_opid*id,struct efs_opid_reply*out){(void)k;(void)shard;uint64_t seq=__atomic_load_n(&proved_seq,__ATOMIC_ACQUIRE);if(seq&&seq==id->seq){memset(out,0,sizeof(*out));out->seq=seq;out->rc=__atomic_load_n(&proved_rc,__ATOMIC_ACQUIRE);return 1;}return 0;}
int efs_meta_apply_opid_probe_wait(struct efs_kv*k,uint32_t shard,const struct efs_opid*id,struct efs_opid_reply*out){(void)k;(void)shard;uint64_t seq=__atomic_load_n(&proved_seq,__ATOMIC_ACQUIRE);if(seq&&seq==id->seq){memset(out,0,sizeof(*out));out->seq=seq;out->rc=__atomic_load_n(&proved_rc,__ATOMIC_ACQUIRE);return 1;}return 0;}
static int host_propose_wait(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,int*hint){(void)g;(void)n;(void)hint;__atomic_add_fetch(&proposals,1,__ATOMIC_SEQ_CST);if(!__atomic_load_n(&socket_alive,__ATOMIC_ACQUIRE))__atomic_add_fetch(&late,1,__ATOMIC_SEQ_CST);
 if(prove_grant){uint64_t seq;memcpy(&seq,c,8);__atomic_store_n(&granted_seq,seq,__ATOMIC_RELEASE);__atomic_store_n(&proved_seq,seq,__ATOMIC_RELEASE);__atomic_store_n(&blocked,1,__ATOMIC_RELEASE);if(late_fence){pthread_mutex_lock(&h->wait_mu);h->wait_head->fenced=1;pthread_mutex_unlock(&h->wait_mu);}}
 return 0;}

/* Observe both handlers sleeping after enqueue without adding a sleep or
 * changing the production 50-ms liveness interval. */
static void note_wait(void){pthread_t id=pthread_self();pthread_mutex_lock(&gate);int found=0;for(int i=0;i<nseen;i++)if(pthread_equal(seen[i],id))found=1;if(!found){assert(nseen<2);seen[nseen++]=id;pthread_cond_broadcast(&gate_cv);}pthread_mutex_unlock(&gate);}
static int observed_wait(pthread_cond_t*c,pthread_mutex_t*m,const struct timespec*t){note_wait();return pthread_cond_timedwait(c,m,t);}
static int observed_plain_wait(pthread_cond_t*c,pthread_mutex_t*m){note_wait();return pthread_cond_wait(c,m);}
#define pthread_cond_timedwait observed_wait
#define pthread_cond_wait observed_plain_wait
'''+fn(host,'static int lock_wait_is_head_locked(')+fn(host,'static void lock_wait_signal_locked(')+fn(host,'static void lock_wait_unlink_locked(')+(fn(host,'static void lock_wait_put_locked(')+fn(host,'static int lock_wait_finish(') if 'static int lock_wait_finish(' in host else '')+fn(host,'static int host_lock_wait(')+r'''
#undef pthread_cond_timedwait
#undef pthread_cond_wait
static struct efs_raft_host h={.running=1,.wait_mu=PTHREAD_MUTEX_INITIALIZER};
static struct efs_lock_req req={.ino=42,.generation=1,.domain=EFS_LOCK_FLOCK,.type=EFS_LOCK_EX,.end=UINT64_MAX,.owner={.uuid={1},.epoch=1,.kind=EFS_LOCK_OFD,.id=500},.request={.id={.client_uuid={1},.session_epoch=1,.seq=1}}};
static void*run(void*arg){int hint=-1;*(int*)arg=host_lock_wait(&h,1,&req,&hint);return NULL;}
int main(void){pthread_t threads[2];int result[2]={99,99};assert(!pthread_create(&threads[0],NULL,run,&result[0]));assert(!pthread_create(&threads[1],NULL,run,&result[1]));
 pthread_mutex_lock(&gate);while(nseen<2)pthread_cond_wait(&gate_cv,&gate);pthread_mutex_unlock(&gate);
 pthread_mutex_lock(&h.wait_mu);int count=0;for(struct host_lock_wait*w=h.wait_head;w;w=w->next)count++;assert(count==1);
 pthread_mutex_unlock(&h.wait_mu);struct efs_lock_req mismatch=req;mismatch.generation++;assert(host_lock_wait(&h,1,&mismatch,NULL)==EFS_ERR_PROTO);pthread_mutex_lock(&h.wait_mu);
 /* A socket drop is a seam observation only: the handler has no socket
  * or cancellation input. Both original handlers can still propose. */
 __atomic_store_n(&socket_alive,0,__ATOMIC_RELEASE);__atomic_store_n(&blocked,0,__ATOMIC_RELEASE);lock_wait_signal_locked(&h,42);pthread_mutex_unlock(&h.wait_mu);
 for(int i=0;i<2;i++){assert(!pthread_join(threads[i],NULL));assert(!result[i]);}
 assert(proposals==1&&late==1&&!h.wait_head&&!h.wait_tail);
 /* Leader loss completes and wakes every subscriber, with a clean queue. */
 nseen=0;blocked=1;proved_seq=0;req.request.id.seq++;
 for(int i=0;i<2;i++)assert(!pthread_create(&threads[i],NULL,run,&result[i]));
 pthread_mutex_lock(&gate);while(nseen<2)pthread_cond_wait(&gate_cv,&gate);pthread_mutex_unlock(&gate);
 __atomic_store_n(&h.running,0,__ATOMIC_RELEASE);pthread_mutex_lock(&h.wait_mu);lock_wait_signal_locked(&h,42);pthread_mutex_unlock(&h.wait_mu);
 for(int i=0;i<2;i++){assert(!pthread_join(threads[i],NULL));assert(result[i]==EFS_ERR_NOT_PRIMARY);}
 assert(!h.wait_head&&!h.wait_tail&&proposals==1);

 /* An exact committed receipt wins over later lock state and a later fence.
  * The blocked seam asserts if the host reinterprets a stored success. */
 for(int fence=0;fence<2;fence++){
  nseen=0;blocked=1;req.request.id.seq++;h.running=1;prove_grant=1;late_fence=fence;proved_seq=0;
  for(int i=0;i<2;i++)assert(!pthread_create(&threads[i],NULL,run,&result[i]));
  pthread_mutex_lock(&gate);while(nseen<2)pthread_cond_wait(&gate_cv,&gate);pthread_mutex_unlock(&gate);
  __atomic_store_n(&blocked,0,__ATOMIC_RELEASE);pthread_mutex_lock(&h.wait_mu);lock_wait_signal_locked(&h,42);pthread_mutex_unlock(&h.wait_mu);
  for(int i=0;i<2;i++){assert(!pthread_join(threads[i],NULL));assert(!result[i]);}
  assert(!h.wait_head&&!h.wait_tail);
 }

 /* CANCEL can become visible while the shared owner sleeps. Both handlers
  * consume its terminal receipt, without another GRANT proposal. */
 nseen=0;blocked=1;req.request.id.seq++;h.running=1;proved_seq=0;int before=proposals;
 for(int i=0;i<2;i++)assert(!pthread_create(&threads[i],NULL,run,&result[i]));
 pthread_mutex_lock(&gate);while(nseen<2)pthread_cond_wait(&gate_cv,&gate);pthread_mutex_unlock(&gate);
 __atomic_store_n(&proved_rc,EFS_ERR_AGAIN,__ATOMIC_RELEASE);__atomic_store_n(&proved_seq,req.request.id.seq,__ATOMIC_RELEASE);
 pthread_mutex_lock(&h.wait_mu);lock_wait_signal_locked(&h,42);pthread_mutex_unlock(&h.wait_mu);
 for(int i=0;i<2;i++){assert(!pthread_join(threads[i],NULL));assert(result[i]==EFS_ERR_AGAIN);}
 assert(proposals==before&&!h.wait_head&&!h.wait_tail);
 /* A successful proposal RPC with no receipt is still unknown, not OK. */
 nseen=0;blocked=1;req.request.id.seq++;proved_seq=0;proved_rc=0;prove_grant=0;late_fence=0;
 for(int i=0;i<2;i++)assert(!pthread_create(&threads[i],NULL,run,&result[i]));
 pthread_mutex_lock(&gate);while(nseen<2)pthread_cond_wait(&gate_cv,&gate);pthread_mutex_unlock(&gate);
 __atomic_store_n(&blocked,0,__ATOMIC_RELEASE);pthread_mutex_lock(&h.wait_mu);lock_wait_signal_locked(&h,42);pthread_mutex_unlock(&h.wait_mu);
 for(int i=0;i<2;i++){assert(!pthread_join(threads[i],NULL));assert(result[i]==EFS_ERR_BUSY);}
 assert(!h.wait_head&&!h.wait_tail);
 puts("QUEUE PASS: identified duplicate joins one owner; changed body refused; leader loss/cancel wake subscribers; exact terminal proof survives later state/fence; absent proof stays unknown; queues drained/threads joined. Remaining defect: owner still proposes after simulated socket loss. No live-transport proof.");return 0;}
'''
p=out/'queue.c';p.write_text(code);exe=out/'queue'
cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread','-I'+str(root/'include'),str(p),'-o',str(exe)]+cflags()
record={'source_sha256':hashlib.sha256(host.encode()).hexdigest(),'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'harness_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'compile':cmd}
import time;t0=time.monotonic();r=subprocess.run(cmd,capture_output=True,text=True);record['build_exit']=r.returncode;record['compile_s']=round(time.monotonic()-t0,3);(out/'build.log').write_text(r.stdout+r.stderr)
if not r.returncode:
 t0=time.monotonic();r=subprocess.run(wrap()+[str(exe)],capture_output=True,text=True,timeout=5);record['run_s']=round(time.monotonic()-t0,3);record.update(run=wrap()+[str(exe)],run_exit=r.returncode,binary_sha256=hashlib.sha256(exe.read_bytes()).hexdigest());(out/'run.log').write_text(r.stdout+r.stderr);print(r.stdout,end='')
(out/'record.json').write_text(json.dumps(record,indent=2)+'\n')
ok=record.get('build_exit')==0 and record.get('run_exit')==0
if not ok:
 # The caller's directory is usually temporary: the failing step must say why here.
 log=out/('run.log' if record.get('build_exit')==0 else 'build.log')
 print(f"u4 witness FAILED build_exit={record.get('build_exit')} run_exit={record.get('run_exit')}\n{log.read_text()[-4000:]}",file=sys.stderr)
raise SystemExit(0 if ok else 1)

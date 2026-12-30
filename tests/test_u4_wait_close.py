#!/usr/bin/env python3
"""Actual inode-row WAIT ownership and close ordering with controlled RPC/lease seams."""
from pathlib import Path
import os,subprocess,sys,tempfile,json,hashlib
import test_u4_wait_owner as client
root=Path(__file__).resolve().parents[1]
open_path=Path(os.environ.get('EFS_U4_WAIT_OPEN_SOURCE',root/'src/client/efs_fuse/open.c'));source=open_path.read_text();close_path=Path(os.environ.get('EFS_U4_WAIT_CLOSE_SOURCE',root/'src/client/efs_fuse/open.c'));close=close_path.read_text()
def fn(s,name):
 a=s.index(name);return s[a:s.index('\n}',a)+2]+'\n'
def struct(s,name):
 a=s.index('struct '+name+' {');return s[a:s.index('\n};',a)+3]+'\n'
code=client.code[:client.code.index('struct transport{')]+r'''
#include "efs/session.h"
#include "efs/lock.h"
static int notified;void efs_client_opid_notify(void){notified++;}
struct efs_file_handle{efs_ino_t ino;uint64_t flock_owner;int flock_owner_known;};
static struct efs_file_handle description={.ino=42};
'''+struct(source,'efs_open_wait')+struct(source,'efs_open_ref')+r'''
static unsigned allocations;
static void*counted_calloc(size_t n,size_t size){allocations++;return calloc(n,size);}
#define calloc counted_calloc
static pthread_mutex_t g_open_mu=PTHREAD_MUTEX_INITIALIZER,edge=PTHREAD_MUTEX_INITIALIZER;
static struct efs_open_ref *row;
static unsigned g_open_wait_nodes;
struct efs_open_intr{pthread_mutex_t mu;int have,fired;struct efs_client_wait_request snap;};
static __thread struct efs_open_intr*t_intr; /* K228: no signal here: the mounted test's */
int efs_client_wait_interrupt(const struct efs_client_wait_request*r){(void)r;assert(0);return EFS_ERR_INVAL;}
static struct efs_open_ref*open_ref_find(efs_ino_t ino){return row&&row->ino==ino?row:NULL;}
static void open_ref_unlink(struct efs_open_ref*r){assert(row==r);row=NULL;}
static pthread_mutex_t*open_edge_mu(efs_ino_t ino){assert(ino==42);return &edge;}
static int wb_lock_budget(pthread_mutex_t*m){return pthread_mutex_lock(m)?EFS_ERR_IO:EFS_OK;}
static int lease_begins,raw_calls,raw_unlocks;
static int append_abandon_owed(efs_ino_t ino){(void)ino;return 0;} /* K191: test_fuse_lease_retention.py */
int efs_client_lease_begin(struct efs_client_lease_request*r,efs_ino_t ino,uint64_t gen,unsigned flags,uint64_t token){assert(row&&!row->wait_count&&ino==42&&gen==9&&flags==EFS_LEASE_EDGE_CLOSE&&!token);lease_begins++;*r=(struct efs_client_lease_request){.active=1,.flags=flags};return EFS_OK;}
int efs_client_lease_resume(struct efs_client_lease_request*r,int probe){assert(!probe&&row&&!row->wait_count);r->complete=1;return EFS_OK;}
int efs_client_lease_reset(struct efs_client_lease_request*r){assert(r->complete);memset(r,0,sizeof(*r));return EFS_OK;}
int efs_client_rpc_flock(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner){(void)ex;(void)owner;assert(ino==42&&op==EFS_FLOCK_UN);raw_unlocks++;return EFS_OK;}
int efs_client_rpc_flock_ordered(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner,uint64_t a,uint64_t b,const struct efs_lock_order*order,struct efs_msg_inode_reply*out){(void)ex;(void)owner;(void)a;(void)b;(void)order;(void)out;assert(ino==42&&!(op&EFS_FLOCK_WAIT));raw_calls++;return EFS_OK;}
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
void efs_client_append_closed(efs_ino_t i){assert(i==42);}
/* K625: no append of this mount is unstored in these cells, so the last release does not try the give-back. */
static __thread efs_ino_t t_give_back_held __attribute__((unused)), t_give_back_releaser __attribute__((unused));
uint64_t efs_client_append_granted(efs_ino_t i){(void)i;return 0;}
static int give_back_due(efs_ino_t i,int*slot,uint64_t*from){(void)i;(void)slot;(void)from;return 0;}
static void append_unlock(efs_ino_t i){(void)i;abort();}
void efs_client_give_back_unclaim(int slot){(void)slot;abort();}
void efs_open_give_back_try(efs_ino_t i){(void)i;}
void efs_open_give_back_done(void){}
int efs_client_give_back_drop(efs_ino_t i,uint64_t from){(void)i;(void)from;abort();}
static int entered,allow_return,proof,transport_rc=EFS_ERR_NET,calls,phase;static uint64_t identity;
int efs_client_wait_submit_rpc(void*ctx,const struct efs_client_wait_request*r,int cancel,int*known){(void)ctx;
 if(r->op&EFS_FLOCK_UN){raw_unlocks++;*known=1;return EFS_OK;}
 if(!(r->op&EFS_FLOCK_WAIT)){raw_calls++;*known=1;return EFS_OK;}
 pthread_mutex_lock(&gate);calls++;assert(r->ino==42&&r->generation==9);if(cancel)assert(r->q.id.seq==identity);else identity=r->q.id.seq;if(!phase)assert(r->owner==500&&r->start==10&&r->end==20);entered=1;pthread_cond_broadcast(&cv);while(!allow_return)pthread_cond_wait(&cv,&gate);*known=proof;int rc=transport_rc;pthread_mutex_unlock(&gate);return rc;}
'''+''.join(fn(source,n) for n in ('static uint64_t efs_open_retry_order(','static void open_wait_schedule(','static int open_release_owed(','static void open_release_arm(','static void open_wait_remove(','static int open_wait_start(','static int open_wait_barrier(','int efs_open_flock_release_locked(','static int open_flock_unlock_locked(','static int open_flock_release_drain(','static int open_lock_call_locked(','int efs_open_lock_call(','int efs_open_flock_call('))+fn(close,'int efs_close_note(')+fn(close,'static int efs_open_release_pending_run(')+fn(source,'int efs_open_release_pending(')+r'''
static void create_row(void){assert(!row&&!g_open_wait_nodes);row=calloc(1,sizeof(*row));assert(row);row->ino=42;row->n=1;row->leased=1;row->lease_generation=9;row->retry_order=UINT64_MAX;}
static void*foreground(void*arg){*(int*)arg=phase==2?efs_open_flock_call(42,EFS_FLOCK_EX|EFS_FLOCK_WAIT,500,&description):efs_open_lock_call(1,42,EFS_FLOCK_EX|EFS_FLOCK_WAIT|EFS_FLOCK_FCNTL,500,10,20,NULL,NULL);return NULL;}
#define WSLOT(s) g_client.wait_inflight[(s)-EFS_OPID_INFLIGHT]
int main(void){create_row();g_client.export_id=1;pthread_t tid;int result=99;assert(!pthread_create(&tid,NULL,foreground,&result));pthread_mutex_lock(&gate);while(!entered)pthread_cond_wait(&cv,&gate);pthread_mutex_unlock(&gate);
 assert(efs_open_lock_call(1,42,EFS_FLOCK_EX|EFS_FLOCK_FCNTL,500,10,20,NULL,NULL)==EFS_ERR_BUSY&&!raw_calls);
 assert(!efs_open_lock_call(1,42,EFS_FLOCK_EX|EFS_FLOCK_FCNTL,500,30,40,NULL,NULL)&&raw_calls==1);
 pthread_mutex_lock(&edge);int leased=0;assert(efs_close_note(42,&leased)&&leased&&row&&row->wait_count==1);assert(efs_open_release_pending(42)==EFS_ERR_BUSY&&!lease_begins);pthread_mutex_unlock(&edge);
 assert(efs_open_lock_call(1,42,EFS_FLOCK_EX|EFS_FLOCK_FCNTL,501,30,40,NULL,NULL)==EFS_ERR_STALE&&raw_calls==1);
 /* Foreground must publish without reacquiring a stripe after deadline. */
 pthread_mutex_lock(&edge);pthread_mutex_lock(&gate);expired=1;allow_return=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&gate);assert(!pthread_join(tid,NULL)&&result==EFS_ERR_NET);
 assert(row&&row->wait_count==1&&g_open_wait_nodes==1&&!__atomic_load_n(&row->waits->busy,__ATOMIC_ACQUIRE));int slot=row->waits->request.slot;assert(slot>=0&&WSLOT(slot)&&row->waits->request.cancel_requested);
 assert(efs_open_release_pending(42)==EFS_ERR_NET&&row&&row->wait_count==1&&!lease_begins);expired=0;
 proof=1;transport_rc=EFS_ERR_AGAIN;assert(!efs_open_release_pending(42)&&!row&&!g_open_wait_nodes&&lease_begins==1&&!WSLOT(slot)&&!raw_unlocks);pthread_mutex_unlock(&edge);

 /* RELEASE of one description remains owed while another descriptor stays
  * open: cancellation can discover that GRANT won, requiring explicit UN. */
 create_row();row->n=2;phase=2;entered=0;allow_return=0;proof=0;transport_rc=EFS_ERR_NET;
 description=(struct efs_file_handle){.ino=42};int old_unlocks=raw_unlocks;assert(!pthread_create(&tid,NULL,foreground,&result));pthread_mutex_lock(&gate);while(!entered)pthread_cond_wait(&cv,&gate);pthread_mutex_unlock(&gate);
 assert(description.flock_owner_known&&description.flock_owner==500);assert(efs_open_flock_call(42,EFS_FLOCK_SH|EFS_FLOCK_WAIT,501,&description)==EFS_ERR_STALE);pthread_mutex_lock(&edge);assert(efs_open_flock_release_locked(42,description.flock_owner)==EFS_ERR_BUSY);description=(struct efs_file_handle){0};assert(!efs_close_note(42,&leased)&&row->n==1);pthread_mutex_unlock(&edge);
 pthread_mutex_lock(&gate);expired=1;allow_return=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&gate);assert(!pthread_join(tid,NULL)&&result==EFS_ERR_NET);expired=0;proof=1;transport_rc=EFS_OK;
 pthread_mutex_lock(&edge);assert(!efs_open_release_pending(42)&&row&&row->n==1&&!row->wait_count);assert(raw_unlocks==old_unlocks+1);assert(efs_close_note(42,&leased));assert(!efs_open_release_pending(42)&&!row);pthread_mutex_unlock(&edge);
 /* Known grant is not compensated: only an explicit release sends UN. */
 phase=1;create_row();int prior_unlocks=raw_unlocks;proof=1;transport_rc=EFS_OK;{int n0=notified;assert(!efs_open_lock_call(1,42,EFS_FLOCK_WAIT|EFS_FLOCK_EX,500,0,UINT64_MAX,NULL,NULL));assert(notified>n0);} /* the ledger's busy flag clearing wakes a BUSY retry */assert(row->wait_count==1&&raw_unlocks==prior_unlocks);pthread_mutex_lock(&edge);assert(!efs_open_flock_release_locked(42,500)&&raw_unlocks==prior_unlocks+1&&!row->wait_count);assert(efs_close_note(42,&leased));assert(!efs_open_release_pending(42)&&!row);pthread_mutex_unlock(&edge);
 /* Retired ACK slots must not permit unbounded completed row nodes. */
 create_row();for(unsigned i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(!efs_open_lock_call(1,42,EFS_FLOCK_WAIT|EFS_FLOCK_EX|EFS_FLOCK_FCNTL,1000+i,0,1,NULL,NULL));assert(g_open_wait_nodes==EFS_OPID_REPLY_CACHE);int before=calls;assert(efs_open_lock_call(1,42,EFS_FLOCK_WAIT|EFS_FLOCK_EX|EFS_FLOCK_FCNTL,2000,0,1,NULL,NULL)==EFS_ERR_BUSY&&calls==before);
 pthread_mutex_lock(&edge);assert(!efs_open_release_pending(42)&&row&&!row->wait_count&&!g_open_wait_nodes);assert(efs_close_note(42,&leased));assert(!efs_open_release_pending(42)&&!row);pthread_mutex_unlock(&edge);

 /* K520: with every place taken by waiting requests, LOCK_UN and the release at close still go out. */
 create_row();for(unsigned i=0;i<2;i++){assert(!efs_open_lock_call(1,42,EFS_FLOCK_EX|EFS_FLOCK_NB,500+i,0,UINT64_MAX,NULL,NULL));pthread_mutex_lock(&edge);assert(!efs_open_release_pending(42));pthread_mutex_unlock(&edge);}
 for(unsigned i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(!efs_open_lock_call(1,42,EFS_FLOCK_WAIT|EFS_FLOCK_EX|EFS_FLOCK_FCNTL,1000+i,0,1,NULL,NULL));
 assert(g_open_wait_nodes==EFS_OPID_REPLY_CACHE);int sent=raw_unlocks;
 assert(!efs_open_lock_call(1,42,EFS_FLOCK_UN,999,0,UINT64_MAX,NULL,NULL)&&raw_unlocks==sent&&g_open_wait_nodes==EFS_OPID_REPLY_CACHE); /* nothing held: nothing sent */
 assert(!efs_open_lock_call(1,42,EFS_FLOCK_UN,500,0,UINT64_MAX,NULL,NULL)&&raw_unlocks==sent+1);
 pthread_mutex_lock(&edge);assert(!efs_open_flock_release_locked(42,501)&&raw_unlocks==sent+2);
 assert(row->wait_count==EFS_OPID_REPLY_CACHE&&g_open_wait_nodes==EFS_OPID_REPLY_CACHE);
 assert(!efs_open_release_pending(42)&&!row->wait_count&&!g_open_wait_nodes);assert(efs_close_note(42,&leased));assert(!efs_open_release_pending(42)&&!row);pthread_mutex_unlock(&edge);

 /* Idle FLOCK ownership ledgers consume no ACK positions and preserve the
  * existing 32-owner/inode bound; CLOSE needs no new memory allocation. */
 create_row();for(unsigned i=0;i<EFS_LOCK_CAP;i++){
  assert(!efs_open_lock_call(1,42,EFS_FLOCK_EX|EFS_FLOCK_NB,3000+i,0,UINT64_MAX,NULL,NULL));
  pthread_mutex_lock(&edge);assert(!efs_open_release_pending(42));pthread_mutex_unlock(&edge);
 }
 assert(row->wait_count==EFS_LOCK_CAP&&!row->wait_pending&&!g_open_wait_nodes);before=calls;
 struct efs_client_wait_request pressure[EFS_OPID_REPLY_CACHE]={0};
 for(unsigned i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(!efs_client_wait_begin(&pressure[i],1,42,9,EFS_FLOCK_NB|EFS_FLOCK_EX|EFS_FLOCK_FCNTL,9000+i,2,3));
 unsigned old_allocations=allocations;pthread_mutex_lock(&edge);
 assert(efs_open_flock_release_locked(42,3000)==EFS_ERR_BUSY&&row->wait_count==EFS_LOCK_CAP&&row->wait_pending==1&&!g_open_wait_nodes&&allocations==old_allocations);pthread_mutex_unlock(&edge);
 for(unsigned i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(efs_client_wait_cancel(&pressure[i],NULL,NULL)==EFS_ERR_AGAIN);
 pthread_mutex_lock(&edge);assert(!efs_open_release_pending(42)&&row->wait_count==EFS_LOCK_CAP-1&&!row->wait_pending&&allocations==old_allocations);pthread_mutex_unlock(&edge);
 /* Restore one held owner, then verify the normal server-sized ledger cap. */
 assert(!efs_open_lock_call(1,42,EFS_FLOCK_EX|EFS_FLOCK_NB,3000,0,UINT64_MAX,NULL,NULL));pthread_mutex_lock(&edge);assert(!efs_open_release_pending(42));pthread_mutex_unlock(&edge);before=calls;
 assert(efs_open_lock_call(1,42,EFS_FLOCK_EX|EFS_FLOCK_NB,4000,0,UINT64_MAX,NULL,NULL)==EFS_ERR_NOLCK&&calls==before);
 pthread_mutex_lock(&edge);assert(efs_close_note(42,&leased));assert(!efs_open_release_pending(42)&&!row&&!g_open_wait_nodes);pthread_mutex_unlock(&edge);
 puts("WAIT close: edge-serialized registration, busy/unknown close barrier, row-owned lifetime after deadline, no post-deadline stripe wait, bounded completed nodes and explicit-only unlock PASS");}
'''
client.code=code

def run(d):
 try:client.run(d)
 finally:
  p=d/'record.json'
  if p.exists():
   r=json.loads(p.read_text());r['open_source_sha256']=hashlib.sha256(source.encode()).hexdigest();r['close_source_sha256']=hashlib.sha256(close.encode()).hexdigest();r['test_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();p.write_text(json.dumps(r,indent=2)+'\n');(d/'open-source.c').write_text(source);(d/'close-source.c').write_text(close)
def mutant():
 """Drop the wake after the busy ledger is released: the test must fail."""
 m=source.replace('efs_client_opid_notify(); /* a retry that saw this ledger busy','(void)0; /* a retry that saw this ledger busy');assert m!=source
 with tempfile.TemporaryDirectory(prefix='efs-u4-close-mutant-') as d:
  f=Path(d)/'open.c';f.write_text(m)
  r=subprocess.run([sys.executable,'-I',__file__],env={**os.environ,'EFS_U4_WAIT_OPEN_SOURCE':str(f),'EFS_U4_WAIT_CLOSE_SOURCE':str(f),'EFS_U4_MUTANT':'1','PYTHONPATH':str(Path(__file__).parent)},capture_output=True,text=True)
  assert r.returncode!=0,'mutant survived'
if __name__=='__main__':
 if not os.environ.get('EFS_U4_MUTANT'):mutant()
 if os.environ.get('EFS_U4_RAW_DIR'):
  d=Path(os.environ['EFS_U4_RAW_DIR']);d.mkdir(parents=True,exist_ok=False);run(d)
 else:
  with tempfile.TemporaryDirectory(prefix='efs-u4-wait-close-') as d:run(Path(d))

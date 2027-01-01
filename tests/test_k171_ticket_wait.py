#!/usr/bin/env python3
"""K171: an admission waits for a ledger slot or for its full lane-shard stream
on the settle that makes room, not on a 20 ms sleep; one queued behind another
thread's ticket batch waits while that sender moves. A second batch can
finish while the first RPC is blocked, without borrowing its tickets.

The ticket owner is compiled into the test with a stopped clock and with a
settle period of ten minutes, so only the events themselves lead to a settle or
end a wait. The ledger cases compile a ledger of four slots.
"""
from pathlib import Path
import os,shlex,subprocess,sys,tempfile
from sanitize_env import cflags, wrap
import linehooks
root=Path(__file__).resolve().parents[1]
rpc=Path(os.environ.get('EFS_INODE_RPC_SOURCE',root/'src/client/inode_rpc.c')).read_text()
a=rpc.index('static int rpc_put_ticket(');a=rpc[a:rpc.index('\n}',a)+3]
# K397: the real request loop over a member that only ever answers BUSY; each exchange costs 100 ms of the clock.
exchange=r'''
static void vic_mut(uint64_t i){(void)i;}
int efs_client_session_check(void){return EFS_OK;}
void efs_client_session_fence(int rc){(void)rc;}
struct efs_conn *efs_client_conn_get(efs_node_id_t n){(void)n;return NULL;}
static struct efs_conn *raft_voter_conn_skip(uint32_t shard,efs_node_id_t *nid,efs_node_id_t skip){(void)shard;(void)skip;*nid=1;return NULL;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
static void rpc_retry_peer(uint32_t s,efs_node_id_t n,efs_node_id_t *t,efs_node_id_t *k,int f){(void)s;(void)n;(void)t;(void)k;(void)f;}
static void rpc_forget_leader(uint8_t g,efs_node_id_t n,efs_node_id_t h){(void)g;(void)n;(void)h;}
static int rpc_writer_retry_pause(unsigned n){(void)n;return EFS_OK;}
static unsigned busy_answers;
static int rpc_mkfs_exchange(efs_node_id_t n,struct efs_conn *c,const void *body,uint32_t len,uint8_t *type,void **payload,uint32_t *bytes){
 (void)n;(void)c;(void)body;(void)len;
 struct efs_msg_raft_mkfs_reply r={.rc=EFS_ERR_BUSY,.leader_hint=-1};
 busy_answers++;fake_now+=100;
 *type=EFS_MSG_RAFT_MKFS_REPLY;*bytes=sizeof(r);*payload=malloc(sizeof(r));memcpy(*payload,&r,sizeof(r));return 0;
}
'''+a
owner=Path(os.environ.get('EFS_PUT_OWNER_SOURCE',root/'src/client/put_ticket_owner.c')).resolve()
head=r'''
#include "client_internal.h"
#include "progress.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
'''
code=head+linehooks.C+r'''
static int idle_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *ts);
static unsigned held_by_sender; /* waits begun on g_admit.cv by a ticket whose own wait is over */
static int owner_wait(pthread_cond_t *cv,pthread_mutex_t *mu);
#define pthread_cond_timedwait idle_wait
#define pthread_cond_wait owner_wait
#include OWNER
#undef pthread_cond_timedwait
#undef pthread_cond_wait
static int owner_wait(pthread_cond_t *cv,pthread_mutex_t *mu){
 if(cv==&g_admit.cv)__atomic_add_fetch(&held_by_sender,1,__ATOMIC_ACQ_REL);
 return pthread_cond_wait(cv,mu);
}
static int settle_asleep; /* under g_settle.mu */
static int idle_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *ts){
 int settle=mu==&g_settle.mu;
 if(settle)settle_asleep=1;
 int rc=pthread_cond_timedwait(cv,mu,ts);
 if(settle)settle_asleep=0;
 return rc;
}
/* The settle thread has taken every kick and sleeps again: only a later kick
 * makes it look. */
__attribute__((unused))
static void settle_idle(void){
 for(int idle=0;!idle;sched_yield()){
  pthread_mutex_lock(&g_settle.mu);
  idle=settle_asleep&&!g_settle.kicked;
  pthread_mutex_unlock(&g_settle.mu);
 }
}
struct efs_client g_client;
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){return deadline && efs_wait_now_ms()>=deadline;}
static uint64_t next_seq=1;
int efs_client_put_id(struct efs_opid *out){memset(out,0,sizeof(*out));out->client_uuid[0]=9;out->session_epoch=1;out->seq=next_seq++;return EFS_OK;}
int efs_client_rpc_getchunks_fileid(efs_export_id_t e,efs_ino_t ino,uint64_t g,uint32_t start,struct efs_chunk_rec *r,uint32_t *n,uint64_t *resolved)
{(void)e;(void)ino;(void)g;(void)start;(void)r;(void)n;*resolved=7;return EFS_OK;}
static uint64_t refuse_seq;   /* the server refuses this ticket's admission */
static unsigned refused_rpcs, retired;
static uint64_t retire_in_refusal; /* retired before the refusal arrives */
static void forget(struct efs_put_ticket t){settle_forget(&t,1,1,1);}
static struct efs_put_ticket early;
EXCHANGE
#if BATCH_CASES
enum { OVERLAP_QUEUE = 8 };
static uint64_t overlap_first;
static unsigned overlap_calls, allow_reply[2];
static uint64_t reject_single, partial_first;
#endif
static int real_requests; /* K397: go through rpc_put_ticket itself */
int efs_client_rpc_put_ticket(const struct efs_put_ticket *t,int probe,uint32_t *state)
{
 assert(!probe);*state=0;
#if BATCH_CASES
 assert(!overlap_first); /* the two successful batches never fall back to singles */
 if(reject_single){assert(t->id.seq==reject_single);reject_single=0;return EFS_ERR_IO;}
#endif
 if(real_requests)return rpc_put_ticket(t,1,0,state);
 if(t->id.seq==__atomic_load_n(&refuse_seq,__ATOMIC_ACQUIRE)){
  __atomic_add_fetch(&refused_rpcs,1,__ATOMIC_ACQ_REL);
  if(retire_in_refusal){retire_in_refusal=0;forget(early);refuse_seq=0;}
  return EFS_ERR_BUSY;
 }
 *state=EFS_PUT_TICKET_ADMITTED;return EFS_OK;
}
static uint64_t hold_session_seq;static int session_held,session_release;
int efs_client_session_admit(uint32_t shard,const struct efs_opid *id){
 (void)shard;
 if(id->seq==__atomic_load_n(&hold_session_seq,__ATOMIC_ACQUIRE)){
  __atomic_store_n(&session_held,1,__ATOMIC_RELEASE);
  UNTIL(__atomic_load_n(&session_release,__ATOMIC_ACQUIRE));
  return EFS_ERR_IO;
 }
 return EFS_OK;
}
int efs_client_rpc_put_ticket_reject(const struct efs_put_ticket *t){(void)t;return EFS_OK;}
int efs_client_rpc_put_ticket_settle(const struct efs_put_ticket *t,uint32_t n,uint32_t *done)
{(void)t;*done=n;__atomic_add_fetch(&retired,n,__ATOMIC_ACQ_REL);return EFS_OK;}
static int batch_held,batch_release,batch_pulse;static uint32_t batch_n;
int efs_client_rpc_put_ticket_batch(const struct efs_put_ticket *t,uint32_t n,int settle,uint32_t *mask)
{(void)t;
#if BATCH_CASES
 if(!settle && partial_first){
  assert(!efs_client_rpc_past_deadline());
  assert(n==2 && t[0].id.seq==partial_first && t[1].id.seq==partial_first+2);
  /* Mark the sparse, filtered batch before sending. The cancelled middle
   * ticket must remain eligible for local removal with no settlement. */
  pthread_mutex_lock(&g_ledger.mu);
  for(unsigned i=0;i<3;i++){
   struct ledger_entry *entry=ledger_find(partial_first+i);
   assert(entry && !!entry->sent==(i!=1));
  }
  pthread_mutex_unlock(&g_ledger.mu);
  *mask=2;return EFS_OK;
 }
 if(!settle && overlap_first){
  unsigned call=__atomic_fetch_add(&overlap_calls,1,__ATOMIC_ACQ_REL);
  assert(call<2 && n==OVERLAP_QUEUE);
  for(uint32_t i=0;i<n;i++)
   assert(t[i].id.seq==overlap_first+call*n+i);
  UNTIL(__atomic_load_n(&allow_reply[call],__ATOMIC_ACQUIRE));
  *mask=(uint32_t)((1ull<<n)-1);return EFS_OK;
 }
#endif
 if(!settle){ /* an admission batch: answered when the test says */
  batch_n=n;__atomic_store_n(&batch_held,1,__ATOMIC_RELEASE);
  while(!__atomic_load_n(&batch_release,__ATOMIC_ACQUIRE)){
   if(__atomic_load_n(&batch_pulse,__ATOMIC_ACQUIRE)){efs_wait_event();__atomic_store_n(&batch_pulse,0,__ATOMIC_RELEASE);}
   sched_yield();
  }
  *mask=(uint32_t)((1ull<<n)-1);return EFS_OK;
 }
*mask=(uint32_t)((1ull<<n)-1);__atomic_add_fetch(&retired,n,__ATOMIC_ACQ_REL);return EFS_OK;}
void efs_client_stripe_closed(const struct efs_put_ticket *t){(void)t;}
/* Only what the test marks done is settled. */
int efs_client_put_referenced(efs_ino_t ino,uint32_t ci,uint64_t object){(void)ino;(void)ci;(void)object;return 1;}
int efs_client_put_held(efs_ino_t ino,uint32_t ci,uint64_t object){(void)ino;(void)ci;(void)object;return 0;}
static const efs_node_id_t nodes[3]={1,2,3};
static uint8_t cks[3][EFS_SUM_SIZE];
static int admit(uint32_t ci,struct efs_put_ticket *t){return efs_client_put_admit(4097,ci,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,t);}
struct caller { pthread_t th; uint32_t ci; int scoped, rc, done; uint64_t deadline; struct efs_put_ticket t;
 struct efs_put_admit_cohort *cohort; };
static void *call(void *arg){
 struct caller *c=arg;struct efs_wait_scope scope;
 deadline=c->deadline;
 if(c->scoped)efs_wait_scope_enter(&scope,0);
 if(c->cohort)efs_client_put_cohort_enter(c->cohort);
 c->rc=admit(c->ci,&c->t);
 if(c->cohort)efs_client_put_cohort_leave();
 if(c->scoped)efs_wait_scope_leave(&scope);
 __atomic_store_n(&c->done,1,__ATOMIC_RELEASE);return NULL;
}
#define DONE(c) __atomic_load_n(&(c).done,__ATOMIC_ACQUIRE)
/* Returns with the caller asleep in its wait. */
static void start(struct caller *c){
 unsigned before=SLEPT();
 assert(!pthread_create(&c->th,NULL,call,c));
 UNTIL(SLEPT()>before);
}
static void finish(struct caller *c){UNTIL(DONE(*c));assert(!pthread_join(c->th,NULL));}
__attribute__((unused))
static void line(uint64_t ms,unsigned stay){advance_line(&g_ledger.mu,&g_ledger.room.cv,ms,stay);}
__attribute__((unused))
static void stream(uint64_t ms,unsigned stay){advance_line(&g_ledger.mu,&g_ledger.retired,ms,stay);}
/* Every ticket of the ledger leaves it, oldest first, as settles retire them:
 * a retirement moves no other ticket, so this is short under TSan too. */
static void empty(void){
 while(g_ledger.n)forget(g_ledger.e[g_ledger.head].ticket);
 assert(!g_ledger.room.head && !g_ledger.refused);
}
static struct efs_put_ticket held[8];
__attribute__((unused))
static void fill(unsigned n){for(unsigned i=0;i<n;i++)assert(!admit(0,&held[i]));}

#if LEDGER_CASES
static void settle_frees_a_slot(void){
 fill(4);struct caller w={0};start(&w);assert(!DONE(w));
 settle_idle();
 efs_client_put_release(held[0].id.seq,0); /* done: asks for the settle */
 finish(&w);assert(w.rc==EFS_OK && g_ledger.n==4 && retired==1);
 empty();
}
static void one_second_without_a_bound(void){
 fill(4);struct caller w={0};start(&w);
 line(ADMIT_WAIT_MS-1,1);assert(!DONE(w));
 line(1,0);finish(&w);assert(w.rc==EFS_ERR_BUSY && g_ledger.n==4);
 empty();
}
static void the_thread_deadline_replaces_the_second(void){
 fill(4);struct caller w={.deadline=fake_now+5*ADMIT_WAIT_MS};start(&w);
 line(4*ADMIT_WAIT_MS,1);assert(!DONE(w));
 line(ADMIT_WAIT_MS,0);finish(&w);assert(w.rc==EFS_ERR_BUSY);
 empty();
}
static void in_a_scope_the_line_moves(void){
 fill(4);struct caller a={.scoped=1},b={.scoped=1};start(&a);start(&b);
 line(3*EFS_WAIT_B_MS/5,2);
 efs_client_put_release(held[0].id.seq,0);finish(&a);
 assert(a.rc==EFS_OK && !DONE(b));
 line(3*EFS_WAIT_B_MS/5,1);assert(!DONE(b)); /* past B: a was served */
 line(2*EFS_WAIT_B_MS/5,0);finish(&b);assert(b.rc==EFS_ERR_BUSY);
 empty();
}
static void a_newcomer_waits_behind_the_head(void){
 fill(4);struct caller a={.scoped=1},b={.scoped=1};start(&a);
 pthread_mutex_lock(&g_ledger.mu);g_ledger.n--;pthread_mutex_unlock(&g_ledger.mu); /* room, no wake yet */
 start(&b);assert(!DONE(b) && g_ledger.n==3);
 pthread_mutex_lock(&g_ledger.mu);efs_line_wake(&g_ledger.room);pthread_mutex_unlock(&g_ledger.mu);
 finish(&a);assert(a.rc==EFS_OK && !DONE(b));
 line(EFS_WAIT_B_MS,0);finish(&b);assert(b.rc==EFS_ERR_BUSY);
 empty();
}
static void a_never_sent_ticket_frees_its_slot(void){
 fill(3);struct caller x={0},w={.scoped=1};
 hold_session_seq=next_seq;assert(!pthread_create(&x.th,NULL,call,&x));
 UNTIL(__atomic_load_n(&session_held,__ATOMIC_ACQUIRE));
 start(&w);
 __atomic_store_n(&session_release,1,__ATOMIC_RELEASE);
 finish(&x);finish(&w);assert(x.rc==EFS_ERR_IO && w.rc==EFS_OK && !retired);
 empty();
}
#elif BATCH_CASES
static uint32_t grp;
static void answered(uint64_t ms,unsigned stay){advance_line(&g_admit.mu,&g_admit.answered,ms,stay);}
static unsigned queued(void){pthread_mutex_lock(&g_admit.mu);unsigned n=g_admit.queued[grp];pthread_mutex_unlock(&g_admit.mu);return n;}
static void a_queued_ticket_follows_its_sender(void){
 grp=efs_raft_shard_group(efs_kv_lane_shard(4097,0));
 struct efs_put_admit_cohort two={0};
 efs_client_put_cohort_enter(&two); /* the sender lingers until this one leaves */
 struct caller a={.scoped=1,.cohort=&two},b={.scoped=1,.cohort=&two};
 assert(!pthread_create(&a.th,NULL,call,&a));
 UNTIL(queued()==1); /* the sender, lingering for its cohort */
 start(&b);          /* asleep behind the sender */
 efs_client_put_cohort_leave(); /* which now takes both into its batch */
 UNTIL(__atomic_load_n(&batch_held,__ATOMIC_ACQUIRE));
 assert(batch_n==2 && !DONE(b));
 /* Nothing moves: given up after B, out of the queue and never sent. B's
  * own wait is over too, but the sender holds its slot. */
 struct caller c={.scoped=1};start(&c);
 answered(EFS_WAIT_B_MS-1,2);assert(!DONE(c));
 answered(1,0);finish(&c);
 assert(c.rc==EFS_ERR_BUSY && !queued() && g_ledger.n==2 && !DONE(b));
 /* b must have looked: still asleep in its wait, it would see the next step's batch count, renew, and its sleeps
  * would stand in for those of the caller that step counts. */
 UNTIL(__atomic_load_n(&held_by_sender,__ATOMIC_ACQUIRE));
 /* The sender's progress renews it. */
 struct caller d={.scoped=1};start(&d);
 answered(4*EFS_WAIT_B_MS/5,1);
 __atomic_store_n(&batch_pulse,1,__ATOMIC_RELEASE);
 UNTIL(!__atomic_load_n(&batch_pulse,__ATOMIC_ACQUIRE));
 answered(4*EFS_WAIT_B_MS/5,1);assert(!DONE(d));
 answered(EFS_WAIT_B_MS/5,0);finish(&d);assert(d.rc==EFS_ERR_BUSY && !queued());
 /* So does a batch answered ahead of it. */
 struct caller e={.scoped=1};start(&e);
 answered(4*EFS_WAIT_B_MS/5,1);
 pthread_mutex_lock(&g_admit.mu);g_admit.batches[grp]++;pthread_mutex_unlock(&g_admit.mu);
 answered(0,1);
 answered(4*EFS_WAIT_B_MS/5,1);assert(!DONE(e));
 answered(EFS_WAIT_B_MS/5,0);finish(&e);assert(e.rc==EFS_ERR_BUSY);
 /* Without a scope it waits for its batch, whatever the time. */
 struct caller f={0};assert(!pthread_create(&f.th,NULL,call,&f));
 UNTIL(queued()==1);
 answered(5*EFS_WAIT_B_MS,0);assert(!DONE(f) && !DONE(b));
 __atomic_store_n(&batch_release,1,__ATOMIC_RELEASE);
 finish(&a);finish(&b);finish(&f);
 assert(a.rc==EFS_OK && b.rc==EFS_OK && f.rc==EFS_OK && !queued() && g_ledger.n==3);
 /* The answer wakes a taken ticket still in its wait. */
 batch_held=batch_release=0;
 a=(struct caller){.scoped=1,.cohort=&two};b=a;
 efs_client_put_cohort_enter(&two);
 assert(!pthread_create(&a.th,NULL,call,&a));
 UNTIL(queued()==1);
 start(&b);
 efs_client_put_cohort_leave();
 UNTIL(__atomic_load_n(&batch_held,__ATOMIC_ACQUIRE));
 __atomic_store_n(&batch_release,1,__ATOMIC_RELEASE);
 finish(&a);finish(&b);assert(a.rc==EFS_OK && b.rc==EFS_OK && g_ledger.n==5);
 /* F4: a sender without a scope is followed all the same. */
 batch_held=batch_release=0;
 a=(struct caller){.cohort=&two};b=(struct caller){.scoped=1,.cohort=&two};
 efs_client_put_cohort_enter(&two);
 assert(!pthread_create(&a.th,NULL,call,&a));
 UNTIL(queued()==1);
 start(&b);
 efs_client_put_cohort_leave();
 UNTIL(__atomic_load_n(&batch_held,__ATOMIC_ACQUIRE));
 struct caller g={.scoped=1};start(&g);
 answered(4*EFS_WAIT_B_MS/5,2);
 __atomic_store_n(&batch_pulse,1,__ATOMIC_RELEASE);
 UNTIL(!__atomic_load_n(&batch_pulse,__ATOMIC_ACQUIRE));
 answered(4*EFS_WAIT_B_MS/5,2);assert(!DONE(g));
 answered(EFS_WAIT_B_MS/5,0);finish(&g);assert(g.rc==EFS_ERR_BUSY && !queued());
 __atomic_store_n(&batch_release,1,__ATOMIC_RELEASE);
 finish(&a);finish(&b);assert(a.rc==EFS_OK && b.rc==EFS_OK && g_ledger.n==7);
}
/* Order entry on queue depth. The last arrival can trigger the next RPC. */
static void queue_batch(struct caller *batch,struct efs_put_admit_cohort *cohort){
 for(unsigned i=0;i<OVERLAP_QUEUE;i++){
  batch[i].scoped=1;batch[i].cohort=cohort;
  assert(!pthread_create(&batch[i].th,NULL,call,&batch[i]));
  if(i+1<OVERLAP_QUEUE)UNTIL(queued()==i+1);
 }
}
/* One stream, one group. The second RPC must run before the first returns. */
static void two_batches_finish_in_reverse(void){
 empty();
 overlap_first=next_seq;
 struct efs_put_admit_cohort hold={0};
 struct caller first[OVERLAP_QUEUE]={0},next[OVERLAP_QUEUE]={0},late[OVERLAP_QUEUE]={0};
 efs_client_put_cohort_enter(&hold);
 queue_batch(first,&hold);
 UNTIL(queued()==OVERLAP_QUEUE); /* no second sender during linger */
 efs_client_put_cohort_leave();
 UNTIL(__atomic_load_n(&overlap_calls,__ATOMIC_ACQUIRE)==1);
 queue_batch(next,NULL);
 UNTIL(__atomic_load_n(&overlap_calls,__ATOMIC_ACQUIRE)==2);
 assert(!queued());
 /* Both senders own their callers' slots. Even a full threshold of late
  * arrivals cannot start a third RPC. Only those unsent tickets may leave. */
 queue_batch(late,NULL);
 UNTIL(queued()==OVERLAP_QUEUE);
 answered(EFS_WAIT_B_MS,0);
 for(unsigned i=0;i<OVERLAP_QUEUE;i++){
  finish(&late[i]);assert(late[i].rc==EFS_ERR_BUSY);
  assert(!DONE(first[i]) && !DONE(next[i]));
 }
 assert(!queued());
 __atomic_store_n(&allow_reply[1],1,__ATOMIC_RELEASE);
 for(unsigned i=0;i<OVERLAP_QUEUE;i++){
  finish(&next[i]);assert(next[i].rc==EFS_OK && !DONE(first[i]));
 }
 __atomic_store_n(&allow_reply[0],1,__ATOMIC_RELEASE);
 for(unsigned i=0;i<OVERLAP_QUEUE;i++){finish(&first[i]);assert(first[i].rc==EFS_OK);}
 assert(!queued() && g_ledger.n==2*OVERLAP_QUEUE && overlap_calls==2);
 overlap_first=0;
}
/* No caller remains in the admission function while either RPC is stopped.
 * A callback can take the queue lock (a sender must have released it). */
struct parked { struct efs_put_async op; int batch,called; };
static void resume(struct efs_put_async *a,int result){
 struct parked *p=(struct parked *)a;
 (void)queued();
 p->batch=result;
 assert(!__atomic_exchange_n(&p->called,1,__ATOMIC_ACQ_REL));
}
static void park(struct parked *p,struct efs_put_admit_cohort *cohort){
 p->op.done=resume;
 efs_client_put_cohort_enter(cohort);
 int rc;
 assert(efs_client_put_async_start(&p->op,4097,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&rc));
 efs_client_put_cohort_leave();
}
static int complete_parked(struct parked *p){
 UNTIL(__atomic_load_n(&p->called,__ATOMIC_ACQUIRE));
 return efs_client_put_async_finish(&p->op,p->batch);
}
/* A queued job has no sleeping pool thread to enforce B. A silent
 * sender cannot give it a new budget. A sender event renews that wait. */
static void parked_wait(int pulse){
 empty();
 batch_held=batch_release=batch_pulse=0;
 struct parked first={0},second={0},late={0};
 struct efs_wait_scope scope;
 efs_wait_scope_enter(&scope,0);
 struct efs_put_admit_cohort hold={.running=1};
 park(&first,&hold);
 park(&second,&hold);
 pthread_mutex_lock(&g_admit.mu);
 assert(hold.running==1);hold.running=0;pthread_cond_broadcast(&g_admit.cv);
 pthread_mutex_unlock(&g_admit.mu);
 UNTIL(__atomic_load_n(&batch_held,__ATOMIC_ACQUIRE));
 park(&late,NULL);
 assert(queued()==1 && !late.op.deadline && !late.op.absolute_ms);
 answered(EFS_WAIT_B_MS-1,0);
 if(pulse){
  __atomic_store_n(&batch_pulse,1,__ATOMIC_RELEASE);
  UNTIL(!__atomic_load_n(&batch_pulse,__ATOMIC_ACQUIRE));
 }
 answered(2,0);
 __atomic_store_n(&batch_release,1,__ATOMIC_RELEASE);
 assert(complete_parked(&first)==EFS_OK && complete_parked(&second)==EFS_OK);
 assert(complete_parked(&late)==(pulse ? EFS_OK : EFS_ERR_BUSY));
 assert(late.batch==(pulse ? 0 : EFS_ERR_BUSY));
 if(!pulse)assert(!ledger_find(late.op.ticket.id.seq));
 efs_wait_scope_leave(&scope);
}
static void parked_replies(void){
 empty();
 overlap_first=next_seq;
 overlap_calls=allow_reply[0]=allow_reply[1]=0;
 struct parked first[OVERLAP_QUEUE]={0},next[OVERLAP_QUEUE]={0},expired={0};
 struct efs_wait_scope scope;
 efs_wait_scope_enter(&scope,0);
 struct efs_put_admit_cohort hold={.running=1};
 for(unsigned i=0;i<OVERLAP_QUEUE;i++)park(&first[i],&hold);
 pthread_mutex_lock(&g_admit.mu);
 assert(hold.running==1);hold.running=0;pthread_cond_broadcast(&g_admit.cv);
 pthread_mutex_unlock(&g_admit.mu);
 UNTIL(__atomic_load_n(&overlap_calls,__ATOMIC_ACQUIRE)==1);
 for(unsigned i=0;i<OVERLAP_QUEUE;i++)park(&next[i],NULL);
 UNTIL(__atomic_load_n(&overlap_calls,__ATOMIC_ACQUIRE)==2);
 deadline=efs_wait_now_ms()+1;
 park(&expired,NULL);deadline=0;
 __atomic_add_fetch(&fake_now,1,__ATOMIC_ACQ_REL);
 __atomic_store_n(&allow_reply[1],1,__ATOMIC_RELEASE);
 for(unsigned i=0;i<OVERLAP_QUEUE;i++){
  assert(complete_parked(&next[i])==EFS_OK);
  assert(!__atomic_load_n(&first[i].called,__ATOMIC_ACQUIRE));
 }
 /* The first sender still borrows this operation. An admitted ticket
  * cancelled before resumption is released for settlement. */
 efs_wait_cancel(efs_wait_record());
 __atomic_store_n(&allow_reply[0],1,__ATOMIC_RELEASE);
 for(unsigned i=0;i<OVERLAP_QUEUE;i++){
  assert(complete_parked(&first[i])==EFS_ERR_BUSY);
  struct ledger_entry *e=ledger_find(first[i].op.ticket.id.seq);
  assert(e && e->sent && !e->putting && e->done);
 }
 assert(complete_parked(&expired)==EFS_ERR_BUSY);
 assert(expired.batch==EFS_ERR_BUSY && !ledger_find(expired.op.ticket.id.seq));
 efs_wait_scope_leave(&scope);
 assert(!queued() && overlap_calls==2);
 overlap_first=0;
 empty();
 /* The expired head must not lend its deadline to the live batch.
  * Filter a second expired ticket and remap the last one's reply bit. */
 struct parked partial[3]={0},stale={0};
 hold.running=1;
 deadline=efs_wait_now_ms()+1;
 park(&stale,&hold);
 deadline=0;
 partial_first=next_seq;
 park(&partial[0],&hold);
 deadline=efs_wait_now_ms()+1;
 park(&partial[1],&hold);
 deadline=0;
 park(&partial[2],&hold);
 __atomic_add_fetch(&fake_now,1,__ATOMIC_ACQ_REL);
 pthread_mutex_lock(&g_admit.mu);
 assert(hold.running==1);hold.running=0;pthread_cond_broadcast(&g_admit.cv);
 pthread_mutex_unlock(&g_admit.mu);
 assert(complete_parked(&stale)==EFS_ERR_BUSY && !ledger_find(stale.op.ticket.id.seq));
 reject_single=partial_first;
 assert(complete_parked(&partial[0])==EFS_ERR_IO && !reject_single);
 assert(complete_parked(&partial[1])==EFS_ERR_BUSY && !ledger_find(partial_first+1));
 assert(complete_parked(&partial[2])==EFS_OK && partial[2].batch==1);
 partial_first=0;
 empty();
 /* A singleton retries the already allocated ticket. The final error
  * leaves no uploading entry and no callback is repeated at shutdown. */
 struct parked single={0};
 park(&single,NULL);
 reject_single=single.op.ticket.id.seq;
 assert(complete_parked(&single)==EFS_ERR_IO && !reject_single && single.batch==0);
 struct ledger_entry *e=ledger_find(single.op.ticket.id.seq);
 assert(e && e->sent && !e->putting && e->done);
 /* The final foreground places are kept for synchronous flushes. */
 empty();
 struct efs_put_ticket t;
 for(unsigned i=0;i<PUT_STREAM_MARK-2;i++)assert(!admit(0,&t));
 struct parked crowded={0};int admission;
 crowded.op.done=resume;
 assert(!efs_client_put_async_start(&crowded.op,4097,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&admission));
 assert(!crowded.called && admission==EFS_OK);
 empty();
 efs_client_put_async_stop();
 struct parked after={0};int rc;
 after.op.done=resume;
 assert(!efs_client_put_async_start(&after.op,4097,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&rc));
 assert(!after.called && rc==EFS_OK);
}
#else
#define OLD 4097u /* one more than a full stream, so one can go and it stays full */
static struct efs_put_ticket old[OLD], other;
static void full_stream(void){
 for(unsigned i=0;i<OLD;i++)assert(!admit(0,&old[i]));
 uint32_t ci=1;while(efs_kv_lane_shard(4097,ci)==ticket_shard(&old[0]))ci++;
 assert(!admit(ci,&other));
}
static void refill(void){empty();full_stream();refused_rpcs=0;}
static void refuse_next(struct caller *c){refuse_seq=next_seq;start(c);}
static void a_settle_renews_and_the_retry_is_admitted(void){
 refill();struct caller w={0};refuse_next(&w);
 assert(refused_rpcs==2 && !DONE(w)); /* once more after listing, then asleep */
 stream(ADMIT_WAIT_MS-1,1);assert(!DONE(w) && refused_rpcs==2);
 refuse_seq=0;
 settle_idle();
 efs_client_put_release(old[0].id.seq,0); /* done: asks for the settle */
 finish(&w);assert(w.rc==EFS_OK && refused_rpcs==2);
}
static void one_second_without_a_bound(void){
 refill();struct caller w={0};refuse_next(&w);
 stream(ADMIT_WAIT_MS-1,1);stream(1,0);finish(&w);
 assert(w.rc==EFS_ERR_BUSY && refused_rpcs==2 && !g_ledger.refused);
}
static void the_thread_deadline_replaces_the_second(void){
 refill();struct caller w={.deadline=fake_now+5*ADMIT_WAIT_MS};refuse_next(&w);
 stream(4*ADMIT_WAIT_MS,1);assert(!DONE(w));
 stream(ADMIT_WAIT_MS,0);finish(&w);assert(w.rc==EFS_ERR_BUSY);
}
static void only_older_tickets_renew(void){
 refill();struct caller w={.scoped=1};refuse_next(&w);
 struct efs_put_ticket newer,newer_other;uint32_t ci=1;while(efs_kv_lane_shard(4097,ci)==ticket_shard(&old[0]))ci++;
 assert(!admit(0,&newer) && !admit(ci,&newer_other));
 stream(4*EFS_WAIT_B_MS/5,1);
 forget(newer);forget(newer_other);
 stream(EFS_WAIT_B_MS/5,0);finish(&w);assert(w.rc==EFS_ERR_BUSY && refused_rpcs==2);
}
/* K347: a REPORT publishing other shards' older tickets is progress: the waiter lasts past 30 s, and ends B after the last. */
static void older_tickets_of_other_streams_renew(void){
 refill();struct efs_put_ticket others[3];uint32_t ci=1;while(efs_kv_lane_shard(4097,ci)==ticket_shard(&old[0]))ci++;
 for(unsigned i=0;i<3;i++)assert(!admit(ci,&others[i]));
 struct caller w={.scoped=1};refuse_next(&w);
 for(unsigned i=0;i<3;i++){
  unsigned n=SLEPT();stream(4*EFS_WAIT_B_MS/5,0);UNTIL(DONE(w) || SLEPT()>n);
  if(DONE(w)){fprintf(stderr,"K347: the ticket wait failed while a REPORT published other shards' tickets\n");exit(1);}
  forget(others[i]);stream(0,1);
 }
 assert(!DONE(w));
 stream(EFS_WAIT_B_MS,0);finish(&w);assert(w.rc==EFS_ERR_BUSY);
}
static void an_older_retirement_gives_another_b(void){
 refill();struct caller w={.scoped=1};refuse_next(&w);
 stream(4*EFS_WAIT_B_MS/5,1);
 unsigned before=SLEPT();forget(old[0]);UNTIL(SLEPT()>before && refused_rpcs==3);
 stream(4*EFS_WAIT_B_MS/5,1);assert(!DONE(w));
 stream(EFS_WAIT_B_MS/5,0);finish(&w);assert(w.rc==EFS_ERR_BUSY);
}
static void a_retirement_before_the_listing_is_not_lost(void){
 refill();early=old[0];retire_in_refusal=1;refuse_seq=next_seq;
 unsigned before=SLEPT();struct caller w={.scoped=1};
 assert(!pthread_create(&w.th,NULL,call,&w));finish(&w);
 assert(w.rc==EFS_OK && refused_rpcs==1 && SLEPT()==before);
}
static void another_cause_pauses_and_gives_up(void){
 empty();refused_rpcs=0;refuse_seq=next_seq;
 unsigned before=SLEPT();struct efs_put_ticket t;
 assert(admit(0,&t)==EFS_ERR_BUSY && refused_rpcs==51 && SLEPT()==before);
}
/* K397 (D64): an admission whose member only answers BUSY costs one budget, not one per try; a later wait of the same
 * operation costs nothing until the operation moves, and then it has a budget again. */
static void a_busy_member_costs_one_budget(void){
 empty();real_requests=1;struct efs_wait_scope sc;efs_wait_scope_enter(&sc,0);
 struct efs_put_ticket t;uint64_t from=fake_now;
 assert(admit(0,&t)==EFS_ERR_BUSY);
 if(fake_now-from>EFS_WAIT_B_MS+100){
  fprintf(stderr,"K397: the admission took %llu ms of clock, budget %u ms (%u BUSY answers)\n",
          (unsigned long long)(fake_now-from),EFS_WAIT_B_MS,busy_answers);exit(1);}
 from=fake_now;unsigned sent=busy_answers;
 assert(admit(0,&t)==EFS_ERR_BUSY && fake_now==from && busy_answers==sent);
 fake_now+=1;efs_wait_event();from=fake_now;
 assert(admit(0,&t)==EFS_ERR_BUSY && fake_now-from>=EFS_WAIT_B_MS && busy_answers>sent);
 efs_wait_scope_leave(&sc);real_requests=0;
}
#endif
int main(void){
 g_client.node_count=4;fake_now=1000;
#if LEDGER_CASES
 settle_frees_a_slot();retired=0;
 one_second_without_a_bound();
 the_thread_deadline_replaces_the_second();
 in_a_scope_the_line_moves();
 a_newcomer_waits_behind_the_head();
 retired=0;a_never_sent_ticket_frees_its_slot();
 puts("K171 ticket ledger: a settled or never-sent ticket wakes the head; first come, first served; B, the thread deadline or one second PASS");
#elif BATCH_CASES
 a_queued_ticket_follows_its_sender();
 two_batches_finish_in_reverse();
 parked_wait(0);
 parked_wait(1);
 parked_replies();
 puts("parked admissions: progress budget, reverse replies, expired head, cancellation, refusal, stream reserve and sync fallback PASS");
 puts("K171 ticket batch: two concurrent sends, reverse replies, only an unsent ticket can time out PASS");
 puts("K171 ticket batch: a queued ticket follows its sender's progress and the batches ahead, leaves after B unsent, and stays while a sender holds it PASS");
#else
 a_settle_renews_and_the_retry_is_admitted();
 one_second_without_a_bound();
 the_thread_deadline_replaces_the_second();
 older_tickets_of_other_streams_renew();
 only_older_tickets_renew();
 an_older_retirement_gives_another_b();
 a_retirement_before_the_listing_is_not_lost();
 another_cause_pauses_and_gives_up();
 a_busy_member_costs_one_budget();
 puts("K171 ticket stream: a full stream waits for an older ticket to be retired, without a pause or a lost retirement; other refusals keep the pause PASS");
#endif
 empty();efs_client_put_settle_stop();return 0;
}
'''
sources=[str(root/f) for f in ('src/client/progress.c','src/meta/put_ticket.c','src/kv/kv_key.c',
  'src/common/publication.c','src/common/checksum.c','src/sim/opid.c','src/client/stop_phase.c',
  'deps/blake3/blake3.c','deps/blake3/blake3_dispatch.c','deps/blake3/blake3_portable.c')]
flags=['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),
  '-I'+str(root/'deps/blake3'),'-DBLAKE3_NO_SSE2','-DBLAKE3_NO_SSE41','-DBLAKE3_NO_AVX2',
  '-DBLAKE3_NO_AVX512','-DBLAKE3_USE_NEON=0','-DEFS_WAIT_B_MS=1000u','-DEFS_WAIT_HOOKS',
  '-DSETTLE_PERIOD_MS=600000u','-DOWNER="%s"'%owner,
  '-ffunction-sections','-fdata-sections']
gc='-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k171-ticket-') as d:
 p=Path(d)/'test.c';p.write_text(code.replace('EXCHANGE',exchange))
 linger='-DEFS_PUT_ADMIT_LINGER_US=%du'
 for name,extra in (('ledger',['-DLEDGER_CASES=1','-DLEDGER_MAX=4u',linger%1000]),
                    ('stream',['-DLEDGER_CASES=0',linger%1000]),
                    # a sender that lingers until its cohort has arrived
                    ('batch',['-DLEDGER_CASES=0','-DBATCH_CASES=1',linger%600000000])):
  exe=str(Path(d)/name)
  subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+flags+extra+[str(p)]+sources+
                 [gc,'-pthread','-lm','-o',exe],check=True)
  subprocess.run(wrap()+[exe],check=True,timeout=10)

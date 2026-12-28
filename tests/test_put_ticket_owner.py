#!/usr/bin/env python3
"""Execute the separately linked K13 mount ticket owner through public calls: admission before PUT, ambiguity
retention, FileID binding, sweep of unreferenced objects and ordered,
batched settle per lane-shard stream.

K32: concurrent admissions of one cohort (one write's chunk jobs) share one
ADMIT_BATCH per Raft group; a ticket the batch did not admit takes the
single ADMIT; the settle pass packs the streams of one group into
SETTLE_BATCH entries and keeps the tickets whose bit is clear.

The batch counts are exact only when every member queues within the
linger; the test compiles a 20 s linger so a descheduled worker under
parallel load cannot miss its batch (the wait ends when the cohort has
queued, not on the timer). tests/test_k32_entry_count.py checks the
production 1 ms bound."""
from pathlib import Path
import os,shlex,subprocess,sys,tempfile
from sanitize_env import cflags, wrap
import linehooks
root=Path(__file__).resolve().parents[1]
code=r'''
#include "client_internal.h"
#include "progress.h"
#include "efs/put_ticket.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
struct efs_client g_client;
/* This test's build only; the tests that reuse this source define neither hook. */
#ifdef EFS_WAIT_HOOKS
#include "linehooks.h"

/* put_ticket_owner.c's pause, counted (-Dusleep); it still sleeps. */
static unsigned pauses;
int test_usleep(unsigned us){__atomic_fetch_add(&pauses,1,__ATOMIC_RELAXED);
 struct timespec t={us/1000000,(long)(us%1000000)*1000};return nanosleep(&t,NULL);}
/* The next exchange is the one the operation's budget ends in, as efs_client_rpc_put_ticket ends it. */
static int stall_next;
#endif
static uint64_t expected_gen=7, current_grant;
static int grant_rc;
static int file_grant(efs_ino_t ino, uint64_t gen, uint64_t *out) {
 assert(ino==4097 && gen==7);*out=current_grant;return grant_rc;
}
static uint64_t next_seq=1;static unsigned gen_rpcs,admits,sessions,settles;
static int admit_rc,admit_lost,session_rc,unregistered,settle_rc,gen_rc;
static int probe_rc,probe_done;static unsigned probes;
static uint32_t settle_cap=EFS_PUT_TICKET_SETTLE_MAX, probe_state=EFS_PUT_TICKET_REJECTED;
static uint64_t settled[64];static unsigned nsettled;
static uint64_t referenced_object,held_object;
static uint32_t settle_leaves; /* nonzero: the state a settle leaves the ticket in */
static pthread_mutex_t mock_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t settle_gate_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t settle_gate_cv=PTHREAD_COND_INITIALIZER;
static int hold_settle,settle_entered,release_settle,settler_rc;
static unsigned deadline_after,deadline_calls,resolves_in; /* the call's deadline passes at the Nth ask; a staged publication resolves at the Nth settle */
int efs_client_rpc_past_deadline(void){return deadline_after&&++deadline_calls>=deadline_after;}
static _Thread_local uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
int efs_client_put_id(struct efs_opid *out){memset(out,0,sizeof(*out));out->client_uuid[0]=9;out->session_epoch=1;out->seq=next_seq++;return EFS_OK;}
int efs_client_rpc_getchunks_fileid(efs_export_id_t e,efs_ino_t ino,uint64_t g,uint32_t start,struct efs_chunk_rec *r,uint32_t *n,uint64_t *resolved)
{(void)e;(void)g;(void)start;(void)r;(void)n;gen_rpcs++;*resolved=ino==4097?7:0;return gen_rc;}
int efs_client_rpc_put_ticket(const struct efs_put_ticket *t,int probe,uint32_t *state)
{
 if(probe){probes++;*state=probe_state; /* No local owner lock may cover network I/O. */
  if(probe_done)efs_client_put_done(t->ino,t->ci,t->object);
  return probe_rc;}
 assert(!probe);*state=0;struct efs_meta_pub p={0};(void)p;
 /* The admitted body is exactly the immutable PUT identity. */
 assert(t->inode_gen==expected_gen && t->member_mask==15 && t->fragment_len==32 && t->coding_profile==EFS_META_PROFILE_K2F1);
 assert(t->object==efs_meta_candidate_gen(t->id.client_uuid,1,t->id.seq,t->ci,0));
 admits++;
#ifdef EFS_WAIT_HOOKS
 if(stall_next){stall_next=0;struct efs_wait w;efs_wait_begin(&w);
  __atomic_add_fetch(&fake_now,EFS_WAIT_B_MS,__ATOMIC_ACQ_REL);
  assert(efs_wait_over(&w));efs_wait_operation_stalled(&w);efs_wait_end(&w,NULL);return EFS_ERR_BUSY;}
#endif
 if(unregistered){unregistered--;return EFS_ERR_UNREGISTERED;}
 if(admit_lost)return EFS_ERR_NET;
 if(admit_rc)return admit_rc;
 *state=EFS_PUT_TICKET_ADMITTED;return EFS_OK;
}
int efs_client_session_admit(uint32_t shard,const struct efs_opid *id){(void)shard;assert(id->seq);__atomic_fetch_add(&sessions,1,__ATOMIC_RELAXED);return session_rc;}
/* K225: rejects one ticket and retires nothing; settle_leaves is the state it leaves, resolves_in the Nth reject at which a staged publication lets it through */
int efs_client_rpc_put_ticket_reject(const struct efs_put_ticket *t)
{
 (void)t;pthread_mutex_lock(&mock_mu);settles++;
 if(settle_rc){int rc=settle_rc;pthread_mutex_unlock(&mock_mu);return rc;}
 if(settle_leaves)probe_state=settle_leaves;
 if(resolves_in&&!--resolves_in)probe_state=EFS_PUT_TICKET_REJECTED;
 pthread_mutex_unlock(&mock_mu);return EFS_OK;
}
int efs_client_rpc_put_ticket_settle(const struct efs_put_ticket *t,uint32_t n,uint32_t *retired)
{
 pthread_mutex_lock(&settle_gate_mu);
 if(hold_settle){
  settle_entered=1;pthread_cond_broadcast(&settle_gate_cv);
  while(!release_settle)pthread_cond_wait(&settle_gate_cv,&settle_gate_mu);
 }
 pthread_mutex_unlock(&settle_gate_mu);
 pthread_mutex_lock(&mock_mu);
 settles++;*retired=0;if(settle_leaves)probe_state=settle_leaves;
 uint32_t shard=efs_kv_lane_shard(t[0].ino,t[0].ci%EFS_META_LANES);
 for(uint32_t i=0;i<n;i++){
  assert(efs_kv_lane_shard(t[i].ino,t[i].ci%EFS_META_LANES)==shard);
  if(i)assert(t[i].id.seq>t[i-1].id.seq);
 }
 int rc=settle_rc;
 if(!rc){*retired=n<settle_cap?n:settle_cap;for(uint32_t i=0;i<*retired;i++)settled[nsettled++]=t[i].id.seq;}
 pthread_mutex_unlock(&mock_mu);
 return rc;
}
static unsigned batch_admits,batch_admitted,batch_settles,batch_settled,batch_clear_bit;
int efs_client_rpc_put_ticket_batch(const struct efs_put_ticket *t,uint32_t n,int settle,uint32_t *mask)
{
 if(settle){
  pthread_mutex_lock(&settle_gate_mu);
  if(hold_settle){
   settle_entered=1;pthread_cond_broadcast(&settle_gate_cv);
   while(!release_settle)pthread_cond_wait(&settle_gate_cv,&settle_gate_mu);
  }
  pthread_mutex_unlock(&settle_gate_mu);
  if(settle_rc){*mask=0;return settle_rc;}
 }
 pthread_mutex_lock(&mock_mu);
 assert(n>=2 && n<=EFS_PUT_TICKET_BATCH_MAX);
 uint8_t g=efs_raft_shard_group(efs_kv_lane_shard(t[0].ino,t[0].ci%EFS_META_LANES));
 for(uint32_t i=0;i<n;i++){
  uint32_t sh=efs_kv_lane_shard(t[i].ino,t[i].ci%EFS_META_LANES);
  assert(efs_raft_shard_group(sh)==g);
  if(settle && i){
   uint32_t prev=efs_kv_lane_shard(t[i-1].ino,t[i-1].ci%EFS_META_LANES);
   assert(sh>prev || (sh==prev && t[i].id.seq>t[i-1].id.seq));
  }
 }
 *mask=(uint32_t)((1ull<<n)-1);
 if(batch_clear_bit){*mask&=~(1u<<(batch_clear_bit-1));batch_clear_bit=0;}
 if(settle){batch_settles++;for(uint32_t i=0;i<n;i++)if(*mask>>i&1){batch_settled++;settled[nsettled++%64]=t[i].id.seq;}}
 /* K171: the sender's batch has a record the queued can follow, and its RPC keeps
  * the bounds this thread had without one. */
 else{batch_admits++;batch_admitted+=n;assert(efs_wait_current() && efs_client_rpc_bounded()==(deadline!=0));}
 pthread_mutex_unlock(&mock_mu);
 return EFS_OK;
}
void efs_client_stripe_closed(const struct efs_put_ticket *t){assert(t && t->object);}
int efs_client_put_referenced(efs_ino_t ino,uint32_t ci,uint64_t object){(void)ino;(void)ci;return object==referenced_object;}
int efs_client_put_held(efs_ino_t ino,uint32_t ci,uint64_t object){(void)ino;(void)ci;return object==held_object;}
/* K531: the live count per stream against a walk of the ledger, after each way a ticket enters or leaves. */
#ifdef EFS_PUT_STREAM_CHECK
uint32_t efs_put_stream_count_diff(void);
#define COUNTS() do{uint32_t d=efs_put_stream_count_diff();if(d){fprintf(stderr,"K531: %u streams miscounted at line %d\n",d,__LINE__);abort();}}while(0)
#else /* the tests that reuse this source */
#define COUNTS() ((void)0)
#endif
static const efs_node_id_t nodes[3]={1,2,3};
static uint8_t cks[3][EFS_SUM_SIZE];
static int admit(uint32_t ci,struct efs_put_ticket *t){return efs_client_put_admit(4097,ci,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,t);}
/* K32: eight chunk jobs of one write, each on its own worker thread. */
static struct efs_put_admit_cohort cohort;
static pthread_mutex_t gate_mu=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t gate_cv=PTHREAD_COND_INITIALIZER;
static unsigned entered;
struct job{uint32_t ci;struct efs_put_ticket t;int rc;};
static void *job_main(void *arg)
{
 struct job *j=arg;
 efs_client_put_cohort_enter(&cohort);
 pthread_mutex_lock(&gate_mu);entered++;pthread_cond_broadcast(&gate_cv);
 while(entered<8)pthread_cond_wait(&gate_cv,&gate_mu);
 pthread_mutex_unlock(&gate_mu);
 j->rc=admit(j->ci,&j->t);
 efs_client_put_cohort_leave();
 return NULL;
}
static void write8(uint32_t ci0,struct job *jobs)
{
 pthread_t th[8];entered=0;
 for(unsigned i=0;i<8;i++){jobs[i].ci=ci0+i;assert(!pthread_create(&th[i],NULL,job_main,&jobs[i]));}
 for(unsigned i=0;i<8;i++)pthread_join(th[i],NULL);
 assert(!cohort.running);
}
static void *settler(void *unused)
{(void)unused;settler_rc=efs_client_put_settle();return NULL;}
/* The real ledger has released its lock for a SETTLE RPC. A newer PUT on
 * that same stream becomes landed while the older acknowledgement is held.
 * Only the exact acknowledged snapshot may be forgotten; an unknown reply
 * must retain both tickets for the next pass. No private ledger fields. */
static void settle_races_new_landed_put(int unknown)
{
 struct efs_put_ticket old,newer;
 assert(!admit(56,&old));efs_client_put_release(old.id.seq,0);
 hold_settle=1;settle_entered=release_settle=0;settle_rc=unknown?EFS_ERR_NET:0;
 pthread_t thread;assert(!pthread_create(&thread,NULL,settler,NULL));
 pthread_mutex_lock(&settle_gate_mu);
 struct timespec end;clock_gettime(CLOCK_REALTIME,&end);end.tv_sec+=5;
 while(!settle_entered)assert(!pthread_cond_timedwait(&settle_gate_cv,&settle_gate_mu,&end));
 pthread_mutex_unlock(&settle_gate_mu);
 assert(!admit(56,&newer));assert(newer.id.seq>old.id.seq);
 referenced_object=newer.object;efs_client_put_release(newer.id.seq,1);
 assert(efs_client_put_outstanding()==2);
 assert(efs_client_put_terminal(4097,7,56,newer.object)==EFS_ERR_BUSY);
 pthread_mutex_lock(&settle_gate_mu);release_settle=1;
 pthread_cond_broadcast(&settle_gate_cv);pthread_mutex_unlock(&settle_gate_mu);
 assert(!pthread_join(thread,NULL));hold_settle=0;
 assert(settler_rc==(unknown?EFS_ERR_NET:0));
 assert(efs_client_put_outstanding()==(unknown?2u:1u));
 settle_rc=0;assert(!efs_client_put_settle() && efs_client_put_outstanding()==1);
 efs_client_put_done(4097,56,old.object); /* stale completion cannot own the new object */
 assert(efs_client_put_retry_admitted(4097,56,newer.object,newer.id.seq)==1);
 referenced_object=0;assert(!efs_client_put_settle() && !efs_client_put_outstanding());
}
/* The multi-stream reply is in shard order. During its RPC, append both
 * an active PUT and a landed/referenced PUT; neither belongs to that ACK. */
static void batch_settle_races_new_puts(int unknown)
{
 struct efs_put_ticket old[2],active,landed;
 uint32_t ci=1,sh=efs_kv_lane_shard(4097,0);
 while(efs_kv_lane_shard(4097,ci)==sh ||
       efs_raft_shard_group(efs_kv_lane_shard(4097,ci))!=efs_raft_shard_group(sh))ci++;
 assert(ci<EFS_META_LANES);
 assert(!admit(0,&old[0]) && !admit(ci,&old[1]));
 for(unsigned i=0;i<2;i++)efs_client_put_release(old[i].id.seq,0);
 hold_settle=1;settle_entered=release_settle=0;settle_rc=unknown?EFS_ERR_NET:0;
 pthread_t thread;assert(!pthread_create(&thread,NULL,settler,NULL));
 pthread_mutex_lock(&settle_gate_mu);
 struct timespec end;clock_gettime(CLOCK_REALTIME,&end);end.tv_sec+=5;
 while(!settle_entered)assert(!pthread_cond_timedwait(&settle_gate_cv,&settle_gate_mu,&end));
 pthread_mutex_unlock(&settle_gate_mu);
 assert(!admit(0,&active) && !admit(ci,&landed));
 referenced_object=landed.object;efs_client_put_release(landed.id.seq,1);
 assert(efs_client_put_outstanding()==4);
 pthread_mutex_lock(&settle_gate_mu);release_settle=1;
 pthread_cond_broadcast(&settle_gate_cv);pthread_mutex_unlock(&settle_gate_mu);
 assert(!pthread_join(thread,NULL));hold_settle=0;
 assert(settler_rc==(unknown?EFS_ERR_NET:0));
 assert(efs_client_put_outstanding()==(unknown?4u:2u));
 assert(efs_client_put_terminal(4097,7,0,active.object)==EFS_ERR_BUSY);
 assert(efs_client_put_terminal(4097,7,ci,landed.object)==EFS_ERR_BUSY);
 settle_rc=0;assert(!efs_client_put_settle() && efs_client_put_outstanding()==2);
 efs_client_put_release(active.id.seq,0);referenced_object=0;
 assert(!efs_client_put_settle() && !efs_client_put_outstanding());
}
int main(void){
 g_client.node_count=4;g_client.export_id=1;for(unsigned i=0;i<4;i++)g_client.nodes[i].id=i+1;
 for(unsigned i=0;i<3;i++)memset(cks[i],i+1,EFS_SUM_SIZE);
 struct efs_put_ticket a,b,c,d,e;
 /* A deleted or unresolvable file admits nothing and records nothing. */
 assert(efs_client_put_admit(4098,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&a)==EFS_ERR_PROTO);
 assert(!efs_client_put_outstanding());
 gen_rc=EFS_ERR_NOT_FOUND;assert(admit(0,&a)==EFS_ERR_NOT_FOUND && !efs_client_put_outstanding());gen_rc=0; COUNTS();
 /* Admission: one FileID lookup per inode; the lane shard admits the
  * session before ADMIT, and again after an UNREGISTERED refusal. */
 unregistered=1;assert(!admit(0,&a) && admits==2 && sessions==2);
 /* A ticket never offered to a server (session refused) needs no settle. */
 session_rc=EFS_ERR_FENCED;assert(admit(5,&e)==EFS_ERR_FENCED && admits==2 && efs_client_put_outstanding()==1);session_rc=0; COUNTS();
 assert(!admit(1,&b));assert(gen_rpcs==3);
 struct efs_meta_pub p={.ino=4097,.inode_gen=7,.chunk_index=0,.coding_profile_id=EFS_META_PROFILE_K2F1,.fresh_object=1,.ticketed=1,.put_fragment_len=32,.put_member_mask=15};
 p.put_id=a.id;p.publication_id=a.id;p.candidate_gen=a.object;memcpy(p.ch.nodes,nodes,sizeof(nodes));memcpy(p.ch.checksums,cks,sizeof(cks));
 struct efs_put_ticket want;assert(!efs_put_ticket_from_pub(&p,&want) && !memcmp(&want,&a,sizeof(a)));
 /* A lost admission reply is retained and settled later, never forgotten. */
 admit_lost=1;assert(admit(0,&c)==EFS_ERR_NET);admit_lost=0;
 assert(efs_client_put_outstanding()==3); COUNTS();
 /* Nothing is settled while PUTs are in flight ("putting"). */
 assert(!efs_client_put_settle());assert(!settles);
 /* a landed and is still named by a table; b landed, then was superseded. */
 referenced_object=a.object;
 efs_client_put_release(a.id.seq,1);efs_client_put_release(b.id.seq,1);
 efs_client_put_done(4097,1,b.object);
 /* Streams: ci 0 (a, c) and ci 1 (b) are different lanes. a is live and
  * heads its stream, so c waits; b settles alone. */
 assert(efs_kv_lane_shard(4097,0)!=efs_kv_lane_shard(4097,1));
 assert(!efs_client_put_settle());
 assert(nsettled==1 && settled[0]==b.id.seq && efs_client_put_outstanding()==2); COUNTS();
 /* The table drops a (REPORT confirmed): sweep marks it done, then a and c
  * settle in one ordered batch. */
 referenced_object=0;
 assert(!efs_client_put_settle());
 assert(nsettled==3 && settled[1]==a.id.seq && settled[2]==c.id.seq && !efs_client_put_outstanding()); COUNTS();
 /* A partial retirement keeps the remainder, in order, for the next pass. */
 assert(!admit(2,&d) && !admit(2,&e));
 efs_client_put_release(d.id.seq,0);efs_client_put_release(e.id.seq,0);
 settle_cap=1;unsigned before=settles;
 assert(!efs_client_put_settle());
 assert(nsettled==5 && settled[3]==d.id.seq && settled[4]==e.id.seq && settles==before+2); COUNTS();
 settle_cap=EFS_PUT_TICKET_SETTLE_MAX;
 /* A refused settle (fenced mount) keeps the ticket for the collector. */
 assert(!admit(3,&a));efs_client_put_release(a.id.seq,0);
 settle_rc=EFS_ERR_FENCED;assert(efs_client_put_settle()==EFS_ERR_FENCED && efs_client_put_outstanding()==1); COUNTS();
 settle_rc=0;assert(!efs_client_put_settle() && !efs_client_put_outstanding());
 /* A stale admission is released as done, then settled (abandoned). */
 admit_rc=EFS_ERR_STALE;assert(admit(4,&a)==EFS_ERR_STALE && efs_client_put_outstanding()==1);admit_rc=0;
 assert(!efs_client_put_settle() && !efs_client_put_outstanding()); COUNTS();
 /* K133: the member's stream floor refuses a PUT of seq <= the floor, so a ticket may
  * be retired (and an orphan record written for it) only when no PUT of its own, or of
  * an earlier ticket of its stream, is still running. A done ticket waits behind an
  * earlier one of the same lane stream whose PUT call has not returned ("putting"): the
  * client never settles over its own in-flight PUT, and a refusal can reach no caller. */
 {
  struct efs_put_ticket early,later;
  assert(!admit(6,&early) && !admit(6,&later));     /* one lane stream: ci 6 */
  efs_client_put_release(later.id.seq,0);           /* later: given up, done */
  unsigned s1=settles,n1=nsettled;
  assert(!efs_client_put_settle() && settles==s1 && nsettled==n1 && efs_client_put_outstanding()==2);
  efs_client_put_release(early.id.seq,0);           /* the earlier PUT call returned */
  assert(!efs_client_put_settle() && !efs_client_put_outstanding());
  assert(settled[n1]==early.id.seq && settled[n1+1]==later.id.seq); /* in sequence order */
 }

 /* K32: one write's eight admissions are one ADMIT_BATCH per group (four
  * chunks each: adjacent chunks alternate groups), no single ADMIT. */
 unsigned g0=0;for(unsigned i=0;i<8;i++)g0+=efs_raft_shard_group(efs_kv_lane_shard(4097,8+i))==0;
 assert(g0==4);
 struct job jobs[8];unsigned singles=admits;
 write8(8,jobs);
 for(unsigned i=0;i<8;i++)assert(!jobs[i].rc && jobs[i].t.ci==8+i);
 assert(batch_admits==2 && batch_admitted==8 && admits==singles);
 /* Settle: eight one-ticket streams, two groups: two SETTLE_BATCH entries. */
 for(unsigned i=0;i<8;i++)efs_client_put_release(jobs[i].t.id.seq,0);
 unsigned s0=settles;
 assert(!efs_client_put_settle() && !efs_client_put_outstanding());
 assert(batch_settles==2 && batch_settled==8 && settles==s0);
 /* A ticket the batch did not admit is resolved by the single ADMIT. */
 batch_clear_bit=2;write8(16,jobs);
 for(unsigned i=0;i<8;i++)assert(!jobs[i].rc);
 assert(batch_admits==4 && batch_admitted==16 && admits==singles+1);
 /* A clear settle bit keeps that ticket for the next pass (alone: single). */
 for(unsigned i=0;i<8;i++)efs_client_put_release(jobs[i].t.id.seq,0);
 batch_clear_bit=1;s0=settles;
 assert(!efs_client_put_settle() && !efs_client_put_outstanding());
 assert(batch_settles==4 && batch_settled==15 && settles==s0+1);
 /* Only done, no-longer-putting, exact FileID tickets may be settled by
  * fsync. An unknown ticket or lost SETTLE never establishes authority. */
 struct efs_put_ticket abandoned;
 assert(!admit(48,&abandoned));
 assert(efs_client_put_terminal(4097,7,48,abandoned.object)==EFS_ERR_BUSY);
 efs_client_put_release(abandoned.id.seq,1);
 assert(efs_client_put_terminal(4097,7,48,abandoned.object)==EFS_ERR_BUSY);
 efs_client_put_done(4097,48,abandoned.object);
 assert(efs_client_put_terminal(4097,8,48,abandoned.object)==EFS_ERR_NOT_FOUND);
 settle_rc=EFS_ERR_NET;
 assert(efs_client_put_terminal(4097,7,48,abandoned.object)==EFS_ERR_NET);
 settle_rc=EFS_ERR_BUSY;probe_state=EFS_PUT_TICKET_ADMITTED;
 assert(efs_client_put_terminal(4097,7,48,abandoned.object)==EFS_ERR_BUSY);
 probe_state=EFS_PUT_TICKET_REJECTED;
 assert(!efs_client_put_terminal(4097,7,48,abandoned.object));
 settle_rc=0;
 assert(!efs_client_put_terminal(4097,7,48,abandoned.object));
 assert(!efs_client_put_settle() && !efs_client_put_outstanding());
 probe_state=EFS_PUT_TICKET_ADMITTED;
 struct efs_put_ticket retained;
 assert(!admit(48,&retained));
 unsigned probe_before=probes;
 assert(!efs_client_put_retry_admitted(4097,48,retained.object,retained.id.seq)&&probes==probe_before); /* putting */
 assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_IO&&probes==probe_before); /* K225: putting */
 efs_client_put_release(retained.id.seq,1);referenced_object=retained.object;
 assert(efs_client_put_retry_admitted(4097,48,retained.object,retained.id.seq)==1&&probes==probe_before+1);
 assert(!efs_client_put_retry_admitted(4097,49,retained.object,retained.id.seq)&&probes==probe_before+1);
 probe_rc=EFS_ERR_NET;
 assert(efs_client_put_retry_admitted(4097,48,retained.object,retained.id.seq)==EFS_ERR_NET && efs_client_put_outstanding()==1);
 probe_rc=0;assert(efs_client_put_retry_admitted(4097,48,retained.object,retained.id.seq)==1); /* lost status did not release ownership */
 probe_rc=EFS_ERR_NOT_FOUND;
 assert(!efs_client_put_retry_admitted(4097,48,retained.object,retained.id.seq));
 probe_rc=0;probe_state=EFS_PUT_TICKET_PUBLISHED;
 assert(!efs_client_put_retry_admitted(4097,48,retained.object,retained.id.seq));
 /* Physical removal and closed-description checks live in the callback.
  * Here the exact ledger ticket independently needs a positive rejection. */
 struct efs_unknown_report removed={.ino=retained.ino,.generation=retained.inode_gen,
     .grant=retained.delegation_grant,.session=retained.id,.object=retained.object,
     .put_sequence=retained.id.seq,.ci=retained.ci};
 unsigned unchanged_settles=settles;
 probe_state=EFS_PUT_TICKET_REJECTED;
 assert(efs_client_put_rejected(&removed));
 for(unsigned field=0;field<8;field++){
    struct efs_unknown_report changed=removed;
    switch(field){
    case 0: changed.ino++;break;
    case 1: changed.generation++;break;
    case 2: changed.grant++;break;
    case 3: changed.session.session_epoch++;break;
    case 4: changed.session.client_uuid[0]++;break;
    case 5: changed.object++;break;
    case 6: changed.put_sequence++;break;
    case 7: changed.ci++;break;
    }
    unsigned before=probes;
    assert(!efs_client_put_rejected(&changed)&&probes==before);
 }
 uint32_t other_verdicts[]={EFS_PUT_TICKET_ADMITTED,EFS_PUT_TICKET_PUBLISHED,EFS_PUT_TICKET_RETIRED,0};
 for(unsigned i=0;i<sizeof(other_verdicts)/sizeof(*other_verdicts);i++){
    probe_state=other_verdicts[i];
    assert(!efs_client_put_rejected(&removed));
 }
 probe_state=EFS_PUT_TICKET_REJECTED;probe_rc=EFS_ERR_NOT_FOUND;
 assert(!efs_client_put_rejected(&removed));
 probe_rc=EFS_ERR_NET;assert(!efs_client_put_rejected(&removed));
 assert(settles==unchanged_settles&&efs_client_put_outstanding()==1);
 probe_rc=0;
 /* K225: what the classifier asks of a record the row no longer shows: stored or not, never an inference */
 probe_state=EFS_PUT_TICKET_PUBLISHED;probe_before=probes;
 assert(efs_client_put_published(4097,48,retained.object,retained.id.seq)==1&&probes==probe_before+1);
 assert(!efs_client_put_published(4097,49,retained.object,retained.id.seq)&&probes==probe_before+1); /* not its chunk: no read */
 probe_state=EFS_PUT_TICKET_ADMITTED;assert(!efs_client_put_published(4097,48,retained.object,retained.id.seq));
 probe_state=EFS_PUT_TICKET_REJECTED;assert(!efs_client_put_published(4097,48,retained.object,retained.id.seq));
 probe_rc=EFS_ERR_NET;assert(efs_client_put_published(4097,48,retained.object,retained.id.seq)==EFS_ERR_NET);
 probe_rc=EFS_ERR_NOT_FOUND;assert(!efs_client_put_published(4097,48,retained.object,retained.id.seq));
 probe_rc=0;
 probe_state=EFS_PUT_TICKET_ADMITTED;probe_done=1;
 assert(!efs_client_put_retry_admitted(4097,48,retained.object,retained.id.seq)); /* owner changed during RPC */
 /* K225: the verdict of a ticket still held, also once it is marked done: 1 stored, 0 not, an unread one is the error */
 probe_done=0;probe_before=probes;probe_state=EFS_PUT_TICKET_PUBLISHED;unsigned settles_before=settles;
 assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==1&&probes==probe_before+1);
 assert(efs_client_put_verdict(4097,49,retained.object,retained.id.seq)==EFS_ERR_IO&&probes==probe_before+1); /* another chunk's */
 probe_state=EFS_PUT_TICKET_REJECTED;assert(!efs_client_put_verdict(4097,48,retained.object,retained.id.seq));
 probe_rc=EFS_ERR_NET;assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_NET);
 probe_rc=EFS_ERR_NOT_FOUND;assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_NOT_FOUND);
 probe_rc=0;assert(settles==settles_before); /* only an admitted one is rejected */
 /* K225: RETIRED and an unknown ticket are no verdict (a read shows neither): the round's error, never "not stored" */
 probe_state=EFS_PUT_TICKET_RETIRED;assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_IO);
 probe_state=0;assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_IO);
 /* a fragment sweep's close of a ticket a chunk still waits on settles nothing */
 held_object=retained.object;probe_state=EFS_PUT_TICKET_PUBLISHED;
 assert(efs_client_put_terminal(4097,retained.inode_gen,48,retained.object)==EFS_ERR_BUSY&&settles==settles_before);
 held_object=0;probe_state=EFS_PUT_TICKET_REJECTED;
 /* a done ticket whose verdict is awaited is not settled by a pass */
 held_object=retained.object;assert(!efs_client_put_settle()&&settles==settles_before&&efs_client_put_outstanding()==1);
 /* rejected: it reads back as rejected or, if the record was applied first, published; a failed reject is no verdict */
 settle_leaves=EFS_PUT_TICKET_REJECTED;assert(!efs_client_put_verdict(4097,48,retained.object,retained.id.seq));
 settle_leaves=EFS_PUT_TICKET_PUBLISHED;probe_state=EFS_PUT_TICKET_ADMITTED;
 assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==1);
 settle_leaves=0;probe_state=EFS_PUT_TICKET_ADMITTED;
 /* a staged publication of the chunk keeps the host from rejecting: ask again until it resolves, never end the call */
 efs_client_rpc_set_deadline_ms(1);
 {unsigned before=settles;resolves_in=4;deadline_after=100;deadline_calls=0;
  assert(!efs_client_put_verdict(4097,48,retained.object,retained.id.seq)&&settles==before+4&&!resolves_in);}
 probe_state=EFS_PUT_TICKET_ADMITTED;deadline_after=3;deadline_calls=0;
 assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_BUSY); /* the deadline ends it, not a guess */
 /* no deadline at all: one refusal ends it, nothing can end the asking else */
 {unsigned before=settles;efs_client_rpc_set_deadline_ms(0);probe_state=EFS_PUT_TICKET_ADMITTED;deadline_after=0;
  assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_BUSY&&settles==before+1);}
 /* a caller killed during the asking (its wait record cancelled) ends it too, though its deadline is far */
 {unsigned before=settles;struct efs_wait_scope sc;efs_client_rpc_set_deadline_ms(1);probe_state=EFS_PUT_TICKET_ADMITTED;
  efs_wait_scope_enter(&sc,0);efs_wait_cancel(efs_wait_record());
  assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_BUSY&&settles==before+1);
  efs_wait_scope_leave(&sc);}
 efs_client_rpc_set_deadline_ms(1);deadline_after=0;
 settle_rc=EFS_ERR_NET;assert(efs_client_put_verdict(4097,48,retained.object,retained.id.seq)==EFS_ERR_NET);
 /* the ticket stays on the ledger, unretired: a later ask reads the same verdict */
 settle_rc=0;probe_state=EFS_PUT_TICKET_REJECTED;assert(efs_client_put_outstanding()==1&&!efs_client_put_verdict(4097,48,retained.object,retained.id.seq));
 held_object=0;probe_state=EFS_PUT_TICKET_ADMITTED;settle_leaves=0;
 assert(!efs_client_put_settle());
 puts("owned retry: exact ADMITTED ticket, no putting/done/wrong tuple reuse, unknown status retains, concurrent done rechecked PASS");
 settle_races_new_landed_put(0);settle_races_new_landed_put(1);
 puts("settle/PUT race: exact old ACK, unknown reply retention, newer landed owner survives PASS");
 batch_settle_races_new_puts(0);batch_settle_races_new_puts(1);
 puts("batch settle/PUT race: exact ACK and lost reply, newer active/landed PUTs survive PASS");
 efs_client_put_settle_stop(); COUNTS();
 /* K122 S-4: the snapshot order belongs to this admission only. An admission that returns before a ticket
  * exists (unresolvable file) must not leave it for the next job on the thread. */
 efs_put_snap_order=777;assert(efs_client_put_admit(4098,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&a)==EFS_ERR_PROTO && !efs_put_snap_order);
 efs_put_snap_order=777;assert(!admit(30,&a) && a.order==777 && !efs_put_snap_order);
 assert(!admit(31,&a) && a.order==0);
 /* OPEN's confirmed immutable FileID avoids the first PUT lookup, while
  * admission remains mandatory and its negative verdict is preserved. */
 unsigned before_gen=gen_rpcs, before_admit=admits;
 efs_client_put_fileid_note(6001,7);
 gen_rc=EFS_ERR_IO;
 assert(!efs_client_put_admit(6001,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&b));
 assert(b.inode_gen==7 && gen_rpcs==before_gen && admits==before_admit+1);
 admit_rc=EFS_ERR_STALE;
 assert(efs_client_put_admit(6001,1,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&c)==EFS_ERR_STALE);
 assert(gen_rpcs==before_gen && admits==before_admit+2);admit_rc=0;
 /* A newer confirmed identity replaces the slot but is not authority:
  * even that exact generation must still survive server admission. */
 efs_client_put_fileid_note(6001,8);expected_gen=8;admit_rc=EFS_ERR_STALE;
 assert(efs_client_put_admit(6001,2,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&c)==EFS_ERR_STALE);
 assert(gen_rpcs==before_gen && admits==before_admit+3);admit_rc=0;expected_gen=7;
 /* Direct-map eviction only loses the optimization: exact inode tags
  * prevent another inode's generation from becoming this one's FileID. */
 uint64_t collision=6002;
 while(((collision*0x9E3779B97F4A7C15ull)>>52)!=((6001ull*0x9E3779B97F4A7C15ull)>>52))collision++;
 efs_client_put_fileid_note(collision,7);
 assert(efs_client_put_admit(6001,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&c)==EFS_ERR_IO);
 assert(gen_rpcs==++before_gen);
 /* Zero identities cannot seed; a different inode still resolves normally. */
 efs_client_put_fileid_note(6002,0);efs_client_put_fileid_note(0,7);
 assert(efs_client_put_admit(6002,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&c)==EFS_ERR_IO);
 assert(gen_rpcs==before_gen+1);gen_rc=0;
 puts("confirmed OPEN FileID reuse: no redundant lookup, admission refusal preserved PASS");
 /* K171: a cancelled caller (its process is being killed) does not pause and ask again. */
 {struct efs_wait_scope s;efs_wait_scope_enter(&s,0);efs_wait_cancel(efs_wait_record());
  unsigned before=admits;admit_rc=EFS_ERR_BUSY;
  assert(admit(60,&c)==EFS_ERR_BUSY);
  assert(admits==before+1);admit_rc=0;efs_wait_scope_leave(&s);}
#ifdef EFS_WAIT_HOOKS
 efs_client_rpc_set_deadline_ms(0); /* left at 1 ms by a case above */
 /* K397: the exchange that ends the operation's budget with nothing moved is the last one, with no pause. */
 {fake_now=efs_wait_now_ms();struct efs_wait_scope s;efs_wait_scope_enter(&s,0);
  unsigned before=admits,slept0=pauses;admit_rc=EFS_ERR_BUSY;stall_next=1;
  assert(admit(60,&c)==EFS_ERR_BUSY);
  printf("after the stalled end: %u exchanges, %u pauses\n",admits-before-1,pauses-slept0);
  assert(admits==before+1 && pauses==slept0);
  admit_rc=0;efs_wait_scope_leave(&s);fake_now=0;}
#endif
 /* A rebase retains the grant of the refused snapshot through the
  * replacement ticket, even when the same mount is offered the file again. */
 struct efs_chunk_rec source={.ino=4097,.chunk_index=61,.file_generation=7,.delegation_grant=11};
 g_client.delegation_grant=file_grant;efs_replay_source=&source;
 unsigned old_admits=admits;
 current_grant=15;assert(admit(61,&c)==EFS_ERR_DELEGATION && admits==old_admits);
 current_grant=0;assert(admit(61,&c)==EFS_ERR_DELEGATION && admits==old_admits);
 source.delegation_grant=0;current_grant=11;
 assert(admit(61,&c)==EFS_ERR_DELEGATION && admits==old_admits);
 source.delegation_grant=11;source.file_generation=6;
 assert(admit(61,&c)==EFS_ERR_DELEGATION && admits==old_admits);
 source.file_generation=7;assert(!admit(61,&c) && c.delegation_grant==11);
 efs_replay_source=NULL;
 /* K397: a grant that could not be confirmed admits nothing. */
 old_admits=admits;grant_rc=EFS_ERR_BUSY;assert(admit(61,&c)==EFS_ERR_BUSY && admits==old_admits);
 grant_rc=EFS_OK;g_client.delegation_grant=NULL;
 COUNTS();
 puts("K13 ticket ledger: FileID binding, admission before PUT, lost/stale admission retention, putting protection, sweep, ordered per-stream batched settle, partial and fenced retirement; K32 cohort ADMIT_BATCH per group, single-ADMIT fallback, multi-stream SETTLE_BATCH PASS");
 return 0;
}
'''
# Link the tested owners and their real common helpers directly. This test
# must not require a prebuilt, possibly differently instrumented libefs.a.
sources = [os.environ.get('EFS_PUT_OWNER_SOURCE', 'src/client/put_ticket_owner.c'), 'src/meta/put_ticket.c', 'src/kv/kv_key.c',
           'src/common/publication.c', 'src/common/checksum.c',
           'src/sim/opid.c', 'src/client/stop_phase.c', 'src/client/progress.c',
           'deps/blake3/blake3.c', 'deps/blake3/blake3_dispatch.c',
           'deps/blake3/blake3_portable.c']
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
         '-I'+str(root/'include'), '-I'+str(root/'src/client'),
         '-I'+str(root/'deps/blake3'), '-DEFS_PUT_ADMIT_LINGER_US=20000000u',
         '-DEFS_WAIT_HOOKS', '-Dusleep=test_usleep', '-DEFS_PUT_STREAM_CHECK',
         '-DBLAKE3_NO_SSE2', '-DBLAKE3_NO_SSE41', '-DBLAKE3_NO_AVX2',
         '-DBLAKE3_NO_AVX512', '-DBLAKE3_USE_NEON=0',
         '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-put-owner-') as d:
 p=Path(d)/'test.c';p.write_text(code);(Path(d)/'linehooks.h').write_text(linehooks.C)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+flags+
                [str(p)]+[str(root/f) for f in sources]+
                [gc,'-pthread','-lm','-o',str(p.with_suffix(''))],check=True)
 subprocess.run(wrap()+[str(p.with_suffix(''))],check=True)

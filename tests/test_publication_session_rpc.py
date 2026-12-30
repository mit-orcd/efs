#!/usr/bin/env python3
"""Run production mount-session start and per-shard admission (K5) with
ambiguity and fencing: the mount creates its own session once; admission never
creates one, and an owner that lost or moved past the epoch fences the mount."""
from pathlib import Path
import os,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
s=(root/'src/client/inode_rpc.c').read_text()
a=s.index('static int rpc_mkfs_exchange(')
b=s.index('/* Production ownership primitive:',a)
code=r'''
#include "efs/protocol.h"
static void vic_mut(uint64_t i) __attribute__((unused));static void vic_mut(uint64_t i){(void)i;}
static void vic_note(const struct efs_inode *n) __attribute__((unused));static void vic_note(const struct efs_inode *n){(void)n;}
#include "efs/meta_cmd.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include "efs/session.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <pthread.h>
#include <time.h>
#ifndef CLOCK_BOOTTIME /* the Mac run */
#define CLOCK_BOOTTIME CLOCK_MONOTONIC
#endif
#include <errno.h>
#include <unistd.h>
static __thread int awaited;
static pthread_mutex_t opid_mu=PTHREAD_MUTEX_INITIALIZER;
static struct {uint8_t opid_uuid[EFS_OPID_UUID_LEN];uint32_t opid_epoch;int session_started,session_fenced;
 uint8_t append_session_shards[512];} g_client;
const char *efs_strerror(int rc){(void)rc;return "test";}
void efs_buf_pressure_progress(void){}
static int efs_client_publication_id(uint64_t sequence,struct efs_opid *out)
{memset(out,0,sizeof(*out));memcpy(out->client_uuid,g_client.opid_uuid,16);out->session_epoch=g_client.opid_epoch;out->seq=sequence;return EFS_OK;}
struct efs_conn {int unused;};static struct efs_conn connection;
static struct efs_opid identity;
static unsigned calls,stage,redirect,busy,drops,expired,malformed,fail_receive,creates;
static int concurrent_start;
static int failure,existing;static uint64_t query_salt;
static uint32_t routing,participant;
static uint8_t sent;
uint32_t efs_kv_session_shard(const uint8_t uuid[EFS_OPID_UUID_LEN]){assert(uuid[0]==9);return 31;}
static int efs_client_rpc_past_deadline(void){return expired;}
static uint64_t efs_client_rpc_deadline_ms(void){return 0;}
void efs_client_session_fence(int rc);
static efs_node_id_t asked; /* the member the next reply comes from */
static int ping_pong,hint;static efs_node_id_t dead_member; /* the hint a redirect carries; ping_pong: the other of members 1 and 3 */
static struct efs_conn *efs_client_conn_get(efs_node_id_t n){assert(n==1||n==3);asked=n;return &connection;}
static efs_node_id_t down_member; /* K232: the member the client marked down */
static int efs_client_node_is_down(efs_node_id_t n){return down_member && n==down_member;}
/* K34: a failed exchange re-picks a voter (skip the one that failed). */
static unsigned peer_retries;
static struct efs_conn *raft_voter_conn_skip(uint32_t shard,efs_node_id_t *nid,efs_node_id_t skip)
{routing=shard;(void)skip;*nid=asked=1;return &connection;}
static void rpc_retry_peer(uint32_t shard,efs_node_id_t nid,efs_node_id_t *target,efs_node_id_t *skip,int failed)
{(void)shard;(void)failed;*target=0;*skip=nid;peer_retries++;}
static void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;drops++;}
static void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
static struct efs_conn *raft_voter_conn_skip(uint32_t shard,efs_node_id_t *nid,efs_node_id_t skip);
static struct efs_conn *rpc_hint_or_voter(uint32_t shard, efs_node_id_t *target, efs_node_id_t skip, efs_node_id_t *nid)
{
    if (*target && efs_client_node_is_down(*target))
        *target = 0;
    *nid = *target;
    return *target ? efs_client_conn_get(*target) : raft_voter_conn_skip(shard, nid, skip);
}
static unsigned pauses,first_pause;
static int rpc_writer_retry_pause(unsigned n){if(!pauses++)first_pause=n;return EFS_OK;}
static unsigned leader_notes;static efs_node_id_t noted_leader;
static void rpc_note_leader(uint8_t g,efs_node_id_t n){assert(g==0 || g==2);leader_notes++;noted_leader=n;}
static void rpc_forget_leader(uint8_t g,efs_node_id_t n,efs_node_id_t h){(void)g;(void)n;(void)h;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t type,const void *data,uint32_t n)
{
 (void)c;assert(type==EFS_MSG_RAFT_MKFS);const uint8_t *b=data;
 sent=b[2];assert(b[1]==EFS_MD_CMD_SESSION && !memcmp(b+3,identity.client_uuid,16));
 assert(!sent || sent==EFS_MD_SESS_CREATE || (sent==EFS_MD_SESS_REGISTER_ESTABLISH && stage==1) || sent==stage+1 || (stage==2 && sent==EFS_MD_SESS_ESTABLISH));
 assert(n==(!sent || sent==EFS_MD_SESS_CREATE?23:27));
 uint32_t shard=(sent==EFS_MD_SESS_ESTABLISH || sent==EFS_MD_SESS_REGISTER_ESTABLISH)?participant:efs_kv_session_shard(identity.client_uuid);
 assert(b[0]==efs_raft_shard_group(shard) && routing==shard);
 /* GET names the participant (admission) or the owner shard (mount start). */
 assert(b[19]==0 && b[20]==0 && b[21]==0 && (sent ? b[22]==1 : (b[22]==participant || b[22]==31)));
 if(n==27)assert(b[23]==0 && b[24]==0 && b[25]==0 && b[26]==participant);
 calls++;return 0;
}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *type,void **out,uint32_t *n)
{
 assert(awaited==1);awaited=0;   /* K106: exactly one node-waiter verdict per session command, before its receive */
 if(concurrent_start)usleep(20000);
 (void)c;if(dead_member && asked==dead_member){*type=0;*n=0;*out=NULL;return 1;} /* a stopped member: the exchange is lost */
 struct efs_msg_raft_mkfs_reply r={.leader_hint=-1};
 if(redirect){redirect--;r.rc=EFS_ERR_NOT_PRIMARY;r.leader_hint=ping_pong?(asked==1?2:0):hint;}
 else if(busy){busy--;r.rc=EFS_ERR_BUSY;}
 else if(failure)r.rc=failure;
 else if(!fail_receive) {
  if(!sent) {
   if(!existing)r.rc=EFS_ERR_NOT_FOUND;
   else {r.salt=query_salt;if((uint32_t)r.salt==1 && ((r.salt>>32)&255u)==EFS_SESSION_ACTIVE)stage=r.salt&(1ull<<40)?2:1;}
  } else if(sent==EFS_MD_SESS_REGISTER_ESTABLISH)stage=3;
  else if(sent==EFS_MD_SESS_CREATE){creates++;existing=1;query_salt=1|((uint64_t)EFS_SESSION_ACTIVE<<32);}
  else stage++;
 }
 *type=EFS_MSG_RAFT_MKFS_REPLY;*n=sizeof(r)-malformed;*out=malloc(sizeof(r));memcpy(*out,&r,sizeof(r));
 if(fail_receive){fail_receive--;return 1;}
 return 0;
}
''' + 'static void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;awaited++;}\n' + s[a:b] + r'''
static void reset(void){calls=stage=redirect=busy=drops=expired=malformed=fail_receive=creates=0;failure=existing=0;query_salt=0;participant=18;fake_scope=fake_stall=fake_events=0;
 pauses=first_pause=0;ping_pong=dead_member=down_member=0;hint=2;
 g_client.session_started=1;g_client.session_fenced=0;}
#define ACTIVE1 (1|((uint64_t)EFS_SESSION_ACTIVE<<32))
static void *start_worker(void *arg){(void)arg;return (void *)(intptr_t)efs_client_session_check();}
int main(void)
{
 identity.client_uuid[0]=9;identity.session_epoch=1;
 memcpy(g_client.opid_uuid,identity.client_uuid,16);g_client.opid_epoch=1;
 /* Mount start: absent owner row -> one CREATE, then ACTIVE at our epoch. */
 reset();g_client.session_started=0;concurrent_start=1;
 pthread_t starters[16];
 for(unsigned i=0;i<16;i++)assert(!pthread_create(&starters[i],NULL,start_worker,NULL));
 for(unsigned i=0;i<16;i++){void *rc;assert(!pthread_join(starters[i],&rc)&&!(intptr_t)rc);}
 assert(creates==1&&calls==3&&g_client.session_started);concurrent_start=0;
 reset();g_client.session_started=0;expired=1;
 assert(!pthread_mutex_lock(&session_start_mu));
 assert(efs_client_session_start()==EFS_ERR_BUSY&&!calls);
 assert(!pthread_mutex_unlock(&session_start_mu));
 reset();g_client.session_started=0;
 assert(efs_client_session_start()==EFS_OK && creates==1 && calls==3 && g_client.session_started && !g_client.session_fenced);
 assert(efs_client_session_start()==EFS_OK && calls==3); /* started once */
 reset();g_client.session_started=0;existing=1;query_salt=ACTIVE1;
 assert(efs_client_session_check()==EFS_OK && !creates && calls==1 && g_client.session_started);
 reset();g_client.session_started=0;existing=1;query_salt=2|((uint64_t)EFS_SESSION_ACTIVE<<32);
 assert(efs_client_session_start()==EFS_ERR_FENCED && !creates && g_client.session_fenced && !g_client.session_started);
 calls=0;assert(efs_client_session_check()==EFS_ERR_FENCED && !calls); /* latched: no RPC */
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_FENCED && !calls);
 /* Admission never creates a session: a lost owner row fences the mount. */
 reset();assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_FENCED && calls==1 && !creates && g_client.session_fenced);
 reset();participant=17;assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_FENCED && calls==1 && !creates);
 reset();existing=1;query_salt=ACTIVE1|(1ull<<40);
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==2 && stage==3);
 reset();existing=1;query_salt=ACTIVE1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==3 && stage==3);
 reset();participant=17;existing=1;query_salt=ACTIVE1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==2 && stage==3);
 reset();participant=17;existing=1;query_salt=ACTIVE1|(1ull<<40);
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==2 && stage==3);
 reset();existing=1;query_salt=2|((uint64_t)EFS_SESSION_ACTIVE<<32)|(1ull<<40);
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_FENCED && calls==1&&!stage && g_client.session_fenced);
 reset();existing=1;query_salt=1|((uint64_t)EFS_SESSION_FENCING<<32)|(1ull<<40);
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_BUSY && calls==1&&!stage && !g_client.session_fenced);
 reset();existing=1;query_salt=ACTIVE1|(1ull<<41);
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_PROTO && calls==1);
 reset();existing=1;query_salt=1|(3ull<<32);
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_PROTO && calls==1);
 reset();existing=1;query_salt=ACTIVE1;redirect=1;busy=1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==5 && stage==3);
 /* K232: in a scope a NOT_PRIMARY naming another member is followed with no pause; one
  * naming the refuser, or nobody, is paused on. */
 reset();existing=1;query_salt=ACTIVE1;redirect=1;fake_scope=1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==4 && !pauses);
 reset();existing=1;query_salt=ACTIVE1;redirect=1; /* no scope, no deadline: paced as before */
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==4 && pauses==1);
 reset();existing=1;query_salt=ACTIVE1;redirect=1;hint=0;fake_scope=1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==4 && pauses==1);
 reset();existing=1;query_salt=ACTIVE1;redirect=1;hint=-1;fake_scope=1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==4 && pauses==1);
 /* Two members naming each other: paced from the 16th attempt (K171) in a
  * scope; with no scope or deadline (mount startup) every attempt is paced as before. */
 reset();existing=1;query_salt=ACTIVE1;ping_pong=1;redirect=20;fake_scope=1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && calls==23 && pauses==5 && first_pause==15);
 reset();existing=1;query_salt=ACTIVE1;ping_pong=1;redirect=99;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_BUSY && calls==8 && pauses==8 && !stage);
 /* A stale hint to a stopped member: refusal and lost exchange alternate. With a scope only the lost exchanges pause
  * (attempts 1, 3, 5, 7); with none the refusals too, so the election is waited for as long as before. */
 reset();existing=1;query_salt=ACTIVE1;redirect=99;dead_member=3;fake_scope=1;fake_stall=9;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_NET && calls==8 && pauses==4 && first_pause==1 && drops==4);
 reset();existing=1;query_salt=ACTIVE1;redirect=99;dead_member=3;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_NET && calls==8 && pauses==8 && first_pause==0 && drops==4);
 /* K232: a hint naming a member the client marked down is not asked: the next exchange goes to a live voter. */
 reset();existing=1;query_salt=ACTIVE1;redirect=3;dead_member=3;fake_scope=1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && drops==3);
 reset();existing=1;query_salt=ACTIVE1;redirect=3;dead_member=3;down_member=3;fake_scope=1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && !drops);
 reset();failure=EFS_ERR_STALE;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_STALE && calls==1 && !stage && !g_client.session_fenced);
 reset();existing=1;query_salt=ACTIVE1;fail_receive=99;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_NET && calls==8 && drops==8 && !stage);
 fail_receive=0;assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && stage==3);
 /* K34: one lost exchange (a leader in orderly stop) is retried, not EIO. */
 reset();existing=1;query_salt=ACTIVE1;fail_receive=1;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_OK && stage==3 && drops==1);
 reset();busy=99;assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_BUSY && calls==8 && !stage);
 reset();malformed=1;assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_PROTO && calls==1);
 /* K171: in a wait scope a session command has no eight-exchange cap; it ends
  * on lack of progress, and a refusal is no event. */
 reset();fake_scope=1;busy=99;fake_stall=12;
 assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_BUSY && calls==11 && !fake_events);
 reset();expired=1;assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_BUSY && !calls);
 reset();assert(efs_client_rpc_publication_session(4096,&identity)==EFS_ERR_INVAL && !calls);
 identity.session_epoch=0;assert(efs_client_rpc_publication_session(participant,&identity)==EFS_ERR_INVAL && !calls);
 /* D92: a cache right is used only on a mount not known fenced whose session was shown ACTIVE under 30 s ago. */
 identity.session_epoch=1;
 reset();existing=1;query_salt=ACTIVE1;session_proof_ms=0;
 assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_OK && calls==1);
 assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_OK && calls==1);           /* a fresh proof: no request */
 session_proof_ms-=EFS_IO_TIMEOUT_MS;                               /* as old as the bound: ask again */
 assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_OK && calls==2);
 /* K668: read() from a kept view asks once the proof is as old as its own bound. */
 assert(efs_client_session_usable(EFS_READ_KEPT_PROOF_MS)==EFS_OK && calls==2);
 session_proof_ms-=EFS_READ_KEPT_PROOF_MS;
 assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_OK && calls==2);
 assert(efs_client_session_usable(EFS_READ_KEPT_PROOF_MS)==EFS_OK && calls==3);
 reset();existing=1;query_salt=ACTIVE1;fail_receive=99;session_proof_ms=0;
 assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_ERR_NO_QUORUM && !g_client.session_fenced && !session_proof_ms);
 reset();existing=1;query_salt=2|((uint64_t)EFS_SESSION_ACTIVE<<32);session_proof_ms=0;
 assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_ERR_FENCED && g_client.session_fenced);
 calls=0;assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_ERR_FENCED && !calls);
 reset();existing=1;query_salt=1|((uint64_t)EFS_SESSION_FENCING<<32);session_proof_ms=0;
 assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_ERR_FENCED && g_client.session_fenced);
 reset();session_proof_ms=0;                                        /* the owner row is gone */
 assert(efs_client_session_usable(EFS_IO_TIMEOUT_MS)==EFS_ERR_FENCED && g_client.session_fenced);
 puts("mount session start/check and shard admission: one CREATE at mount, no create on admission, fence latch, redirects, bounded retries, ambiguity and deadline PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-session-rpc-') as d:
    path=Path(d);(path/'test.c').write_text(code)
    subprocess.run([os.environ.get('CC','cc'),'-std=gnu11', '-include', str(root/'tests/k171_wait_stubs.h'),'-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(path/'test.c'),str(root/'src/sim/opid.c'),'-o',str(path/'test')],check=True)
    subprocess.run([str(path/'test')],check=True)

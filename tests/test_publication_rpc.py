#!/usr/bin/env python3
"""Execute the production publication RPC recovery boundary with faulted replies."""
from pathlib import Path
import os, shlex, subprocess, tempfile
root=Path(__file__).resolve().parents[1]
text=(root/'src/client/inode_rpc.c').read_text()
start=text.index('int efs_client_rpc_publication(')
function=text[start:text.index('\n}',start)+2]
a=text.index('int efs_client_publication_id(')
identity=text[a:text.index('\n}',a)+2]
hl_start = text.index('static int rpc_hintless_refused(')
hintless = text[hl_start:text.index('\n}', hl_start) + 2]
hint_start = text.index('static struct efs_conn *rpc_hint_or_voter(')
hint = text[hint_start:text.index('\n}', hint_start) + 2]
source=r'''
#include "efs/publication.h"
static void vic_mut(uint64_t i) __attribute__((unused));static void vic_mut(uint64_t i){(void)i;}
static void vic_note(const struct efs_inode *n) __attribute__((unused));static void vic_note(const struct efs_inode *n){(void)n;}
#include "efs/kv_key.h"
#include "efs/raft.h"
#define rpc_paced_conn(s,t,k,n,p) ((void)(p),rpc_hint_or_voter((s),(t),(k),(n))) /* K387: the pacing is test_k387_oneshot.py's */
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <pthread.h>
static pthread_mutex_t opid_mu=PTHREAD_MUTEX_INITIALIZER;
static struct {uint8_t opid_uuid[EFS_OPID_UUID_LEN];uint32_t opid_epoch;uint32_t node_count;} g_client={.node_count=3}; static void rpc_forget_leader(uint8_t g,efs_node_id_t n,efs_node_id_t h){(void)g;(void)n;(void)h;} static uint32_t raft_group_voters(uint8_t g,int n){(void)g;(void)n;return 7;}
static void opid_seed_locked(void){g_client.opid_uuid[0]=1;g_client.opid_epoch=1;}
''' + identity + r'''
struct efs_conn { int unused; };
static struct efs_conn conn;
static struct efs_msg_publication_reply replies[8];
static struct efs_chunk_rec rec;
static struct efs_msg_publication request;
static unsigned calls,sleeps,drops,releases,targets;
static int fail_send,fail_recv,bad_type,bad_length,expired,query;
static efs_node_id_t last_target;
/* K106: the reply-wait hook (a real exchange in production) and the retry-peer skip */
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
static void rpc_retry_peer(uint32_t sh,efs_node_id_t n,efs_node_id_t *t,efs_node_id_t *k,int f){(void)sh;(void)f;*t=0;*k=n;}
int efs_chunk_size_valid(uint32_t s){return s==EFS_MIN_CHUNK_SIZE;}
int efs_client_rpc_past_deadline(void){return expired;}
static int rpc_writer_retry_pause(unsigned n){(void)n;sleeps++;return EFS_OK;}
static struct efs_conn *efs_client_conn_get(efs_node_id_t n){last_target=n;targets++;return &conn;}
/* K106: the hinted-member-or-voter pick under test (production text below) needs the node table and the voter pick */
static unsigned down_mask; static efs_node_id_t picked;
int efs_client_node_is_down(efs_node_id_t n) { return !!(down_mask & (1u << n)); }
static struct efs_conn *raft_voter_conn_skip(uint32_t shard, efs_node_id_t *nid, efs_node_id_t skip) {
    assert(shard==efs_kv_lane_shard(123,17));
    for (efs_node_id_t i = 1; i <= 3; ++i)
        if (i != skip && !efs_client_node_is_down(i)) { picked = *nid = i; return &conn; }
    return NULL;
}
static void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;drops++;}
static unsigned notes; /* K538: a reply not awaited is noted on its own line; an awaited one by the release */
__attribute__((unused)) static void efs_client_node_note_reply(efs_node_id_t n){(void)n;notes++;}
static void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;releases++;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *p,uint32_t n)
{
 (void)c;assert(t==(query==2?EFS_MSG_PUBLICATION_RETIRE:query?EFS_MSG_PUBLICATION_STATUS:EFS_MSG_PUBLICATION));
 assert(n==sizeof(struct efs_msg_publication));const struct efs_msg_publication *r=p;
 assert(!memcmp(&r->rec,&rec,sizeof(rec))&&r->size==100);return fail_send;
}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *n)
{
 (void)c;*t=bad_type?EFS_MSG_VERSION_REPLY:(query==2?EFS_MSG_PUBLICATION_RETIRE_REPLY:query?EFS_MSG_PUBLICATION_STATUS_REPLY:EFS_MSG_PUBLICATION_REPLY);
 *n=sizeof(replies[0])-bad_length;*p=malloc(sizeof(replies[0]));assert(*p);
 memcpy(*p,&replies[calls++],sizeof(replies[0]));return fail_recv;
}
static unsigned session_checks,fences;static int session_ready;
static int efs_client_session_check(void){session_checks++;return session_ready;}
static void efs_client_session_fence(int rc){assert(rc==EFS_ERR_FENCED);fences++;}
/* W154: no degraded objects in this harness. */
static uint32_t efs_client_degraded_flags(efs_ino_t i,uint32_t c,uint64_t g){(void)i;(void)c;(void)g;return 0;}
static void efs_client_degraded_drop(efs_ino_t i,uint32_t c,uint64_t g){(void)i;(void)c;(void)g;}
static int rpc_status_to_efs(uint8_t s)
{switch(s){case EFS_INODE_RPC_OK:return EFS_OK;case EFS_INODE_RPC_BUSY:return EFS_ERR_BUSY;
case EFS_INODE_RPC_NOT_FOUND:return EFS_ERR_NOT_FOUND;case EFS_INODE_RPC_STALE:return EFS_ERR_STALE;default:return EFS_ERR_PROTO;}}
''' + hintless + '\n' + hint + '\n' + function + r'''
static void reset(void)
{
 calls=sleeps=drops=releases=targets=0;down_mask=0;picked=0;fail_send=fail_recv=bad_type=bad_length=expired=query=0;last_target=0;
 session_checks=fences=0;session_ready=EFS_OK;notes=0;
 struct efs_meta_pub p;assert(efs_publication_from_rec(&rec,100,&p)==EFS_OK);p.publication_id=request.id;
 for(unsigned i=0;i<8;i++) {memset(&replies[i],0,sizeof(replies[i]));replies[i].state=EFS_PUBLICATION_COMMITTED;
 assert(efs_publication_digest(&p,replies[i].digest)==EFS_OK);}
}
int main(void)
{
 struct efs_opid id,expected={0};memset(&id,0xa5,sizeof(id));
 expected.client_uuid[0]=1;expected.session_epoch=1;expected.seq=77;
 assert(efs_client_publication_id(77,&id)==EFS_OK && !memcmp(&id,&expected,sizeof(id)));
 assert(efs_client_publication_id(0,&id)==EFS_ERR_INVAL);
 rec.ino=123;rec.file_generation=456;rec.chunk_index=17;rec.chunk_generation=789;
 rec.publish_flags=EFS_CHUNK_REC_F_CAPTURED_FILEID|EFS_CHUNK_REC_F_CAPTURED_EPOCH;
 for(unsigned i=0;i<EFS_NUM_FRAGMENTS;i++)rec.nodes[i]=i+1;
 request.rec=rec;request.size=100;request.id.client_uuid[0]=1;request.id.session_epoch=1;request.id.seq=77;
 struct efs_msg_publication_reply out;
 reset();replies[0].rpc.status=EFS_INODE_RPC_NOT_PRIMARY;replies[0].rpc.primary_id=2;
 replies[1].rpc.status=EFS_INODE_RPC_BUSY;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_OK && out.state==EFS_PUBLICATION_COMMITTED);
 assert(calls==3 && sleeps==1 && last_target==2 && releases==3 && !drops);
 reset();down_mask=1u<<2;replies[0].rpc.status=EFS_INODE_RPC_NOT_PRIMARY;replies[0].rpc.primary_id=2;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_OK);
 assert(calls==2 && picked!=2 && last_target==0 && !drops);
 reset();replies[0].receipt_group=efs_raft_shard_group(efs_kv_lane_shard(123,17));
 replies[0].receipt_index=55;replies[0].receipt_term=8;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_OK && out.receipt_index==55 && out.receipt_term==8);
 for(unsigned i=0;i<3;i++) {
  reset();replies[0].receipt_index=55;replies[0].receipt_term=8;
  replies[0].receipt_group=efs_raft_shard_group(efs_kv_lane_shard(123,17));
  if(i==0)replies[0].receipt_term=0;
  if(i==1)replies[0].receipt_index=0;
  if(i==2)replies[0].receipt_group^=2;
  assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_PROTO && out.state==EFS_PUBLICATION_UNKNOWN);
 }
 reset();query=1;replies[0].state=EFS_PUBLICATION_REJECTED;replies[0].verdict=EFS_ERR_STALE;
 assert(efs_client_rpc_publication(&request,1,&out)==EFS_OK && out.state==EFS_PUBLICATION_REJECTED);
 reset();replies[0].state=EFS_PUBLICATION_APPLY_PENDING;replies[0].verdict=EFS_META_PUBLICATION_PENDING;
 replies[0].receipt_group=efs_raft_shard_group(efs_kv_lane_shard(123,17));
 replies[0].receipt_index=56;replies[0].receipt_term=8;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_OK && out.state==EFS_PUBLICATION_APPLY_PENDING);
 reset();replies[0].state=EFS_PUBLICATION_APPLY_PENDING;replies[0].verdict=EFS_META_PUBLICATION_PENDING;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_PROTO && !out.state);
 reset();query=1;replies[0].state=EFS_PUBLICATION_PENDING;replies[0].verdict=EFS_META_PUBLICATION_PENDING;
 assert(efs_client_rpc_publication(&request,1,&out)==EFS_OK && out.state==EFS_PUBLICATION_PENDING);
 reset();replies[0].state=EFS_PUBLICATION_PENDING;replies[0].verdict=EFS_OK;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_PROTO);
 reset();query=1;replies[0].rpc.status=EFS_INODE_RPC_NOT_FOUND;
 assert(efs_client_rpc_publication(&request,1,&out)==EFS_ERR_NOT_FOUND && out.state==EFS_PUBLICATION_UNKNOWN);
 for(unsigned i=0;i<5;i++) {
  reset();
  if(i==0)replies[0].digest[0]^=1;
  if(i==1)replies[0].state=EFS_PUBLICATION_UNKNOWN;
  if(i==2)replies[0].verdict=EFS_ERR_STALE;
  if(i==3)bad_type=1;
  if(i==4)bad_length=1;
  assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_PROTO && out.state==EFS_PUBLICATION_UNKNOWN);
 }
 reset();for(unsigned i=0;i<8;i++)replies[i].rpc.status=EFS_INODE_RPC_BUSY;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_BUSY && calls==8 && out.state==0);
 reset();fail_send=1;assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_NET && drops==1);
 /* K106: submit and status repeat after a failed receive (a halted member's cut) up to the attempt bound; retire is not repeated */
 reset();fail_recv=1;assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_BUSY && drops==8 && calls==8);
 reset();query=2;fail_recv=1;assert(efs_client_rpc_publication(&request,2,&out)==EFS_ERR_NET && drops==1 && calls==1);
 reset();expired=1;assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_BUSY && !calls);
 reset();request.id.seq=0;out.state=EFS_PUBLICATION_COMMITTED;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_INVAL && out.state==EFS_PUBLICATION_UNKNOWN && !calls);
 request.id=expected;reset();query=2;
 assert(efs_client_rpc_publication(&request,2,&out)==EFS_ERR_PROTO);
 reset();query=2;replies[0].state=EFS_PUBLICATION_RETIRED;replies[0].verdict=EFS_META_PUBLICATION_RETIRED;
 assert(efs_client_rpc_publication(&request,2,&out)==EFS_OK && out.state==EFS_PUBLICATION_RETIRED);
 assert(notes==1); /* K538: retire is not awaited */
 reset();assert(efs_client_rpc_publication(&request,0,&out)==EFS_OK && !notes); /* awaited: not this line's */
 for(unsigned mode=0;mode<3;mode++) {
  reset();query=mode;replies[0].rpc.status=EFS_INODE_RPC_STALE;
  out.state=EFS_PUBLICATION_COMMITTED;
  assert(efs_client_rpc_publication(&request,mode,&out)==EFS_ERR_STALE && out.state==EFS_PUBLICATION_UNKNOWN);
 }
 /* K5: a fenced mount submits nothing; queries still run. A FENCED
  * rejection verdict is terminal and latches the mount fenced. */
 reset();session_ready=EFS_ERR_FENCED;
 assert(efs_client_rpc_publication(&request,0,&out)==EFS_ERR_FENCED && !calls && session_checks==1);
 reset();session_ready=EFS_ERR_FENCED;query=1;
 assert(efs_client_rpc_publication(&request,1,&out)==EFS_OK && calls==1 && !session_checks);
 for(unsigned i=0;i<2;i++){
  reset();replies[0].state=EFS_PUBLICATION_REJECTED;replies[0].verdict=i?EFS_ERR_UNREGISTERED:EFS_ERR_FENCED;
  assert(efs_client_rpc_publication(&request,0,&out)==EFS_OK && out.state==EFS_PUBLICATION_REJECTED && fences==(i?0u:1u));
 }
 puts("publication RPC: exact identity, lane routing, redirects, bounded retries, unknown and lost reply, fenced mount and session verdicts PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-publication-rpc-') as d:
    p=Path(d)/'test.c';p.write_text(source)
    cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include')]
    cmd+=shlex.split(os.environ.get('WRITER_RPC_TEST_CFLAGS',''))
    subprocess.run(cmd+[str(p),str(root/'src/kv/kv_key.c'),str(root/'src/common/publication.c'),
        str(root/'src/common/checksum.c'),str(root/'deps/blake3/blake3.c'),
        str(root/'deps/blake3/blake3_dispatch.c'),str(root/'deps/blake3/blake3_portable.c'),
        '-I'+str(root/'deps/blake3'),'-DBLAKE3_NO_SSE2','-DBLAKE3_NO_SSE41','-DBLAKE3_NO_AVX2','-DBLAKE3_NO_AVX512','-DBLAKE3_USE_NEON=0',
        '-pthread','-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)

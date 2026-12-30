#!/usr/bin/env python3
"""K589, the mount's half: which answers to PUT_TICKET_ADMIT it takes as final. The product's put_ticket_owner.c and its
ticket RPC (sliced from inode_rpc.c) run; only the member's answers are scripted.

-1 (EFS_ERR_IO, a storage failure) is the caller's error at once. NOT_PRIMARY without a leader hint, which a stopping
member answers for a forward its stop cut (tests/test_k589_stopped_forward.py), is asked again with the same ticket."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/inode_rpc.c').read_text()
a = s.index('static int rpc_put_ticket(')
b = s.index('\n}\n', s.index('int efs_client_rpc_degraded_mark(', a)) + 3
exchange = s[s.index('static int rpc_mkfs_exchange('):s.index('/* Raw session replies')]

code = r'''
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
static struct efs_conn connection;
/* the script: the first `bad` answers are code_, every later one admits */
static unsigned bad,calls,differs;static int code_;static uint8_t first[512];static uint32_t first_len;
static uint64_t deadline; /* on the product's own wait clock: progress.c reads it through efs_net_deadline_ms */
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
uint64_t efs_net_deadline_ms(void){return deadline;}
int efs_client_rpc_past_deadline(void){return deadline&&efs_wait_now_ms()>=deadline;}
int efs_client_session_check(void){return EFS_OK;}
void efs_client_session_fence(int rc){(void)rc;}
int efs_client_session_admit(uint32_t shard,const struct efs_opid *id){(void)shard;(void)id;return EFS_OK;}
static void vic_mut(uint64_t i){(void)i;}
struct efs_conn *efs_client_conn_get(efs_node_id_t n){(void)n;return &connection;}
static struct efs_conn *raft_voter_conn_skip(uint32_t shard,efs_node_id_t *nid,efs_node_id_t skip){
 (void)shard;*nid=skip==1?2:1;return &connection;}
static void rpc_retry_peer(uint32_t shard,efs_node_id_t nid,efs_node_id_t *target,efs_node_id_t *skip,int failed){
 (void)shard;(void)failed;*target=0;*skip=nid;}
static void rpc_forget_leader(uint8_t g,efs_node_id_t n,efs_node_id_t h){(void)g;(void)n;(void)h;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
static int rpc_writer_retry_pause(unsigned n){(void)n;struct timespec d={0,10000000};nanosleep(&d,NULL);return efs_client_rpc_past_deadline()?EFS_ERR_BUSY:EFS_OK;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t type,const void *data,uint32_t bytes){
 (void)c;(void)type;const uint8_t *p=data;
 if(p[1]!=EFS_MD_CMD_PUT_TICKET_ADMIT)return 0;
 assert(bytes<=sizeof(first));
 if(!calls++){memcpy(first,p,bytes);first_len=bytes;}
 else differs+=bytes!=first_len||memcmp(first,p,bytes);
 return 0;
}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *type,void **out,uint32_t *bytes){
 (void)c;struct efs_msg_raft_mkfs_reply r={.rc=EFS_OK,.salt=EFS_PUT_TICKET_ADMITTED,.leader_hint=-1};
 if(bad){bad--;r.rc=code_;r.salt=0;}
 *type=EFS_MSG_RAFT_MKFS_REPLY;*bytes=sizeof(r);*out=malloc(sizeof(r));memcpy(*out,&r,sizeof(r));return 0;
}
int efs_client_put_id(struct efs_opid *out){static uint64_t seq;memset(out,0,sizeof(*out));out->client_uuid[0]=9;
 out->session_epoch=1;out->seq=++seq;return EFS_OK;}
int efs_client_rpc_getchunks_fileid(efs_export_id_t e,efs_ino_t ino,uint64_t g,uint32_t start,struct efs_chunk_rec *r,uint32_t *n,uint64_t *resolved)
{(void)e;(void)ino;(void)g;(void)start;(void)r;(void)n;*resolved=7;return EFS_OK;}
void efs_client_stripe_closed(const struct efs_put_ticket *t){(void)t;}
int efs_client_put_referenced(efs_ino_t ino,uint32_t ci,uint64_t object){(void)ino;(void)ci;(void)object;return 0;}
int efs_client_put_held(efs_ino_t ino,uint32_t ci,uint64_t object){(void)ino;(void)ci;(void)object;return 0;}
''' + exchange + s[a:b] + r'''
int main(int argc,char **argv){
 assert(argc==3);code_=atoi(argv[2]);
 static const efs_node_id_t nodes[3]={1,2,3};static uint8_t cks[3][EFS_SUM_SIZE];
 struct efs_put_ticket t;
 g_client.node_count=4;g_client.export_id=1;for(unsigned i=0;i<4;i++)g_client.nodes[i].id=i+1;
 bad=atoi(argv[1]);deadline=efs_wait_now_ms()+500; /* the call's budget */
 int rc=efs_client_put_admit(4097,0,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,0,&t);
 printf("rc=%d exchanges=%u other_bodies=%u\n",rc,calls,differs);
 return 0;
}
'''
sources = ['src/client/put_ticket_owner.c', 'src/meta/put_ticket.c', 'src/kv/kv_key.c', 'src/common/publication.c',
           'src/common/checksum.c', 'src/sim/opid.c', 'src/client/stop_phase.c', 'src/client/progress.c',
           'deps/blake3/blake3.c', 'deps/blake3/blake3_dispatch.c', 'deps/blake3/blake3_portable.c']
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
         '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), '-I' + str(root / 'deps/blake3'),
         '-DBLAKE3_NO_SSE2', '-DBLAKE3_NO_SSE41', '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512', '-DBLAKE3_USE_NEON=0',
         '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k589-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + flags + [str(p)] + [str(root / f) for f in sources]
                   + [gc, '-pthread', '-lm', '-o', str(p.with_suffix(''))], check=True)

    def arm(bad, answer):
        r = subprocess.run([str(p.with_suffix('')), str(bad), str(answer)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        print('arm %d x %d: %s' % (answer, bad, r.stdout.strip()))
        return dict(f.split('=') for f in r.stdout.split())

    IO, NOT_PRIMARY = -1, -15
    out = arm(0, IO)  # the harness itself: an OK answer admits, in one exchange
    assert (out['rc'], out['exchanges']) == ('0', '1'), out
    out = arm(1, IO)
    assert (out['rc'], out['exchanges']) == ('-1', '1'), 'a storage failure must be final: %s' % out
    out = arm(1, NOT_PRIMARY)
    assert (out['rc'], out['exchanges'], out['other_bodies']) == ('0', '2', '0'), \
        'NOT_PRIMARY without a hint must be asked again with the same ticket: %s' % out
print('K589: a mount takes -1 as final and asks again with the same ticket on NOT_PRIMARY PASS')

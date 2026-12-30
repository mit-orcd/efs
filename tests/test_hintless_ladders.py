#!/usr/bin/env python3
"""K156 round 5: the real client ladders on a NOT_PRIMARY answer without a hint (a member that is stopping or an
election): writer view, lane writer view, lane bootstrap, publication and readdir. Each asks the next voter at once
(no new wait), skipping the member that refused, marks nobody down, and ends in that voter's answer; when every
voter refuses the existing backoff runs once and the call ends bounded, never in EIO (NET). Mutants: the branch
removed (the status is returned), the skip not set, an unconditional wait."""
from pathlib import Path
import re, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]; src = (root / 'src/client/inode_rpc.c').read_text()
def func(sig):
    a = src.index(sig); return src[a:src.index('\n}\n', a) + 3]
helper = func('static int rpc_hintless_refused(')
# name, signature, call, reply struct, its status field, whether the reply is read-dir shaped
LADDERS = [
    ('writer_view', 'int efs_client_rpc_writer_view(', 'efs_client_rpc_writer_view(7,1,0,&out)', 'struct efs_msg_inode_writer_view_reply', 'status', 'EFS_MSG_INODE_WRITER_VIEW_REPLY', 'struct efs_msg_inode_writer_view_reply out;'),
    ('lane_writer_view', 'int efs_client_rpc_lane_writer_view(', 'efs_client_rpc_lane_writer_view(7,1,0,4194304,&out)', 'struct efs_msg_lane_writer_view_reply', 'view.status', 'EFS_MSG_LANE_WRITER_VIEW_REPLY', 'struct efs_msg_lane_writer_view_reply out;'),
    ('lane_bootstrap', 'int efs_client_rpc_lane_bootstrap(', 'efs_client_rpc_lane_bootstrap(1,7,1,0,4194304,&out)', 'struct efs_msg_lane_writer_view_reply', 'view.status', 'EFS_MSG_LANE_BOOTSTRAP_REPLY', 'struct efs_msg_lane_writer_view_reply out;'),
    ('publication', 'int efs_client_rpc_publication(', 'efs_client_rpc_publication(&preq,1,&out)', 'struct efs_msg_publication_reply', 'rpc.status', 'EFS_MSG_PUBLICATION_STATUS_REPLY', 'struct efs_msg_publication_reply out; struct efs_msg_publication preq; memset(&preq,0,sizeof preq); preq.rec.ino=7;'),
    ('readdir', 'int efs_client_rpc_readdir_cur(', 'efs_client_rpc_readdir_cur(1,7,NULL,&cnt,&sr,nm,&dn)', 'struct efs_msg_inode_readdir_reply', 'status', 'EFS_MSG_INODE_READDIR_REPLY', 'struct efs_msg_inode_readdir_reply out; uint32_t cnt=4,sr=0,dn=0; char nm[EFS_MAX_NAME]="";'),
]
PRELUDE = r'''
#include "client_internal.h"
#include "efs/meta_apply.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#define rpc_paced_conn(s,t,k,n,p) ((void)(p),rpc_hint_or_voter((s),(t),(k),(n))) /* K387: the pacing is test_k387_oneshot.py's */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct efs_client g_client;
static int past, nrecv, npick, pauses, note_fail, retry_peer, picked[16], skips[16], all_refuse, voters_mask = 7, noted, refuse_mask, last, forgets, drop_at = -1, calls;
static struct efs_conn c1, c2, c3;
static void vic_mut(efs_ino_t i){(void)i;}
int efs_client_rpc_past_deadline(void){return ++past>40;}
static int rpc_writer_retry_pause(unsigned a){(void)a;pauses++;return EFS_OK;}
static uint32_t raft_group_voters(uint8_t g,int n){(void)g;(void)n;return (uint32_t)voters_mask;}
uint32_t efs_kv_lane_shard(efs_ino_t i,uint8_t l){(void)i;(void)l;return 0;}
static int rpc_status_to_efs(uint8_t st){return st==EFS_INODE_RPC_OK?EFS_OK:st==EFS_INODE_RPC_NOT_FOUND?EFS_ERR_NOT_FOUND:st==EFS_INODE_RPC_NOT_PRIMARY?EFS_ERR_NOT_PRIMARY:EFS_ERR_IO;}
static void rpc_retry_peer(uint32_t s,efs_node_id_t n,efs_node_id_t *t,efs_node_id_t *k,int f){(void)s;(void)n;(void)t;(void)k;(void)f;retry_peer++;}
void efs_client_node_note_fail(efs_node_id_t n){(void)n;note_fail++;}
void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
int efs_client_node_is_down(efs_node_id_t n){(void)n;return 0;}
#define efs_client_node_avoid efs_client_node_is_down
/* three voters; every picker skips the refused one while another exists */
static void rpc_forget_leader(uint8_t g,efs_node_id_t n,efs_node_id_t h){(void)g;(void)h;forgets++;if(noted==(int)n)noted=0;}
/* raft_voter_conn_skip: the noted leader first when it is not the skip, else the lowest voter that is not the skip */
static struct efs_conn *pick(efs_node_id_t *nid,efs_node_id_t skip){
 skips[npick]=(int)skip;
 if(noted&&noted!=(int)skip&&(voters_mask&(1<<(noted-1))))*nid=(efs_node_id_t)noted;
 else{*nid=0;for(int i=1;i<=3;i++)if((voters_mask&(1<<(i-1)))&&i!=(int)skip){*nid=(efs_node_id_t)i;break;}}
 last=(int)*nid;picked[npick++]=last;return *nid==1?&c1:*nid==2?&c2:&c3;}
static struct efs_conn *raft_voter_conn_skip(uint32_t sh,efs_node_id_t *n,efs_node_id_t skip){(void)sh;return pick(n,skip);}
static struct efs_conn *rpc_owner_conn_shard(uint32_t sh,efs_node_id_t *n){(void)sh;return pick(n,0);}
static struct efs_conn *rpc_hint_or_voter(uint32_t sh,efs_node_id_t *t,efs_node_id_t skip,efs_node_id_t *n){(void)sh;(void)t;return pick(n,skip);}
struct efs_conn *efs_client_conn_get(efs_node_id_t n){(void)n;return &c2;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)c;(void)t;(void)b;(void)l;return 0;}
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_readdir_trace(const char *w,uint32_t p,uint64_t pa,uint32_t m,uint32_t a,const char *n,int rc,const struct efs_msg_inode_readdir_reply *r){(void)w;(void)p;(void)pa;(void)m;(void)a;(void)n;(void)rc;(void)r;}
int efs_chunk_size_valid(uint32_t c){return c==4194304u;}
static int rpc_prof_enabled(void){return 0;}
static unsigned long long rpc_prof_now_us(void){return 0;}
static void rpc_prof_add(int t,unsigned long long a,unsigned long long b,unsigned long long c,int d){(void)t;(void)a;(void)b;(void)c;(void)d;}
uint32_t efs_client_degraded_flags(efs_ino_t i,uint32_t c,uint64_t g){(void)i;(void)c;(void)g;return 0;}
int efs_publication_from_request(const struct efs_msg_publication *r,struct efs_meta_pub *p){(void)r;memset(p,0,sizeof *p);return EFS_OK;}
int efs_publication_digest(const struct efs_meta_pub *p,uint8_t *d){(void)p;memset(d,0,EFS_HASH_SIZE);return EFS_OK;}
int efs_client_session_check(void){return EFS_OK;}
void efs_client_degraded_drop(efs_ino_t i,uint32_t c,uint64_t g){(void)i;(void)c;(void)g;}
void efs_client_session_fence(int rc){(void)rc;}
'''
def program(l, nrecv_first_refusals, mode):
    name, sig, call, rep, field, rtype, decl = l
    recv = f'''
/* NOT_PRIMARY without a hint from the first answers, then (unless every voter refuses) a terminal NOT_FOUND */
int efs_conn_send_dummy;
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){{(void)c;
 if(calls++==drop_at)return -1;
 {rep} *v=calloc(1,sizeof(*v));
 v->{field}=(all_refuse||(refuse_mask?((refuse_mask>>(last-1))&1):nrecv++<{nrecv_first_refusals}))?EFS_INODE_RPC_NOT_PRIMARY:EFS_INODE_RPC_NOT_FOUND;
 {"v->format=EFS_READDIR_FORMAT;" if name=='readdir' else ""}
 *t={rtype};*p=v;*l={"(uint32_t)offsetof(struct efs_msg_inode_readdir_reply,ents)" if name=='readdir' else "sizeof(*v)"};return 0;}}
'''
    body = func(sig)
    return PRELUDE + recv + '\n'.join(src_extra for src_extra in ()) + helper + body + f'''
int main(void){{
 {decl}
 memset(&out,0,sizeof out);
 {mode}
 puts("ok");return 0;}}
'''
SINGLE = '''
 int rc={call};
 assert(rc==EFS_ERR_NOT_FOUND);                     /* the other voter's answer */
 assert(npick==2&&picked[0]==1&&skips[1]==1&&picked[1]==2);   /* the next pick skips the refuser */
 assert(pauses==0);                                 /* no new wait for the first hop to a different voter */
 assert(note_fail==0&&retry_peer==0);               /* it answered correctly: nobody is marked down */
'''
THREE = '''
 noted=3;refuse_mask=5;                             /* voters 1,2,3: the noted leader 3 stops, 1 is mid-election, 2 answers */
 int rc={call};
 assert(rc==EFS_ERR_NOT_FOUND);                     /* voter 2 was asked and answered */
 assert(npick==3&&picked[0]==3&&picked[1]==1&&picked[2]==2);  /* not 3,1,3: the refusing noted leader is forgotten */
 assert(pauses==0&&note_fail==0&&retry_peer==0&&forgets==2);
'''
DROP = '''
 drop_at=2;                                         /* refused twice, then one dropped connection */
 int rc={call};
 assert(rc==EFS_ERR_NOT_FOUND);                     /* not NET (EIO): the transport retry has its own count */
'''
ALL = '''
 all_refuse=1;voters_mask=3;
 int rc={call};
 assert(rc!=EFS_ERR_NET&&rc!=EFS_ERR_IO);           /* bounded, and never EIO */
 assert(pauses>=1);                                 /* the existing backoff runs once every voter has refused */
 assert(note_fail==0&&retry_peer==0);
'''
def run(text):
    with tempfile.TemporaryDirectory(prefix='efs-hintless-') as d:
        c = Path(d) / 't.c'; c.write_text(text)
        b = subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-unused-variable',
                            *cflags(), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(c), '-o', str(c.with_suffix(''))],
                           capture_output=True, text=True)
        assert b.returncode == 0, b.stderr[:3000]
        return subprocess.run(wrap() + [str(c.with_suffix(''))], capture_output=True, text=True, timeout=60).returncode
muts = 0
for l in LADDERS:
    name, call = l[0], l[2]
    single = program(l, 1, SINGLE.format(call=call)); both = program(l, 99, ALL.format(call=call))
    assert run(single) == 0, (name, 'single')
    assert run(both) == 0, (name, 'all refuse')
    if name == 'readdir':
        drop = program(l, 2, DROP.format(call=call))
        assert run(drop) == 0, (name, 'dropped connection after refusals')
        assert run(drop.replace('++transports <', '++attempt <', 1)) != 0, (name, 'mutant survived: shared counter'); muts += 1
    three = program(l, 1, THREE.format(call=call))
    assert run(three) == 0, (name, 'noted leader')
    assert run(three.replace('    rpc_forget_leader(efs_raft_shard_group(shard), nid, 0);\n', '', 1)) != 0, (name, 'mutant survived: the forget dropped'); muts += 1
    # the branch removed: the status is returned to the caller
    mut_branch = single.replace('rpc_hintless_refused(shard, nid, &target, &skip, &refusals, attempt)', 'EFS_ERR_BUSY', 1)
    assert mut_branch != single and run(mut_branch) != 0, (name, 'mutant survived: branch result ignored')
    muts += 1
# helper mutants, killed through any ladder: no skip; an unconditional wait
l = LADDERS[0]
single = program(l, 1, SINGLE.format(call=l[2]))
for what, old, new in (('no skip', '    *skip = nid;\n', '    (void)nid; (void)skip;\n'), ('wait always', '    if (++*refusals < voters)\n        return EFS_OK;\n', '    (void)voters; (void)refusals;\n')):
    assert old in single, what
    assert run(single.replace(old, new, 1)) != 0, ('mutant survived', what); muts += 1
print(f'client ladders: {len(LADDERS)} ladders ask the next voter at once on a hintless NOT_PRIMARY, skip the refuser, mark nobody down, '
      f'and end bounded without EIO when all refuse; {muts} mutants refused PASS')

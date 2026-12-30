#!/usr/bin/env python3
"""link proposes its PREPAREs as one batch (txnbatch piece 3).

server_raft_host_link, cut from raft_host.c with its PREPARE helpers and the command cohort, is compiled against stubs
that count, for one call:
  - blocking proposal waits (host_propose_wait: propose one entry and wait for its apply) in the PREPARE phase,
  - batch waits (host_wait_refs) and the proposals they cover,
  - quorum reads (host_read_index) per raft group before the first proposal. The lane read after the commit
    (host_read_inode_lanes, for the reply's attributes) comes after DECIDE and is not counted.

Required, for every case:
  P1  no host_propose_wait before DECIDE; exactly one batch wait (link has at most eight PREPAREs).
  P2  every proposed PREPARE was covered by a wait before host_still_local and before DECIDE.
  P3  a refused PREPARE (BUSY verdict) or a failed proposal (NOT_PRIMARY in a cohort flush) drops every participant
      shard (host_drop_parts gets the full parts) and never reaches DECIDE.
  R1  at most one quorum read per raft group per attempt.
  C1  the PREPAREs, in proposal order (group, kind, op, key class, key shard, and the expected version of a GUARD or an
      EXCL), equal EXPECTED, taken from devel's serial source; the count is exact.

Cases (the linked inode is shard 6, group 2):
  A  LOCAL parent shard 4 (group 2): one group; also without an op-id
  B  LOCAL parent shard 3 (group 0): two groups; also with the expiry record present (its PUT, not its DEL)
  C  HASHED parent shard 4, the name's lane not yet used: the dentry on lane shard 109 (group 0), a lane stamp and a
     parent delta
  D  SPLITTING parent shard 4, the lane not yet used: C plus the K189 old-key GUARD on the parent's home shard (eight
     PREPAREs, a full cohort); also with an oversize command and with group 0 led elsewhere (entries proposed alone)

Mutants of the source must fail (the names are listed in WANT; they come with the fix)."""
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
import csrc

root = Path(__file__).resolve().parents[1]


def cut(s, head, end='\n}\n'):
    a = s.index(head)
    return s[a:s.index(end, a) + len(end)]


RENAMED = ('host_link_txn_prepare', 'server_raft_host_link')


def variant(s):
    """(the helper's types, the helper and the handler); devel (the red case) has no helper"""
    types = fns = ''
    if 'struct host_link_prep {' in s:
        ta = s.index('struct host_link_prep {')
        types = s[ta:s.index('static int host_link_txn_prepare(', ta)]  # the struct and HOST_LINK_REFS
        fns = cut(s, 'static int host_link_txn_prepare(')
    return types, fns + cut(s, 'void server_raft_host_link(')


def program(s, variants=None):
    st = s.index('#define HOST_STAGED_TXNS')
    st_end = s.index('\n}\n', s.index('static int host_txn_stage(', st)) + 3
    fns = ['static int host_parts_add(', 'static int host_prep(', 'static int host_prep_async(',
           'static int host_prep_raw_pack(', 'static int host_prep_raw(', 'static int host_prep_value(',
           'static int host_prep_ino_delta(', 'static int host_prep_dseq_bump(', 'static int host_has_opid(',
           'static int host_prep_opid(', 'static int host_prep_lane_stamp(', 'static int host_prep_dentry_value(',
           'static int host_old_key_prep(']
    body = '\n'.join(cut(s, f) for f in fns)
    common = HEAD + csrc.forward_prepare(s) + s[st:st_end] + body + STUBS + variant(s)[0]
    # One program for every variant, as in test_txn_prepare_batch_rename.py: each variant's helper and handler are
    # renamed by macro; main forks one child per variant.
    out, names = [common], []
    for k, v in enumerate(variants or [s]):
        types, f = variant(v)
        assert types == variant(s)[0], 'a mutant may change functions only'
        out.append('\n'.join('#define %s %s_v%d' % (x, x, k) for x in RENAMED) + '\n' + f + '\n' +
                   '\n'.join('#undef %s' % x for x in RENAMED) + '\n')
        names.append('server_raft_host_link_v%d' % k)
    out.append('typedef __typeof__(server_raft_host_link_v0) link_fn_t;\n'
               'static link_fn_t *const variants[] = {%s};\nstatic link_fn_t *link_fn;\nstatic int VARIANT;\n'
               % ', '.join(names))
    return ''.join(out) + MAIN


HEAD = r'''
#include "efs/common.h"
#include "efs/raft.h"
#include "efs/raft_disk.h"
#include "efs/txn.h"
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/opid.h"
#include "efs/session.h"
#include "efs/expiry.h"
#include "efs/protocol.h"
#include "efs/telemetry.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>
/* a failed check prints its expression ("ASSERT <expr>") and ends the child, so a mutant's kill names the check */
#undef assert
static void check_fail(const char *what){printf("ASSERT %s\n",what);fflush(stdout);_exit(134);}
#define assert(c) ((c)?(void)0:check_fail(#c))
#define CHECK(tag,c) ((c)?(void)0:check_fail(tag ": " #c))
struct efs_raft {int role;unsigned voters;};
struct efs_raft_disk {unsigned depth;};
struct efs_raft_host {pthread_mutex_t mu;struct efs_raft_disk *disk;struct efs_kv *kv;struct efs_raft r[3];};
/* the KV's one get is the expiry record: absent, or (EXPIRY_PRESENT) a record without a deadline */
static int EXPIRY_PRESENT;
static int kv_get_absent(void *ctx,const uint8_t *key,uint32_t klen,uint8_t *val,uint32_t *vlen){
 (void)ctx;(void)key;(void)klen;if(!EXPIRY_PRESENT)return EFS_ERR_NOT_FOUND;
 if(*vlen<EFS_EXPIRY_RECORD_BYTES)return EFS_ERR_INVAL;
 memset(val,0,EFS_EXPIRY_RECORD_BYTES);val[EFS_EXPIRY_RECORD_BYTES-1]=0x5a;*vlen=EFS_EXPIRY_RECORD_BYTES;return EFS_OK;}
static const struct efs_kv_ops g_kv_ops={.get=kv_get_absent};
static struct efs_kv g_kv={.ops=&g_kv_ops};
static struct efs_raft_disk g_disk;
static struct efs_raft_host g_h={.mu=PTHREAD_MUTEX_INITIALIZER,.disk=&g_disk,.kv=&g_kv};
static struct efs_raft_host *g_host=&g_h;
struct host_idx_ref {uint8_t group;uint64_t idx;uint64_t term;};
/* counters of one call */
static unsigned proposals,blocking,batch_waits,waited_upto,commits,drops,drop_parts_n,reads[3];
static unsigned still_local_calls,fail_propose_at,phase_done,commit_parts_n;
static unsigned packs,oversize_at,last_seq,alone;
static int verdict,final_rc;
static unsigned pack_fail_at,pack_failed;  /* n: the n-th PREPARE fails to encode, before it is proposed */
/* the PREPAREs in proposal order: group, kind, op (255: a payload command), key class and key shard; a GUARD or an
 * EXCL adds its expected version (low 16 bits) */
static char trace[4096];
static void trace_add(uint8_t group,const uint8_t *cmd){
 size_t l=strlen(trace);snprintf(trace+l,sizeof(trace)-l,"%s%u:%u:%u:%u:%u",l?" ":"",group,cmd[2],cmd[3],cmd[4],cmd[5]);
 if(cmd[3]!=255 && (cmd[2]==EFS_TXN_GUARD || cmd[2]==EFS_TXN_EXCL)){
  l=strlen(trace);snprintf(trace+l,sizeof(trace)-l,":v%u",(unsigned)cmd[6]|(unsigned)cmd[7]<<8);}
 if(cmd[3]==255 && cmd[2]==EFS_TXN_EXCL_VALUE){ /* the expected image's length (0: absent) and the value's sum */
  l=strlen(trace);snprintf(trace+l,sizeof(trace)-l,":e%u:s%u",(unsigned)cmd[6]|(unsigned)cmd[7]<<8,(unsigned)cmd[8]|(unsigned)cmd[9]<<8);}}
/* the case */
static efs_ino_t NP,S_INO;static uint8_t LAYOUT;static uint64_t USED;static int NO_OPID;
static uint64_t now_ns(void){return 1000;}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr64be(uint8_t *p,uint64_t v){for(int i=7;i>=0;i--){p[i]=(uint8_t)v;v>>=8;}}
static inline int host_accepting(const struct efs_raft_host *h){(void)h;return 1;}
static int host_namespace_capacity(const char *phase,uint32_t used){(void)phase;(void)used;return EFS_ERR_OVERFLOW;}
static struct efs_raft *group_raft(struct efs_raft_host *h,uint8_t g){return &h->r[g];}
int efs_raft_role(const struct efs_raft *r){return r->role;}
uint32_t efs_raft_voters(const struct efs_raft *r){return r->voters;}
int efs_raft_disk_sync_hold(struct efs_raft_disk *d){d->depth++;return 0;}
void efs_telemetry_log(int critical,const char *f,...){(void)critical;(void)f;}
''' + csrc.FORWARD_STUBS + r'''
static int host_propose_mode(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,
 uint64_t *idx,uint64_t *term,int *hint,int local){
 (void)hint;assert(!phase_done);
 int follower=h->r[group].role!=EFS_RAFT_LEADER,split=h->r[0].role!=EFS_RAFT_LEADER||h->r[2].role!=EFS_RAFT_LEADER;
 if(!local)alone++;
 const uint8_t *one[8];uint32_t len[8];unsigned members=stub_members(cmd,n,follower,one,len);
 for(unsigned m=0;m<members;m++){
  const uint8_t *p=one[m]+19;unsigned seq=(unsigned)p[0]<<8|p[1];
  /* with a group led elsewhere only the order inside a group is fixed */
  if(split)CHECK("group-order",seq>gseq[group]);else assert(seq==last_seq+1);
  last_seq=gseq[group]=seq;
  if(len[m]>2560u)assert(seq==oversize_at);
  trace_add(group,p);preps++;
 }
 proposals++;if(fail_propose_at && proposals==fail_propose_at)return EFS_ERR_NOT_PRIMARY;
 if(follower){fwds++;if(refuse_fwd)return EFS_ERR_BUSY;}
 *idx=proposals;*term=7;return EFS_OK;
}
static int host_propose(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,
 uint64_t *idx,uint64_t *term,int *hint){return host_propose_mode(h,group,cmd,n,idx,term,hint,0);}
static int host_report_release(struct efs_raft_host *h,int held){(void)held;h->disk->depth--;return EFS_OK;}
static int host_propose_wait(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,int *hint){
 (void)h;(void)n;(void)hint;assert(!phase_done);
 last_seq++;trace_add(group,cmd+19);blocking++;preps++;proposals++;waited_upto=proposals;
 if(fail_propose_at && proposals==fail_propose_at)return EFS_ERR_NOT_PRIMARY;
 return verdict;
}
static int host_wait_refs(struct efs_raft_host *h,struct host_idx_ref *refs,int n,int *hint){
 (void)h;(void)hint;CHECK("pack-no-wait",!pack_failed);assert(!phase_done);batch_waits++;
 for(int i=0;i<n;i++)assert(refs[i].idx>waited_upto && refs[i].idx<=proposals && refs[i].term==7);
 assert(stub_entries(refs,n)==proposals-waited_upto); /* the references are exactly the entries proposed since the last wait */
 waited_upto=proposals;return verdict;
}
static uint32_t pack_prep(uint8_t *out,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
 const uint8_t *key,uint32_t klen,uint64_t expected,int op,const uint8_t *val,uint32_t vlen){
 (void)p;(void)klen;(void)val;(void)vlen;
 out=stub_header(out,kind,t);packs++;out[0]=(uint8_t)(packs>>8);out[1]=(uint8_t)packs;
 out[2]=(uint8_t)kind;out[3]=(uint8_t)op;out[4]=key[0];out[5]=key[1];out[6]=(uint8_t)expected;out[7]=(uint8_t)(expected>>8);
 if(pack_fail_at && packs==pack_fail_at){pack_failed=1;return 0xffffffffu;}return packs==oversize_at?3000:32;}
static uint32_t pack_prep_raw(uint8_t *out,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
 const uint8_t *key,uint32_t klen,const uint8_t *pay,uint32_t plen){
 (void)p;(void)klen;
 out=stub_header(out,kind,t);packs++;out[0]=(uint8_t)(packs>>8);out[1]=(uint8_t)packs;
 out[2]=(uint8_t)kind;out[3]=255;out[4]=key[0];out[5]=key[1];if(plen>=4)memcpy(out+6,pay,4);if(pack_fail_at && packs==pack_fail_at){pack_failed=1;return 0xffffffffu;}return packs==oversize_at?3000:32;}
'''

STUBS = r'''
static int host_txn_coord(void *u,const struct efs_txid *t,uint32_t shard,int *decision){(void)u;(void)t;(void)shard;(void)decision;abort();}
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){(void)h;(void)hint;assert(!proposals);reads[g]++;return EFS_OK;}
static void fill_txid(struct efs_raft_host *h,struct efs_txid *t){(void)h;memset(t,1,sizeof(*t));}
static int host_namespace_leader_hint(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return -1;}
static int host_hosts(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 1;}
static int host_hosts_all(struct efs_raft_host *h,const uint8_t *g,int n){(void)h;(void)g;(void)n;return 1;}
static void bounce_add(uint8_t *gs,int *ngs,int cap,uint8_t g){
 for(int i=0;i<*ngs;i++)if(gs[i]==g)return;if(*ngs<cap)gs[(*ngs)++]=g;}
static void host_need_both(uint8_t *need){need[0]=0;need[1]=2;}
static void host_fwd_link(struct efs_raft_host *h,efs_ino_t src,efs_ino_t np,const char *nn,const struct efs_opid_req *q,
 struct efs_msg_inode_reply *out,const uint8_t *g,int ng){(void)h;(void)src;(void)np;(void)nn;(void)q;(void)out;(void)g;(void)ng;abort();}
static int host_namespace_session_admit(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,int *hint){
 (void)h;(void)shard;(void)q;(void)hint;return EFS_OK;}
static int host_opid_replay(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,struct efs_opid_reply *rep){
 (void)h;(void)shard;(void)q;(void)rep;return 0;}
static void host_opid_reply_ino(struct efs_raft_host *h,efs_ino_t parent,const char *name,const struct efs_opid_reply *rep,
 int x,struct efs_msg_inode_reply *out){(void)h;(void)parent;(void)name;(void)rep;(void)x;(void)out;abort();}
static int host_k652_receipt_gone(struct efs_raft_host *h,efs_ino_t parent,const char *name,int remove,
 const struct efs_opid_req *q,int *hint,struct efs_msg_inode_reply *out){
 (void)h;(void)parent;(void)name;(void)remove;(void)q;(void)hint;(void)out;return 0;}
static int host_receipt_after_name_check(struct efs_raft_host *h,uint32_t shard,efs_ino_t parent,const char *name,
 const struct efs_opid_req *q,int remove,int hint,struct efs_msg_inode_reply *out){
 (void)h;(void)shard;(void)parent;(void)name;(void)q;(void)remove;(void)hint;(void)out;return 0;}
static void row_of(efs_ino_t ino,struct efs_meta_row *r){
 memset(r,0,sizeof(*r));r->ino=ino;r->generation=1;
 if(ino==NP){r->mode=S_IFDIR|0755;r->nlink=2;r->layout=LAYOUT;r->used_shards=USED;}
 else if(ino==S_INO){r->mode=S_IFREG|0644;r->nlink=1;}
 else abort();
}
static int host_get_dir_row(struct efs_raft_host *h,efs_ino_t ino,uint8_t *covered,struct efs_meta_row *row){
 (void)h;(void)covered;row_of(ino,row);return EFS_OK;}
int efs_meta_apply_lookup_tx(struct efs_kv *kv,efs_ino_t parent,const char *name,efs_txn_coord_fn coord,void *ctx,
 struct efs_meta_dentry *d){(void)kv;(void)parent;(void)name;(void)coord;(void)ctx;memset(d,0,sizeof(*d));return EFS_ERR_NOT_FOUND;}
/* the free name's dentry row: absent */
static int host_dentry_capture_free(struct efs_raft_host *h,const uint8_t *key,uint32_t klen,uint8_t value[EFS_META_DENT_BYTES],
 uint32_t *bytes){(void)h;(void)key;(void)klen;(void)value;*bytes=EFS_TXN_ABSENT;return EFS_OK;}
/* K189: a SPLITTING parent whose name moved off its home shard guards the old key, with the old key's version */
static int host_old_key_capture(struct efs_raft_host *h,efs_ino_t parent,uint8_t layout,const char *name,uint32_t dsh,
 int *guard,uint64_t *ver){
 (void)h;(void)name;uint32_t home=efs_kv_inode_shard(parent);*guard=layout==EFS_META_LAYOUT_SPLITTING && dsh!=home;
 *ver=0x100u*6+home+1;return EFS_OK;}
static int host_still_local(struct efs_raft_host *h,efs_ino_t dir,uint8_t routed){
 (void)h;(void)dir;(void)routed;still_local_calls++;assert(proposals && waited_upto==proposals);return EFS_OK;}
static int host_drop_parts(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,int *hint){
 (void)h;(void)t;(void)hint;phase_done=1;drops++;drop_parts_n=p->n;return EFS_OK;}
static int host_txn_commit(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,uint32_t coord,int *hint){
 (void)h;(void)t;(void)coord;(void)hint;assert(waited_upto==proposals);phase_done=1;commits++;commit_parts_n=p->n;return EFS_OK;}
static int host_aborted_busy(struct efs_raft_host *h,const struct efs_txid *t,uint32_t coord,int rc){(void)h;(void)t;(void)coord;return rc;}
/* after DECIDE: the reply's attributes; not a read of this attempt's PREPARE phase */
static int host_read_inode_lanes(struct efs_raft_host *h,efs_ino_t ino,int *hint){(void)h;(void)ino;(void)hint;assert(phase_done);return EFS_OK;}
static void set_inode_rc(struct efs_msg_inode_reply *out,int rc,int hint){(void)hint;final_rc=rc;out->status=rc?1:EFS_INODE_RPC_OK;}
static void stat_to_inode(const struct efs_meta_stat *st,struct efs_inode *ino){(void)st;(void)ino;}
uint8_t efs_kv_dir_lane(const char *name){(void)name;return 5;}
uint32_t efs_kv_lane_shard(efs_ino_t ino,uint8_t lane){return 100u+lane+(uint32_t)(ino&0xFu);}
/* a LOCAL name lives on the parent's shard, a HASHED or SPLITTING one on its lane's shard */
uint32_t efs_kv_dentry_shard(efs_ino_t parent,const char *name,uint8_t layout){
 return layout==EFS_META_LAYOUT_LOCAL?efs_kv_inode_shard(parent):efs_kv_lane_shard(parent,efs_kv_dir_lane(name));}
int efs_kv_key_dentry(uint32_t shard,efs_ino_t parent,const char *name,uint8_t *out,uint32_t *len){(void)parent;(void)name;out[0]=6;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_meta_pack_dentry(const struct efs_meta_dentry *d,uint8_t *out,uint32_t cap){memset(out,0,cap);wr64be(out,d->ino);return EFS_OK;}
int efs_kv_key_inode(uint32_t shard,efs_ino_t ino,uint8_t *out,uint32_t *len){(void)ino;out[0]=1;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_dseq(uint32_t shard,efs_ino_t dir,uint8_t lane,uint8_t *out,uint32_t *len){(void)dir;(void)lane;out[0]=2;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_lane(uint32_t shard,efs_ino_t ino,uint64_t gen,uint8_t lane,uint8_t *out,uint32_t *len){
 (void)ino;(void)gen;(void)lane;out[0]=4;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_dir_lane(uint32_t shard,efs_ino_t ino,uint64_t gen,uint8_t lane,uint8_t *out,uint32_t *len){return efs_kv_key_lane(shard,ino,gen,lane,out,len);}
int efs_kv_key_opid(uint32_t shard,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,uint8_t *out,uint32_t *len){
 (void)uuid;(void)epoch;out[0]=5;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
void efs_expiry_record_key(uint64_t ino,uint64_t gen,uint8_t out[EFS_EXPIRY_KEY_BYTES]){
 (void)gen;memset(out,0,EFS_EXPIRY_KEY_BYTES);out[0]=9;out[1]=(uint8_t)efs_kv_inode_shard(ino);}
int efs_meta_apply_getattr(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn coord,void *ctx,struct efs_meta_stat *out){
 (void)kv;(void)ino;(void)coord;(void)ctx;memset(out,0,sizeof(*out));return EFS_OK;}
uint32_t efs_txn_coordinator(const struct efs_txid *t,const struct efs_txn_parts *p){(void)t;return p->shard[0];}
int efs_opid_req_valid(const struct efs_opid_req *q){return q && q->id.seq;}
int efs_expiry_get(struct efs_kv *kv,uint64_t ino,uint64_t gen,struct efs_expiry_record *r){
 (void)kv;(void)ino;(void)gen;memset(r,0,sizeof(*r));return EFS_OK;}
int efs_txn_encode_excl_value(uint8_t *out,uint32_t cap,uint32_t *len,const uint8_t *e,uint32_t el,int op,const uint8_t *nv,uint32_t nl){
 (void)cap;(void)op;unsigned elen=e && el!=EFS_TXN_ABSENT?el:0,sum=0;for(uint32_t i=0;nv && i<nl;i++)sum+=nv[i];
 memset(out,0,9);out[0]=(uint8_t)elen;out[1]=(uint8_t)(elen>>8);out[2]=(uint8_t)sum;out[3]=(uint8_t)(sum>>8);*len=9;return EFS_OK;}
void efs_txn_encode_ino_delta(uint8_t out[EFS_TXN_REDUCE_INO_WIRE],const struct efs_txn_ino_delta *d){(void)d;out[0]=0;}
void efs_txn_encode_add(uint8_t out[EFS_TXN_REDUCE_ADD_WIRE],uint64_t add){(void)add;out[0]=0;}
void efs_txn_encode_opid(uint8_t out[EFS_TXN_REDUCE_OPID_WIRE],const struct efs_opid_req *q,const struct efs_opid_reply *r){(void)q;(void)r;out[0]=0;}
void efs_txn_encode_reduce(uint8_t out[EFS_TXN_REDUCE_WIRE],const struct efs_txn_reduce *red){(void)red;out[0]=0;}
'''

MAIN = r'''
static void reset(void){
 preps=fwds=refuse_fwd=0;memset(gseq,0,sizeof(gseq));
 pack_fail_at=pack_failed=0;
 proposals=blocking=batch_waits=waited_upto=commits=drops=drop_parts_n=0;
 fail_propose_at=phase_done=commit_parts_n=packs=oversize_at=last_seq=alone=still_local_calls=0;
 verdict=EFS_OK;trace[0]=0;final_rc=-999;memset(reads,0,sizeof(reads));g_disk.depth=0;
 for(int g=0;g<3;g++){g_h.r[g].role=EFS_RAFT_LEADER;g_h.r[g].voters=7;}
}
static void setup(uint32_t psh,uint8_t layout,uint64_t used,int no_opid,int expiry){
 NP=(8ull<<EFS_KV_SHARD_BITS)|psh;S_INO=(9ull<<EFS_KV_SHARD_BITS)|6u;LAYOUT=layout;USED=used;NO_OPID=no_opid;EXPIRY_PRESENT=expiry;
}
static void run(const char *label){
 struct efs_opid_req q;struct efs_msg_inode_reply out;
 memset(&q,0,sizeof(q));q.id.seq=NO_OPID?0:11;
 link_fn(S_INO,NP,"b",&q,&out);
 printf("%s: rc=%d preps=%u blocking=%u batch_waits=%u alone=%u reads_g0=%u reads_g2=%u commits=%u drops=%u\n",
        label,final_rc,preps,blocking,batch_waits,alone,reads[0],reads[2],commits,drops);
}
static int suite(void){
 struct {const char *label;uint32_t psh;uint8_t layout;uint64_t used;unsigned preps,over;int follower,no_opid,expiry;} cs[]={
  {"A-local-parent-one-group",4,EFS_META_LAYOUT_LOCAL,0,6,0,0},
  {"B-local-parent-two-groups",3,EFS_META_LAYOUT_LOCAL,0,6,0,0},
  {"C-hashed-parent-new-lane",4,EFS_META_LAYOUT_HASHED,0,7,0,0},
  {"D-splitting-parent-old-key",4,EFS_META_LAYOUT_SPLITTING,0,8,0,0},
  {"D-oversize",4,EFS_META_LAYOUT_SPLITTING,0,8,3,0},
  {"D-follower",4,EFS_META_LAYOUT_SPLITTING,0,8,0,1},
  {"A-no-opid",4,EFS_META_LAYOUT_LOCAL,0,5,0,0,1,0}, /* a request without an op-id: no op-id PREPARE */
  {"B-expiry-present",3,EFS_META_LAYOUT_LOCAL,0,6,0,0,0,1}, /* the expiry record PUT with its image */
 };
 int bad=0,trace_only=getenv("TRACE_ONLY")!=0;
 for(unsigned i=0;i<sizeof(cs)/sizeof(cs[0]);i++){
  reset();setup(cs[i].psh,cs[i].layout,cs[i].used,cs[i].no_opid,cs[i].expiry);
  oversize_at=cs[i].over;if(cs[i].follower)g_h.r[0].role=EFS_RAFT_FOLLOWER;
  run(cs[i].label);unsigned np_all=commit_parts_n,p=preps;
  printf("TRACE %d %s %s\n",VARIANT,cs[i].label,trace);
  if(trace_only)continue; /* generating the expected table from a serial source */
  CHECK("ok",final_rc==EFS_OK && commits==1 && !drops);CHECK("count",p==cs[i].preps);CHECK("still-local",still_local_calls==1);
  if(cs[i].over && !blocking)assert(last_seq>=cs[i].over && alone>=1); /* the oversize command went out alone, in order */
  if(blocking){printf("P1 FAIL %s: %u PREPAREs proposed and waited one at a time\n",cs[i].label,blocking);bad=1;}
  if(batch_waits!=1){printf("P1 FAIL %s: %u batch waits for %u PREPAREs, want 1\n",cs[i].label,batch_waits,p);bad=1;}
  if(reads[0]>1 || reads[2]>1){printf("R1 FAIL %s: quorum reads per group g0=%u g2=%u, want at most 1 each\n",cs[i].label,reads[0],reads[2]);bad=1;}
  /* P3: a refused PREPARE, then a proposal that fails in a flush */
  reset();setup(cs[i].psh,cs[i].layout,cs[i].used,cs[i].no_opid,cs[i].expiry);verdict=EFS_ERR_BUSY;run("refused");
  CHECK("refused-rc",final_rc==EFS_ERR_BUSY);CHECK("refused-no-decide",!commits);CHECK("refused-dropped",drops==1);CHECK("refused-all-parts",drop_parts_n==np_all);
  reset();setup(cs[i].psh,cs[i].layout,cs[i].used,cs[i].no_opid,cs[i].expiry);fail_propose_at=2;run("flush-fails");
  CHECK("flush-rc",final_rc!=EFS_OK);CHECK("flush-no-decide",!commits);CHECK("flush-dropped",drops==1);CHECK("flush-all-parts",drop_parts_n==np_all);
  /* a PREPARE that fails to encode (the third): the helper returns the error, waits on nothing, every part is dropped */
  reset();setup(cs[i].psh,cs[i].layout,cs[i].used,cs[i].no_opid,cs[i].expiry);pack_fail_at=3;run("pack-fails");
  CHECK("pack-rc",final_rc==EFS_ERR_INVAL);CHECK("pack-no-decide",!commits);CHECK("pack-dropped",drops==1);CHECK("pack-all-parts",drop_parts_n==np_all);
 }
 /* K290: forwarded proposals of one link(2). A group led elsewhere costs one per cohort of 8 PREPAREs that has any of
  * its own (devel: one per PREPARE); a refused forward drops every part and never reaches DECIDE. `elsewhere` is a
  * mask of raft group numbers. */
 static const struct {const char *label,*base;unsigned elsewhere,fwds;} fw[]={
  {"one-group-elsewhere","A-local-parent-one-group",4u,1},
  {"two-groups-group0-elsewhere","B-local-parent-two-groups",1u,1},
  {"two-groups-neither-led","B-local-parent-two-groups",5u,2},
  {"splitting-group2-elsewhere","D-splitting-parent-old-key",4u,1},
 };
 for(unsigned i=0;i<sizeof(fw)/sizeof(fw[0]) && !trace_only;i++){
  unsigned k=0;while(strcmp(cs[k].label,fw[i].base))k++;
  unsigned np_all=0,p=0;
  for(int refuse=-1;refuse<=1;refuse++){ /* -1: both led here, the reference; 0: led elsewhere; 1: and refusing */
   reset();setup(cs[k].psh,cs[k].layout,cs[k].used,cs[k].no_opid,cs[k].expiry);refuse_fwd=refuse==1;
   for(unsigned g=0;g<3;g+=2)if(refuse>=0 && fw[i].elsewhere>>g&1)g_h.r[g].role=EFS_RAFT_FOLLOWER;
   run(fw[i].label);
   if(refuse<0){np_all=commit_parts_n;p=preps;CHECK("fwd-reference",final_rc==EFS_OK && commits==1 && !fwds);continue;}
   if(refuse){CHECK("fwd-refused-rc",final_rc==EFS_ERR_BUSY);CHECK("fwd-refused-no-decide",!commits);
    CHECK("fwd-refused-dropped",drops==1);CHECK("fwd-refused-all-parts",drop_parts_n==np_all);continue;}
   CHECK("fwd-ok",final_rc==EFS_OK && commits==1 && !drops && preps==p);
   if(fwds!=fw[i].fwds){printf("K290 FAIL %s: %u forwarded proposals, want %u\n",fw[i].label,fwds,fw[i].fwds);bad=1;}
  }
 }
 if(bad)return 1;
 puts("link: PREPAREs batched, one wait, one quorum read per group, refusal drops every part PASS");
 return 0;
}
/* a failed assert ends the child with 128+SIGABRT without a core dump */
static void on_abort(int sig){_exit(128+sig);}
int main(void){
 for(VARIANT=0;VARIANT<(int)(sizeof(variants)/sizeof(variants[0]));VARIANT++){
  int st=0;pid_t pid;
  fflush(stdout);
  /* line-buffered: a child that aborts leaves no half line for the status line to join */
  if(!(pid=fork())){setvbuf(stdout,NULL,_IOLBF,0);signal(SIGABRT,on_abort);link_fn=variants[VARIANT];int rc=suite();fflush(stdout);_exit(rc);}
  if(pid<0 || waitpid(pid,&st,0)!=pid)return 2;
  printf("\nVARIANT %d %d\n",VARIANT,WIFEXITED(st)?WEXITSTATUS(st):-WTERMSIG(st));
 }
 return 0;
}
'''

# The PREPAREs per case in proposal order (see trace_add): "group:kind:op:key class:key shard", ":v<version>" on a
# GUARD or an EXCL (op 255: a payload command; key classes: 1 inode, 2 dseq, 4 lane, 5 opid, 6 dentry, 9 expiry).
# Produced by this harness with TRACE_ONLY=1 on devel c6440f028's serial source (`git show
# c6440f028:src/server/raft_host.c > f.c`, EFS_RAFT_HOST_SOURCE=f.c; the TRACE lines of variant 0). The comparison is
# strict about the order across groups too, although only the order within one group matters for correctness.
EXPECTED = {
    'A-local-parent-one-group': (
        '2:7:255:6:4:e0:s150', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4', '2:7:255:9:6:e0:s0', '2:4:255:1:6',),
    'B-local-parent-two-groups': (
        '0:7:255:6:3:e0:s150', '0:5:255:2:3', '0:6:255:5:3', '0:4:255:1:3', '2:7:255:9:6:e0:s0', '2:4:255:1:6',),
    'C-hashed-parent-new-lane': (
        '0:7:255:6:109:e0:s150', '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109', '2:7:255:9:6:e0:s0',
        '2:4:255:1:6', '2:4:255:1:4',),
    'D-splitting-parent-old-key': (
        '0:7:255:6:109:e0:s150', '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109', '2:7:255:9:6:e0:s0',
        '2:4:255:1:6', '2:4:255:1:4', '2:3:0:6:4:v1541',),
    'D-oversize': (
        '0:7:255:6:109:e0:s150', '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109', '2:7:255:9:6:e0:s0',
        '2:4:255:1:6', '2:4:255:1:4', '2:3:0:6:4:v1541',),
    'D-follower': (
        '0:7:255:6:109:e0:s150', '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109', '2:7:255:9:6:e0:s0',
        '2:4:255:1:6', '2:4:255:1:4', '2:3:0:6:4:v1541',),
    'A-no-opid': (
        '2:7:255:6:4:e0:s150', '2:5:255:2:4', '2:4:255:1:4', '2:7:255:9:6:e0:s0', '2:4:255:1:6',),
    'B-expiry-present': (
        '0:7:255:6:3:e0:s150', '0:5:255:2:3', '0:6:255:5:3', '0:4:255:1:3', '2:7:255:9:6:e320:s90', '2:4:255:1:6',),
}


def compile_run(src, d, name):
    c = Path(d) / (name + '.c')
    c.write_text(src)
    exe = Path(d) / name
    cc = shlex.split(os.environ.get('CC', 'cc'))
    r = subprocess.run(cc + ['-std=gnu11', '-w', '-DEFS_FAULTS=0', '-I' + str(root / 'include'), '-I' + str(root / 'src/server'),
                             str(c), '-o', str(exe), '-lpthread'], capture_output=True, text=True)
    assert r.returncode == 0, (name, r.stderr[-3000:])
    return subprocess.run([str(exe)], capture_output=True, text=True)


def by_group(t):
    """a list's PREPAREs grouped by raft group, each group's order kept"""
    return tuple(sorted(t, key=lambda e: e.split(':')[0]))


# with a group led elsewhere only the order inside a group is fixed (K290 forwards a group's PREPAREs together)
EXPECTED.update({k: by_group(v) for k, v in EXPECTED.items() if k.endswith('-follower')})


def traces(out, k=0):
    """variant k's PREPARE lists by case"""
    return {x[2]: by_group(x[3:]) if x[2].endswith('-follower') else tuple(x[3:]) for x in (l.split(' ') for l in out.splitlines()) if x[0] == 'TRACE' and x[1] == str(k)}


def segment(out, k):
    """what variant k's child printed (the children run one at a time; each is followed by its status line)"""
    parts = re.split(r'\n\nVARIANT \d+ -?\d+\n', '\n' + out)
    return parts[k]


def verdicts(out):
    """variant -> the exit status of its child (a negative number: the signal)"""
    return {int(x[1]): int(x[2]) for x in (l.split(' ') for l in out.splitlines()) if x[0] == 'VARIANT'}


def mutants(s):
    """mutants of the helper and the handler; none on the serial source (devel, the red case)"""
    if 'struct host_link_prep {' not in s:
        return
    a = s.index('static int host_link_txn_prepare(')
    b = s.index('\n}\n', s.index('void server_raft_host_link(', a))
    u = s[a:b]

    def sub(pat, rep):
        m = re.sub(pat, rep, u, count=1, flags=re.S)
        return None if m == u else s[:a] + m + s[b:]

    # a step that failed to encode: the cohort is flushed and waited as if it had (a reference never filled)
    yield 'cohort-end-ignores-error', sub(r'rc = host_command_cohort_end\(&cohort, rc, c->hint\);', 'rc = host_command_cohort_end(&cohort, EFS_OK, c->hint);')
    yield 'no-batch-wait', sub(r'rc = host_wait_refs\(h, refs, np, c->hint\);', 'rc = EFS_OK;')
    yield 'dseq-bump-serial', sub(r'(host_prep_dseq_bump\(h, c->dsh, t, parts, c->k_dseq, c->ks,) &refs\[np\+\+\]', r'\1 NULL')
    yield 'still-local-before-wait', sub(r'rc = host_link_txn_prepare\(&lp\);',
                                         'rc = host_still_local(h, new_parent, dprow.layout);\n            if (rc == EFS_OK) rc = host_link_txn_prepare(&lp);')
    yield 'no-drop-on-refusal', sub(r'if \(rc != EFS_OK\)\n\s*\(void\)host_drop_parts\(h, &t, &parts, &hint\);', 'if (rc != EFS_OK) ;')
    yield 'drop-first-part-only', sub(r'if \(rc != EFS_OK\)\n\s*\(void\)host_drop_parts\(h, &t, &parts, &hint\);',
                                      'if (rc != EFS_OK) { struct efs_txn_parts few = parts; few.n = 1; (void)host_drop_parts(h, &t, &few, &hint); }')
    yield 'opid-dropped', sub(r'if \(rc == EFS_OK && host_has_opid\(c->q\)\)\n\s*rc = host_prep_opid\([^;]*;', ';')
    yield 'old-key-guard-version-0', sub(r'(host_old_key_prep\(h, c->new_parent, c->new_name, t, parts,) c->old_ver,', r'\1 0,')
    yield 'lane-stamp-on-parent-shard', sub(r'host_prep_lane_stamp\(h, c->dsh,', 'host_prep_lane_stamp(h, c->psh,')
    # link() onto a name that exists must fail with EEXIST: the dentry's expected image must stay "absent/tombstone"
    yield 'dentry-expects-new-value', sub(r'c->d_before,\s*c->d_before_bytes, c->v_dent,', 'c->v_dent, EFS_META_DENT_BYTES, c->v_dent,')


# each mutant and the check that must kill it: a failed check's text (ASSERT lines, "P1/R1 FAIL" lines), or
# DIFFERS (the child passes every check, and its PREPARE lists differ from EXPECTED)
DIFFERS = 'PREPAREs differ'
KILLED_BY = [
    ('cohort-end-ignores-error', 'ASSERT pack-no-wait'),
    ('no-batch-wait', 'ASSERT proposals && waited_upto==proposals'),
    ('dseq-bump-serial', 'ASSERT seq==last_seq+1'),  # proposed outside the cohort, ahead of the dentry it holds
    ('still-local-before-wait', 'ASSERT proposals && waited_upto==proposals'),
    ('no-drop-on-refusal', 'ASSERT refused-dropped'),
    ('drop-first-part-only', 'ASSERT refused-all-parts'),
    ('opid-dropped', 'ASSERT count'),
    ('old-key-guard-version-0', DIFFERS),
    ('lane-stamp-on-parent-shard', DIFFERS),
    ('dentry-expects-new-value', DIFFERS),
]
WANT = [n for n, _ in KILLED_BY]


def main():
    s = csrc.module('raft_host')
    ms = list(mutants(s))
    for name, text in ms:
        assert text is not None, ('mutant did not apply', name)
    # devel (the red case) has no helper: no mutants, so the run reaches the P1 lines
    assert [n for n, _ in ms] == (WANT if 'struct host_link_prep {' in s else []), [n for n, _ in ms]
    with tempfile.TemporaryDirectory(prefix='efs-txn-prepare-batch-link-') as d:
        r = compile_run(program(s, [s] + [t for _, t in ms]), d, 'variants')
        assert r.returncode == 0, ('link batch', r.returncode, r.stdout[-3000:], r.stderr[-2000:])
        rc = verdicts(r.stdout)
        assert sorted(rc) == list(range(len(ms) + 1)), sorted(rc)
        sys.stdout.write(r.stdout.split('\n\nVARIANT 0 ', 1)[0] + '\n')
        assert rc[0] == 0, ('link batch', rc[0], r.stdout[-3000:])
        got = traces(r.stdout)
        for lab, want in EXPECTED.items():
            assert got.get(lab) == want, ('PREPAREs differ from the serial source', lab, got.get(lab), want)
        assert set(got) == set(EXPECTED), sorted(got)
        for k, (name, want) in enumerate(KILLED_BY, 1):
            seg = segment(r.stdout, k)
            if want == DIFFERS:
                ok = rc[k] == 0 and traces(r.stdout, k) != EXPECTED
                how = DIFFERS
            else:
                fired = [l for l in seg.splitlines() if l.startswith('ASSERT ') or ' FAIL ' in l]
                ok = rc[k] != 0 and bool(fired) and fired[0].startswith(want)
                how = 'rc=%d, %s' % (rc[k], fired[0] if fired else 'no check named')
            assert ok, ('mutant not killed by its check', name, want, rc[k], seg[-1500:])
            print('mutant %s killed (%s)' % (name, how))
    print('txn prepare batch link: PASS')


main()

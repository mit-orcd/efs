#!/usr/bin/env python3
"""Namespace transactions propose their PREPAREs as one batch and read each raft group's quorum state once.

host_unlink_txn, cut from raft_host.c with its PREPARE helpers and the command cohort, is compiled against stubs that
count, for one call:
  - blocking proposal waits (host_propose_wait: propose one entry and wait for its apply) in the PREPARE phase,
  - batch waits (host_wait_refs) and the proposals they cover,
  - quorum reads (host_read_index) per raft group before the PREPAREs.

Required, for every case:
  P1  no host_propose_wait before DECIDE: every PREPARE goes through the cohort, and one host_wait_refs covers them.
  P2  every proposed PREPARE has applied (was covered by host_wait_refs) before host_still_local and before DECIDE.
  P3  a refused PREPARE (BUSY verdict) or a failed proposal (NOT_PRIMARY in the cohort flush) drops every
      participant shard (host_drop_parts gets the full parts) and never reaches DECIDE.
  R1  one quorum read per raft group per attempt: the parent's and the inode's group is the same and is read once.

The cases: a LOCAL parent with parent and inode in one group and the dentry in the other (two links: the inode row is
a delta); the same with no op-id (the opid step proposes nothing and must not be counted); a last link with no lease,
whose reap marker's anchor shard is the parent's shard (the marker PREPARE after the loop); a HASHED parent whose
dentry drop puts a tombstone (host_dent_drop_prep) and stamps the lane.

K290: with the real host_cohort_group_prepare, a group led elsewhere costs one forwarded proposal (one TXN_BATCH), not
one per PREPARE, and a refused forward drops every part and never reaches DECIDE.

Mutants of the source must fail: one PREPARE proposed and waited alone (host_prep_dseq_bump with a NULL reference),
the batch wait skipped, and the inode group read again."""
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


def program(s):
    st = s.index('#define HOST_STAGED_TXNS')
    st_end = s.index('\n}\n', s.index('static int host_txn_stage(', st)) + 3
    fns = ['static int host_parts_add(', 'static int host_prep(', 'static int host_prep_async(',
           'static int host_prep_raw_pack(', 'static int host_prep_raw(', 'static int host_prep_value(',
           'static int host_prep_ino_delta(', 'static int host_prep_dseq_bump(', 'static int host_has_opid(',
           'static int host_prep_opid(', 'static int host_prep_lane_stamp(', 'static int host_dent_drop_prep(', 'static int host_rmdir_victim_prepare(']
    body = '\n'.join(cut(s, f) for f in fns)
    ha = hb = 0  # devel (the red case) has no PREPARE helper
    if 'struct host_unlink_prep {' in s:
        ha = s.index('struct host_unlink_prep {')
        hb = s.index('\n}\n', s.index('static int host_unlink_txn_prepare(', ha)) + 3
    unlink = cut(s, 'static void host_unlink_txn(')
    return HEAD + csrc.forward_prepare(s) + s[st:st_end] + body + s[ha:hb] + unlink + MAIN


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
struct efs_raft {int role;unsigned voters;};
struct efs_raft_disk {unsigned depth;};
struct efs_raft_host {pthread_mutex_t mu;struct efs_raft_disk *disk;struct efs_kv *kv;struct efs_raft r[3];
 uint64_t expiry_removed,expiry_size_unknown,expiry_namespace_bytes,expiry_last_delete_us;};
static struct efs_raft_disk g_disk;
static struct efs_raft_host g_h={.mu=PTHREAD_MUTEX_INITIALIZER,.disk=&g_disk};
static struct efs_raft_host *g_host=&g_h;
struct host_idx_ref {uint8_t group;uint64_t idx;uint64_t term;};
struct host_ug {struct efs_meta_pin_plan *plan;struct efs_txid txid;int on;};
/* counters of one call */
static unsigned proposals,blocking,batch_waits,waited_upto,commits,drops,drop_parts_n,reads[3],lane_reads;
static unsigned still_local_calls,fail_propose_at,phase_done,depth_max,commit_parts_n;
static unsigned packs,oversize_at,last_seq,alone,holds;static int EXP,DELLOC;
static int verdict;           /* host_wait_refs / host_propose_wait verdict for PREPAREs */
static int final_rc;
/* the case */
static efs_ino_t P_INO,F_INO;static uint32_t DSH;static uint8_t LAYOUT;static uint32_t NLINK;static int TOMB;
static uint64_t now_ns(void){return 1000;}
static uint64_t now_us_(void){return 1;}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static inline int host_accepting(const struct efs_raft_host *h){(void)h;return 1;}
static int host_namespace_capacity(const char *phase,uint32_t used){(void)phase;(void)used;return EFS_ERR_OVERFLOW;}
static struct efs_raft *group_raft(struct efs_raft_host *h,uint8_t g){return &h->r[g];}
int efs_raft_role(const struct efs_raft *r){return r->role;}
uint32_t efs_raft_voters(const struct efs_raft *r){return r->voters;}
int efs_raft_disk_sync_hold(struct efs_raft_disk *d){holds++;d->depth++;if(d->depth>depth_max)depth_max=d->depth;return 0;}
void efs_telemetry_log(int critical,const char *f,...){(void)critical;(void)f;}
''' + csrc.FORWARD_STUBS + r'''
static int host_propose_mode(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,
 uint64_t *idx,uint64_t *term,int *hint,int local){
 (void)hint;assert(!phase_done);
 int follower=h->r[group].role!=EFS_RAFT_LEADER,split=h->r[0].role!=EFS_RAFT_LEADER||h->r[2].role!=EFS_RAFT_LEADER;
 if(!local)alone++;
 const uint8_t *one[8];uint32_t len[8];unsigned members=stub_members(cmd,n,follower,one,len);
 for(unsigned m=0;m<members;m++){
  unsigned seq=(unsigned)one[m][19]<<8|one[m][20];
  /* commands reach the log in the order they were packed; with a group led elsewhere, in that order per group */
  if(split)assert(seq>gseq[group]);else assert(seq==last_seq+1);
  last_seq=gseq[group]=seq;
  if(len[m]>2560u)assert(seq==oversize_at); /* HOST_CMD_COHORT_CMD_MAX, defined after these stubs */
  preps++;
 }
 proposals++;if(fail_propose_at && proposals==fail_propose_at)return EFS_ERR_NOT_PRIMARY;
 if(follower){fwds++;if(refuse_fwd)return EFS_ERR_BUSY;}
 *idx=proposals;*term=7;return EFS_OK;
}
static int host_propose(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,
 uint64_t *idx,uint64_t *term,int *hint){return host_propose_mode(h,group,cmd,n,idx,term,hint,0);}
static int host_report_release(struct efs_raft_host *h,int held){(void)held;h->disk->depth--;return EFS_OK;}
/* the serial path: propose one entry and wait for its apply */
static int host_propose_wait(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,int *hint){
 (void)h;(void)group;(void)cmd;(void)n;(void)hint;assert(!phase_done);
 last_seq++;blocking++;preps++;proposals++;waited_upto=proposals;
 if(fail_propose_at && proposals==fail_propose_at)return EFS_ERR_NOT_PRIMARY;
 return verdict;
}
static int host_wait_refs(struct efs_raft_host *h,struct host_idx_ref *refs,int n,int *hint){
 (void)h;(void)hint;assert(!phase_done);batch_waits++;
 for(int i=0;i<n;i++){assert(refs[i].idx>=1 && refs[i].idx<=proposals && refs[i].term==7);}
 /* every entry proposed so far is covered: the refs are exactly the cohort's */
 assert(stub_entries(refs,n)+blocking==proposals);
 waited_upto=proposals;return verdict;
}
static uint32_t pack_prep(uint8_t *out,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
 const uint8_t *key,uint32_t klen,uint64_t expected,int op,const uint8_t *val,uint32_t vlen){
 (void)p;(void)key;(void)klen;(void)expected;(void)op;(void)val;(void)vlen;
 uint8_t *b=stub_header(out,kind,t);packs++;b[0]=(uint8_t)(packs>>8);b[1]=(uint8_t)packs;return packs==oversize_at?3000:32;}
static uint32_t pack_prep_raw(uint8_t *out,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
 const uint8_t *key,uint32_t klen,const uint8_t *pay,uint32_t plen){
 (void)p;(void)key;(void)klen;(void)pay;(void)plen;
 uint8_t *b=stub_header(out,kind,t);packs++;b[0]=(uint8_t)(packs>>8);b[1]=(uint8_t)packs;return packs==oversize_at?3000:32;}
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){(void)h;(void)hint;assert(!proposals);reads[g]++;return EFS_OK;}
static int host_txn_coord(void *user,const struct efs_txid *t,uint32_t coord_shard,int *dec){(void)user;(void)t;(void)coord_shard;(void)dec;return EFS_OK;}
static int host_row_lanes_hosted(struct efs_raft_host *h,efs_ino_t ino,const struct efs_meta_row *row){(void)h;(void)ino;(void)row;return 1;}
static void host_need_both(uint8_t *need){(void)need;}
static void host_fwd_unlink(struct efs_raft_host *h,efs_ino_t parent,const char *name,int is_dir,const struct efs_opid_req *q,
 const struct efs_victim *v,struct efs_msg_inode_reply *out,const uint8_t *need,int nn){
 (void)h;(void)parent;(void)name;(void)is_dir;(void)q;(void)v;(void)out;(void)need;(void)nn;abort();}
static int host_ug_capture(struct efs_raft_host *h,struct host_ug *u,struct efs_meta_row *row,int *hint,uint8_t covered){
 (void)h;(void)u;(void)row;(void)hint;(void)covered;return EFS_OK;}
static int host_victim_check(struct efs_raft_host *h,const struct efs_victim *v,efs_ino_t ino,uint64_t gen,
 const struct efs_meta_row *row,int *hint,uint8_t covered){(void)h;(void)v;(void)ino;(void)gen;(void)row;(void)hint;(void)covered;return EFS_OK;}
static int opened; /* an OPEN applied between the first lease read and the PREPAREs */
static int host_victim_lease_moved(struct efs_raft_host *h,const struct efs_meta_row *victim){(void)h;(void)victim;return opened?EFS_ERR_STALE:EFS_OK;} /* K626: the second lease read */
static int host_ug_txid(struct efs_raft_host *h,struct host_ug *u,struct efs_txn_parts *parts){(void)h;(void)u;(void)parts;abort();}
static int host_ug_pin(struct efs_raft_host *h,struct host_ug *u,int *hint){(void)h;(void)u;(void)hint;abort();}
static int host_ug_pack(const struct host_ug *u,uint8_t tag,uint8_t *out,uint32_t cap,uint32_t *n){(void)u;(void)tag;(void)out;(void)cap;(void)n;abort();}
static void host_ug_free(struct host_ug *u){(void)u;}
static int host_still_local(struct efs_raft_host *h,efs_ino_t dir,uint8_t routed){
 (void)h;(void)dir;(void)routed;still_local_calls++;assert(waited_upto==proposals);return EFS_OK;}
static int host_drop_parts(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,int *hint){
 (void)h;(void)t;(void)hint;phase_done=1;drops++;drop_parts_n=p->n;return EFS_OK;}
static int host_txn_commit(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,uint32_t coord,int *hint){
 (void)h;(void)t;(void)coord;(void)hint;assert(waited_upto==proposals);phase_done=1;commits++;commit_parts_n=p->n;return EFS_OK;}
static int host_txn_commit_ex(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,uint32_t coord,
 int *hint,const uint8_t *d,uint32_t dn){(void)d;(void)dn;return host_txn_commit(h,t,p,coord,hint);}
static int host_aborted_busy(struct efs_raft_host *h,const struct efs_txid *t,uint32_t coord,int rc){(void)h;(void)t;(void)coord;return rc;}
static int host_read_inode_lanes(struct efs_raft_host *h,efs_ino_t ino,int *hint){(void)h;(void)ino;(void)hint;lane_reads++;return EFS_OK;}
static void fill_txid(struct efs_raft_host *h,struct efs_txid *t){(void)h;memset(t,1,sizeof(*t));}
static void set_inode_rc(struct efs_msg_inode_reply *out,int rc,int hint){(void)hint;final_rc=rc;out->status=rc?1:EFS_INODE_RPC_OK;}
static int dirop_fail_on(int rc){return rc!=EFS_OK;}
static void stat_to_inode(const struct efs_meta_stat *st,struct efs_inode *ino){(void)st;(void)ino;}
uint32_t efs_kv_dentry_shard(efs_ino_t parent,const char *name,uint8_t layout){(void)parent;(void)name;(void)layout;return DSH;}
uint8_t efs_kv_dir_lane(const char *name){(void)name;return 5;}
uint32_t efs_kv_lane_shard(efs_ino_t ino,uint8_t lane){(void)ino;(void)lane;return DSH;}
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *out){
 (void)kv;assert(ino==P_INO);memset(out,0,sizeof(*out));out->ino=ino;out->mode=S_IFDIR|0755;out->nlink=2;out->layout=LAYOUT;out->generation=1;return EFS_OK;}
int efs_meta_apply_resolve_tx(struct efs_kv *kv,efs_ino_t parent,const char *name,efs_txn_coord_fn coord,void *ctx,
 struct efs_meta_dentry *dent,struct efs_meta_row *row){
 (void)kv;(void)parent;(void)name;(void)coord;(void)ctx;memset(dent,0,sizeof(*dent));dent->ino=F_INO;
 memset(row,0,sizeof(*row));row->ino=F_INO;row->mode=S_IFREG|0644;row->nlink=NLINK;row->generation=1;return EFS_OK;}
int efs_meta_apply_resolve_tx_image(struct efs_kv *kv,efs_ino_t parent,const char *name,efs_txn_coord_fn coord,void *ctx,
 struct efs_meta_dentry *dent,struct efs_meta_row *row,uint8_t *image){
 memset(image,0,EFS_META_INO_BYTES);return efs_meta_apply_resolve_tx(kv,parent,name,coord,ctx,dent,row);}
int efs_meta_capture_dentry_drop(struct efs_kv *kv,const struct efs_meta_row *parent_row,efs_ino_t parent,const char *name,
 const struct efs_meta_dentry *expected,struct efs_meta_dentry_drop *out){
 (void)kv;(void)parent_row;(void)parent;(void)name;(void)expected;memset(out,0,sizeof(*out));
 if(TOMB){out->put_tomb=1;out->hsh=DSH;out->kh=4;out->hash_len=EFS_META_DENT_BYTES;}
 if(DELLOC){out->del_loc=1;out->psh=5;out->kl=4;out->loc_len=EFS_META_DENT_BYTES;}
 return EFS_OK;}
int efs_kv_key_inode(uint32_t shard,efs_ino_t ino,uint8_t *out,uint32_t *len){(void)shard;(void)ino;out[0]=1;*len=4;return EFS_OK;}
int efs_kv_key_dseq(uint32_t shard,efs_ino_t dir,uint8_t lane,uint8_t *out,uint32_t *len){(void)shard;(void)dir;(void)lane;out[0]=2;*len=4;return EFS_OK;}
int efs_kv_key_reap(uint32_t shard,efs_ino_t ino,uint8_t *out,uint32_t *len){(void)shard;(void)ino;out[0]=3;*len=4;return EFS_OK;}
int efs_kv_key_lane(uint32_t shard,efs_ino_t ino,uint64_t gen,uint8_t lane,uint8_t *out,uint32_t *len){
 (void)shard;(void)ino;(void)gen;(void)lane;out[0]=4;*len=4;return EFS_OK;}
int efs_kv_key_dir_lane(uint32_t shard,efs_ino_t ino,uint64_t gen,uint8_t lane,uint8_t *out,uint32_t *len){return efs_kv_key_lane(shard,ino,gen,lane,out,len);}
int efs_kv_key_opid(uint32_t shard,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,uint8_t *out,uint32_t *len){
 (void)shard;(void)uuid;(void)epoch;out[0]=5;*len=4;return EFS_OK;}
int efs_txn_ver_get(struct efs_kv *kv,const uint8_t *key,uint32_t klen,uint64_t *ver){(void)kv;(void)key;(void)klen;*ver=0;return EFS_OK;}
void efs_meta_pack_reap(uint8_t *p,uint64_t generation,uint64_t active_lanes){(void)generation;(void)active_lanes;p[0]=0;}
int efs_lease_any(struct efs_kv *kv,efs_ino_t ino,uint64_t gen){(void)kv;(void)ino;(void)gen;return 0;}
int efs_meta_apply_getattr(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn coord,void *ctx,struct efs_meta_stat *out){
 (void)kv;(void)ino;(void)coord;(void)ctx;memset(out,0,sizeof(*out));return EFS_OK;}
uint32_t efs_txn_coordinator(const struct efs_txid *t,const struct efs_txn_parts *p){(void)t;return p->shard[0];}
int efs_opid_req_valid(const struct efs_opid_req *q){return q && q->id.seq;}
int efs_txn_encode_excl_value(uint8_t *out,uint32_t cap,uint32_t *len,const uint8_t *e,uint32_t el,int op,const uint8_t *nv,uint32_t nl){
 (void)cap;(void)e;(void)el;(void)op;(void)nv;(void)nl;out[0]=0;*len=9;return EFS_OK;}
void efs_txn_encode_ino_delta(uint8_t out[EFS_TXN_REDUCE_INO_WIRE],const struct efs_txn_ino_delta *d){(void)d;out[0]=0;}
void efs_txn_encode_add(uint8_t out[EFS_TXN_REDUCE_ADD_WIRE],uint64_t add){(void)add;out[0]=0;}
void efs_txn_encode_opid(uint8_t out[EFS_TXN_REDUCE_OPID_WIRE],const struct efs_opid_req *q,const struct efs_opid_reply *r){(void)q;(void)r;out[0]=0;}
void efs_txn_encode_reduce(uint8_t out[EFS_TXN_REDUCE_WIRE],const struct efs_txn_reduce *red){(void)red;out[0]=0;}
/* expiry: a due record (deadline 500, revision 3) under a covering policy of the parent folder */
int efs_expiry_get(struct efs_kv *kv,uint64_t ino,uint64_t gen,struct efs_expiry_record *r){
 (void)kv;assert(EXP && ino==F_INO && gen==1);memset(r,0,sizeof(*r));r->deadline_ns=500;r->revision=3;
 r->root=P_INO;r->root_generation=1;r->parent=P_INO;strcpy(r->name,"f");return EFS_OK;}
int efs_expiry_plan(struct efs_kv *kv,uint64_t ino,uint64_t gen,uint64_t e,const struct efs_expiry_record *r,struct efs_expiry_change *c){
 (void)kv;(void)ino;(void)gen;(void)e;(void)r;memset(c,0,sizeof(*c));c->record_key[0]=9;return EFS_OK;}
void efs_expiry_policy_key(uint64_t root,uint64_t gen,uint8_t out[EFS_EXPIRY_KEY_BYTES]){(void)root;(void)gen;memset(out,0,EFS_EXPIRY_KEY_BYTES);out[0]=8;}
int efs_expiry_covered(const uint8_t *policy,uint32_t policy_len){(void)policy;return policy_len==EFS_EXPIRY_POLICY_BYTES;}
static int kv_get(void *ctx,const uint8_t *key,uint32_t klen,uint8_t *val,uint32_t *vlen){
 (void)ctx;assert(EXP && klen==EFS_EXPIRY_KEY_BYTES);
 if(key[0]==8){memset(val,0,EFS_EXPIRY_POLICY_BYTES);*vlen=EFS_EXPIRY_POLICY_BYTES;return EFS_OK;}
 memset(val,0,EFS_EXPIRY_RECORD_BYTES);val[7]=(uint8_t)500;val[6]=(uint8_t)(500>>8);val[15]=3;*vlen=EFS_EXPIRY_RECORD_BYTES;return EFS_OK;}
static const struct efs_kv_ops g_kv_ops={.get=kv_get};
static struct efs_kv g_kv={.ops=&g_kv_ops};
'''

MAIN = r'''
static void reset(void){
 preps=fwds=refuse_fwd=0;memset(gseq,0,sizeof(gseq));
 proposals=blocking=batch_waits=waited_upto=commits=drops=drop_parts_n=lane_reads=still_local_calls=0;
 packs=oversize_at=last_seq=alone=holds=0;g_h.kv=&g_kv;
 fail_propose_at=phase_done=depth_max=0;verdict=EFS_OK;final_rc=-999;memset(reads,0,sizeof(reads));g_disk.depth=0;
 for(int g=0;g<3;g++){g_h.r[g].role=EFS_RAFT_LEADER;g_h.r[g].voters=7;}
}
/* parent shard 1 and file shard 3: group 0; dentry shard 4: group 2 */
static void layout_case(uint8_t layout,uint32_t nlink,int tomb,int delloc,int exp){
 P_INO=(7ull<<EFS_KV_SHARD_BITS)|1u;F_INO=(9ull<<EFS_KV_SHARD_BITS)|3u;DSH=4;LAYOUT=layout;NLINK=nlink;TOMB=tomb;
 DELLOC=delloc;EXP=exp;
}
static unsigned run(const char *label,int with_opid,unsigned *nprep){
 struct efs_opid_req q;struct efs_msg_inode_reply out;struct efs_expiry_due due;
 memset(&q,0,sizeof(q));q.id.seq=with_opid?11:0;
 memset(&due,0,sizeof(due));due.deadline_ns=500;due.ino=F_INO;due.generation=1;due.revision=3;due.parent=P_INO;
 due.root=P_INO;due.root_generation=1;strcpy(due.name,"f");
 if(EXP)host_unlink_txn(P_INO,"f",NULL,NULL,&due,1000,&out);
 else host_unlink_txn(P_INO,"f",with_opid?&q:NULL,NULL,NULL,0,&out);
 *nprep=preps;
 printf("%s: rc=%d preps=%u blocking=%u batch_waits=%u alone=%u holds=%u reads_g0=%u reads_g2=%u commits=%u drops=%u\n",
        label,final_rc,preps,blocking,batch_waits,alone,holds,reads[0],reads[2],commits,drops);
 return blocking;
}
int main(int argc,char **argv){
 (void)argc;(void)argv;
 /* over: pack number of a command larger than a cohort slot (0: none); follower: group 2 not led here */
 struct {const char *label;uint8_t layout;uint32_t nlink;int tomb,delloc,exp,opid;unsigned min_preps,over;int follower;} cs[]={
  {"local-two-links",EFS_META_LAYOUT_LOCAL,2,0,0,0,1,4,0,0},
  {"local-two-links-no-opid",EFS_META_LAYOUT_LOCAL,2,0,0,0,0,3,0,0},
  {"local-last-link-reap",EFS_META_LAYOUT_LOCAL,1,0,0,0,1,5,0,0},
  {"hashed-tomb-lane",EFS_META_LAYOUT_HASHED,2,1,0,0,1,5,0,0},
  {"expiry-nine-prepares",EFS_META_LAYOUT_HASHED,1,1,1,1,0,9,0,0},
  {"expiry-nine-oversize",EFS_META_LAYOUT_HASHED,1,1,1,1,0,9,4,0},
  {"expiry-nine-follower",EFS_META_LAYOUT_HASHED,1,1,1,1,0,9,0,1},
 };
 int bad=0;
 for(unsigned i=0;i<sizeof(cs)/sizeof(cs[0]);i++){
  unsigned n;reset();layout_case(cs[i].layout,cs[i].nlink,cs[i].tomb,cs[i].delloc,cs[i].exp);
  oversize_at=cs[i].over;if(cs[i].follower)g_h.r[2].role=EFS_RAFT_FOLLOWER;
  unsigned b=run(cs[i].label,cs[i].opid,&n);unsigned np_all=commit_parts_n;
  if(cs[i].over && !b)assert(last_seq>=cs[i].over && alone>=1); /* the oversize command went out alone, in order */
  assert(final_rc==EFS_OK && commits==1 && !drops && still_local_calls==1 && n>=cs[i].min_preps);
  if(b){printf("P1 FAIL %s: %u PREPAREs proposed and waited one at a time\n",cs[i].label,b);bad=1;}
  if(batch_waits!=1){printf("P1 FAIL %s: %u batch waits, want 1\n",cs[i].label,batch_waits);bad=1;}
  if(reads[0]!=1 || reads[2]!=1){printf("R1 FAIL %s: quorum reads per group g0=%u g2=%u, want 1 and 1\n",cs[i].label,reads[0],reads[2]);bad=1;}
  /* P3: a refused PREPARE, then a proposal that fails in the flush */
  reset();layout_case(cs[i].layout,cs[i].nlink,cs[i].tomb,cs[i].delloc,cs[i].exp);verdict=EFS_ERR_BUSY;run("refused",1,&n);
  assert(final_rc==EFS_ERR_BUSY && !commits && drops==1 && drop_parts_n==np_all);
  reset();layout_case(cs[i].layout,cs[i].nlink,cs[i].tomb,cs[i].delloc,cs[i].exp);fail_propose_at=2;run("flush-fails",1,&n);
  assert(final_rc!=EFS_OK && !commits && drops==1 && drop_parts_n==np_all);
 }
 /* K290: forwarded proposals of one unlink(2) of up to 8 PREPAREs: one per group led elsewhere (devel: one per
  * PREPARE); a refused forward drops every part and never reaches DECIDE. `elsewhere` is a mask of raft group numbers */
 static const struct {const char *label;unsigned base,elsewhere,fwds;} fw[]={
  {"last-link-group0-elsewhere",2,1u,1},
  {"hashed-group2-elsewhere",3,4u,1},
  {"hashed-neither-led",3,5u,2},
 };
 for(unsigned i=0;i<sizeof(fw)/sizeof(fw[0]);i++){
  unsigned k=fw[i].base,n,np_all=0,p=0;
  for(int refuse=-1;refuse<=1;refuse++){ /* -1: both led here, the reference; 0: led elsewhere; 1: and refusing */
   reset();layout_case(cs[k].layout,cs[k].nlink,cs[k].tomb,cs[k].delloc,cs[k].exp);refuse_fwd=refuse==1;
   for(unsigned g=0;g<3;g+=2)if(refuse>=0 && fw[i].elsewhere>>g&1)g_h.r[g].role=EFS_RAFT_FOLLOWER;
   run(fw[i].label,cs[k].opid,&n);
   if(refuse<0){np_all=commit_parts_n;p=n;assert(final_rc==EFS_OK && commits==1 && !fwds && n<=8);continue;}
   if(refuse){assert(final_rc==EFS_ERR_BUSY && !commits && drops==1 && drop_parts_n==np_all);continue;}
   assert(final_rc==EFS_OK && commits==1 && !drops && n==p);
   if(fwds!=fw[i].fwds){printf("K290 FAIL %s: %u forwarded proposals, want %u\n",fw[i].label,fwds,fw[i].fwds);bad=1;}
  }
 }
 /* K626: an OPEN between the two lease reads of a last link's removal, by unlink() and by expiry: STALE, every part
  * dropped (the deadline record with them), so a later attempt finds the lease and keeps the row */
 for(unsigned k=2;k<=4;k+=2){
  unsigned n,np_all;reset();layout_case(cs[k].layout,cs[k].nlink,cs[k].tomb,cs[k].delloc,cs[k].exp);
  run(cs[k].label,cs[k].opid,&n);np_all=commit_parts_n;
  reset();layout_case(cs[k].layout,cs[k].nlink,cs[k].tomb,cs[k].delloc,cs[k].exp);opened=1;run("open-between",cs[k].opid,&n);opened=0;
  if(final_rc!=EFS_ERR_STALE || commits || drops!=1 || drop_parts_n!=np_all){
   printf("K626 FAIL %s: the row was removed under an OPEN (rc=%d commits=%u)\n",cs[k].label,final_rc,commits);bad=1;}
 }
 if(bad)return 1;
 puts("unlink-txn: PREPAREs batched (one wait), one quorum read per group, refusal drops every part PASS");
 return 0;
}
'''


def compile_run(src, d, name):
    c = Path(d) / (name + '.c')
    c.write_text(src)
    exe = Path(d) / name
    cc = shlex.split(os.environ.get('CC', 'cc'))
    r = subprocess.run(cc + ['-std=gnu11', '-w', '-I' + str(root / 'include'), '-I' + str(root / 'src/server'),
                             str(c), '-o', str(exe), '-lpthread'], capture_output=True, text=True)
    assert r.returncode == 0, (name, r.stderr[-3000:])
    return subprocess.run([str(exe)], capture_output=True, text=True)


def mutants(s):
    a = s.index('struct host_unlink_prep {')
    b = s.index('\n}\n', s.index('static void host_unlink_txn(', a))
    u = s[a:b]
    # one PREPARE proposed and waited alone
    m = re.sub(r'(host_prep_dseq_bump\(h, c->dsh, t, parts, c->k_dseq, c->ks,)\s*&prefs\[np\]', r'\1 NULL', u, count=1)
    if m != u:
        yield 'dseq-alone', s[:a] + m + s[b:]
    m = u.replace('rc = host_wait_refs(h, prefs, np, c->hint);', 'rc = EFS_OK;', 1)
    if m != u:
        yield 'no-batch-wait', s[:a] + m + s[b:]
    k = 'if (rc == EFS_OK && !(covered & (1u << efs_raft_shard_group(ish))))'
    if k in u:
        yield 'inode-group-read-again', s[:a] + u.replace(k, 'if (rc == EFS_OK)', 1) + s[b:]


def main():
    s = csrc.module('raft_host')
    with tempfile.TemporaryDirectory(prefix='efs-txn-prepare-batch-') as d:
        r = compile_run(program(s), d, 'good')
        sys.stdout.write(r.stdout)
        assert r.returncode == 0, ('unlink-txn batch', r.returncode, r.stdout[-2000:], r.stderr[-2000:])
        names = []
        for name, text in mutants(s):
            m = compile_run(program(text), d, name)
            assert m.returncode != 0, ('mutant survived', name, m.stdout[-2000:])
            names.append(name)
            print('mutant %s killed' % name)
        assert names == ['dseq-alone', 'no-batch-wait', 'inode-group-read-again'], names
    print('txn prepare batch: PASS')


main()

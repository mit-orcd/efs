#!/usr/bin/env python3
"""K128: the lane PREPAREs of a utimens are batched per Raft group and waited for once.

host_mtime_prepare buffers the images of one regular-file utimens (session owner row, inode row, one per
active lane) and host_mtime_decide proposes them as one TXN_BATCH entry per Raft group (a lone command goes
unbatched) with one wait. Before, each image was its own proposal with its own wait, so the intents stood for
N + 1 waits and the transaction cost N + 6 Raft entries. Checked here, for N = 1, 2, 8 images in one group and
split over both groups (N = 67 includes owner, receipt, inode and 64 lanes):
  - the same PREPARE commands (K132: the session owner row, rewritten with its own bytes, as a GUARD_VALUE)
    are proposed as by the one-per-image reference (compared as a multiset), in one
    entry per group, with one wait per group;
  - a COMMIT whose PREPAREs did not all apply (a STALE in the middle of a batch, a failed proposal, a failed
    wait) becomes a durable ABORT and RESOLVE with nothing left buffered or counted;
  - an ABORT before the flush proposes no buffered image; a refused local PREPARE (encode error) can be
    aborted with nothing submitted.
Negative controls: EFS_MTIME_BATCH_PER_IMAGE=1 (one proposal and wait per image) must fail the entry count;
EFS_MTIME_NO_ABORT=1 (a COMMIT goes ahead after a refused member) must fail the abort case;
EFS_MTIME_OWNER_EXCL=1 (owner row exclusive again) and EFS_MTIME_OWNER_SKIP=1 (owner row left out of the batch)
must fail the owner-guard case; EFS_MTIME_STALE_UNMAPPED=1 (the STALE-to-BUSY return dead-coded, text kept) must fail the
host_regular_mtime case, which calls the real function with a stubbed executor that returns STALE.

K205: a regular-file utimens prepares "once" images (kinds 14 and 15), its txid is drawn until the coordinator is the
inode shard (BUSY after 4096 tries), and a COMMIT answered PROTO with ABORT recorded or the record reclaimed (read
behind a ReadIndex) drops the intents and answers STALE; a failed ReadIndex answers BUSY. Any other answer, no record,
or a transaction that is not "once" resolves nothing.

K189: a call whose COMMIT met the ABORT is run again after a later call committed: it applies after that call."""
from pathlib import Path
import os,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
staged='static int host_txn_stage(const struct efs_txid *t){(void)t;return 0;}\n'  # K199: test_namespace_bounds runs the real count
def function(name):
 a=s.index('static int '+name+'(');return s[a:s.index('\n}',a)+2]
ca=s.index('#define HOST_CMD_COHORT_MAX');cb=s.index('/* DECIDE COMMIT at the coordinator',ca)
cohort=s[ca:cb]
ba=s.index('#define HOST_TXN_BATCH_BYTES');bb=s.index('static int host_txn_commit_ex(',ba)
builder=s[ba:bb]
oa=s.index('static int host_owner_row_unchanged(');owner=s[oa:s.index('\n}',oa)+2]
ma=s.index('struct host_mtime_ctx {');mb=s.index('static int host_regular_mtime(',ma)
me=s.index('\n}',mb)+2
mtime=owner+'\n'+function('host_txid_on')+'\n'+s[ma:me]
KIND='int kind = ctx->once ? EFS_TXN_EXCL_VALUE_ONCE : EFS_TXN_EXCL_VALUE, rc;'
if os.environ.get('EFS_MTIME_BATCH_PER_IMAGE')=='1':
 a=mtime.index('static int host_mtime_prepare(');b=mtime.index('\n}',a)+2
 mtime=mtime[:a]+'''static int host_mtime_prepare(void *user,const struct efs_txid *t,
 const struct efs_txn_parts *parts,const struct efs_meta_mtime_image *image) {
 struct host_mtime_ctx *ctx=user;
 uint8_t pay[9+2*EFS_META_INO_BYTES];uint32_t pn;
 int rc=efs_txn_encode_excl_value(pay,sizeof(pay),&pn,image->expected,image->expected_len,EFS_TXN_PUT,image->value,image->new_len);
 if(rc!=EFS_OK)return rc;
 return host_prep_raw(ctx->base.host,((uint32_t)image->key[0]<<8)|image->key[1],EFS_TXN_EXCL_VALUE,t,parts,image->key,image->klen,pay,pn,NULL,ctx->base.hint);
}'''+mtime[b:]
if os.environ.get('EFS_MTIME_NO_ABORT')=='1':
 mtime=mtime.replace('if (decision == EFS_TXN_COMMIT && prepared != EFS_OK) {','if (0) {')
if os.environ.get('EFS_MTIME_STALE_UNMAPPED')=='1':
 assert 'return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;' in mtime
 mtime=mtime.replace('return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;','if (0) return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;\n    return rc;')
if os.environ.get('EFS_MTIME_OWNER_EXCL')=='1':
 assert 'if (host_owner_row_unchanged(image->key, image->klen,' in mtime
 mtime=mtime.replace('if (host_owner_row_unchanged(image->key, image->klen,','if (0 && host_owner_row_unchanged(image->key, image->klen,',1)
if os.environ.get('EFS_MTIME_OWNER_SKIP')=='1':
 assert KIND in mtime
 mtime=mtime.replace(KIND,KIND+'\n    if (host_owner_row_unchanged(image->key, image->klen, EFS_TXN_PUT, image->expected, image->expected_len, image->value, image->new_len)) return EFS_OK;',1)
rstubs=r'''typedef uint64_t efs_ino_t;
struct efs_opid_req {int id;};
struct efs_kv {int x;};
struct efs_meta_utimens {uint32_t mask;uint64_t mtime,atime,expect_gen,barrier_seq;};
/* These batch/STALE cases have no enclosing mounted metadata operation. */
static int efs_delegation_unbarred(struct efs_kv *kv,efs_ino_t ino,uint64_t gen){(void)kv;(void)ino;(void)gen;return EFS_OK;}
static int efs_delegation_metadata(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,
                                   const int *id,uint64_t seq,struct efs_meta_mtime_image *image)
{ (void)kv;(void)ino;(void)gen;(void)id;(void)seq;(void)image;assert(0);return EFS_ERR_INVAL; }
struct efs_meta_mtime_plan {struct efs_txn_parts parts;uint64_t mtime,saw;};
/* K189 model of one file for the rerun case: the time on it and what each attempt's capture saw. */
static int model;static uint64_t file_mtime,saw_mtime[2];
typedef int (*efs_txn_coord_fn)(void);
static int host_txn_coord(void){return 0;}
static int exec_rc,exec_calls,capture_rc,read_rc;
static uint64_t now_ns(void){return 1;}
static void host_need_both(uint8_t *g){g[0]=0;g[1]=2;}
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){(void)h;(void)hint;assert(g==0||g==2);return read_rc;}
static void fill_txid(struct efs_raft_host *h,struct efs_txid *t){(void)h;memset(t,0,sizeof(*t));t->id=19;}
static uint32_t efs_kv_inode_shard(efs_ino_t ino){(void)ino;return INODE_SHARD;}
static int once_seen,txid_tries;
static void note_once(void *ctx);
static int efs_meta_capture_mtime(struct efs_kv *kv,efs_ino_t ino,uint64_t now,uint32_t mask,uint64_t mtime,uint64_t atime,efs_txn_coord_fn coord,void *ctx,struct efs_meta_mtime_plan *out){
 (void)kv;(void)ino;(void)now;(void)mask;(void)atime;(void)coord;(void)ctx;out->mtime=mtime;out->saw=file_mtime;out->parts.n=2;return capture_rc;}
static int efs_meta_execute_mtime_identified(struct efs_kv *kv,const struct efs_meta_mtime_plan *plan,const struct efs_opid_req *id,const struct efs_txid *t,const struct efs_meta_mtime_ops *ops,void *ctx){
 (void)kv;(void)id;exec_calls++;note_once(ctx);
 assert(efs_txn_coordinator(t,&plan->parts)==INODE_SHARD);txid_tries=t->bytes[8]|t->bytes[9]<<8;
 if(model){ /* the real host ops: the first COMMIT meets a recorded ABORT, and call 2 commits 222 before the rerun */
  struct efs_meta_mtime_image im={.klen=4,.expected_len=1,.new_len=1};im.key[2]=1;
  assert(exec_calls<=2&&!ops->prepare(ctx,t,&plan->parts,&im));saw_mtime[exec_calls-1]=plan->saw;
  decide_error=exec_calls==1?EFS_ERR_PROTO:0;
  int rc=ops->decide(ctx,t,&plan->parts,EFS_TXN_COMMIT);
  if(exec_calls==1)file_mtime=222;
  if(!rc)file_mtime=plan->mtime;
  return rc;
 }
 return exec_rc;}
'''
code=r'''
#include <stdint.h>
#include "efs/meta_cmd.h"
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
#include <pthread.h>
#define EFS_OK 0
#define EFS_ERR_INVAL -1
#define EFS_ERR_NOMEM -2
#define EFS_ERR_IO -6
#define EFS_ERR_BUSY -13
#define EFS_ERR_STALE -14
#define EFS_ERR_OVERFLOW -22
#define EFS_META_LANES 64
#define EFS_OPID_VAL_MAX 512
#define EFS_META_INO_BYTES 128
#define EFS_TXN_PREPARE_MAX 4096
#define EFS_TXN_VALUE_MAX 1024
#define EFS_KV_KEY_MAX 64
#define EFS_TXN_MAX_PART 64
#define EFS_TXN_EXCL_VALUE 7
#define EFS_TXN_GUARD_VALUE 13
#define EFS_TXN_EXCL_VALUE_ONCE 14
#define EFS_TXN_GUARD_VALUE_ONCE 15
#define EFS_TXN_REDUCE_OPID_ONCE 16
#define EFS_ERR_PROTO -7
#define EFS_ERR_NOT_FOUND -3
#define EFS_ERR_NOT_PRIMARY -15
#define INODE_SHARD 5u
#define EFS_TXN_ABSENT UINT32_MAX
#define EFS_KV_KIND_SESS_LOCAL 200
#define EFS_TXN_PUT 0
#define EFS_TXN_DEL 1
#define EFS_TXN_COMMIT 1
#define EFS_TXN_ABORT 2
#define EFS_TXN_UNDECIDED 0
#define HOST_NGROUPS 2
#define EFS_RAFT_LEADER 1
struct efs_txid {uint64_t id;uint8_t bytes[16];};
struct efs_txn_parts {unsigned n;};
struct host_idx_ref {uint8_t group;uint64_t idx,term;};
struct efs_raft {int role;unsigned voters;};
struct efs_raft_disk {unsigned depth;};
struct efs_raft_host {pthread_mutex_t mu;void *kv;struct efs_raft_disk *disk;struct efs_raft r[3];};
struct host_resize_ctx {struct efs_raft_host *host;int *hint;};
struct efs_meta_mtime_image {uint8_t key[64];uint32_t klen,expected_len,new_len;uint8_t expected[128],value[128];uint8_t reduce;};
struct efs_meta_mtime_ops {
 int (*prepare)(void *,const struct efs_txid *,const struct efs_txn_parts *,const struct efs_meta_mtime_image *);
 int (*decide)(void *,const struct efs_txid *,const struct efs_txn_parts *,int);
 int (*resolve)(void *,const struct efs_txid *,const struct efs_txn_parts *,int);
};
/* syncs: PREPAREs proposed one by one (wait each); proposals: log entries; images: PREPAREs in those entries;
 * cmds: every PREPARE (group, key bytes) seen, to compare with the reference. */
static unsigned receipts_packed,once_packed,guards_packed,syncs,proposals,images,checks,waits,decisions,resolutions,per_group[3];
static unsigned cmd_count[3][256];
static int encode_error,proposal_error,wait_error,decide_error,resolve_error;
static int applied_error[256],last_decision,last_resolve;
static void wr32be(uint8_t *p,uint32_t v){p[0]=(uint8_t)(v>>24);p[1]=(uint8_t)(v>>16);p[2]=(uint8_t)(v>>8);p[3]=(uint8_t)v;}
static int efs_txn_encode_excl_value(uint8_t *pay,uint32_t cap,uint32_t *pn,
 const uint8_t *expected,uint32_t en,int op,const uint8_t *value,uint32_t vn) {
 assert(cap>=4&&expected&&value&&en==1&&vn==1&&op==EFS_TXN_PUT);*pn=4;memset(pay,0,4);return encode_error;
}
static uint32_t pack_prep_raw(uint8_t *cmd,int kind,const struct efs_txid *t,
 const struct efs_txn_parts *p,const uint8_t *key,uint32_t kl,const uint8_t *pay,uint32_t pn) {
 assert((kind==7||kind==13||kind==14||kind==15||kind==16)&&t->id==19&&p->n==2&&kl==4&&pay&&pn==(kind==16?36u:kind==7||kind==14?4u:5u));
 receipts_packed+=kind==16&&pay[0]==9&&pay[35]==9;guards_packed+=kind==13||kind==15;once_packed+=kind==14||kind==15;
cmd[0]=EFS_MD_CMD_PREPARE;cmd[1]=key[2];cmd[2]=key[1];return 3;
}
static uint8_t efs_raft_shard_group(uint32_t shard) {return shard%2?2:0;}
static void image_seen(const uint8_t *cmd,uint32_t n,uint8_t g){
 assert(n==3&&cmd[0]==EFS_MD_CMD_PREPARE&&efs_raft_shard_group(cmd[2])==g);cmd_count[g][cmd[1]]++;images++;per_group[g]++;
}
static int host_propose_wait(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,int *hint) {
 (void)h;assert(g==0||g==2);assert(cmd&&n==3&&cmd[0]==EFS_MD_CMD_PREPARE);*hint=1;
 syncs++;proposals++;waits++;image_seen(cmd,n,g);return applied_error[proposals];
}
static int host_propose(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,uint64_t *idx,uint64_t *term,int *hint) {
 (void)h;assert(g==0||g==2);assert(cmd&&n>=3);*hint=1;proposals++;
 if(proposal_error)return proposal_error;
 if(cmd[0]==EFS_MD_CMD_TXN_BATCH){
  unsigned count=(unsigned)cmd[2]<<8|cmd[3],at=4;assert(cmd[1]==EFS_MD_CMD_PREPARE&&count>=2&&count<=EFS_MD_TXN_BATCH_MAX);
  for(unsigned i=0;i<count;i++){unsigned len=(unsigned)cmd[at]<<8|cmd[at+1];image_seen(cmd+at+2,len,g);at+=2+len;}
  assert(at==n);
 } else image_seen(cmd,n,g);
 *idx=proposals;*term=42;return 0;
}
static int host_wait_applied_own(struct efs_raft_host *h,uint8_t g,uint64_t idx,int *hint) {
 (void)h;assert(g==0||g==2);assert(idx&&idx<=proposals);*hint=1;waits++;return wait_error;
}
static int host_apply_rc(struct efs_raft_host *h,uint8_t g,uint64_t idx,uint64_t term) {
 (void)h;assert((g==0||g==2)&&idx<=proposals&&term==42);checks++;return applied_error[idx];
}
static int host_resize_decide(void *user,const struct efs_txid *t,const struct efs_txn_parts *p,int d) {
 struct host_resize_ctx *ctx=user;assert(ctx->host&&ctx->hint&&t->id==19&&p->n==2);decisions++;last_decision=d;return decide_error;
}
static int host_resize_resolve(void *user,const struct efs_txid *t,const struct efs_txn_parts *p,int d) {
 struct host_resize_ctx *ctx=user;assert(ctx->host&&ctx->hint&&t->id==19&&p->n==2);resolutions++;last_resolve=d;return resolve_error;
}
/* the coordinator shard: the inode shard when the txid's tries byte equals coord_at */
static int coord_at,recorded_rc,recorded=EFS_TXN_ABORT;
static uint32_t efs_txn_coordinator(const struct efs_txid *t,const struct efs_txn_parts *p){(void)p;
 return (int)(t->bytes[8]|t->bytes[9]<<8)==coord_at?INODE_SHARD:INODE_SHARD+1;}
static int efs_txn_decision_get(void *kv,uint32_t coord,const struct efs_txid *t,int *decision){(void)kv;(void)t;
 assert(coord==INODE_SHARD);*decision=recorded;return recorded_rc;}
static struct efs_raft *group_raft(struct efs_raft_host *h,uint8_t group){return &h->r[group];}
static int efs_raft_role(const struct efs_raft *r){return r->role;}
static unsigned efs_raft_voters(const struct efs_raft *r){return r->voters;}
static int efs_raft_disk_sync_hold(struct efs_raft_disk *d){d->depth++;return 0;}
static int host_report_release(struct efs_raft_host *h,int held){assert(held&&h->disk->depth==1);h->disk->depth--;return 0;}
static int host_propose_mode(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,uint64_t *idx,uint64_t *term,int *hint,int local){assert(local);return host_propose(h,group,cmd,n,idx,term,hint);}
'''+cohort+'\n'+builder+'\n'+staged+'static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint);\n'+function('host_commit_aborted')+'\n'+function('host_prep_raw_pack')+'\n'+function('host_prep_raw')+'\n'+function('host_wait_ref_groups')+'\n'+function('host_wait_refs')+'\n'+rstubs+'\n'+mtime+r'''
static void note_once(void *ctx){once_seen=((struct host_mtime_ctx *)ctx)->once;}

static struct efs_raft_disk disk;
static struct efs_raft_host host={.mu=PTHREAD_MUTEX_INITIALIZER,.disk=&disk,.r={{.role=EFS_RAFT_LEADER,.voters=7},{0},{.role=EFS_RAFT_LEADER,.voters=7}}};
static struct efs_txid tx={.id=19};static struct efs_txn_parts parts={2};static int hint;
static struct efs_meta_mtime_image image={.klen=4,.expected_len=1,.new_len=1};
static const struct efs_meta_mtime_ops ops={host_mtime_prepare,host_mtime_decide,host_mtime_resolve};
static void reset(struct host_mtime_ctx *c) {
 memset(c,0,sizeof(*c));c->base=(struct host_resize_ctx){&host,&hint};
 recorded_rc=EFS_OK;recorded=EFS_TXN_ABORT;coord_at=0;
 receipts_packed=once_packed=guards_packed=syncs=proposals=images=checks=waits=decisions=resolutions=0;last_decision=last_resolve=0;
 encode_error=proposal_error=wait_error=decide_error=resolve_error=0;
 memset(applied_error,0,sizeof(applied_error));memset(per_group,0,sizeof(per_group));memset(cmd_count,0,sizeof(cmd_count));
}
/* n images; split: alternate the two groups, else all in group 0. Image i is key byte i, shard i%2 or 0. */
static void prepare_n(struct host_mtime_ctx *c,unsigned n,int split) {
 reset(c);
 for(unsigned i=0;i<n;i++){image.key[1]=split?i%2:0;image.key[2]=(uint8_t)i;assert(!ops.prepare(c,&tx,&parts,&image));}
}
static unsigned groups_used(unsigned n,int split){return split&&n>1?2:1;}
int main(void) {
 struct host_mtime_ctx c;
 static const unsigned counts[]={1,2,8,66,67};
 for(int split=0;split<2;split++)for(unsigned k=0;k<4;k++) {
  unsigned n=counts[k],g=groups_used(n,split);
  prepare_n(&c,n,split);
  /* entries per group: a TXN_BATCH holds up to EFS_MD_TXN_BATCH_MAX commands */
  unsigned want=0;
  for(unsigned gi=0;gi<g;gi++){unsigned m=split?(gi?n/2:(n+1)/2):n;want+=(m+EFS_MD_TXN_BATCH_MAX-1)/EFS_MD_TXN_BATCH_MAX;}
  assert(!proposals&&!waits&&!checks&&!decisions);   /* buffered until the decision */
  assert(!ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT));
  assert(proposals==want&&images==n&&!syncs);
  assert(waits==g&&decisions==1&&last_decision==EFS_TXN_COMMIT&&!resolutions&&!c.nrefs&&!c.images);
  for(unsigned i=0;i<n;i++)assert(cmd_count[split?i%2*2:0][i]==1);   /* every image once, in its group */
  assert(!ops.resolve(&c,&tx,&parts,EFS_TXN_COMMIT)&&last_resolve==EFS_TXN_COMMIT);
  /* reference: one proposal and one wait per image gives the same commands */
  unsigned ref[3][256];memcpy(ref,cmd_count,sizeof(ref));
  reset(&c);
  for(unsigned i=0;i<n;i++){
   uint8_t cmd[16];cmd[0]=EFS_MD_CMD_PREPARE;cmd[1]=(uint8_t)i;cmd[2]=split?i%2:0;
   assert(!host_propose_wait(&host,efs_raft_shard_group(cmd[2]),cmd,3,&hint));
  }
  assert(syncs==n&&waits==n&&!memcmp(ref,cmd_count,sizeof(ref)));
 }
 /* a STALE in the middle of a batch: durable ABORT, never COMMIT, nothing left */
 for(int split=0;split<2;split++)for(unsigned index=1;index<=2;index++)for(int error=EFS_ERR_BUSY;error>=EFS_ERR_STALE;error--) {
  prepare_n(&c,8,split);applied_error[index]=error;
  if(!split&&index==2)applied_error[1]=error;        /* one group has one entry */
  int rc=ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT);
  assert(rc==error);
  assert(checks>=1&&decisions==1&&last_decision==EFS_TXN_ABORT&&resolutions==1&&last_resolve==EFS_TXN_ABORT&&!c.nrefs&&!c.images);
 }
 /* a refused member whose entry is the only one: STALE is not turned into success */
 prepare_n(&c,1,0);applied_error[1]=EFS_ERR_STALE;
 assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==EFS_ERR_STALE&&last_decision==EFS_TXN_ABORT&&last_resolve==EFS_TXN_ABORT);
 /* a failed proposal, a failed wait */
 prepare_n(&c,8,1);proposal_error=EFS_ERR_IO;
 assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==EFS_ERR_IO&&last_decision==EFS_TXN_ABORT&&last_resolve==EFS_TXN_ABORT&&!c.nrefs);
 prepare_n(&c,8,1);wait_error=EFS_ERR_BUSY;
 assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==EFS_ERR_BUSY&&last_decision==EFS_TXN_ABORT&&last_resolve==EFS_TXN_ABORT&&!checks);
 /* an ambiguous COMMIT stays COMMIT: no resolve, the error is the decide's */
 prepare_n(&c,8,1);decide_error=EFS_ERR_BUSY;
 assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==EFS_ERR_BUSY&&decisions==1&&last_decision==EFS_TXN_COMMIT&&!resolutions);
 /* a failing ABORT decide after a refusal is returned, the RESOLVE is not attempted */
 prepare_n(&c,8,1);applied_error[1]=EFS_ERR_STALE;decide_error=EFS_ERR_IO;
 assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==EFS_ERR_IO&&last_decision==EFS_TXN_ABORT&&!resolutions);
 /* ABORT before the flush proposes no buffered image and waits for nothing */
 prepare_n(&c,8,1);
 assert(!ops.decide(&c,&tx,&parts,EFS_TXN_ABORT)&&!proposals&&!waits&&last_decision==EFS_TXN_ABORT&&!c.images);
 /* a local refusal (encode) before anything is buffered; the caller aborts */
 reset(&c);encode_error=EFS_ERR_INVAL;
 assert(ops.prepare(&c,&tx,&parts,&image)==EFS_ERR_INVAL&&!proposals&&!c.images);
 assert(!ops.decide(&c,&tx,&parts,EFS_TXN_ABORT)&&!waits&&last_decision==EFS_TXN_ABORT);
 /* more images than the table: refused */
 reset(&c);c.images=(int)(sizeof(c.refs)/sizeof(c.refs[0]));
 assert(ops.prepare(&c,&tx,&parts,&image)==EFS_ERR_INVAL&&!proposals);
 /* K132 owner row: the session row rewritten with its own bytes is prepared as a shared GUARD (kind 13), inside the
  * same batch: one entry per group, one wait; a refused member (it or another) still ends in a durable ABORT */
 for(int split=0;split<2;split++) {
  reset(&c);
  for(unsigned i=0;i<8;i++){
   struct efs_meta_mtime_image im=image;im.key[1]=split?i%2:0;im.key[2]=(uint8_t)i;
   if(i==0){im.key[2]=EFS_KV_KIND_SESS_LOCAL;im.expected[0]=im.value[0]=5;}
   assert(!ops.prepare(&c,&tx,&parts,&im));
  }
  assert(!proposals&&!waits);
  assert(!ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT));
  assert(guards_packed==1&&images==8&&cmd_count[0][EFS_KV_KIND_SESS_LOCAL]==1&&!syncs&&waits==(split?2u:1u)&&proposals==waits);
  for(unsigned index=1;index<=(split?2u:1u);index++){
   reset(&c);
   for(unsigned i=0;i<8;i++){
    struct efs_meta_mtime_image im=image;im.key[1]=split?i%2:0;im.key[2]=(uint8_t)i;
    if(i==0){im.key[2]=EFS_KV_KIND_SESS_LOCAL;im.expected[0]=im.value[0]=5;}
    assert(!ops.prepare(&c,&tx,&parts,&im));
   }
   applied_error[index]=EFS_ERR_STALE;
   assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==EFS_ERR_STALE&&last_decision==EFS_TXN_ABORT&&last_resolve==EFS_TXN_ABORT&&!c.nrefs&&!c.images);
  }
 }
 /* a session row that CHANGES stays exclusive */
 reset(&c);{struct efs_meta_mtime_image im=image;im.key[2]=EFS_KV_KIND_SESS_LOCAL;im.expected[0]=5;im.value[0]=6;assert(!ops.prepare(&c,&tx,&parts,&im));}
 assert(!ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)&&!guards_packed&&images==1);
 host_txn_batch_drop(&c.batch);

 /* K205: "once" images, and a COMMIT that meets a recorded ABORT */
 reset(&c);c.once=1;{struct efs_meta_mtime_image im=image;im.key[2]=1;assert(!ops.prepare(&c,&tx,&parts,&im));
  im.key[2]=EFS_KV_KIND_SESS_LOCAL;im.expected[0]=im.value[0]=5;assert(!ops.prepare(&c,&tx,&parts,&im));}
 assert(!ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)&&once_packed==2&&guards_packed==1&&!resolutions);
 /* K218: the receipt is one more command of the inode shard's batch, packed as a reduce record */
 reset(&c);c.once=1;{struct efs_meta_mtime_image im=image;im.key[2]=1;assert(!ops.prepare(&c,&tx,&parts,&im));
  im.key[2]=3;im.reduce=1;im.expected_len=EFS_TXN_ABSENT;im.new_len=36;memset(im.value,9,36);assert(!ops.prepare(&c,&tx,&parts,&im));}
 assert(!ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)&&receipts_packed==1&&once_packed==1&&images==2&&proposals==1&&waits==1);
 static const struct {int once,decide,rec_rc,rec,want;unsigned resolved;} cells[]={
  {1,EFS_ERR_PROTO,EFS_OK,EFS_TXN_ABORT,EFS_ERR_STALE,1},
  {1,EFS_ERR_BUSY,EFS_OK,EFS_TXN_ABORT,EFS_ERR_BUSY,0},     /* an ambiguous COMMIT resolves nothing */
  {1,EFS_ERR_PROTO,EFS_ERR_STALE,EFS_TXN_ABORT,EFS_ERR_STALE,1},  /* reclaimed: never decided again */
  {1,EFS_ERR_PROTO,EFS_ERR_NOT_FOUND,EFS_TXN_ABORT,EFS_ERR_PROTO,0},
  {1,EFS_ERR_PROTO,EFS_OK,EFS_TXN_COMMIT,EFS_ERR_PROTO,0},
  {0,EFS_ERR_PROTO,EFS_OK,EFS_TXN_ABORT,EFS_ERR_PROTO,0}};
 for(unsigned i=0;i<sizeof(cells)/sizeof(cells[0]);i++){
  prepare_n(&c,2,0);c.once=cells[i].once;decide_error=cells[i].decide;recorded_rc=cells[i].rec_rc;recorded=cells[i].rec;
  coord_at=0;tx.bytes[8]=0;
  assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==cells[i].want&&resolutions==cells[i].resolved);
  assert(!resolutions||last_resolve==EFS_TXN_ABORT);
 }
 /* a verdict that cannot be read behind a ReadIndex: BUSY, resolve nothing */
 prepare_n(&c,2,0);c.once=1;decide_error=EFS_ERR_PROTO;read_rc=EFS_ERR_NOT_PRIMARY;
 assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==EFS_ERR_BUSY&&!resolutions);read_rc=0;
 /* the RESOLVE of that ABORT failing is the answer */
 prepare_n(&c,2,0);c.once=1;decide_error=EFS_ERR_PROTO;resolve_error=EFS_ERR_IO;
 assert(ops.decide(&c,&tx,&parts,EFS_TXN_COMMIT)==EFS_ERR_IO&&resolutions==1);
 /* host_regular_mtime itself: a refused member (the executor returns STALE) is run again once (K134), then BUSY to the caller, never EIO */
 {struct efs_meta_utimens u={0};struct efs_opid_req id={0};int h2=-1;
  exec_rc=EFS_ERR_STALE;exec_calls=0;capture_rc=read_rc=0;
  assert(host_regular_mtime(&host,7,&u,&id,&h2)==EFS_ERR_BUSY&&exec_calls==2);
  exec_rc=EFS_OK;assert(host_regular_mtime(&host,7,&u,&id,&h2)==EFS_OK);
  exec_rc=EFS_ERR_IO;assert(host_regular_mtime(&host,7,&u,&id,&h2)==EFS_ERR_IO);
  exec_rc=EFS_ERR_BUSY;assert(host_regular_mtime(&host,7,&u,&id,&h2)==EFS_ERR_BUSY);
  exec_rc=EFS_OK;capture_rc=EFS_ERR_STALE;exec_calls=0;   /* a capture that is stale is not an executed transaction */
  assert(host_regular_mtime(&host,7,&u,&id,&h2)==EFS_ERR_BUSY&&!exec_calls);
  /* K205: the txid is drawn until its coordinator is the inode shard */
  exec_rc=EFS_OK;capture_rc=EFS_OK;coord_at=300;exec_calls=0;
  assert(host_regular_mtime(&host,7,&u,&id,&h2)==EFS_OK&&exec_calls==1&&once_seen==1&&txid_tries==300);
  coord_at=4096;exec_calls=0;
  assert(host_regular_mtime(&host,7,&u,&id,&h2)==EFS_ERR_BUSY&&!exec_calls);
  /* K189: call 1 (mtime 111) loses to recovery's ABORT, call 2 commits 222, the server runs call 1 again: it had not
   * returned, so it applies after call 2 and its time stands. Verdict recorded, then reclaimed. */
  for(int gone=0;gone<2;gone++){
   reset(&c);coord_at=0;read_rc=capture_rc=0;recorded_rc=gone?EFS_ERR_STALE:EFS_OK;
   model=1;exec_calls=0;file_mtime=500;u.mtime=111;
   assert(host_regular_mtime(&host,7,&u,&id,&h2)==EFS_OK&&exec_calls==2);
   assert(saw_mtime[0]==500&&saw_mtime[1]==222&&file_mtime==111);
   assert(decisions==2&&resolutions==1&&last_resolve==EFS_TXN_ABORT);
  }
  model=0;
 }
 puts("utimens PREPARE batch: same commands as one-per-image, one entry and one wait per group, owner row is a guard inside the batch, STALE in a batch ends in a durable ABORT, ABORT proposes nothing PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-mtime-prepares-') as td:
 p=Path(td)/'test.c';p.write_text(code);binary=p.with_suffix('')
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=c99','-Wall','-Wextra','-Werror','-pthread','-Wno-unused-function','-I'+str(root/'include'),str(p),'-o',str(binary)],check=True)
 subprocess.run([str(binary)],check=True,timeout=30)
a=s.index('static int host_regular_mtime_once(');b=s.index('\n}',a);body=s[a:b]
assert 'host_mtime_prepare, host_mtime_decide, host_mtime_resolve' in body
assert 'host_txn_batch_drop(&ctx.batch)' in body

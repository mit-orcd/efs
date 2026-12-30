#!/usr/bin/env python3
"""Captured append PREPs must settle before a decision; ambiguous COMMIT stays."""
from pathlib import Path
import os,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('raft_host')
c=s.index('struct host_append_batch {');d=s.index('/* A granted offset must be representable',c)
batch=s[c:d]
# Reservation uses the separately tested ordered guard adapter. This gate
# exercises close and last-close prune cohorts, not that adjacent reservation wrapper.
start=batch.index('static int host_append_execute_batched(')
end=batch.index('\n}',start)+2
batch=batch[:start]+batch[end:]
decide=''
for name in ('static int host_commit_aborted(','static int host_append_rerun_decide('):
    e=s.index(name);decide+=s[e:s.index('\n}',e)+3]
code=r'''
#include "efs/raft.h"
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/session.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <pthread.h>
#include <string.h>
#include <stdio.h>
struct efs_raft {int role;};struct efs_raft_disk {int depth;};
struct efs_raft_host {struct efs_kv *kv;pthread_mutex_t mu;struct efs_raft_disk *disk;struct efs_raft r;};
struct host_idx_ref {uint8_t group;uint64_t idx,term;};
struct host_resize_ctx {struct efs_raft_host *host;int *hint;};
static unsigned submitted,holds,waited,commits,aborts,resolves,prepared;
static int sync_rc,wait_rc,commit_rc,abort_rc,pack_rc,execute_rc,first_prepare_rc,reopen,nothing;
static unsigned first_prepared;
/* K219: the coordinator's recorded verdict, 0 for none; reclaimed: its record is gone; read_rc: the ReadIndex. */
static int verdict,reclaimed,read_rc;
uint32_t efs_txn_coordinator(const struct efs_txid *t,const struct efs_txn_parts *p){(void)t;(void)p;return 0;}
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){(void)h;(void)g;(void)hint;return read_rc;}
int efs_txn_decision_get(struct efs_kv *kv,uint32_t coord,const struct efs_txid *t,int *d){
 (void)kv;(void)coord;(void)t;if(reclaimed)return EFS_ERR_STALE;if(!verdict)return EFS_ERR_NOT_FOUND;*d=verdict;return EFS_OK;}
static struct efs_raft *group_raft(struct efs_raft_host *h,uint8_t g){(void)g;return &h->r;}
int efs_raft_role(const struct efs_raft *r){return r->role;}
uint32_t efs_raft_voters(const struct efs_raft *r){(void)r;return 7;}
static int efs_raft_disk_sync_hold(struct efs_raft_disk *d){d->depth++;holds++;return 0;}
static int host_propose_mode(struct efs_raft_host*h,uint8_t g,const uint8_t*p,uint32_t n,uint64_t*i,uint64_t*t,int*hint,int local){
 (void)h;(void)g;(void)hint;(void)local;
 assert(n==1 && p[0]==submitted);*i=++submitted;*t=3;return 0;}
static int host_propose(struct efs_raft_host*h,uint8_t g,const uint8_t*p,uint32_t n,uint64_t*i,uint64_t*t,int*hint){return host_propose_mode(h,g,p,n,i,t,hint,0);}
'''+csrc.command_cohort(s)+r'''
static int host_report_release(struct efs_raft_host*h,int held){assert(held && h->disk->depth);h->disk->depth--;return sync_rc;}
int efs_txn_encode_excl_value(uint8_t *p,uint32_t cap,uint32_t *pn,const uint8_t *before,uint32_t bn,int op,const uint8_t *after,uint32_t an){
 (void)cap;(void)before;(void)bn;(void)op;(void)after;(void)an;p[0]=(uint8_t)prepared++;*pn=1;return pack_rc;}
static int host_prep_raw(struct efs_raft_host*h,uint32_t sh,int kind,const struct efs_txid*t,const struct efs_txn_parts*parts,const uint8_t*k,uint32_t kl,const uint8_t*p,uint32_t pn,struct host_idx_ref*r,int*hint){
 (void)t;(void)parts;(void)k;(void)kl;assert(kind==EFS_TXN_EXCL_VALUE && r);r->group=efs_raft_shard_group(sh);return host_command_cohort_add(h,r,p,pn,hint);}
static int host_wait_refs(struct efs_raft_host*h,struct host_idx_ref*r,int n,int*hint){
 (void)h;(void)hint;assert(!host_command_capture && !commits);waited++;for(int i=0;i<n;i++)assert(r[i].idx==(uint64_t)i+1+first_prepared && r[i].term==3);return wait_rc;}
static int host_resize_decide(void *u,const struct efs_txid*t,const struct efs_txn_parts*p,int decision){
 (void)u;(void)t;(void)p;assert(!host_command_capture);
 if(decision==EFS_TXN_COMMIT){assert(waited && !wait_rc && !sync_rc);commits++;return commit_rc;}
 assert(decision==EFS_TXN_ABORT);aborts++;return abort_rc;}
static int host_resize_resolve(void *u,const struct efs_txid*t,const struct efs_txn_parts*p,int decision){
 (void)u;(void)t;(void)p;assert(!host_command_capture);assert(decision==EFS_TXN_COMMIT?commits:aborts||verdict==EFS_TXN_ABORT||reclaimed);resolves++;return 0;}
static unsigned images=10;
static int host_append_prepare(void *u,const struct efs_txid *t,const struct efs_txn_parts *p,const struct efs_meta_append_image *im){
 (void)u;(void)t;(void)p;assert(!host_command_capture && im->key[2]==EFS_KV_KIND_CLOSE_STEP);first_prepared++;submitted++;prepared++;return first_prepare_rc;}
int efs_meta_finish_append_close(struct efs_kv *k,efs_ino_t ino,uint64_t off,const uint8_t identity[36],const struct efs_txid *t,const struct efs_meta_append_ops *ops,void *ctx){
 (void)k;(void)identity;assert(ino==42 && off==8);if(execute_rc)return execute_rc;if(nothing)return 0;struct efs_meta_append_image im={.klen=11};struct efs_txn_parts parts={0};im.key[2]=EFS_KV_KIND_CLOSE_STEP;
 int rc=ops->prepare(ctx,t,&parts,&im);assert(first_prepared==1 && !commits && submitted==1);
 if(!rc && reopen)rc=EFS_ERR_BUSY; /* finish_execute lease check after first PREP */
 if(!rc)for(unsigned i=0;i<images;i++){rc=ops->prepare(ctx,t,&parts,&im);if(rc)break;}
 if(rc){int aborted=ops->decide(ctx,t,&parts,EFS_TXN_ABORT);if(aborted)return aborted;(void)ops->resolve(ctx,t,&parts,EFS_TXN_ABORT);return rc;}
 rc=ops->decide(ctx,t,&parts,EFS_TXN_COMMIT);return rc?rc:ops->resolve(ctx,t,&parts,EFS_TXN_COMMIT);}
int efs_meta_prune_append_close(struct efs_kv *k,efs_ino_t ino,const uint8_t identity[36],const struct efs_txid *t,const struct efs_meta_append_ops *ops,void *ctx,unsigned *removed){
 int rc=efs_meta_finish_append_close(k,ino,8,identity,t,ops,ctx);*removed=rc?0:8;return rc;}
'''+decide+batch+r'''
static void reset(void){submitted=holds=waited=commits=aborts=resolves=prepared=first_prepared=0;first_prepare_rc=reopen=nothing=0;images=10;sync_rc=wait_rc=commit_rc=abort_rc=pack_rc=execute_rc=0;verdict=reclaimed=read_rc=0;}
int main(void){struct efs_raft_disk disk={0};struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER,.disk=&disk,.r={.role=EFS_RAFT_LEADER}};
 struct efs_txid t={0};int hint=-1;unsigned removed;
 uint8_t close_identity[EFS_CLOSE_STEP_VALUE]={0};
#define CLOSE(off,rem) host_append_close_batched(&h,42,off,close_identity,&t,&hint,rem)
 reset();assert(!CLOSE(8,NULL));
 assert(first_prepared==1 && submitted==11 && waited==1 && holds==2 && commits==1 && !aborts && resolves==1 && !disk.depth && !host_command_capture);
 reset();assert(!CLOSE(0,&removed) && removed==8 && first_prepared==1);
 reset();reopen=1;assert(CLOSE(8,NULL)==EFS_ERR_BUSY);
 assert(submitted==1 && !waited && !commits && aborts==1 && resolves==1 && !host_command_capture);
 reset();first_prepare_rc=EFS_ERR_IO;assert(CLOSE(8,NULL)==EFS_ERR_IO && submitted==1 && aborts==1 && !commits);
 reset();wait_rc=EFS_ERR_STALE;assert(CLOSE(8,NULL)==EFS_ERR_STALE && first_prepared==1 && aborts==1 && resolves==1 && !commits);
 reset();sync_rc=EFS_ERR_IO;assert(CLOSE(0,&removed)==EFS_ERR_IO && !removed && !commits && aborts==1 && resolves==1 && !disk.depth && !host_command_capture);
 reset();wait_rc=EFS_ERR_BUSY;abort_rc=EFS_ERR_IO;assert(CLOSE(8,NULL)==EFS_ERR_IO && !commits && !resolves);
 reset();commit_rc=EFS_ERR_BUSY;assert(CLOSE(8,NULL)==EFS_ERR_BUSY && commits==1 && !aborts && !resolves && !host_command_capture);
 reset();pack_rc=EFS_ERR_INVAL;assert(CLOSE(8,NULL)==EFS_ERR_INVAL && submitted==1 && aborts==1 && resolves==1);
 reset();images=EFS_META_LANES+5;assert(!CLOSE(8,NULL) && submitted==EFS_META_LANES+6 && commits==1);
 reset();images=EFS_META_LANES+6;assert(CLOSE(8,NULL)==EFS_ERR_OVERFLOW && !commits && aborts==1 && !host_command_capture);
 reset();nothing=1;assert(!CLOSE(8,NULL) && !host_command_capture && !submitted && !commits);
 reset();execute_rc=EFS_ERR_INVAL;assert(CLOSE(8,NULL)==EFS_ERR_INVAL && !host_command_capture);
 /* K219: a close or pruning step whose COMMIT meets its recorded ABORT is STALE (run again), its intents dropped;
  * with no ABORT recorded the answer stays PROTO. */
 reset();commit_rc=EFS_ERR_PROTO;verdict=EFS_TXN_ABORT;
 assert(CLOSE(0,&removed)==EFS_ERR_STALE && !removed && commits==1 && !aborts && resolves==1);
 reset();commit_rc=EFS_ERR_PROTO;verdict=EFS_TXN_ABORT;
 assert(CLOSE(8,NULL)==EFS_ERR_STALE && commits==1 && resolves==1);
 reset();commit_rc=EFS_ERR_PROTO;
 assert(CLOSE(8,NULL)==EFS_ERR_PROTO && commits==1 && !resolves);
 /* the record reclaimed before the read is STALE too; a failed ReadIndex is its answer and nothing is dropped */
 reset();commit_rc=EFS_ERR_PROTO;reclaimed=1;
 assert(CLOSE(8,NULL)==EFS_ERR_STALE && resolves==1);
 reset();commit_rc=EFS_ERR_PROTO;verdict=EFS_TXN_ABORT;read_rc=EFS_ERR_NOT_PRIMARY;
 assert(CLOSE(8,NULL)==EFS_ERR_NOT_PRIMARY && !resolves);
 struct host_command_cohort other;host_command_cohort_begin(&other,&h);
 assert(CLOSE(8,NULL)==EFS_ERR_BUSY && host_command_capture==&other);host_command_cohort_end(&other,EFS_ERR_BUSY,&hint);
 puts("append cohort: captured identities, bounded batches, verdict-before-COMMIT, pre-decision ABORT, ambiguous COMMIT and TLS cleanup PASS");}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-cohort-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 flags=['-fsanitize=address,undefined'] if os.getenv('EFS_TEST_SANITIZE')=='1' else []
 subprocess.run(['cc',*flags,'-std=gnu11','-Wall','-Wextra','-Werror','-Wno-misleading-indentation','-pthread','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)

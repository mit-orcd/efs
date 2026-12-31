#!/usr/bin/env python3
"""create(2) by transaction proposes its PREPAREs in batches (txnbatch piece 4).

host_create_ex, cut from raft_host.c with host_expiry_collect, host_hashed_create_txn, their PREPARE helpers and the
command cohort, is compiled against stubs that count, for one create(2) call:
  - blocking proposal waits (host_propose_wait: propose one entry and wait for its apply) in the PREPARE phase,
  - batch waits (host_wait_refs) and the proposals they cover,
  - quorum reads (host_read_index) per raft group before the first proposal: the handler's parent and dentry reads
    and host_expiry_collect's reads of the ancestors (an expiry birth walks up to the first folder with a policy).

Required, for every case:
  P1  no host_propose_wait before DECIDE; 1 to ceil(PREPAREs / 32) batch waits (rounds of 32 references, as rename).
  P2  every proposed PREPARE was covered by a wait before host_still_local and before DECIDE.
  P3  a refused PREPARE (BUSY verdict) or a failed proposal (NOT_PRIMARY in a cohort flush) drops every participant
      shard (host_drop_parts gets the full parts) and never reaches DECIDE; with two rounds or more, a refusal of the
      first round's wait stops there.
  R1  a pin: the quorum reads per raft group per attempt (the handler's reads and the ancestor walk together) equal
      devel's. The walk (host_expiry_collect) reads a group once per folder (B6: 31 and 32); reading each group once is
      deferred while test_k161_retained_create_parent.py, which cuts and audits that walk, is red on devel.
  R2  a folder's row is read only after a quorum read of its group in the attempt.
  M1  after a refused round the caller maps a certified-aborted STALE: BUSY for a birth (first round; B6 also a later
      round, the first accepted), AGAIN for the fence (T3), which marks folder policies on and retries as a birth that
      commits.
  C1  the PREPAREs, in proposal order (group, kind, op, key class, key shard, the expected version of a GUARD or an
      EXCL, the expected image's length and the value's sum of an EXCL_VALUE), equal EXPECTED, taken from devel's
      serial source; the count is exact.

Cases. T: a file made by the transaction path (no expiry birth); the parent (shard 4, group 2) is HASHED and the name's
lane (shard 109, group 0) is not yet used. B: an expiry birth (folder policies enabled): the parent is LOCAL, and the
ancestors from the parent up to the root (or to the first folder with a policy) are birth sources, each a GUARD on its
version and an EXCL_VALUE on its policy row.
  T1  file                                    T4  with a CREATE-time lease (hold)
  T2  SPLITTING parent: the K189 old-key GUARD T5  pending CREATE: the session GUARD_VALUE and the pending lease
  T3  the folder-count fence GUARD             T6  symlink: the target row
  B1  the parent is the root (one source)
  B2  three sources (two on the parent's shard), the third has a policy with a deadline: the expiry record on the dentry shard, its index on
      the group's anchor (shard 2)
  B3  the parent (shard 2) has the policy: the anchor is the dentry shard itself
  B4  two sources on one shard
  B5  20 folders below the root (21 sources, 50 PREPAREs: two rounds); also with the first round's wait refused
  B6  60 folders below the root (61 sources, 130 PREPAREs: five rounds)
  B7  a HASHED parent (the dentry on lane shard 109, group 0) with a policy one folder up and a deadline
  T1 also without an op-id.
  T2 and B5 also with an oversize command and with group 0 led elsewhere (entries proposed alone).
  K290 a group led elsewhere costs one forwarded proposal (one TXN_BATCH) per cohort of up to 8 PREPAREs, not one per
       PREPARE, with the real host_cohort_group_prepare; a refused forward drops every part and never reaches DECIDE.

Mutants of the fix must each fail their own check, or pass every check and differ in their PREPARE lists (KILLED_BY)."""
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
    """the definition that starts with head (a prototype with the same start is skipped)"""
    a = s.index(head)
    while s.index('{', a) > s.index(';', a):
        a = s.index(head, a + 1)
    return s[a:s.index(end, a) + len(end)]


RENAMED = ('host_expiry_collect', 'host_hashed_create_txn', 'host_create_ex', 'host_create_txn_prepare',
           'host_create_room')
PREP = '#define HOST_CREATE_REFS'


def variant(s):
    """(the fix's helper types, the prototypes and the functions); devel (the red case) has no helper"""
    types = fns = ''
    if PREP in s:
        ta = s.index(PREP)
        types = s[ta:s.index('static int host_create_room(', ta)]  # HOST_CREATE_REFS and the two structs
        fns += cut(s, 'static int host_create_room(') + cut(s, 'static int host_create_txn_prepare(')
    a = s.index('static int host_expiry_collect(struct efs_raft_host *,')
    protos = s[a:s.index(';', s.index('static int host_hashed_create_txn(', a)) + 1] + '\n'
    fns = protos + fns
    for head in ('static int host_expiry_collect(struct efs_raft_host *h,', 'static int host_hashed_create_txn(',
                 'static void host_create_ex('):
        fns += cut(s, head)
    return types, fns


def program(s, variants=None):
    st = s.index('#define HOST_STAGED_TXNS')
    st_end = s.index('\n}\n', s.index('static int host_txn_stage(', st)) + 3
    rc = s.index('struct host_txn_read_context {')
    rc_end = s.index('};', rc) + 3
    eb = s.index('struct host_expiry_source {')
    eb_end = s.index('static int host_expiry_collect(struct efs_raft_host *,', eb)
    fns = ['static int host_parts_add(', 'static int host_prep(', 'static int host_prep_async(',
           'static int host_prep_raw_pack(', 'static int host_prep_raw(', 'static int host_prep_value(',
           'static int host_alloc_capture(', 'static int host_prep_alloc_value(',
           'static int host_prep_ino_delta(', 'static int host_prep_dseq_bump(', 'static int host_has_opid(',
           'static int host_prep_opid(', 'static int host_prep_lane_stamp(', 'static int host_old_key_prep(']
    body = '\n'.join(cut(s, f) for f in fns)
    common = HEAD + s[rc:rc_end] + csrc.forward_prepare(s) + s[st:st_end] + body + STUBS + s[eb:eb_end] + variant(s)[0]
    # One program for every variant, as in test_txn_prepare_batch_rename.py: each variant's functions are renamed by
    # macro; main forks one child per variant.
    out, names = [common], []
    for k, v in enumerate(variants or [s]):
        types, f = variant(v)
        assert types == variant(s)[0], 'a mutant may change functions only'
        out.append('\n'.join('#define %s %s_v%d' % (x, x, k) for x in RENAMED) + '\n' + f + '\n' +
                   '\n'.join('#undef %s' % x for x in RENAMED) + '\n')
        names.append('host_create_ex_v%d' % k)
    out.append('typedef __typeof__(host_create_ex_v0) create_fn_t;\n'
               'static create_fn_t *const variants[] = {%s};\nstatic create_fn_t *create_fn;\nstatic int VARIANT;\n'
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
/* No store revision in this fixture. The parent must be read again. */
#define efs_kv_lsm_ino_revision(k,i) 0
#define efs_txn_key_exclusive(k,key,n) ((void)(key),(void)(n),EFS_ERR_BUSY)
#define efs_meta_apply_lookup_row_tx(k,p,n,c,u,d) efs_meta_apply_lookup_tx(k,(p)->ino,n,c,u,d)
#define HOST_CMD_MAX 512
#define HOST_OPID_TRAILER (EFS_OPID_UUID_LEN + 4u + 8u + 8u)
#define HOST_CREATE_F_FENCE 0x04
#define HOST_CREATE_F_PARENT 0x08
#define HOST_CREATE_F_SYMLINK 0x10
struct efs_raft {int role;unsigned voters;};
struct efs_raft_disk {unsigned depth;};
struct efs_raft_host {pthread_mutex_t mu;struct efs_raft_disk *disk;struct efs_kv *kv;struct efs_raft r[3];int expiry_folders;};
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static void wr32be(uint8_t *p,uint32_t v){p[0]=(uint8_t)(v>>24);p[1]=(uint8_t)(v>>16);p[2]=(uint8_t)(v>>8);p[3]=(uint8_t)v;}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr64be(uint8_t *p,uint64_t v){for(int i=7;i>=0;i--){p[i]=(uint8_t)v;v>>=8;}}
/* the case */
#define CHAIN_MAX 70
static efs_ino_t CHAIN[CHAIN_MAX];static int CHAIN_N,POLICY_AT,DEADLINE,BIRTHS,FENCE;static uint8_t LAYOUT;
static efs_ino_t CREATED;
/* the KV (keys: class, shard, index): the allocator watermark, a folder's policy row, the session row */
static int kv_get(void *ctx,const uint8_t *key,uint32_t klen,uint8_t *val,uint32_t *vlen){
 (void)ctx;(void)klen;
 if(key[0]==3){if(*vlen<8)return EFS_ERR_INVAL;memset(val,0,8);val[7]=0x21;*vlen=8;return EFS_OK;}
 if(key[0]==10){if(key[2]!=POLICY_AT)return EFS_ERR_NOT_FOUND;memset(val,0,EFS_EXPIRY_POLICY_BYTES);
  val[0]=0x44;*vlen=EFS_EXPIRY_POLICY_BYTES;return EFS_OK;}
 if(key[0]==11){memset(val,0,EFS_SESS_LOCAL_VAL);wr32be(val,3);*vlen=EFS_SESS_LOCAL_VAL;return EFS_OK;}
 abort();}
static const struct efs_kv_ops g_kv_ops={.get=kv_get};
static struct efs_kv g_kv={.ops=&g_kv_ops};
static struct efs_raft_disk g_disk;
static struct efs_raft_host g_h={.mu=PTHREAD_MUTEX_INITIALIZER,.disk=&g_disk,.kv=&g_kv};
static struct efs_raft_host *g_host=&g_h;
struct host_idx_ref {uint8_t group;uint64_t idx;uint64_t term;};
/* counters of one call */
static unsigned proposals,blocking,batch_waits,waited_upto,commits,drops,drop_parts_n,reads[3];
static unsigned still_local_calls,fail_propose_at,phase_done,commit_parts_n,refuse_wait_at,attempts;
static int refuse_rc=EFS_ERR_BUSY;
static unsigned packs,oversize_at,last_seq,alone,dir_rows;
static int verdict,final_rc;
static unsigned pack_fail_at,pack_failed;
static int GUARD_LAST;  /* the case puts a source GUARD in slot 32: round 1 is waited before its policy row is packed */  /* n: the n-th PREPARE fails to encode, before it is proposed */
/* the PREPAREs in proposal order: group, kind, op (255: a payload command), key class and key shard; a GUARD or an
 * EXCL adds its expected version (low 16 bits), an EXCL_VALUE its expected image's length (0: absent) and the
 * value's 16-bit sum */
static char trace[32768];
static void trace_add(uint8_t group,const uint8_t *cmd){
 size_t l=strlen(trace);assert(l+64<sizeof(trace));
 snprintf(trace+l,sizeof(trace)-l,"%s%u:%u:%u:%u:%u",l?" ":"",group,cmd[2],cmd[3],cmd[4],cmd[5]);
 if(cmd[3]!=255 && (cmd[2]==EFS_TXN_GUARD || cmd[2]==EFS_TXN_EXCL)){
  l=strlen(trace);snprintf(trace+l,sizeof(trace)-l,":v%u",(unsigned)cmd[6]|(unsigned)cmd[7]<<8);}
 if(cmd[3]==255 && cmd[2]==EFS_TXN_EXCL_VALUE){
  l=strlen(trace);snprintf(trace+l,sizeof(trace)-l,":e%u:s%u",(unsigned)cmd[6]|(unsigned)cmd[7]<<8,(unsigned)cmd[8]|(unsigned)cmd[9]<<8);}}
/* the n-th entry's kind in trace (1-based); 0 when there is none */
static unsigned slot_kind(unsigned n){
 const char *p=trace;for(unsigned i=1;i<n && p;i++){p=strchr(p,' ');if(p)p++;}
 unsigned g,k;return p && sscanf(p,"%u:%u",&g,&k)==2?k:0;}
static uint64_t now_ns(void){return 1000;}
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
 waited_upto=proposals;if(refuse_wait_at)return batch_waits==refuse_wait_at?refuse_rc:EFS_OK;return verdict;
}
static uint32_t pack_prep(uint8_t *out,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
 const uint8_t *key,uint32_t klen,uint64_t expected,int op,const uint8_t *val,uint32_t vlen){
 (void)p;(void)klen;(void)val;(void)vlen;
 out=stub_header(out,kind,t);packs++;out[0]=(uint8_t)(packs>>8);out[1]=(uint8_t)packs;
 out[2]=(uint8_t)kind;out[3]=(uint8_t)op;out[4]=key[0];out[5]=key[1];out[6]=(uint8_t)expected;out[7]=(uint8_t)(expected>>8);
 if(GUARD_LAST && packs==33 && !blocking)CHECK("guard-last-in-round",batch_waits==1 && proposals==32 && slot_kind(32)==EFS_TXN_GUARD);if(pack_fail_at && packs==pack_fail_at){pack_failed=1;return 0xffffffffu;}return packs==oversize_at?3000:32;}
static uint32_t pack_prep_raw(uint8_t *out,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
 const uint8_t *key,uint32_t klen,const uint8_t *pay,uint32_t plen){
 (void)p;(void)klen;
 out=stub_header(out,kind,t);packs++;out[0]=(uint8_t)(packs>>8);out[1]=(uint8_t)packs;
 out[2]=(uint8_t)kind;out[3]=255;out[4]=key[0];out[5]=key[1];if(plen>=4)memcpy(out+6,pay,4);if(GUARD_LAST && packs==33 && !blocking)CHECK("guard-last-in-round",batch_waits==1 && proposals==32 && slot_kind(32)==EFS_TXN_GUARD);if(pack_fail_at && packs==pack_fail_at){pack_failed=1;return 0xffffffffu;}return packs==oversize_at?3000:32;}
'''

STUBS = r'''
static int host_txn_coord(void *u,const struct efs_txid *t,uint32_t shard,int *decision){(void)u;(void)t;(void)shard;(void)decision;abort();}
/* no row of a case is an intent, so a transactional read never asks a coordinator */
static int host_txn_read_coord(void *u,const struct efs_txid *t,uint32_t shard,int *decision){(void)u;(void)t;(void)shard;(void)decision;abort();}
/* a read after a drop starts the fence's retry (host_create_ex calls itself as a birth): a new attempt */
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){(void)h;(void)hint;
 if(phase_done){phase_done=0;proposals=waited_upto=0;attempts++;}assert(!proposals);reads[g]++;return EFS_OK;}
static void fill_txid(struct efs_raft_host *h,struct efs_txid *t){(void)h;memset(t,1,sizeof(*t));}
static int host_namespace_leader_hint(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return -1;}
static int host_hosts(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 1;}
static void host_need_both(uint8_t *need){need[0]=0;need[1]=2;}
/* K652: the parent is there in this harness, so its receipt look is never reached */
static int host_k652_receipt_gone(struct efs_raft_host *h,efs_ino_t parent,const char *name,int remove,const struct efs_opid_req *q,int *hint,struct efs_msg_inode_reply *out){(void)h;(void)parent;(void)name;(void)remove;(void)q;(void)hint;(void)out;return 0;}
static int host_expiry_births(struct efs_raft_host *h){(void)h;return BIRTHS;}
static int host_expiry_on(struct efs_raft_host *h){(void)h;return BIRTHS||FENCE;}
static int dirop_fail_on(int rc){(void)rc;return 0;}
/* the one-entry path and forwarding are not cases */
static int pack_create_cmd(uint8_t *out,uint32_t *len,efs_ino_t parent,uint32_t mode,const char *name,
 const struct efs_meta_attrs *at,uint64_t hold_owner,efs_ino_t child_ino,uint8_t layout,const struct efs_opid_req *q,int pending){
 (void)parent;(void)mode;(void)name;(void)at;(void)hold_owner;(void)child_ino;(void)layout;(void)q;(void)pending;
 memset(out,0,64);*len=64;return EFS_OK;}
static int host_wait_verdict(struct efs_raft_host *h,uint8_t group,uint64_t idx,uint64_t term,int *hint){
 (void)h;(void)group;(void)idx;(void)term;(void)hint;abort();}
static void host_fwd_create(struct efs_raft_host *h,efs_ino_t parent,const char *name,uint32_t mode,uint32_t uid,
 uint32_t gid,uint32_t flags,uint64_t owner,const struct efs_opid_req *q,struct efs_msg_inode_reply *out,
 const uint8_t *groups,int ng,const uint8_t *target,uint32_t target_len){
 (void)h;(void)parent;(void)name;(void)mode;(void)uid;(void)gid;(void)flags;(void)owner;(void)q;(void)out;(void)groups;
 (void)ng;(void)target;(void)target_len;abort();}
static int host_create_refuse(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,int verdict,int *hint){
 (void)h;(void)shard;(void)q;(void)verdict;(void)hint;abort();}
void server_raft_host_mkdir(efs_ino_t parent,const char *name,uint32_t mode,uint32_t uid,uint32_t gid,
 const struct efs_opid_req *q,struct efs_msg_inode_reply *out){(void)parent;(void)name;(void)mode;(void)uid;(void)gid;(void)q;(void)out;abort();}
static int host_namespace_session_admit_covered(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,int *hint,uint8_t covered){
 (void)h;(void)shard;(void)q;(void)hint;(void)covered;return EFS_OK;}
static int host_opid_replay(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,struct efs_opid_reply *rep){
 (void)h;(void)shard;(void)q;(void)rep;return 0;}
static void host_opid_reply_ino(struct efs_raft_host *h,efs_ino_t parent,const char *name,const struct efs_opid_reply *rep,
 uint8_t covered,struct efs_msg_inode_reply *out){(void)h;(void)parent;(void)name;(void)rep;(void)covered;(void)out;abort();}
/* rows: the chain of folders from the parent up (each row's parent is the next; the last one's is the root), the
 * root, and after DECIDE the file made */
static void row_of(efs_ino_t ino,struct efs_meta_row *r){
 memset(r,0,sizeof(*r));r->ino=ino;r->generation=1;
 if(commits && ino==CREATED){r->mode=S_IFREG|0644;r->nlink=1;return;}
 for(int i=0;i<CHAIN_N;i++)if(CHAIN[i]==ino){
  r->mode=S_IFDIR|0755;r->nlink=2;r->layout=i?EFS_META_LAYOUT_LOCAL:LAYOUT;r->parent=i+1<CHAIN_N?CHAIN[i+1]:EFS_ROOT_INO;
  if(ino==EFS_ROOT_INO)r->parent=0;return;}
 if(ino==EFS_ROOT_INO){r->mode=S_IFDIR|0755;r->nlink=2;return;}
 abort();
}
/* R2: a folder's row is read only after a quorum read of its group in this attempt */
static int host_get_dir_row(struct efs_raft_host *h,efs_ino_t ino,uint8_t *covered,struct efs_meta_row *row){
 (void)h;(void)covered;dir_rows++;CHECK("read-before-row",reads[efs_raft_shard_group(efs_kv_inode_shard(ino))]>=1);
 row_of(ino,row);return EFS_OK;}
int efs_meta_apply_get_inode_tx(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn coord,void *ctx,struct efs_meta_row *out){
 (void)kv;(void)coord;(void)ctx;if(!commits)CHECK("read-before-row",reads[efs_raft_shard_group(efs_kv_inode_shard(ino))]>=1);
 row_of(ino,out);return EFS_OK;}
int efs_meta_apply_lookup_tx(struct efs_kv *kv,efs_ino_t parent,const char *name,efs_txn_coord_fn coord,void *ctx,
 struct efs_meta_dentry *d){(void)kv;(void)parent;(void)name;(void)coord;(void)ctx;memset(d,0,sizeof(*d));
 if(!commits)return EFS_ERR_NOT_FOUND;d->ino=CREATED;d->generation=1;return EFS_OK;}
static void host_stat_from_row(const struct efs_meta_row *row,struct efs_meta_stat *st){memset(st,0,sizeof(*st));st->ino=row->ino;st->mode=row->mode;}
int efs_meta_apply_peek_alloc(struct efs_kv *kv,uint32_t shard,efs_ino_t *next){(void)kv;*next=CREATED=((efs_ino_t)20<<EFS_KV_SHARD_BITS)|shard;return EFS_OK;}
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
static void set_inode_rc(struct efs_msg_inode_reply *out,int rc,int hint){(void)hint;final_rc=rc;out->status=rc?1:EFS_INODE_RPC_OK;}
static void stat_to_inode(const struct efs_meta_stat *st,struct efs_inode *ino){(void)st;(void)ino;}
uint8_t efs_kv_dir_lane(const char *name){(void)name;return 5;}
uint32_t efs_kv_lane_shard(efs_ino_t ino,uint8_t lane){return 100u+lane+(uint32_t)(ino&0xFu);}
uint32_t efs_kv_dentry_shard(efs_ino_t parent,const char *name,uint8_t layout){
 return layout==EFS_META_LAYOUT_LOCAL?efs_kv_inode_shard(parent):efs_kv_lane_shard(parent,efs_kv_dir_lane(name));}
/* keys: class, shard (low byte), and for a version or a policy row the folder's place in the chain */
static uint8_t chain_index(efs_ino_t ino){for(int i=0;i<CHAIN_N;i++)if(CHAIN[i]==ino)return (uint8_t)i;return 0xff;}
int efs_kv_key_dentry(uint32_t shard,efs_ino_t parent,const char *name,uint8_t *out,uint32_t *len){(void)parent;(void)name;out[0]=6;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_meta_pack_dentry(const struct efs_meta_dentry *d,uint8_t *out,uint32_t cap){memset(out,0,cap);wr64be(out,d->ino);return EFS_OK;}
int efs_meta_pack_inode(const struct efs_meta_row *r,uint8_t *out,uint32_t cap){memset(out,0,cap);wr64be(out,r->ino);out[8]=(uint8_t)(r->mode>>12);return EFS_OK;}
int efs_kv_key_inode(uint32_t shard,efs_ino_t ino,uint8_t *out,uint32_t *len){(void)ino;out[0]=1;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_dseq(uint32_t shard,efs_ino_t dir,uint8_t lane,uint8_t *out,uint32_t *len){(void)dir;(void)lane;out[0]=2;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_alloc(uint32_t shard,uint8_t *out,uint32_t *len){out[0]=3;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_lane(uint32_t shard,efs_ino_t ino,uint64_t gen,uint8_t lane,uint8_t *out,uint32_t *len){
 (void)ino;(void)gen;(void)lane;out[0]=4;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_dir_lane(uint32_t shard,efs_ino_t ino,uint64_t gen,uint8_t lane,uint8_t *out,uint32_t *len){return efs_kv_key_lane(shard,ino,gen,lane,out,len);}
int efs_kv_key_opid(uint32_t shard,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,uint8_t *out,uint32_t *len){
 (void)uuid;(void)epoch;out[0]=5;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_pver(uint32_t shard,efs_ino_t ino,uint8_t *out,uint32_t *len){out[0]=7;out[1]=(uint8_t)shard;out[2]=chain_index(ino);out[3]=0;*len=4;return EFS_OK;}
void efs_expiry_policy_key(uint64_t root,uint64_t gen,uint8_t out[EFS_EXPIRY_KEY_BYTES]){
 (void)gen;memset(out,0,EFS_EXPIRY_KEY_BYTES);out[0]=10;out[1]=(uint8_t)efs_kv_inode_shard(root);out[2]=chain_index(root);}
int efs_kv_key_sess_local(uint32_t shard,const uint8_t uuid[EFS_OPID_UUID_LEN],uint8_t *out,uint32_t *len){(void)uuid;out[0]=11;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_lease(uint32_t shard,efs_ino_t ino,uint64_t gen,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,uint8_t *out,uint32_t *len){
 (void)ino;(void)gen;(void)uuid;(void)epoch;out[0]=12;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_symlink(uint32_t shard,efs_ino_t ino,uint64_t generation,uint8_t *out,uint32_t *len){(void)ino;(void)generation;out[0]=13;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
void efs_expiry_folders_key(uint32_t anchor,uint8_t out[EFS_EXPIRY_FOLDERS_KEY_BYTES]){out[0]=14;out[1]=(uint8_t)anchor;out[2]=0;}
int efs_expiry_folders_fence(struct efs_kv *kv,uint32_t anchor){(void)kv;(void)anchor;return EFS_OK;}
/* a version: 1 + key shard + 256 * the chain index (low 16 bits are traced) */
int efs_txn_ver_get(struct efs_kv *kv,const uint8_t *key,uint32_t klen,uint64_t *ver){(void)kv;(void)klen;*ver=1u+key[1]+256u*(key[0]==7?key[2]:0);return EFS_OK;}
int efs_session_accept(struct efs_kv *kv,uint32_t shard,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch){(void)kv;(void)shard;(void)uuid;(void)epoch;return EFS_OK;}
int efs_lease_pending_value(uint64_t token,uint8_t out[EFS_LEASE_PENDING_VALUE_LEN]){memset(out,0,EFS_LEASE_PENDING_VALUE_LEN);out[0]=(uint8_t)token;return EFS_OK;}
int efs_expiry_policy_decode(const uint8_t *v,uint32_t n,struct efs_expiry_policy *p){(void)v;(void)n;memset(p,0,sizeof(*p));return EFS_OK;}
int efs_expiry_materialize(const struct efs_expiry_policy *p,uint64_t root,uint64_t root_gen,uint64_t now,struct efs_expiry_record *r){
 (void)p;(void)root_gen;(void)now;memset(r,0,sizeof(*r));r->deadline_ns=DEADLINE?5000:0;r->root=root;return EFS_OK;}
int efs_expiry_plan(struct efs_kv *kv,uint64_t ino,uint64_t gen,uint64_t expected,const struct efs_expiry_record *r,struct efs_expiry_change *c){
 (void)kv;(void)gen;(void)expected;(void)r;memset(c,0,sizeof(*c));
 c->record_key[0]=9;c->record_key[1]=(uint8_t)efs_kv_inode_shard(ino);
 c->new_index[0]=15;c->new_index[1]=(uint8_t)efs_kv_anchor_shard(efs_kv_inode_shard(ino));
 c->value[EFS_EXPIRY_RECORD_BYTES-1]=0x33;return EFS_OK;}
uint32_t efs_txn_coordinator(const struct efs_txid *t,const struct efs_txn_parts *p){(void)t;return p->shard[0];}
int efs_opid_req_valid(const struct efs_opid_req *q){return q && q->id.seq;}
int efs_txn_encode_excl_value(uint8_t *out,uint32_t cap,uint32_t *len,const uint8_t *e,uint32_t el,int op,const uint8_t *nv,uint32_t nl){
 (void)cap;(void)op;unsigned elen=e && el!=EFS_TXN_ABSENT?el:0,sum=0;for(uint32_t i=0;nv && i<nl;i++)sum+=nv[i];
 memset(out,0,9);out[0]=(uint8_t)elen;out[1]=(uint8_t)(elen>>8);out[2]=(uint8_t)sum;out[3]=(uint8_t)(sum>>8);*len=9;return EFS_OK;}
void efs_txn_encode_ino_delta(uint8_t out[EFS_TXN_REDUCE_INO_WIRE],const struct efs_txn_ino_delta *d){(void)d;out[0]=0;}
void efs_txn_encode_add(uint8_t out[EFS_TXN_REDUCE_ADD_WIRE],uint64_t add){(void)add;out[0]=0;}
void efs_txn_encode_opid(uint8_t out[EFS_TXN_REDUCE_OPID_WIRE],const struct efs_opid_req *q,const struct efs_opid_reply *r){(void)q;(void)r;out[0]=0;}
void efs_txn_encode_reduce(uint8_t out[EFS_TXN_REDUCE_WIRE],const struct efs_txn_reduce *red){(void)red;out[0]=0;}
'''

MAIN = r'''
struct ccase {const char *label;int births,fence,depth,shard,policy_at,deadline,twin;uint8_t layout;uint32_t flags;unsigned preps,over;int follower,no_opid;};
static void reset(void){
 preps=fwds=refuse_fwd=0;memset(gseq,0,sizeof(gseq));
 pack_fail_at=pack_failed=0;GUARD_LAST=0;
 proposals=blocking=batch_waits=waited_upto=commits=drops=drop_parts_n=0;
 fail_propose_at=phase_done=commit_parts_n=packs=oversize_at=last_seq=alone=still_local_calls=refuse_wait_at=dir_rows=attempts=0;
 refuse_rc=EFS_ERR_BUSY;
 verdict=EFS_OK;trace[0]=0;final_rc=-999;memset(reads,0,sizeof(reads));g_disk.depth=0;g_h.expiry_folders=0;CREATED=0;
 for(int g=0;g<3;g++){g_h.r[g].role=EFS_RAFT_LEADER;g_h.r[g].voters=7;}
}
/* the chain: the parent on `shard` (shard 1: the root itself), then `depth` more folders on shards 11, 12, ... (twin:
 * one more folder on the parent's shard), then the root */
static void setup(const struct ccase *c){
 CHAIN_N=0;BIRTHS=c->births;FENCE=c->fence;LAYOUT=c->layout;POLICY_AT=c->policy_at;DEADLINE=c->deadline;
 if(c->shard==1){CHAIN[CHAIN_N++]=EFS_ROOT_INO;return;}
 CHAIN[CHAIN_N++]=((efs_ino_t)8<<EFS_KV_SHARD_BITS)|(uint32_t)c->shard;
 if(c->twin)CHAIN[CHAIN_N++]=((efs_ino_t)9<<EFS_KV_SHARD_BITS)|(uint32_t)c->shard;
 for(int i=0;i<c->depth;i++)CHAIN[CHAIN_N++]=((efs_ino_t)(100+i)<<EFS_KV_SHARD_BITS)|(11u+(uint32_t)i);
 CHAIN[CHAIN_N++]=EFS_ROOT_INO;
}
static void run(const struct ccase *c,const char *label){
 struct efs_opid_req q;struct efs_msg_inode_reply out;uint8_t settled=0;
 memset(&q,0,sizeof(q));q.id.seq=c->no_opid?0:11;q.id.session_epoch=3;
 int sym=!!(c->flags&EFS_CREATE_F_SYMLINK);
 create_fn(CHAIN[0],"b",sym?(S_IFLNK|0777):(S_IFREG|0644),0,0,c->flags,(c->flags&EFS_CREATE_F_HOLD)?77:0,&q,0,0,0,&out,&settled,0,
           sym?(const uint8_t *)"tgt":NULL,sym?3:0);
 printf("%s: rc=%d preps=%u blocking=%u batch_waits=%u alone=%u reads_g0=%u reads_g2=%u dir_rows=%u commits=%u drops=%u\n",
        label,final_rc,preps,blocking,batch_waits,alone,reads[0],reads[2],dir_rows,commits,drops);
}
static int suite(void){
 const uint32_t H=EFS_CREATE_F_HOLD,PD=EFS_CREATE_F_PENDING,SY=EFS_CREATE_F_SYMLINK;
 const uint8_t HA=EFS_META_LAYOUT_HASHED,SP=EFS_META_LAYOUT_SPLITTING,LO=EFS_META_LAYOUT_LOCAL;
 struct ccase cs[]={
  /* label                    births fence depth shard policy deadline twin layout flags preps over follower */
  {"T1-hashed-new-lane",           0,0, 0,4,-1,0,0,HA,0, 7},
  {"T1-no-opid",                   0,0, 0,4,-1,0,0,HA,0, 6,0,0,1}, /* a request without an op-id: no op-id PREPARE */
  {"T2-splitting-old-key",         0,0, 0,4,-1,0,0,SP,0, 8},
  {"T2-oversize",                  0,0, 0,4,-1,0,0,SP,0, 8,3},
  {"T2-follower",                  0,0, 0,4,-1,0,0,SP,0, 8,0,1},
  {"T3-fence",                     0,1, 0,4,-1,0,0,HA,0, 8},
  {"T4-hold",                      0,0, 0,4,-1,0,0,HA,H, 8},
  {"T5-pending",                   0,0, 0,4,-1,0,0,HA,PD,9},
  {"T6-symlink",                   0,0, 0,4,-1,0,0,HA,SY,8},
  {"B1-root-parent",               1,0, 0,1,-1,0,0,LO,0, 8},
  {"B2-policy-third-deadline",     1,0, 1,4, 2,1,1,LO,0, 14},
  {"B3-policy-parent-anchor-dsh",  1,0, 0,2, 0,1,0,LO,0, 10},
  {"B4-two-sources-one-shard",     1,0, 0,4,-1,0,1,LO,0, 12},
  {"B5-depth-20",                  1,0,20,4,-1,0,0,LO,0, 50},
  {"B5-oversize",                  1,0,20,4,-1,0,0,LO,0, 50,3},
  {"B5-follower",                  1,0,20,4,-1,0,0,LO,0, 50,0,1},
  {"B6-depth-60",                  1,0,60,4,-1,0,0,LO,0, 130},
  {"B5-no-opid",                   1,0,20,4,-1,0,0,LO,0, 49,0,0,1}, /* seven steps on the parent's shard: a GUARD in slot 32 */
  {"B7-hashed-parent-deadline",    1,0, 1,4, 1,1,0,HA,0, 13}, /* sources, lane stamp, record and index on four shards */
 };
 /* R1 pin: today's quorum reads per case, equal to devel's. The ancestor walk (host_expiry_collect) still reads a
  * group once per folder: making it read each group once is deferred while test_k161_retained_create_parent.py, which
  * cuts and audits that walk, is red on devel (coordinator's ruling for piece 4). */
 static const struct {const char *label;unsigned g0,g2;} pin[]={
  {"T1-hashed-new-lane",1,1},{"T1-no-opid",1,1},{"T2-splitting-old-key",1,1},{"T2-oversize",1,1},{"T2-follower",1,1},
  {"T3-fence",1,1},{"T4-hold",1,1},{"T5-pending",1,1},{"T6-symlink",1,1},{"B1-root-parent",2,0},
  {"B2-policy-third-deadline",1,3},{"B3-policy-parent-anchor-dsh",0,2},{"B4-two-sources-one-shard",1,3},
  {"B5-depth-20",11,12},{"B5-oversize",11,12},{"B5-follower",11,12},{"B6-depth-60",31,32},{"B5-no-opid",11,12},
  {"B7-hashed-parent-deadline",2,2}};
 CHECK("pin-cases",sizeof(pin)/sizeof(pin[0])==sizeof(cs)/sizeof(cs[0]));
 int bad=0,trace_only=getenv("TRACE_ONLY")!=0;
 for(unsigned i=0;i<sizeof(cs)/sizeof(cs[0]);i++){
  const struct ccase *c=&cs[i];
  reset();setup(c);oversize_at=c->over;if(c->follower)g_h.r[0].role=EFS_RAFT_FOLLOWER;
  GUARD_LAST=!strcmp(c->label,"B5-no-opid");
  run(c,c->label);unsigned np_all=commit_parts_n,p=preps;
  printf("TRACE %d %s %s\n",VARIANT,c->label,trace);
  if(trace_only)continue; /* generating the expected table from a serial source */
  CHECK("ok",final_rc==EFS_OK && commits==1 && !drops);CHECK("count",p==c->preps);CHECK("still-local",still_local_calls==1);
  if(c->over && !blocking)assert(last_seq>=c->over && alone>=1); /* the oversize command went out alone, in order */
  /* the round ended on the GUARD (checked at the first wait); its policy row opened round 2 */
  if(GUARD_LAST && !blocking)CHECK("guard-last-policy-next",batch_waits==2 && slot_kind(33)==EFS_TXN_EXCL_VALUE);
  unsigned most=(p+31u)/32u;
  if(blocking){printf("P1 FAIL %s: %u PREPAREs proposed and waited one at a time\n",c->label,blocking);bad=1;}
  if(!batch_waits || batch_waits>most){printf("P1 FAIL %s: %u batch waits for %u PREPAREs, want 1 to %u\n",c->label,batch_waits,p,most);bad=1;}
  CHECK("pin-label",!strcmp(pin[i].label,c->label));
  if(reads[0]!=pin[i].g0 || reads[2]!=pin[i].g2){printf("R1 FAIL %s: quorum reads per group g0=%u g2=%u, pinned %u and %u\n",c->label,reads[0],reads[2],pin[i].g0,pin[i].g2);bad=1;}
  /* P3: a refused PREPARE, then a proposal that fails in a flush */
  reset();setup(c);verdict=EFS_ERR_BUSY;run(c,"refused");
  CHECK("refused-rc",final_rc==EFS_ERR_BUSY);CHECK("refused-no-decide",!commits);CHECK("refused-dropped",drops==1);CHECK("refused-all-parts",drop_parts_n==np_all);
  reset();setup(c);fail_propose_at=2;run(c,"flush-fails");
  CHECK("flush-rc",final_rc!=EFS_OK);CHECK("flush-no-decide",!commits);CHECK("flush-dropped",drops==1);CHECK("flush-all-parts",drop_parts_n==np_all);
  /* a PREPARE that fails to encode (the third): the helper returns the error, waits on nothing, every part is dropped */
  reset();setup(c);pack_fail_at=3;run(c,"pack-fails");
  CHECK("pack-rc",final_rc==EFS_ERR_INVAL);CHECK("pack-no-decide",!commits);CHECK("pack-dropped",drops==1);CHECK("pack-all-parts",drop_parts_n==np_all);
  if(p>32 && !blocking){ /* in the second round, after the first was waited */
   reset();setup(c);pack_fail_at=34;run(c,"pack-fails-round2");
   CHECK("pack2-rc",final_rc==EFS_ERR_INVAL);CHECK("pack2-one-wait",batch_waits==1);CHECK("pack2-no-decide",!commits);CHECK("pack2-dropped",drops==1);CHECK("pack2-all-parts",drop_parts_n==np_all);
  }
  if(p>32 && !blocking){
   /* only the first round's wait refuses: the phase stops there, every part is dropped, no DECIDE */
   reset();setup(c);refuse_wait_at=1;run(c,"first-round-refused");
   CHECK("round1-rc",final_rc==EFS_ERR_BUSY);CHECK("round1-one-wait",batch_waits==1);CHECK("round1-no-decide",!commits);
   CHECK("round1-dropped",drops==1);CHECK("round1-all-parts",drop_parts_n==np_all);
  }
  if(blocking)continue; /* the refused-round mappings below need batches */
  if(c->births){
   /* a birth's certified-aborted STALE is a retryable conflict: BUSY (the caller's mapping), after the first round */
   reset();setup(c);refuse_wait_at=1;refuse_rc=EFS_ERR_STALE;run(c,"birth-stale-round1");
   CHECK("stale-busy-rc",final_rc==EFS_ERR_BUSY);CHECK("stale-busy-one-wait",batch_waits==1);CHECK("stale-busy-no-decide",!commits);
   CHECK("stale-busy-all-parts",drops==1 && drop_parts_n==np_all);
   if(p>64){
    /* a later round refused while the first was accepted */
    reset();setup(c);refuse_wait_at=2;refuse_rc=EFS_ERR_STALE;run(c,"birth-stale-round2");
    CHECK("round2-busy-rc",final_rc==EFS_ERR_BUSY);CHECK("round2-two-waits",batch_waits==2);CHECK("round2-no-decide",!commits);
    CHECK("round2-all-parts",drops==1 && drop_parts_n==np_all);
   }
  }
  if(c->fence){
   /* the fence's STALE is AGAIN: host_create_ex marks folders on and retries as a birth, which commits */
   reset();setup(c);refuse_wait_at=1;refuse_rc=EFS_ERR_STALE;run(c,"fence-stale-round1");
   CHECK("fence-again-retried",attempts==1 && g_h.expiry_folders==1);CHECK("fence-again-rc",final_rc==EFS_OK);
   CHECK("fence-again-one-drop",drops==1 && commits==1);
  }
 }
 /* K290: forwarded proposals of one create(2). A group led elsewhere costs one per cohort of 8 PREPAREs that has any of
  * its own (devel: one per PREPARE); a refused forward drops every part and never reaches DECIDE. `elsewhere` is a
  * mask of raft group numbers. */
 static const struct {const char *label,*base;unsigned elsewhere,fwds;} fw[]={
  {"file-group0-elsewhere","T1-hashed-new-lane",1u,1},
  {"splitting-group2-elsewhere","T2-splitting-old-key",4u,1},
  {"splitting-neither-led","T2-splitting-old-key",5u,2},
  {"symlink-group0-elsewhere","T6-symlink",1u,1},
  {"birth-50-group0-elsewhere","B5-depth-20",1u,6},
  {"birth-50-neither-led","B5-depth-20",5u,12},
 };
 for(unsigned i=0;i<sizeof(fw)/sizeof(fw[0]) && !trace_only;i++){
  unsigned k=0;while(strcmp(cs[k].label,fw[i].base))k++;
  unsigned np_all=0,p=0;
  for(int refuse=-1;refuse<=1;refuse++){ /* -1: both led here, the reference; 0: led elsewhere; 1: and refusing */
   reset();setup(&cs[k]);refuse_fwd=refuse==1;
   for(unsigned g=0;g<3;g+=2)if(refuse>=0 && fw[i].elsewhere>>g&1)g_h.r[g].role=EFS_RAFT_FOLLOWER;
   run(&cs[k],fw[i].label);
   if(refuse<0){np_all=commit_parts_n;p=preps;CHECK("fwd-reference",final_rc==EFS_OK && commits==1 && !fwds);continue;}
   if(refuse){CHECK("fwd-refused-rc",final_rc==EFS_ERR_BUSY);CHECK("fwd-refused-no-decide",!commits);
    CHECK("fwd-refused-dropped",drops==1);CHECK("fwd-refused-all-parts",drop_parts_n==np_all);continue;}
   CHECK("fwd-ok",final_rc==EFS_OK && commits==1 && !drops && preps==p);
   if(fwds!=fw[i].fwds){printf("K290 FAIL %s: %u forwarded proposals, want %u\n",fw[i].label,fwds,fw[i].fwds);bad=1;}
  }
 }
 if(bad)return 1;
 puts("create: PREPAREs batched (rounds of 32), reads pinned to devel's, a refused round drops every part, STALE maps to BUSY (birth) and AGAIN (fence) PASS");
 return 0;
}
/* a failed assert ends the child with 128+SIGABRT without a core dump */
static void on_abort(int sig){_exit(128+sig);}
int main(void){
 for(VARIANT=0;VARIANT<(int)(sizeof(variants)/sizeof(variants[0]));VARIANT++){
  int st=0;pid_t pid;
  fflush(stdout);
  /* line-buffered: a child that aborts leaves no half line for the status line to join */
  if(!(pid=fork())){setvbuf(stdout,NULL,_IOLBF,0);signal(SIGABRT,on_abort);create_fn=variants[VARIANT];int rc=suite();fflush(stdout);_exit(rc);}
  if(pid<0 || waitpid(pid,&st,0)!=pid)return 2;
  printf("\nVARIANT %d %d\n",VARIANT,WIFEXITED(st)?WEXITSTATUS(st):-WTERMSIG(st));
 }
 return 0;
}
'''

# The PREPAREs per case in proposal order (see trace_add): "group:kind:op:key class:key shard", ":v<version>" on a
# GUARD or an EXCL, ":e<expected length>:s<value sum>" on an EXCL_VALUE (op 255: a payload command; key classes:
# 1 inode, 2 dseq, 3 allocator, 4 lane, 5 opid, 6 dentry, 7 folder version, 9 expiry record, 10 policy, 11 session,
# 12 lease, 13 symlink target, 14 folder count, 15 expiry index). Produced by this harness with TRACE_ONLY=1 on devel
# f27326313's serial source (`git show f27326313:src/server/raft_host.c > f.c`, EFS_RAFT_HOST_SOURCE=f.c; the TRACE
# lines of variant 0). The comparison is strict about the order across groups too.
EXPECTED = {
    'T1-hashed-new-lane': (
        '2:4:255:1:4', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190', '0:5:255:2:109',
        '0:2:255:4:109', '0:6:255:5:109',),
    'T1-no-opid': (
        '2:4:255:1:4', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190', '0:5:255:2:109',
        '0:2:255:4:109',),
    'T2-splitting-old-key': (
        '2:4:255:1:4', '2:3:0:6:4:v1541', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190',
        '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109',),
    'T2-oversize': (
        '2:4:255:1:4', '2:3:0:6:4:v1541', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190',
        '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109',),
    'T2-follower': (
        '2:4:255:1:4', '2:3:0:6:4:v1541', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190',
        '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109',),
    'T3-fence': (
        '2:4:255:1:4', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190', '0:5:255:2:109',
        '0:2:255:4:109', '0:6:255:5:109', '0:3:0:14:1:v2',),
    'T4-hold': (
        '2:4:255:1:4', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190', '0:5:255:2:109',
        '0:2:255:4:109', '0:1:0:12:109:v0', '0:6:255:5:109',),
    'T5-pending': (
        '2:4:255:1:4', '0:13:255:11:109', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190',
        '0:5:255:2:109', '0:2:255:4:109', '0:1:0:12:109:v0', '0:6:255:5:109',),
    'T6-symlink': (
        '2:4:255:1:4', '0:7:255:6:109:e0:s174', '0:1:0:1:109:v0', '0:7:255:13:109:e0:s335', '0:7:255:3:109:e8:s190',
        '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109',),
    'B1-root-parent': (
        '0:3:0:7:1:v2', '0:7:255:10:1:e0:s0', '0:4:255:1:1', '0:7:255:6:1:e0:s66', '0:1:0:1:1:v0',
        '0:7:255:3:1:e8:s82', '0:5:255:2:1', '0:6:255:5:1',),
    'B2-policy-third-deadline': (
        '2:3:0:7:4:v5', '2:7:255:10:4:e0:s0', '2:3:0:7:4:v261', '2:7:255:10:4:e0:s0', '2:7:255:9:4:e0:s51',
        '2:4:255:1:4', '2:7:255:6:4:e0:s69', '2:1:0:1:4:v0', '2:7:255:3:4:e8:s85', '2:5:255:2:4', '2:6:255:5:4',
        '0:3:0:7:11:v524', '0:7:255:10:11:e40:s68', '2:7:255:15:2:e0:s51',),
    'B3-policy-parent-anchor-dsh': (
        '2:3:0:7:2:v3', '2:7:255:10:2:e40:s68', '2:7:255:9:2:e0:s51', '2:7:255:15:2:e0:s51', '2:4:255:1:2',
        '2:7:255:6:2:e0:s67', '2:1:0:1:2:v0', '2:7:255:3:2:e8:s83', '2:5:255:2:2', '2:6:255:5:2',),
    'B4-two-sources-one-shard': (
        '2:3:0:7:4:v5', '2:7:255:10:4:e0:s0', '2:3:0:7:4:v261', '2:7:255:10:4:e0:s0', '2:4:255:1:4',
        '2:7:255:6:4:e0:s69', '2:1:0:1:4:v0', '2:7:255:3:4:e8:s85', '2:5:255:2:4', '2:6:255:5:4', '0:3:0:7:1:v514',
        '0:7:255:10:1:e0:s0',),
    'B5-depth-20': (
        '2:3:0:7:4:v5', '2:7:255:10:4:e0:s0', '2:4:255:1:4', '2:7:255:6:4:e0:s69', '2:1:0:1:4:v0',
        '2:7:255:3:4:e8:s85', '2:5:255:2:4', '2:6:255:5:4', '0:3:0:7:11:v268', '0:7:255:10:11:e0:s0',
        '2:3:0:7:12:v525', '2:7:255:10:12:e0:s0', '0:3:0:7:13:v782', '0:7:255:10:13:e0:s0', '2:3:0:7:14:v1039',
        '2:7:255:10:14:e0:s0', '0:3:0:7:15:v1296', '0:7:255:10:15:e0:s0', '2:3:0:7:16:v1553', '2:7:255:10:16:e0:s0',
        '0:3:0:7:17:v1810', '0:7:255:10:17:e0:s0', '2:3:0:7:18:v2067', '2:7:255:10:18:e0:s0', '0:3:0:7:19:v2324',
        '0:7:255:10:19:e0:s0', '2:3:0:7:20:v2581', '2:7:255:10:20:e0:s0', '0:3:0:7:21:v2838', '0:7:255:10:21:e0:s0',
        '2:3:0:7:22:v3095', '2:7:255:10:22:e0:s0', '0:3:0:7:23:v3352', '0:7:255:10:23:e0:s0', '2:3:0:7:24:v3609',
        '2:7:255:10:24:e0:s0', '0:3:0:7:25:v3866', '0:7:255:10:25:e0:s0', '2:3:0:7:26:v4123', '2:7:255:10:26:e0:s0',
        '0:3:0:7:27:v4380', '0:7:255:10:27:e0:s0', '2:3:0:7:28:v4637', '2:7:255:10:28:e0:s0', '0:3:0:7:29:v4894',
        '0:7:255:10:29:e0:s0', '2:3:0:7:30:v5151', '2:7:255:10:30:e0:s0', '0:3:0:7:1:v5378', '0:7:255:10:1:e0:s0',),
    'B5-oversize': (
        '2:3:0:7:4:v5', '2:7:255:10:4:e0:s0', '2:4:255:1:4', '2:7:255:6:4:e0:s69', '2:1:0:1:4:v0',
        '2:7:255:3:4:e8:s85', '2:5:255:2:4', '2:6:255:5:4', '0:3:0:7:11:v268', '0:7:255:10:11:e0:s0',
        '2:3:0:7:12:v525', '2:7:255:10:12:e0:s0', '0:3:0:7:13:v782', '0:7:255:10:13:e0:s0', '2:3:0:7:14:v1039',
        '2:7:255:10:14:e0:s0', '0:3:0:7:15:v1296', '0:7:255:10:15:e0:s0', '2:3:0:7:16:v1553', '2:7:255:10:16:e0:s0',
        '0:3:0:7:17:v1810', '0:7:255:10:17:e0:s0', '2:3:0:7:18:v2067', '2:7:255:10:18:e0:s0', '0:3:0:7:19:v2324',
        '0:7:255:10:19:e0:s0', '2:3:0:7:20:v2581', '2:7:255:10:20:e0:s0', '0:3:0:7:21:v2838', '0:7:255:10:21:e0:s0',
        '2:3:0:7:22:v3095', '2:7:255:10:22:e0:s0', '0:3:0:7:23:v3352', '0:7:255:10:23:e0:s0', '2:3:0:7:24:v3609',
        '2:7:255:10:24:e0:s0', '0:3:0:7:25:v3866', '0:7:255:10:25:e0:s0', '2:3:0:7:26:v4123', '2:7:255:10:26:e0:s0',
        '0:3:0:7:27:v4380', '0:7:255:10:27:e0:s0', '2:3:0:7:28:v4637', '2:7:255:10:28:e0:s0', '0:3:0:7:29:v4894',
        '0:7:255:10:29:e0:s0', '2:3:0:7:30:v5151', '2:7:255:10:30:e0:s0', '0:3:0:7:1:v5378', '0:7:255:10:1:e0:s0',),
    'B5-follower': (
        '2:3:0:7:4:v5', '2:7:255:10:4:e0:s0', '2:4:255:1:4', '2:7:255:6:4:e0:s69', '2:1:0:1:4:v0',
        '2:7:255:3:4:e8:s85', '2:5:255:2:4', '2:6:255:5:4', '0:3:0:7:11:v268', '0:7:255:10:11:e0:s0',
        '2:3:0:7:12:v525', '2:7:255:10:12:e0:s0', '0:3:0:7:13:v782', '0:7:255:10:13:e0:s0', '2:3:0:7:14:v1039',
        '2:7:255:10:14:e0:s0', '0:3:0:7:15:v1296', '0:7:255:10:15:e0:s0', '2:3:0:7:16:v1553', '2:7:255:10:16:e0:s0',
        '0:3:0:7:17:v1810', '0:7:255:10:17:e0:s0', '2:3:0:7:18:v2067', '2:7:255:10:18:e0:s0', '0:3:0:7:19:v2324',
        '0:7:255:10:19:e0:s0', '2:3:0:7:20:v2581', '2:7:255:10:20:e0:s0', '0:3:0:7:21:v2838', '0:7:255:10:21:e0:s0',
        '2:3:0:7:22:v3095', '2:7:255:10:22:e0:s0', '0:3:0:7:23:v3352', '0:7:255:10:23:e0:s0', '2:3:0:7:24:v3609',
        '2:7:255:10:24:e0:s0', '0:3:0:7:25:v3866', '0:7:255:10:25:e0:s0', '2:3:0:7:26:v4123', '2:7:255:10:26:e0:s0',
        '0:3:0:7:27:v4380', '0:7:255:10:27:e0:s0', '2:3:0:7:28:v4637', '2:7:255:10:28:e0:s0', '0:3:0:7:29:v4894',
        '0:7:255:10:29:e0:s0', '2:3:0:7:30:v5151', '2:7:255:10:30:e0:s0', '0:3:0:7:1:v5378', '0:7:255:10:1:e0:s0',),
    'B6-depth-60': (
        '2:3:0:7:4:v5', '2:7:255:10:4:e0:s0', '2:4:255:1:4', '2:7:255:6:4:e0:s69', '2:1:0:1:4:v0',
        '2:7:255:3:4:e8:s85', '2:5:255:2:4', '2:6:255:5:4', '0:3:0:7:11:v268', '0:7:255:10:11:e0:s0',
        '2:3:0:7:12:v525', '2:7:255:10:12:e0:s0', '0:3:0:7:13:v782', '0:7:255:10:13:e0:s0', '2:3:0:7:14:v1039',
        '2:7:255:10:14:e0:s0', '0:3:0:7:15:v1296', '0:7:255:10:15:e0:s0', '2:3:0:7:16:v1553', '2:7:255:10:16:e0:s0',
        '0:3:0:7:17:v1810', '0:7:255:10:17:e0:s0', '2:3:0:7:18:v2067', '2:7:255:10:18:e0:s0', '0:3:0:7:19:v2324',
        '0:7:255:10:19:e0:s0', '2:3:0:7:20:v2581', '2:7:255:10:20:e0:s0', '0:3:0:7:21:v2838', '0:7:255:10:21:e0:s0',
        '2:3:0:7:22:v3095', '2:7:255:10:22:e0:s0', '0:3:0:7:23:v3352', '0:7:255:10:23:e0:s0', '2:3:0:7:24:v3609',
        '2:7:255:10:24:e0:s0', '0:3:0:7:25:v3866', '0:7:255:10:25:e0:s0', '2:3:0:7:26:v4123', '2:7:255:10:26:e0:s0',
        '0:3:0:7:27:v4380', '0:7:255:10:27:e0:s0', '2:3:0:7:28:v4637', '2:7:255:10:28:e0:s0', '0:3:0:7:29:v4894',
        '0:7:255:10:29:e0:s0', '2:3:0:7:30:v5151', '2:7:255:10:30:e0:s0', '0:3:0:7:31:v5408', '0:7:255:10:31:e0:s0',
        '2:3:0:7:32:v5665', '2:7:255:10:32:e0:s0', '0:3:0:7:33:v5922', '0:7:255:10:33:e0:s0', '2:3:0:7:34:v6179',
        '2:7:255:10:34:e0:s0', '0:3:0:7:35:v6436', '0:7:255:10:35:e0:s0', '2:3:0:7:36:v6693', '2:7:255:10:36:e0:s0',
        '0:3:0:7:37:v6950', '0:7:255:10:37:e0:s0', '2:3:0:7:38:v7207', '2:7:255:10:38:e0:s0', '0:3:0:7:39:v7464',
        '0:7:255:10:39:e0:s0', '2:3:0:7:40:v7721', '2:7:255:10:40:e0:s0', '0:3:0:7:41:v7978', '0:7:255:10:41:e0:s0',
        '2:3:0:7:42:v8235', '2:7:255:10:42:e0:s0', '0:3:0:7:43:v8492', '0:7:255:10:43:e0:s0', '2:3:0:7:44:v8749',
        '2:7:255:10:44:e0:s0', '0:3:0:7:45:v9006', '0:7:255:10:45:e0:s0', '2:3:0:7:46:v9263', '2:7:255:10:46:e0:s0',
        '0:3:0:7:47:v9520', '0:7:255:10:47:e0:s0', '2:3:0:7:48:v9777', '2:7:255:10:48:e0:s0', '0:3:0:7:49:v10034',
        '0:7:255:10:49:e0:s0', '2:3:0:7:50:v10291', '2:7:255:10:50:e0:s0', '0:3:0:7:51:v10548', '0:7:255:10:51:e0:s0',
        '2:3:0:7:52:v10805', '2:7:255:10:52:e0:s0', '0:3:0:7:53:v11062', '0:7:255:10:53:e0:s0', '2:3:0:7:54:v11319',
        '2:7:255:10:54:e0:s0', '0:3:0:7:55:v11576', '0:7:255:10:55:e0:s0', '2:3:0:7:56:v11833', '2:7:255:10:56:e0:s0',
        '0:3:0:7:57:v12090', '0:7:255:10:57:e0:s0', '2:3:0:7:58:v12347', '2:7:255:10:58:e0:s0', '0:3:0:7:59:v12604',
        '0:7:255:10:59:e0:s0', '2:3:0:7:60:v12861', '2:7:255:10:60:e0:s0', '0:3:0:7:61:v13118', '0:7:255:10:61:e0:s0',
        '2:3:0:7:62:v13375', '2:7:255:10:62:e0:s0', '0:3:0:7:63:v13632', '0:7:255:10:63:e0:s0', '2:3:0:7:64:v13889',
        '2:7:255:10:64:e0:s0', '0:3:0:7:65:v14146', '0:7:255:10:65:e0:s0', '2:3:0:7:66:v14403', '2:7:255:10:66:e0:s0',
        '0:3:0:7:67:v14660', '0:7:255:10:67:e0:s0', '2:3:0:7:68:v14917', '2:7:255:10:68:e0:s0', '0:3:0:7:69:v15174',
        '0:7:255:10:69:e0:s0', '2:3:0:7:70:v15431', '2:7:255:10:70:e0:s0', '0:3:0:7:1:v15618', '0:7:255:10:1:e0:s0',),
    'B5-no-opid': (
        '2:3:0:7:4:v5', '2:7:255:10:4:e0:s0', '2:4:255:1:4', '2:7:255:6:4:e0:s69', '2:1:0:1:4:v0',
        '2:7:255:3:4:e8:s85', '2:5:255:2:4', '0:3:0:7:11:v268', '0:7:255:10:11:e0:s0', '2:3:0:7:12:v525',
        '2:7:255:10:12:e0:s0', '0:3:0:7:13:v782', '0:7:255:10:13:e0:s0', '2:3:0:7:14:v1039', '2:7:255:10:14:e0:s0',
        '0:3:0:7:15:v1296', '0:7:255:10:15:e0:s0', '2:3:0:7:16:v1553', '2:7:255:10:16:e0:s0', '0:3:0:7:17:v1810',
        '0:7:255:10:17:e0:s0', '2:3:0:7:18:v2067', '2:7:255:10:18:e0:s0', '0:3:0:7:19:v2324', '0:7:255:10:19:e0:s0',
        '2:3:0:7:20:v2581', '2:7:255:10:20:e0:s0', '0:3:0:7:21:v2838', '0:7:255:10:21:e0:s0', '2:3:0:7:22:v3095',
        '2:7:255:10:22:e0:s0', '0:3:0:7:23:v3352', '0:7:255:10:23:e0:s0', '2:3:0:7:24:v3609', '2:7:255:10:24:e0:s0',
        '0:3:0:7:25:v3866', '0:7:255:10:25:e0:s0', '2:3:0:7:26:v4123', '2:7:255:10:26:e0:s0', '0:3:0:7:27:v4380',
        '0:7:255:10:27:e0:s0', '2:3:0:7:28:v4637', '2:7:255:10:28:e0:s0', '0:3:0:7:29:v4894', '0:7:255:10:29:e0:s0',
        '2:3:0:7:30:v5151', '2:7:255:10:30:e0:s0', '0:3:0:7:1:v5378', '0:7:255:10:1:e0:s0',),
    'B7-hashed-parent-deadline': (
        '2:3:0:7:4:v5', '2:7:255:10:4:e0:s0', '2:4:255:1:4', '0:7:255:9:109:e0:s51', '0:7:255:6:109:e0:s174',
        '0:1:0:1:109:v0', '0:7:255:3:109:e8:s190', '0:5:255:2:109', '0:2:255:4:109', '0:6:255:5:109',
        '0:3:0:7:11:v268', '0:7:255:10:11:e40:s68', '0:7:255:15:1:e0:s51',),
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
    """mutants of the fix (the helper, the round check and the handler); none on the serial source (devel, red)"""
    if PREP not in s:
        return
    a = s.index(PREP)
    b = s.index('\n}\n', s.index('static int host_hashed_create_txn(struct efs_raft_host *h', a))
    u = s[a:b]

    def sub(pat, rep):
        m = re.sub(pat, rep, u, count=1, flags=re.S)
        return None if m == u else s[:a] + m + s[b:]

    # a step that failed to encode: the cohort is flushed and waited as if it had (a reference never filled)
    yield 'cohort-end-ignores-error', sub(r'rc = host_command_cohort_end\(&w\.cohort, rc, c->hint\);', 'rc = host_command_cohort_end(&w.cohort, EFS_OK, c->hint);')
    # the room check before a source's policy row: without it a GUARD in slot 32 is followed by refs[32]
    yield 'no-room-before-policy', sub(r'rc = host_create_room\(c, &w, 1\);(\s*if \(rc == EFS_OK\)\s*rc = host_prep_value\(h, sh, t, parts, v->policy_key)',
                                       r'rc = EFS_OK;\1')
    yield 'no-batch-wait', sub(r'(rc = host_command_cohort_end\(&w\.cohort, rc, c->hint\);\n    if \(rc == EFS_OK && w\.np\)\n        )rc = host_wait_refs\(h, w\.refs, w\.np, c->hint\);',
                               r'\1rc = EFS_OK;')
    yield 'dseq-bump-serial', sub(r'(host_prep_dseq_bump\(h, c->dsh, t, parts, c->k_dseq, c->ks,) &w\.refs\[w\.np\+\+\]', r'\1 NULL')
    yield 'still-local-before-wait', sub(r'rc = host_create_txn_prepare\(&cp\);',
                                         'rc = host_still_local(h, parent, prow->layout);\n            if (rc == EFS_OK) rc = host_create_txn_prepare(&cp);')
    yield 'no-drop-on-refusal', sub(r'int aborted=host_drop_parts\(h,&t,&parts,hint\);', 'int aborted=EFS_OK;')
    yield 'drop-first-part-only', sub(r'int aborted=host_drop_parts\(h,&t,&parts,hint\);',
                                      'struct efs_txn_parts few=parts;few.n=1;int aborted=host_drop_parts(h,&t,&few,hint);')
    yield 'room-ignores-wait', sub(r'(rc = host_wait_refs\(c->h, w->refs, w->np, c->hint\);)', r'\1 rc = EFS_OK;')
    yield 'opid-dropped', sub(r'if \(rc == EFS_OK && host_has_opid\(c->q\)\) \{.*?\n            \}\n', '')
    yield 'birth-stale-not-busy', sub(r'(if\(birth && rc==EFS_ERR_STALE && aborted==EFS_OK\))rc=EFS_ERR_BUSY;', r'\1;')
    yield 'fence-stale-not-again', sub(r'(else if\(fence_anchor && rc==EFS_ERR_STALE && aborted==EFS_OK\))rc=EFS_ERR_AGAIN;', r'\1;')
    # a policy set on a folder between the walk and the PREPARE must refuse the birth: the policy row's EXCL_VALUE
    # carries the image read (absent or the policy's bytes), never "absent" for a policy that was there
    yield 'policy-expects-absent', sub(r'v->policy_len == EFS_TXN_ABSENT \? NULL : v->policy_value, v->policy_len,',
                                       'NULL, EFS_TXN_ABSENT,')
    yield 'source-guard-version-0', sub(r'v->pver_key, v->pver_len, v->pver, 0,', 'v->pver_key, v->pver_len, 0, 0,')
    # not a mutant: the expiry index proposed with c->dsh for sh is the same command, since the anchor is in the
    # dentry shard's group (efs_kv_anchor_shard keeps the parity) and the shard argument picks only the group
    yield 'lane-stamp-on-parent-shard', sub(r'host_prep_lane_stamp\(h, c->dsh,', 'host_prep_lane_stamp(h, c->psh,')


# each mutant and the check that must kill it: a failed check's text (ASSERT lines, "P1/R1 FAIL" lines), or
# DIFFERS (the child passes every check, and its PREPARE lists differ from EXPECTED)
DIFFERS = 'PREPAREs differ'
KILLED_BY = [
    ('cohort-end-ignores-error', 'ASSERT pack-no-wait'),
    ('no-room-before-policy', 'ASSERT guard-last-in-round'),
    ('no-batch-wait', 'ASSERT proposals && waited_upto==proposals'),  # the host_still_local stub
    ('dseq-bump-serial', 'ASSERT seq==last_seq+1'),  # proposed outside the cohort, ahead of entries it holds
    ('still-local-before-wait', 'ASSERT proposals && waited_upto==proposals'),
    ('no-drop-on-refusal', 'ASSERT refused-dropped'),
    ('drop-first-part-only', 'ASSERT refused-all-parts'),
    ('room-ignores-wait', 'ASSERT round1-rc'),
    ('opid-dropped', 'ASSERT count'),
    ('birth-stale-not-busy', 'ASSERT stale-busy-rc'),
    ('fence-stale-not-again', 'ASSERT fence-again-retried'),
    ('policy-expects-absent', DIFFERS),  # B2, B3, B7: the policy row's image e40 becomes e0
    ('source-guard-version-0', DIFFERS),
    ('lane-stamp-on-parent-shard', DIFFERS),
]
WANT = [n for n, _ in KILLED_BY]


def main():
    s = csrc.module('raft_host')
    ms = list(mutants(s))
    for name, text in ms:
        assert text is not None, ('mutant did not apply', name)
    assert [n for n, _ in ms] == (WANT if PREP in s else []), [n for n, _ in ms]
    with tempfile.TemporaryDirectory(prefix='efs-txn-prepare-batch-create-') as d:
        r = compile_run(program(s, [s] + [t for _, t in ms]), d, 'variants')
        assert r.returncode == 0, ('create batch', r.returncode, r.stdout[-3000:], r.stderr[-2000:])
        rc = verdicts(r.stdout)
        assert sorted(rc) == list(range(len(ms) + 1)), sorted(rc)
        sys.stdout.write(r.stdout.split('\n\nVARIANT 0 ', 1)[0] + '\n')
        got = traces(r.stdout)
        if os.environ.get('TRACE_ONLY'):
            return
        assert rc[0] == 0, ('create batch', rc[0], r.stdout[-3000:])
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
    print('txn prepare batch create: PASS')


main()

#!/usr/bin/env python3
"""rename proposes its PREPAREs in batches and reads each raft group's quorum state once (txnbatch piece 2).

server_raft_host_rename_at, cut from raft_host.c with its PREPARE helpers and the command cohort, is compiled against
stubs that count, for one call:
  - blocking proposal waits (host_propose_wait: propose one entry and wait for its apply) in the PREPARE phase,
  - batch waits (host_wait_refs) and the proposals they cover,
  - quorum reads (host_read_index) per raft group before the first proposal; the ancestor walk
    (host_pver_guard_chain, stubbed here) is counted apart: its reads are not this piece's (coordinator's ruling),
  - the K165 victim pin's two waits (host_ug_pin_victim, host_ug_pin, stubbed).

Required, for every case:
  P1  no host_propose_wait before DECIDE; at most ceil(PREPAREs / 32) batch waits (a round of 32 references).
  P2  every proposed PREPARE was covered by a wait before host_still_local and before DECIDE.
  P3  a refused PREPARE (BUSY verdict) or a failed proposal (NOT_PRIMARY in a cohort flush) drops every participant
      shard (host_drop_parts gets the full parts) and never reaches DECIDE.
  R1  at most one quorum read per raft group per attempt, the ancestor walk aside; an attempt after a refused one
      reads again (K121: nothing is carried across attempts).
  K165 the victim pin (step A, then step B) and the lease check run before any other PREPARE is proposed.
  K290 a group led elsewhere costs one forwarded proposal (one TXN_BATCH) for a rename of up to 8 PREPAREs, not one
       per PREPARE; a refused forward drops every part and never reaches DECIDE.

Cases (old parent shard 3 in group 0; new parent shard 4, the moved inode 6 and the victim 8 in group 2):
  A  same LOCAL directory, a file, no target
  B  across LOCAL directories, a file, no target
  D  B over a one-link regular file (K165 pin, reap marker); also with an oversize command and with group 2 led
     elsewhere (forwarded entries proposed alone), and with the victim on shard 2 (its reap marker's anchor aliases
     the victim's shard: the marker after the loop)
  E  a directory across LOCAL directories, the destination parent three hops below the root (four ancestor guards)
  F  E over an empty LOCAL directory (the victim row's EXCL DEL and its dseq GUARD)
  G  E over an empty HASHED directory with 40 used lanes (40 lane-dseq guards): more than 32 PREPAREs.

Mutants of the source must fail (the names are listed in main)."""
import math
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
import csrc

root = Path(__file__).resolve().parents[1]
REFS = 32


def cut(s, head, end='\n}\n'):
    a = s.index(head)
    return s[a:s.index(end, a) + len(end)]


def program(s, variants=None):
    st = s.index('#define HOST_STAGED_TXNS')
    st_end = s.index('\n}\n', s.index('static int host_txn_stage(', st)) + 3
    fns = ['static int host_parts_add(', 'static int host_prep(', 'static int host_prep_async(',
           'static int host_prep_raw_pack(', 'static int host_prep_raw(', 'static int host_prep_value(',
           'static int host_prep_ino_delta(', 'static int host_prep_dseq_bump(', 'static int host_has_opid(',
           'static int host_prep_opid(', 'static int host_prep_lane_stamp(', 'static int host_dent_drop_prep(', 'static int host_rmdir_victim_prepare(',
           'static int host_old_key_prep(']
    body = '\n'.join(cut(s, f) for f in fns)
    ug = cut(s, 'struct host_ug {', '\n};\n')
    pg = cut(s, 'struct host_pver_guard {', '\n};\n')
    ba = s.index('#define HOST_TXN_BATCH_BYTES')
    batch = ('int efs_meta_pin_stamped(const uint8_t *a, const uint8_t *b, uint32_t n) { (void)a; (void)b; (void)n; return 0; }\n'
             + cut(s, 'static int host_prepare_resendable(') + csrc.command_cohort(s, forward_prepare_fixture=True)
             + s[ba:s.index('static int host_txn_commit_ex(', ba)])
    if 'static int host_cohort_group_prepare(' in s:  # K290: the merge, defined after the batch builder
        at = s.index('static int host_cohort_group_prepare(', s.index('/* Forward only a same-transaction'))
        batch += cut(s, 'const uint8_t *server_raft_host_prepare_txid(') + s[at:s.index('\n}\n', at) + 3]
    common = HEAD + batch + s[st:st_end] + body + ug + pg + STUBS + variant(s)[0]
    # One program for every variant: each variant's helper and handler are renamed by macro; main forks one child
    # per variant (one compile and one exec in all, the time budget's sake).
    out, names = [common], []
    for k, v in enumerate(variants or [s]):
        types, fns = variant(v)
        assert types == variant(s)[0], 'a mutant may change functions only'
        out.append('\n'.join('#define %s %s_v%d' % (f, f, k) for f in RENAMED) + '\n' + fns + '\n' +
                   '\n'.join('#undef %s' % f for f in RENAMED) + '\n')
        names.append('server_raft_host_rename_at_v%d' % k)
    out.append('typedef __typeof__(server_raft_host_rename_at_v0) rename_fn_t;\n'
               'static rename_fn_t *const variants[] = {%s};\nstatic rename_fn_t *rename_fn;\nstatic int VARIANT;\n'
               % ', '.join(names))
    return ''.join(out) + MAIN


RENAMED = ('host_rename_room', 'host_rename_txn_prepare', 'server_raft_host_rename_at')


def variant(s):
    """(the helper's types, the helper's functions and the handler); devel (the red case) has no helper"""
    ha = hb = hf = 0
    if 'struct host_rename_prep {' in s:
        ha = s.index('#define HOST_RENAME_REFS')
        hf = s.index('static int host_rename_room(', ha)
        hb = s.index('\n}\n', s.index('static int host_rename_txn_prepare(', ha)) + 3
    return s[ha:hf], s[hf:hb] + cut(s, 'void server_raft_host_rename_at(')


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
static struct efs_raft_disk g_disk;
static struct efs_raft_host g_h={.mu=PTHREAD_MUTEX_INITIALIZER,.disk=&g_disk};
static struct efs_raft_host *g_host=&g_h;
static int g_victim_moved;
struct host_idx_ref {uint8_t group;uint64_t idx;uint64_t term;};
/* counters of one call */
static unsigned proposals,blocking,batch_waits,waited_upto,commits,drops,drop_parts_n,reads[3],chain_reads;
static unsigned still_local_calls,fail_propose_at,phase_done,commit_parts_n,pin_a,pin_b,lease_checked;
static unsigned packs,oversize_at,last_seq,alone;
static unsigned preps,fwds,refuse_fwd,gseq[3];  /* PREPAREs proposed (a batch counts its members); forwarded proposals */
#define HOST_NGROUPS 2
static int verdict,final_rc;
static unsigned pack_fail_at,pack_failed;  /* n: the n-th PREPARE fails to encode, before it is proposed */
static unsigned refuse_wait_at;  /* 0: every wait answers `verdict`; n: only the n-th host_wait_refs answers BUSY */
/* the PREPAREs in proposal order: group, kind, op (255: a REDUCE payload), key class and key shard; a GUARD or an
 * EXCL adds its expected version (low 16 bits) */
static char trace[8192];
static void trace_add(uint8_t group,const uint8_t *prep){
 /* a stub PREPARE: tag, kind, txid, 0 participants (the real header), then its number and what is traced */
 CHECK("prep-header",prep[0]==EFS_MD_CMD_PREPARE && !prep[18]);
 const uint8_t *cmd=prep+19;
 size_t l=strlen(trace);snprintf(trace+l,sizeof(trace)-l,"%s%u:%u:%u:%u:%u",l?" ":"",group,cmd[2],cmd[3],cmd[4],cmd[5]);
 if(cmd[3]!=255 && (cmd[2]==EFS_TXN_GUARD || cmd[2]==EFS_TXN_EXCL)){
  l=strlen(trace);snprintf(trace+l,sizeof(trace)-l,":v%u",(unsigned)cmd[6]|(unsigned)cmd[7]<<8);}}
/* the case */
static efs_ino_t OP,NP,S_INO,V_INO;static int IS_DIR,XIST,HASHED_V,HASHED_P,DEPTH;static unsigned VLANES;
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
static int host_propose_mode(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,
 uint64_t *idx,uint64_t *term,int *hint,int local){
 (void)hint;assert(!phase_done);
 assert(!XIST || IS_DIR || lease_checked); /* K165: nothing proposed before the pin and the lease check */
 if(!local)alone++;
 int follower=h->r[group].role!=EFS_RAFT_LEADER,split=h->r[0].role!=h->r[2].role||h->r[0].role!=EFS_RAFT_LEADER;
 unsigned members=1,at=0;
 if(cmd[0]==EFS_MD_CMD_TXN_BATCH){
  int same_local=OP==NP && !IS_DIR && !XIST && !HASHED_P &&
      efs_kv_inode_shard(OP)==efs_kv_inode_shard(S_INO);
  CHECK("batch-frame",(follower || same_local) && cmd[1]==EFS_MD_CMD_PREPARE);members=(unsigned)cmd[2]<<8|cmd[3];at=4;CHECK("batch-two",members>=2);}
 for(unsigned m=0;m<members;m++){
  const uint8_t *one=cmd;unsigned len=n;
  if(at){len=(unsigned)cmd[at]<<8|cmd[at+1];one=cmd+at+2;at+=2+len;}
  unsigned seq=(unsigned)one[19]<<8|one[20];
  /* with a group led elsewhere only the order inside a group is fixed */
  if(split)CHECK("group-order",seq>gseq[group]);else assert(seq==last_seq+1);
  last_seq=gseq[group]=seq;
  if(len>2560u)assert(seq==oversize_at);
  trace_add(group,one);preps++;
 }
 CHECK("batch-length",!at||at==n);
 proposals++;if(fail_propose_at && proposals==fail_propose_at)return EFS_ERR_NOT_PRIMARY;
 if(follower){fwds++;if(refuse_fwd)return EFS_ERR_BUSY;}
 *idx=proposals;*term=7;return EFS_OK;
}
static int host_propose(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,
 uint64_t *idx,uint64_t *term,int *hint){return host_propose_mode(h,group,cmd,n,idx,term,hint,0);}
static int host_report_release(struct efs_raft_host *h,int held){(void)held;h->disk->depth--;return EFS_OK;}
static int host_propose_wait(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,int *hint){
 (void)h;(void)group;(void)cmd;(void)n;(void)hint;assert(!phase_done);
 assert(!XIST || IS_DIR || lease_checked);
 last_seq++;trace_add(group,cmd);blocking++;preps++;proposals++;waited_upto=proposals;
 if(fail_propose_at && proposals==fail_propose_at)return EFS_ERR_NOT_PRIMARY;
 return verdict;
}
static int host_wait_refs(struct efs_raft_host *h,struct host_idx_ref *refs,int n,int *hint){
 (void)h;(void)hint;CHECK("pack-no-wait",!pack_failed);assert(!phase_done);batch_waits++;
 unsigned entries=0;
 for(int i=0;i<n;i++){assert(refs[i].idx>waited_upto && refs[i].idx<=proposals && refs[i].term==7);
  int first=1;for(int j=0;j<i;j++)if(refs[j].idx==refs[i].idx)first=0;
  entries+=first;}
 /* the round's references name exactly the entries proposed since the last wait (a batch has one per member) */
 assert(entries==proposals-waited_upto);
 waited_upto=proposals;if(refuse_wait_at)return batch_waits==refuse_wait_at?EFS_ERR_BUSY:EFS_OK;return verdict;
}
static uint32_t stub_prep(uint8_t *out,int kind,const struct efs_txid *t,int op,const uint8_t *key){
 memset(out,0,32);packs++;out[0]=EFS_MD_CMD_PREPARE;out[1]=(uint8_t)kind;memcpy(out+2,t->bytes,16);
 out[19]=(uint8_t)(packs>>8);out[20]=(uint8_t)packs;out[21]=(uint8_t)kind;out[22]=(uint8_t)op;out[23]=key[0];out[24]=key[1];
 if(pack_fail_at && packs==pack_fail_at){pack_failed=1;return 0xffffffffu;}return packs==oversize_at?3000:32;}
static uint32_t pack_prep(uint8_t *out,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
 const uint8_t *key,uint32_t klen,uint64_t expected,int op,const uint8_t *val,uint32_t vlen){
 (void)p;(void)klen;(void)val;(void)vlen;
 uint32_t n=stub_prep(out,kind,t,op,key);out[25]=(uint8_t)expected;out[26]=(uint8_t)(expected>>8);return n;}
static uint32_t pack_prep_raw(uint8_t *out,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
 const uint8_t *key,uint32_t klen,const uint8_t *pay,uint32_t plen){
 (void)p;(void)klen;(void)pay;(void)plen;
 return stub_prep(out,kind,t,255,key);}
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){(void)h;(void)hint;assert(!proposals && !pin_a);reads[g]++;return EFS_OK;}
static int host_txn_coord(void *user,const struct efs_txid *t,uint32_t coord_shard,int *dec){(void)user;(void)t;(void)coord_shard;(void)dec;return EFS_OK;}
static void fill_txid(struct efs_raft_host *h,struct efs_txid *t){(void)h;memset(t,1,sizeof(*t));}
'''

STUBS = r'''
static int host_namespace_leader_hint(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return -1;}
static int host_hosts(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 1;}
static int host_hosts_all(struct efs_raft_host *h,const uint8_t *g,int n){(void)h;(void)g;(void)n;return 1;}
static void bounce_add(uint8_t *gs,int *ngs,int cap,uint8_t g){(void)gs;(void)ngs;(void)cap;(void)g;}
static void host_need_both(uint8_t *need){(void)need;}
static void host_fwd_rename(struct efs_raft_host *h,efs_ino_t op,const char *on,efs_ino_t np,const char *nn,
 const struct efs_opid_req *q,const struct efs_victim *v,struct efs_msg_inode_reply *out,const uint8_t *g,int ng){
 (void)h;(void)op;(void)on;(void)np;(void)nn;(void)q;(void)v;(void)out;(void)g;(void)ng;abort();}
static int host_namespace_session_admit_after_group(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,
 int owner_prepared,int covered_group,int *hint){(void)h;(void)shard;(void)q;(void)owner_prepared;(void)covered_group;(void)hint;return EFS_OK;}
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
 if(ino==OP||ino==NP){r->mode=S_IFDIR|0755;r->nlink=4;r->layout=HASHED_P?EFS_META_LAYOUT_HASHED:EFS_META_LAYOUT_LOCAL;}
 else if(ino==S_INO){r->mode=(IS_DIR?S_IFDIR:S_IFREG)|0755;r->nlink=IS_DIR?2:1;}
 else if(ino==V_INO){r->mode=(IS_DIR?S_IFDIR:S_IFREG)|0755;r->nlink=IS_DIR?2:1;
  if(HASHED_V){r->layout=EFS_META_LAYOUT_HASHED;for(unsigned l=0;l<VLANES;l++)r->used_shards|=1ull<<l;}}
 else abort();
}
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *out){(void)kv;row_of(ino,out);return EFS_OK;}
static int host_get_dir_row(struct efs_raft_host *h,efs_ino_t ino,uint8_t *covered,struct efs_meta_row *row){
 (void)h;(void)covered;row_of(ino,row);return EFS_OK;}
int efs_meta_apply_lookup_tx(struct efs_kv *kv,efs_ino_t parent,const char *name,efs_txn_coord_fn coord,void *ctx,
 struct efs_meta_dentry *d){
 (void)kv;(void)coord;(void)ctx;memset(d,0,sizeof(*d));
 if(parent==OP && !strcmp(name,"a")){d->ino=S_INO;d->generation=1;d->type=IS_DIR?S_IFDIR:S_IFREG;return EFS_OK;}
 if(XIST){d->ino=V_INO;d->generation=1;d->type=IS_DIR?S_IFDIR:S_IFREG;return EFS_OK;}
 return EFS_ERR_NOT_FOUND;}
int efs_meta_apply_resolve_tx(struct efs_kv *kv,efs_ino_t parent,const char *name,efs_txn_coord_fn coord,void *ctx,
 struct efs_meta_dentry *dent,struct efs_meta_row *row){
 (void)kv;(void)parent;(void)name;(void)coord;(void)ctx;(void)dent;row_of(S_INO,row);return EFS_OK;}
int efs_meta_apply_resolve_tx_image(struct efs_kv *kv,efs_ino_t parent,const char *name,efs_txn_coord_fn coord,void *ctx,
 struct efs_meta_dentry *dent,struct efs_meta_row *row,uint8_t *image){
 memset(image,0,EFS_META_INO_BYTES);return efs_meta_apply_resolve_tx(kv,parent,name,coord,ctx,dent,row);}
int efs_meta_apply_get_inode_image(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *out,uint8_t *image){
 memset(image,0,EFS_META_INO_BYTES);return efs_meta_apply_get_inode(kv,ino,out);}
static int host_row_lanes_hosted(struct efs_raft_host *h,efs_ino_t ino,const struct efs_meta_row *row){(void)h;(void)ino;(void)row;return 1;}
/* the K165 pin: a one-link regular victim is captured with one lane in the other group (step B has work) */
static struct efs_meta_pin_plan g_plan;
static int host_ug_capture_own(struct efs_raft_host *h,struct host_ug *u,struct efs_meta_row *row,int *hint,uint8_t covered,int own){
 (void)h;(void)hint;(void)own;memset(u,0,sizeof(*u));
 assert(covered&(1u<<efs_raft_shard_group(efs_kv_inode_shard(row->ino))));
 if(!S_ISREG(row->mode)||row->nlink!=1)return EFS_OK;
 memset(&g_plan,0,sizeof(g_plan));g_plan.npins=1;u->plan=&g_plan;u->ino=row->ino;u->ish=efs_kv_inode_shard(row->ino);u->on=1;return EFS_OK;}
static int host_victim_check(struct efs_raft_host *h,const struct efs_victim *v,efs_ino_t ino,uint64_t gen,
 const struct efs_meta_row *row,int *hint,uint8_t covered){(void)h;(void)v;(void)ino;(void)gen;(void)row;(void)hint;(void)covered;return EFS_OK;}
static int host_ug_txid(struct efs_raft_host *h,struct host_ug *u,struct efs_txn_parts *parts){
 (void)h;(void)parts;memset(&u->txid,2,sizeof(u->txid));return EFS_OK;}
static int host_ug_pin_victim(struct efs_raft_host *h,struct host_ug *u,const struct efs_txid *t,const struct efs_txn_parts *parts,
 const uint8_t *key,uint32_t klen,const struct efs_txn_ino_delta *nd,int *hint){
 (void)h;(void)u;(void)t;(void)parts;(void)key;(void)klen;(void)nd;(void)hint;assert(!proposals && !pin_a);pin_a++;return EFS_OK;}
static int host_ug_pin(struct efs_raft_host *h,struct host_ug *u,int *hint){(void)h;(void)u;(void)hint;assert(!proposals && pin_a==1);pin_b++;return EFS_OK;}
static int host_victim_lease_moved(struct efs_raft_host *h,const struct efs_meta_row *victim){
 (void)h;(void)victim;assert(pin_a==1 && pin_b==1 && !proposals);lease_checked=1;return EFS_OK;}
static int host_ug_pack(const struct host_ug *u,uint8_t tag,uint8_t *out,uint32_t cap,uint32_t *n){(void)u;(void)tag;(void)out;(void)cap;*n=0;return EFS_OK;}
static void host_ug_free(struct host_ug *u){memset(u,0,sizeof(*u));}
/* the ancestor walk is not this piece's: its reads are counted apart, its guards alternate between the groups */
static int host_pver_guard_chain(struct efs_raft_host *h,efs_ino_t dst_parent,efs_ino_t src,struct efs_txn_parts *parts,
 struct host_pver_guard *g,int *ng,int *hint){
 (void)h;(void)dst_parent;(void)src;(void)hint;assert(!proposals);*ng=0;
 for(int i=0;i<=DEPTH;i++){g[i].shard=11u+(uint32_t)i;g[i].klen=4;g[i].key[0]=7;g[i].key[1]=(uint8_t)g[i].shard;g[i].ver=0x700u+11u+(uint64_t)i;chain_reads++;
  int rc=host_parts_add(parts,g[i].shard);if(rc!=EFS_OK)return rc;(*ng)++;}
 return EFS_OK;}
static int host_read_inode_lanes(struct efs_raft_host *h,efs_ino_t ino,int *hint){
 (void)h;(void)hint;if(!phase_done)reads[efs_raft_shard_group(efs_kv_inode_shard(ino))]++;return EFS_OK;}
static int host_read_inode_lanes_reuse(struct efs_raft_host *h,efs_ino_t ino,int *hint,uint8_t *covered){
 (void)h;(void)hint;uint8_t g=efs_raft_shard_group(efs_kv_inode_shard(ino));
 if(!(*covered&(1u<<g))){reads[g]++;*covered|=(uint8_t)(1u<<g);}return EFS_OK;}
static int host_still_local(struct efs_raft_host *h,efs_ino_t dir,uint8_t routed){
 (void)h;(void)dir;(void)routed;still_local_calls++;assert(proposals && waited_upto==proposals);return EFS_OK;}
static int host_drop_parts(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,int *hint){
 (void)h;(void)t;(void)hint;phase_done=1;drops++;drop_parts_n=p->n;return EFS_OK;}
static int host_txn_commit(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,uint32_t coord,int *hint){
 (void)h;(void)t;(void)coord;(void)hint;assert(waited_upto==proposals);phase_done=1;commits++;commit_parts_n=p->n;return EFS_OK;}
static int host_txn_commit_ex(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,uint32_t coord,
 int *hint,const uint8_t *d,uint32_t dn){(void)d;(void)dn;return host_txn_commit(h,t,p,coord,hint);}
static int host_aborted_busy(struct efs_raft_host *h,const struct efs_txid *t,uint32_t coord,int rc){(void)h;(void)t;(void)coord;return rc;}
static void set_inode_rc(struct efs_msg_inode_reply *out,int rc,int hint){(void)hint;final_rc=rc;out->status=rc?1:EFS_INODE_RPC_OK;}
static void stat_to_inode(const struct efs_meta_stat *st,struct efs_inode *ino){(void)st;(void)ino;}
uint32_t efs_kv_dentry_shard(efs_ino_t parent,const char *name,uint8_t layout){(void)name;(void)layout;return efs_kv_inode_shard(parent);}
uint8_t efs_kv_dir_lane(const char *name){(void)name;return 5;}
uint32_t efs_kv_lane_shard(efs_ino_t ino,uint8_t lane){return 100u+lane+(uint32_t)(ino&0xFu);}
int efs_kv_key_dentry(uint32_t shard,efs_ino_t parent,const char *name,uint8_t *out,uint32_t *len){(void)parent;(void)name;out[0]=6;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_txn_read(struct efs_kv *kv,const uint8_t *key,uint32_t klen,efs_txn_coord_fn coord,void *ctx,uint8_t *val,uint32_t *vlen){
 (void)kv;(void)key;(void)klen;(void)coord;(void)ctx;if(!XIST)return EFS_ERR_NOT_FOUND;memset(val,0,EFS_META_DENT_BYTES);*vlen=EFS_META_DENT_BYTES;return EFS_OK;}
int efs_meta_capture_dentry_drop(struct efs_kv *kv,const struct efs_meta_row *parent_row,efs_ino_t parent,const char *name,
 const struct efs_meta_dentry *expected,struct efs_meta_dentry_drop *out){
 (void)kv;(void)parent_row;(void)name;(void)expected;memset(out,0,sizeof(*out));
 out->del_loc=1;out->psh=efs_kv_inode_shard(parent);out->kl=4;out->k_loc[0]=6;out->k_loc[1]=(uint8_t)out->psh;out->loc_len=EFS_META_DENT_BYTES;return EFS_OK;}
int efs_meta_pack_dentry(const struct efs_meta_dentry *d,uint8_t *out,uint32_t cap){(void)d;(void)cap;out[0]=0;return EFS_OK;}
int efs_kv_key_inode(uint32_t shard,efs_ino_t ino,uint8_t *out,uint32_t *len){(void)ino;out[0]=1;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_dseq(uint32_t shard,efs_ino_t dir,uint8_t lane,uint8_t *out,uint32_t *len){(void)dir;(void)lane;out[0]=2;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_pver(uint32_t shard,efs_ino_t ino,uint8_t *out,uint32_t *len){(void)ino;out[0]=8;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_reap(uint32_t shard,efs_ino_t ino,uint8_t *out,uint32_t *len){(void)ino;out[0]=3;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_lane(uint32_t shard,efs_ino_t ino,uint64_t gen,uint8_t lane,uint8_t *out,uint32_t *len){
 (void)ino;(void)gen;(void)lane;out[0]=4;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
int efs_kv_key_dir_lane(uint32_t shard,efs_ino_t ino,uint64_t gen,uint8_t lane,uint8_t *out,uint32_t *len){return efs_kv_key_lane(shard,ino,gen,lane,out,len);}
int efs_kv_key_opid(uint32_t shard,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,uint8_t *out,uint32_t *len){
 (void)uuid;(void)epoch;out[0]=5;out[1]=(uint8_t)shard;*len=4;return EFS_OK;}
/* a version per key (class and shard), so a PREPARE with another key's version shows in the trace */
int efs_txn_ver_get(struct efs_kv *kv,const uint8_t *key,uint32_t klen,uint64_t *ver){(void)kv;(void)klen;*ver=0x100u*key[0]+key[1]+1;return EFS_OK;}
int efs_txn_dseq_observe(struct efs_kv *kv,const uint8_t *key,uint32_t klen,uint64_t *ver){(void)kv;(void)klen;*ver=0x100u*key[0]+key[1]+1;return EFS_OK;}
int efs_meta_apply_readdir(struct efs_kv *kv,efs_ino_t dir,struct efs_meta_dir_cursor *cur,struct efs_meta_dir_ent *out,
 uint32_t max,uint32_t *n){(void)kv;(void)dir;(void)cur;(void)out;(void)max;*n=0;return EFS_OK;}
void efs_meta_pack_reap(uint8_t *p,uint64_t generation,uint64_t active_lanes){(void)generation;(void)active_lanes;p[0]=0;}
int efs_lease_any(struct efs_kv *kv,efs_ino_t ino,uint64_t gen){(void)kv;(void)ino;(void)gen;return 0;}
int efs_meta_apply_getattr(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn coord,void *ctx,struct efs_meta_stat *out){
 (void)kv;(void)ino;(void)coord;(void)ctx;memset(out,0,sizeof(*out));return EFS_OK;}
uint32_t efs_txn_coordinator(const struct efs_txid *t,const struct efs_txn_parts *p){(void)t;return p->shard[0];}
int efs_opid_req_valid(const struct efs_opid_req *q){return q && q->id.seq;}
int efs_expiry_get(struct efs_kv *kv,uint64_t ino,uint64_t gen,struct efs_expiry_record *r){
 (void)kv;(void)ino;(void)gen;memset(r,0,sizeof(*r));return EFS_OK;}
int efs_expiry_plan(struct efs_kv *kv,uint64_t ino,uint64_t gen,uint64_t e,const struct efs_expiry_record *r,struct efs_expiry_change *c){
 (void)kv;(void)ino;(void)gen;(void)e;(void)r;(void)c;abort();}
int efs_txn_encode_excl_value(uint8_t *out,uint32_t cap,uint32_t *len,const uint8_t *e,uint32_t el,int op,const uint8_t *nv,uint32_t nl){
 (void)cap;(void)e;(void)el;(void)op;(void)nv;(void)nl;out[0]=0;*len=9;return EFS_OK;}
void efs_txn_encode_ino_delta(uint8_t out[EFS_TXN_REDUCE_INO_WIRE],const struct efs_txn_ino_delta *d){(void)d;out[0]=0;}
void efs_txn_encode_add(uint8_t out[EFS_TXN_REDUCE_ADD_WIRE],uint64_t add){(void)add;out[0]=0;}
void efs_txn_encode_opid(uint8_t out[EFS_TXN_REDUCE_OPID_WIRE],const struct efs_opid_req *q,const struct efs_opid_reply *r){(void)q;(void)r;out[0]=0;}
void efs_txn_encode_reduce(uint8_t out[EFS_TXN_REDUCE_WIRE],const struct efs_txn_reduce *red){(void)red;out[0]=0;}
'''

MAIN = r'''
static void reset(void){
 pack_fail_at=pack_failed=0;
 proposals=blocking=batch_waits=waited_upto=commits=drops=drop_parts_n=chain_reads=still_local_calls=0;
 fail_propose_at=phase_done=commit_parts_n=pin_a=pin_b=lease_checked=packs=oversize_at=last_seq=alone=0;
 preps=fwds=refuse_fwd=0;memset(gseq,0,sizeof(gseq));
 verdict=EFS_OK;refuse_wait_at=0;trace[0]=0;final_rc=-999;memset(reads,0,sizeof(reads));g_disk.depth=0;g_victim_moved=0;
 for(int g=0;g<3;g++){g_h.r[g].role=EFS_RAFT_LEADER;g_h.r[g].voters=7;}
}
static uint32_t VSH=8;
static void setup(int cross,int is_dir,int xist,int hashed_v,int depth,unsigned vlanes,int hashed_p){
 OP=(7ull<<EFS_KV_SHARD_BITS)|3u;NP=cross?((8ull<<EFS_KV_SHARD_BITS)|4u):OP;
 S_INO=(9ull<<EFS_KV_SHARD_BITS)|6u;V_INO=(10ull<<EFS_KV_SHARD_BITS)|VSH;
 IS_DIR=is_dir;XIST=xist;HASHED_V=hashed_v;HASHED_P=hashed_p;DEPTH=depth;VLANES=vlanes;
}
static void run(const char *label){
 struct efs_opid_req q;struct efs_msg_inode_reply out;struct efs_victim v;
 memset(&q,0,sizeof(q));q.id.seq=11;memset(&v,0,sizeof(v));
 if(XIST){v.ino=V_INO;v.generation=1;v.nlink=IS_DIR?2:1;}
 rename_fn(OP,"a",NP,"b",&q,&v,&out);
 printf("%s: rc=%d preps=%u blocking=%u batch_waits=%u alone=%u pins=%u+%u reads_g0=%u reads_g2=%u chain_reads=%u commits=%u drops=%u\n",
        label,final_rc,preps,blocking,batch_waits,alone,pin_a,pin_b,reads[0],reads[2],chain_reads,commits,drops);
}
static int suite(void){
 struct {const char *label;int cross,is_dir,xist,hashed_v,depth;unsigned vlanes,preps,over;int follower;uint32_t vsh;int hashed_p;} cs[]={
  {"A-same-dir-file",0,0,0,0,0,0,6,0,0},
  {"B-cross-dir-file",1,0,0,0,0,0,8,0,0},
  {"D-cross-dir-over-file",1,0,1,0,0,0,9,0,0},
  {"D-oversize",1,0,1,0,0,0,9,3,0},
  {"D-follower",1,0,1,0,0,0,9,0,1},
  {"D-reap-aliased",1,0,1,0,0,0,9,0,0,2}, /* victim on shard 2: its reap anchor (2) is the victim's own shard */
  {"E-cross-dir-directory-depth3",1,1,0,0,3,0,13,0,0},
  {"F-over-empty-local-dir",1,1,1,0,3,0,15,0,0}, /* the victim row's DEL by its bytes and its dseq GUARD */
  {"G-over-hashed-dir-40-lanes",1,1,1,1,3,40,54,0,0},
  {"H-cross-hashed-parents-file",1,0,0,0,0,0,10,0,0,0,1}, /* both parents HASHED: the lane stamps of both run */
 };
 int bad=0,trace_only=getenv("TRACE_ONLY")!=0;
 for(unsigned i=0;i<sizeof(cs)/sizeof(cs[0]);i++){
  VSH=cs[i].vsh?cs[i].vsh:8u;
  reset();setup(cs[i].cross,cs[i].is_dir,cs[i].xist,cs[i].hashed_v,cs[i].depth,cs[i].vlanes,cs[i].hashed_p);
  oversize_at=cs[i].over;if(cs[i].follower)g_h.r[2].role=EFS_RAFT_FOLLOWER;
  run(cs[i].label);unsigned np_all=commit_parts_n,p=preps;
  printf("TRACE %d %s %s\n",VARIANT,cs[i].label,trace);
  if(trace_only)continue; /* generating the expected table from a serial source */
  CHECK("ok",final_rc==EFS_OK && commits==1 && !drops);CHECK("count",p==cs[i].preps);
  CHECK("still-local",still_local_calls==(cs[i].cross?2u:1u));
  if(cs[i].xist && !cs[i].is_dir)assert(pin_a==1 && pin_b==1 && lease_checked);
  if(cs[i].over && !blocking)assert(last_seq>=cs[i].over && alone>=1); /* the oversize command went out alone, in order */
  unsigned most=(p+31u)/32u;
  if(blocking){printf("P1 FAIL %s: %u PREPAREs proposed and waited one at a time\n",cs[i].label,blocking);bad=1;}
  if(!batch_waits || batch_waits>most){printf("P1 FAIL %s: %u batch waits for %u PREPAREs, want 1 to %u\n",cs[i].label,batch_waits,p,most);bad=1;}
  if(reads[0]>1 || reads[2]>1){printf("R1 FAIL %s: quorum reads per group g0=%u g2=%u, want at most 1 each\n",cs[i].label,reads[0],reads[2]);bad=1;}
  /* P3: a refused PREPARE, then a proposal that fails in a flush */
  reset();setup(cs[i].cross,cs[i].is_dir,cs[i].xist,cs[i].hashed_v,cs[i].depth,cs[i].vlanes,cs[i].hashed_p);verdict=EFS_ERR_BUSY;run("refused");
  CHECK("refused-rc",final_rc==EFS_ERR_BUSY);CHECK("refused-no-decide",!commits);CHECK("refused-dropped",drops==1);CHECK("refused-all-parts",drop_parts_n==np_all);
  /* K121: the next attempt reads again (nothing carried from the refused one) */
  CHECK("k121-reread",reads[0]==1 && reads[2]==1);
  reset();setup(cs[i].cross,cs[i].is_dir,cs[i].xist,cs[i].hashed_v,cs[i].depth,cs[i].vlanes,cs[i].hashed_p);fail_propose_at=2;run("flush-fails");
  CHECK("flush-rc",final_rc!=EFS_OK);CHECK("flush-no-decide",!commits);CHECK("flush-dropped",drops==1);CHECK("flush-all-parts",drop_parts_n==np_all);
  /* a PREPARE that fails to encode (the third): the helper returns the error, waits on nothing, every part is dropped */
  reset();setup(cs[i].cross,cs[i].is_dir,cs[i].xist,cs[i].hashed_v,cs[i].depth,cs[i].vlanes,cs[i].hashed_p);pack_fail_at=3;run("pack-fails");
  CHECK("pack-rc",final_rc==EFS_ERR_INVAL);CHECK("pack-no-decide",!commits);CHECK("pack-dropped",drops==1);CHECK("pack-all-parts",drop_parts_n==np_all);
  if(cs[i].vlanes>32){
   /* only the first round's wait refuses: the helper returns BUSY, every part is dropped, no DECIDE */
   reset();setup(cs[i].cross,cs[i].is_dir,cs[i].xist,cs[i].hashed_v,cs[i].depth,cs[i].vlanes,cs[i].hashed_p);refuse_wait_at=1;run("first-round-refused");
   CHECK("round1-rc",final_rc==EFS_ERR_BUSY);CHECK("round1-one-wait",batch_waits==1);CHECK("round1-no-decide",!commits);
   CHECK("round1-dropped",drops==1);CHECK("round1-all-parts",drop_parts_n==np_all);
  }
 }
 /* A co-located file under a LOCAL parent can share a single log
  * entry for all six preparations. Keep the original trace cases too. */
 if(!VARIANT && !trace_only)for(int fault=0;fault<3;fault++){
  reset();setup(0,0,0,0,0,0,0);S_INO=(9ull<<EFS_KV_SHARD_BITS)|3u;
  if(fault==1)fail_propose_at=1;
  if(fault==2)verdict=EFS_ERR_BUSY;
  run("same-shard-local");
  CHECK("local-single-entry",proposals==1 && preps==6 && !blocking && !fwds);
  CHECK("local-ordered",last_seq==6 && !g_disk.depth);
  CHECK("local-wait",batch_waits==(fault!=1));
  if(!fault)CHECK("local-decide",final_rc==EFS_OK && commits==1 && commit_parts_n==1 && !drops);
  else{
   CHECK("local-drop",final_rc!=EFS_OK && !commits && drops==1 && drop_parts_n==1);
   if(fault==2)CHECK("local-busy",final_rc==EFS_ERR_BUSY);
  }
 }
 /* K290: forwarded proposals per rename. B is 8 PREPAREs (3 in group 0, 5 in group 2), H is 10 (4 in group 0). */
 struct {const char *label;int hashed_p;unsigned elsewhere,preps,fwds;} fw[]={
  {"H-group0-led-elsewhere",1,1u,10,1},
  {"B-group2-led-elsewhere",0,4u,8,1},
  {"B-neither-group-led",0,5u,8,2},
 };
 for(unsigned i=0;i<sizeof(fw)/sizeof(fw[0]) && !trace_only;i++){
  for(int refuse=0;refuse<2;refuse++){
   VSH=8;reset();setup(1,0,0,0,0,0,fw[i].hashed_p);refuse_fwd=refuse;
   for(unsigned g=0;g<3;g+=2)if(fw[i].elsewhere>>g&1)g_h.r[g].role=EFS_RAFT_FOLLOWER;
   run(fw[i].label);
   if(refuse){CHECK("fwd-refused-rc",final_rc==EFS_ERR_BUSY);CHECK("fwd-refused-no-decide",!commits);CHECK("fwd-refused-dropped",drops==1);continue;}
   CHECK("fwd-ok",final_rc==EFS_OK && commits==1 && !drops && preps==fw[i].preps);
   if(fwds!=fw[i].fwds){printf("K290 FAIL %s: %u forwarded proposals, want %u\n",fw[i].label,fwds,fw[i].fwds);bad=1;}
  }
 }
 if(bad)return 1;
 puts("rename: PREPAREs batched (rounds of 32), one quorum read per group, K165 pin first, refusal drops every part PASS");
 return 0;
}
/* a failed assert ends the child with 128+SIGABRT without a core dump (dumping a core took ~60 ms per mutant) */
static void on_abort(int sig){_exit(128+sig);}
int main(void){
 for(VARIANT=0;VARIANT<(int)(sizeof(variants)/sizeof(variants[0]));VARIANT++){
  int st=0;pid_t pid;
  fflush(stdout);
  /* line-buffered: a child that aborts leaves no half line for the status line to join */
  if(!(pid=fork())){setvbuf(stdout,NULL,_IOLBF,0);signal(SIGABRT,on_abort);rename_fn=variants[VARIANT];int rc=suite();fflush(stdout);_exit(rc);}
  if(pid<0 || waitpid(pid,&st,0)!=pid)return 2;
  printf("\nVARIANT %d %d\n",VARIANT,WIFEXITED(st)?WEXITSTATUS(st):-WTERMSIG(st));
 }
 return 0;
}
'''


# The PREPAREs per case in proposal order, "group:kind:op:key class:key shard", and ":v<version>" (low 16 bits of the
# expected version) on a GUARD or an EXCL (op 255: a REDUCE payload; key classes as the key stubs write them: 1 inode,
# 2 dseq, 3 reap, 4 lane, 5 opid, 6 dentry, 7 chain guard, 8 pver). Produced by this harness with TRACE_ONLY=1 on
# devel f6dff3c19's serial source, before the helper (`git show f6dff3c19:src/server/raft_host.c > f.c`, then
# EFS_RAFT_HOST_SOURCE=f.c; the TRACE lines of variant 0); regenerated the same way in piece 2c with the versions and
# case H. The comparison is strict about the order across groups too, although only the order within one group
# matters for correctness. K681: a directory victim's DEL (cases F, G) compares the row's bytes (kind 7), not its
# version.
EXPECTED = {
    'A-same-dir-file': (
        '0:7:255:6:3', '0:7:255:6:3', '0:5:255:2:3', '0:6:255:5:3', '0:4:255:1:3', '2:4:255:1:6',),
    'B-cross-dir-file': (
        '0:7:255:6:3', '0:5:255:2:3', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4',
        '2:4:255:1:6',),
    'D-cross-dir-over-file': (
        '0:7:255:6:3', '0:5:255:2:3', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4',
        '2:4:255:1:6', '2:1:0:3:2:v771',),
    'D-oversize': (
        '0:7:255:6:3', '0:5:255:2:3', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4',
        '2:4:255:1:6', '2:1:0:3:2:v771',),
    'D-follower': (
        '0:7:255:6:3', '0:5:255:2:3', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4',
        '2:4:255:1:6', '2:1:0:3:2:v771',),
    'D-reap-aliased': (
        '0:7:255:6:3', '0:5:255:2:3', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4',
        '2:4:255:1:6', '2:1:0:3:2:v771',),
    'E-cross-dir-directory-depth3': (
        '0:7:255:6:3', '0:5:255:2:3', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4',
        '2:4:255:1:6', '2:1:0:8:6:v2055', '0:3:0:7:11:v1803', '2:3:0:7:12:v1804', '0:3:0:7:13:v1805',
        '2:3:0:7:14:v1806',),
    'F-over-empty-local-dir': (
        '0:7:255:6:3', '0:5:255:2:3', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4',
        '2:4:255:1:6', '2:1:0:8:6:v2055', '2:7:255:1:8', '2:3:0:2:8:v521', '0:3:0:7:11:v1803', '2:3:0:7:12:v1804',
        '0:3:0:7:13:v1805', '2:3:0:7:14:v1806',),
    'G-over-hashed-dir-40-lanes': (
        '0:7:255:6:3', '0:5:255:2:3', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:6:255:5:4', '2:4:255:1:4',
        '2:4:255:1:6', '2:1:0:8:6:v2055', '2:7:255:1:8', '0:3:0:7:11:v1803', '2:3:0:7:12:v1804',
        '0:3:0:7:13:v1805', '2:3:0:7:14:v1806', '2:3:0:2:108:v621', '0:3:0:2:109:v622', '2:3:0:2:110:v623',
        '0:3:0:2:111:v624', '2:3:0:2:112:v625', '0:3:0:2:113:v626', '2:3:0:2:114:v627', '0:3:0:2:115:v628',
        '2:3:0:2:116:v629', '0:3:0:2:117:v630', '2:3:0:2:118:v631', '0:3:0:2:119:v632', '2:3:0:2:120:v633',
        '0:3:0:2:121:v634', '2:3:0:2:122:v635', '0:3:0:2:123:v636', '2:3:0:2:124:v637', '0:3:0:2:125:v638',
        '2:3:0:2:126:v639', '0:3:0:2:127:v640', '2:3:0:2:128:v641', '0:3:0:2:129:v642', '2:3:0:2:130:v643',
        '0:3:0:2:131:v644', '2:3:0:2:132:v645', '0:3:0:2:133:v646', '2:3:0:2:134:v647', '0:3:0:2:135:v648',
        '2:3:0:2:136:v649', '0:3:0:2:137:v650', '2:3:0:2:138:v651', '0:3:0:2:139:v652', '2:3:0:2:140:v653',
        '0:3:0:2:141:v654', '2:3:0:2:142:v655', '0:3:0:2:143:v656', '2:3:0:2:144:v657', '0:3:0:2:145:v658',
        '2:3:0:2:146:v659', '0:3:0:2:147:v660',),
    'H-cross-hashed-parents-file': (
        '0:7:255:6:3', '0:5:255:2:3', '0:2:255:4:108', '0:4:255:1:3', '2:7:255:6:4', '2:5:255:2:4', '2:2:255:4:109',
        '2:6:255:5:4', '2:4:255:1:4', '2:4:255:1:6',),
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


def traces(out, k=0):
    """variant k's PREPARE lists by case"""
    w = out.splitlines()
    return {x[2]: tuple(x[3:]) for x in (l.split(' ') for l in w) if x[0] == 'TRACE' and x[1] == str(k)}


def segment(out, k):
    """what variant k's child printed (the children run one at a time; each is followed by its status line)"""
    parts = re.split(r'\n\nVARIANT \d+ -?\d+\n', '\n' + out)
    return parts[k]


def verdicts(out):
    """variant -> the exit status of its child (a negative number: the signal)"""
    return {int(x[1]): int(x[2]) for x in (l.split(' ') for l in out.splitlines()) if x[0] == 'VARIANT'}


def mutants(s):
    if 'struct host_rename_prep {' not in s:
        return  # devel (the red case): no helper, no mutants
    a = s.index('struct host_rename_prep {')
    b = s.index('\n}\n', s.index('void server_raft_host_rename_at(', a))
    u = s[a:b]

    def sub(pat, rep):
        m = re.sub(pat, rep, u, count=1, flags=re.S)
        return None if m == u else s[:a] + m + s[b:]

    # a step that failed to encode: the cohort is flushed and waited as if it had (a reference never filled)
    yield 'cohort-end-ignores-error', sub(r'rc = host_command_cohort_end\(&w\.cohort, rc, c->hint\);', 'rc = host_command_cohort_end(&w.cohort, EFS_OK, c->hint);')
    yield 'dest-put-alone', sub(r'(EFS_TXN_PUT, c->v_dent, EFS_META_DENT_BYTES,)\s*&w\.refs\[w\.np\+\+\]', r'\1 NULL')
    yield 'no-batch-wait', sub(r'rc = host_wait_refs\(h, w\.refs, w\.np, c->hint\);', 'rc = EFS_OK;')
    yield 'inode-group-read-again', sub(r'if \(rc == EFS_OK && !\(covered & \(1u << efs_raft_shard_group\(ish\)\)\)\)', 'if (rc == EFS_OK)')
    # K165: the victim pin proposed after the batch instead of before it
    pin = re.search(r'\n(\s*)rc = host_ug_pin_victim\(.*?\n', u, re.S)
    yield 'pin-after-batch', (s[:a] + u.replace(pin.group(0), '\n', 1).replace(
        'rc = host_rename_txn_prepare(&rp);', 'rc = host_rename_txn_prepare(&rp);' + pin.group(0).rstrip('\n'), 1) + s[b:]) if pin else None
    yield 'lease-before-pin', sub(r'(rc = host_ug_pin_victim\()', r'if (rc == EFS_OK && xist && !xdir && !xput) rc = host_victim_lease_moved(h, &nrow);\n            \1')
    yield 'still-local-before-wait', sub(r'rc = host_rename_txn_prepare\(&rp\);', 'rc = host_still_local(h, old_parent, prow.layout);\n        if (rc == EFS_OK) rc = host_rename_txn_prepare(&rp);')
    yield 'drop-first-part-only', sub(r'(rc = host_rename_txn_prepare\(&rp\);.*?)\(void\)host_drop_parts\(h, &t, &parts, &hint\);',
                                      r'\1{ struct efs_txn_parts few = parts; few.n = 1; (void)host_drop_parts(h, &t, &few, &hint); }')
    # a refused first round must end the attempt (N1)
    yield 'room-ignores-wait', sub(r'(rc = host_wait_refs\(c->h, w->refs, w->np, c->hint\);)', r'\1\n    rc = EFS_OK;')
    # the PREPAREs' content (N2)
    yield 'two-dseq-bump-dropped', sub(r'if \(rc == EFS_OK && c->two_dseq\)\n\s*rc = host_prep_dseq_bump\([^;]*;', ';')
    yield 'opid-dropped', sub(r'if \(rc == EFS_OK && host_has_opid\(c->q\)\)\n\s*rc = host_prep_opid\([^;]*;', ';')
    yield 'dseq-key-for-ddseq', sub(r'(c->two_dseq\)\n\s*rc = host_prep_dseq_bump\(h, c->dsh, t, parts,) c->k_ddseq, c->kdsq,', r'\1 c->k_dseq, c->kq,')
    yield 'guard-as-excl', sub(r'(host_prep_async\(h, c->gv\[i\]\.shard,) EFS_TXN_GUARD,', r'\1 EFS_TXN_EXCL,')
    # (2c) the victim directory's dseq GUARD with the pver's version: a rename over a directory that just became
    # non-empty would not see the change
    yield 'ndseq-guard-ever', sub(r'(c->k_ndseq, c->knd,) c->gver2,', r'\1 c->ever,')
    # (2c) the destination's lane stamp on the old parent's row
    t = u.replace('c->same ? c->prow : c->dprow', 'c->prow')
    yield 'dst-stamp-uses-prow', s[:a] + t + s[b:] if t != u else None
    yield 'no-drop-on-refusal', sub(r'if \(rc != EFS_OK\)\n\s*\(void\)host_drop_parts\(h, &t, &parts, &hint\);\n(\s*)else \{', r'if (rc != EFS_OK) ;\n\1else {')


# each mutant and the check that must kill it: a failed check's text (ASSERT lines, "P1/R1 FAIL" lines), or
# DIFFERS (the child passes every check, and its PREPARE lists differ from EXPECTED)
DIFFERS = 'PREPAREs differ'
KILLED_BY = [
    ('cohort-end-ignores-error', 'ASSERT pack-no-wait'),
    ('dest-put-alone', 'ASSERT seq==last_seq+1'),  # proposed outside the cohort, ahead of the entries it holds
    ('no-batch-wait', 'ASSERT proposals && waited_upto==proposals'),  # host_still_local before any wait
    ('inode-group-read-again', 'R1 FAIL'),
    ('pin-after-batch', 'ASSERT !proposals && !pin_a'),
    ('lease-before-pin', 'ASSERT pin_a==1 && pin_b==1 && !proposals'),
    ('still-local-before-wait', 'ASSERT proposals && waited_upto==proposals'),
    ('drop-first-part-only', 'ASSERT refused-all-parts'),
    ('room-ignores-wait', 'ASSERT round1-rc'),
    ('two-dseq-bump-dropped', 'ASSERT count'),
    ('opid-dropped', 'ASSERT count'),
    ('dseq-key-for-ddseq', DIFFERS),
    ('guard-as-excl', DIFFERS),
    ('ndseq-guard-ever', DIFFERS),
    ('dst-stamp-uses-prow', DIFFERS),
    ('no-drop-on-refusal', 'ASSERT refused-dropped'),
]
WANT = [n for n, _ in KILLED_BY]


def main():
    s = csrc.module('raft_host')
    ms = list(mutants(s))
    for name, text in ms:
        assert text is not None, ('mutant did not apply', name)
    # devel (the red case) has no helper: no mutants, so the run reaches the P1 lines
    assert [n for n, _ in ms] == (WANT if 'struct host_rename_prep {' in s else []), [n for n, _ in ms]
    with tempfile.TemporaryDirectory(prefix='efs-txn-prepare-batch-rename-') as d:
        r = compile_run(program(s, [s] + [t for _, t in ms]), d, 'variants')
        assert r.returncode == 0, ('rename batch', r.returncode, r.stdout[-3000:], r.stderr[-2000:])
        rc = verdicts(r.stdout)
        assert sorted(rc) == list(range(len(ms) + 1)), sorted(rc)
        sys.stdout.write(r.stdout.split('\n\nVARIANT 0 ', 1)[0] + '\n')
        assert rc[0] == 0, ('rename batch', rc[0], r.stdout[-3000:])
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
    print('txn prepare batch rename: PASS')


main()

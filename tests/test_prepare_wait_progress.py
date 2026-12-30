#!/usr/bin/env python3
"""Batch PREPARE/RESOLVE waits use the existing bounded own-entry policy.

Execute the production waiter/dispatch wrappers with controlled apply progress
and the real apply_wait.h policy. Slow progress must finish without abort/re-
proposal; stalled or over-cap progress and unknown/failed verdicts still refuse.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host','PREPARE_WAIT_SOURCE')
def fn(name):
    m=re.search(r'^static int '+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,name
    return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include "efs/protocol.h"
#include "apply_wait.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdint.h>
#include <stdio.h>
#define HOST_READ_TRIES 80
#define HOST_TICK_US 5000
#define HOST_APPLY_WAIT_CAP_US 2000000ull
struct efs_raft_host {uint64_t now, applied[3];int moving, verdict;unsigned own,reads,checks;};
struct host_idx_ref {uint8_t group;uint64_t idx,term;};
static int host_wait_applied_mode(struct efs_raft_host*h,uint8_t g,uint64_t idx,int *hint,int own)
{
 struct efs_apply_wait w;(void)hint;
 if(own)h->own++;else h->reads++;
 efs_apply_wait_start(&w,h->now,h->applied[g],HOST_READ_TRIES*HOST_TICK_US,
  own?HOST_APPLY_WAIT_CAP_US:HOST_READ_TRIES*HOST_TICK_US);
 while(h->applied[g]<idx){
  h->now+=100000;if(h->moving)h->applied[g]++;
  if(efs_apply_wait_expired(&w,h->now,h->applied[g]))return EFS_ERR_BUSY;
 }
 return EFS_OK;
}
static int host_apply_rc(struct efs_raft_host*h,uint8_t group,uint64_t idx,uint64_t term)
{assert(h->applied[group]>=idx && term==7);h->checks++;return h->verdict;}
'''+fn('host_wait_applied')+fn('host_wait_applied_own')+fn('host_wait_ref_groups')+'\n'+fn('host_wait_refs')+r'''
int main(void){
 (void)host_wait_applied_own; /* negative control may still call the read wrapper */
 struct host_idx_ref refs[3]={{0,3,7},{0,12,7},{2,6,7}};
 struct efs_raft_host h={.moving=1};int hint=-1;
 /* One wait per group, for the maximum index; all exact verdicts checked. */
 assert(!host_wait_refs(&h,refs,3,&hint));
 assert(h.own==2 && !h.reads && h.checks==3 && h.now==1800000);
 h=(struct efs_raft_host){.moving=1};
 assert(host_wait_applied(&h,0,12,&hint)==EFS_ERR_BUSY && h.now==400000);
 h=(struct efs_raft_host){0};
 assert(host_wait_refs(&h,refs,3,&hint)==EFS_ERR_BUSY && h.now==400000 && !h.checks);
 h=(struct efs_raft_host){.moving=1};refs[0].idx=30;
 assert(host_wait_refs(&h,refs,3,&hint)==EFS_ERR_BUSY && h.now==2000000 && !h.checks);
 refs[0].idx=3;
 int refusals[]={EFS_ERR_BUSY,EFS_ERR_NOT_PRIMARY,EFS_ERR_STALE,EFS_ERR_IO};
 for(unsigned i=0;i<sizeof(refusals)/sizeof(refusals[0]);i++){
  h=(struct efs_raft_host){.moving=1,.verdict=refusals[i]};
  assert(host_wait_refs(&h,refs,3,&hint)==refusals[i] && h.checks==3);
 }
 puts("PREPARE/RESOLVE: existing own-entry progress grant, fixed 2s cap, 400ms no-progress/read refusal, max-index waits and exact verdicts PASS");
}
'''
# K211: an append PREPARE answered OK that this member did not apply is EBUSY (the re-check of a release reads the
# local store). The two early OK returns, from the production waiter and propose wrapper.
counter=re.search(r'^static __thread unsigned host_ok_unapplied;$',s,re.M)
unapplied=r'''
#include "efs/protocol.h"
#include "apply_wait.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#define HOST_READ_TRIES 80
#define HOST_TICK_US 5000
#define HOST_APPLY_WAIT_CAP_US 2000000ull
#define HOST_PROGRESS_WAIT_CAP_US 30000000ull
static __thread int host_wait_progress_only;
#define EFS_TXN_PREPARE_MAX 256
#define EFS_TXN_EXCL_VALUE 1
struct host_view {int has,leader;uint64_t applied;};
struct efs_raft_host {int gv;uint64_t apply_progress,obs_wait_timeouts,obs_wait_timeouts_own,obs_wait_extends;void *telemetry;};
struct efs_txid {int x;};struct efs_txn_parts {int n;};struct host_idx_ref {uint8_t group;uint64_t idx,term;};
struct host_resize_ctx {struct efs_raft_host *host;int *hint;};
struct efs_meta_append_image {uint8_t key[11];uint32_t klen;};
static int serving,replica,leader_rc;static unsigned forwarded,proposed;
static void host_view_get(int *gv,uint8_t g,struct host_view *v){(void)gv;(void)g;*v=(struct host_view){.has=replica,.applied=9};}
static uint64_t now_us_(void){return 0;}
static int host_group_retired(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return 0;}
static int host_hint_leader(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return 0;}
static void host_deadline_us(struct timespec*e,long us){(void)e;(void)us;}
static void group_view_wait_lock(int*g){(void)g;}static void group_view_wait_unlock(int*g){(void)g;}
static void host_waiter_sleep(int*g,uint8_t group,int a,uint64_t idx,int b,struct timespec*e,int c,int d,int f,void*p)
{(void)g;(void)group;(void)a;(void)idx;(void)b;(void)e;(void)c;(void)d;(void)f;(void)p;assert(0);}
static void efs_telemetry_printf(void*t,const char*f,...){(void)t;(void)f;}
static int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return serving;}
static int host_forward_refused(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;return 0;}
static int host_remote_cmd(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,struct efs_msg_raft_mkfs_reply*rep,int to)
{(void)h;(void)g;(void)c;(void)n;(void)to;forwarded++;rep->index=5;return leader_rc;}
static int host_propose_hinted(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,uint64_t*idx,uint64_t*term,int*hint,int local)
{(void)h;(void)g;(void)c;(void)n;(void)hint;(void)local;proposed++;*idx=5;*term=1;return EFS_OK;}
static int host_wait_verdict(struct efs_raft_host*,uint8_t,uint64_t,uint64_t,int*);
static uint8_t efs_raft_shard_group(uint32_t s){(void)s;return 0;}
static int host_append_image_payload(const struct efs_meta_append_image*im,int once,uint8_t*p,size_t cap,uint32_t*n,int*kind)
{(void)im;(void)once;(void)p;(void)cap;(void)kind;*n=0;return EFS_OK;}
static int host_prep_raw_pack(uint8_t*cmd,uint32_t*n,int kind,const struct efs_txid*t,const struct efs_txn_parts*p,const uint8_t*key,uint32_t klen,const uint8_t*pay,uint32_t plen)
{(void)kind;(void)t;(void)p;(void)key;(void)klen;(void)pay;(void)plen;cmd[0]=0;*n=1;return EFS_OK;}
static int host_command_cohort_add(struct efs_raft_host*h,struct host_idx_ref*r,const uint8_t*c,uint32_t n,int*hint)
{(void)h;(void)r;(void)c;(void)n;(void)hint;assert(0);return 0;}
'''+(counter.group(0) if counter else '')+'\n'+fn('host_wait_applied_mode')+fn('host_wait_applied_own')+r'''
static int host_wait_verdict(struct efs_raft_host*h,uint8_t g,uint64_t idx,uint64_t term,int*hint)
{(void)term;return host_wait_applied_own(h,g,idx,hint);}
'''+fn('host_propose_wait_idx_impl')+fn('host_propose_wait_idx')+fn('host_propose_wait')+fn('host_prep_raw')+fn('host_append_prepare_ref')+fn('host_append_prepare_here')+fn('host_append_prepare')+r'''
int main(void){
 struct efs_raft_host h={0};int hint=-1;struct host_resize_ctx ctx={&h,&hint};
 struct efs_txid t={0};struct efs_txn_parts parts={0};struct efs_meta_append_image im={.klen=11};
#define PREPARE() host_append_prepare(&ctx,&t,&parts,&im)
 serving=1;replica=1;assert(PREPARE()==EFS_OK && proposed==1 && !forwarded); /* applied here */
 serving=0;leader_rc=EFS_OK;
 assert(host_propose_wait(&h,0,(const uint8_t*)"x",1,&hint)==EFS_OK); /* the early return itself stands */
 assert(PREPARE()==EFS_ERR_BUSY && forwarded==2); /* not serving: forwarded, no local apply wait */
 leader_rc=EFS_ERR_STALE;assert(PREPARE()==EFS_ERR_STALE); /* the leader's refusal passes through */
 serving=1;replica=0;
 assert(host_wait_applied_own(&h,0,50,&hint)==EFS_OK); /* the early return itself stands */
 assert(PREPARE()==EFS_ERR_BUSY); /* the published view holds no replica */
 replica=1;assert(PREPARE()==EFS_OK); /* nothing sticks to the thread */
 puts("K211: an append PREPARE answered OK without this member's apply is EBUSY, both early returns PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-prepare-wait-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(shlex.split(os.getenv('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/server'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)
    p=Path(d)/'unapplied.c';p.write_text(unapplied)
    subprocess.run(shlex.split(os.getenv('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-I'+str(root/'include'),'-I'+str(root/'src/server'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)

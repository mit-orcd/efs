#!/usr/bin/env python3
"""Actual REPORT first-touch helper: bounded workers, dedup, refusal and joins."""
from pathlib import Path
import subprocess,tempfile,os,shlex
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('raft_host','EFS_REPORT_SESSION_SOURCE');a=s.index('struct host_report_session_work {');b=s.index('/* I16 leader-side probe:',a)
source=r'''
#include <pthread.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdint.h>
#include <assert.h>
#include <unistd.h>
#include <errno.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#define EFS_SESSION_BITS 64
#define EFS_META_LANES 8
#define EFS_OK 0
#define EFS_ERR_BUSY -13
#define EFS_ERR_NOT_FOUND -4
#define EFS_ERR_INVAL -1
#define EFS_ERR_NOMEM -2
#define EFS_ERR_STALE -7
#define EFS_ERR_FENCED -27
#define EFS_ERR_UNREGISTERED -28
struct efs_opid {uint8_t client_uuid[16];uint32_t session_epoch;uint64_t seq;};
struct efs_opid_req {struct efs_opid id;uint64_t ack;};
struct efs_chunk_rec {uint64_t ino;uint32_t chunk_index;};
struct efs_raft_host {void *kv;};
static unsigned calls[64],active,max_active,create_calls,fail_after=99;
static int existing,refusal,fail_shard=-1,owner_refusal;
static unsigned owner_calls;
static unsigned expected_parallel=1,gate_open;
static uint32_t efs_kv_inode_shard(uint64_t ino) {return ino==999?64:1;}
static uint32_t efs_kv_lane_shard(uint64_t ino,uint32_t lane) {(void)ino;return 2+lane;}
static int efs_session_accept(void *kv,uint32_t shard,const uint8_t *uuid,uint32_t epoch) {
 (void)kv;(void)shard;assert(uuid[0]==17&&epoch==2);return refusal ? refusal : existing ? EFS_OK : EFS_ERR_UNREGISTERED;
}
static __thread int host_request_cut; /* raft_host.c's per-request, per-thread flag (K589) */
static pthread_t handler_thread;static int cut_workers;
static int mock_admit(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,int *hint) {
 (void)h;assert(q->id.client_uuid[0]==17 && q->id.session_epoch==2 && q->id.seq==1 && !q->ack);
 __atomic_add_fetch(&calls[shard],1,__ATOMIC_RELAXED);
 unsigned n=__atomic_add_fetch(&active,1,__ATOMIC_RELAXED),old;
 do {old=__atomic_load_n(&max_active,__ATOMIC_RELAXED);if(old>=n)break;} while(!__atomic_compare_exchange_n(&max_active,&old,n,0,__ATOMIC_RELAXED,__ATOMIC_RELAXED));
 if(n>=expected_parallel)__atomic_store_n(&gate_open,1,__ATOMIC_RELEASE);
 for(unsigned retry=0;!__atomic_load_n(&gate_open,__ATOMIC_ACQUIRE)&&retry<10000;retry++)usleep(100);
 assert(__atomic_load_n(&gate_open,__ATOMIC_ACQUIRE));
 usleep(1000);__atomic_sub_fetch(&active,1,__ATOMIC_RELAXED);
 if(cut_workers && !pthread_equal(pthread_self(),handler_thread)){host_request_cut=1;return -1;} /* a stop cut its forward */
 *hint=3;return (int)shard==fail_shard ? EFS_ERR_STALE : EFS_OK;
}
static int host_namespace_session_prepare_owner(struct efs_raft_host *h,const struct efs_opid_req *q,int *hint) {
 (void)h;assert(q->id.client_uuid[0]==17 && q->id.session_epoch==2 && q->id.seq==1 && !q->ack);
 __atomic_add_fetch(&owner_calls,1,__ATOMIC_RELAXED);*hint=2;return owner_refusal;
}
static int __attribute__((unused)) host_namespace_session_admit(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,int *hint) {
 int rc=host_namespace_session_prepare_owner(h,q,hint);return rc?rc:mock_admit(h,shard,q,hint);
}
static int __attribute__((unused)) host_namespace_session_admit_with_owner(struct efs_raft_host *h,uint32_t shard,const struct efs_opid_req *q,int prepared,int *hint) {
 assert(prepared && owner_calls==1 && !owner_refusal);return mock_admit(h,shard,q,hint);
}
static int tracked_create(pthread_t *thread,const pthread_attr_t *attr,void *(*fn)(void *),void *arg) {
 if(create_calls++>=fail_after)return EAGAIN;
 return pthread_create(thread,attr,fn,arg);
}
#define pthread_create tracked_create
static int no_memory;
static void *tracked_malloc(size_t n) {return no_memory ? NULL : malloc(n);}
#define malloc tracked_malloc
''' + s[a:b] + r'''
#undef pthread_create
#undef malloc
static void reset(void) {no_memory=0;memset(calls,0,sizeof(calls));active=max_active=create_calls=owner_calls=0;existing=refusal=owner_refusal=0;fail_shard=-1;cut_workers=0;host_request_cut=0;fail_after=99;gate_open=0;expected_parallel=1;}
int main(void) {
 struct efs_raft_host h={0};struct efs_opid session={.client_uuid={17},.session_epoch=2};int hint=-1;
 struct efs_chunk_rec recs[16];for(unsigned i=0;i<16;i++)recs[i]=(struct efs_chunk_rec){1,i};
 for(unsigned allowed=1;allowed<=3;allowed++) {
  reset();fail_after=allowed;expected_parallel=allowed+1;assert(!host_report_session_admit(&h,recs,16,&session,&hint));
  assert(!active && max_active==allowed+1 && owner_calls==1);
  for(unsigned shard=1;shard<10;shard++)assert(calls[shard]==1);
 }
 reset();fail_after=0;
 assert(host_report_session_admit(&h,recs,16,&session,&hint)==EFS_ERR_BUSY);
 assert(!active && !max_active && !owner_calls);for(unsigned shard=1;shard<10;shard++)assert(!calls[shard]);
 reset();assert(!pthread_mutex_lock(&host_report_session_parallel));
 assert(host_report_session_admit(&h,recs,16,&session,&hint)==EFS_ERR_BUSY);
 assert(!pthread_mutex_unlock(&host_report_session_parallel));assert(!max_active && !create_calls && !active && !owner_calls);
 for(unsigned shard=1;shard<10;shard++)assert(!calls[shard]);
 /* Once credits are free, the exact same batch admits every participant. */
 assert(!host_report_session_admit(&h,recs,16,&session,&hint));
 for(unsigned shard=1;shard<10;shard++)assert(calls[shard]==1);
 reset();owner_refusal=EFS_ERR_STALE;hint=-1;
 assert(host_report_session_admit(&h,recs,16,&session,&hint)==EFS_ERR_STALE);
 assert(owner_calls==1 && hint==2 && !active && !max_active);
 for(unsigned shard=0;shard<64;shard++)assert(!calls[shard]);
 reset();existing=1;assert(!host_report_session_admit(&h,recs,16,&session,&hint));assert(!active && !create_calls && !owner_calls);
 reset();refusal=EFS_ERR_FENCED;assert(host_report_session_admit(&h,recs,16,&session,&hint)==EFS_ERR_FENCED);assert(!active && !create_calls && !owner_calls);
 /* K5: only UNREGISTERED shards are admitted; BUSY is not an admission cue. */
 reset();refusal=EFS_ERR_BUSY;assert(host_report_session_admit(&h,recs,16,&session,&hint)==EFS_ERR_BUSY);assert(!active && !create_calls && !owner_calls);
 reset();fail_shard=1;hint=-1;assert(host_report_session_admit(&h,recs,16,&session,&hint)==EFS_ERR_STALE);
 assert(hint==3 && !active && max_active<=4);for(unsigned i=0;i<64;i++)assert(calls[i]<=1);
 /* K589: a stop cuts the forward of a worker's admission: the handler's thread has to learn it. */
 reset();handler_thread=pthread_self();cut_workers=1;expected_parallel=4;
 assert(host_report_session_admit(&h,recs,16,&session,&hint)==-1 && !active);
 assert(host_request_cut);
 reset();assert(!host_report_session_admit(&h,recs,16,&session,&hint) && !host_request_cut);
 /* K182: the shard list is heap memory; without it nothing is admitted. */
 reset();no_memory=1;assert(host_report_session_admit(&h,recs,16,&session,&hint)==EFS_ERR_NOMEM);
 assert(!active && !create_calls && !owner_calls);for(unsigned shard=0;shard<64;shard++)assert(!calls[shard]);
 reset();no_memory=1;existing=1;assert(!host_report_session_admit(&h,recs,16,&session,&hint)); /* none needed */
 reset();recs[0].ino=999;assert(host_report_session_admit(&h,recs,16,&session,&hint)==EFS_ERR_INVAL);assert(!active && !create_calls && !owner_calls);
 puts("REPORT sessions: one fresh owner proof, exact dedup, bounded four-way admission, retryable contention/create-failure backpressure, fencing and joined error ownership PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-report-session-') as td:
 p=Path(td)/'test.c';p.write_text(source);binary=p.with_suffix('')
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=c99','-D_GNU_SOURCE','-Wall','-Wextra','-Werror',str(p),'-pthread','-o',str(binary)],check=True)
 subprocess.run([str(binary)],check=True,timeout=30)

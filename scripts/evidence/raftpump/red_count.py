#!/usr/bin/env python3
"""Raft pump: one inbox pass with appended entries for both groups needs one
log fdatasync, not one per contiguous group run (raftpump, Dec 4).

Real code: drain_inbox, host_inbox_batch_handoff, host_receive_persist and
host_publish_hosted_and_wake sliced from raft_host.c; the real Raft core
(raft.c) and the real disk log (raft_disk.c, raft_log.c), one raft.log for
both groups. fdatasync is wrapped by the linker and counted. Only the inbox
(prebuilt frames), the views and the read-vote service are stubbed.
Every successful AppendEntries reply and every apply must be covered by a
completed fdatasync; that check holds on devel and must hold after the fix.
Red on devel: two groups in one pass take 2 syncs (target 1), an interleaved
inbox takes 4 (target 1). Evidence only since the piece was dropped (Dec 4):
not wired, no budget row. Run: python3 scripts/evidence/raftpump/red_count.py
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
if not sys.platform.startswith('linux'):
    print('raftpump one sync: Linux linker-wrap gate NOTRUN on this platform'); raise SystemExit(0)
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import csrc  # noqa: E402
s = csrc.module('raft_host')


def fn(signature):
    a = s.index(signature)
    return s[a:s.index('\n}', a) + 2]


sliced = '\n'.join(fn(x) for x in (
    'static void host_publish_hosted_and_wake(',
    'static int host_receive_persist(',
    'static void host_inbox_batch_handoff(',
    'static void drain_inbox('))

code = r'''
#include "efs/raft.h"
#include "efs/raft_disk.h"
#include "efs/batch_obs.h"
#include "efs/wire.h"
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"
#define EFS_FAULTS 0
#define HOST_NGROUPS 2
#define HOST_INBOX_MAX 256
static int syncs, replies, applies, failures;
static int syncs_at_first_reply[2];
int __real_fdatasync(int fd);
int __wrap_fdatasync(int fd){syncs++;return __real_fdatasync(fd);}
struct host_inbox_item {uint8_t *buf;uint32_t len;uint64_t queued_us;int read_noted;};
struct group_views {int unused;};
struct efs_raft_host {struct group_views gv;pthread_mutex_t mu;struct {int hosted;struct efs_raft *r;uint8_t group;} g[2];struct efs_raft_disk *disk;};
static void host_publish_view(struct group_views*gv,int i,struct efs_raft*r){(void)gv;(void)i;(void)r;}
static void host_waiters_wake(struct group_views*gv){(void)gv;}
static void host_pending_reads(struct efs_raft_host*h){(void)h;}
static struct efs_raft *group_raft(struct efs_raft_host*h,uint8_t group){for(int i=0;i<2;i++)if(h->g[i].group==group)return h->g[i].r;return NULL;}
static void host_note_queued_reads(struct efs_raft_host*h,struct host_inbox_item*i,int n){(void)h;(void)i;(void)n;}
/* The inbox: frame k decodes to frames[k]. */
static struct efs_raft_msg frames[8];static int nframes;
static int host_inbox_take(struct efs_raft_host*h,struct host_inbox_item*it){(void)h;
 for(int k=0;k<nframes;k++){it[k]=(struct host_inbox_item){0};it[k].len=EFS_WIRE_RAFT_HDR_LEN+16;it[k].buf=calloc(1,it[k].len);assert(it[k].buf);it[k].buf[0]=(uint8_t)k;}
 return nframes;}
static int stub_decode(const uint8_t*in,uint32_t len,struct efs_raft_msg*m,uint8_t*cmd,uint32_t cap){
 (void)len;*m=frames[in[0]];uint32_t off=0;
 for(uint32_t e=0;e<m->nentries;e++){assert(off+m->entries[e].clen<=cap);memcpy(cmd+off,m->entries[e].cmd,m->entries[e].clen);m->entries[e].cmd=cmd+off;off+=m->entries[e].clen;}
 return EFS_OK;}
#define efs_wire_raft_decode stub_decode
'''+sliced+r'''
#undef efs_wire_raft_decode
static struct efs_raft_host H;
static int idx_of(uint8_t g){return g==EFS_RAFT_GROUP_SHARD?0:1;}
static uint64_t covered(uint8_t g){return efs_raft_disk_covered_index(H.disk,g,efs_raft_disk_synced_bytes(H.disk));}
static int on_send(void*net,const struct efs_raft_msg*m){(void)net;
 if(m->type==EFS_RAFT_MSG_AE_REP&&m->success&&m->match_index){
  if(covered(m->group)<m->match_index){fprintf(stderr,"group %u reply match %llu before its sync (covered %llu)\n",m->group,(unsigned long long)m->match_index,(unsigned long long)covered(m->group));failures++;}
  int i=idx_of(m->group);if(syncs_at_first_reply[i]<0)syncs_at_first_reply[i]=syncs;replies++;}
 return EFS_OK;}
struct app {uint8_t group;};
static int on_apply(void*ctx,uint64_t index,uint64_t term,const uint8_t*cmd,uint32_t len){(void)term;(void)cmd;(void)len;
 struct app*a=ctx;if(covered(a->group)<index){fprintf(stderr,"group %u apply %llu before its sync\n",a->group,(unsigned long long)index);failures++;}
 applies++;return EFS_OK;}
static struct efs_raft_msg ae(uint8_t group,uint64_t prev){struct efs_raft_msg m;memset(&m,0,sizeof(m));
 m.type=EFS_RAFT_MSG_AE_REQ;m.from=0;m.to=1;m.term=2;m.boot_id=9;m.group=group;m.prev_index=prev;m.prev_term=prev?2:0;
 m.nentries=1;m.entries[0]=(struct efs_raft_entry){2,3,(const uint8_t*)"cmd"};m.leader_commit=prev+1;return m;}
static void rmtree(const char*dir){DIR*dp=opendir(dir);assert(dp);struct dirent*e;char p[EFS_TEST_PATH+256];
 while((e=readdir(dp))){if(e->d_name[0]=='.')continue;snprintf(p,sizeof(p),"%s/%s",dir,e->d_name);assert(!unlink(p));}closedir(dp);assert(!rmdir(dir));}
/* One pump pass over `layout` (group per frame, in inbox order). Returns syncs in the pass. */
static int pass(const char*name,const uint8_t*layout,int n,int expect_replies){
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-raftpump-XXXXXX");assert(efs_test_mkdtemp(dir));
 memset(&H,0,sizeof(H));pthread_mutex_init(&H.mu,NULL);H.disk=efs_raft_disk_open(dir,EFS_RAFT_DISK_SYNC);assert(H.disk);
 static struct app apps[2];const uint8_t groups[2]={EFS_RAFT_GROUP_SHARD,EFS_RAFT_GROUP_SHARD2};
 for(int i=0;i<2;i++){
  struct efs_raft_store*st=efs_raft_disk_group(H.disk,groups[i]);assert(st);
  struct efs_raft_cfg cfg={0};cfg.id=1;cfg.n=3;cfg.group=groups[i];cfg.store=st;cfg.store_ctx=st;
  cfg.send=on_send;cfg.net=&H;cfg.recv_persist=host_receive_persist;apps[i].group=groups[i];cfg.apply=on_apply;cfg.app=&apps[i];
  H.g[i].r=efs_raft_new(&cfg);assert(H.g[i].r);H.g[i].hosted=1;H.g[i].group=groups[i];
  struct efs_raft_msg hb;memset(&hb,0,sizeof(hb));hb.type=EFS_RAFT_MSG_AE_REQ;hb.from=0;hb.to=1;hb.term=2;hb.boot_id=9;hb.group=groups[i];
  pthread_mutex_lock(&H.mu);assert(efs_raft_recv(H.g[i].r,&hb)==EFS_OK);pthread_mutex_unlock(&H.mu);
 }
 uint64_t prev[2]={0,0};nframes=n;
 for(int k=0;k<n;k++){int i=idx_of(layout[k]);frames[k]=ae(layout[k],prev[i]);prev[i]++;}
 syncs=replies=applies=0;syncs_at_first_reply[0]=syncs_at_first_reply[1]=-1;
 pthread_mutex_lock(&H.mu);drain_inbox(&H);pthread_mutex_unlock(&H.mu);
 int got=syncs;
 int last=syncs_at_first_reply[0]>syncs_at_first_reply[1]?syncs_at_first_reply[0]:syncs_at_first_reply[1];
 printf("%s: %d frames, log fdatasync in the pass %d, syncs before the last group's first reply %d, replies %d, applies %d\n",
        name,n,got,last,replies,applies);
 if(replies!=expect_replies||applies!=n){fprintf(stderr,"%s: replies %d applies %d, expected %d/%d\n",name,replies,applies,expect_replies,n);failures++;}
 for(int i=0;i<2;i++)efs_raft_free(H.g[i].r);
 efs_raft_disk_close(H.disk);pthread_mutex_destroy(&H.mu);rmtree(dir);
 return got;}
int main(void){
 const uint8_t one[2]={EFS_RAFT_GROUP_SHARD,EFS_RAFT_GROUP_SHARD};
 const uint8_t both[2]={EFS_RAFT_GROUP_SHARD,EFS_RAFT_GROUP_SHARD2};
 const uint8_t mixed[4]={EFS_RAFT_GROUP_SHARD,EFS_RAFT_GROUP_SHARD2,EFS_RAFT_GROUP_SHARD,EFS_RAFT_GROUP_SHARD2};
 int c1=pass("one group",one,2,2);
 int c2=pass("both groups",both,2,2);
 int c4=pass("interleaved",mixed,4,4);
 if(failures){fprintf(stderr,"raftpump one sync: %d durability/order failures\n",failures);return 1;}
 if(c1!=1){fprintf(stderr,"one group: %d syncs, expected 1\n",c1);return 1;}
 if(c2!=1||c4!=1){fprintf(stderr,"raftpump one sync: FAIL both groups %d syncs, interleaved %d syncs; target 1 each\n",c2,c4);return 1;}
 puts("raftpump one sync: one log fdatasync per pass for both groups, every reply and apply covered PASS");
 return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-raftpump-build-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    core = Path(os.environ.get('EFS_RAFT_CORE_SOURCE', root / 'src/raft/raft.c'))
    log = Path(os.environ.get('EFS_RAFT_LOG_SOURCE', root / 'src/raft/raft_log.c'))
    cmd = shlex.split(os.environ.get('CC', 'cc')) + [
        '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
        '-I' + str(root / 'include'), '-I' + str(root / 'tests'), '-I' + str(root / 'src/raft'),
        '-I' + str(root / 'deps/blake3'), '-ffunction-sections', '-fdata-sections',
        str(p), str(core), str(root / 'src/raft/raft_disk.c'), str(log),
        str(root / 'src/common/checksum.c'), str(root / 'src/common/batch_obs.c'),
        str(root / 'src/common/telemetry.c'), str(root / 'src/common/metrics.c'),
        str(root / 'src/common/log_ts.c'), '-pthread', '-Wl,--gc-sections', '-Wl,--wrap=fdatasync',
        '-o', str(p.with_suffix(''))]
    subprocess.run(cmd, check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=10)

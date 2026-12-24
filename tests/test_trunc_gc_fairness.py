#!/usr/bin/env python3
"""Execute production truncate maintenance under slow proposals and a stuck prefix.

Run the in-memory production LSM cursor checks and the original fairness cases.

K379: exercise the real selector and GC pass together on colliding pending keys.
The separate proposal timing tests begin with eligible work.

K282: also time one sweep round at 1, 8, 32 and 64 lanes at a loaded host's 150 ms a commit. One log entry per lane
twice over made a 64-lane round 129 commits (19 s), past ftruncate()'s 8 s while the 32-entry history filled."""
import os, subprocess, tempfile
from pathlib import Path
import csrc
from sanitize_env import cflags, timeout, wrap
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host','EFS_TRUNC_GC_SOURCE')
a=s.index('struct trunc_pass_result {') if 'struct trunc_pass_result {' in s else s.index('static int trunc_pass_room(') if 'static int trunc_pass_room(' in s else s.index('struct trunc_scan_ctx {')
b=s.index('/* ---- W154 rebuild on return',a)
selector=s[s.index('#define TRUNC_SWEEP_MIN_AGE_NS'):s.index('/* Serial truncate proposals must yield')]
code=r'''
#include "efs/meta_apply.h"
#include "efs/raft.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define efs_kv_scan_prefix fake_kv_scan_prefix
#define TRUNC_SCAN_INODES 256u
#define TRUNC_PASS_PROPOSALS 128u
#define TRUNC_PASS_INODES 32u
#define GC_FRAG_BUDGET_US 200000
#define N 100
#define ROWS (TRUNC_SCAN_INODES+1)
static unsigned total=N, unreadable;
/* Same pending-key prefix, same original age slot for epoch 1. Model
 * ascending scan order, optionally keeping the first eight files BUSY. */
static const efs_ino_t cohort[] = {
    5689,6161,9171,30357,33359,38999,41753,54641,
    63539,79383,79887,82737,104179,113077,115575,128367
};
#define MEMBERS (sizeof(cohort)/sizeof(cohort[0]))
static int age_test;
static unsigned index_of(efs_ino_t ino) {
    if (age_test) {
        for (unsigned i=0; i<MEMBERS; i++)
            if (cohort[i]==ino) return i+1;
        abort();
    }
    assert(ino>0 && ino<=total);
    return (unsigned)ino;
}
struct fake_server {pthread_mutex_t lock;uint64_t gc_trunc_seen[2],gc_trunc_unswept,gc_scan_errors;};
struct efs_raft_host {struct fake_server *s;struct efs_kv *kv;uint8_t trunc_cursor[2][11];uint32_t trunc_cursor_len[2];uint8_t trunc_scan_nonempty[2];};
static uint64_t clock_us,commit_us=60000,active=1,refuse,held_row;static unsigned need=1,examined[64];static unsigned calls,blocked,scan_error,page_limit=4096;
static unsigned pending[ROWS+1],retired[ROWS+1];static uint64_t lane_swept[ROWS+1],done[ROWS+1];
static uint64_t now_us_(void){return clock_us;}
static uint64_t now_ns(void){return clock_us*1000;}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(unsigned i=0;i<8;i++)v=v*256+p[i];return v;}
static void wr64be(uint8_t *p,uint64_t v){for(unsigned i=0;i<8;i++)p[i]=(uint8_t)(v>>(56-i*8));}
static void wr32be(uint8_t *p,uint32_t v){for(unsigned i=0;i<4;i++)p[i]=(uint8_t)(v>>(24-i*8));}
static int host_hosts(struct efs_raft_host *h,uint8_t group){(void)h;(void)group;return 1;}
/* this member hosts both groups: nothing is asked */
static int host_trunc_ask(struct efs_raft_host *h,uint8_t group,const uint8_t *req,uint64_t st[3]){(void)h;(void)group;(void)req;(void)st;abort();}
static struct efs_export *server_export_acquire_locked(struct fake_server *s,unsigned id){(void)s;(void)id;return NULL;}
static unsigned server_data_chunk_size(struct efs_export *ex){(void)ex;return 65536;}
#define efs_telemetry_log(fd,...) fprintf(stderr,__VA_ARGS__)
extern const char *efs_strerror(int);const char *efs_strerror(int rc){(void)rc;return "error";}
static void server_export_put(struct fake_server *s,struct efs_export *ex){(void)s;(void)ex;}
'''+selector+r'''
/* The existing timing controls isolate proposal cost by starting due. */
static int pick_for_pass(efs_ino_t ino,const struct efs_fence_history *hist,uint64_t now){
    return age_test ? trunc_pick(ino,hist,now) : (int)hist->count-1;
}
#define trunc_pick pick_for_pass
/* a lane takes `need` entries; its cursor is the number applied */
int efs_meta_get_lane_sweep_target(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;(void)ino;(void)gen;*out=examined[lane]!=0;return EFS_OK;}
int efs_meta_get_lane_sweep_next(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;(void)ino;(void)gen;*out=examined[lane];return EFS_OK;}
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *row){
 (void)kv;if(ino<=unreadable)return EFS_ERR_IO;(void)index_of(ino);memset(row,0,sizeof(*row));row->generation=1;row->active_lanes=active;return EFS_OK;}
int efs_meta_get_fence_history(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t auth,struct efs_fence_history *hist){
 (void)kv;assert(gen==1&&auth==EFS_META_FENCE_INODE);hist->count=1;hist->entries[0].epoch=1;hist->entries[0].done=done[index_of(ino)];return EFS_OK;}
int efs_meta_get_lane_swept(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;assert(gen==1&&(active>>lane&1));*out=lane_swept[index_of(ino)]>>lane&1;return EFS_OK;}
/* lanes alternate between the two groups, as on a real export */
uint32_t efs_kv_lane_shard(efs_ino_t ino,uint8_t lane){(void)ino;return 1u+(lane&1u);}
/* One call is one log entry. The one-lane layout (26 B SWEEP_DONE, 31+16n TRUNC_SWEEP) is decoded too, so
 * EFS_TRUNC_GC_SOURCE=<a raft_host.c from before K282> times the old round. */
static int host_gc_propose(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t len){
 (void)h;int old=cmd[0]==EFS_MD_CMD_TRUNC_SWEEP?(len-31)%16==0:len==27;unsigned ino=index_of(rd64be(cmd+1));calls++;clock_us+=commit_us;
 if(ino<=blocked)return EFS_ERR_BUSY;
 if(cmd[0]==EFS_MD_CMD_TRUNC_SWEEP){
  uint64_t lanes=old?1ull<<cmd[17]:rd64be(cmd+17);
  assert(rd64be(cmd+(old?18:25))==1&&lanes&&!(lanes&~active));
  assert(__builtin_popcountll(lanes)<=EFS_MD_TRUNC_SWEEP_LANES_MAX);
  for(unsigned l=0;l<64;l++)if(lanes>>l&1)assert(efs_raft_shard_group(efs_kv_lane_shard(ino,(uint8_t)l))==group);
  for(unsigned l=0;l<64;l++)if((lanes&~refuse)>>l&1){
   if(need==1)lane_swept[ino]|=1ull<<l;
   else {if(!(held_row>>l&1)||!examined[l])examined[l]++;if(examined[l]>=need)lane_swept[ino]|=1ull<<l;}
  }
  return lanes&~refuse?EFS_OK:EFS_ERR_BUSY;
 }
 if(cmd[0]==EFS_MD_CMD_SWEEP_DONE){uint64_t lanes=old?1ull<<cmd[17]:rd64be(cmd+17);assert(lanes&&!(lanes&~lane_swept[ino]));done[ino]|=lanes;}
 else {assert(cmd[0]==EFS_MD_CMD_RETIRE&&done[ino]==active);pending[ino]=0;retired[ino]++;}
 return EFS_OK;}
typedef int (*visit_fn)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t);
static int scan(const uint8_t *prefix,const uint8_t *start,uint32_t sn,visit_fn cb,void *user,uint8_t *last,uint32_t *last_len){
 if(scan_error)return EFS_ERR_IO;
 unsigned visited=0;
 for(unsigned i=1;i<=(age_test?MEMBERS:total);i++){
  uint8_t key[11],value[8];memcpy(key,prefix,3);wr64be(key+3,age_test?cohort[i-1]:i);wr64be(value,1);
  if(sn&&memcmp(key,start,sn)<0)continue;
  if(visited==page_limit){if(last&&i>1){wr64be(last+3,i-1);memcpy(last,prefix,3);*last_len=11;}return 1;}
  if(pending[i]){int rc=cb(user,key,11,value,8);if(rc)return rc; /* Callback stop has no LSM resume key. */}
  visited++;
 }
 return EFS_OK;}
static int host_gc_scan_work(struct efs_raft_host *h,const uint8_t *prefix,uint32_t pn,const uint8_t *start,uint32_t sn,
 visit_fn cb,void *user,uint8_t *last,uint32_t *last_len,uint32_t cap){(void)h;assert(pn==3&&cap==11);return scan(prefix,start,sn,cb,user,last,last_len);}
int efs_kv_scan_prefix(struct efs_kv *kv,const uint8_t *prefix,uint32_t pn,visit_fn cb,void *user){(void)kv;assert(pn==3);return scan(prefix,NULL,0,cb,user,NULL,NULL);}
'''+s[a:b]+r'''
static void reset(struct efs_raft_host *h){memset(h->trunc_cursor_len,0,sizeof(h->trunc_cursor_len));memset(lane_swept,0,sizeof(lane_swept));memset(done,0,sizeof(done));memset(retired,0,sizeof(retired));memset(examined,0,sizeof(examined));for(unsigned i=1;i<=total;i++)pending[i]=1;clock_us=0;calls=blocked=scan_error=0;page_limit=4096;}
static void age_and_pass(struct efs_raft_host *h, unsigned seconds, unsigned stuck) {
    reset(h);
    memset(trunc_age,0,sizeof(trunc_age));
    memset(trunc_work,0,sizeof(trunc_work));
    age_test=1;
    blocked=stuck;
    commit_us=1000;
    /* A single lane per file and 1 ms proposals keep a whole scan
     * inside the pass budget. Only eligibility and BUSY defer work. */
    for (unsigned i=0;i<MEMBERS;i++)
        assert(efs_kv_anchor_shard(efs_kv_inode_shard(cohort[i]))==1);
    for (unsigned tick=0;tick<=60;tick++) {
        clock_us=(1000ull+seconds*tick)*1000000;
        struct trunc_pass_result pass=host_gc_trunc_pass(h,0,1);
        assert(!pass.capped);
        if (seconds*tick<2) assert(!calls);
    }
    unsigned finished=0;
    for (unsigned i=1;i<=MEMBERS;i++) {
        assert(retired[i]<=1 && pending[i]+retired[i]==1);
        if (i<=stuck) assert(!retired[i]);
        finished+=retired[i];
    }
    printf("age + GC: interval=%us blocked=%u finished=%u/%u\n",seconds,stuck,finished,(unsigned)MEMBERS-stuck);
    fflush(stdout);
    assert(finished==MEMBERS-stuck);
    blocked=0;
    for (unsigned tick=61;tick<=80;tick++) {
        clock_us=(1000ull+seconds*tick)*1000000;
        host_gc_trunc_pass(h,0,1);
    }
    for (unsigned i=1;i<=MEMBERS;i++) assert(retired[i]==1 && !pending[i]);
    age_test=0;
}
/* A tombstone-only page is not evidence that a blocked prefix drained.
 * Sample each pass, including the terminal page, and finally allow a
 * complete empty scan. No new work is inserted during the traversal. */
static unsigned paged_pending(struct efs_raft_host *h, unsigned group, unsigned marker){
    reset(h);
    unsigned gi=group/2, misses=0, still_pending=0;
    h->s->gc_trunc_seen[gi]=0;
    h->s->gc_trunc_seen[1-gi]=73;
    page_limit=7;
    blocked=N;
    for(unsigned i=1;i<=N;i++)pending[i]=i==marker;
    for(unsigned round=0;round<4;round++){
        unsigned pages=0;
        do {
            host_gc_trunc_pass(h,group,gi+1);
            pages++;
            assert(pages<=N);
            assert(h->s->gc_trunc_seen[1-gi]==73);
            if((!round && !calls) || (round==3 && !h->trunc_cursor_len[gi])){
                assert(!h->s->gc_trunc_seen[gi]);
            }else{
                if(!h->s->gc_trunc_seen[gi]){
                    misses++;
                    still_pending+=pending[marker];
                }
                else assert(h->s->gc_trunc_seen[gi]==1);
            }
            if(!round && calls==1 && pages==2){
                uint64_t seen=h->s->gc_trunc_seen[gi];
                scan_error=1;
                host_gc_trunc_pass(h,group,gi+1);
                scan_error=0;
                assert(h->s->gc_trunc_seen[gi]==seen);
            }
        } while(h->trunc_cursor_len[gi]);
        assert(pages==17);
        if(round<2)assert(pending[marker] && !retired[marker]);
        else assert(!pending[marker] && retired[marker]==1);
        if(round==1)blocked=0;
    }
    fprintf(stderr,"paged pending group=%u marker=%u premature zero=%u still pending=%u\n",group,marker,misses,still_pending);
    return misses;
}
int main(void){struct fake_server server={0};pthread_mutex_init(&server.lock,NULL);struct efs_raft_host h={.s=&server};
 for(unsigned group=0;group<=2;group+=2){
  reset(&h);struct trunc_pass_result result=host_gc_trunc_pass(&h,group,group?2:1);
  assert(result.progress==4 && result.capped);
  /* An individual slow proposal may cross the budget; never start the next. */
  if(calls>4){fprintf(stderr,"truncate monopolized GC: %u slow proposals\n",calls);return 10;}
  assert(calls==4&&clock_us==240000);
  for(unsigned pass=0;pass<200;pass++){
   unsigned before=calls;host_gc_trunc_pass(&h,group,group?2:1);assert(calls-before<=4);
  }
  for(unsigned i=1;i<=N;i++)assert(retired[i]==1&&!pending[i]);
  /* Block the prefix permanently: later inodes still retire and a wrap
   * retries those markers after their authority becomes available. */
  reset(&h);blocked=N;
  result=host_gc_trunc_pass(&h,group,group?2:1);
  assert(result.capped && result.progress==0); /* blocked work cannot spin */
  reset(&h);blocked=32;
  for(unsigned pass=0;pass<100;pass++)host_gc_trunc_pass(&h,group,group?2:1);
  for(unsigned i=1;i<=N;i++)assert(i<=blocked?pending[i]&&!retired[i]:retired[i]==1);
  blocked=0;for(unsigned pass=0;pass<150;pass++)host_gc_trunc_pass(&h,group,group?2:1);
  for(unsigned i=1;i<=N;i++)assert(retired[i]==1);
  /* Bounded tombstone pages also progress even without emitted candidates. */
  reset(&h);page_limit=7;for(unsigned i=1;i<=80;i++)pending[i]=0;
  for(unsigned pass=0;pass<100;pass++)host_gc_trunc_pass(&h,group,group?2:1);
  for(unsigned i=81;i<=N;i++)assert(retired[i]==1);
  reset(&h);scan_error=1;host_gc_trunc_pass(&h,group,group?2:1);assert(!calls&&!h.trunc_cursor_len[group/2]);
 }
 unsigned misses=0;
 for(unsigned group=0;group<=2;group+=2){
  misses+=paged_pending(&h,group,1);
  misses+=paged_pending(&h,group,N);
 }
 assert(!misses);
 /* 256 read errors fill the callback page without spending a proposal.
  * The LSM only supplies a resume key for a physical work stop. */
 total=ROWS;
 commit_us=1000;
 unsigned starved=0;
 for(unsigned group=0;group<=2;group+=2){
  reset(&h);
  unreadable=TRUNC_SCAN_INODES;
  for(unsigned pass=0;pass<8;pass++)
   host_gc_trunc_pass(&h,group,group/2+1);
  fprintf(stderr,"callback group=%u tail retired=%u pending=%u calls=%u\n",
          group,retired[ROWS],pending[ROWS],calls);
  for(unsigned i=1;i<=unreadable;i++)assert(pending[i] && !retired[i]);
  if(retired[ROWS]!=1 || pending[ROWS] || calls!=3)starved++;
  unreadable=0;
  for(unsigned pass=0;pass<20;pass++)
   host_gc_trunc_pass(&h,group,group/2+1);
  for(unsigned i=1;i<=ROWS;i++)assert(retired[i]==1 && !pending[i]);
  assert(!server.gc_trunc_seen[group/2]);
 }
 assert(!starved);
 total=N;
 /* K282: the round of one file does not grow with its lanes */
 commit_us=150000;
 unsigned counts[]={1,8,32,64},slow=0;
 for(unsigned n=0;n<4;n++){
  active=counts[n]==64?UINT64_MAX:(1ull<<counts[n])-1;reset(&h);for(unsigned i=2;i<=N;i++)pending[i]=0;
  unsigned passes=0;while(!retired[1]&&passes<1000){host_gc_trunc_pass(&h,0,1);passes++;}
  printf("lanes=%u entries=%u passes=%u round_ms=%llu\n",counts[n],calls,passes,(unsigned long long)(clock_us/1000));
  if(clock_us>1000000)slow=1;
  assert(retired[1]==1);
 }
 if(slow){fprintf(stderr,"a sweep round takes more than 1 s of commits\n");return 11;}
 /* one lane refuses (a transaction intent holds it): the 63 others are recorded, it alone is retried */
 active=UINT64_MAX;reset(&h);for(unsigned i=2;i<=N;i++)pending[i]=0;refuse=1ull<<5;
 for(unsigned pass=0;pass<20;pass++)host_gc_trunc_pass(&h,0,1);
 assert(!retired[1]&&done[1]==(active&~refuse));
 struct trunc_pass_result held=host_gc_trunc_pass(&h,0,1);
 assert(held.progress==0); /* refused work alone must not ask for the 20 ms retry */
 refuse=0;for(unsigned pass=0;pass<20&&!retired[1];pass++)host_gc_trunc_pass(&h,0,1);
 assert(retired[1]==1);
 /* lanes with more rows than one entry takes (a large file), quiet host: the pass asks for the 20 ms retry while
  * cursors move, not the 1 s idle, and does not while a lane sits on a row held by a transaction intent */
 commit_us=5000;need=6;reset(&h);for(unsigned i=2;i<=N;i++)pending[i]=0;
 uint64_t idle_us=0;
 for(unsigned pass=0;pass<100&&!retired[1];pass++){
  struct trunc_pass_result r=host_gc_trunc_pass(&h,0,1);
  if(!retired[1])idle_us+=r.capped&&r.progress?20000:1000000;
 }
 printf("lanes=64 entries_per_lane=6 round_ms=%llu\n",(unsigned long long)((clock_us+idle_us)/1000));
 assert(retired[1]==1&&clock_us+idle_us<=1000000);
 reset(&h);for(unsigned i=2;i<=N;i++)pending[i]=0;held_row=UINT64_MAX;
 host_gc_trunc_pass(&h,0,1);host_gc_trunc_pass(&h,0,1);
 assert(!host_gc_trunc_pass(&h,0,1).capped);
 held_row=0;need=1;
 active=1;
 for (unsigned seconds=1;seconds<=3;seconds++){
  age_and_pass(&h,seconds,0);
  age_and_pass(&h,seconds,8);
 }
 puts("truncate GC: time-bounded proposals, partial proofs resume, stuck prefix isolated, tombstone pages advance, both groups, round independent of lanes PASS");
}
'''

def cursor_program(code):
    # Share the proposal and inode doubles with the original fairness cases.
    lsm = (root/'src/kv/kv_lsm.c').read_text()
    def extract(source, signature):
        begin = source.index(signature)
        return source[begin:source.index('\n}', begin)+2]

    lower, checks = (root/'tests/trunc_gc_cursor.c').read_text().split('/* PASS CHECKS */')
    return (code[:code.index('static int scan(')].replace('#define ROWS (TRUNC_SCAN_INODES+1)',
                                                         '#define ROWS 8192u')
            + lower + extract(lsm, 'struct scan_work_bound {') + ';\n'
            # no apply scope here, where apply_read_failed returns the code unchanged (kv_lsm.c)
            + 'static void kv_seg_apply_io_forget(void){}\n'
            + 'static int apply_read_failed(struct kv_lsm *l,int rc,const uint8_t *k,uint32_t n)'
              '{(void)l;(void)k;(void)n;return rc;}\n'
            + extract(lsm, 'static int merge_scan(') + '\n'
            + extract(lsm, 'int efs_kv_lsm_scan_work(') + '\n'
            + extract(s, 'static int host_gc_scan_work(') + '\n'
            + s[a:b] + code[code.index('static void reset('):code.index('static void age_and_pass')]
            + checks)


# Both programs must pass. The candidate credits this entry for K282 too.
with tempfile.TemporaryDirectory(prefix='efs-trunc-gc-') as tmp:
    for name, program in (('cursor', cursor_program(code)), ('fairness', code)):
        source = Path(tmp) / (name + '.c')
        source.write_text(program)
        exe = source.with_suffix('')
        subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', *cflags(),
                        '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                        '-I'+str(root/'include'), str(source), '-pthread', '-o', str(exe)], check=True)
        subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(5))

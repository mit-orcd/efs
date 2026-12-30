#!/usr/bin/env python3
"""K379: the inode group's leader hosts only its own metadata group. The truncate pass must sweep both groups: it
asks the other group's leader for that group's lane stamps, reads none of them locally, and retires the history
only when every lane is known swept. Runs the pass, the request it sends and the handler that answers it."""
import os, subprocess, tempfile
from pathlib import Path
import csrc
from sanitize_env import cflags, wrap, timeout
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host','EFS_TRUNC_GC_SOURCE')
a=s.index('struct trunc_pass_result {')
b=s.index('/* ---- W154 rebuild on return',a)
def cut(begin,end):
    i=s.index(begin);return s[i:s.index(end,i)]
serve=cut('static int host_trunc_ask(struct efs_raft_host *h, uint8_t group, const uint8_t *req, uint64_t st[3])\n{',
          '/* K664: the queries of server_raft_host_submit()')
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
#define TRUNC_STAMPS_REQ_LEN 33u
#define GC_FRAG_BUDGET_US 200000
#define SNAP_IMP_IDLE 0
#define N 4
static unsigned logs;
#define efs_telemetry_log(fd,...) (logs++,(void)snprintf(NULL,0,__VA_ARGS__))
const char *efs_strerror(int rc){(void)rc;return "error";}
struct efs_msg_raft_mkfs_reply {int32_t rc,leader_hint;uint64_t index,salt,term;};
struct fake_server {pthread_mutex_t lock;uint64_t gc_trunc_seen[2],gc_trunc_unswept,gc_scan_errors;};
struct host_group {int kv_incomplete;struct efs_raft *r;int import_block,import_dirty,import_state;uint64_t import_gen;};
struct efs_raft_host {struct fake_server *s;struct efs_kv *kv;uint8_t trunc_cursor[2][11];uint32_t trunc_cursor_len[2];uint8_t trunc_scan_nonempty[2];
 pthread_mutex_t mu,snap_mu;int snap_batch;struct host_group g[2];};
/* the member running the pass hosts `hosted`; the other group's leader answers, unless a fault is set */
static uint8_t hosted;static int serving,mask_fault,post_only;
static unsigned done_calls,index_reads;
static int not_leader,read_index_rc,resync,import_in_read,import_ends_in_read;static unsigned asks,drops;
static uint64_t clock_us,active=3;static unsigned need=1,examined[N+1][2][64],visits[N+1];
/* The fixture uses generations 1 and 2. Count proposals independently of cursor state. */
static unsigned *cursor(efs_ino_t ino,uint64_t gen,uint8_t lane){
 assert(ino&&ino<=N&&gen>=1&&gen<=2&&lane<64);
 return &examined[ino][gen-1][lane];
}
static uint64_t stamp_gen=1,newer; /* the generation the lane stamps are kept under; lanes a newer sweep holds */
static unsigned pending[N+1],retired[N+1],proposed[2];static uint64_t swept[N+1],done[N+1];
static struct host_group *group_slot(struct efs_raft_host *h,uint8_t group){return &h->g[group>>1];}
int efs_raft_resync_pending(const struct efs_raft *r){(void)r;return resync;}
static uint64_t now_us_(void){return clock_us;}
static uint64_t now_ns(void){return clock_us*1000;}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(unsigned i=0;i<8;i++)v=v*256+p[i];return v;}
static void wr64be(uint8_t *p,uint64_t v){for(unsigned i=0;i<8;i++)p[i]=(uint8_t)(v>>(56-i*8));}
static void wr32be(uint8_t *p,uint32_t v){for(unsigned i=0;i<4;i++)p[i]=(uint8_t)(v>>(24-i*8));}
static int host_hosts(struct efs_raft_host *h,uint8_t group){(void)h;return group==(serving?2-hosted:hosted);}
static int host_leads_view(struct efs_raft_host *h,uint8_t group){return host_hosts(h,group)&&!not_leader;}
static int host_hint_leader(struct efs_raft_host *h,uint8_t group){(void)h;(void)group;return -1;}
static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint){(void)hint;index_reads++;if(import_ends_in_read)h->g[group>>1].import_state=SNAP_IMP_IDLE;return read_index_rc;}
static struct efs_export *server_export_acquire_locked(struct fake_server *s,unsigned id){(void)s;(void)id;return NULL;}
static unsigned server_data_chunk_size(struct efs_export *ex){(void)ex;return 65536;}
static void server_export_put(struct fake_server *s,struct efs_export *ex){(void)s;(void)ex;}
static int trunc_sweep_due(efs_ino_t ino,uint64_t target,uint64_t now){(void)ino;(void)target;(void)now;return 1;}
static int trunc_pick(efs_ino_t ino,const struct efs_fence_history *hist,uint64_t now){(void)ino;(void)now;return (int)hist->count-1;}
static void trunc_work_drop(efs_ino_t ino){(void)ino;drops++;}
/* lanes alternate between the two groups */
uint32_t efs_kv_lane_shard(efs_ino_t ino,uint8_t lane){(void)ino;return 1u+(lane&1u);}
static struct host_group *served;
enum stamp_read { NO_FAULT, SWEPT_IO, TARGET_IO, NEXT_IO };
static unsigned read_fault,bad_lane,stamp_reads;
static void lane_read(uint8_t lane){
 stamp_reads++;
 /* a lane stamp is read only on a member of its group */
 assert(efs_raft_shard_group(efs_kv_lane_shard(1,lane))==(serving?2-hosted:hosted));
 if(serving&&import_in_read)served->import_gen++;
}
int efs_meta_get_lane_sweep_target(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;lane_read(lane);
 if(read_fault==TARGET_IO&&lane==bad_lane)return EFS_ERR_IO;
 if(gen!=stamp_gen)return EFS_ERR_NOT_FOUND;
 *out=newer>>lane&1?2:*cursor(ino,gen,lane)!=0;return EFS_OK;}
int efs_meta_get_lane_sweep_next(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;lane_read(lane);
 if(read_fault==NEXT_IO&&lane==bad_lane)return EFS_ERR_IO;
 if(gen!=stamp_gen)return EFS_ERR_NOT_FOUND;
 *out=*cursor(ino,gen,lane);return EFS_OK;}
int efs_meta_get_lane_swept(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;lane_read(lane);
 if(read_fault==SWEPT_IO&&lane==bad_lane)return EFS_ERR_IO;
 if(gen!=stamp_gen)return EFS_ERR_NOT_FOUND;
 *out=swept[ino]>>lane&1;return EFS_OK;}
enum lookup_fault { CLEAN, INODE_IO, HISTORY_IO, MISSING, CHANGED, EMPTY };
static enum lookup_fault lookup;
static unsigned inode_reads,history_reads,retire_calls;
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *row){
 (void)kv;
 if(ino==1){
  inode_reads++;
  if(lookup==INODE_IO)return EFS_ERR_IO;
  if(lookup==MISSING)return EFS_ERR_NOT_FOUND;
 }
 memset(row,0,sizeof(*row));row->generation=ino==1&&lookup==CHANGED?2:1;row->active_lanes=active;return EFS_OK;}
int efs_meta_get_fence_history(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t auth,struct efs_fence_history *hist){
 (void)kv;assert(gen==1&&auth==EFS_META_FENCE_INODE);
 if(ino==1){
  history_reads++;
  if(lookup==HISTORY_IO)return EFS_ERR_IO;
  if(lookup==EMPTY){memset(hist,0,sizeof(*hist));return EFS_OK;}
 }
 hist->count=1;hist->entries[0].epoch=1;hist->entries[0].done=done[ino];return EFS_OK;}
static int host_gc_propose(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t len){
 (void)h;(void)len;uint64_t ino=rd64be(cmd+1);assert(ino&&ino<=N);clock_us+=1000;
 /* Count the decision separately. Do not simulate apply for a failed read or cleanup. */
 if(ino==1&&cmd[0]==EFS_MD_CMD_RETIRE){
  retire_calls++;
  if(lookup!=CLEAN)return EFS_OK;
 }
 if(cmd[0]==EFS_MD_CMD_TRUNC_SWEEP){uint64_t lanes=rd64be(cmd+17);proposed[group>>1]++;
  for(unsigned l=0;l<64;l++)if(lanes>>l&1){
   assert(efs_raft_shard_group(efs_kv_lane_shard(ino,(uint8_t)l))==group);
   visits[ino]++;
   unsigned *next=cursor(ino,rd64be(cmd+9),l);
   if(++(*next)>=need)swept[ino]|=1ull<<l;}
  return EFS_OK;}
 if(cmd[0]==EFS_MD_CMD_SWEEP_DONE){done_calls++;uint64_t lanes=rd64be(cmd+17);assert(lanes&&!(lanes&~swept[ino]));done[ino]|=lanes;}
 else {assert(cmd[0]==EFS_MD_CMD_RETIRE&&done[ino]==active);pending[ino]=0;retired[ino]++;}
 return EFS_OK;}
typedef int (*visit_fn)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t);
static int host_gc_scan_work(struct efs_raft_host *h,const uint8_t *prefix,uint32_t pn,const uint8_t *start,uint32_t sn,
 visit_fn cb,void *user,uint8_t *last,uint32_t *last_len,uint32_t cap){(void)h;(void)pn;(void)start;(void)sn;(void)last;(void)last_len;(void)cap;
 for(unsigned i=1;i<=N;i++){uint8_t key[11],value[8];memcpy(key,prefix,3);wr64be(key+3,i);wr64be(value,1);
  if(pending[i]&&cb(user,key,11,value,8))break;}
 return EFS_OK;}
int efs_kv_scan_prefix(struct efs_kv *kv,const uint8_t *prefix,uint32_t pn,visit_fn cb,void *user){(void)kv;(void)prefix;(void)pn;(void)cb;(void)user;return EFS_OK;}
static int host_ask_leader(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t clen,struct efs_msg_raft_mkfs_reply *rep);
'''+'static uint64_t server_raft_host_read_stamp(void) { return 0; } /* K664 */\n' 'static int server_raft_host_read_stable(uint64_t s) { (void)s; return 1; }\n'+s[a:b]+serve+r'''
static int host_ask_leader(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t clen,struct efs_msg_raft_mkfs_reply *rep){
 assert(group==2-hosted&&cmd[0]==EFS_MD_REQ_TRUNC_STAMPS);asks++;
 serving=1;served=&h->g[group>>1];host_trunc_stamps_serve(h,group,cmd,clen,rep);serving=0;
 /* Change only the reply, after the real handler has answered. */
 if(post_only && asks<=2){
  uint64_t lanes=rd64be(cmd+17);
  assert(rep->rc==EFS_OK && !rep->term && lanes==(hosted?1ull:2ull));
  assert(proposed[group>>1]==asks-1 && rep->salt==(asks==1?0:lanes));
 }
 if(mask_fault && (!post_only || asks==2) && rep->rc==EFS_OK){
  uint64_t requested=rd64be(cmd+17);
  assert(requested && !(requested&(1ull<<63)));
  if(mask_fault==1)rep->salt|=1ull<<63;
  if(mask_fault==2)rep->term|=1ull<<63;
  if(mask_fault==3)rep->term|=requested;
 }
 return rep->rc;}
static int fails;
#define CHECK(c,msg) do{if(!(c)){fprintf(stderr,"K379: %s (hosted group %u, line %d)\n",msg,hosted,__LINE__);fails=1;}}while(0)
static struct fake_server server;static struct efs_raft_host h={.s=&server};
static void reset(unsigned files){
 read_fault=NO_FAULT;stamp_reads=0;
 lookup=CLEAN;inode_reads=history_reads=retire_calls=0;
 memset(visits,0,sizeof(visits));
 memset(examined,0,sizeof(examined));memset(swept,0,sizeof(swept));memset(done,0,sizeof(done));memset(retired,0,sizeof(retired));
 for(unsigned i=1;i<=N;i++)pending[i]=i<=files;
 memset(h.g,0,sizeof(h.g));h.snap_batch=0;memset(h.trunc_cursor_len,0,sizeof(h.trunc_cursor_len));
 not_leader=read_index_rc=resync=import_in_read=import_ends_in_read=0;stamp_gen=1;newer=0;need=1;done_calls=asks=drops=proposed[0]=proposed[1]=0;server.gc_trunc_unswept=0;}
static struct trunc_pass_result pass(void){return host_gc_trunc_pass(&h,hosted,hosted?2:1);}
int main(void){pthread_mutex_init(&server.lock,NULL);
 /* server_raft_host_submit refuses a reserved or retired tag, and a log command must never carry this one */
 assert(!EFS_MD_CMD_IS_RESERVED(EFS_MD_REQ_TRUNC_STAMPS)&&!efs_md_cmd_applicable(EFS_MD_REQ_TRUNC_STAMPS));pthread_mutex_init(&h.mu,NULL);pthread_mutex_init(&h.snap_mu,NULL);
 for(hosted=0;hosted<=2;hosted+=2){
  uint64_t mine=hosted?2:1; /* the lane this member hosts */
  reset(1);for(unsigned n=0;n<10;n++)pass();
  CHECK(proposed[0]&&proposed[1],"no sweep proposed to both groups");
  CHECK(retired[1]==1&&!pending[1],"the history was not retired");
  CHECK(!server.gc_trunc_unswept,"a good answer was counted as a skip");
  /* One remote lane at cursor 4. A failed read cannot describe its progress. */
  for(unsigned fault=SWEPT_IO;fault<=NEXT_IO;fault++){
   reset(1);bad_lane=hosted?0:1;read_fault=fault;
   *cursor(1,1,bad_lane)=4;
   uint8_t req[33]={EFS_MD_REQ_TRUNC_STAMPS};
   wr64be(req+1,1);wr64be(req+9,1);wr64be(req+17,1ull<<bad_lane);wr64be(req+25,1);
   uint64_t st[3]={0};
   int rc=host_trunc_ask(&h,2-hosted,req,st);
   printf("hosted=%u fault=%u rc=%d swept=%llu held=%llu index=%llu reads=%u\n",
          hosted,fault,rc,(unsigned long long)st[0],(unsigned long long)st[1],
          (unsigned long long)st[2],stamp_reads);
   CHECK(rc==EFS_ERR_IO&&!st[0]&&!st[1]&&!st[2],"partial stamp reply");
   CHECK(stamp_reads==fault,"continued reading after error");
   read_fault=NO_FAULT;
   CHECK(host_trunc_ask(&h,2-hosted,req,st)==EFS_OK&&!st[0]&&!st[1]&&st[2]==5,"cursor recovery");

   /* The earlier lane in the failing group is already swept. Reject its
    * bit with the rest of the reply, but finish the independent group. */
   for(unsigned remote=0;remote<=1;remote++){
    reset(1);active=15;read_fault=fault;
    unsigned group=remote?2-hosted:hosted;
    bad_lane=2+(group>>1);
    swept[1]=1ull<<(group>>1);
    *cursor(1,1,bad_lane)=4;
    uint64_t other=group?5:10;
    pass();
    CHECK(done[1]==other&&pending[1]&&!retired[1],"partial lane proof consumed");
    CHECK(!proposed[group>>1]&&proposed[1-(group>>1)]==1,"incorrect sweep on stamp failure");
    CHECK(server.gc_trunc_unswept==1&&asks==(remote?1u:2u),"incorrect stamp failure accounting");
    read_fault=NO_FAULT;
    pass();pass();
    CHECK(!pending[1]&&retired[1]==1&&done[1]==active,"stamp retry failed");
    CHECK(proposed[0]==1&&proposed[1]==1&&server.gc_trunc_unswept==1,"repeated stamp recovery work");
    active=3;
   }
  }
  /* File 1 fails before lane selection. File 2 must still finish in this pass. */
  for(int fault=INODE_IO;fault<=EMPTY;fault++){
   reset(2);lookup=(enum lookup_fault)fault;
   pass();
   printf("hosted=%u lookup=%d reads=%u,%u retire_calls=%u done=%llu visits=%u other_retired=%u\n",
          hosted,fault,inode_reads,history_reads,retire_calls,(unsigned long long)done[1],visits[1],retired[2]);
   CHECK(inode_reads==1&&history_reads==(unsigned)(fault==HISTORY_IO||fault==EMPTY),"unexpected metadata reads");
   CHECK(!visits[1]&&!done[1]&&done_calls==1,"lookup triggered sweep or done");
   CHECK(retired[2]==1&&!pending[2]&&visits[2]==2&&asks==2,"other file did not finish independently");
   if(fault>=MISSING){
    CHECK(retire_calls==1,"missing cleanup proposal");
    continue;
   }
   CHECK(!retire_calls&&pending[1],"lookup error triggered retirement proposal");
   lookup=CLEAN;
   for(unsigned round=0;round<2;round++){
    pass();
    CHECK(inode_reads==2&&history_reads==1u+(fault==HISTORY_IO),"wrong lookup retry count");
    CHECK(retire_calls==1&&retired[1]==1&&!pending[1]&&retired[2]==1,"wrong recovery retirement count");
    CHECK(proposed[0]==2&&proposed[1]==2&&done_calls==2&&asks==4,"repeated or missing recovery work");
   }
  }
  /* every way the answer can be refused: not swept, counted, nothing proposed for that group, never retired */
  for(int fault=0;fault<8;fault++){
   reset(2);
   if(fault==0)not_leader=1;
   if(fault==1)read_index_rc=EFS_ERR_BUSY;
   if(fault==2)h.g[(2-hosted)>>1].kv_incomplete=1;
   if(fault==3)resync=1,h.g[(2-hosted)>>1].r=(struct efs_raft *)&resync;
   if(fault==4)h.g[(2-hosted)>>1].import_state=1;
   if(fault==5)h.snap_batch=1;
   if(fault==6)import_in_read=1,swept[1]=swept[2]=active;
   /* an import under way when the request arrives may leave partial rows even if it ends during the read index */
   if(fault==7)import_ends_in_read=1,h.g[(2-hosted)>>1].import_state=1,swept[1]=swept[2]=active;
   for(unsigned n=0;n<10;n++)pass();
   CHECK(!retired[1]&&!retired[2]&&pending[1]&&pending[2],"retired without the other group's stamps");
   CHECK(!(done[1]&~mine)&&!(done[2]&~mine),"an unread lane was recorded done");
   CHECK(done[1]==mine||fault>=6,"the hosted lane did not progress");
   CHECK(!proposed[(2-hosted)>>1],"a sweep was proposed to a group whose stamps are unknown");
   CHECK(server.gc_trunc_unswept==20,"the skips were not counted");
   CHECK(asks==10,"a group that failed was asked again in the same pass");
   not_leader=read_index_rc=resync=import_in_read=import_ends_in_read=0;memset(h.g,0,sizeof(h.g));h.snap_batch=0;
   for(unsigned n=0;n<3;n++)pass();
   CHECK(retired[1]==1&&retired[2]==1,"not retired once the answer came back");
  }
  /* Even a correct swept bit cannot be credited from a contradictory
   * reply. Two files exercise the single request per failing group. */
  for(int fault=1;fault<=3;fault++){
   mask_fault=fault;
   reset(2);swept[1]=swept[2]=active;
   pass();
   CHECK(asks==1&&server.gc_trunc_unswept==2,"malformed masks did not stop this pass");
   for(unsigned i=1;i<=2;i++){
    CHECK(done[i]==mine,"credited remote masks outside the request or in conflict");
    CHECK(pending[i]&&!retired[i],"retired after malformed masks");
   }
   mask_fault=0;
   pass();
   CHECK(retired[1]==1&&retired[2]==1&&!pending[1]&&!pending[2],"valid stamp recovery failed");
   CHECK(!proposed[0]&&!proposed[1],"already swept lanes were proposed again");
  }
  /* Start unswept. Corrupt only the second remote answer, after apply.
   * fault 0 is the same proposal and read sequence without corruption. */
  for(int fault=0;fault<=2;fault++){
   reset(1);post_only=1;mask_fault=fault;
   for(unsigned round=0;round<3;round++){
    pass();
    post_only=mask_fault=0;
    unsigned deferred=fault && !round;
    printf("hosted=%u fault=%d pass=%u asks=%u skips=%llu sweep=%u,%u visits=%u "
           "done_calls=%u done=%llu pending=%u retired=%u\n",hosted,fault,round+1,asks,
           (unsigned long long)server.gc_trunc_unswept,proposed[0],proposed[1],visits[1],
           done_calls,(unsigned long long)done[1],pending[1],retired[1]);
    CHECK(asks==2u+(fault && round),"unexpected post-proposal stamp requests");
    CHECK(server.gc_trunc_unswept==(uint64_t)(fault!=0),"wrong post-proposal skip count");
    CHECK(proposed[0]==1&&proposed[1]==1&&visits[1]==2&&swept[1]==active,"lost or repeated sweep");
    CHECK(done_calls==1u+(fault && round),"lost or repeated done proposal");
    CHECK(done[1]==(deferred?mine:active),"incorrect post-proposal lane credit");
    CHECK(pending[1]==deferred&&retired[1]==1u-deferred,"wrong post-proposal retirement");
   }
  }
  /* Bit 63 is valid when it was actually requested. */
  reset(1);active=1ull<<63;swept[1]=active;pass();
  CHECK(retired[1]==1&&done[1]==active&&!server.gc_trunc_unswept,"lost a requested top bit");
  active=3;
  /* stamps of another generation say nothing about this file */
  reset(1);stamp_gen=2;for(unsigned n=0;n<10;n++)pass();
  CHECK(!retired[1]&&!done[1],"stamps of another generation counted");
  CHECK(!server.gc_trunc_unswept&&proposed[0]&&proposed[1],"missing lane prevented sweep");
  /* a lane held by a newer target is not swept, and the held entry is dropped */
  reset(1);newer=3ull&~mine;for(unsigned n=0;n<10;n++)pass();
  CHECK(!retired[1]&&!(done[1]&~mine),"a lane held by a newer target counted as swept");
  CHECK(drops==10&&!proposed[(2-hosted)>>1],"the held entry was not dropped");
  /* a long lane on the other group: the short retry while its cursor moves */
  reset(1);active=3ull&~mine;need=4;
  CHECK(pass().capped,"a moving remote cursor asked for the 1 s idle");
  for(unsigned n=0;n<6;n++)pass();
  CHECK(retired[1]==1,"the long remote lane was not retired");
  /* A cursor for generation 2 must give generation 1 no head start. */
  reset(1);need=4;
  *cursor(1,2,hosted?0:1)=need-1;
  pass();
  CHECK(pending[1]&&!retired[1]&&!swept[1],"cursor crossed generations");
  /* One remote lane, same epoch. File 2 joins one pass behind file 1. */
  reset(1);active=3ull&~mine;need=4;
  for(unsigned round=1;round<=need+1;round++){
   if(round==2)pending[2]=1;
   pass();
   for(unsigned i=1;i<=2;i++){
    unsigned own=round+1-i;
    if(own>need)own=need;
    uint64_t mask=own==need?active:0,st[3];
    serving=1;
    trunc_lanes_stamps(h.kv,i,1,active,1,st);
    serving=0;
    if(retired[i]&&round<i+need-1)
     fprintf(stderr,"hosted %u inode %u retired by round %u after %u sweeps\n",hosted,i,round,visits[i]);
    CHECK(visits[i]==own,"wrong per-inode sweep count");
    CHECK(st[0]==mask&&!st[1]&&st[2]==(own&&!mask?own+1:0),"foreign cursor");
    CHECK(swept[i]==mask&&done[i]==mask,"foreign sweep credit");
    CHECK(pending[i]==(own>0&&own<need)&&retired[i]==(own==need),"wrong retirement round");
   }
  }
  active=3;
  /* One existing, unswept remote lane. The apply path requires a
   * generation and a nonzero target. Refuse either omission before
   * taking a read index, even when a stamp of zero is available. */
  reset(1);
  for(int fault=0;fault<=2;fault++){
   uint64_t remote=3ull&~mine;
   uint8_t req[33]={EFS_MD_REQ_TRUNC_STAMPS};
   wr64be(req+1,1);wr64be(req+9,fault==1?0:1);wr64be(req+17,remote);wr64be(req+25,fault==2?0:1);
   struct efs_msg_raft_mkfs_reply rep={0};
   serving=1;served=&h.g[(2-hosted)>>1];index_reads=0;
   host_trunc_stamps_serve(&h,(uint8_t)(2-hosted),req,sizeof(req),&rep);
   serving=0;
   if(fault && rep.rc!=EFS_ERR_INVAL)
    fprintf(stderr,"K379: zero %s accepted group=%u rc=%d swept=%llu reads=%u\n",
            fault==1?"generation":"target",2-hosted,rep.rc,(unsigned long long)rep.salt,index_reads);
   CHECK(rep.rc==(fault?EFS_ERR_INVAL:EFS_OK),"wrong stamp request verdict");
   CHECK(index_reads==(unsigned)!fault,"wrong stamp read-index count");
   CHECK(!rep.salt&&!rep.term&&!rep.index,"credited an unswept lane");
  }
  /* the handler refuses a lane of another group */
  reset(1);{uint8_t req[33]={EFS_MD_REQ_TRUNC_STAMPS};wr64be(req+1,1);wr64be(req+9,1);wr64be(req+17,mine);wr64be(req+25,1);
   struct efs_msg_raft_mkfs_reply rep={0};serving=1;served=&h.g[(2-hosted)>>1];
   host_trunc_stamps_serve(&h,(uint8_t)(2-hosted),req,33,&rep);serving=0;CHECK(rep.rc==EFS_ERR_INVAL,"a wrong-group lane was answered");}
 }
 CHECK(logs>=1&&logs<10,"the skip log is not rate limited");
 if(!fails)puts("K379 truncate sweep from a member with one metadata group PASS");
 return fails;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k379-') as tmp:
    p=Path(tmp)/'test.c';p.write_text(code)
    exe=str(p.with_suffix(''))
    subprocess.run([os.environ.get('CC','cc'),'-std=gnu11','-g','-Wall','-Wextra','-Werror','-Wno-unused-function',
                    *cflags(),'-I'+str(root/'include'),str(p),'-pthread','-o',exe],check=True)
    subprocess.run(wrap()+[exe],check=True,timeout=timeout(5))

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
          'void server_raft_host_submit(')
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
struct fake_server {pthread_mutex_t lock;uint64_t gc_trunc_seen[2],gc_trunc_unswept;};
struct host_group {int kv_incomplete;struct efs_raft *r;int import_block,import_dirty,import_state;uint64_t import_gen;};
struct efs_raft_host {struct fake_server *s;struct efs_kv *kv;uint8_t trunc_cursor[2][11];uint32_t trunc_cursor_len[2];
 pthread_mutex_t mu,snap_mu;int snap_batch;struct host_group g[2];};
/* the member running the pass hosts `hosted`; the other group's leader answers, unless a fault is set */
static uint8_t hosted;static int serving;
static int not_leader,read_index_rc,resync,import_in_read,import_ends_in_read;static unsigned asks,drops;
static uint64_t clock_us,active=3;static unsigned need=1,examined[64];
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
static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint){(void)hint;if(import_ends_in_read)h->g[group>>1].import_state=SNAP_IMP_IDLE;return read_index_rc;}
static struct efs_export *server_export_acquire_locked(struct fake_server *s,unsigned id){(void)s;(void)id;return NULL;}
static unsigned server_data_chunk_size(struct efs_export *ex){(void)ex;return 65536;}
static void server_export_put(struct fake_server *s,struct efs_export *ex){(void)s;(void)ex;}
static int trunc_sweep_due(efs_ino_t ino,uint64_t target,uint64_t now){(void)ino;(void)target;(void)now;return 1;}
static int trunc_pick(efs_ino_t ino,const struct efs_fence_history *hist,uint64_t now){(void)ino;(void)now;return (int)hist->count-1;}
static void trunc_work_drop(efs_ino_t ino){(void)ino;drops++;}
/* lanes alternate between the two groups */
uint32_t efs_kv_lane_shard(efs_ino_t ino,uint8_t lane){(void)ino;return 1u+(lane&1u);}
static struct host_group *served;
static void lane_read(uint8_t lane){
 /* a lane stamp is read only on a member of its group */
 assert(efs_raft_shard_group(efs_kv_lane_shard(1,lane))==(serving?2-hosted:hosted));
 if(serving&&import_in_read)served->import_gen++;
}
int efs_meta_get_lane_sweep_target(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;(void)ino;lane_read(lane);
 if(gen!=stamp_gen)return EFS_ERR_NOT_FOUND;
 *out=newer>>lane&1?2:examined[lane]!=0;return EFS_OK;}
int efs_meta_get_lane_sweep_next(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;(void)ino;lane_read(lane);
 if(gen!=stamp_gen)return EFS_ERR_NOT_FOUND;
 *out=examined[lane];return EFS_OK;}
int efs_meta_get_lane_swept(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,uint64_t *out){(void)kv;lane_read(lane);
 if(gen!=stamp_gen)return EFS_ERR_NOT_FOUND;
 *out=swept[ino]>>lane&1;return EFS_OK;}
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *row){
 (void)kv;memset(row,0,sizeof(*row));row->generation=1;row->active_lanes=active;(void)ino;return EFS_OK;}
int efs_meta_get_fence_history(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t auth,struct efs_fence_history *hist){
 (void)kv;assert(gen==1&&auth==EFS_META_FENCE_INODE);hist->count=1;hist->entries[0].epoch=1;hist->entries[0].done=done[ino];return EFS_OK;}
static int host_gc_propose(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t len){
 (void)h;(void)len;uint64_t ino=rd64be(cmd+1);assert(ino&&ino<=N);clock_us+=1000;
 if(cmd[0]==EFS_MD_CMD_TRUNC_SWEEP){uint64_t lanes=rd64be(cmd+17);proposed[group>>1]++;
  for(unsigned l=0;l<64;l++)if(lanes>>l&1){
   assert(efs_raft_shard_group(efs_kv_lane_shard(ino,(uint8_t)l))==group);
   examined[l]++;if(examined[l]>=need)swept[ino]|=1ull<<l;}
  return EFS_OK;}
 if(cmd[0]==EFS_MD_CMD_SWEEP_DONE){uint64_t lanes=rd64be(cmd+17);assert(lanes&&!(lanes&~swept[ino]));done[ino]|=lanes;}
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
'''+s[a:b]+serve+r'''
static int host_ask_leader(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t clen,struct efs_msg_raft_mkfs_reply *rep){
 assert(group==2-hosted&&cmd[0]==EFS_MD_REQ_TRUNC_STAMPS);asks++;
 serving=1;served=&h->g[group>>1];host_trunc_stamps_serve(h,group,cmd,clen,rep);serving=0;
 return rep->rc;}
static int fails;
#define CHECK(c,msg) do{if(!(c)){fprintf(stderr,"K379: %s (hosted group %u, line %d)\n",msg,hosted,__LINE__);fails=1;}}while(0)
static struct fake_server server;static struct efs_raft_host h={.s=&server};
static void reset(unsigned files){
 memset(examined,0,sizeof(examined));memset(swept,0,sizeof(swept));memset(done,0,sizeof(done));memset(retired,0,sizeof(retired));
 for(unsigned i=1;i<=N;i++)pending[i]=i<=files;
 memset(h.g,0,sizeof(h.g));h.snap_batch=0;memset(h.trunc_cursor_len,0,sizeof(h.trunc_cursor_len));
 not_leader=read_index_rc=resync=import_in_read=import_ends_in_read=0;stamp_gen=1;newer=0;need=1;asks=drops=proposed[0]=proposed[1]=0;server.gc_trunc_unswept=0;}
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
  /* stamps of another generation say nothing about this file */
  reset(1);stamp_gen=2;for(unsigned n=0;n<10;n++)pass();
  CHECK(!retired[1]&&!done[1],"stamps of another generation counted");
  /* a lane held by a newer target is not swept, and the held entry is dropped */
  reset(1);newer=3ull&~mine;for(unsigned n=0;n<10;n++)pass();
  CHECK(!retired[1]&&!(done[1]&~mine),"a lane held by a newer target counted as swept");
  CHECK(drops==10&&!proposed[(2-hosted)>>1],"the held entry was not dropped");
  /* a long lane on the other group: the short retry while its cursor moves */
  reset(1);active=3ull&~mine;need=4;
  CHECK(pass().capped,"a moving remote cursor asked for the 1 s idle");
  for(unsigned n=0;n<6;n++)pass();
  CHECK(retired[1]==1,"the long remote lane was not retired");
  active=3;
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

#!/usr/bin/env python3
"""P3-E: execute production GETCHUNKS with deterministic authority/collect seams.
No daemon, payload or remote resource. Optional source path permits baseline runs.
"""
from pathlib import Path
import argparse, os, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('source', nargs='?', type=Path)
parser.add_argument('--expect-pair', action='store_true', help='private candidate dispatch control')
args = parser.parse_args()
s = args.source.read_text() if args.source else csrc.module('raft_host')
a=s.index('void server_raft_host_getchunks(');body=s[a:s.index('\n}',a)+2]
a=s.index('struct host_chunk_stamp {');stamp=s[a:s.index('\n};',a)+3]
code=r'''
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
struct srv {pthread_mutex_t lock;};
struct efs_raft_host {int running;struct srv*s;struct efs_kv*kv;uint64_t obs_getchunks_moved;};
static struct efs_raft_host *g_host;
static int scenario,collects,authorities,scalars,pairs,proofs,phase;
static unsigned observed, fresh;
enum { NORMAL, STAMP, EPOCH, PENDING, FIRST_FAIL, ONLY0, HISTORY,
       SECOND_FAIL, COUNT, GENERATION, OVERFLOW, ALWAYS_MOVED, ONE, ONLY2,
       FIRST_BUSY, SECOND_BUSY, SECOND_PENDING, LANES, LAST_CASE };
#define host_accepting(h) ((h)->running)
static void set_inode_rc(struct efs_msg_inode_reply*out,int rc,int hint){
 (void)rc;out->status=EFS_INODE_RPC_NOT_PRIMARY;out->primary_id=hint;
}
static uint64_t now_ns(void){return 1;}
static struct efs_export *server_export_acquire_locked(struct srv*s,efs_export_id_t id){(void)s;(void)id;return NULL;}
#define server_data_chunk_size(ex) EFS_DEFAULT_CHUNK_SIZE
#define server_export_put(s,ex) ((void)0)
#define host_hosts(h,g) 1
#define host_need_both(n) ((n)[0]=0,(n)[1]=2)
#define host_fwd_getchunks(...) assert(0)
#define host_holds_chunks(m) 1
#define host_txn_coord NULL
#define host_reply_hint(rc,hint) (hint)
#define efs_telemetry_log(...) ((void)0)
static int rc_to_inode_status(int rc){return rc==EFS_OK?EFS_INODE_RPC_OK:rc==EFS_ERR_BUSY?EFS_INODE_RPC_BUSY:EFS_INODE_RPC_ERROR;}
static int prove(uint8_t g){
 assert(g==0||g==2);proofs++;
 if(phase){
  assert(observed&(1u<<g));fresh|=1u<<g;
  if((scenario==FIRST_FAIL&&g==0)||(scenario==SECOND_FAIL&&g==2))return EFS_ERR_IO;
  if((scenario==FIRST_BUSY&&g==0)||(scenario==SECOND_BUSY&&g==2))return EFS_ERR_BUSY;
 }
 return EFS_OK;
}
static int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){
 (void)h;(void)hint;scalars++;return prove(g);
}
static int __attribute__((unused)) host_read_index_pair(struct efs_raft_host*h,uint8_t a,uint8_t b,int*hint){
 (void)h;(void)hint;assert(phase&&a==0&&b==2&&observed==5);pairs++;
 int first=prove(a),second=prove(b);return first?first:second;
}
int efs_meta_get_inode_authority_tx(struct efs_kv*kv,efs_ino_t ino,efs_txn_coord_fn fn,void*ctx,struct efs_meta_row*r,struct efs_fence_history*hist){
 (void)kv;(void)ino;(void)fn;(void)ctx;authorities++;memset(r,0,sizeof(*r));memset(hist,0,sizeof(*hist));r->generation=7;r->content_epoch=1;
 if(scenario==EPOCH&&authorities>=2)r->content_epoch=2;
 if(scenario==LANES&&authorities>=2)r->active_lanes=1; /* a lane first used meanwhile */
 if(scenario==HISTORY&&authorities>=2)memset(hist,1,sizeof(*hist));
 if(scenario==GENERATION&&authorities>=2)r->generation=8;
 return EFS_OK;
}
int efs_txn_pending_recheck(const struct efs_txn_pending*p,efs_txn_coord_fn fn,void*ctx,int*moved){
 (void)p;(void)fn;(void)ctx;*moved=((scenario==PENDING||scenario==OVERFLOW)&&collects==1)||scenario==ALWAYS_MOVED;return EFS_OK;
}
''' + stamp + r'''
static int host_getchunks_collect(struct efs_raft_host*h,efs_ino_t ino,uint32_t start,uint32_t end,uint32_t max,uint32_t cs,const struct efs_meta_row*r,const struct efs_fence_history*hist,struct efs_msg_inode_getchunks_reply*out,struct host_chunk_stamp*st,uint32_t*n,uint32_t*seen,struct efs_txn_pending*pend,uint64_t*t,int*hint,int*fwd){
 (void)h;(void)ino;(void)start;(void)end;(void)max;(void)cs;(void)r;(void)hist;(void)t;(void)hint;(void)fwd;
 collects++;*n=scenario==ONE?1:2;
 if(out){phase=0;fresh=0;}
 if((observed&4)&&!(*seen&4))assert(!host_read_index(h,2,hint));
 *seen|=observed;memset(st,0,2*sizeof(*st));
 if(!out){assert(phase);assert(fresh==observed);}
 if(scenario==STAMP&&collects>=2)st[0].generation=8;
 if(scenario==COUNT&&collects==2)*n=1;
 if(out){out->count=*n;phase=1;}
 if((scenario==PENDING&&collects==1)||scenario==ALWAYS_MOVED)pend->n=1;
 if(scenario==OVERFLOW&&collects==1)pend->overflow=1;
 /* Pending after collect two is covered by the mapping/authority checks;
  * no new early success is permitted. */
 if(scenario==SECOND_PENDING&&!out)pend->n=1;
 return EFS_OK;
}
''' + body + r'''
int main(void){
 struct srv server={.lock=PTHREAD_MUTEX_INITIALIZER};struct efs_raft_host h={.running=1,.s=&server};g_host=&h;
 for(scenario=0;scenario<LAST_CASE;scenario++){
  collects=authorities=scalars=pairs=proofs=phase=0;fresh=0;
  observed=scenario==ONLY0?1:scenario==ONLY2?4:5;
  efs_ino_t ino=4097;
  if(scenario==ONLY2)while(efs_raft_shard_group(efs_kv_inode_shard(ino))!=2)ino++;
  else assert(efs_raft_shard_group(efs_kv_inode_shard(ino))==0);
  struct efs_msg_inode_getchunks_reply out;
  server_raft_host_getchunks(0,ino,0,2,7,&out);
  if(scenario==FIRST_FAIL||scenario==SECOND_FAIL){assert(out.status==EFS_INODE_RPC_ERROR&&collects==1);continue;}
  if(scenario==FIRST_BUSY||scenario==SECOND_BUSY||scenario==ALWAYS_MOVED){
   assert(out.status==EFS_INODE_RPC_BUSY&&collects==4);continue;
  }
  if(scenario==GENERATION){assert(out.status!=EFS_INODE_RPC_OK&&collects==2);continue;}
  assert(out.status==EFS_INODE_RPC_OK);
  if(scenario==NORMAL||scenario==ONLY0||scenario==ONLY2||scenario==SECOND_PENDING)assert(collects==2);
  if(scenario==NORMAL&&EXPECT_PAIR)assert(pairs==1&&scalars==2);
  if(scenario==STAMP||scenario==EPOCH||scenario==HISTORY||scenario==COUNT||scenario==LANES)assert(collects==4);
  if(scenario==PENDING||scenario==OVERFLOW)assert(collects==3);
  if(scenario==ONLY0||scenario==ONLY2)assert(!pairs&&scalars==2);
  if(scenario==ONE)assert(collects==1&&!pairs&&scalars==2);
 }
 puts("GETCHUNKS safety: fresh observed proofs, both failures/BUSY, retry bound, stamps/count/authority, pending/overflow, single-group PASS");
}

'''
with tempfile.TemporaryDirectory(prefix='efs-stage3-getchunks-') as d:
 p=Path(d)/'t.c';p.write_text('#define EXPECT_PAIR %d\n' % args.expect_pair + code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Wno-unused-variable','-Wno-unused-but-set-variable','-Werror','-pthread','-I'+str(root/'include'),str(p),str(root/'src/kv/kv_key.c'),'-o',str(p.with_suffix(''))],check=True,timeout=10)
 print('COMPILE PASS', flush=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=15)

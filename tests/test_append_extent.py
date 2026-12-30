#!/usr/bin/env python3
"""Owner checks captured extent before proposing either reservation path."""
from pathlib import Path
import os,re,shlex,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
s=(root/'src/server/raft_host.c').read_text()
def fn(name):
    m=re.search(r'^static int '+name+r'\([^;]+?\)\n\{',s,re.M)
    return s[m.start():s.index('\n}',m.end())+2]
c=r'''
#include "efs/meta_apply.h"
#include "efs/write_extent.h"
#include "efs/meta_cmd.h"
#include "efs/raft.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct server {pthread_mutex_t lock;};
struct efs_raft_host {struct server *s;struct efs_kv *kv;};
struct host_resize_ctx {struct efs_raft_host *h;int *hint;};
static struct efs_meta_append_ops host_retire_ops;
static uint32_t chunk_size=EFS_CHUNK_SIZE;static int available=1,atomic_path=1,executions,puts;
static uint64_t captured;
static int exec_rc,retire_rc,closed,prune_rc;
static struct efs_export *server_export_acquire_locked(struct server *s,unsigned id){assert(s&&id==1);return available?(struct efs_export*)1:NULL;}
static uint32_t server_data_chunk_size(struct efs_export *e){return e?chunk_size:EFS_DEFAULT_CHUNK_SIZE;}
static void server_export_put(struct server *s,struct efs_export *e){assert(s&&e);puts++;}
static int host_append_authority(struct efs_raft_host *h,int *hint){(void)h;(void)hint;return EFS_OK;}
static void host_need_both(uint8_t groups[2]){groups[0]=0;groups[1]=2;}
static int host_append_session_admit_covered(struct efs_raft_host *h,efs_ino_t ino,const struct efs_opid_req *q,int *hint,uint8_t covered){(void)h;(void)ino;(void)q;(void)hint;assert(covered==5);return EFS_OK;}
int efs_meta_append_result(struct efs_kv *kv,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,uint64_t *off){(void)kv;(void)ino;(void)len;(void)q;(void)off;return EFS_ERR_NOT_FOUND;}
int efs_meta_apply_append_state(struct efs_kv *kv,efs_ino_t ino,uint64_t *wm,uint64_t *frontier,uint32_t *open){(void)kv;(void)ino;(void)frontier;*wm=closed;*open=0;return EFS_OK;}
static void fill_txid(struct efs_raft_host *h,struct efs_txid *t){(void)h;(void)t;}
static int txid_rc;
static int host_txid_on(struct efs_raft_host *h,const struct efs_txn_parts *p,uint32_t shard,struct efs_txid *t){(void)h;(void)p;(void)t;assert(shard==efs_kv_inode_shard(1));return txid_rc;}
int efs_meta_retire_append_barriers(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid *id,const struct efs_txid *tx,const struct efs_meta_append_ops *ops,void *ctx){(void)kv;(void)ino;(void)id;(void)tx;(void)ops;(void)ctx;assert(closed);return retire_rc;}
int efs_meta_append_prune_due(struct efs_kv *kv,efs_ino_t ino){(void)kv;(void)ino;return prune_rc!=0;}
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *row){(void)kv;assert(ino==1);row->generation=7;row->content_epoch=9;return EFS_OK;}
static void wr64be(uint8_t *p,uint64_t v){for(int i=0;i<8;i++)p[i]=(uint8_t)(v>>(56-8*i));}
/* one cleanup page is one command on the inode's group, bound to the row's generation and content epoch */
static int host_propose_wait(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,int *hint){(void)h;(void)hint;
 uint8_t want[25]={EFS_MD_CMD_APPEND_PRUNE_ATOMIC};wr64be(want+1,1);wr64be(want+9,7);wr64be(want+17,9);
 assert(prune_rc&&group==efs_raft_shard_group(efs_kv_inode_shard(1))&&n==sizeof(want)&&!memcmp(cmd,want,sizeof(want)));return prune_rc;}
static int host_txn_coord(void *ctx,const struct efs_txid *tx,uint32_t shard,int *decision){(void)ctx;(void)tx;(void)shard;(void)decision;return EFS_OK;}
int efs_meta_capture_append(struct efs_kv *kv,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,efs_txn_coord_fn coord,void *ctx,struct efs_meta_append_plan *p){(void)kv;(void)ino;(void)len;(void)q;(void)coord;(void)ctx;p->offset=captured;return EFS_OK;}
static int host_append_atomic_eligible(struct efs_raft_host *h,const struct efs_meta_append_plan *p){(void)h;(void)p;return atomic_path;}
static int host_append_execute_atomic(struct efs_raft_host *h,const struct efs_meta_append_plan *p,const struct efs_opid_req *q,int *hint){(void)h;(void)p;(void)q;(void)hint;executions++;return exec_rc;}
static int host_append_execute_batched(struct efs_raft_host *h,const struct efs_meta_append_plan *p,const struct efs_opid_req *q,const struct efs_txid *t,int *hint){(void)t;return host_append_execute_atomic(h,p,q,hint);}
'''+fn('host_append_extent')+fn('host_append_transaction')+r'''
int main(void){
 struct server server={PTHREAD_MUTEX_INITIALIZER};struct efs_raft_host h={.s=&server};struct efs_opid_req q={0};uint64_t off;int hint;
 for(atomic_path=0;atomic_path<=1;atomic_path++){
  for(unsigned geometry=0;geometry<2;geometry++){
   chunk_size=geometry?EFS_CHUNK_SIZE: EFS_MIN_CHUNK_SIZE;
   captured=(uint64_t)UINT32_MAX*chunk_size-4;executions=0;
   assert(host_append_transaction(&h,1,8,&q,&off,&hint)==EFS_ERR_INVAL&&!executions);
   assert(!host_append_transaction(&h,1,4,&q,&off,&hint)&&executions==1&&off==captured);
   captured=UINT64_MAX;executions=0;
   assert(host_append_transaction(&h,1,8,&q,&off,&hint)==EFS_ERR_INVAL&&!executions);
  }
 }
 available=0;captured=100;executions=0;
 assert(!host_append_transaction(&h,1,8,&q,&off,&hint)&&executions==1&&off==100);
 captured=(uint64_t)UINT32_MAX*EFS_DEFAULT_CHUNK_SIZE-4;executions=0;
 assert(host_append_transaction(&h,1,8,&q,&off,&hint)==EFS_ERR_INVAL&&!executions);
 /* K219: STALE (a 5 s scan aborted the step's transaction) is BUSY to the client from each step, and the same
  * identity run again captures, executes and answers the captured offset. */
 available=1;atomic_path=0;chunk_size=EFS_CHUNK_SIZE;captured=200;executions=0;exec_rc=EFS_ERR_STALE;
 assert(host_append_transaction(&h,1,4,&q,&off,&hint)==EFS_ERR_BUSY&&executions==1);
 exec_rc=EFS_OK;off=0;
 assert(!host_append_transaction(&h,1,4,&q,&off,&hint)&&executions==2&&off==200);
 closed=1;retire_rc=EFS_ERR_STALE;
 assert(host_append_transaction(&h,1,4,&q,&off,&hint)==EFS_ERR_BUSY&&executions==2);
 closed=0;prune_rc=EFS_ERR_STALE;
 assert(host_append_transaction(&h,1,4,&q,&off,&hint)==EFS_ERR_BUSY&&executions==2);
 /* K205: no txid on the inode's shard is BUSY and nothing is executed */
 prune_rc=0;txid_rc=EFS_ERR_BUSY;
 assert(host_append_transaction(&h,1,4,&q,&off,&hint)==EFS_ERR_BUSY&&executions==2);
 printf("append owner extent: geometry boundary and overflow refused before atomic/batched reservation; export pin released %d times PASS\n",puts);
}
'''
# Avoid collision with stdio puts.
c=c.replace('executions,puts;', 'executions,export_puts;').replace('puts++;','export_puts++;').replace('PASS\\n",puts);','PASS\\n",export_puts);')
with tempfile.TemporaryDirectory(prefix='efs-append-extent-') as tmp:
    p=Path(tmp)/'t.c';p.write_text(c)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),str(root/'src/common/common.c'),'-o',str(p.with_suffix(''))],check=True,timeout=30)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)

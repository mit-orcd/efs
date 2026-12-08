#!/usr/bin/env python3
"""Actual zero-copy read cannot expose cached bytes after a failed PUT-window wait."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/client/read.c').read_text();a=s.index('static int read_round_check(');b=s.index('\n}',s.index('int efs_client_read_refs(',a))+2
ll = (root/'src/client/efs_fuse/ll_run.c').read_text()
ll = ll[ll.index('#define LL_DATA_DEADLINE_MS'):ll.index('\nvoid ll_write_run(')]
code=r'''
#include "client_internal.h"
#include "efs/write_extent.h"
int efs_chunk_size_valid(uint32_t cs){return cs==131072;}
#include <assert.h>
#include <string.h>
struct efs_client g_client;
static int window_rc,pins,unpins,pulls,ready=1,views,view_rc,leased,pull_rc;
static int rdcache_ready(efs_ino_t n,uint32_t ci,uint32_t len){(void)n;(void)ci;(void)len;return ready;}
static uint64_t now_ms, deadline, used_deadline;
static unsigned view_ms;
int efs_client_rpc_past_deadline(void){return deadline && now_ms >= deadline;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t value){deadline=value;}
static uint64_t stats_now_ms(void){return now_ms;}static unsigned char data[131072];
static __thread efs_ino_t t_seq_ino;static __thread uint64_t t_seq_next;static __thread int t_seq_run;
static uint32_t data_chunk_size(void){return 131072;}
static uint64_t row_epoch,seen;static int opened,refreshed,unpub;
int efs_client_stat_local(efs_ino_t n,struct efs_inode*r)
{(void)n;memset(r,0,sizeof(*r));r->size=262144;r->content_epoch=row_epoch;return EFS_OK;}
int efs_client_data_view(efs_ino_t n,struct efs_inode*r)
{views++;now_ms+=view_ms;used_deadline=deadline;return view_rc ? view_rc : efs_client_stat_local(n,r);}
int efs_client_stage_is_open(efs_ino_t n){(void)n;return leased;}
/* K185: the round check on the refs path. */
int efs_client_epoch_seen(efs_ino_t n,uint64_t *e){(void)n;*e=seen;return EFS_OK;}
int efs_client_ino_has_unpublished_data(efs_ino_t n){(void)n;return unpub;}
void efs_client_map_opened(efs_ino_t n){(void)n;opened++;}
int efs_client_stat_refresh(efs_ino_t n,struct efs_inode *r){(void)n;(void)r;refreshed++;return EFS_OK;}
int efs_client_pull_chunks_range(efs_ino_t n,uint32_t a,uint32_t b){(void)n;(void)a;(void)b;pulls++;return pull_rc;}
static uint64_t map_epoch;
/* K263: conn_pool_size stays 0 here, so every view takes the serial path. */
struct efs_conn *efs_client_rpc_getattr_send(efs_ino_t n,efs_node_id_t *id){(void)n;(void)id;assert(0);return NULL;}
int efs_client_rpc_getattr_recv(efs_ino_t n,efs_node_id_t id,struct efs_conn *c,struct efs_inode *r){(void)n;(void)id;(void)c;(void)r;assert(0);return EFS_ERR_NET;}
uint64_t efs_client_map_open_stamp(efs_ino_t n){(void)n;return 0;}
__thread efs_ino_t efs_client_strict_ino;
int efs_dcache_put_win_wait(efs_ino_t n,uint32_t cs,uint64_t o,uint64_t len){(void)n;assert(cs==131072&&len>0&&o%cs==0);return window_rc;}
int efs_dcache_has(efs_ino_t n,uint32_t ci){(void)n;(void)ci;return 0;}
int efs_export_get_chunk(struct efs_export*e,efs_ino_t n,uint32_t ci,struct efs_chunk_entry*r){(void)e;(void)n;(void)ci;memset(r,0,sizeof(*r));if(map_epoch){r->read_view.count=1;r->read_view.fence_epoch=map_epoch;}return 0;}
void *efs_rdcache_pin(efs_ino_t n,uint32_t ci,uint32_t len,const uint8_t **p){(void)n;(void)ci;(void)len;pins++;*p=data;return data;}
void efs_rdcache_unpin(void*p){assert(p==data);unpins++;}
void efs_client_stage_touch(efs_ino_t n){(void)n;}
static void maybe_prefetch(int pf,efs_ino_t n,uint64_t off,uint64_t end){(void)pf;(void)n;(void)off;(void)end;}
/* W77: multi-chunk refs come from one map snapshot, rechecked after pinning. */
static int snapshots,snap_rc,snap_same=1;
int efs_client_map_snapshot(efs_ino_t n,uint32_t a,uint32_t b,uint64_t *k){(void)n;assert(a<b&&b-a<=EFS_PUB_UNIT_MAX);memset(k,0,(b-a)*sizeof(*k));snapshots++;return snap_rc;}
int efs_client_map_snapshot_same(efs_ino_t n,uint32_t a,uint32_t b,const uint64_t *k){(void)n;(void)a;(void)b;(void)k;return snap_same;}
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/uio.h>
#define EFS_METRIC_SCOPE(x) ((void)0)
#define LL_READ_BUF_MAX (16u << 20)
typedef void *fuse_req_t;
typedef uint64_t fuse_ino_t;
struct fuse_file_info { int unused; };
struct efs_delegation_use { int shared, held; };
static int delegation_error, delegation_shared, delegation_depth;
static unsigned delegation_ms;
static int efs_delegation_enter(struct fuse_file_info *fi, struct efs_delegation_use *use)
{(void)fi;assert(deadline);now_ms+=delegation_ms;if(delegation_error)return delegation_error;
 use->shared=delegation_shared;use->held=1;delegation_depth++;return EFS_OK;}
static void efs_delegation_leave(struct efs_delegation_use *use)
{if(use->held){assert(delegation_depth==1);delegation_depth--;}}
static int efs_rc_to_errno(int rc){return rc ? -EIO : 0;}

static fuse_req_t t_req;
static int err, copies, replies;
static uint64_t copy_deadline;
static int virt_kind(fuse_ino_t ino){(void)ino;return 0;}
static int fuse_odirect_unaligned(struct fuse_file_info *fi, off_t off, size_t n)
{(void)fi;(void)off;(void)n;return 0;}
static efs_ino_t efs_file_ino(struct fuse_file_info *fi, efs_ino_t ino)
{(void)fi;return ino;}
static void fuse_reply_iov(fuse_req_t req,const struct iovec *iov,int n)
{(void)req;assert(n>0&&iov[0].iov_base==data);replies++;}
static void fuse_reply_err(fuse_req_t req,int result){(void)req;err=result;}
static void fuse_reply_buf(fuse_req_t req,const char *buf,size_t n)
{(void)req;(void)buf;assert(n==1);replies++;}
static char *reply_buffer_get(int which,size_t n){(void)which;(void)n;return (char *)data;}
static int efs_fuse_read_ino(fuse_ino_t ino,char *buf,size_t size,off_t off,
                            struct fuse_file_info *fi)
{(void)ino;(void)buf;(void)size;(void)off;(void)fi;copies++;copy_deadline=deadline;return 1;}
'''+s[a:b]+"\n"+ll+r'''
int main(void){struct efs_read_ref refs[2];pthread_mutex_init(&g_client.idx_mu,NULL);memset(refs,0x5a,sizeof(refs));struct efs_read_ref saved[2];memcpy(saved,refs,sizeof(refs));
 assert(efs_client_read_refs(42,0,131072,NULL,2)==EFS_ERR_INVAL&&!pins);
 assert(efs_client_read_refs(42,0,131072,refs,-1)==EFS_ERR_INVAL&&!pins);
 assert(!efs_client_read_refs(42,UINT64_MAX-131071,131072,refs,2)&&!pins);
 assert(!efs_client_read_refs(42,(uint64_t)UINT32_MAX*131072,131072,refs,2)&&!pins);
 ready=0;assert(!efs_client_read_refs(42,0,131072,refs,2)&&!pulls&&!pins);ready=1;
 window_rc=EFS_ERR_BUSY;assert(efs_client_read_refs(42,0,131072,refs,2)==EFS_ERR_BUSY&&!pins&&!memcmp(saved,refs,sizeof(refs)));
 window_rc=EFS_ERR_IO;assert(efs_client_read_refs(42,0,131072,refs,2)==EFS_ERR_IO&&!pins);
 window_rc=1;assert(efs_client_read_refs(42,0,262144,refs,2)==2&&pins==2&&!unpins&&refs[0].data==data&&refs[1].len==131072);for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);assert(unpins==2);
 /* Each aligned cache hit still needs a current size and map. */
 int before=pulls,v0=views,p1=pins;
 assert(efs_client_read_refs(42,0,262144,refs,2)==2&&pulls==before+1&&views==v0+1);
 for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);
 view_rc=EFS_ERR_NET;assert(efs_client_read_refs(42,0,131072,refs,2)==EFS_ERR_NET&&pins==p1+2&&pulls==before+1);
 view_rc=EFS_ERR_NOT_FOUND;leased=1;assert(!efs_client_read_refs(42,0,131072,refs,2)&&pins==p1+2);
 view_rc=EFS_OK;leased=0;pull_rc=EFS_ERR_BUSY;
 assert(efs_client_read_refs(42,0,131072,refs,2)==EFS_ERR_BUSY&&pins==p1+2);
 pull_rc=EFS_OK;
 /* W77: no snapshot, no refs; a snapshot that moved under the pins releases them. */
 int s0=snapshots,u0=unpins,p0=pins;assert(s0>0);
 snap_rc=EFS_ERR_BUSY;assert(!efs_client_read_refs(42,0,262144,refs,2)&&snapshots==s0+1&&pins==p0);snap_rc=EFS_OK;
 snap_same=0;assert(!efs_client_read_refs(42,0,262144,refs,2)&&pins==p0+2&&unpins==u0+2);snap_same=1;
 /* K185: a size older than the newest epoch seen, or a mapping older than
  * the size, releases the pins; the copy path judges and retries. With
  * unpublished data (K195) an old size still releases them, without a refresh;
  * its own older mapping (i==3) stands. */
 for(int i=0;i<4;i++){row_epoch=i<2?0:3;seen=i<2?2:3;map_epoch=i<2?0:2;unpub=i&1;opened=refreshed=0;p0=pins;u0=unpins;
  int got=efs_client_read_refs(42,0,262144,refs,2);
  if(i==3){assert(got==2&&!opened&&!refreshed);for(int j=0;j<2;j++)efs_rdcache_unpin(refs[j].pin);}
  else assert(!got&&pins==p0+2&&unpins==u0+2&&opened==1&&refreshed==(i==0));}
 unpub=0;row_epoch=seen=map_epoch=3;opened=0;assert(efs_client_read_refs(42,0,262144,refs,2)==2&&!opened);for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);
 /* The actual FUSE entry point owns one deadline and preserves the
  * caller's earlier deadline across both fast and copying paths. */
 view_rc=EFS_ERR_NET;deadline=0;now_ms=100;view_ms=200;
 ll_read(NULL,42,131072,0,NULL);
 assert(err==EIO&&!copies&&!replies&&used_deadline==16100&&!deadline);
 view_rc=EFS_OK;snap_same=0;deadline=1000;now_ms=100;err=0;
 ll_read(NULL,42,262144,0,NULL);
 assert(!err&&copies==1&&replies==1&&copy_deadline==1000&&deadline==1000);
 snap_same=1;deadline=350;now_ms=100;view_ms=300;err=0;u0=unpins;p0=pins;
 ll_read(NULL,42,131072,0,NULL);
 assert(err==EIO&&copies==1&&replies==1&&deadline==350&&pins-p0==unpins-u0);
 assert(!delegation_depth&&!efs_client_strict_ino);
 deadline=0;now_ms=100;view_ms=0;delegation_ms=16001;err=0;
 ll_read(NULL,42,131072,0,NULL);
 assert(err==EIO&&copies==1&&!deadline&&!delegation_depth);
 delegation_ms=0;delegation_error=EFS_ERR_IO;err=0;
 ll_read(NULL,42,131072,0,NULL);
 assert(err==EIO&&copies==1&&!deadline&&!delegation_depth);
 delegation_error=0;delegation_shared=1;err=0;
 ll_read(NULL,42,131072,0,NULL);
 assert(!err&&copies==2&&!deadline&&!delegation_depth&&!efs_client_strict_ino);

 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-read-refs-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('read refs: failed PUT-window waits reject cache pins and preserve outputs; successful pins released; aligned cache hits revalidate authority; one-snapshot refs PASS')

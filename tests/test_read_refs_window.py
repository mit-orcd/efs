#!/usr/bin/env python3
"""Actual zero-copy read cannot expose cached bytes after a failed PUT-window wait."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/client/read.c').read_text();a=s.index('/* End of the mapping refresh for a read');b=s.index('\n}',s.index('int efs_client_read_refs(',a))+2
code=r'''
#include "client_internal.h"
#include "efs/write_extent.h"
int efs_chunk_size_valid(uint32_t cs){return cs==131072;}
#include <assert.h>
#include <string.h>
struct efs_client g_client;
static int window_rc,pins,unpins,pulls,ready=1;
static int rdcache_ready(efs_ino_t n,uint32_t ci,uint32_t len){(void)n;(void)ci;(void)len;return ready;}
int efs_client_rpc_past_deadline(void){return 0;}static unsigned char data[131072];
static __thread efs_ino_t t_seq_ino;static __thread uint64_t t_seq_next;static __thread int t_seq_run;
static uint32_t data_chunk_size(void){return 131072;}
static uint64_t row_epoch,seen;static int opened,refreshed,unpub;
int efs_export_get_inode(struct efs_export*e,efs_ino_t n,struct efs_inode*r){(void)e;(void)n;memset(r,0,sizeof(*r));r->size=262144;r->content_epoch=row_epoch;return 0;}
/* K185: the round check on the refs path. */
int efs_client_epoch_seen(efs_ino_t n,uint64_t *e){(void)n;*e=seen;return EFS_OK;}
int efs_client_ino_has_unpublished_data(efs_ino_t n){(void)n;return unpub;}
void efs_client_map_opened(efs_ino_t n){(void)n;opened++;}
int efs_client_stat_refresh(efs_ino_t n,struct efs_inode *r){(void)n;(void)r;refreshed++;return EFS_OK;}
int efs_client_pull_chunks_range(efs_ino_t n,uint32_t a,uint32_t b){(void)n;(void)a;(void)b;pulls++;return EFS_OK;}
static uint64_t map_epoch;static int fresh;int efs_client_map_fresh(efs_ino_t n,uint32_t a,uint32_t b){(void)n;assert(a<b);return fresh;}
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
'''+s[a:b]+r'''
int main(void){struct efs_read_ref refs[2];pthread_mutex_init(&g_client.idx_mu,NULL);memset(refs,0x5a,sizeof(refs));struct efs_read_ref saved[2];memcpy(saved,refs,sizeof(refs));
 assert(efs_client_read_refs(42,0,131072,NULL,2)==EFS_ERR_INVAL&&!pins);
 assert(efs_client_read_refs(42,0,131072,refs,-1)==EFS_ERR_INVAL&&!pins);
 assert(!efs_client_read_refs(42,UINT64_MAX-131071,131072,refs,2)&&!pins);
 assert(!efs_client_read_refs(42,(uint64_t)UINT32_MAX*131072,131072,refs,2)&&!pins);
 ready=0;assert(!efs_client_read_refs(42,0,131072,refs,2)&&!pulls&&!pins);ready=1;
 window_rc=EFS_ERR_BUSY;assert(efs_client_read_refs(42,0,131072,refs,2)==EFS_ERR_BUSY&&!pins&&!memcmp(saved,refs,sizeof(refs)));
 window_rc=EFS_ERR_IO;assert(efs_client_read_refs(42,0,131072,refs,2)==EFS_ERR_IO&&!pins);
 window_rc=1;assert(efs_client_read_refs(42,0,262144,refs,2)==2&&pins==2&&!unpins&&refs[0].data==data&&refs[1].len==131072);for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);assert(unpins==2);
 /* A mapping pulled within the 200 ms freshness window needs no refresh. */
 int before=pulls;fresh=1;assert(efs_client_read_refs(42,0,262144,refs,2)==2&&pulls==before);for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);
 fresh=0;assert(efs_client_read_refs(42,0,262144,refs,2)==2&&pulls==before+1);for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);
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
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-read-refs-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('read refs: failed PUT-window waits reject cache pins and preserve outputs; successful pins released; fresh mapping skips the refresh; one-snapshot refs PASS')

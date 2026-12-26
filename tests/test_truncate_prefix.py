from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1]
s=(root/'src/client/ops.c').read_text();a=s.index('static int resize_file(');f=s[a:s.index('/* K126: the victim tuple',a)]
code=r'''
#include "client_internal.h"
void efs_client_row_floor_raise(efs_ino_t i){(void)i;} /* K485 */
uint64_t efs_export_chunk_rows_left(void){return 0;}
#include <assert.h>
#include <stdlib.h>
#include <string.h>
struct efs_client g_client;
static int getattr_rc,report_rc,setattr_rc,reports,setattrs,getattrs,stale_left,dropped_from=-1,invalidated;
static uint64_t deadline,last_expect[3];
static uint32_t data_chunk_size(void) {return 131072;}
static void now_ns(uint64_t *s,uint32_t *n) {*s=1;*n=0;}
void efs_client_lock_dir(efs_ino_t i) {(void)i;}
void efs_client_unlock_dir(efs_ino_t i) {(void)i;}
int efs_export_get_inode(struct efs_export *e,efs_ino_t i,struct efs_inode *r) {(void)e;(void)i;memset(r,0,sizeof(*r));r->size=3*131072;return 0;}
int efs_client_stat_local(efs_ino_t i,struct efs_inode *r) {return efs_export_get_inode(&g_client.export,i,r);} /* K224 */
int efs_client_stat_refresh(efs_ino_t i,struct efs_inode *r) {(void)i;(void)r;assert(!"warm-cache truncate unexpectedly refreshed");return EFS_ERR_NET;}
int efs_client_report_dirty_ino(efs_ino_t i,int sync) {(void)i;assert(sync);reports++;return report_rc;}
int efs_client_rpc_setattr(efs_export_id_t e,efs_ino_t i,uint32_t mask,uint32_t mode,uid_t uid,gid_t gid,uint64_t size,uint64_t mt,uint32_t mn,uint64_t at,uint32_t an,const uint64_t *ex,struct efs_inode *out) {memcpy(last_expect,ex,sizeof last_expect);(void)e;(void)i;(void)mask;(void)mode;(void)uid;(void)gid;(void)size;(void)mt;(void)mn;(void)at;(void)an;memset(out,0,sizeof(*out));setattrs++;if(stale_left>0){stale_left--;return EFS_ERR_STALE;}return setattr_rc;}
int efs_client_rpc_getattr(efs_export_id_t e,efs_ino_t i,struct efs_inode *out) {(void)e;(void)i;memset(out,0,sizeof(*out));getattrs++;out->revision=100+getattrs;out->content_epoch=7;out->size=42;return getattr_rc;}
uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
int efs_client_rpc_past_deadline(void) {return 0;}
uint64_t efs_request_end_ms(void) {return 0;}
int efs_client_retry_pause(unsigned attempt) {(void)attempt;return EFS_OK;} /* K510: the resend pause, not timed here */
uint64_t efs_wait_now_ms(void) {return 0;}
void efs_export_drop_chunks_from(struct efs_export *e,efs_ino_t i,uint32_t ci) {(void)e;(void)i;dropped_from=(int)ci;}
int efs_export_upsert_inode(struct efs_export *e,const struct efs_inode *r) {(void)e;(void)r;return 0;}
void efs_client_stage_touch(efs_ino_t i) {(void)i;}
static int map_fenced;void efs_client_map_opened(efs_ino_t ino){(void)ino;map_fenced++;} /* K185 */
void efs_rdcache_invalidate(efs_ino_t i,uint32_t ci) {(void)i;(void)ci;invalidated++;}
void efs_dcache_drop_if_clean(efs_ino_t i,uint32_t ci) {(void)i;(void)ci;}
'''+f+r'''
int main(void) {
 pthread_mutex_init(&g_client.idx_mu,NULL);
 /* D25: no tail rewrite (the server's history masks the tail). A failed
  * REPORT of earlier writes sends no SETATTR; a refused SETATTR changes
  * nothing locally. */
 report_rc=EFS_ERR_BUSY;assert(efs_client_truncate(1,100)==EFS_ERR_BUSY);
 assert(reports==1&&!setattrs&&dropped_from<0);
 report_rc=EFS_OK;setattr_rc=EFS_ERR_NET;assert(efs_client_truncate(1,100)==EFS_ERR_NET);
 assert(reports==2&&setattrs==1&&dropped_from<0);
 /* Success: only the SETATTR; the boundary chunk (0) is dropped locally
  * and every chunk from it on is invalidated. */
 assert(!map_fenced);setattr_rc=EFS_OK;assert(!efs_client_truncate(1,100));assert(map_fenced); /* the own truncate fences before publishing */
 assert(setattrs==2&&dropped_from==0&&invalidated==3);
 /* K121: the truncate names what a fresh getattr showed; a refusal (STALE)
  * looks again and resends while the caller has a deadline, and is returned
  * as it is without one. */
 assert(last_expect[0]==100+getattrs&&last_expect[1]==7&&last_expect[2]==42);
 deadline=1;stale_left=2;setattrs=0;getattrs=0;assert(!efs_client_truncate(1,100));
 assert(setattrs==3&&getattrs==3&&last_expect[0]==103);
 deadline=0;stale_left=1;setattrs=0;getattrs=0;assert(efs_client_truncate(1,100)==EFS_ERR_STALE);
 assert(setattrs==1&&getattrs==1);stale_left=0;
 /* All three pre-publication phases can return BUSY. None may update
  * local chunks; GETATTR failure must not submit guarded SETATTR. */
 dropped_from=-1;invalidated=0;reports=0;getattrs=0;setattrs=0;
 report_rc=EFS_ERR_BUSY;
 assert(efs_client_truncate(1,0)==EFS_ERR_BUSY);
 assert(reports==1&&!getattrs&&!setattrs&&dropped_from==-1&&!invalidated);
 report_rc=EFS_OK;getattr_rc=EFS_ERR_BUSY;
 assert(efs_client_truncate(1,0)==EFS_ERR_BUSY);
 assert(getattrs==1&&!setattrs&&dropped_from==-1&&!invalidated);
 getattr_rc=EFS_OK;setattr_rc=EFS_ERR_BUSY;
 assert(efs_client_truncate(1,0)==EFS_ERR_BUSY);
 assert(getattrs==2&&setattrs==1&&dropped_from==-1&&!invalidated);
 setattr_rc=EFS_OK;
 /* Aligned shrink: chunks from size/cs on. */
 invalidated=0;assert(!efs_client_truncate(1,131072));
 assert(dropped_from==1&&invalidated==2);
 /* A grow-only request that meets a larger EOF issues no destructive SETATTR. */
 setattrs=0;assert(!efs_client_extend(1,40) && !setattrs);
 return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)

print("truncate prefix: no tail rewrite; failed report or SETATTR changes nothing PASS")

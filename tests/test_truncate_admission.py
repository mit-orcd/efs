#!/usr/bin/env python3
"""Exercise production FUSE truncate with failed flush and nested deadlines."""
from pathlib import Path
import re,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('efs_fuse')
def fn(name):
 m=re.search(r'^(?:static )?int '+name+r'\([^;]+?\)\n\{',s,re.M)
 return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include "efs/metadata.h"
#include "delegation_fixture.h"
__thread uint64_t efs_client_metadata_seq;
#include <assert.h>
#include <errno.h>
#include <unistd.h>
#include <stdint.h>
typedef uint64_t fuse_ino_t;
struct fuse_file_info {uint64_t fh;};
struct fuse_ctx {uid_t uid;gid_t gid;};
/* K510: a truncate sets no end of its own. The bound is the caller's deadline or the request's end (efs_client_rpc_past_deadline);
 * a spent bound ends the call, and a refusal (BUSY) reaches
 * the caller as EIO (the reply maps it, K541). The K335 "BUSY moves the end to the common
 * 30 s budget" of truncate is no longer in the code: the harness asserts the deadline is never set here. */
static uint64_t deadline,now=1000,seen;
static int flush_rc,stat_rc,truncate_rc,flushes,truncates,access_rc;
#define EFS_WAIT_B_MS 30000u /* progress.h */
static int efs_client_rpc_past_deadline(void) {return deadline&&now>=deadline;}
static int virt_kind(fuse_ino_t ino) {(void)ino;return 0;}
static struct fuse_ctx ctx_one={.uid=1000,.gid=1000};
static const struct fuse_ctx *ll_ctx(void) {return &ctx_one;}
static int check_access(const struct efs_inode *p,uid_t u,gid_t g,int m) {(void)p;(void)u;(void)g;(void)m;return access_rc;}
static int efs_client_stat_refresh(efs_ino_t ino,struct efs_inode *p) {p->ino=ino;p->generation=1;p->mode=0100644;seen=deadline;return stat_rc;}
'''+fn('efs_rc_to_errno')+r'''
static int fuse_kill_privileges(fuse_ino_t i){(void)i;return 0;}
static int efs_append_flush_report(const char *caller,efs_ino_t ino) {(void)caller;(void)ino;flushes++;seen=deadline;return flush_rc;}
static int expire_on_cut; /* the request's end passes while the cut is refused */
static int efs_client_truncate(efs_ino_t ino,uint64_t size) {assert(ino==1&&size==0&&fixture_barriers==1&&efs_client_metadata_seq);truncates++;if(expire_on_cut)deadline=now;return truncate_rc;}
int efs_metadata_local(struct efs_metadata_barrier *b,const struct efs_inode *row){(void)b;(void)row;return EFS_OK;}
int efs_client_stat_open(efs_ino_t i,struct efs_inode *r){(void)i;(void)r;return EFS_ERR_IO;}
static void efs_dcache_truncate_scope(int on) { (void)on; }
static void efs_dcache_truncate_unread(efs_ino_t i, uint64_t n) { (void)i; (void)n; }
'''+fn('efs_fuse_truncate_run')+fn('truncate_same_size_own')+fn('efs_fuse_truncate_ino')+r'''
int main(void) {
 struct fuse_file_info fi={.fh=1};
 /* failed flush: EIO, nothing cut */
 flush_rc=EFS_ERR_IO;deadline=0;
 assert(efs_fuse_truncate_ino(1,0,&fi)==-EIO);
 assert(flushes==1&&!truncates&&!deadline);
 /* success: one cut, and the call sets no bound of its own */
 flush_rc=EFS_OK;
 assert(!efs_fuse_truncate_ino(1,0,&fi));
 assert(truncates==1&&!deadline);
 /* access error on a path truncate (no handle): EACCES before the flush */
 access_rc=-1;int before=flushes;
 assert(efs_fuse_truncate_ino(1,0,NULL)==-EACCES);
 assert(flushes==before&&truncates==1&&!fixture_barriers&&!efs_client_metadata_seq);
 access_rc=0;
 /* nested budget (K510): the caller's bound already spent at entry: EAGAIN, uncut, nothing flushed */
 deadline=1000;before=flushes;int tbefore=truncates;
 assert(efs_fuse_truncate_ino(1,0,&fi)==-EAGAIN);
 assert(flushes==before&&truncates==tbefore&&deadline==1000);
 deadline=0;
 /* refused cut: the truncate returns BUSY, under a spent bound or a live one; truncate() is answered EIO */
 truncate_rc=EFS_ERR_BUSY;expire_on_cut=1;deadline=0;
 assert(efs_fuse_truncate_ino(1,0,&fi)==-EIO);
 expire_on_cut=0;deadline=0;
 assert(!fixture_barriers&&!efs_client_metadata_seq);
 deadline=now+5000;
 assert(efs_fuse_truncate_ino(1,0,&fi)==-EBUSY);
 assert(deadline==now+5000);                          /* the call did not move the caller's bound */
 deadline=0;
 /* the error adapter: BUSY from discovery stays BUSY; EIO stays EIO; a negative size is EINVAL */
 stat_rc=EFS_ERR_BUSY;before=flushes;
 assert(efs_fuse_truncate_ino(1,0,NULL)==-EBUSY);
 assert(flushes==before&&!deadline);
 stat_rc=EFS_ERR_IO;
 assert(efs_fuse_truncate_ino(1,0,NULL)==-EIO);
 stat_rc=EFS_OK;
 assert(efs_fuse_truncate_ino(1,-1,&fi)==-EINVAL);
 /* K510 (STALE at the bound, traced): a refusal the loop no longer resends maps to EIO at the errno adapter and at
 * the truncate(2) reply, not to a retry or a silent success */
 assert(efs_rc_to_errno(EFS_ERR_STALE)==-EIO);
 truncate_rc=EFS_ERR_STALE;assert(efs_fuse_truncate_ino(1,0,&fi)==-EIO);truncate_rc=EFS_OK;
 /* a flush BUSY is not a cut: no truncate follows */
 flush_rc=EFS_ERR_BUSY;before=truncates;
 assert(efs_fuse_truncate_ino(1,0,&fi)==-EBUSY);
 assert(truncates==before&&!deadline);
 /* the truncate's own AGAIN passes through, and the barrier and the sequence are cleared */
 flush_rc=EFS_OK;truncate_rc=EFS_ERR_AGAIN;
 assert(efs_fuse_truncate_ino(1,0,&fi)==-EAGAIN);
 assert(!deadline&&!fixture_barriers&&!efs_client_metadata_seq);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-truncate-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'tests'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
print('truncate admission: failed flush, access error, nested budget and expired refusal PASS')

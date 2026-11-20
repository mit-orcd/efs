#!/usr/bin/env python3
"""Execute FUSE CREATE/MKDIR/SYMLINK with differing creator and parent groups."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import csrc

root = Path(__file__).resolve().parents[1]
s = csrc.module('efs_fuse')
def fn(name):
    m = re.search(r'^(?:static )?[^\n;]*\b' + name + r'\([^;]+?\)\n\{', s, re.M)
    return s[m.start():s.index('\n}', m.end()) + 2] if m else ''
code = r'''
#include <efs/metadata.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
typedef uint64_t fuse_ino_t;
struct fuse_ctx {uid_t uid;gid_t gid;};
struct fuse_file_info {int flags;};
static struct fuse_ctx creator={1001,2001};
static int has_context=1;
static int symlink_write_rc, symlink_report_rc, symlink_truncate_rc;
static int create_rc, lookup_rc=EFS_OK, fallback_opens, fallback_rc, fallback_flags;
static const struct fuse_ctx *ll_ctx(void){return has_context?&creator:NULL;}
static mode_t parent_mode,captured_mode;
static uid_t captured_uid;
static gid_t captured_gid;
static struct {uint64_t export_id;} g_client={1};
struct request {struct efs_inode inode;int complete,result,attempted;uint64_t generation;struct {struct {struct {uint64_t seq;} id;} q;} wire;};
struct efs_pending_create {struct request request;};
static int open_acquired,stage_rc,releases;
static int check_dir_wx(const struct efs_inode *p){(void)p;return 0;}
static int efs_client_stat_refresh(efs_ino_t ino,struct efs_inode *p){memset(p,0,sizeof(*p));p->ino=ino;p->mode=parent_mode;p->gid=3001;return EFS_OK;}
static struct efs_pending_create *efs_pending_create_alloc(void){return calloc(1,sizeof(struct efs_pending_create));}
static void efs_pending_create_free(struct efs_pending_create *p){free(p);}
static void efs_pending_create_queue(struct efs_pending_create *p){free(p);}
static void capture(mode_t mode,uid_t uid,gid_t gid){captured_mode=mode;captured_uid=uid;captured_gid=gid;}
static int efs_fuse_create_begin_wait(struct request *r,efs_ino_t p,const char *name,mode_t mode,uid_t uid,gid_t gid){(void)p;(void)name;capture(mode,uid,gid);open_acquired=0;r->complete=1;r->result=create_rc;r->generation=1;r->inode.ino=42;return create_rc;}
static int efs_fuse_create_resume_wait(struct request *r){(void)r;return EFS_OK;}
static int efs_client_create_stage_open_result(struct request *r){(void)r;assert(open_acquired);return stage_rc;}
static int efs_fuse_release_ino(fuse_ino_t ino,struct fuse_file_info *fi){(void)fi;assert(ino==42);releases++;open_acquired=0;return 0;}
static int efs_client_create_reset(struct request *r){(void)r;return EFS_OK;}
static int efs_client_create_cancel(struct request *r){(void)r;return EFS_OK;}
static int efs_client_rpc_lookup(uint64_t ex,efs_ino_t p,const char*n,struct efs_inode*out){(void)ex;(void)p;(void)n;if(out){out->ino=42;out->mode=S_IFDIR|0755;}return lookup_rc;}
static int __attribute__((unused)) efs_client_truncate(efs_ino_t ino,uint64_t size){(void)ino;(void)size;return symlink_truncate_rc;}
static int __attribute__((unused)) efs_fuse_open_ino(fuse_ino_t ino,struct fuse_file_info *fi){assert(ino==42);fallback_opens++;fallback_flags=fi->flags;return fallback_rc;}
static int efs_file_open(struct fuse_file_info *fi,efs_ino_t ino){(void)fi;(void)ino;return 0;}
static void efs_file_close(struct fuse_file_info *fi){(void)fi;}
static void fuse_fi_direct_io(struct fuse_file_info *fi){(void)fi;}
static int efs_open_acquire_fileid(efs_ino_t ino,uint64_t gen){(void)ino;(void)gen;return EFS_OK;}
static int efs_open_acquire_created(efs_ino_t ino,uint64_t gen,uint64_t token,int *handoff){(void)ino;(void)gen;(void)token;*handoff=1;open_acquired=1;return EFS_OK;}
static int efs_client_create_result(efs_ino_t p,const char *name,mode_t mode,uid_t uid,gid_t gid,int flags,efs_ino_t *out){(void)p;(void)name;(void)flags;capture(mode,uid,gid);if(create_rc)return create_rc;*out=42;return EFS_OK;}
static int efs_client_create_result_inode(efs_ino_t p,const char *name,mode_t mode,uid_t uid,gid_t gid,int flags,efs_ino_t *out,struct efs_inode *created){int rc=efs_client_create_result(p,name,mode,uid,gid,flags,out);if(created){memset(created,0,sizeof(*created));if(!rc){created->ino=*out;created->mode=mode;created->uid=uid;created->gid=gid;}}return rc;}
static int efs_client_write(efs_ino_t ino,uint64_t off,size_t n,const void *data){(void)ino;(void)off;(void)n;(void)data;return symlink_write_rc;}
static int efs_client_report_dirty_ino(efs_ino_t ino,int all){(void)ino;(void)all;return symlink_report_rc;}
''' + '\n'.join(fn(n) for n in ['efs_create_credentials','efs_rc_to_errno','fuse_stat_errno','fuse_create_errno','efs_fuse_create_at','efs_fuse_mkdir_at','efs_fuse_symlink_at']) + r'''
static void check_all(int setgid,int context){
 parent_mode=S_IFDIR|0777|(setgid?S_ISGID:0);has_context=context;
 gid_t expected_gid=setgid?3001:(context?2001:0);uid_t expected_uid=context?1001:0;
 struct fuse_file_info fi={0};efs_ino_t ino=0;
 assert(!efs_fuse_create_at(1,"file",0640,&fi,&ino,NULL));
 assert(captured_gid==expected_gid && captured_uid==expected_uid && captured_mode==(S_IFREG|0640));
 assert(!efs_fuse_mkdir_at(1,"dir",0750,&ino,NULL));
 assert(captured_gid==expected_gid && captured_uid==expected_uid && captured_mode==(S_IFDIR|0750|(setgid?S_ISGID:0)));
 assert(!efs_fuse_symlink_at("file",1,"link",&ino));
 assert(captured_gid==expected_gid && captured_uid==expected_uid && captured_mode==(S_IFLNK|0777));
}
int main(void){
 check_all(1,1);check_all(0,1);check_all(1,0);check_all(0,0);
 struct fuse_file_info fi={0};efs_ino_t ino=999;
 stage_rc=EFS_ERR_BUSY;assert(efs_fuse_create_at(1,"stage-refused",0640,&fi,&ino,NULL)==-EBUSY&&releases==1&&!open_acquired);stage_rc=0;
 symlink_write_rc=EFS_ERR_BUSY;
 assert(efs_fuse_symlink_at("file",1,"refused-write",&ino)==-EBUSY && ino==999);
 symlink_write_rc=0;symlink_report_rc=EFS_ERR_IO;
 assert(efs_fuse_symlink_at("file",1,"refused-report",&ino)==-EIO && ino==999);
 symlink_report_rc=0;
 int errors[]={EFS_ERR_QUOTA,EFS_ERR_NOMEM,EFS_ERR_BUSY,EFS_ERR_NET,EFS_ERR_IO};
 int expected[]={-ENOSPC,-ENOMEM,-EBUSY,-EIO,-EIO};
 for(unsigned i=0;i<sizeof(errors)/sizeof(errors[0]);i++) {
  symlink_write_rc=errors[i];
  assert(efs_fuse_symlink_at("file",1,"target-failure",&ino)==expected[i] && ino==999);
  symlink_write_rc=0;symlink_report_rc=errors[i];
  assert(efs_fuse_symlink_at("file",1,"publish-failure",&ino)==expected[i] && ino==999);
  symlink_report_rc=0;symlink_truncate_rc=errors[i];
  assert(efs_fuse_symlink_at("",1,"empty-failure",&ino)==expected[i] && ino==999);
  symlink_truncate_rc=0;
 }
 create_rc=EFS_ERR_EXIST;
 assert(efs_fuse_mkdir_at(1,"raced",0755,&ino,NULL)==-EEXIST && ino==999);
 /* A non-exclusive CREATE racing an existing file delegates to protected
  * ordinary OPEN. It neither stages a fictitious CREATE row nor opens twice. */
 parent_mode=S_IFDIR|0777;fi.flags=O_CREAT|O_WRONLY|O_TRUNC;
 struct efs_inode created={.ino=999};ino=999;
 assert(!efs_fuse_create_at(1,"existing",0640,&fi,&ino,&created));
 assert(ino==42 && !created.ino && fallback_opens==1 && fallback_flags==fi.flags);
 fallback_rc=-EACCES;ino=999;
 assert(efs_fuse_create_at(1,"denied-existing",0640,&fi,&ino,&created)==-EACCES);
 assert(ino==999 && !created.ino && fallback_opens==2);
 fi.flags|=O_EXCL;fallback_rc=0;
 assert(efs_fuse_create_at(1,"exclusive",0640,&fi,&ino,&created)==-EEXIST && fallback_opens==2);
 create_rc=EFS_ERR_BUSY;
 assert(efs_fuse_mkdir_at(1,"raced",0755,&ino,NULL)==-EBUSY && ino==999);
 create_rc=EFS_ERR_QUOTA;
 assert(efs_fuse_mkdir_at(1,"raced",0755,&ino,NULL)==-ENOSPC && ino==999);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-create-credentials-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-D_GNU_SOURCE','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('FUSE creation credentials: parent setgid inheritance, directory-only bit, distinct caller groups internal context refused mkdir verdicts and protected existing-file OPEN fallback PASS')

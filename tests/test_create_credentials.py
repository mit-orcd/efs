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
#include <efs/tmpdir.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>
#include <unistd.h>
typedef uint64_t fuse_ino_t;
struct fuse_ctx {uid_t uid;gid_t gid;};
struct fuse_file_info {int flags;};
static struct fuse_ctx creator={1001,2001};
static int has_context=1;
static int symlink_rc, symlink_calls, readlink_rc;
static int exist_first, creates, unrecorded, unseen;static unsigned round_ms;
static int create_rc, lookup_rc=EFS_OK, fallback_opens, fallback_rc, fallback_flags;
static const struct fuse_ctx *ll_ctx(void){return has_context?&creator:NULL;}
static mode_t parent_mode,captured_mode;
static uid_t captured_uid;
static gid_t captured_gid;
static struct {uint64_t export_id;} g_client={1};
struct request {struct efs_inode inode;int complete,result,attempted,revoked,active;uint64_t generation;struct {struct {struct {uint64_t seq;} id;} q;} wire;};
struct efs_pending_create {struct request request;};
static int open_acquired,stage_rc,acq_rc,deleg_rc,releases;
static int check_dir_wx(const struct efs_inode *p){(void)p;return 0;}
static int efs_client_stat_refresh(efs_ino_t ino,struct efs_inode *p){memset(p,0,sizeof(*p));p->ino=ino;p->mode=parent_mode;p->gid=3001;return EFS_OK;}
static int slot_rc;static uint64_t slot_deadline;
static int efs_pending_create_alloc(uint64_t d,struct efs_pending_create **p){slot_deadline=d;*p=slot_rc?NULL:calloc(1,sizeof(struct efs_pending_create));return slot_rc?slot_rc:*p?0:-1;}
static void efs_pending_create_free(struct efs_pending_create *p){free(p);}
static void efs_pending_create_queue(struct efs_pending_create *p){free(p);}
static int settles;static uint64_t settle_deadline;static void efs_pending_create_settle(struct efs_pending_create *p,uint64_t d){settles++;settle_deadline=d;free(p);}
static void capture(mode_t mode,uid_t uid,gid_t gid){captured_mode=mode;captured_uid=uid;captured_gid=gid;}
static uint64_t deadline,clock_ms;static unsigned pauses,pause_max,pause_first;static uint64_t stats_now_ms(void){return clock_ms;}
static int fake_usleep(unsigned us){if(!pauses)pause_first=us;pauses++;if(us>pause_max)pause_max=us;clock_ms+=us/1000;return 0;}
#define usleep fake_usleep
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int efs_fuse_create_begin_wait(struct request *r,efs_ino_t p,const char *name,mode_t mode,uid_t uid,gid_t gid){(void)p;(void)name;assert(deadline==30000);capture(mode,uid,gid);open_acquired=0;int rc=create_rc;if(exist_first){exist_first--;rc=EFS_ERR_EXIST;}creates++;assert(creates<2000);clock_ms+=round_ms;r->complete=!unrecorded;r->result=rc;r->generation=1;r->inode.ino=42;return rc;}
static int efs_fuse_create_resume_wait(struct request *r){(void)r;return EFS_OK;}
static int efs_client_create_stage_open_result(struct request *r){(void)r;assert(open_acquired);return stage_rc;}
static int efs_fuse_release_ino(fuse_ino_t ino,struct fuse_file_info *fi){(void)fi;assert(ino==42);releases++;open_acquired=0;return 0;}
static int efs_client_create_reset(struct request *r){(void)r;return EFS_OK;}
static int efs_client_create_cancel(struct request *r){(void)r;return EFS_OK;}
/* K372 (b): the abandon exchange; the cases here complete the create, so it is not reached (stub). */
static int efs_client_create_abandon(struct request *r,uint64_t end){(void)r;(void)end;return EFS_ERR_IO;}
static int efs_client_rpc_lookup(uint64_t ex,efs_ino_t p,const char*n,struct efs_inode*out){(void)ex;(void)p;(void)n;if(unseen){unseen--;return EFS_ERR_NOT_FOUND;}if(out){out->ino=42;out->mode=S_IFDIR|0755;}return lookup_rc;}
static int __attribute__((unused)) efs_fuse_open_ino(fuse_ino_t ino,struct fuse_file_info *fi){assert(ino==42);fallback_opens++;fallback_flags=fi->flags;return fallback_rc;}
static int efs_file_open(struct fuse_file_info *fi,efs_ino_t ino){(void)fi;(void)ino;return 0;}
static void efs_file_close(struct fuse_file_info *fi){(void)fi;}
static void fuse_fi_direct_io(struct fuse_file_info *fi){(void)fi;}
static int efs_open_acquire_fileid(efs_ino_t ino,uint64_t gen){(void)ino;(void)gen;return EFS_OK;}
static void efs_open_call_begin(void *call) { assert(!call); }
static int efs_open_attach_delegation(efs_ino_t ino,struct fuse_file_info *fi)
{ assert(ino==42 && fi && open_acquired); return deleg_rc; }
static int efs_open_acquire_created(efs_ino_t ino,uint64_t gen,uint64_t token,int *handoff){(void)ino;(void)gen;(void)token;if(acq_rc)return acq_rc;*handoff=1;open_acquired=1;return EFS_OK;}
static int efs_client_create_result(efs_ino_t p,const char *name,mode_t mode,uid_t uid,gid_t gid,int flags,efs_ino_t *out){(void)p;(void)name;(void)flags;capture(mode,uid,gid);if(create_rc)return create_rc;*out=42;return EFS_OK;}
static int efs_client_create_result_inode(efs_ino_t p,const char *name,mode_t mode,uid_t uid,gid_t gid,int flags,efs_ino_t *out,struct efs_inode *created){int rc=efs_client_create_result(p,name,mode,uid,gid,flags,out);if(created){memset(created,0,sizeof(*created));if(!rc){created->ino=*out;created->mode=mode;created->uid=uid;created->gid=gid;}}return rc;}
static int efs_client_symlink_result(efs_ino_t p,const char *name,const uint8_t *target,uint32_t len,uid_t uid,gid_t gid,efs_ino_t *out){(void)p;(void)name;assert(len&&len<EFS_MAX_PATH&&!memchr(target,0,len));capture(S_IFLNK|0777,uid,gid);symlink_calls++;if(symlink_rc)return symlink_rc;*out=42;return EFS_OK;}
static int efs_client_rpc_readlink(uint64_t ex,efs_ino_t ino,uint8_t *target,uint32_t *length){assert(ex==1&&ino==42&&*length>=4095);if(readlink_rc)return readlink_rc;memset(target,'t',4095);*length=4095;return EFS_OK;}
''' + '\n'.join(fn(n) for n in ['efs_create_credentials','efs_rc_to_errno','fuse_stat_errno','fuse_eio_line','fuse_create_eio_note','fuse_stat_errno_create','fuse_open_step_errno','fuse_create_errno','fuse_create_wait_errno','k406_unfound_log','efs_fuse_create_at','efs_fuse_mkdir_at','efs_fuse_symlink_at','efs_fuse_readlink_ino']) + r'''
static void check_all(int setgid,int context){
 parent_mode=S_IFDIR|0777|(setgid?S_ISGID:0);has_context=context;
 gid_t expected_gid=setgid?3001:(context?2001:0);uid_t expected_uid=context?1001:0;
 struct fuse_file_info fi={0};efs_ino_t ino=0;
 assert(!efs_fuse_create_at(1,"file",0640,&fi,&ino,NULL)&&!deadline); /* K184: one budget around both waits, restored */
 assert(captured_gid==expected_gid && captured_uid==expected_uid && captured_mode==(S_IFREG|0640));
 assert(!settles||settle_deadline==30000);int before=settles;
 assert(!efs_fuse_create_at(1,"node",0640,NULL,&ino,NULL)&&settles==before+1&&settle_deadline==30000); /* K192: mknod */
 assert(!efs_fuse_mkdir_at(1,"dir",0750,&ino,NULL));
 assert(captured_gid==expected_gid && captured_uid==expected_uid && captured_mode==(S_IFDIR|0750|(setgid?S_ISGID:0)));
 assert(!efs_fuse_symlink_at("file",1,"link",&ino));
 assert(captured_gid==expected_gid && captured_uid==expected_uid && captured_mode==(S_IFLNK|0777));
}
int main(void){
 check_all(1,1);check_all(0,1);check_all(1,0);check_all(0,0);
 struct fuse_file_info fi={0};efs_ino_t ino=999;
 /* K192: no slot by the caller's deadline is the create path's BUSY; the deadline is left as it was */
 slot_rc=EFS_ERR_BUSY;deadline=10;
 assert(efs_fuse_create_at(1,"full",0640,&fi,&ino,NULL)==-EIO&&slot_deadline==10&&deadline==10&&ino==999);
 slot_rc=EFS_ERR_NOMEM;deadline=0;
 assert(efs_fuse_create_at(1,"no-memory",0640,NULL,&ino,NULL)==-ENOMEM&&slot_deadline==30000&&!deadline&&ino==999);
 slot_rc=0;
 stage_rc=EFS_ERR_BUSY;assert(efs_fuse_create_at(1,"stage-refused",0640,&fi,&ino,NULL)==-EIO&&releases==1&&!open_acquired);stage_rc=0;
 /* K470: the file exists once created, so a later step of the open that gets no answer is EIO, never EBUSY. */
 acq_rc=EFS_ERR_BUSY;assert(efs_fuse_create_at(1,"acquire-busy",0640,&fi,&ino,NULL)==-EIO&&!open_acquired);acq_rc=0;
 deleg_rc=EFS_ERR_BUSY;assert(efs_fuse_create_at(1,"delegation-busy",0640,&fi,&ino,NULL)==-EIO&&releases==2&&!open_acquired);deleg_rc=0;
 int errors[]={EFS_ERR_QUOTA,EFS_ERR_NOMEM,EFS_ERR_BUSY,EFS_ERR_NET,EFS_ERR_IO};
 int expected[]={-ENOSPC,-ENOMEM,-EBUSY,-EIO,-EIO};
 for(unsigned i=0;i<sizeof(errors)/sizeof(errors[0]);i++) {
  symlink_rc=errors[i];
  assert(efs_fuse_symlink_at("file",1,"atomic-failure",&ino)==expected[i] && ino==999);
  char out[4]="zzz";readlink_rc=errors[i];
  assert(efs_fuse_readlink_ino(42,out,sizeof(out))==expected[i]&&!strcmp(out,"zzz"));
 }
 symlink_rc=readlink_rc=0;
 int before=symlink_calls;
 assert(efs_fuse_symlink_at("",1,"empty",&ino)==-ENOENT&&ino==999&&symlink_calls==before);
 char target[EFS_MAX_PATH+1];memset(target,'x',sizeof(target));target[EFS_MAX_PATH]=0;
 assert(efs_fuse_symlink_at(target,1,"oversized",&ino)==-ENAMETOOLONG&&symlink_calls==before);
 target[EFS_MAX_PATH-1]=0;
 assert(!efs_fuse_symlink_at(target,1,"maximum",&ino)&&ino==42&&symlink_calls==before+1);
 char out[EFS_MAX_PATH+1];memset(out,'z',sizeof(out));
 assert(!efs_fuse_readlink_ino(42,out,sizeof(out))&&out[4094]=='t'&&out[4095]==0&&out[4096]=='z');
 memset(out,'z',sizeof(out));assert(!efs_fuse_readlink_ino(42,out,4)&&!strcmp(out,"ttt")&&out[4]=='z');
 assert(!efs_fuse_readlink_ino(42,out,1)&&out[0]==0);
 assert(efs_fuse_readlink_ino(42,out,0)==-EINVAL);
 ino=999;
#if EFS_FAULTS
 char marker[4096];assert(efs_tmp_path(marker,sizeof(marker),"efs-symlink-refusal-XXXXXX")<(int)sizeof(marker));int fd=mkstemp(marker);assert(fd>=0);close(fd);
 assert(!setenv("EFS_FAULT_SYMLINK_CREATE_FILE",marker,1));before=symlink_calls;
 assert(efs_fuse_symlink_at("file",1,"soak-symlink-fault",&ino)==-EBUSY&&ino==999&&symlink_calls==before);
 assert(access(marker,F_OK)==-1&&errno==ENOENT);
 assert(!efs_fuse_symlink_at("file",1,"soak-symlink-fault",&ino)&&ino==42&&symlink_calls==before+1);
 unsetenv("EFS_FAULT_SYMLINK_CREATE_FILE");ino=999;
#endif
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
 /* K406: EXIST, then the name is gone at the lookup: create again, never EEXIST without O_EXCL. */
 fi.flags=O_CREAT|O_WRONLY;create_rc=EFS_OK;lookup_rc=EFS_ERR_NOT_FOUND;exist_first=1;creates=0;ino=999;
 assert(!efs_fuse_create_at(1,"gone",0640,&fi,&ino,&created));
 assert(creates==2 && ino==42 && created.ino==42 && fallback_opens==2);
 /* A lookup that fails for another reason keeps its own errno. */
 lookup_rc=EFS_ERR_BUSY;exist_first=1;creates=0;ino=999;
 assert(efs_fuse_create_at(1,"refused",0640,&fi,&ino,&created)==-EBUSY && creates==1 && ino==999);
 clock_ms=0;
 /* O_EXCL and mknod keep EEXIST. */
 lookup_rc=EFS_ERR_NOT_FOUND;create_rc=EFS_ERR_EXIST;creates=0;
 assert(efs_fuse_create_at(1,"node",0640,NULL,&ino,NULL)==-EEXIST && creates==1);
 fi.flags|=O_EXCL;
 assert(efs_fuse_create_at(1,"excl",0640,&fi,&ino,&created)==-EEXIST && creates==2);
 /* A name the server calls existing and no lookup finds: the first new create is immediate, later rounds
  * pause 1 to 64 ms, and the 30 s budget ends EIO. */
 fi.flags=O_CREAT|O_WRONLY;lookup_rc=EFS_ERR_NOT_FOUND;create_rc=EFS_ERR_EXIST;creates=pauses=0;clock_ms=0;ino=999;
 assert(efs_fuse_create_at(1,"ghost",0640,&fi,&ino,&created)==-EIO && ino==999);
 assert(pause_first==1000 && pause_max==64000 && pauses+2==(unsigned)creates && creates<500);
 /* The budget ending inside a create round still ends EIO. */
 clock_ms=0;round_ms=20000;creates=0;
 assert(efs_fuse_create_at(1,"slow-ghost",0640,&fi,&ino,&created)==-EIO && creates<=3);round_ms=0;
 /* EXIST without a recorded verdict and no such name: unknown outcome, one create, never ENOENT or EEXIST. */
 clock_ms=0;unrecorded=1;creates=pauses=0;
 assert(efs_fuse_create_at(1,"unproven",0640,&fi,&ino,&created)==-EIO && creates==1 && pauses==7);
 /* ... and one that becomes visible within those pauses is opened. */
 lookup_rc=EFS_OK;unseen=3;creates=pauses=0;clock_ms=0;{int opens=fallback_opens;
 assert(!efs_fuse_create_at(1,"own-late",0640,&fi,&ino,&created)&&creates==1&&pauses==3&&fallback_opens==opens+1);}
 unrecorded=0;ino=999;created.ino=0;
 clock_ms=0;lookup_rc=EFS_OK;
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
    for faults in (0,1):
        subprocess.run(['cc','-DEFS_FAULTS='+str(faults),'-O2','-Wall','-Wextra','-Werror','-D_GNU_SOURCE','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
        subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('FUSE atomic symlink targets/readlink bounds and pre-create fault control; creation credentials: parent setgid inheritance, directory-only bit, distinct caller groups internal context refused mkdir verdicts and protected existing-file OPEN fallback PASS')

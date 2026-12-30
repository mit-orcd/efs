#!/usr/bin/env python3
"""Actual FUSE callbacks: flock follows the kernel open-description release."""
from pathlib import Path
import os, shlex, subprocess, tempfile, json, hashlib
from sanitize_env import cflags,wrap
import re
import csrc
root = Path(__file__).resolve().parents[1]
source = csrc.module('efs_fuse')
def function(name):
    text=Path(os.environ['EFS_U4_RELEASE_SOURCE']).read_text() if name=='efs_fuse_release_ino' and os.environ.get('EFS_U4_RELEASE_SOURCE') else source
    match = re.search(r'(?:static )?int '+name+r'\([^;]*?\)\n\{', text)
    assert match, name
    a = match.start()
    return text[a:text.index('\n}', a)+2]+'\n'
code = r'''
#include "efs/protocol.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/file.h>
typedef uint64_t fuse_ino_t;
struct fuse_file_info {uint64_t fh,lock_owner;unsigned flock_release;};
static struct {efs_ino_t ino;} efs_last_unknown_report;
/* This fixture uses a clean description with no failed shared write. */
struct efs_wait_scope { int active; };
static int efs_delegation_shared_write_failed(struct fuse_file_info *fi, struct efs_wait_scope *s)
{ assert(fi && !s->active); return 0; }
static void efs_wait_scope_leave(struct efs_wait_scope *s){assert(!s->active);}
static int efs_client_other_cluster(void){return 0;}
static uint64_t efs_delegation_flush_begin(struct fuse_file_info *fi){assert(fi);return 0;}
static void efs_delegation_flush_unknown(struct fuse_file_info *fi,uint64_t cookie){(void)fi;(void)cookie;assert(0);}
struct efs_file_handle{efs_ino_t ino;uint64_t flock_owner;int flock_owner_known,read_only;};
static struct efs_file_handle description;
static int efs_delegation_detach(struct fuse_file_info *fi){assert(fi);return EFS_OK;}
static struct efs_file_handle*efs_file_handle(const struct fuse_file_info*f){description.ino=f?f->fh:0;return f?&description:NULL;}
static struct {unsigned export_id;uint64_t flock_token;} g_client={1,1234};
static pthread_mutex_t edge=PTHREAD_MUTEX_INITIALIZER;
static unsigned requests,closed,last,holds,evicts,logged,old_takes;
static int reply;
static uint32_t operation;
static uint64_t owner;
static efs_ino_t efs_file_ino(const struct fuse_file_info*f,efs_ino_t fallback){return f?f->fh:fallback;}
static int virt_kind(efs_ino_t i){(void)i;return 0;}
static void efs_file_close(struct fuse_file_info*f){(void)f;closed++;}
static void efs_client_note_meta_change(unsigned i){(void)i;}
static pthread_mutex_t *open_edge_mu(efs_ino_t i){assert(i==4097);return &edge;}
static void efs_open_give_back_try(efs_ino_t i){(void)i;}static void efs_open_give_back_done(void){}
static int efs_close_note(efs_ino_t i,int*leased){assert(i==4097);*leased=1;return last;}
static int efs_open_release_pending(efs_ino_t i){assert(i==4097);holds++;return 0;}
static void efs_client_stage_evict_ino(efs_ino_t i){assert(i==4097);evicts++;}
#define CLOSE_ADMIT_SPINS 250u
static int usleep(unsigned u){(void)u;return 0;}
void efs_client_opid_wait(unsigned max_ms){usleep(max_ms*1000u);}
static int efs_client_rpc_past_deadline(void){return 0;}
static uint64_t efs_client_rpc_deadline_ms(void){return 0;}
static uint64_t stats_now_ms(void){return 0;}
static void efs_client_rpc_set_deadline_ms(uint64_t d){(void)d;}
static uint64_t efs_client_opid_sig(void){return 0;}
static int efs_client_busy_retry_take(void){return 0;}
static void efs_client_opid_wait_changed(uint64_t s,unsigned m){(void)s;(void)m;}
static int efs_open_close_unadmitted(efs_ino_t i){(void)i;return 0;}
static int efs_wb_inode_stalled(efs_ino_t i){(void)i;return 0;}
static int efs_append_flush_report(const char*c,efs_ino_t i){(void)c;(void)i;return EFS_OK;}
static int efs_file_sync_error(struct fuse_file_info*f,efs_ino_t i,int stalled,int rc){(void)f;(void)i;(void)stalled;return rc;}
static int efs_file_sync_error_detail(struct fuse_file_info*f,efs_ino_t i,int stalled,int rc,int *wb){*wb=0;(void)f;(void)i;(void)stalled;return rc;}
static void efs_fuse_log_err(const char*w,int rc,efs_ino_t i,uint64_t o,size_t n,const char*p){(void)w;(void)rc;(void)i;(void)o;(void)n;(void)p;logged++;}
static int efs_client_rpc_flock(unsigned ex,efs_ino_t i,uint32_t op,uint64_t who){assert(ex==1 && i==4097);requests++;operation=op;owner=who;return reply;}
/* Ownership/barrier behavior is exercised by test_u4_wait_close; this
 * callback test checks descriptor owner and flags at that interface. */
static int efs_open_flock_release_locked(efs_ino_t i,uint64_t who){assert(pthread_mutex_trylock(&edge)==EBUSY);return efs_client_rpc_flock(g_client.export_id,i,EFS_FLOCK_UN,who);}
static int open_flock_unlock_locked(efs_ino_t i,uint64_t who){assert(pthread_mutex_trylock(&edge)==EBUSY);return efs_client_rpc_flock(g_client.export_id,i,EFS_FLOCK_UN,who);}
static int efs_open_flock_call(efs_ino_t i,uint32_t op,uint64_t who,struct efs_file_handle*h){assert(h&&h->ino==i);return efs_client_rpc_flock(g_client.export_id,i,op,who);}
/* Only the old source calls these: retain an executable negative control. */
static int flock_armed_take(efs_ino_t i,uint64_t*o){(void)i;*o=555;old_takes++;return 1;}
static void flock_arm(efs_ino_t i,uint64_t o){(void)i;(void)o;}
static void efs_fuse_plock_release_desc(fuse_ino_t i,struct fuse_file_info *f){(void)i;(void)f;}
''' + ''.join(function(n) for n in ('efs_rc_to_errno','efs_fuse_flush_ino','efs_fuse_release_ino','efs_fuse_flock_ino')) + r'''
int main(void){
 struct fuse_file_info f={.fh=4097,.lock_owner=77};
 assert(!efs_fuse_flush_ino(4097,&f));assert(requests==0 && old_takes==0);
 assert(!efs_fuse_release_ino(4097,&f));assert(requests==0 && closed==1);
 f.flock_release=1;last=0;
 assert(!efs_fuse_release_ino(4097,&f));
 assert(requests==1 && operation==EFS_FLOCK_UN && owner==(1234^77) && closed==2 && !holds);
 last=1;f.lock_owner=99;
 assert(!efs_fuse_release_ino(4097,&f));assert(requests==2 && owner==(1234^99) && holds==1 && evicts==1);
 for(unsigned i=0;i<100;i++) {f.lock_owner=i;assert(!efs_fuse_release_ino(4097,&f));assert(owner==(1234^i));}
 reply=EFS_ERR_BUSY;assert(efs_fuse_release_ino(4097,&f)==-EBUSY && logged==1);
 reply=EFS_OK;f.flock_release=0;
 assert(!efs_fuse_flock_ino(4097,&f,LOCK_EX));assert(operation==(EFS_FLOCK_EX|EFS_FLOCK_WAIT));
 assert(!efs_fuse_flock_ino(4097,&f,LOCK_SH));assert(operation==(EFS_FLOCK_SH|EFS_FLOCK_WAIT));
 assert(!efs_fuse_flock_ino(4097,&f,LOCK_EX|LOCK_NB));assert(operation==(EFS_FLOCK_EX|EFS_FLOCK_NB));
 assert(!efs_fuse_flock_ino(4097,&f,LOCK_UN));assert(operation==EFS_FLOCK_UN);
 reply=EFS_ERR_BUSY;assert(efs_fuse_flock_ino(4097,&f,LOCK_EX|LOCK_NB)==-EAGAIN);
 reply=EFS_ERR_AGAIN;assert(efs_fuse_flock_ino(4097,&f,LOCK_EX|LOCK_NB)==-EAGAIN);
 reply=EFS_ERR_NOLCK;assert(efs_fuse_flock_ino(4097,&f,LOCK_EX|LOCK_NB)==-ENOLCK);
 assert(efs_fuse_flock_ino(4097,NULL,LOCK_EX)==-EBADF);
 reply=EFS_OK;description.flock_owner_known=1;description.flock_owner=777;f.lock_owner=999;f.flock_release=0;unsigned before=requests;
 assert(!efs_fuse_release_ino(4097,&f)&&requests==before+1&&owner==777);description.flock_owner_known=0;
 puts("flock callbacks: fork/dup FLUSH preserves lock, per-description kernel RELEASE owner, other opens, >64 owners, failure visibility and blocking WAIT flags PASS");
 return 0;
}
'''
def run(d):
    p=d/'test.c';p.write_text(code);exe=p.with_suffix('')
    cmd=shlex.split(os.environ.get('CC','cc'))+['-std=c11','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread','-I'+str(root/'include')]+shlex.split(os.environ.get('EFS_TEST_CFLAGS',''))+cflags()+[str(p),'-o',str(exe)]
    record={'compile':cmd,'run':wrap()+[str(exe)],'test_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'release_sha256':hashlib.sha256(Path(os.environ.get('EFS_U4_RELEASE_SOURCE',root/'src/client/efs_fuse/release.c')).read_bytes()).hexdigest(),'harness_sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
    r=subprocess.run(cmd,capture_output=True,text=True);record['build_exit']=r.returncode;(d/'build.log').write_text(r.stdout+r.stderr)
    if not r.returncode:
        r=subprocess.run(record['run'],capture_output=True,text=True,timeout=5);record['run_exit']=r.returncode;(d/'run.log').write_text(r.stdout+r.stderr);record['binary_sha256']=hashlib.sha256(exe.read_bytes()).hexdigest()
    (d/'record.json').write_text(json.dumps(record,indent=2)+'\n');assert record['build_exit']==0,(d/'build.log').read_text();assert record.get('run_exit')==0,(d/'run.log').read_text();print((d/'run.log').read_text(),end='')
if __name__=='__main__':
    if os.environ.get('EFS_U4_RAW_DIR'):
        d=Path(os.environ['EFS_U4_RAW_DIR']);d.mkdir(parents=True,exist_ok=False);run(d)
    else:
        with tempfile.TemporaryDirectory(prefix='efs-flock-description-') as d:run(Path(d))

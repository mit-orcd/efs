#!/usr/bin/env python3
"""Production co-commit decode/apply with real session, namespace and receipt KV.
Linux libefs.a required. No daemon, mount, network or live fixture.
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
def fn(name):
    import re
    m=re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,name
    return s[m.start():s.index('\n}',m.end())+2]
constants='\n'.join(line for line in s.splitlines() if line.startswith(('#define HOST_CREATE_', '#define HOST_OPID_TRAILER ', '#define HOST_SESS_REG_LEN ', '#define HOST_SESS_HDR_LEN ', '#define HOST_SESS_GET ', '#define HOST_CMD_MAX ')))
submit_start=s.index('    if(clen>=2 && cmd[0]==EFS_MD_CMD_CREATE && (cmd[1]&HOST_CREATE_F_MKDIR_ADMIT))',s.index('void server_raft_host_submit('))
submit_tail=s[submit_start:s.index('\n}',submit_start)]
apply_start=s.index('    ret = (cmd[0] == EFS_MD_CMD_PREPARE')
apply_finish=s[apply_start:s.index('    /* A successful CREATE/APPEND',apply_start)]
code=r'''
#include "efs/meta_apply.h"
#include "efs/telemetry.h"
#include "efs/meta_cmd.h"
#include "efs/session.h"
#include "efs/put_ticket.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/raft.h"
#include "efs/expiry.h"
#include "efs/protocol.h"
#include "efs/delegation.h"
#include "efs/txn.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "test_tmpdir.h"
#define APPLY_LOG(...) ((void)0)
struct efs_raft_host {struct efs_kv *kv;int rp;};
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static uint64_t rd64be(const uint8_t *p){return (uint64_t)rd32be(p)<<32|rd32be(p+4);}
static void wr32be(uint8_t *p,uint32_t v){for(int i=3;i>=0;i--){p[i]=v;v>>=8;}}
static void wr64be(uint8_t *p,uint64_t v){for(int i=7;i>=0;i--){p[i]=v;v>>=8;}}
static int reads,read_error;
static void host_pins_finish(struct efs_raft_host *h,efs_ino_t ino){(void)h;(void)ino;abort();}
static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint){(void)h;(void)group;(void)hint;reads++;return read_error;}
static int host_leads_view(struct efs_raft_host *h,uint8_t group){(void)h;(void)group;return 1;}
static int host_hosts(struct efs_raft_host *h,uint8_t group){(void)h;(void)group;return 1;}
#define host_ask_leader(h,g,c,n,r) host_remote_cmd(h,g,c,n,r,-1)
static int host_remote_cmd(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t n,struct efs_msg_raft_mkfs_reply *out,int id){(void)h;(void)group;(void)cmd;(void)n;(void)out;(void)id;abort();}
static int fail_mkdir;
int __real_efs_meta_apply_mkdir_log_op(struct efs_kv *,const struct efs_meta_attrs *,efs_ino_t,uint32_t,const char *,efs_ino_t,int,const struct efs_opid_req *,efs_ino_t *);
int __wrap_efs_meta_apply_mkdir_log_op(struct efs_kv *kv,const struct efs_meta_attrs *at,efs_ino_t p,uint32_t mode,const char *name,efs_ino_t ino,int layout,const struct efs_opid_req *q,efs_ino_t *out) {
 if(fail_mkdir)return fail_mkdir;
 return __real_efs_meta_apply_mkdir_log_op(kv,at,p,mode,name,ino,layout,q,out);
}
'''+constants+'\n'+'\n'.join(fn(n) for n in ('pack_opid_trailer','unpack_opid_trailer','pack_create_cmd','host_mkdir_admission_decode','host_mkdir_admission_apply','apply_create_cmd','host_session_get_covered','host_session_owner_get','host_session_admit_verdict','host_session_establish_admit_covered','host_session_establish_admit','host_mkdir_admission_admit'))+r'''
/* Execute the unchanged final submit branch, stubbing only unrelated routes
 * and the ordered proposal primitive. This is not a transport/Raft test. */
static int submissions;
static int host_propose_wait_idx(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,uint32_t clen,int *hint,uint64_t *idx){(void)hint;submissions++;*idx=1;return apply_create_cmd(h,cmd,clen,1,group);}
#define host_session_establish_reuse(...) (abort(),EFS_ERR_INVAL)
#define read_proof_prove(...) (abort(),EFS_ERR_INVAL)
#define host_propose(...) (abort(),EFS_ERR_INVAL)
#define host_lease_submission_result(...) (abort(),EFS_ERR_INVAL)
#define host_lease_intent_wait(...) (abort(),EFS_ERR_INVAL) /* K159: only a lease edge BUSY reaches it */
struct efs_arc_view {uint64_t idx,term,extra,apply_us;int32_t rc;};
#define host_arc_read(...) (abort(),0) /* K150: only a COLLECT reads the ring slot */
static void submit_tail(struct efs_raft_host *h,const uint8_t *cmd,uint32_t clen,uint8_t group,struct efs_msg_raft_mkfs_reply *out) {
 int rc=0,hint=-1;uint64_t idx=0,term=0,salt=0;
'''+submit_tail+r'''
}
static void host_kv_cursor(uint8_t group,uint64_t index,uint8_t *key,uint8_t *value){memset(key,0,7);key[0]=255;key[1]=group;memset(value,0,16);wr64be(value,index);}
#define efs_meta_gc_pending_apply_abort() ((void)0)
#define host_rec_apply_end(h,went_in) ((void)0)
static int apply_finish(struct efs_raft_host *h,const uint8_t *cmd,uint32_t clen,int rc){
 int ret=rc,scope_rc=0,injected=0,rows=0;(void)rows;uint64_t index=1;struct {uint8_t group;} lane={0},*g=&lane;
'''+apply_finish+r'''
 return ret;
}
static int submit_result(struct efs_raft_host *h,const uint8_t *cmd,uint32_t bytes,int expected_submissions){
 struct efs_msg_raft_mkfs_reply out={0};submissions=0;submit_tail(h,cmd,bytes,0,&out);assert(submissions==expected_submissions);return out.rc;
}
static struct efs_opid_req identity(int foreign) {
 struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};
 for(unsigned i=1;i<256;i++){
  q.id.client_uuid[0]=(uint8_t)i;
  if((efs_raft_shard_group(efs_kv_session_shard(q.id.client_uuid))!=0)==foreign)return q;
 }
 abort();
}
static uint32_t make_cmd(struct efs_kv *kv,struct efs_opid_req *q,uint8_t *cmd,char *name) {
 uint64_t salt=0;assert(!efs_meta_apply_export_salt(kv,&salt));
 uint32_t shard=0;for(unsigned i=0;i<1000;i++){
  snprintf(name,EFS_MAX_NAME,"dir%u",i);shard=efs_kv_mkdir_shard(1,name,salt);
  if(efs_raft_shard_group(shard)==0)break;
 }
 assert(efs_raft_shard_group(shard)==0);
 efs_ino_t next=0;assert(!efs_meta_apply_peek_alloc(kv,shard,&next));
 struct efs_meta_attrs at={.now=2};uint32_t bytes=0;
 assert(!pack_create_cmd(cmd,&bytes,1,S_IFDIR|0755,name,&at,0,next,EFS_META_LAYOUT_LOCAL,q,0));
 cmd[1]|=HOST_CREATE_F_MKDIR_ADMIT;return bytes;
}
static void absent(struct efs_kv *kv,const char *name,const struct efs_opid_req *q) {
 struct efs_meta_dentry d;assert(efs_meta_apply_lookup(kv,1,name,&d)==EFS_ERR_NOT_FOUND);
 uint8_t key[EFS_KV_KEY_MAX],value[4096];uint32_t kn=0,vn=sizeof(value);
 assert(!efs_kv_key_opid(1,q->id.client_uuid,q->id.session_epoch,key,&kn));
 assert(efs_kv_get(kv,key,kn,value,&vn)==EFS_ERR_NOT_FOUND);
 struct efs_meta_row parent;assert(!efs_meta_apply_get_inode(kv,1,&parent)&&parent.nlink==2);
}
static void scenario(int foreign,int failure) {
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);assert(!efs_meta_apply_init(kv,1));
 struct efs_raft_host h={.kv=kv};struct efs_opid_req q=identity(foreign);
 uint8_t cmd[HOST_CMD_MAX],bad[HOST_CMD_MAX],admission[HOST_SESS_REG_LEN];char name[EFS_MAX_NAME];
 uint32_t bytes=make_cmd(kv,&q,cmd,name);
 if(failure!=1)assert(!efs_session_create(kv,q.id.client_uuid,failure==2?2:1));
 if(foreign && failure!=1 && failure!=2)assert(!efs_session_register(kv,q.id.client_uuid,1,1));
 if(failure==3 || failure==6)assert(!efs_session_begin_fence(kv,q.id.client_uuid));
 if(failure==6){q.id.session_epoch=2;bytes=make_cmd(kv,&q,cmd,name);}
 if(failure==4)assert(!efs_session_fence_local(kv,1,q.id.client_uuid,2));
 if(failure==5)assert(!efs_session_establish(kv,1,q.id.client_uuid,2));
 int expected=failure==1?EFS_ERR_UNREGISTERED:failure==2?EFS_ERR_FENCED:failure==6?EFS_ERR_BUSY:EFS_ERR_FENCED;
 /* Foreign ACTIVE/REGISTER authority is a proposal condition, not an apply
  * read of a remote row. Test delayed local-floor refusal after registration. */
 if(foreign && ((failure>0 && failure<4) || failure==6)){efs_kv_mem_free(kv);return;}
 int rc=apply_create_cmd(&h,cmd,bytes,1,0);
 if(failure){if(rc!=expected)fprintf(stderr,"foreign=%d failure=%d rc=%d expected=%d\n",foreign,failure,rc,expected);assert(rc==expected);absent(kv,name,&q);efs_kv_mem_free(kv);return;}
 assert(rc==EFS_OK);struct efs_meta_dentry d;assert(!efs_meta_apply_lookup(kv,1,name,&d));efs_ino_t first=d.ino;
 assert(!apply_create_cmd(&h,cmd,bytes,2,0));assert(!efs_meta_apply_lookup(kv,1,name,&d)&&d.ino==first);
 struct efs_meta_row parent;assert(!efs_meta_apply_get_inode(kv,1,&parent)&&parent.nlink==3);
 /* Even a replay cannot bypass a participant floor. */
 assert(!efs_session_fence_local(kv,1,q.id.client_uuid,2));
 assert(apply_create_cmd(&h,cmd,bytes,3,0)==EFS_ERR_FENCED);
 assert(!efs_meta_apply_lookup(kv,1,name,&d)&&d.ino==first);
 /* Decoder refuses before session effects: full frame and exact identity. */
 for(uint32_t n=0;n<bytes;n++)assert(host_mkdir_admission_decode(cmd,n,0,admission)==EFS_ERR_PROTO);
 memcpy(bad,cmd,bytes);bad[bytes]=0;assert(host_mkdir_admission_decode(bad,bytes+1,0,admission)==EFS_ERR_PROTO);
 assert(host_mkdir_admission_decode(cmd,bytes,2,admission)==EFS_ERR_PROTO);
 for(unsigned flag=1;flag<256;flag++)if(flag!=(HOST_CREATE_F_OPID|HOST_CREATE_F_MKDIR_ADMIT)) {
  memcpy(bad,cmd,bytes);bad[1]=flag;assert(host_mkdir_admission_decode(bad,bytes,0,admission)==EFS_ERR_PROTO);
 }
 for(unsigned what=0;what<11;what++){
  memcpy(bad,cmd,bytes);uint32_t tail=HOST_CREATE_NAME_OFF+bad[30]+EFS_OPID_UUID_LEN+4;
  switch(what){
   case 0:wr32be(bad+10,S_IFREG|0644);break;
   case 1:memset(bad+bytes-HOST_OPID_TRAILER,0,16);break;
   case 2:wr32be(bad+bytes-HOST_OPID_TRAILER+16,0);break;
   case 3:wr64be(bad+bytes-HOST_OPID_TRAILER+28,1);break;
   case 4:bad[HOST_CREATE_NAME_OFF]=0;break;
   case 5:bad[HOST_CREATE_NAME_OFF+bad[30]]=1;break;
   case 6:wr64be(bad+tail,4098);break;
   case 7:wr64be(bad+2,4098);break;
   case 8:wr64be(bad+tail,0);break;
   case 9:bad[tail+8]=255;break;
   case 10:bad[tail+8]=EFS_META_LAYOUT_HASHED;while(efs_raft_shard_group(efs_kv_dentry_shard(1,(char *)bad+HOST_CREATE_NAME_OFF,EFS_META_LAYOUT_HASHED))==0)bad[HOST_CREATE_NAME_OFF]++;break;
  }
  assert(host_mkdir_admission_decode(bad,bytes,0,admission)==EFS_ERR_PROTO);
 }
 efs_kv_mem_free(kv);
}
static void forwarded(void) {
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);assert(!efs_meta_apply_init(kv,1));
 struct efs_raft_host h={.kv=kv};struct efs_opid_req q=identity(1);
 uint8_t cmd[HOST_CMD_MAX];char name[EFS_MAX_NAME];uint32_t bytes=make_cmd(kv,&q,cmd,name);
 reads=0;assert(submit_result(&h,cmd,bytes-1,0)==EFS_ERR_PROTO && !reads);
 assert(submit_result(&h,cmd,bytes,0)==EFS_ERR_NOT_FOUND && reads==1);absent(kv,name,&q);
 assert(!efs_session_create(kv,q.id.client_uuid,1));
 assert(submit_result(&h,cmd,bytes,0)==EFS_ERR_BUSY);absent(kv,name,&q);
 assert(!efs_session_register(kv,q.id.client_uuid,1,1));
 assert(!host_mkdir_admission_admit(&h,cmd,bytes,0,NULL));absent(kv,name,&q);
 read_error=EFS_ERR_IO;assert(submit_result(&h,cmd,bytes,0)==EFS_ERR_IO);read_error=0;absent(kv,name,&q);
 assert(!efs_session_begin_fence(kv,q.id.client_uuid));
 assert(submit_result(&h,cmd,bytes,0)==EFS_ERR_STALE);absent(kv,name,&q);
 q.id.session_epoch=2;bytes=make_cmd(kv,&q,cmd,name);
 assert(submit_result(&h,cmd,bytes,0)==EFS_ERR_BUSY);absent(kv,name,&q);
 efs_kv_mem_free(kv);
}
static void submit_success(int foreign) {
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);assert(!efs_meta_apply_init(kv,1));
 struct efs_raft_host h={.kv=kv};struct efs_opid_req q=identity(foreign);
 uint8_t cmd[HOST_CMD_MAX];char name[EFS_MAX_NAME];uint32_t bytes=make_cmd(kv,&q,cmd,name);
 if(!foreign){assert(submit_result(&h,cmd,bytes,1)==EFS_ERR_UNREGISTERED);absent(kv,name,&q);}
 assert(!efs_session_create(kv,q.id.client_uuid,1));
 if(foreign)assert(!efs_session_register(kv,q.id.client_uuid,1,1));
 assert(!submit_result(&h,cmd,bytes,1));struct efs_meta_dentry d;
 assert(!efs_meta_apply_lookup(kv,1,name,&d));efs_ino_t first=d.ino;
 /* A competing identity gets EXIST; original receipt still replays exactly. */
 struct efs_opid_req other=q;other.id.client_uuid[1]=1;
 assert(!efs_session_create(kv,other.id.client_uuid,1));
 assert(!efs_session_register(kv,other.id.client_uuid,1,1));
 uint32_t other_bytes=make_cmd(kv,&other,cmd,name);
 assert(submit_result(&h,cmd,other_bytes,1)==EFS_ERR_EXIST);
 assert(!efs_meta_apply_lookup(kv,1,name,&d)&&d.ino==first);
 bytes=make_cmd(kv,&q,cmd,name);assert(!submit_result(&h,cmd,bytes,1));
 assert(!efs_meta_apply_lookup(kv,1,name,&d)&&d.ino==first);
 struct efs_meta_row parent;assert(!efs_meta_apply_get_inode(kv,1,&parent)&&parent.nlink==3);
 efs_kv_mem_free(kv);
}
/* K189: BUSY under a pending intent on the name records nothing; the admission it applied stays, and the same
 * command, applied again after the transaction ended, creates the directory once. */
static void busy_then_ok(int foreign) {
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);assert(!efs_meta_apply_init(kv,1));
 struct efs_raft_host h={.kv=kv};struct efs_opid_req q=identity(foreign);
 uint8_t cmd[HOST_CMD_MAX];char name[EFS_MAX_NAME];uint32_t bytes=make_cmd(kv,&q,cmd,name);
 assert(!efs_session_create(kv,q.id.client_uuid,1));
 if(foreign)assert(!efs_session_register(kv,q.id.client_uuid,1,1));
 uint32_t sh=efs_kv_inode_shard(1),kn=0;uint8_t key[EFS_KV_KEY_MAX],img[EFS_META_DENT_BYTES];
 struct efs_meta_dentry other={.ino=99,.generation=1,.type=S_IFLNK};
 struct efs_txid t={{9}};struct efs_txn_parts p={.n=1,.shard={sh}};
 assert(!efs_kv_key_dentry(sh,1,name,key,&kn)&&!efs_meta_pack_dentry(&other,img,sizeof(img)));
 assert(!efs_txn_prepare_excl(kv,&t,&p,key,kn,0,EFS_TXN_PUT,img,sizeof(img)));
 assert(apply_create_cmd(&h,cmd,bytes,1,0)==EFS_ERR_BUSY);absent(kv,name,&q);
 assert(!efs_session_accept(kv,1,q.id.client_uuid,1));
 assert(!efs_txn_drop(kv,&t,sh));assert(!apply_create_cmd(&h,cmd,bytes,2,0));
 struct efs_meta_row parent;assert(!efs_meta_apply_get_inode(kv,1,&parent)&&parent.nlink==3);
 efs_kv_mem_free(kv);
}
static void cold_scope(int foreign,int failure) {
 char path[EFS_TEST_PATH];efs_test_path(path,sizeof(path),"efs-mkdir-admit-XXXXXX");assert(efs_test_mkdtemp(path));
 struct efs_kv_lsm_cfg cfg={0};struct efs_kv *kv=efs_kv_lsm_open(path,&cfg);assert(kv);
 assert(!efs_meta_apply_init(kv,1));struct efs_opid_req q=identity(foreign);
 assert(!efs_session_create(kv,q.id.client_uuid,1));
 if(foreign)assert(!efs_session_register(kv,q.id.client_uuid,1,1));
 struct efs_raft_host h={.kv=kv};uint8_t cmd[HOST_CMD_MAX];char name[EFS_MAX_NAME];uint32_t bytes=make_cmd(kv,&q,cmd,name);
 assert(!efs_kv_lsm_apply_begin(kv));fail_mkdir=failure;
 assert(apply_create_cmd(&h,cmd,bytes,1,0)==failure);fail_mkdir=0;
 assert(apply_finish(&h,cmd,bytes,failure)==failure); /* production host classification + scope finish */
 absent(kv,name,&q);assert(efs_session_accept(kv,1,q.id.client_uuid,1)==EFS_ERR_UNREGISTERED);
 efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(path,&cfg);assert(kv);h.kv=kv;
 absent(kv,name,&q);assert(efs_session_accept(kv,1,q.id.client_uuid,1)==EFS_ERR_UNREGISTERED);
 assert(!efs_kv_lsm_apply_begin(kv));assert(!apply_create_cmd(&h,cmd,bytes,1,0));
 uint8_t key[3]={255,255,1},value[1]={1};struct efs_kv_item cursor={EFS_KV_PUT,key,3,value,1};
 assert(!apply_finish(&h,cmd,bytes,EFS_OK));efs_kv_lsm_close(kv);
 kv=efs_kv_lsm_open(path,&cfg);assert(kv);h.kv=kv;
 assert(!efs_session_accept(kv,1,q.id.client_uuid,1));
 struct efs_meta_dentry d;assert(!efs_meta_apply_lookup(kv,1,name,&d));efs_ino_t first=d.ino;
 assert(!efs_kv_lsm_apply_begin(kv));assert(!apply_create_cmd(&h,cmd,bytes,2,0));assert(!efs_kv_lsm_apply_end(kv,&cursor));
 assert(!efs_meta_apply_lookup(kv,1,name,&d)&&d.ino==first);efs_kv_lsm_close(kv);
}
int main(void) {
 forwarded();
 for(int foreign=0;foreign<2;foreign++){
  for(int failure=0;failure<=6;failure++)scenario(foreign,failure);
  submit_success(foreign);
  busy_then_ok(foreign);
  cold_scope(foreign,EFS_ERR_IO);cold_scope(foreign,EFS_ERR_NOMEM);cold_scope(foreign,EFS_ERR_UNSUPPORTED);
 }
 puts("mkdir co-commit: real session/namespace/receipt, strict frame, floor/fencing refusal, replay and cold atomic storage-error rollback PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-mkdir-admit-test-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+['-std=gnu11','-O1','-g','-Wall','-Wextra','-Werror','-D_GNU_SOURCE','-I'+str(root/'include'),'-I'+str(root/'tests'),str(p),libefs(),'-pthread','-lm','-ldl','-Wl,--wrap=efs_meta_apply_mkdir_log_op','-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=45)

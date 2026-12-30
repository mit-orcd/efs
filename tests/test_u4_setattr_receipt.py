#!/usr/bin/env python3
"""Execute SETATTR apply + real bounded opid window and atomic memory KV.

Session admission, inode codec and intent checks are seams. KV and opid window
bytes are real; replacing the KV instance from saved bytes models restart, not
LSM/fsync crash durability (that Linux gate remains required).
"""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,tempfile
from sanitize_env import cflags,wrap
root=Path(__file__).resolve().parents[1]
path=Path(os.environ.get('EFS_U4_SETATTR_SOURCE',root/'src/meta/meta_apply/namespace.c'))
s=path.read_text();a=s.index('int efs_meta_apply_setattr(');b=s.index('\n}',a)+2
init=(root/'src/meta/meta_apply/init.c').read_text();ia=init.index('int opid_hosted(');ib=init.index('\nint efs_meta_apply_mkfs(',ia)
code=r'''
#include "efs/meta_apply.h"
#include "efs/delegation.h"
#include "efs/session.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int efs_delegation_unbarred(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    (void)kv; (void)ino; (void)gen;
    return EFS_OK; /* no mount holds cache rights in this fixture */
}
/* The original receipt cases use the internal request with barrier_seq=0. */
int efs_delegation_metadata(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                            const struct efs_opid *id, uint64_t seq,
                            struct efs_meta_mtime_image *guard)
{
    (void)kv; (void)ino; (void)gen; (void)id; (void)seq; (void)guard;
    assert(0 && "receipt fixture unexpectedly requested a delegation guard");
    return EFS_ERR_STALE;
}

#define INO_VAL sizeof(struct efs_meta_row)
static int admission,blocked,batches;
int efs_txn_key_exclusive(struct efs_kv*kv,const uint8_t*k,uint32_t n){(void)kv;(void)k;(void)n;return blocked?EFS_ERR_BUSY:EFS_OK;}
static uint64_t max_u64(uint64_t a,uint64_t b){return a>b?a:b;}
int efs_session_accept(struct efs_kv*kv,uint32_t sh,const uint8_t u[EFS_OPID_UUID_LEN],uint32_t e){(void)kv;(void)sh;assert(u[0]==1&&e==1);return admission;}
int efs_session_accept_floor(struct efs_kv *kv,uint32_t sh,const uint8_t u[EFS_OPID_UUID_LEN],uint32_t e,uint64_t *fo,uint64_t *fw){if(fo)*fo=0;if(fw)*fw=0;return efs_session_accept(kv,sh,u,e);} /* K150: nothing collected here */
static void pack_inode(uint8_t*p,const struct efs_meta_row*r){memcpy(p,r,sizeof(*r));}
int efs_meta_apply_get_inode(struct efs_kv*kv,efs_ino_t ino,struct efs_meta_row*out){uint8_t k[EFS_KV_KEY_MAX];uint32_t kl=0,n=sizeof(*out);assert(!efs_kv_key_inode(efs_kv_inode_shard(ino),ino,k,&kl));return efs_kv_get(kv,k,kl,(uint8_t*)out,&n);}
static int intent_dir;
int efs_meta_apply_get_parent_row(struct efs_kv*kv,efs_ino_t ino,struct efs_meta_row*out){if(intent_dir)return EFS_ERR_BUSY;return efs_meta_apply_get_inode(kv,ino,out);}
static int meta_write_batch(struct efs_kv*kv,const struct efs_kv_item*it,uint32_t n){if(blocked)return EFS_ERR_BUSY;batches++;return efs_kv_batch(kv,it,n);}
static int meta_write_put(struct efs_kv*kv,const uint8_t*k,uint32_t kn,const uint8_t*v,uint32_t vn){struct efs_kv_item it={EFS_KV_PUT,k,kn,v,vn};return meta_write_batch(kv,&it,1);}
''' + init[ia:ib]+s[a:b]+r'''
static void seed(struct efs_kv*kv,efs_ino_t ino){uint8_t k[EFS_KV_KEY_MAX];uint32_t n=0;struct efs_meta_row r={.ino=ino,.generation=1,.mode=0100644,.uid=10,.gid=11};assert(!efs_kv_key_inode(efs_kv_inode_shard(ino),ino,k,&n));assert(!efs_kv_put(kv,k,n,(uint8_t*)&r,sizeof(r)));}
static struct efs_meta_setattr attrs(uint64_t seq,uint64_t ack,uint32_t mode){struct efs_meta_setattr sa={.mask=EFS_META_SET_MODE|EFS_META_SET_UID|EFS_META_SET_GID,.mode=mode,.uid=(uint32_t)seq+20,.gid=(uint32_t)seq+30};sa.request.id.client_uuid[0]=1;sa.request.id.session_epoch=1;sa.request.id.seq=seq;sa.request.ack=ack;return sa;}
static void check(struct efs_kv*kv,efs_ino_t ino,uint32_t mode,uint32_t uid,uint32_t gid){struct efs_meta_row r;assert(!efs_meta_apply_get_inode(kv,ino,&r));assert((r.mode&07777)==mode&&r.uid==uid&&r.gid==gid);}
struct copy_ctx{struct efs_kv*other;};
static int copy(void*arg,const uint8_t*k,uint32_t kn,const uint8_t*v,uint32_t vn){struct copy_ctx*c=arg;return efs_kv_put(c->other,k,kn,v,vn);}
static struct efs_kv *restart(struct efs_kv*kv){struct copy_ctx c={efs_kv_mem_create()};assert(c.other);assert(!kv->ops->scan(kv->ctx,copy,&c));efs_kv_mem_free(kv);return c.other;}
int main(void){
 struct efs_kv*kv=efs_kv_mem_create();assert(kv);seed(kv,42);
 struct efs_meta_setattr first=attrs(1,0,0600),later=attrs(2,0,0640);
 assert(!efs_meta_apply_setattr(kv,42,10,&first));assert(!efs_meta_apply_setattr(kv,42,20,&later));
 int before=batches;assert(!efs_meta_apply_setattr(kv,42,30,&first));assert(batches==before);check(kv,42,0640,22,32);
 kv=restart(kv);assert(!efs_meta_apply_setattr(kv,42,40,&first));check(kv,42,0640,22,32);
 /* Recorded failure cannot turn into a later mutation, including restart. */
 struct efs_meta_setattr absent=attrs(3,0,0700);
 assert(efs_meta_apply_setattr(kv,44,10,&absent)==EFS_ERR_NOT_FOUND);seed(kv,44);kv=restart(kv);
 assert(efs_meta_apply_setattr(kv,44,20,&absent)==EFS_ERR_NOT_FOUND);check(kv,44,0644,10,11);
 struct efs_meta_setattr stale=attrs(4,0,0711);stale.expect_gen=99;
 assert(efs_meta_apply_setattr(kv,42,10,&stale)==EFS_ERR_STALE);stale.expect_gen=1;
 assert(efs_meta_apply_setattr(kv,42,20,&stale)==EFS_ERR_STALE);check(kv,42,0640,22,32);
 /* Failed atomic write leaves neither effect nor receipt, then one retry. */
 struct efs_meta_setattr fail=attrs(5,0,0660);assert(!efs_kv_mem_fail_next_batch(kv));
 assert(efs_meta_apply_setattr(kv,42,40,&fail)==EFS_ERR_IO);check(kv,42,0640,22,32);
 struct efs_opid_reply rep={0};assert(!efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&fail.request.id,&rep));
 assert(!efs_meta_apply_setattr(kv,42,40,&fail));check(kv,42,0660,25,35);
 admission=EFS_ERR_FENCED;assert(efs_meta_apply_setattr(kv,42,50,&first)==EFS_ERR_FENCED);admission=0;
 struct efs_meta_setattr far=attrs(1000,0,0777);assert(efs_meta_apply_setattr(kv,42,60,&far)==EFS_ERR_BUSY);check(kv,42,0660,25,35);
 /* Reclamation can advance sparse windows only via a supplied ack. Old
  * requests stay inert after that, even if the original result is retired. */
 far.request.ack=999;assert(!efs_meta_apply_setattr(kv,42,60,&far));
 assert(!efs_meta_apply_setattr(kv,42,70,&first));check(kv,42,0777,1020,1030);
 struct efs_meta_setattr intent=attrs(1001,999,0601);blocked=1;
 assert(efs_meta_apply_setattr(kv,42,80,&intent)==EFS_ERR_BUSY);blocked=0;
 assert(!efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&intent.request.id,&rep));check(kv,42,0777,1020,1030);
 assert(!efs_meta_apply_setattr(kv,42,80,&intent));check(kv,42,0601,1021,1031);
 efs_kv_mem_free(kv);puts("SETATTR durable-window apply: reordered duplicates, stored failures, atomic write failure, byte-restart, full window, fence and intent PASS");
}
'''
host_path=Path(os.environ.get('EFS_U4_SETATTR_HOST_SOURCE',root/'src/server/raft_host.c'))
host=host_path.read_text()
def function(text,name):
 a=text.index(name);return text[a:text.index('\n}',a)+2]
host_support='#include "efs/protocol.h"\n#include "efs/raft.h"\n#include "efs/meta_setattr_command.h"\n#define HOST_SETATTR_LEN EFS_META_SETATTR_COMMAND_LEN\n#define APPLY_LOG(...) do { if(0) printf(__VA_ARGS__); } while(0)\n#define efs_telemetry_log(...) ((void)0)\nstruct efs_raft_host {struct efs_kv *kv;int running;};\nstatic struct efs_raft_host *g_host;\n#define host_accepting(h) ((h)->running)\n\nstatic int host_rc,proposals;\nstatic void set_inode_rc(struct efs_msg_inode_reply*out,int rc,int hint){(void)hint;host_rc=rc;out->status=rc?EFS_INODE_RPC_ERROR:EFS_INODE_RPC_OK;}\nstatic uint64_t now_ns(void){return 123;}\nstatic int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;return 0;}\nstatic int host_sess_gate(struct efs_raft_host*h,efs_ino_t ino,const uint8_t u[EFS_OPID_UUID_LEN],uint32_t e){return efs_session_accept(h->kv,efs_kv_inode_shard(ino),u,e);}\nstatic int host_opid_replay(struct efs_raft_host*h,uint32_t sh,const struct efs_opid_req*q,struct efs_opid_reply*r){return efs_meta_apply_opid_probe(h->kv,sh,&q->id,r);}\nstatic int host_row_lanes_hosted(struct efs_raft_host*h,efs_ino_t ino,const struct efs_meta_row*r){(void)h;(void)ino;(void)r;return 1;}\nstatic void host_need_both(uint8_t need[2]){need[0]=1;need[1]=2;}\nstatic void host_fwd_setattr(struct efs_raft_host*h,...){(void)h;assert(0);}\nstatic void host_utimens(efs_ino_t ino,...){(void)ino;assert(0);}\nstatic void host_truncate_lazy(efs_ino_t ino,...){(void)ino;assert(0);}\nstatic int last_apply_rc;\nstatic int host_wait_settled(struct efs_raft_host*h,uint8_t g,uint64_t idx,uint64_t term,int*hint){(void)h;(void)g;(void)idx;(void)term;(void)hint;return 0;}\nstatic int host_wait_verdict(struct efs_raft_host*h,uint8_t g,uint64_t idx,uint64_t term,int*hint){(void)h;(void)g;(void)idx;(void)term;(void)hint;return last_apply_rc;}\nstatic int host_get_dir_row(struct efs_raft_host*h,efs_ino_t ino,uint8_t*covered,struct efs_meta_row*row){(void)covered;return efs_meta_apply_get_inode(h->kv,ino,row);}\nstatic int host_read_inode_lanes_covered(struct efs_raft_host*h,efs_ino_t ino,int*hint,uint8_t covered){(void)h;(void)ino;(void)hint;(void)covered;return 0;}\nstatic int host_txn_coord(void*ctx,const struct efs_txid*id,uint32_t shard,int*decision){(void)ctx;(void)id;(void)shard;(void)decision;return EFS_ERR_INVAL;}\nint efs_meta_apply_getattr(struct efs_kv*kv,efs_ino_t ino,efs_txn_coord_fn fn,void*ctx,struct efs_meta_stat*st){(void)fn;(void)ctx;struct efs_meta_row r;int rc=efs_meta_apply_get_inode(kv,ino,&r);if(rc)return rc;memset(st,0,sizeof(*st));st->ino=ino;st->mode=r.mode;st->uid=r.uid;st->gid=r.gid;return 0;}\nstatic void stat_to_inode(const struct efs_meta_stat*st,struct efs_inode*out){out->ino=st->ino;out->mode=st->mode;out->uid=st->uid;out->gid=st->gid;}\n'
host_dispatch=function(host,'static int apply_setattr_cmd(')
host_pack=function(host,'static int pack_setattr_cmd(')
host_function=function(host,'void server_raft_host_setattr(')
host_propose=r'''
static int host_propose(struct efs_raft_host*h,uint8_t g,const uint8_t*cmd,uint32_t len,uint64_t*idx,uint64_t*term,int*hint){(void)g;(void)hint;proposals++;*idx=1;*term=1;last_apply_rc=apply_setattr_cmd(h,cmd,len,1);return 0;}
'''
host_cases=r'''
static void host_cases(void){
 struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1};g_host=&h;seed(h.kv,52);
 struct efs_meta_setattr a=attrs(1,0,0600),b=attrs(2,0,0640);
 struct efs_msg_inode_reply out;
 server_raft_host_setattr(52,EFS_SETATTR_MODE,0600,0,0,0,0,0,0,0,NULL,&a.request,&out);assert(!host_rc&&proposals==1);
 server_raft_host_setattr(52,EFS_SETATTR_MODE,0640,0,0,0,0,0,0,0,NULL,&b.request,&out);assert(!host_rc&&proposals==2);
 server_raft_host_setattr(52,EFS_SETATTR_MODE,0600,0,0,0,0,0,0,0,NULL,&a.request,&out);assert(!host_rc&&proposals==2&&(out.inode.mode&07777)==0640);
 /* A request whose ack is not below its seq would be refused at apply as UNSUPPORTED and halt the group: refuse before proposing. */
 struct efs_meta_setattr bad=attrs(7,7,0600);uint8_t pc[HOST_SETATTR_LEN];uint32_t pl=0;
 assert(pack_setattr_cmd(pc,&pl,52,1,&bad,&bad.request.id)==EFS_ERR_INVAL);
 bad.request.ack=9;assert(pack_setattr_cmd(pc,&pl,52,1,&bad,&bad.request.id)==EFS_ERR_INVAL);
 server_raft_host_setattr(52,EFS_SETATTR_MODE,0600,0,0,0,0,0,0,0,NULL,&bad.request,&out);assert(out.status==EFS_INODE_RPC_INVAL&&proposals==2);
 server_raft_host_setattr(52,EFS_SETATTR_UID,0,5,0,0,0,0,0,0,NULL,&bad.request,&out);assert(out.status==EFS_INODE_RPC_INVAL&&proposals==2);
 struct efs_meta_setattr absent=attrs(3,0,0777);
 server_raft_host_setattr(54,EFS_SETATTR_MODE,0777,0,0,0,0,0,0,0,NULL,&absent.request,&out);assert(host_rc==EFS_ERR_NOT_FOUND&&proposals==3);
 seed(h.kv,54);h.kv=restart(h.kv);
 server_raft_host_setattr(54,EFS_SETATTR_MODE,0777,0,0,0,0,0,0,0,NULL,&absent.request,&out);assert(host_rc==EFS_ERR_NOT_FOUND&&proposals==3);check(h.kv,54,0644,10,11);
 /* K161: a directory that is still an intent: the apply answers BUSY and writes nothing; the handler must hand BUSY to the client
  * (a settled wait read the unchanged row back and answered OK). */
 seed(h.kv,56);intent_dir=1;
 struct efs_meta_setattr intent=attrs(4,0,0700);
 server_raft_host_setattr(56,EFS_SETATTR_MODE,0700,0,0,0,0,0,0,0,NULL,&intent.request,&out);assert(host_rc==EFS_ERR_BUSY&&proposals==4);check(h.kv,56,0644,10,11);
 intent_dir=0;
 efs_kv_mem_free(h.kv);g_host=NULL;
}
'''
position=code.index('int main(void)')
code=code[:position]+host_support+host_dispatch+host_pack+host_propose+host_function+host_cases+code[position:]
code=code.replace(' efs_kv_mem_free(kv);puts(', ' efs_kv_mem_free(kv);host_cases();puts(')
def run(d):
 p=d/'setattr.c';p.write_text(code);exe=d/'setattr'
 cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function']+cflags()+['-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),str(root/'src/kv/kv_mem.c'),str(root/'src/kv/kv_key.c'),'-o',str(exe)]
 rec={'host_source_sha256':hashlib.sha256(host_path.read_bytes()).hexdigest(),'source':str(path),'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'compile':cmd,'run':wrap()+[str(exe)]}
 r=subprocess.run(cmd,capture_output=True,text=True);rec['build_exit']=r.returncode;(d/'build.log').write_text(r.stdout+r.stderr)
 if not r.returncode:
  r=subprocess.run(rec['run'],capture_output=True,text=True,timeout=5);rec['run_exit']=r.returncode;(d/'run.log').write_text(r.stdout+r.stderr);rec['binary_sha256']=hashlib.sha256(exe.read_bytes()).hexdigest()
 rec['harness_sha256']=hashlib.sha256(p.read_bytes()).hexdigest();(d/'record.json').write_text(json.dumps(rec,indent=2)+'\n')
 assert rec['build_exit']==0,(d/'build.log').read_text()
 assert rec['run_exit']==0,(d/'run.log').read_text()
 print((d/'run.log').read_text(),end='')
if __name__ == '__main__':
 if os.environ.get('EFS_U4_RAW_DIR'):
  d=Path(os.environ['EFS_U4_RAW_DIR']);d.mkdir(parents=True,exist_ok=False);run(d)
 else:
  with tempfile.TemporaryDirectory(prefix='efs-u4-setattr-') as d:run(Path(d))

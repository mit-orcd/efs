#!/usr/bin/env python3
"""K114 HOLD receipts; retain the current guarded-edge adoption boundary.

Real lease value codec, HOLD/open/close bodies, opid window and memory KV.
Session/intent/inode codecs are seams; byte restart is not LSM crash durability.
"""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,tempfile
from sanitize_env import cflags,wrap
import test_u4_setattr_receipt as common
root=Path(__file__).resolve().parents[1]
path=Path(os.environ.get('EFS_U4_HOLD_SOURCE',root/'src/meta/session.c'));s=path.read_text()
def fn(text,name):
 a=text.index(name);return text[a:text.index('\n}',a)+2]
prefix=common.code[:common.code.index('int opid_hosted(')]
helpers=common.code[common.code.index('static void seed('):common.code.index('#include "efs/protocol.h"')]
codec=s[s.index('#define LEASE_NORMAL'):s.index('int efs_lease_pending_close(')]
lease=fn(s,'static int lease_open_guard(')+fn(s,'int efs_lease_open(')+fn(s,'int efs_lease_close(')
adapter=''
if 'int efs_lease_hold_apply(' in s:effect=fn(s,'int efs_lease_hold_apply(')
else:
 adapter='baseline: exact old open/close bodies, identity ignored by adapter'
 effect=r'''
int efs_lease_hold_apply(struct efs_kv*kv,efs_ino_t ino,uint64_t gen,unsigned open,const struct efs_opid_req*q){return open?efs_lease_open(kv,ino,gen,q->id.client_uuid,q->id.session_epoch):efs_lease_close(kv,ino,gen,q->id.client_uuid,q->id.session_epoch);}
'''
code=prefix+r'''
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include "efs/protocol.h"
'''+common.init[common.ia:common.ib]+codec+lease+effect+helpers+r'''
static int hold(struct efs_kv*kv,uint64_t seq,uint64_t ack,unsigned open,uint64_t gen){struct efs_meta_setattr a=attrs(seq,ack,0);return efs_lease_hold_apply(kv,42,gen,open,&a.request);}
static void ownership(struct efs_kv*kv,uint64_t gen,int normal){uint8_t key[EFS_KV_KEY_MAX],v[LEASE_READ_VALUE_LEN],flags;uint32_t kn=0;uint64_t token;int seq;uint8_t uuid[16]={1};assert(!efs_kv_key_lease(efs_kv_inode_shard(42),42,gen,uuid,1,key,&kn));assert(!lease_value_read(kv,key,kn,v,&flags,&token,&seq));assert(!!(flags&LEASE_NORMAL)==normal);}
static void close_marker(struct efs_kv*kv,uint64_t expected){uint8_t key[EFS_KV_KEY_MAX],v[EFS_CLOSE_STEP_VALUE];uint32_t kn=0,n=sizeof(v);assert(!efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(42)),42,key,&kn));key[2]=EFS_KV_KIND_CLOSE_STEP;assert(!efs_kv_get(kv,key,kn,v,&n)&&n==sizeof(v)&&efs_load_be64(v+28)==expected);}
int main(void){struct efs_kv*kv=efs_kv_mem_create();assert(kv);seed(kv,42);
 assert(!hold(kv,1,0,1,1));assert(!hold(kv,2,0,0,1));assert(!hold(kv,1,0,1,1));ownership(kv,1,0);close_marker(kv,2);
 assert(!hold(kv,3,0,1,1));assert(!hold(kv,2,0,0,1));ownership(kv,1,1);close_marker(kv,2);
 assert(!hold(kv,4,0,0,1));kv=restart(kv);assert(!hold(kv,3,0,1,1));ownership(kv,1,0);close_marker(kv,4);
 assert(hold(kv,5,0,1,2)==EFS_ERR_STALE);
 struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,42,&row));row.generation=2;
 uint8_t k[EFS_KV_KEY_MAX];uint32_t kn=0;assert(!efs_kv_key_inode(efs_kv_inode_shard(42),42,k,&kn));assert(!efs_kv_put(kv,k,kn,(uint8_t*)&row,sizeof(row)));
 kv=restart(kv);assert(hold(kv,5,0,1,2)==EFS_ERR_STALE);ownership(kv,2,0);
 enum { limit = EFS_OPID_REPLY_CACHE };
 for(uint64_t seq=6;seq<=limit;seq++){assert(!hold(kv,seq,0,1,2));}ownership(kv,2,1);
 assert(hold(kv,limit+1,0,0,2)==EFS_ERR_BUSY);ownership(kv,2,1);close_marker(kv,4);
 assert(!hold(kv,limit+1,limit,0,2));assert(!hold(kv,6,0,1,2));ownership(kv,2,0);close_marker(kv,limit+1);
 assert(!efs_kv_mem_fail_next_batch(kv));assert(hold(kv,limit+2,limit,1,2)==EFS_ERR_IO);ownership(kv,2,0);
 struct efs_meta_setattr a=attrs(limit+2,limit,0);struct efs_opid_reply rep;assert(!efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&a.request.id,&rep));assert(!hold(kv,limit+2,limit,1,2));
 /* An identified legacy HOLD still cannot replace a guarded lease/tombstone.
  * It may observe an existing normal owner; closing it remains STALE. */
 uint8_t uuid[16]={1},guarded[18]={3,LEASE_NORMAL};efs_store_be64(guarded+2,100);
 assert(!efs_kv_key_lease(efs_kv_inode_shard(42),42,2,uuid,1,k,&kn));assert(!efs_kv_put(kv,k,kn,guarded,sizeof(guarded)));
 assert(!hold(kv,limit+3,limit,1,2));assert(hold(kv,limit+4,limit,0,2)==EFS_ERR_STALE);ownership(kv,2,1);
 guarded[1]=0;efs_store_be64(guarded+2,101);assert(!efs_kv_put(kv,k,kn,guarded,sizeof(guarded)));
 assert(hold(kv,limit+5,limit,1,2)==EFS_ERR_STALE);assert(!hold(kv,limit+3,limit,1,2));ownership(kv,2,0);
 admission=EFS_ERR_FENCED;assert(hold(kv,limit+3,limit,1,2)==EFS_ERR_FENCED);admission=0;
 blocked=1;assert(hold(kv,limit+6,limit,1,1)==EFS_ERR_BUSY);blocked=0;
 assert(!efs_meta_apply_get_inode(kv,42,&row));row.mode=0040755;assert(!efs_kv_key_inode(efs_kv_inode_shard(42),42,k,&kn));assert(!efs_kv_put(kv,k,kn,(uint8_t*)&row,sizeof(row)));
 assert(hold(kv,limit+7,limit,0,2)==EFS_ERR_INVAL);row.mode=0100644;assert(!efs_kv_put(kv,k,kn,(uint8_t*)&row,sizeof(row)));
 assert(hold(kv,limit+7,limit,0,2)==EFS_ERR_INVAL);close_marker(kv,limit+1);
 efs_kv_mem_free(kv);puts("HOLD: two copies in flight, delayed OPEN/CLOSE, byte-restart, atomic failure/close obligation, full window, fencing and guarded adoption boundary PASS");}
'''
host_path=Path(os.environ.get('EFS_U4_HOLD_HOST_SOURCE',root/'src/server/raft_host.c'))
host=host_path.read_text()
host_support='#include "efs/raft.h"\n#define efs_telemetry_log(level,...) do{(void)(level);if(0)fprintf(stderr,__VA_ARGS__);}while(0)\nstruct efs_raft_host{struct efs_kv*kv;int running;};static struct efs_raft_host*g_host;\n#define host_accepting(h) ((h)->running)\n\nstatic int host_rc,proposals;\nstatic void set_inode_rc(struct efs_msg_inode_reply*out,int rc,int hint){(void)hint;host_rc=rc;out->status=rc?EFS_INODE_RPC_ERROR:EFS_INODE_RPC_OK;}\nstatic uint32_t rd32be(const uint8_t*p){return efs_load_be32(p);}\nstatic uint64_t rd64be(const uint8_t*p){return efs_load_be64(p);}\nstatic void wr32be(uint8_t*p,uint32_t v){efs_store_be32(p,v);}\nstatic void wr64be(uint8_t*p,uint64_t v){efs_store_be64(p,v);}\nstatic int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return 1;}\nstatic int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;return 0;}\nstatic int host_sess_gate(struct efs_raft_host*h,efs_ino_t ino,const uint8_t*u,uint32_t e){return efs_session_accept(h->kv,efs_kv_inode_shard(ino),u,e);}\nstatic void host_fwd_hold(struct efs_raft_host*h,...){(void)h;assert(0);}\nstatic int host_txn_coord(void*ctx,const struct efs_txid*id,uint32_t shard,int*decision){(void)ctx;(void)id;(void)shard;(void)decision;return EFS_ERR_INVAL;}\nint efs_meta_apply_getattr(struct efs_kv*kv,efs_ino_t ino,efs_txn_coord_fn fn,void*ctx,struct efs_meta_stat*st){(void)fn;(void)ctx;struct efs_meta_row r;int rc=efs_meta_apply_get_inode(kv,ino,&r);if(rc)return rc;memset(st,0,sizeof(*st));st->ino=ino;st->mode=r.mode;st->uid=r.uid;st->gid=r.gid;return 0;}\nstatic int host_get_dir_row(struct efs_raft_host*h,efs_ino_t ino,uint8_t*covered,struct efs_meta_row*row){(void)covered;return efs_meta_apply_get_inode(h->kv,ino,row);}\nstatic void stat_to_inode(const struct efs_meta_stat*st,struct efs_inode*out){out->ino=st->ino;out->mode=st->mode;out->uid=st->uid;out->gid=st->gid;}\n'
case_start=host.index('    case EFS_MD_SESS_HOLD: {');case_end=host.index('    case EFS_MD_SESS_LEASE_OPEN:',case_start)
# Execute the actual new decoder case and actual production routing guard.
group_start=host.index('    if(cmd[0]==EFS_MD_CMD_SESSION && clen>=2 && cmd[1]==EFS_MD_SESS_HOLD) {')
group_end=host.index('    if(cmd[0]==EFS_MD_CMD_SESSION',group_start+5)
apply=('static int apply_hold_record(struct efs_raft_host*h,const uint8_t*cmd,uint32_t clen,uint8_t group){if(clen<18)return EFS_ERR_UNSUPPORTED;uint8_t uuid[16];memcpy(uuid,cmd+2,16);int rc=EFS_ERR_UNSUPPORTED;'+host[group_start:group_end]+'switch(cmd[1]){'+host[case_start:case_end]+'}return rc;}\n')
propose=r'''
/* K205: the log of two copies in flight. second_copy runs while the first copy's entry is appended and not applied;
 * the next append applies that entry, then `between`, then its own. */
static void (*second_copy)(void),(*between)(void);static uint8_t held[EFS_MD_SESS_HOLD_LEN];static uint32_t held_len;static int held_rc;
static int host_propose_wait(struct efs_raft_host*h,uint8_t g,const uint8_t*cmd,uint32_t len,int*hint){(void)hint;proposals++;
 if(second_copy){void(*run)(void)=second_copy;second_copy=NULL;assert(len<=sizeof(held));memcpy(held,cmd,len);held_len=len;run();assert(!held_len);return held_rc;}
 if(held_len){held_rc=apply_hold_record(h,held,held_len,g);held_len=0;if(between){between();between=NULL;}}
 return apply_hold_record(h,cmd,len,g);}
'''
host_cases=r'''
/* K205: two copies of one identified HOLD, as after a forward cut by a down mark. The second probes before the
 * first is applied and is applied after a later opposite edge: it must answer the stored verdict and change nothing. */
static struct efs_meta_setattr twice;static unsigned twice_open;static int twice_rc;static uint64_t later_seq;
static void send_copy(void){struct efs_msg_inode_reply r;server_raft_host_hold(42,twice_open,55,&twice.request,&r);twice_rc=host_rc;}
static void opposite_edge(void){assert(!hold(g_host->kv,later_seq,0,!twice_open,1));}
static void two_copies_in_flight(void){
 struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1};g_host=&h;seed(h.kv,42);
 /* seq 1: OPEN twice, CLOSE seq 2 between; seq 3 opens; seq 4: CLOSE twice, OPEN seq 5 between. */
 for(unsigned round=0;round<2;round++){
  unsigned open=!round;uint64_t seq=round?4:1;struct efs_msg_inode_reply first;
  if(round)assert(!hold(h.kv,3,0,1,1));
  twice=attrs(seq,0,0);twice_open=open;later_seq=seq+1;twice_rc=-1;second_copy=send_copy;between=opposite_edge;
  int before=proposals;server_raft_host_hold(42,open,55,&twice.request,&first);
  assert(proposals==before+2&&!host_rc&&!twice_rc&&first.status==EFS_INODE_RPC_OK&&!between);
  ownership(h.kv,1,!open);
  /* and after both finished: the probe answers, nothing is proposed */
  twice_rc=-1;send_copy();assert(!twice_rc&&proposals==before+2);ownership(h.kv,1,!open);
 }
 efs_kv_mem_free(h.kv);g_host=NULL;
}
static void host_cases(void){
 two_copies_in_flight();proposals=0;
 struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1};g_host=&h;seed(h.kv,42);
 struct efs_meta_setattr a=attrs(1,0,0),b=attrs(2,0,0);struct efs_msg_inode_reply reply;
 server_raft_host_hold(42,1,55,&a.request,&reply);assert(!host_rc&&proposals==1);
 server_raft_host_hold(42,0,55,&b.request,&reply);assert(!host_rc&&proposals==2);ownership(h.kv,1,0);
 h.kv=restart(h.kv);server_raft_host_hold(42,1,55,&a.request,&reply);assert(!host_rc&&proposals==2);ownership(h.kv,1,0);
 uint8_t cmd[EFS_MD_SESS_HOLD_LEN]={EFS_MD_CMD_SESSION,EFS_MD_SESS_HOLD};
 assert(apply_hold_record(&h,cmd,sizeof(cmd)-1,1)==EFS_ERR_UNSUPPORTED);
 assert(apply_hold_record(&h,cmd,sizeof(cmd),efs_raft_shard_group(efs_kv_inode_shard(0)))==EFS_ERR_UNSUPPORTED);
 memcpy(cmd+2,a.request.id.client_uuid,16);wr32be(cmd+18,1);wr64be(cmd+22,42);wr64be(cmd+30,1);cmd[38]=1;wr64be(cmd+39,3);
 uint8_t group=efs_raft_shard_group(efs_kv_inode_shard(42));
 assert(apply_hold_record(&h,cmd,sizeof(cmd),group==1?2:1)==EFS_ERR_INVAL);
 wr64be(cmd+39,0);assert(apply_hold_record(&h,cmd,sizeof(cmd),group)==EFS_ERR_UNSUPPORTED);
 efs_kv_mem_free(h.kv);g_host=NULL;
}
'''
position=code.index('int main(void)')
code=code[:position]+host_support+apply+propose+fn(host,'void server_raft_host_hold(')+host_cases+code[position:]
code=code.replace(' efs_kv_mem_free(kv);puts(', ' efs_kv_mem_free(kv);host_cases();puts(')
def run(d):
 p=d/'hold.c';p.write_text(code);exe=d/'hold'
 cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function']+cflags()+['-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),str(root/'src/kv/kv_mem.c'),str(root/'src/kv/kv_key.c'),'-o',str(exe)]
 rec={'host_source_sha256':hashlib.sha256(host_path.read_bytes()).hexdigest(),'source':str(path),'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'baseline_adapter':adapter,'compile':cmd,'run':wrap()+[str(exe)]}
 r=subprocess.run(cmd,capture_output=True,text=True);rec['build_exit']=r.returncode;(d/'build.log').write_text(r.stdout+r.stderr)
 if not r.returncode:
  r=subprocess.run(rec['run'],capture_output=True,text=True,timeout=5);rec['run_exit']=r.returncode;(d/'run.log').write_text(r.stdout+r.stderr);rec['binary_sha256']=hashlib.sha256(exe.read_bytes()).hexdigest()
 rec['harness_sha256']=hashlib.sha256(p.read_bytes()).hexdigest();(d/'record.json').write_text(json.dumps(rec,indent=2)+'\n')
 assert rec['build_exit']==0,(d/'build.log').read_text()
 assert rec['run_exit']==0,(d/'run.log').read_text()
 print((d/'run.log').read_text(),end='')
if __name__=='__main__':
 if os.environ.get('EFS_U4_RAW_DIR'):
  d=Path(os.environ['EFS_U4_RAW_DIR']);d.mkdir(parents=True,exist_ok=False);run(d)
 else:
  with tempfile.TemporaryDirectory(prefix='efs-u4-hold-') as d:run(Path(d))

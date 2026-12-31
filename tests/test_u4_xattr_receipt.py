#!/usr/bin/env python3
"""K114 XATTR: real apply/blob/window/memory-KV, controlled session/codec.

The baseline adapter passes calls to the exact old identity-less function; it
cannot add duplicate protection. Byte-restart is not an LSM crash-durability test.
"""
from pathlib import Path
import hashlib,json,os,re,shlex,subprocess,tempfile
from sanitize_env import cflags,wrap
import test_u4_setattr_receipt as common
root=Path(__file__).resolve().parents[1]
path=Path(os.environ.get('EFS_U4_XATTR_SOURCE',root/'src/meta/meta_apply/xattr.c'))
s=path.read_text();s=re.sub(r'^#include[^\n]*\n','',s,flags=re.M)
prefix=common.code[:common.code.index('int opid_hosted(')]
helpers=common.code[common.code.index('static void seed('):common.code.index('#include "efs/protocol.h"')]
internal=(root/'src/meta/meta_apply/apply_internal.h').read_text()
def function(text,name):
 a=text.index(name);return text[a:text.index('\n}',a)+2]
byte_helpers=function(internal,'static inline void be16(')+function(internal,'static inline uint16_t rd16(')
init=common.init[common.ia:common.ib]
adapter=''
if 'int efs_meta_apply_xattr_op(' not in s:
 adapter=r'''
int efs_meta_apply_xattr_op(struct efs_kv*kv,efs_ino_t ino,uint64_t now,uint8_t op,uint32_t flags,const uint8_t*name,uint16_t nlen,const uint8_t*val,uint32_t vlen,const struct efs_opid_req*q){(void)q;return efs_meta_apply_xattr(kv,ino,now,op,flags,name,nlen,val,vlen);}
'''
code='#include "efs/protocol.h"\n'+prefix+byte_helpers+init+s+adapter+helpers+r'''
static int set(struct efs_kv*kv,uint64_t seq,uint64_t ack,uint32_t flags,const char*name,const char*value){struct efs_meta_setattr a=attrs(seq,ack,0);return efs_meta_apply_xattr_op(kv,42,seq,EFS_XATTR_SET,flags,(const uint8_t*)name,(uint16_t)strlen(name),(const uint8_t*)value,(uint32_t)strlen(value),&a.request);}
static int remove_value(struct efs_kv*kv,uint64_t seq,uint64_t ack,const char*name){struct efs_meta_setattr a=attrs(seq,ack,0);return efs_meta_apply_xattr_op(kv,42,seq,EFS_XATTR_REMOVE,0,(const uint8_t*)name,(uint16_t)strlen(name),NULL,0,&a.request);}
static void value(struct efs_kv*kv,const char*name,const char*expected){uint8_t got[100];uint32_t n=sizeof(got);int rc=efs_meta_xattr_get(kv,42,(const uint8_t*)name,(uint16_t)strlen(name),got,&n);if(!expected)assert(rc==EFS_ERR_NODATA);else assert(!rc&&n==strlen(expected)&&!memcmp(got,expected,n));}
int main(void){struct efs_kv*kv=efs_kv_mem_create();assert(kv);seed(kv,42);
 assert(!set(kv,1,0,EFS_XATTR_CREATE,"user.a","first"));assert(!set(kv,2,0,0,"user.a","later"));
 assert(!set(kv,1,0,EFS_XATTR_CREATE,"user.a","first"));value(kv,"user.a","later");
 kv=restart(kv);assert(!set(kv,1,0,EFS_XATTR_CREATE,"user.a","first"));value(kv,"user.a","later");
 /* A no-op SET is also completed; replay cannot overwrite later bytes. */
 assert(!set(kv,3,0,0,"user.a","later"));assert(!set(kv,4,0,0,"user.a","newest"));assert(!set(kv,3,0,0,"user.a","later"));value(kv,"user.a","newest");
 assert(set(kv,5,0,EFS_XATTR_CREATE,"user.a","bad")==EFS_ERR_EXIST);assert(!remove_value(kv,6,0,"user.a"));
 assert(set(kv,5,0,EFS_XATTR_CREATE,"user.a","bad")==EFS_ERR_EXIST);value(kv,"user.a",NULL);
 assert(remove_value(kv,7,0,"user.a")==EFS_ERR_NODATA);assert(!set(kv,8,0,0,"user.a","live"));
 kv=restart(kv);assert(remove_value(kv,7,0,"user.a")==EFS_ERR_NODATA);value(kv,"user.a","live");
 assert(!remove_value(kv,6,0,"user.a"));value(kv,"user.a","live");
 assert(set(kv,9,0,EFS_XATTR_REPLACE,"user.b","bad")==EFS_ERR_NODATA);assert(!set(kv,10,0,0,"user.b","live"));
 assert(set(kv,9,0,EFS_XATTR_REPLACE,"user.b","bad")==EFS_ERR_NODATA);value(kv,"user.b","live");
 enum { limit = EFS_OPID_REPLY_CACHE };
 for(uint64_t seq=11;seq<=limit;seq++)assert(!set(kv,seq,0,0,"user.b","live"));
 assert(set(kv,limit+1,0,0,"user.b","unreceipted")==EFS_ERR_BUSY);value(kv,"user.b","live");
 assert(!set(kv,limit+1,limit,0,"user.b","acked"));assert(!set(kv,1,0,EFS_XATTR_CREATE,"user.a","first"));value(kv,"user.a","live");
 assert(!efs_kv_mem_fail_next_batch(kv));assert(set(kv,limit+2,limit,0,"user.b","atomic")==EFS_ERR_IO);value(kv,"user.b","acked");
 struct efs_meta_setattr a=attrs(limit+2,limit,0);struct efs_opid_reply rep;
 assert(!efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&a.request.id,&rep));
 assert(!set(kv,limit+2,limit,0,"user.b","atomic"));assert(!set(kv,limit+3,limit,0,"user.b","next"));assert(!set(kv,limit+2,limit,0,"user.b","atomic"));value(kv,"user.b","next");
 admission=EFS_ERR_FENCED;assert(set(kv,limit+3,limit,0,"user.b","next")==EFS_ERR_FENCED);admission=0;
 blocked=1;assert(set(kv,limit+4,limit,0,"user.b","intent")==EFS_ERR_BUSY);blocked=0;value(kv,"user.b","next");
 struct efs_kv*blobkv=efs_kv_mem_create();assert(blobkv);seed(blobkv,42);
 char big[EFS_XATTR_VALUE_MAX+1];memset(big,'v',sizeof(big)-1);big[sizeof(big)-1]=0;
 assert(!set(blobkv,1,0,0,"user.a",big));assert(!set(blobkv,2,0,0,"user.b",big));assert(!set(blobkv,3,0,0,"user.c",big));
 assert(set(blobkv,4,0,0,"user.d",big)==EFS_ERR_INVAL);assert(!remove_value(blobkv,5,0,"user.a"));
 blobkv=restart(blobkv);assert(set(blobkv,4,0,0,"user.d",big)==EFS_ERR_INVAL);value(blobkv,"user.d",NULL);efs_kv_mem_free(blobkv);
 efs_kv_mem_free(kv);puts("XATTR: delayed SET/CREATE/REPLACE/REMOVE, no-op and error receipts, byte-restart, full window and atomic failure PASS");}
'''
host_path=Path(os.environ.get('EFS_U4_XATTR_HOST_SOURCE',root/'src/server/raft_host.c'))
host=host_path.read_text()
client_path=Path(os.environ.get('EFS_U4_XATTR_CLIENT_SOURCE',root/'src/client/inode_rpc.c'))
client=client_path.read_text()
handler_path=Path(os.environ.get('EFS_U4_XATTR_HANDLER_SOURCE',root/'src/server/handler.c'))
handler=handler_path.read_text()
host_support='#include "efs/raft.h"\n#define HOST_XATTR_HDR 64\n#define efs_telemetry_log(level,...) do { (void)(level); if(0)fprintf(stderr,__VA_ARGS__); } while(0)\nstruct efs_raft_host {struct efs_kv*kv;int running;};static struct efs_raft_host *g_host;\n#define host_accepting(h) ((h)->running)\n\nstatic uint64_t now_ns(void){return 123;}\nstatic uint32_t rd32be(const uint8_t*p){return efs_load_be32(p);}\nstatic uint64_t rd64be(const uint8_t*p){return efs_load_be64(p);}\nstatic void wr32be(uint8_t*p,uint32_t v){efs_store_be32(p,v);}\nstatic void wr64be(uint8_t*p,uint64_t v){efs_store_be64(p,v);}\nstatic int proposals;\nstatic int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;return 0;}\nstatic int host_sess_gate(struct efs_raft_host*h,efs_ino_t ino,const uint8_t*u,uint32_t e){return efs_session_accept(h->kv,efs_kv_inode_shard(ino),u,e);}\nstatic int host_opid_replay(struct efs_raft_host*h,uint32_t sh,const struct efs_opid_req*q,struct efs_opid_reply*r){return efs_meta_apply_opid_probe(h->kv,sh,&q->id,r);}\nstatic efs_node_id_t host_reply_hint(int rc,int hint){(void)rc;(void)hint;return 0;}\n'
transport_support='struct efs_conn{int unused;};static struct efs_conn connection;\nstatic struct efs_msg_xattr_reply last_reply;static uint32_t last_reply_len;\nint efs_conn_send_msg(struct efs_conn*c,uint8_t type,const void*buf,uint32_t n){(void)c;assert(type==EFS_MSG_XATTR_REPLY&&n<=sizeof(last_reply));memcpy(&last_reply,buf,n);last_reply_len=n;return 0;}\n'
client_support='static void efs_client_session_fence(int rc){(void)rc;}\nstatic uint64_t client_seq;static unsigned ended;\nstatic int opid_begin(struct efs_opid_req*q){memset(q,0,sizeof(*q));q->id.client_uuid[0]=1;q->id.session_epoch=1;q->id.seq=++client_seq;return 0;}\nstatic void opid_refresh_ack(struct efs_opid_req*q){(void)q;}\nstatic void opid_end(int slot){assert(slot==0);ended++;}\nuint32_t efs_export_shard_of(efs_ino_t ino,uint32_t bits){(void)bits;return efs_kv_inode_shard(ino);}\nstatic uint8_t saved_request[sizeof(struct efs_msg_xattr)+EFS_XATTR_NAME_MAX+EFS_XATTR_VALUE_MAX+EFS_OPID_WIRE_LEN];static uint32_t saved_length;\nstatic int rpc_send_recv_admitted(uint32_t shard,const struct efs_opid*id,uint8_t type,const void*req,uint32_t n,uint8_t expect,void*rep,uint32_t hdr,uint32_t cap,uint32_t*got){(void)shard;assert(type==EFS_MSG_XATTR&&expect==EFS_MSG_XATTR_REPLY&&cap>=hdr);const struct efs_msg_xattr*q=req;assert(n==sizeof(*q)+q->nlen+q->vlen+EFS_OPID_WIRE_LEN);struct efs_opid_req identity;efs_opid_req_unpack(&identity,(const uint8_t*)req+n-EFS_OPID_WIRE_LEN);assert(identity.id.seq==id->seq&&id->seq==client_seq);if(id->seq==1){memcpy(saved_request,req,n);saved_length=n;}dispatch((void*)req,n);assert(last_reply_len<=cap);memcpy(rep,&last_reply,last_reply_len);*got=last_reply_len;return 0;}\nstatic int rpc_send_recv_shard(uint32_t shard,uint8_t type,const void*req,uint32_t n,uint8_t expect,void*rep,uint32_t hdr,uint32_t cap,uint32_t*got){(void)shard;(void)hdr;assert(type==EFS_MSG_XATTR&&expect==EFS_MSG_XATTR_REPLY);const struct efs_msg_xattr*q=req;assert(n==sizeof(*q)+q->nlen+q->vlen);dispatch((void*)req,n);assert(last_reply_len<=cap);memcpy(rep,&last_reply,last_reply_len);*got=last_reply_len;return 0;}\n'
propose=r'''
static int host_propose_wait(struct efs_raft_host*h,uint8_t g,const uint8_t*cmd,uint32_t n,int*hint){(void)g;(void)hint;proposals++;return apply_xattr_cmd(h,cmd,n,1);}
'''
case_start=handler.index('        case EFS_MSG_XATTR: {');case_end=handler.index('\n        case ',case_start+1)
dispatch='#define stop_cut_reply(t,i,s,p,c) ((void)0) /* K589: its own test */\n#define stamped_send(c,t,p,n,s,r,b,l) (efs_conn_send_msg(c,r,b,l), 0) /* K664: its own test */\nstatic int close_conn;\n#define import_replaces(ok, r) 0\nstatic void dispatch(void *payload,uint32_t payload_len){struct efs_conn*conn=&connection;switch(EFS_MSG_XATTR){'+handler[case_start:case_end]+'}}\n'
wire_cases=r'''
static void wire_cases(void){
 struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1};g_host=&h;seed(h.kv,42);
 assert(!efs_client_rpc_xattr(1,42,EFS_XATTR_SET,EFS_XATTR_CREATE,"user.wire",9,"old",3,NULL,NULL));
 assert(!efs_client_rpc_xattr(1,42,EFS_XATTR_SET,0,"user.wire",9,"new",3,NULL,NULL));assert(proposals==2&&ended==2);
 dispatch(saved_request,saved_length);assert(last_reply.status==EFS_INODE_RPC_OK&&proposals==2);value(h.kv,"user.wire","new");
 h.kv=restart(h.kv);dispatch(saved_request,saved_length);assert(last_reply.status==EFS_INODE_RPC_OK&&proposals==2);value(h.kv,"user.wire","new");
 /* Old session-only and suffix-less mutation frames are refused. */
 dispatch(saved_request,saved_length-16);assert(last_reply.status!=EFS_INODE_RPC_OK&&proposals==2);
 dispatch(saved_request,saved_length-EFS_OPID_WIRE_LEN);assert(last_reply.status==EFS_INODE_RPC_UNREGISTERED&&proposals==2);
 uint8_t got[20];uint32_t n=sizeof(got);assert(!efs_client_rpc_xattr(1,42,EFS_XATTR_GET,0,"user.wire",9,NULL,0,got,&n)&&n==3&&!memcmp(got,"new",3)&&ended==2&&proposals==2);
 /* Exact header/identity refusals also execute the production log decoder. */
 uint8_t cmd[HOST_XATTR_HDR]={EFS_MD_CMD_XATTR,EFS_XATTR_SET};
 assert(apply_xattr_cmd(&h,cmd,48,1)==EFS_ERR_UNSUPPORTED);
 assert(apply_xattr_cmd(&h,cmd,sizeof(cmd),1)==EFS_ERR_UNSUPPORTED);
 efs_kv_mem_free(h.kv);g_host=NULL;
}
'''
position=code.index('int main(void)')
wire=(host_support+function(host,'static uint8_t rc_to_inode_status(')+'static void set_inode_rc(struct efs_msg_inode_reply *o,int rc,int hint){(void)hint;o->status=rc_to_inode_status(rc);}\n'+function(host,'static int apply_xattr_cmd(')+propose+function(host,'void server_raft_host_xattr(')+transport_support+dispatch+client_support+function(client,'static uint32_t opid_suffix(')+function(client,'static int rpc_status_to_efs(')+function(client,'int efs_client_rpc_xattr(')+wire_cases)
code=code[:position]+wire+code[position:]
code=code.replace(' efs_kv_mem_free(kv);puts(', ' efs_kv_mem_free(kv);wire_cases();puts(')
def run(d):
 p=d/'xattr.c';p.write_text(code);exe=d/'xattr'
 cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function']+cflags()+['-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),str(root/'src/kv/kv_mem.c'),str(root/'src/kv/kv_key.c'),'-o',str(exe)]
 rec={'host_sha256':hashlib.sha256(host_path.read_bytes()).hexdigest(),'handler_sha256':hashlib.sha256(handler_path.read_bytes()).hexdigest(),'client_sha256':hashlib.sha256(client_path.read_bytes()).hexdigest(),'source':str(path),'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'baseline_adapter':bool(adapter),'compile':cmd,'run':wrap()+[str(exe)]}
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
  with tempfile.TemporaryDirectory(prefix='efs-u4-xattr-') as d:run(Path(d))

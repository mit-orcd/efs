#!/usr/bin/env python3
"""K114 nonblocking FLOCK: real lock SM/window/KV; WAIT cancellation excluded."""
from pathlib import Path
import hashlib,json,os,re,shlex,subprocess,tempfile
from sanitize_env import cflags,wrap
import test_u4_setattr_receipt as common
root=Path(__file__).resolve().parents[1]
path=Path(os.environ.get('EFS_U4_FLOCK_SOURCE',root/'src/meta/lock.c'));s=path.read_text();body=re.sub(r'^#include[^\n]*\n','',s,flags=re.M)
prefix=common.code[:common.code.index('int opid_hosted(')]
helpers=common.code[common.code.index('static void seed('):common.code.index('#include "efs/protocol.h"')]
adapter=''
# The original grant/release bodies already have the same API; the new request
# member is ignored on baseline, so no adapter can create protection.
if 'static int lock_receipt_probe(' not in s:
 adapter=r'''
int efs_lock_refuse(struct efs_kv*kv,const struct efs_lock_req*r){(void)kv;(void)r;return EFS_ERR_AGAIN;}
int efs_lock_wait_grant(struct efs_kv*kv,const struct efs_lock_req*r){return efs_lock_grant(kv,r);}
int efs_lock_wait_cancel(struct efs_kv*kv,const struct efs_lock_req*r){return efs_lock_refuse(kv,r);}
'''
code=prefix+r'''
#include "efs/lock.h"
#include "efs/protocol.h"
'''+common.init[common.ia:common.ib]+body+adapter+helpers+r'''
int efs_session_floor_covers(struct efs_kv*kv,uint32_t sh,const uint8_t u[EFS_OPID_UUID_LEN],uint32_t e,int sp,uint64_t seq){(void)kv;(void)sh;(void)u;(void)e;(void)sp;(void)seq;return 0;} /* K150: nothing collected in this harness */
static struct efs_lock_req request(uint64_t seq,uint64_t ack,uint64_t owner){struct efs_lock_req r={.ino=42,.generation=1,.domain=EFS_LOCK_FLOCK,.type=EFS_LOCK_EX,.start=0,.end=UINT64_MAX,.owner={.uuid={1},.epoch=1,.kind=EFS_LOCK_OFD,.id=owner}};struct efs_meta_setattr a=attrs(seq,ack,0);r.request=a.request;return r;}
static int grant(struct efs_kv*kv,uint64_t seq,uint64_t ack,uint64_t owner){struct efs_lock_req r=request(seq,ack,owner);return efs_lock_grant(kv,&r);}
static int release(struct efs_kv*kv,uint64_t seq,uint64_t ack,uint64_t owner){struct efs_lock_req r=request(seq,ack,owner);return efs_lock_release(kv,&r);}
int main(void){struct efs_kv*kv=efs_kv_mem_create();assert(kv);seed(kv,42);
 assert(!grant(kv,1,0,500));assert(!release(kv,2,0,500));assert(!grant(kv,1,0,500));assert(!efs_lock_count(kv,42,1));
 assert(!grant(kv,3,0,500));assert(!release(kv,2,0,500));assert(efs_lock_count(kv,42,1)==1);
 kv=restart(kv);assert(!release(kv,2,0,500));assert(efs_lock_count(kv,42,1)==1);
 assert(!release(kv,4,0,500));assert(!grant(kv,5,0,600));assert(grant(kv,6,0,500)==EFS_ERR_AGAIN);
 assert(!release(kv,7,0,600));assert(grant(kv,6,0,500)==EFS_ERR_AGAIN);assert(!efs_lock_count(kv,42,1));
 struct efs_lock_req refused=request(8,0,500);assert(efs_lock_refuse(kv,&refused)==EFS_ERR_AGAIN);assert(grant(kv,8,0,500)==EFS_ERR_AGAIN);assert(!efs_lock_count(kv,42,1));
 assert(!grant(kv,9,0,500));assert(!grant(kv,10,0,500));assert(!release(kv,11,0,500));assert(!grant(kv,10,0,500));assert(!efs_lock_count(kv,42,1));
 assert(!efs_kv_mem_fail_next_batch(kv));assert(grant(kv,12,0,500)==EFS_ERR_IO);assert(!efs_lock_count(kv,42,1));
 struct efs_lock_req twelve=request(12,0,500);struct efs_opid_reply rep;assert(!efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&twelve.request.id,&rep));
 assert(!grant(kv,12,0,500));assert(!release(kv,13,0,500));assert(!grant(kv,12,0,500));assert(!efs_lock_count(kv,42,1));
 const uint64_t full=EFS_OPID_REPLY_CACHE;
 for(uint64_t seq=14;seq<=full;seq++)assert(!release(kv,seq,0,500));
 assert(grant(kv,full+1,0,500)==EFS_ERR_BUSY);assert(!efs_lock_count(kv,42,1));
 assert(!grant(kv,full+1,full,500));assert(!grant(kv,1,0,500));assert(efs_lock_count(kv,42,1)==1);assert(!release(kv,full+2,full,500));
 admission=EFS_ERR_FENCED;assert(release(kv,full+2,full,500)==EFS_ERR_FENCED);admission=0;
 struct efs_lock_req wrong=request(full+3,full,500);wrong.request.id.client_uuid[1]=1;assert(efs_lock_grant(kv,&wrong)==EFS_ERR_INVAL);assert(!efs_lock_count(kv,42,1));
 blocked=1;assert(grant(kv,full+3,full,500)==EFS_ERR_BUSY);blocked=0;
 efs_kv_mem_free(kv);
 /* Keep the existing per-inode cap: a recorded limit refusal cannot become
  * a grant just because a later unlock frees capacity. */
 kv=efs_kv_mem_create();assert(kv);seed(kv,42);
 for(uint64_t seq=1;seq<=EFS_LOCK_CAP;seq++){struct efs_lock_req r=request(seq,seq-1,seq);r.domain=EFS_LOCK_FCNTL;r.start=seq*10;r.end=r.start+1;assert(!efs_lock_grant(kv,&r));}
 struct efs_lock_req cap=request(33,32,33);cap.domain=EFS_LOCK_FCNTL;cap.start=330;cap.end=331;assert(efs_lock_grant(kv,&cap)==EFS_ERR_NOLCK);
 struct efs_lock_req unlock=request(34,32,1);unlock.domain=EFS_LOCK_FCNTL;unlock.start=10;unlock.end=11;assert(!efs_lock_release(kv,&unlock));
 kv=restart(kv);assert(efs_lock_grant(kv,&cap)==EFS_ERR_NOLCK);assert(efs_lock_count(kv,42,1)==EFS_LOCK_CAP-1);
 efs_kv_mem_free(kv);puts("FLOCK nonblocking: two copies in flight, delayed grants/unlocks, durable conflict/no-op/limit refusals, byte-restart, atomic failure and bounded windows PASS");}
'''
import test_u4_hold_receipt as hold_fixture
host_path=Path(os.environ.get('EFS_U4_FLOCK_HOST_SOURCE',root/'src/server/raft_host.c'));host=host_path.read_text()
handler_path=Path(os.environ.get('EFS_U4_FLOCK_HANDLER_SOURCE',root/'src/server/handler.c'));handler=handler_path.read_text()
def fn(text,name):
 a=text.index(name);return text[a:text.index('\n}',a)+2]
support=hold_fixture.host_support.replace('#include "efs/raft.h"','#include "efs/raft.h"\n#include <pthread.h>\n#define host_read_mark(h,s) ((void)0)\n#define host_read_mark_group(h,g) ((void)0)\n#define host_read_mark_all() ((void)0)\n#define HOST_LOCK_LEN 65\n#define HOST_LOCK_ORDER_AT 81\n#define HOST_LOCK_IDENT_LEN (HOST_LOCK_ORDER_AT + 16 + 8 * EFS_LOCK_EXC_MAX)\n#define APPLY_LOG(...) do{if(0)printf(__VA_ARGS__);}while(0)').replace('int running;','int running;pthread_mutex_t wait_mu;').replace('static int host_hosts(', 'static int hosted=1;\nstatic int host_hosts(').replace('(void)h;(void)g;return 1;','(void)h;(void)g;return hosted;')
extra=r'''
static int queued,signals,after_grant,allow_wait;
static int pack_lock_cmd(uint8_t*,uint32_t*,uint8_t,const struct efs_lock_req*);
static int host_propose_wait(struct efs_raft_host*,uint8_t,const uint8_t*,uint32_t,int*);
/* K205: the log of two copies in flight (see the propose stub). queued_late: while the second copy is between its
 * probe and its own record, the first is applied and a waiter appears. */
static void (*second_copy)(void),(*between)(void);static uint8_t held[HOST_LOCK_IDENT_LEN];static uint32_t held_len;static int held_rc,queued_late;
static void apply_held(struct efs_raft_host*);
static int lock_wait_queued_locked(struct efs_raft_host*h,const struct efs_lock_req*r){(void)r;if(queued_late&&held_len){apply_held(h);return 1;}return queued;}
static void lock_wait_signal_locked(struct efs_raft_host*h,efs_ino_t ino){(void)h;(void)ino;signals++;}
static int host_lock_wait(struct efs_raft_host*h,uint8_t g,const struct efs_lock_req*r,int*hint){assert(allow_wait);uint8_t cmd[HOST_LOCK_IDENT_LEN];uint32_t n=0;
 int rc=pack_lock_cmd(cmd,&n,EFS_MD_LOCK_WAIT_GRANT,r);return rc?rc:host_propose_wait(h,g,cmd,n,hint);}
static struct efs_msg_inode_reply dispatch(void*,uint32_t);
static void host_inode_forward(struct efs_raft_host*h,uint8_t type,const void*buf,uint32_t n,uint8_t expect,struct efs_msg_inode_reply*out,const uint8_t*groups,int ng){(void)h;(void)groups;(void)ng;assert(type==EFS_MSG_INODE_FLOCK&&expect==EFS_MSG_INODE_FLOCK_REPLY);int before=hosted;hosted=1;*out=dispatch((void*)buf,n);hosted=before;}
'''
propose=r'''
static int host_propose_wait(struct efs_raft_host*h,uint8_t group,const uint8_t*cmd,uint32_t clen,int*hint){(void)hint;
'''
start=host.index('    if(cmd[0]==EFS_MD_CMD_LOCK && clen>=2 &&');end=host.index('    if(cmd[0]==EFS_MD_CMD_SESSION',start)
propose+=host[start:end]+r'''proposals++;
 if(second_copy){void(*run)(void)=second_copy;second_copy=NULL;assert(clen<=sizeof(held));memcpy(held,cmd,clen);held_len=clen;run();assert(!held_len);return held_rc;}
 apply_held(h);int rc=apply_lock_cmd(h,cmd,clen,1);
if(!rc && after_grant && cmd[1]==EFS_MD_LOCK_IDENT_GRANT){after_grant=0;struct efs_lock_req old=request(0,0,500),next=request(0,0,600);memset(&old.request,0,sizeof(old.request));memset(&next.request,0,sizeof(next.request));assert(!efs_lock_release(h->kv,&old));assert(!efs_lock_grant(h->kv,&next));}
return rc;}
static void apply_held(struct efs_raft_host*h){if(!held_len)return;held_rc=apply_lock_cmd(h,held,held_len,1);held_len=0;if(between){between();between=NULL;}}
'''
a_case=handler.index('                } else if (type == EFS_MSG_INODE_FLOCK &&');b_case=handler.index('                } else {\n                    r.status',a_case)
dispatch='static struct efs_msg_inode_reply dispatch(void*payload,uint32_t payload_len){struct efs_msg_inode_reply r={0};uint8_t rtype=0;int blocking=0;int type=EFS_MSG_INODE_FLOCK;if(0){'+handler[a_case:b_case]+'}(void)blocking;assert(rtype==EFS_MSG_INODE_FLOCK_REPLY);return r;}\n'
cases=r'''
#define WIRE_LEN (sizeof(struct efs_msg_inode_flock)+EFS_FLOCK_RANGE_LEN+EFS_FLOCK_ORDER_LEN+EFS_OPID_WIRE_LEN)
static void build(uint8_t*packet,uint64_t seq,uint32_t op){struct efs_msg_inode_flock req={.export_id=1,.ino=42,.op=op,.owner=500};memcpy(packet,&req,sizeof(req));uint64_t start=0,end=UINT64_MAX;memcpy(packet+sizeof(req),&start,8);memcpy(packet+sizeof(req)+8,&end,8);struct efs_lock_req r=request(seq,0,500);memset(packet+sizeof(req)+EFS_FLOCK_RANGE_LEN,0,EFS_FLOCK_ORDER_LEN);efs_opid_req_pack(&r.request,packet+sizeof(req)+EFS_FLOCK_RANGE_LEN+EFS_FLOCK_ORDER_LEN);}
static struct efs_msg_inode_reply wire(uint8_t*packet,uint64_t seq,uint32_t op){build(packet,seq,op);return dispatch(packet,WIRE_LEN);}
/* K205: two copies of one identified flock, as after a forward cut by a down mark. The second probes before the first
 * is applied and its entry follows: it must answer the stored verdict and change nothing. */
static uint8_t twice[WIRE_LEN];static struct efs_msg_inode_reply twice_reply;
static void send_copy(void){twice_reply=dispatch(twice,sizeof(twice));}
static void unlock_between(void){assert(!release(g_host->kv,2,0,500));}
static void lock_between(void){assert(!grant(g_host->kv,5,0,500));}
static void two_copies(uint64_t seq,uint32_t op,void(*then)(void),int locks){
 struct efs_msg_inode_reply first;memset(&twice_reply,0xff,sizeof(twice_reply));build(twice,seq,op);second_copy=send_copy;between=then;
 int before=proposals;first=dispatch(twice,sizeof(twice));
 assert(proposals==before+2&&first.status==EFS_INODE_RPC_OK&&twice_reply.status==EFS_INODE_RPC_OK&&!between);
 assert(efs_lock_count(g_host->kv,42,1)==locks);
 /* and after both finished: the probe answers, nothing is proposed */
 send_copy();assert(twice_reply.status==EFS_INODE_RPC_OK&&proposals==before+2&&efs_lock_count(g_host->kv,42,1)==locks);
}
static void two_copies_in_flight(void){
 struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1,.wait_mu=PTHREAD_MUTEX_INITIALIZER};g_host=&h;seed(h.kv,42);
 two_copies(1,EFS_FLOCK_EX|EFS_FLOCK_NB,unlock_between,0); /* a later unlock stays */
 assert(!grant(h.kv,3,0,500));
 two_copies(4,EFS_FLOCK_UN,lock_between,1);                /* a later lock stays */
 assert(!release(h.kv,6,0,500));
 queued_late=1;two_copies(7,EFS_FLOCK_EX|EFS_FLOCK_NB,NULL,1);queued_late=0; /* the second copy sends a refusal */
 efs_kv_mem_free(h.kv);pthread_mutex_destroy(&h.wait_mu);g_host=NULL;
}
static void host_cases(void){
 two_copies_in_flight();proposals=0;signals=0;
 struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1,.wait_mu=PTHREAD_MUTEX_INITIALIZER};g_host=&h;seed(h.kv,42);
 uint8_t first[sizeof(struct efs_msg_inode_flock)+EFS_FLOCK_RANGE_LEN+EFS_FLOCK_ORDER_LEN+EFS_OPID_WIRE_LEN],other[sizeof(first)];struct efs_msg_inode_reply reply=wire(first,1,EFS_FLOCK_EX|EFS_FLOCK_NB);assert(reply.status==EFS_INODE_RPC_OK&&proposals==1);
 reply=wire(other,2,EFS_FLOCK_UN);assert(reply.status==EFS_INODE_RPC_OK&&proposals==2&&signals==1);
 h.kv=restart(h.kv);reply=dispatch(first,sizeof(first));assert(reply.status==EFS_INODE_RPC_OK&&proposals==2&&!efs_lock_count(h.kv,42,1));
 hosted=0;reply=dispatch(first,sizeof(first));hosted=1;assert(reply.status==EFS_INODE_RPC_OK&&proposals==2&&!efs_lock_count(h.kv,42,1));
 queued=1;reply=wire(other,3,EFS_FLOCK_EX|EFS_FLOCK_NB);assert(reply.status==EFS_INODE_RPC_LOCKED&&proposals==3);queued=0;
 reply=dispatch(other,sizeof(other));assert(reply.status==EFS_INODE_RPC_LOCKED&&proposals==3&&!efs_lock_count(h.kv,42,1));
 reply=dispatch(first,sizeof(first)-16);assert(reply.status!=EFS_INODE_RPC_OK&&proposals==3);
 after_grant=1;reply=wire(other,4,EFS_FLOCK_EX|EFS_FLOCK_NB);assert(reply.status==EFS_INODE_RPC_OK&&proposals==4&&efs_lock_count(h.kv,42,1)==1);
 struct efs_lock_req old=request(4,0,500);assert(efs_lock_blocked(h.kv,&old,NULL)==1);
 uint8_t cmd[HOST_LOCK_IDENT_LEN]={EFS_MD_CMD_LOCK,EFS_MD_LOCK_IDENT_GRANT};
 assert(apply_lock_cmd(&h,cmd,65,1)==EFS_ERR_UNSUPPORTED);assert(apply_lock_cmd(&h,cmd,sizeof(cmd),1)==EFS_ERR_UNSUPPORTED);
 efs_kv_mem_free(h.kv);pthread_mutex_destroy(&h.wait_mu);g_host=NULL;
}
'''
position=code.index('int main(void)')
code=code[:position]+support+extra+fn(host,'static int apply_lock_cmd(')+propose+fn(host,'static int pack_lock_cmd(')+fn(host,'static void fill_flock_req(')+fn(host,'static void host_fwd_flock(')+fn(host,'void server_raft_host_flock(')+(fn(host,'static int host_lock_receipt_proof(') if 'static int host_lock_receipt_proof(' in host else '')+(fn(host,'void server_raft_host_wait(') if 'void server_raft_host_wait(' in host else 'void server_raft_host_wait(efs_ino_t i,uint32_t o,uint64_t w,uint64_t a,uint64_t b,uint64_t g,uint8_t c,const struct efs_opid_req*q,struct efs_msg_inode_reply*r){(void)i;(void)o;(void)w;(void)a;(void)b;(void)g;(void)c;(void)q;memset(r,0,sizeof(*r));r->status=EFS_INODE_RPC_INVAL;}')+dispatch+cases+code[position:]
code=code.replace(' efs_kv_mem_free(kv);puts(', ' efs_kv_mem_free(kv);host_cases();puts(')
def run(d):
 p=d/'flock.c';p.write_text(code);exe=d/'flock'
 cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function']+cflags()+['-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),str(root/'src/kv/kv_mem.c'),str(root/'src/kv/kv_key.c'),'-o',str(exe)]
 rec={'host_sha256':hashlib.sha256(host_path.read_bytes()).hexdigest(),'handler_sha256':hashlib.sha256(handler_path.read_bytes()).hexdigest(),'source':str(path),'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'compile':cmd,'run':wrap()+[str(exe)]}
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
  with tempfile.TemporaryDirectory(prefix='efs-u4-flock-') as d:run(Path(d))

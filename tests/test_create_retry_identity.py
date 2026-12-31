#!/usr/bin/env python3
"""Production CREATE wrapper and retry loop preserve identity and real errors.
Network outcomes and the identity allocator are mocked; request packing,
CREATE construction, routing retry loop and status mapping are production code.
The same loop stamps an O_APPEND reservation's remaining time on every send and
flags the sends that follow a hint (K211).
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from pathlib import Path
import re, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
s = (root/'src/client/inode_rpc.c').read_text()
# K395's skip rule, from the source, with its per-call record.
busy_skip = ('static uint32_t raft_group_voters(uint8_t g, int n) { (void)g; (void)n; return 7; }\n' +
             s[s.index('struct rpc_busy_skip {'):s.index('\n}', s.index('void rpc_busy_skip_ends('))+3])
def function(name):
    m = re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
    if not m: raise RuntimeError(name)
    return s[m.start():s.index('\n}',m.end())+2]
code = r'''
#include "efs/metrics.h"
#include "efs/protocol.h"
#include <time.h>
static __attribute__((unused)) uint64_t efs_wait_now_ms(void){struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);return (uint64_t)ts.tv_sec*1000u+(uint64_t)ts.tv_nsec/1000000u;} /* K372: the injectable clock, through this harness's clock */
#define raft_voter_conn_avoid(sh,nid,skip,dead) raft_voter_conn_skip((sh),(nid),(skip)) /* K372: the carried-mask picker; this unit has no mask */
static void vic_mut(uint64_t i) __attribute__((unused));static void vic_mut(uint64_t i){(void)i;}
static void vic_note(const struct efs_inode *n) __attribute__((unused));static void vic_note(const struct efs_inode *n){(void)n;}
static __attribute__((unused)) void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }
#include "efs/meta_cmd.h"
#include "metadata_read_route.h"
#include "efs/opid.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
struct efs_conn {int fd;};
static struct efs_conn connection;
static void efs_conn_set_recv_timeout(struct efs_conn *c,int ms){(void)c;(void)ms;} /* K106 reply bound */
static struct {uint64_t flock_token;unsigned node_count;} g_client={.node_count=4};
static struct efs_meta_read_routes g_read_routes={.mu=PTHREAD_MUTEX_INITIALIZER};
static int efs_client_node_is_down(efs_node_id_t n){(void)n;return 0;}
#define efs_client_node_avoid efs_client_node_is_down
static void rpc_learn_leader(const struct efs_msg_inode_reply*r){(void)r;}
static void rpc_learn_create_leader(efs_ino_t p,const struct efs_msg_inode_reply*r){(void)p;(void)r;}
static unsigned g_group_leader[2];
static efs_node_id_t g_last_ok[2] __attribute__((unused)); static void __attribute__((unused)) rpc_note_ok(uint8_t g, efs_node_id_t n){(void)g;(void)n;} enum { RPC_BUSY_MOVE_N = 3 };
static unsigned mode,sends,begins,ends,pauses;
static unsigned char original[sizeof(struct efs_msg_inode_create)+EFS_OPID_WIRE_LEN];static uint32_t original_len;
static int active;
static uint64_t deadline_ms;static unsigned appends,script;static uint32_t stamped[4],flagged[4];
#define APPEND_LEN (sizeof(struct efs_msg_inode_append)+EFS_APPEND_ACK_LEN)
static unsigned char append_first[APPEND_LEN];
static void opid_retry_ack(void *packet,uint32_t length){(void)packet;(void)length;}
static int opid_begin(struct efs_opid_req *q) {
 assert(!active);active=1;begins++;memset(q,0,sizeof(*q));
 q->id.client_uuid[0]=19;q->id.session_epoch=3;q->id.seq=begins;return 7;
}
static void opid_end(int slot){assert(slot==7&&active);active=0;ends++;}
static int rpc_prof_enabled(void){return 0;}
static unsigned long long rpc_prof_now_us(void){return 0;}
static void rpc_prof_add(unsigned t,unsigned long long a,unsigned long long b,unsigned long long c,unsigned long long d){(void)t;(void)a;(void)b;(void)c;(void)d;}
static void rpc_note_slow_ok(unsigned t,int a,int b,unsigned st,unsigned long long start){(void)t;(void)a;(void)b;(void)st;(void)start;}
static int efs_client_rpc_past_deadline(void){return 0;}
static unsigned session_checks;
static int efs_client_session_check(void){session_checks++;return EFS_OK;} /* K5 */
static void efs_client_session_fence(int rc){(void)rc;assert(0);}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline_ms;}
/* A pause and a dial each spend 1 s of the caller's time. */
static void spend(void){if(deadline_ms>1000)deadline_ms-=1000;}
static int rpc_writer_retry_pause(unsigned n){(void)n;pauses++;spend();return EFS_OK;}
static void efs_client_node_note_fail(efs_node_id_t n){(void)n;}
static void efs_client_node_note_ok(efs_node_id_t n){(void)n;}
static struct efs_conn *efs_client_conn_get(efs_node_id_t n){assert(n==2);spend();return &connection;}
static struct efs_conn *raft_voter_conn_skip(uint32_t sh,efs_node_id_t *n,efs_node_id_t skip){(void)sh;(void)skip;*n=1;return &connection;}
static void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;assert(c==&connection);}
static void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;assert(c==&connection);}
static void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
static int rpc_reply_wait_cut(uint8_t t,const void *r,uint32_t l){(void)t;(void)r;(void)l;return 0;}
uint32_t efs_export_shard_of(efs_ino_t ino,uint32_t bits){return ino&((1u<<bits)-1);}
int efs_conn_send_msg(struct efs_conn *c,uint8_t type,const void *req,uint32_t len){
 if(type==EFS_MSG_INODE_APPEND){
  assert(c==&connection&&len==APPEND_LEN&&appends<4);unsigned char now[APPEND_LEN];memcpy(now,req,len);
  struct efs_msg_inode_append a;memcpy(&a,now,sizeof(a));
  stamped[appends]=a.remaining_ms;flagged[appends]=a.flags;a.remaining_ms=a.flags=0;memcpy(now,&a,sizeof(a));
  if(!appends)memcpy(append_first,now,len);else assert(!memcmp(append_first,now,len));
  appends++;sends++;return mode==0&&sends==1?-1:0;
 }
 assert(c==&connection&&type==EFS_MSG_INODE_CREATE&&active);
 assert(len==sizeof(struct efs_msg_inode_create)+EFS_OPID_WIRE_LEN);
 if(!sends){assert(len<=sizeof(original));memcpy(original,req,len);original_len=len;}
 else assert(len==original_len&&!memcmp(original,req,len));
 sends++;return mode==0&&sends==1?-1:0;
}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *type,void **payload,uint32_t *len){
 assert(c==&connection&&active);
 if(mode==1&&sends==1)return -1;
 if(script==1&&sends==2)return -1; /* a hint, then the reply lost */
 struct efs_msg_inode_reply *r=calloc(1,sizeof(*r));assert(r);
 *payload=r;*len=sizeof(*r);*type=appends?EFS_MSG_INODE_APPEND_REPLY:EFS_MSG_INODE_CREATE_REPLY;
 r->inode.ino=42;r->inode.parent=1;strcpy(r->inode.name,"unique");
 if(mode==4)r->status=EFS_INODE_RPC_EXIST;
 else if(mode==5||(mode==2&&sends==1))r->status=EFS_INODE_RPC_BUSY;
 else if(script==3&&sends==1){r->status=EFS_INODE_RPC_NOT_PRIMARY;r->uncached=1;} /* the byte, on a type no server marks */
 else if((mode==3||script==1)&&sends==1){r->status=EFS_INODE_RPC_NOT_PRIMARY;r->primary_id=2;}
 else if(script==2&&sends==1)r->status=EFS_INODE_RPC_NOT_PRIMARY; /* no hint to follow */
 return 0;
}
'''
code += r'''
static __thread uint64_t rpc_tl_sent;static __thread __attribute__((unused)) uint32_t rpc_tl_answer_nid, rpc_tl_answer_status; /* K237 */static __thread unsigned rpc_tl_lost;static __thread __attribute__((unused)) int rpc_tl_expired;static __thread __attribute__((unused)) unsigned rpc_tl_cut; /* K589 */ /* W155 */
static __thread __attribute__((unused)) int rpc_tl_busy_to_caller;
'''+busy_skip+r'''
static __thread efs_node_id_t rpc_tl_avoid __attribute__((unused));
static void efs_client_rpc_set_deadline_ms(uint64_t d){(void)d;}
'''
code += '\n'.join(function(n) for n in ['rpc_status_to_efs','stale_retryable','stale_names_other','stale_to_caller','opid_suffix','rpc_forget_leader','rpc_retry_peer','rpc_type_mutates','rpc_identified','rpc_req_ident','rpc_resolve_ms','rpc_unbind_request_end','rpc_send_recv_shard_once'])
code += r'''
static int rpc_send_recv_dual_once(uint8_t type,const void *req,uint32_t len,uint8_t expect,void *reply,uint32_t size,int unused){(void)unused;return rpc_send_recv_shard_once(1,type,req,len,expect,reply,size,0,NULL,NULL);}
'''
code += '\n'.join(function(n) for n in ['rpc_resolve_identified','rpc_cut_end','rpc_send_recv_shard','rpc_send_recv_owner'])
code += r'''
static int rpc_send_recv_dual(uint8_t type,const void *req,uint32_t len,uint8_t expect,void *reply,uint32_t size,int unused){(void)unused;return rpc_send_recv_shard(1,type,req,len,expect,reply,size,0,NULL);}
'''+ '\n'.join(function(n) for n in ['rpc_create_target', 'efs_client_rpc_create', 'efs_client_rpc_symlink'])+r'''
int main(void){
 for(mode=0;mode<6;mode++)for(unsigned directory=0;directory<3;directory++){
  sends=pauses=0;unsigned before=begins;efs_ino_t ino=0;struct efs_inode row={0};
  uint8_t target[EFS_MAX_PATH-1];memset(target,'x',sizeof(target));
  g_client.flock_token=99;
  int rc=directory==2 ? efs_client_rpc_symlink(1,1,"unique",target,sizeof(target),0,0,&row)
      : efs_client_rpc_create(1,1,"unique",(directory?S_IFDIR:S_IFREG)|0600,0,0,0,&ino,&row);
  const struct efs_msg_inode_create *req=(const void*)original;
  if(directory==2){
   assert(req->flags==EFS_CREATE_F_SYMLINK&&req->mode==(S_IFLNK|0777)&&req->owner==0);
   assert(req->target_len==sizeof(target)&&!memcmp(req->target,target,sizeof(target)));
   if(rc==EFS_OK)ino=row.ino;
  }else assert(req->target_len==0&&req->owner==99);
  assert(begins==before+1&&ends==begins&&!active);
  if(mode==4)assert(rc==EFS_ERR_EXIST&&sends==1&&ino==0);
  else if(mode==5)assert(rc==EFS_ERR_BUSY&&sends==16&&pauses==15&&ino==0);
  else assert(rc==EFS_OK&&sends==2&&ino==42&&row.ino==42);
 }
 sends=0;unsigned before=begins,checks=session_checks;
 uint8_t target[EFS_MAX_PATH];memset(target,'x',sizeof(target));
 assert(efs_client_rpc_symlink(1,1,"unique",NULL,1,0,0,NULL)==EFS_ERR_INVAL);
 assert(efs_client_rpc_symlink(1,1,"unique",target,0,0,0,NULL)==EFS_ERR_INVAL);
 assert(efs_client_rpc_symlink(1,1,"unique",target,sizeof(target),0,0,NULL)==EFS_ERR_INVAL);
 target[1]=0;
 assert(efs_client_rpc_symlink(1,1,"unique",target,2,0,0,NULL)==EFS_ERR_INVAL);
 assert(begins==before&&checks==session_checks&&sends==0);
 /* K211: send loss, reply loss, a hint, a hint then a lost reply, a refusal without a hint; each send carries
  * the time left then, and exactly the sends after a followed hint carry the flag. Every call starts clear. */
 for(unsigned run=0;run<5;run++){
  static const struct{unsigned mode,script,sends,flags[3];} want[5]={{0,0,2,{0,0}},{1,0,2,{0,0}},{3,0,2,{0,1}},{9,1,3,{0,1,1}},{9,2,2,{0,0}}};
  mode=want[run].mode;script=want[run].script;
  unsigned char packet[APPEND_LEN],kept[APPEND_LEN];memset(packet,0,sizeof(packet));
  ((struct efs_msg_inode_append*)packet)->len=4096;memcpy(kept,packet,sizeof(packet));
  struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);
  deadline_ms=(uint64_t)ts.tv_sec*1000u+(uint64_t)ts.tv_nsec/1000000u+30000;
  sends=appends=0;struct efs_msg_inode_reply r;active=1;
  assert(rpc_send_recv_shard_once(1,EFS_MSG_INODE_APPEND,packet,sizeof(packet),EFS_MSG_INODE_APPEND_REPLY,&r,sizeof(r),0,NULL,NULL)==EFS_OK);
  assert(appends==want[run].sends&&stamped[0]>25000&&stamped[0]<=30000);
  for(unsigned i=0;i<appends;i++)assert(flagged[i]==want[run].flags[i]);
  for(unsigned i=1;i<appends;i++)assert(stamped[i]<=stamped[i-1]-1000&&stamped[i]>stamped[i-1]-5000);
  assert(!memcmp(packet,kept,sizeof(packet))); /* the caller's request is not written */
 }
 script=0;
 for(unsigned past=0;past<2;past++){ /* no deadline, and one already passed: 0 */
  unsigned char packet[APPEND_LEN];memset(packet,0,sizeof(packet));
  ((struct efs_msg_inode_append*)packet)->remaining_ms=77;
  deadline_ms=past;mode=9;sends=appends=0;struct efs_msg_inode_reply r;
  assert(rpc_send_recv_shard_once(1,EFS_MSG_INODE_APPEND,packet,sizeof(packet),EFS_MSG_INODE_APPEND_REPLY,&r,sizeof(r),0,NULL,NULL)==EFS_OK);
  assert(appends==1&&stamped[0]==0&&flagged[0]==0);
 }
 { /* K589: the byte on a type outside the marked list is not a stop's mark */
  unsigned char packet[APPEND_LEN];memset(packet,0,sizeof(packet));
  ((struct efs_msg_inode_append*)packet)->len=4096;deadline_ms=0;mode=9;script=3;sends=appends=0;rpc_tl_cut=0;
  struct efs_msg_inode_reply r;
  assert(rpc_send_recv_shard_once(1,EFS_MSG_INODE_APPEND,packet,sizeof(packet),EFS_MSG_INODE_APPEND_REPLY,&r,sizeof(r),0,NULL,NULL)==EFS_OK);
  assert(sends==2 && !rpc_tl_cut);script=0;
 }
 deadline_ms=0;active=0;
 puts("CREATE retry identity: send/recv loss, BUSY, leader redirect, real EEXIST and exhausted BUSY for files/directories/maximum symlinks; invalid targets rejected before admission PASS");puts("APPEND remaining time stamped per send, followed hint flagged PASS");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-create-retry-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(['cc','-std=gnu11', '-include', str(root/'tests/k171_wait_stubs.h'),'-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),libefs(),'-pthread','-lm','-ldl','-libverbs','-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)

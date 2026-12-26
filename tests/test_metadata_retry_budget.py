#!/usr/bin/env python3
"""Both production metadata retry loops bound backoff and reclaim failed replies."""
from pathlib import Path
import os,shlex,subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=Path(os.environ.get('EFS_INODE_RPC_SOURCE',root/'src/client/inode_rpc.c')).read_text()
n=(root/'src/client/efs_fuse/namespace.c').read_text();a=n.index('int efs_rc_to_errno(int rc)\n{');ns=n[a:n.index('\n}',a)+2]
def fn(prefix,second=False):
 a=s.index(prefix)
 if second:a=s.index(prefix,a+len(prefix))
 return s[a:s.index('\n}',a)+2]
# K395's skip rule, from the source, with its per-call record.
busy_skip = ('static uint32_t raft_group_voters(uint8_t g, int n) { (void)g; (void)n; return 7; }\n' +
             s[s.index('struct rpc_busy_skip {'):s.index('\n}', s.index('void rpc_busy_skip_ends('))+3])
code=r'''
#include "efs/busy_pace.h"
#include "efs/metrics.h"
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "metadata_read_route.h"
#include <assert.h>
#include <errno.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/stat.h>
static __attribute__((unused)) void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
static uint64_t now=1000,deadline;static unsigned calls,sleeps,freed,drops,releases;static uint64_t ok_at;static unsigned held; /* K335: BUSY until then; the reply's file_held */
static int lookup_case,lookup_size_delta;
static int reply_status,fail_recv,fail_send,bad_type,expire_recv;
static unsigned read_hint;
static unsigned sequence,seq_sends,seq_nodes[32];
static unsigned mkdir_ready, mkdir_packet_len;
static unsigned char mkdir_packet[sizeof(struct efs_msg_inode_create)+EFS_OPID_WIRE_LEN];
static unsigned failover,routing_sends,stale_hint,read_stale_loop,read_sends,read_nodes[32];
struct efs_conn {unsigned node;};static struct efs_conn connection;
static uint64_t full_until;static unsigned cost_ms,late_tries; /* a refused checkout takes cost_ms; tries that start in the call's last second */
static unsigned null_conns; /* K387: every voter at its cap, nothing held, until then */
static void rpc_learn_leader(const struct efs_msg_inode_reply*r){(void)r;}
static unsigned g_group_leader[2];
static efs_node_id_t g_last_ok[2] __attribute__((unused)); static void __attribute__((unused)) rpc_note_ok(uint8_t g, efs_node_id_t n){(void)g;(void)n;} enum { RPC_BUSY_MOVE_N = 3 };
enum { EFS_RAFT_GROUP_SHARD = 0, EFS_RAFT_GROUP_SHARD2 = 2 };

static struct {unsigned node_count;} g_client={4};
static struct efs_meta_read_routes g_read_routes={.mu=PTHREAD_MUTEX_INITIALIZER};
static int efs_client_node_is_down(efs_node_id_t n){(void)n;return 0;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
int efs_client_rpc_past_deadline(void){return deadline&&now>=deadline;}
static int rpc_past_deadline(void){return efs_client_rpc_past_deadline();}
static int fake_clock(int id,struct timespec*t){(void)id;t->tv_sec=now/1000;t->tv_nsec=(now%1000)*1000000;return 0;}
static unsigned paused_ms[128];
static int fake_sleep(unsigned us){now+=us/1000;if(sleeps<128)paused_ms[sleeps]=us/1000;sleeps++;return 0;}
static void test_free(void*p){if(p)freed++;free(p);}
#define free test_free
#define clock_gettime fake_clock
#undef fake_end_passed
#define fake_end_passed() (fake_end && efs_wait_now_ms() >= fake_end) /* K465 */
static uint64_t efs_wait_now_ms(void){struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);return (uint64_t)ts.tv_sec*1000u+(uint64_t)ts.tv_nsec/1000000u;} /* K372: the injectable clock, through this harness's clock */
#define raft_voter_conn_avoid(sh,nid,skip,dead) raft_voter_conn_skip((sh),(nid),(skip)) /* K372: the carried-mask picker; this unit has no mask */
#define usleep fake_sleep
static struct efs_conn *efs_client_conn_get(efs_node_id_t n){if(now<full_until){null_conns++;return NULL;}if(failover==3 && n==2){routing_sends++;return NULL;}connection.node=n;return &connection;}
static struct efs_conn *raft_voter_conn_skip(uint32_t s,efs_node_id_t*n,efs_node_id_t skip){(void)s;if(now<full_until){*n=skip==1?2:1;null_conns++;late_tries+=now>=30000;now+=cost_ms;return NULL;}*n=read_stale_loop?(skip==1?3:1):(failover&&skip==2)?3:1;connection.node=*n;return &connection;}
static struct efs_conn *raft_dual_voter_conn(efs_node_id_t*n,efs_node_id_t skip){return raft_voter_conn_skip(0,n,skip);}
static int efs_client_conn_was_cut(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;return 0;}
static void efs_client_conn_drop(efs_node_id_t n,struct efs_conn*c){(void)n;(void)c;drops++;}
static void efs_client_conn_release(efs_node_id_t n,struct efs_conn*c){(void)n;(void)c;releases++;}
static void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn*c){(void)n;(void)c;}
static int rpc_reply_wait_cut(uint8_t t,const void *r,uint32_t l){(void)t;(void)r;(void)l;return 0;}
static int rpc_prof_enabled(void){return 0;}
static unsigned long long rpc_prof_now_us(void){return now*1000;}
static void rpc_prof_add(int type,unsigned long long a,unsigned long long b,unsigned long long c,unsigned long long d){(void)type;(void)a;(void)b;(void)c;(void)d;}
static void rpc_note_slow_ok(uint8_t t,int a,int b,uint8_t st,unsigned long long n){(void)t;(void)a;(void)b;(void)st;(void)n;}
static int stale_retryable(uint8_t type){(void)type;return 1;}
static int stale_to_caller(uint8_t t){(void)t;return 0;}
static int stale_names_other(efs_node_id_t h, efs_node_id_t n){(void)h;(void)n;return 0;}
static void efs_client_node_note_fail(efs_node_id_t n){(void)n;}
static void efs_client_node_note_ok(efs_node_id_t n){(void)n;}
static unsigned efs_raft_shard_group(uint32_t s){(void)s;return 0;}
static void efs_conn_set_recv_timeout(struct efs_conn*c,int n){(void)c;(void)n;}
int efs_conn_send_msg(struct efs_conn*c,uint8_t t,const void*p,uint32_t n){(void)t;if(sequence){assert(seq_sends<32);seq_nodes[seq_sends++]=c->node;if(sequence==3&&seq_sends==3)return 1;}if(read_stale_loop){assert(read_sends<32);read_nodes[read_sends++]=c->node;if(c->node==2 && (read_stale_loop==1 || read_sends==2))return 1;}if(stale_hint && calls)assert(c->node==3);if(mkdir_ready){assert(n<=sizeof(mkdir_packet));if(!mkdir_packet_len){memcpy(mkdir_packet,p,n);mkdir_packet_len=n;}else assert(n==mkdir_packet_len&&!memcmp(mkdir_packet,p,n));}if(failover){routing_sends++;if(routing_sends==2){assert(c->node==2);if(failover==2)return 1;}if(routing_sends==3)assert(c->node==3);}return fail_send;}
int efs_conn_recv_msg(struct efs_conn*c,uint8_t*t,void**p,uint32_t*n){(void)c;calls++;if(lookup_case){struct efs_msg_inode_lookup_reply*r=calloc(1,sizeof(*r)+1);assert(r);*p=r;*n=sizeof(*r)+lookup_size_delta;*t=EFS_MSG_INODE_LOOKUP_REPLY;r->rpc.status=EFS_INODE_RPC_BUSY;
 if(calls==1&&lookup_case!=4){r->parent_state=EFS_LOOKUP_PARENT_PRESENT;r->parent.ino=7;r->parent.mode=S_IFDIR|0700;r->parent.uid=123;}
 if(calls==2&&lookup_case==2)r->rpc.status=EFS_INODE_RPC_ERROR;
 if(calls==2&&lookup_case==3)r->rpc.status=EFS_INODE_RPC_OK;
 return 0;}struct efs_msg_inode_reply*r=calloc(1,sizeof(*r));assert(r);r->read_node_id=read_hint;r->status=(mkdir_ready && calls>=mkdir_ready) || (ok_at && now>=ok_at) ? EFS_INODE_RPC_OK : reply_status;r->file_held=held;*p=r;*n=sizeof(*r);*t=bad_type?0:EFS_MSG_INODE_GETATTR_REPLY;if(expire_recv)now=deadline;if(stale_hint && calls==1){r->status=EFS_INODE_RPC_STALE;r->primary_id=3;}if(failover){if(calls==1){r->status=EFS_INODE_RPC_NOT_PRIMARY;r->primary_id=2;}else if(failover==1&&calls==2)return 1;else assert(c->node==3);}if(read_stale_loop){int hinted=c->node==1 || (read_stale_loop==2 && c->node==3);r->status=hinted?EFS_INODE_RPC_NOT_PRIMARY:EFS_INODE_RPC_OK;r->primary_id=hinted?2:0;}if(sequence){if(calls==1){r->status=EFS_INODE_RPC_NOT_PRIMARY;r->primary_id=2;}else if(calls==2)r->status=EFS_INODE_RPC_BUSY;else if(sequence==2&&calls==3){r->status=EFS_INODE_RPC_NOT_PRIMARY;r->primary_id=3;}else if(sequence==4&&calls==3)return 1;else r->status=EFS_INODE_RPC_OK;}return fail_recv;}
static void opid_retry_ack(void *packet,uint32_t length){(void)packet;(void)length;}
static int efs_client_session_check(void){return EFS_OK;} /* K5 mount session, ready */
static __thread uint64_t rpc_tl_sent;static __thread __attribute__((unused)) uint32_t rpc_tl_answer_nid, rpc_tl_answer_status; /* K237 */static __thread unsigned rpc_tl_lost; /* W155 */
static __thread efs_node_id_t rpc_tl_avoid __attribute__((unused));
'''+busy_skip+r'''
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int rpc_send_recv_dual_once(uint8_t,const void*,uint32_t,uint8_t,void*,uint32_t,int);
'''+fn('static int rpc_writer_retry_pause(' ,True)+fn('static void rpc_forget_leader(')+fn('static void rpc_retry_peer(')+'static __thread uint64_t rpc_tl_busy_end;\nstatic __thread int rpc_tl_busy_to_caller;\n'+fn('static void rpc_busy_answered(')+fn('static int rpc_type_mutates(')+fn('static int rpc_identified(')+fn('static const char *rpc_req_ident(')+fn('static uint64_t rpc_resolve_ms(')+fn('static void rpc_unbind_request_end(')+fn('static int rpc_send_recv_shard_once(')+fn('static int rpc_resolve_identified(')+fn('static int rpc_send_recv_shard(')+fn('static int rpc_send_recv_dual_once(',True)+fn('static int rpc_send_recv_dual(',True)+r'''
'''+fn('static int getattr_exhausted(')+'\n'+ns+r'''
static void reset(void){full_until=0;null_conns=0;ok_at=rpc_tl_busy_end=held=0;fake_scope=fake_stall=0;lookup_case=lookup_size_delta=0;calls=sleeps=freed=drops=releases=0;reply_status=EFS_INODE_RPC_OK;fail_recv=fail_send=bad_type=expire_recv=0;now=1000;deadline=0;failover=routing_sends=mkdir_ready=mkdir_packet_len=stale_hint=0;g_group_leader[0]=0;sequence=seq_sends=0;read_hint=read_stale_loop=read_sends=0;memset(g_read_routes.slot,0,sizeof(g_read_routes.slot));}
static int run(int dual,struct efs_msg_inode_reply*r){return dual?rpc_send_recv_dual(EFS_MSG_INODE_GETATTR,NULL,0,EFS_MSG_INODE_GETATTR_REPLY,r,sizeof(*r),100):rpc_send_recv_shard(0,EFS_MSG_INODE_GETATTR,NULL,0,EFS_MSG_INODE_GETATTR_REPLY,r,sizeof(*r),0,NULL);}
int main(void){
 struct efs_msg_inode_lookup lreq={.parent=7};strcpy(lreq.name,"child");
 struct efs_msg_inode_lookup_reply lreply;
 for(int mode=1;mode<=4;mode++){
  reset();lookup_case=mode;memset(&lreply,0,sizeof(lreply));
  int rc=rpc_send_recv_shard(0,EFS_MSG_INODE_LOOKUP,&lreq,sizeof(lreq),EFS_MSG_INODE_LOOKUP_REPLY,&lreply,sizeof(lreply),0,NULL);
  assert(rc==((mode==1||mode==4)?EFS_ERR_BUSY:EFS_OK));
  assert(lreply.parent_state==((mode==1||mode==2)?EFS_LOOKUP_PARENT_PRESENT:EFS_LOOKUP_PARENT_NONE));
  if(mode==1||mode==2)assert(lreply.parent.uid==123);
  if(mode==1||mode==4)assert(calls>16u&&now>=31000&&freed==calls); /* K465: B, not 16 tries */
  else assert(calls==2u&&freed==calls);
 }
 for(int delta=-1;delta<=1;delta+=2){reset();lookup_case=1;lookup_size_delta=delta;
  assert(rpc_send_recv_shard(0,EFS_MSG_INODE_LOOKUP,&lreq,sizeof(lreq),EFS_MSG_INODE_LOOKUP_REPLY,&lreply,sizeof(lreply),0,NULL)==EFS_ERR_PROTO&&calls==1&&freed==1);
 }
 struct efs_msg_inode_reply route_reply;
 /* K387: a GETATTR with every voter full and nothing held asks again with the pause (50 ms doubling to 800 ms),
  * no spin, and succeeds once the state ends: 3 s here, with no thread deadline (16 attempts, about 9.5 s). */
 reset();full_until=now+3000;
 assert(rpc_send_recv_shard(0,EFS_MSG_INODE_GETATTR,NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&route_reply,sizeof(route_reply),0,NULL)==EFS_OK);
 printf("K387 metadata: every voter full 3 s: ok after %llu ms, %u pauses, %u empty checkouts\n",(unsigned long long)(now-1000),sleeps,null_conns);
 assert(calls==1&&sleeps==7&&now>=4000&&now<5000);
 reset();full_until=now+600000; /* never ends: K465 gives this read one end (D64), then an error */
 assert(rpc_send_recv_shard(0,EFS_MSG_INODE_GETATTR,NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&route_reply,sizeof(route_reply),0,NULL)==EFS_ERR_NET);
 assert(efs_rc_to_errno(getattr_exhausted(EFS_ERR_NET))==-EIO&&efs_rc_to_errno(getattr_exhausted(EFS_ERR_BUSY))==-EIO); /* stat()/open(): EIO, never EBUSY */
 printf("K387 metadata: full for ever: error after %llu ms, %u pauses\n",(unsigned long long)(now-1000),sleeps);
 assert(!calls&&sleeps==41&&now==31000&&paused_ms[40]==450); /* D64: ends at 30 s, the last pause clipped to it */
 printf("K387 metadata: pauses ms:");for(unsigned i=0;i<sleeps;i++)printf(" %u",paused_ms[i]);printf("\n");
 /* The clip cannot turn the end into a fast loop, whatever is left there: sweep the cost of a try so that the last
  * pause is clipped to short remainders. */
 unsigned worst=0,shortest=1000;
 for(cost_ms=0;cost_ms<=40;cost_ms++){
  reset();full_until=now+600000;late_tries=0;
  assert(rpc_send_recv_shard(0,EFS_MSG_INODE_GETATTR,NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&route_reply,sizeof(route_reply),0,NULL)==EFS_ERR_NET);
  assert(sleeps<128&&now>=31000&&now<=31000+cost_ms); /* 30 s plus at most the try that was running: no pause follows it */
  if(late_tries>worst)worst=late_tries;
  if(paused_ms[sleeps-1]<shortest)shortest=paused_ms[sleeps-1];
 }
 cost_ms=0;
 printf("K387 metadata: 41 costs of a try: at most %u tries in the last second, shortest last pause %u ms\n",worst,shortest);
 assert(worst<=2&&shortest>=1);
 reset();full_until=now+20000; /* a voter has room again after 20 s: the same call succeeds */
 assert(rpc_send_recv_shard(0,EFS_MSG_INODE_GETATTR,NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&route_reply,sizeof(route_reply),0,NULL)==EFS_OK);
 printf("K387 metadata: a voter has room after 20 s: ok after %llu ms, %u pauses\n",(unsigned long long)(now-1000),sleeps);
 assert(calls==1&&now>=21000&&now<22000);
 /* K33 live trace: a follower repeatedly redirects a read at a stopped
  * leader, while the third voter can answer. No attempt/budget increase. */
 const uint8_t read_types[]={EFS_MSG_INODE_LOOKUP,EFS_MSG_INODE_GETATTR};
 for(unsigned k=0;k<2;k++){
  reset();read_stale_loop=1;
  int stale_rc=rpc_send_recv_shard(0,read_types[k],NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&route_reply,sizeof(route_reply),0,NULL);
  fprintf(stderr,"read stale hint: type=%u rc=%d sends=%u replies=%u clock_ms=%llu\n",
          read_types[k],stale_rc,read_sends,calls,(unsigned long long)now);
  assert(stale_rc==EFS_OK && read_sends==4 && calls==3 && drops==1 && freed==3);
  assert(read_nodes[0]==1 && read_nodes[1]==2 && read_nodes[2]==1 && read_nodes[3]==3);
  /* Even a cached failed endpoint cannot defeat the one exploration. */
  reset();read_stale_loop=1;
  efs_meta_read_route_note(&g_read_routes,efs_meta_read_route_key(read_types[k],NULL,0),2);
  assert(!rpc_send_recv_shard(0,read_types[k],NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&route_reply,sizeof(route_reply),0,NULL));
  assert(read_sends==3 && read_nodes[0]==2 && read_nodes[1]==1 && read_nodes[2]==3);
  /* The other voter can redirect to the recovered peer. No blacklist is
   * retained after it has been given a turn. */
  reset();read_stale_loop=2;
  assert(!rpc_send_recv_shard(0,read_types[k],NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&route_reply,sizeof(route_reply),0,NULL));
  assert(read_sends==5 && read_nodes[3]==3 && read_nodes[4]==2);
  reset();read_stale_loop=1;deadline=1010;
  assert(rpc_send_recv_shard(0,read_types[k],NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&route_reply,sizeof(route_reply),0,NULL)==EFS_ERR_BUSY);
  /* K395 client rule (K421 pacing): the NOT_PRIMARY hint to node 2 is a hint follow, paced on the standard curve.
   * With 10 ms left the pause would pass the deadline, so the call ends before it sends to node 2. Devel followed
   * the hint at once (read_sends==2). Hintless refusals and BUSY stay unchanged. */
  assert(read_sends==1 && calls==1 && now==deadline);
 }
 reset();read_hint=2;assert(!run(0,&route_reply));
 uint64_t key=efs_meta_read_route_key(EFS_MSG_INODE_GETATTR,NULL,0);
 assert(efs_meta_read_route_get(&g_read_routes,key)==2);
 assert(!run(0,&route_reply)&&connection.node==2);
 reset();read_hint=9;assert(!run(0,&route_reply));assert(!efs_meta_read_route_get(&g_read_routes,key));
 reset();read_hint=3;reply_status=EFS_INODE_RPC_BUSY;deadline=1010;
 assert(run(0,&route_reply)==EFS_ERR_BUSY&&!efs_meta_read_route_get(&g_read_routes,key));
 reset();read_hint=3;deadline=1010;expire_recv=1;
 assert(run(0,&route_reply)==EFS_ERR_BUSY&&!efs_meta_read_route_get(&g_read_routes,key));
 for(int d=0;d<2;d++){
 struct efs_msg_inode_reply r;
 reset();assert(!run(d,&r)&&calls==1&&freed==1&&releases==1);
 reset();deadline=1000;assert(run(d,&r)==EFS_ERR_BUSY&&!calls&&!sleeps);
 reset();reply_status=EFS_INODE_RPC_BUSY;deadline=1010;assert(run(d,&r)==EFS_ERR_BUSY&&calls==1&&freed==1&&sleeps==1&&now==1010);
 reset();reply_status=EFS_INODE_RPC_STALE;deadline=1010;assert(run(d,&r)==EFS_ERR_BUSY&&calls==1&&freed==1&&now==1010);
 reset();reply_status=EFS_INODE_RPC_NOT_PRIMARY;deadline=1010;assert(run(d,&r)==EFS_ERR_BUSY&&calls==1&&freed==1&&now==1010);
 reset();fail_recv=1;deadline=1010;assert(run(d,&r)==EFS_ERR_BUSY&&calls==1&&freed==1&&drops==1&&!releases);
 reset();fail_send=1;deadline=1010;assert(run(d,&r)==EFS_ERR_BUSY&&!calls&&drops==1&&sleeps==1);
 reset();deadline=1010;expire_recv=1;memset(&r,0x5a,sizeof(r));struct efs_msg_inode_reply before=r;assert(run(d,&r)==EFS_ERR_BUSY&&freed==1&&!memcmp(&r,&before,sizeof(r)));
 reset();stale_hint=1;assert(!run(d,&r)&&calls==2&&freed==2);
 reset();reply_status=EFS_INODE_RPC_BUSY;assert(run(d,&r)==EFS_ERR_BUSY&&freed==calls&&(d?calls==16&&sleeps==15:calls>16&&now>=31000)); /* K465: the shard send ends at B */
 /* K171: in a wait scope with no thread deadline both ladders pass the 16
  * attempts and end on lack of progress. */
 reset();fake_scope=1;reply_status=EFS_INODE_RPC_BUSY;fake_stall=21;assert(run(d,&r)==EFS_ERR_BUSY&&calls==20);
 }
 /* A live publication owner stays selected across BUSY. Network loss
  * and explicit leader redirects still move it, using the original packet. */
 unsigned char report[64];memset(report,0x5a,sizeof(report));
 struct efs_msg_inode_reply rr;
 for(unsigned mode=1;mode<=4;mode++){
  reset();sequence=mode;mkdir_ready=99;deadline=9000;
  assert(rpc_send_recv_dual_once(EFS_MSG_REPORT_CHUNKS,report,sizeof(report),EFS_MSG_INODE_GETATTR_REPLY,&rr,sizeof(rr),100)==EFS_OK);
  assert(seq_nodes[0]==1 && seq_nodes[1]==2 && seq_nodes[2]==2);
  if(mode==1)assert(seq_sends==3 && calls==3 && !drops);
  if(mode==2)assert(seq_sends==4 && seq_nodes[3]==3);
  if(mode>=3)assert(seq_sends==4 && seq_nodes[3]==1 && drops==1);
  assert(now<deadline && mkdir_packet_len==sizeof(report));
 }
 reset();sequence=1;
 assert(rpc_send_recv_dual_once(EFS_MSG_INODE_GETATTR,NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&rr,sizeof(rr),100)==EFS_OK);
 assert(seq_sends==3 && seq_nodes[0]==1 && seq_nodes[1]==2 && seq_nodes[2]==1);
 /* A permanently busy REPORT still consumes at most 16 attempts, or the
  * shorter caller deadline. It never turns BUSY into successful publication. */
 for(int limited=0;limited<2;limited++){
  reset();reply_status=EFS_INODE_RPC_BUSY;if(limited)deadline=1010;
  assert(rpc_send_recv_dual_once(EFS_MSG_REPORT_CHUNKS,report,sizeof(report),EFS_MSG_INODE_GETATTR_REPLY,&rr,sizeof(rr),100)==EFS_ERR_BUSY);
  assert(calls==(limited?1u:16u) && freed==calls);
  if(limited)assert(now==deadline);
 }
 /* Unlock BUSY is transient admission, not a grant conflict. Preserve the
  * complete owner/range/session packet, the 16 attempts and the deadline. */
 unsigned char unlock[sizeof(struct efs_msg_inode_flock)+EFS_FLOCK_RANGE_LEN+EFS_SESS_WIRE_LEN];
 memset(unlock,0x5a,sizeof(unlock));
 struct efs_msg_inode_flock uq={.ino=4097,.op=EFS_FLOCK_UN|EFS_FLOCK_FCNTL,.owner=123};
 memcpy(unlock,&uq,sizeof(uq));struct efs_msg_inode_reply ur;
 reset();reply_status=EFS_INODE_RPC_BUSY;mkdir_ready=3;
 assert(rpc_send_recv_shard(0,EFS_MSG_INODE_FLOCK,unlock,sizeof(unlock),EFS_MSG_INODE_GETATTR_REPLY,&ur,sizeof(ur),0,NULL)==EFS_OK);
 assert(calls==3 && sleeps==2 && freed==3 && ur.status==EFS_INODE_RPC_OK);
 reset();reply_status=EFS_INODE_RPC_BUSY;deadline=1010;
 assert(rpc_send_recv_shard(0,EFS_MSG_INODE_FLOCK,unlock,sizeof(unlock),EFS_MSG_INODE_GETATTR_REPLY,&ur,sizeof(ur),0,NULL)==EFS_ERR_BUSY);
 assert(calls==1 && sleeps==1 && now==deadline && freed==1);
 reset();reply_status=EFS_INODE_RPC_BUSY;
 assert(rpc_send_recv_shard(0,EFS_MSG_INODE_FLOCK,unlock,sizeof(unlock),EFS_MSG_INODE_GETATTR_REPLY,&ur,sizeof(ur),0,NULL)==EFS_ERR_BUSY);
 assert(calls==16 && sleeps==15 && freed==16);
 /* Grant authority BUSY must retry without changing owner/range/session.
  * This includes nonblocking grants: only a real conflict is immediate. */
 for(unsigned op=EFS_FLOCK_EX;op<=EFS_FLOCK_EX+EFS_FLOCK_NB;op+=EFS_FLOCK_NB){
  uq.op=op;memcpy(unlock,&uq,sizeof(uq));reset();reply_status=EFS_INODE_RPC_BUSY;mkdir_ready=3;
  assert(rpc_send_recv_shard(0,EFS_MSG_INODE_FLOCK,unlock,sizeof(unlock),EFS_MSG_INODE_GETATTR_REPLY,&ur,sizeof(ur),0,NULL)==EFS_OK);
  assert(calls==3 && sleeps==2 && freed==3 && ur.status==EFS_INODE_RPC_OK);
  reset();reply_status=EFS_INODE_RPC_BUSY;deadline=1010;
  assert(rpc_send_recv_shard(0,EFS_MSG_INODE_FLOCK,unlock,sizeof(unlock),EFS_MSG_INODE_GETATTR_REPLY,&ur,sizeof(ur),0,NULL)==EFS_ERR_BUSY);
  assert(calls==1 && sleeps==1 && now==deadline);
  const int terminal[]={EFS_INODE_RPC_LOCKED,EFS_INODE_RPC_LOCK_LIMIT};
  for(unsigned i=0;i<2;i++){
   reset();reply_status=terminal[i];
   assert(rpc_send_recv_shard(0,EFS_MSG_INODE_FLOCK,unlock,sizeof(unlock),EFS_MSG_INODE_GETATTR_REPLY,&ur,sizeof(ur),0,NULL)==EFS_OK);
   assert(calls==1 && !sleeps && freed==1 && ur.status==terminal[i]);
  }
 }
 /* A directory prepare can outlive the legacy 16-attempt window. */
 unsigned char packet[sizeof(struct efs_msg_inode_create)+EFS_OPID_WIRE_LEN]={0};
 ((struct efs_msg_inode_create *)packet)->mode=S_IFDIR|0755;
 struct efs_msg_inode_reply mkdir_reply;
 reset();deadline=31000;reply_status=EFS_INODE_RPC_BUSY;mkdir_ready=21;
 assert(rpc_send_recv_dual(EFS_MSG_INODE_CREATE,packet,sizeof(packet),EFS_MSG_INODE_GETATTR_REPLY,&mkdir_reply,sizeof(mkdir_reply),100)==EFS_OK);
 assert(calls==21 && now<deadline && freed==21);
 reset();deadline=1010;reply_status=EFS_INODE_RPC_BUSY;mkdir_ready=21;
 assert(rpc_send_recv_dual(EFS_MSG_INODE_CREATE,packet,sizeof(packet),EFS_MSG_INODE_GETATTR_REPLY,&mkdir_reply,sizeof(mkdir_reply),100)==EFS_ERR_BUSY);
 assert(calls==1 && now==deadline && freed==1);
 /* Task O: transient namespace admission outlives 16 tries but not the
  * inherited deadline. Every retry must preserve the same complete packet. */
 unsigned char remove[sizeof(struct efs_msg_inode_unlink)+EFS_OPID_WIRE_LEN]={0};
 ((struct efs_msg_inode_unlink *)remove)->is_dir=1;
 for(int d=0;d<2;d++){
  reset();deadline=31000;reply_status=EFS_INODE_RPC_BUSY;mkdir_ready=21;
  int rc=d?rpc_send_recv_dual(EFS_MSG_INODE_UNLINK,remove,sizeof(remove),EFS_MSG_INODE_GETATTR_REPLY,&mkdir_reply,sizeof(mkdir_reply),100):rpc_send_recv_shard(0,EFS_MSG_INODE_UNLINK,remove,sizeof(remove),EFS_MSG_INODE_GETATTR_REPLY,&mkdir_reply,sizeof(mkdir_reply),0,NULL);
  assert(rc==EFS_OK && calls==21 && now<deadline && freed==21);
  reset();deadline=1500;reply_status=EFS_INODE_RPC_BUSY;mkdir_ready=21;
  rc=d?rpc_send_recv_dual(EFS_MSG_INODE_UNLINK,remove,sizeof(remove),EFS_MSG_INODE_GETATTR_REPLY,&mkdir_reply,sizeof(mkdir_reply),100):rpc_send_recv_shard(0,EFS_MSG_INODE_UNLINK,remove,sizeof(remove),EFS_MSG_INODE_GETATTR_REPLY,&mkdir_reply,sizeof(mkdir_reply),0,NULL);
  assert(rc==EFS_ERR_BUSY && now==deadline && freed==calls);
 }
 for(unsigned mode=1;mode<=3;mode++){
  struct efs_msg_inode_reply r;reset();failover=mode;g_group_leader[0]=2;
  assert(!run(0,&r)&&routing_sends==3&&calls==(mode==1?3u:2u)&&g_group_leader[0]==0);
 }
 /* K36: a directory redirect can name the leader just as it crashes.
  * Transport loss must discard that hint for MKDIR, not REPORT alone.
  * Every send keeps the same operation identity; the 30 s clock is fixed. */
 for(unsigned mode=1;mode<=3;mode++){
  reset();failover=mode;g_group_leader[0]=2;deadline=31000;mkdir_ready=1;
  memset(packet,0,sizeof(packet));
  ((struct efs_msg_inode_create *)packet)->mode=S_IFDIR|0755;
  ((struct efs_msg_inode_create *)packet)->parent=1;
  strcpy(((struct efs_msg_inode_create *)packet)->name,"churn");
  assert(rpc_send_recv_dual(EFS_MSG_INODE_CREATE,packet,sizeof(packet),EFS_MSG_INODE_GETATTR_REPLY,&mkdir_reply,sizeof(mkdir_reply),100)==EFS_OK);
  assert(routing_sends==3 && calls==(mode==1?3u:2u) && now<deadline && mkdir_packet_len==sizeof(packet));
 }
 /* K335: ftruncate()'s 8 s (deadline 9000) and 30 s (busy end 31000). A member answering BUSY for a lock or pin on the
  * file (file_held) past the 8 s and then OK gives OK, and for ever ends at the 30 s. A BUSY without it (overload),
  * a redirect (not the leader), no reply, or another request keeps the 8 s. */
 struct efs_msg_inode_reply sr;
 #define SEND(type) rpc_send_recv_shard(0,type,NULL,0,EFS_MSG_INODE_GETATTR_REPLY,&sr,sizeof(sr),0,NULL)
 #define EIGHT() reset();deadline=9000;rpc_tl_busy_end=31000
 EIGHT();reply_status=EFS_INODE_RPC_BUSY;held=1;ok_at=20000;
 assert(SEND(EFS_MSG_INODE_SETATTR)==EFS_OK && sr.status==EFS_INODE_RPC_OK && now>=20000 && now<31000);
 EIGHT();reply_status=EFS_INODE_RPC_BUSY;held=1;
 assert(SEND(EFS_MSG_INODE_SETATTR)==EFS_ERR_BUSY && now==31000);
 EIGHT();reply_status=EFS_INODE_RPC_BUSY;ok_at=20000;
 assert(SEND(EFS_MSG_INODE_SETATTR)==EFS_ERR_BUSY && now==9000);
 EIGHT();reply_status=EFS_INODE_RPC_NOT_PRIMARY;held=1;
 assert(SEND(EFS_MSG_INODE_SETATTR)==EFS_ERR_BUSY && now==9000);
 EIGHT();expire_recv=1;
 assert(SEND(EFS_MSG_INODE_SETATTR)==EFS_ERR_BUSY && now==9000 && deadline==9000);
 EIGHT();reply_status=EFS_INODE_RPC_BUSY;held=1;
 assert(SEND(EFS_MSG_INODE_GETATTR)==EFS_ERR_BUSY && now==9000);
 reset();deadline=9000;reply_status=EFS_INODE_RPC_BUSY;held=1; /* not inside ftruncate() */
 assert(SEND(EFS_MSG_INODE_SETATTR)==EFS_ERR_BUSY && now==9000);
 efs_node_id_t target=2,skip=0;g_group_leader[0]=3;
 rpc_retry_peer(0,2,&target,&skip,1);
 assert(!target&&skip==2&&g_group_leader[0]==3);
 return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-metadata-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11', '-include', str(root/'tests/k171_wait_stubs.h'),'-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client')]+shlex.split(os.environ.get('EFS_TEST_CFLAGS',''))+[str(p),str(root/'src/common/metrics.c'),'-pthread','-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('metadata retries: shard/dual budgets, STALE/BUSY/hints, failed payload cleanup and late-output retention, lost hinted peer rerouting, same-identity MKDIR/RMDIR beyond 16 attempts with shorter deadline enforcement, and exact-packet bounded grant/unlock authority retries with immediate terminal conflicts/capacity PASS')

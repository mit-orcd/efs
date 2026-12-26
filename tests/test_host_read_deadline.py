#!/usr/bin/env python3
"""Execute actual read scope, forwarded RPC and K205 re-send with controlled transport waits."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
def function(name,kind='int'):
    a=s.index('static '+kind+' '+name+'(');return s[a:s.index('\n}',a)+2]+'\n'
scope=r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "efs/txn.h"
#include <assert.h>
#include <string.h>
#include <time.h>
#include <stdio.h>
#define HOST_READ_TRIES 80
#define HOST_TICK_US 5000
#define HOST_SESS_GET 0
struct efs_raft_host {int unused;};
static uint64_t now_ms=10000,deadline,observed;static int status,expire;
uint64_t efs_net_deadline_ms(void){return deadline;}
void efs_net_set_deadline_ms(uint64_t value){deadline=value;}
int efs_net_remaining_ms(int cap){return !deadline?cap:now_ms>=deadline?0:cap;}
static int controlled_clock(clockid_t id,struct timespec *out)
{assert(id==CLOCK_MONOTONIC);out->tv_sec=now_ms/1000;out->tv_nsec=(long)(now_ms%1000)*1000000;return 0;}
static int host_remote_cmd_impl(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,struct efs_msg_raft_mkfs_reply *r,int rid)
{(void)h;assert(g==2 && rid==3 && (n==0 || cmd));(void)r;observed=deadline;if(expire)now_ms=deadline;return status;}
static unsigned resends;
static int host_remote_cmd_resend(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,struct efs_msg_raft_mkfs_reply *r,int rid)
{(void)h;(void)r;assert(g==2 && rid==3 && n && cmd);resends++;return status;}
/* K261: a single ticket question is handed to the batch queue (tests/test_status_batch.c). */
static unsigned questions;
static int question_rc;
static uint64_t question_ms;
static int host_status_forward(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,struct efs_msg_raft_mkfs_reply *r,int rid)
{(void)h;(void)r;assert(g==2 && rid==3 && n && cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS);questions++;now_ms+=question_ms;return question_rc;}
#define clock_gettime controlled_clock
'''+function('host_submit_read_only')+function('host_prepare_resendable')+csrc.report_resend_rule(s)+function('host_cmd_resendable')+function('host_remote_cmd')+r'''
#undef clock_gettime
int main(void){struct efs_raft_host h;struct efs_msg_raft_mkfs_reply reply;uint8_t cmd=1;
 assert(!host_remote_cmd(&h,2,NULL,0,&reply,3) && observed==10400 && !deadline);
 deadline=10100;assert(!host_remote_cmd(&h,2,NULL,0,&reply,3) && observed==10100 && deadline==10100);
 deadline=9000;status=EFS_ERR_IO;assert(host_remote_cmd(&h,2,NULL,0,&reply,3)==EFS_ERR_BUSY && deadline==9000);
 now_ms=10000;deadline=15000;status=EFS_ERR_STALE;assert(host_remote_cmd(&h,2,NULL,0,&reply,3)==EFS_ERR_STALE && deadline==15000);
 status=EFS_ERR_IO;assert(host_remote_cmd(&h,2,NULL,0,&reply,3)==EFS_ERR_IO && deadline==15000);
 expire=1;assert(host_remote_cmd(&h,2,NULL,0,&reply,3)==EFS_ERR_BUSY && deadline==15000);
 now_ms=10000;deadline=15000;assert(host_remote_cmd(&h,2,&cmd,1,&reply,3)==EFS_ERR_IO && observed==15000 && deadline==15000);
 cmd=EFS_MD_REQ_PUT_TICKET_STATUS;observed=0;assert(!host_remote_cmd(&h,2,&cmd,1,&reply,3) && questions==1 && !observed);
 question_rc=EFS_ERR_BUSY;assert(host_remote_cmd(&h,2,&cmd,1,&reply,3)==EFS_ERR_BUSY && questions==2 && !observed);
 question_rc=EFS_ERR_FENCED;assert(host_remote_cmd(&h,2,&cmd,1,&reply,3)==EFS_ERR_FENCED && !observed);
 /* "not admitted" from a batch: the ticket is asked alone, under the read budget, for its state */
 question_rc=EFS_ERR_STALE;status=EFS_OK;expire=0;now_ms=10000;deadline=15000;
 assert(!host_remote_cmd(&h,2,&cmd,1,&reply,3) && questions==4 && observed==10400 && deadline==15000);
 /* one budget for both asks: what the batch used is gone */
 question_ms=250;now_ms=10000;
 assert(!host_remote_cmd(&h,2,&cmd,1,&reply,3) && questions==5 && observed==10400 && deadline==15000);
 now_ms=10000;deadline=15000;cmd=EFS_MD_REQ_PUT_TICKET_STATUS_BATCH;expire=0;status=EFS_OK;
 assert(!host_remote_cmd(&h,2,&cmd,1,&reply,3) && observed==10400 && deadline==15000);
 deadline=10100;assert(!host_remote_cmd(&h,2,&cmd,1,&reply,3) && observed==10100 && deadline==10100);
 now_ms=10000;deadline=15000;expire=1;status=EFS_ERR_IO;
 assert(host_remote_cmd(&h,2,&cmd,1,&reply,3)==EFS_ERR_BUSY && deadline==15000);
 /* K139: the orphan proof is a read as well: the 400 ms read budget, not the mutation timeout. */
 now_ms=10000;deadline=15000;cmd=EFS_MD_REQ_PUT_ORPHAN_PROOF;expire=0;status=EFS_OK;
 assert(!host_remote_cmd(&h,2,&cmd,1,&reply,3) && observed==10400 && deadline==15000);
 now_ms=10000;deadline=15000;expire=1;status=EFS_ERR_IO;
 assert(host_remote_cmd(&h,2,&cmd,1,&reply,3)==EFS_ERR_BUSY && deadline==15000);
 /* K205: the four replay-safe commands, single or batched, and the two reads take the re-sending path;
  * nothing else does. */
 assert(!resends);status=EFS_OK;expire=0;now_ms=10000;deadline=15000;
 for(unsigned tag=1;tag<256;tag++) for(unsigned sub=0;sub<256;sub++) {
  uint8_t c[2]={(uint8_t)tag,(uint8_t)sub};unsigned before=resends;
  if(host_submit_read_only(c,2))continue;
  assert(!host_remote_cmd(&h,2,c,2,&reply,3));
  int want=tag==EFS_MD_CMD_DECIDE||tag==EFS_MD_CMD_RESOLVE||tag==EFS_MD_CMD_DROP||tag==EFS_MD_CMD_TXN_RETIRE||
   (tag==EFS_MD_CMD_TXN_BATCH&&(sub==EFS_MD_CMD_DECIDE||sub==EFS_MD_CMD_RESOLVE||sub==EFS_MD_CMD_DROP||sub==EFS_MD_CMD_TXN_RETIRE))||
   (tag==EFS_MD_CMD_SESSION&&sub==HOST_SESS_GET);
  assert(resends==before+(unsigned)want);
 }
 {uint8_t c=EFS_MD_CMD_TXN_BATCH;unsigned before=resends;assert(!host_remote_cmd(&h,2,&c,1,&reply,3) && resends==before);}
 {uint8_t c=EFS_MD_CMD_SESSION;unsigned before=resends;assert(!host_remote_cmd(&h,2,&c,1,&reply,3) && resends==before);}
 /* K205: the append catch-up is re-sent when it is the 58-byte form naming the writer: a second copy completes nothing
  * that is not already done (test_append_transaction). */
 {uint8_t c[58]={EFS_MD_CMD_APPEND_CATCHUP};c[37]=1;unsigned before=resends;
  assert(!host_remote_cmd(&h,2,c,58,&reply,3) && resends==before+1);
  assert(!host_remote_cmd(&h,2,c,57,&reply,3) && resends==before+1);
  assert(!host_remote_cmd(&h,2,c,59,&reply,3) && resends==before+1);
  c[37]=0;assert(!host_remote_cmd(&h,2,c,58,&reply,3) && resends==before+1);}
 /* the expiry-policy read is one byte long */
 {uint8_t c=EFS_MD_REQ_EXPIRY_SWITCH;unsigned before=resends;assert(!host_remote_cmd(&h,2,&c,1,&reply,3) && resends==before+1);}
 puts("read scope: one absolute400ms budget, shorter inherited/expired budgets, restoration, semantic/hard refusal and unchanged mutation uncertainty PASS");}
'''
rpc=r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "efs/wire.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#define HOST_CMD_MAX 512
#define HOST_SUBMIT_FORWARDED 0x80u
struct group_views {int unused;};
struct efs_raft_host {int raft_id;struct group_views gv;};
static struct efs_conn peer;static int setters,drops,releases,sends,recvs,fail_send,fail_recv,bad_type,short_reply,expected_timeout,ordinary_gets,read_gets,status_gets;
static int peer_addr(struct efs_raft_host *h,int rid,char *a,size_t n,uint16_t *port)
{(void)h;assert(rid==2);snprintf(a,n,"peer");*port=17432;return 0;}
struct efs_conn *server_peer_conn_get(const char *host,uint16_t port){assert(!strcmp(host,"peer") && port==17432);ordinary_gets++;return &peer;}
struct efs_conn *server_peer_read_conn_get(const char *host,uint16_t port){assert(!strcmp(host,"peer") && port==17432);read_gets++;return &peer; }
struct efs_conn *server_peer_status_conn_get(const char *host,uint16_t port){assert(!strcmp(host,"peer") && port==17432);status_gets++;return &peer; }
static void not_armed(void);
void server_peer_conn_drop(const char *h,uint16_t port,struct efs_conn *c){(void)h;(void)port;assert(c==&peer);not_armed();drops++;}
void server_peer_conn_release(const char *h,uint16_t port,struct efs_conn *c){(void)h;(void)port;assert(c==&peer && c->recv_timeout_ms==17);not_armed();releases++;}
void efs_conn_set_recv_timeout(struct efs_conn *c,int value){assert(c==&peer);setters++;c->recv_timeout_ms=value;}
int efs_set_send_timeout(int fd,int ms){assert(fd==42 && (ms==expected_timeout || ms==EFS_IO_TIMEOUT_MS));return 0;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t type,const void *p,uint32_t n)
{assert(c==&peer && type==EFS_MSG_RAFT_MKFS && ((const uint8_t *)p)[0]==(2|HOST_SUBMIT_FORWARDED) && n>=1 && c->recv_timeout_ms==expected_timeout);sends++;return fail_send;}
static void during_recv(void);
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *type,void **out,uint32_t *n)
{assert(c==&peer && c->recv_timeout_ms==expected_timeout);recvs++;during_recv();if(fail_recv)return -1;
 *type=bad_type?0:EFS_MSG_RAFT_MKFS_REPLY;*n=sizeof(struct efs_msg_raft_mkfs_reply)-(short_reply?1:0);
 *out=calloc(1,sizeof(struct efs_msg_raft_mkfs_reply));return 0;}
static int rpc_spent;
int efs_net_remaining_ms(int cap){return rpc_spent?0:cap;}
'''+csrc.forward_decls()+r'''
/* K205: the leader wait. `armed` mirrors the real list membership, `move_*` make the leader move while the
 * call dials, before it sends, or during the receive. */
static uint64_t now_us=1000000;static int armed,arms,disarms,armed_gets,dial_fail,move_dial,move_dialled,move_arm,move_recv;
uint64_t efs_iostats_now_us(void){return now_us;}
int host_leader_wait_arm(int fd,void *wait){struct host_leader_wait *w=wait;assert(fd==42 && !armed && w->target==2);arms++;
 if(move_arm){w->cut=1;return 1;}armed=1;return 0;}
void host_leader_wait_disarm(void *wait){(void)wait;disarms++;armed=0;}
static void not_armed(void){assert(!armed);}
struct efs_conn *server_peer_conn_get_armed(const char *host,uint16_t port,const struct server_peer_arm *ar)
{assert(!strcmp(host,"peer") && port==17432 && ar->arm==host_leader_wait_arm && ar->disarm==host_leader_wait_disarm);
 struct host_leader_wait *w=ar->ctx;assert(ar->cut==&w->cut);
 armed_gets++;if(move_dial){w->cut=1;return NULL;}if(move_dialled)w->cut=1;return dial_fail?NULL:&peer;}
static int host_submit_stopped;
/* K268: the reply is there at once; tests/test_k268_stop_forward.py runs the real wait. */
static int host_reply_wait(struct efs_conn *c,const char *host,uint16_t port,int ms)
{(void)c;(void)host;(void)port;(void)ms;return 0;}
'''+function('host_submit_read_only')+function('host_rpc_submit')+r'''
static void during_recv(void){if(move_recv){assert(armed && host_submit_fwd);host_submit_fwd->lw.cut=move_recv;}}
static struct host_fwd fw;
static void reset(int kind){peer=(struct efs_conn){.kind=kind,.fd=42,.recv_timeout_ms=17};setters=drops=releases=sends=recvs=fail_send=fail_recv=bad_type=short_reply=ordinary_gets=read_gets=status_gets=rpc_spent=0;expected_timeout=400;
 armed=arms=disarms=armed_gets=dial_fail=move_dial=move_dialled=move_arm=move_recv=0;host_submit_fwd=NULL;}
/* K205: one exchange of a re-sending forward, with the 30 s transport budget `left_ms` still open. */
static int fwd(struct efs_raft_host *h,struct efs_msg_raft_mkfs_reply *r,int left_ms)
{uint8_t body[22]={EFS_MD_CMD_DECIDE};fw=(struct host_fwd){.end_us=now_us+(uint64_t)left_ms*1000};fw.lw.cut=1; /* stale */
 expected_timeout=left_ms<EFS_IO_TIMEOUT_MS?left_ms:EFS_IO_TIMEOUT_MS;peer.recv_timeout_ms=17;host_submit_fwd=&fw;
 return host_rpc_submit(h,2,2,body,sizeof(body),r,EFS_IO_TIMEOUT_MS);}
int main(void){struct efs_raft_host h={.raft_id=0};struct efs_msg_raft_mkfs_reply reply;uint8_t body[900]={0};
 for(int kind=EFS_CONN_TCP;kind<=EFS_CONN_RDMA;kind++) {
  reset(kind);assert(!host_rpc_submit(&h,2,2,NULL,0,&reply,400));assert(setters==2 && releases==1 && !drops && read_gets==1 && !ordinary_gets && !status_gets);
  reset(kind);assert(!host_rpc_submit(&h,2,2,body,sizeof(body),&reply,400));assert(setters==2 && releases==1 && ordinary_gets==1 && !read_gets);
  reset(kind);body[0]=EFS_MD_REQ_PUT_TICKET_STATUS;
  assert(!host_rpc_submit(&h,2,2,body,1,&reply,400));assert(setters==2 && releases==1 && status_gets==1 && !read_gets && !ordinary_gets);
  body[0]=0;
  reset(kind);fail_send=1;assert(host_rpc_submit(&h,2,2,NULL,0,&reply,400)==EFS_ERR_IO && drops==1 && !recvs && !releases);
  reset(kind);fail_recv=1;assert(host_rpc_submit(&h,2,2,NULL,0,&reply,400)==EFS_ERR_IO && drops==1 && !releases);
  reset(kind);bad_type=1;assert(host_rpc_submit(&h,2,2,NULL,0,&reply,400)==EFS_ERR_IO && drops==1 && !releases);
  reset(kind);short_reply=1;assert(host_rpc_submit(&h,2,2,NULL,0,&reply,400)==EFS_ERR_IO && drops==1 && !releases);
  reset(kind);assert(host_rpc_submit(&h,0,2,NULL,0,&reply,400)==EFS_ERR_INVAL && !setters && !sends);
  /* K94: a budget spent in pool admission or setup returns the connection unsent. */
  reset(kind);rpc_spent=1;assert(host_rpc_submit(&h,2,2,NULL,0,&reply,400)==EFS_ERR_BUSY && releases==1 && !sends && !drops && !setters);
  reset(kind);assert(!fwd(&h,&reply,EFS_IO_TIMEOUT_MS) && armed_gets==1 && !ordinary_gets && arms==1 && disarms==1 && releases==1 && !drops && fw.replied && !fw.lost && !fw.cut);
  reset(kind);assert(!fwd(&h,&reply,1234) && releases==1 && setters==2);
  reset(kind);assert(fwd(&h,&reply,0)==EFS_ERR_BUSY && !armed_gets && !sends && !fw.lost && !fw.cut);
  reset(kind);dial_fail=1;assert(fwd(&h,&reply,1000) && !fw.lost && !fw.cut && !sends && !releases && !drops);
  reset(kind);move_dial=1;assert(fwd(&h,&reply,1000) && fw.lost && fw.cut && !sends && !releases && !drops);
  reset(kind);move_arm=1;assert(fwd(&h,&reply,1000)==EFS_ERR_IO && fw.lost && fw.cut && drops==1 && !releases && !sends && !setters);
  /* The dial's handshake finished before the shutdown: that connection never goes back to the pool. */
  reset(kind);move_dialled=1;assert(fwd(&h,&reply,1000)==EFS_ERR_IO && fw.lost && fw.cut && drops==1 && !releases && !arms && !sends && !setters);
  reset(kind);move_dialled=rpc_spent=1;assert(fwd(&h,&reply,1000)==EFS_ERR_IO && fw.lost && drops==1 && !releases && !sends);
  reset(kind);move_recv=fail_recv=1;assert(fwd(&h,&reply,1000)==EFS_ERR_IO && drops==1 && !releases && disarms==1 && fw.lost && fw.cut && !fw.replied);
  reset(kind);fail_recv=1;assert(fwd(&h,&reply,1000)==EFS_ERR_IO && drops==1 && disarms==1 && !fw.lost && !fw.cut);
  reset(kind);fail_send=1;assert(fwd(&h,&reply,1000)==EFS_ERR_IO && drops==1 && disarms==1 && !fw.lost);
  reset(kind);move_recv=1;assert(!fwd(&h,&reply,1000) && drops==1 && !releases && disarms==1 && fw.replied && !fw.lost && !fw.cut);
  reset(kind);rpc_spent=1;assert(fwd(&h,&reply,1000)==EFS_ERR_BUSY && releases==1 && !arms && !sends && !fw.lost);
  /* the cause of a cut stays readable: the routing loop ends its call on a mark, not on a new leader */
  reset(kind);move_recv=HOST_CUT_MARK;fail_recv=1;assert(fwd(&h,&reply,1000)==EFS_ERR_IO && fw.lost && fw.lw.cut==HOST_CUT_MARK && drops==1);
  reset(kind);move_recv=HOST_CUT_LEADER;fail_recv=1;assert(fwd(&h,&reply,1000)==EFS_ERR_IO && fw.lost && fw.lw.cut==HOST_CUT_LEADER);
  /* the reply won the race against the mark: kept, nothing lost */
  reset(kind);move_recv=HOST_CUT_MARK;assert(!fwd(&h,&reply,1000) && drops==1 && !fw.lost);
 }
 puts("forwarded RPC: proof/STATUS/mutation slot classes (DQ), TCP/RDMA receive limits, previous timeout restoration, large-frame ownership, lost/short/wrong replies drop connections and refuse authority, a spent budget releases the connection unsent (K94) PASS");}
'''
resend=r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "efs/wire.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#define HOST_CMD_MAX 512
#define HOST_SUBMIT_FORWARDED 0x80u
struct group_views {int unused;};
struct efs_raft_host {int raft_id;struct group_views gv;};
'''+csrc.forward_decls()+r'''
/* K205: the re-sending loop over a scripted routing call. */
#pragma GCC diagnostic ignored "-Wmissing-field-initializers" /* a step names what it sets */
struct step {int rc,lost,replied,cut_before,leader_after,takes_ms;};
static const struct step *script;static unsigned calls,begins,selfs,logs;static int leader,self_rc,self_leader_after,incompatible,prefers[8];
static uint64_t now_us=5000,budget;static uint32_t cmd_len;static uint8_t cmd[900];
static const struct step *endless; /* every routing call answers this, however many there are */
uint64_t efs_iostats_now_us(void){return now_us+=1000;}
void host_leader_wait_begin(struct host_leader_wait *w,struct group_views *gv,uint8_t g){assert(gv && g==2);*w=(struct host_leader_wait){.group=g,.fd=-1,.target=-1};begins++;}
static int host_local_leader(struct efs_raft_host *h,uint8_t g){(void)h;assert(g==2);return leader;}
static int host_group_incompatible(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return incompatible;}
#define efs_telemetry_log(level,...) (logs++)
void server_raft_host_submit(const uint8_t *p,uint32_t n,struct efs_msg_raft_mkfs_reply *out)
{assert(!host_submit_fwd && n==cmd_len+1 && p[0]==(2|HOST_SUBMIT_FORWARDED) && !memcmp(p+1,cmd,cmd_len));selfs++;memset(out,0,sizeof(*out));out->rc=self_rc;out->index=77;leader=self_leader_after;}
static int host_remote_cmd_impl(struct efs_raft_host *h,uint8_t g,const uint8_t *c,uint32_t n,struct efs_msg_raft_mkfs_reply *r,int rid)
{(void)h;assert(g==2 && c==cmd && n==cmd_len && host_submit_fwd && (endless || calls<8));const struct step *s=endless?endless:&script[calls];
 if(!calls)budget=host_submit_fwd->end_us;
 assert(host_submit_fwd->end_us==budget && !host_submit_fwd->lost && !host_submit_fwd->replied);
 prefers[calls++&7]=rid;host_submit_fwd->lost=s->lost && now_us<budget; /* a spent budget sends and loses nothing */
 now_us+=(uint64_t)s->takes_ms*1000;host_submit_fwd->cut|=s->lost|s->cut_before;host_submit_fwd->replied=s->replied;
 memset(r,0,sizeof(*r));r->rc=s->rc;leader=s->leader_after;return s->rc;}
'''+function('host_submit_self','void')+function('host_remote_cmd_resend')+r'''
static struct efs_raft_host h={.raft_id=0};static struct efs_msg_raft_mkfs_reply rep;
static int run(int first_leader,int prefer,const struct step *s)
{script=s;calls=begins=selfs=logs=0;leader=first_leader;int rc=host_remote_cmd_resend(&h,2,cmd,cmd_len,&rep,prefer);assert(!host_submit_fwd);return rc;}
#define RUN(l,p,...) run(l,p,(const struct step[]){__VA_ARGS__})
#define CUT(next) {EFS_ERR_IO,1,0,0,next}
int main(void)
{
 cmd[0]=EFS_MD_CMD_DECIDE;cmd_len=27;
 assert(!RUN(1,2,{EFS_OK,0,1,0,1}) && calls==1 && prefers[0]==1 && !selfs && begins==1 && !logs);
 assert(!RUN(-1,2,{EFS_OK,0,1,0,-1}) && prefers[0]==2);
 /* never cut: every answer passes through unchanged, one routing call */
 int errs[]={EFS_ERR_BUSY,EFS_ERR_IO,EFS_ERR_NOT_PRIMARY,EFS_ERR_STALE};
 for(int i=0;i<4;i++)for(int replied=0;replied<2;replied++)assert(RUN(1,1,{errs[i],0,replied,0,1})==errs[i] && calls==1);
 assert(!RUN(1,1,CUT(2),{EFS_OK,0,1,0,2}) && calls==2 && begins==2 && logs==1 && prefers[1]==2);
 assert(!RUN(1,1,CUT(-1),{EFS_OK,0,1,0,2}) && prefers[1]==-1);
 assert(!RUN(1,1,CUT(2),CUT(1),{EFS_OK,0,1,0,1}) && calls==3 && prefers[2]==1 && logs==2);
 /* after a cut copy the outcome is unknown: only a replica's verdict is reported as one */
 assert(RUN(1,1,CUT(2),{EFS_ERR_NOT_PRIMARY,0,1,0,2})==EFS_ERR_IO);
 assert(RUN(1,1,CUT(2),{EFS_ERR_NOT_PRIMARY,0,0,0,2})==EFS_ERR_IO);
 assert(RUN(1,1,CUT(2),{EFS_ERR_BUSY,0,0,0,2})==EFS_ERR_IO);
 assert(RUN(1,1,CUT(2),{EFS_ERR_STALE,0,1,0,2})==EFS_ERR_STALE);
 assert(RUN(1,1,{EFS_ERR_NOT_PRIMARY,0,1,1,2})==EFS_ERR_IO && calls==1); /* cut inside one routing call */
 /* K205: the append catch-up through the same loop: a copy cut when the receiving member stops leading goes to the
  * new leader once, whose verdict is the answer */
 cmd[0]=EFS_MD_CMD_APPEND_CATCHUP;cmd_len=58;cmd[37]=1;
 assert(!RUN(1,1,CUT(2),{EFS_OK,0,1,0,2}) && calls==2 && begins==2 && logs==1 && prefers[1]==2);
 assert(RUN(1,1,CUT(2),{EFS_ERR_BUSY,0,0,0,2})==EFS_ERR_IO);
 assert(RUN(1,1,CUT(2),{EFS_ERR_BUSY,0,1,0,2})==EFS_ERR_BUSY);
 cmd[0]=EFS_MD_CMD_DECIDE;cmd_len=27;
 /* this member leads: the command is submitted here, no exchange */
 self_rc=EFS_OK;self_leader_after=0;
 assert(!RUN(0,1,{0}) && !calls && selfs==1 && rep.index==77);
 self_rc=EFS_ERR_STALE;assert(RUN(0,1,{0})==EFS_ERR_STALE && !calls);
 self_rc=EFS_ERR_NOT_PRIMARY;self_leader_after=2;assert(!RUN(0,1,{EFS_OK,0,1,0,2}) && selfs==1 && calls==1 && prefers[0]==2);
 incompatible=1;self_leader_after=0;assert(!RUN(0,1,{EFS_OK,0,1,0,0}) && !selfs && calls==1);incompatible=0;
 /* the K205 case: cut, and the forwarder is the new leader */
 self_rc=EFS_OK;assert(!RUN(1,1,CUT(0)) && calls==1 && selfs==1);
 self_rc=EFS_ERR_NOT_PRIMARY;self_leader_after=-1;assert(RUN(1,1,CUT(0),{EFS_ERR_NOT_PRIMARY,0,0,0,-1})==EFS_ERR_IO && selfs==1 && calls==2);
 /* every copy cut for the whole budget: the call ends, outcome unknown, one line per cut */
 endless=&(const struct step){EFS_ERR_IO,1,0,0,-1,400};
 assert(RUN(-1,-1,{0})==EFS_ERR_IO && calls>=70 && calls<=76 && logs==calls-1);
 endless=NULL;
 /* a command larger than the stack buffer */
 cmd_len=sizeof(cmd);self_rc=EFS_OK;self_leader_after=0;assert(!RUN(0,1,{0}) && selfs==1);
 puts("K205 re-send: one transport budget, new leader preferred, self-leader submitted locally, unknown outcome after a cut PASS");
 return 0;
}
'''
route=r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "efs/wire.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#define HOST_TICK_US 5000
#define HOST_READ_TRIES 80
#define HOST_SESS_GET 0
#include "efs/txn.h"
struct group_views {int unused;};
struct efs_raft_host {int raft_id;struct group_views gv;};
'''+csrc.forward_decls()+r'''
/* K205: the real routing call and re-sending loop over scripted exchanges. */
struct ex {int to,cut,rc,hint,mark_after,leader_after;};
static const struct ex *script;static unsigned calls,begins,logs;static int leader,hosted,picked;static uint32_t t_marked;static uint64_t now_us;
uint64_t efs_iostats_now_us(void){return now_us+=10;}
int efs_net_remaining_ms(int cap){return cap;}
uint64_t efs_net_deadline_ms(void){return 0;}
void efs_net_set_deadline_ms(uint64_t v){(void)v;assert(0);} /* a read-only command only */
static int usleep(unsigned us){now_us+=us;return 0;}
static void host_deadline_us(struct timespec *ts,long us){uint64_t t=now_us+(uint64_t)us;ts->tv_sec=(time_t)(t/1000000);ts->tv_nsec=(long)(t%1000000)*1000;}
static int host_past_deadline(const struct timespec *e){return now_us>=(uint64_t)e->tv_sec*1000000+(uint64_t)e->tv_nsec/1000;}
void host_leader_wait_begin(struct host_leader_wait *w,struct group_views *gv,uint8_t g){assert(gv && g==2);*w=(struct host_leader_wait){.group=g,.fd=-1,.target=-1};begins++;}
static void host_peers_get(const struct group_views *gv,uint32_t *missed,uint32_t *marked){assert(gv);*missed=0;*marked=t_marked;}
static int host_local_leader(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return hosted?leader:-1;}
static int host_local_view(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return hosted;}
static int host_pick_probe(struct efs_raft_host *h,uint8_t g,int skip){(void)h;(void)g;return skip==picked?-1:picked;}
static void host_fwd_leader_note(uint8_t g,int rid){(void)g;(void)rid;}
static int host_group_incompatible(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 0;}
#define efs_telemetry_log(level,...) (logs++)
static void host_submit_self(uint8_t g,const uint8_t *c,uint32_t n,struct efs_msg_raft_mkfs_reply *r){(void)g;(void)c;(void)n;(void)r;assert(0);}
static int host_rpc_submit(struct efs_raft_host *h,int rid,uint8_t g,const uint8_t *c,uint32_t n,struct efs_msg_raft_mkfs_reply *rep,int io_ms)
{(void)h;(void)g;(void)c;(void)n;(void)io_ms;assert(calls<8);const struct ex *e=&script[calls++];assert(rid==e->to);
 memset(rep,0,sizeof(*rep));rep->rc=e->rc;rep->leader_hint=e->hint;
 if(e->mark_after>=0)t_marked=(uint32_t)e->mark_after;
 if(hosted)leader=e->leader_after;
 int rc=e->cut?EFS_ERR_IO:EFS_OK;now_us+=100;
 if(host_submit_fwd){struct host_fwd *f=host_submit_fwd;f->lw.cut=e->cut;f->lw.target=rid;f->replied|=rc==EFS_OK;f->lost=rc!=EFS_OK&&e->cut;f->cut|=f->lost;}
 return rc;}
'''+'static int host_submit_stopped; /* K268: this member is not stopping */\n'+r'''
'''+function('host_submit_read_only')+function('host_prepare_resendable')+csrc.report_resend_rule(s)+function('host_cmd_resendable')+function('host_remote_cmd_impl')+function('host_remote_cmd_resend')+r'''
static int host_status_forward(struct efs_raft_host *h,uint8_t g,const uint8_t *c,uint32_t n,struct efs_msg_raft_mkfs_reply *r,int rid)
{(void)h;(void)g;(void)c;(void)n;(void)r;(void)rid;assert(0);return 0;}
'''+function('host_remote_cmd')+r'''
static struct efs_raft_host h={.raft_id=0};static struct efs_msg_raft_mkfs_reply rep;static uint8_t cmd[27]={EFS_MD_CMD_DECIDE};
/* a size report of n records, each ticketed with the given flags */
static uint8_t report[HOST_REPORT_PREFIX_LEN+2*HOST_REPORT_REC_LEN];
static uint32_t make_report(unsigned n,uint8_t first,uint8_t second)
{memset(report,0,sizeof(report));report[0]=EFS_MD_CMD_REPORT_PUBLISH;
 for(unsigned i=0;i<n;i++){uint32_t off=HOST_REPORT_PREFIX_LEN+i*HOST_REPORT_REC_LEN;report[off]=EFS_MD_CMD_PUBLISH;report[off+HOST_PUBLISH_LEN-1]=i?second:first;}
 return HOST_REPORT_PREFIX_LEN+n*HOST_REPORT_REC_LEN;}
static void set(int holds,int lead,uint32_t marked,const struct ex *s){script=s;calls=begins=logs=0;hosted=holds;leader=lead;picked=1;t_marked=marked;}
#define SCRIPT(...) (const struct ex[]){__VA_ARGS__}
#define RESEND(prefer) host_remote_cmd_resend(&h,2,cmd,sizeof(cmd),&rep,prefer)
#define ONE(prefer) host_remote_cmd_impl(&h,2,cmd,sizeof(cmd),&rep,prefer)
int main(void)
{
 /* A live leader marked by mistake while it holds the request: the mark ends that routing call at once, and
  * the next copy asks the same member again, whether Raft names it here or another member's reply does. */
 set(1,2,0,SCRIPT({2,HOST_CUT_MARK,0,-1,4,2},{2,0,EFS_OK,2,-1,2}));
 assert(!RESEND(-1) && rep.rc==EFS_OK && calls==2 && begins==2 && logs==1);
 set(0,-1,0,SCRIPT({2,HOST_CUT_MARK,0,-1,4,-1},{1,0,EFS_ERR_NOT_PRIMARY,2,-1,-1},{2,0,EFS_OK,2,-1,-1}));
 assert(!RESEND(2) && rep.rc==EFS_OK && calls==3 && begins==2 && logs==1);
 /* a new leader ends the exchange only; the routing call goes on to it */
 set(1,2,0,SCRIPT({2,HOST_CUT_LEADER,0,-1,-1,3},{3,0,EFS_OK,3,-1,3}));
 assert(!RESEND(-1) && calls==2 && begins==1 && !logs);
 /* a caller's earlier reading is not followed to a marked member; another member's mark changes nothing */
 set(0,-1,4,SCRIPT({1,0,EFS_OK,1,-1,-1}));assert(!ONE(2) && calls==1);
 set(0,-1,8,SCRIPT({2,0,EFS_OK,2,-1,-1}));assert(!ONE(2) && calls==1);
 set(1,2,4,SCRIPT({2,0,EFS_OK,2,-1,2}));assert(!ONE(2) && calls==1); /* Raft names it */
 set(0,-1,4,SCRIPT({1,0,EFS_ERR_NOT_PRIMARY,2,-1,-1},{2,0,EFS_OK,2,-1,-1}));assert(!ONE(2) && calls==2); /* a reply names it */
 set(1,2,~0u,SCRIPT({40,0,EFS_OK,2,-1,2}));assert(!ONE(40) && calls==1); /* past the mask: passed on as before, no shift */
 /* A size report through the whole routing decision: the frame alone chooses the re-sending loop. The first copy is
  * cut by a mark and goes again, also one whose record settles a deleted file's ticket; an unticketed record or a
  * frame that is not whole records keeps the single copy, with no leader wait begun and no cut line. */
 uint32_t rn=make_report(2,HOST_PUB_F_TICKETED,HOST_PUB_F_TICKETED);
 set(1,2,0,SCRIPT({2,HOST_CUT_MARK,0,-1,4,2},{2,0,EFS_OK,2,-1,2}));
 assert(!host_remote_cmd(&h,2,report,rn,&rep,-1) && rep.rc==EFS_OK && calls==2 && begins==2 && logs==1);
 set(1,2,0,SCRIPT({2,0,EFS_OK,2,-1,2}));assert(!host_remote_cmd(&h,2,report,rn,&rep,-1) && calls==1 && begins==1 && !logs);
 rn=make_report(2,HOST_PUB_F_TICKETED,HOST_PUB_F_TICKETED|HOST_PUB_F_REJECT_GONE);
 set(1,2,0,SCRIPT({2,HOST_CUT_MARK,0,-1,4,2},{2,0,EFS_OK,2,-1,2}));
 assert(!host_remote_cmd(&h,2,report,rn,&rep,-1) && rep.rc==EFS_OK && calls==2 && begins==2 && logs==1);
 rn=make_report(2,HOST_PUB_F_TICKETED,0);
 set(1,2,0,SCRIPT({2,0,EFS_OK,2,-1,2}));assert(!host_remote_cmd(&h,2,report,rn,&rep,-1) && calls==1 && !begins && !logs);
 rn=make_report(1,HOST_PUB_F_TICKETED,0);
 set(1,2,0,SCRIPT({2,0,EFS_OK,2,-1,2}));assert(!host_remote_cmd(&h,2,report,rn-1,&rep,-1) && !begins);
 set(1,2,0,SCRIPT({2,0,EFS_OK,2,-1,2}));assert(!host_remote_cmd(&h,2,report,HOST_REPORT_PREFIX_LEN,&rep,-1) && !begins);
 puts("K205 routing: a mark ends one routing call, a marked member that is named is asked, a stale preference for one is dropped PASS");
 return 0;
}
'''
inode=r'''
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/wire.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
struct group_views {int unused;};
struct efs_raft_host {int raft_id;struct group_views gv;};
'''+csrc.forward_decls().split('struct host_fwd {')[0]+r'''
/* K205: one forwarded inode request, cut by the heartbeat's mark when it may be sent twice. */
static struct efs_conn peer={.fd=42};static struct host_leader_wait *armed;
static int pooled,armed_gets,arms,drops,releases,sends,logs,dial_cut,dial_cut_conn,arm_refuses,cut_recv,fail_recv,fresh;static uint32_t missed_before,marked_before;
#define efs_telemetry_log(...) (logs++)
static int peer_addr(struct efs_raft_host *h,int rid,char *a,size_t n,uint16_t *port)
{(void)h;assert(rid==2);snprintf(a,n,"peer");*port=17432;return 0;}
static void host_leader_wait_begin(struct host_leader_wait *w,struct group_views *gv,uint8_t g)
{assert(gv && g==HOST_WAIT_NO_GROUP);*w=(struct host_leader_wait){.group=g,.fd=-1,.target=-1,.base_missed=missed_before,.base_marked=marked_before};}
static int host_leader_wait_arm(int fd,void *wait){struct host_leader_wait *w=wait;assert(fd==42 && !armed && w->target==2);arms++;
 if(arm_refuses){w->cut=HOST_CUT_MARK;return 1;}armed=w;return 0;}
static void host_leader_wait_disarm(void *wait){(void)wait;armed=NULL;}
static struct efs_conn *server_peer_conn_get(const char *h,uint16_t p){(void)h;(void)p;pooled++;return &peer;}
static struct efs_conn *server_peer_conn_get_armed(const char *h,uint16_t p,const struct server_peer_arm *ar)
{(void)h;(void)p;struct host_leader_wait *w=ar->ctx;assert(ar->arm==host_leader_wait_arm && ar->cut==&w->cut && w->target==2);armed_gets++;
 if(dial_cut){w->cut=HOST_CUT_MARK;return NULL;}if(dial_cut_conn)w->cut=HOST_CUT_MARK;return &peer;}
static struct efs_conn *server_peer_conn_new(const char *h,uint16_t p){(void)h;(void)p;fresh++;return &peer;}
static void server_peer_conn_drop(const char *h,uint16_t p,struct efs_conn *c){(void)h;(void)p;assert(c==&peer && !armed);drops++;}
static void server_peer_conn_release(const char *h,uint16_t p,struct efs_conn *c){(void)h;(void)p;assert(c==&peer && !armed);releases++;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t n){(void)c;(void)t;(void)b;(void)n;sends++;return 0;}
static int host_submit_stopped,stop_cut; /* K268 */
static int host_reply_wait(struct efs_conn *c,const char *host,uint16_t port,int ms){(void)c;(void)host;(void)port;assert(!ms);
 if(stop_cut){host_submit_stopped=1;return -1;}return 0;}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **b,uint32_t *n){(void)c;if(cut_recv){assert(armed);armed->cut=HOST_CUT_MARK;}
 if(fail_recv)return -1;
 *t=EFS_MSG_INODE_SETATTR_REPLY;*n=sizeof(struct efs_msg_inode_reply);*b=calloc(1,*n);return 0;}
'''+function('host_inode_resendable')+function('host_inode_peer_done','void')+function('host_inode_rpc_peer')+r'''
static struct efs_raft_host h={.raft_id=0};static struct efs_msg_inode_reply out;static uint8_t body[8192];
static void reset(void){pooled=armed_gets=arms=drops=releases=sends=logs=dial_cut=dial_cut_conn=arm_refuses=cut_recv=fail_recv=fresh=0;missed_before=marked_before=0;armed=NULL;}
static int fwd(uint8_t type,uint32_t n){return host_inode_rpc_peer(&h,2,type,body,n,EFS_MSG_INODE_SETATTR_REPLY,&out,sizeof(out));}
#define HELD EFS_MSG_INODE_HOLD,sizeof(struct efs_msg_inode_hold)+EFS_OPID_WIRE_LEN
int main(void)
{
 /* Which requests may be sent twice: reads at any length; HOLD and the nonblocking flock with their replay
  * identity; no other request at any length. */
 const uint8_t reads[]={EFS_MSG_INODE_GETATTR,EFS_MSG_INODE_LOOKUP,EFS_MSG_INODE_LOOKUP_PATH,EFS_MSG_INODE_READLINK,
  EFS_MSG_INODE_READDIR,EFS_MSG_INODE_GETCHUNKS,EFS_MSG_INODE_APPEND_HOLDERS,
  EFS_MSG_INODE_ROWS_READ,EFS_MSG_PACK_OBJECT_READ};
 for(unsigned type=0;type<256;type++) {
  int read=0;for(unsigned i=0;i<sizeof(reads);i++)read|=reads[i]==type;
  for(uint32_t n=0;n<5000;n++) {
   int want=read || (type==EFS_MSG_INODE_HOLD && n==sizeof(struct efs_msg_inode_hold)+EFS_OPID_WIRE_LEN) ||
    (type==EFS_MSG_INODE_FLOCK && n==sizeof(struct efs_msg_inode_flock)+EFS_FLOCK_RANGE_LEN+EFS_FLOCK_ORDER_LEN+EFS_OPID_WIRE_LEN);
   assert(host_inode_resendable((uint8_t)type,n)==want);
  }
 }
 reset();assert(!fwd(HELD) && armed_gets==1 && !pooled && arms==1 && releases==1 && !drops && !logs);
 reset();dial_cut=1;assert(fwd(HELD)==-1 && !sends && !drops && !releases && logs==1);
 reset();dial_cut_conn=1;assert(fwd(HELD)==-1 && !sends && drops==1 && !releases && !arms && logs==1);
 reset();arm_refuses=1;assert(fwd(HELD)==-1 && !sends && drops==1 && !releases && logs==1);
 reset();cut_recv=fail_recv=1;assert(fwd(HELD)==-1 && drops==1 && !releases && !armed && logs==1);
 reset();fail_recv=1;assert(fwd(HELD)==-1 && drops==1 && !armed && !logs);
 reset();cut_recv=1;assert(!fwd(HELD) && drops==1 && !releases && !armed && !logs); /* the reply won */
 /* K546: a pack object ask of a member a standing verdict names dials anew; any other keeps the pool */
 reset();assert(!fwd(EFS_MSG_PACK_OBJECT_READ,8) && !fresh && armed_gets==1);
 reset();missed_before=1u<<2;fwd(EFS_MSG_PACK_OBJECT_READ,8);assert(fresh==1 && !armed_gets && !pooled && logs==1);
 reset();marked_before=1u<<2;fwd(EFS_MSG_PACK_OBJECT_READ,8);assert(fresh==1 && !armed_gets && logs==1);
 reset();missed_before=marked_before=1u<<1;fwd(EFS_MSG_PACK_OBJECT_READ,8);assert(!fresh && armed_gets==1);
 reset();missed_before=1u<<2;assert(!fwd(HELD) && !fresh && armed_gets==1);
 /* a request that may not be sent twice: pooled, never armed */
 reset();assert(!fwd(EFS_MSG_INODE_HOLD,sizeof(struct efs_msg_inode_hold)) && pooled==1 && !armed_gets && !arms && releases==1);
 reset();assert(!fwd(EFS_MSG_INODE_SETATTR,sizeof(struct efs_msg_inode_setattr)+EFS_OPID_WIRE_LEN) && pooled==1 && !armed_gets && releases==1);
 /* K268: the wait this member's stop ended drops the connection, and the next member is not asked */
 reset();stop_cut=1;assert(fwd(HELD)==-1 && sends==1 && drops==1 && !releases && !armed);
 reset();assert(fwd(HELD)==-1 && fwd(EFS_MSG_INODE_SETATTR,sizeof(struct efs_msg_inode_setattr)+EFS_OPID_WIRE_LEN)==-1 && !sends && !pooled && !armed_gets);
 puts("K205 inode forward: reads, identified HOLD and flock only, cut dial or exchange dropped and reported PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-read-deadline-') as t:
    p=Path(t)
    for name,code in [('scope',scope),('rpc',rpc),('resend',resend),('route',route),('inode',inode)]:
        (p/(name+'.c')).write_text(code)
        subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p/(name+'.c')),'-o',str(p/name)],check=True)
        subprocess.run([str(p/name)],check=True,timeout=10)

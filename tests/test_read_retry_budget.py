from pathlib import Path
import os,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
a=s.index('static int host_remote_cmd_impl(');b=s.index('\nstatic int host_wait_applied(',a)
# K205: its mutation is not resendable; the re-sending path itself is in test_host_read_deadline.py.
def one(name):
    i=s.index('static int '+name+'(');return s[i:s.index('\n}',i)+2]
body=('static int host_request_proposed __attribute__((unused)); static int md_query_reads(uint8_t c) { (void)c; return 0; } /* K664 */\n'+one('host_remote_cmd_impl')+'\n'+'static int efs_meta_pin_stamped(const uint8_t *a, const uint8_t *b, uint32_t n) { (void)a; (void)b; (void)n; return 0; }\n'+one('host_prepare_resendable')+'\n'+csrc.report_resend_rule(s)+one('host_cmd_resendable')+'\n'
      'static int host_remote_cmd_resend(struct efs_raft_host *h,uint8_t g,const uint8_t *c,uint32_t n,'
      'struct efs_msg_raft_mkfs_reply *r,int rid){(void)h;(void)g;(void)c;(void)n;(void)r;(void)rid;assert(0);return 0;}\n'
      'static int host_status_forward(struct efs_raft_host *h,uint8_t g,const uint8_t *c,uint32_t n,'
      'struct efs_msg_raft_mkfs_reply *r,int rid){(void)h;(void)g;(void)c;(void)n;(void)r;(void)rid;assert(0);return 0;}\n'
      +one('host_remote_cmd'))
c=s.index('static int host_submit_read_only(');helper=s[c:s.index('\n}',c)+2]
code=r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "efs/txn.h"
#include <string.h>
#include <assert.h>
#include <time.h>
#include <stdio.h>
#define HOST_READ_TRIES 80
#define HOST_TICK_US 5000
#define HOST_SESS_GET 0
struct efs_raft_host {int raft_id;int gv;};
#define HOST_CUT_MARK 2
static struct { struct { int cut; } lw; } *host_submit_fwd; /* K205: not a re-sending forward */
static int host_submit_stopped; /* K268: this member is not stopping */
static void host_peers_get(const int *gv, uint32_t *missed, uint32_t *marked) { (void)gv; *missed = *marked = 0; }
static uint64_t now_ms=10000,deadline;
static unsigned calls,expired_calls;
static int no_peer,succeed,noted_rid;
static unsigned noted;
static void host_fwd_leader_note(uint8_t g,int rid){assert(g==2);noted++;noted_rid=rid;}
uint64_t efs_net_deadline_ms(void){return deadline;}
void efs_net_set_deadline_ms(uint64_t n){deadline=n;}
int efs_net_remaining_ms(int cap){return !deadline?cap:now_ms>=deadline?0:(deadline-now_ms<(uint64_t)cap?(int)(deadline-now_ms):cap);}
static void host_deadline_us(struct timespec *end,long us){uint64_t ms=now_ms+us/1000;end->tv_sec=ms/1000;end->tv_nsec=(ms%1000)*1000000;}
static int host_past_deadline(const struct timespec *end){return now_ms>=(uint64_t)end->tv_sec*1000+end->tv_nsec/1000000;}
static int host_local_leader(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return no_peer?-1:1;}
static int host_local_view(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 0;} /* no local replica: peer routing */
static int host_pick_probe(struct efs_raft_host *h,uint8_t g,int skip){(void)h;(void)g;return no_peer?-1:skip==1?2:1;}
static int host_rpc_submit(struct efs_raft_host *h,int rid,uint8_t g,const uint8_t *cmd,uint32_t n,struct efs_msg_raft_mkfs_reply *rep,int timeout){(void)h;(void)rid;(void)g;(void)cmd;(void)n;(void)rep;(void)timeout;calls++;if(!efs_net_remaining_ms(1))expired_calls++;if(succeed){rep->rc=EFS_OK;rep->leader_hint=-1;return EFS_OK;}return EFS_ERR_IO;}
static int controlled_sleep(unsigned us){now_ms+=us/1000;return 0;}
static int controlled_clock(clockid_t id,struct timespec *out){assert(id==CLOCK_MONOTONIC);out->tv_sec=now_ms/1000;out->tv_nsec=(now_ms%1000)*1000000;return 0;}
#define usleep controlled_sleep
#define clock_gettime controlled_clock
'''+helper+body+r'''
int main(void){struct efs_raft_host h={0};struct efs_msg_raft_mkfs_reply reply;
 deadline=10100;int rc=host_remote_cmd(&h,2,NULL,0,&reply,-1);
 printf("inherited100ms: elapsed=%llu expired_RPC_attempts=%u status=%d\n",(unsigned long long)(now_ms-10000),expired_calls,rc);
 assert(rc==EFS_ERR_BUSY&&now_ms==10100&&!expired_calls&&deadline==10100);
 now_ms=10000;deadline=10100;calls=expired_calls=0;no_peer=1;
 assert(host_remote_cmd(&h,2,NULL,0,&reply,-1)==EFS_ERR_BUSY&&now_ms==10100&&!calls&&deadline==10100);
 now_ms=10000;deadline=9000;no_peer=0;
 assert(host_remote_cmd(&h,2,NULL,0,&reply,-1)==EFS_ERR_BUSY&&now_ms==10000&&!calls&&deadline==9000);
 now_ms=10000;deadline=0;
 assert(host_remote_cmd(&h,2,NULL,0,&reply,-1)==EFS_ERR_BUSY&&now_ms==10400&&!deadline);
 now_ms=10000;deadline=10100;calls=expired_calls=0;uint8_t mutation=1;
 assert(host_remote_cmd(&h,2,&mutation,1,&reply,-1)==EFS_ERR_IO&&now_ms==10400&&expired_calls&&deadline==10100);
 assert(!noted);
 now_ms=10000;deadline=10100;calls=expired_calls=0;succeed=1;
 assert(host_remote_cmd(&h,2,NULL,0,&reply,-1)==EFS_OK&&now_ms==10000&&calls==1&&!expired_calls&&deadline==10100);
 assert(noted==1&&noted_rid==1);
 now_ms=10000;deadline=10100;calls=expired_calls=0;succeed=0;uint8_t query=EFS_MD_REQ_PUT_TICKET_STATUS_BATCH;
 assert(host_remote_cmd(&h,2,&query,1,&reply,-1)==EFS_ERR_BUSY && now_ms==10100 && !expired_calls && deadline==10100);
 puts("read retry loop: inherited/no-peer/already-expired budgets stop without expired RPC attempts; unscoped400ms and scope restoration PASS");}
'''
with tempfile.TemporaryDirectory(prefix='efs-read-retry-') as d:
 p=Path(d)/'test.c';p.write_text(code);exe=p.with_suffix('')
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(exe)],check=True)
 subprocess.run([str(exe)],check=True,timeout=10)

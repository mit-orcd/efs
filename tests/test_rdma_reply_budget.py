#!/usr/bin/env python3
"""Production RDMA reply wrapper respects TCP-shared budget and pool ownership."""
from pathlib import Path
import re,subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/common/protocol.c').read_text();a=s.index('static int conn_rdma_frame(');b=s.index('\n}',a)+2
code=r'''
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/wire.h"
#include <assert.h>
#include <limits.h>
static int remaining,wait_result,expire,waits,reposts,seen_timeout,bad_frame;
static uint8_t frame[6];
int efs_net_remaining_ms(int cap){return remaining<cap?remaining:cap;}
int efs_rdma_message_wait(struct efs_rdma_conn*c,int ms){(void)c;waits++;seen_timeout=ms;if(expire)remaining=0;return wait_result;}
void *efs_rdma_message_frame(struct efs_rdma_conn*c,uint32_t*n,void **p){(void)c;*p=frame+5;*n=bad_frame?4:6;return frame;}
void efs_rdma_message_release(struct efs_rdma_conn*c){(void)c;reposts++;}
static int open_send,quiesce_result;
int efs_rdma_send_open(const struct efs_rdma_conn*c){(void)c;return open_send;}
int efs_rdma_send_quiesce(struct efs_rdma_conn*c){(void)c;return quiesce_result;}
'''+s[a:b]+r'''
static void reset(void){remaining=10;wait_result=EFS_OK;expire=waits=reposts=bad_frame=open_send=quiesce_result=0;assert(!efs_wire_frame_header(7,1,frame));frame[5]=42;}
int main(void){struct efs_conn c={.recv_timeout_ms=100};uint8_t type=0;const uint8_t*p=NULL;uint32_t n=0;
 reset();assert(!conn_rdma_frame(&c,&type,&p,&n)&&waits==1&&seen_timeout==10&&!reposts&&type==7&&n==1&&*p==42);
 reset();remaining=0;assert(conn_rdma_frame(&c,&type,&p,&n)==EFS_ERR_BUSY&&!waits&&!reposts);
 reset();expire=1;assert(conn_rdma_frame(&c,&type,&p,&n)==EFS_ERR_BUSY&&reposts==1);
 reset();wait_result=EFS_ERR_AGAIN;assert(conn_rdma_frame(&c,&type,&p,&n)==EFS_ERR_NET&&!reposts);
 reset();wait_result=EFS_ERR_AGAIN;expire=1;assert(conn_rdma_frame(&c,&type,&p,&n)==EFS_ERR_BUSY&&!reposts);
 reset();bad_frame=1;assert(conn_rdma_frame(&c,&type,&p,&n)==EFS_ERR_PROTO&&reposts==1);
 reset();remaining=INT_MAX;c.recv_timeout_ms=0;assert(!conn_rdma_frame(&c,&type,&p,&n)&&seen_timeout==EFS_IO_TIMEOUT_MS);
 reset();open_send=1;assert(!conn_rdma_frame(&c,&type,&p,&n)&&!reposts); /* K594: the send ended, then the reply */
 reset();open_send=1;quiesce_result=-1;assert(conn_rdma_frame(&c,&type,&p,&n)==EFS_ERR_NET&&reposts==1);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-rdma-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'src/wire/wire.c'),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('RDMA wrapper: shared deadline, late-frame repost, strict no-fallback and malformed ownership PASS')

a2=s.index('void efs_conn_expect_reply(');b2=s.index('\nint efs_conn_recv_u8_reply(',a2)
rdma=(root/'src/common/rdma.c').read_text()
frame=rdma[rdma.index('void *efs_rdma_message_frame('):rdma.index('void *efs_rdma_message_take(')]
into=r'''
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/rdma_message.h"
#include "efs/wire.h"
#include <assert.h>
#include <limits.h>
#include <string.h>
#include <arpa/inet.h>
#include <stdlib.h>
struct efs_rdma_conn {struct efs_rmsg_rx messages;};
static int remaining,deliver;
static unsigned char wirebuf[32+6+32+64];
static size_t frame_of(uint64_t id,uint32_t body){
 uint32_t total=6+32+body;unsigned char *m=wirebuf+32;
 struct efs_rmsg_header h={EFS_RMSG_DATA,EFS_RMSG_FINAL,id,total,0,total,0};
 assert(!efs_rmsg_encode(wirebuf,&h)&&!efs_wire_frame_header(7,total-5,m));
 m[5]=0;memset(m+6,0x11,32);memset(m+38,0x22,body);return 32+total;
}
int efs_net_remaining_ms(int cap){return remaining<cap?remaining:cap;}
int efs_rdma_message_wait(struct efs_rdma_conn*c,int ms){(void)ms;
 if(deliver)assert(efs_rmsg_rx_feed(&c->messages,wirebuf,frame_of(1,64))==1);
 return efs_rmsg_rx_peek(&c->messages)?EFS_OK:EFS_ERR_NET;}
int efs_rdma_send_open(const struct efs_rdma_conn*c){(void)c;return 0;}
int efs_rdma_send_quiesce(struct efs_rdma_conn*c){(void)c;return 0;}
'''+frame+r'''
static int fail_take;
void *efs_rdma_message_take(struct efs_rdma_conn*c){return fail_take?NULL:efs_rmsg_rx_take(&c->messages);}
void efs_conn_note_ok(struct efs_conn*c){(void)c;}
int efs_recv_all(int fd,void*p,size_t n){(void)fd;(void)p;(void)n;assert(0);return -1;}
int efs_recv_msg_into(int fd,uint8_t*t,uint8_t*s,void*h,uint32_t hl,void*b,uint32_t bl){(void)fd;(void)t;(void)s;(void)h;(void)hl;(void)b;(void)bl;assert(0);return 0;}
'''+s[a:b]+'\n'+s[a2:b2]+r'''
static struct efs_rmsg_budget budget={4096,0};
static struct efs_rdma_conn rc;
static struct efs_conn c;
static uint8_t body[64],other[64],hdr[32],type,status;
static void reset(void){
 if(rc.messages.global)efs_rmsg_rx_destroy(&rc.messages);
 assert(!efs_rmsg_rx_init(&rc.messages,&budget,4096,256,256,2));
 c.rc=&rc;c.recv_timeout_ms=100;remaining=10;deliver=0;
 memset(body,0xee,sizeof(body));memset(hdr,0,sizeof(hdr));
}
static void late_reply_leaves_body(void){
 assert(efs_rmsg_rx_feed(&rc.messages,wirebuf,frame_of(1,64))==1);
 for(int i=0;i<64;i++)assert(body[i]==0xee);
}
static int recv_into(uint8_t*dst){return efs_conn_recv_msg_into(&c,&type,&status,hdr,32,dst,64);}
/* A failed handoff still consumes exactly one complete frame. */
static void segment_ownership(void){
 reset();
 uint8_t header[EFS_SEGMENT_GET_REPLY],*owned=body;
 uint32_t total=5+sizeof(header)+sizeof(body),n=0,bytes=htonl(sizeof(body));
 for(unsigned id=1;id<=2;id++){
  struct efs_rmsg_header h={EFS_RMSG_DATA,EFS_RMSG_FINAL,id,total,0,total,0};
  uint8_t *m=wirebuf+EFS_RMSG_ENVELOPE;
  assert(!efs_rmsg_encode(wirebuf,&h));
  assert(!efs_wire_frame_header(EFS_MSG_GET_SEGMENT_REPLY,total-5,m));
  memset(m+5,0,sizeof(header));memcpy(m+5+4,&bytes,sizeof(bytes));
  memset(m+5+sizeof(header),id,sizeof(body));
  assert(efs_rmsg_rx_feed(&rc.messages,wirebuf,EFS_RMSG_ENVELOPE+total)==1);
 }
 fail_take=1;
 assert(efs_conn_recv_segment_reply(&c,header,body,sizeof(body),&owned)==EFS_ERR_NOMEM);
 assert(!owned && rc.messages.count==1 && budget.used==total);
 assert(efs_rdma_message_frame(&rc,&n,NULL) && n==total);
 fail_take=0;
 assert(!efs_conn_recv_segment_reply(&c,header,body,sizeof(body),&owned));
 assert(owned && owned[sizeof(header)]==2 && !rc.messages.count && !budget.used);
 free(owned);
}
int main(void){
 segment_ownership();
 /* received inside the call, and received by an earlier readiness poll */
 for(int early=0;early<2;early++){
  reset();
  if(early){efs_conn_expect_reply(&c,32,body,64);assert(efs_rmsg_rx_feed(&rc.messages,wirebuf,frame_of(1,64))==1);}
  else deliver=1;
  assert(!recv_into(body)&&type==7&&!status&&hdr[31]==0x11&&body[0]==0x22&&body[63]==0x22&&!budget.used);
 }
 /* a direct reply for another destination is never reported as success */
 reset();efs_conn_expect_reply(&c,32,body,64);assert(efs_rmsg_rx_feed(&rc.messages,wirebuf,frame_of(1,64))==1);
 assert(recv_into(other)==EFS_ERR_PROTO);
 /* every return forgets the destination */
 reset();efs_conn_expect_reply(&c,32,body,64);remaining=0;assert(recv_into(body)==EFS_ERR_BUSY);late_reply_leaves_body();
 reset();efs_conn_expect_reply(&c,32,body,64);assert(recv_into(body)==EFS_ERR_NET);late_reply_leaves_body();
 efs_rmsg_rx_destroy(&rc.messages);assert(!budget.used);
 return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-rdma-into-') as d:
 p=Path(d)/'t.c';p.write_text(into)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'src/wire/wire.c'),str(root/'src/common/rdma_message.c'),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('RDMA segment ownership: failed handoff releases one reply, next reply remains usable PASS')
print('RDMA direct receive: early and in-call placement, wrong destination refused, no destination left after a return PASS')

# Exercise the production send-slot selector without requiring a local HCA.
assert re.search(r'^#define EFS_RDMA_NSEND +EFS_WRITE_PIPELINE$',rdma,re.M)
nsend=int(re.search(r'^#define EFS_WRITE_PIPELINE (\d+)',(root/'include/efs/common.h').read_text(),re.M).group(1))
a=rdma.index('static int send_buf_prepare(');b=rdma.index('\n/* Describe a send failure.',a)
slot_code=r'''
#include <assert.h>
#include <stdint.h>
#include <sched.h>
#include <stddef.h>
#include <sys/mman.h>
#define EFS_RDMA_SMALL_SEND 512u
#define EFS_RDMA_NSEND @NSEND@
#define EFS_RDMA_SEND_WAIT_US 5000000
#define IBV_ACCESS_LOCAL_WRITE 1
struct ibv_mr {unsigned lkey;};
struct efs_rdma_dev {void *pd;};
struct efs_rdma_conn {
 struct efs_rdma_dev *dev;unsigned bufsz,large_slots;uint8_t **send_bufs;
 struct ibv_mr *send_mrs[EFS_RDMA_NSEND];int send_busy[EFS_RDMA_NSEND],send_rr,reserved,broken;
};
static struct ibv_mr regions[EFS_RDMA_NSEND];
static int registrations,fail_registration,reap_error,complete_on_reap;
static struct ibv_mr *ibv_reg_mr(void *pd,void *base,unsigned size,int access) {
 assert(pd && base && size==86016 && access==1);
 if(fail_registration)return 0;
 assert(registrations<EFS_RDMA_NSEND);return &regions[registrations++];
}
static int reap_sends(struct efs_rdma_conn *rc) {
 if(reap_error)return -1;
 if(complete_on_reap)rc->send_busy[0]=0;
 return 0;
}
'''+rdma[a:b]+r'''
int main(void) {
 struct efs_rdma_dev dev={.pd=&dev};uint8_t *buffers[EFS_RDMA_NSEND];uint8_t bytes[EFS_RDMA_NSEND];
 for(int i=0;i<EFS_RDMA_NSEND;i++)buffers[i]=&bytes[i];
 struct efs_rdma_conn rc={.dev=&dev,.bufsz=86016,.send_bufs=buffers,.reserved=-1};
 for(int i=0;i<1000;i++)assert(send_buf_pick(&rc,512)>=0);
 assert(!registrations && !rc.large_slots);
 assert(send_buf_pick(&rc,86017)==-1);
 rc.send_rr=0;
 assert(send_buf_pick(&rc,513)==0 && rc.large_slots==1);
 for(int i=0;i<1000;i++)assert(send_buf_pick(&rc,86016)==0);
 assert(registrations==1);

 for(int i=0;i<EFS_RDMA_NSEND-1;i++) {
  int idx=send_buf_pick(&rc,86016);assert(idx>=0 && !rc.send_busy[idx]);rc.send_busy[idx]=1;
 }
 assert(registrations==EFS_RDMA_NSEND-1);
 assert(send_buf_pick(&rc,86016)==-2 && !rc.broken);
 rc.broken=0;rc.send_rr=0;complete_on_reap=1;
 assert(send_buf_pick(&rc,86016)==0 && registrations==EFS_RDMA_NSEND-1);
 reap_error=1;assert(send_buf_pick(&rc,86016)==-1);
 reap_error=complete_on_reap=0;
 struct efs_rdma_conn cold={.dev=&dev,.bufsz=86016,.send_bufs=buffers,.reserved=-1};
 uint8_t *saved=buffers[0];
 fail_registration=1;assert(send_buf_pick(&cold,86016)==-1 && !cold.send_mrs[0] && !cold.send_busy[0]);
 assert(buffers[0]==saved && !cold.large_slots);
 for(int i=0;i<EFS_RDMA_NSEND-1;i++) assert(!munmap(buffers[i],rc.bufsz));
 assert(registrations==EFS_RDMA_NSEND-1);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-rdma-slots-') as d:
 p=Path(d)/'t.c';p.write_text(slot_code.replace('@NSEND@',str(nsend)))
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print(f'RDMA slots: serial reuse, reserved ownership, {nsend-1} DATA slots/control reserve, nonblocking saturation and registration refusal PASS')

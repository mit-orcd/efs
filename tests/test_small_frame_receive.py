#!/usr/bin/env python3
"""Framed TCP receiver and the RDMA view-to-owned-buffer handoff."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1]
s=(root/'src/common/protocol.c').read_text()
a=s.index('int efs_recv_msg(');fn=s[s.index('static int recv_inode_body('):s.index('\n}',a)+2]
rdma=(root/'src/common/rdma.c').read_text()
view=rdma[rdma.index('void *efs_rdma_message_frame('):rdma.index('void efs_rdma_message_place(')]
segment=s[s.index('static int recv_drain(int fd, uint32_t n)\n{'):s.index('int efs_conn_recv_u8_reply(')]
code=r'''
#include "efs/compact_inode.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/rdma_message.h"
#include <arpa/inet.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <sys/socket.h>
#include <unistd.h>
#include <pthread.h>
static unsigned receives;
int efs_recv_all(int fd,void *p,size_t n) {
 receives++;size_t used=0;while(used<n){ssize_t got=recv(fd,(char*)p+used,n-used,0);if(got<=0)return -1;used+=(size_t)got;}return 0;
}
static int efs_wire_frame_check_nlen(uint32_t n) {return n&&n<=65536?EFS_OK:EFS_ERR_PROTO;}
'''+fn+r'''
struct sender {int fd;uint32_t n;};
static void *drip(void *arg) {struct sender *s=arg;uint32_t be=htonl(s->n);assert(write(s->fd,&be,4)==4);for(uint32_t i=0;i<s->n;i++){uint8_t c=i?i%251:42;assert(write(s->fd,&c,1)==1);usleep(10);}return NULL;}
static void check(uint32_t n,int discard,int fragmented) {
 int fd[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,fd));pthread_t t;struct sender sender={fd[1],n};
 if(fragmented)assert(!pthread_create(&t,NULL,drip,&sender));
 else {uint8_t *raw=malloc(n+4);uint32_t be=htonl(n);memcpy(raw,&be,4);for(uint32_t i=0;i<n;i++)raw[4+i]=i?i%251:42;assert(write(fd[1],raw,n+4)==n+4);free(raw);}
 uint8_t type=0;uint32_t len=0;void *p=(void*)1;receives=0;
 assert(efs_recv_msg(fd[0],&type,discard?NULL:&p,&len)==EFS_OK);assert(type==42&&len==n-1);
 assert(receives==(n<=2048?2:3));
 if(!discard){if(n==1)assert(p==NULL);else {for(uint32_t i=1;i<n;i++)assert(((uint8_t*)p)[i-1]==i%251);free(p);}}
 if(fragmented){assert(!pthread_join(t,NULL));}close(fd[0]);close(fd[1]);
}
static void send_frame(int fd,uint8_t type,const void *body,uint32_t n) {
 uint32_t be=htonl(n+1);
 assert(write(fd,&be,4)==4 && write(fd,&type,1)==1);
 if(n)assert(write(fd,body,n)==n);
}
static void inode_frames(void) {
 int fd[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,fd));
 uint8_t raw[EFS_INODE_WIRE_MAX+1];memset(raw,0x42,sizeof(raw));
 uint8_t t=99;uint32_t len=37;void *p=(void*)1;
 send_frame(fd[1],EFS_MSG_INODE_LOOKUP,raw,sizeof(raw));
 send_frame(fd[1],EFS_MSG_HEARTBEAT_ACK,NULL,0);
 assert(efs_recv_msg(fd[0],&t,&p,&len)==EFS_ERR_PROTO && !t && !p && !len);
 assert(!efs_recv_msg(fd[0],&t,&p,&len) && t==EFS_MSG_HEARTBEAT_ACK && !p && !len);

 struct {struct efs_msg_inode_create req; uint8_t opid[EFS_OPID_WIRE_LEN];} create;
 memset(&create,0,sizeof(create));create.req.flags=EFS_CREATE_F_SYMLINK;
 strcpy(create.req.name,"link");create.req.target_len=sizeof(create.req.target);
 memset(create.req.target,'x',sizeof(create.req.target));create.opid[0]=5;
 uint32_t n=0;
 assert(!efs_inode_pack(EFS_MSG_INODE_CREATE,&create,EFS_INODE_WIRE_MAX,raw,&n) && n>2048);
 send_frame(fd[1],EFS_MSG_INODE_CREATE,raw,n);
 assert(!efs_recv_msg(fd[0],&t,&p,&len) && t==EFS_MSG_INODE_CREATE && len==EFS_INODE_WIRE_MAX);
 assert(p && !memcmp(p,&create,len));free(p);
 send_frame(fd[1],EFS_MSG_INODE_CREATE,raw,n);
 assert(!efs_recv_msg(fd[0],&t,NULL,&len) && len==EFS_INODE_WIRE_MAX);

 /* An incomplete drain is a transport failure. There is no next frame. */
 uint32_t be=htonl(sizeof(raw)+1);t=EFS_MSG_INODE_CREATE;p=(void*)1;
 assert(write(fd[1],&be,4)==4 && write(fd[1],&t,1)==1 && write(fd[1],raw,17)==17);
 close(fd[1]);
 assert(efs_recv_msg(fd[0],&t,&p,&len)==EFS_ERR_NET && !t && !p && !len);
 close(fd[0]);
}
struct efs_rdma_conn {struct efs_rmsg_rx messages;};
'''+view+r'''
void efs_conn_note_ok(struct efs_conn *c) {(void)c;}
void *efs_rdma_message_take(struct efs_rdma_conn *rc) {return efs_rmsg_rx_take(&rc->messages);}
static int conn_rdma_frame(struct efs_conn *c,uint8_t *type,const uint8_t **p,uint32_t *len) {
 void *payload=NULL;uint8_t *frame=efs_rdma_message_frame(c->rc,len,&payload);
 assert(frame && *len>=5);*type=frame[4];*p=payload;*len-=5;return EFS_OK;
}
'''+segment+r'''
static void *no_memory(size_t n) {(void)n;return NULL;}
static void segment_view(void) {
 struct efs_rdma_conn rc={0};struct efs_conn c={.rc=&rc};
 uint8_t header[5]={0,0,0,1+EFS_SEGMENT_GET_REPLY+1,EFS_MSG_GET_SEGMENT_REPLY};
 uint8_t body[EFS_SEGMENT_GET_REPLY+1]={[7]=1},hdr[EFS_SEGMENT_GET_REPLY],byte,*owned=(void*)1;
 struct efs_rmsg_rx *rx=&rc.messages;rx->count=rx->capacity=1;rx->alloc=no_memory;
 rx->queue[0]=(struct efs_rmsg_view){.frame=header,.payload=body,.len=5+sizeof(body)};
 assert(efs_rdma_message_frame(&rc,NULL,NULL)==header);
 assert(efs_conn_recv_segment_reply(&c,hdr,&byte,1,&owned)==EFS_ERR_NOMEM);
 assert(!owned && !rx->count);
}
int main(void) {
 inode_frames();segment_view();
 for(uint32_t n=1;n<=2049;n+=(n<10?1:101))check(n,0,0);
 check(2048,0,0);check(2049,0,0);check(2048,1,0);check(2049,1,0);check(127,0,1);
 int fd[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,fd));uint32_t be=htonl(0);assert(write(fd[1],&be,4)==4);uint8_t type;void *p;uint32_t len;
 assert(efs_recv_msg(fd[0],&type,&p,&len)==EFS_ERR_PROTO); /* header-only invalid frame refuses without waiting for a type */
 be=htonl(12);assert(write(fd[1],&be,4)==4);assert(write(fd[1],"x",1)==1);close(fd[1]);assert(efs_recv_msg(fd[0],&type,&p,&len)==EFS_ERR_NET);close(fd[0]);return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-small-frame-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'src/common/rdma_message.c'),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('framed receive: control/bulk, compact inode drain, truncated input and RDMA view ownership PASS')

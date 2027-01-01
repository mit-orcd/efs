#!/usr/bin/env python3
"""Production TCP PUT frame watcher with real fragmented socket delivery."""
from pathlib import Path
import os, shlex, subprocess, tempfile
root=Path(__file__).resolve().parents[1]
s=(root/'src/common/protocol.c').read_text()
def function(name):
    a=s.index('int '+name+'(')
    return s[a:s.index('\n}',a)+2]
code=r'''
#include "efs/protocol.h"
#include "efs/put_upload.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
static unsigned noted,quick,spin,released;
static uint8_t rdma_payload[EFS_PUT_REPLY_LEN];static uint32_t rdma_len=EFS_PUT_REPLY_LEN;
void efs_conn_note_ok(struct efs_conn *c){(void)c;noted++;}
int efs_conn_reply_watch_quick(struct efs_conn *c){assert(c->rc);quick++;return EFS_CONN_REPLY_READY;}
int efs_conn_reply_watch_us(struct efs_conn *c,int b){assert(c->rc && b==24);spin++;return EFS_CONN_REPLY_READY;}
int efs_recv_put_reply(int fd,uint8_t *t,uint8_t *s,uint8_t *p,uint64_t *epoch,uint64_t *ack,struct efs_put_full *f){(void)f;(void)ack;(void)epoch;(void)fd;(void)t;(void)s;(void)p;assert(0);return -1;}
static int conn_rdma_frame(struct efs_conn *c,uint8_t *t,const uint8_t **p,uint32_t *n){(void)c;*t=EFS_MSG_PUT_CHUNK_REPLY;*p=rdma_payload;*n=rdma_len;return 0;}
void efs_rdma_message_release(struct efs_rdma_conn *c){(void)c;released++;}
static unsigned recv_calls;
static ssize_t counted_recv(int fd,void *dst,size_t n,int flags){
 assert(flags==MSG_DONTWAIT);
 recv_calls++;
 return recv(fd,dst,n,flags);
}
#define recv counted_recv
'''+function('efs_conn_recv_put_reply')+function('efs_conn_put_reply_watch')+r'''
#undef recv
/* K596: a complete reply costs one receive. A partial header must also
 * leave the next frame untouched when both tails arrive in one write. */
static void queued_replies(unsigned split){
 int fd[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,fd));
 struct efs_conn c={.fd=fd[0]};
 uint8_t pair[2][5+EFS_PUT_REPLY_LEN]={0};
 uint32_t be=htonl(1+EFS_PUT_REPLY_LEN);
 for(unsigned i=0;i<2;i++){
  memcpy(pair[i],&be,4);
  pair[i][4]=EFS_MSG_PUT_CHUNK_REPLY;
  pair[i][5]=EFS_PUT_CHUNK_OK;
  pair[i][6]=(uint8_t)(i+1);
 }
 if(split){
  assert(write(fd[1],pair,split)==(ssize_t)split);
  assert(efs_conn_put_reply_watch(&c,0)==fd[0] && c.put_reply_used==split);
 }
 size_t rest=sizeof(pair)-split;
 assert(write(fd[1],(const uint8_t *)pair+split,rest)==(ssize_t)rest);
 for(unsigned i=0;i<2;i++){
  unsigned before=recv_calls;
  assert(efs_conn_put_reply_watch(&c,0)==EFS_CONN_REPLY_READY);
  assert(efs_conn_put_reply_watch(&c,0)==EFS_CONN_REPLY_READY);
  assert(recv_calls==before+1);
  uint8_t path=0;
  assert(!efs_conn_recv_put_reply(&c,NULL,NULL,&path,NULL,NULL,NULL));
  assert(path==i+1 && !c.put_reply_used);
 }
 /* A complete buffer with a bad length is still a protocol error. */
 be=htonl(2);memcpy(pair[0],&be,4);
 assert(write(fd[1],pair[0],sizeof(pair[0]))==(ssize_t)sizeof(pair[0]));
 assert(efs_conn_put_reply_watch(&c,0)==-1);
 close(fd[0]);close(fd[1]);
}
int main(void){
 queued_replies(0);
 queued_replies(3);
 queued_replies(9);
 assert(noted==6);noted=0;
 int fd[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,fd));struct efs_conn c={.fd=fd[0]};
 for(unsigned size=1+EFS_PUT_REPLY_LEN;size<=1+EFS_PUT_REPLY_LEN;size++){
  uint8_t frame[4+1+EFS_PUT_REPLY_LEN]={0};uint32_t be=htonl(size);memcpy(frame,&be,4);frame[4]=EFS_MSG_PUT_CHUNK_REPLY;frame[5]=EFS_PUT_CHUNK_OK;frame[6]=7;efs_put_epoch_write(frame+7,0x0123456789abcdefULL);efs_put_epoch_write(frame+15,0x0700000000010002ULL);
  assert(efs_conn_put_reply_watch(&c,0)==fd[0]);
  for(unsigned i=0;i<4+size;i++){
   assert(write(fd[1],frame+i,1)==1);
   int w=efs_conn_put_reply_watch(&c,0);
   assert(w==(i+1==4+size?EFS_CONN_REPLY_READY:fd[0]));
  }
  assert(efs_conn_put_reply_watch(&c,0)==EFS_CONN_REPLY_READY);
  uint8_t type=0,status=1,path=0;uint64_t epoch=0,ack=0;struct efs_put_full full={9,9};
  assert(!efs_conn_recv_put_reply(&c,&type,&status,&path,&epoch,&ack,&full));
  assert(type==EFS_MSG_PUT_CHUNK_REPLY&&status==EFS_PUT_CHUNK_OK&&path==7&&epoch==0x0123456789abcdefULL&&ack==0x0700000000010002ULL&&!c.put_reply_used);
 }
 assert(noted==1);
 for(unsigned len=0;len<=1+EFS_PUT_REPLY_LEN+1;len++){
  if(len==1+EFS_PUT_REPLY_LEN)continue;
  uint32_t be=htonl(len);assert(write(fd[1],&be,4)==4);
  assert(efs_conn_put_reply_watch(&c,0)==-1);c.put_reply_used=0;
 }
 uint32_t bad=htonl(UINT32_MAX);assert(write(fd[1],&bad,4)==4);
 assert(efs_conn_put_reply_watch(&c,0)==-1);c.put_reply_used=0;
 uint8_t partial=0;assert(write(fd[1],&partial,1)==1);
 assert(efs_conn_put_reply_watch(&c,0)==fd[0] && c.put_reply_used==1);
 close(fd[1]);assert(efs_conn_put_reply_watch(&c,0)==-1);close(fd[0]);
 c.rc=(void *)1;c.recv_chan=EFS_CONN_RDMA;c.put_reply_used=0;
 assert(efs_conn_put_reply_watch(&c,0)==EFS_CONN_REPLY_READY && quick==1 && !spin);
 assert(efs_conn_put_reply_watch(&c,24)==EFS_CONN_REPLY_READY && quick==1 && spin==1 && !c.put_reply_used);
 uint8_t type=0,status=1,path=0;uint64_t epoch=0,ack=0;struct efs_put_full full={9,9};
 rdma_payload[0]=EFS_PUT_CHUNK_OK;rdma_payload[1]=3;efs_put_epoch_write(rdma_payload+2,99);efs_put_epoch_write(rdma_payload+10,0x0300000000010005ULL);
 assert(!efs_conn_recv_put_reply(&c,&type,&status,&path,&epoch,&ack,&full));
 assert(epoch==99 && ack==0x0300000000010005ULL && path==3 && status==EFS_PUT_CHUNK_OK && released==1);
 assert(!full.wait && !full.reclaimed);
 rdma_len=2;assert(efs_conn_recv_put_reply(&c,&type,&status,&path,&epoch,&ack,&full)==EFS_ERR_PROTO && released==2);
 /* K176: the former 18-byte reply, and one longer than 27, are refused. */
 rdma_len=18;assert(efs_conn_recv_put_reply(&c,&type,&status,&path,&epoch,&ack,&full)==EFS_ERR_PROTO && released==3);
 rdma_len=EFS_PUT_REPLY_LEN+1;assert(efs_conn_recv_put_reply(&c,&type,&status,&path,&epoch,&ack,&full)==EFS_ERR_PROTO && released==4);
 rdma_len=EFS_PUT_REPLY_LEN;
 /* The full-refusal fields: a QUOTA reply carries them (either transport);
  * wait above 1, or either field in any other reply, is refused. */
 static const struct { uint8_t status,wait; uint64_t reclaimed; int ok; } cases[]={
  {EFS_PUT_CHUNK_QUOTA_EXCEEDED,1,(1ull<<62)+7,1},{EFS_PUT_CHUNK_QUOTA_EXCEEDED,0,1ull<<62,1},
  {EFS_PUT_CHUNK_QUOTA_EXCEEDED,2,1,0},{EFS_PUT_CHUNK_QUOTA_EXCEEDED,255,1,0},
  {EFS_PUT_CHUNK_OK,1,0,0},{EFS_PUT_CHUNK_OK,0,5,0},{EFS_PUT_CHUNK_BUSY,1,0,0},{EFS_PUT_CHUNK_BUSY,0,0,1},
  {EFS_PUT_CHUNK_ERROR,0,1,0},{EFS_PUT_CHUNK_STALE,1,1,0}};
 unsigned released0=released,i0;
 for(i0=0;i0<sizeof(cases)/sizeof(cases[0]);i0++){
  rdma_payload[0]=cases[i0].status;rdma_payload[18]=cases[i0].wait;efs_put_epoch_write(rdma_payload+19,cases[i0].reclaimed);
  int want=cases[i0].ok?EFS_OK:EFS_ERR_PROTO;
  full=(struct efs_put_full){9,9};
  assert(efs_conn_recv_put_reply(&c,&type,&status,&path,&epoch,&ack,&full)==want);
  if(want==EFS_OK)assert(full.wait==cases[i0].wait&&full.reclaimed==cases[i0].reclaimed);
  /* the same payload buffered from TCP */
  struct efs_conn t={.fd=-1};uint32_t nbe=htonl(1+EFS_PUT_REPLY_LEN);
  memcpy(t.put_reply,&nbe,4);t.put_reply[4]=EFS_MSG_PUT_CHUNK_REPLY;memcpy(t.put_reply+5,rdma_payload,EFS_PUT_REPLY_LEN);t.put_reply_used=5+EFS_PUT_REPLY_LEN;
  full=(struct efs_put_full){9,9};
  assert(efs_conn_recv_put_reply(&t,&type,&status,&path,&epoch,&ack,&full)==want);
  if(want==EFS_OK)assert(full.wait==cases[i0].wait&&full.reclaimed==cases[i0].reclaimed);
  /* and what the server's encoder makes is accepted */
  uint8_t wire[EFS_PUT_REPLY_LEN];struct efs_put_full in={1,(1ull<<62)+3};
  efs_put_reply_encode(i0%2?EFS_ERR_QUOTA:EFS_ERR_BUSY,0xff,5,0,&in,wire);
  assert(!efs_put_reply_full(wire,&full)&&full.wait==(i0%2)&&full.reclaimed==(i0%2?in.reclaimed:0));
 }
 assert(released==released0+i0);
 puts("PUT TCP frames: one recv per queued reply (K596), bytewise header/body, mandatory verifier, legacy rejection, full-refusal fields (K176), reuse, malformed length, partial EOF and RDMA delegation PASS");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-put-frame-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)

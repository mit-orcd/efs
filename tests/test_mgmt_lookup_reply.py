#!/usr/bin/env python3
"""efs-mgmt raft-lookup and the victim lookup read the server's real LOOKUP
reply (the lookup frame with its parent proof) and refuse any mismatch."""
from pathlib import Path
import os,shlex,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
s=(Path(sys.argv[1]) if len(sys.argv)>1 else root/'src/mgmt/efs_mgmt.c').read_text()
a=s.find('static const struct efs_msg_inode_reply *mgmt_lookup_reply(')
if a<0:a=s.index('static int cmd_raft_lookup(')
b=s.index('static int cmd_raft_create(')
v0=s.index('static int mgmt_victim(');v1=s.index('static int cmd_raft_unlink(')
code=r'''
#include "efs/common.h"
#include "efs/network.h"
#include "efs/protocol.h"
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static int fake_close(int fd){(void)fd;return 0;}
#define close fake_close
int efs_set_recv_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
int efs_set_send_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
int efs_connect_declared(const char*h,uint16_t p){(void)h;(void)p;return 73;}
static int parse_host_port(const char*a,char*h,size_t n,uint16_t*p){(void)a;snprintf(h,n,"peer");*p=1234;return 0;}
static struct efs_msg_inode_lookup_reply scripted;static uint32_t scripted_len;static uint8_t scripted_type;
static int send_recv(int fd,uint8_t type,const void*body,uint32_t n,uint8_t*rt,void**rp,uint32_t*rn){
 (void)fd;assert(type==EFS_MSG_INODE_LOOKUP&&n==sizeof(struct efs_msg_inode_lookup));(void)body;
 void*r=calloc(1,sizeof(scripted)+8);memcpy(r,&scripted,sizeof(scripted));*rp=r;*rt=scripted_type;*rn=scripted_len;return 0;}
'''+s[a:b]+s[v0:v1]+r'''
static void good(void){memset(&scripted,0,sizeof(scripted));scripted_type=EFS_MSG_INODE_LOOKUP_REPLY;scripted_len=sizeof(scripted);
 scripted.rpc.status=EFS_INODE_RPC_OK;scripted.rpc.inode.ino=9;scripted.rpc.inode.parent=5;strcpy(scripted.rpc.inode.name,"f");
 scripted.parent_state=EFS_LOOKUP_PARENT_PRESENT;scripted.parent.ino=5;}
int main(void){char*a[]={"peer:1234","5","f"};
 good();assert(cmd_raft_lookup(3,a)==0);
 good();scripted_len=sizeof(struct efs_msg_inode_reply);assert(cmd_raft_lookup(3,a)==1);
 good();scripted.parent.ino=6;assert(cmd_raft_lookup(3,a)==1);
 good();scripted.parent_state=EFS_LOOKUP_PARENT_NONE;assert(cmd_raft_lookup(3,a)==1);
 good();scripted.rpc.inode.parent=6;assert(cmd_raft_lookup(3,a)==1);
 good();strcpy(scripted.rpc.inode.name,"g");assert(cmd_raft_lookup(3,a)==1);
 good();scripted.parent_state=EFS_LOOKUP_PARENT_ABSENT;assert(cmd_raft_lookup(3,a)==1);
 good();scripted.parent_state=EFS_LOOKUP_PARENT_ABSENT;scripted.rpc.status=EFS_INODE_RPC_NOT_FOUND;assert(cmd_raft_lookup(3,a)==0);
 good();scripted.parent_state=EFS_LOOKUP_PARENT_NONE;scripted.rpc.status=EFS_INODE_RPC_BUSY;assert(cmd_raft_lookup(3,a)==0);
 {struct efs_victim v;
  good();assert(mgmt_victim("peer",1234,5,"f",&v)==0&&v.ino==9);
  good();scripted_len=sizeof(struct efs_msg_inode_reply);assert(mgmt_victim("peer",1234,5,"f",&v)==1);
  good();scripted.parent.ino=6;assert(mgmt_victim("peer",1234,5,"f",&v)==1);
  good();scripted.parent_state=EFS_LOOKUP_PARENT_ABSENT;scripted.rpc.status=EFS_INODE_RPC_NOT_FOUND;assert(mgmt_victim("peer",1234,5,"f",&v)==0&&!v.ino);
  good();scripted.parent_state=EFS_LOOKUP_PARENT_NONE;assert(mgmt_victim("peer",1234,5,"f",&v)==1);}
 puts("mgmt lookup reply: lookup frame accepted, parent-proof mismatches refused PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-mgmt-lookup-') as d:
 p=Path(d)/'t.c';p.write_text(code);exe=p.with_suffix('')
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(exe)],check=True)
 subprocess.run([str(exe)],check=True)

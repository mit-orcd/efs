#!/usr/bin/env python3
"""Exercise actual whole-ticket routing before any admission/proposal work."""
from pathlib import Path
import subprocess,tempfile,os
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
a=s.index('        /* Route the whole exact-ticket operation')
b=s.index('        if(!host_hosts(h,group))',a)
body=s[a:b]
if os.environ.get("EFS_TEST_STATUS_ONLY_ROUTE"):
    body=body.replace("        {", "        if(cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS) {", 1)
# All three operations reach the same route, following exact decode/group validation.
prefix=s[s.rindex('    if(clen && (cmd[0]==EFS_MD_CMD_PUT_TICKET_ADMIT ||',0,a):a]
assert all(x in prefix for x in ('EFS_MD_CMD_PUT_TICKET_ADMIT','EFS_MD_REQ_PUT_TICKET_STATUS','EFS_MD_CMD_PUT_TICKET_SETTLE','group!=efs_raft_shard_group(shard)'))
code=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "efs/meta_cmd.h"
#define EFS_OK 0
#define EFS_ERR_NOT_PRIMARY -15
#define EFS_RAFT_LEADER 2
struct host_view {int has,role,leader;};
struct efs_raft_host {int gv,raft_id;};
struct reply {int rc,leader_hint;uint64_t index,salt,term;};
static struct host_view view;
#define efs_telemetry_log(...) ((void)0)
static int hosted,retired,host_submit_stopped,host_serving_forward,calls,admissions,remote_rc,seen_hint;
static void host_view_get(int*v,uint8_t g,struct host_view*out){(void)v;assert(g==2);*out=view;}
static int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return hosted;}
static int host_group_retired(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return retired;}
static int host_remote_cmd(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,struct reply*out,int hint){
 (void)h;assert(g==2&&n==3&&c[1]==7&&c[2]==9);calls++;seen_hint=hint;
 *out=(struct reply){.rc=remote_rc,.leader_hint=2,.index=123,.salt=4,.term=8};return remote_rc;
}
static void run(uint8_t tag,struct reply*out){
 struct efs_raft_host host={.raft_id=0},*h=&host;uint8_t group=2,cmd[]={tag,7,9};uint32_t clen=sizeof(cmd);int hint=-1,rc;
'''+body+r'''
 admissions++;
}
static void reset(void){hosted=1;retired=host_serving_forward=calls=admissions=remote_rc=0;seen_hint=-99;view=(struct host_view){1,1,1};}
int main(void){const uint8_t tags[]={EFS_MD_CMD_PUT_TICKET_ADMIT,EFS_MD_REQ_PUT_TICKET_STATUS,EFS_MD_CMD_PUT_TICKET_SETTLE};
 for(unsigned i=0;i<sizeof(tags);i++) {uint8_t tag=tags[i];struct reply out={0};
 reset();run(tag,&out);assert(calls==1&&!admissions&&seen_hint==1&&out.index==123&&out.salt==4&&out.term==8);
 reset();view.role=EFS_RAFT_LEADER;run(tag,&out);assert(!calls&&admissions==1);
 reset();host_serving_forward=1;run(tag,&out);assert(!calls&&!admissions&&out.rc==EFS_ERR_NOT_PRIMARY&&out.leader_hint==1);
 reset();retired=1;run(tag,&out);assert(calls==1&&seen_hint==-1&&!admissions);
 reset();view.leader=0;run(tag,&out);assert(calls==1&&seen_hint==-1);
 reset();view.has=0;run(tag,&out);assert(calls==1&&seen_hint==-1);
 reset();hosted=0;view.role=EFS_RAFT_LEADER;run(tag,&out);assert(calls==1&&!admissions);
 reset();remote_rc=-6;run(tag,&out);assert(out.rc==-6&&calls==1&&!admissions);
 }puts("ticket operation route: leader admission only, exact replies, errors, election/no-recursion and retired hints PASS");}
'''
with tempfile.TemporaryDirectory(prefix='efs-ticket-route-') as d:
 p=Path(d)/'test.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)

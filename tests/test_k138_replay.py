#!/usr/bin/env python3
"""K138/K154: exercise the production remove replay selector (parent shard probed in either group)."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
a=s.index('static int host_remove_replay(')
fn=s[a:s.index('\n}',a)+2]
code=r'''
#include "efs/raft.h"
#include "efs/kv_key.h"
#include "efs/opid.h"
#include <assert.h>
#include <stdio.h>
struct efs_raft_host {int unused;};
static uint32_t calls[4];static int nc,first,second;
static int host_opid_replay(struct efs_raft_host *h,uint32_t sh,
 const struct efs_opid_req *q,struct efs_opid_reply *r)
{(void)h;(void)q;(void)r;assert(nc<4);calls[nc++]=sh;return nc==1?first:second;}
''' + fn + r'''
int main(void){
 struct efs_raft_host h={0};struct efs_opid_req q={0};struct efs_opid_reply r={0};
 uint32_t old=efs_kv_inode_shard(1),now=old+2;
 first=0;second=1;nc=0;
 assert(host_remove_replay(&h,now,1,&q,&r)==1 && nc==2 && calls[0]==now && calls[1]==old);
 second=EFS_ERR_UNREGISTERED;nc=0;assert(host_remove_replay(&h,now,1,&q,&r)==0 && nc==2);
 second=EFS_ERR_FENCED;nc=0;assert(host_remove_replay(&h,now,1,&q,&r)==EFS_ERR_FENCED && nc==2);
 first=1;nc=0;assert(host_remove_replay(&h,now,1,&q,&r)==1 && nc==1);
 first=EFS_ERR_IO;nc=0;assert(host_remove_replay(&h,now,1,&q,&r)==EFS_ERR_IO && nc==1);
 first=0;nc=0;assert(host_remove_replay(&h,old,1,&q,&r)==0 && nc==1);
 /* K154: the parent's shard in the OTHER group is probed too (both gates have read-indexed both groups) */
 first=0;second=1;nc=0;assert(host_remove_replay(&h,old^1u,1,&q,&r)==1 && nc==2 && calls[1]==old);
 second=EFS_ERR_UNREGISTERED;nc=0;assert(host_remove_replay(&h,old^1u,1,&q,&r)==0 && nc==2);
 second=EFS_ERR_FENCED;nc=0;assert(host_remove_replay(&h,old^1u,1,&q,&r)==EFS_ERR_FENCED && nc==2);
 puts("K138/K154 remove replay: current receipt, parent receipt in either group, absent/fenced parent PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k138-replay-') as d:
 p=Path(d)/'test.c';p.write_text(code)
 cc=shlex.split(os.environ.get('CC','cc'))
 subprocess.run(cc+['-std=c99','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)

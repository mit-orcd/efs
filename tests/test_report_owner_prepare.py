#!/usr/bin/env python3
"""REPORT owner preparation: fresh authority, never a host-created session (K5), strict errors."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('static int host_namespace_session_prepare_owner(')
b = s.index('static int host_namespace_session_prepare(', a)  # the owner proof ends where the participant prepare begins
helper=s[s.index('static int host_session_owner_get('):];helper=helper[:helper.index('\n}')+2]+'\n'
pre = r'''
#include "efs/opid.h"
#include "efs/session.h"
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#define HOST_SESS_HDR_LEN 18
#define HOST_SESS_CREATE_LEN 22
#define EFS_MD_CMD_SESSION 1
#define EFS_MD_SESS_CREATE 2
#define HOST_SESS_GET 3
struct efs_raft_host {int local;};
struct efs_msg_raft_mkfs_reply {int leader_hint;uint64_t salt;};
int efs_opid_req_valid(const struct efs_opid_req*q){return q && q->id.seq && q->id.client_uuid[0];}
static int get_rc,create_rc,reads,creates;
static uint64_t answer;
static int follows,asks; /* K329: holds the owner group but does not lead it */
static int host_hosts(struct efs_raft_host*h,uint8_t g){assert(g==2);return h->local||follows;}
static int host_leads_view(struct efs_raft_host*h,uint8_t g){assert(g==2);return h->local&&!follows;}
#define host_ask_leader(h,g,c,n,r) (asks++,host_remote_cmd(h,g,c,n,r,-1))
static uint32_t efs_kv_session_shard(const uint8_t*u){assert(u[0]==7);return 2;}
static uint8_t efs_raft_shard_group(uint32_t s){return s;}
static int host_session_get_covered(struct efs_raft_host*h,const uint8_t*c,uint32_t n,uint8_t g,int*hint,uint64_t*out,uint8_t covered){
 (void)h;assert(n==18 && g==2 && !covered && c[1]==HOST_SESS_GET && c[2]==7);
 reads++;*out=answer;*hint=3;return get_rc;
}
static int host_remote_cmd(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,struct efs_msg_raft_mkfs_reply*r,int pref){
 assert(pref==-1);return host_session_get_covered(h,c,n,g,&r->leader_hint,&r->salt,0);
}
'''
post = r'''
int main(void){
 struct efs_opid_req q={.id={.client_uuid={7},.session_epoch=9,.seq=1}};
 for(int local=0;local<=1;local++){
  struct efs_raft_host h={local};int hint=-1;
  reads=creates=0;get_rc=create_rc=0;answer=9|((uint64_t)EFS_SESSION_ACTIVE<<32);
  assert(!host_namespace_session_prepare_owner(&h,&q,&hint));assert(reads==1&&!creates&&hint==(local?3:-1)); /* the owner leader's hint is not passed on */
  answer=8|((uint64_t)EFS_SESSION_ACTIVE<<32);
  assert(host_namespace_session_prepare_owner(&h,&q,&hint)==EFS_ERR_FENCED && !creates);
  answer=9|((uint64_t)EFS_SESSION_FENCING<<32);
  assert(host_namespace_session_prepare_owner(&h,&q,&hint)==EFS_ERR_BUSY && !creates);
  answer=9|(255ull<<32);
  assert(host_namespace_session_prepare_owner(&h,&q,&hint)==EFS_ERR_PROTO && !creates);
  get_rc=EFS_ERR_IO;assert(host_namespace_session_prepare_owner(&h,&q,&hint)==(local?EFS_ERR_IO:EFS_ERR_BUSY) && !creates);
  get_rc=EFS_ERR_NOT_FOUND;assert(host_namespace_session_prepare_owner(&h,&q,&hint)==EFS_ERR_UNREGISTERED && !creates);
  get_rc=0;assert(host_namespace_session_prepare_owner(&h,NULL,&hint)==EFS_ERR_UNREGISTERED);
  q.ack=1;int before=reads;assert(host_namespace_session_prepare_owner(&h,&q,&hint)==EFS_ERR_INVAL && reads==before);q.ack=0;
 }
 {struct efs_raft_host h={1};int hint=-1;follows=1;asks=0;get_rc=0;answer=9|((uint64_t)EFS_SESSION_ACTIVE<<32);
  assert(!host_namespace_session_prepare_owner(&h,&q,&hint) && asks==1);follows=0;} /* a following copy is not read */
 (void)create_rc;
 puts("REPORT owner: fresh local/remote reads, no host-created session, unknown/missing identity UNREGISTERED, fencing and error propagation PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-report-owner-') as d:
    c=Path(d)/'test.c'; c.write_text(pre+helper+s[a:b]+post)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(c),'-o',str(c.with_suffix(''))],check=True)
    subprocess.run([str(c.with_suffix(''))],check=True)

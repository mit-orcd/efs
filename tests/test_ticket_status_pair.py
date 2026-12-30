#!/usr/bin/env python3
"""Actual STATUS admission: fresh paired proofs, no stale mask or mutation reuse."""
from pathlib import Path
import os,shlex,subprocess,tempfile,csrc,sanitize_env
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
a=s.index('static int host_ticket_status_admit(');body=s[a:s.index('\n}',a)+2]
code=r'''
#include "efs/common.h"
#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#define HOST_SESS_REG_LEN 26
struct efs_raft_host {int unused;};
static unsigned owner=2,leads=1,pairs,admissions,proof_mask;
static int pair_rc,admit_rc;
static uint32_t efs_kv_session_shard(const uint8_t*p){assert(p[0]==9);return owner;}
static uint8_t efs_raft_shard_group(uint32_t s){return s;}
static int host_leads_view(struct efs_raft_host*h,uint8_t g){(void)h;assert(g==owner);return leads;}
static int host_read_index_pair(struct efs_raft_host*h,uint8_t a,uint8_t b,int*hint){
 (void)h;(void)hint;assert(a==owner&&b==0);pairs++;return pair_rc;
}
static int host_session_establish_admit_covered(struct efs_raft_host*h,const uint8_t*a,
 uint32_t len,uint8_t group,int*hint,uint8_t mask){
 (void)h;(void)hint;assert(a[2]==9&&len==26&&group==0);admissions++;proof_mask=mask;return admit_rc;
}
''' + body + r'''
int main(void){
 struct efs_raft_host h={0};uint8_t a[26]={0,0,9},mask=255;int hint=0;
 assert(!host_ticket_status_admit(&h,a,sizeof(a),0,&hint,&mask));
 assert(pairs==1&&admissions==1&&mask==5&&proof_mask==5);
 pair_rc=EFS_ERR_BUSY;mask=255;
 assert(host_ticket_status_admit(&h,a,sizeof(a),0,&hint,&mask)==EFS_ERR_BUSY);
 assert(mask==0&&admissions==1);
 pair_rc=0;admit_rc=EFS_ERR_FENCED;
 assert(host_ticket_status_admit(&h,a,sizeof(a),0,&hint,&mask)==EFS_ERR_FENCED);
 assert(admissions==2); /* the caller must refuse, not read the ticket */
 admit_rc=0;leads=0;mask=255;
 assert(!host_ticket_status_admit(&h,a,sizeof(a),0,&hint,&mask));
 assert(pairs==3&&mask==0&&proof_mask==0); /* owner followed or not hosted: its leader is asked */
 owner=0;
 assert(!host_ticket_status_admit(&h,a,sizeof(a),0,&hint,&mask)&&mask==0&&pairs==3); /* K329: same group, leader moved: nothing covered */
 leads=1;
 assert(!host_ticket_status_admit(&h,a,sizeof(a),0,&hint,&mask)&&mask==1);
 unsigned before=pairs;
 assert(host_ticket_status_admit(&h,a,25,0,&hint,&mask)==EFS_ERR_INVAL&&mask==0&&pairs==before);
 puts("ticket STATUS: fresh paired owner/lane authority, failure refusal, same-group and remote-owner fallback PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-status-pair-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
# The production selector only uses the paired mask on read-only STATUS.
a=s.index('        uint8_t ticket_read_covered=0;');b=s.index('        out->rc=rc;out->salt=',a)
assert 'cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS ?' in s[a:b]
assert '(ticket_read_covered&(1u<<group));' in s[a:b] and 'group==efs_raft_shard_group' not in s[a:b] # K329
assert 'if(rc!=EFS_OK){out->rc=rc;out->leader_hint=hint;return;}' in s[a:b]
assert 'host_session_establish_admit(h,admission,sizeof(admission),group,&hint)' in s[a:b]
# K261: the batch queue and its two handlers (tests/test_status_batch.c), run from here, the budget total being full.
with tempfile.TemporaryDirectory(prefix='efs-status-batch-') as d:
 exe=str(Path(d)/'t')
 def cut(head):
  a=s.index(head);return s[a:s.index('\n}',a)+2]+'\n'
 Path(d,'remote_cmd.inc').write_text('static int host_request_proposed __attribute__((unused)); static int md_query_reads(uint8_t c) { (void)c; return 0; } /* K664 */\n'+cut('static int host_submit_read_only(')+cut('static int host_remote_cmd(struct'))
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-g','-Wall','-Wextra','-Werror','-D_GNU_SOURCE']+sanitize_env.cflags()+
  ['-I'+str(root/'include'),'-I'+d,str(root/'tests/test_status_batch.c'),'-o',exe,'-pthread'],check=True)
 subprocess.run([exe],check=True)

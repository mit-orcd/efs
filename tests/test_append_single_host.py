#!/usr/bin/env python3
"""Production single-reservation selector: coverage, identity and exact verdict."""
from pathlib import Path
import subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
def body(name):
    import re
    for m in re.finditer(r'(?m)^static int '+name+r'\(',s):
        a=s.find('{',m.start());semi=s.find(';',m.start())
        if semi<0 or a<semi:return s[m.start():s.index('\n}',a)+2]
    raise AssertionError(name)
chain='\n'.join(body(n) for n in ['host_propose_hinted','host_propose_wait_idx_impl','host_propose_wait_idx','host_propose_wait','host_complete_single_append'])
meta=(root/'include/efs/meta_apply.h').read_text().splitlines()
macros='\n'.join(line for line in meta if line.startswith(('#define EFS_PUB_STAGE_LEN ', '#define EFS_PUB_STAGE_PREPARE_LEN ')))
code=macros+r'''
#include "efs/meta_cmd.h"
#include "efs/common.h"
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#define EFS_KV_KEY_MAX 64
#define EFS_RAFT_LEADER 2
struct efs_raft {int role;uint32_t voters;};
struct efs_raft_host {void *kv;pthread_mutex_t mu;};
struct efs_meta_row {uint64_t generation,content_epoch;};
struct efs_opid {uint8_t client_uuid[16];uint32_t session_epoch;};
static struct efs_raft raft={2,7};static int eligible=1,lookup_rc,submit_rc,verdict_rc;
static unsigned submissions,verdicts,remotes;static int hosted=1,refuse_forward,change_role,retire_on_lookup;
static unsigned host_ok_unapplied;
struct efs_msg_raft_mkfs_reply {int leader_hint;uint64_t index,term;};static uint32_t open_count=1,stored_length=48;
static uint64_t offset=100,length=8;static uint8_t reservation[48];
static struct efs_raft *group_raft(struct efs_raft_host*h,uint8_t g){(void)h;assert(g==0);return &raft;}
static int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return hosted;}
static uint32_t efs_raft_voters(struct efs_raft*r){return r->voters;}
static int efs_raft_role(struct efs_raft*r){return r->role;}
static uint32_t efs_kv_inode_shard(uint64_t ino){assert(ino==11);return 1;}
static uint8_t efs_raft_shard_group(uint32_t shard){assert(shard==1);return 0;}
static uint64_t rd64be(const uint8_t*p){uint64_t n=0;for(int i=0;i<8;i++)n=n<<8|p[i];return n;}
static uint32_t rd32be(const uint8_t*p){uint32_t n=0;for(int i=0;i<4;i++)n=n<<8|p[i];return n;}
static void wr64be(uint8_t*p,uint64_t n){for(int i=0;i<8;i++)p[i]=n>>(56-8*i);}
static void wr32be(uint8_t*p,uint32_t n){for(int i=0;i<4;i++)p[i]=n>>(24-8*i);}
static int efs_meta_apply_append_open(void*kv,uint64_t ino,uint64_t*off,uint64_t*len,uint32_t*n){(void)kv;(void)ino;assert(*n==1);*off=offset;*len=length;*n=open_count;return 0;}
static int efs_meta_append_completion_atomic_eligible(void*kv,uint64_t ino,uint64_t off){(void)kv;(void)ino;assert(off==offset);return eligible;}
static int efs_kv_key_append_rsv(uint32_t shard,uint64_t ino,uint64_t gen,uint64_t off,uint8_t*k,uint32_t*n){assert(shard==1&&ino==11&&gen==7&&off==offset);k[0]=1;*n=1;return 0;}
static int efs_kv_get(void*kv,const uint8_t*k,uint32_t n,uint8_t*v,uint32_t*vl){(void)kv;(void)k;assert(n==1);memcpy(v,reservation,48);*vl=stored_length;if(retire_on_lookup)hosted=0;return lookup_rc;}
static void check_command(uint8_t group,const uint8_t*cmd,uint32_t n){assert(group==0&&n==EFS_MD_APPEND_COMPLETE_ATOMIC_LEN&&cmd[0]==EFS_MD_CMD_APPEND_COMPLETE_ATOMIC);assert(rd64be(cmd+1)==11&&rd64be(cmd+9)==7&&rd64be(cmd+17)==offset&&rd64be(cmd+45)==9);assert(!memcmp(cmd+53,reservation,48)&&cmd[25]==42&&rd32be(cmd+41)==3);}
static int host_forward_refused(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;return refuse_forward;}
static int host_remote_cmd(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,struct efs_msg_raft_mkfs_reply*r,int leader){(void)h;(void)leader;check_command(g,c,n);remotes++;r->index=19;r->term=23;r->leader_hint=1;return submit_rc;}
/* Real hinted/wait helpers below; only the lower proposal/network boundary is modeled.
 * Actual forwarding-tail wiring is additionally exercised by test_forward_once.py. */
static int host_propose_impl(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,uint64_t*i,uint64_t*t,int*hint,int local){check_command(g,c,n);submissions++;if(change_role)raft.role=0;if(efs_raft_role(&raft)!=EFS_RAFT_LEADER){if(local||host_forward_refused(h,g,hint))return EFS_ERR_NOT_PRIMARY;struct efs_msg_raft_mkfs_reply r={0};int rc=host_remote_cmd(h,g,c,n,&r,-1);*i=r.index;*t=r.term;return rc;}*i=19;*t=23;return submit_rc;}
static int host_tag_bad(uint8_t g,const uint8_t*c,uint32_t n){(void)g;(void)c;(void)n;return 0;}
static int host_group_incompatible(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return 0;}
static void host_stage_hint_one(struct efs_raft_host*h,uint8_t*c,uint32_t n){(void)h;(void)c;(void)n;assert(0);}
static int host_wait_verdict(struct efs_raft_host*h,uint8_t group,uint64_t index,uint64_t term,int*hint){(void)h;(void)hint;assert(group==0&&index==19&&term==23);verdicts++;return verdict_rc;}
static int host_propose_hinted(struct efs_raft_host*,uint8_t,const uint8_t*,uint32_t,uint64_t*,uint64_t*,int*,int);
static int __attribute__((unused)) host_propose_mode(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,uint64_t*i,uint64_t*t,int*hint,int local){return host_propose_hinted(h,g,c,n,i,t,hint,local);}
''' + chain + r'''
static void reset(void){raft=(struct efs_raft){2,7};eligible=1;lookup_rc=submit_rc=verdict_rc=0;submissions=verdicts=remotes=0;hosted=1;refuse_forward=change_role=retire_on_lookup=0;open_count=1;stored_length=48;offset=100;length=8;memset(reservation,0,48);wr64be(reservation,100);wr64be(reservation+8,8);reservation[16]=42;wr32be(reservation+32,3);}
int main(void){(void)host_propose_wait;struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER};struct efs_meta_row row={7,9};struct efs_opid id={.client_uuid={42},.session_epoch=3};int hint=-1,handled;
 reset();assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&handled&&submissions==1&&verdicts==1);
 reset();assert(!host_complete_single_append(&h,11,107,&row,&id,&hint,&handled)&&!handled&&!submissions);
 reset();assert(!host_complete_single_append(&h,11,108,&row,NULL,&hint,&handled)&&!handled);
 reset();raft.role=0;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&handled&&submissions==1&&remotes==1&&verdicts==1);
 reset();raft.voters=1;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&!handled);
 reset();eligible=0;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&!handled);
 reset();eligible=EFS_ERR_BUSY;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_BUSY&&!handled);
 reset();reservation[16]=43;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&!handled);
 reset();open_count=0;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&!handled);
 reset();length=0;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&!handled);
 reset();offset=UINT64_MAX;assert(!host_complete_single_append(&h,11,UINT64_MAX,&row,&id,&hint,&handled)&&!handled);
 reset();wr64be(reservation+8,9);assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_BUSY&&!handled);
 reset();wr32be(reservation+32,4);assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&!handled);
 reset();stored_length=47;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_PROTO&&!handled);
 reset();lookup_rc=EFS_ERR_NOT_FOUND;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_BUSY&&!handled);
 reset();submit_rc=EFS_ERR_IO;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_IO&&handled&&!verdicts);
 reset();verdict_rc=EFS_ERR_STALE;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_BUSY&&handled&&verdicts==1);
 reset();verdict_rc=EFS_ERR_IO;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_IO&&handled);
 reset();hosted=0;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&!handled&&!submissions&&!remotes);
 reset();open_count=2;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&!handled&&!submissions);
 reset();change_role=1;assert(!host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)&&handled&&remotes==1&&verdicts==1);
 reset();raft.role=0;submit_rc=EFS_ERR_IO;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_IO&&handled&&remotes==1&&!verdicts);
 reset();raft.role=0;submit_rc=EFS_ERR_STALE;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_BUSY&&handled&&!verdicts);
 reset();raft.role=0;submit_rc=EFS_ERR_BUSY;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_BUSY&&handled&&!verdicts);
 reset();raft.role=0;refuse_forward=1;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_NOT_PRIMARY&&handled&&!remotes&&!verdicts);
 reset();raft.role=0;verdict_rc=EFS_ERR_IO;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_IO&&handled&&remotes==1&&verdicts==1);
 reset();raft.role=0;verdict_rc=EFS_ERR_STALE;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_BUSY&&handled&&remotes==1&&verdicts==1);
 reset();retire_on_lookup=1;refuse_forward=1;assert(host_complete_single_append(&h,11,108,&row,&id,&hint,&handled)==EFS_ERR_NOT_PRIMARY&&handled&&!remotes&&!verdicts);
 puts("single append host: published coverage, identity/FileID binding, hosted nonsolo forwarding, cross-shard fallback and exact settled verdict PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-single-') as d:
 p=Path(d)/'test.c';p.write_text(code);binary=p.with_suffix('')
 subprocess.run(['cc','-std=c99','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(binary)],check=True)
 subprocess.run([str(binary)],check=True,timeout=5)

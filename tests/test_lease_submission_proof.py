#!/usr/bin/env python3
"""A settled deferred edge owns atomic proof; probes retain independent authority."""
from pathlib import Path
import subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('raft_host')
a=s.index('static int host_lease_submission_result(');body=s[a:s.index('\n}',a)+2]
code=r'''
#include "efs/session.h"
#include "efs/meta_cmd.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
#include "efs/delegation.h"
#include <string.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <assert.h>
#include <stdio.h>
struct efs_raft_host {struct efs_kv*kv;};
static int unpack_rc,reads,legacy_rc;static unsigned edge_flags=EFS_LEASE_EDGE_CLOSE;static struct efs_delegation row;static int row_rc=EFS_ERR_STALE;
int efs_delegation_get(struct efs_kv*kv,efs_ino_t ino,uint64_t gen,struct efs_delegation*out){(void)kv;assert(ino==4097&&gen==1);*out=row;return row_rc;}
static int host_unpack_lease_edge(const uint8_t*cmd,uint32_t n,struct efs_opid_req*q,efs_ino_t*ino,uint64_t*gen,unsigned*flags,uint64_t*token){(void)cmd;memset(q,0,sizeof *q);q->id.session_epoch=7;q->id.client_uuid[0]=9;assert(n==66);*ino=4097;*gen=1;*flags=edge_flags;*token=0;return unpack_rc;}
static int host_lease_edge_result(struct efs_raft_host*h,const uint8_t*c,uint32_t n,uint8_t group,int*hint,uint64_t*known){(void)h;(void)c;(void)n;(void)group;(void)hint;reads++;*known=legacy_rc==EFS_OK;return legacy_rc;}
''' + body + r'''
int main(void){struct efs_raft_host h={0};uint8_t c[66]={EFS_MD_CMD_SESSION,EFS_MD_SESS_LEASE_EDGE_DEFERRED};uint64_t known=99;int hint=-1;uint8_t group=efs_raft_shard_group(1);
 assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==1&&!reads);
 /* D83: only a create's open step whose applied row is the caller's first grant reports 3 */
 unsigned both=EFS_LEASE_EDGE_OPEN|EFS_LEASE_EDGE_CLEAR_PENDING;row_rc=EFS_OK;row.phase=EFS_DELEG_EXCLUSIVE;row.revision=1;row.owner.session_epoch=7;row.owner.client_uuid[0]=9;
 assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==1); /* a close never does */
 edge_flags=both;assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==3);
 edge_flags=EFS_LEASE_EDGE_OPEN;assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==1);edge_flags=both;
 row.revision=2;assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==1);row.revision=1;
 row.owner.client_uuid[0]=8;assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==1);row.owner.client_uuid[0]=9;
 row.owner.session_epoch=6;assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==1);row.owner.session_epoch=7;
 row.phase=EFS_DELEG_SHARED;assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==1);row.phase=EFS_DELEG_EXCLUSIVE;
 row_rc=EFS_ERR_STALE;assert(!host_lease_submission_result(&h,c,66,group,&hint,&known,EFS_OK)&&known==1);edge_flags=EFS_LEASE_EDGE_CLOSE;
 int errors[]={EFS_ERR_BUSY,EFS_ERR_IO,EFS_ERR_STALE,EFS_ERR_NOT_PRIMARY};
 for(unsigned i=0;i<4;i++){known=99;assert(host_lease_submission_result(&h,c,66,group,&hint,&known,errors[i])==errors[i]&&!known&&!reads);}
 unpack_rc=EFS_ERR_PROTO;assert(host_lease_submission_result(&h,c,66,group,&hint,&known,0)==EFS_ERR_PROTO&&!known&&!reads);unpack_rc=0;
 assert(host_lease_submission_result(&h,c,66,group^2,&hint,&known,0)==EFS_ERR_INVAL&&!known&&!reads);
 c[1]=EFS_MD_SESS_LEASE_PROBE_DEFERRED;legacy_rc=EFS_ERR_BUSY;
 assert(host_lease_submission_result(&h,c,66,group,&hint,&known,0)==EFS_ERR_BUSY&&!known&&reads==1);
 puts("lease submission: exact settled success only, refusal/ambiguity retains identity, probe quorum preserved PASS");}
'''
with tempfile.TemporaryDirectory(prefix='efs-lease-proof-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=c99','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'src/kv/kv_key.c'),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
# Verify the wire handler uses this only after its exact-index waiter.
a=s.index('rc = host_propose_wait_idx(h, group, cmd, clen, &hint, &idx);');b=s.index('\n    out->salt=salt;',a)
assert 'host_lease_submission_result(h,cmd,clen,group,&hint,&salt,rc)' in s[a:b]

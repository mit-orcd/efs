#!/usr/bin/env python3
"""A coordinator lookup cannot interpret failed fresh authority as absence."""
from pathlib import Path
import re,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
text=csrc.module('raft_host')
match=re.search(r'^static int host_txn_coord\([^;]+?\)\n\{',text,re.M)
function=text[match.start():text.index('\n}',match.end())+2]
m=re.search(r'^static int host_read_refusal\(int rc\)\n\{',text,re.M)
refusal=text[m.start():text.index('\n}',m.end())+2]
code=r'''
#include "efs/txn.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
struct efs_raft_host { struct efs_kv *kv; int raft_id; };
static __thread int g_coord_hint=-1;
static void host_error_note(const char *what,int rc,int hint,void *from){(void)what;(void)rc;(void)hint;(void)from;}
static int read_rc,decision_rc,reads,gets,hosted=1;
static int host_hosts(struct efs_raft_host *h,uint8_t group){(void)h;(void)group;return hosted;}
static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint) {
 (void)h;(void)group;(void)hint;reads++;return read_rc;
}
int efs_txn_decision_get(struct efs_kv *kv,uint32_t shard,const struct efs_txid *id,int *decision) {
 (void)kv;(void)shard;(void)id;gets++;*decision=1;return decision_rc;
}
'''+refusal+function+r'''
int main(void) {
 struct efs_raft_host host={.kv=(struct efs_kv *)1};struct efs_txid id={{1}};int decision=0;
 /* what a refused ReadIndex returns: BUSY and NOT_PRIMARY pass; a peer that is not serving (INVAL when it
  * is stopping, UNFORMED) is "not the leader here"; IO, NOMEM, NO_QUORUM, NET and PROTO stay hard failures.
  * None may yield a decision or touch the store. */
 static const struct {int in,out;} refusals[]={{EFS_ERR_BUSY,EFS_ERR_BUSY},{EFS_ERR_NOT_PRIMARY,EFS_ERR_NOT_PRIMARY},
  {EFS_ERR_INVAL,EFS_ERR_NOT_PRIMARY},{EFS_ERR_UNFORMED,EFS_ERR_NOT_PRIMARY},{EFS_ERR_IO,EFS_ERR_IO},
  {EFS_ERR_NOMEM,EFS_ERR_IO},{EFS_ERR_NO_QUORUM,EFS_ERR_IO},{EFS_ERR_NET,EFS_ERR_IO},{EFS_ERR_PROTO,EFS_ERR_IO}};
 for(unsigned i=0;i<sizeof refusals/sizeof *refusals;i++) {
  read_rc=refusals[i].in;assert(host_txn_coord(&host,&id,1,&decision)==refusals[i].out);
  assert(!gets && !decision);
 }
 read_rc=EFS_OK;decision_rc=EFS_ERR_NOT_FOUND;
 assert(host_txn_coord(&host,&id,1,&decision)==EFS_ERR_NOT_FOUND && gets==1);
 decision_rc=EFS_OK;assert(!host_txn_coord(&host,&id,1,&decision) && decision==1 && gets==2 && reads==11);
 hosted=0;gets=reads=0;decision=0;
 assert(host_txn_coord(&host,&id,1,&decision)==EFS_ERR_NOT_PRIMARY && !gets && !reads && !decision);
 puts("transaction coordinator: failed quorum authority never becomes decision absence PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-txn-authority-') as work:
 p=Path(work)/'test.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'libefs.a'),'-pthread','-lm','-ldl','-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)

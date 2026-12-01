#!/usr/bin/env python3
"""K137: the foreign-OPEN refusal keeps its own status end to end: the leader's rc_to_inode_status puts
EFS_ERR_FOREIGN_OPEN on the wire as EFS_INODE_RPC_FOREIGN_OPEN and the client's rpc_status_to_efs reads it back,
never as BUSY (the client fences and waits by probe only on this status; mapped to BUSY it keeps its identity
for the whole wait, which is the stall)."""
from pathlib import Path
import subprocess, tempfile
root = Path(__file__).resolve().parents[1]
cl = (root / 'src/client/inode_rpc.c').read_text(); sv = (root / 'src/server/raft_host.c').read_text()
def fn(s, head):
    a = s.index(head); return s[a:s.index('\n}\n', a) + 3]
code = r'''
#include "client_internal.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
void efs_client_session_fence(int rc){(void)rc;}
''' + fn(cl, 'static int rpc_status_to_efs(') + fn(sv, 'static uint8_t rc_to_inode_status(') + r'''
int main(void){
 assert(rc_to_inode_status(EFS_ERR_FOREIGN_OPEN)==EFS_INODE_RPC_FOREIGN_OPEN);
 assert(rc_to_inode_status(EFS_ERR_BUSY)==EFS_INODE_RPC_BUSY);
 assert(rpc_status_to_efs(EFS_INODE_RPC_FOREIGN_OPEN)==EFS_ERR_FOREIGN_OPEN);
 assert(rpc_status_to_efs(EFS_INODE_RPC_BUSY)==EFS_ERR_BUSY);
 assert(rpc_status_to_efs(rc_to_inode_status(EFS_ERR_FOREIGN_OPEN))==EFS_ERR_FOREIGN_OPEN);
 /* K211: "aborted, send under a new id" is its own status, neither BUSY nor STALE */
 assert(rc_to_inode_status(EFS_ERR_REPORT_ABORTED)==EFS_INODE_RPC_REPORT_ABORTED);
 assert(rpc_status_to_efs(EFS_INODE_RPC_REPORT_ABORTED)==EFS_ERR_REPORT_ABORTED);
 /* K193: the two kind refusals keep their errno across the wire, never INVAL and never the IO default */
 assert(rc_to_inode_status(EFS_ERR_ISDIR)==EFS_INODE_RPC_ISDIR && rc_to_inode_status(EFS_ERR_NOTDIR)==EFS_INODE_RPC_NOTDIR);
 assert(rpc_status_to_efs(EFS_INODE_RPC_ISDIR)==EFS_ERR_ISDIR && rpc_status_to_efs(EFS_INODE_RPC_NOTDIR)==EFS_ERR_NOTDIR);
 puts("k137 status map: FOREIGN_OPEN stays distinct from BUSY on the wire in both directions PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k137-map-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=10)

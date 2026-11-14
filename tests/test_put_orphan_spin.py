#!/usr/bin/env python3
"""K133: the collector reruns a pass at once only after a full batch that retired records;
a refused ACK, or re-deletes of absent fragments, keep the idle wait (no syncfs spin)."""
from pathlib import Path
import os,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
a=s.index('static int host_put_orphan_full(')
b=s.index('/* Returns 1 when the pass took its whole batch',a)
code='#include "efs/common.h"\n#include <assert.h>\n#include <stdint.h>\n#include <stdio.h>\n'+s[a:b]+'''
int main(void) {
 assert(host_put_orphan_full(32,32,EFS_OK,32)==1);  /* full batch, retired: go on */
 assert(host_put_orphan_full(32,32,EFS_ERR_IO,0)==0);   /* ACK refused: deletes stand, no progress */
 assert(host_put_orphan_full(32,32,EFS_ERR_IO,5)==0);
 assert(host_put_orphan_full(32,32,EFS_OK,0)==0);   /* re-deletes of absent fragments only */
 assert(host_put_orphan_full(31,32,EFS_OK,31)==0);  /* batch not full: the ledger is drained */
 puts("put-orphan pass: reruns at once only after a full batch that retired records PASS");
}
'''
# the pass must use it, with the collect result
body=s[s.index('static int host_put_orphan_pass('):s.index('/* ---- D31 revoked-stream drain')]
assert 'crc = efs_put_orphan_collect(' in body and 'host_put_orphan_full(scan->n + scan->bad, scan->limit, crc, st.collected)' in body
with tempfile.TemporaryDirectory(prefix='efs-orphan-spin-') as t:
 p=Path(t)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)

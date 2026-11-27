#!/usr/bin/env python3
"""P3-H partial component probe: 16 one-object owners, RPC stubs, no cluster.

Reuse the ticket-owner test's deterministic RPC fixture, replacing only main.
Counts are CALLS, not committed entries/consensus rounds or FUSE latency.
Force settlement RPC to wait; the caller must return from kick first.
"""
import ast
import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
tree = ast.parse((root/'tests/test_put_ticket_owner.py').read_text())
code = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == 'code' for t in n.targets))
code = code[:code.index('int main(void){')]
old = '*resolved=ino==4097?7:0;'
assert code.count(old) == 1
code = code.replace(old, '(void)ino;*resolved=7;')
code += r'''
#include <unistd.h>
int main(void) {
 g_client.node_count=4;g_client.export_id=1;
 for(unsigned i=0;i<4;i++)g_client.nodes[i].id=i+1;
 for(unsigned i=0;i<16;i++) {
  struct efs_put_ticket t;
  unsigned before=admits;
  assert(!efs_client_put_admit(4097+i,0,nodes,(const uint8_t (*)[EFS_HASH_SIZE])cks,32,0,0,&t));
  assert(admits==before+1);
  efs_client_put_release(t.id.seq,1);
  pthread_mutex_lock(&settle_gate_mu);
  hold_settle=1;settle_entered=release_settle=0;
  pthread_mutex_unlock(&settle_gate_mu);
  efs_client_put_settle_kick(); /* must return while RPC is still gated */
  pthread_mutex_lock(&settle_gate_mu);
  struct timespec end;clock_gettime(CLOCK_REALTIME,&end);end.tv_sec+=3;
  while(!settle_entered)assert(!pthread_cond_timedwait(&settle_gate_cv,&settle_gate_mu,&end));
  assert(!release_settle && efs_client_put_outstanding()==1);
  release_settle=1;pthread_cond_broadcast(&settle_gate_cv);
  pthread_mutex_unlock(&settle_gate_mu);
  for(unsigned j=0;j<3000 && efs_client_put_outstanding();j++)usleep(1000);
  assert(!efs_client_put_outstanding());
 }
 efs_client_put_settle_stop();
 assert(admits==16 && settles==16);
 puts("{\"fixture\":\"16 single-object ticket owners; mocked RPC\",\"admit_calls_per_owner\":{\"1\":16},\"settle_calls_per_owner\":{\"1\":16},\"kick_returned_before_settle_reply\":16,\"entry_tags\":null,\"blocked_consensus_rounds\":null,\"verdict\":\"PASS\"}");
}
'''
sources = ['src/client/put_ticket_owner.c','src/meta/put_ticket.c','src/kv/kv_key.c',
           'src/common/publication.c','src/common/checksum.c','src/sim/opid.c',
           'src/client/stop_phase.c','src/client/progress.c','deps/blake3/blake3.c',
           'deps/blake3/blake3_dispatch.c','deps/blake3/blake3_portable.c']
with tempfile.TemporaryDirectory(prefix='efs-p3h-') as d:
    p=Path(d)/'probe.c'; p.write_text(code); exe=p.with_suffix('')
    cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror',
         '-Wno-unused-function','-Wno-unused-variable','-pthread',
         '-ffunction-sections','-fdata-sections',
         '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip',
         '-I'+str(root/'include'),'-I'+str(root/'src/client'),'-I'+str(root/'deps/blake3'),
         '-DBLAKE3_NO_SSE2','-DBLAKE3_NO_SSE41','-DBLAKE3_NO_AVX2','-DBLAKE3_NO_AVX512',
         '-DBLAKE3_USE_NEON=0',str(p)]+[str(root/s) for s in sources]+['-lm','-o',str(exe)]
    subprocess.run(cmd,check=True,timeout=60)
    print('probe_binary_sha256='+hashlib.sha256(exe.read_bytes()).hexdigest(),flush=True)
    subprocess.run([str(exe)],check=True,timeout=15)

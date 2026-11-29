#!/usr/bin/env python3
"""Execute production ACK refresh in both independent receipt windows."""
from pathlib import Path
import os,re,shlex,subprocess,sys,tempfile
from sanitize_env import cflags,wrap,timeout
root=Path(__file__).resolve().parents[1]
s=Path(os.environ.get('EFS_ACK_SOURCE',root/'src/client/inode_rpc.c')).read_text()
def fn(name):
 m=re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
 assert m,name
 return s[m.start():s.index('\n}',m.end())+2]
names=['opid_refresh_ack','opid_refresh_wait_ack']
if 'static void opid_refresh_window_ack(' in s:names.insert(0,'opid_refresh_window_ack')
code=r'''
#include "client_internal.h"
#include "efs/opid.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
struct efs_client g_client;
static pthread_mutex_t opid_mu=PTHREAD_MUTEX_INITIALIZER;
'''+'\n'.join(fn(n) for n in names)+r'''
static struct efs_opid_req request(void) {
 struct efs_opid_req q={0};q.id.seq=20;q.id.session_epoch=7;q.id.client_uuid[0]=3;return q;
}
int main(void) {
 g_client.opid_epoch=7;g_client.opid_uuid[0]=3;
 for(int wait=0;wait<2;wait++) {
  memset(g_client.opid_inflight,0,sizeof(g_client.opid_inflight));
  memset(g_client.wait_inflight,0,sizeof(g_client.wait_inflight));
  uint64_t *own=wait?g_client.wait_inflight:g_client.opid_inflight;
  uint64_t *other=wait?g_client.opid_inflight:g_client.wait_inflight;
  void (*refresh)(struct efs_opid_req*)=wait?opid_refresh_wait_ack:opid_refresh_ack;
  struct efs_opid_req q=request();struct efs_opid id=q.id;
  other[0]=20;other[1]=2;refresh(&q);assert(q.ack==0); /* foreign window cannot own */
  own[0]=20;own[1]=8;refresh(&q);assert(q.ack==7); /* independent minima */
  own[1]=12;refresh(&q);assert(q.ack==11); /* released old minimum */
  own[1]=8;refresh(&q);assert(q.ack==11); /* no ACK regression */
  own[1]=0;refresh(&q);assert(q.ack==19); /* never ACK self */
  assert(!memcmp(&q.id,&id,sizeof(id)));
  own[0]=25;q=request();refresh(&q);assert(!q.ack); /* valid but unowned */
  own[0]=20;q=request();q.id.client_uuid[1]=1;refresh(&q);assert(!q.ack);
  q=request();q.id.session_epoch++;refresh(&q);assert(!q.ack);
  q=request();memset(q.id.client_uuid,0,sizeof(q.id.client_uuid));refresh(&q);assert(!q.ack);
  q=request();q.id.seq=0;refresh(&q);assert(!q.ack);
  refresh(NULL);
 }
 puts("ACK refresh: independent windows, ownership, monotonic minimum, no self-ACK, UUID/epoch guards PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-refresh-ack-') as d:
 p=Path(d)/'test.c';p.write_text(code);binary=p.with_suffix('')
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),str(root/'src/sim/opid.c'),'-o',str(binary)],check=True,timeout=timeout(30))
 subprocess.run(wrap()+[str(binary)],check=True,timeout=timeout(5))

if '--mutants' in sys.argv:
 with tempfile.TemporaryDirectory(prefix='efs-refresh-mutants-') as d:
  for name,mutant in (
   ('crossed-window',s.replace('opid_refresh_window_ack(q, g_client.wait_inflight);',
                             'opid_refresh_window_ack(q, g_client.opid_inflight);')),
   ('missing-uuid-guard',s.replace('!memcmp(q->id.client_uuid,g_client.opid_uuid,EFS_OPID_UUID_LEN)','1'))):
   assert mutant != s,name
   path=Path(d)/(name+'.c');path.write_text(mutant)
   result=subprocess.run([sys.executable,__file__],env=dict(os.environ,EFS_ACK_SOURCE=str(path)),
                         stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout(40))
   assert result.returncode and 'SIGABRT' in result.stderr,(name,result.stderr)
   print(name+': KILLED by runtime semantic assertion')

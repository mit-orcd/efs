#!/usr/bin/env python3
"""K171: what the put-ticket ledger costs under its mutex at a given fill.

Compiles the whole owner (-O2, no sanitizer) with test_put_ticket_owner.py's
RPC stubs; nothing is timed over a network. The ledger is filled and emptied
through ledger_add, settle_forget and efs_client_put_done only, so an older
source builds unchanged (EFS_PUT_OWNER_SOURCE=<file>).

usage: ledger_bench.py [fill ...]        (default 256 4096 65536)
Columns, microseconds: retiring the whole ledger oldest first, 32 tickets a
call (total, longest call); the same one ticket a call, newest-of-the-head
batch first (stream order); efs_client_put_done, mean and worst of 1000 calls
at that fill; a whole efs_client_put_settle() of that many done tickets.
"""
import ast
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
module = ast.parse((root/'tests/test_put_ticket_owner.py').read_text())
fixture = next(ast.literal_eval(n.value) for n in module.body
               if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'code' for t in n.targets))
owner = Path(os.environ.get('EFS_PUT_OWNER_SOURCE', root/'src/client/put_ticket_owner.c')).resolve()
# The fixture's settle stubs record every ticket in a short array: ours answer.
mine = ('efs_client_rpc_put_ticket_settle', 'efs_client_rpc_put_ticket_batch')
code = '#define main public_owner_regressions\n' + ''.join(f'#define {f} fixture_{f}\n' for f in mine) + \
    fixture + '#undef main\n' + ''.join(f'#undef {f}\n' for f in mine) + r'''
int efs_client_rpc_put_ticket_settle(const struct efs_put_ticket *t,uint32_t n,uint32_t *retired)
{(void)t;*retired=n;return EFS_OK;}
int efs_client_rpc_put_ticket_batch(const struct efs_put_ticket *t,uint32_t n,int settle,uint32_t *mask)
{(void)t;(void)settle;*mask=n>=32?0xffffffffu:(1u<<n)-1;return EFS_OK;}
''' + '#include "' + str(owner) + '"\n' + r'''
static uint64_t ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
static struct efs_put_ticket *held;
static void fill(uint32_t n){
 for(uint32_t i=0;i<n;i++)
  {int rc=ledger_add(4097,i,7,nodes,(const uint8_t (*)[EFS_HASH_SIZE])cks,32,0,0,0,&held[i]);
   if(rc){fprintf(stderr,"add %u rc=%d outstanding=%u\n",i,rc,efs_client_put_outstanding());exit(1);}}
}
/* batch tickets a call; step is the order inside each window of 64 batches:
 * 1 oldest first, -1 the newest of the window first (streams settle apart). */
static void retire(uint32_t n,uint32_t batch,int step,double *total,double *worst){
 uint64_t sum=0,top=0;
 for(uint32_t w=0;w<n;w+=64*batch){
  uint32_t in=n-w<64*batch?n-w:64*batch,calls=(in+batch-1)/batch;
  for(uint32_t c=0;c<calls;c++){
   uint32_t k=step>0?c:calls-1-c,at=k*batch,m=in-at<batch?in-at:batch;
   uint64_t a=ns();settle_forget(held+w+at,m,m,1);uint64_t d=ns()-a;
   sum+=d;if(d>top)top=d;
  }
 }
 assert(!efs_client_put_outstanding());
 *total=sum/1e3;*worst=top/1e3;
}
int main(int argc,char **argv){
 setvbuf(stdout,0,_IOLBF,0);
 g_client.node_count=3;
 held=calloc(LEDGER_MAX,sizeof(*held));assert(held);
 printf("entry_bytes=%zu LEDGER_MAX=%u\n",sizeof(struct ledger_entry),(unsigned)LEDGER_MAX);
 puts("fill,head32_total_us,head32_worst_us,stream1_total_us,stream1_worst_us,done_mean_us,done_worst_us,settle_total_us");
 for(int a=1;a<argc;a++){
  uint32_t n=(uint32_t)strtoul(argv[a],0,0);assert(n&&n<=LEDGER_MAX);
  double t1,w1,t2,w2,sum=0,top=0;
  fill(n);retire(n,32,1,&t1,&w1);
  fill(n);retire(n,1,-1,&t2,&w2);
  fill(n);
  for(uint32_t i=0;i<n;i++)efs_client_put_release(held[i].id.seq,1); /* landed */
  for(uint32_t i=0;i<1000;i++){
   struct efs_put_ticket *t=&held[(uint64_t)i*2654435761u%n];
   uint64_t s=ns();efs_client_put_done(t->ino,t->ci,t->object);double d=(ns()-s)/1e3;
   sum+=d;if(d>top)top=d;
  }
  double t3,w3;retire(n,32,1,&t3,&w3);
  /* The product's own pass over a ledger of done tickets, RPCs stubbed. */
  fill(n);
  for(uint32_t i=0;i<n;i++){efs_client_put_release(held[i].id.seq,1);efs_client_put_done(held[i].ino,held[i].ci,held[i].object);}
  uint64_t s=ns();
  while(efs_client_put_outstanding())assert(!efs_client_put_settle());
  printf("%u,%.0f,%.1f,%.0f,%.1f,%.2f,%.1f,%.0f\n",n,t1,w1,t2,w2,sum/1000,top,(ns()-s)/1e3);
 }
 free(held);return 0;
}
'''
sources = ['src/meta/put_ticket.c', 'src/kv/kv_key.c', 'src/common/publication.c',
           'src/common/checksum.c', 'src/sim/opid.c', 'src/client/stop_phase.c', 'src/client/progress.c',
           'deps/blake3/blake3.c', 'deps/blake3/blake3_dispatch.c', 'deps/blake3/blake3_portable.c']
flags = ['-O2', '-std=gnu11', '-w', '-I'+str(root/'include'), '-I'+str(root/'src/client'),
         '-I'+str(root/'deps/blake3'), '-DEFS_PUT_ADMIT_LINGER_US=20000000u', '-DBLAKE3_NO_SSE2',
         '-DBLAKE3_NO_SSE41', '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512', '-DBLAKE3_USE_NEON=0',
         '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k171-ledger-') as d:
    p = Path(d)/'bench.c'
    p.write_text(code)
    exe = p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc'))+flags+[str(p)] +
                   [str(root/f) for f in sources]+[gc, '-pthread', '-lm', '-o', str(exe)], check=True)
    subprocess.run([str(exe)]+(sys.argv[1:] or ['256', '4096', '65536']), check=True, timeout=240)

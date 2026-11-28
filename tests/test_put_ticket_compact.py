#!/usr/bin/env python3
"""P3-C exact compaction oracle and optional bounded local microbenchmark.

Includes the full production owner (no algorithm copy). Reuses the existing
public-call RPC fixture; private ledger access is only for deterministic shapes,
byte-for-byte survivor checks and mutex/copy instrumentation. --bench prints
aggregate samples only, never tickets/payloads. EFS_PUT_OWNER_SOURCE can select
an exact baseline source file; no runtime product switch is introduced.
"""
import ast
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
module = ast.parse((root/'tests/test_put_ticket_owner.py').read_text())
fixture = next(ast.literal_eval(n.value) for n in module.body
               if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'code' for t in n.targets))
owner = Path(os.environ.get('EFS_PUT_OWNER_SOURCE', root/'src/client/put_ticket_owner.c')).resolve()
code = '#define main public_owner_regressions\n#define efs_client_stripe_closed fixture_closed\n' + fixture + r'''
#undef main
#undef efs_client_stripe_closed
#include <stdatomic.h>
#include <sched.h>
static uint64_t closed_seq[32], moved, hold_ns, lock_start;
static uint32_t closed_n;
static int observing, contend;
static atomic_int acquired, attempted;
static uint64_t waiter_ns;
static uint64_t now_ns(void) {
 struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);
 return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;
}
void efs_client_stripe_closed(const struct efs_put_ticket *t) {
 fixture_closed(t);
 if(observing){assert(closed_n<32);closed_seq[closed_n++]=t->id.seq;}
}
static int measured_lock(pthread_mutex_t *m) {
 int rc=pthread_mutex_lock(m);
 if(observing){
  if(contend){atomic_store(&acquired,1);while(!atomic_load(&attempted))sched_yield();}
  lock_start=now_ns();
 }
 return rc;
}
static int measured_unlock(pthread_mutex_t *m) {
 if(observing)hold_ns+=now_ns()-lock_start;
 return pthread_mutex_unlock(m);
}
static void *measured_move(void *d,const void *s,size_t n){if(observing)moved+=n;return memmove(d,s,n);}
#define pthread_mutex_lock measured_lock
#define pthread_mutex_unlock measured_unlock
#undef memmove
#define memmove measured_move
''' + '#include "' + str(owner) + '"\n' + r'''
#undef pthread_mutex_lock
#undef pthread_mutex_unlock
#undef memmove
static void *waiter(void *unused) {
 (void)unused;
 while(!atomic_load(&acquired))sched_yield();
 uint64_t start=now_ns();atomic_store(&attempted,1);
 pthread_mutex_lock(&g_ledger.mu);waiter_ns=now_ns()-start;
 pthread_mutex_unlock(&g_ledger.mu);return NULL;
}
static struct ledger_entry *saved;
static void seed(uint32_t n){
 free(g_ledger.e);g_ledger.e=calloc(LEDGER_MAX,sizeof(*g_ledger.e));assert(g_ledger.e);
 g_ledger.n=n;g_ledger.cap=LEDGER_MAX;
 for(uint32_t i=0;i<n;i++){
  struct ledger_entry *e=&g_ledger.e[i];
  e->ticket.id.seq=2ull*i+1;e->ticket.object=100+i;e->ticket.ino=4097;
  e->ticket.ci=i;e->ticket.inode_gen=7;e->ticket.order=i*31ull;
  memset(e->ticket.checksums,(unsigned char)i,sizeof(e->ticket.checksums));
  e->putting=i%3==0;e->done=i%3==1;e->sent=i%2;
 }
 memcpy(saved,g_ledger.e,n*sizeof(*saved));
}
/* Reply order intentionally differs from global sequence order. One
 * acknowledged missing seq represents removal while an RPC was in flight. */
static void trial(uint32_t size,uint32_t batch,int shape,uint32_t mask,int leading,int missing,int contention){
 seed(size);struct efs_put_ticket t[32];uint8_t remove[LEDGER_MAX]={0};
 uint64_t expected[32];uint32_t nc=0;
 for(uint32_t j=0;j<batch;j++){
  uint32_t k=(j*17)%batch; /* batch sizes are powers of two */
  uint32_t pos=shape==0?k:shape==1?k*(size/batch):size-batch+k;
  t[j]=g_ledger.e[pos].ticket;
  if(missing && j==batch/2)t[j].id.seq=2; /* absent */
  if((leading?j<mask:(mask>>j&1u)) && t[j].id.seq!=2){
   remove[pos]=1;expected[nc++]=t[j].id.seq;
  }
 }
 observing=1;contend=contention;closed_n=0;moved=hold_ns=0;
 atomic_store(&acquired,0);atomic_store(&attempted,0);
 pthread_t th;if(contention)assert(!pthread_create(&th,NULL,waiter,NULL));
 settle_forget(t,batch,mask,leading);
 if(contention)assert(!pthread_join(th,NULL));
 observing=contend=0;
 assert(closed_n==nc && !memcmp(expected,closed_seq,nc*sizeof(*expected)));
 assert(g_ledger.n==size-nc);
 uint32_t out=0;
 for(uint32_t i=0;i<size;i++)if(!remove[i]){
  assert(!memcmp(saved+i,g_ledger.e+out,sizeof(*saved)));
  assert(ledger_find(saved[i].ticket.id.seq)==g_ledger.e+out);out++;
 }
 for(uint32_t i=0;i<nc;i++)assert(!ledger_find(expected[i]));
}
/* Duplicate identities exercise exact once-only retirement, including a
 * duplicate whose first occurrence was not acknowledged. Expected survivors
 * come from original indices, independent of the production compaction. */
static void duplicate_trial(int leading, uint32_t mask){
 seed(32);
 const uint32_t pos[]={29,3,29,12,3,31,12,0};
 struct efs_put_ticket t[8];uint8_t remove[32]={0};
 uint64_t expected[8];uint32_t count=0;
 for(uint32_t j=0;j<8;j++){
  t[j]=saved[pos[j]].ticket;
  if((leading?j<mask:(mask>>j&1u)) && !remove[pos[j]]){
   remove[pos[j]]=1;expected[count++]=t[j].id.seq;
  }
 }
 observing=1;contend=0;closed_n=0;
 settle_forget(t,8,mask,leading);observing=0;
 assert(closed_n==count && !memcmp(closed_seq,expected,count*sizeof(*expected)));
 assert(g_ledger.n==32-count);
 uint32_t out=0;
 for(uint32_t i=0;i<32;i++)if(!remove[i]){
  assert(!memcmp(saved+i,g_ledger.e+out,sizeof(*saved)));out++;
 }
 for(uint32_t i=0;i<count;i++)assert(!ledger_find(expected[i]));
}
static int cmp64(const void *a,const void *b){uint64_t x=*(const uint64_t*)a,y=*(const uint64_t*)b;return (x>y)-(x<y);}
int main(int argc,char **argv){
 (void)argv;
 public_owner_regressions();
 saved=calloc(LEDGER_MAX,sizeof(*saved));assert(saved);
 for(uint32_t size=32;size<=LEDGER_MAX;size*=2)
  for(uint32_t batch=1;batch<=32;batch*=2)
   for(int shape=0;shape<3;shape++){
    trial(size,batch,shape,0xffffffffu,0,0,0);
    trial(size,batch,shape,0xaaaaaaaa,0,1,0);
    trial(size,batch,shape,batch/2,1,0,0);
    trial(size,batch,shape,0,0,0,0);
   }
 for(uint32_t mask=0;mask<256;mask++)duplicate_trial(0,mask);
 for(uint32_t count=0;count<=8;count++)duplicate_trial(1,count);
 puts("duplicate ACK identities: all 256 masks and 9 leading counts PASS");
 /* Capacity refusal must allocate no identity; exact retirement frees one
  * slot, then a new active ticket appends after every survivor. */
 seed(LEDGER_MAX);next_seq=2ull*LEDGER_MAX+1;
 struct efs_put_ticket new_ticket,t=g_ledger.e[1].ticket;
 uint64_t before=next_seq;
 assert(ledger_add(4097,0,7,nodes,(const uint8_t (*)[EFS_HASH_SIZE])cks,32,0,0,0,&new_ticket)==EFS_ERR_BUSY);
 assert(next_seq==before && g_ledger.n==LEDGER_MAX);
 settle_forget(&t,1,1,1);
 assert(!ledger_add(4097,0,7,nodes,(const uint8_t (*)[EFS_HASH_SIZE])cks,32,0,0,0,&new_ticket));
 assert(g_ledger.n==LEDGER_MAX && g_ledger.e[LEDGER_MAX-1].putting);
 assert(g_ledger.e[LEDGER_MAX-1].ticket.id.seq==before);
 assert(ledger_add(4097,0,7,nodes,(const uint8_t (*)[EFS_HASH_SIZE])cks,32,0,0,0,&new_ticket)==EFS_ERR_BUSY);
 puts("P3-C sparse/dense/zero masks, leading counts, reordered replies, missing ACKs, exact survivor bytes/order/flags, capacity PASS");
 if(argc>1){
  const uint32_t sizes[]={64,4096,65536}, batches[]={1,8,32};
  printf("entry_bytes=%zu reps=21 clock=monotonic optimization=O2\n",sizeof(*saved));
  puts("occupancy,batch,shape,moved_bytes,hold_p50_ns,hold_p95_ns,wait_p50_ns,wait_p95_ns");
  for(unsigned s=0;s<3;s++)for(unsigned b=0;b<3;b++)for(int shape=0;shape<3;shape++){
   uint64_t h[21],w[21],bytes=0;
   for(unsigned r=0;r<21;r++){
    trial(sizes[s],batches[b],shape,0xffffffffu,0,0,1);
    h[r]=hold_ns;w[r]=waiter_ns;bytes=moved;
   }
   qsort(h,21,sizeof(*h),cmp64);qsort(w,21,sizeof(*w),cmp64);
   printf("%u,%u,%d,%llu,%llu,%llu,%llu,%llu\n",sizes[s],batches[b],shape,
    (unsigned long long)bytes,(unsigned long long)h[10],(unsigned long long)h[19],
    (unsigned long long)w[10],(unsigned long long)w[19]);
  }
 }
 free(saved);free(g_ledger.e);g_ledger.e=NULL;g_ledger.n=g_ledger.cap=0;
 return 0;
}
'''
sources = ['src/meta/put_ticket.c', 'src/kv/kv_key.c', 'src/common/publication.c',
           'src/common/checksum.c', 'src/sim/opid.c', 'src/client/stop_phase.c', 'src/client/progress.c',
           'deps/blake3/blake3.c', 'deps/blake3/blake3_dispatch.c', 'deps/blake3/blake3_portable.c']
flags = ['-O2','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),
         '-I'+str(root/'src/client'),'-I'+str(root/'deps/blake3'),
         '-DEFS_PUT_ADMIT_LINGER_US=20000000u','-DBLAKE3_NO_SSE2','-DBLAKE3_NO_SSE41',
         '-DBLAKE3_NO_AVX2','-DBLAKE3_NO_AVX512','-DBLAKE3_USE_NEON=0',
         '-ffunction-sections','-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-p3c-') as d:
    p=Path(d)/'test.c';p.write_text(code);exe=p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+flags+[str(p)]+
                   [str(root/f) for f in sources]+[gc,'-pthread','-lm','-o',str(exe)],check=True)
    print("P3C_COMPILED", flush=True)
    subprocess.run(wrap()+[str(exe)]+sys.argv[1:],check=True,timeout=120)

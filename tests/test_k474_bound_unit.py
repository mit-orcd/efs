#!/usr/bin/env python3
"""K474: the own-byte record lives inside the pool's hard bound.

Real bufpool and real fuse_write_admit on the storage model of test_k170_drain_scratch.py. (bound) Partial parts, a
body and its record each, fill the pool: the charge stays within the hard bound, a lone record stops there too, the
flush's copies still come from the drain part, and a further write() drains and is admitted. (append) A record the
append stage took and did not hand to an entry is freed and its charge returned. (job) At a full pool the write-back job of
a write() that waits holding its reservation gets its record from it: no EIO, no latch."""
from pathlib import Path
from put_worker_slice import inline_upload
import re, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap, timeout
here = Path(__file__).resolve().parent
ns = {'__file__': str(here / 'test_k170_drain_scratch.py')}
exec((here / 'test_k170_drain_scratch.py').read_text().split("modes = os.environ.get(")[0], ns)
root, clientw = ns['root'], ns['clientw']
code = ns['code'].split('int main(int argc,char **argv){')[0]


def swap(s, old, new):
    assert s.count(old) == 1, old
    return s.replace(old, new)


def sl(start, end='\n}'):
    a = clientw.index(start)
    return clientw[a:clientw.index(end, a) + len(end)] + '\n'


code = swap(code, 'static int ndirty[NINO+1]', '''#define OWN (EFS_CHUNK_SIZE / 4)
static void *recs[NINO+1][PIPE];
static int ndirty[NINO+1]''')
code = swap(code, '{nclean[i]--;efs_buf_free(bodies[i][nfreed[i]++],CH);}',
            '{nclean[i]--;efs_buf_record_free(recs[i][nfreed[i]],OWN);efs_buf_free(bodies[i][nfreed[i]++],CH);}')
# the append stage: its real alloc and free, with the unit table reduced to one row
code += '''#include "efs/wb_recovery.h"
#include "efs/write_extent.h"
''' + ''.join(l + '\n' for l in clientw.split('\n') if l.startswith('#define DCACHE_OWN_')) + r'''#define DTRACE(...) ((void)0)
''' + sl('struct dcache_ent {', '\n};') + r'''static void dcache_note_dirty_bytes(int64_t d){(void)d;}
#define SPAN 8
static struct dcache_ent cacheds[SPAN];
#define cached cacheds[0]
static pthread_mutex_t cached_mu=PTHREAD_MUTEX_INITIALIZER;
static uint32_t dcache_slot(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
static pthread_mutex_t *dcache_mu(uint32_t s){(void)s;return &cached_mu;}
static struct dcache_ent *dcache_find(uint32_t s,efs_ino_t i,uint32_t c){(void)s;(void)i;return &cacheds[c];}
static void dcache_set_dirty(struct dcache_ent *e,uint32_t s){(void)s;e->dirty=1;}
static void dcache_pin_add(struct dcache_ent *e){e->pin_held=1;}
void efs_rdcache_invalidate(efs_ino_t i,uint32_t c){(void)i;(void)c;}
static void dcache_note_size(efs_ino_t i,uint64_t end){(void)i;(void)end;}
static int dcache_store_full_chunk(efs_ino_t i,uint32_t c,const uint8_t *p,uint32_t n){(void)i;(void)c;(void)p;(void)n;abort();}
struct unit_span { int x; };
struct unit_ino { uint64_t ino; uint32_t n, cap, prepared_refs, append_prepared; struct unit_span *span; struct unit_ino *next; };
static struct unit_ino *g_units[256];
static pthread_mutex_t g_unit_mu=PTHREAD_MUTEX_INITIALIZER;
static struct unit_ino *unit_find(uint64_t ino,int make){(void)make;struct unit_ino *u=calloc(1,sizeof(*u));u->ino=ino;return g_units[(ino*0x9E3779B97F4A7C15ull)>>56]=u;}
static void pub_release(int s){(void)s;}
static uint32_t data_chunk_size(void){return EFS_CHUNK_SIZE;}
''' + sl('struct efs_append_stage {', '\n};') + ''.join(sl(f) for f in ('static int dcache_run(', 'static void dcache_own_mark(', 'static int dcache_one_run(',
        'static uint64_t *dcache_own_new(', 'static void dcache_own_unused(', 'static void dcache_own_give(',
        'static int dcache_lazy_open(', 'static int dcache_lazy_takes(', 'static void dcache_lazy_settle(',
        'static void dcache_add_range(', 'static int dcache_patch(')) + sl('void efs_client_append_stage_leave(') + \
    sl('void efs_client_append_stage_free(') + sl('int efs_client_append_stage_alloc(') + r'''
/* the write-back worker: real chunk_put_worker and real pool; the patch is the one allocation it may need */
#include "efs/put_ticket.h"
struct wb_batch;
''' + sl('struct chunk_put_job {', '\n};').replace('chunk_put_job', 'wb_job').replace('put_batch', 'wb_batch') + r'''static int latched;
static void wb_error_record_lost(efs_ino_t ino){(void)ino;latched++;}
static int dcache_put_now(efs_ino_t i,uint32_t c,const uint8_t *b,uint32_t l,uint64_t g,uint64_t q,uint32_t e,uint32_t o,uint32_t n,
                          const struct efs_chunk_entry *obs){(void)i;(void)c;(void)b;(void)l;(void)g;(void)q;(void)e;(void)o;(void)n;(void)obs;abort();}
static int steal_and_put(struct wb_job *j){(void)j;return 1;}
/* the real run over the real patch; the load is never reached: the body is cached */
static int dcache_load_and_patch(efs_ino_t i,uint32_t c,uint32_t o,const uint8_t *p,uint32_t n,uint32_t cs){(void)cs;return dcache_patch(i,c,o,p,n);}
''' + sl('static int dcache_try_patch_run(') + r'''
''' + inline_upload(clientw, 'wb_job') + sl('static void *chunk_put_worker(void *arg)\n{').replace('chunk_put_job', 'wb_job') + r'''
static void *held_b[NINO*PIPE],*held_r[64];static int nb,nr;
static void *fill(void *a){(void)a;while((held_b[nb]=efs_buf_alloc(CH)))nb++;while(nr<64&&(held_r[nr]=efs_buf_record_alloc(OWN)))nr++;return NULL;}
static void *job_thread(void *a){chunk_put_worker(a);assert(!efs_buf_credit_self());return NULL;}
/* one write() over several chunks: its put workers spend its one reservation at once, while it waits for them */
static pthread_rwlock_t together=PTHREAD_RWLOCK_INITIALIZER;  /* released at once: macOS has no barrier */
static void *span_thread(void *a){pthread_rwlock_rdlock(&together);pthread_rwlock_unlock(&together);return job_thread(a);}
static void span_at_a_full_pool(void){
 static uint8_t body[SPAN][CH];struct wb_job j[SPAN];pthread_t t[SPAN];char bytes[8]="written";
 struct buf_credit *mine=efs_buf_credit_self();
 assert(!pthread_rwlock_wrlock(&together));
 for(int k=0;k<SPAN;k++){
  cacheds[k].data=body[k];cacheds[k].len=CH;cacheds[k].ci=k;
  memset(&j[k],0,sizeof(j[k]));j[k].ino=7;j[k].ci=k;j[k].offset=(uint64_t)k*CH;j[k].end=j[k].offset+8;j[k].buf=bytes;j[k].credit=mine;
 }
 uint64_t live=g_live,held=g_reserved;latched=0;
 for(int k=0;k<SPAN;k++)assert(!pthread_create(&t[k],NULL,span_thread,&j[k]));
 assert(!pthread_rwlock_unlock(&together));
 for(int k=0;k<SPAN;k++)assert(!pthread_join(t[k],NULL));
 assert(!latched&&g_live==live+SPAN*(uint64_t)OWN&&g_reserved==held-SPAN*(uint64_t)OWN);
 for(int k=0;k<SPAN;k++){assert(j[k].rc==EFS_OK&&!memcmp(body[k],bytes,8));efs_buf_record_free(cacheds[k].own,OWN);cacheds[k].own=NULL;cacheds[k].dirty=0;}
}
static void write_back_at_a_full_pool(void){
 assert(!efs_buf_reserve_request(3*4*(uint64_t)CH,3*EFS_DCACHE_ENTRY_BUDGET));  /* the write() that waits */
 pthread_t t;assert(!pthread_create(&t,NULL,fill,NULL));assert(!pthread_join(t,NULL));
 assert(nr<64&&g_live+g_reserved+OWN>g_hard);
 static uint8_t body[CH];cached.data=body;cached.len=CH;
 struct wb_job j;char bytes[8]="written";
 for(int lent=0;lent<2;lent++){
  memset(&j,0,sizeof(j));j.ino=7;j.end=8;j.buf=bytes;j.credit=lent?efs_buf_credit_self():NULL;latched=0;
  assert(!pthread_create(&t,NULL,job_thread,&j));assert(!pthread_join(t,NULL));
  assert(j.rc==(lent?EFS_OK:EFS_ERR_IO)&&latched==!lent);
  assert(!memcmp(body,lent?bytes:(char[8]){0},8)&&cached.dirty==lent&&!cached.own==!lent);
 }
 while(nb)efs_buf_free(held_b[--nb],CH);
 while(nr)efs_buf_record_free(held_r[--nr],OWN);
 efs_buf_record_free(cached.own,OWN);cached.own=NULL;cached.dirty=0;
 efs_buf_unreserve();assert(!g_live&&!g_reserved);
 assert(!efs_buf_reserve_request(3*4*(uint64_t)CH,3*EFS_DCACHE_ENTRY_BUDGET));
 assert(!pthread_create(&t,NULL,fill,NULL));assert(!pthread_join(t,NULL));
 span_at_a_full_pool();
 while(nb)efs_buf_free(held_b[--nb],CH);
 while(nr)efs_buf_record_free(held_r[--nr],OWN);
 efs_buf_unreserve();assert(!g_live&&!g_reserved);
}
int main(void){
 assert(!setenv("EFS_DCACHE_HARD_BYTES","67108864",1));
 assert(!setenv("EFS_DCACHE_DRAIN_BYTES","33554432",1));
 for(int i=0;i<=NINO;i++)assert(!efs_qlock_init(&stripes[i]));
 /* the append stage, on an empty pool */
 {
  struct efs_append_stage *p;
  assert(efs_client_append_stage_alloc(7,1000,&p)==EFS_OK&&p->count==2&&p->own[0]&&p->own[1]);
  uint64_t had[1]={0};
  struct dcache_ent fresh={0},owns={0};owns.own=had;
  dcache_own_give(&fresh,&p->own[0]);dcache_own_give(&owns,&p->own[1]);
  assert(fresh.own&&!p->own[0]&&owns.own==had&&p->own[1]);
  efs_client_append_stage_free(p);
  assert(g_live==OWN);                      /* only the record an entry took is still charged */
  efs_buf_record_free(fresh.own,OWN);assert(!g_live);
 }
 write_back_at_a_full_pool();
 /* partial parts, each admitted as a write() is, until admission refuses */
 int n=0;
 for(;n<NINO*PIPE;n++){
  if(efs_buf_reserve_request(3*4*(uint64_t)CH,3*EFS_DCACHE_ENTRY_BUDGET))break;
  int i=1+n/PIPE,k=n%PIPE;
  bodies[i][k]=efs_buf_alloc(CH);recs[i][k]=efs_buf_record_alloc(OWN);assert(bodies[i][k]&&recs[i][k]);
  efs_buf_unreserve();ndirty[i]++;
 }
 assert(n>400&&n<NINO*PIPE&&g_live==(uint64_t)n*(CH+OWN)&&g_live<=g_hard);
 /* without a reservation: more parts, then lone records, up to the hard bound and not past it */
 for(;n<NINO*PIPE;n++){
  int i=1+n/PIPE,k=n%PIPE;
  if(!(bodies[i][k]=efs_buf_alloc(CH)))break;
  if(!(recs[i][k]=efs_buf_record_alloc(OWN))){efs_buf_free(bodies[i][k],CH);bodies[i][k]=NULL;break;}
  ndirty[i]++;
 }
 static void *lone[64];int m=0;
 while(m<64&&(lone[m]=efs_buf_record_alloc(OWN)))m++;
 assert(m<64&&g_live<=g_hard&&g_live+OWN>g_hard);
 printf("bound parts=%d lone_records=%d live=%llu hard=%llu\n",n,m,(unsigned long long)g_live,(unsigned long long)g_hard);
 /* the flush still gets its copies */
 void *copy[PIPE];
 efs_buf_drain_enter();
 for(int i=0;i<PIPE;i++){copy[i]=efs_buf_alloc(CH);assert(copy[i]);}
 efs_buf_drain_leave();
 for(int i=0;i<PIPE;i++)efs_buf_free(copy[i],CH);
 /* and a further write() drains, then is admitted */
 run_writers(1);
 assert(results[0]==0&&flushes>=1&&reports>=1&&g_live<g_hard-3*4*(uint64_t)CH);
 while(m)efs_buf_record_free(lone[--m],OWN);
 printf("K474 bound unit PASS\n");
 return 0;
}
'''
# the job carries the reservation across both thread hops
assert 'g_wb.q[g_wb.tail].credit = efs_buf_credit_self();' in ns['csrc'].module('efs_fuse')
assert 'efs_buf_credit_borrow(job.credit);' in ns['csrc'].module('efs_fuse')
assert 'jobs[i].credit = efs_buf_credit_self();' in clientw
with tempfile.TemporaryDirectory(prefix='efs-k474b-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = p.with_suffix('')
    clang = 'clang' in subprocess.run(['cc', '--version'], capture_output=True, text=True).stdout
    subprocess.run(shlex.split('cc') + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                   '-pthread'] + ([] if clang else ['-Wno-tsan']) + ['-I' + str(root), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                   str(p), str(root / 'src/common/common.c'), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(60))

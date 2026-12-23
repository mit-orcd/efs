#!/usr/bin/env python3
"""K474: the own-byte record lives inside the pool's hard bound.

Real bufpool and real fuse_write_admit on the storage model of test_k170_drain_scratch.py. (bound) Partial parts, a
body and its record each, fill the pool: the charge stays within the hard bound, a lone record stops there too, the
flush's copies still come from the drain part, and a further write() drains and is admitted. (append) A record the
append stage took and did not hand to an entry is freed and its charge returned."""
from pathlib import Path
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


code = swap(code, 'static int ndirty[NINO+1]', '''#define OWN (EFS_CHUNK_SIZE / 8)
static void *recs[NINO+1][PIPE];
static int ndirty[NINO+1]''')
code = swap(code, '{nclean[i]--;efs_buf_free(bodies[i][nfreed[i]++],CH);}',
            '{nclean[i]--;efs_buf_record_free(recs[i][nfreed[i]],OWN);efs_buf_free(bodies[i][nfreed[i]++],CH);}')
# the append stage: its real alloc and free, with the unit table reduced to one row
code += '''#define DCACHE_OWN_BYTES OWN
struct dcache_ent { uint64_t *own; int on_dirty; };
static void dcache_note_dirty_bytes(int64_t d){(void)d;}
struct unit_span { int x; };
struct unit_ino { uint64_t ino; uint32_t n, cap, prepared_refs, append_prepared; struct unit_span *span; struct unit_ino *next; };
static struct unit_ino *g_units[256];
static pthread_mutex_t g_unit_mu=PTHREAD_MUTEX_INITIALIZER;
static struct unit_ino *unit_find(uint64_t ino,int make){(void)make;struct unit_ino *u=calloc(1,sizeof(*u));u->ino=ino;return g_units[(ino*0x9E3779B97F4A7C15ull)>>56]=u;}
static void pub_release(int s){(void)s;}
static uint32_t data_chunk_size(void){return EFS_CHUNK_SIZE;}
''' + sl('struct efs_append_stage {', '\n};') + sl('static uint64_t *dcache_own_new(void)') + \
    sl('static void dcache_own_give(struct dcache_ent *e') + sl('void efs_client_append_stage_leave(') + \
    sl('void efs_client_append_stage_free(') + sl('int efs_client_append_stage_alloc(') + r'''
int main(void){
 assert(!setenv("EFS_DCACHE_HARD_BYTES","67108864",1));
 assert(!setenv("EFS_DCACHE_DRAIN_BYTES","33554432",1));
 for(int i=0;i<=NINO;i++)assert(!efs_qlock_init(&stripes[i]));
 /* the append stage, on an empty pool */
 {
  struct efs_append_stage *p;
  assert(efs_client_append_stage_alloc(7,1000,&p)==EFS_OK&&p->count==2&&p->own[0]&&p->own[1]);
  uint64_t had[1]={0};
  struct dcache_ent fresh={0,0},owns={had,0};
  dcache_own_give(&fresh,&p->own[0]);dcache_own_give(&owns,&p->own[1]);
  assert(fresh.own&&!p->own[0]&&owns.own==had&&p->own[1]);
  efs_client_append_stage_free(p);
  assert(g_live==OWN);                      /* only the record an entry took is still charged */
  efs_buf_record_free(fresh.own,OWN);assert(!g_live);
 }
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
with tempfile.TemporaryDirectory(prefix='efs-k474b-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = p.with_suffix('')
    subprocess.run(shlex.split('cc') + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                   '-pthread', '-I' + str(root), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                   str(p), str(root / 'src/common/common.c'), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(60))

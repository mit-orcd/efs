#!/usr/bin/env python3
"""K170: the flush a write() runs itself still answers ENOMEM when the drain headroom is held.

Unit level, not a mounted run. Real bufpool.c; real efs_client_unit_begin/end and the unit table;
real efs_dcache_flush_ino, dcache_flush_ino_pass, efs_dcache_flush_pressure_ino and
dcache_steal_dirty (client/write.c); real fuse_unit_begin, efs_append_flush_report,
append_publish_burst and fuse_stat_errno (efs_fuse). The dirty copy is modelled by its one
allocation; PUT, REPORT, locks and the dirty set are stubs.

Control: with the headroom held, the pressure flush returns the budget status (the writer waits).
Exit 1 while a write() path answers ENOMEM instead (OPEN), 0 when neither of the two does,
2 when the run has not ended after 20 s (a path waits: nothing frees the held headroom).
Run: python3 scripts/evidence/k170/open_flush_probe.py
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import csrc

w = (root / 'src/client/write.c').read_text()
f = csrc.module('efs_fuse')


def fn(src, name):
    m = re.search(r'^(?:static )?(?:int|void|struct unit_ino \*)\s*' + name + r'\([^;]+?\)\n\{', src, re.M)
    assert m, name
    return src[m.start():src.index('\n}', m.end()) + 2] + '\n'


def struct(name):
    a = w.index('struct %s {' % name)
    return w[a:w.index('\n};', a) + 3] + '\n'


# the unit table's own globals, as declared; K171 added its writers and gates
gated = 'g_unit_gates' in w
unit_globals = ''.join(re.search(pat, w, re.M).group(0) + '\n' for pat in (
    (r'^static struct unit_ino \*g_units\[.*$', r'^static pthread_mutex_t g_unit_mu.*$') +
    ((r'^static struct efs_cv g_unit_cv.*$', r'^static unsigned g_unit_sleepers.*$',
      r'^static struct efs_unit_writer \*g_unit_writers.*$', r'^static uint64_t g_unit_writer_seq.*$',
      r'^static struct unit_gate \*g_unit_gates.*$') if gated else (r'^static pthread_cond_t g_unit_cv.*$',)) +
    (r'^static uint64_t g_unit_version.*$',)))
if gated:  # struct efs_unit_writer comes with client_internal.h
    unit_globals = ('#define FUSE_UNIT_GATED (-2147483647-1)\n'
                    'struct unit_gate{struct unit_gate *next;efs_ino_t ino;int up;struct efs_watch watch;};\n' + unit_globals)
writer_arg = ',&unit' if gated else ''
# the append lock: K171 made it a queue that follows its holder
qlock = 'efs_qlock' in f
lock = ('''static struct efs_qlock amu;
static struct efs_qlock *append_mu(efs_ino_t i){(void)i;return &amu;}
''' + fn(f, 'append_lock') if qlock else '''static pthread_mutex_t amu=PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t *append_mu(efs_ino_t i){(void)i;return &amu;}
static int wb_lock_budget_observed(pthread_mutex_t *m,int *a){*a=1;pthread_mutex_lock(m);return EFS_OK;}
''')
# K171's wait scopes, where the tree has them: the real progress.c, so a wait would be a real wait
waits = ('#include "src/client/progress.c"\nuint64_t efs_net_deadline_ms(void){return efs_client_rpc_deadline_ms();}\n'
         if (root / 'src/client/progress.c').exists() else '')
code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "src/client/bufpool.c"
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
#define EFS_METRIC_SCOPE(x)
#define APPEND_MU_N 64
static uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){return 0;}
static uint64_t stats_now_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
static uint32_t data_chunk_size(void){return EFS_CHUNK_SIZE;}
static int virt_kind(efs_ino_t i){(void)i;return 0;}
static int efs_ino_has_unpublished(efs_ino_t i){(void)i;return 1;}
static int efs_wb_sync_ino(efs_ino_t i){(void)i;return EFS_OK;}
static int efs_open_append_burst_note(efs_ino_t i,uint64_t n,...){(void)i;(void)n;return 1;}  /* K171 added the publication's watch */
static void efs_open_append_burst_published(efs_ino_t i,int r,uint64_t n,...){(void)i;(void)r;(void)n;}
static int put_win_wait(efs_ino_t i,unsigned ms){(void)i;(void)ms;return 0;}
struct flush_pipe {int rc;};
static void dcache_ensure(void){}
static int dcache_dirty_cis_of(efs_ino_t i,uint32_t **out){(void)i;*out=calloc(1,sizeof(**out));return 1;}
static int dcache_retire_gone(efs_ino_t i,uint32_t c,int rc){(void)i;(void)c;(void)rc;return 0;}
static void flush_pipe_init(struct flush_pipe *p){p->rc=EFS_OK;}
static int flush_pipe_add(struct flush_pipe *p,efs_ino_t i,uint32_t c,uint8_t *b,uint32_t l,uint64_t bg,uint64_t seq,uint32_t o,uint32_t n,const struct efs_chunk_entry *obs){
 (void)p;(void)i;(void)c;(void)bg;(void)seq;(void)o;(void)n;(void)obs;efs_buf_free(b,l);return EFS_OK;}
static int flush_pipe_drain(struct flush_pipe *p){return p->rc;}
/* The product's copy allocation (dcache_steal_dirty_budgeted): refusal returns the allocator's result. */
static int dcache_steal_dirty_budgeted(efs_ino_t i,uint32_t c,uint8_t **copy,uint32_t *len,uint64_t *bg,uint64_t *seq,uint32_t *o,uint32_t *n,struct efs_chunk_entry *obs,int *have){
 (void)i;(void)c;(void)bg;(void)seq;(void)o;(void)n;(void)obs;(void)have;int rc;
 *copy=efs_buf_alloc_result(EFS_CHUNK_SIZE,&rc);*len=EFS_CHUNK_SIZE;return *copy?1:rc;}
''' + waits + lock + fn(f, 'fuse_stat_errno') + re.search(r'^#define UNIT_BUCKETS.*$', w, re.M).group(0) + '\n' + struct('unit_span') + struct('unit_ino') + unit_globals + fn(w, 'unit_find') + r'''
/* REPORT stub: it published the file, so its units retire. */
int efs_client_report_dirty_ino(efs_ino_t ino,int s){(void)s;pthread_mutex_lock(&g_unit_mu);struct unit_ino *u=unit_find(ino,0);if(u)u->n=0;pthread_mutex_unlock(&g_unit_mu);return EFS_OK;}
''' + ''.join(
    fn(w, n) for n in ( 'unit_range', *(('unit_gated', 'unit_wake') if gated else ()),
                       'efs_client_unit_begin', 'efs_client_unit_end',
                       'dcache_steal_dirty', 'dcache_flush_ino_pass', 'efs_dcache_flush_ino',
                       'efs_dcache_flush_pressure_ino')) + ''.join(
    fn(f, n) for n in ('efs_append_flush_report_run', 'efs_append_flush_report', 'append_publish_burst',
                       'fuse_unit_begin')) + r'''
/* Consecutive 1 MiB writes that start 4096 bytes into a chunk: each shares a chunk with the one
 * before, so the unpublished unit grows until it would pass EFS_PUB_UNIT_MAX and write() flushes. */
static int unaligned_writes(efs_ino_t ino,int *at){
 for(int k=0;k<32;k++){
  uint64_t off=4096+(uint64_t)k*(1u<<20);
  ''' + ('struct efs_unit_writer unit={0};' if gated else '') + r'''
  int rc=fuse_unit_begin(ino,off,1u<<20,0''' + writer_arg + r''');
  if(rc){*at=k+1;return rc;}
  efs_client_unit_end(ino,off,1u<<20''' + writer_arg + r''');
 }
 *at=0;return 0;
}
int main(void){
 static void *held[4096];int n=0,at=0;
 ''' + ('assert(!efs_qlock_init(&amu));' if qlock else '') + r'''
 efs_buf_drain_enter();while((held[n]=efs_buf_alloc(EFS_CHUNK_SIZE))){n++;assert(n<4096);}efs_buf_drain_leave();
 assert(n>0&&efs_dcache_flush_pressure_ino(7)==EFS_ERR_DRAIN_BUDGET); /* control: a budget refusal, waited out */
 int unit=unaligned_writes(42,&at);
 int burst=append_publish_burst(43);int burst_errno=burst?fuse_stat_errno(burst):0;
 printf("held=%d unit_flush: write #%d returns %d; append burst flush: rc=%d, write() returns %d (ENOMEM=%d)\n",
        n,at,unit,burst,burst_errno,-ENOMEM);
 while(n)efs_buf_free(held[--n],EFS_CHUNK_SIZE);
 int again;assert(!unaligned_writes(44,&again)&&!append_publish_burst(45)); /* control: headroom free */
 int open_=unit==-ENOMEM||burst_errno==-ENOMEM;
 puts(open_?"OPEN: a write() path answers ENOMEM while drain scratch is held":"closed: neither path answers ENOMEM");
 return open_;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k170-open-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                   ['-std=gnu11', '-D_GNU_SOURCE', '-w', '-pthread', '-I' + str(root), '-I' + str(root / 'include'),
                    '-I' + str(root / 'src/client'), str(p), '-o', str(p.with_suffix(''))], check=True)
    try:
        sys.exit(subprocess.run([str(p.with_suffix(''))], timeout=20).returncode)
    except subprocess.TimeoutExpired:
        print('waited: no answer after 20 s while drain scratch is held')
        sys.exit(2)

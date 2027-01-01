#!/usr/bin/env python3
"""Execute pressure -> real REPORT completion, including held-unit handling.

Pressure must retain held units without waiting/flushing future writes. A
whole-inode flusher that refuses is supplied, so the old synchronous call
fails this test; K38_FUSE_SOURCE selects that call site for a negative control.
Foreground fsync must still wait/flush before success. Snapshot/PUTs are
adapters, and both production completion entry points execute in this test.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
w=(root/'src/client/write.c').read_text();f=csrc.module('efs_fuse','K38_FUSE_SOURCE')
def fn(s,name):
 m=re.search(r'^(?:static )?(?:int|void) '+name+r'\([^;]+?\)\n\{',s,re.M);assert m,name
 return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
#include <pthread.h>
#include <assert.h>
#include <stdio.h>
#define EFS_ERR_DRAIN_BUDGET -1000
#define EFS_OK 0
static __thread int alloc_scope;
static int efs_buf_pressure_alloc_scope(int v){int prev=alloc_scope;alloc_scope=v;return prev;}
#define FUSE_PRESSURE_CONTENDED 1
#define EFS_ERR_BUSY -13
#define EFS_ERR_IO -1
#define EFS_ERR_STALE -14
#define EFS_ERR_NOMEM -2
#define EFS_ERR_AGAIN -18
#define EFS_ERR_QUOTA -11
#define EFS_WRITE_PIPELINE @PIPE@
#define EFS_CHUNK_SIZE 131072u
static uint32_t geometry=EFS_CHUNK_SIZE;
static uint32_t data_chunk_size(void){return geometry;}
typedef uint64_t efs_ino_t;typedef unsigned efs_node_id_t;
#include <string.h>
struct efs_chunk_entry {int unused;};
struct efs_buf_pressure_waiter { int id; };
struct chunk_put_job {
    efs_ino_t ino; uint32_t ci;
    int pressure_take, take_rc, rc;
    struct efs_buf_pressure_waiter *pressure_owner;
};
struct flush_pipe {int rc; struct chunk_put_job jobs[EFS_WRITE_PIPELINE];};
struct dcache_ent {int dirty,data,own,writer;uint64_t base_gen;};
#define EFS_CHUNK_BASE_UNCOND UINT64_MAX
static struct efs_buf_pressure_waiter waiter;
static struct dcache_ent entry;
static pthread_mutex_t slot=PTHREAD_MUTEX_INITIALIZER;
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci){assert(ino==42 && !ci);return 0;}
static pthread_mutex_t *dcache_mu(uint32_t s){assert(!s);return &slot;}
static struct dcache_ent *dcache_find(uint32_t s,efs_ino_t i,uint32_t c){assert(!s&&i==42&&!c);return &entry;}
static int room,parallel;
static int efs_buf_drain_batch_fits(uint32_t n){assert(n==EFS_WRITE_PIPELINE && alloc_scope);return room;}
static struct efs_buf_pressure_waiter *efs_buf_pressure_self(void){return &waiter;}
static int stolen,drained,reports,fail_at,waits,whole_flushes,held,foreground,whole_fail;static uint64_t deadline;
/* The append lock as a mutex; its queue is test_k171_progress.py's. */
struct efs_qlock {pthread_mutex_t m;};
static int mine; /* held through these: only a holder lets go, and before its scope ends */
static int efs_qlock_trylock(struct efs_qlock *l,uint64_t ino,const char *op){(void)ino;(void)op;if(pthread_mutex_trylock(&l->m))return EFS_ERR_BUSY;mine++;return EFS_OK;}
static void efs_buf_pressure_watch(struct efs_qlock *m,int w){(void)m;(void)w;}
static void efs_buf_pressure_unlock(struct efs_qlock *l){assert(mine>0);mine--;int rc=pthread_mutex_unlock(&l->m);assert(!rc);}
static struct efs_qlock mu={PTHREAD_MUTEX_INITIALIZER};
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static void efs_client_rpc_last_answer(uint32_t *n, uint32_t *s) { *n = 0; *s = 0; } /* K237 */
static int efs_client_rpc_past_deadline(void){return deadline==1;}
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static uint64_t stats_now_ms(void){return 10;}
static uint64_t report_clock_ms(void){return stats_now_ms();}
static uint64_t efs_client_rpc_resolve_budget_ms(void){return 8000;}
static void efs_client_put_settle_kick(void){}
static int unit_wait_idle(efs_ino_t ino){assert(ino==42);waits++;return EFS_OK;}
struct unit_gate{int up;};
static __thread struct unit_gate *t_unit_gate;
struct efs_progress{int unused;};static __thread struct efs_progress *t_bg_report;
static __thread __attribute__((unused)) uint32_t t_run_progress;
static __thread __attribute__((unused)) int t_shape_capped;
static uint32_t t_report_unsized;
static void report_refused_end(efs_ino_t ino, int rc, int foreground) { (void)ino; (void)rc; (void)foreground; } /* D86: the discard, not under test here */
static void unit_gate_raise(struct unit_gate *g,uint64_t i){(void)i;g->up=1;}
static void unit_gate_drop(struct unit_gate *g){g->up=0;(void)t_unit_gate;}
static int efs_dcache_flush_ino(efs_ino_t ino){assert(ino==42);whole_flushes++;return whole_fail?EFS_ERR_BUSY:EFS_OK;}
static int efs_dcache_flush_all(void){whole_flushes++;return EFS_ERR_BUSY;}
struct efs_wait { uint64_t since_ms; };
static int wait_ends;
/* K171: the entry installs a wait scope; here only whether one is installed. */
struct efs_wait_scope { struct efs_wait_scope *prev; int mine; };
static struct efs_wait_scope *scope_now;
static uint64_t scope_end;
static void efs_wait_scope_enter(struct efs_wait_scope *s,uint64_t end){scope_end=end;s->prev=scope_now;s->mine=mine;scope_now=s;}
static void efs_wait_scope_leave(struct efs_wait_scope *s){assert(scope_now==s&&mine==s->mine);scope_now=s->prev;}
static void *efs_wait_current(void){return scope_now;}
static __attribute__((unused)) uint64_t efs_wait_until(struct efs_wait *w,const void *s){(void)w;(void)s;assert(0);return 0;}
static void efs_wait_end(struct efs_wait *w,const void *s){assert(w&&!s);wait_ends++;}
static __attribute__((unused)) int own_wait_expired(struct efs_wait *w){(void)w;assert(0);return 0;}
static __attribute__((unused)) uint64_t unit_change_gen(void){return 0;} /* K237 */
static __attribute__((unused)) int unit_wait_change(uint64_t seen,struct efs_wait *w,int *slept){(void)seen;(void)w;*slept=0;return EFS_OK;}
static __attribute__((unused)) uint64_t efs_client_put_refused(void){return 0;}
static __attribute__((unused)) int efs_client_put_cluster_full(void){return 0;}
static __attribute__((unused)) int efs_client_put_full_since(uint64_t mark){(void)mark;return 0;}
static __attribute__((unused)) int efs_client_session_fenced(void){return 0;}
static uint64_t run_deadline;
static int report_dirty_ino_run(efs_ino_t ino,int sync,uint64_t end,int *resolved,struct efs_wait *applied){assert(!applied==!scope_now);run_deadline=deadline;
assert(ino==42&&sync);(void)end;*resolved=0;reports++;
if(foreground && reports>1){held=0;return EFS_OK;}
/* Carried records committed, but other units remain held by writers. */
held=1;return -18;
}
static void dcache_ensure(void){}
static int dcache_dirty_cis_of(efs_ino_t ino,uint32_t **out){assert(ino==42);*out=malloc(100*sizeof(**out));assert(*out);for(int i=0;i<100;i++)(*out)[i]=i;return 100;}
static void flush_pipe_init(struct flush_pipe*p){memset(p,0,sizeof(*p));}
static int put_pool_run(struct chunk_put_job *j,uint32_t n){
 assert(n==EFS_WRITE_PIPELINE && !parallel && alloc_scope);
 assert(!pthread_mutex_trylock(&slot));pthread_mutex_unlock(&slot);
 parallel++;
 for(uint32_t i=n;i-->0;){
  assert(j[i].ino==42 && j[i].ci==i && j[i].pressure_take && j[i].pressure_owner==&waiter);
  j[i].take_rc=1;
  if(i==0)j[i].take_rc=0; /* raced another taker */
  if(fail_at && fail_at<=4 && i==1)j[i].take_rc=EFS_ERR_DRAIN_BUDGET;
  if(fail_at==2 && i==6)j[i].rc=EFS_ERR_IO;
  if(fail_at==3 && i==3)j[i].take_rc=EFS_ERR_NOMEM;
  if(fail_at>=5 && i==3)j[i].take_rc=EFS_ERR_STALE;
  if(fail_at==4 && i==3){j[i].take_rc=0;j[i].rc=EFS_ERR_BUSY;} /* queue refused */
 }
 return 0;
}
static int dcache_retire_gone(efs_ino_t ino,uint32_t ci,int rc){(void)ino;(void)ci;return rc==EFS_ERR_STALE&&fail_at==6;}
static int dcache_steal_dirty(efs_ino_t ino,uint32_t ci,uint8_t **b,uint32_t*l,uint64_t*bg,uint64_t*seq,uint32_t*end,uint32_t*off,uint32_t*len,struct efs_chunk_entry*obs,int*have){
(void)end;(void)ino;(void)ci;(void)l;(void)bg;(void)seq;(void)off;(void)len;(void)obs;(void)have;
stolen++;if(fail_at==stolen)return EFS_ERR_IO;*b=malloc(1);assert(*b);return 1;}
static int flush_pipe_add(struct flush_pipe*p,efs_ino_t ino,uint32_t ci,uint8_t*b,uint32_t l,uint64_t bg,uint64_t seq,uint32_t end,uint32_t off,uint32_t len,const struct efs_chunk_entry*obs){
(void)end;(void)p;(void)ino;(void)ci;(void)l;(void)bg;(void)seq;(void)off;(void)len;(void)obs;free(b);return 0;}
static int flush_pipe_drain(struct flush_pipe*p){drained++;return p->rc;}
static struct efs_qlock *append_mu(efs_ino_t ino){assert(ino==42);return &mu;}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ({struct efs_qlock *q_=append_mu(i);if(w)efs_buf_pressure_watch(q_,1);int r_=efs_qlock_trylock(q_,i,op);if(!r_&&(w))efs_buf_pressure_watch(q_,0);r_;})
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))

'''+fn(w,'report_dirty_ino_complete')+fn(w,'efs_client_report_dirty_ino')+fn(w,'efs_client_report_pressure_ino')+'static int dcache_truncate_skips(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; } /* K490: not a truncate */\n'+fn(w,'dcache_prepare_pressure')+fn(w,'dcache_flush_ino_pass')+fn(w,'efs_dcache_flush_pressure_ino')+fn(f,'pressure_flush_locked')+fn(f,'fuse_pressure_flush')+r'''
static void reset(void){room=parallel=0;stolen=drained=reports=fail_at=waits=whole_flushes=foreground=wait_ends=0;held=1;whole_fail=1;deadline=200;}
int main(void){
reset();assert(!fuse_pressure_flush(42));assert(stolen==EFS_WRITE_PIPELINE&&drained==1&&reports==1&&deadline==200&&held&&!waits&&!whole_flushes);
assert(!scope_now&&wait_ends==1); /* its REPORT ran in the scope, which is left */
assert(scope_end==200&&run_deadline==200);
/* K171, D64: a drain has no total of its own, though it holds the file's append stripe: the background worker's
 * has no end, a caller's keeps the caller's. */
reset();deadline=0;assert(!fuse_pressure_flush(42)&&reports==1&&!scope_end&&!run_deadline&&!deadline&&!scope_now);
reset();deadline=99999;assert(!fuse_pressure_flush(42)&&scope_end==99999&&run_deadline==99999&&deadline==99999);
reset();assert(!dcache_flush_ino_pass(42,0)&&stolen==100&&drained==1);
reset();fail_at=7;assert(fuse_pressure_flush(42)==EFS_ERR_IO&&stolen==7&&drained==1&&!reports&&deadline==200);
assert(!pthread_mutex_trylock(&mu.m));pthread_mutex_unlock(&mu.m);
reset();pthread_mutex_lock(&mu.m);assert(fuse_pressure_flush(42)==FUSE_PRESSURE_CONTENDED&&!stolen&&!reports&&deadline==200);pthread_mutex_unlock(&mu.m);
reset();deadline=1;assert(fuse_pressure_flush(42)==EFS_ERR_BUSY&&!stolen&&!reports&&deadline==1);
/* An ordinary full overwrite and a budget-constrained cohort use the serial path. */
entry=(struct dcache_ent){.dirty=1,.data=1,.own=1,.base_gen=EFS_CHUNK_BASE_UNCOND};
reset();room=1;assert(!fuse_pressure_flush(42)&&stolen==EFS_WRITE_PIPELINE&&!parallel);
entry.base_gen=0;
geometry=2*EFS_CHUNK_SIZE;
reset();room=1;assert(!fuse_pressure_flush(42)&&stolen==EFS_WRITE_PIPELINE&&!parallel);
geometry=EFS_CHUNK_SIZE;
reset();assert(!fuse_pressure_flush(42)&&stolen==EFS_WRITE_PIPELINE&&!parallel);
/* A partial pressure cohort has a fixed size, regardless of completion order.
 * No recursive full flush. A real failure takes priority over a budget cut. */
reset();room=1;assert(!fuse_pressure_flush(42)&&parallel&&!stolen&&!drained&&reports==1&&!waits&&!whole_flushes);
reset();room=1;fail_at=1;assert(fuse_pressure_flush(42)==EFS_ERR_DRAIN_BUDGET&&parallel&&reports==1);
reset();room=1;fail_at=2;assert(fuse_pressure_flush(42)==EFS_ERR_IO&&parallel&&!reports);
reset();room=1;fail_at=3;assert(fuse_pressure_flush(42)==EFS_ERR_NOMEM&&parallel&&reports==1);
reset();room=1;fail_at=4;assert(fuse_pressure_flush(42)==EFS_ERR_BUSY&&parallel&&!reports);
reset();room=1;fail_at=5;assert(fuse_pressure_flush(42)==EFS_ERR_STALE&&parallel&&!reports);
reset();room=1;fail_at=6;assert(!fuse_pressure_flush(42)&&parallel&&reports==1);
reset();room=1;assert(!dcache_flush_ino_pass(42,0)&&stolen==100&&drained==1&&!parallel);
/* A real fsync still waits and flushes held units before success. */
reset();foreground=1;whole_fail=0;assert(efs_client_report_dirty_ino(42,1)==EFS_OK);
assert(reports==2&&waits==1&&whole_flushes==1&&!held&&deadline==200&&!wait_ends);
/* The same under an entry's scope: each publication's wait is ended. */
reset();foreground=1;whole_fail=0;struct efs_wait_scope s;efs_wait_scope_enter(&s,deadline);
assert(efs_client_report_dirty_ino(42,1)==EFS_OK);efs_wait_scope_leave(&s);
assert(reports==2&&waits==1&&whole_flushes==1&&!held&&deadline==200&&wait_ends==2);
puts("pressure cohort: fixed snapshot, held units retained without recursive full flush, foreground fsync strict, failures/deadline preserve ownership PASS");
}
'''
code=code.replace('@PIPE@',re.search(r'^#define EFS_WRITE_PIPELINE (\d+)',(root/'include/efs/common.h').read_text(),re.M).group(1))
with tempfile.TemporaryDirectory(prefix='efs-pressure-cohort-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=15)

#!/usr/bin/env python3
"""K170: the flush write(), fsync(), close(), fallocate(), utimens() and ftruncate() run waits for cache room;
a refused copy is not answered with ENOMEM or EIO.

Unit level, not a mounted run, on real threads. Real bufpool.c and progress.c; real unit table,
efs_dcache_flush_ino, dcache_flush_ino_pass and dcache_steal_dirty (client/write.c); real
fuse_unit_begin, fuse_append_prepared, append_publish_burst, append_reserve_offset,
the fsync and close paths, ll_fallocate_run, efs_utimens_flush_dirty,
efs_fuse_truncate_ino and efs_fuse_truncate_run,
efs_rc_to_errno, the append stripe, identity take and retry waits and the flush entry (efs_fuse); real
identity admission (client/inode_rpc.c). The dirty copy is modelled by its one allocation; PUT, REPORT,
the dirty set, the append RPCs and slots, the wait for another publication (open.c) and for a unit's
writers are stubs.

Paths: the four write() calls that publish first: unit (a unit past 64 chunks), burst (O_APPEND
periodic publication), reserve (O_APPEND finding unpublished data), sync (O_SYNC and O_DSYNC); and
fsync, close, fallocate, utimens, truncate, which get no deadline from their caller (K171: none of
their own either, so their waits end for lack of progress; truncate 30 s, K510).
Modes, with every drain copy slot held by "other drains":
  <path>:release   a held copy comes back once the writer waits: the write succeeds.
  <path>:deadline  nothing comes back: EAGAIN at the deadline (EIO for sync, fsync and close, whose
                   bytes were accepted), after one armed retry and no poll.
  <path>:malloc    a real allocation failure is not waited for: ENOMEM (reserve, sync, fsync,
                   close: EIO).
  noise            other threads free memory that fits no copy: the pass is not re-run for it.
  transient        a copy is refused twice while room exists and nobody frees: one retry, success.
  admission        an O_APPEND write waiting for room before its reservation holds no identity:
                   creates on other files are admitted by the real window (client/inode_rpc.c), and it
                   reserves once, after the wait.
  handoff          one waiting for another appender's publication of the same file holds none either;
                   handoff_deadline: it ends EAGAIN, nothing sent.
  late             the deadline passes inside a pass that follows a wait: EAGAIN, not EBUSY.
  fence            a fenced session ends the wait with EIO.
  two              two writers hold cache reservations that together leave no copy: both end by
                   their deadline and release.
  two_release      the same, one deadline short: its release admits the other.
K176, a store that refuses as full (the store's answers are stubs): ENOSPC on every path.
  <path>:full      nothing comes back and the store refused during the call: ENOSPC at the deadline.
  <path>:final     the same with the verdict already final: ENOSPC at the deadline.
  <path>:refused   the pass's own PUT is refused: ENOSPC, without a wait.
  <path>:io        the PUT fails with another error under a final verdict: EIO.
  <path>:busy      the PUT ends BUSY (K225: a verdict still asked for): EIO for close() and fsync(), never EBUSY.
  <path>:before    refusals before the call, none during it, no final verdict: as <path>:deadline.
  full_fence       a session fenced by the time the wait ends is not answered ENOSPC (EAGAIN, as before).
  sent_full        a sent O_APPEND reservation whose retry's flush is refused: K171 fences it before
                   the flush, nothing is reserved, ENOSPC.
  sent_full_kept   the same with the fence undelivered: the reservation is outstanding, abandoned, EIO.
Run: python3 tests/test_k170_open_flush.py        (K170_MODES selects)
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout

root = Path(__file__).resolve().parents[1]
w = csrc.module('write')
f = csrc.module('efs_fuse')
r = (root / 'src/client/inode_rpc.c').read_text()
pw = (root / 'src/client/put_window.c').read_text()


def fn(src, name, optional=False):
    m = re.search(r'^(?:static )?(?:int|void|struct unit_ino \*)\s*' + name + r'\([^;]*?\)\s*\{', src, re.M)
    if not m:
        assert optional, name  # optional: a base tree, run as the failing control
        return ''
    return src[m.start():src.index('\n}', m.end()) + 2] + '\n'


def struct(name):
    a = w.index('struct %s {' % name)
    return w[a:w.index('\n};', a) + 3] + '\n'


unit_globals = ''.join(re.search(r'^static [^;=(]*\b' + n + r'\b[^;(]*;.*$', w, re.M)[0] + '\n' for n in (
    'g_units', 'g_unit_mu', 'g_unit_cv', 'g_unit_sleepers', 'g_unit_gen', 'g_unit_writers', 'g_unit_writer_seq',
    'g_unit_gates', 'g_unit_version'))
unit_globals += (re.search(r'^static unsigned g_unit_dead;$', w, re.M) or [''])[0] + '\n'  # absent on a base tree
for pattern in (r'^static uint64_t g_unit_raised;.*$', r'^static __thread uint64_t t_gate_seen;$'):
    unit_globals += (re.search(pattern, w, re.M) or [''])[0] + '\n'
units = (re.search(r'^#define UNIT_BUCKETS.*$', w, re.M)[0] + '\n' + struct('unit_span') + struct('unit_ino') +
         struct('unit_gate') + unit_globals +
         ''.join(fn(w, n) for n in ('unit_find', 'unit_range', 'unit_gated', 'unit_wake')) +
         'static int put_win_open_in(efs_ino_t i,uint32_t a,uint32_t b){(void)i;(void)a;(void)b;assert(0);return 0;}\n'
         'static int unit_empty(efs_ino_t i,const struct unit_span *p){(void)i;(void)p;assert(0);return 0;} /* no dead unit */\n')

# the real identity window every mutation on the mount shares, and the append's take from it
admission = ''.join(fn(r, n) for n in ('opid_seed_locked', 'opid_take_locked', 'opid_begin', 'opid_end',
                                       'efs_client_opid_notify', 'efs_client_append_end', 'opid_try_begin',
                                       'efs_client_append_try_begin'))

product = (re.search(r'^#define FUSE_UNIT_GATED.*$', f, re.M)[0] + '\n' + fn(f, 'fuse_stat_errno') +
           # K171: what the publication wait needs to free a sent identity, and K191's send gate
           ''.join(x + '\n' for x in re.findall(
               r'^(?:struct append_sent \{.*|static void append_release_sent\([^{]*;)$', f, re.M)) +
           ''.join(fn(f, n, True) for n in ('append_lock', 'append_retry_wait', 'append_publication_wait',
                                            'append_identity_take', 'append_release_sent')) +
           fn(r, 'efs_client_rpc_too_late', True) +
           ''.join(fn(w, n) for n in ('efs_client_unit_begin', 'efs_client_unit_end', 'dcache_steal_dirty')) +
           'static int dcache_truncate_skips(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; } /* K490: not a truncate */\n' + fn(w, 'dcache_flush_ino_pass') +
           fn(w, 'dcache_flush_ino_devel', True) + fn(w, 'dcache_flush_owned_pass', True) + fn(w, 'efs_dcache_flush_ino') +
           fn(f, 'efs_append_flush_report_run') + fn(f, 'append_flush_room_run', True) +
           fn(f, 'efs_append_flush_report') + fn(f, 'efs_utimens_flush_dirty') +
           fn(f, 'append_publish_burst') + fn(f, 'append_reserve_offset') +
           fn(f, 'fuse_unit_begin') + fn(f, 'fuse_append_prepared') +
           fn(f, 'fuse_fsync_run', True) + fn(f, 'efs_fuse_fsync_ino') +
           fn(f, 'efs_fuse_flush_ino') +
           fn(f, 'efs_rc_to_errno') + 'void efs_dcache_truncate_scope(int on) { (void)on; }\nvoid efs_dcache_truncate_unread(efs_ino_t i, uint64_t n) { (void)i; (void)n; }\n' + fn(f, 'efs_fuse_truncate_run') + fn(f, 'truncate_same_size_own') + fn(f, 'efs_fuse_truncate_ino') +
           fn(f, 'll_fallocate_run'))

code = r'''
#define LL_REPLACED(req, ino) do { } while (0)
#define LL_REQUEST(q) ((void)0) /* the extend branch is test_k510_truncate_caller.py's */
#include "client_internal.h"
#include "tests/delegation_fixture.h"
__thread uint64_t efs_client_metadata_seq;
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#undef EFS_METRIC_SCOPE
#define EFS_METRIC_SCOPE(x)
#ifndef O_DSYNC
#define O_DSYNC O_SYNC
#endif
static int fail_malloc;
static void *test_malloc(size_t n){return fail_malloc?NULL:malloc(n);}
static pthread_mutex_t ent_mu=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t ent_cv=PTHREAD_COND_INITIALIZER;
static unsigned cond_waits;
static int counted_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *ts){
 pthread_mutex_lock(&ent_mu);cond_waits++;pthread_cond_broadcast(&ent_cv);pthread_mutex_unlock(&ent_mu);
#ifdef __APPLE__
 return pthread_cond_timedwait_relative_np(cv,mu,ts);
#else
 return pthread_cond_timedwait(cv,mu,ts);
#endif
}
#ifdef __APPLE__
#define pthread_cond_timedwait_relative_np counted_wait
#else
#define pthread_cond_timedwait counted_wait
#endif
#define malloc test_malloc
#include "src/client/progress.c"
#include "src/client/bufpool.c"
#undef malloc
#undef pthread_cond_timedwait_relative_np
#undef pthread_cond_timedwait
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
static __thread uint64_t deadline;
static uint64_t stats_now_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
void efs_client_rpc_set_busy_end_ms(uint64_t e){(void)e;}
int efs_client_rpc_past_deadline(void){return deadline&&stats_now_ms()>=deadline;}
static int fenced;
int efs_client_session_fenced(void){return __atomic_load_n(&fenced,__ATOMIC_SEQ_CST);}
void efs_rdcache_trim(void){}
void efs_dcache_trim_metadata(void){}

/* The storage model: one dirty chunk per file until a pass publishes it. */
#define NINO 64
static int dirty[NINO];
static uint64_t puts_done;
static unsigned passes[NINO];
uint64_t efs_dcache_puts_done(void){return __atomic_load_n(&puts_done,__ATOMIC_SEQ_CST);}
static uint32_t data_chunk_size(void){return EFS_CHUNK_SIZE;}
static int virt_kind(efs_ino_t i){(void)i;return 0;}
static int efs_ino_has_unpublished(efs_ino_t i){return dirty[i];}
static int efs_wb_sync_ino(efs_ino_t i){(void)i;return EFS_OK;}
static struct efs_qlock stripes[NINO];
struct efs_qlock *append_mu(efs_ino_t i){return &stripes[i];}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ({struct efs_qlock *q_=append_mu(i);if(w)efs_buf_pressure_watch(q_,1);int r_=efs_qlock_trylock(q_,i,op);if(!r_&&(w))efs_buf_pressure_watch(q_,0);r_;})
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
#define APPEND_MU_N 64
struct flush_pipe {int rc;};
static void dcache_ensure(void){}
#define dcache_prepare_pressure(...) 0 /* foreground flush only */
static int dcache_dirty_cis_of(efs_ino_t i,uint32_t **out){passes[i]++;if(!dirty[i])return 0;*out=calloc(1,sizeof(**out));return 1;}
static int dcache_retire_gone(efs_ino_t i,uint32_t c,int rc){(void)i;(void)c;(void)rc;return 0;}
static int copied;
/* K176's view of the store: `heard` refusals during the call, a `final` verdict, a refused PUT of its own. */
static uint64_t store_refusals;static int store_heard,store_final,put_fails,quiet_during,fence_in_pass;
uint64_t efs_client_put_refused(void){return __atomic_load_n(&store_refusals,__ATOMIC_RELAXED);} /* PUT threads bump it, as in the client */
int efs_client_put_cluster_full(void){return store_final;}
int efs_client_put_full_since(uint64_t mark){return store_heard&&__atomic_load_n(&store_refusals,__ATOMIC_RELAXED)!=mark;}
static void flush_pipe_init(struct flush_pipe *p){p->rc=EFS_OK;}
static __thread int put_win_own;
''' + ''.join(fn(pw, n) for n in ('put_win_own_scope', 'put_win_own_restore', 'put_win_owning')) + r'''
static __thread unsigned own_passes,plain_passes; /* takes this thread ran with and without rule B */
static int park,parked;
static int flush_pipe_add(struct flush_pipe *p,efs_ino_t i,uint32_t c,uint8_t *b,uint32_t l,uint64_t bg,uint64_t seq,uint32_t end,uint32_t o,uint32_t n,const struct efs_chunk_entry *obs){
 (void)end;(void)c;(void)bg;(void)seq;(void)o;(void)n;(void)obs;copied=1;efs_buf_free(b,l);
 if(put_fails){p->rc=put_fails;return EFS_OK;}dirty[i]=0;__atomic_add_fetch(&puts_done,1,__ATOMIC_SEQ_CST);return EFS_OK;}
static pthread_mutex_t stub_mu=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t stub_cv=PTHREAD_COND_INITIALIZER;
/* stub_mu held: sleeps until stub_cv is signalled or the caller's deadline; the caller re-tests. */
static void stub_wait(void){
 if(!deadline){pthread_cond_wait(&stub_cv,&stub_mu);return;}
 uint64_t now=stats_now_ms(),ms=deadline>now?deadline-now:0;struct timespec t;clock_gettime(CLOCK_REALTIME,&t);
 t.tv_sec+=(time_t)(ms/1000);t.tv_nsec+=(long)(ms%1000)*1000000L;if(t.tv_nsec>=1000000000L){t.tv_sec++;t.tv_nsec-=1000000000L;}
 pthread_cond_timedwait(&stub_cv,&stub_mu,&t);}
static unsigned refuse_next;
static __thread uint64_t pass_dl[64],pass_rq[64];static __thread unsigned ndl; /* the RPC deadline, and the request's end, each pass ran under */
static int late;
static int flush_pipe_drain(struct flush_pipe *p){
 /* late: a pass that got its copy runs out the deadline, as a PUT or REPORT wait does */
 if(late&&copied){pthread_mutex_lock(&stub_mu);while(!efs_client_rpc_past_deadline())stub_wait();pthread_mutex_unlock(&stub_mu);p->rc=EFS_ERR_BUSY;}
 return p->rc;}
/* The product's copy allocation (dcache_steal_dirty_budgeted): refusal returns the allocator's result. */
static int dcache_steal_dirty_budgeted(efs_ino_t i,uint32_t c,uint8_t **copy,uint32_t *len,uint64_t *bg,uint64_t *seq,uint32_t *end,uint32_t *o,uint32_t *n,struct efs_chunk_entry *obs,int *have){
 (void)end;(void)i;(void)c;(void)bg;(void)seq;(void)o;(void)n;(void)obs;(void)have;int rc;
 if(ndl<64){pass_rq[ndl]=efs_request_end_ms();pass_dl[ndl++]=deadline;}
 if(put_win_owning())own_passes++;else plain_passes++;
 /* a cancellation point inside the pass, no stub lock held; it polls: macOS can lose a cancel sent as a thread enters pause() */
 if(park){__atomic_store_n(&parked,1,__ATOMIC_SEQ_CST);for(;;){pthread_testcancel();sched_yield();}}
 if(!quiet_during)__atomic_fetch_add(&store_refusals,1,__ATOMIC_RELAXED); /* another drain's PUT is refused while this call runs */
 if(fence_in_pass&&ndl>=2)__atomic_store_n(&fenced,1,__ATOMIC_SEQ_CST); /* after the pass's own fence check */
 if(refuse_next){refuse_next--;return EFS_ERR_DRAIN_BUDGET;}
 *copy=efs_buf_alloc_result(EFS_CHUNK_SIZE,&rc);*len=EFS_CHUNK_SIZE;return *copy?1:rc;}
static int put_win_wait(efs_ino_t i,unsigned ms){(void)i;(void)ms;return 0;}
/* K249's record and further rounds (put_window.c, write.c; test_flush_foreign_put_fail.py): none here, no PUT fails. */
#define EFS_FLUSH_ROUNDS_MS 8000u
struct put_win_flush { int unused; };
static void put_win_flush_begin(struct put_win_flush *r,efs_ino_t i){(void)r;(void)i;}
static __thread efs_ino_t capture_ino; /* one record per call, as the real put_win_flush on its stack */
static int dcache_flush_capture(efs_ino_t i,struct put_win_flush *r){(void)r;capture_ino=i;return EFS_OK;}
static int put_win_flush_next(struct put_win_flush *r,uint32_t *c){(void)r;(void)c;return 0;}
static void put_win_flush_end(struct put_win_flush *r){(void)r;}
static void put_win_flush_done(struct put_win_flush *r,uint32_t c){(void)r;(void)c;}
static void put_win_flush_again(struct put_win_flush *r,uint32_t c){(void)r;(void)c;}
static uint64_t dcache_landed_seq(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
static uint64_t dcache_seq_now(void){return 0;}
static int dcache_flush_ci(efs_ino_t i,uint32_t c,int *t,uint64_t *q){(void)i;(void)c;*t=0;*q=0;return EFS_OK;}
static int put_win_wait_ci(efs_ino_t i,uint32_t c,unsigned ms){(void)i;(void)c;(void)ms;return 0;}
static int put_win_wait_marked(efs_ino_t i,uint32_t c,uint64_t q){(void)i;(void)c;(void)q;return 0;}
/* K171 rule B's owned pass is the product's; its view of the cache is the one dirty chunk of the file. */
static int dcache_own_look(efs_ino_t i,uint32_t c,uint64_t s0,uint64_t need,int force,uint64_t *w){(void)c;(void)s0;(void)need;(void)force;(void)w;return dirty[i]!=0;}
static uint64_t dcache_newest_stored(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
static int cmp_u32(const void *a,const void *b){(void)a;(void)b;return 0;}
static int put_win_flush_keys(struct put_win_flush *r,uint32_t **out){(void)r;return dcache_dirty_cis_of(capture_ino,out);}
''' + units + r'''
/* REPORT stub: it published the file, so its units retire. */
int efs_client_report_dirty_ino(efs_ino_t ino,int s){(void)s;pthread_mutex_lock(&g_unit_mu);struct unit_ino *u=unit_find(ino,0);if(u)u->n=0;pthread_mutex_unlock(&g_unit_mu);return EFS_OK;}

/* The O_APPEND surroundings. */
static int burst_due;
static int efs_open_append_burst_note(efs_ino_t i,uint64_t n,struct efs_watch *pub){(void)i;(void)n;(void)pub;return burst_due;}
static void efs_open_append_burst_published(efs_ino_t i,int r,uint64_t n,struct efs_watch *pub){(void)i;(void)r;(void)n;(void)pub;}
static void efs_open_append_burst_begin(efs_ino_t i,uint64_t n){(void)i;(void)n;}
struct efs_append_stage {efs_ino_t ino;};
static unsigned commits;
int efs_client_append_stage_alloc(efs_ino_t ino,size_t size,struct efs_append_stage **out){(void)size;*out=calloc(1,sizeof(**out));(*out)->ino=ino;return EFS_OK;}
int efs_wb_pending(efs_ino_t ino){(void)ino;return 0;} /* K272: no write-back job is queued here */
int efs_client_append_ahead(efs_ino_t ino,uint64_t end){(void)ino;(void)end;return 0;} /* K273: nothing was appended */
void efs_client_append_staged(efs_ino_t ino,uint64_t end){(void)ino;(void)end;}
int efs_client_append_stage_enter(struct efs_append_stage *p){return dirty[p->ino]?EFS_ERR_AGAIN:EFS_OK;}
void efs_client_append_stage_leave(struct efs_append_stage *p){(void)p;}
void efs_client_append_stage_commit(struct efs_append_stage *p,uint64_t o,const void *b){(void)p;(void)o;(void)b;commits++;}
void efs_client_append_stage_free(struct efs_append_stage *p){free(p);}
void efs_client_stage_unpin(efs_ino_t i){(void)i;}
void efs_client_stage_pin(efs_ino_t i){(void)i;}
struct efs_client g_client;                          /* zeroed: chunk size defaults */
static pthread_mutex_t opid_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t opid_cv=PTHREAD_COND_INITIALIZER,opid_turn_cv=PTHREAD_COND_INITIALIZER;
static void collect_idle_edge(void){}
/* Identities are free in every mode here: an append that slept for one is a failure. */
int efs_client_append_turn_wait(struct efs_append_turn *t,unsigned ms){(void)t;(void)ms;assert(!"identity sleep");return 0;}
/* Another appender's publication, as open.c: seen without waiting, then waited for to the deadline. */
static int publishing_now;static unsigned handoff_waits;
static uint64_t efs_open_append_handoff(efs_ino_t i,int *publishing){(void)i;*publishing=__atomic_load_n(&publishing_now,__ATOMIC_SEQ_CST);return 0;}
static int efs_open_append_published_wait(efs_ino_t i,struct efs_wait *w){(void)i;(void)w;
 pthread_mutex_lock(&stub_mu);handoff_waits++;pthread_cond_broadcast(&stub_cv);
 while(__atomic_load_n(&publishing_now,__ATOMIC_SEQ_CST)&&!efs_client_rpc_past_deadline())stub_wait();
 int rc=__atomic_load_n(&publishing_now,__ATOMIC_SEQ_CST)?EFS_ERR_BUSY:EFS_OK;
 pthread_mutex_unlock(&stub_mu);return rc;}
int efs_client_unit_wait_writers(efs_ino_t i){(void)i;return EFS_OK;} /* no other writer here */
void efs_client_append_reserved(efs_ino_t i,uint64_t e){(void)i;(void)e;}
/* K171 frees an identity it holds before a long wait by fencing it: a fence here means one was held up to the wait. */
static unsigned fences,abandons;static int sent_full,fence_answer=1;
static int append_abandon_identity(efs_ino_t i,uint64_t l,const struct efs_opid_req *q,int b){(void)i;(void)l;(void)q;abandons++;fences+=b!=0;return b?fence_answer:1;}
/* K191: no file here is owed an abandon (test_k191_owed_abandon.py holds the table). */
struct append_owed {int slot;};
static __thread int t_shared_keep;static __thread struct append_owed *t_shared_kept;static __thread uint64_t t_shared_off;
static int append_abandon_owed_wait(efs_ino_t i){(void)i;return EFS_OK;}
static int append_file_taken(efs_ino_t i){(void)i;return 0;}
void efs_client_append_end(int slot);
static __thread struct append_owed owe_rec;
static struct append_owed *append_hold(efs_ino_t i,uint64_t l,const struct efs_opid_req *q,int slot){(void)i;(void)l;(void)q;owe_rec.slot=slot;return &owe_rec;}
static void append_owe(struct append_owed *o){(void)o;}
static void append_owed_settle(struct append_owed *o,int answered){if(answered)efs_client_append_end(o->slot);}
static int append_holder_query(efs_ino_t i,struct efs_msg_append_holders_reply *o){(void)i;(void)o;return EFS_ERR_IO;}
static unsigned probes,reserves;
int efs_client_rpc_append_probe(uint32_t e,efs_ino_t i,uint64_t l,const struct efs_opid_req *q){(void)e;(void)i;(void)l;assert(efs_opid_req_valid(q));probes++;return EFS_OK;}
int efs_client_rpc_append_reserve(uint32_t e,efs_ino_t i,uint64_t l,const struct efs_opid_req *q,uint64_t *end,uint64_t *start,uint64_t *epoch){(void)e;(void)i;assert(efs_opid_req_valid(q));reserves++;
 if(sent_full&&reserves==1){dirty[i]=1;return EFS_ERR_BUSY;} /* sent, not taken; the file has unpublished bytes again */
 *start=0;*end=l;*epoch=1;return EFS_OK;}
int efs_dcache_trace_on(void){return 1;}
static int efs_write_extent_valid(uint64_t o,uint64_t l,uint32_t c){(void)o;(void)l;(void)c;return EFS_OK;}
void efs_rdcache_invalidate(efs_ino_t i,uint32_t c){(void)i;(void)c;}
void efs_client_lock_dir(efs_ino_t i){(void)i;}
void efs_client_unlock_dir(efs_ino_t i){(void)i;}
static int efs_export_get_inode_stub(efs_ino_t i,struct efs_inode *r){(void)i;r->size=0;return 0;}
#define efs_export_get_inode(e,i,r) efs_export_get_inode_stub(i,r)
#define efs_export_set_size(e,i,s) ((void)(s))

/* The fsync path around the flush. */
typedef uint64_t fuse_ino_t;
struct fuse_file_info {int flags;uint64_t fh;};
struct efs_file_handle {int read_only;};
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi){(void)fi;return NULL;}
__thread struct efs_unknown_report efs_last_unknown_report;
int efs_delegation_shared_write_failed(struct fuse_file_info *fi,struct efs_wait_scope *s){(void)fi;(void)s;return 0;}
int efs_client_other_cluster(void){return 0;}
uint64_t efs_delegation_flush_begin(struct fuse_file_info *fi){(void)fi;return 0;}
void efs_delegation_flush_unknown(struct fuse_file_info *fi,uint64_t cookie){(void)fi;(void)cookie;assert(0);}
static efs_ino_t efs_file_ino(struct fuse_file_info *fi,efs_ino_t i){return fi?fi->fh:i;}
int efs_wb_inode_stalled(efs_ino_t i){(void)i;return 0;}
static int efs_file_sync_error(struct fuse_file_info *fi,efs_ino_t i,int s,int rc){(void)fi;(void)i;(void)s;return rc;}
static int efs_file_sync_error_detail(struct fuse_file_info *fi,efs_ino_t i,int s,int rc,int *wb){*wb=0;(void)fi;(void)i;(void)s;return rc;}
int efs_client_data_commit(efs_ino_t i){(void)i;return EFS_OK;}
static void efs_fuse_log_err(const char *op,int rc,fuse_ino_t i,uint64_t o,size_t n,const char *p){(void)op;(void)rc;(void)i;(void)o;(void)n;(void)p;}
/* fallocate around its flush: the range is inside the file, so the flush's result is the answer. */
typedef void *fuse_req_t;
#ifndef FALLOC_FL_KEEP_SIZE /* glibc defines it already */
#define FALLOC_FL_KEEP_SIZE 1
#endif
static fuse_req_t t_req;static int replied;static uint64_t ll_t0;
static void fuse_reply_err(fuse_req_t r,int e){(void)r;replied=e;}
int efs_client_stat_refresh(efs_ino_t i,struct efs_inode *r){r->ino=i;r->mode=0100644;r->size=1u<<30;return EFS_OK;}
int efs_metadata_local(struct efs_metadata_barrier *b,const struct efs_inode *row){(void)b;(void)row;return EFS_OK;}
int efs_client_stat_open(efs_ino_t i,struct efs_inode *r){(void)i;(void)r;return EFS_ERR_IO;}
int efs_client_rpc_getattr(efs_export_id_t e,efs_ino_t i,struct efs_inode *r){(void)e;return efs_client_stat_refresh(i,r);}
int efs_fuse_truncate_ino(fuse_ino_t i,off_t s,struct fuse_file_info *fi);
/* ftruncate(): a handle, no access check; the server's cut is counted. */
struct fuse_ctx {unsigned uid,gid;};
static const struct fuse_ctx *ll_ctx(void){return NULL;}
static int check_access(const struct efs_inode *r,unsigned u,unsigned g,int m){(void)r;(void)u;(void)g;(void)m;return 0;}
/* Permission policy is covered separately; this fixture isolates flush admission. */
static int fuse_kill_privileges(fuse_ino_t i){(void)i;return 0;}
static unsigned truncates;
int efs_client_extend(efs_ino_t i,uint64_t s){(void)i;(void)s;abort();}
int efs_client_truncate(efs_ino_t i,uint64_t s){(void)i;(void)s;truncates++;return EFS_OK;}
int efs_fuse_fsync_ino(fuse_ino_t ino,int isdatasync,struct fuse_file_info *fi);
int append_publish_burst(efs_ino_t ino);
''' + ('static int fuse_fsync_run(fuse_ino_t ino,int isdatasync,struct fuse_file_info *fi,const char *caller);\n'
       if 'fuse_fsync_run' in f else '') + ('''/* No FUSE request here (test_write_budget.py has the interrupt cases). */
static __attribute__((unused)) void fuse_interrupt_watch(void){}
static __attribute__((unused)) int fuse_interrupt_end(int rc){return rc;}
''' if 'fuse_interrupt_watch' in f else '') + admission + product + r'''
/* Every copy slot a drain may take, held by "other drains". */
static void *held[4096];static int nheld;
static void hold_all(void){efs_buf_drain_enter();while((held[nheld]=efs_buf_alloc(EFS_CHUNK_SIZE)))assert(++nheld<4096);efs_buf_drain_leave();assert(nheld>0);}
static void release_all(void){while(nheld)efs_buf_free(held[--nheld],EFS_CHUNK_SIZE);}
static void wait_for_waiter(void){pthread_mutex_lock(&ent_mu);while(!cond_waits)pthread_cond_wait(&ent_cv,&ent_mu);pthread_mutex_unlock(&ent_mu);}
static void *releaser(void *p){(void)p;wait_for_waiter();release_all();return NULL;}
static int noise_stop;static unsigned noise_frees;
/* Reads on a busy mount: buffers taken above the drain limit and given back; no copy slot opens. */
static void *noise(void *p){(void)p;while(!__atomic_load_n(&noise_stop,__ATOMIC_SEQ_CST)){void *b=efs_buf_alloc_read(EFS_CHUNK_SIZE);assert(b);efs_buf_free(b,EFS_CHUNK_SIZE);noise_frees++;}return NULL;}
static void *fencer(void *p){(void)p;wait_for_waiter();__atomic_store_n(&fenced,1,__ATOMIC_SEQ_CST);efs_buf_pressure_progress();return NULL;}

/* One write() of the path, on file ino, as the FUSE entry runs it: a deadline and a wait scope.
 * Returns 0 for success or the negative errno. */
static int do_write(const char *path,efs_ino_t ino,uint64_t budget_ms,uint64_t *took){
 struct fuse_file_info fi={0,ino};
 uint64_t t0=stats_now_ms();int rc;
 own_passes=plain_passes=0;
 if(!strcmp(path,"unit")){
  /* 63 dirty chunks in one unit already: the next overlapping write would pass 64. */
  struct efs_unit_writer first={0};
  assert(!efs_client_unit_begin(ino,0,(uint64_t)EFS_PUB_UNIT_MAX*EFS_CHUNK_SIZE,&first));
  efs_client_unit_end(ino,0,(uint64_t)EFS_PUB_UNIT_MAX*EFS_CHUNK_SIZE,&first);
 }
 dirty[ino]=strcmp(path,"clean")!=0; /* clean: an append with nothing to publish first */
 /* budget 0: as FUSE calls fsync, close, fallocate and utimens, with no deadline or scope of theirs. */
 deadline=budget_ms?t0+budget_ms:0;
 struct efs_wait_scope sc;if(budget_ms)efs_wait_scope_enter(&sc,deadline);
 if(!strcmp(path,"unit")){
  struct efs_unit_writer wr={0};uint64_t off=(uint64_t)(EFS_PUB_UNIT_MAX-1)*EFS_CHUNK_SIZE;
  rc=fuse_unit_begin(ino,off,2*EFS_CHUNK_SIZE,&wr);
  if(!rc)efs_client_unit_end(ino,off,2*EFS_CHUNK_SIZE,&wr);
 }
 else if(!strcmp(path,"burst")||!strcmp(path,"reserve")||!strcmp(path,"clean")){
  burst_due=!strcmp(path,"burst");
  rc=fuse_append_prepared(ino,"x",1);
  if(rc==1)rc=0;
 }else if(!strcmp(path,"sync")||!strcmp(path,"dsync")){
  fi.flags=path[0]=='s'?O_SYNC:O_DSYNC;
  /* efs_fuse_sync_write_result returns this when it fails (D93, test_write_budget.py); the sync itself: */
  rc=fuse_fsync_run(0,path[0]=='d',&fi,"o_sync");
 }else if(!strcmp(path,"fsync"))rc=efs_fuse_fsync_ino(0,0,&fi);
 else if(!strcmp(path,"close"))rc=efs_fuse_flush_ino(0,&fi);
 else if(!strcmp(path,"truncate"))rc=efs_fuse_truncate_ino(ino,0,&fi);
 else if(!strcmp(path,"utimens"))rc=efs_rc_to_errno(efs_utimens_flush_dirty(ino)); /* as namespace.c */
 else if(!strcmp(path,"fallocate")){ll_fallocate_run(NULL,ino,0,0,1,&fi);rc=-replied;}
 else assert(!"path");
 if(budget_ms)efs_wait_scope_leave(&sc);else assert(!deadline);
 *took=stats_now_ms()-t0;
 assert(!efs_buf_pressure_alloc_active()&&!efs_wait_current());
 /* K171 rule B: close(), fsync() and an O_SYNC write() take their own copies, every other caller does not, and the
  * choice does not stay on the thread. */
 int own=!strcmp(path,"close")||!strcmp(path,"fsync")||!strcmp(path,"sync")||!strcmp(path,"dsync");
 assert(own?!plain_passes:!own_passes);assert(!put_win_owning());
 assert(efs_qlock_trylock(&stripes[ino],ino,"test")==EFS_OK);efs_qlock_unlock(&stripes[ino]);
 return rc;
}
static void no_waiter_left(void){assert(!g_pressure_waiters&&!g_pressure_nwaiters);}
static unsigned identities_live(void){unsigned n=0;pthread_mutex_lock(&opid_mu);for(int i=0;i<EFS_OPID_INFLIGHT;i++)n+=!!g_client.opid_inflight[i];pthread_mutex_unlock(&opid_mu);return n;}
/* Creates on other files, as the mount issues them: each takes an identity and ends it. Twice the
 * window, so one identity held throughout refuses before the end. */
static unsigned creates_admitted(void){
 unsigned n=0;
 for(;n<2*EFS_OPID_REPLY_CACHE;n++){struct efs_opid_req q;deadline=stats_now_ms()+100;int slot=opid_begin(&q);if(slot<0)break;opid_end(slot);}
 deadline=0;return n;
}
struct appender {const char *path;uint64_t budget,took;int rc;};
static void cancel_seen(void *p){*(int *)p=put_win_owning();}
static int owning_after_cancel=-1;
static void *cancelled_close(void *p){(void)p;uint64_t took;pthread_cleanup_push(cancel_seen,&owning_after_cancel);(void)do_write("close",3,0,&took);pthread_cleanup_pop(0);return NULL;}
static void *appending(void *p){struct appender *me=p;me->rc=do_write(me->path,3,me->budget,&me->took);return NULL;}

#define RESERVE (64*EFS_CHUNK_SIZE)
/* "ended by its deadline": loose, for a loaded or sanitized host */
#define LATE_MS 5000
static pthread_mutex_t start_mu=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t start_cv=PTHREAD_COND_INITIALIZER;static int reserved,go;
struct writer {efs_ino_t ino;uint64_t budget,took;int rc;};
static void *reserving_writer(void *p){
 struct writer *me=p;
 assert(!efs_buf_reserve(RESERVE));                 /* as fuse_write_admit */
 pthread_mutex_lock(&start_mu);reserved++;pthread_cond_broadcast(&start_cv);while(!go)pthread_cond_wait(&start_cv,&start_mu);pthread_mutex_unlock(&start_mu);
 me->rc=do_write("unit",me->ino,me->budget,&me->took);
 efs_buf_unreserve();                               /* as efs_fuse_write_run, whatever the result */
 return NULL;
}
int main(int argc,char **argv){
 assert(argc==2);
 assert(!setenv("EFS_DCACHE_HARD_BYTES","67108864",1));
 assert(!setenv("EFS_DCACHE_DRAIN_BYTES","33554432",1));
 for(int i=0;i<NINO;i++)assert(efs_qlock_init(&stripes[i])==EFS_OK);
 pthread_mutex_init(&g_client.idx_mu,NULL);
 char path[16];const char *mode=strchr(argv[1],':');uint64_t took;
 if(mode){
  snprintf(path,sizeof(path),"%.*s",(int)(mode-argv[1]),argv[1]);mode++;
  int sync=!strcmp(path,"sync")||!strcmp(path,"dsync");
  int eio=sync||!strcmp(path,"fsync")||!strcmp(path,"close"); /* accepted bytes: a failed sync */
  int entry=!strcmp(path,"fsync")||!strcmp(path,"close")||!strcmp(path,"utimens")||!strcmp(path,"fallocate")||!strcmp(path,"truncate");
  /* the deadline the entry gives itself when its caller has none: K171, only truncate's */
  int trunc=!strcmp(path,"truncate");
  if(!strcmp(mode,"release")){
   hold_all();pthread_t t;assert(!pthread_create(&t,NULL,releaser,NULL));
   /* a writer that never waits (the base) must not leave the releaser asleep */
   uint64_t t0=stats_now_ms();
   /* K510: truncate has no clock of its own. Its request's end (the ll handler's LL_REQUEST, entered here) bounds it. */
   struct efs_request_end rq={0};uint64_t req_before=efs_wait_now_ms(),req_end=0;
   if(trunc){efs_request_end_enter(&rq);req_end=efs_request_end_ms();}
   int rc=do_write(path,3,entry?0:5000,&took);
   printf("%s rc=%d took_ms=%llu passes=%u cond_waits=%u\n",argv[1],rc,(unsigned long long)took,passes[3],cond_waits);fflush(stdout);
   assert(rc==0&&took<5000&&!dirty[3]);
   assert(!pthread_join(t,NULL));assert(passes[3]<=4);
   assert(ndl>=2);
   if(trunc){
    /* the request's end is entry time + the 30 s budget B; each pass ran under exactly that end, never later */
    assert(req_end>=req_before+EFS_WAIT_B_MS&&req_end<=efs_wait_now_ms()+EFS_WAIT_B_MS);   /* was: entry + 8 s (K171) */
    assert(pass_rq[0]==req_end);                      /* the pass runs under its request's end (was: entry + 8 s) */
    for(unsigned i=0;i<ndl;i++)assert(pass_rq[i]==req_end&&(!pass_dl[i]||pass_dl[i]==req_end)); /* and sets no bound of its own */
    efs_request_end_leave(&rq);efs_client_rpc_set_deadline_ms(0);
   }else
    assert(!entry?pass_dl[0]>t0:!pass_dl[0]);  /* a write's caller ceiling; fsync, close, utimens, fallocate: none */
   assert(truncates==(unsigned)trunc);
   for(unsigned i=1;i<ndl;i++)assert(pass_dl[i]==pass_dl[0]);
  }else if(!strcmp(mode,"deadline")){
   hold_all();
   int rc=do_write(path,3,200,&took);
   printf("%s rc=%d took_ms=%llu passes=%u cond_waits=%u\n",argv[1],rc,(unsigned long long)took,passes[3],cond_waits);fflush(stdout);
   assert(rc==(eio?-EIO:-EAGAIN)&&took>=200&&took<200+LATE_MS&&dirty[3]);
   assert(passes[3]==2&&cond_waits>=1&&cond_waits<=2); /* one armed retry, one wait: no poll */
   assert(!truncates);                              /* the file is not cut */
   release_all();
  }else if(!strcmp(mode,"full")||!strcmp(mode,"final")){
   if(mode[1]=='u')store_heard=1;else store_final=1;
   hold_all();
   int rc=do_write(path,3,200,&took);
   printf("%s rc=%d took_ms=%llu passes=%u\n",argv[1],rc,(unsigned long long)took,passes[3]);fflush(stdout);
   assert(rc==-ENOSPC&&took>=200&&took<200+LATE_MS&&dirty[3]&&!truncates);
   release_all();
  }else if(!strcmp(mode,"refused")){
   put_fails=EFS_ERR_QUOTA;
   int rc=do_write(path,3,5000,&took);
   printf("%s rc=%d took_ms=%llu cond_waits=%u\n",argv[1],rc,(unsigned long long)took,cond_waits);fflush(stdout);
   assert(rc==-ENOSPC&&took<5000&&dirty[3]&&!cond_waits&&!truncates&&!reserves&&!abandons);
  }else if(!strcmp(mode,"io")){
   /* a full store does not rename another error */
   store_final=1;put_fails=EFS_ERR_IO;
   int rc=do_write(path,3,5000,&took);
   printf("%s rc=%d took_ms=%llu\n",argv[1],rc,(unsigned long long)took);fflush(stdout);
   assert(rc==-EIO&&took<5000&&dirty[3]&&!truncates);
  }else if(!strcmp(mode,"busy")){
   /* K225: a flush that ends BUSY (a verdict asked for until its deadline) is EIO for close() and fsync(), never EBUSY */
   store_final=1;put_fails=EFS_ERR_BUSY;
   int rc=do_write(path,3,5000,&took);
   printf("%s rc=%d took_ms=%llu\n",argv[1],rc,(unsigned long long)took);fflush(stdout);
   assert(rc==-EIO&&dirty[3]&&!truncates);
  }else if(!strcmp(mode,"before")){
   /* refusals before the call began, none during it, no final verdict: as any starved flush */
   store_heard=1;store_refusals=7;quiet_during=1;hold_all();
   int rc=do_write(path,3,200,&took);
   printf("%s rc=%d took_ms=%llu\n",argv[1],rc,(unsigned long long)took);fflush(stdout);
   assert(rc==(eio?-EIO:-EAGAIN)&&took>=200&&took<200+LATE_MS&&dirty[3]);
   release_all();
  }else if(!strcmp(mode,"malloc")){
   fail_malloc=1;                                   /* the pool's first slab */
   int rc=do_write(path,3,5000,&took);
   printf("%s rc=%d took_ms=%llu cond_waits=%u\n",argv[1],rc,(unsigned long long)took,cond_waits);fflush(stdout);
   assert(rc==(eio||!strcmp(path,"reserve")?-EIO:-ENOMEM)&&!cond_waits);
  }else assert(!"mode");
 }else if(!strcmp(argv[1],"noise")){
  /* Other threads free memory all through the wait, and none of it fits a copy: no re-run. */
  hold_all();pthread_t t;assert(!pthread_create(&t,NULL,noise,NULL));
  int rc=do_write("unit",3,200,&took);
  __atomic_store_n(&noise_stop,1,__ATOMIC_SEQ_CST);assert(!pthread_join(t,NULL));
  printf("noise rc=%d took_ms=%llu passes=%u frees=%u\n",rc,(unsigned long long)took,passes[3],noise_frees);fflush(stdout);
  assert(rc==-EAGAIN&&took>=200&&took<200+LATE_MS&&noise_frees>10&&passes[3]<=3);
  release_all();
 }else if(!strcmp(argv[1],"transient")){
  efs_buf_free(efs_buf_alloc(EFS_CHUNK_SIZE),EFS_CHUNK_SIZE); /* the pool is up and empty */
  refuse_next=2;
  int rc=do_write("unit",3,5000,&took);
  printf("transient rc=%d took_ms=%llu passes=%u cond_waits=%u\n",rc,(unsigned long long)took,passes[3],cond_waits);fflush(stdout);
  assert(rc==0&&took<5000&&passes[3]==3&&!cond_waits);
 }else if(!strcmp(argv[1],"late")){
  refuse_next=1;late=1;
  /* utimens: write()'s unit path answers a BUSY with EAGAIN by itself (K171) */
  int rc=do_write("utimens",3,200,&took);
  printf("late rc=%d took_ms=%llu passes=%u\n",rc,(unsigned long long)took,passes[3]);fflush(stdout);
  assert(rc==-EAGAIN&&took>=200&&took<200+LATE_MS&&passes[3]==2);
 }else if(!strncmp(argv[1],"sent_full",9)){
  /* The reserve went out and was answered BUSY; the flush before the retry is refused as full. K171
   * fences the identity first. A clean fence: no reservation exists, so the full store's ENOSPC. An
   * undelivered one (_kept): the outcome handling of a sent reservation runs, abandoned, EIO. */
  int kept=argv[1][9]!=0;fence_answer=!kept;
  sent_full=1;put_fails=EFS_ERR_QUOTA;
  int rc=do_write("clean",3,5000,&took);
  printf("%s rc=%d reserves=%u abandons=%u fences=%u commits=%u\n",argv[1],rc,reserves,abandons,fences,commits);fflush(stdout);
  assert(rc==(kept?-EIO:-ENOSPC)&&reserves==1&&fences==1&&abandons==1u+kept&&!commits&&dirty[3]);
 }else if(!strcmp(argv[1],"full_fence")){
  store_final=1;fence_in_pass=1;hold_all();
  int rc=do_write("unit",3,200,&took);
  printf("full_fence rc=%d took_ms=%llu\n",rc,(unsigned long long)took);fflush(stdout);
  assert(rc==-EAGAIN&&took>=200&&took<200+LATE_MS&&fenced);
  release_all();
 }else if(!strcmp(argv[1],"fence")){
  hold_all();pthread_t t;assert(!pthread_create(&t,NULL,fencer,NULL));
  int rc=do_write("unit",3,5000,&took);
  printf("fence rc=%d took_ms=%llu\n",rc,(unsigned long long)took);fflush(stdout);
  assert(rc==-EIO&&took<5000);assert(!pthread_join(t,NULL));
 }else if(!strcmp(argv[1],"own_next")){
  /* one thread: a close(), then a truncate() and an append on it keep the old flush (do_write asserts each) */
  assert(!do_write("close",3,0,&took)&&own_passes);
  assert(!do_write("truncate",3,0,&took)&&plain_passes);
  assert(!do_write("fsync",3,0,&took)&&own_passes);
  assert(!do_write("utimens",3,0,&took)&&plain_passes);
 }else if(!strcmp(argv[1],"own_cancel")){
  /* a close() cancelled inside its flush leaves the choice off the thread; the process ends with the stripe held */
  park=1;pthread_t t;assert(!pthread_create(&t,NULL,cancelled_close,NULL));
  while(!__atomic_load_n(&parked,__ATOMIC_SEQ_CST))sched_yield();assert(!pthread_cancel(t));void *res;assert(!pthread_join(t,&res));
  printf("own_cancel owning_after=%d\n",owning_after_cancel);fflush(stdout);
  assert(res==PTHREAD_CANCELED&&owning_after_cancel==0);
  _exit(0);
 }else if(!strcmp(argv[1],"admission")){
  /* An O_APPEND write waits for room before its reservation: the mount's other mutations go on. */
  hold_all();struct appender a={"reserve",10000,0,1};pthread_t t;assert(!pthread_create(&t,NULL,appending,&a));
  wait_for_waiter();
  unsigned n=creates_admitted(),live=identities_live();
  release_all();assert(!pthread_join(t,NULL));
  printf("admission creates=%u live_during_wait=%u rc=%d probes=%u reserves=%u\n",n,live,a.rc,probes,reserves);fflush(stdout);
  assert(n==2*EFS_OPID_REPLY_CACHE&&!live&&a.rc==0&&!probes&&reserves==1&&!fences);
 }else if(!strcmp(argv[1],"handoff")||!strcmp(argv[1],"handoff_deadline")){
  /* Another appender's publication is running (it may be waiting for room): this one waits for it
   * without an identity, and takes one only to reserve. */
  int ends=!argv[1][7];
  publishing_now=1;struct appender a={"clean",ends?10000u:300u,0,1};pthread_t t;assert(!pthread_create(&t,NULL,appending,&a));
  pthread_mutex_lock(&stub_mu);while(!handoff_waits)pthread_cond_wait(&stub_cv,&stub_mu);pthread_mutex_unlock(&stub_mu);
  unsigned n=creates_admitted(),live=identities_live();
  if(ends){pthread_mutex_lock(&stub_mu);__atomic_store_n(&publishing_now,0,__ATOMIC_SEQ_CST);pthread_cond_broadcast(&stub_cv);pthread_mutex_unlock(&stub_mu);}
  assert(!pthread_join(t,NULL));
  printf("%s creates=%u live_during_wait=%u rc=%d took_ms=%llu probes=%u reserves=%u\n",argv[1],n,live,a.rc,(unsigned long long)a.took,probes,reserves);fflush(stdout);
  assert(n==2*EFS_OPID_REPLY_CACHE&&!live&&!probes&&!fences);
  if(ends)assert(a.rc==0&&reserves==1);else assert(a.rc==-EAGAIN&&a.took>=300&&a.took<300+LATE_MS&&!reserves);
 }else if(!strcmp(argv[1],"two")||!strcmp(argv[1],"two_release")){
  int staggered=argv[1][3]=='_';
  struct writer a={3,300,0,1},b={4,staggered?10000u:300u,0,1};
  pthread_t ta,tb;
  assert(!pthread_create(&ta,NULL,reserving_writer,&a));assert(!pthread_create(&tb,NULL,reserving_writer,&b));
  pthread_mutex_lock(&start_mu);while(reserved<2)pthread_cond_wait(&start_cv,&start_mu);pthread_mutex_unlock(&start_mu);
  /* Other drains take what is left: with both reservations standing no copy fits; without one, one does. */
  hold_all();
  pthread_mutex_lock(&start_mu);go=1;pthread_cond_broadcast(&start_cv);pthread_mutex_unlock(&start_mu);
  assert(!pthread_join(ta,NULL));assert(!pthread_join(tb,NULL));
  printf("%s a rc=%d took_ms=%llu passes=%u; b rc=%d took_ms=%llu passes=%u\n",argv[1],a.rc,(unsigned long long)a.took,passes[3],b.rc,(unsigned long long)b.took,passes[4]);fflush(stdout);
  assert(g_reserved==0);
  assert(passes[3]<=8&&passes[4]<=8);               /* no ping-pong: a loop would run hundreds in 300 ms */
  assert(a.took<a.budget+LATE_MS&&(staggered||b.took<b.budget+LATE_MS));
  if(staggered)assert(a.rc==-EAGAIN&&a.took>=300&&b.rc==0&&b.took>=250&&b.took<b.budget);
  else {assert((a.rc==-EAGAIN||b.rc==-EAGAIN)&&(a.rc==0||a.rc==-EAGAIN)&&(b.rc==0||b.rc==-EAGAIN));}
  release_all();
 }else assert(!"mode");
 no_waiter_left();
 assert(!identities_live());
 return 0;
}
'''

modes = os.environ.get('K170_MODES', ' '.join(
    '%s:%s' % (p, m) for p in ('unit', 'burst', 'reserve', 'sync', 'dsync', 'fsync', 'close', 'fallocate', 'utimens', 'truncate')
    for m in ('release', 'deadline', 'malloc', 'full', 'final', 'refused', 'io', 'before')
) + ' close:busy fsync:busy noise transient own_next own_cancel late fence full_fence sent_full sent_full_kept admission handoff handoff_deadline two two_release').split()
cc = shlex.split(os.environ.get('CC', 'cc'))
clang = 'clang' in subprocess.run(cc + ['--version'], capture_output=True, text=True).stdout
with tempfile.TemporaryDirectory(prefix='efs-k170-open-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(cc + ['-std=gnu11', '-D_GNU_SOURCE', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
                         '-Wno-unused-function', '-Wno-unused-variable', '-Wno-misleading-indentation',
                         '-pthread'] + ([] if clang else ['-Wno-clobbered', '-Wno-tsan']) + cflags() +
                   ['-I' + str(root), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), str(root / 'src/sim/opid.c'), '-o', str(p.with_suffix(''))], check=True)
    failed = []
    for mode in modes:
        try:
            rc = subprocess.run(wrap() + [str(p.with_suffix('')), mode], timeout=timeout(30)).returncode
        except subprocess.TimeoutExpired:
            rc = 'timeout'
        if rc:
            failed.append('%s=%s' % (mode, rc))
if failed:
    raise SystemExit('K170 open flush FAIL: ' + ' '.join(failed))
print('K170 open flush PASS: a flush refused cache room waits for it inside its one deadline, holding no identity; '
      'ENOSPC where the store refuses as full')

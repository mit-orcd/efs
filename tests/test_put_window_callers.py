#!/usr/bin/env python3
"""Every exit of a flusher closes the PUT window it opened.

The flusher functions are cut out of src/client/write.c and compiled with the
REAL src/client/put_window.c; the cache, the PUT and the RPCs are stubs.
put_win_open/put_win_close are counted by wrappers around the real ones.
Each close also asks for the file's REPORT (K201), but a gone inode's direct flush.
fail also: after a byte of the chunk was given up (D71), the next PUT of a re-dirtied copy carries nothing at or past it.
Usage: test_put_window_callers.py [scenario ...]   (default: all)
Scenarios: ok fail retired drain nomem fetch fetch_retired mixed retry exits marked
After each: put_win_wait(ino, 0) == 0 (no window left) and opens == closes.
exits (K249): the real entry-set capture (dcache_flush_capture) and every failure exit of a flusher (take: base alloc,
base fetch, fault hold; keep after a failed PUT; slot: base alloc, base fetch, PUT): put_win_failed exactly once,
before the window closes, with the chunk dirty again or its shard mutex held; a flush record that captured the chunk
pops it once; one still capturing takes it into its set; another inode's record gets nothing; a chunk taken between
the capture's first window pass and its dirty scan is in the set (the second pass); a pipeline PUT failure that a
newer REPORT covers, landing after dcache_flush_complete's unlocked test, is no error (K251, tested under the lock).
marked (K249; exits runs it too): the window a take (steal, slot flush) opens carries the snapshot's sequence, and the real dcache_put_now
wrapper marks it when the PUT returns OK. Probed with the real put_win_wait_marked under a deadline already past (it
returns at once): during the upload an unmarked window of that sequence is open; after the slot PUT returned OK and
before its close it is marked.
Compiled for real: dcache_steal_dirty_budgeted, dcache_flush_slot_inner_budgeted, dcache_put_now (the wrapper),
dcache_flush_keep, dcache_flush_complete, dcache_flush_capture, the flush_pipe functions and the helpers listed below,
with put_window.c and progress.c. Stubbed: dcache_put_now_budgeted (the upload), put_pool_run, the cache's lookups,
the dirty list, pins, allocator and RPCs.
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_build import build_harness  # noqa: E402
from sanitize_env import cflags, timeout, wrap  # noqa: E402

root = Path(__file__).resolve().parents[1]
write = Path(os.environ.get('WRITER_TEST_SOURCE', root / 'src/client/write.c')).read_text()
put_window = os.environ.get('PUT_WINDOW_SOURCE', str(root / 'src/client/put_window.c'))
SCENARIOS = ['ok', 'fail', 'retired', 'drain', 'nomem', 'fetch', 'fetch_retired', 'mixed', 'retry', 'exits']


def function(name):
    m = re.search(r'^(?:static )?[^\n;]*\b' + name + r'\([^;]+?\)\n\{', write, re.M)
    if not m:
        raise RuntimeError(name)
    return write[m.start():write.index('\n}', m.end()) + 2]


def function_if(name):
    try:
        return function(name)
    except RuntimeError:
        return ''  # not in this source (devel has no K403 discard)

def block(start):
    a = write.index(start)
    return write[a:write.index('\n};', a) + 3]


REG = '\n'.join(['#define WB_ERROR_BUCKETS 256', block('struct wb_inode_error {'), block('struct efs_wb_description {'),
    'static pthread_mutex_t g_wb_error_mu = PTHREAD_MUTEX_INITIALIZER;', 'static struct wb_inode_error *g_wb_errors[WB_ERROR_BUCKETS];'] + [function_if(n) for n in ['dcache_newer_dirt','wb_error_get','wb_error_retire','efs_wb_description_open','efs_wb_description_close','efs_wb_description_sync','efs_wb_inode_stalled','wb_error_record_add','wb_error_record_lost','wb_error_record_resolve','wb_error_discarded','dcache_owed_mark','dcache_owed_clear_locked']])


source = r'''
#include "client_internal.h"
static uint64_t g_puts_done;
#include "put_window.h"
void efs_buf_pressure_progress(void){}
void efs_buf_pressure_renew(void){}
#include "efs/writer_state.h"
#include "efs/put_ticket.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <errno.h>
#define BASE_STEP(rc, call) ((rc) = (call)) /* K171: its deadline is not looked at here */
#define DCACHE_NR 32
#define DTRACE(...) ((void)0)
#define CS EFS_MIN_CHUNK_SIZE
#define DCACHE_SHARDS 1
''' + block('struct dcache_ent {') + '\n' + block('struct put_batch {') + '\n' + block('struct chunk_put_job {') + r'''
static struct { struct dcache_ent e[1]; pthread_mutex_t shard[1]; struct dcache_ent *dirty_head[1]; } g_dcache={
    .shard={PTHREAD_MUTEX_INITIALIZER}};
#define MU (&g_dcache.shard[0]) /* the one shard's mutex */
static pthread_mutex_t io=PTHREAD_MUTEX_INITIALIZER;
/* counted wrappers around the real put_window.c */
static unsigned opens, closes;
static unsigned releases, retire_checks, drops;
static int expect_completion, expect_dirty, expect_retired;
static unsigned release_before;
struct efs_client g_client;
static int open_fails;
static uint64_t net_deadline; /* marked: 1, long past, while a probe looks */
uint64_t efs_net_deadline_ms(void) { return net_deadline; } /* progress.c */
static int probe_marks;
static unsigned probes;
static uint64_t slot_ok_seq; /* the slot PUT of this sequence returned OK; its window is marked by its close */
/* 0: no unmarked window of (1, 0, seq); else one is open (the wait ends at once on the past deadline). */
static int unmarked(uint64_t seq) { net_deadline=1;int r=put_win_wait_marked(1,0,seq);net_deadline=0;probes++;return r; }
static void probe_open(uint64_t seq) {
    if(probe_marks&&(!seq||!unmarked(seq))){fprintf(stderr,"FAIL marked: no unmarked window of snapshot %llu during its upload\n",(unsigned long long)seq);exit(1);}
}
static int t_open(efs_ino_t i, uint32_t ci, uint64_t q) {
    int rc = open_fails ? EFS_ERR_NOMEM : put_win_open(i, ci, q);
    if (rc == EFS_OK) opens++;
    return rc;
}
/* K249: each failure exit calls put_win_failed once, before its close, the chunk dirty again or mu held until it is. */
static unsigned failed_calls;
static int expect_failed;
static void t_failed(efs_ino_t i, uint32_t ci) {
    assert(put_win_busy(i));
    int unheld=pthread_mutex_trylock(MU)==0;
    if(unheld)pthread_mutex_unlock(MU);
    assert(g_dcache.e[0].dirty||!unheld);
    failed_calls++;put_win_failed(i,ci);
}
static void t_close(efs_ino_t i, uint32_t ci) {
    if (probe_marks && slot_ok_seq) {
        if (unmarked(slot_ok_seq)) { fprintf(stderr,"FAIL marked: the stored slot PUT's window is not marked at its close\n"); exit(1); }
        slot_ok_seq = 0;
    }
    if (expect_failed) assert(failed_calls==1);
    if (expect_completion) {
        assert(releases == ++release_before);
        if (expect_dirty) assert(g_dcache.e[0].dirty);
        if (expect_retired) assert(drops && !efs_wb_inode_stalled(1)); /* K403: the record ends with the drop (D86) */
    }
    closes++; put_win_close(i, ci);
}
/* exits: a take between the capture's first window pass and its dirty scan (the window opens, dirty clears). */
static int take_in_capture;
static unsigned add_windows_calls;
static void t_add_windows(struct put_win_flush *r) {
    put_win_flush_add_windows(r);
    if(take_in_capture&&!add_windows_calls++){assert(put_win_open(1,0,77)==EFS_OK);g_dcache.e[0].dirty=0;g_dcache.dirty_head[0]=NULL;}
}
static void real_close(efs_ino_t i,uint32_t ci) { put_win_close(i,ci); }
#define put_win_flush_add_windows t_add_windows
#define put_win_open t_open
#define put_win_close t_close
#define put_win_failed(i, c) t_failed(i, c)
/* K201 kick: each close asks for the file's REPORT, with no window left to wait for; a K102 inode that is gone needs none. */
static unsigned asks, silent;
static void report_idle_ask(efs_ino_t i) { (void)i; asks++; }
/* No meta_flush_enqueue here: under the cache locks only the pool's queue, which takes no other mutex, may be asked. */
static void meta_flush_queue(efs_ino_t i, unsigned delay_ms) { (void)delay_ms; assert(!put_win_busy(i)); asks++; }
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
static int fetch_error, no_row, put_rc, job0_rc, gone, alloc_fail_at, allocs, concurrent_dirty;
static int64_t dirty_bytes;
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci) { (void)ino;(void)ci;return 0; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s;return MU; }
static pthread_mutex_t *dcache_io_mu(uint32_t s) { (void)s;return &io; }
static struct dcache_ent *dcache_find(uint32_t s,efs_ino_t ino,uint32_t ci) {
    (void)s;struct dcache_ent *e=&g_dcache.e[0];return e->ino==ino&&e->ci==ci?e:NULL;
}
static struct dcache_ent *dcache_find_meta(uint32_t s,efs_ino_t ino,uint32_t ci) { return dcache_find(s,ino,ci); }
__attribute__((unused)) static uint64_t data_chunk_size(void) { return CS; } /* used by the cut */
static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }
static uint64_t dcache_seq_now(void) { return 40; }
static void dcache_dirty_unlink(struct dcache_ent *e,uint32_t s) { (void)s;e->on_dirty=0;g_dcache.dirty_head[0]=NULL; }
static void dcache_set_dirty(struct dcache_ent *e,uint32_t s) { (void)s;e->dirty=e->on_dirty=1;g_dcache.dirty_head[0]=e; }
static void dcache_note_dirty_bytes(int64_t n) { dirty_bytes+=n; }
static void dcache_pin_add(struct dcache_ent *e) { e->pin_held=1; }
static void dcache_pin_release(struct dcache_ent *e) { if(!e->snapshots)e->pin_held=0; }
static int dcache_snapshot_done_locked(struct dcache_ent *e);
static void dcache_snapshot_done(efs_ino_t ino,uint32_t ci);
/* K217: a newer object of the chunk given up while this flush's PUT ran; its copies go after the PUT, with no cache
 * lock held. */
static int give_up_in_put, body_gone;
static unsigned drops;
static int shared_take_back_chunk(efs_ino_t ino,uint32_t ci) { (void)ino;(void)ci;abort(); } /* K236: no entry here is taken back */
static void putid_drop_snapshot(efs_ino_t ino,uint32_t ci,uint64_t gen,uint64_t seq) { (void)ino;(void)ci;(void)gen;(void)seq; }
static void dcache_forget_images(efs_ino_t ino,uint32_t ci) { (void)ino;(void)ci; }
void efs_client_map_opened(efs_ino_t ino) { (void)ino; }
static void dcache_drop_locked(efs_ino_t ino,uint32_t ci,int mode);
''' + REG + r'''
static void give_up_landed(uint64_t gen,uint64_t seq);
''' + function('dcache_given_up_drop') + '\n' + function('dcache_snapshot_done') + r'''
static void dcache_drop_locked(efs_ino_t ino,uint32_t ci,int mode);
/* EFS_FAULTS: U1's hold after the detached take; fault_hold_rc fails it. */
static int fault_hold_rc;
static __thread int t_slot_put; /* write.c, EFS_FAULTS: set around the slot flush's upload */
static int u1_fault_hold(const char *ph,efs_ino_t ino,uint32_t ci) { (void)ino;(void)ci;return strcmp(ph,"detached")?EFS_OK:fault_hold_rc; }

static void dcache_install_image(struct dcache_ent *e,uint8_t *b,uint32_t n,uint64_t q) { (void)q;memcpy(e->data,b,n); }
static int commit_in_retire; /* K251 pipeline: a newer REPORT lands after flush_complete's unlocked test */
int efs_client_rpc_getattr(uint32_t ex,efs_ino_t ino,struct efs_inode *out) {
    (void)ex;(void)ino;(void)out;retire_checks++;
    if(commit_in_retire){struct dcache_ent *e=&g_dcache.e[0];e->committed_object=9;e->committed_seq=e->snap_seq+5;}
    return gone?EFS_ERR_NOT_FOUND:EFS_OK;
}
static void dcache_drop_locked(efs_ino_t ino,uint32_t ci,int mode) { (void)mode;(void)ino;(void)ci;drops++;dcache_owed_clear_locked(&g_dcache.e[0]); /* K403: the free takes the copy's record */if(g_dcache.e[0].dirty)dirty_bytes-=g_dcache.e[0].len;g_dcache.e[0].dirty=0;g_dcache.e[0].on_dirty=0;g_dcache.e[0].pin_held=0; }
void *efs_buf_alloc(uint32_t n) { return ++allocs==alloc_fail_at?NULL:malloc(n); }
void *efs_buf_alloc_result(uint32_t n,int *rc){void *p=efs_buf_alloc(n);*rc=p?EFS_OK:EFS_ERR_NOMEM;return p;}
void efs_buf_free(void *p,uint32_t n) { (void)n;releases++;free(p); }
int efs_client_pull_chunks_range_absent(efs_ino_t ino,uint32_t lo,uint32_t hi,uint8_t *absent) { (void)ino;(void)lo;(void)hi;*absent=no_row;return EFS_OK; }
int efs_client_fetch_published_chunk_obs(efs_ino_t ino,uint32_t ci,uint8_t *buf,uint32_t len,struct efs_chunk_entry *obs,int *have) {
    (void)ino;(void)ci;if(fetch_error)return fetch_error;
    memset(obs,0,sizeof(*obs));memset(buf,0,len);*have=0;return EFS_OK;
}
static void span_of(efs_ino_t ino,uint32_t ci,uint64_t bg,uint8_t nr,const uint32_t *off,const uint32_t *len,uint32_t cs,uint32_t *o,uint32_t *l) {
    (void)ino;(void)ci;(void)bg;(void)nr;(void)off;(void)len;(void)cs;*o=*l=0;
}
/* D71: the byte the client gave up, and what the last PUT carried. */
static uint64_t lost_byte=UINT64_MAX;
uint64_t efs_client_lost_byte(efs_ino_t ino) { (void)ino;return lost_byte; }
static uint32_t want_end=504,sent_end,nputs,give_up_at; /* want_end 0: only recorded */
static uint8_t sent[CS];
/* A newer write() of [550,700), accepted and given up from `at` on: its bytes and range stay in the entry. */
static int inflight_write_rc; /* what efs_client_write answers a write() during the give-up's PUT (write.c efs_client_write) */
static int clean_in_put; /* b: no newer write() during the PUT, so the copy is clean when the give-up lands */
static void failed_write(uint32_t at) {
    struct dcache_ent *e=&g_dcache.e[0];memset(e->data+550,'F',150);
    if(clean_in_put)e->dirty=0;
    e->roff[e->nrange]=550;e->rlen[e->nrange]=150;e->nrange++;e->wend=700;lost_byte=at;
    /* the give-up lands while this PUT is in flight: the real decision (write.c dcache_given_up_drop) runs on it */
    give_up_landed(e->object_gen,e->object_seq);
    inflight_write_rc=efs_wb_inode_stalled(1)?EFS_ERR_IO:EFS_OK;
}
static void give_up_landed(uint64_t gen,uint64_t seq) {
    /* K403: the give-up's own steps, as dcache_identity_abandon runs them (write.c): the record and its loss, the copy marked owed,
     * then the discard decision. */
    wb_error_record_add(1);wb_error_record_lost(1);dcache_owed_mark(1,0);dcache_given_up_drop(1,0,gen,seq);
}
void efs_buf_drain_enter(void) {}
void efs_buf_drain_leave(void) {}
static int dcache_put_now_budgeted(efs_ino_t ino,uint32_t ci,const uint8_t *body,uint32_t len,uint64_t bg,uint64_t seq,uint32_t end,uint32_t off,uint32_t span,const struct efs_chunk_entry *obs) {
    assert(t_slot_put);probe_open(seq);if(put_rc==EFS_OK)slot_ok_seq=seq; /* the slot flush's upload, the only caller here: the K249 hold reaches it */
    assert(!want_end||end==want_end);(void)ino;(void)ci;nputs++;sent_end=end;memcpy(sent,body,len);(void)bg;(void)seq;(void)off;(void)span;(void)obs;
    if(concurrent_dirty){struct dcache_ent *e=&g_dcache.e[0];
        assert(!e->dirty);memset(e->data,'N',e->len);dcache_set_dirty(e,0);dcache_note_dirty_bytes(e->len);}
    if(give_up_at){failed_write(give_up_at);give_up_at=0;}
    if(body_gone){struct dcache_ent *e=&g_dcache.e[0];free(e->data);e->data=NULL;e->len=0;
        e->have_base=0;e->nrange=0;e->dirty=0;e->on_dirty=0;body_gone=0;}
    if(give_up_in_put){struct dcache_ent *e=&g_dcache.e[0];e->object_gen=9;e->object_seq=++e->snap_seq;give_up_landed(9,e->object_seq);}
    return put_rc;
}
static int put_pool_run(struct chunk_put_job *jobs,uint32_t batch) {
    for(uint32_t i=0;i<batch;i++){assert(!want_end||jobs[i].flush_end==want_end);probe_open(jobs[i].flush_seq);nputs++;sent_end=jobs[i].flush_end;
        memcpy(sent,jobs[i].flush_buf,jobs[i].flush_len);}
    if(give_up_at){failed_write(give_up_at);give_up_at=0;}
    if(give_up_in_put){struct dcache_ent *e=&g_dcache.e[0];e->object_gen=9;e->object_seq=++e->snap_seq;give_up_landed(9,e->object_seq);give_up_in_put=0;}
    for(uint32_t i=0;i<batch;i++)jobs[i].rc=(i==0&&job0_rc)?job0_rc:put_rc;
    return EFS_OK;
}
''' + function('dcache_put_now') + '\n'
# struct flush_pipe sits between its functions; assemble in source order
source += function('dcache_snapshot_done_locked') + '\n'
source += function('dcache_full_overwrite') + '\n'
source += 'static uint64_t cbase_hint(efs_ino_t i, uint32_t c, uint64_t d) { (void)i; (void)c; (void)d; return 0; }\n'
source += 'static __attribute__((unused)) int export_chunk_copy(efs_ino_t i, uint32_t c, struct efs_chunk_entry *o) { (void)i; (void)c; (void)o; assert(0); return -1; } static __attribute__((unused)) int dcache_trace_on(void) { return 0; }\n' # K274: no chunk here is covered by its own range
source += function('dcache_fetch_merge_base') + '\n'
if re.search(r'^static int dcache_cut_at_lost\(', write, re.M):
    source += function('dcache_cut_at_lost') + '\n'
source += function('dcache_steal_dirty_budgeted') + '\n' + function('dcache_flush_keep') + '\n'
source += function('dcache_snapshot_committed_after') + '\n'
source += function('dcache_retire_gone') + '\n'
source += function('dcache_flush_slot_inner_budgeted') + '\n' + block('struct flush_pipe {') + '\n'
source += function('dcache_flush_complete') + '\n' + function('dcache_flush_capture') + '\n'
source += r'''
/* No PUT pool here: the pipe sends whole batches through put_pool_run (K257's rolling path: test_k257_rolling_flush.py). */
static int put_pool_ensure(void){return -1;}
static void flush_pipe_reap(struct flush_pipe *p,int wait){(void)p;(void)wait;abort();}
#define FLUSH_REFILL (EFS_WRITE_PIPELINE / 2) /* unused without a pool */
static void flush_pipe_start(struct flush_pipe *p){(void)p;abort();}
'''
source += function('flush_pipe_init') + '\n' + function('flush_pipe_unsent') + '\n' + function('flush_pipe_retire') + '\n' + function('flush_pipe_drain') + '\n' + function('flush_pipe_add') + r'''
static void reset(void) {
    g_client.meta_flush_started=1;
    struct dcache_ent *e=&g_dcache.e[0];free(e->data);
    *e=(struct dcache_ent){.ino=1,.ci=0,.len=CS,.have_base=1,.dirty=1,.on_dirty=1,
      .pin_held=1,.base_gen=7,.object_gen=7,.object_seq=5,.nrange=2,.wend=504};
    e->data=malloc(CS);assert(e->data);memset(e->data,'O',CS);
    e->roff[0]=20;e->rlen[0]=4;e->roff[1]=500;e->rlen[1]=4;
    fetch_error=no_row=put_rc=job0_rc=gone=alloc_fail_at=allocs=concurrent_dirty=open_fails=0;dirty_bytes=CS;
    g_dcache.dirty_head[0]=e;failed_calls=expect_failed=fault_hold_rc=0;
    releases=retire_checks=drops=0;memset(g_wb_errors,0,sizeof g_wb_errors);
    give_up_in_put=0;body_gone=0;
    expect_completion=expect_dirty=expect_retired=0;
    lost_byte=UINT64_MAX;want_end=504;nputs=give_up_at=0;
}
/* steal one snapshot and queue it; returns steal's rc, or add's when stolen */
static int steal_add(struct flush_pipe *p,int *added) {
    uint8_t *copy;uint32_t len,end,doff,dlen;uint64_t bg,seq;struct efs_chunk_entry obs;int have;
    g_dcache.e[0].dirty=1;
    int rc=dcache_steal_dirty_budgeted(1,0,&copy,&len,&bg,&seq,&end,&doff,&dlen,&obs,&have);
    *added=0;if(rc!=1)return rc;
    *added=1;return flush_pipe_add(p,1,0,copy,len,bg,seq,end,doff,dlen,have?&obs:NULL);
}
static void check(const char *what) {
    /* no window left, and every open was closed exactly once */
    if(put_win_wait(1,0)!=0||opens!=closes||!opens) {
        fprintf(stderr,"FAIL %s: opens=%u closes=%u wait=%d\n",what,opens,closes,put_win_wait(1,0));
        exit(1);
    }
    assert(efs_dcache_put_win_wait(1, 0, 0, 0)==0);
    assert(!g_dcache.e[0].snapshots);
    if(asks+silent!=closes) { fprintf(stderr,"FAIL %s: asks=%u silent=%u closes=%u\n",what,asks,silent,closes); exit(1); }
    opens=closes=asks=silent=0;
}
static void pipe_one(int rc0) { /* steal, queue, drain */
    struct flush_pipe p;int added;flush_pipe_init(&p);
    assert(steal_add(&p,&added)==EFS_OK&&added);
    release_before=releases;expect_completion=1;
    /* a given-up copy (K403, D128) is dropped when its PUT ends: it is not dirty again */
    int given_up=give_up_at||give_up_in_put;
    expect_dirty=rc0!=EFS_OK&&!given_up;expect_retired=gone;
    assert(flush_pipe_drain(&p)==rc0);
    assert(p.n==0&&p.copies[0]==NULL);
    expect_completion=0;
}
/* [lo,hi) of the last PUT is `c`; the published base the stubs fetch is zeros. */
static void carried_at(int line,uint32_t lo,uint32_t hi,uint8_t c) {
    for(uint32_t j=lo;j<hi;j++)if(sent[j]!=c){fprintf(stderr,"FAIL line %d: byte %u carried %u, want %u\n",line,j,sent[j],c);exit(1);}
}
#define carried(...) carried_at(__LINE__,__VA_ARGS__)
static void flush_again(int direct) { /* the next flush of the entry as it now is */
    if(direct) { g_dcache.e[0].dirty=1;assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_OK); }
    else pipe_one(0);
}
static void given_up_cases(void) {
    /* b: the earlier writes' bytes went out in a PUT that failed, no newer write() came, and the copy was given up in
     * flight: the drop discards them. No caller is told (the EIO went to the flush), so the first fsync() after the drop
     * must answer EIO once (D86). */
    /* b-bound: the given-up PUT ends at its bound with a timeout, not an EIO (a connection lost or a member stopped): the
     * copy still drops at that end and the latch ends with the drop (D128, D86). */
    for(int direct=0;direct<2;direct++) {
        reset();put_rc=EFS_ERR_BUSY;give_up_at=600;
        struct efs_wb_description *db=efs_wb_description_open(1);
        if(direct)assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_BUSY);else pipe_one(EFS_ERR_BUSY);
        int ended=drops==1&&!g_dcache.e[0].dirty&&!efs_wb_inode_stalled(1);
        int bfirst=efs_wb_description_sync(db,0);
        int bsecond=efs_wb_description_sync(db,0);
        efs_wb_description_close(db);
        fprintf(stderr,"route b-bound %s: latch ends with the drop=%d fsync after: %d then %d (want 1 then 0)%s\n",direct?"direct":"pipe",ended,bfirst,bsecond,(ended&&bfirst==1&&bsecond==0)?"":"  RED");
        assert(ended&&bfirst==1&&bsecond==0);
    }
    int b_bad=0;
    for(int direct=0;direct<2;direct++) {
        reset();clean_in_put=1;put_rc=EFS_ERR_IO;give_up_at=600;
        struct efs_wb_description *d=efs_wb_description_open(1);
        if(direct)assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_IO);else pipe_one(EFS_ERR_IO);
        clean_in_put=0;
        int dropped=drops==1&&!g_dcache.e[0].dirty;
        int first=efs_wb_description_sync(d,0);
        int second=efs_wb_description_sync(d,0);
        efs_wb_description_close(d);
        fprintf(stderr,"route b %s: drop=%d fsync after drop: %d then %d (want 1 then 0)%s\n",direct?"direct":"pipe",dropped,first,second,(dropped&&first==1&&second==0)?"":"  RED");
        b_bad|=!(dropped&&first==1&&second==0);
    }
    assert(!b_bad);
    for(int direct=0;direct<2;direct++) {
        /* Route 1: an earlier PUT fails before it sends, after a newer write() was given up at byte 600. */
        reset();put_rc=EFS_ERR_IO;give_up_at=600;
        /* The earlier write() returned 0 and its caller was told nothing: the fsync() after the drop must answer EIO once. */
        struct efs_wb_description *d=efs_wb_description_open(1);
        /* The give-up landed while this PUT was in flight: on both paths a given-up chunk, so EIO is this flush's answer
         * and the chunk goes when its PUT ends, never retried (D128, D86). */
        if(direct)assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_IO);else pipe_one(EFS_ERR_IO);
        /* Reds, each its own flag: (a) a write() after the give-up and before the drop gets EIO (efs_client_write checks
         * efs_wb_inode_stalled first); (b) the first fsync() after the drop returns EIO once; (c) the route 1 drop. */
        int a_ok = inflight_write_rc==EFS_ERR_IO;
        int c_ok = !g_dcache.e[0].dirty&&drops==1;
        int b_first = efs_wb_description_sync(d,0);
        int b_second = efs_wb_description_sync(d,0);
        int b_ok = b_first==1&&b_second==0;
        efs_wb_description_close(d);
        fprintf(stderr,"route1 %s: a(write during PUT gets EIO)=%s c(drop)=%s b(fsync after drop: %d then %d)=%s\n",
                direct?"direct":"pipe",a_ok?"ok":"RED",c_ok?"ok":"RED",b_first,b_second,b_ok?"ok":"RED");
        assert(a_ok&&c_ok&&b_ok);
        /* The same over a whole-chunk image, which a PUT would store without fetching a base. */
        reset();g_dcache.e[0].base_gen=EFS_CHUNK_BASE_UNCOND;g_dcache.e[0].nrange=0;g_dcache.e[0].wend=CS;
        memset(g_dcache.e[0].data+550,'F',150);lost_byte=600;want_end=0;flush_again(direct);
        check("given up: whole image");carried(600,CS,0);carried(550,600,'F');carried(0,550,'O');assert(sent_end==600);
        /* A whole image that was patched is still stored whole: what an earlier write() put below the byte survives,
         * also where every recorded range lies past it. */
        for(int past=0;past<2;past++) {
            reset();g_dcache.e[0].base_gen=EFS_CHUNK_BASE_UNCOND;g_dcache.e[0].nrange=0;failed_write(past?550:600);
            g_dcache.e[0].wend=CS;want_end=0;flush_again(direct);check("given up: patched whole image");
            carried(past?550:600,CS,0);carried(0,550,'O');if(!past)carried(550,600,'F');assert(sent_end==(past?550:600));
        }
        /* Route 2: a running write() re-dirties the discardable chunk. */
        reset();failed_write(600);g_dcache.e[0].object_gen=g_dcache.e[0].committed_object=9;
        memset(g_dcache.e[0].data+10,'N',4);g_dcache.e[0].roff[3]=10;g_dcache.e[0].rlen[3]=4;g_dcache.e[0].nrange=4;
        want_end=0;flush_again(direct);check("given up: re-dirtied by a write");
        carried(600,CS,0);carried(550,600,'F');carried(500,504,'O');carried(20,24,'O');carried(10,14,'N');assert(sent_end==600);
        /* Nothing of this client's lies below the byte: nothing is stored, and the entry may be discarded. */
        reset();g_dcache.e[0].nrange=0;failed_write(550);g_dcache.e[0].object_gen=9;
        if(direct)assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_OK);
        else { uint8_t *c;uint32_t l,en,d,dl;uint64_t b,q;struct efs_chunk_entry o;int h;
               assert(dcache_steal_dirty_budgeted(1,0,&c,&l,&b,&q,&en,&d,&dl,&o,&h)==0); }
        assert(!nputs&&!opens&&!closes&&!releases&&!dirty_bytes);
        assert(!g_dcache.e[0].dirty&&!g_dcache.e[0].on_dirty&&!g_dcache.e[0].pin_held);
        /* K403 (D128): the give-up had no PUT in flight, so its copy is dropped at once (dcache_given_up_drop), bytes
         * below the lost byte included: they are on the members, the copy is only a cache of them. */
        assert(drops==1);
        /* No cut: no byte given up, one at or past this entry's end, or the whole chunk past it (a REPORT holds it). */
        const uint64_t keep[3]={UINT64_MAX,700,0};
        for(int k=0;k<3;k++) {
            reset();failed_write(600);lost_byte=keep[k];want_end=700;flush_again(direct);check("given up: no cut");
            carried(550,700,'F');
        }
    }
}
static uint32_t mix(uint32_t h) { h^=h>>16;h*=0x85ebca6bu;h^=h>>13;h*=0xc2b2ae35u;h^=h>>16;return h; } /* fmix32 */
/* One failure exit, run with flush records of the inode (captured, still capturing) and of another inode. */
static void exit_once(const char *what,int k) {
    uint8_t *c;uint32_t l,en,d,dl;uint64_t b,q;struct efs_chunk_entry o;int h;
    struct put_win_flush r,cap,other;uint32_t ci;
    reset();
    put_win_flush_begin(&r,1);assert(dcache_flush_capture(1,&r)==EFS_OK); /* the real capture: chunk 0 is dirty */
    assert(put_win_flush_next(&r,&ci)==0);
    put_win_flush_begin(&cap,1);put_win_flush_begin(&other,2);assert(dcache_flush_capture(2,&other)==EFS_OK);
    expect_failed=1;
    switch(k) {
    case 0: alloc_fail_at=2;assert(dcache_steal_dirty_budgeted(1,0,&c,&l,&b,&q,&en,&d,&dl,&o,&h)==EFS_ERR_NOMEM);break;
    case 1: fetch_error=EFS_ERR_BUSY;assert(dcache_steal_dirty_budgeted(1,0,&c,&l,&b,&q,&en,&d,&dl,&o,&h)==EFS_ERR_BUSY);break;
    case 2: fault_hold_rc=EFS_ERR_IO;assert(dcache_steal_dirty_budgeted(1,0,&c,&l,&b,&q,&en,&d,&dl,&o,&h)==EFS_ERR_IO);break;
    case 3: put_rc=EFS_ERR_IO;pipe_one(EFS_ERR_IO);break;
    case 4: alloc_fail_at=2;assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_NOMEM);break;
    case 5: fetch_error=EFS_ERR_BUSY;assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_BUSY);break;
    case 6: put_rc=EFS_ERR_IO;assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_IO);break;
    }
    if(failed_calls!=1||!g_dcache.e[0].dirty){fprintf(stderr,"FAIL exit %s: failed_calls=%u dirty=%d\n",what,failed_calls,g_dcache.e[0].dirty);exit(1);}
    check(what);
    assert(put_win_flush_next(&r,&ci)==1&&ci==0&&put_win_flush_next(&r,&ci)==0); /* popped once */
    assert(put_win_flush_captured(&cap)==EFS_OK&&put_win_flush_next(&cap,&ci)==1&&ci==0); /* taken in while capturing */
    assert(put_win_flush_next(&other,&ci)==0);
    put_win_flush_end(&other);put_win_flush_end(&cap);put_win_flush_end(&r);
}
static void exits_case(void) {
    static const char *names[]={"take alloc","take fetch","take fault hold","keep","slot alloc","slot fetch","slot put"};
    for(int k=0;k<7;k++)exit_once(names[k],k);
    /* The capture's second window pass: a chunk taken between the first pass and the dirty scan is in a window only. */
    { struct put_win_flush r;uint32_t ci;
      reset();take_in_capture=1;add_windows_calls=0;
      put_win_flush_begin(&r,1);assert(dcache_flush_capture(1,&r)==EFS_OK);take_in_capture=0;
      (put_win_failed)(1,0);
      if(put_win_flush_next(&r,&ci)!=1||ci!=0){fprintf(stderr,"FAIL exits: a chunk taken during the capture is not in the set\n");exit(1);}
      real_close(1,0);put_win_flush_end(&r);assert(!put_win_busy(1)); }
    /* K251, the pipeline route: S1's PUT is refused (STALE) and a newer snapshot's REPORT lands between
     * dcache_flush_complete's unlocked committed test and the keep (here: in dcache_retire_gone's getattr). The failure
     * is superseded: rc 0, no put_win_failed, the chunk not marked unsent. */
    { struct flush_pipe p;int added;
      reset();expect_failed=0;put_rc=EFS_ERR_STALE;commit_in_retire=1;flush_pipe_init(&p);
      assert(steal_add(&p,&added)==EFS_OK&&added);
      int prc=flush_pipe_drain(&p);commit_in_retire=0;
      if(prc!=EFS_OK||failed_calls||g_dcache.e[0].dirty){
          fprintf(stderr,"FAIL exits: a PUT failure a newer REPORT covers: rc=%d failed=%u dirty=%d\n",prc,failed_calls,g_dcache.e[0].dirty);exit(1);}
      check("superseded pipe"); }
    /* A retired PUT and a stored one call nothing. */
    reset();expect_failed=0;put_rc=EFS_ERR_NOT_FOUND;gone=1;(void)dcache_flush_slot_inner_budgeted(0,1,1);
    check("retired");assert(!failed_calls);
    reset();assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_OK);check("stored");assert(!failed_calls);
    reset();pipe_one(0);check("stored pipe");assert(!failed_calls);
    /* The set: 100000 chunk numbers (fmix32 of 0..99999: distinct, about 17% share a first probe slot) through
     * several growths; each failed one popped once; one done before it failed never; one outside the set never. */
    struct put_win_flush r;uint32_t ci,n=0;
    put_win_flush_begin(&r,7);
    for(uint32_t i=0;i<100000;i++)put_win_flush_add(&r,mix(i));
    assert(put_win_flush_captured(&r)==EFS_OK);
    put_win_flush_done(&r,mix(3));
    for(uint32_t i=0;i<100000;i+=3){(put_win_failed)(7,mix(i));(put_win_failed)(7,mix(i));}
    (put_win_failed)(7,mix(100000)); /* not in the set; (name) calls the real one */
    while(put_win_flush_next(&r,&ci)==1){assert(ci!=mix(3)&&ci!=mix(100000));n++;}
    assert(n==33333);put_win_flush_end(&r);
    /* NOMEM at a growth fails the capture closed. */
    put_win_flush_begin(&r,7);
    for(uint32_t i=0;i<8;i++)put_win_flush_add(&r,i);
    put_win_test_nomem=1;put_win_flush_add(&r,8);
    assert(put_win_flush_captured(&r)==EFS_ERR_NOMEM&&put_win_flush_next(&r,&ci)==EFS_ERR_NOMEM);
    put_win_flush_end(&r);
}
int main(int argc,char **argv) {
    const char *sc=argc>1?argv[1]:"";
    reset();
    if(!strcmp(sc,"ok")) {
        pipe_one(0);check("ok pipe");
        assert(!g_dcache.e[0].dirty&&g_dcache.e[0].pin_held);
        reset();assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_OK);check("ok direct");
        assert(!drops);
        reset();give_up_in_put=1;assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_OK);check("given up direct");
        assert(drops==1&&!g_dcache.e[0].given_up_seq);
        /* A PUT that failed is dirtied again below the release: nothing goes. */
        /* Given up (a give-up landed while this PUT was in flight, given_up_seq set) and the PUT failed: this flush answers
         * EIO once, and the chunk goes when its PUT ends, never retried. D128 and D86 forbid storing the given-up bytes
         * later. A chunk that was not given up keeps dirty (route 1 in given_up_cases, and the "fail" scenario). */
        reset();give_up_in_put=1;put_rc=EFS_ERR_IO;assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_IO);
        check("given up, failed direct");assert(drops==1&&!g_dcache.e[0].dirty);
        /* The same on the pipe path (K257 rolling flush): a give-up during its PUT, the PUT fails: EIO once, and the chunk
         * goes when its PUT ends, never retried (D128, D86). */
        reset();give_up_in_put=1;put_rc=EFS_ERR_IO;pipe_one(EFS_ERR_IO);
        check("given up, failed pipe");assert(drops==1&&!g_dcache.e[0].dirty);
    } else if(!strcmp(sc,"fail")) {
        put_rc=EFS_ERR_IO;pipe_one(EFS_ERR_IO);check("fail pipe");
        assert(g_dcache.e[0].dirty);
        reset();put_rc=EFS_ERR_IO;assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_IO);
        check("fail direct");assert(g_dcache.e[0].dirty);
        /* Full images remain locally owned until REPORT. A failed PUT must
         * restore dirty eligibility even when the retained body is present. */
        int errors[]={EFS_ERR_IO,EFS_ERR_QUOTA,EFS_ERR_BUSY};
        for(unsigned k=0;k<sizeof(errors)/sizeof(errors[0]);k++) {
            reset();g_dcache.e[0].base_gen=EFS_CHUNK_BASE_UNCOND;
            g_dcache.e[0].nrange=0;put_rc=errors[k];
            uint8_t *retained=g_dcache.e[0].data;
            assert(dcache_flush_slot_inner_budgeted(0,1,1)==errors[k]);
            check("failed full retained body");
            assert(g_dcache.e[0].data==retained && g_dcache.e[0].dirty &&
                   g_dcache.e[0].on_dirty && dirty_bytes==CS);
            for(unsigned j=0;j<CS;j++)assert(retained[j]=='O');
            put_rc=EFS_OK;
            assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_OK);
            check("retry full retained body");
            assert(!g_dcache.e[0].dirty && dirty_bytes==0);
        }
        reset();g_dcache.e[0].base_gen=EFS_CHUNK_BASE_UNCOND;g_dcache.e[0].nrange=0;
        concurrent_dirty=1;put_rc=EFS_ERR_QUOTA;
        assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_QUOTA);
        check("concurrent full refusal");
        assert(g_dcache.e[0].dirty && g_dcache.e[0].on_dirty && dirty_bytes==CS);
        for(unsigned j=0;j<CS;j++)assert(g_dcache.e[0].data[j]=='N');
        /* K225: the body put back after a failed full PUT is a whole write() again. */
        /* (A node moved or dropped while the PUT ran: tests/test_slot_flush_node_move.py, K250.) */
        reset();g_dcache.e[0].base_gen=EFS_CHUNK_BASE_UNCOND;g_dcache.e[0].nrange=0;
        body_gone=1;put_rc=EFS_ERR_IO;
        assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_IO);check("failed full, body gone");
        assert(g_dcache.e[0].data&&g_dcache.e[0].dirty&&g_dcache.e[0].whole_seq>40);
        given_up_cases();
    } else if(!strcmp(sc,"retired")) {
        /* K403 caller terms (D86): the retirement is one writeback error for the open description: its first fsync() answers
         * EIO once, then 0; the entry and its copy are gone (checked by the drop and the stalled count above). */
        put_rc=EFS_ERR_NOT_FOUND;gone=1;
        struct efs_wb_description *dd=efs_wb_description_open(1);
        pipe_one(0);check("retired pipe");
        int f1=efs_wb_description_sync(dd,0),f2=efs_wb_description_sync(dd,0);efs_wb_description_close(dd);
        if(!(f1==1&&f2==0)){fprintf(stderr,"FAIL retired: first fsync %d then %d (want 1 then 0)\n",f1,f2);exit(1);}
        reset();put_rc=EFS_ERR_NOT_FOUND;gone=1;
        (void)dcache_flush_slot_inner_budgeted(0,1,1);check("retired direct");
        /* K176: a full member refuses with QUOTA, removed inode or not. */
        reset();put_rc=EFS_ERR_QUOTA;gone=1;pipe_one(0);check("retired full pipe");
        reset();put_rc=EFS_ERR_QUOTA;gone=1;
        (void)dcache_flush_slot_inner_budgeted(0,1,1);check("retired full direct");
    } else if(!strcmp(sc,"drain")) {
        /* a full pipe whose first job failed: the drain inside flush_pipe_add fails */
        struct flush_pipe p;int added;flush_pipe_init(&p);job0_rc=EFS_ERR_IO;
        for(int i=0;i<EFS_WRITE_PIPELINE;i++)assert(steal_add(&p,&added)==EFS_OK&&added);
        assert(steal_add(&p,&added)==EFS_ERR_IO&&added);
        assert(p.n==0&&g_dcache.e[0].dirty);check("drain full pipe");
    } else if(!strcmp(sc,"mixed")) {
        /* Retirement must not mask the later ordinary error, nor overwrite
         * an earlier batch error. Every accepted snapshot is completed. */
        struct flush_pipe p;int added;flush_pipe_init(&p);
        gone=1;job0_rc=EFS_ERR_STALE;put_rc=EFS_ERR_BUSY;
        for(int i=0;i<3;i++)assert(steal_add(&p,&added)==EFS_OK&&added);
        release_before=releases;expect_completion=1;
        assert(flush_pipe_drain(&p)==EFS_ERR_BUSY);
        assert(retire_checks==1&&drops==1&&!efs_wb_inode_stalled(1));
        assert(g_dcache.e[0].dirty&&p.n==0);
        for(int i=0;i<3;i++)assert(p.copies[i]==NULL);
        expect_completion=0;check("mixed retirement and failure");
        job0_rc=EFS_ERR_IO;
        assert(steal_add(&p,&added)==EFS_OK&&added);
        assert(flush_pipe_drain(&p)==EFS_ERR_BUSY);
        assert(flush_pipe_drain(&p)==EFS_ERR_BUSY);check("first error retained");
    } else if(!strcmp(sc,"retry")) {
        /* STALE/NOT_FOUND without confirmed inode removal remain retryable. */
        int errors[]={EFS_ERR_STALE,EFS_ERR_NOT_FOUND,EFS_ERR_QUOTA};
        for(unsigned i=0;i<3;i++) {
            reset();put_rc=errors[i];pipe_one(errors[i]);
            assert(retire_checks==1&&!drops&&!efs_wb_inode_stalled(1));
            assert(g_dcache.e[0].dirty&&dirty_bytes==CS);
            check("existing inode retry");
        }
    } else if(!strcmp(sc,"nomem")) {
        uint8_t *c;uint32_t l,en,d,dl;uint64_t b,q;struct efs_chunk_entry o;int h;
        alloc_fail_at=2; /* the base buffer, after the copy */
        assert(dcache_steal_dirty_budgeted(1,0,&c,&l,&b,&q,&en,&d,&dl,&o,&h)==EFS_ERR_NOMEM);
        check("nomem steal");assert(g_dcache.e[0].dirty);
        reset();alloc_fail_at=2;
        assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_NOMEM);check("nomem direct");
        /* No window to be had: the entry stays dirty and the copy is freed. */
        for(int direct=0;direct<2;direct++) {
            reset();open_fails=1;
            int rc=direct?dcache_flush_slot_inner_budgeted(0,1,1)
                         :dcache_steal_dirty_budgeted(1,0,&c,&l,&b,&q,&en,&d,&dl,&o,&h);
            assert(rc==EFS_ERR_NOMEM&&releases==1&&!opens&&!closes);
            assert(g_dcache.e[0].dirty&&g_dcache.e[0].on_dirty&&dirty_bytes==CS);
            assert(!g_dcache.e[0].snapshots);
            assert(!pthread_mutex_trylock(MU)&&!pthread_mutex_trylock(&io));
            pthread_mutex_unlock(MU);pthread_mutex_unlock(&io);
        }
    } else if(!strcmp(sc,"fetch")) {
        uint8_t *c;uint32_t l,en,d,dl;uint64_t b,q;struct efs_chunk_entry o;int h;
        fetch_error=EFS_ERR_BUSY;
        assert(dcache_steal_dirty_budgeted(1,0,&c,&l,&b,&q,&en,&d,&dl,&o,&h)==EFS_ERR_BUSY);
        check("fetch steal");
        reset();fetch_error=EFS_ERR_BUSY;
        assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_ERR_BUSY);check("fetch direct");
    } else if(!strcmp(sc,"fetch_retired")) {
        fetch_error=EFS_ERR_NOT_FOUND;gone=1;
        (void)dcache_flush_slot_inner_budgeted(0,1,1);silent=1;check("fetch retired direct");
    } else if(!strcmp(sc,"exits")||!strcmp(sc,"marked")) { /* exits runs marked too (make test has exits) */
        if(!strcmp(sc,"exits")){exits_case();reset();}
        probe_marks=1;
        assert(dcache_flush_slot_inner_budgeted(0,1,1)==EFS_OK);check("marked direct");assert(!slot_ok_seq);
        reset();pipe_one(0);check("marked pipe");
        assert(probes==3);probe_marks=0;
    } else {
        fprintf(stderr,"unknown scenario '%s'\n",sc);return 2;
    }
    if(!g_dcache.e[0].dirty){ /* add/resolve balance: nothing kept, so no record stands unresolved */
        unsigned t=0;for(unsigned b=0;b<WB_ERROR_BUCKETS;b++)for(struct wb_inode_error *n=g_wb_errors[b];n;n=n->next)t+=n->state.unresolved;
        if(t){fprintf(stderr,"put window balance: %u unresolved with nothing kept\n",t);return 1;}
    }
    free(g_dcache.e[0].data);
    printf("put window callers: %s PASS\n",sc);
    return 0;
}
'''
names = sys.argv[1:] or SCENARIOS
with tempfile.TemporaryDirectory(prefix='efs-put-window-callers-') as directory:
    path = Path(directory) / 'test.c'
    compiler = shlex.split(os.environ.get('CC', 'cc'))
    flags = ['-std=gnu11', '-D_GNU_SOURCE', '-DEFS_FAULTS=1', '-O1', '-g',
             '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation', '-pthread',
             '-I' + str(root / 'include'), '-I' + str(root / 'src/client')]
    flags += cflags() + shlex.split(os.environ.get('WRITER_TEST_CFLAGS', ''))
    # Overrides can select arbitrary toolchain options or mutation inputs.
    exe = build_harness(path, source, compiler, flags,
                        [put_window, str(root / 'src/client/progress.c')],
                        reuse=not any(k in os.environ for k in
                                      ('WRITER_TEST_SOURCE', 'WRITER_TEST_CFLAGS', 'PUT_WINDOW_SOURCE')))
    for n in names:
        subprocess.run(wrap() + [exe, n], check=True, timeout=timeout(5))

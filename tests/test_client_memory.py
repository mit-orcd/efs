#!/usr/bin/env python3
"""Run actual cache ownership functions with filesystem/RPC stubs.
No Linux FUSE or network required; not a substitute for cold-read load gates.
"""
import dcache_own
from pathlib import Path
import os
import re
import subprocess
import tempfile
import sys
import csrc
root = Path(__file__).resolve().parents[1]
w = Path(os.environ.get('EFS_CLIENT_MEMORY_WRITE_SOURCE', root / 'src/client/write.c')).read_text()
f = csrc.module('efs_fuse')
r = (root / 'src/client/read.c').read_text()
def function(s, name):
    m = re.search(r'^(?:static )?[^\n;]*\b' + name + r'\([^;]+?\)\n\{', s, re.M)
    if not m:
        raise RuntimeError(name)
    return s[m.start():s.index('\n}', m.end()) + 2]
def block(s, start):
    a = s.index(start)
    return s[a:s.index('\n};', a) + 3]
source = r'''
#include <assert.h>
static void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include <pthread.h>
#include "client_internal.h"
void efs_client_row_committed(efs_ino_t i,uint32_t c){(void)i;(void)c;} /* K485 */
static int write_accept_begin(efs_ino_t ino){(void)ino;return 0;}
static void write_accept_end(int slot){(void)slot;}
static uint64_t g_puts_done;
uint64_t efs_dcache_puts_done(void){return __atomic_load_n(&g_puts_done,__ATOMIC_RELAXED);}
#include "efs/writer_state.h"
#include "efs/publication.h"
#include "efs/put_ticket.h"
#include "efs/kv_key.h"
#include "efs/write_extent.h"
#include <limits.h>
struct efs_client g_client;
uint64_t efs_client_epoch_get(efs_ino_t ino) {(void)ino;return 0;}
void efs_client_epoch_note(efs_ino_t ino,uint64_t e) {(void)ino;(void)e;}
int efs_client_putid_owns(efs_ino_t ino,uint32_t ci,uint64_t g) {(void)ino;(void)ci;(void)g;return 0;}
int efs_rdma_zc_region_add(void *p, size_t n) { (void)p; (void)n; return 0; }
#include "progress.c"
#include "bufpool.c"
#include "writer_state.c"
/* Hash implementation is covered by the durable LSM test; this harness faults
 * the actual cache identity/ownership transitions without SIMD linkage. */
void efs_hash(const void *input,size_t n,uint8_t out[EFS_HASH_SIZE]) {
    const uint8_t *p=input;memset(out,0,EFS_HASH_SIZE);
    for(size_t i=0;i<n;i++)out[i%EFS_HASH_SIZE]=(uint8_t)((out[i%EFS_HASH_SIZE]*33)^p[i]);
}
#include "publication.c"
int efs_client_publication_id(uint64_t seq,struct efs_opid *out) {
    memset(out,0,sizeof(*out));out->client_uuid[0]=1;out->session_epoch=1;out->seq=seq;return EFS_OK;
}
#define DCACHE_NR 32
#define DCACHE_SLOTS 65536
#define DCACHE_SHARDS 64
#define DTRACE(...) ((void)0)
static __thread int t_report_idx; /* K224 */
#define idx_mu_not_mine() ((void)0) /* K224 */
'''+block(w, 'struct dcache_ent {')+dcache_own.block(w, alloc=False)+r'''
static struct { struct dcache_ent e[DCACHE_SLOTS]; pthread_mutex_t shard[DCACHE_SHARDS]; uint64_t pressure_slots[DCACHE_SHARDS][16], chain_slots[DCACHE_SHARDS][16]; } g_dcache;
static void dcache_ensure(void) {}
static void dcache_pin_add(struct dcache_ent *e) { e->pin_held=1; }
static void wb_error_record_resolve(efs_ino_t ino) { (void)ino; }
static __attribute__((unused)) void dcache_given_up_drop(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){(void)i;(void)c;(void)g;(void)s;assert(0);} /* K217: no entry here is marked */
static __attribute__((unused)) int shared_take_back_chunk(efs_ino_t i,uint32_t c){(void)i;(void)c;assert(0);return 0;} /* K236: no entry here is taken back */
static void dcache_pin_release(struct dcache_ent *e) { if(!e->snapshots)e->pin_held=0; }
/* the dirty bytes are the body; the own-byte record is charged to the pool only (K474) */
static uint64_t dirty_bytes;
static void dcache_dirty_unlink(struct dcache_ent *e, uint32_t s) { (void)s; e->on_dirty=0; }
static void dcache_dirty_link(struct dcache_ent *e, uint32_t s) { (void)s; e->on_dirty=1; }
/* a test's own "this snapshot landed, nothing left to send" */
#define CLEAN(e) do{ dirty_bytes-=(e)->len; (e)->dirty=0; (e)->on_dirty=0; }while(0)

static void dcache_note_dirty_bytes(int64_t n) { dirty_bytes+=n; }
static uint64_t dcache_seq_now(void) { return 1; }
static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }
static void dcache_account_extra(efs_ino_t ino, uint32_t ci) { (void)ino;(void)ci; }
void efs_export_present_add(struct efs_export *ex,efs_ino_t ino,int which,int delta) { (void)ex;(void)ino;(void)which;(void)delta; }
'''
source += '\n'+(function(w,'dcache_index_set') if 'static void dcache_index_set(' in w else 'static void dcache_index_set(uint64_t a[64][16],uint32_t s){(void)a;(void)s;}')
source += '\n'+function(w,'dcache_set_dirty')
ticket_source=(root/'src/meta/put_ticket.c').read_text()
for name in ['wr32','wr64','ticket_shard','ticket_key','efs_put_ticket_encode','efs_put_ticket_from_pub']:
    source+='\n'+function(ticket_source,name)
for name in ['dcache_slot','dcache_mu','dcache_find','dcache_find_meta','dcache_snapshot_done_locked','dcache_snapshot_done','dcache_snapshot_committed_after','dcache_metadata_idle','dcache_chain_reuse','dcache_keep_on_drop','efs_dcache_bind_writer_run','efs_dcache_bind_writer','dcache_typed_admission_idle','efs_dcache_write_lane_run','efs_dcache_write_lane','dcache_snapshot_lane','efs_dcache_snapshot_lane','efs_dcache_snapshot_publication','efs_dcache_begin_publication','efs_dcache_finish_publication','efs_dcache_publication_report','efs_dcache_complete_publication','efs_dcache_publication_request_ticketed','efs_dcache_publication_request','efs_dcache_consume_publication','efs_dcache_publication_result','dcache_take']:
    source += '\n'+function(w,name)
source += '\n'+function(w,'efs_client_shared_snapshot_matches')
source += '\nstatic uint32_t data_chunk_size(void){return EFS_CHUNK_SIZE;}'
source += '\n'+function(w,'efs_client_ino_written_end')
source += '\n'+function(w,'efs_dcache_trim_metadata')
source += '\n'+block(w, 'struct dcache_init {')
source += '\nstatic void put_win_failed(efs_ino_t ino, uint32_t ci); /* K249: stubbed below */'
for name in ['dcache_add_range','dcache_apply_init','dcache_store_owned_locked','dcache_uncount_extra','dcache_drop_held','dcache_drop_locked','dcache_body_to_rdcache','dcache_install_image','dcache_flush_keep']:
    source += '\n'+function(w,name)
source += '\n'+block(w, 'struct put_batch {')+'\n'+block(w, 'struct chunk_put_job {')+'\n'+block(w, 'struct flush_pipe {')
source += r'''
/* No PUT pool here: the pipe sends whole batches through put_pool_run (K257's rolling path: test_k257_rolling_flush.py). */
static int put_pool_ensure(void){return -1;}
static void flush_pipe_reap(struct flush_pipe *p,int wait){(void)p;(void)wait;abort();}
#define FLUSH_REFILL (EFS_WRITE_PIPELINE / 2) /* unused without a pool */
static void flush_pipe_start(struct flush_pipe *p){(void)p;abort();}
'''
source += r'''
static unsigned pipe_windows_closed;
static void put_win_close(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; pipe_windows_closed++; }
static void put_win_failed(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; } /* K249: no flush of fsync()/close() runs here */
static void report_idle_ask(efs_ino_t ino) { (void)ino; }
static int gone_put; /* the chunk of a failed PUT no longer exists */
static int dcache_retire_gone(efs_ino_t ino, uint32_t ci, int rc) { (void)ino; (void)ci; (void)rc; return gone_put; }
static int put_pool_run(struct chunk_put_job *jobs, uint32_t n) {
    for (uint32_t i=0;i<n;i++) jobs[i].rc=EFS_ERR_IO;
    return EFS_ERR_IO;
}
'''
for name in ['dcache_flush_complete','flush_pipe_init','flush_pipe_unsent','flush_pipe_retire','flush_pipe_drain','flush_pipe_add']:
    source += '\n'+function(w,name)
source += '\n'+function(w,'efs_dcache_admit_lane_write_run')+'\n'+function(w,'efs_dcache_admit_lane_write')+'\n'+function(w,'dcache_range_covered')+'\n'+function(w,'efs_dcache_overlay_lane')+'\n'+function(w,'efs_dcache_retire_clipped')
source += r'''
static int dcache_store_owned(efs_ino_t ino, uint32_t ci, uint8_t *p, uint32_t len, const struct dcache_init *in) {
    pthread_mutex_t *mu=dcache_mu(dcache_slot(ino,ci));
    pthread_mutex_lock(mu);
    int rc=dcache_store_owned_locked(ino,ci,p,len,in);
    pthread_mutex_unlock(mu);
    if (!rc) dcache_account_extra(ino,ci);
    return rc;
}
static unsigned rd_images; /* bodies handed to the read cache */
static void dcache_img_to_rdcache(efs_ino_t ino,uint32_t ci,uint8_t *img,uint32_t len) { (void)ino;(void)ci;rd_images+=img!=NULL;efs_buf_free(img,len); }
'''+function(w,'dcache_note_committed')+'\n'+function(w,'dcache_cycle_sent')+'\n'+function(w,'efs_dcache_pressure_scan')+'\n'+function(w,'efs_dcache_pressure_ino')
source += r'''
static uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
uint64_t efs_net_deadline_ms(void) {return deadline;} /* progress.c */
static uint64_t stats_now_ms(void) {struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
int efs_client_rpc_past_deadline(void) {return deadline&&stats_now_ms()>=deadline;}
static uint32_t fuse_chunk_size(void) { return EFS_CHUNK_SIZE; }
static int flush_error, drains, trims;
/* Exercise the foreground fallback with background startup unavailable. The
 * worker/admission harnesses separately cover successful asynchronous startup. */
#define FUSE_PRESSURE_CONTENDED 1  /* append.h enum value */
static int fuse_pressure_kick(void) { return 0; }
void efs_rdcache_trim(void) { trims++; }
/* The wait of a write() whose drain has no known outcome, without a sleep: the real wait with an end already past
 * answers OK for a wake that is latched, and else that the bound is reached. */
static int lost_waits;
static int test_pressure_wait(uint64_t end) {
    if (flush_error!=EFS_ERR_IO) return efs_buf_pressure_wait(end);
    lost_waits++;
    return efs_buf_pressure_wait(1);
}
static int fuse_pressure_flush(efs_ino_t ino) {
    drains++;
    if (flush_error) return flush_error;
    for (uint32_t s=0;s<DCACHE_SLOTS;s++)
        for (struct dcache_ent *e=&g_dcache.e[s];e;e=e->next) {
            if (e->ino!=ino || !e->data) continue;
            if (e->dirty) CLEAN(e);
            e->pin_held=0;
            e->object_gen=9;
            e->object_seq=4;
            e->object_delta_len=1;
            assert(dcache_note_committed(ino,e->ci,0,9,4));
        }
    return EFS_OK;
}
int efs_client_session_fenced(void){return 0;}
static int cluster_full; /* K176 */
int efs_client_put_cluster_full(void){return cluster_full;}
uint64_t efs_client_put_refused(void){return 0;}int efs_client_put_full_since(uint64_t m){(void)m;return 0;}
int efs_client_put_full_ask(int c){(void)c;return 0;}void efs_client_put_full_asked(void){}
'''+function(f,'fuse_validate_write_extent')+'\n#define efs_buf_pressure_wait test_pressure_wait\n'+function(f,'fuse_write_admit_run')+'\n#undef efs_buf_pressure_wait\n'+function(f,'fuse_write_full')+function(f,'fuse_write_admit')
source += r'''
static struct dcache_ent *entry(uint32_t ci) { return dcache_find_meta(dcache_slot(1,ci),1,ci); }
int main(void) {
    /* The real shard and lookup must name the original unheard whole snapshot. */
    {
        struct efs_unknown_report unknown = {.ino=1, .ci=0, .object=81, .cache_seq=7, .put_sequence=24};
        struct dcache_ent *owned=&g_dcache.e[dcache_slot(1,0)];
        assert(!owned->ino);
        for (int change = 0; change <= 13; change++) {
            *owned = (struct dcache_ent){.ino=1, .ci=0, .object_gen=81, .object_seq=7,
                       .unheard=81, .unheard_seq=7, .unheard_put=24};
            struct efs_unknown_report r = unknown;
            switch (change) {
            case 1: owned->dirty=1; break;
            case 2: owned->snapshots=1; break;
            case 3: owned->stalled=1; break;
            case 4: owned->given_up_seq=7; break;
            case 5: owned->object_delta_len=1; break;
            case 6: owned->object_gen++; break;
            case 7: owned->object_seq++; break;
            case 8: owned->unheard++; break;
            case 9: owned->unheard_put++; break;
            case 10: owned->unheard_seq++; break;
            case 11: r.grant=5; break;
            case 12: r.ino++; break;
            case 13: r.ci++; break;
            }
            assert(efs_client_shared_snapshot_matches(&r) == (change == 0));
        }
        *owned = (struct dcache_ent){0};
    }
    deadline=stats_now_ms();assert(fuse_write_admit(1,0)==-EAGAIN);
    /* K176: no room because nothing can be stored is ENOSPC, not EAGAIN. */
    cluster_full=1;assert(fuse_write_admit(1,0)==-ENOSPC);cluster_full=0;deadline=0;
    uint64_t limit=(uint64_t)UINT32_MAX*EFS_CHUNK_SIZE;
    assert(!fuse_validate_write_extent(0,1));
    assert(fuse_validate_write_extent(-1,1)==-EINVAL);
    assert(fuse_validate_write_extent(0,(size_t)INT_MAX+1)==-EFBIG);
    assert(!fuse_validate_write_extent((off_t)(limit-1),1));
    assert(fuse_validate_write_extent((off_t)(limit-1),2)==-EFBIG);
    assert(efs_write_extent_valid(UINT64_MAX,2,EFS_CHUNK_SIZE)==EFS_ERR_INVAL);
    assert(efs_write_extent_valid(0,1,1)==EFS_ERR_INVAL);
    setenv("EFS_DCACHE_HARD_BYTES","33554432",1);
    setenv("EFS_DCACHE_DRAIN_BYTES","33554432",1);
    for(int i=0;i<DCACHE_SHARDS;i++) assert(!pthread_mutex_init(&g_dcache.shard[i],NULL));
    /* a partial store brings its record, as write() does (K474) */
    static uint64_t *rec; struct dcache_init in={0,0,0,0,1,0,&rec};
#define SPARSE (assert(rec || (rec=efs_buf_record_alloc(DCACHE_OWN_BYTES))), &in)
#define PART ((uint64_t)EFS_CHUNK_SIZE+DCACHE_OWN_BYTES)
    /* More distinct sparse chunks than fit in the hard limit cannot install. */
    const uint32_t parts=(32u<<20)/PART;
    for(uint32_t ci=0;ci<parts;ci++) {
        uint8_t *p=efs_buf_alloc(EFS_CHUNK_SIZE); assert(p); p[0]=42;
        assert(!dcache_store_owned(1,ci,p,EFS_CHUNK_SIZE,SPARSE));
    }
    assert(g_live==parts*PART);
    assert(!efs_buf_alloc(PART)); /* K501: no room for another part with its record */
    assert(dirty_bytes==parts*(uint64_t)EFS_CHUNK_SIZE);
    assert(efs_dcache_pressure_ino(0)==1 && !efs_dcache_pressure_ino(1));
    flush_error=EFS_ERR_IO;
    assert(fuse_write_admit(1,0)==-EIO);
    /* K171: two drains of the one file with no known outcome; one more pass at once, which sends nothing, then the
     * wait to the bound, and EIO only then. */
    assert(drains==2 && lost_waits==2 && trims==3 && dirty_bytes==parts*(uint64_t)EFS_CHUNK_SIZE);
    assert(entry(0)->data[0]==42 && g_reserved==0 && g_meta_reserved==0);
    flush_error=EFS_ERR_QUOTA;
    assert(fuse_write_admit(1,0)==-ENOSPC);
    assert(entry(0)->data[0]==42 && dirty_bytes==parts*(uint64_t)EFS_CHUNK_SIZE);
    flush_error=0;
    assert(!fuse_write_admit(1,0));
    efs_buf_unreserve();
    assert(!g_live && !dirty_bytes && !g_reserved && !g_meta_reserved);
    /* Drain before exhaustion: this request still fits the hard bound,
     * but retaining the entire backlog would outlive a bounded live PUT. */
    for(uint32_t ci=0;ci<128;ci++) {
        uint8_t *body=efs_buf_alloc(EFS_CHUNK_SIZE);assert(body);
        assert(!dcache_store_owned(1,ci,body,EFS_CHUNK_SIZE,SPARSE));
    }
    int before_drains=drains;
    assert(efs_buf_should_drain());
    assert(!fuse_write_admit(1,0));
    assert(drains>before_drains && !g_live && !dirty_bytes);
    efs_buf_unreserve();
    /* Same generation, newer snapshot: older REPORT must retain all ranges. */
    uint8_t *p=efs_buf_alloc(EFS_CHUNK_SIZE); assert(p); p[0]=43;
    assert(!dcache_store_owned(1,0,p,EFS_CHUNK_SIZE,SPARSE));
    struct dcache_ent *e=entry(0); e->dirty=0;e->pin_held=0;e->on_dirty=0;
    e->object_gen=9;e->object_seq=6;e->object_delta_len=1;
    assert(e->wend==1); /* K188: the own written end of the one-byte range */
    dcache_add_range(e,100,10);dcache_add_range(e,4,2);assert(e->wend==110);
    own_add(e,4,2);
    assert(!dcache_note_committed(1,0,0,9,5));
    assert(e->data==p && own_runs(e)>=1 && dcache_keep_on_drop(e) && e->wend==110);
    dcache_drop_locked(1,0,1);
    assert(e->data==p);
    /* A concurrent patch stays owned even after its preceding PUT commits. */
    e->dirty=1;
    assert(dcache_note_committed(1,0,0,9,6));
    assert(e->data==p && own_runs(e)>=1 && dcache_keep_on_drop(e) && e->wend==110);
    e->dirty=0;
    /* New snapshot clears dirty before its PUT completes: object_seq
     * still names the preceding span. Its ACK must not free the newer
     * truncate-tail body, clear ranges or release its eviction pin. */
    e->snap_seq=7;e->pin_held=1;
    assert(dcache_note_committed(1,0,0,9,6));
    assert(e->data==p && e->data[0]==43 && own_runs(e)>=1 && e->pin_held);
    dcache_drop_locked(1,0,1);assert(e->data==p);
    e->object_gen=10;e->object_seq=7;e->stored_end=110;
    assert(!dcache_note_committed(1,0,0,9,6) && e->data==p);
    assert(e->wend==110);
    /* K171: a queued writer's wait is renewed by a commit that returns the body (above, the re-dirtied slot returned
     * none), so PUTs whose REPORT fails renew nothing. Its request fits: no new low of what it is short of. */
    struct efs_buf_pressure_waiter queued={0};
    efs_buf_pressure_begin(&queued);efs_buf_pressure_need(EFS_CHUNK_SIZE,0);
    {   /* A completed PUT returns no room (the first upload renews inside the PUT: test_fold_observation.py). */
        uint8_t *body=efs_buf_alloc(EFS_CHUNK_SIZE);assert(body);
        assert(!dcache_store_owned(1,401,body,EFS_CHUNK_SIZE,SPARSE));
        for(int again=0;again<2;again++) {
            CLEAN(entry(401));
            uint8_t *copy=efs_buf_alloc(EFS_CHUNK_SIZE);assert(copy);
            struct chunk_put_job acked={.ino=1,.ci=401,.rc=EFS_OK,.flush_seq=7};
            assert(dcache_flush_complete(&acked,&copy,EFS_CHUNK_SIZE)==EFS_OK && !copy);
            assert(!queued.moved_ms && entry(401)->data==body);
            entry(401)->dirty=1;entry(401)->on_dirty=1;dirty_bytes+=EFS_CHUNK_SIZE;
        }
        /* K171: a new body in the entry may renew once again; a replacement of the one it holds may not. */
        entry(401)->room_noted=1;
        uint8_t *next=efs_buf_alloc(EFS_CHUNK_SIZE);assert(next);
        assert(!dcache_store_owned(1,401,next,EFS_CHUNK_SIZE,SPARSE)&&entry(401)->data==next&&entry(401)->room_noted);
        dirty_bytes-=EFS_CHUNK_SIZE;entry(401)->dirty=0;entry(401)->on_dirty=0;own_zap(entry(401));efs_buf_free(entry(401)->data,entry(401)->len);entry(401)->data=NULL;
        entry(401)->on_dirty=0;
        next=efs_buf_alloc(EFS_CHUNK_SIZE);assert(next);
        assert(!dcache_store_owned(1,401,next,EFS_CHUNK_SIZE,SPARSE)&&!entry(401)->room_noted);
        entry(401)->pin_held=0;dcache_drop_locked(1,401,0);
    }
    e->dirty=1;assert(!queued.moved_ms&&dcache_note_committed(1,0,0,10,7)&&!queued.moved_ms&&e->data);
    e->dirty=0;
    assert(dcache_note_committed(1,0,0,10,7));
    assert(queued.moved_ms);
    assert(dcache_note_committed(1,0,0,10,7));queued.moved_ms=0;
    assert(dcache_note_committed(1,0,0,10,7)&&!queued.moved_ms); /* and a body returns once */
    efs_buf_pressure_end(&queued);
    assert(!e->data && !e->own && !dcache_keep_on_drop(e) && !g_live);
    assert(!e->wend); /* K188: applied, and the slot holds nothing newer */
    assert(!e->stored_end); /* K201: and no end of what it held */
    {   /* K188: stat's lookup, from the cached size down to the server's; past 64 empty chunks it walks the table. */
        const uint64_t cs=EFS_CHUNK_SIZE;
        const efs_ino_t me=5;
        assert(!efs_client_ino_written_end(me,0,200*cs));
        uint32_t s=dcache_slot(me,3),far=dcache_slot(me,70);
        static uint64_t was[64][16];memcpy(was,g_dcache.pressure_slots,sizeof(was));
        struct dcache_ent *a=&g_dcache.e[s],*b=&g_dcache.e[far];
        assert(s!=far&&!a->ino&&!a->next&&!b->ino&&!b->next);
        a->ino=b->ino=me;a->ci=3;b->ci=70;a->wend=7;b->wend=5;a->dirty=b->dirty=1;
        dcache_index_set(g_dcache.pressure_slots,s);dcache_index_set(g_dcache.pressure_slots,far);
        assert(efs_client_ino_written_end(me,0,71*cs)==70*cs+5);
        assert(efs_client_ino_written_end(me,0,10*cs)==3*cs+7);       /* highest chunk within the span */
        assert(efs_client_ino_written_end(me,3*cs+7,10*cs)==3*cs+7);  /* the caller's "none past above" */
        assert(!efs_client_ino_written_end(me,4*cs,10*cs));           /* below the span: not looked at */
        assert(efs_client_ino_written_end(me,0,300*cs)==70*cs+5);     /* the table walk */
        assert(!efs_client_ino_written_end(me,cs,cs));
        b->dirty=0;                                                  /* applied: no longer own */
        assert(efs_client_ino_written_end(me,0,71*cs)==3*cs+7&&efs_client_ino_written_end(me,0,300*cs)==3*cs+7);
        memset(a,0,sizeof(*a));memset(b,0,sizeof(*b));
        memcpy(g_dcache.pressure_slots,was,sizeof(was));
    }
    /* Full-image bytes survive a successful PUT until exact REPORT ACK. */
    p=efs_buf_alloc(EFS_CHUNK_SIZE);assert(p);p[0]=77;
    struct dcache_init full={.full=1};
    assert(!dcache_store_owned(1,0,p,EFS_CHUNK_SIZE,&full));
    e=entry(0);e->dirty=0;e->on_dirty=0;e->object_gen=12;e->object_seq=20;
    /* K225: the whole write() is in snapshots from the next sequence on; only an accepted one of those ends that. */
    assert(e->whole_seq==dcache_seq_now()+1);e->whole_seq=20;
    assert(e->wend==EFS_CHUNK_SIZE);
    dcache_flush_keep(1,0,p,EFS_CHUNK_SIZE,1,20);
    assert(e->data==p&&e->data[0]==77&&e->pin_held&&dcache_keep_on_drop(e));
    e->stalled=1;
    dcache_drop_locked(1,0,0);assert(e->data==p); /* even explicit cache drop */
    e->stalled=0;
    assert(!dcache_note_committed(1,0,12,12,19));assert(e->data==p&&e->whole_seq==20);
    e->writer=efs_writer_state_alloc(EFS_CHUNK_SIZE);assert(e->writer);
    e->writer->ranges.bytes.count=1;
    assert(dcache_note_committed(1,0,12,12,20));
    assert(e->data==p && e->writer && dcache_keep_on_drop(e) && !e->whole_seq);
    e->writer->ranges.bytes.count=0;
    assert(efs_writer_state_free(e->writer)==EFS_OK);e->writer=NULL;
    assert(dcache_note_committed(1,0,12,12,20));
    assert(!e->data&&!g_live&&!e->wend);
    /* K225: only the first object of a whole write() is UNCOND. A later image of the entry is a compare-and-swap on an
     * object of this client that claims no span: the first one, until a verdict names a newer one. A replay's object goes
     * on the base it was built on, with its view. */
    {
        p=efs_buf_alloc(EFS_CHUNK_SIZE);assert(p);
        assert(!dcache_store_owned(1,0,p,EFS_CHUNK_SIZE,&full));
        e=entry(0);e->whole_seq=30;
        struct efs_chunk_rec r={.ino=1,.chunk_index=0};
/* as the REPORT builds it (K500): the base the object's PUT was given, and the view stored with the object */
#define SENT(object,made_on,seq) (e->object_gen=(object),e->object_seq=(seq),e->object_span_base_gen=(made_on), \
        r.chunk_generation=(object),r.base_gen=(made_on),r.delta_len=0,r.delta_base_n=1,r.delta_base_seq=9, \
        dcache_cycle_sent(&r,(seq)))
#define IS(base,n) assert(r.base_gen==(base)&&r.delta_base_n==(n)&&r.delta_base_seq==((n)?9u:0u))
#define WHOLE(object,seq) SENT(object,EFS_CHUNK_BASE_UNCOND,seq)
        WHOLE(20,29);IS(EFS_CHUNK_BASE_UNCOND,1);assert(!e->sent_whole); /* before the write() */
        SENT(18,77,29);IS(77,1);assert(!e->sent_whole);                     /* K500: an older one merged on a base keeps it */
        r.delta_len=4;r.base_gen=EFS_CHUNK_BASE_UNCOND;r.chunk_generation=19;dcache_cycle_sent(&r,31);
        assert(!e->sent_whole&&r.base_gen==EFS_CHUNK_BASE_UNCOND);       /* a span is no image of it */
        WHOLE(21,30);IS(EFS_CHUNK_BASE_UNCOND,1);assert(e->sent_whole==21);
        WHOLE(21,30);IS(EFS_CHUNK_BASE_UNCOND,1);                        /* the same one again */
        /* the one before is given up, or stored with no answer: the next rests on it either way */
        WHOLE(22,31);IS(21,0);
        WHOLE(22,31);IS(21,0);assert(e->sent_whole==21);
        assert(!dcache_note_committed(1,0,18,18,29));assert(e->sent_whole==21&&e->whole_seq==30); /* an older verdict */
        /* committed and known, the patch waits: the entry stays UNCOND and keeps its range */
        own_set(e,4,4);e->snap_seq=31;
        assert(!dcache_note_committed(1,0,21,21,30));
        assert(!e->whole_seq&&e->sent_whole==21&&e->base_gen==EFS_CHUNK_BASE_UNCOND&&own_runs(e)>=1&&e->data);
        WHOLE(22,31);IS(21,0);
        WHOLE(23,32);IS(21,0);assert(e->sent_whole==21);                 /* no verdict for 22 yet */
        e->snap_seq=32;assert(!dcache_note_committed(1,0,22,22,31));assert(e->sent_whole==22);
        assert(!dcache_note_committed(1,0,0,22,31));assert(e->sent_whole==22); /* no object named: unchanged */
        assert(!dcache_note_committed(1,0,55,22,31));assert(e->sent_whole==22); /* a span's base is not our object */
        WHOLE(24,33);IS(22,0);
        /* a replay's object, built on a fetched base, keeps that base and view, and the next rests on it */
        SENT(25,77,34);IS(77,1);assert(e->sent_whole==25);
        SENT(25,77,34);IS(77,1);
        WHOLE(26,35);IS(25,0);
        e->object_gen=99;r.chunk_generation=26;r.base_gen=EFS_CHUNK_BASE_UNCOND;r.delta_base_n=1;r.delta_base_seq=9;
        e->object_span_base_gen=77;dcache_cycle_sent(&r,35);IS(25,0);    /* another object's base is not this one's */
        /* K500: the record says UNCOND though the entry has moved onto a base: it still chains */
        e->base_gen=99;WHOLE(27,36);IS(25,0);assert(e->sent_whole==25);
        e->base_gen=EFS_CHUNK_BASE_UNCOND;e->sent_whole=25;
        /* no chain: an unconditional entry with no whole write() is sent as before */
        e->sent_whole=0;WHOLE(24,33);IS(EFS_CHUNK_BASE_UNCOND,1);assert(!e->sent_whole);
        SENT(24,77,33);IS(77,1);assert(!e->sent_whole);
        /* K225: the oldest image sent with no accepted answer is the one waited for */
        e->unheard=0;e->sent_whole=0;e->whole_seq=36;
        WHOLE(50,36);assert(e->unheard==50&&e->unheard_seq==36);
        WHOLE(51,37);assert(e->unheard==50);
        (void)dcache_note_committed(1,0,49,49,35);assert(e->unheard==50);    /* an older image */
        (void)dcache_note_committed(1,0,77,52,38);assert(e->unheard==50);    /* a span's answer names its base */
        (void)dcache_note_committed(1,0,51,51,37);assert(!e->unheard);       /* a later image rests on it */
        e->whole_seq=36;e->sent_whole=0;WHOLE(53,39);assert(e->unheard==53);
        dcache_apply_init(e,&full);assert(!e->unheard);                      /* a new whole write() */
        /* a new whole write() starts again, and its replay's object counts while it is pending */
        e->sent_whole=5;dcache_apply_init(e,&full);assert(!e->sent_whole&&e->whole_seq);e->whole_seq=36;
        SENT(27,77,36);IS(77,1);assert(e->sent_whole==27);
        WHOLE(28,37);IS(27,0);
        SENT(29,0,38);IS(0,1);assert(e->sent_whole==29);                 /* a replay on an empty row */
        /* committed with nothing waiting: the chain ends and the body goes; a later patch is not an UNCOND image */
        e->whole_seq=40;CLEAN(e);own_zap(e);
        e->object_gen=31;e->object_seq=40;e->snap_seq=40;
        unsigned kept=rd_images;
        assert(dcache_note_committed(1,0,31,31,40));assert(!e->data&&!g_live&&rd_images==kept&&!e->sent_whole);
        p=efs_buf_alloc(EFS_CHUNK_SIZE);assert(p);
        assert(!dcache_store_owned(1,0,p,EFS_CHUNK_SIZE,SPARSE));e=entry(0);
        assert(e->base_gen!=EFS_CHUNK_BASE_UNCOND&&!e->sent_whole&&!e->whole_seq);
        e->sent_whole=5;SENT(30,e->base_gen,41);IS(e->base_gen,1);assert(e->sent_whole==5); /* on a base: no chain */
        CLEAN(e);dcache_pin_release(e);
        own_zap(e);efs_buf_free(e->data,EFS_CHUNK_SIZE);e->data=NULL;e->len=0;e->have_base=0;e->object_gen=0;
#undef WHOLE
#undef SENT
#undef IS
    }
    /* Failed PUT re-dirties the retained body; caller frees its snapshot. */
    p=efs_buf_alloc(EFS_CHUNK_SIZE); assert(p); p[0]=44;
    assert(!dcache_store_owned(1,0,p,EFS_CHUNK_SIZE,SPARSE));
    e=entry(0);CLEAN(e);
    uint8_t *failed_copy=efs_buf_alloc(EFS_CHUNK_SIZE);assert(failed_copy);
    memcpy(failed_copy,p,EFS_CHUNK_SIZE);
    dcache_flush_keep(1,0,failed_copy,EFS_CHUNK_SIZE,0,e->committed_seq+1); /* a snapshot newer than the last REPORT */
    assert(e->data==p && e->dirty && e->data[0]==44);
    assert(g_live==EFS_CHUNK_SIZE+PART);
    efs_buf_free(failed_copy,EFS_CHUNK_SIZE);
    assert(g_live==PART);
    dcache_drop_locked(1,0,0);
    assert(!g_live);
    /* A full pipe fails while the next chunk already owns a clean snapshot.
     * Its retained body must be re-dirtied even though it never entered PUT. */
    struct flush_pipe failed_pipe;flush_pipe_init(&failed_pipe);
    pipe_windows_closed=0;
    uint64_t pipe_dirty_before=dirty_bytes;
    for(uint32_t j=0;j<=EFS_WRITE_PIPELINE;j++) {
        uint32_t ci=300+j;
        uint8_t *body=efs_buf_alloc(EFS_CHUNK_SIZE);assert(body);body[0]=91;
        assert(!dcache_store_owned(1,ci,body,EFS_CHUNK_SIZE,SPARSE));
        struct dcache_ent *incoming=entry(ci);
        CLEAN(incoming);
        uint8_t *snapshot=efs_buf_alloc(EFS_CHUNK_SIZE);assert(snapshot);
        memcpy(snapshot,body,EFS_CHUNK_SIZE);
        int rc=flush_pipe_add(&failed_pipe,1,ci,snapshot,EFS_CHUNK_SIZE,0,7,0,0,0,NULL);
        assert(rc==(j==EFS_WRITE_PIPELINE?EFS_ERR_IO:EFS_OK));
    }
    assert(failed_pipe.n==0 && pipe_windows_closed==EFS_WRITE_PIPELINE+1);
    assert(dirty_bytes==pipe_dirty_before+(EFS_WRITE_PIPELINE+1)*(uint64_t)EFS_CHUNK_SIZE);
    for(uint32_t j=0;j<=EFS_WRITE_PIPELINE;j++) {
        uint32_t ci=300+j;struct dcache_ent *retained=entry(ci);
        assert(retained->dirty && retained->on_dirty && retained->data[0]==91);
        dcache_drop_locked(1,ci,0);
    }
    assert(dirty_bytes==pipe_dirty_before && !g_live);
    assert(!failed_pipe.ok);
    {   /* K171: a failed PUT of a chunk that is gone leaves nothing to send again: counted as done. */
        struct flush_pipe gone;flush_pipe_init(&gone);gone_put=1;
        uint8_t *body=efs_buf_alloc(EFS_CHUNK_SIZE);assert(body);
        assert(!dcache_store_owned(1,400,body,EFS_CHUNK_SIZE,SPARSE));
        CLEAN(entry(400));
        uint8_t *snapshot=efs_buf_alloc(EFS_CHUNK_SIZE);assert(snapshot);
        assert(flush_pipe_add(&gone,1,400,snapshot,EFS_CHUNK_SIZE,0,7,0,0,0,NULL)==EFS_OK);
        assert(flush_pipe_drain(&gone)==EFS_OK && gone.ok==1);
        gone_put=0;entry(400)->pin_held=0;dcache_drop_locked(1,400,0);assert(!g_live);
    }
    /* Typed ownership alone protects against legacy drop/replacement/reuse. */
    uint32_t owned_slot=dcache_slot(1,0);
    struct dcache_ent *owned=&g_dcache.e[owned_slot];
    /* K201: a slot taken for another chunk keeps no end of the one it held. */
    owned->ino=7;owned->ci=1;owned->wend=owned->stored_end=5;owned->whole_seq=owned->sent_whole=3;
    p=efs_buf_alloc(EFS_CHUNK_SIZE);assert(p);
    owned->unheard=9;assert(dcache_take(owned,1,0,p,EFS_CHUNK_SIZE)==EFS_OK&&!owned->unheard);
    assert(!owned->wend && !owned->stored_end && !owned->whole_seq && !owned->sent_whole);
    owned->dirty=0;owned->on_dirty=0;dcache_pin_release(owned);dcache_note_dirty_bytes(-(int64_t)EFS_CHUNK_SIZE);
    efs_buf_free(owned->data,EFS_CHUNK_SIZE);owned->data=NULL;owned->len=0;owned->have_base=0;
    owned->ino=1;owned->ci=0;
    owned->writer=efs_writer_state_alloc(EFS_CHUNK_SIZE);assert(owned->writer);
    owned->writer->ranges.bytes.count=1;
    assert(dcache_keep_on_drop(owned) && !dcache_metadata_idle(owned));
    dcache_drop_locked(1,0,0);assert(owned->writer && owned->ino==1);
    p=efs_buf_alloc(EFS_CHUNK_SIZE);assert(p);
    assert(dcache_take(owned,1,0,p,EFS_CHUNK_SIZE)==EFS_ERR_BUSY);
    assert(!owned->data);efs_buf_free(p,EFS_CHUNK_SIZE);
    owned->writer->ranges.bytes.count=0;owned->writer->has_publication=1;
    dcache_drop_locked(1,0,0);assert(owned->writer);
    owned->writer->has_publication=0;
    dcache_drop_locked(1,0,0);assert(!owned->writer && !g_metadata);
    struct dcache_ent *idle=efs_buf_metadata_alloc(sizeof(*idle));assert(idle);
    idle->writer=efs_writer_state_alloc(EFS_CHUNK_SIZE);assert(idle->writer);
    owned->next=idle;dcache_index_set(g_dcache.chain_slots,owned_slot);
    assert(dcache_chain_reuse(owned_slot)==idle && !idle->writer);
    assert(g_metadata==sizeof(*idle));
    idle->writer=efs_writer_state_alloc(EFS_CHUNK_SIZE);assert(idle->writer);
    efs_dcache_trim_metadata();assert(!owned->next && !g_metadata);
    /* Binding must not invent authority for previously accepted bytes. */
    owned->ino=1;owned->ci=0;owned->data=efs_buf_alloc(EFS_CHUNK_SIZE);
    owned->len=EFS_CHUNK_SIZE;assert(owned->data);owned->data[0]=77;
    struct efs_msg_inode_writer_view_reply view={.ino=1,.generation=7};
    owned->dirty=1;
    assert(efs_dcache_bind_writer(1,7,0,&view)==EFS_ERR_BUSY && !owned->writer);
    owned->dirty=0;owned->pin_held=1;
    assert(efs_dcache_bind_writer(1,7,0,&view)==EFS_ERR_BUSY && !owned->writer);
    owned->pin_held=0;view.generation=8;
    assert(efs_dcache_bind_writer(1,7,0,&view)!=EFS_OK && !owned->writer);
    view.generation=7;
    assert(efs_dcache_bind_writer(1,7,0,&view)==EFS_OK);
    assert(owned->writer->ranges.ino==1 && owned->writer->ranges.generation==7);
    assert(owned->data[0]==77 && !owned->dirty);
    owned->writer->ranges.bytes.chunk_size*=2;
    struct efs_writer_state bad_geometry=*owned->writer;
    assert(efs_dcache_bind_writer(1,7,0,&view)==EFS_ERR_INVAL);
    assert(!memcmp(owned->writer,&bad_geometry,sizeof(bad_geometry)) && owned->data[0]==77);
    owned->writer->ranges.bytes.chunk_size/=2;
    uint64_t charged_metadata=g_metadata;
    assert(efs_dcache_bind_writer(1,7,0,&view)==EFS_OK && g_metadata==charged_metadata);
    view.authority_epoch=1;view.history.count=1;
    view.history.entries[0]=(struct efs_content_fence){1, 100, 0};
    assert(efs_dcache_bind_writer(1,7,0,&view)==EFS_OK);
    view.authority_epoch=0;view.history.count=0;
    assert(efs_dcache_bind_writer(1,7,0,&view)==EFS_ERR_STALE);
    view.authority_epoch=1;view.history.count=1;
    view.history.entries[0]=(struct efs_content_fence){1, 100, 0};
    struct efs_msg_lane_writer_view_reply cached_view={.view=view,.chunk_size=owned->len};
    uint8_t patch[4]={1,2,3,4};
    uint8_t original_byte=owned->data[10];
    assert(efs_dcache_write_lane(1,8,0,&cached_view,10,patch,4)!=EFS_OK);
    assert(!owned->dirty && owned->data[10]==original_byte);
    assert(efs_dcache_write_lane(1,7,0,&cached_view,10,patch,4)==EFS_OK);
    assert(owned->dirty && owned->pin_held && !memcmp(owned->data+10,patch,4));
    uint8_t *cached_copy=malloc(owned->len);assert(cached_copy);
    struct efs_writer_plan cached_plan;
    struct efs_msg_inode_getchunks_reply *cached_base=calloc(1,sizeof(*cached_base));assert(cached_base);
    cached_base->ino=1;cached_base->generation=7;cached_base->authority_epoch=1;
    assert(efs_dcache_snapshot_lane(1,7,0,&cached_view,cached_base,&cached_plan,cached_copy,owned->len)==EFS_OK);
    assert(cached_copy[0]==0 && !memcmp(cached_copy+10,patch,4));
    assert(efs_dcache_snapshot_publication(1,7,0,&cached_view,cached_base,&cached_plan,cached_copy,owned->len)==EFS_OK);
    uint64_t sequence=cached_plan.cache_sequence;assert(sequence);
    assert(efs_dcache_begin_publication(1,8,0,&cached_plan,10)==EFS_ERR_INVAL);
    assert(efs_dcache_begin_publication(1,7,0,&cached_plan,10)==EFS_OK);
    struct efs_chunk_rec uploaded={.ino=1,.chunk_generation=10},report;
    for(unsigned i=0;i<EFS_NUM_FRAGMENTS;i++) uploaded.nodes[i]=i+1;
    assert(efs_dcache_complete_publication(1,7,0,10,sequence,EFS_OK)==EFS_ERR_BUSY);
    assert(efs_dcache_finish_publication(1,7,0,10,sequence,EFS_OK,&uploaded)==EFS_OK);
    assert(efs_dcache_publication_report(1,7,0,10,sequence,&report)==EFS_OK);
    assert(report.file_generation==7 && report.publish_flags==3 && report.base_gen==0);
    assert(efs_dcache_publication_report(1,7,0,10,sequence,(void *)owned->data)==EFS_ERR_INVAL);
    assert(efs_dcache_complete_publication(1,7,0,10,sequence,EFS_ERR_STALE)==EFS_ERR_STALE);
    assert(owned->writer->has_publication && owned->dirty && owned->pin_held);

    assert(efs_dcache_snapshot_lane(1,7,0,&cached_view,cached_base,&cached_plan,cached_copy,owned->len)==EFS_ERR_BUSY);
    struct efs_msg_publication request;
    assert(efs_dcache_publication_request(1,7,0,10,sequence,100,&request)==EFS_OK);
    assert(request.size==100);
    assert(efs_dcache_publication_request(1,7,0,10,sequence,999,&request)==EFS_OK && request.size==100);
    assert(efs_dcache_publication_request(1,7,0,10,sequence,999,(void *)owned->data)==EFS_ERR_INVAL);
    struct efs_msg_publication_reply outcome={0};
    assert(efs_dcache_publication_result(1,7,0,10,sequence,&outcome)==EFS_ERR_BUSY);
    assert(owned->writer->has_publication && owned->dirty && owned->pin_held);
    outcome.state=EFS_PUBLICATION_PENDING;outcome.verdict=EFS_META_PUBLICATION_PENDING;
    memcpy(outcome.digest,owned->writer->publication.result_digest,EFS_HASH_SIZE);
    assert(efs_dcache_publication_result(1,7,0,10,sequence,&outcome)==EFS_ERR_BUSY);
    assert(owned->writer->has_publication && owned->dirty && owned->pin_held && owned->data);
    outcome.state=EFS_PUBLICATION_APPLY_PENDING;outcome.verdict=EFS_META_PUBLICATION_PENDING;
    outcome.receipt_index=55;outcome.receipt_term=8;
    assert(efs_dcache_publication_result(1,7,0,10,sequence,&outcome)==EFS_ERR_BUSY);
    assert(owned->writer->has_publication && owned->dirty && owned->pin_held && owned->data);
    outcome.state=EFS_PUBLICATION_RETIRED;outcome.verdict=EFS_META_PUBLICATION_RETIRED;
    memcpy(outcome.digest,owned->writer->publication.result_digest,EFS_HASH_SIZE);
    assert(efs_dcache_publication_result(1,7,0,10,sequence,&outcome)==EFS_ERR_BUSY);
    assert(owned->writer->has_publication && owned->dirty && owned->pin_held && owned->data);
    memset(outcome.digest,0,sizeof(outcome.digest));
    outcome.state=EFS_PUBLICATION_REJECTED;outcome.verdict=EFS_ERR_STALE;
    assert(efs_dcache_publication_result(1,7,0,10,sequence,&outcome)==EFS_ERR_STALE);
    assert(owned->writer->has_publication && owned->dirty && owned->pin_held);
    memcpy(outcome.digest,owned->writer->publication.result_digest,EFS_HASH_SIZE);
    assert(efs_dcache_publication_result(1,7,0,10,sequence,&outcome)==EFS_ERR_STALE);
    assert(!owned->writer->has_publication && owned->dirty && owned->pin_held && owned->data);
    assert(owned->writer->ranges.bytes.count && !owned->object_gen);
    assert(efs_dcache_snapshot_publication(1,7,0,&cached_view,cached_base,&cached_plan,cached_copy,owned->len)==EFS_OK);
    sequence=cached_plan.cache_sequence;
    struct efs_opid put_identity;assert(!efs_client_publication_id(sequence,&put_identity));
    uint64_t ticket_object=efs_meta_candidate_gen(put_identity.client_uuid,1,sequence,0,0);
    uploaded.chunk_generation=ticket_object;uploaded.publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT;
    assert(efs_dcache_begin_publication(1,7,0,&cached_plan,ticket_object)==EFS_OK);
    assert(efs_dcache_finish_publication(1,7,0,ticket_object,sequence,EFS_OK,&uploaded)==EFS_OK);
    assert(!efs_dcache_publication_report(1,7,0,ticket_object,sequence,&report));
    struct efs_meta_pub ticket_pub;assert(!efs_publication_from_rec(&report,101,&ticket_pub));
    ticket_pub.publication_id=put_identity;ticket_pub.put_id=put_identity;
    ticket_pub.put_fragment_len=EFS_MIN_CHUNK_SIZE/2;ticket_pub.put_member_mask=7;
    struct efs_put_ticket ticket;assert(!efs_put_ticket_from_pub(&ticket_pub,&ticket));
    assert(!efs_dcache_publication_request_ticketed(1,7,0,ticket_object,sequence,101,&ticket,&request));
    assert(request.ticketed && request.size==101 && request.put_id.seq==sequence);
    uint8_t bound_digest[EFS_HASH_SIZE];memcpy(bound_digest,owned->writer->publication.result_digest,EFS_HASH_SIZE);
    ticket.body_digest[0]^=1;
    assert(efs_dcache_publication_request_ticketed(1,7,0,ticket_object,sequence,999,&ticket,&request)==EFS_ERR_STALE);
    assert(efs_dcache_publication_request(1,7,0,ticket_object,sequence,999,&request)==EFS_ERR_STALE);
    assert(!memcmp(bound_digest,owned->writer->publication.result_digest,EFS_HASH_SIZE));
    ticket.body_digest[0]^=1;
    assert(!efs_dcache_publication_request_ticketed(1,7,0,ticket_object,sequence,999,&ticket,&request) && request.size==101);
    outcome.state=EFS_PUBLICATION_COMMITTED;outcome.verdict=EFS_OK;
    memcpy(outcome.digest,owned->writer->publication.result_digest,EFS_HASH_SIZE);
    assert(efs_dcache_publication_result(1,7,0,ticket_object,sequence,&outcome)==EFS_OK);
    assert(!owned->dirty && !owned->pin_held && !owned->data);
    free(cached_base);free(cached_copy);

    dcache_drop_locked(1,0,0);assert(!owned->writer && !g_metadata && !g_live);
    /* A publication carrying the reserved flag is refused without
     * disturbing ownership; the plain path then completes. */
    cached_view=(struct efs_msg_lane_writer_view_reply){.view={.ino=777,.generation=7},
        .chunk_size=EFS_MIN_CHUNK_SIZE};
    assert(!efs_dcache_admit_lane_write(777,7,0,&cached_view,0,patch,4));
    struct dcache_ent *reserved_entry=dcache_find_meta(dcache_slot(777,0),777,0);
    struct efs_msg_inode_getchunks_reply *reserved_base=calloc(1,sizeof(*reserved_base));assert(reserved_base);
    reserved_base->ino=777;reserved_base->generation=7;
    uint8_t reserved_image[EFS_MIN_CHUNK_SIZE];struct efs_writer_plan reserved_plan;
    assert(!efs_dcache_snapshot_publication(777,7,0,&cached_view,reserved_base,
        &reserved_plan,reserved_image,sizeof(reserved_image)));
    sequence=reserved_plan.cache_sequence;
    struct efs_chunk_rec reserved_put={.ino=777,.chunk_generation=77,
        .publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT|EFS_CHUNK_REC_F_RESERVED};
    for(unsigned i=0;i<3;i++)reserved_put.nodes[i]=i+1;
    assert(!efs_dcache_begin_publication(777,7,0,&reserved_plan,77));
    assert(efs_dcache_finish_publication(777,7,0,77,sequence,EFS_OK,&reserved_put)==EFS_ERR_INVAL);
    assert(!reserved_entry->writer->publication_ready && reserved_entry->dirty &&
        reserved_entry->writer->ranges.bytes.count && !memcmp(reserved_entry->data,patch,4));
    struct efs_chunk_rec plain_put=reserved_put;plain_put.publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT;
    assert(!efs_dcache_finish_publication(777,7,0,77,sequence,EFS_OK,&plain_put));
    assert(!efs_dcache_publication_request(777,7,0,77,sequence,4,&request));
    assert(!(request.rec.publish_flags&EFS_CHUNK_REC_F_RESERVED));
    outcome=(struct efs_msg_publication_reply){.state=EFS_PUBLICATION_COMMITTED};
    memcpy(outcome.digest,reserved_entry->writer->publication.result_digest,EFS_HASH_SIZE);
    assert(!efs_dcache_publication_result(777,7,0,77,sequence,&outcome));
    assert(!reserved_entry->dirty && !reserved_entry->pin_held && !reserved_entry->data);
    free(reserved_base);dcache_drop_locked(777,0,0);assert(!g_metadata && !g_live);
    /* Fresh typed admission reserves exact sparse ownership; gaps never become
     * readable just because the body exists. Failure cannot adopt legacy bytes. */
    cached_view=(struct efs_msg_lane_writer_view_reply){.view={.ino=555,.generation=7,.chunk_index=0}};
    cached_view.chunk_size=EFS_MIN_CHUNK_SIZE;
    assert(efs_dcache_admit_lane_write(555,7,0,&cached_view,10,patch,4)==EFS_OK);
    struct dcache_ent *fresh=dcache_find_meta(dcache_slot(555,0),555,0);
    assert(fresh && fresh->writer && fresh->dirty && fresh->pin_held && !fresh->have_base);
    assert(dcache_range_covered(fresh,10,4) && !dcache_range_covered(fresh,9,5));
    assert(efs_dcache_admit_lane_write(555,7,0,&cached_view,20,patch,4)==EFS_OK);
    assert(!dcache_range_covered(fresh,10,14));
    assert(efs_dcache_admit_lane_write(555,8,0,&cached_view,10,patch,4)!=EFS_OK);
    struct efs_msg_inode_getchunks_reply *read_base=calloc(1,sizeof(*read_base));assert(read_base);
    read_base->ino=555;read_base->generation=7;
    uint8_t read_image[EFS_MIN_CHUNK_SIZE];memset(read_image,0x33,sizeof(read_image));
    assert(efs_dcache_overlay_lane(555,7,0,&cached_view,read_base,read_image,sizeof(read_image))==EFS_OK);
    assert(!memcmp(read_image+10,patch,4) && read_image[14]==0x33 && !memcmp(read_image+20,patch,4));
    cached_view.view.authority_epoch=1;cached_view.view.history.count=1;
    cached_view.view.history.entries[0]=(struct efs_content_fence){1, 12, 0};read_base->authority_epoch=1;
    memset(read_image,0x33,sizeof(read_image));
    assert(efs_dcache_overlay_lane(555,7,0,&cached_view,read_base,read_image,sizeof(read_image))==EFS_OK);
    assert(!memcmp(read_image+10,patch,2) && read_image[12]==0x33 && read_image[20]==0x33);
    cached_view.view.oldest_complete_epoch=1;
    memset(read_image,0x33,sizeof(read_image));
    assert(efs_dcache_overlay_lane(555,7,0,&cached_view,read_base,read_image,sizeof(read_image))==EFS_ERR_STALE);
    for(unsigned i=0;i<sizeof(read_image);i++)assert(read_image[i]==0x33);
    cached_view.view.oldest_complete_epoch=0;read_base->generation=8;
    assert(efs_dcache_overlay_lane(555,7,0,&cached_view,read_base,read_image,sizeof(read_image))==EFS_ERR_STALE);
    read_base->generation=7;
    assert(efs_dcache_overlay_lane(555,7,0,&cached_view,read_base,fresh->data,fresh->len)==EFS_ERR_INVAL);
    assert(efs_dcache_retire_clipped(555,7,0,&cached_view,read_base)==EFS_ERR_BUSY);
    cached_view.view.history.entries[0].size=9;
    assert(efs_dcache_retire_clipped(555,7,0,&cached_view,read_base)==EFS_OK);
    assert(!fresh->data && !fresh->dirty && !fresh->pin_held && !efs_writer_state_owned(fresh->writer));
    /* Idle typed body reuse preserves extra accounting for the same FileID;
     * it never transfers that obligation to another generation. */
    fresh->present_extra=1;cached_view.view.generation=8;
    assert(efs_dcache_admit_lane_write(555,8,0,&cached_view,10,patch,4)==EFS_ERR_BUSY);
    assert(!fresh->data && fresh->present_extra);
    cached_view.view.generation=7;
    assert(!efs_dcache_admit_lane_write(555,7,0,&cached_view,10,patch,4));
    assert(fresh->data && fresh->present_extra && efs_writer_state_owned(fresh->writer));
    cached_view.view.authority_epoch=2;cached_view.view.history.count=2;
    cached_view.view.history.entries[1]=(struct efs_content_fence){2, 0, 0};read_base->authority_epoch=2;
    assert(!efs_dcache_retire_clipped(555,7,0,&cached_view,read_base));
    assert(!fresh->data && fresh->present_extra);
    free(read_base);
    dcache_drop_locked(555,0,0);assert(!g_metadata && !g_live);
    /* Snapshot outputs must never overwrite body/state through partial aliases. */
    uint32_t cs=EFS_MIN_CHUNK_SIZE;
    uint8_t *body=malloc(cs+1), *copy=malloc(cs); assert(body && copy);
    memset(body,77,cs+1);
    struct efs_writer_state *writer=NULL;
    view=(struct efs_msg_inode_writer_view_reply){.ino=1,.generation=7};
    struct efs_msg_lane_writer_view_reply lane_view={.view=view,.chunk_size=cs*2};
    assert(efs_writer_state_write_lane(&writer,&lane_view,body,cs,0,body,8)==EFS_ERR_PROTO);
    assert(!writer && body[0]==77);
    lane_view.chunk_size=cs;lane_view.reserved=1;
    assert(efs_writer_state_write_lane(&writer,&lane_view,body,cs,0,body,8)!=EFS_OK);
    assert(!writer);lane_view.reserved=0;
    assert(efs_writer_state_write_lane(&writer,&lane_view,body,cs,0,body,8)==EFS_OK);
    struct efs_msg_inode_getchunks_reply *base=calloc(1,sizeof(*base));assert(base);
    base->ino=1;base->generation=7;
    struct efs_writer_plan plan, saved_plan;memset(&plan,0x5a,sizeof(plan));saved_plan=plan;
    assert(efs_writer_state_snapshot(writer,&view,base,body,cs,&plan,body+1)==EFS_ERR_INVAL);
    assert(body[0]==77 && body[cs]==77 && !memcmp(&plan,&saved_plan,sizeof(plan)));
    assert(efs_writer_state_snapshot(writer,&view,base,body,cs,(void *)copy,copy)==EFS_ERR_INVAL);
    assert(efs_writer_state_snapshot(writer,&view,base,body,cs,&plan,(void *)writer)==EFS_ERR_INVAL);
    assert(efs_writer_state_snapshot(writer,&view,base,body,cs,&plan,copy)==EFS_OK);
    assert(copy[0]==77 && copy[8]==0);
    saved_plan=plan;lane_view.chunk_size=cs*2;
    assert(efs_writer_state_snapshot_lane(writer,&lane_view,base,body,cs,&plan,copy)==EFS_ERR_PROTO);
    assert(!memcmp(&plan,&saved_plan,sizeof(plan)) && copy[0]==77);
    lane_view.chunk_size=cs;
    assert(efs_writer_state_snapshot_lane(writer,&lane_view,base,body,cs,&plan,copy)==EFS_OK);
    ++base->generation;
    assert(efs_writer_state_snapshot_lane(writer,&lane_view,base,body,cs,&plan,copy)==EFS_ERR_STALE);
    --base->generation;
    struct efs_writer_plan forged=plan;
    forged.original.ranges[0].len=forged.surviving.ranges[0].len=4;
    assert(efs_writer_state_put(writer,&forged,19,2)==EFS_ERR_STALE);
    assert(!writer->has_publication && writer->ranges.bytes.ranges[0].len==8);
    assert(efs_writer_state_begin_put(writer,&plan,19,2)==EFS_OK);
    assert(efs_writer_state_report(writer,19,2,EFS_OK)==EFS_ERR_BUSY);
    assert(efs_writer_state_finish_put(writer,20,2,EFS_OK)==EFS_ERR_STALE);
    assert(efs_writer_state_finish_put(writer,19,2,EFS_ERR_NET)==EFS_ERR_NET);
    assert(!writer->has_publication && writer->ranges.bytes.count);
    assert(efs_writer_state_begin_put(writer,&plan,19,3)==EFS_OK);
    assert(efs_writer_state_finish_put(writer,19,3,EFS_OK)==EFS_OK);
    assert(efs_writer_state_finish_put(writer,19,3,EFS_ERR_NET)==EFS_ERR_BUSY);
    assert(writer->has_publication && writer->publication_ready);

    assert(efs_writer_state_report(writer,19,3,EFS_OK)==EFS_OK);
    assert(efs_writer_state_write_lane(&writer,&lane_view,body,cs,500,body,4)==EFS_OK);
    assert(efs_writer_state_retire_clipped(writer,&lane_view,base)==EFS_ERR_BUSY);
    lane_view.view.authority_epoch=1;lane_view.view.history.count=1;
    lane_view.view.history.entries[0]=(struct efs_content_fence){1, 100, 0};
    base->authority_epoch=1;
    assert(efs_writer_state_retire_clipped(writer,&lane_view,base)==EFS_OK);
    assert(!efs_writer_state_owned(writer) && writer->ranges.observed_epoch==1);
    assert(efs_writer_state_free(writer)==EFS_OK);free(body);free(copy);free(base);
    /* Saturate the real metadata allocator with published, body-less nodes.
     * An unresolved and a stalled node must survive pressure reclamation. */
    struct dcache_ent *head=&g_dcache.e[0];
    while (1) {
        struct dcache_ent *n=efs_buf_metadata_alloc(sizeof(*n));
        if (!n) break;
        n->ino=77;n->object_gen=9;n->object_seq=2;
        n->committed_object=9;n->committed_seq=2;
        n->next=head->next;head->next=n;dcache_index_set(g_dcache.chain_slots,0);
    }
    struct dcache_ent *pending=head->next;
    struct dcache_ent *stalled=pending->next;
    pending->committed_seq=1;stalled->stalled=1;
    assert(!g_live && g_metadata>=(8ull<<20)-sizeof(*pending));
    assert(efs_buf_reserve_request(1,4096)==EFS_ERR_BUSY);
    assert(!fuse_write_admit(1,0));efs_buf_unreserve();
    assert(head->next==pending && pending->next==stalled && !stalled->next);
    assert(g_metadata==2*sizeof(*pending));
    pending->committed_seq=2;stalled->stalled=0;
    efs_dcache_trim_metadata();assert(!g_metadata && !head->next);
    /* Local congestion is retryable, never a filesystem-full verdict. */
    assert(fuse_write_admit(16ull<<20,0)==-EAGAIN);
    puts("test_client_memory: OK (sparse bound, failed PUT/pressure retention, commit identity)");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-memory-test-') as d:
    p=Path(d)/'test.c';p.write_text(source)
    cmd=[os.environ.get('CC','cc'),'-std=gnu11','-D_GNU_SOURCE','-O1','-g','-pthread',f'-I{root}/include',f'-I{root}/src/common',f'-I{root}/src/client',str(p),str(root/'src/common/common.c'),str(root/'src/kv/kv_key.c'),str(root/'src/sim/opid.c'),'-o',str(p.with_suffix(''))]
    if '--sanitize' in sys.argv: cmd[1:1]=['-fsanitize=address,undefined']
    subprocess.run(cmd,check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)

# Exercise the actual read-cache trim independently: pending reads and
# zero-copy reply pins must not lose their body under writer pressure.
source2 = source[:source.index('#define DCACHE_NR')] + 'uint64_t efs_net_deadline_ms(void) {return 0;} /* progress.c */\n' + r[r.index('#define RDCACHE_SLOTS'):r.index('static struct rdcache_ent *rdcache_find')] + function(r,'efs_rdcache_unpin') + function(r,'rdcache_cancel') + r"""
int main(void) {
    rdcache_ensure();
    for (int i=0;i<3;i++) {
        struct rdcache_ent *e=&g_rdcache.e[i][0];
        e->data=efs_buf_alloc(EFS_CHUNK_SIZE); assert(e->data);
        e->len=EFS_CHUNK_SIZE;e->ino=1;
    }
    g_rdcache.e[1][0].pins=1;
    g_rdcache.e[2][0].pending=1;
    efs_rdcache_trim();
    assert(!g_rdcache.e[0][0].data);
    assert(g_rdcache.e[1][0].data && g_rdcache.e[2][0].data);
    assert(g_live==2*EFS_CHUNK_SIZE);
    struct efs_buf_pressure_waiter waiter;
    efs_buf_pressure_begin(&waiter);
    efs_rdcache_unpin(&g_rdcache.e[1][0]);assert(waiter.changed);
    efs_buf_pressure_reset();
    /* Cancellation is indexed by hash; place the retained entry there. */
    uint32_t slot=rdcache_slot(1,2);
    assert(slot!=1 && slot!=2);
    g_rdcache.e[slot][0]=g_rdcache.e[2][0];g_rdcache.e[slot][0].ci=2;
    memset(&g_rdcache.e[2][0],0,sizeof(g_rdcache.e[2][0]));
    rdcache_cancel(1,2);assert(waiter.changed);
    efs_buf_pressure_end(&waiter);
    efs_rdcache_trim();assert(!g_live);
    puts("test_read_pressure: OK (pin and pending-read ownership)");
}
"""
with tempfile.TemporaryDirectory(prefix='efs-read-pressure-') as d:
    p=Path(d)/'test.c';p.write_text(source2)
    cmd=[os.environ.get('CC','cc'),'-std=gnu11','-D_GNU_SOURCE','-O1','-g','-pthread',f'-I{root}/include',f'-I{root}/src/common',f'-I{root}/src/client',str(p),str(root/'src/common/common.c'),'-o',str(p.with_suffix(''))]
    if '--sanitize' in sys.argv: cmd[1:1]=['-fsanitize=address,undefined']
    subprocess.run(cmd,check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)

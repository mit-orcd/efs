#!/usr/bin/env python3
"""Compile production replay/PUT code with deterministic fragment/RPC stubs.
Keep byte images separate from metadata to expose W38's false observation.
"""
import dcache_own
from pathlib import Path
import os
import re
import shlex
import subprocess
import tempfile
import contextlib
import hashlib
import json

root = Path(__file__).resolve().parents[1]
source_path = Path(os.environ.get("FOLD_TEST_WRITE_SOURCE", root / "src/client/write.c"))
write = source_path.read_text()

def function(name):
    match = re.search(r"^static [^\n;]*\b" + name + r"\([^;]+?\)\n\{", write, re.M)
    if not match:
        raise RuntimeError(name)
    return write[match.start():write.index("\n}", match.end()) + 2]

# Exercise the real synchronous installation, without any pool or RPC worker.
def structure(name):
    a = write.index("struct " + name + " {")
    return write[a:write.index("\n};", a) + 3] + "\n"


start = write.index("struct dcache_ent {")
entry = write[start:write.index("\n};", start) + 3]
source = r'''
#include "client_internal.h"
#define unit_wake() ((void)0) /* K237: the PUT landing wakes a held unit (write.c) */
#include "efs/put_ticket.h"
#include "efs/erasure.h"
#include "efs/placement.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#define BASE_STEP(rc, call) ((rc) = (call)) /* K171: its deadline is not looked at here */
#define DCACHE_NR 32
#define DCACHE_SLOTS 65536
#define DCACHE_SHARDS 64
static struct {uint64_t pressure_slots[64][16];} g_dcache;
#define DTRACE(...) ((void)0)
#define CS EFS_MIN_CHUNK_SIZE
struct efs_client g_client;
uint64_t efs_client_epoch_get(efs_ino_t ino) {(void)ino;return 0;}
static uint64_t dcache_cycle_epoch(efs_ino_t ino,uint64_t observed) {(void)ino;return observed;}
void efs_client_epoch_note(efs_ino_t ino,uint64_t e) {(void)ino;(void)e;}
''' + entry + dcache_own.block(write) + r'''
static struct dcache_ent slot;
static struct efs_chunk_entry map, remote, sent_obs;
static uint8_t remote_bytes[CS], sent[CS], uploaded[CS];
static uint64_t sent_bg;
static pthread_mutex_t slot_mu=PTHREAD_MUTEX_INITIALIZER, io_mu=PTHREAD_MUTEX_INITIALIZER;
static unsigned captures, notes, dirty_marks, replacements;
static uint32_t noted_off, noted_len, noted_n;
static uint64_t noted_seq;
static int put_error, add_error, race;
static void dcache_ensure(void) {}
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci) { (void)ino;(void)ci;return 0; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s;return &slot_mu; }
static pthread_mutex_t *dcache_io_mu(uint32_t s) { (void)s;return &io_mu; }
static struct dcache_ent *dcache_find(uint32_t s,efs_ino_t ino,uint32_t ci) {
    (void)s;return slot.ino==ino && slot.ci==ci && slot.data ? &slot : NULL;
}
static struct dcache_ent *dcache_find_meta(uint32_t s,efs_ino_t ino,uint32_t ci) { return dcache_find(s,ino,ci); }
static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }
static void dcache_set_dirty(struct dcache_ent *e,uint32_t s) { (void)s;e->dirty=1; }
static void dcache_note_dirty_bytes(int64_t bytes) { (void)bytes; }
static int dcache_trace_on(void) { return 0; }
void *efs_buf_alloc(uint32_t n) { return malloc(n); }
static int alloc_error;
void *efs_buf_alloc_result(uint32_t n,int *rc){if(alloc_error){*rc=alloc_error;return NULL;}void *p=efs_buf_alloc(n);*rc=p?EFS_OK:EFS_ERR_NOMEM;return p;}
void efs_buf_free(void *p,uint32_t n) { (void)n;free(p); }
static int export_chunk_copy(efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *out) {
    (void)ino;(void)ci;*out=map;return 0;
}
static int export_chunk_exists(efs_ino_t ino,uint32_t ci,int *grow) { (void)ino;(void)ci;*grow=0;return 1; }
static void export_forget_unreported(efs_ino_t ino,uint32_t ci) { (void)ino;(void)ci; }
int efs_client_fetch_published_chunk_obs(efs_ino_t ino,uint32_t ci,uint8_t *buf,
                                       uint32_t len,struct efs_chunk_entry *obs,int *have) {
    (void)ino;(void)ci;assert(len==CS);*obs=remote;*have=1;memcpy(buf,remote_bytes,CS);return EFS_OK;
}
static int dcache_put_now(efs_ino_t ino,uint32_t ci,const uint8_t *buf,uint32_t len,
                          uint64_t bg,uint64_t seq,uint32_t end,uint32_t off,uint32_t span,
                          const struct efs_chunk_entry *obs) {
    (void)ino;(void)ci;(void)seq;assert(len==CS && !off && !span && obs);assert(end==4756); /* K201: the slot's written end */
    ++captures;memcpy(sent,buf,CS);sent_obs=*obs;sent_bg=bg;return EFS_OK;
}
int efs_encode_chunk(const uint8_t *buf,size_t len,size_t stripe,uint8_t *frags[EFS_NUM_FRAGMENTS]) {
    (void)buf;(void)len;memset(frags[2],0,stripe/2);return 0;
}
void efs_place_fragments(const struct efs_node *nodes,uint32_t count,efs_ino_t ino,
                         uint32_t ci,efs_node_id_t out[EFS_NUM_FRAGMENTS]) {
    (void)nodes;(void)count;(void)ino;(void)ci;out[0]=1;out[1]=2;out[2]=3;
}
static int efs_bytes_are_zero(const uint8_t *p,size_t n) { (void)p;(void)n;return 0; }
static void hash_write_fragments(const uint8_t *p[EFS_NUM_FRAGMENTS],uint32_t n,uint32_t cs,
                                 int z,uint64_t c,uint64_t a,uint64_t b,
                                 uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE]) {
    (void)p;(void)n;(void)cs;(void)z;(void)c;(void)a;(void)b;memset(sums,42,EFS_NUM_FRAGMENTS*EFS_SUM_SIZE);
}
__thread uint64_t efs_put_snap_order; /* K122: set by the caller of the PUT */
static unsigned puts_sent,released_landed,released_given_up;
static uint32_t put_off[4],put_len[4];
int efs_client_put_fragments_parallel(efs_ino_t ino,uint32_t ci,
                                    efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                                    const uint8_t *buf[EFS_NUM_FRAGMENTS],uint32_t len,
                                    const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                                    uint32_t off,uint32_t span,struct efs_put_ticket *ticket) {
    memset(ticket,0,sizeof(*ticket));ticket->object=42;ticket->id.seq=++puts_sent;ticket->inode_gen=9;
    ticket->delta_off=off;ticket->delta_len=span;
    if(puts_sent<=4){put_off[puts_sent-1]=off;put_len[puts_sent-1]=span;}
    (void)ino;(void)ci;(void)nodes;(void)buf;(void)len;(void)sums;
    assert(len==CS/2);memcpy(uploaded,buf[0],len);memcpy(uploaded+len,buf[1],len);
    if (race) {
        map = remote;
    }
    return put_error;
}
void efs_rdcache_invalidate(efs_ino_t ino,uint32_t ci) { (void)ino;(void)ci; }
int efs_client_ensure_meta_room(uint64_t a,uint64_t b) { (void)a;(void)b;return EFS_OK; }
int efs_export_needs_chunk_grow(const struct efs_export *ex) { (void)ex;return 0; }
static void export_reserve_chunks_locked(uint64_t n) { (void)n; }

void efs_client_lock_dir(efs_ino_t ino) { (void)ino; }
void efs_client_unlock_dir(efs_ino_t ino) { (void)ino; }
int efs_client_set_chunk(struct efs_export *ex,efs_ino_t ino,uint32_t ci,
                         const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                         const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE]) {
    (void)ex;(void)ino;(void)ci;(void)nodes;(void)sums;++replacements;return EFS_OK;
}
int efs_export_set_chunk_gen(struct efs_export *ex,efs_ino_t ino,uint32_t ci,uint64_t gen) {
    (void)ex;(void)ino;(void)ci;map.generation=gen;map.ndelta=0;map.delta_seq=0;return EFS_OK;
}
int efs_export_add_chunk_delta(struct efs_export *ex,efs_ino_t ino,uint32_t ci,
                              const struct efs_chunk_delta *d) {
    (void)ex;(void)ino;(void)ci;if(add_error)return add_error;
    if(map.ndelta>=EFS_CHUNK_DELTA_MAX)return EFS_ERR_NOMEM;
    map.deltas[map.ndelta++]=*d;return EFS_OK;
}
static uint64_t expect_tag=UINT64_MAX,noted_tag;
/* K171 rule B: the window of snapshot owned_seq is a flush's own copy (put_window.c). */
static uint64_t owned_seq;
static int put_win_is_owned(efs_ino_t ino,uint32_t ci,uint64_t seq) { (void)ino;(void)ci;return seq && seq==owned_seq; }
/* Runs once where a landing has changed the table and not yet recorded its object. */
static void (*between_table_and_record)(void);
static void putid_note(efs_ino_t ino,uint32_t ci,uint64_t obj,uint64_t seq,
                       const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                       const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                       uint32_t off,uint32_t len,uint32_t n,uint64_t newest,
                      const struct efs_chunk_entry *obs,uint64_t span_base_gen,
                      const struct efs_put_ticket *ticket) {
    (void)span_base_gen;
    /* The recorded span geometry is exactly the admitted ticket's. */
    assert(ticket && ticket->object==obj && ticket->delta_off==off && ticket->delta_len==len);
    (void)ino;(void)ci;(void)obj;(void)seq;(void)nodes;(void)sums;
    if (obs && obs->read_view.count) {
        /* A fetched view (epoch 6), or an UNCOND image's formation tag. */
        assert(obs->read_view.fence_epoch == 6 || obs->read_view.fence_epoch == expect_tag);
        noted_tag=obs->read_view.fence_epoch;
    }
    ++notes;noted_off=off;noted_len=len;noted_n=n;noted_seq=newest;
    if (between_table_and_record) { void (*f)(void)=between_table_and_record;between_table_and_record=NULL;f(); }
}
void efs_client_mark_chunk_dirty(efs_ino_t ino,uint32_t ci) { (void)ino;(void)ci;++dirty_marks; }
static int crowded; /* K531: more than half of the chunk's ticket stream is in use */
int efs_client_put_stream_crowded(efs_ino_t i,uint32_t c){(void)i;(void)c;return crowded;}
int efs_dcache_taken_back_pending(efs_ino_t i,uint32_t first,uint32_t end){(void)i;(void)first;(void)end;return 0;}
void efs_client_put_release(uint64_t seq,int landed) { assert(seq && seq<=puts_sent);if(landed)++released_landed;else ++released_given_up; }
void efs_client_put_done(efs_ino_t ino,uint32_t ci,uint64_t object) { (void)ino;(void)ci;(void)object; }
void efs_client_mark_ino_dirty(efs_ino_t ino) { (void)ino; }
static void report_landed_note(efs_ino_t ino) { (void)ino; }
static unsigned renews; /* K171: the cache room queue told of a body's first upload (bufpool.c) */
void efs_buf_pressure_renew(void) { ++renews; }
static int dcache_cut_at_lost(struct dcache_ent *e,uint32_t s){(void)e;(void)s;return 1;} /* no byte given up: test_put_window_callers.py */
static void put_win_failed(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;} /* K249: no flush of fsync()/close() runs here */
#define replay_unheard(...) (assert(!"no image here awaits a verdict"), EFS_OK) /* K225: test_k38_stale_span_replay.py */
#define park_admit(...) (abort(), 0)
#define park_finish(...) (abort(), EFS_ERR_IO)
#define put_full_cluster(refused) (0)
static unsigned finishes, ended;
void efs_client_op_silent_clear(void) {}
#define efs_wait_end(...) (++ended)
int efs_client_put_async_finish(struct efs_put_async *a, int batch) {
    ++finishes;
    if (batch) efs_client_put_release(a->ticket.id.seq, 0);
    return batch;
}
/* K38 body-less span replay: covered by test_k38_stale_span_replay.py. */
static int replay_span_without_body(efs_ino_t ino,uint32_t ci,int absent) { (void)ino;(void)ci;(void)absent;return EFS_OK; }
''' + structure('chunk_put_job') + structure('parked_put') + ("#define OWN_WHOLE() (slot.whole_seq=1)\n" if "whole_seq" in write else "#define OWN_WHOLE() ((void)0)\n") + "\n".join(function(name) for name in (["dcache_index_set"] if "static void dcache_index_set(" in write else []) + ["chunk_obs_has_live_spans", "chunk_obs_masked",
    "dcache_snapshot_superseded", "dcache_table_stamp", "dcache_newest_stored", "dcache_install_image", "dcache_flush_keep", "replay_busy_step", "replay_seq_undo", "dcache_replay_stale_ex_budgeted",
    "dcache_body_first_put",
    "dcache_put_now_budgeted"]) + r'''
static void reset(void) {
    memset(&slot,0,sizeof(slot));memset(&map,0,sizeof(map));memset(&remote,0,sizeof(remote));
    slot.ino=1;slot.len=CS;slot.wend=4756;slot.data=malloc(CS);assert(slot.data);
    memset(slot.data,'A',CS);slot.have_base=1;slot.object_gen=7;slot.base_gen=7;
    map.generation=remote.generation=7;remote.ndelta=1;remote.delta_seq=9;
    remote.deltas[0].generation=8;remote.deltas[0].off=500;remote.deltas[0].len=4256;
    memset(remote_bytes,'A',CS);memset(remote_bytes+500,'P',4256);
    captures=notes=dirty_marks=replacements=0;put_error=add_error=race=0;
    puts_sent=released_landed=released_given_up=0;
}
static void replay_tests(void) {
    for(int ranges=0;ranges<2;++ranges) {
        reset();own_zap(&slot);if(ranges)own_add(&slot,100,64);
        if(ranges)memset(slot.data+100,'N',64);
        assert(dcache_replay_stale_ex_budgeted(1,0,0)==EFS_OK && captures==1);
        assert(sent_obs.ndelta==1 && sent_obs.delta_seq==9 && sent_bg==7);
        for(unsigned i=0;i<CS;++i)
            assert(sent[i]==(i>=500 && i<4756 ? 'P' : ranges && i>=100 && i<164 ? 'N' : 'A'));
        free(slot.data);
    }
    /* A new full overwrite owns every byte even when STALE repulls an
     * older 512-byte span on generation zero. Rebase its whole image
     * against the freshly observed base/list, rather than publishing old bytes. */
    reset();slot.base_gen=EFS_CHUNK_BASE_UNCOND;slot.object_gen=42;OWN_WHOLE();
    map.generation=remote.generation=0;remote.deltas[0].len=512;
    memset(slot.data,'N',CS);memset(remote_bytes,0,CS);memset(remote_bytes,'O',512);
    assert(dcache_replay_stale_ex_budgeted(1,0,0)==EFS_OK && captures==1);
    for(unsigned i=0;i<CS;++i)assert(sent[i]=='N');
    assert(sent_bg==0 && sent_obs.ndelta==1 && sent_obs.delta_seq==9);
    free(slot.data);
    reset();remote.deltas[0].len=0;memset(slot.data,'N',CS);
    assert(dcache_replay_stale_ex_budgeted(1,0,0)==EFS_OK && sent[0]=='N');
    assert(sent_obs.ndelta==1);free(slot.data); /* tombstone carries no bytes */
}
static void put_tests(void) {
    for(int i=0;i<2;i++){
        reset();alloc_error=i?EFS_ERR_DRAIN_BUDGET:EFS_ERR_NOMEM;
        assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,1,CS,0,0,NULL,NULL)==alloc_error);
        /* A queued admission can finish while parity scratch is exhausted.
         * Preserve a refusal and abandon an admitted but unsendable ticket. */
        for(int fail=0; fail<2; fail++){
            struct parked_put pending = {.queued=1, .batch=fail ? EFS_ERR_BUSY : EFS_OK};
            pending.admission.ticket.id.seq=++puts_sent;
            finishes=ended=0;
            assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,1,CS,0,0,NULL,&pending)
                   == (fail ? EFS_ERR_BUSY : alloc_error));
            assert(!pending.queued && finishes==1 && ended==1 && released_given_up==puts_sent);
        }
        alloc_error=0;free(slot.data);
    }
    struct efs_chunk_entry before;
    reset();map=remote;map.generation=200;before=map;
    slot.snap_seq=50;slot.object_seq=50;slot.object_gen=200;slot.image_epoch=6;
    slot.committed_seq=50;slot.committed_object=200;slot.stored_end=4096;
    memset(slot.data,'N',CS);
    uint8_t *older=malloc(CS);assert(older);memset(older,'O',CS);
    assert(dcache_put_now_budgeted(1,0,older,CS,EFS_CHUNK_BASE_UNCOND,10,CS,0,0,NULL,NULL)==EFS_OK);
    assert(!replacements && !notes && !dirty_marks && !memcmp(&map,&before,sizeof(map)));
    assert(released_given_up==1 && !released_landed && slot.object_seq==50 && slot.stored_end==4096);
    for(unsigned i=0;i<CS;i++)assert(slot.data[i]=='N');
    free(older);free(slot.data);
    reset();remote.ndelta=EFS_CHUNK_DELTA_MAX;race=1;
    assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,1,CS,0,0,NULL,NULL)==EFS_OK);
    assert(notes==1 && noted_n==0 && noted_seq==0 && slot.stored_end==CS);free(slot.data);
    reset();map=remote;map.ndelta=EFS_CHUNK_DELTA_MAX;
    /* D25: an UNCOND whole image without a view carries the epoch its slot
     * image was formed at, so the server can refuse one older than a
     * peer's truncate. */
    slot.image_epoch=3;expect_tag=3;noted_tag=0;
    assert(dcache_put_now_budgeted(1,0,slot.data,CS,EFS_CHUNK_BASE_UNCOND,1,CS,0,0,NULL,NULL)==EFS_OK);
    assert(slot.stored_end==CS);
    assert(notes==1 && noted_n==EFS_CHUNK_DELTA_MAX && noted_seq==9 && noted_tag==3);
    assert(slot.object_publish_epoch==3 && (slot.object_publish_flags & EFS_CHUNK_REC_F_CAPTURED_EPOCH));
    expect_tag=UINT64_MAX;free(slot.data);
    reset();map=remote;before=map;add_error=EFS_ERR_NOMEM;
    slot.object_seq=17;own_set(&slot,100,64);
    memset(slot.data+100,'N',64);
    assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,1,164,100,64,NULL,NULL)==EFS_ERR_STALE);
    assert(!slot.stored_end);
    assert(!notes && !dirty_marks && !replacements && !memcmp(&map,&before,sizeof(map)));
    assert(puts_sent==1 && released_given_up==1 && !released_landed); /* span ticket abandoned */
    assert(!slot.object_delta_len && slot.object_seq==17);
    dcache_flush_keep(1,0,slot.data,CS,0,1);
    assert(slot.dirty && own_runs(&slot)==1 && slot.data[100]=='N');free(slot.data);
    reset();map=remote;map.ndelta=EFS_CHUNK_DELTA_MAX;add_error=EFS_ERR_NOMEM;
    remote.read_view.count=1;remote.read_view.fence_epoch=6;
    before=remote; /* image fetched against this list, table subsequently grew */
    memcpy(slot.data,remote_bytes,CS);
    assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,1,164,100,64,&before,NULL)==EFS_OK);
    assert(slot.stored_end==164); /* the full-image re-PUT keeps the snapshot's end */
    assert(notes==1 && !noted_off && !noted_len && noted_n==1 && noted_seq==9);
    /* K13: the span ticket cannot publish a full image; the same body is
     * re-PUT under its own full-image ticket and the span ticket abandoned. */
    assert(puts_sent==2 && put_off[0]==100 && put_len[0]==64 && !put_off[1] && !put_len[1]);
    assert(released_given_up==1 && released_landed==1);
    assert(uploaded[500]=='P');
    assert(slot.object_publish_epoch==6 &&
           slot.object_publish_flags==(EFS_CHUNK_REC_F_CAPTURED_EPOCH|EFS_CHUNK_REC_F_FRESH_OBJECT));free(slot.data);
    reset();put_error=EFS_ERR_IO;
    assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,1,164,100,64,NULL,NULL)==EFS_ERR_IO);
    assert(!slot.stored_end);
    assert(!notes && !dirty_marks && !replacements && !released_landed);free(slot.data);
    /* K171: a refused PUT renews no cache room wait, the body's first stored one does, an upload of it again does not. */
    reset();renews=0;map=remote;before=remote;put_error=EFS_ERR_IO;
    assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,1,164,100,64,&before,NULL)==EFS_ERR_IO && !renews);
    put_error=0;
    assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,2,164,100,64,&before,NULL)==EFS_OK && renews==1);
    assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,3,164,100,64,&before,NULL)==EFS_OK && renews==1);
    assert(slot.object_seq==3);free(slot.data);
}
/* K171 rule B (D80): the order the review of Dec 4 named. A newer copy (seq 20) has changed the table and not yet
 * recorded when an older owned copy (seq 10) lands: the older one must neither change the table nor record, or a
 * read() of this mount returns bytes older than a write() that returned before a close() that returned 0. */
static uint8_t *older_body;
static unsigned older_span; /* 0: a whole image; else a span of the first 64 bytes */
static void land_older_owned(void) {
    unsigned before=replacements, deltas=map.ndelta;
    assert(dcache_put_now_budgeted(1,0,older_body,CS,7,10,CS,0,older_span,NULL,NULL)==EFS_OK);
    assert(replacements==before && map.ndelta==deltas && released_given_up==1 && !released_landed);
    assert(slot.object_seq!=10);
}
static void owned_tests(void) {
    for(older_span=0;older_span<=64;older_span+=64) {
        reset();slot.snap_seq=20;owned_seq=10;
        older_body=malloc(CS);assert(older_body);memset(older_body,'O',CS);
        between_table_and_record=land_older_owned;
        assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,20,CS,0,older_span,NULL,NULL)==EFS_OK);
        assert(!between_table_and_record && slot.object_seq==20 && released_landed==1);
        free(older_body);free(slot.data);
    }
    /* The point of rule B: a newer copy only taken does not overtake an owned one; it does overtake any other. */
    for(int own=0;own<2;own++) {
        reset();slot.snap_seq=20;owned_seq=own?10:0;
        assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,10,CS,0,0,NULL,NULL)==EFS_OK);
        assert(replacements==(unsigned)own && slot.object_seq==(own?10u:0u));
        free(slot.data);
    }
    /* K531: above the bound a full image is recorded like an owned one; a span is dropped as before. */
    for(unsigned span=0;span<=64;span+=64) {
        reset();slot.snap_seq=20;owned_seq=0;crowded=1;
        assert(dcache_put_now_budgeted(1,0,slot.data,CS,7,10,CS,0,span,NULL,NULL)==EFS_OK);
        assert(replacements==(span?0u:1u) && slot.object_seq==(span?0u:10u));
        free(slot.data);
    }
    crowded=0;
    owned_seq=0;
}
int main(void) {
    assert(!pthread_mutex_init(&g_client.idx_mu,NULL));
    replay_tests();put_tests();owned_tests();
    puts("fold observation: peer bytes, tombstones, PUT races, chain-full fallback and failures PASS");
    return 0;
}
'''

with contextlib.ExitStack() as stack:
    retained = os.environ.get("FOLD_TEST_OUT")
    if retained:
        directory = Path(retained).resolve()
        assert directory != root and root not in directory.parents
        directory.mkdir(parents=True, exist_ok=False)
    else:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="efs-fold-")))
    path = Path(directory) / "test.c"
    path.write_text(source)
    command = shlex.split(os.environ.get("CC", "cc"))
    command += ["-std=gnu11", "-D_GNU_SOURCE", "-O1", "-g", "-Wall", "-Wextra",
                "-Werror", "-Wno-unused-variable", "-pthread",
                "-I" + str(root / "include"), "-I" + str(root / "src/client")]
    command += shlex.split(os.environ.get("FOLD_TEST_CFLAGS", ""))
    compile_command = command + [str(path), "-o", str(path.with_suffix(""))]
    run_command = [str(path.with_suffix(""))]
    (directory / "identity.json").write_text(json.dumps({
        "source": str(source_path.resolve()),
        "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "compile": compile_command, "run": run_command}, indent=2) + "\n")
    with (directory / "compile.log").open("w") as log:
        built = subprocess.run(compile_command, stdout=log, stderr=subprocess.STDOUT)
    result = None
    if built.returncode == 0:
        with (directory / "run.log").open("w") as log:
            result = subprocess.run(run_command, stdout=log, stderr=subprocess.STDOUT)
    (directory / "exit.json").write_text(json.dumps({"compile": built.returncode,
        "run": result.returncode if result else None}) + "\n")
    (directory / "SHA256SUMS").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.name + "\n"
        for p in sorted(directory.iterdir()) if p.is_file() and p.name != "SHA256SUMS"))
    print((directory / ("compile.log" if built.returncode else "run.log")).read_text(), end="")
    built.check_returncode()
    result.check_returncode()

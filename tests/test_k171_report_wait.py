#!/usr/bin/env python3
"""K171: the waits for a publication slot and for the REPORT record budget end
on a lack of progress, in order of arrival, and on events rather than polls.
A file with a landed chunk no REPORT has taken is asked for when its last upload
ends, and when a REPORT leaves it.

The real slots, acceptance gate and record budget of write.c, over the real
progress.c with a stopped clock. No daemon or mount.
"""
from pathlib import Path
import os,re,shlex,subprocess,tempfile
from sanitize_env import cflags, wrap
import linehooks
root=Path(__file__).resolve().parents[1]
w=Path(os.environ.get('EFS_REPORT_WAIT_SOURCE',root/'src/client/write.c')).read_text()
def function(name):
    m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',w,re.M)
    assert m,name
    return w[m.start():w.index('\n}',m.end())+2]+'\n'
def ensure_hooked():
    # Injection point for K384: the first allocation of dirty_snap_take_record fails as calloc would.
    t=function('dirty_set_ensure'); head=t.index('{\n')+2
    return t[:head]+'    if (fail_set_ensure) { fail_set_ensure = 0; fail_fired++; return -1; }\n'+t[head:]
def report_head():
    # The real report_dirty_ino_run up to its empty-snapshot exit (cn == 0 && in == 0); the rest is not run here.
    t=function('report_dirty_ino_run'); a=t.index('    if (cn == 0 && in == 0) {')
    head=t[:t.index('\n    }\n',a)+len('\n    }\n')]+'    return EFS_OK;\n}\n'
    # Locals and parameters used only after the exit: read here so the cut compiles under -Werror.
    return head.replace('    return EFS_OK;\n}\n','    (void)completion_deadline; (void)applied; (void)slot_waited; (void)report_sent;\n    return EFS_OK;\n}\n')
def structure(name):
    a=w.index('struct '+name+' {'); return w[a:w.index('\n};',a)+3]+'\n'
# K201 kick. Every exit of a REPORT that detached marks leaves its slot through report_release, after the marks are
# put back; every PUT window close asks (but K102's: the inode is gone).
run=function('report_dirty_ino_run')
assert 'pub = sync ? pub_get_locked(only_ino, 1, 0)\n               : pub_try_report_locked(only_ino);' in run
assert run.count('report_release(pub, only_ino, &ds);')==5
assert run.count('dirty_snap_remark_locked(&ds);\n        report_release(pub, only_ino, &ds);')==3
assert 'report_units_remark(uheld, nuheld);\n        report_release(pub, only_ino, &ds);' in run
assert run.index('report_units_remark(uheld, nuheld);\n        if (cn)')<run.rindex('report_release(pub, only_ino, &ds);')
# A REPORT that worked asks for one that failed; the marks put back are what records it.
assert 'report_drain_again(10);\n            report_ask_failed();' in run
assert function('dirty_snap_remark_locked').count('pub_fail_locked(')==2
closes=[w[m.end():].split('\n')[1:4] for m in re.finditer(r'put_win_close\([^)]*\);',w)]
asks=[c for c in closes if any('report_idle_ask(' in l or 'put_win_busy(' in l for l in c)]
assert len(closes)==9 and len(asks)==8,(len(closes),len(asks))
# K384: the statements a REPORT runs between its slot and its records, as they are.
taken=run[run.index('    dirty_snap_save_locked(&ds, only_ino);'):run.index('    pthread_mutex_unlock(&g_client.dirty_mu);\n\n    /* Build chunk')]
assert 'if (!efs_wait_current())\n        t_bg_report = &bg;' in w
slots=w[w.index('#define PUB_SLOTS'):w.index('/* ---- end of the publication slots ---- */')]
budget=w[w.index('#define REPORT_PRESSURE_RECORD_BYTES'):w.index('\nint efs_client_ino_is_dirty(')]
code=r'''
#include "client_internal.h"
#include "progress.h"
#include "put_window.h"
#include "efs/protocol.h"
#include "efs/put_upload.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static __attribute__((unused)) void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }
'''+linehooks.C+r'''
struct efs_client g_client;
#define IDIRTY_BUCKETS 4096
'''+structure('ino_dirty')+r'''
static struct ino_dirty *g_idirty[IDIRTY_BUCKETS];
static size_t g_idirty_n;
static struct efs_line report_room;
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
int efs_client_rpc_past_deadline(void) { return deadline && efs_wait_now_ms()>=deadline; }
void efs_client_ensure_dir_locks(void) {}
void efs_buf_pressure_progress(void) {} /* put_window.c */
static unsigned kicks, last_delay;
static void meta_flush_enqueue_in(efs_ino_t ino, unsigned delay_ms) {
    (void)ino; last_delay = delay_ms; __atomic_add_fetch(&kicks,1,__ATOMIC_ACQ_REL);
}
static void meta_flush_enqueue(efs_ino_t ino) { meta_flush_enqueue_in(ino, 10); }
/* The queue a freed slot asks through (a running pool's). */
static efs_ino_t queued[128];
static unsigned queued_n;
static void meta_flush_queue(efs_ino_t ino, unsigned delay_ms) {
    unsigned i = __atomic_fetch_add(&queued_n, 1, __ATOMIC_ACQ_REL);
    assert(i < 128 && delay_ms == 10); queued[i] = ino;
}
#define REPORT_LANDED_CHUNKS 8192u
__thread void (*efs_client_recall_progress)(efs_ino_t); /* efs_fuse/delegation.c; report_applied calls it */
'''+structure('dirty_snap')+structure('unit_sent')+structure('report_held')+'static int fail_set_ensure, fail_fired;\n'+ensure_hooked()+''.join(function(n) for n in ('dirty_set_put','dirty_set_has','idirty_find','pack_dirty_chunk','idirty_get'))+slots+budget+function('idirty_free')+function('report_idle_ask')+function('report_landed_note')+function('dirty_snap_take_record')+function('dirty_snap_remark_locked')+function('dirty_snap_free')+function('report_release')+function('dirty_snap_save_locked')+function('pub_wait_end_ms')+function('write_accept_begin')+function('write_accept_end')+function('report_applied')+r'''
/* A STALE replay of two chunks: the real fan-out and PUT reply; only the fan's own thread gets a reply. */
#define REPLAY_THREADS 16
#define EFS_ERR_DRAIN_BUDGET (-1000)
__thread const struct efs_chunk_rec *efs_replay_source;
static uint8_t reply_status;
static unsigned replay_calls;
static pthread_t replay_holder;
int efs_conn_recv_put_reply(struct efs_conn *c,uint8_t *t,uint8_t *status,uint8_t *path,uint64_t *epoch,uint64_t *ack,struct efs_put_full *full){
    (void)c;(void)full;*epoch=1;*ack=0;*path=0xff;*t=EFS_MSG_PUT_CHUNK_REPLY;*status=reply_status;return 0;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
void efs_client_node_note_fail(efs_node_id_t n){(void)n;}
void efs_client_node_note_ok(efs_node_id_t n){(void)n;}
uint64_t efs_client_commit_note(efs_node_id_t n){(void)n;return 1;}
static void put_full_accepted(efs_node_id_t n){(void)n;}
static int put_full_refused(efs_node_id_t n,const struct efs_put_full *a){(void)n;(void)a;return 0;}
int efs_buf_pressure_alloc_active(void){return 0;}
int efs_buf_pressure_alloc_scope(int v){return v;}
struct efs_buf_pressure_waiter *efs_buf_pressure_self(void){return NULL;}
struct efs_buf_pressure_waiter *efs_buf_pressure_behalf(struct efs_buf_pressure_waiter *w){return w;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
'''+function('put_recv_reply')+structure('stale_pair')+structure('replay_fan')+r'''
static int dcache_replay_stale_ex(efs_ino_t ino,uint32_t ci,int absent){
    (void)ci;(void)absent;
    __atomic_add_fetch(&replay_calls,1,__ATOMIC_ACQ_REL);
    while(__atomic_load_n(&replay_calls,__ATOMIC_ACQUIRE)%2) sched_yield();
    static struct efs_conn c;
    if(!pthread_equal(pthread_self(),replay_holder)) (void)put_recv_reply(1,&c,ino,0,0,NULL,NULL,NULL);
    return EFS_OK;
}
'''+''.join(function(n) for n in ('own_wait_expired','replay_fan_thread','replay_fan_run'))+'''
static void report_takes(int pub, struct dirty_snap *out) {
    efs_ino_t only_ino = 0; struct dirty_snap ds = {0};
'''+taken+'''    *out = ds;
}
'''+r'''
#define B EFS_WAIT_B_MS
enum { WRITER, REPORT, ADMIT, BACKGROUND };
struct caller {
    pthread_t th; int kind, scoped; efs_ino_t ino; uint64_t records, deadline;
    int rc, done, go, event, events;
    int replays; /* a BACKGROUND holder whose events are a replay's re-uploads */
};
#define LOAD(x) __atomic_load_n(&(x),__ATOMIC_ACQUIRE)
#define STORE(x,v) __atomic_store_n(&(x),v,__ATOMIC_RELEASE)
/* Takes what it asks for, holds it until told to go; stamps its record when
 * told to. */
static void *call(void *arg) {
    struct caller *c = arg;
    struct efs_wait_scope scope;
    struct efs_progress bg = {0};
    deadline = c->deadline;
    if (c->scoped) efs_wait_scope_enter(&scope, 0);
    if (c->kind == BACKGROUND) t_bg_report = &bg; /* as report_dirty_ino_complete does without a wait scope */
    if (c->kind == WRITER) {
        c->rc = write_accept_begin(c->ino);
    } else if (c->kind == REPORT) {
        pthread_mutex_lock(&g_client.dirty_mu);
        c->rc = pub_get_locked(c->ino, 1, 0);
        pthread_mutex_unlock(&g_client.dirty_mu);
    } else if (c->kind == BACKGROUND) {
        pthread_mutex_lock(&g_client.dirty_mu);
        c->rc = pub_try_report_locked(c->ino);
        pthread_mutex_unlock(&g_client.dirty_mu);
    } else
        c->rc = efs_client_report_admit(c->records);
    STORE(c->done, 1);
    while (!LOAD(c->go)) {
        if (LOAD(c->event) > c->events) {
            if (c->replays) {
                struct stale_pair pp[2] = {{ .ino = c->ino }, { .ino = c->ino, .ci = 1 }};
                replay_holder = pthread_self();
                assert(replay_fan_run(pp, 2) == EFS_OK);
            } else if (c->kind == BACKGROUND) report_applied(NULL, c->ino); else efs_wait_event();
            STORE(c->events, c->events + 1);
        }
        sched_yield();
    }
    if (c->kind == WRITER && c->rc >= 0) write_accept_end(c->rc);
    if ((c->kind == REPORT || c->kind == BACKGROUND) && c->rc >= 0) pub_release(c->rc);
    if (c->kind == ADMIT) efs_client_report_unreserve();
    if (c->scoped) efs_wait_scope_leave(&scope);
    return NULL;
}
static void run(struct caller *c) { assert(!pthread_create(&c->th, NULL, call, c)); }
/* Holds its room. */
static void hold(struct caller *c) { run(c); UNTIL(LOAD(c->done)); assert(c->rc >= 0); }
/* Asleep in a wait. */
static void block(struct caller *c) { unsigned n = SLEPT(); run(c); UNTIL(SLEPT() > n); assert(!LOAD(c->done)); }
static void end(struct caller *c) { UNTIL(LOAD(c->done)); STORE(c->go, 1); assert(!pthread_join(c->th, NULL)); }
static void progress(struct caller *c) { int n = LOAD(c->events); STORE(c->event, n + 1); UNTIL(LOAD(c->events) > n); }
#define DONE(c) LOAD((c).done)
static void inode(uint64_t ms, unsigned stay) { advance_line(&g_client.dirty_mu, &pub_cv, ms, stay); }
static void room(uint64_t ms, unsigned stay) { advance_line(&g_client.dirty_mu, &pub_room.cv, ms, stay); }
static void records(uint64_t ms, unsigned stay) { advance_line(&g_client.dirty_mu, &report_room.cv, ms, stay); }
static int slots_used(void) { int n = 0; for (int i = 0; i < PUB_SLOTS; i++) n += pub_slots[i].used; return n; }
static void quiet(void) { assert(!slots_used() && !pub_queue && !pub_room.head && !report_room.head); }

static int filler[PUB_SLOTS];
static void fill(int n) {
    pthread_mutex_lock(&g_client.dirty_mu);
    for (int i = 0; i < n; i++) assert((filler[i] = pub_take_locked(1000 + i, NULL, 0)) >= 0);
    pthread_mutex_unlock(&g_client.dirty_mu);
}
static void unfill(int from, int to) { for (int i = from; i < to; i++) pub_release(filler[i]); }

static void a_full_pool_without_a_scope_keeps_30_s(void) {
    fill(PUB_SLOTS);
    struct caller a = { .kind = WRITER, .ino = 42 };
    block(&a);
    room(29999, 1); assert(!DONE(a));
    room(1, 0); end(&a); assert(a.rc == -EAGAIN);
    unfill(0, PUB_SLOTS); quiet();
}
static void a_freed_slot_goes_to_the_head(void) {
    fill(PUB_SLOTS);
    struct caller a = { .kind = WRITER, .ino = 42, .scoped = 1 };
    struct caller b = { .kind = WRITER, .ino = 43, .scoped = 1 };
    block(&a); block(&b);
    room(3 * B / 5, 2);
    pub_release(filler[0]); UNTIL(DONE(a)); assert(a.rc >= 0 && !DONE(b));
    room(3 * B / 5, 1); assert(!DONE(b)); /* past B: the one ahead was served */
    room(2 * B / 5, 0); end(&b); assert(b.rc == -EAGAIN);
    end(&a); unfill(1, PUB_SLOTS); quiet();
}
static void the_holders_progress_renews_the_line(void) {
    fill(PUB_SLOTS - 1);
    struct caller h = { .kind = REPORT, .ino = 42, .scoped = 1 };
    struct caller a = { .kind = WRITER, .ino = 43, .scoped = 1 };
    hold(&h); block(&a);
    /* Past the 30 s that ends a wait without a scope. */
    for (unsigned i = 0; i < 30000 / (4 * B / 5) + 2; i++) { room(4 * B / 5, 1); progress(&h); }
    room(4 * B / 5, 1); assert(!DONE(a));
    room(B / 5, 0); end(&a); assert(a.rc == -EAGAIN);
    end(&h); unfill(0, PUB_SLOTS - 1); quiet();
}
static void a_held_inode_waits_on_its_holder(void) {
    struct caller h = { .kind = REPORT, .ino = 42, .scoped = 1 };
    struct caller a = { .kind = WRITER, .ino = 42, .scoped = 1 };
    struct caller b = { .kind = WRITER, .ino = 42, .scoped = 1 };
    hold(&h); block(&a); block(&b);
    inode(4 * B / 5, 2); progress(&h);
    inode(4 * B / 5, 2); assert(!DONE(a) && !DONE(b));
    STORE(h.go, 1); assert(!pthread_join(h.th, NULL));
    UNTIL(DONE(a) && DONE(b)); /* the writers share the slot */
    assert(a.rc >= 0 && a.rc == b.rc && pub_slots[a.rc].acceptors == 2);
    end(&a); end(&b); quiet();
}
static void nobody_joins_while_a_report_queues(void) {
    struct caller a = { .kind = WRITER, .ino = 42 };
    struct caller r = { .kind = REPORT, .ino = 42, .scoped = 1 };
    struct caller r2 = { .kind = REPORT, .ino = 42, .scoped = 1 };
    struct caller c = { .kind = WRITER, .ino = 42, .scoped = 1 };
    hold(&a); block(&r); block(&c); block(&r2);
    assert(!DONE(c) && pub_slots[a.rc].acceptors == 1);
    end(&a); UNTIL(DONE(r)); assert(r.rc >= 0 && !DONE(c) && !DONE(r2));
    end(&r); UNTIL(DONE(c)); assert(c.rc >= 0 && !DONE(r2)); /* in order */
    end(&c); end(&r2); assert(r2.rc >= 0); quiet();
}
static void a_member_leaving_renews_the_queued_report(void) {
    struct caller a = { .kind = WRITER, .ino = 42, .scoped = 1 };
    struct caller b = { .kind = WRITER, .ino = 42 };
    struct caller r = { .kind = REPORT, .ino = 42, .scoped = 1 };
    hold(&a); hold(&b); block(&r);
    inode(4 * B / 5, 1);
    /* The first writer's record goes with its scope; the slot stays shared. */
    unsigned n = SLEPT(); end(&a); UNTIL(SLEPT() > n);
    inode(4 * B / 5, 1); assert(!DONE(r));
    inode(B / 5, 0); UNTIL(DONE(r)); assert(r.rc == PUB_REFUSED);
    end(&r); end(&b); quiet();
}
static void a_refused_caller_renews_nobody_behind(void) {
    struct caller h = { .kind = REPORT, .ino = 42 };
    hold(&h);
    struct caller a = { .kind = REPORT, .ino = 42, .deadline = fake_now + 4 * B / 5 };
    struct caller b = { .kind = REPORT, .ino = 42, .scoped = 1 };
    block(&a); block(&b);
    inode(4 * B / 5, 1); end(&a); assert(a.rc == PUB_REFUSED && !DONE(b));
    inode(B / 5, 0); end(&b); assert(b.rc == PUB_REFUSED);
    end(&h); quiet();
}

/* K171: a holder learns that a caller waited for its file, and keeps that when
 * the caller has given up: a background REPORT leaves its slot for it. */
static void a_holder_learns_it_was_waited_for(void) {
    for (int kind = WRITER; kind <= REPORT; kind++) {
        struct caller h = { .kind = REPORT, .ino = 42 };
        struct caller other = { .kind = REPORT, .ino = 43 };
        struct caller c = { .kind = kind, .ino = 42, .deadline = fake_now + B / 2 };
        hold(&h); hold(&other);
        assert(!pub_wanted(h.rc));
        block(&c); assert(pub_wanted(h.rc) && !pub_wanted(other.rc));
        inode(B / 2, 0); end(&c); assert(c.rc < 0);
        assert(pub_wanted(h.rc) && !pub_wanted(other.rc));
        int slot = h.rc; end(&h); end(&other);
        struct caller next = { .kind = REPORT, .ino = 42 };
        hold(&next); assert(next.rc == slot && !pub_wanted(next.rc)); /* a new holder starts unwaited */
        end(&next); quiet();
    }
}

/* What a caller may take, by what is queued. */
static void order_of_entry(void) {
    struct pub_queued q = { NULL, 42, 0, 0 };
    pthread_mutex_lock(&g_client.dirty_mu);
    pub_queue = &q; /* a writer queued: a REPORT does not pass it */
    assert(pub_enter_locked(42, 1, NULL, 0) == PUB_HELD);
    int s = pub_enter_locked(42, 0, NULL, 0); assert(s >= 0);
    q.report = 1;   /* a REPORT queued: no writer joins */
    assert(pub_enter_locked(42, 0, NULL, 0) == PUB_HELD && pub_slots[s].acceptors == 1);
    assert(pub_enter_locked(42, 0, &q, 0) == s); /* it passes itself */
    pub_queue = NULL;
    pub_room.head = (void *)&q; /* a line: only its head takes a free slot */
    assert(pub_enter_locked(43, 0, NULL, 0) == PUB_FULL);
    assert(pub_enter_locked(0, 1, NULL, 0) == PUB_FULL);
    pub_room.head = NULL;
    pub_slots[s] = (struct pub_slot){0};
    pthread_mutex_unlock(&g_client.dirty_mu);
    quiet();
}

/* A whole-set snapshot leaves what another slot took in the meantime. */
static void a_snapshot_leaves_a_held_inode(void) {
    for (efs_ino_t ino = 1; ino <= 2; ino++) {
        struct ino_dirty *r = calloc(1, sizeof(*r)); assert(r);
        r->ino = ino; r->ino_marked = 1; r->next = g_idirty[ino]; g_idirty[ino] = r;
        g_idirty_n++; g_client.dirty_ino_count++;
    }
    struct dirty_snap ds = {0};
    pthread_mutex_lock(&g_client.dirty_mu);
    int whole = pub_enter_locked(0, 1, NULL, 0), one = pub_enter_locked(1, 1, NULL, 0);
    assert(whole >= 0 && one >= 0);
    dirty_snap_save_locked(&ds, 0);
    assert(ds.ino_count == 1 && dirty_set_has(ds.ino_keys, ds.ino_mask, 2) &&
           idirty_find(1) && !idirty_find(2));
    idirty_free(idirty_find(1));
    pub_slots[whole] = (struct pub_slot){0}; pub_slots[one] = (struct pub_slot){0};
    pthread_mutex_unlock(&g_client.dirty_mu);
    dirty_snap_free(&ds);
    quiet();
}
/* The one ahead waits for a free slot, so the inode has no holder yet: those
 * queued behind it follow the holders of the slots. */
static void a_queue_behind_a_slot_wait_follows_the_slots(void) {
    fill(PUB_SLOTS - 1);
    struct caller h = { .kind = REPORT, .ino = 41, .scoped = 1 };
    struct caller a = { .kind = REPORT, .ino = 42, .scoped = 1 };
    struct caller b = { .kind = REPORT, .ino = 42, .scoped = 1 };
    hold(&h); block(&a); block(&b);
    inode(4 * B / 5, 1); progress(&h);
    inode(4 * B / 5, 1); assert(!DONE(b));
    STORE(h.go, 1); assert(!pthread_join(h.th, NULL));
    UNTIL(DONE(a)); assert(a.rc >= 0);
    end(&a); end(&b); assert(b.rc >= 0);
    unfill(0, PUB_SLOTS - 1); quiet();
}

static struct ino_dirty *marks[16];
static void mark(unsigned n) {
    for (unsigned i = 0; i < n; i++) {
        marks[i] = calloc(1, sizeof(*marks[i])); assert(marks[i]);
        marks[i]->ino = 5000 + i; marks[i]->ino_marked = 1;
        marks[i]->next = g_idirty[marks[i]->ino % IDIRTY_BUCKETS];
        g_idirty[marks[i]->ino % IDIRTY_BUCKETS] = marks[i];
        g_idirty_n++; g_client.dirty_ino_count++;
    }
}
/* The production drop of a dirty record, which wakes the head. */
static void drop(unsigned i) {
    pthread_mutex_lock(&g_client.dirty_mu); idirty_free(marks[i]); pthread_mutex_unlock(&g_client.dirty_mu);
}
static void raise_marks(unsigned by) {
    pthread_mutex_lock(&g_client.dirty_mu); g_client.dirty_ino_count += by;
    efs_line_wake(&report_room); pthread_mutex_unlock(&g_client.dirty_mu);
}
static void admissions_in_order_on_each_release(void) {
    mark(8); kicks = 0;
    struct caller a = { .kind = ADMIT, .records = 2 };
    struct caller b = { .kind = ADMIT, .records = 1 };
    block(&a); block(&b); assert(LOAD(kicks) == 2);
    drop(0); records(1, 2); assert(!DONE(a) && !DONE(b)); /* b would fit */
    drop(1); UNTIL(DONE(a)); assert(a.rc == EFS_OK && !DONE(b));
    end(&a); drop(2); end(&b); assert(b.rc == EFS_OK);
    for (unsigned i = 3; i < 8; i++) drop(i);
    assert(!report_reserved); quiet();
}
static void no_scope_keeps_the_admission_budget(void) {
    mark(8);
    struct caller a = { .kind = ADMIT, .records = 2 };
    block(&a);
    records(7999, 1); assert(!DONE(a));
    records(1, 0); end(&a); assert(a.rc == EFS_ERR_BUSY && !report_reserved);
    for (unsigned i = 0; i < 8; i++) drop(i);
    quiet();
}
static void new_lows_carry_past_the_old_total(void) {
    mark(16);
    struct caller a = { .kind = ADMIT, .records = 4, .scoped = 1 };
    block(&a);
    unsigned i;
    for (i = 0; i < 11; i++) { /* 15 down to 5 records, none of which fits */
        records(9 * B / 10, 1);
        unsigned n = SLEPT(); drop(i); UNTIL(SLEPT() > n);
    }
    assert(!DONE(a));
    drop(i++); end(&a); assert(a.rc == EFS_OK);
    for (; i < 16; i++) drop(i);
    quiet();
}
/* While an admission waits, what leaves a drain something to do asks for one;
 * with nobody waiting nothing does. */
static void drains_are_asked_while_an_admission_waits(void) {
    mark(8);
    assert(put_win_open(5000, 0, 0) == EFS_OK); /* another upload under way: a landing asks for no file */
    kicks = 0;
    report_drain_again(100); report_landed_note(5000); assert(!LOAD(kicks));
    pthread_mutex_lock(&g_client.dirty_mu); g_client.dirty_ino_count -= 8; pthread_mutex_unlock(&g_client.dirty_mu);
    report_request_records = 0;
    assert(efs_client_report_admit(1) == EFS_OK);
    efs_client_report_unreserve(); assert(!LOAD(kicks));
    pthread_mutex_lock(&g_client.dirty_mu); g_client.dirty_ino_count += 8; pthread_mutex_unlock(&g_client.dirty_mu);
    struct caller a = { .kind = ADMIT, .records = 2 };
    block(&a); assert(LOAD(kicks) == 1);
    report_landed_note(5000); assert(LOAD(kicks) == 2 && last_delay == 10);
    report_drain_again(100); assert(LOAD(kicks) == 3 && last_delay == 100);
    /* a request admitted before the wait ends */
    pthread_mutex_lock(&g_client.dirty_mu); report_reserved += 1; pthread_mutex_unlock(&g_client.dirty_mu);
    report_request_records = 1; efs_client_report_unreserve();
    assert(LOAD(kicks) == 4 && last_delay == 10 && !report_reserved);
    drop(0); drop(1); end(&a); assert(a.rc == EFS_OK);
    for (unsigned i = 2; i < 8; i++) drop(i);
    put_win_close(5000, 0);
    quiet();
}
static void only_a_new_low_renews_an_admission(void) {
    mark(8);
    struct caller a = { .kind = ADMIT, .records = 4, .scoped = 1 };
    block(&a);
    records(4 * B / 5, 1);
    unsigned n = SLEPT(); drop(0); UNTIL(SLEPT() > n); /* 7: nearer than ever */
    records(4 * B / 5, 1); assert(!DONE(a));
    raise_marks(1); records(0, 1);
    pthread_mutex_lock(&g_client.dirty_mu); g_client.dirty_ino_count--; /* 7 again */
    efs_line_wake(&report_room); pthread_mutex_unlock(&g_client.dirty_mu);
    records(B / 5, 0); end(&a); assert(a.rc == EFS_ERR_BUSY);
    for (unsigned i = 1; i < 8; i++) drop(i);
    quiet();
}

/* A REPORT of files 5000.. takes a slot and detaches their records; what exists
 * at its end was made after that. */
static int report_begins(unsigned files) {
    for (unsigned i = 0; i < files; i++) drop(i);
    mark(files);
    pthread_mutex_lock(&g_client.dirty_mu);
    int slot = pub_take_locked(5000, NULL, 0);
    pthread_mutex_unlock(&g_client.dirty_mu);
    assert(slot >= 0);
    return slot;
}
static void window(efs_ino_t ino) { assert(put_win_open(ino, 0, 0) == EFS_OK); }
static void closes(efs_ino_t ino) { put_win_close(ino, 0); report_idle_ask(ino); }
static void *lands_and_closes(void *arg) {
    (void)arg; report_landed_note(5000); closes(5000); return NULL;
}
/* K201 kick: a landed chunk no REPORT has taken is asked for when no upload of
 * the file is under way, and again when a REPORT leaves the file: nobody else
 * asks once the writer is idle. */
static void the_last_upload_asks(void) {
    mark(2);
    kicks = 0;
    window(5000); closes(5000); assert(!LOAD(kicks));      /* nothing landed */
    report_landed_note(5001); assert(LOAD(kicks) == 1 && last_delay == 10); /* no window: a replay's PUT */
    window(5000); window(5000);
    report_landed_note(5000); closes(5000); assert(LOAD(kicks) == 1); /* another upload under way */
    report_landed_note(5000); closes(5000); assert(LOAD(kicks) == 2);
    drop(0); mark(1);
    window(5000); window(5000);
    report_landed_note(5000); closes(5000);
    closes(5000); assert(LOAD(kicks) == 3);                /* the last one failed: the earlier chunk is asked for */
    window(5001); window(5000); report_landed_note(5000); closes(5000); assert(LOAD(kicks) == 4); /* per file */
    put_win_close(5001, 0);
    /* during a REPORT of the file: asked again when it leaves the slot */
    struct dirty_snap none = {0};
    int slot = report_begins(1);
    window(5000); report_landed_note(5000); closes(5000);
    unsigned n = LOAD(kicks); /* finds the slot taken: dropped by the REPORT's fast exit */
    report_release(slot, 5000, &none); assert(LOAD(kicks) == n + 1 && !slots_used());
    /* nothing landed since it began: no ask, or a held record would spin */
    slot = report_begins(1); n = LOAD(kicks);
    report_release(slot, 5000, &none); assert(LOAD(kicks) == n);
    /* an upload still under way: its close asks */
    slot = report_begins(1);
    window(5000); window(5000); report_landed_note(5000); closes(5000);
    report_release(slot, 5000, &none); assert(LOAD(kicks) == n);
    closes(5000); assert(LOAD(kicks) == n + 1);
    /* a file whose record is gone again */
    slot = report_begins(1); drop(0); n = LOAD(kicks);
    report_release(slot, 5000, &none); assert(LOAD(kicks) == n);
    /* a whole-set REPORT asks for each of its files */
    struct dirty_snap set = {0};
    mark(1);
    assert(!dirty_set_ensure(&set.held_keys, &set.held_mask, 2));
    dirty_set_put(set.held_keys, set.held_mask, 5000, &set.held_count);
    dirty_set_put(set.held_keys, set.held_mask, 5001, &set.held_count);
    slot = report_begins(2); report_landed_note(5001); n = LOAD(kicks);
    report_release(slot, 0, &set); assert(LOAD(kicks) == n + 1);
    dirty_snap_free(&set);
    drop(1);
    /* two uploads land at once: one of them asks */
    for (int i = 0; i < 200; i++) {
        pthread_t th[2];
        drop(0); mark(1); window(5000); window(5000); n = LOAD(kicks);
        for (int k = 0; k < 2; k++) assert(!pthread_create(&th[k], NULL, lands_and_closes, NULL));
        for (int k = 0; k < 2; k++) assert(!pthread_join(th[k], NULL));
        assert(LOAD(kicks) > n);
    }
    drop(0); quiet();
}

/* A background REPORT that finds every slot taken is asked for again by a slot
 * that is freed: one file for each, oldest first, once. */
static int try_report(efs_ino_t ino) {
    pthread_mutex_lock(&g_client.dirty_mu);
    int slot = pub_try_report_locked(ino);
    pthread_mutex_unlock(&g_client.dirty_mu);
    return slot;
}
static void a_report_without_a_slot_is_asked_for_by_a_release(void) {
    g_client.meta_flush_started = 1;
    mark(4); queued_n = 0;
    /* a held file records nothing: its holder asks when it leaves */
    int held = try_report(5000); assert(held >= 0);
    assert(try_report(5000) == PUB_HELD && !pub_missed_n);
    pub_release(held); assert(!queued_n);
    fill(PUB_SLOTS);
    assert(try_report(5000) == PUB_FULL && try_report(5001) == PUB_FULL && try_report(5000) == PUB_FULL);
    assert(pub_missed_n == 2 && !queued_n);
    pub_release(filler[0]); assert(queued_n == 1 && queued[0] == 5000);
    pub_release(filler[1]); assert(queued_n == 2 && queued[1] == 5001);
    pub_release(filler[2]); assert(queued_n == 2);
    unfill(3, PUB_SLOTS);
    /* a writer's release asks too */
    fill(PUB_SLOTS - 1);
    int writer = write_accept_begin(42); assert(writer >= 0);
    assert(try_report(5002) == PUB_FULL);
    write_accept_end(writer); assert(queued_n == 3 && queued[2] == 5002);
    unfill(0, PUB_SLOTS - 1);
    /* a file published since is passed over by the same release; a whole-set ask is kept */
    queued_n = 0; fill(PUB_SLOTS);
    assert(try_report(5003) == PUB_FULL && try_report(5001) == PUB_FULL && try_report(0) == PUB_FULL);
    drop(3);
    pub_release(filler[0]); assert(queued_n == 1 && queued[0] == 5001);
    pub_release(filler[1]); assert(queued_n == 2 && queued[1] == 0 && !pub_missed_n);
    unfill(2, PUB_SLOTS);
    /* more files than can be kept: one ask for the whole set */
    queued_n = 0; fill(PUB_SLOTS);
    for (unsigned i = 0; i <= PUB_SLOTS; i++) assert(try_report(7000 + i) == PUB_FULL);
    assert(try_report(7000) == PUB_FULL);
    pub_release(filler[0]); assert(queued_n == 1 && queued[0] == 0 && !pub_missed_n);
    unfill(1, PUB_SLOTS); assert(queued_n == 1);
    /* with no pool running nothing is queued */
    g_client.meta_flush_started = 0; queued_n = 0; fill(PUB_SLOTS);
    assert(try_report(5000) == PUB_FULL);
    unfill(0, PUB_SLOTS); assert(!queued_n);
    pub_missed_n = 0;
    for (unsigned i = 0; i < 3; i++) drop(i);
    quiet();
}

static void failed(efs_ino_t ino) {
    pthread_mutex_lock(&g_client.dirty_mu); pub_fail_locked(ino); pthread_mutex_unlock(&g_client.dirty_mu);
}
/* K171: a file whose REPORT failed is asked for by a REPORT that works, oldest
 * first and one at a time: the next only when the one asked before is done.
 * Nothing else asks. */
static void a_failed_report_is_asked_for_after_one_that_works(void) {
    g_client.meta_flush_started = 1;
    mark(4); queued_n = 0;
    report_ask_failed(); assert(!queued_n);
    failed(5000); failed(5001); failed(5000); assert(pub_failed_n == 2 && !queued_n);
    fill(1); unfill(0, 1); assert(!queued_n);              /* a freed slot asks for nothing */
    report_ask_failed(); assert(queued_n == 1 && queued[0] == 5000);
    report_ask_failed(); assert(queued_n == 1);            /* queued: its record waits */
    int slot = try_report(5000); assert(slot >= 0); drop(0);
    report_ask_failed(); assert(queued_n == 1);            /* in its slot */
    pub_release(slot);
    report_ask_failed(); assert(queued_n == 2 && queued[1] == 5001);
    /* it fails again: it leaves its slot and joins the end of the line */
    slot = try_report(5001); assert(slot >= 0); failed(5002); failed(5001); pub_release(slot);
    report_ask_failed(); assert(queued_n == 3 && queued[2] == 5002);
    slot = try_report(5002); assert(slot >= 0); drop(2); pub_release(slot);
    report_ask_failed(); assert(queued_n == 4 && queued[3] == 5001 && !pub_failed_n);
    slot = try_report(5001); assert(slot >= 0); drop(1); pub_release(slot);
    /* a file published since is passed over */
    failed(5000); failed(5003); report_ask_failed(); assert(queued_n == 5 && queued[4] == 5003 && !pub_failed_n);
    slot = try_report(5003); assert(slot >= 0); drop(3); pub_release(slot);
    /* more files than can be kept: one ask for the whole set */
    queued_n = 0;
    for (unsigned i = 0; i <= PUB_SLOTS; i++) failed(7000 + i);
    failed(7000); report_ask_failed(); assert(queued_n == 1 && queued[0] == 0 && !pub_failed_n);
    /* with no pool running nothing is queued and the files are kept */
    g_client.meta_flush_started = 0; queued_n = 0; failed(5002);
    report_ask_failed(); assert(!queued_n && pub_failed_n == 1);
    pub_failed_n = 0;
    quiet();
}

/* K384: a file with a chunk mark and no inode mark, taken by a whole-set REPORT: its own fsync() waits for that. */
static void fsync_waits_for_a_whole_set_holding_its_chunk(void) {
    struct ino_dirty *r = calloc(1, sizeof(*r)); assert(r);
    r->ino = 42; r->chunk_count = r->chunk_cap = 1;
    r->chunk_inos = calloc(1, sizeof(*r->chunk_inos)); r->chunk_idxs = calloc(1, sizeof(*r->chunk_idxs));
    r->chunk_inos[0] = 42; r->next = g_idirty[42]; g_idirty[42] = r; g_idirty_n++;
    struct dirty_snap ds = {0};
    pthread_mutex_lock(&g_client.dirty_mu);
    int whole = pub_enter_locked(0, 1, NULL, 0); assert(whole >= 0);
    report_takes(whole, &ds);
    pthread_mutex_unlock(&g_client.dirty_mu);
    assert(ds.chunk_count == 1 && !idirty_find(42));
    struct caller f = { .kind = REPORT, .ino = 42, .scoped = 1 };
    unsigned n = SLEPT(); run(&f); UNTIL(DONE(f) || SLEPT() > n);
    if (DONE(f)) { fprintf(stderr, "K384: fsync() of a chunk-only file got its slot while the whole-set REPORT held its chunk\n"); exit(1); }
    pub_release(whole); end(&f); assert(f.rc >= 0);
    dirty_snap_free(&ds); quiet();
}
/* K347: behind a background REPORT that keeps applying records a waiter lasts; behind one that applies none, B. */
static void a_background_holders_records_renew_the_waiter(void) {
    for (int applies = 1; applies >= 0; applies--) {
        struct caller h = { .kind = BACKGROUND, .ino = 42 };
        struct caller f = { .kind = REPORT, .ino = 42, .scoped = 1 };
        hold(&h); block(&f);
        if (applies) {
            for (unsigned i = 0; i < 30000 / (4 * B / 5) + 2; i++) {
                unsigned n = SLEPT(); inode(4 * B / 5, 0); UNTIL(DONE(f) || SLEPT() > n);
                if (DONE(f)) { fprintf(stderr, "K347: refused behind a background REPORT that applies records\n"); exit(1); }
                progress(&h);
            }
            end(&h); end(&f); assert(f.rc >= 0);
        } else {
            inode(B, 0); end(&f); assert(f.rc == PUB_REFUSED);
            end(&h);
        }
        quiet();
    }
}
/* ... and behind one that replays, an acknowledged re-upload is that progress; a refused one is not. */
static void a_background_replays_acknowledgements_renew_the_waiter(void) {
    for (int acks = 1; acks >= 0; acks--) {
        struct caller h = { .kind = BACKGROUND, .ino = 42, .replays = 1 };
        struct caller f = { .kind = REPORT, .ino = 42, .scoped = 1 };
        reply_status = acks ? EFS_PUT_CHUNK_OK : EFS_PUT_CHUNK_BUSY;
        hold(&h); block(&f);
        unsigned i = 0;
        for (; i < 30000 / (4 * B / 5) + 2; i++) {
            unsigned n = SLEPT(); inode(4 * B / 5, 0); UNTIL(DONE(f) || SLEPT() > n);
            if (DONE(f)) break;
            progress(&h);
        }
        if (acks) {
            if (DONE(f)) { fprintf(stderr, "K347: refused behind a background replay whose re-uploads are acknowledged\n"); exit(1); }
            end(&h); end(&f); assert(f.rc >= 0);
        } else {
            assert(i == 1); end(&f); assert(f.rc == PUB_REFUSED);
            end(&h);
        }
        quiet();
    }
}
/* Stubs for helpers the empty-snapshot path calls but that do not run on it: the per-inode snapshot lock, the chunk and
 * inode loops (empty), the unit and size shaping (empty) and the id mint. Each returns what an empty snapshot needs. */
static __thread int t_report_refused, t_run_progress, t_shape_capped, t_report_unsized;
static void report_snapshot_lock(efs_ino_t ino) { (void)ino; }
static void report_snapshot_unlock(efs_ino_t ino) { (void)ino; }
static void putid_drop(efs_ino_t ino, uint32_t ci, uint64_t gen) { (void)ino; (void)ci; (void)gen; }
static int report_get_chunk(efs_ino_t only_ino, efs_ino_t ino, uint32_t ci, struct efs_chunk_entry *ce) { (void)only_ino; (void)ino; (void)ci; (void)ce; return -1; }
static int report_fill_owned(efs_ino_t ino, uint32_t ci, struct efs_chunk_rec *rec, uint64_t *seq, const efs_node_id_t observed[EFS_NUM_FRAGMENTS]) { (void)ino; (void)ci; (void)rec; (void)seq; (void)observed; return 0; }
static void cbase_apply(struct efs_chunk_rec *r) { (void)r; }
static uint64_t dcache_base_gen_of(efs_ino_t ino, uint32_t ci, uint64_t fallback) { (void)ino; (void)ci; return fallback; }
static int report_units_shape(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn, struct unit_sent **sent, uint32_t *nsent, struct report_held **held, uint32_t *nheld) { (void)crecs; (void)cseq; (void)pcn; (void)sent; (void)nsent; (void)held; (void)nheld; return EFS_OK; }
static void report_pubid_mint(struct efs_report_pubid *id) { (void)id; }
static uint32_t report_units_remark(const struct report_held *held, uint32_t nheld) { (void)held; return nheld; }
static int report_repair_add(efs_ino_t *repair, uint32_t *n, efs_ino_t ino) { (void)repair; (void)n; (void)ino; return 0; }
int efs_client_rpc_getattr(efs_export_id_t export_id, efs_ino_t ino, struct efs_inode *out) { (void)export_id; (void)ino; (void)out; return -1; }
static int report_get_inode(efs_ino_t only_ino, efs_ino_t ino, struct efs_inode *inode) { (void)only_ino; (void)ino; (void)inode; return -1; }
static uint32_t report_claim_sizes(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn, struct efs_ino_size_rec *irecs, uint64_t *cap, uint32_t in, struct unit_sent *sent, uint32_t *nsent, struct report_held **held, uint32_t *nheld) { (void)crecs; (void)cseq; (void)pcn; (void)irecs; (void)cap; (void)in; (void)sent; (void)nsent; (void)held; (void)nheld; return 0; }
static uint32_t report_hold_unsized(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn, const struct efs_ino_size_rec *irecs, uint32_t in, const efs_ino_t *gone, uint32_t ngone, struct unit_sent *sent, uint32_t *nsent, struct report_held **held, uint32_t *nheld) { (void)crecs; (void)cseq; (void)pcn; (void)irecs; (void)in; (void)gone; (void)ngone; (void)sent; (void)nsent; (void)held; (void)nheld; return 0; }
'''+''.join(function(n) for n in ('efs_client_mark_chunk_dirty','efs_client_mark_ino_dirty'))+r'''
int efs_client_mtime_is_pinned(efs_ino_t ino) { (void)ino; return 0; }
'''+report_head()+r'''
/* K384: the synchronous REPORT (fsync) of a file whose marks cannot be copied out of the table. The REPORT must
 * fail with NOMEM and leave the marks on the record; it must not look like an empty success. */
static void a_failed_snapshot_is_not_an_empty_success(void) {
    struct efs_wait *applied = NULL;
    int stale = 0;
    pthread_mutex_lock(&g_client.lock);
    efs_client_mark_chunk_dirty(41, 0);
    pthread_mutex_unlock(&g_client.lock);
    fail_set_ensure = 1;
    int rc = report_dirty_ino_run(41, 1, 0, &stale, applied);
    fail_set_ensure = 0;
    assert(fail_fired == 1); /* the injected allocation failed in dirty_snap_take_record */
    struct ino_dirty *r = idirty_find(41);
    printf("K384 sync REPORT after a failed take: rc=%d marks=%u\n", rc, r ? (unsigned)r->chunk_count : 0u);
    assert(rc == EFS_ERR_NOMEM);
    assert(r && r->chunk_count == 1);
    pthread_mutex_lock(&g_client.dirty_mu); idirty_free(r); pthread_mutex_unlock(&g_client.dirty_mu);
    quiet();
}

int main(void) {
    assert(!pthread_mutex_init(&g_client.dirty_mu, NULL));
    report_limit_records = 8; report_limit_bytes = 16384;
    g_client.meta_batch = 1;
    fake_now = 1000;
    a_full_pool_without_a_scope_keeps_30_s();
    a_freed_slot_goes_to_the_head();
    the_holders_progress_renews_the_line();
    a_held_inode_waits_on_its_holder();
    nobody_joins_while_a_report_queues();
    a_member_leaving_renews_the_queued_report();
    a_refused_caller_renews_nobody_behind();
    order_of_entry();
    a_holder_learns_it_was_waited_for();
    a_snapshot_leaves_a_held_inode();
    a_queue_behind_a_slot_wait_follows_the_slots();
    fsync_waits_for_a_whole_set_holding_its_chunk();
    a_failed_snapshot_is_not_an_empty_success();
    a_background_holders_records_renew_the_waiter();
    a_background_replays_acknowledgements_renew_the_waiter();
    puts("K347 a waiter behind a background replay follows its acknowledged re-uploads PASS");
    puts("K347 a waiter behind a background REPORT follows its applied records PASS");
    puts("K384 a chunk-only file's fsync() waits for the whole-set REPORT that holds its chunk PASS");
    puts("K171 publication slots: held inode and full pool in order of arrival; B after the holders' progress; no join past a queued REPORT PASS");
    admissions_in_order_on_each_release();
    no_scope_keeps_the_admission_budget();
    only_a_new_low_renews_an_admission();
    new_lows_carry_past_the_old_total();
    drains_are_asked_while_an_admission_waits();
    the_last_upload_asks();
    a_report_without_a_slot_is_asked_for_by_a_release();
    a_failed_report_is_asked_for_after_one_that_works();
    puts("K171 failed REPORT: asked for by a REPORT that works, one file at a time PASS");
    puts("K171 missed ask: a background REPORT without a slot is asked for by a release, one file each PASS");
    puts("K201 kick: a landed chunk asked for when the file's last upload ends and when a REPORT leaves the file PASS");
    puts("K171 REPORT record budget: first come, first served on each release; 8 s without a scope; renewed by a new low only PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-report-') as d:
    p=Path(d)/'test.c';p.write_text(code);exe=str(p.with_suffix(''))
    cmd=shlex.split(os.environ.get('CC','cc'))+cflags()+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror',
        '-Wno-unused-function','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),
        '-DEFS_WAIT_B_MS=1000u','-DEFS_WAIT_HOOKS',str(root/'src/client/progress.c'),str(root/'src/client/put_window.c')]
    subprocess.run(cmd+[str(p),'-o',exe],check=True)
    subprocess.run(wrap()+[exe],check=True,timeout=10)

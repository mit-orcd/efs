#!/usr/bin/env python3
"""K176: the client's remembered full verdict, on a stepped clock. Real code of
src/client/write.c (which members count, who may ask), put_full.h and the errno
wrapper fuse_write_admit of src/client/efs_fuse/write.c. The verdict lines are
written without the verdict lock."""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc

s = csrc.module('write')
a = s.index('static struct put_full_member g_put_full[')
b = s.index('static int put_recv_reply(')
f = csrc.module('efs_fuse')
def cut(start):
    a = f.index(start)
    return f[a:f.index('\n}\n', a) + 3]
wrapper = cut('static int fuse_write_full(uint64_t refused)\n') + cut('static int fuse_write_admit(size_t size, uint64_t refused)\n')
m = s.index('static void put_full_stored(void)')
raced = s[m:s.index('\n}\n', m) + 3].replace('put_full_stored', 'put_full_stored_raced').replace(
    '__atomic_load_n', 'raced_load')
code = r'''
#include "efs/protocol.h"
#include "progress.h"
#include "put_full.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
static uint64_t now = 1u << 20;
static uint64_t report_clock_ms(void) { return now; }
static unsigned down;
static int efs_client_node_is_down(efs_node_id_t id) { return !!(down & (1u << id)); }
static struct { uint32_t node_count; struct { efs_node_id_t id; } nodes[EFS_MAX_NODES]; } g_client;
/* every verdict line is written with the verdict lock free */
static unsigned lines;
static void unlocked(void);
#define fprintf(...) (unlocked(), fprintf(__VA_ARGS__))
''' + s[a:b] + r'''
#undef fprintf
static void unlocked(void) { assert(!pthread_mutex_trylock(&g_put_full_mu)); pthread_mutex_unlock(&g_put_full_mu); lines++; }
/* the admission wrapper over a run that ends as the case says */
struct efs_buf_pressure_waiter { int unused; };
static void efs_buf_pressure_end(void *p) { (void)p; }
static void efs_buf_unreserve(void) {}
static int past, run_rc, fenced;
static int efs_client_rpc_past_deadline(void) { return past; }
static int efs_client_session_fenced(void) { return fenced; }
static void (*during)(void); /* what the mount hears while the call runs */
static int fuse_write_admit_run(size_t n, struct efs_buf_pressure_waiter *p) { (void)n; (void)p; if (during) during(); return run_rc; }
''' + wrapper + r'''
/* what write() returns when the run ends EAGAIN, EIO past its deadline, and with
 * an exchange its deadline cut */
static void returns(int again, int io, int cut) {
    past = 0; run_rc = -EAGAIN; assert(fuse_write_admit(1, efs_client_put_refused()) == again);
    past = 1; run_rc = -EIO; assert(fuse_write_admit(1, efs_client_put_refused()) == io);
    past = 1; run_rc = -ETIMEDOUT; assert(fuse_write_admit(1, efs_client_put_refused()) == cut);
}
static void members(unsigned n) { g_client.node_count = n; for (unsigned i = 0; i < n; i++) g_client.nodes[i].id = i + 1; }
static void refuse(unsigned id, uint8_t wait, uint64_t reclaimed) {
    struct efs_put_full f = { wait, reclaimed };
    (void)put_full_refused(id, &f);
}
static void refuse_all(uint64_t reclaimed) { for (unsigned i = 1; i <= 3; i++) refuse(i, 1, reclaimed); }
/* time passes while the members keep answering "full", nothing reclaimed */
static void pass(uint64_t ms, uint64_t reclaimed) {
    while (ms) { uint64_t d = ms < 1000 ? ms : 1000; now += d; ms -= d; refuse_all(reclaimed); }
}
static int ask(void) { return efs_client_put_full_ask(1); }
static void hear_refused(void) { refuse_all(100); }
static void hear_refused_then_stored(void) { refuse_all(100); put_full_stored(); }
static void hear_stored_then_refused(void) { put_full_stored(); refuse_all(100); }
static void hear_refused_then_accepted(void) { refuse_all(100); for (unsigned i = 1; i <= 3; i++) put_full_accepted(i); }
static void hear_one_refused(void) { refuse(1, 1, 100); }
static void hear(void (*h)(void), int again, int cut) { during = h; returns(again, -EIO, cut); during = NULL; }
/* put_full_stored with another PUT thread acting after its `race_at`th load: one more
 * refusal, then that thread's chunk is stored; or, with `older`, an earlier store's
 * lower mark lands. */
static void put_full_stored_raced(void);
static int race_at, loads, older;
static uint64_t raced_load(uint64_t *p, int order) {
    uint64_t v = __atomic_load_n(p, order);
    if (++loads == race_at) {
        if (older) g_put_refused_kept = g_put_refused_all - 1;
        else { g_put_refused_all++; put_full_stored(); }
    }
    return v;
}
''' + raced + r'''
int main(void) {
    members(3);
    assert(!efs_client_put_cluster_full() && !ask());
    /* before any verdict: full, but every write goes on as it did, nothing claimed */
    refuse_all(100);
    assert(put_full_cluster(1) && !ask() && !ask() && !g_put_full_asking);
    /* a recent refusal is no verdict on a failure with another cause: the call keeps its errno */
    assert(!efs_client_put_cluster_full());
    returns(-EAGAIN, -EIO, -EIO);
    /* the call's own window: refused during it and nothing stored since is ENOSPC for the call that
     * ran out of time or room; an I/O error stays one */
    hear(hear_refused, -ENOSPC, -ENOSPC);
    hear(hear_stored_then_refused, -ENOSPC, -ENOSPC);
    hear(hear_refused_then_stored, -EAGAIN, -EIO);   /* a chunk stored after the refusal */
    hear(hear_refused_then_accepted, -EAGAIN, -EIO); /* the full members take fragments again */
    returns(-EAGAIN, -EIO, -EIO);                    /* a call that began afterwards */
    fenced = 1; hear(hear_refused, -EAGAIN, -EIO); fenced = 0;
    members(4); put_full_accepted(2); put_full_accepted(3);
    hear(hear_one_refused, -EAGAIN, -EIO);           /* a stripe is left to place on */
    members(3);
    refuse_all(100);
    pass(EFS_WAIT_B_MS - 1, 100);
    assert(!ask() && !ask() && !g_put_full_asking);
    /* the verdict stands: a peek claims nothing, one caller asks, the others are answered from memory */
    pass(1, 100);
    efs_node_id_t slots[3] = { 1, 2, 3 };
    assert(put_full_slots_final(slots, 7));
    assert(g_put_full[1].said && g_put_full[2].said && g_put_full[3].said && lines == 3);
    assert(efs_client_put_cluster_full());
    returns(-ENOSPC, -EIO, -ENOSPC); /* a final verdict renames no EIO of another cause */
    assert(!efs_client_put_full_ask(0) && !g_put_full_asking);
    assert(!ask() && g_put_full_asking);
    assert(ask() == 1 && efs_client_put_full_ask(0) == 1);
    efs_client_put_full_asked();
    now += PUT_FULL_ASK_MS - 1;
    assert(ask() == 1);                       /* no interval elapsed */
    now += 1;
    assert(!ask());                           /* elapsed: one asks */
    assert(ask() == 1);
    /* one at a time: an unfinished ask holds the others off past the interval */
    pass(1000, 100);
    assert(ask() == 1);
    efs_client_put_full_asked();
    assert(!ask());
    /* a claim nobody ends is taken for lost after the wait bound */
    pass(EFS_WAIT_B_MS - 1, 100);
    assert(ask() == 1);
    pass(1, 100);
    assert(!ask());
    efs_client_put_full_asked();
    /* room returns: a new reclaimed high clears the verdict at once */
    now += 1;
    assert(ask() == 1);
    refuse_all(101);
    assert(!ask() && !ask() && !g_put_full_asking);
    assert(!g_put_full[1].said && !g_put_full[3].said);   /* a rise: room seen again */
    /* the same for accepted fragments */
    pass(EFS_WAIT_B_MS, 101);
    assert(!ask() && ask() == 1);
    efs_client_put_full_asked();
    assert(g_put_full[1].said);
    for (unsigned i = 1; i <= 3; i++) put_full_accepted(i);
    assert(!g_put_full[1].said && !g_put_full[3].said);
    assert(!put_full_cluster(1) && !ask() && !ask());
    returns(-EAGAIN, -EIO, -EIO);
    /* answers older than the wait bound say nothing */
    now += 1000; refuse(1, 0, 0);
    assert(!ask() && ask() == 1);             /* wait = 0: final at the first answer */
    efs_client_put_full_asked();
    now += EFS_WAIT_B_MS;
    assert(!ask() && !ask());
    /* a fourth member leaves a stripe to place on: no verdict stands. Down, it still does: two members
     * that take the fragments acknowledge a chunk degraded when its third is that member */
    members(4); refuse(1, 0, 0);
    assert(!ask() && !ask() && !put_full_cluster(1));
    down = 1u << 4;
    assert(!ask() && !ask() && !put_full_cluster(1));
    /* one member that takes them and a down one: nothing can be stored */
    refuse(2, 0, 0);
    assert(efs_client_put_cluster_full() && !ask() && ask() == 1);
    efs_client_put_full_asked();
    /* a fifth: two up and one down again */
    members(5); down = 1u << 5;
    refuse(1, 0, 0); refuse(2, 0, 0);
    assert(!efs_client_put_cluster_full());
    /* three members, one full, one down: one up is not a quorum */
    members(3); down = 1u << 3; now += EFS_WAIT_B_MS; refuse(1, 0, 0);
    assert(efs_client_put_cluster_full());
    /* two stored chunks race: the mark of the later one is not moved back */
    for (race_at = 1; race_at <= 2; race_at++) {
        g_put_refused_all++;
        loads = 0;
        put_full_stored_raced();
        assert(g_put_refused_kept == g_put_refused_all);
    }
    /* and an earlier one landing in between does not keep the later mark back */
    g_put_refused_all += 2;
    older = 1; race_at = 2; loads = 0;
    put_full_stored_raced();
    assert(g_put_refused_kept == g_put_refused_all);
    puts("K176 full ask: unchanged before the verdict, one asker per interval and at a time, "
         "memory for the rest, cleared by a rise or an accept, stale answers PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k176-ask-') as td:
    p = Path(td) / 't.c'
    p.write_text(code)
    subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall',
                    '-Wextra', '-Werror', '-I' + str(csrc.root / 'include'), '-I' + str(csrc.root / 'src/client'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=30)

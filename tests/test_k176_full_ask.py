#!/usr/bin/env python3
"""K176: the client's remembered full verdict, on a stepped clock. Real code of
src/client/write.c (which members count, who may ask) and put_full.h."""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc

s = csrc.module('write')
a = s.index('static struct put_full_member g_put_full[')
b = s.index('static int put_recv_reply(')
code = r'''
#include "efs/protocol.h"
#include "progress.h"
#include "put_full.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
static uint64_t now = 1u << 20;
static uint64_t report_clock_ms(void) { return now; }
static unsigned down;
static int efs_client_node_is_down(efs_node_id_t id) { return !!(down & (1u << id)); }
static struct { uint32_t node_count; struct { efs_node_id_t id; } nodes[EFS_MAX_NODES]; } g_client;
''' + s[a:b] + r'''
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
int main(void) {
    members(3);
    assert(!efs_client_put_cluster_full() && !ask());
    /* before any verdict: full, but every write goes on as it did, nothing claimed */
    refuse_all(100);
    assert(efs_client_put_cluster_full() && !ask() && !ask() && !g_put_full_asking);
    pass(EFS_WAIT_B_MS - 1, 100);
    assert(!ask() && !ask() && !g_put_full_asking);
    /* the verdict stands: a peek claims nothing, one caller asks, the others are answered from memory */
    pass(1, 100);
    efs_node_id_t slots[3] = { 1, 2, 3 };
    assert(put_full_slots_final(slots, 7));
    assert(g_put_full[1].said && g_put_full[2].said && g_put_full[3].said);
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
    assert(!efs_client_put_cluster_full() && !ask() && !ask());
    /* answers older than the wait bound say nothing */
    now += 1000; refuse(1, 0, 0);
    assert(!ask() && ask() == 1);             /* wait = 0: final at the first answer */
    efs_client_put_full_asked();
    now += EFS_WAIT_B_MS;
    assert(!ask() && !ask());
    /* a fourth member leaves a stripe to place on: no verdict stands; without it, it does */
    members(4); refuse(1, 0, 0);
    assert(!ask() && !ask());
    down = 1u << 4;
    assert(!ask() && ask() == 1);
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

#!/usr/bin/env python3
"""Execute the production choice of the truncate entry to sweep (trunc_pick): a shrink every second must not starve it.

Each fence-history entry has its own first-seen time. The sweep takes the newest entry that is TRUNC_SWEEP_MIN_AGE_NS
old, never a younger one, keeps it until it is retired (a newer shrink does not restart the round), and picks again
once a lane shows the entry cannot finish (trunc_work_drop). Before the fix the age restarted at every new entry, so a
shrink every 1.3 s was never swept, the history reached 32 entries and ftruncate() returned EBUSY."""
import os, subprocess, tempfile
from pathlib import Path
import csrc
from sanitize_env import cflags, timeout, wrap
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host', 'EFS_TRUNC_PICK_SOURCE')
a = s.index('#define TRUNC_AGE_SLOTS')
b = s.index('/* Serial truncate proposals must yield')
code = r'''
#include "efs/common.h"
#include "efs/fence_view.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define TRUNC_SWEEP_MIN_AGE_NS (2000ull * 1000000ull)
''' + s[a:b] + r'''
#define SEC 1000000000ull
static struct efs_fence_history h;
static void shrink(uint64_t epoch, uint64_t size) { assert(efs_fence_history_append_pruned(&h, epoch, size) == EFS_OK); }
static void retire_through(int at) {
    struct efs_fence_history n = {0};
    for (uint32_t i = at + 1; i < h.count; i++) n.entries[n.count++] = h.entries[i];
    h = n;
}
static void clear_choices(void) {
    memset(trunc_age, 0, sizeof(trunc_age));
    memset(trunc_work, 0, sizeof(trunc_work));
}
static int pair_scan(efs_ino_t other, unsigned reverse, unsigned stagger) {
    struct efs_fence_history one = {0};
    one.count = 1;
    one.entries[0].epoch = 1;
    efs_ino_t ids[] = {5689, other};
    unsigned hits[2] = {0}, first[2] = {99, 99};
    clear_choices();
    for (unsigned t = 0; t <= 60; t++) {
        for (unsigned j = 0; j < 2; j++) {
            unsigned i = j ^ reverse;
            if (i && t < stagger) continue;
            if (trunc_pick(ids[i], &one, (1000+t)*SEC) == 0) {
                if (!hits[i]++) first[i] = t;
            }
        }
    }
    printf("slots=%u,%u reverse=%u stagger=%u first=%u,%u hits=%u,%u\n",
           trunc_slot(ids[0],1), trunc_slot(ids[1],1), reverse, stagger,
           first[0], first[1], hits[0], hits[1]);
    return first[0] == 2 && first[1] == 2+stagger && hits[0] == 59 && hits[1] == 59-stagger;
}
static int fixed_scans(unsigned interval, unsigned reverse, unsigned retire) {
    efs_ino_t ids[16];
    unsigned hits[16] = {0}, n = 0;
    for (efs_ino_t ino = 4097; n < 16 && ino < 1000000; ino += 2)
        if (trunc_slot(ino, 1) == 3945) ids[n++] = ino;
    assert(n == 16);
    struct efs_fence_history one = {0};
    one.count = 1;
    one.entries[0].epoch = 1;
    clear_choices();
    for (unsigned scan = 0; scan <= 60; scan++) {
        for (unsigned j = 0; j < n; j++) {
            unsigned i = reverse ? n-1-j : j;
            if (retire && hits[i]) continue;
            if (trunc_pick(ids[i], &one, (1000 + interval*scan)*SEC) == 0) {
                assert(interval*scan >= 2);
                hits[i]++;
            }
        }
    }
    int ok = 1;
    printf("interval=%u reverse=%u retire=%u hits=", interval, reverse, retire);
    for (unsigned i = 0; i < n; i++) {
        printf("%s%u", i ? "," : "", hits[i]);
        ok &= hits[i] == (retire ? 1u : interval == 1 ? 59u : 60u);
    }
    puts("");
    return ok;
}
static void pressure(void) {
    /* Force identical full hashes, not just equal home slots. Choose
     * different inodes and epochs with the same XOR input to the mixer. */
    const uint64_t t = 1000 * SEC;
    const uint64_t factor = 0xC2B2AE3D27D4EB4Full;
    efs_ino_t ids[TRUNC_AGE_PROBES + 1];
    unsigned n = TRUNC_AGE_PROBES + 1;
    uint64_t epoch = 1;
    while (epoch < 1000000 && trunc_slot(7, epoch) != TRUNC_AGE_SLOTS - 1) epoch++;
    assert(epoch < 1000000);
    clear_choices();
    for (unsigned i = 0; i < n; i++) {
        ids[i] = 7 ^ (epoch * factor) ^ ((epoch+i) * factor);
        assert(ids[i] && trunc_hash(ids[i], epoch+i) == trunc_hash(7, epoch));
        assert(!trunc_sweep_due(ids[i], epoch+i, t));
    }
    assert(trunc_age[TRUNC_AGE_SLOTS-1].ino == ids[0]);
    for (unsigned i = n; i-- > 0;)
        assert(!trunc_sweep_due(ids[i], epoch+i, t + 2*SEC - 1));
    uint64_t extra = epoch+n-1;
    assert(!trunc_sweep_due(ids[n-1], extra, t + 2*SEC));
    for (unsigned i = 0; i < n-1; i++)
        assert(trunc_sweep_due(ids[i], epoch+i, t + 2*SEC));
    /* Stale slot replacement must restart both incoming and evicted ages. */
    assert(!trunc_sweep_due(ids[n-1], extra, t + 3*SEC));
    assert(!trunc_sweep_due(7, epoch, t + 3*SEC));
    assert(!trunc_sweep_due(ids[n-1], extra, t + 5*SEC - 1));
    assert(!trunc_sweep_due(7, epoch, t + 5*SEC - 1));
    assert(trunc_sweep_due(ids[n-1], extra, t + 5*SEC));
    assert(trunc_sweep_due(7, epoch, t + 5*SEC));

    /* Two distinct epochs of one inode with the same home slot. */
    extra = epoch+1;
    while (extra < 1000000 && trunc_slot(7, extra) != TRUNC_AGE_SLOTS - 1) extra++;
    assert(extra < 1000000);
    clear_choices();
    struct efs_fence_history pair = {0};
    pair.count = 1;
    pair.entries[0].epoch = epoch;
    assert(trunc_pick(7, &pair, t) == -1);
    pair.count = 2;
    pair.entries[1].epoch = extra;
    assert(trunc_pick(7, &pair, t + SEC) == -1);
    assert(trunc_pick(7, &pair, t + 2*SEC) == 0);
    assert(trunc_pick(7, &pair, t + 3*SEC) == 0);
    trunc_work_drop(7);
    assert(trunc_pick(7, &pair, t + 3*SEC) == 1);
}
/* Different ages, same work slot. Without independent holds every
 * newly eligible epoch replaces both unfinished sweeps. */
static void held_pair(efs_ino_t other, unsigned reverse) {
    efs_ino_t ids[] = {4165, other};
    struct efs_fence_history pending = {0};
    for (unsigned j = 0; j < 15; j++) {
        assert(efs_fence_history_append_pruned(&pending, j+1, 100+j) == EFS_OK);
        for (unsigned i = 0; i < 2; i++)
            assert(trunc_pick(ids[i^reverse], &pending, (1000+j)*SEC) == (j < 2 ? -1 : 0));
    }
    /* Drop the home entry. The hole cannot hide the other choice. */
    trunc_work_drop(ids[reverse]);
    assert(trunc_pick(ids[1^reverse], &pending, 1014*SEC) == 0);
    assert(trunc_pick(ids[reverse], &pending, 1014*SEC) == 12);
    trunc_work_drop(ids[1^reverse]);
    assert(trunc_pick(ids[1^reverse], &pending, 1014*SEC) == 12);
}
/* Many files can share a work slot even when their ages never collide.
 * Until retirement, advancing age alone must not restart a lane round. */
static void held_cohort(unsigned count, unsigned reverse) {
    efs_ino_t ids[16];
    struct efs_fence_history pending = {0};
    unsigned n = 0, switches = 0;
    assert(count <= 16);
    for (efs_ino_t ino = 4097; n < count && ino < 1000000; ino += 2)
        if (trunc_slot(ino, 0) == 456) ids[n++] = ino;
    assert(n == count);
    clear_choices();
    for (unsigned t = 0; t < 15; t++) {
        assert(efs_fence_history_append_pruned(&pending, t+1, 100+t) == EFS_OK);
        for (unsigned i = 0; i < count; i++) {
            efs_ino_t ino = ids[reverse ? count-1-i : i];
            int k = trunc_pick(ino, &pending, (1000+t)*SEC);
            if (t < 2) {
                assert(k == -1);
                continue;
            }
            assert(k >= 0 && (unsigned)k + 2 <= t);
            switches += k != 0;
        }
    }
    fprintf(stderr, "held cohort %u reverse=%u off initial target=%u\n", count, reverse, switches);
    assert(!switches);
    for (unsigned i = 0; i < count; i++) {
        trunc_work_drop(ids[i]);
        assert(trunc_pick(ids[i], &pending, 1014*SEC) == 12);
    }
}
int main(void) {
    pressure();
    assert(trunc_slot(5689,1) == trunc_slot(6161,1));
    assert(trunc_slot(5689,1) != trunc_slot(6163,1));
    int ok = 1;
    for (unsigned reverse = 0; reverse < 2; reverse++) {
        for (unsigned interval = 1; interval <= 3; interval++)
            for (unsigned retire = 0; retire <= 1; retire++)
                ok &= fixed_scans(interval, reverse, retire);
        ok &= pair_scan(6163, reverse, 0);
        ok &= pair_scan(6161, reverse, 0);
        ok &= pair_scan(6161, reverse, 1);
    }
    if (!ok) return 1;
    clear_choices();
    assert(trunc_slot(4165, 0) == trunc_slot(6749, 0));
    assert(trunc_slot(4165, 0) != trunc_slot(6751, 0));
    for (unsigned order = 0; order < 2; order++) {
        clear_choices();
        held_pair(6751, order);
        clear_choices();
        held_pair(6749, order);
        held_cohort(8, order);
        held_cohort(16, order);
    }
    clear_choices();
    uint64_t t = 1000 * SEC, epoch = 0;
    /* a young entry is not swept */
    epoch++; shrink(epoch, 100);
    assert(trunc_pick(7, &h, t) == -1);
    assert(trunc_pick(7, &h, t + SEC) == -1);
    assert(trunc_pick(7, &h, t + 2 * SEC) == 0);
    /* a shrink every 1.3 s (rising lengths: nothing is pruned) never keeps the choice at -1 */
    int first = -1;
    for (int i = 0; i < 20 && first < 0; i++) {
        t += 1300000000ull;
        epoch++; shrink(epoch, 100 + epoch);
        first = trunc_pick(7, &h, t);
    }
    assert(first >= 0 && h.entries[first].epoch < epoch); /* an older, old-enough entry: never the young newest */
    uint64_t held = h.entries[first].epoch;
    /* the choice is kept while newer entries arrive and age */
    for (int i = 0; i < 6; i++) {
        t += 1300000000ull;
        epoch++; shrink(epoch, 100 + epoch);
        int k = trunc_pick(7, &h, t);
        assert(k >= 0 && h.entries[k].epoch == held);
    }
    /* once retired the next newest old-enough entry is taken, and it is not younger than the gate */
    int k = -1;
    for (uint32_t i = 0; i < h.count; i++) if (h.entries[i].epoch == held) k = (int)i;
    retire_through(k);
    k = trunc_pick(7, &h, t);
    assert(k >= 0 && h.entries[k].epoch > held);
    /* a lane that already reached a newer entry: drop, and the next pass chooses again */
    trunc_work_drop(7);
    int again = trunc_pick(7, &h, t);
    assert(again >= 0 && again == k);
    /* another inode is independent */
    assert(trunc_pick(9, &h, t) == -1);
    puts("truncate pick: per-entry age, newest old-enough entry, held until retired, dropped on request PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-trunc-pick-') as tmp:
    p = Path(tmp) / 'test.c'
    p.write_text(code)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    *cflags(), '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run(wrap() + [str(p.with_suffix(''))], check=True, timeout=timeout(5))

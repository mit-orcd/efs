#!/usr/bin/env python3
"""Execute the production choice of the truncate entry to sweep (trunc_pick): a shrink every second must not starve it.

Each fence-history entry has its own first-seen time. The sweep takes the newest entry that is TRUNC_SWEEP_MIN_AGE_NS
old, never a younger one, keeps it until it is retired (a newer shrink does not restart the round), and picks again
once a lane shows the entry cannot finish (trunc_work_drop). Before the fix the age restarted at every new entry, so a
shrink every 1.3 s was never swept, the history reached 32 entries and ftruncate() returned EBUSY."""
import os, subprocess, tempfile
from pathlib import Path
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host', 'EFS_TRUNC_PICK_SOURCE')
a = s.index('#define TRUNC_AGE_SLOTS')
b = s.index('/* Serial truncate proposals must yield')
code = r'''
#include "efs/common.h"
#include "efs/fence_view.h"
#include <assert.h>
#include <stdio.h>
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
int main(void) {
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
                    '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=5)

#!/usr/bin/env python3
"""K259 timing probe: patch src/client/write.c of a scratch copy (never committed). usage: probe.py TREE

efs-fuse then logs one line per report_snapshot_lock/unlock pair: set (0 one file, 1 whole set), wait_ns, hold_ns,
chunks, and the ns after the acquisition at which each part ended (0: not reached): save, alloc, loop, shape, build."""
import re, sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/client/write.c'
src = path.read_text()


def put(anchor, text, before=False, need=True):
    global src
    if anchor not in src:
        if need:
            sys.exit('probe: anchor missing: ' + anchor)
        return
    src = src.replace(anchor, text + anchor if before else anchor + text, 1)


put('static __thread int t_report_idx;\n', '''#include <time.h>
static __thread uint64_t k_t0, k_wait, k_chunks, k_m[5];
static uint64_t k_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ull + t.tv_nsec; }
#define K_MARK(i) (k_m[i] = k_ns() - k_t0)
static void k_begin(uint64_t t) { k_t0 = k_ns(); k_wait = k_t0 - t; k_chunks = 0; memset(k_m, 0, sizeof(k_m)); }
static void k_end(int set, uint64_t hold)
{
    fprintf(stderr, "k259 set=%d wait_ns=%llu hold_ns=%llu chunks=%llu save=%llu alloc=%llu loop=%llu shape=%llu build=%llu\\n",
            set, (unsigned long long)k_wait, (unsigned long long)hold, (unsigned long long)k_chunks,
            (unsigned long long)k_m[0], (unsigned long long)k_m[1], (unsigned long long)k_m[2],
            (unsigned long long)k_m[3], (unsigned long long)k_m[4]);
}
''')
put('static void report_snapshot_lock(efs_ino_t ino)\n{\n', '    uint64_t k_in = k_ns();\n')
put('    if (!ino) { efs_client_table_lock(); return; }\n', '', before=True)
src = src.replace('    if (!ino) { efs_client_table_lock(); return; }\n',
                  '    if (!ino) { efs_client_table_lock(); k_begin(k_in); return; }\n', 1)
put('    t_report_idx = 1;\n', '    k_begin(k_in);\n')
src = src.replace('    if (!ino) { efs_client_table_unlock(); return; }\n',
                  '    uint64_t k_hold = k_ns() - k_t0;\n'
                  '    if (!ino) { efs_client_table_unlock(); k_end(1, k_hold); return; }\n', 1)
put('    efs_client_unlock_dir(ino);\n    pthread_mutex_unlock(&g_client.lock);\n', '    k_end(0, k_hold);\n')
put('    pub_slots[pub].since_ms = ds.since_ms;\n', '    K_MARK(0);\n    k_chunks = ds.chunk_count;\n')
# the parts of the initial hold; only the unchanged tree has these anchors
put('    int fault_fail = 0; /* EFS_FAULTS', '    K_MARK(1);\n', before=True, need=False)
put('    shape_rc = report_units_shape(crecs, cseq, &cn, &usent, &nusent, &uheld, &nuheld);\n',
    '    K_MARK(2);\n', before=True, need=False)
put('    report_sent = 0;\n    if (shape_rc != EFS_OK) {\n', '    K_MARK(3);\n', before=True, need=False)
put('        extra_cap--;\n    }\n', '    K_MARK(4);\n', need=False)
path.write_text(src)
print('probe applied')

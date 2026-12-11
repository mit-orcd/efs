#!/usr/bin/env python3
# probe.py TREE   test-build-only timing probes for K260 (REPORT stall); never committed to src. Run on a scratch copy.
# Every line starts with "rstall " and is written to the client's stderr; reduce.py joins them by REPORT sequence.
import pathlib, sys
tree = pathlib.Path(sys.argv[1])

def sub(path, old, new):
    p = tree / path
    s = p.read_text()
    assert s.count(old) == 1, (path, old[:60], s.count(old))
    p.write_text(s.replace(old, new))

W = "src/client/write.c"
sub(W, "static struct pub_slot pub_slots[PUB_SLOTS];\n", """static struct pub_slot pub_slots[PUB_SLOTS];
/* K260 probe: which REPORT holds each slot */
static uint64_t rs_hold_seq[PUB_SLOTS], rs_seq_next;
static int rs_hold_sync[PUB_SLOTS];
static uint64_t rs_hold_t0[PUB_SLOTS];
uint64_t rs_now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000ull + (uint64_t)ts.tv_nsec / 1000ull;
}
""")
# holder id taken with the slot
sub(W, "    uint64_t slot_waited = report_clock_ms() - slot_begin; /* behind another REPORT */\n",
"""    uint64_t slot_waited = report_clock_ms() - slot_begin; /* behind another REPORT */
    uint64_t rs_id = __atomic_add_fetch(&rs_seq_next, 1, __ATOMIC_RELAXED);
    rs_hold_seq[pub] = rs_id; rs_hold_sync[pub] = sync; rs_hold_t0[pub] = rs_now_us();
""")
# per send line
sub(W, "            t_rpc_ms += report_mono_ms() - t0;\n        }\n        if (rc == EFS_ERR_STALE)\n            nstale++;",
"""            t_rpc_ms += report_mono_ms() - t0;
            fprintf(stderr, "rstall rep id=%llu sync=%d ino=%llu recs=%u inos=%u hold_us=%llu slotwait_ms=%llu end_us=%llu rc=%d\\n",
                    (unsigned long long)rs_id, sync, (unsigned long long)only_ino, cn, in,
                    (unsigned long long)(rs_now_us() - rs_hold_t0[pub]), (unsigned long long)slot_waited,
                    (unsigned long long)rs_now_us(), rc);
        }
        if (rc == EFS_ERR_STALE)
            nstale++;""")
# writer / writeback wait for the slot, with the holder
sub(W, """    uint64_t end = pub_wait_end_ms();
    pthread_mutex_lock(&g_client.dirty_mu);
    int slot = pub_get_locked(ino, 0, end);
    pthread_mutex_unlock(&g_client.dirty_mu);
    return slot >= 0 ? slot : -EAGAIN;""", """    uint64_t end = pub_wait_end_ms();
    uint64_t rs_t0 = rs_now_us(), hid = 0;
    int hsync = -1;
    pthread_mutex_lock(&g_client.dirty_mu);
    for (int i = 0; i < PUB_SLOTS; i++)
        if (pub_slot_holds(i, ino) && !pub_slots[i].acceptors) {
            hid = rs_hold_seq[i];
            hsync = rs_hold_sync[i];
        }
    int slot = pub_get_locked(ino, 0, end);
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (rs_now_us() - rs_t0 >= 1000)
        fprintf(stderr, "rstall slotwait tid=%ld ino=%llu us=%llu holder=%llu holder_sync=%d end_us=%llu\\n",
                (long)syscall(SYS_gettid), (unsigned long long)ino, (unsigned long long)(rs_now_us() - rs_t0),
                (unsigned long long)hid, hsync, (unsigned long long)rs_now_us());
    return slot >= 0 ? slot : -EAGAIN;""")
sub(W, "#include <sys/stat.h>\n", "#include <sys/stat.h>\n#include <sys/syscall.h>\n")
# background try that bounced
sub(W, "    if (slot == PUB_FULL)\n        pub_miss_locked(ino);\n    return slot;",
"""    if (slot == PUB_FULL)
        pub_miss_locked(ino);
    if (slot < 0)
        fprintf(stderr, "rstall bounce ino=%llu why=%s end_us=%llu\\n", (unsigned long long)ino,
                slot == PUB_FULL ? "full" : "held", (unsigned long long)rs_now_us());
    return slot;""")
A = "src/client/efs_fuse/append.c"
sub(A, "    int rc = EFS_ERR_BUSY;\n    if (!efs_client_rpc_past_deadline()) {\n        int lr = append_lock_try(ino, \"pressure\", 1);",
"""    int rc = EFS_ERR_BUSY;
    extern uint64_t rs_now_us(void);
    uint64_t rs_t0 = rs_now_us();
    if (!efs_client_rpc_past_deadline()) {
        int lr = append_lock_try(ino, "pressure", 1);""")
sub(A, "    efs_wait_scope_leave(&scope);\n    return rc;\n}\n\n/* One coalesced pressure wakeup",
"""    efs_wait_scope_leave(&scope);
    fprintf(stderr, "rstall pflush tid=%ld ino=%llu us=%llu rc=%d end_us=%llu\\n", (long)syscall(SYS_gettid), (unsigned long long)ino,
            (unsigned long long)(rs_now_us() - rs_t0), rc, (unsigned long long)rs_now_us());
    return rc;
}

/* One coalesced pressure wakeup""")
sub(A, "#include", "#include <sys/syscall.h>\n#include", ) if False else None
sub(A, '#include "append.h"\n', '#include "append.h"\n#include <sys/syscall.h>\n')
F = "src/client/efs_fuse/write.c"
sub(F, "    rc = fuse_write_admit_run(size, &waiter);\n",
"""    extern uint64_t rs_now_us(void);
    uint64_t rs_t0 = rs_now_us();
    rc = fuse_write_admit_run(size, &waiter);
    if (rs_now_us() - rs_t0 >= 1000)
        fprintf(stderr, "rstall gate us=%llu rc=%d end_us=%llu\\n", (unsigned long long)(rs_now_us() - rs_t0), rc,
                (unsigned long long)rs_now_us());
""")
print("probe applied to", tree)

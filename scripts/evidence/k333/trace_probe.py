#!/usr/bin/env python3
"""K333: why a write() sleeps in buffer admission. Temporary instrumentation for a SCRATCH export, never the repo.

usage: trace_probe.py TREE      (a `git archive` export; apply after k261/status_probe.py if both are wanted)

The mount prints, on stderr:
  K333 form ...   each of the first 12 times the admission queue goes from empty to one waiter, with the pool's state
  K333 sleep ...  each of the first 12 actual sleeps, with what the sleeper was short of
  K333 sum ...    cumulative, every 2 s of activity:
    formed/emptied      queue empty -> one waiter / back to empty
    queued_ms           time with a non-empty queue
    ok[site]            reservations granted, by call site in fuse_write_admit_run (1 entry, 2 after trim,
                        3 top of the wait loop, 4 after a drain, 5 before sleeping)
    no_<reason>[site]   reservations refused: held (credit still held), head_fits (someone else is head, request
                        fits beside the head's), head_alone (fits alone but not beside the head's), head_full
                        (someone else is head, no room), full_bytes / full_meta (no other head, no room)
    sleep_beside        sleeps while the request fitted beside the head's (or the sleeper is head and fits)
    sleep_alone         sleeps while the request fitted alone only
    sleep_full          sleeps with no room for the request
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def sub(path, old, new, count=1):
    p = tree / path
    s = p.read_text()
    assert s.count(old) == count, f'{path}: {s.count(old)} of {old!r}'
    p.write_text(s.replace(old, new))


PROBE = r'''
__thread int k333_site;
static uint64_t k3_formed, k3_emptied, k3_queued_ms, k3_since, k3_last, k3_ok[6], k3_no[6][6];
static uint64_t k3_sl[3], k3_nsleep;
/* 0: fits beside the head's claim (or is the head's and fits), 1: fits alone only, 2: no room */
static int k3_fit(struct efs_buf_pressure_waiter *me, uint64_t bytes, uint64_t metadata)
{
    struct efs_buf_pressure_waiter *h = pressure_head_locked();
    if (!room_for_locked(bytes, metadata)) return 2;
    if (!h || h == me) return 0;
    return room_for_locked(bytes + h->bytes, metadata + h->metadata) ? 0 : 1;
}
static void k3_state(const char *what, uint64_t n, uint64_t bytes, uint64_t metadata)
{
    struct efs_buf_pressure_waiter *h = pressure_head_locked();
    fprintf(stderr, "K333 %s %llu t_ms=%llu live=%llu reserved=%llu hard=%llu meta=%llu meta_reserved=%llu "
            "request=%llu head_request=%llu\n", what, (unsigned long long)n, (unsigned long long)efs_wait_now_ms(),
            (unsigned long long)g_live, (unsigned long long)g_reserved, (unsigned long long)g_hard,
            (unsigned long long)g_metadata, (unsigned long long)g_meta_reserved, (unsigned long long)bytes,
            (unsigned long long)(h ? h->bytes : 0));
    (void)metadata;
}
static void k3_reserve(uint64_t bytes, uint64_t metadata, int ok, int held)
{
    static const char *const why[6] = { "held", "head_fits", "head_alone", "head_full", "full_bytes", "full_meta" };
    int site = k333_site < 6 ? k333_site : 0;
    if (ok) k3_ok[site]++;
    else {
        struct efs_buf_pressure_waiter *h = pressure_head_locked();
        int r;
        if (held) r = 0;
        else if (h && h != t_pressure_waiter) r = 1 + k3_fit(t_pressure_waiter, bytes, metadata);
        else r = g_live + g_reserved + bytes > g_hard ? 4 : 5;
        k3_no[r][site]++;
    }
    uint64_t now = efs_wait_now_ms();
    if (now - k3_last < 2000) return;
    k3_last = now;
    char line[2048];
    int n = snprintf(line, sizeof line, "K333 sum formed=%llu emptied=%llu queued_ms=%llu sleep_beside=%llu "
                     "sleep_alone=%llu sleep_full=%llu ok=", (unsigned long long)k3_formed,
                     (unsigned long long)k3_emptied,
                     (unsigned long long)(k3_queued_ms + (g_pressure_waiters ? now - k3_since : 0)),
                     (unsigned long long)k3_sl[0], (unsigned long long)k3_sl[1], (unsigned long long)k3_sl[2]);
    for (int s = 1; s < 6; s++) n += snprintf(line + n, sizeof line - n, "%llu,", (unsigned long long)k3_ok[s]);
    for (int r = 0; r < 6; r++) {
        n += snprintf(line + n, sizeof line - n, " no_%s=", why[r]);
        for (int s = 1; s < 6; s++) n += snprintf(line + n, sizeof line - n, "%llu,", (unsigned long long)k3_no[r][s]);
    }
    fprintf(stderr, "%s\n", line);
}
'''

B = 'src/client/bufpool.c'
sub(B, 'static void pressure_changed_locked(int progress)\n{', PROBE + 'static void pressure_changed_locked(int progress)\n{')
sub(B, '    while (*last) last = &(*last)->next;\n    *last = w;\n',
    '    if (!g_pressure_waiters) {\n        k3_since = efs_wait_now_ms();\n'
    '        if (++k3_formed <= 12) k3_state("form", k3_formed, 0, 0);\n    }\n'
    '    while (*last) last = &(*last)->next;\n    *last = w;\n')
sub(B, '    if (*at) *at = w->next;\n',
    '    if (*at) *at = w->next;\n    if (!g_pressure_waiters) { k3_emptied++; k3_queued_ms += efs_wait_now_ms() - k3_since; }\n')
sub(B, '        rc = efs_wait_cond(&w->wait, &g_pressure_cv, &g_bp_mu, NULL, end_ms);\n',
    '        {\n            int fit = k3_fit(w, w->bytes, w->metadata);\n            k3_sl[fit]++;\n'
    '            if (++k3_nsleep <= 12)\n'
    '                k3_state(fit == 2 ? "sleep-no-room" : fit ? "sleep-fits-alone" : "sleep-fits-beside", k3_nsleep,\n'
    '                         w->bytes, w->metadata);\n        }\n'
    '        rc = efs_wait_cond(&w->wait, &g_pressure_cv, &g_bp_mu, NULL, end_ms);\n')
sub(B, '    pthread_mutex_unlock(&g_bp_mu);\n    return ok ? 0 : EFS_ERR_BUSY;\n',
    '    k3_reserve(bytes, metadata, ok, !ok && (t_credit_owner->body || t_credit_owner->metadata));\n'
    '    pthread_mutex_unlock(&g_bp_mu);\n    return ok ? 0 : EFS_ERR_BUSY;\n')

# number the five calls in fuse_write_admit_run, in source order
W = tree / 'src/client/efs_fuse/write.c'
s = W.read_text()
head, tail = s.split('static int fuse_write_admit_run(', 1)
parts = tail.split('efs_buf_reserve_request(')
assert len(parts) == 6, len(parts)
tail = parts[0] + ''.join(f'(k333_site = {i}, efs_buf_reserve_request)(' + parts[i] for i in range(1, 6))
W.write_text(head + 'extern __thread int k333_site;\nstatic int fuse_write_admit_run(' + tail)
sub('src/client/efs_fuse/append.c', '    if (ready) {\n        g_pressure.pending = 1;\n',
    '    if (!ready) fprintf(stderr, "K333 kick failed\\n");\n    if (ready) {\n        g_pressure.pending = 1;\n')

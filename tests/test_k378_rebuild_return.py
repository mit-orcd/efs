#!/usr/bin/env python3
"""K378: the rebuild pass of host_rebuild_pass()/dg_one() over a stubbed mark store and node table.

Slices the production dg_* block and host_rebuild_pass() out of raft_host.c and runs them over an
in-memory sorted mark table, a six-node table and stubs for the peer calls. The clock only moves
when the test moves it (never inside a pass), so the 1 s budget never ends a pass.
Cases 1-4 fail on a rebuild pass that waits a rotation after a member's return or a failure and
that does not report a capped pass; 5-8 are controls (see docs/status/2026-12/k378-design-20261217.md)."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
import csrc

s = csrc.module('raft_host')


def end_of(name_sig):
    a = s.index(name_sig)
    return a, s.index('\n}\n', a) + 3


def cut(text, sig):
    a = text.index(sig)
    return text[:a] + text[text.index('\n}\n', a) + 3:]


a = s.index('#define DG_SCAN_MAX')
_, b = end_of('static int host_rebuild_pass(') if 'static int host_rebuild_pass(' in s \
    else end_of('static void host_rebuild_pass(')
region = s[a:b]
for sig in ('static struct efs_conn *dg_conn_get(', 'static void dg_conn_release(',
            'static int dg_get_fragment(', 'static int dg_put_fragment(',
            'static int dg_commit_probe(', 'static int dg_propose_clear('):
    region = cut(region, sig)
ia, ib = end_of('static unsigned host_gc_backlog_idle(')
idle = '#define GC_LOOP_MS 1000\n#define GC_BACKLOG_IDLE_MS 20u\n' + s[ia:ib]
deg_a = csrc.hblock('raft_host', '#define EFS_NUM_FRAGMENTS', '\n') if False else ''
hdr = (Path(csrc.root) / 'include/efs/meta_apply.h').read_text()
da = hdr.index('#define EFS_META_DEGRADED_VAL')
deg = hdr[da:hdr.index('};', hdr.index('struct efs_meta_degraded {', da)) + 3]

code = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <pthread.h>
#include "efs/common.h"
#define HOST_NGROUPS 2
#define EFS_MD_DEGRADED_CLEAR_LEN 64
""" + deg + r"""
#define MAXM 3200
struct efs_kv { int unused; };
struct efs_export { int unused; };
struct efsd_server { pthread_mutex_t lock; uint32_t node_count; struct efs_node nodes[EFS_MAX_NODES];
    efs_node_id_t id; uint64_t rebuilt_fragments, rebuild_failures, rebuild_retired; };
struct efs_raft_host { struct efs_kv *kv; struct efsd_server *s; int gc_running, running; };
struct mark { uint8_t key[24], val[EFS_META_DEGRADED_VAL]; int present; };
static struct mark M[MAXM]; static int NM;
static uint64_t g_now = 1000000000ull;
static uint64_t now_us_(void) { return g_now; }
static int gc_gi(uint8_t group) { return group == 0 ? 0 : 1; }
static void efs_telemetry_log(int a, const char *f, ...) { (void)a; (void)f; }
static int server_test_rebuild_sample_held(void) { return 0; }
static int server_put_sync_settled(void) { return 1; }
static struct efs_export EXP;
static struct efs_export *host_gc_export(struct efs_raft_host *h) { (void)h; return &EXP; }
static void server_export_put(struct efsd_server *sv, struct efs_export *e) { (void)sv; (void)e; }
static int efs_kv_key_degraded_prefix(uint32_t anchor, uint8_t *out, uint32_t *len) { (void)anchor; out[0] = 1; out[1] = 2; out[2] = 3; *len = 3; return EFS_OK; }
static int64_t efs_meta_degraded_count_peek(uint32_t a) { (void)a; int n = 0; for (int i = 0; i < NM; i++) n += M[i].present; return n; }
static void efs_meta_degraded_count_begin(uint32_t a) { (void)a; }
static void efs_meta_degraded_count_derived(uint32_t a, uint64_t n) { (void)a; (void)n; }
static int efs_meta_degraded_count_zero_if(uint32_t a, int64_t e) { (void)a; (void)e; return 0; }
static int efs_kv_scan_prefix(struct efs_kv *kv, const uint8_t *p, uint32_t pl,
    int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u) { (void)kv; (void)p; (void)pl; (void)cb; (void)u; return 0; }
static long scanned[MAXM];
static int efs_kv_scan_from(struct efs_kv *kv, const uint8_t *p, uint32_t pl, const uint8_t *from, uint32_t fl,
    int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u)
{
    (void)kv; (void)p; (void)pl;
    for (int i = 0; i < NM; i++) {
        if (!M[i].present) continue;
        if (fl && memcmp(M[i].key, from, 24) < 0) continue;
        if (cb(u, M[i].key, 24, M[i].val, EFS_META_DEGRADED_VAL)) break;
    }
    return 0;
}
static int efs_kv_get(struct efs_kv *kv, const uint8_t *key, uint32_t kl, uint8_t *val, uint32_t *vl)
{
    (void)kv;
    for (int i = 0; i < NM; i++)
        if (M[i].present && kl == 24 && !memcmp(M[i].key, key, 24)) {
            memcpy(val, M[i].val, EFS_META_DEGRADED_VAL); *vl = EFS_META_DEGRADED_VAL; return EFS_OK; }
    return EFS_ERR_NOT_FOUND;
}
static int examined[MAXM];
static int idx_of(const uint8_t *key) { return (int)((uint32_t)key[20] << 24 | key[21] << 16 | key[22] << 8 | key[23]); }
static int efs_meta_unpack_degraded(const uint8_t *key, uint32_t kl, const uint8_t *val, uint32_t vl, struct efs_meta_degraded *d)
{
    if (kl != 24 || vl != EFS_META_DEGRADED_VAL) return EFS_ERR_PROTO;
    examined[idx_of(key)]++;
    memset(d, 0, sizeof(*d)); d->chunk_index = (uint32_t)idx_of(key); d->ino = 7; d->missing_mask = 1;
    for (int i = 0; i < 3; i++) d->nodes[i] = val[i];
    return EFS_OK;
}
static int live_zero_key = -1;
static int efs_meta_degraded_live(struct efs_kv *kv, const struct efs_meta_degraded *d) { (void)kv; return (int)d->chunk_index == live_zero_key ? 0 : 1; }
static int efs_rebuild_fragment(const uint8_t *a, const uint8_t *b, uint8_t *out, size_t len) { (void)a; (void)b; memset(out, 0, len); return EFS_OK; }
static void efs_sum(const void *d, size_t l, uint8_t out[EFS_SUM_SIZE]) { (void)d; (void)l; memset(out, 0, EFS_SUM_SIZE); }
/* peer calls: counters and one-shot failures per key */
static int get_calls[MAXM], put_calls[MAXM], clear_calls[MAXM], first_fetch = -1, probes, kv_gets_total;
static int get_fail_key = -1, get_fail_rc = 0, get_fail_left = 0;
static int put_fail_key = -1, put_fail_left = 0, clear_fail_key = -1, clear_fail_left = 0, failures_seen = 0;
static int dg_get_fragment(struct efs_raft_host *h, struct efs_export *ex, const struct efs_node *nodes, uint32_t count,
    const struct efs_meta_degraded *d, uint32_t fi, uint8_t *out, uint32_t *len)
{
    (void)h; (void)ex; (void)nodes; (void)count; (void)fi;
    int k = (int)d->chunk_index;
    if (first_fetch < 0) first_fetch = k;
    get_calls[k]++;
    if (k == get_fail_key && get_fail_left) { if (get_fail_left > 0) get_fail_left--; failures_seen++; return get_fail_rc; }
    memset(out, 0, 16); *len = 16; return EFS_OK;
}
static int dg_put_fragment(struct efs_raft_host *h, struct efs_export *ex, const struct efs_node *nodes, uint32_t count,
    const struct efs_meta_degraded *d, uint32_t fi, const uint8_t *data, uint32_t len)
{
    (void)h; (void)ex; (void)nodes; (void)count; (void)fi; (void)data; (void)len;
    int k = (int)d->chunk_index; put_calls[k]++;
    if (k == put_fail_key && put_fail_left) { put_fail_left--; failures_seen++; return EFS_ERR_NET; }
    return EFS_OK;
}
static int dg_commit_probe(const struct efs_node *n) { (void)n; probes++; return EFS_OK; }
static int dg_propose_clear(struct efs_raft_host *h, uint8_t group, const struct efs_meta_degraded *d, int rebuilt)
{
    (void)h; (void)group; (void)rebuilt;
    int k = (int)d->chunk_index; clear_calls[k]++;
    if (k == clear_fail_key && clear_fail_left) { clear_fail_left--; failures_seen++; return EFS_ERR_IO; }
    M[k].present = 0; return EFS_OK;
}
""" + region + idle + r"""
static struct efsd_server SV; static struct efs_raft_host H;
static void setup(int n)
{
    memset(&SV, 0, sizeof(SV)); memset(M, 0, sizeof(M)); NM = n;
    memset(get_calls, 0, sizeof(get_calls)); memset(put_calls, 0, sizeof(put_calls)); memset(clear_calls, 0, sizeof(clear_calls));
    memset(examined, 0, sizeof(examined)); memset(g_dg_cur, 0, sizeof(g_dg_cur)); memset(g_dg_cur_len, 0, sizeof(g_dg_cur_len));
    memset(g_dg_node_backoff_us, 0, sizeof(g_dg_node_backoff_us)); memset(g_dg_node_defer, 0, sizeof(g_dg_node_defer));
    g_dg_pass = 0; first_fetch = -1; probes = 0; failures_seen = 0; live_zero_key = -1;
    get_fail_key = put_fail_key = clear_fail_key = -1; get_fail_left = put_fail_left = clear_fail_left = 0;
    pthread_mutex_init(&SV.lock, NULL);
    SV.node_count = 6; SV.id = 1;
    for (int i = 0; i < 6; i++) { SV.nodes[i].id = (efs_node_id_t)(i + 1); SV.nodes[i].down_until_ms = 0; }
    H.s = &SV; H.gc_running = H.running = 1; H.kv = (struct efs_kv *)&EXP;
    for (int i = 0; i < n; i++) { M[i].key[20] = (uint8_t)(i >> 24); M[i].key[21] = (uint8_t)(i >> 16); M[i].key[22] = (uint8_t)(i >> 8); M[i].key[23] = (uint8_t)i; M[i].present = 1; }
}
static void place(int i, int t, int a, int b) { M[i].val[0] = (uint8_t)t; M[i].val[1] = (uint8_t)a; M[i].val[2] = (uint8_t)b; }
static void node_down(int id, int down) { SV.nodes[id - 1].down_until_ms = down ? 1 : 0; }
static int pass(void) { first_fetch = -1; return (int)host_rebuild_pass(&H, 0, 1); }
static int cursor(void) { return g_dg_cur_len[0] ? idx_of(g_dg_cur[0]) : -1; }
static int pending(void) { int n = 0; for (int i = 0; i < NM; i++) n += M[i].present; return n; }
static void fix600(void) { setup(600); for (int i = 0; i < 600; i++) place(i, 2, 1, 4); place(100, 3, 5, 6); }
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)

static int case1(void) /* a return with the cursor mid-range: the first pass starts at the head */
{
    setup(3000); for (int i = 0; i < 3000; i++) place(i, 3, 1, 2);
    node_down(3, 1); pass();
    CHECK(cursor() == 1023 && pending() == 3000 && first_fetch == -1);
    node_down(3, 0); pass();
    printf("first key asked for after the return: %d\n", first_fetch);
    CHECK(first_fetch == 0);
    return 0;
}
static int case2(void) /* a failed PUT is retried within one pass */
{
    fix600(); put_fail_key = 100; put_fail_left = 1;
    pass();
    CHECK(failures_seen == 1 && M[100].present && cursor() > 100 && cursor() < 600);
    g_now += 20000000ull; pass();
    if (M[100].present) { int n = 2; while (M[100].present && n < 30) { g_now += 20000000ull; pass(); n++; } printf("FAIL key 100 still pending after pass 2; cleared after %d passes\n", n); return 1; }
    return 0;
}
static int case3(void) /* control, fix side: a capped pass with progress reports capped and the idle it asks for is 20 ms.
 * Not a red: devel's seam is a constant 0; the loop-level decision is not observed here (its red is open). */
{
    setup(3000); for (int i = 0; i < 3000; i++) place(i, 2, 1, 4);
    uint64_t before = SV.rebuilt_fragments + SV.rebuild_retired;
    int capped = pass();
    uint64_t after = SV.rebuilt_fragments + SV.rebuild_retired;
    printf("rebuilt %llu capped %d\n", (unsigned long long)(after - before), capped);
    CHECK(after - before == 256);
    CHECK(capped == 1);
    CHECK(host_gc_backlog_idle(GC_BACKLOG_IDLE_MS, capped, before, after) == 20);
    return 0;
}
static int case4(void) /* a failed clear after the PUT is retried within one pass, no wrap */
{
    fix600(); clear_fail_key = 100; clear_fail_left = 1;
    pass();
    CHECK(failures_seen == 1 && M[100].present && cursor() > 100 && cursor() < 600);
    g_now += 20000000ull; pass();
    CHECK(!M[100].present);
    return 0;
}
static int case4b(void) /* the retire branch */
{
    fix600(); live_zero_key = 100; clear_fail_key = 100; clear_fail_left = 1;
    pass();
    CHECK(failures_seen == 1 && M[100].present && cursor() > 100 && cursor() < 600);
    g_now += 20000000ull; pass();
    CHECK(!M[100].present);
    return 0;
}
static int case5(void) /* no marks: no work */
{
    setup(0); int c = pass();
    CHECK(c == 0 && probes == 0 && first_fetch == -1);
    return 0;
}
static int case6(void) /* two source slots hold one mark: one attempt; a cleared mark is dropped */
{
    fix600(); get_fail_key = 100; get_fail_rc = EFS_ERR_NET; get_fail_left = 1;
    pass();
    CHECK(failures_seen == 1 && M[100].present && get_calls[100] == 1);
    g_now += 20000000ull; pass();
    CHECK(!M[100].present && get_calls[100] == 3);
    fix600(); get_fail_key = 100; get_fail_rc = EFS_ERR_NET; get_fail_left = 1;
    pass(); M[100].present = 0; g_now += 20000000ull; pass();
    CHECK(get_calls[100] == 1 && put_calls[100] == 0);
    return 0;
}
static int case7(void) /* checksum and protocol failures wait for the rotation */
{
    int rcs[2] = { EFS_ERR_CHECKSUM, EFS_ERR_PROTO };
    for (int r = 0; r < 2; r++) {
        fix600(); get_fail_key = 100; get_fail_rc = rcs[r]; get_fail_left = -1;
        pass();
        CHECK(failures_seen == 1 && M[100].present && cursor() > 100 && cursor() < 600 && get_calls[100] == 1);
        g_now += 20000000ull; pass();
        CHECK(get_calls[100] == 1);
        int n = 2; while (get_calls[100] == 1 && n < 20) { g_now += 20000000ull; pass(); n++; }
        CHECK(get_calls[100] >= 2);
    }
    return 0;
}
static int case8(void) /* a member that comes and goes: every mark is reached; one rewind per rotation */
{
    setup(3000);
    for (int i = 0; i < 3000; i++) { if (i < 1500) place(i, 5, 1, 2); else place(i, 3, 1, 2); }
    node_down(5, 1); node_down(3, 1);
    pass(); pass();               /* the cursor goes past the node 3 marks while it is down */
    CHECK(cursor() >= 1500);
    memset(examined, 0, sizeof(examined));
    for (int p = 0; p < 7; p++) { node_down(3, p % 2); g_now += 20000000ull; pass(); }
    int missed = 0; for (int i = 0; i < 3000; i++) missed += examined[i] == 0;
    printf("keys not examined in 7 passes of a flapping member: %d\n", missed);
    CHECK(missed == 0);
    /* the member stays: every mark waiting on it is repaired (a flapper in step with the passes is only reached while down) */
    node_down(3, 0);
    for (int p = 0; p < 12 && pending() > 1500; p++) { g_now += 20000000ull; pass(); }
    CHECK(pending() == 1500);
    return 0;
}
static int case8b(void) /* a return during a rotation after a rewind is served after the wrap */
{
    setup(2000);
    for (int i = 0; i < 2000; i++) { if (i < 1500) place(i, 5, 1, 2); else place(i, 3, 1, 2); }
    node_down(5, 1); node_down(3, 1);
    pass(); pass();
    int passes = 0;
    node_down(3, 0); pass(); passes++;     /* return: rewind */
    node_down(3, 1); g_now += 20000000ull; pass(); passes++;
    node_down(3, 0); g_now += 20000000ull; pass(); passes++;
    while (pending() > 1500 && passes < 12) { g_now += 20000000ull; pass(); passes++; }
    printf("node 3 marks pending: %d after %d passes\n", pending() - 1500, passes);
    CHECK(pending() == 1500 && passes <= 8);
    return 0;
}
int main(int argc, char **argv)
{
    int c = argc > 1 ? atoi(argv[1]) : 0;
    switch (c) {
    case 1: return case1(); case 2: return case2(); case 3: return case3(); case 4: return case4(); case 5: return case5();
    case 6: return case6(); case 7: return case7(); case 8: return case8(); case 9: return case4b(); case 10: return case8b();
    }
    return 2;
}
"""
names = {1: 'red 1 return, cursor mid-range', 2: 'red 2 failed PUT retried within one pass', 3: 'control 3 capped pass reports capped; idle 20 ms (fix side)',
         4: 'red 4 failed clear (post-PUT) retried',
         9: 'red 4b failed clear (retire branch) retried', 5: 'control 5 no marks, no work',
         6: 'control 6 source slots dedupe, cleared mark dropped', 7: 'control 7 checksum/proto wait the rotation',
         8: 'control 8 flapping member: all marks reached', 10: 'control 8b return during a rotation after a rewind'}
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / 'k378.c'
    p.write_text(code)
    exe = Path(d) / 'k378'
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                   '-Wno-unused-variable', '-pthread', '-I' + str(Path(csrc.root) / 'include'), str(p), '-o', str(exe)], check=True)
    bad = []
    for c in (1, 2, 4, 9, 3, 5, 6, 7, 8, 10):
        r = subprocess.run([str(exe), str(c)], capture_output=True, text=True)
        out = (r.stdout + r.stderr).strip().replace('\n', ' | ')
        print(('ok   ' if r.returncode == 0 else 'FAIL ') + names[c] + ('  [' + out + ']' if out else ''))
        if r.returncode:
            bad.append(c)
    if bad:
        print('FAILED:', bad)
        sys.exit(1)
    print('test_k378_rebuild_return ok')

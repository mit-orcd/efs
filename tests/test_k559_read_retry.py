#!/usr/bin/env python3
"""K559: a read() of stored bytes fails only after 30 s without progress (D64).

Builds the production pull-level read (efs_client_fetch_published_chunk_obs and the decode it calls) against three
fake members and a virtual clock, with no network, disk or libefs. Cases:
 a  two members silent for 12 s, then back: the bytes, not an error
 b  two members answer NOT_FOUND and the row is unchanged: fails as fast as today
 c  the row moves to other members while the read waits: the bytes, well before 30 s
 f  two members silent for ever: NET (not DECODE), at about 30 s
 e  the caller is killed during the wait: the read returns
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
read = (root / 'src/client/read.c').read_text()


def function(name):
    match = re.search(r'^(?:static )?[A-Za-z_][^\n;]*\b' + name + r'\([^;]*?\)\n\{', read, re.M)
    assert match, name
    return match.start(), read[match.start():read.index('\n}\n', match.end()) + 3]


def block(start, end):
    a = read.index(start)
    return a, read[a:read.index(end, a) + len(end)]


names = ('frag_ptrs', 'read_retry_pause', 'efs_client_decode_placed_chunk_attempts', 'fetch_mapping',
         'fetch_published_once', 'efs_client_fetch_published_chunk_obs')
parts = [function(n) for n in names]
parts.append(block('struct frag_get_job {', '\n};\n'))
parts.append(block('struct packed_fetch_ctx {', '};\n'))
# K559's wait, shared by both levels.
wait_parts = [block('struct read_miss {', 't_miss;\n'), block('struct read_wait {', '};\n'), function('read_wait_done'),
              function('read_wait_ended'), function('read_unreached')]
parts += wait_parts
waiting = '\n'.join(t for _, t in sorted(wait_parts))
production = '\n'.join(text for _, text in sorted(parts))

source = r'''
#define _GNU_SOURCE
#include "efs/protocol.h"
#include "efs/metadata.h"
#include "efs/erasure.h"
#include "efs/checksum.h"
#include "efs/placement.h"
#include "efs/packed_reader.h"
#include "read_peer_order.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define CS 65536u
#define FL (CS / 2)
static uint64_t vnow = 1000;          /* virtual ms */
static uint64_t deadline_ms;          /* the FUSE request end of this read() */
static uint64_t kill_at = ~0ull;
static int virtual_clock(clockid_t id, struct timespec *ts) {
    (void)id; ts->tv_sec = (time_t)(vnow / 1000); ts->tv_nsec = (long)(vnow % 1000) * 1000000; return 0;
}
static int virtual_sleep(useconds_t us) { vnow += us / 1000 ? us / 1000 : 1; return 0; }
#define clock_gettime virtual_clock
#define usleep virtual_sleep

enum { M_OK, M_NOTFOUND, M_NET };
static int (*member)(efs_node_id_t node);   /* scripted answer of member 1..6 at vnow */
static int silent_cost_ms = 1000, ngets;

static struct efs_chunk_entry server_row, local_row;
static uint64_t row_moves_at = ~0ull;
static struct efs_chunk_entry moved_row;
static int pulls;

static struct { pthread_mutex_t idx_mu; struct efs_export export; efs_node_id_t local_node_id; } g_client = {.idx_mu = PTHREAD_MUTEX_INITIALIZER};
static __thread int t_reader_fetch;
static struct efs_read_peer_order read_peer_order;
struct packed_fetch_ctx;
static int packed_short(efs_ino_t ino, const struct efs_chunk_entry *ce, const struct packed_fetch_ctx *pc, int prc);

static pthread_once_t read_frag_prof_once = PTHREAD_ONCE_INIT;
static int read_frag_prof;
static void read_frag_prof_init(void) {}

int efs_export_get_chunk(struct efs_export *x, efs_ino_t ino, uint32_t ci, struct efs_chunk_entry *ce) {
    (void)x; (void)ino; (void)ci; if (ce) *ce = local_row; return 0;
}
int efs_client_pull_chunks_range_absent(efs_ino_t ino, uint32_t from, uint32_t to, uint8_t *absent) {
    (void)ino; (void)from; (void)to; pulls++; *absent = 0;
    if (vnow >= row_moves_at) server_row = moved_row;
    local_row = server_row; return 0;
}
static int efs_client_row_refresh(efs_ino_t ino, uint32_t ci, struct efs_chunk_entry *ce) { (void)ino; (void)ci; (void)ce; return 0; }
static int put_win_open_in(efs_ino_t ino, uint32_t a, uint32_t b) { (void)ino; (void)a; (void)b; return 0; }
int efs_client_rpc_past_deadline(void) { return deadline_ms && vnow >= deadline_ms; }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline_ms; }
void efs_client_rpc_set_deadline_ms(uint64_t ms) { deadline_ms = ms; }
uint64_t efs_request_end_ms(void) { return deadline_ms; }
void efs_request_end_renew(void) { if (deadline_ms) deadline_ms = vnow + 30000; }
int efs_wait_cancelled(void) { return vnow >= kill_at; }
int efs_client_session_fenced(void) { return 0; }
uint64_t efs_wait_now_ms(void) { return vnow; }
static __thread int (*efs_client_read_killed)(void);
static __thread int t_pool_job;
int efs_net_remaining_ms(int ms) {
    if (!deadline_ms) return ms;
    if (vnow >= deadline_ms) return 0;
    return deadline_ms - vnow < (uint64_t)ms ? (int)(deadline_ms - vnow) : ms;
}
static uint64_t read_peer_now_ms(void) { return vnow; }
static int read_reprobe_down(const efs_node_id_t nodes[EFS_NUM_FRAGMENTS]) { (void)nodes; return 0; }
int efs_client_node_is_down(efs_node_id_t node) { (void)node; return 0; }
int efs_client_node_reprobe(efs_node_id_t node) { (void)node; return 0; }
int efs_client_nodes_wait_answer(const efs_node_id_t *n, int c, const int *x) { (void)n; (void)c; (void)x; return 0; }
static uint32_t data_chunk_size(void) { return CS; }
static uint32_t data_frag_size(void) { return FL; }
static uint8_t scratch_buf[3 * FL];
static uint8_t *decode_frag_scratch(uint32_t need) { (void)need; return scratch_buf; }
static void *demand_read_alloc(uint32_t len) { (void)len; return NULL; }
static int packed_fetch(void *c, efs_node_id_t n, uint64_t i, uint64_t g, uint32_t f, uint32_t geo, uint8_t *o, uint32_t cap,
                        const uint8_t *s, const uint8_t **fp, uint8_t **own) {
    (void)c; (void)n; (void)i; (void)g; (void)f; (void)geo; (void)o; (void)cap; (void)s; (void)fp; (void)own; return EFS_ERR_NET;
}
size_t efs_packed_read_scratch_size(const struct efs_pack_ref *ref) { (void)ref; return 0; }
int efs_packed_read_base_scratch(const struct efs_pack_ref *r, const efs_node_id_t n[EFS_NUM_FRAGMENTS], const uint8_t u[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE], efs_packed_fetch_fn f, void *c, uint8_t *o, uint32_t ls, void *sc, size_t cap) { (void)r; (void)n; (void)u; (void)f; (void)c; (void)o; (void)ls; (void)sc; (void)cap; return EFS_ERR_NET; }
static inline void efs_client_frag_ptrs(uint8_t *b, uint32_t l, uint8_t *f[EFS_NUM_FRAGMENTS]) { for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) f[i] = b + (size_t)i * l; }
static int fetch_mapping(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len, const struct efs_chunk_entry *ce, int published);
static int fetch_published_once(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len, struct efs_chunk_entry *obs, int *have_obs);
void efs_buf_free(void *p, uint32_t len) { (void)p; (void)len; }
int efs_decode_chunk(uint8_t *const f[EFS_NUM_FRAGMENTS], size_t cs, int a, int b, int m, uint8_t *out, size_t cap) {
    (void)f; (void)cs; (void)a; (void)b; (void)m; memset(out, 0x5a, cap); return 0;
}
int efs_bytes_are_zero(const void *d, size_t n) { const uint8_t *p = d; while (n--) if (*p++) return 0; return 1; }
void efs_hash_zero_fragment_len(size_t len, uint8_t sum[EFS_SUM_SIZE]) { (void)len; memset(sum, 0xee, EFS_SUM_SIZE); }
void efs_hash_zero_fragment(uint8_t sum[EFS_SUM_SIZE]) { memset(sum, 0xee, EFS_SUM_SIZE); }
static int overlay_chunk_deltas_ce(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len, const struct efs_chunk_entry *ce) {
    (void)ino; (void)ci; (void)buf; (void)len; (void)ce; return 0;
}

int efs_fragment_nodes_valid(const efs_node_id_t n[EFS_NUM_FRAGMENTS]) { return n[0] && n[1] && n[2]; }
struct frag_get_job;
static void get_two_parallel(struct frag_get_job *jobs);
static void *frag_get_thread(void *arg);
''' + production + r'''
static int packed_short(efs_ino_t ino, const struct efs_chunk_entry *ce, const struct packed_fetch_ctx *pc, int prc) { (void)ino; (void)ce; (void)pc; return prc; }
static void one_get(struct frag_get_job *j) {
    ngets++;
    int m = member(j->node);
    if (m == M_NET) { vnow += silent_cost_ms; j->rc = EFS_ERR_NET; }
    else if (m == M_NOTFOUND) j->rc = EFS_ERR_NOT_FOUND;
    else { j->rc = EFS_OK; j->len = j->frag_len; }
}
static void get_two_parallel(struct frag_get_job *jobs) {
    int before = 0;
    for (int i = 0; i < 2; i++) before += member(jobs[i].node) == M_NET;
    uint64_t start = vnow;
    for (int i = 0; i < 2; i++) one_get(&jobs[i]);
    if (before == 2) vnow = start + silent_cost_ms; /* parallel: two silent members cost one wait */
}
static void *frag_get_thread(void *arg) { one_get(arg); return NULL; }

static void row(struct efs_chunk_entry *r, uint64_t gen, efs_node_id_t first) {
    memset(r, 0, sizeof(*r));
    r->generation = gen;
    for (int i = 0; i < 3; i++) { r->fragment_nodes[i] = first + (efs_node_id_t)i; memset(r->checksums[i], (int)(gen + i), EFS_SUM_SIZE); }
}
/* Members 1..3 hold generation 7, 4..6 generation 8. */
static int silent_12s(efs_node_id_t n) { return (n <= 2 && vnow < 13000) ? M_NET : M_OK; }
static int two_gone(efs_node_id_t n) { return n <= 2 ? M_NOTFOUND : M_OK; }
static int old_silent(efs_node_id_t n) { return n <= 2 ? M_NET : M_OK; }
static int two_silent(efs_node_id_t n) { return n <= 2 ? M_NET : M_OK; }
/* All three silent, then one back at 21 s: a fragment more, and the chunk still cannot be made. */
static int one_returns(efs_node_id_t n) { return n == 3 && vnow >= 21000 ? M_OK : M_NET; }
static uint64_t budget = 30000; /* the deadline the caller already runs under; 0: none */

static int failures;
static void check(const char *name, int ok, int rc, uint64_t took) {
    printf("%s: rc=%d after %llu ms, pulls=%d gets=%d: %s\n", name, rc, (unsigned long long)took, pulls, ngets, ok ? "PASS" : "FAIL");
    failures += !ok;
}
static int run(int (*m)(efs_node_id_t), uint64_t moves_at, uint64_t kill, uint64_t *took) {
    static uint8_t buf[CS];
    vnow = 1000; deadline_ms = budget ? vnow + budget : 0; kill_at = kill; row_moves_at = moves_at;
    member = m; pulls = ngets = 0;
    row(&server_row, 7, 1); row(&moved_row, 8, 4); local_row = server_row;
    memset(buf, 0, sizeof(buf));
    uint64_t start = vnow;
    int rc = efs_client_fetch_published_chunk_obs(9, 0, buf, CS, NULL, NULL);
    *took = vnow - start;
    if (rc == EFS_OK) assert(buf[0] == 0x5a);
    return rc;
}

int main(void) {
    uint64_t took;
    int rc;
    rc = run(silent_12s, ~0ull, ~0ull, &took);
    check("a two silent for 12 s", rc == EFS_OK && took < 30000, rc, took);
    rc = run(two_gone, ~0ull, ~0ull, &took);
    check("b two gone, row unchanged", rc == EFS_ERR_DECODE && took < 3000 && pulls == 1 && ngets == 6, rc, took);
    rc = run(old_silent, 9000, ~0ull, &took);
    check("c row moved during the wait", rc == EFS_OK && took < 15000, rc, took);
    rc = run(two_silent, ~0ull, ~0ull, &took);
    check("f two silent for ever", rc == EFS_ERR_NET && took >= 29000 && took <= 36000, rc, took);
    rc = run(two_silent, ~0ull, 12000, &took);
    check("e killed during the wait", rc != EFS_OK && took >= 10500 && took < 18000, rc, took);
    /* A write()'s or flush()'s merge base: its wait ends inside the time it already has, progress or not. */
    budget = 0;
    rc = run(one_returns, ~0ull, ~0ull, &took);
    check("g merge base, no deadline, a fragment more at 20 s", rc == EFS_ERR_NET && took >= 29000 && took <= 38000, rc, took);
    budget = 10000;
    rc = run(two_silent, ~0ull, ~0ull, &took);
    check("h merge base with 10 s left", rc == EFS_ERR_NET && took >= 9000 && took <= 19000, rc, took);
    return failures ? 1 : 0;
}
'''

# The read() level: efs_client_read and efs_client_read_open over a scripted round.
def cut(text, head):
    a = text.index(head)
    return text[a:text.index('\n}\n', a) + 3]


killed = (cut((root / 'src/client/efs_fuse/write.c').read_text(), 'int fuse_req_killed(fuse_req_t req)')
          + cut((root / 'src/client/efs_fuse/ll_run.c').read_text(), 'static int ll_read_killed(void)'))
loops = '\n'.join(t for _, t in sorted([function('efs_client_read'), function('efs_client_read_open'),
                                        block('#define READ_SNAPSHOT_ROUNDS', '\n')]))
loop_source = r'''
#define _GNU_SOURCE
#include "efs/protocol.h"
#include "efs/metadata.h"
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static uint64_t vnow = 1000, deadline_ms, kill_at, back_at;
static int fail_rc, rounds;
static int virtual_sleep(useconds_t us) { vnow += us / 1000 ? us / 1000 : 1; return 0; }
#define usleep virtual_sleep
#define EFS_METRIC_SCOPE(x)
#define READ_TIMED(i) struct { int rounds; } timing = {0}
#define READ_CHANGED 2
static efs_ino_t efs_client_strict_ino;
static __thread uint64_t t_lost_since;
static __thread int efs_client_read_right;
static __thread uint64_t efs_client_read_began;
static uint64_t efs_wait_now_ms(void) { return vnow; }
static int efs_wait_cancelled(void) { return vnow >= kill_at; }
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline_ms; }
static int efs_client_rpc_past_deadline(void) { return deadline_ms && vnow >= deadline_ms; }
static int efs_client_session_fenced(void) { return 0; }
static uint64_t signal_time, sigkill_time, progress_at;
typedef int fuse_req_t;
static struct fuse_ctx { int pid; } ctx;
static __thread fuse_req_t t_req = 1;
static int fuse_req_interrupted(fuse_req_t r) { (void)r; return vnow >= signal_time; }
static const struct fuse_ctx *fuse_req_ctx(fuse_req_t r) { (void)r; return &ctx; }
static int sigkill_pending(int pid) { (void)pid; return vnow >= sigkill_time; }
''' + killed + r'''
static int (*efs_client_read_killed)(void) = ll_read_killed;
static void efs_client_rpc_set_deadline_ms(uint64_t ms) { deadline_ms = ms; }
static void efs_request_end_renew(void) {}
static uint32_t data_chunk_size(void) { return 65536; }
static int efs_write_extent_valid(uint64_t o, size_t s, uint32_t c) { (void)o; (void)s; (void)c; return EFS_OK; }
static int efs_client_size_catch_up(efs_ino_t i, uint64_t e, int *g) { (void)i; (void)e; *g = 0; return EFS_OK; }
static int read_open_view(efs_ino_t i, uint64_t o, size_t s, struct efs_inode *row, int *leased) {
    (void)i; (void)o; (void)s; memset(row, 0, sizeof(*row)); *leased = 0; return EFS_OK;
}
static void efs_client_map_opened(efs_ino_t i) { (void)i; }
''' + waiting + r'''
/* One round: fail_rc until back_at (leaving a partial count behind), then every byte. */
static int round_answer(size_t size, char *buf, size_t *out_len) {
    rounds++; vnow += 1000; t_miss.good = vnow >= progress_at;
    if (vnow < back_at) { *out_len = size / 2; return fail_rc; }
    memset(buf, 'x', size); *out_len = size; return EFS_OK;
}
static int client_read_run(efs_ino_t i, uint64_t o, size_t s, char *buf, size_t *n, int *moved, const struct efs_inode *v) {
    (void)i; (void)o; (void)moved; (void)v; return round_answer(s, buf, n);
}
static int shared_read_round(efs_ino_t i, uint64_t o, size_t s, char *buf, size_t *n, int *moved) {
    (void)i; (void)o; (void)moved; return round_answer(s, buf, n);
}
''' + loops + r'''
static int failures;
static void one(const char *name, int shared, int rc_fail, uint64_t back, uint64_t kill, uint64_t lo, uint64_t hi, int want_ok,
                uint64_t signal_at, uint64_t good_at) {
    static char buf[4096];
    size_t n = 0;
    vnow = 1000; deadline_ms = vnow + 30000; back_at = back; kill_at = kill; fail_rc = rc_fail; rounds = 0; signal_time = signal_at; progress_at = good_at;
    sigkill_time = strstr(name, "SIGKILL") ? signal_at : ~0ull;
    efs_client_strict_ino = shared ? 9 : 0;
    int rc = efs_client_read_open(9, 0, sizeof(buf), buf, &n);
    uint64_t took = vnow - 1000;
    int ok = (want_ok ? rc == EFS_OK && n == sizeof(buf) : rc != EFS_OK) && took >= lo && took <= hi;
    printf("%s%s: rc=%d n=%zu after %llu ms, rounds=%d: %s\n", name, shared ? " (shared)" : "", rc, n,
           (unsigned long long)took, rounds, ok ? "PASS" : "FAIL");
    failures += !ok;
}
int main(void) {
    for (int shared = 0; shared <= 1; shared++) {
        one("read: not reached for 12 s", shared, EFS_ERR_NET, 13000, ~0ull, 12000, 16000, 1, ~0ull, ~0ull);
        one("read: never reached", shared, EFS_ERR_NET, ~0ull, ~0ull, 29000, 32000, 0, ~0ull, ~0ull);
        one("read: decode error ends at once", shared, EFS_ERR_DECODE, ~0ull, ~0ull, 0, 2000, 0, ~0ull, ~0ull);
        one("read: fenced ends at once", shared, EFS_ERR_FENCED, ~0ull, ~0ull, 0, 2000, 0, ~0ull, ~0ull);
        one("read: killed while waiting", shared, EFS_ERR_NET, ~0ull, 5000, 4000, 7000, 0, ~0ull, ~0ull);
        one("read: a handled signal, the holder back at 12 s", shared, EFS_ERR_NET, 13000, ~0ull, 12000, 16000, 1, 5000, ~0ull);
        one("read: SIGKILL while waiting", shared, EFS_ERR_NET, ~0ull, ~0ull, 4000, 7000, 0, 5000, ~0ull);
        one("read: one more good fragment at 20 s, back at 45 s", shared, EFS_ERR_NET, 46000, ~0ull, 44000, 49000, 1, ~0ull, 21000);
        one("read: progress renews once, ends about 50 s", shared, EFS_ERR_NET, ~0ull, ~0ull, 49000, 53000, 0, ~0ull, 21000);
    }
    return failures ? 1 : 0;
}
'''

# A two-chunk read() through the real client_read_run and get_job_run (test_k401_prefetch.py's model), each chunk job on
# its own thread: what the job saw of an unreached chunk reaches the caller's thread, which waits and reads again.
k401 = (root / 'tests/test_k401_prefetch.py').read_text()
g = {'__file__': str(root / 'tests/test_k401_prefetch.py'), '__name__': 'k401'}
exec(k401[:k401.index("with tempfile.TemporaryDirectory(prefix='efs-k401-')")], g)


def swap(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


real = (block('struct read_miss {', 't_miss;\n')[1] + 'static __thread int t_pool_job;\n'
        '#include <unistd.h>\n__thread int (*efs_client_read_killed)(void);\n'
        'uint64_t efs_wait_now_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);'
        'return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}\n'
        'int efs_client_session_fenced(void){return 0;}\n' + waiting.replace(block('struct read_miss {', 't_miss;\n')[1], ''))
handoff = swap(g['code'], g['K559'], real)
handoff = swap(handoff, 'static void chunk_get_worker(struct chunk_get_job*j){take(j->ci);j->rc=EFS_OK;}', """
static uint64_t back_at;static int passes;
static void chunk_get_worker(struct chunk_get_job*j){
 if(j->ci==1&&efs_wait_now_ms()<back_at){passes++;t_miss.node[0]=7;t_miss.good=1;j->rc=EFS_ERR_NET;return;}
 memset(j->chunk,'A'+(int)j->ci,CS);j->rc=EFS_OK;}""")
handoff = swap(handoff, 'demand+=take(j[i].ci);memset(j[i].chunk,0,CS);j[i].rc=EFS_OK;}}',
               'pthread_t t;assert(!pthread_create(&t,NULL,get_job_run,&j[i])&&!pthread_join(t,NULL));}}')
handoff = handoff[:handoff.index('int main(void){')] + r"""int main(void){
 size_t got=0;file_size=2*CS;back_at=efs_wait_now_ms()+1200;
 int rc=efs_client_read_open(100,0,2*CS,buf,&got);
 int ok=!rc&&got==2*CS&&buf[0]=='A'&&buf[CS]=='B'&&buf[2*CS-1]=='B'&&passes>1&&t_miss.node[0]==7&&t_miss.good==1;
 printf("two chunks, the second not reached for 1.2 s: rc=%d got=%zu passes=%d miss node=%u good=%d: %s\n",
        rc,got,passes,(unsigned)t_miss.node[0],t_miss.good,ok?"PASS":"FAIL");
 return !ok;
}
"""

# A demand read that joins a read-ahead under way: the production mark, wait and cancel of the read cache.
join_source = r"""
#define _GNU_SOURCE
#include "efs/protocol.h"
#include "efs/metadata.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
uint64_t efs_client_rpc_deadline_ms(void){return 0;}
static int efs_client_rpc_past_deadline(void){return 0;}
static int efs_net_remaining_ms(int ms){return ms;}
static void efs_buf_pressure_progress(void){}
static uint64_t rdcache_map_gen(efs_ino_t i,uint32_t c){(void)i;(void)c;return 7;}
static uint64_t key_of(const struct efs_chunk_entry*c){(void)c;return 7;}
#define efs_chunk_read_key key_of
""" + '\n'.join([block('#define RDCACHE_SLOTS', '} g_rdcache;\n')[1], block('static pthread_mutex_t g_rdcache_init_mu', ';\n')[1],
                function('rdcache_ensure')[1], function('rdcache_slot')[1], function('rdcache_mu')[1]]) + r"""
struct get_batch;
""" + block('struct read_miss {', 't_miss;\n')[1] + block('struct chunk_get_job {', '\n};\n')[1] + function('get_wait_budget')[1] + r"""
static int rdcache_acquire(efs_ino_t,uint32_t,uint8_t*,uint32_t,uint64_t*);
static void rdcache_cancel(efs_ino_t,uint32_t);
static volatile int fetching;
static int fetch_mapping(efs_ino_t i,uint32_t c,uint8_t*b,uint32_t n,const struct efs_chunk_entry*m,int p)
{(void)i;(void)c;(void)b;(void)n;(void)m;(void)p;fetching=1;usleep(200000);return EFS_ERR_NET;}
static int rdcache_put_inner(efs_ino_t i,uint32_t c,uint8_t*b,uint32_t n,int o,uint64_t k,int p)
{(void)i;(void)c;(void)b;(void)n;(void)o;(void)k;(void)p;return 0;}
""" + '\n'.join([function('rdcache_exact')[1], function('rdcache_claim')[1], function('get_exact')[1],
                function('rdcache_acquire')[1], function('rdcache_cancel')[1]]) + r"""
static struct efs_chunk_entry map;
static void*ahead(void*p){static uint8_t b[16];struct chunk_get_job j={.ino=9,.ci=1,.owned=1,.map=&map,.chunk=b};
 *(int*)p=get_exact(&j,16);return NULL;}
int main(void){
 int bad=0;rdcache_ensure();
 for(int by_map=0;by_map<2;by_map++){
  int ahead_rc=0;pthread_t t;uint8_t dst[16];uint64_t published=0;fetching=0;
  assert(!pthread_create(&t,NULL,ahead,&ahead_rc));while(!fetching)usleep(1000);
  int rc=by_map?rdcache_exact(9,1,7,dst,16):rdcache_acquire(9,1,dst,16,&published);
  pthread_join(t,NULL);
  int ok=ahead_rc==EFS_ERR_NET&&rc==(by_map?0:1); /* 0 / 1: the demand read fetches by itself, no error taken over */
  printf("a demand read joins a failing read-ahead (%s): read-ahead rc=%d, demand gets %d: %s\n",
         by_map?"mapping job":"chunk job",ahead_rc,rc,ok?"PASS":"FAIL");
  bad+=!ok;
  if(!by_map)rdcache_cancel(9,1);
 }
 return bad!=0;
}
"""

with tempfile.TemporaryDirectory(prefix='efs-k559-', dir=os.environ.get('TMPDIR')) as directory:
    failed = []
    for name, text in (('fetch', source), ('loop', loop_source), ('join', join_source), ('handoff', handoff)):
        path = Path(directory) / (name + '.c')
        path.write_text(text)
        binary = path.with_suffix('')
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-function', '-Wno-unused-variable', '-pthread', '-I' + str(root / 'include'),
                        '-I' + str(root / 'src/client'), str(path), *([str(root / 'src/common/metrics.c')] if name == 'handoff' else []),
                        '-o', str(binary)], check=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_')}
        run = subprocess.run([str(binary)], env=env, timeout=30, capture_output=True, text=True)
        print(run.stdout, end='')
        if run.returncode:
            print(run.stderr[-2000:], end='')
            failed.append('%s exit %d' % (name, run.returncode))
    if failed:
        raise SystemExit('test_k559_read_retry: ' + ', '.join(failed))
print('k559 read retry: PASS')

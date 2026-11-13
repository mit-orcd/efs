#!/usr/bin/env python3
"""K128 writer stall: a REPORT unit parks behind a standing intent on the inode key (host_pub_park, raft_host.c).

The park block of src/server/raft_host.c is compiled with a stub intent (efs_txn_key_exclusive: BUSY while the
test's intent stands) and checked here:
  - budget 0 and no intent: no park, no lock; a standing intent with a budget parks until the RESOLVE apply
    (host_park_wake) clears it: the RESOLVE before the wait begins, and during the wait;
  - a wake that does not clear the intent does not end the park (re-check after the wake);
  - the budget bounds the park (200 ms budget, intent never cleared: returns at about 200 ms);
  - the cap (HOST_PARK_CAP parked at once) answers at once, the park mutex is free afterwards;
  - a member that stopped leading answers NOT_PRIMARY after a wake and after a timeout;
  - a member stop (host_park_set_closed) ends a parked REPORT;
  - the receipt: while the first attempt of an identity is parked (PENDING), a resend that joins for the join
    time answers BUSY without running a second copy (src/common/request_receipt.c, the real table);
  - source order: host_pub_park is called in host_pub_unit_commit before host_pub_unit_txn and any staging, and the
    RESOLVE apply wakes after efs_meta_apply_txn_resolve.
Negative controls (env, each must fail): EFS_PARK_NO_WAKE (the wake does nothing), EFS_PARK_IGNORE_BUDGET (the
wait ignores the budget), EFS_PARK_NO_CAP, EFS_PARK_NO_RECHECK (a wake ends the park), EFS_PARK_AFTER_STAGE
(the call sits after the staging)."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('#define HOST_PARK_CAP')
b = s.index('\n}\n', s.index('static int host_pub_park(', a)) + 3
park = s[a:b]
if os.environ.get('EFS_PARK_NO_WAKE') == '1':
    park = park.replace('static void host_park_wake(void)\n{', 'static void host_park_wake(void)\n{\n    return;', 1)
if os.environ.get('EFS_PARK_IGNORE_BUDGET') == '1':
    assert 'if (now >= end) {' in park
    park = park.replace('if (now >= end) {', 'if (0) {', 1).replace('pthread_cond_timedwait(&g_park.cv, &g_park.mu, &abs);', 'pthread_cond_timedwait(&g_park.cv, &g_park.mu, &abs); end = host_park_now_ns() + 60ull * 1000000000ull;', 1)
if os.environ.get('EFS_PARK_NO_CAP') == '1':
    assert 'g_park.parked >= HOST_PARK_CAP' in park
    park = park.replace('|| g_park.parked >= HOST_PARK_CAP', '', 1)
if os.environ.get('EFS_PARK_NO_RECHECK') == '1':
    assert 'pthread_cond_timedwait(&g_park.cv, &g_park.mu, &abs);' in park
    park = park.replace('pthread_cond_timedwait(&g_park.cv, &g_park.mu, &abs);', 'pthread_cond_timedwait(&g_park.cv, &g_park.mu, &abs); break;', 1)
code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define EFS_OK 0
#define EFS_ERR_BUSY -13
#define EFS_ERR_NOT_PRIMARY -15
#define EFS_KV_KEY_MAX 64
#define EFS_SERVER_MAX_CONNS 4096
typedef uint64_t efs_ino_t;
struct efs_raft_host { void *kv; };
static __thread uint32_t host_tl_report_budget_ms;
static volatile int intent, leader = 1, first_call_hook;
static int efs_kv_key_inode(uint32_t sh, efs_ino_t ino, uint8_t *key, uint32_t *kl) { (void)sh; (void)ino; memset(key, 0, 11); *kl = 11; return 0; }
static void host_park_wake(void);
static int efs_txn_key_exclusive(void *kv, const uint8_t *key, uint32_t kl) {
    (void)kv; (void)key; (void)kl;
    int v = intent;
    if (first_call_hook) { first_call_hook = 0; intent = 0; host_park_wake(); }   /* RESOLVE between the check and the lock */
    return v ? EFS_ERR_BUSY : EFS_OK;
}
static int host_is_leader(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return leader; }
static uint8_t efs_raft_shard_group(uint32_t sh) { return (uint8_t)(sh & 1); }
''' + park + r'''
static struct efs_raft_host H;
static double now_s(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
struct pa { uint32_t budget; int rc; double took; };
static void *parker(void *x) { struct pa *p = x; host_tl_report_budget_ms = p->budget; double t = now_s(); p->rc = host_pub_park(&H, 5, 3); p->took = now_s() - t; return NULL; }
static void wait_parked(unsigned n) { for (int i = 0; i < 2000 && __atomic_load_n(&g_park.parked, __ATOMIC_SEQ_CST) < n; i++) usleep(1000); assert(g_park.parked >= n); }
static void reset(void) { intent = 0; leader = 1; first_call_hook = 0; g_park.parked = 0; g_park.closed = 0; g_park.parks = g_park.timeouts = g_park.capped = 0; }
int main(void) {
    struct pa p; pthread_t th;
    alarm(60);
    /* budget 0 or no intent: no park */
    reset(); intent = 1; p.budget = 0; parker(&p); assert(p.rc == EFS_OK && p.took < 0.05 && !g_park.parks);
    reset(); p.budget = 5000; parker(&p); assert(p.rc == EFS_OK && p.took < 0.05 && !g_park.parks);
    /* RESOLVE before the wait begins: cleared and woken between the unlocked check and the lock */
    reset(); intent = 1; first_call_hook = 1; p.budget = 5000; parker(&p);
    assert(p.rc == EFS_OK && p.took < 0.5 && !g_park.timeouts && !g_park.parked);
    /* RESOLVE during the wait */
    reset(); intent = 1; p.budget = 5000; pthread_create(&th, NULL, parker, &p); wait_parked(1); usleep(50000);
    intent = 0; host_park_wake(); pthread_join(th, NULL);
    assert(p.rc == EFS_OK && p.took < 2.0 && !g_park.timeouts && !g_park.parked && g_park.parks == 1);
    /* a wake that does not clear the intent: still parked; then cleared */
    reset(); intent = 1; p.budget = 5000; pthread_create(&th, NULL, parker, &p); wait_parked(1);
    host_park_wake(); usleep(150000); assert(__atomic_load_n(&g_park.parked, __ATOMIC_SEQ_CST) == 1);
    intent = 0; host_park_wake(); pthread_join(th, NULL); assert(p.rc == EFS_OK && !g_park.timeouts);
    /* the budget bounds the park */
    reset(); intent = 1; p.budget = 200; parker(&p);
    assert(p.rc == EFS_OK && p.took >= 0.19 && p.took < 2.0 && g_park.timeouts == 1 && !g_park.parked);
    /* the cap: HOST_PARK_CAP parked, the next answers at once, the mutex is free */
    reset(); intent = 1; g_park.parked = HOST_PARK_CAP; p.budget = 5000; parker(&p);
    assert(p.rc == EFS_OK && p.took < 0.2 && g_park.capped == 1 && g_park.parks == 0);
    assert(pthread_mutex_trylock(&g_park.mu) == 0); pthread_mutex_unlock(&g_park.mu);
    assert(HOST_PARK_CAP == EFS_SERVER_MAX_CONNS / 16 && HOST_PARK_CAP >= 1);
    /* leader change while parked: NOT_PRIMARY after a wake and after a timeout */
    reset(); intent = 1; p.budget = 5000; pthread_create(&th, NULL, parker, &p); wait_parked(1);
    leader = 0; intent = 0; host_park_wake(); pthread_join(th, NULL); assert(p.rc == EFS_ERR_NOT_PRIMARY);
    reset(); intent = 1; leader = 0; p.budget = 100; parker(&p); assert(p.rc == EFS_ERR_NOT_PRIMARY && g_park.timeouts == 1);
    /* member stop while parked: the handler ends */
    reset(); intent = 1; p.budget = 30000; pthread_create(&th, NULL, parker, &p); wait_parked(1);
    host_park_set_closed(1); pthread_join(th, NULL); assert(p.took < 2.0 && !g_park.parked);
    reset(); intent = 1; p.budget = 30000; host_park_set_closed(1); parker(&p); assert(p.took < 0.2 && g_park.capped == 1);
    host_park_set_closed(0);
    puts("report park: budget 0 and no intent do not park; RESOLVE before and during the wait ends it; a wake that leaves the intent keeps it parked; the budget bounds it; the cap answers at once; NOT_PRIMARY after a leader change; a stop ends it");
    return 0;
}
'''
receipt = r'''
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "efs/request_receipt.h"
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static int release, runs;
static int exec(void *ctx, int *proposed, const char **phase, struct efs_receipt_stale *stale) {
    (void)ctx; (void)proposed; (void)phase; (void)stale;
    pthread_mutex_lock(&mu); runs++; while (!release) pthread_cond_wait(&cv, &mu); pthread_mutex_unlock(&mu); return 0;
}
static struct efs_receipt_table T; static struct efs_receipt_key K;
static void *first(void *x) { int how; struct efs_receipt r; (void)x; efs_receipt_run(&T, &K, 7, 1, 5000, exec, NULL, &how, &r); return NULL; }
int main(void) {
    pthread_t th; int how = -1; struct efs_receipt r;
    assert(efs_receipt_table_init(&T, 64) == EFS_OK);
    memset(&K, 0, sizeof K); K.seq = 9;
    pthread_create(&th, NULL, first, NULL);
    while (1) { pthread_mutex_lock(&mu); int n = runs; pthread_mutex_unlock(&mu); if (n) break; usleep(1000); }
    int rc = efs_receipt_run(&T, &K, 7, 1, 200, exec, NULL, &how, &r);   /* the resend joins 200 ms, the first is still parked */
    assert(rc == EFS_ERR_BUSY && how == EFS_RECEIPT_WAITING);
    pthread_mutex_lock(&mu); assert(runs == 1); release = 1; pthread_cond_broadcast(&cv); pthread_mutex_unlock(&mu);
    pthread_join(th, NULL);
    rc = efs_receipt_run(&T, &K, 7, 1, 200, exec, NULL, &how, &r);
    assert(rc == EFS_OK && how == EFS_RECEIPT_REPLAY && runs == 1);
    puts("report park receipt: a resend of a parked identity answers BUSY (WAITING) without running a second copy; after the end it replays");
    return 0;
}
'''
src_ok = []
fn = s[s.index('static int host_pub_unit_commit('):]
fn = fn[:fn.index('\n}\n') + 3]
if os.environ.get('EFS_PARK_AFTER_STAGE') == '1':
    fn = fn.replace('rc = host_pub_park(h, u->ino, ish);', 'rc = EFS_OK;', 1).replace('    if (rc == EFS_OK)\n        rc = host_txn_batch_flush(h, &batch, hint);', '    if (rc == EFS_OK)\n        rc = host_pub_park(h, u->ino, ish);\n    if (rc == EFS_OK)\n        rc = host_txn_batch_flush(h, &batch, hint);', 1)
i_park, i_txn, i_init = fn.index('host_pub_park('), fn.index('host_pub_unit_txn('), fn.index('host_txn_batch_init(')
assert i_park < i_txn < i_init, 'host_pub_park is called before the unit is staged'
rep = s[s.index('void server_raft_host_report(const struct efs_chunk_rec'):]
rep = rep[:rep.index('\n}\n') + 3]
call = 'rc = host_pub_park(h, recs[i].ino, efs_kv_inode_shard(recs[i].ino));'
rd = '        rc = host_read_index(h, need[i], &hint);'
assert call in rep and rd in rep
if os.environ.get('EFS_PARK_AFTER_STAGE') == '1':   # the ordinary REPORT path: the park after the ReadIndex and admission
    rep = rep.replace(call, 'rc = EFS_OK;', 1).replace(rd, rd + '\n    rc = host_pub_park(h, recs[0].ino, efs_kv_inode_shard(recs[0].ino));', 1)
assert rep.index('host_pub_park(') < rep.index('host_read_index(') < rep.index('host_report_session_admit(') < rep.index('efs_raft_disk_sync_hold('), \
    'the ordinary REPORT path parks before the ReadIndex, the session admission and the log hold'
ap = s[s.index('static int apply_txn_cmd('):]
ap = ap[:ap.index('\n}\n')]
assert ap.index('efs_meta_apply_txn_resolve(') < ap.index('host_park_wake();'), 'the RESOLVE apply wakes the parked REPORTs'
assert ap.index('efs_txn_drop(') < ap.rindex('host_park_wake();'), 'the DROP apply wakes the parked REPORTs too'
with tempfile.TemporaryDirectory(prefix='efs-report-park-') as td:
    cc = shlex.split(os.environ.get('CC', 'cc'))
    p = Path(td) / 'park.c'; p.write_text(code)
    subprocess.run(cc + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=90)
    q = Path(td) / 'receipt.c'; q.write_text(receipt)
    subprocess.run(cc + ['-std=gnu11', '-Wall', '-pthread', '-I' + str(root / 'include'), str(q), str(root / 'src/common/request_receipt.c'), '-o', str(q.with_suffix(''))], check=True)
    subprocess.run([str(q.with_suffix(''))], check=True, timeout=30)
print('report park: source order (park before staging, RESOLVE apply wakes) PASS')

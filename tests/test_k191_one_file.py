#!/usr/bin/env python3
"""K191: a failed append of one thread leaves no hole under a second thread's.

append.c's real reservation loop, file table, abandon and worker over the real
progress.c, two writers of one file, and an owner that keeps the file's end: a
reservation extends it, an abandon takes the range back only while it is the last
one. A's reservation applies and its answers are lost until A gives up; B appends
meanwhile. B sends nothing before A's abandon is answered, so A's write() fails
with size and content unchanged and B lands at the old end. "answered": A's own
abandon is answered. "owed": it is not, A returns EIO, B still waits, and the
worker's later send frees the file. EFS_APPEND_SOURCE selects another append.c:
without the hold B reserves behind A and both cases fail (a hole of A's bytes).
No daemon.

usage: test_k191_one_file.py [answered|owed ...]
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
import csrc
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
src = os.environ.get('EFS_APPEND_SOURCE')
s = Path(src).read_text() if src else csrc.module('efs_fuse')


def fn(name):
    m = re.search(r'^(?:static )?(?:int |void )' + name + r'\([^;]*?\)\s*\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2] + '\n'


def line(pattern):
    found = re.findall(pattern, s, re.M)
    assert len(found) == 1, pattern
    return found[0] + '\n'


table = s[s.index('#define EFS_APPEND_OWED_SAY_MS'):s.index('static int append_holder_query(')]
code = r'''
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>
#include "client_internal.h"
#include "efs/busy_pace.h"
#include "progress.h"
void (*efs_client_leader_moved)(void); /* inode_rpc.c */
#include "efs/write_extent.h"
#define EFS_APPEND_ABANDON_MS 100u
#define EFS_APPEND_HOLDER_MS 1000u
#define LEN 8u
struct efs_client g_client;
static __thread uint64_t deadline;
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
static uint64_t stats_now_ms(void) { return efs_wait_now_ms(); }
int efs_client_rpc_past_deadline(void) { return deadline && stats_now_ms() >= deadline; }
int efs_client_rpc_too_late(uint64_t *left) { *left = 0; return 0; }
int efs_chunk_size_valid(uint32_t cs) { return cs != 0; } /* common.c, for write_extent.h */
int efs_client_session_fenced(void) { return 0; }

/* The owner: the file's end and who reserved what. Writer A is identity 1. */
static pthread_mutex_t own_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t end_of_file, start_of[32], first_ms;
static int a_sends, b_sends, deliver, abandons;
static int get(int *v) { pthread_mutex_lock(&own_mu); int n = *v; pthread_mutex_unlock(&own_mu); return n; }
int efs_client_rpc_append_reserve(efs_export_id_t ex, efs_ino_t ino, uint64_t len, const struct efs_opid_req *q,
                                  uint64_t *end, uint64_t *start, uint64_t *epoch) {
    (void)ex; (void)ino;
    assert(q->id.seq > 0 && q->id.seq < 32 && len == LEN);
    pthread_mutex_lock(&own_mu);
    if (!start_of[q->id.seq]) { start_of[q->id.seq] = end_of_file + 1; end_of_file += len; }
    int rc = EFS_OK;
    if (q->id.seq == 1) { /* applied, the answer lost; a final error after 300 ms of that */
        if (!a_sends++) first_ms = stats_now_ms();
        rc = stats_now_ms() - first_ms < 300 ? EFS_ERR_BUSY : EFS_ERR_IO;
    } else {
        b_sends++;
        *start = start_of[q->id.seq] - 1; *end = *start + len; *epoch = 1;
    }
    pthread_mutex_unlock(&own_mu);
    return rc;
}
int efs_client_rpc_append_abandon(efs_export_id_t ex, efs_ino_t ino, uint64_t len, const struct efs_opid_req *q,
                                  int *retired) {
    (void)ex; (void)ino;
    assert(q->id.seq == 1);
    pthread_mutex_lock(&own_mu);
    abandons++;
    int rc = deliver ? EFS_OK : EFS_ERR_BUSY;
    *retired = 0;
    if (rc == EFS_OK && start_of[1] && start_of[1] - 1 + len == end_of_file) { end_of_file = start_of[1] - 1; *retired = 1; }
    pthread_mutex_unlock(&own_mu);
    return rc;
}
int efs_client_rpc_append_fence(efs_export_id_t ex, efs_ino_t ino, uint64_t len, const struct efs_opid_req *q,
                                int *retired) {
    (void)ex; (void)ino; (void)len; (void)q; (void)retired;
    abort(); /* nothing here releases an identity */
}
int efs_client_rpc_append_probe(efs_export_id_t ex, efs_ino_t ino, uint64_t len, const struct efs_opid_req *q) {
    (void)ex; (void)ino; (void)len; (void)q; abort();
}
int efs_client_rpc_append_holders(efs_export_id_t ex, efs_ino_t ino, struct efs_msg_append_holders_reply *out) {
    (void)ex; (void)ino; (void)out; abort();
}
/* Identities. */
static uint64_t next_seq = 1;
static int live[32];
int efs_client_append_try_begin(struct efs_opid_req *q) {
    pthread_mutex_lock(&own_mu);
    memset(q, 0, sizeof(*q));
    q->id.seq = next_seq++;
    int slot = (int)q->id.seq;
    assert(slot < 32); live[slot] = 1;
    pthread_mutex_unlock(&own_mu);
    return slot;
}
void efs_client_append_end(int slot) { pthread_mutex_lock(&own_mu); assert(live[slot]); live[slot] = 0; pthread_mutex_unlock(&own_mu); }
int efs_client_append_turn_wait(struct efs_append_turn *t, unsigned ms) { (void)t; (void)ms; abort(); }
void efs_client_opid_notify(void) {}
static struct efs_qlock stripe;
static struct efs_qlock *append_mu(efs_ino_t ino) { (void)ino; return &stripe; }
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ((void)(w),efs_qlock_trylock(append_mu(i),i,op))
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
void efs_buf_pressure_unlock(struct efs_qlock *l) { efs_qlock_unlock(l); }
static int efs_wb_pending(efs_ino_t ino){(void)ino;return 0;} /* K272: no write-back job is queued here */
int efs_client_append_stage_enter(struct efs_append_stage *p) { (void)p; return EFS_OK; }
void efs_client_append_stage_leave(struct efs_append_stage *p) { (void)p; }
int efs_client_unit_wait_writers(efs_ino_t ino) { (void)ino; abort(); }
static int efs_append_flush_report(const char *c, efs_ino_t ino) { (void)c; (void)ino; abort(); }
static uint64_t efs_open_append_handoff(efs_ino_t ino, int *publishing) { (void)ino; *publishing = 0; return 0; }
static int efs_open_append_published_wait(efs_ino_t ino, struct efs_wait *w) { (void)ino; (void)w; abort(); }
int efs_dcache_trace_on(void) { return 0; }
static void efs_open_append_burst_begin(efs_ino_t i, uint64_t n) { (void)i; (void)n; }
void efs_client_stage_pin(efs_ino_t i) { (void)i; }
void efs_client_append_reserved(efs_ino_t i, uint64_t e) { (void)i; (void)e; }
void efs_rdcache_invalidate(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
void efs_client_lock_dir(efs_ino_t i) { (void)i; }
void efs_client_unlock_dir(efs_ino_t i) { (void)i; }
int efs_export_get_inode(struct efs_export *e, efs_ino_t i, struct efs_inode *r) { (void)e; (void)i; memset(r, 0, sizeof(*r)); return 0; }
int efs_export_set_size(struct efs_export *e, efs_ino_t i, uint64_t n) { (void)e; (void)i; (void)n; return 0; }
''' + line(r'^struct append_sent \{.*$') + line(r'^static void append_release_sent\([^{]*;$') + \
    fn('append_lock') + fn('append_retry_wait') + fn('append_publication_wait') + fn('append_identity_take') + \
    table + fn('append_holder_query') + fn('append_abandon_identity') + fn('append_release_sent') + \
    'static __thread int t_shared_keep;static __thread struct append_owed *t_shared_kept;static __thread uint64_t t_shared_off;\n' + fn('append_reserve_offset') + r'''
struct writer { int rc; off_t off; int done; };
static void *append(void *arg) {
    struct writer *w = arg;
    deadline = stats_now_ms() + 20000;
    assert(efs_qlock_lock(append_mu(5), 5, "append") == EFS_OK); /* the caller's */
    w->rc = append_reserve_offset(5, LEN, &w->off, NULL);
    if (!w->rc) efs_qlock_unlock(append_mu(5));
    __atomic_store_n(&w->done, 1, __ATOMIC_RELEASE);
    return NULL;
}
static void until(int *v, int least) {
    uint64_t end = stats_now_ms() + 10000;
    while (get(v) < least) { assert(stats_now_ms() < end); usleep(1000); }
}
int main(int argc, char **argv) {
    assert(argc == 2);
    int owed = !strcmp(argv[1], "owed");
    deliver = !owed;
    assert(efs_qlock_init(&stripe) == EFS_OK);
    static struct writer a, b;
    pthread_t ta, tb;
    assert(!pthread_create(&ta, NULL, append, &a));
    until(&a_sends, 1);
    assert(!pthread_create(&tb, NULL, append, &b));
    assert(!pthread_join(ta, NULL));
    assert(a.rc == -EIO);
    if (owed) { /* A has returned and its abandon is not answered: B sends nothing */
        usleep(300000);
        if (get(&b_sends) || __atomic_load_n(&b.done, __ATOMIC_ACQUIRE)) {
            fprintf(stdout, "owed: the second writer went on (sends %d) behind an unanswered abandon\n", get(&b_sends));
            return 1;
        }
        pthread_mutex_lock(&own_mu); deliver = 1; pthread_mutex_unlock(&own_mu);
    }
    assert(!pthread_join(tb, NULL));
    append_abandon_stop();
    if (b.rc || b.off != 0 || end_of_file != LEN) {
        fprintf(stdout, "%s: the failed write left a hole: the second one got rc %d offset %lld, end of file %llu (want 0, 0, %u)\n",
                argv[1], b.rc, (long long)b.off, (unsigned long long)end_of_file, LEN);
        return 1;
    }
    for (int i = 0; i < 32; i++) assert(!live[i]);
    printf("%s: A -EIO after %d sends and %d abandons, B at offset 0 with %d send, end %llu\n",
           argv[1], a_sends, abandons, b_sends, (unsigned long long)end_of_file);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k191-one-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    cmd = shlex.split(os.environ.get('CC', 'cc')) + [
        '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread',
        '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p),
        str(root / 'src/client/progress.c'), '-o', str(p.with_suffix(''))]
    cmd += cflags() + shlex.split(os.environ.get('EXTRA_CFLAGS', ''))
    subprocess.run(cmd, check=True)
    failed = [c for c in (sys.argv[1:] or ['answered', 'owed'])
              if subprocess.run(wrap() + [str(p.with_suffix('')), c], timeout=timeout(60)).returncode]
if failed:
    sys.exit('FAIL ' + ' '.join(failed))
print('one file, two writers: a failed append leaves no hole under the next one PASS')

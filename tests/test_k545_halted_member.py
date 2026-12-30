#!/usr/bin/env python3
"""K545/K546: a member halted for its store deletes nothing for reclaim, gives no recovery verdict, and does not report
its reclaim recovery complete.

Three checks, each over the real function and stubs:
 verdict  server_raft_host_inode_reaped, the damaged row in the OTHER group (red without the member-wide predicate)
 delete   deleter_main: a journaled record stays on the drive while the store has failed
 complete recover_main: the store fails during the scan; the recovering mark is not removed
 halt     a failed flush or merge alone fails the store in the next pass; STORE and IO are never replaced
 text     raft-status says a failed member at its apply bound no longer takes entries
 lead     the pump's pressure call: a failed store, a full KV and an unfinished import each hold it, and one of them
          ending does not release it while another stands (a failed apply and the backlog are separate fields in raft.c)
"""
import subprocess, tempfile
from pathlib import Path

import csrc
from sanitize_env import cflags

host = csrc.module('raft_host')
reclaim = (csrc.root / 'src/server/reclaim.c').read_text()


def cut(s, head):
    a = s.index(head)
    return s[a:s.index('\n}\n', a) + 3]


pred = ''.join(cut(host, h) for h in ('static int host_store_failed(', 'static int host_refuse_failed_store(',
                                    'static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)\n{')
               if h in host)
pred = 'static int host_halted_hint(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return -1; }\n' + pred

VERDICT = r'''
#include <stdint.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include "efs/common.h"
#include "efs/kv_key.h"
#include "efs/protocol.h"
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
#define EFS_RAFT_MAX_PEERS 8
#define HOST_NGROUPS 2
struct efs_kv; struct efs_meta_row { int unused; }; struct efs_raft { int failed; };
struct host_group { struct efs_raft *r; int hosted, damaged_row, group, halt_txn; };
struct efs_raft_host { struct host_group g[HOST_NGROUPS]; struct efs_kv *kv; int rp, raft_id; };
static struct efs_raft sound;
static struct efs_raft_host host = {{{&sound, 1, 0, 1}, {&sound, 1, 0, 2}}, (struct efs_kv *)1, 0}, *g_host = &host;
__attribute__((unused)) static int efs_raft_apply_failed(const struct efs_raft *r) { return r->failed; }
static int read_proof_read(int *rp, uint8_t g, int *hint) { (void)rp; (void)g; (void)hint; return EFS_OK; }
static uint64_t server_raft_host_read_stamp(void) { return 0; }
static int server_raft_host_read_stable(uint64_t s) { (void)s; return 1; } /* K664 */
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static int host_group_incompatible(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t i, struct efs_meta_row *r)
{ (void)kv; (void)i; (void)r; return EFS_ERR_NOT_FOUND; }
static int efs_txn_key_busy(struct efs_kv *kv, const uint8_t *k, uint32_t n) { (void)kv; (void)k; (void)n; return EFS_OK; }
static int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *k, uint32_t n, uint64_t *v)
{ (void)kv; (void)k; (void)n; *v = 1; return EFS_OK; }
int efs_kv_key_inode(uint32_t sh, efs_ino_t i, uint8_t *out, uint32_t *len) { (void)sh; (void)i; out[0] = 0; *len = 1; return EFS_OK; }
uint8_t efs_raft_shard_group(uint32_t sh) { (void)sh; return 0; }
static uint32_t host_route_voters(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1u; }
static int hosts_group(int rid, uint32_t v) { return (v >> rid) & 1u; }
static int host_inode_rpc_peer(struct efs_raft_host *h, int rid, uint8_t t, const void *q, uint32_t qn, uint8_t rt,
                               void *out, uint32_t n) { return -1; }
#define efs_telemetry_log(level, ...) ((void)0)
@FN@
int main(void)
{
    int dead = 0;
    host.g[1].damaged_row = 2;     /* a malformed row: that group alone, the store is sound */
    if (server_raft_host_inode_reaped(1000, &dead) != EFS_OK) { puts("FAIL verdict: a malformed row counted as a failed store"); return 1; }
    host.g[1].halt_txn = EFS_ERR_STORE;    /* a read of the store failed */
    int rc = server_raft_host_inode_reaped(1000, &dead);
    if (rc == EFS_OK) { printf("FAIL verdict: a halted member judged an inode, dead=%d\n", dead); return 1; }
    return 0;
}
'''

DELETE = r'''
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include "efs/common.h"
#define RJ_DELETE_BATCH 8
#define EFS_RECLAIM_SUPERSEDED 1
#define EFS_RECLAIM_SEGMENT 2
#define efs_node test_node
struct efs_node { uint64_t used; };
struct efsd_server { pthread_mutex_t lock; };
struct rj_rec { uint32_t eid, ci, fi; uint64_t ino, gen, sum, removed; int kind, deleted, claimed, credited; };
static struct efsd_server srv = {PTHREAD_MUTEX_INITIALIZER};
static struct rj_rec rec;
static struct { pthread_mutex_t mu; pthread_cond_t work, idle; int stop, hold; uint64_t delete_cursor, head, tail, deleted;
                struct efsd_server *s; } rj = {PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER,
                                               PTHREAD_COND_INITIALIZER, 0, 0, 0, 0, 1, 0, &srv};
static int deletions;
static struct rj_rec *rec_at(uint64_t i) { (void)i; return &rec; }
__attribute__((unused)) static int server_raft_host_store_failed(void) { return 1; }
static int server_gc_superseded_delete() { deletions++; return EFS_OK; }
static int server_segment_delete() { deletions++; return EFS_OK; }
static int server_gc_inode_delete() { deletions++; return EFS_OK; }
static struct efs_node *server_local_node(struct efsd_server *s) { (void)s; return 0; }
static void server_quota_freed(struct efsd_server *s, uint64_t n) { (void)s; (void)n; }
static void server_usage_mark_dirty(struct efsd_server *s) { (void)s; }
static void settle_record(struct rj_rec *r) { (void)r; rj.stop = 1; }
static int stop_sleep(const struct timespec *a, struct timespec *b) { (void)a; (void)b; rj.stop = 1; return 0; }
#define nanosleep stop_sleep
@FN@
int main(void)
{
    deleter_main(0);
    if (deletions || rec.deleted) { puts("FAIL delete: a halted member deleted a journaled record"); return 1; }
    return 0;
}
'''

COMPLETE = r'''
#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "efs/common.h"
#define RJ_RECOVERING_FILE "mark"
struct efs_reclaim_item { uint64_t ino; };
struct efsd_server { uint32_t storage_path_count; char storage_paths[1][32]; int reclaim_fail_closed; };
static struct efsd_server srv = {1, {"/nonexistent-k545"}, 1};
static struct { pthread_mutex_t mu; int stop, recovering; uint64_t recovered; const char *root; struct efsd_server *s; }
    rj = {PTHREAD_MUTEX_INITIALIZER, 0, 1, 0, "r", &srv};
struct recover_seg { struct efs_reclaim_item *batch; uint32_t *nb; };
static int failed, cleared, sleeps;
static int server_raft_host_active(void) { return 1; }
__attribute__((unused)) static int server_raft_host_store_failed(void) { return failed; }
#define RJ_UNDECIDED_FILE "undecided"
#define RJ_UND_RETRY_MS 1
#define RJ_UND_SETTLE 1
static uint32_t nund, ncand[2];
static int walk_cut;
static uint64_t ndecided;
static int server_raft_host_inode_reaped(efs_ino_t i, int *d) { (void)i; *d = 0; return EFS_OK; }
static void und_nap(uint32_t ms) { (void)ms; }
static void und_count_set(uint32_t n) { nund = n; }
static uint32_t und_round(void) { return 0; }
static int und_write(void) { return EFS_OK; }
static void walk_judge() {}
static void recover_walk() {}
static void recover_segment() {}
static void server_segment_scan(struct efsd_server *s, void (*f)(), void *a) { (void)s; (void)f; (void)a; failed = 1; }
static void recover_flush(struct efs_reclaim_item *b, uint32_t *n) { (void)b; (void)n; }
static int recovering_clear(void) { cleared++; return EFS_OK; }
static void server_inode_gc_epoch_bump(void) {}
static void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; }
static int stop_sleep(const struct timespec *a, struct timespec *b) { (void)a; (void)b; if (++sleeps > 3) rj.stop = 1; return 0; }
#define nanosleep stop_sleep
@FN@
int main(void)
{
    recover_main(0);
    if (cleared || !rj.recovering) { puts("FAIL complete: recovery reported complete by a halted member"); return 1; }
    return 0;
}
'''

LEAD = r'''
#include <stdio.h>
static int cause, importing, got;
static int host_store_failed(const void *h) { (void)h; return cause; }
static int snap_import_pending(const void *h, const void *g) { (void)h; (void)g; return importing; }
static void efs_raft_set_pressure(void *r, int over) { (void)r; got = over; }
static int left;
static void efs_raft_store_failed(void *r) { (void)r; left++; }
int main(void)
{
    struct { struct { void *r; } g[1]; } host = {0}, *h = &host;
    int i = 0;
    for (int m = 0; m < 8; m++) {
        int kv_over = m & 1;
        cause = m >> 1 & 1;
        importing = m >> 2 & 1;
        left = 0;
        @FN@
        if (left != cause) { printf("FAIL lead: store failed %d left the lead %d times\n", cause, left); return 1; }
        if (got != (m != 0)) { printf("FAIL lead: causes %d gave pressure %d\n", m, got); return 1; }
    }
    return 0;
}
'''
HALT = r'''
#include <stdint.h>
#include <stdio.h>
#include "efs/common.h"
#include "efs/protocol.h"
#define HOST_NGROUPS 2
struct efs_raft { int failed; };
struct host_group { struct efs_raft *r; int hosted, damaged_row, incompatible, halt_txn, group; uint32_t damaged_key_len; struct efs_raft_host *host; };
struct efs_raft_host { struct host_group g[HOST_NGROUPS]; void *kv; };
static struct efs_raft sound;
static int bad_store;
static int efs_kv_lsm_sync_covered(void *kv, uint64_t p, int *c) { (void)kv; (void)p; *c = 1; return EFS_OK; }
static int efs_kv_lsm_store_bad(void *kv) { (void)kv; return bad_store; }
__attribute__((unused)) static int efs_raft_apply_failed(const struct efs_raft *r) { return r->failed; }
uint64_t efs_raft_applied(struct efs_raft *r) { (void)r; return 1; }
uint64_t efs_raft_term(struct efs_raft *r) { (void)r; return 1; }
static void host_mark_incompatible(struct host_group *g, uint64_t i, uint64_t t, const uint8_t *c, uint32_t n)
{ (void)i; (void)t; (void)c; (void)n; g->incompatible = 1; }
static void host_publish_group(struct efs_raft_host *h, int g) { (void)h; (void)g; }
static void host_pump_kick(struct efs_raft_host *h) { (void)h; }
@FN@
#define CHECK(c, what) do { if (!(c)) { puts("FAIL halt: " what); return 1; } } while (0)
int main(void)
{
    static struct efs_raft_host h;
    for (int i = 0; i < HOST_NGROUPS; i++) h.g[i] = (struct host_group){&sound, 1, 0, 0, 0, i, 0, &h};
    host_halt_marked_groups(&h);
    CHECK(!host_store_failed(&h), "a sound store is called failed");
    bad_store = 1;             /* a failed merge, no apply after it */
    host_halt_marked_groups(&h);
    CHECK(host_store_failed(&h), "a failed flush or merge is not a failed store in the next pass");
    CHECK(h.g[0].incompatible && h.g[1].incompatible, "a group is still served");
    host_set_halt(&h.g[0], EFS_ERR_TXN_FULL);
    CHECK(h.g[0].halt_txn == EFS_ERR_IO, "TXN_FULL replaced IO");
    host_set_halt(&h.g[0], 0);
    CHECK(h.g[0].halt_txn == EFS_ERR_IO, "a heal cleared IO");
    host_set_halt(&h.g[0], EFS_ERR_STORE);
    host_set_halt(&h.g[0], EFS_ERR_TXN_VALUE);
    CHECK(h.g[0].halt_txn == EFS_ERR_STORE, "STORE was replaced");
    return 0;
}
'''

TEXT = r'''
#include <stdio.h>
#include <string.h>
#include "efs/protocol.h"
#include "efs/raft.h"
@FN@
int main(void)
{
    struct efs_raft_group_status g = {0};
    g.halted = 3; g.max_unapplied = 1000; g.unapplied = 1000 - EFS_RAFT_AE_MAX;   /* one more batch still fits */
    if (!strstr(halted_text(&g), "still voting")) { puts("FAIL text: a member that takes entries"); return 1; }
    g.unapplied++;
    if (!strstr(halted_text(&g), "no longer takes entries")) { puts("FAIL text: a member at its bound"); return 1; }
    if (!strstr(halted_text(&g), "--rebuild-kv")) { puts("FAIL text: a bad store is rebuilt"); return 1; }
    g.halted = 4; /* store_bad 0: full drive or no memory */
    for (int past = 0; past < 2; past++, g.unapplied--)
        if (strstr(halted_text(&g), "rebuild") || !strstr(halted_text(&g), "restart efsd")) {
            puts("FAIL text: a full drive is never told to rebuild"); return 1;
        }
    return 0;
}
'''
mgmt = (csrc.root / 'src/mgmt/efs_mgmt.c').read_text()
halt = ''.join(cut(host, h) for h in ('static void host_set_halt(struct host_group *g, int why)\n{', 'static void host_store_damaged(struct host_group *g, int why)\n{',
                                    'static int host_store_failed(', 'static void host_halt_marked_groups(struct efs_raft_host *h)\n{'))
a = host.index('int failed = host_store_failed(h);')
b = 'efs_raft_store_failed(h->g[i].r);'
call = host[a:host.index(b, a) + len(b)]
assert 'if (r->pressure || r->apply_failed)' in (csrc.root / 'src/raft/raft.c').read_text()

bad = 0
with tempfile.TemporaryDirectory() as d:
    for name, c, fn in (('halt', HALT, halt), ('text', TEXT, cut(mgmt, 'static const char *halted_text(')),
                        ('verdict', VERDICT, pred + ''.join(cut(host, h) for h in ('static int host_inode_row_state(', 'static int host_inode_row_dead(', 'static void host_inode_rows_ask(',
                                                                 'void server_raft_host_inodes_reaped(',
                                                                 'int server_raft_host_inode_reaped('))),
                        ('lead', LEAD, call),
                        ('delete', DELETE, cut(reclaim, 'static void *deleter_main(')),
                        ('complete', COMPLETE, cut(reclaim, 'static void *recover_main('))):
        src = Path(d) / (name + '.c')
        src.write_text(c.replace('@FN@', fn))
        subprocess.run(['cc', *cflags(), '-std=c11', '-D_GNU_SOURCE', '-w', '-I', str(csrc.root / 'include'), '-o', f'{d}/{name}',
                        str(src)], check=True)
        bad |= subprocess.run([f'{d}/{name}'], timeout=60).returncode != 0
print('FAIL' if bad else 'PASS', 'test_k545_halted_member')
raise SystemExit(bad)

#!/usr/bin/env python3
"""K546: a member whose own store hides a live file's inode row does not delete that file's fragments.

Real metadata stores (this member's and one other voter's: with two voters, dead needs the other one), real create,
committed transaction, unlink and reap; the walk of reclaim.c and the question and answer of raft_host.c, cut from the
source. Stubs: the read proof (always succeeds), the peer exchange (the other voter's handler on its own store, or
silence), the undecided list (records) and the journal (records what the walk hands it for deletion). The hidden row is
modelled by deleting the inode row alone from this member's store.
Linux libefs.a required. No daemon, mount or network.
"""
from sanitize_env import cflags, libefs  # K416: the libefs.a this harness links
from pathlib import Path
import os, shlex, subprocess, tempfile

import csrc

root = Path(__file__).resolve().parents[1]
host = csrc.module('raft_host')
reclaim = (csrc.root / 'src/server/reclaim.c').read_text()


def cut(s, head):
    a = s.index(head)
    return s[a:s.index('\n}\n', a) + 3]


def region(s, first, end):
    a = s.index(first)
    return s[a:s.index(end, a)]


pred = ''.join(cut(host, h) for h in (
    'static int host_store_failed(', 'static int host_refuse_failed_store(',
    'static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)\n{') if h in host)
a = host.index('static int host_inode_row_state(')
pred += ''.join(cut(host, h) for h in ('static int host_group_incompatible(', 'static int host_hosts('))  # the real gate
verdict = host[a:host.index('\n}\n', host.index('int server_raft_host_inode_reaped(')) + 3]
cands = reclaim[reclaim.index('static struct efs_reclaim_item cand['):reclaim.index('/* What cannot be told is listed')]
scan = cands + ''.join(cut(reclaim, h) for h in ('static void und_decide(', 'static int decode_seg4(',
                                                'static void recover_flush(', 'static void walk_judge(',
                                                'static void recover_walk('))
internal = (csrc.root / 'src/server/server_internal.h').read_text()
a = internal.index('struct efs_reclaim_item {')
item = internal[internal.index('#define EFS_RECLAIM_INODE'):internal.index('\n};\n', a) + 4]
code = r'''
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#include "efs/telemetry.h"
#include "efs/txn.h"
#include <stddef.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include "test_tmpdir.h"
@ITEM@

#define HOST_NGROUPS 2
#define EFS_RECLAIM_SEGMENT_EID(g) (0xffffff00u | (g))
#define RJ_RECOVERING_FILE "recovering"
#define efs_raft_apply_failed(r) 0
struct host_group { struct efs_raft *r; int hosted, damaged_row, halt_txn, incompatible, retired; };
struct efs_raft_host { struct host_group g[HOST_NGROUPS]; int rp, raft_id; struct efs_kv *kv; };
static struct efs_raft_host own = {.raft_id = 0}, peer = {.raft_id = 1}, *g_host = &own;
__attribute__((unused)) static int host_halted_hint(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return -1; }
static int read_proof_read(int *rp, uint8_t g, int *hint) { (void)rp; (void)g; (void)hint; return EFS_OK; }
uint64_t server_raft_host_read_stamp(void) { return 0; }
int server_raft_host_read_stable(uint64_t s) { (void)s; return 1; } /* K664 */
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static struct host_group *group_slot(struct efs_raft_host *h, uint8_t g) { return &h->g[g != EFS_RAFT_GROUP_SHARD]; }
static struct efs_raft *host_slot_raft(struct host_group *s) { return (struct efs_raft *)s; }
#define efs_raft_voters(r) ((void)(r), 3u)
static int hosts_group(int id, uint32_t voters);
__attribute__((unused)) static uint32_t host_route_voters(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 3u; }
__attribute__((unused)) static int hosts_group(int id, uint32_t voters) { return id >= 0 && (voters >> id & 1u); }
__attribute__((unused)) static int host_inode_rpc_peer(struct efs_raft_host *h, int rid, uint8_t qt, const void *q,
    uint32_t qlen, uint8_t rt, void *r, uint32_t rlen);
@PRED@
@VERDICT@
static int asked, silent; /* silent: this many questions get no answer */
__attribute__((unused)) static int host_inode_rpc_peer(struct efs_raft_host *h, int rid, uint8_t qt, const void *q,
    uint32_t qlen, uint8_t rt, void *r, uint32_t rlen)
{
    (void)h; (void)qt; (void)qlen; (void)rt; (void)rlen;
    assert(rid == 1);
    asked++;
    if (silent) { silent--; return -1; }
    g_host = &peer;
    server_raft_host_inode_rows_serve(q, r);
    g_host = &own;
    return 0;
}

/* The journal: what the scan hands over is what this member deletes. */
struct efsd_server { uint32_t storage_path_count; char storage_paths[1][4096]; int reclaim_fail_closed; };
static struct { struct efsd_server *s; int stop, recovering; uint64_t recovered; pthread_mutex_t mu; char root[16]; }
    rj = {.mu = PTHREAD_MUTEX_INITIALIZER};
static efs_ino_t deleted[64];
static unsigned ndeleted, cleared;
static int accept_internal(const struct efs_reclaim_item *it, uint32_t n, int32_t *rc, int bypass)
{
    (void)bypass;
    for (uint32_t i = 0; i < n; i++) { assert(ndeleted < 64); deleted[ndeleted++] = it[i].ino; rc[i] = EFS_OK; }
    return EFS_OK;
}
static int segment_acceptable(const struct efs_reclaim_item *it) { (void)it; return EFS_ERR_BUSY; }
static int server_raft_host_store_failed(void) { return host_store_failed(&own); }
static uint64_t ndecided;
static int walk_cut;
static unsigned listed;
static void und_add(const struct efs_reclaim_item *it) { (void)it; listed++; }
@SCAN@

/* A file with history: created, then its inode row rewritten by a committed transaction (that writes the version). */
static efs_ino_t make(struct efs_kv *kv, const char *name)
{
    struct efs_meta_attrs at = {0, 0, 1};
    efs_ino_t ino = 0;
    assert(!efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, 0100644, name, &ino));
    uint32_t sh = efs_kv_inode_shard(ino), kl = 0, vn = 512;
    uint8_t key[EFS_KV_KEY_MAX], val[512];
    assert(!efs_kv_key_inode(sh, ino, key, &kl));
    assert(!efs_kv_get(kv, key, kl, val, &vn));
    struct efs_txid t = {.bytes = {(uint8_t)ino, 7}};
    struct efs_txn_parts p = {.n = 1, .shard = {sh}};
    assert(!efs_txn_prepare_excl(kv, &t, &p, key, kl, 0, EFS_TXN_PUT, val, vn));
    assert(!efs_txn_decide(kv, sh, &t, EFS_TXN_COMMIT));
    assert(!efs_txn_resolve(kv, &t, sh, EFS_TXN_COMMIT));
    uint64_t ver = 0;
    assert(!efs_txn_ver_get(kv, key, kl, &ver) && ver > 0);
    return ino;
}
static void unlink_file(struct efs_kv *kv, const char *name, efs_ino_t ino)
{
    assert(!efs_meta_apply_unlink(kv, EFS_ROOT_INO, name, 2));
    int rc = efs_meta_apply_reclaim(kv, ino);
    assert(!rc || rc == EFS_ERR_NOT_FOUND);
    struct efs_meta_row row;
    assert(efs_meta_apply_get_inode(kv, ino, &row) == EFS_ERR_NOT_FOUND);
}
static void hide(struct efs_kv *kv, efs_ino_t ino)
{
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    assert(!efs_kv_key_inode(efs_kv_inode_shard(ino), ino, key, &kl));
    assert(!efs_kv_del(kv, key, kl));
}

static char tree[4096];
static void fragments(efs_ino_t ino) /* this member holds a fragment directory for the file */
{
    char p[4200];
    int n = snprintf(p, sizeof(p), "%s/data/exports/1", tree);
    for (uint64_t div = 10000ull * 10000 * 10000 * 10000; ; div /= 10000) {
        mkdir(p, 0755);
        n += snprintf(p + n, sizeof(p) - (size_t)n, "/%04llu", (unsigned long long)(ino / div % 10000));
        if (div == 1) break;
    }
    mkdir(p, 0755);
}
static void scan_all(void)
{
    ndeleted = asked = listed = 0;
    static struct efs_reclaim_item batch[1024];
    uint32_t nb = 0;
    char p[4200];
    snprintf(p, sizeof(p), "%s/data/exports/1", tree);
    recover_walk(p, 0, 0, 1, batch, &nb);
    for (unsigned g = 0; g < 2; g++) walk_judge(g, batch, &nb);
    recover_flush(batch, &nb);
}
static int was_deleted(efs_ino_t ino)
{
    for (unsigned i = 0; i < ndeleted; i++) if (deleted[i] == ino) return 1;
    return 0;
}

static int bad;
#define EXPECT(c, what) do { if (!(c)) { puts("FAIL " what); bad = 1; } } while (0)

int main(int argc, char **argv)
{
    assert(argc == 2);
    snprintf(tree, sizeof(tree), "%s", argv[1]);
    static struct efsd_server s;
    s.storage_path_count = 1;
    snprintf(s.storage_paths[0], sizeof(s.storage_paths[0]), "%s", tree);
    rj.s = &s;
    char p[4200];
    snprintf(p, sizeof(p), "%s/data", tree); mkdir(p, 0755);
    snprintf(p, sizeof(p), "%s/data/exports", tree); mkdir(p, 0755);
    for (int i = 0; i < HOST_NGROUPS; i++) own.g[i].hosted = peer.g[i].hosted = 1;
    own.kv = efs_kv_mem_create(); peer.kv = efs_kv_mem_create();
    assert(own.kv && peer.kv);
    assert(!efs_meta_apply_mkfs(own.kv, 1, 0, 0, 0) && !efs_meta_apply_mkfs(peer.kv, 1, 0, 0, 0));
    efs_ino_t live = make(own.kv, "live"), hidden = make(own.kv, "hidden"), gone = make(own.kv, "gone");
    assert(make(peer.kv, "live") == live && make(peer.kv, "hidden") == hidden && make(peer.kv, "gone") == gone);

    fragments(live); fragments(hidden);
    hide(own.kv, hidden);
    scan_all();
    EXPECT(!was_deleted(hidden), "the fragments of a live file were deleted: its row is hidden in this store alone");
    EXPECT(!was_deleted(live), "a live file was deleted");

    unlink_file(own.kv, "gone", gone); unlink_file(peer.kv, "gone", gone);
    fragments(gone);
    scan_all();
    EXPECT(was_deleted(gone), "a deleted file was not collected");
    EXPECT(!was_deleted(hidden) && !was_deleted(live), "a live file was deleted on the second scan");

    silent = 1000000;
    scan_all();
    EXPECT(!was_deleted(gone) && listed, "with the other voter silent a file was judged, or forgotten");
    silent = 0;
    scan_all();
    EXPECT(was_deleted(gone) && !listed, "a file the voter now confirms was not collected");
    EXPECT(!was_deleted(hidden), "a live file was deleted after silence");

    int dead = 0;
    silent = 1000000;
    int rc = server_raft_host_inode_reaped(gone, &dead);
    EXPECT(rc != EFS_OK || !dead, "dead with a silent other voter");
    silent = 0;
    peer.g[1].halt_txn = EFS_ERR_STORE;    /* its store failed: no group of it answers */
    dead = 0;
    rc = server_raft_host_inode_reaped(gone, &dead);
    EXPECT(rc != EFS_OK || !dead, "dead with a failed-store other voter");
    peer.g[1].halt_txn = 0;
    int of = efs_raft_shard_group(efs_kv_inode_shard(gone)) != EFS_RAFT_GROUP_SHARD;
    peer.g[of].damaged_row = 1;            /* a malformed row in the inode's own group */
    dead = 0;
    rc = server_raft_host_inode_reaped(gone, &dead);
    EXPECT(rc != EFS_OK || !dead, "dead from another voter whose group is halted");
    peer.g[of].damaged_row = 0;
    own.g[of].damaged_row = 1;             /* this member's own group halted: ask again, never "not mine" */
    rc = server_raft_host_inode_reaped(gone, &dead);
    EXPECT(rc != EFS_OK && rc != EFS_ERR_INVAL, "a halted group's inode was judged, or taken as alive");
    own.g[of].damaged_row = 0;
    dead = 0;
    EXPECT(server_raft_host_inode_reaped(gone, &dead) == EFS_OK && dead, "both stores agree and it is not dead");
    asked = 0;
    EXPECT(server_raft_host_inode_reaped(live, &dead) == EFS_OK && !dead && !asked, "a live file asked the other voter");
    return bad;
}
'''
for k, v in (('@ITEM@', item), ('@PRED@', pred), ('@VERDICT@', verdict), ('@SCAN@', scan)):
    code = code.replace(k, v)

with tempfile.TemporaryDirectory(prefix='efs-k546-test-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    (Path(d) / 'store').mkdir()
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=gnu11', '-O1', '-g', '-D_GNU_SOURCE', '-I' + str(root / 'include'), '-I' + str(root / 'tests'), str(p),
        libefs(), '-pthread', '-lm', '-ldl', '-o', d + '/t'], check=True)
    r = subprocess.run([d + '/t', d + '/store'], timeout=60)
    print('PASS' if not r.returncode else 'FAIL', 'test_k546_hidden_store')
    raise SystemExit(r.returncode)

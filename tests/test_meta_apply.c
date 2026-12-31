/* Isolated applied-state SM over mem KV. No sockets, no cluster. */
#include "efs/meta_apply.h"
#include "efs/metadata.h"
#include "efs/raft.h"
#include "efs/dir_layout.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/put_orphan.h"
#include "efs/meta_cmd.h"
#include "efs/opid.h"
#include "efs/txn.h"
#include "efs/session.h"
#include "efs/common.h"
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"
#include "efs/pack_mapping.h"
#include "efs/delegation.h"
#include "efs/put_ticket.h"
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <string.h>
#include <sys/stat.h>
#include "test_tmpdir.h"
#include "../src/meta/meta_apply/rows.h" /* K121: the design cells stamp the pins as the repair will */

/* module-internal (src/meta/meta_apply/lookup.h): the parent read the applies use, probed directly by the K161 test */
int efs_meta_apply_get_parent_row(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out);

static int failures = 0;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, msg);     \
            failures++;                                                       \
        }                                                                     \
    } while (0)

/* A fixed stamp, so a test can assert exact times. Apply takes the time as
 * an argument precisely so it is not the wall clock. */
#define T0 1000000000000000000ull

static const struct efs_meta_attrs g_at = { 1000, 1000, T0 };

/* K5: every receipt and ownership apply checks an established session.
 * Tests of other mechanisms establish their client on every shard, as a
 * mount's touched-shard admission would before its first mutation there. */
static void session_everywhere(struct efs_kv *kv, uint8_t id)
{
    uint8_t uuid[EFS_OPID_UUID_LEN] = {0};
    uuid[15] = id;
    for (uint32_t shard = 0; shard < EFS_SESSION_BITS; shard++)
        (void)efs_session_establish(kv, shard, uuid, 1);
}

static void test_create_lookup_unlink(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t a = 0, b = 0;
    struct efs_meta_dentry d;
    struct efs_meta_row r;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "root");
    CHECK(r.generation == 1 && S_ISDIR(r.mode), "root dir");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a", &a)
              == EFS_OK && a,
          "create a");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "b", &b)
              == EFS_OK && b && b != a,
          "create b");
    CHECK((a & 0xFFF) == (EFS_ROOT_INO & 0xFFF), "co-located");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a", &a)
              == EFS_ERR_EXIST,
          "dup");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "a", &d) == EFS_OK && d.ino == a,
          "lookup");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "a", T0) == EFS_OK, "unlink");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "a", &d) == EFS_ERR_NOT_FOUND,
          "gone");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* K229: unlink() of a plainly created file must leave the proof of deletion
 * (a transaction version above 0 on the inode key) that the reclaim journal
 * rebuild and the inode allocator read. */
static void test_k229_unlink_leaves_version(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    uint64_t ver = 99;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k229", &ino) == EFS_OK && ino, "create");
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(ino), ino, key, &kl) == EFS_OK, "key");
    CHECK(efs_txn_ver_get(kv, key, kl, &ver) == EFS_OK && ver == 0, "live file: no version");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "k229", T0) == EFS_OK, "unlink");
    CHECK(efs_txn_ver_get(kv, key, kl, &ver) == EFS_OK && ver > 0, "unlinked file: version above 0");
    efs_kv_mem_free(kv);
}

static void test_mkdir(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t d = 0;
    struct efs_meta_dentry dent;
    struct efs_meta_row r, root;
    uint64_t salt = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &root) == EFS_OK, "root");
    CHECK(root.nlink == 2, "root nlink 2");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "d", &d)
              == EFS_OK && d,
          "mkdir");
    CHECK(efs_meta_apply_export_salt(kv, &salt) == EFS_OK, "salt");
    CHECK(efs_kv_inode_shard(d) == efs_kv_mkdir_shard(EFS_ROOT_INO, "d", salt),
          "scattered");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "d", &dent) == EFS_OK &&
              dent.ino == d && dent.type == S_IFDIR,
          "lookup");
    CHECK(efs_meta_apply_get_inode(kv, d, &r) == EFS_OK && S_ISDIR(r.mode) &&
              r.nlink == 2 && r.parent == EFS_ROOT_INO,
          "child row");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &root) == EFS_OK &&
              root.nlink == 3,
          "parent nlink++");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "d", &d)
              == EFS_ERR_EXIST,
          "dup");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "x",
                                     &d) == EFS_ERR_INVAL,
          "create_file rejects dir");
    CHECK(efs_meta_apply_rmdir(kv, EFS_ROOT_INO, "d", T0 + 1) == EFS_OK, "rmdir");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "d", &dent) ==
              EFS_ERR_NOT_FOUND,
          "gone");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_create_remote_parent(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t parent = 3; /* odd shard → group 0; never inserted */
    efs_ino_t ino = 0, miss = 0;
    struct efs_meta_dentry d;
    struct efs_meta_row r;
    char name[8];
    char same[8];
    int i, found = 0, same_g = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    for (i = 0; i < 256; i++) {
        snprintf(name, sizeof(name), "n%d", i);
        if (efs_raft_shard_group(efs_kv_dentry_shard(parent, name,
                                                    EFS_META_LAYOUT_HASHED)) !=
            efs_raft_shard_group(efs_kv_inode_shard(parent))) {
            found = 1;
            break;
        }
    }
    CHECK(found, "hashed name on other group");
    CHECK(efs_meta_apply_create_file(kv, &g_at, parent, S_IFREG | 0644, name,
                                     &ino) == EFS_ERR_NOT_FOUND &&
              !ino,
          "create refuses absent parent");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) != EFS_OK,
          "no child row minted from absence");
    CHECK(efs_meta_apply_lookup(kv, parent, name, &d) == EFS_ERR_NOT_FOUND,
          "missing parent does not authorize guessed hashed lookup");
    for (i = 0; i < 256; i++) {
        snprintf(same, sizeof(same), "s%d", i);
        if (efs_raft_shard_group(efs_kv_dentry_shard(parent, same,
                                                    EFS_META_LAYOUT_HASHED)) ==
            efs_raft_shard_group(efs_kv_inode_shard(parent))) {
            same_g = 1;
            break;
        }
    }
    CHECK(same_g, "same-group hashed name");
    CHECK(efs_meta_apply_create_file(kv, &g_at, parent, S_IFREG | 0644, same,
                                     &miss) == EFS_ERR_NOT_FOUND,
          "same-group missing parent is a hole");
    miss = 0;
    CHECK(efs_meta_apply_create_file_log(kv, &g_at, parent, S_IFREG | 0644, same,
                                         &miss) == EFS_ERR_NOT_FOUND &&
              !miss,
          "log apply refuses absent parent");
    CHECK(efs_meta_apply_get_inode(kv, miss, &r) != EFS_OK,
          "no log child from absent parent");
    efs_kv_mem_free(kv);
}

/* An own-group parent missing from the applied state cannot be invented
 * from an allocation hint. Explicit foreign capture is tested separately. */
static void test_create_log_at_matches(void)
{
    struct efs_kv *have = efs_kv_mem_create();
    struct efs_kv *miss = efs_kv_mem_create();
    efs_ino_t parent = 0, want = 0, got = 0;
    struct efs_meta_row r;
    uint32_t dsh;

    CHECK(have && miss, "kv");
    CHECK(efs_meta_apply_init(have, T0) == EFS_OK, "init have");
    CHECK(efs_meta_apply_init(miss, T0) == EFS_OK, "init miss");
    CHECK(efs_meta_apply_mkdir(have, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "p",
                               &parent) == EFS_OK &&
              parent,
          "parent");
    dsh = efs_kv_dentry_shard(parent, "f", EFS_META_LAYOUT_LOCAL);
    CHECK(efs_meta_apply_peek_alloc(have, dsh, &want) == EFS_OK && want,
          "peek");
    CHECK(efs_meta_apply_create_file_log_at(have, &g_at, parent, S_IFREG | 0644,
                                            "f", want, EFS_META_LAYOUT_LOCAL,
                                            &got) == EFS_OK &&
              got == want,
          "leader write");
    got = 0;
    CHECK(efs_meta_apply_create_file_log_at(miss, &g_at, parent, S_IFREG | 0644,
                                            "f", want, EFS_META_LAYOUT_LOCAL,
                                            &got) == EFS_ERR_NOT_FOUND &&
              !got,
          "absent own-group parent refuses log apply");
    CHECK(efs_meta_apply_get_inode(miss, want, &r) == EFS_ERR_NOT_FOUND,
          "absent parent creates no child");
    efs_kv_mem_free(have);
    efs_kv_mem_free(miss);
}

static void wr64_test(uint8_t *p, uint64_t v)
{
    p[0] = (uint8_t)(v >> 56);
    p[1] = (uint8_t)(v >> 48);
    p[2] = (uint8_t)(v >> 40);
    p[3] = (uint8_t)(v >> 32);
    p[4] = (uint8_t)(v >> 24);
    p[5] = (uint8_t)(v >> 16);
    p[6] = (uint8_t)(v >> 8);
    p[7] = (uint8_t)v;
}

/* A stale alloc watermark sitting on a live row must not reuse that ino.
 * Reuse overwrites the row and inherits leftover children (mkdir p/c EEXIST). */
static void test_alloc_skips_live(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t a = 0, b = 0, c = 0, peek = 0;
    uint8_t k[EFS_KV_KEY_MAX], v[8];
    uint32_t kl = 0, shard;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a",
                                     &a) == EFS_OK &&
              a,
          "a");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "b",
                                     &b) == EFS_OK &&
              b && b != a,
          "b");
    shard = efs_kv_inode_shard(a);
    CHECK(efs_kv_key_alloc(shard, k, &kl) == EFS_OK, "alloc key");
    wr64_test(v, a);
    CHECK(efs_kv_put(kv, k, kl, v, 8) == EFS_OK, "rewind");
    CHECK(efs_meta_apply_peek_alloc(kv, shard, &peek) == EFS_OK && peek &&
              peek != a && peek != b,
          "peek skips live");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "c",
                                     &c) == EFS_OK &&
              c == peek && c != a && c != b,
          "create skips live");
    efs_kv_mem_free(kv);
}

/* An absent row with durable transaction history is not a fresh FileID.
 * Both the watermark and a proposer hint must skip it. */
static void test_alloc_skips_retired_version(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t parent = 0, retired = 0, peek = 0, created = 0;
    uint8_t key[EFS_KV_KEY_MAX], version_key[EFS_KV_KEY_MAX], value[8];
    uint32_t length = 0, version_length = 0, shard;
    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755,
                              "retired-parent", &parent) == EFS_OK, "parent");
    shard = efs_kv_inode_shard(parent);
    CHECK(efs_meta_apply_peek_alloc(kv, shard, &retired) == EFS_OK, "initial peek");
    CHECK(efs_kv_key_inode(shard, retired, key, &length) == EFS_OK, "inode key");
    CHECK(efs_kv_key_ver(key, length, version_key, &version_length) == EFS_OK, "version key");
    wr64_test(value, 2);
    CHECK(efs_kv_put(kv, version_key, version_length, value, sizeof(value)) == EFS_OK, "retired version");
    CHECK(efs_meta_apply_peek_alloc(kv, shard, &peek) == EFS_OK && peek != retired,
          "watermark skips retired version");
    CHECK(efs_meta_apply_create_file_log_at(kv, &g_at, parent, S_IFREG | 0644,
              "new-file", retired, EFS_META_LAYOUT_LOCAL, &created) == EFS_OK && created == peek,
          "log hint skips retired version");
    efs_kv_mem_free(kv);
}

/* Two proposers peek the same alloc watermark before either applies and
 * both carry ino=want. The apply must not let the second overwrite the
 * first's row (IO-500 ior-easy: 36 files, 10 distinct inos). Same log on
 * two replicas must pick the same fallback ino. */
static void test_create_log_at_dup_hint(void)
{
    struct efs_kv *a = efs_kv_mem_create();
    struct efs_kv *b = efs_kv_mem_create();
    efs_ino_t parent = 0, want = 0, f1 = 0, f2 = 0, g1 = 0, g2 = 0, d1 = 0,
              d2 = 0;
    struct efs_meta_row r;
    struct efs_meta_dentry de;
    uint32_t dsh, csh;
    uint64_t salt = 0;

    CHECK(a && b, "kv");
    CHECK(efs_meta_apply_init(a, T0) == EFS_OK, "init a");
    CHECK(efs_meta_apply_init(b, T0) == EFS_OK, "init b");
    CHECK(efs_meta_apply_mkdir(a, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "p",
                               &parent) == EFS_OK &&
              parent,
          "parent a");
    CHECK(efs_meta_apply_mkdir(b, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "p",
                               &g1) == EFS_OK &&
              g1 == parent,
          "parent b");
    dsh = efs_kv_dentry_shard(parent, "f1", EFS_META_LAYOUT_LOCAL);
    CHECK(efs_kv_dentry_shard(parent, "f2", EFS_META_LAYOUT_LOCAL) == dsh,
          "same shard (LOCAL dir)");
    CHECK(efs_meta_apply_peek_alloc(a, dsh, &want) == EFS_OK && want, "peek");
    CHECK(efs_meta_apply_create_file_log_at(a, &g_at, parent, S_IFREG | 0644,
                                            "f1", want, EFS_META_LAYOUT_LOCAL,
                                            &f1) == EFS_OK &&
              f1 == want,
          "f1 takes hint");
    CHECK(efs_meta_apply_create_file_log_at(a, &g_at, parent, S_IFREG | 0644,
                                            "f2", want, EFS_META_LAYOUT_LOCAL,
                                            &f2) == EFS_OK &&
              f2 && f2 != f1,
          "f2 dup hint gets a fresh ino");
    CHECK(efs_meta_apply_lookup(a, parent, "f1", &de) == EFS_OK && de.ino == f1,
          "f1 dentry intact");
    CHECK(efs_meta_apply_get_inode(a, f1, &r) == EFS_OK && r.nlink == 1,
          "f1 row intact");
    CHECK(efs_meta_apply_lookup(a, parent, "f2", &de) == EFS_OK && de.ino == f2,
          "f2 dentry");
    /* replica parity */
    g1 = g2 = 0;
    CHECK(efs_meta_apply_create_file_log_at(b, &g_at, parent, S_IFREG | 0644,
                                            "f1", want, EFS_META_LAYOUT_LOCAL,
                                            &g1) == EFS_OK &&
              g1 == f1,
          "replica f1");
    CHECK(efs_meta_apply_create_file_log_at(b, &g_at, parent, S_IFREG | 0644,
                                            "f2", want, EFS_META_LAYOUT_LOCAL,
                                            &g2) == EFS_OK &&
              g2 == f2,
          "replica f2 same fallback");
    /* a stale hint BELOW the watermark (row already unlinked) must not be
     * reused either — (ino, gen=1) would alias the dead file's GC/lease
     * records */
    CHECK(efs_meta_apply_unlink(a, parent, "f1", T0) == EFS_OK, "unlink f1");
    CHECK(efs_meta_apply_create_file_log_at(a, &g_at, parent, S_IFREG | 0644,
                                            "f3", f1, EFS_META_LAYOUT_LOCAL,
                                            &g1) == EFS_OK &&
              g1 && g1 != f1 && g1 != f2,
          "stale hint below watermark not reused");
    /* mkdir same-group fast path: same rule */
    CHECK(efs_meta_apply_export_salt(a, &salt) == EFS_OK, "salt");
    csh = efs_kv_mkdir_shard(parent, "d1", salt);
    CHECK(efs_meta_apply_peek_alloc(a, csh, &want) == EFS_OK && want, "peek d");
    CHECK(efs_meta_apply_mkdir_at(a, &g_at, parent, S_IFDIR | 0755, "d1", want,
                                  EFS_META_LAYOUT_LOCAL, &d1) == EFS_OK &&
              d1 == want,
          "d1 takes hint");
    {
        /* mkdir scatters the child by name; find a sibling on d1's shard */
        char dn[16];
        int i;

        for (i = 2; i < 100000; i++) {
            snprintf(dn, sizeof(dn), "d%d", i);
            if (efs_kv_mkdir_shard(parent, dn, salt) == csh)
                break;
        }
        CHECK(i < 100000, "sibling on same child shard");
        CHECK(efs_meta_apply_mkdir_at(a, &g_at, parent, S_IFDIR | 0755, dn,
                                      want, EFS_META_LAYOUT_LOCAL,
                                      &d2) == EFS_OK &&
                  d2 && d2 != d1,
              "d2 dup hint gets a fresh ino");
    }
    CHECK(efs_meta_apply_get_inode(a, d1, &r) == EFS_OK && S_ISDIR(r.mode),
          "d1 row intact");
    efs_kv_mem_free(a);
    efs_kv_mem_free(b);
}

/* The shard ALLOC key is shared with the txn path (cross-group mkdir /
 * hashed create PREPARE an EXCL intent on it). Both orders must be safe:
 * intent pending → log-path create is BUSY (never the same ino); log-path
 * create first → it bumps the key's version so a PREPARE at the version a
 * txn read before it is STALE. (posix names_*: file cafeé + dir aaaa… on
 * shard 650 both got ino 4746.) */
static void test_alloc_vs_txn_intent(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t parent = 0, want = 0, f1 = 0, f2 = 0;
    uint32_t shard, ka = 0;
    uint8_t k_alloc[EFS_KV_KEY_MAX], v[8];
    uint64_t aver = 0, aver2 = 0;
    struct efs_txid t;
    struct efs_txn_parts p;
    int rc;

    CHECK(kv, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "p",
                               &parent) == EFS_OK &&
              parent,
          "parent");
    shard = efs_kv_dentry_shard(parent, "f1", EFS_META_LAYOUT_LOCAL);
    CHECK(efs_kv_key_alloc(shard, k_alloc, &ka) == EFS_OK, "alloc key");
    CHECK(efs_meta_apply_peek_alloc(kv, shard, &want) == EFS_OK && want, "peek");
    CHECK(efs_txn_ver_get(kv, k_alloc, ka, &aver) == EFS_OK, "aver");

    /* (1) a txn claimed the watermark: same ino a peeker would carry */
    memset(&t, 0, sizeof(t));
    t.bytes[0] = 0xa1;
    memset(&p, 0, sizeof(p));
    p.n = 1;
    p.shard[0] = shard;
    memset(v, 0, sizeof(v));
    CHECK(efs_txn_prepare_excl(kv, &t, &p, k_alloc, ka, aver, EFS_TXN_PUT, v,
                               8) == EFS_OK,
          "txn prepare alloc");
    rc = efs_meta_apply_create_file_log_at(kv, &g_at, parent, S_IFREG | 0644,
                                           "f1", want, EFS_META_LAYOUT_LOCAL,
                                           &f1);
    CHECK(rc == EFS_ERR_BUSY, "create under alloc intent is BUSY");
    rc = efs_meta_apply_create_file(kv, &g_at, parent, S_IFREG | 0644, "f1",
                                    &f1);
    CHECK(rc == EFS_ERR_BUSY, "create (no hint) under alloc intent is BUSY");
    CHECK(efs_txn_drop(kv, &t, shard) == EFS_OK, "txn drop");
    CHECK(efs_meta_apply_create_file_log_at(kv, &g_at, parent, S_IFREG | 0644,
                                           "f1", want, EFS_META_LAYOUT_LOCAL,
                                           &f1) == EFS_OK &&
              f1 == want,
          "create after drop takes the hint");

    /* (2) log-path create first: the version moved, an outdated PREPARE
     * (the txn read aver before the create) is STALE, not a silent win */
    CHECK(efs_txn_ver_get(kv, k_alloc, ka, &aver2) == EFS_OK && aver2 > aver,
          "log-path alloc bumped ver");
    t.bytes[0] = 0xa2;
    CHECK(efs_txn_prepare_excl(kv, &t, &p, k_alloc, ka, aver, EFS_TXN_PUT, v,
                               8) == EFS_ERR_STALE,
          "outdated txn prepare on alloc is STALE");
    CHECK(efs_txn_prepare_excl(kv, &t, &p, k_alloc, ka, aver2, EFS_TXN_PUT, v,
                               8) == EFS_OK,
          "fresh-version prepare OK");
    CHECK(efs_txn_drop(kv, &t, shard) == EFS_OK, "txn drop 2");
    CHECK(efs_meta_apply_create_file(kv, &g_at, parent, S_IFREG | 0644, "f2",
                                     &f2) == EFS_OK &&
              f2 && f2 != f1,
          "second create distinct");
    efs_kv_mem_free(kv);
}

/* §7.2: a cross-group CREATE into a directory is invisible to the log path
 * until it resolves (dentry EXCL + dseq REDUCE_ADD + row REDUCE_INO). A
 * same-group log-path rmdir of that directory must not DEL the row from
 * under the intent (it would land the txn's nlink++ on a deleted row, or
 * make a dir with children "empty"): BUSY, then OK once the intent is gone.
 * Same for an unlink of a file whose row carries a pending reduce
 * (link's nlink++). */
static void test_log_delete_busy_under_intent(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t d = 0, f = 0;
    uint32_t dshard, fshard, kd = 0, kf = 0, ki = 0;
    uint8_t k_dseq[EFS_KV_KEY_MAX], k_fino[EFS_KV_KEY_MAX], k_dino[EFS_KV_KEY_MAX];
    struct efs_txid t;
    struct efs_txn_parts p;
    struct efs_txn_ino_delta delta;
    struct efs_meta_dentry dent;

    CHECK(kv, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "d",
                               &d) == EFS_OK &&
              d,
          "dir");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "f", &f) == EFS_OK &&
              f,
          "file");
    dshard = efs_kv_inode_shard(d);
    fshard = efs_kv_inode_shard(f);
    memset(&t, 0, sizeof(t));
    t.bytes[0] = 0xb1;
    memset(&p, 0, sizeof(p));
    p.n = 1;

    /* (1) rmdir vs. a pending create-into-d: witness bump */
    p.shard[0] = dshard;
    CHECK(efs_kv_key_dseq(dshard, d, 0, k_dseq, &kd) == EFS_OK, "dseq key");
    CHECK(efs_txn_prepare_add(kv, &t, &p, k_dseq, kd, 1) == EFS_OK, "add prep");
    CHECK(efs_meta_apply_rmdir(kv, EFS_ROOT_INO, "d", T0 + 1) == EFS_ERR_BUSY,
          "log rmdir under a pending dseq bump is BUSY");
    CHECK(efs_txn_drop(kv, &t, dshard) == EFS_OK, "drop add");

    /* (2) rmdir vs. a pending reduce on the dir row itself (mkdir's
     * nlink++ into d) */
    t.bytes[0] = 0xb2;
    CHECK(efs_kv_key_inode(dshard, d, k_dino, &ki) == EFS_OK, "dino key");
    memset(&delta, 0, sizeof(delta));
    delta.d_nlink = 1;
    delta.d_nents = 1;
    CHECK(efs_txn_prepare_ino_delta(kv, &t, &p, k_dino, ki, &delta) == EFS_OK,
          "ino delta prep");
    CHECK(efs_meta_apply_rmdir(kv, EFS_ROOT_INO, "d", T0 + 1) == EFS_ERR_BUSY,
          "log rmdir under a pending row reduce is BUSY");
    CHECK(efs_txn_drop(kv, &t, dshard) == EFS_OK, "drop delta");
    CHECK(efs_meta_apply_rmdir(kv, EFS_ROOT_INO, "d", T0 + 1) == EFS_OK,
          "rmdir once the intents are gone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "d", &dent) ==
              EFS_ERR_NOT_FOUND,
          "d gone");

    /* (3) unlink of the last name vs. a pending link nlink++ */
    t.bytes[0] = 0xb3;
    p.shard[0] = fshard;
    CHECK(efs_kv_key_inode(fshard, f, k_fino, &kf) == EFS_OK, "fino key");
    delta.d_nents = 0;
    CHECK(efs_txn_prepare_ino_delta(kv, &t, &p, k_fino, kf, &delta) == EFS_OK,
          "link delta prep");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "f", T0 + 1) == EFS_ERR_BUSY,
          "log unlink under a pending nlink++ is BUSY");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "f", &dent) == EFS_OK,
          "f still there (nothing half-applied)");
    CHECK(efs_txn_drop(kv, &t, fshard) == EFS_OK, "drop link delta");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "f", T0 + 1) == EFS_OK,
          "unlink after drop");
    efs_kv_mem_free(kv);
}

/* Placement saves cross-group durability waves without collapsing numeric
 * shard spread. Recorded legacy choices remain authoritative on replay. */
static void test_mkdir_group_affinity(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t parent = 0, child = 0, want = 0;
    uint64_t salt = 0;
    unsigned roots = 0, different = 0, i;
    char name[32];
    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "affinity init");
    CHECK(efs_meta_apply_export_salt(kv, &salt) == EFS_OK, "affinity salt");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR|0755,
                               "project", &parent) == EFS_OK, "project");
    for (i = 0; i < 128; i++) {
        uint32_t sh;
        snprintf(name, sizeof(name), "dir%u", i);
        sh = efs_kv_mkdir_shard(EFS_ROOT_INO, name, salt);
        roots |= 1u << efs_raft_shard_group(sh);
        CHECK(sh == efs_kv_mkdir_scattered_shard(EFS_ROOT_INO, name, salt),
              "root remains fully scattered");
        sh = efs_kv_mkdir_shard(parent, name, salt);
        CHECK(efs_raft_shard_group(sh) ==
                  efs_raft_shard_group(efs_kv_inode_shard(parent)),
              "nested directory retains parent group");
        different += sh != efs_kv_inode_shard(parent);
        CHECK(efs_meta_apply_mkdir(kv, &g_at, parent, S_IFDIR|0755,
                                   name, &child) == EFS_OK &&
                  efs_kv_inode_shard(child) == sh, "actual nested allocation");
    }
    CHECK(roots == ((1u<<EFS_RAFT_GROUP_SHARD)|(1u<<EFS_RAFT_GROUP_SHARD2)),
          "top-level projects cover both groups");
    CHECK(different > 120, "nested directories retain numeric shard spread");
    for (i = 0; i < 128; i++) {
        snprintf(name, sizeof(name), "legacy%u", i);
        if (efs_kv_mkdir_scattered_shard(parent,name,salt) !=
            efs_kv_mkdir_shard(parent,name,salt)) break;
    }
    CHECK(i < 128, "find legacy other-group allocation");
    CHECK(efs_meta_apply_peek_alloc(kv,
          efs_kv_mkdir_scattered_shard(parent,name,salt), &want) == EFS_OK,
          "legacy allocation");
    CHECK(efs_meta_apply_mkdir_at(kv,&g_at,parent,S_IFDIR|0755,name,want,
          EFS_META_LAYOUT_LOCAL,&child) == EFS_OK && child == want,
          "replay preserves recorded legacy FileID");
    CHECK(efs_meta_apply_peek_alloc(kv,
          (efs_kv_mkdir_shard(parent,"invalid",salt)+2u)&EFS_KV_SHARD_MASK,
          &want) == EFS_OK, "unrelated allocation");
    CHECK(efs_meta_apply_mkdir_at(kv,&g_at,parent,S_IFDIR|0755,"invalid",want,
          EFS_META_LAYOUT_LOCAL,&child) == EFS_ERR_PROTO,
          "unrelated FileID rejected");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "affinity metadata invariant");
    efs_kv_mem_free(kv);
}

static void test_mkdir_log_at_matches(void)
{
    struct efs_kv *have = efs_kv_mem_create();
    struct efs_kv *miss = efs_kv_mem_create();
    efs_ino_t parent = 0, want = 0, got = 0;
    struct efs_meta_row r;
    uint32_t csh;
    uint64_t salt = 0;

    CHECK(have && miss, "kv");
    CHECK(efs_meta_apply_init(have, T0) == EFS_OK, "init have");
    CHECK(efs_meta_apply_init(miss, T0) == EFS_OK, "init miss");
    CHECK(efs_meta_apply_mkdir(have, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "p",
                               &parent) == EFS_OK &&
              parent,
          "parent");
    CHECK(efs_meta_apply_export_salt(have, &salt) == EFS_OK, "salt");
    csh = efs_kv_mkdir_shard(parent, "d", salt);
    CHECK(efs_meta_apply_peek_alloc(have, csh, &want) == EFS_OK && want,
          "peek");
    CHECK(efs_meta_apply_mkdir_at(have, &g_at, parent, S_IFDIR | 0755, "d", want,
                                  EFS_META_LAYOUT_LOCAL, &got) == EFS_OK &&
              got == want,
          "leader write");
    got = 0;
    CHECK(efs_meta_apply_mkdir_at(miss, &g_at, parent, S_IFDIR | 0755, "d", want,
                                  EFS_META_LAYOUT_LOCAL, &got) == EFS_ERR_NOT_FOUND &&
              !got,
          "absent own-group parent refuses log apply");
    CHECK(efs_meta_apply_get_inode(miss, want, &r) == EFS_ERR_NOT_FOUND,
          "absent parent creates no directory");
    efs_kv_mem_free(have);
    efs_kv_mem_free(miss);
}

static void test_i9(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen = 0;
    struct efs_meta_dentry d;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "x", &ino)
              == EFS_OK,
          "create");
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(ino), ino, key, &klen) == EFS_OK,
          "key");
    CHECK(efs_kv_del(kv, key, klen) == EFS_OK, "drop inode");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "x", &d) == EFS_OK && d.ino == ino,
          "dentry remains");
    CHECK(efs_meta_apply_resolve(kv, EFS_ROOT_INO, "x", NULL, NULL) == EFS_ERR_IO,
          "I9");
    efs_kv_mem_free(kv);
}

static void test_batch_fail(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_dentry d;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_kv_mem_fail_next_batch(kv) == EFS_OK, "arm");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "y", &ino)
              == EFS_ERR_IO,
          "create fail");
    CHECK(ino == 0, "no ino");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "y", &d) == EFS_ERR_NOT_FOUND,
          "no dentry");
    efs_kv_mem_free(kv);
}

/* K184: a create proposed before a split moved its name writes nothing and records nothing; an op applied before the
 * split still answers its receipt, and a name whose key did not move still applies. */
static void test_create_stale_layout(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_opid_req q;
    struct efs_opid_reply got;
    struct efs_meta_dentry d;
    efs_ino_t dir = 0, early = 0, again = 0, late = 0, kept = 0;
    char moved[2][16] = {{0}}, stay[16] = {0};
    uint32_t psh;
    int found = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    session_everywhere(kv, 1);
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "p", &dir) == EFS_OK, "parent");
    psh = efs_kv_inode_shard(dir);
    for (int i = 0; i < 100000 && (found < 2 || !stay[0]); i++) {
        char n[16];
        snprintf(n, sizeof(n), "n%d", i);
        if (efs_kv_dentry_shard(dir, n, EFS_META_LAYOUT_HASHED) == psh)
            memcpy(stay, n, sizeof(n));
        else if (found < 2)
            memcpy(moved[found++], n, sizeof(n));
    }
    CHECK(found == 2 && stay[0], "two names that move and one that stays");
    memset(&q, 0, sizeof(q));
    q.id.client_uuid[15] = 1;
    q.id.session_epoch = 1;
    q.id.seq = 1;
    CHECK(efs_meta_apply_create_file_log_op(kv, &g_at, dir, S_IFREG | 0644, moved[0], 0,
              EFS_META_LAYOUT_LOCAL, &q, &early) == EFS_OK, "applied while LOCAL");
    CHECK(efs_meta_dir_begin_split(kv, dir) == EFS_OK, "split");
    /* want_ino 0 drops the command layout in this entry point: pass the hint a proposer would */
    CHECK(efs_meta_apply_create_file_log_op(kv, &g_at, dir, S_IFREG | 0644, moved[0], early,
              EFS_META_LAYOUT_LOCAL, &q, &again) == EFS_OK && again == early, "replay answers its receipt");
    q.id.seq = 2;
    CHECK(efs_meta_apply_create_file_log_at(kv, &g_at, dir, S_IFREG | 0644, moved[1], early,
              EFS_META_LAYOUT_LOCAL, &late) == EFS_ERR_STALE && !late, "stale layout is STALE");
    CHECK(efs_meta_apply_create_file_log_op(kv, &g_at, dir, S_IFREG | 0644, moved[1], early,
              EFS_META_LAYOUT_LOCAL, &q, &late) == EFS_ERR_STALE && !late, "stale layout with an op-id");
    CHECK(efs_meta_apply_lookup(kv, dir, moved[1], &d) == EFS_ERR_NOT_FOUND, "no entry");
    CHECK(efs_meta_apply_opid_probe(kv, psh, &q.id, &got) == 0, "no receipt");
    q.id.seq = 3;
    CHECK(efs_meta_apply_create_file_log_op(kv, &g_at, dir, S_IFREG | 0644, stay, early,
              EFS_META_LAYOUT_LOCAL, &q, &kept) == EFS_OK && kept, "a name that did not move applies");
    CHECK(efs_meta_apply_lookup(kv, dir, stay, &d) == EFS_OK && d.ino == kept, "its entry");
    efs_kv_mem_free(kv);
}

static void test_i16_durable(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_opid op;
    efs_ino_t a = 0, b = 0, c = 0;
    struct efs_meta_dentry d;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    session_everywhere(kv, 1);
    memset(&op, 0, sizeof(op));
    op.client_uuid[15] = 1;
    op.session_epoch = 1;
    op.seq = 1;
    CHECK(efs_meta_apply_create_file_op(kv, &op, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                        "once", &a) == EFS_OK && a,
          "first");
    CHECK(efs_meta_apply_create_file_op(kv, &op, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                        "once", &b) == EFS_OK && b == a,
          "replay");
    CHECK(efs_meta_apply_create_file_op(kv, &op, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                        "other", &c) == EFS_OK && c == a,
          "replay other name");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "other", &d) == EFS_ERR_NOT_FOUND,
          "no second name");

    /* Log-path directory ops with an op-id (I16 for the production host):
     * the retry of a committed op returns the recorded verdict, not the
     * EEXIST / ENOENT the namespace would now give. */
    {
        struct efs_opid_req q;
        struct efs_opid_reply got;
        efs_ino_t dir = 0, dir2 = 0, f = 0, f2 = 0;
        uint32_t dsh;

        memset(&q, 0, sizeof(q));
        q.id = op;
        q.id.seq = 2;
        CHECK(efs_meta_apply_mkdir_log_op(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755,
                                          "d", 0, -1, &q, &dir) == EFS_OK && dir,
              "mkdir op");
        CHECK(efs_meta_apply_mkdir_log_op(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755,
                                          "d", 0, -1, &q, &dir2) == EFS_OK &&
                  dir2 == dir,
              "mkdir replay = same ino, not EEXIST");
        CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "d",
                                   &dir2) == EFS_ERR_EXIST,
              "same name without an op-id is EEXIST");
        dsh = efs_kv_dentry_shard(EFS_ROOT_INO, "d", EFS_META_LAYOUT_LOCAL);
        CHECK(efs_meta_apply_opid_probe(kv, dsh, &q.id, &got) == 1 &&
                  got.ino == dir,
              "probe sees the mkdir verdict");
        q.id.seq = 3;
        q.ack = 2;
        CHECK(efs_meta_apply_create_file_log_op(kv, &g_at, dir, S_IFREG | 0644,
                                                "f", 0, -1, &q, &f) == EFS_OK && f,
              "create op");
        CHECK(efs_meta_apply_create_file_log_op(kv, &g_at, dir, S_IFREG | 0644,
                                                "f", 0, -1, &q, &f2) == EFS_OK &&
                  f2 == f,
              "create replay");
        q.id.seq = 4;
        q.ack = 3;
        CHECK(efs_meta_apply_unlink_op(kv, dir, "f", T0 + 5, &q) == EFS_OK,
              "unlink op");
        CHECK(efs_meta_apply_lookup(kv, dir, "f", &d) == EFS_ERR_NOT_FOUND,
              "f gone");
        CHECK(efs_meta_apply_unlink_op(kv, dir, "f", T0 + 5, &q) == EFS_OK,
              "unlink replay is OK, not ENOENT");
        CHECK(efs_meta_apply_unlink(kv, dir, "f", T0 + 5) == EFS_ERR_NOT_FOUND,
              "without an op-id it is ENOENT");
        q.id.seq = 5;
        q.ack = 4;
        CHECK(efs_meta_apply_rmdir_op(kv, EFS_ROOT_INO, "d", T0 + 6, &q) == EFS_OK,
              "rmdir op");
        CHECK(efs_meta_apply_rmdir_op(kv, EFS_ROOT_INO, "d", T0 + 6, &q) == EFS_OK,
              "rmdir replay is OK");
        CHECK(efs_meta_apply_opid_probe(kv, dsh, &q.id, &got) == 1 &&
                  got.ino == dir,
              "rmdir verdict names the removed dir");
        /* the ack watermark reclaimed the older cache entries but they
         * still answer OK (acked stub) */
        q.id.seq = 2;
        CHECK(efs_meta_apply_opid_probe(kv, dsh, &q.id, &got) == 1 &&
                  got.rc == EFS_OK,
              "acked seq still completed");
    }
    efs_kv_mem_free(kv);
}

static void test_publish(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_chunk ch, got;
    struct efs_meta_pub p;
    int i;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "d", &ino)
              == EFS_OK,
          "create");
    memset(&ch, 0, sizeof(ch));
    for (i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        ch.nodes[i] = (efs_node_id_t)(i + 1);
        ch.checksums[i][0] = (uint8_t)(0x10 + i);
    }
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_ERR_NOT_FOUND,
          "unpublished");
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = 0;
    p.new_size = 64;
    p.expected_gen = 0;
    p.candidate_gen = 0xA1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.ch = ch;
    struct efs_meta_row identity;
    CHECK(efs_meta_apply_get_inode(kv,ino,&identity)==EFS_OK,"publication FileID");
    p.inode_gen=identity.generation+1;
    CHECK(efs_meta_apply_publish(kv,&p)==EFS_ERR_STALE,"durable FileID mismatch is stale");
    CHECK(efs_meta_apply_get_chunk(kv,ino,0,&got)==EFS_ERR_NOT_FOUND,"wrong FileID has no mapping");
    p.inode_gen=identity.generation;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "publish");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK, "get");
    CHECK(got.generation == 0xA1 && got.nodes[0] == 1 &&
              got.checksums[2][0] == 0x12,
          "chunk bytes");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void fill_ch(struct efs_meta_chunk *ch)
{
    int i;

    memset(ch, 0, sizeof(*ch));
    for (i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        ch->nodes[i] = (efs_node_id_t)(i + 1);
        ch->checksums[i][0] = (uint8_t)(0x10 + i);
    }
}

static void test_cas_i20_i21(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_chunk ch;
    struct efs_meta_pub p;
    struct efs_meta_row r;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "d", &ino)
              == EFS_OK,
          "create");
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.new_size = 64;
    p.candidate_gen = 0xA1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "first");
    p.candidate_gen = 0xB2;
    p.new_size = 999;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "I20 expected 0");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.base_size == 64,
          "I21 size held");
    p.expected_gen = 0xA1;
    p.new_size = 128;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "successor");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.base_size == 128,
          "grew");
    p.expected_gen = 0xB2;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "idempotent");
    efs_kv_mem_free(kv);
}

static void test_publish_stale_then_retry(void)
{
    /* W1: a writer whose expected_gen is behind must STALE, then succeed
     * after refreshing expected from the committed mapping. */
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_chunk ch, got;
    struct efs_meta_pub p;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "w1", &ino) == EFS_OK,
          "create");
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.new_size = 64;
    p.candidate_gen = 0xA1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "first");
    p.candidate_gen = 0xB2;
    p.new_size = 128;
    p.expected_gen = 0;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "behind");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK, "get");
    CHECK(got.generation == 0xA1, "still A");
    p.expected_gen = got.generation;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "retry");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xB2,
          "landed");
    efs_kv_mem_free(kv);
}

/* Disjoint sub-chunk publishes append spans and leave the base
 * generation alone. Overlap and a full chain are STALE. A full image
 * CAS has to name the span list it folded, and then the trailer is gone. */
static void test_chunk_deltas(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_chunk ch, got;
    struct efs_meta_pub p;
    struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
    uint32_t nd = 0, i;
    uint64_t newest = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "delta", &ino) == EFS_OK,
          "create");
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.new_size = 128 * 1024;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.ch = ch;
    p.delta_off = 0;
    p.delta_len = 47008;
    p.candidate_gen = 0xD1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "span0");
    p.delta_off = 47008;
    p.delta_len = 47008;
    p.candidate_gen = 0xD2;
    ch.checksums[0][0] = 0x22;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "span1");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK, "base");
    CHECK(got.generation == 0, "base gen held");
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX,
                                          &nd, &newest) == EFS_OK,
          "list");
    CHECK(nd == 2 && ds[0].generation == 0xD1 && ds[1].generation == 0xD2 &&
              ds[0].off == 0 && ds[1].off == 47008 && newest != 0,
          "two spans");
    p.candidate_gen = 0xD2;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "replay");
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX,
                                          &nd, &newest) == EFS_OK &&
              nd == 2,
          "replay did not append");
    /* The same object under another, disjoint range is another
     * client's record of the identical merged image (content-hash
     * names): it is a new span, not a replay (IOR hard, Sep 30). */
    {
        struct efs_meta_row row;
        uint64_t cur = 0;

        CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "row");
        CHECK(efs_meta_apply_chunk_holds(kv, ino, row.generation, 0, 0xD2,
                                         47008, 47008, &cur) == 1,
              "holds D2 at its range");
        CHECK(efs_meta_apply_chunk_holds(kv, ino, row.generation, 0, 0xD2,
                                         94016, 1000, &cur) == 0,
              "does not hold D2 at another range");
        CHECK(efs_meta_apply_chunk_holds(kv, ino, row.generation, 0, 0xD2,
                                         0, 0, &cur) == 0,
              "a span gen is not the base");
        p.candidate_gen = 0xD2;
        p.delta_off = 94016;
        p.delta_len = 1000;
        CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "same object, new range");
        CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds,
                                              EFS_CHUNK_DELTA_MAX, &nd,
                                              &newest) == EFS_OK &&
                  nd == 3 && ds[2].generation == 0xD2 && ds[2].off == 94016,
              "second range of one object appended");
        CHECK(efs_meta_apply_chunk_holds(kv, ino, row.generation, 0, 0xD2,
                                         94016, 1000, &cur) == 1,
              "now held");
        p.delta_base_n = nd;
        p.delta_base_seq = newest;
    }
    p.candidate_gen = 0xD3;
    p.delta_off = 100;
    p.delta_len = 50;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "overlap");
    p.delta_len = 0;
    p.delta_base_n = 0;
    p.delta_base_seq = 0;
    p.candidate_gen = 0xE1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "fold blind");
    p.delta_base_n = nd;
    p.delta_base_seq = newest;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "fold");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xE1,
          "folded gen");
    /* D1: the fold keeps the folded spans' candidate_gens as len-0
     * tombstones so a late replay of one of them is a no-op. */
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX,
                                          &nd, &newest) == EFS_OK &&
              nd == 3 && ds[0].len == 0 && ds[1].len == 0 &&
              ds[2].len == 0 && ds[0].generation == 0xD1 &&
              ds[1].generation == 0xD2 && ds[2].generation == 0xD2,
          "fold left three tombstones");
    /* W17 step 3 (a): replay of a folded span is a no-op. */
    p.delta_off = 0;
    p.delta_len = 47008;
    p.candidate_gen = 0xD1;
    p.expected_gen = 0;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "replay of folded span");
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX,
                                          &nd, &newest) == EFS_OK &&
              nd == 3,
          "folded replay did not append");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xE1,
          "folded replay kept the base");
    /* W17 step 3 (b): a span after the fold attaches to the new base
     * without naming it (expected_gen is the full-image CAS only). */
    p.delta_off = 47008;
    p.delta_len = 1000;
    p.candidate_gen = 0xE2;
    p.expected_gen = 0;
    ch.checksums[0][0] = 0x33;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "span after fold");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xE1,
          "span after fold kept base E1");
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX,
                                          &nd, &newest) == EFS_OK &&
              nd == 4 && ds[3].generation == 0xE2 && ds[3].len == 1000,
          "one live span over the fold");
    /* W17 step 3 (c): overlap with that live span is STALE; a
     * tombstone's old range is not an overlap. */
    p.delta_off = 47500;
    p.delta_len = 100;
    p.candidate_gen = 0xE3;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE,
          "overlap after fold");
    p.delta_off = 10;
    p.delta_len = 100;
    p.candidate_gen = 0xE4;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK,
          "tombstone range is free");
    /* A full-image CAS after the fold must name the current base. */
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX,
                                          &nd, &newest) == EFS_OK,
          "list after fold");
    p.delta_len = 0;
    p.delta_base_n = nd;
    p.delta_base_seq = newest;
    p.candidate_gen = 0xF1;
    p.expected_gen = 0;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE,
          "full image with the wrong base");
    p.expected_gen = 0xE1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "second fold");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xF1,
          "second fold landed");
    /* D4 reclaim lag: an unconditional full image (the writer sent
     * EFS_CHUNK_BASE_UNCOND) replaces whatever base is committed and the
     * spans a truncate masked (an older content epoch). The REPORT host's
     * base and the writer's span list may both be out of date by the time
     * it applies; the same record without the flag is still refused. A
     * span of the image's epoch newer than the writer's view is another
     * writer's and refuses it (K38: the writer replays and merges). */
    p.delta_off = 200;
    p.delta_len = 100;
    p.candidate_gen = 0xF2;
    p.expected_gen = 0;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "span on F1");
    p.delta_off = 0;
    p.delta_len = 0;
    p.delta_base_n = 0;
    p.delta_base_seq = 0;
    p.expected_gen = 0xE1;            /* stale: F1 is committed */
    p.candidate_gen = 0xF3;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE &&
              efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_BASE_CAS,
          "conditional image on a stale base");
    p.unconditional = 1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE &&
              efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_FOLD_LIST,
          "unconditional image over an unseen span of its epoch");
    p.content_epoch++;                /* the image follows a truncate */
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "unconditional image");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xF3,
          "unconditional image landed");
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX,
                                          &nd, &newest) == EFS_OK,
          "list after unconditional image");
    for (uint32_t k = 0; k < nd; k++)
        CHECK(ds[k].len == 0, "no live span survives an unconditional image");
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "unconditional replay");
    p.unconditional = 0;
    p.content_epoch--;

    /* A fresh file fills the chain and refuses the next span. */
    efs_kv_mem_free(kv);
    kv = efs_kv_mem_create();
    CHECK(kv != NULL, "kv2");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init2");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "full", &ino) == EFS_OK,
          "create2");
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.new_size = 128 * 1024;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.ch = ch;
    p.delta_len = 64;
    for (i = 0; i < EFS_CHUNK_DELTA_MAX; i++) {
        p.delta_off = i * 64;
        p.candidate_gen = 0x100 + i;
        ch.checksums[0][0] = (uint8_t)i;
        p.ch = ch;
        CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "fill");
    }
    p.delta_off = EFS_CHUNK_DELTA_MAX * 64;
    p.candidate_gen = 0x1FF;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "chain full");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0,
          "full chain kept the base");
    efs_kv_mem_free(kv);
}

static void test_epoch_i22(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_chunk ch;
    struct efs_meta_pub p;
    struct efs_meta_row r;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "e", &ino)
              == EFS_OK,
          "create");
    fill_ch(&ch);
    CHECK(efs_meta_apply_epoch_fence(kv, ino) == EFS_OK, "fence");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.content_epoch == 1,
          "epoch 1");
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.new_size = 8;
    p.candidate_gen = 0xC3;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = 0;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "old epoch");
    p.content_epoch = 1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "new epoch");
    efs_kv_mem_free(kv);
}

static void test_evidence(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_chunk ch;
    struct efs_meta_pub p;
    struct efs_meta_chunk got;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "f", &ino)
              == EFS_OK,
          "create");
    fill_ch(&ch);
    ch.nodes[2] = ch.nodes[0];
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.candidate_gen = 1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_INVAL, "dup nodes");
    fill_ch(&ch);
    p.ch = ch;
    p.coding_profile_id = 99;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "bad profile");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_ERR_NOT_FOUND,
          "nothing published");
    efs_kv_mem_free(kv);
}

static const char *spread_name(efs_ino_t parent)
{
    static char buf[16];
    int i;

    for (i = 0; i < 4096; i++) {
        snprintf(buf, sizeof(buf), "n%d", i);
        if (efs_kv_dir_lane(buf) != 0 &&
            efs_kv_dentry_shard(parent, buf, EFS_META_LAYOUT_HASHED) !=
                efs_kv_inode_shard(parent))
            return buf;
    }
    return "n1";
}

/* Two HASHED names on distinct off-home dir lanes, so a collect that only
 * looked at the inode row (or only one lane) cannot fake a MAX. */
static int hashed_pair(efs_ino_t parent, char *a, char *b)
{
    uint8_t la = 0xff;
    int i;

    a[0] = b[0] = 0;
    for (i = 0; i < 8192; i++) {
        char buf[16];
        uint8_t lane;
        uint32_t sh;

        snprintf(buf, sizeof(buf), "n%d", i);
        lane = efs_kv_dir_lane(buf);
        sh = efs_kv_dentry_shard(parent, buf, EFS_META_LAYOUT_HASHED);
        if (lane == 0 || sh == efs_kv_inode_shard(parent))
            continue;
        if (la == 0xff) {
            snprintf(a, 16, "%s", buf);
            la = lane;
        } else if (lane != la) {
            snprintf(b, 16, "%s", buf);
            return 0;
        }
    }
    return -1;
}

static void test_i8_spread(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t foo = 0, bar = 0;
    struct efs_meta_dentry d;
    struct efs_meta_row r;
    const char *nm;
    int rc;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "foo",
                                     &foo) == EFS_OK,
          "foo");
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              r.layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "foo", T0) == EFS_OK, "unlink");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "foo", &d) ==
              EFS_ERR_NOT_FOUND,
          "I8 hashed wins");
    rc = efs_meta_dir_migrate_one(kv, EFS_ROOT_INO);
    CHECK(rc == EFS_OK || rc == EFS_ERR_NOT_FOUND, "migrate");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "foo", &d) ==
              EFS_ERR_NOT_FOUND,
          "no resurrect");
    nm = spread_name(EFS_ROOT_INO);
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, nm, &bar)
              == EFS_OK &&
              bar,
          "hashed create");
    CHECK((bar & 0xFFF) ==
              efs_kv_dentry_shard(EFS_ROOT_INO, nm, EFS_META_LAYOUT_HASHED),
          "co-located with dentry shard");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, nm, &d) == EFS_OK &&
              d.ino == bar,
          "lookup hashed");
    while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK, "HASHED");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, nm, &d) == EFS_OK &&
              d.ino == bar,
          "still there");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* Collects a whole directory by paging with `page` entries at a time, so the
 * same assertions cover a single-page listing and a heavily paged one. */
struct dir_list {
    char names[128][EFS_MAX_NAME];
    uint32_t n;
    uint32_t calls;
};

static int list_dir(struct efs_kv *kv, efs_ino_t dir, uint32_t page,
                    struct dir_list *l)
{
    struct efs_meta_dir_cursor cur;
    struct efs_meta_dir_ent ent[128];
    uint32_t got, i;
    int rc;

    memset(&cur, 0, sizeof(cur));
    memset(l, 0, sizeof(*l));
    if (page > 128)
        page = 128;
    while (!cur.done) {
        rc = efs_meta_apply_readdir(kv, dir, &cur, ent, page, &got);
        if (rc != EFS_OK)
            return rc;
        l->calls++;
        if (l->calls > 500)
            return EFS_ERR_IO; /* cursor is not advancing */
        for (i = 0; i < got; i++) {
            if (l->n >= 128)
                return EFS_ERR_NOMEM;
            snprintf(l->names[l->n], EFS_MAX_NAME, "%s", ent[i].name);
            l->n++;
        }
    }
    return EFS_OK;
}

static int list_has(const struct dir_list *l, const char *name)
{
    uint32_t i;

    for (i = 0; i < l->n; i++)
        if (strcmp(l->names[i], name) == 0)
            return 1;
    return 0;
}

static int list_dups(const struct dir_list *l)
{
    uint32_t i, j;

    for (i = 0; i < l->n; i++)
        for (j = i + 1; j < l->n; j++)
            if (strcmp(l->names[i], l->names[j]) == 0)
                return 1;
    return 0;
}

static void test_readdir_local(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct dir_list l;
    struct efs_meta_dir_cursor cur;
    struct efs_meta_dir_ent ent[128];
    efs_ino_t ino = 0;
    uint32_t got = 0, pages[] = { 1, 2, 3, 16 };
    char nm[32];
    int i, k;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");

    /* Empty directory: one call, no entries, and it says so. */
    memset(&cur, 0, sizeof(cur));
    CHECK(efs_meta_apply_readdir(kv, EFS_ROOT_INO, &cur, ent, 16, &got) == EFS_OK,
          "readdir empty");
    CHECK(got == 0 && cur.done, "empty and done");

    for (i = 0; i < 10; i++) {
        snprintf(nm, sizeof(nm), "f%02d", i);
        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                         nm, &ino) == EFS_OK, "create");
    }
    /* Every page size must produce the same 10 names, in key order, with no
     * duplicates — that is the whole readdir contract for one shard. */
    for (k = 0; k < (int)(sizeof(pages) / sizeof(pages[0])); k++) {
        CHECK(list_dir(kv, EFS_ROOT_INO, pages[k], &l) == EFS_OK, "list");
        CHECK(l.n == 10, "all entries");
        CHECK(!list_dups(&l), "no duplicates");
        CHECK(strcmp(l.names[0], "f00") == 0 && strcmp(l.names[9], "f09") == 0,
              "ordered");
    }
    /* Paging one at a time really pages: 10 entries cannot arrive in one call. */
    CHECK(list_dir(kv, EFS_ROOT_INO, 1, &l) == EFS_OK, "list");
    CHECK(l.calls >= 10, "paged");

    /* A name unlinked before the scan is absent; the type comes through. */
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "f05", T0) == EFS_OK, "unlink");
    CHECK(list_dir(kv, EFS_ROOT_INO, 4, &l) == EFS_OK, "list");
    CHECK(l.n == 9 && !list_has(&l, "f05"), "unlinked gone");

    memset(&cur, 0, sizeof(cur));
    CHECK(efs_meta_apply_readdir(kv, EFS_ROOT_INO, &cur, ent, 16, &got) == EFS_OK,
          "readdir");
    CHECK(got == 9 && (ent[0].d.type & S_IFMT) == S_IFREG, "dentry type");
    CHECK(ent[0].d.ino != 0, "dentry ino");

    /* A two-key budget stops before the next live entry; resuming must
     * neither skip that entry nor turn a short page into EOF. */
    memset(&cur, 0, sizeof(cur));
    unsigned bounded_total = 0, bounded_calls = 0;
    do {
        uint32_t left = 2;
        CHECK(efs_meta_apply_readdir_bounded(kv, EFS_ROOT_INO, &cur, ent,
                                             16, &got, &left) == EFS_OK,
              "bounded readdir");
        CHECK(got <= 2 && left <= 2, "key scan cap");
        bounded_total += got;
        CHECK(++bounded_calls < 20, "bounded cursor progresses");
    } while (!cur.done);
    CHECK(bounded_total == 9 && bounded_calls >= 5, "bounded listing complete");

    /* A file is not a directory. */
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "f00", &ent[0].d) == EFS_OK,
          "lookup");
    memset(&cur, 0, sizeof(cur));
    CHECK(efs_meta_apply_readdir(kv, ent[0].d.ino, &cur, ent, 16, &got) ==
              EFS_ERR_INVAL, "not a directory");
    efs_kv_mem_free(kv);
}

/* Filtered records consume the scan cap even when they emit no names. */
static void test_readdir_tombstone_budget(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dir_cursor cur = {0};
    struct efs_meta_dir_ent out[4];
    struct efs_meta_dentry tomb = {0};
    uint8_t key[EFS_KV_KEY_MAX], val[20];
    uint32_t kl, n, left;
    efs_ino_t ino;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "AO init");
    tomb.type = EFS_META_DENT_TOMBSTONE;
    CHECK(efs_meta_pack_dentry(&tomb, val, sizeof(val)) == EFS_OK, "AO tomb encoding");
    CHECK(efs_kv_key_dentry(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO,
                           "a-tomb", key, &kl) == EFS_OK &&
          efs_kv_put(kv, key, kl, val, sizeof(val)) == EFS_OK, "AO tomb key");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "z-live", &ino) == EFS_OK, "AO live");
    left = 1;
    CHECK(efs_meta_apply_readdir_bounded(kv, EFS_ROOT_INO, &cur, out, 4,
                                         &n, &left) == EFS_OK,
          "AO tomb page");
    CHECK(!n && !left && !cur.done && !strcmp(cur.name, "a-tomb"),
          "AO empty page has exact progress and never claims EOF");
    left = 1;
    CHECK(efs_meta_apply_readdir_bounded(kv, EFS_ROOT_INO, &cur, out, 4,
                                         &n, &left) == EFS_OK && n == 1 &&
          out[0].d.ino == ino && !strcmp(out[0].name, "z-live"),
          "AO resume keeps unscanned live name");
    efs_kv_mem_free(kv);
}

/* A spread directory is up to 64 ranges on 64 shards. readdir has to visit
 * the lanes the directory actually uses — including lanes the migrator
 * populated — and must not return a name twice or resurrect a deleted one. */
static void check_row_lookup(struct efs_kv *kv, const char *name)
{
    struct efs_meta_row row;
    struct efs_meta_dentry a, b;
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &row) == EFS_OK, "batch parent");
    int rc = efs_meta_apply_lookup(kv, EFS_ROOT_INO, name, &a);
    CHECK(efs_meta_apply_lookup_row_tx(kv, &row, name, NULL, NULL, &b) == rc,
          "row lookup agrees across layout transitions/tombstones");
    if (rc == EFS_OK)
        CHECK(a.ino == b.ino && a.generation == b.generation && a.type == b.type,
              "same live binding");
}

static int k628_no_txn(void *user, const struct efs_txid *t, uint32_t shard, int *decision)
{
    (void)user; (void)t; (void)shard; (void)decision;
    return EFS_ERR_BUSY;
}

static void test_readdir_spread(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct dir_list l;
    struct efs_meta_row r;
    efs_ino_t ino = 0;
    uint32_t page[] = { 1, 3, 16 };
    char nm[32];
    int i, k;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    for (i = 0; i < 12; i++) {
        snprintf(nm, sizeof(nm), "s%02d", i);
        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                         nm, &ino) == EFS_OK, "create");
    }

    check_row_lookup(kv, "s00");
    check_row_lookup(kv, "absent");
    /* SPLITTING: entries still local, plus whatever has migrated. */
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    for (k = 0; k < (int)(sizeof(page) / sizeof(page[0])); k++) {
        CHECK(list_dir(kv, EFS_ROOT_INO, page[k], &l) == EFS_OK, "list");
        check_row_lookup(kv, "s00"); check_row_lookup(kv, "s10");
        CHECK(l.n == 12, "all during SPLITTING");
        CHECK(!list_dups(&l), "no duplicates during SPLITTING");
    }

    /* Migrate a few, then check the overlap window: each name must appear
     * exactly once whether it has moved or not. */
    for (i = 0; i < 5; i++)
        CHECK(efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK, "migrate");
    for (k = 0; k < (int)(sizeof(page) / sizeof(page[0])); k++) {
        CHECK(list_dir(kv, EFS_ROOT_INO, page[k], &l) == EFS_OK, "list");
        check_row_lookup(kv, "s00"); check_row_lookup(kv, "s10");
        CHECK(l.n == 12, "all mid-migration");
        CHECK(!list_dups(&l), "no duplicates mid-migration");
    }

    /* A delete during SPLITTING writes a tombstone on the hashed side; the
     * migrator must not bring the name back and readdir must not show it. */
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "s11", T0) == EFS_OK, "unlink");
    check_row_lookup(kv, "s11");
    CHECK(list_dir(kv, EFS_ROOT_INO, 3, &l) == EFS_OK, "list");
    CHECK(l.n == 11 && !list_has(&l, "s11"), "tombstoned name hidden");
    while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK, "HASHED");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              r.layout == EFS_META_LAYOUT_HASHED, "hashed");
    { /* K628: a removed directory's lane is at epoch UINT64_MAX and is not "above the row" */
        uint8_t key[EFS_KV_KEY_MAX], was[EFS_META_LANE_BYTES], gone[EFS_META_LANE_BYTES], lane = 0;
        uint32_t kl = 0, wn = 0;
        struct efs_meta_stat dst;
        while (!(r.used_shards & (1ull << lane)))
            lane++;
        CHECK(efs_meta_capture_dir_retire_lane(kv, &r, lane, key, &kl, was, &wn, gone) == EFS_OK &&
              efs_kv_put(kv, key, kl, gone, sizeof(gone)) == EFS_OK, "retired lane");
        CHECK(efs_meta_apply_getattr(kv, EFS_ROOT_INO, k628_no_txn, NULL, &dst) == EFS_OK, "directory stat");
        CHECK((wn == EFS_TXN_ABSENT ? efs_kv_del(kv, key, kl) : efs_kv_put(kv, key, kl, was, wn)) == EFS_OK, "restore");
    }

    /* Fully hashed: the used-lane bitmap is now the only thing that tells
     * readdir where the entries are, so this is what a migrator that forgot
     * to record a lane would break. */
    for (k = 0; k < (int)(sizeof(page) / sizeof(page[0])); k++) {
        CHECK(list_dir(kv, EFS_ROOT_INO, page[k], &l) == EFS_OK, "list");
        check_row_lookup(kv, "s00"); check_row_lookup(kv, "s11");
        CHECK(l.n == 11, "all when HASHED");
        CHECK(!list_dups(&l), "no duplicates when HASHED");
        CHECK(list_has(&l, "s00") && list_has(&l, "s10"), "specific names");
        CHECK(!list_has(&l, "s11"), "deleted stays deleted");
    }
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* A big directory splits for a long time, and its listing is many pages with
 * the migrator moving names between them (W125 C7: a 1M-file `ls -f` missed
 * runs of names at the migration frontier, a different run every listing).
 * Page one entry at a time and migrate between pages: every name must be
 * listed at least once. Repeats are allowed — readdir is a weak listing and
 * the client drops repeated names — so count distinct names. */
struct seen_names {
    char names[48][EFS_MAX_NAME];
    uint32_t n;
};

static void seen_add(struct seen_names *v, const char *name)
{
    for (uint32_t i = 0; i < v->n; i++)
        if (strcmp(v->names[i], name) == 0)
            return;
    CHECK(v->n < 48, "seen capacity");
    if (v->n < 48)
        snprintf(v->names[v->n++], EFS_MAX_NAME, "%s", name);
}

/* moves_per_page names migrate after each page; finish_at > 0 completes the
 * migration and flips the directory to HASHED after that many pages. */
static uint32_t list_while_splitting(int moves_per_page, uint32_t finish_at)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dir_cursor cur;
    struct efs_meta_dir_ent ent[1];
    struct seen_names v;
    efs_ino_t ino = 0;
    uint32_t got, pages = 0;
    char nm[32];

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    for (int i = 0; i < 40; i++) {
        snprintf(nm, sizeof(nm), "f%07d", i);
        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                         nm, &ino) == EFS_OK, "create");
    }
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    /* Some lanes already hold names, as they do once a split is under way. */
    for (int i = 0; i < 8; i++)
        CHECK(efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK, "migrate");
    memset(&cur, 0, sizeof(cur));
    memset(&v, 0, sizeof(v));
    while (!cur.done && pages < 400) {
        CHECK(efs_meta_apply_readdir(kv, EFS_ROOT_INO, &cur, ent, 1, &got) ==
                  EFS_OK, "readdir page");
        pages++;
        for (uint32_t i = 0; i < got; i++)
            seen_add(&v, ent[i].name);
        for (int m = 0; m < moves_per_page; m++)
            (void)efs_meta_dir_migrate_one(kv, EFS_ROOT_INO);
        if (finish_at && pages == finish_at) {
            while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
                ;
            CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK,
                  "HASHED mid-listing");
        }
    }
    CHECK(cur.done, "listing ends");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
    return v.n;
}

static void test_readdir_concurrent_split(void)
{
    CHECK(list_while_splitting(0, 0) == 40, "static split listing");
    CHECK(list_while_splitting(1, 0) == 40, "one name migrates per page");
    CHECK(list_while_splitting(3, 0) == 40, "three names migrate per page");
    for (uint32_t at = 1; at <= 40; at += 13)
        CHECK(list_while_splitting(1, at) == 40, "split finishes mid-listing");
}

/* K48: move a name after READDIR copied its inode/bitmap, before its scan.
 * Sixty-four LOCAL entries plus 32 HASHED entries cross the 64-entry wire
 * boundary. The first LOCAL name's new lane is absent from the copied row. */
static struct {struct efs_kv *kv; const struct efs_kv_ops *ops; int fired; int local;} k48_race;
static int k48_racing_get(void *ctx,const uint8_t *key,uint32_t kl,uint8_t *value,uint32_t *vl)
{
    int rc=k48_race.ops->get(ctx,key,kl,value,vl);
    if(rc==EFS_OK && kl==11 && key[2]==EFS_KV_KIND_INODE && !k48_race.fired){
        const struct efs_kv_ops *wrapped=k48_race.kv->ops;
        k48_race.fired=1;k48_race.kv->ops=k48_race.ops;
        if(k48_race.local)CHECK(efs_meta_dir_begin_split(k48_race.kv,EFS_ROOT_INO)==EFS_OK,"K48 concurrent begin");
        CHECK(efs_meta_dir_migrate_one(k48_race.kv,EFS_ROOT_INO)==EFS_OK,"K48 concurrent move");
        k48_race.kv->ops=wrapped;
    }
    return rc;
}
/* Count reads of this parent only. The serialized apply has already
 * checked its directory row before checking for an existing name. */
static struct {
    const struct efs_kv_ops *ops;
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t len, reads;
} create_parent;

static int count_parent_get(void *ctx, const uint8_t *key, uint32_t len,
                            uint8_t *val, uint32_t *vlen)
{
    if (len == create_parent.len && !memcmp(key, create_parent.key, len))
        ++create_parent.reads;
    return create_parent.ops->get(ctx, key, len, val, vlen);
}

static void test_create_parent_once(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    CHECK(kv, "create parent store");
    if (!kv) return;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "create parent init");
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO,
                           create_parent.key, &create_parent.len) == EFS_OK,
          "create parent key");
    create_parent.ops = kv->ops;
    struct efs_kv_ops wrapped = *kv->ops;
    wrapped.get = count_parent_get;
    kv->ops = &wrapped;
    for (int exists = 0; exists <= 1; ++exists) {
        efs_ino_t ino = 0;
        create_parent.reads = 0;
        int rc = efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO,
                                            S_IFREG | 0644, "one", &ino);
        CHECK(rc == (exists ? EFS_ERR_EXIST : EFS_OK), "create name verdict");
        CHECK(create_parent.reads == 1, "one parent read per create apply");
    }
    kv->ops = create_parent.ops;
    efs_kv_mem_free(kv);
}

static void test_readdir_intra_page_split(void)
{
    for(unsigned local=0;local<2;local++)for(unsigned page=1;page<=128;page*=2){
        struct efs_kv *kv=efs_kv_mem_create();struct efs_kv_ops wrapped;
        struct dir_list list;efs_ino_t ino;char first[32],nm[32];unsigned chosen=0;
        CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"K48 init");
        for(unsigned i=0;;i++){snprintf(first,sizeof first,"a%05u",i);if(efs_kv_dir_lane(first)==1)break;}
        CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,first,&ino)==EFS_OK,"K48 first");
        for(unsigned i=0;chosen<95;i++){
            snprintf(nm,sizeof nm,"z%05u",i);if(efs_kv_dir_lane(nm)!=63)continue;
            if(chosen==63 && !local)CHECK(efs_meta_dir_begin_split(kv,EFS_ROOT_INO)==EFS_OK,"K48 split");
            CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,nm,&ino)==EFS_OK,"K48 create");chosen++;
        }
        memset(&k48_race,0,sizeof k48_race);k48_race.kv=kv;k48_race.ops=kv->ops;k48_race.local=local;
        wrapped=*kv->ops;wrapped.get=k48_racing_get;kv->ops=&wrapped;
        int rc=list_dir(kv,EFS_ROOT_INO,page,&list);
        kv->ops=k48_race.ops;
        if(rc!=EFS_OK||list.n!=96||!list_has(&list,first))fprintf(stderr,"K48 local=%u page=%u first=%s count=%u rc=%d\n",local,page,first,list.n,rc);
        CHECK(k48_race.fired,"K48 race fired");
        CHECK(rc==EFS_OK && list.n==96 && list_has(&list,first),"K48 intra-page split retains all 96 names");
        efs_kv_mem_free(kv);
    }
}

/* Dir lane 0 is the directory's own inode shard, so a lane-0 name occupies
 * the same key in both layouts. That makes it the one name for which "move
 * it to the hashed side" and "check whether the hashed side owns it" are
 * both answered by the name's own record, and getting either backwards
 * either deletes the name or hides it. One name in 64 hits this, so a test
 * that does not pick a lane-0 name on purpose only covers it by luck. */
static void test_readdir_lane0(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct dir_list l;
    struct efs_meta_row r;
    struct efs_meta_dentry d;
    efs_ino_t ino = 0;
    const char *l0 = "al", *l0b = "be";
    char nm[32];
    int i;

    CHECK(kv != NULL, "kv");
    /* State the premise, so this test reports the cause and not a symptom
     * if the lane hash or the stride construction ever changes. */
    CHECK(efs_kv_dir_lane(l0) == 0 && efs_kv_dir_lane(l0b) == 0, "lane 0 names");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_kv_dentry_shard(EFS_ROOT_INO, l0, EFS_META_LAYOUT_HASHED) ==
              efs_kv_inode_shard(EFS_ROOT_INO), "lane 0 aliases parent shard");

    /* LOCAL: the aliasing must not stop an ordinary unlink from removing the
     * only copy of the name. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     l0, &ino) == EFS_OK, "create lane0");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, l0, T0) == EFS_OK, "unlink lane0");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, l0, &d) == EFS_ERR_NOT_FOUND,
          "lane0 unlinked in LOCAL dir");
    CHECK(list_dir(kv, EFS_ROOT_INO, 16, &l) == EFS_OK && l.n == 0,
          "empty after lane0 unlink");

    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     l0, &ino) == EFS_OK, "recreate lane0");
    for (i = 0; i < 4; i++) {
        snprintf(nm, sizeof(nm), "n%02d", i);
        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                         nm, &ino) == EFS_OK, "create");
    }

    /* SPLITTING: the local pass owns lane 0's range, so the lane-0 name is
     * listed exactly once and is not mistaken for an already-migrated name. */
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    CHECK(list_dir(kv, EFS_ROOT_INO, 2, &l) == EFS_OK, "list");
    CHECK(l.n == 5 && list_has(&l, l0), "lane0 survives SPLITTING");
    CHECK(!list_dups(&l), "no duplicates");

    /* A lane-0 name created during the split registers lane 0 in the bitmap,
     * which is what would make readdir scan that range a second time. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     l0b, &ino) == EFS_OK, "create lane0 mid-split");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              (r.used_shards & 1ull) != 0, "lane 0 registered");
    CHECK(list_dir(kv, EFS_ROOT_INO, 2, &l) == EFS_OK, "list");
    CHECK(l.n == 6 && !list_dups(&l), "no duplicate local range");

    /* The migrator must leave both lane-0 names alone and still finish. */
    while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK, "HASHED");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              (r.used_shards & 1ull) != 0, "lane 0 still registered");
    CHECK(list_dir(kv, EFS_ROOT_INO, 2, &l) == EFS_OK, "list");
    CHECK(l.n == 6 && list_has(&l, l0) && list_has(&l, l0b),
          "lane0 names survive the migration");
    CHECK(!list_dups(&l), "no duplicates when HASHED");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, l0, &d) == EFS_OK,
          "lane0 still resolvable");

    /* And unlink still works once the aliased key is the hashed key. */
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, l0, T0) == EFS_OK, "unlink");
    CHECK(list_dir(kv, EFS_ROOT_INO, 3, &l) == EFS_OK, "list");
    CHECK(l.n == 5 && !list_has(&l, l0), "lane0 unlinked when HASHED");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* SETATTR mode/owner: the single-shard class. The rule that actually gets
 * broken in implementations is ctime-yes/mtime-no, so that is the assertion
 * this test exists for. */
static void test_setattr_mode_owner(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r;
    struct efs_meta_setattr sa;
    efs_ino_t ino = 0;
    uint64_t mt, ct;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "f", &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    mt = r.base_mtime;
    ct = r.base_ctime;
    CHECK(r.uid == 1000 && r.gid == 1000, "born with creator identity");

    /* chmod: permission bits change, the type does not, ctime moves, mtime
     * does not. */
    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0600;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 5, &sa) == EFS_OK, "chmod");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK((r.mode & 07777u) == 0600, "mode set");
    CHECK((r.mode & S_IFMT) == S_IFREG, "type preserved");
    CHECK(r.base_ctime == T0 + 5, "chmod moved ctime");
    CHECK(r.base_mtime == mt, "chmod left mtime alone");

    /* A mode carrying a bogus type cannot reassign the inode's type. */
    sa.mode = S_IFDIR | 0755;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 6, &sa) == EFS_OK, "chmod2");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK((r.mode & S_IFMT) == S_IFREG, "type still regular");
    CHECK((r.mode & 07777u) == 0755, "perm bits applied");

    /* chown/chgrp, independently selectable. */
    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_UID;
    sa.uid = 4242;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 7, &sa) == EFS_OK, "chown");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.uid == 4242 && r.gid == 1000, "uid only");
    CHECK((r.mode & 07777u) == 0755, "mode untouched by chown");

    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_GID;
    sa.gid = 77;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 8, &sa) == EFS_OK, "chgrp");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.uid == 4242 && r.gid == 77, "gid only");
    CHECK(r.base_mtime == mt && r.base_ctime == T0 + 8, "times");

    /* Apply is a pure function of the entry: re-applying a committed entry
     * must not move anything, and a clock that stepped backwards must not
     * drag ctime back with it. */
    sa.mask = EFS_META_SET_GID;
    sa.gid = 77;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 8, &sa) == EFS_OK, "replay");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.base_ctime == T0 + 8, "replay idempotent");
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 1, &sa) == EFS_OK, "backwards");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.base_ctime == T0 + 8, "ctime MAX-clamped");
    (void)ct;

    /* A stale inode handle is an error, not a chmod applied to whatever now
     * owns that ino. */
    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0400;
    sa.expect_gen = r.generation + 1;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 9, &sa) == EFS_ERR_STALE,
          "stale handle rejected");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK((r.mode & 07777u) == 0755, "stale attempt changed nothing");
    sa.expect_gen = r.generation;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 9, &sa) == EFS_OK, "right gen");

    /* Wrong-class and malformed calls are refused rather than half-applied. */
    memset(&sa, 0, sizeof(sa));
    sa.mask = 0x80u;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 10, &sa) == EFS_ERR_INVAL,
          "unknown mask bit");
    sa.mask = EFS_META_SET_MODE;
    CHECK(efs_meta_apply_setattr(kv, 999999, T0 + 10, &sa) == EFS_ERR_NOT_FOUND,
          "missing inode");
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 10, NULL) == EFS_ERR_INVAL,
          "null attrs");

    /* Directories take the same path. */
    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0700;
    CHECK(efs_meta_apply_setattr(kv, EFS_ROOT_INO, T0 + 11, &sa) == EFS_OK,
          "chmod dir");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "get");
    CHECK((r.mode & S_IFMT) == S_IFDIR && (r.mode & 07777u) == 0700, "dir mode");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_row_attrs(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r, p;
    struct efs_meta_attrs at;
    efs_ino_t ino = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    memset(&at, 0, sizeof(at));
    at.uid = 4242;
    at.gid = 77;
    at.now = T0 + 5;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, "a",
                                     &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.uid == 4242 && r.gid == 77, "identity from the entry");
    CHECK(r.base_mtime == T0 + 5 && r.base_ctime == T0 + 5 &&
              r.base_atime == T0 + 5, "times from the entry");
    CHECK(r.mtime_gen == 0, "no utimens yet");
    /* Adding an entry moves the containing directory's mtime and ctime. */
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &p) == EFS_OK, "root");
    CHECK(p.base_mtime == T0 + 5 && p.base_ctime == T0 + 5, "parent times");

    /* A clock that steps backwards must not move a directory's mtime back. */
    at.now = T0 + 1;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, "b",
                                     &ino) == EFS_OK, "create older");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &p) == EFS_OK, "root");
    CHECK(p.base_mtime == T0 + 5, "parent mtime is MAX-clamped");

    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "a", T0 + 9) == EFS_OK,
          "unlink");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &p) == EFS_OK, "root");
    CHECK(p.base_mtime == T0 + 9 && p.base_ctime == T0 + 9, "unlink moved times");
    efs_kv_mem_free(kv);
}

/* A coordinator over the same KV, as a real shard leader would be. */
struct coord_ctx {
    struct efs_kv *kv;
    int fail; /* the authority cannot be reached (I9) */
};

static int coord_fn(void *user, const struct efs_txid *t, uint32_t shard,
                    int *dec)
{
    struct coord_ctx *c = user;

    if (c->fail)
        return EFS_ERR_IO;
    return efs_txn_decision_get(c->kv, shard, t, dec);
}

/* D25: one logical TRUNCATE entry, classified as the host does it (the
 * stat counts only lanes at the current epoch). */
static uint64_t g_trunc_seq;
static int trunc_to(struct efs_kv *kv, efs_ino_t ino, uint64_t size)
{
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_row r;
    struct efs_meta_stat st;
    struct efs_meta_truncate_lazy t;
    uint64_t e;
    int rc = efs_meta_apply_get_inode(kv, ino, &r);

    if (rc == EFS_OK)
        rc = efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st);
    if (rc != EFS_OK)
        return rc;
    memset(&t, 0, sizeof(t));
    t.ino = ino;
    t.inode_gen = r.generation;
    t.expect_epoch = r.content_epoch;
    t.expect_base_size = r.base_size;
    t.size = size;
    t.mtime_ns = (T0 + 50) * 1000000000ull + g_trunc_seq;
    t.kind = size >= st.size && size >= r.base_size ? EFS_META_TRUNCATE_EXTEND
                                                    : EFS_META_TRUNCATE_SHRINK;
    t.q.id.client_uuid[15] = 0x7e;
    t.q.id.session_epoch = 1;
    t.q.id.seq = ++g_trunc_seq;
    t.q.ack = g_trunc_seq - 1;
    return efs_meta_apply_truncate_lazy(kv, &t, &e);
}

/* One TRUNC_SWEEP entry on one lane for the newest history entry. */
static int sweep_once(struct efs_kv *kv, efs_ino_t ino, uint8_t lane)
{
    struct efs_meta_row r;
    struct efs_fence_history h;
    int rc = efs_meta_apply_get_inode(kv, ino, &r);

    if (rc == EFS_OK)
        rc = efs_meta_get_fence_history(kv, ino, r.generation, EFS_META_FENCE_INODE, &h);
    if (rc != EFS_OK)
        return rc;
    if (!h.count)
        return EFS_ERR_INVAL;
    return efs_meta_apply_trunc_sweep(kv, ino, r.generation, lane,
                                      h.entries[h.count - 1].epoch, EFS_MIN_CHUNK_SIZE, &h);
}

/* Drive every active lane's TRUNC_SWEEP to the end of the lane for the
 * newest history entry (the KV holds every lane: one group). */
static void sweep_all(struct efs_kv *kv, efs_ino_t ino)
{
    struct efs_meta_row r;
    struct efs_fence_history h;

    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row for sweep_all");
    CHECK(efs_meta_get_fence_history(kv, ino, r.generation, EFS_META_FENCE_INODE, &h) ==
              EFS_OK && h.count, "history for sweep_all");
    for (uint8_t l = 0; l < 64; l++) {
        uint64_t target = h.entries[h.count - 1].epoch, swept = 0;
        int k;
        if (!(r.active_lanes & (1ull << l)))
            continue;
        for (k = 0; k < 1000 && swept < target; k++) {
            CHECK(efs_meta_apply_trunc_sweep(kv, ino, r.generation, l, target,
                                             EFS_MIN_CHUNK_SIZE, &h) == EFS_OK, "sweep_all");
            CHECK(efs_meta_get_lane_swept(kv, ino, r.generation, l, &swept) == EFS_OK,
                  "swept_all");
        }
        CHECK(swept >= target, "sweep_all reaches the lane end");
    }
}

struct fence_decision_race {
    struct efs_kv *kv;
    unsigned calls;
    unsigned commit_at;
};

static int fence_racing_coord(void *user, const struct efs_txid *t,
                               uint32_t shard, int *dec)
{
    struct fence_decision_race *race = user;
    if (++race->calls == race->commit_at) {
        int rc = efs_txn_decide(race->kv, shard, t, EFS_TXN_COMMIT);
        if (rc != EFS_OK)
            return rc;
    }
    return efs_txn_decision_get(race->kv, shard, t, dec);
}

static struct efs_txn_parts one_part(uint32_t s)
{
    struct efs_txn_parts p;

    memset(&p, 0, sizeof(p));
    p.n = 1;
    p.shard[0] = s;
    return p;
}

/* Prepares a committed reduction on a lane without materializing it: the
 * state a stat() must still see, because a transaction is visible at its
 * decision and the reducer runs later. */
static void commit_reduce(struct efs_kv *kv, uint8_t idb, efs_ino_t ino,
                          uint64_t gen, uint8_t lane,
                          const struct efs_txn_reduce *red, int decide)
{
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen = 0, shard = efs_kv_lane_shard(ino, lane);
    struct efs_txn_parts p = one_part(shard);
    struct efs_txid t;

    memset(&t, 0, sizeof(t));
    t.bytes[0] = idb;
    struct efs_meta_row of;
    int dir = efs_meta_apply_get_inode(kv, ino, &of) == EFS_OK && S_ISDIR(of.mode); /* its own row kind (D173) */
    CHECK((dir ? efs_kv_key_dir_lane : efs_kv_key_lane)(shard, ino, gen, lane, key, &klen) == EFS_OK, "lane key");
    CHECK(efs_txn_prepare_reduce(kv, &t, &p, key, klen, red) == EFS_OK, "prepare");
    if (decide)
        CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t,
                             EFS_TXN_COMMIT) == EFS_OK, "decide");
}

static void pub_ch(struct efs_kv *kv, efs_ino_t ino, uint32_t ci, uint64_t end,
                   uint64_t gen, uint64_t expect, uint64_t now,
                   const struct efs_meta_chunk *ch, const char *msg)
{
    struct efs_meta_pub p;
    struct efs_meta_row r;

    memset(&p, 0, sizeof(p));
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row for epoch");
    p.ino = ino;
    p.chunk_index = ci;
    p.new_size = end;
    p.expected_gen = expect;
    p.candidate_gen = gen;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = r.content_epoch; /* a live writer knows the epoch */
    p.now = now;
    p.ch = *ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, msg);
}

static void pub(struct efs_kv *kv, efs_ino_t ino, uint32_t ci, uint64_t end,
                uint64_t gen, uint64_t expect, uint64_t now, const char *msg)
{
    struct efs_meta_chunk ch;

    fill_ch(&ch);
    pub_ch(kv, ino, ci, end, gen, expect, now, &ch, msg);
}

static int utimens_at(struct efs_kv *kv, efs_ino_t ino, uint64_t now,
                      uint32_t mask, uint64_t mtime, uint64_t atime)
{
    struct efs_meta_row r;
    struct efs_meta_utimens u;
    int rc;

    rc = efs_meta_apply_get_inode(kv, ino, &r);
    if (rc != EFS_OK)
        return rc;
    memset(&u, 0, sizeof(u));
    u.mask = mask;
    u.mtime = mtime;
    u.atime = atime;
    u.expect_gen = r.generation;
    if (mask & EFS_META_SET_MTIME)
        u.mtime_gen = r.mtime_gen + 1;
    return efs_meta_apply_utimens(kv, ino, now, &u);
}

/* A row whose creating txn is COMMITted but not yet RESOLVEd on the row's
 * shard (coordinator lost its RESOLVEs; recovery is seconds away) must be
 * visible to a handler-side stat: the client already holds OK, or gets it
 * from the op-id window on the dentry shard. Sep 23 2026: `mkdir ENOENT`
 * on a directory that exists (freeze run, fcstor013). UNDECIDED stays
 * absent; ABORT stays absent; the plain apply-path read never sees it. */
static void test_stat_committed_unresolved_row(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_stat st;
    struct efs_meta_row row;
    struct efs_txid t;
    struct efs_txn_parts p;
    uint8_t key[EFS_KV_KEY_MAX], img[512];
    uint32_t klen = 0, n, coord, sh;
    efs_ino_t ino = 0;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    /* Build a real row image the simple way, then turn it back into a
     * pending intent. */
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "d",
                               &ino) == EFS_OK, "mkdir");
    sh = efs_kv_inode_shard(ino);
    CHECK(efs_kv_key_inode(sh, ino, key, &klen) == EFS_OK, "key");
    n = sizeof(img);
    CHECK(efs_kv_get(kv, key, klen, img, &n) == EFS_OK, "row image");
    CHECK(efs_kv_del(kv, key, klen) == EFS_OK, "drop row");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) ==
              EFS_ERR_NOT_FOUND, "gone");

    memset(&t, 0, sizeof(t));
    t.bytes[0] = 0x5c;
    p = one_part(sh);
    CHECK(efs_txn_prepare_excl(kv, &t, &p, key, klen, 0, EFS_TXN_PUT, img, n) ==
              EFS_OK, "intent");
    /* UNDECIDED: not visible. */
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) ==
              EFS_ERR_NOT_FOUND, "undecided absent");
    /* Authority unreachable while an intent is met: IO, never absence (I9). */
    cc.fail = 1;
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_ERR_IO,
          "no authority = IO");
    cc.fail = 0;
    /* COMMIT at the coordinator, RESOLVE still pending: visible. */
    coord = efs_txn_coordinator(&t, &p);
    CHECK(efs_txn_decide(kv, coord, &t, EFS_TXN_COMMIT) == EFS_OK, "decide");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_ERR_NOT_FOUND,
          "apply-path read still absent");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK,
          "committed unresolved row visible to stat");
    CHECK(st.ino == ino && S_ISDIR(st.mode) && st.nlink == 2, "row attrs");
    CHECK(efs_meta_apply_get_inode_tx(kv, ino, coord_fn, &cc, &row) == EFS_OK &&
              row.ino == ino, "get_inode_tx");
    CHECK(efs_meta_apply_get_inode_tx(kv, ino, NULL, NULL, &row) ==
              EFS_ERR_NOT_FOUND, "NULL coord = plain read");
    /* After RESOLVE the plain read sees it too. */
    CHECK(efs_txn_resolve(kv, &t, sh, EFS_TXN_COMMIT) == EFS_OK, "resolve");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "materialized");
    efs_kv_mem_free(kv);
}

/* K161: an apply that uses a directory as the parent of a new entry must not answer NOT_FOUND for a directory
 * whose cross-group MKDIR succeeded but whose row is still an exclusive intent here: BUSY (the client retries),
 * then the verdict once RESOLVE ran. A pending reduction or a DEL intent leaves the row readable and the create
 * unchanged (D25: reductions take no exclusive guard). */
static void k161_dir_as_intent(struct efs_kv *kv, efs_ino_t *ino, struct efs_txid *t, struct efs_txn_parts *p,
                               uint32_t *sh)
{
    uint8_t key[EFS_KV_KEY_MAX], img[512];
    uint32_t klen = 0, n = sizeof(img);

    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "d", ino) == EFS_OK, "mkdir");
    *sh = efs_kv_inode_shard(*ino);
    CHECK(efs_kv_key_inode(*sh, *ino, key, &klen) == EFS_OK, "key");
    CHECK(efs_kv_get(kv, key, klen, img, &n) == EFS_OK, "row image");
    CHECK(efs_kv_del(kv, key, klen) == EFS_OK, "drop row");
    memset(t, 0, sizeof(*t));
    t->bytes[0] = 0x61;
    *p = one_part(*sh);
    CHECK(efs_txn_prepare_excl(kv, t, p, key, klen, 0, EFS_TXN_PUT, img, n) == EFS_OK, "intent");
}

/* K161: every other use of a just-made directory as the subject of an operation: chmod, utimens, setxattr,
 * getxattr, listxattr and listing it. `want` is the answer all of them must give in the window: BUSY while the
 * directory is an intent, then OK once resolved (COMMIT) or NOT_FOUND once resolved (ABORT). */
static void k161_subject_ops(struct efs_kv *kv, efs_ino_t ino, int want)
{
    struct efs_meta_setattr sa;
    struct efs_meta_utimens ut;
    struct efs_meta_dir_cursor cur = {0};
    struct efs_meta_dir_ent ent[4];
    uint8_t buf[64];
    uint32_t got = 0, len = sizeof(buf);
    const uint8_t name[] = "user.k";
    const uint8_t val[] = "v";

    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0700;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 2, &sa) == want, "K161 chmod of a just-made directory");
    memset(&ut, 0, sizeof(ut));
    ut.mask = EFS_META_SET_ATIME;
    ut.atime = 5;
    CHECK(efs_meta_apply_utimens(kv, ino, T0 + 2, &ut) == want, "K161 utimens of a just-made directory");
    CHECK(efs_meta_apply_xattr_op(kv, ino, T0 + 2, EFS_XATTR_SET, 0, name, 6, val, 1, NULL) == want,
          "K161 setxattr on a just-made directory");
    CHECK(efs_meta_xattr_get(kv, ino, name, 6, buf, &len) == (want == EFS_OK ? EFS_OK : want),
          "K161 getxattr on a just-made directory");
    len = sizeof(buf);
    CHECK(efs_meta_xattr_list(kv, ino, buf, &len) == want, "K161 listxattr on a just-made directory");
    CHECK(efs_meta_apply_readdir(kv, ino, &cur, ent, 4, &got) == want, "K161 listing a just-made directory");
}

/* K161: apply_orphan_unlink repairs a dentry whose inode row is gone, but an inode row that is an unresolved
 * intent is not gone: BUSY (the key_busy probe runs before the plain row read). */
static void test_k161_orphan_unlink(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t;
    struct efs_txn_parts p;
    uint8_t key[EFS_KV_KEY_MAX], img[512];
    uint32_t klen = 0, n = sizeof(img), sh;
    efs_ino_t o = 0, q = 0;
    struct efs_meta_dentry dent;

    CHECK(kv != NULL && efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "o", &o) == EFS_OK, "file o");
    sh = efs_kv_inode_shard(o);
    CHECK(efs_kv_key_inode(sh, o, key, &klen) == EFS_OK, "key o");
    CHECK(efs_kv_del(kv, key, klen) == EFS_OK, "drop row of o");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "o", T0 + 1) == EFS_OK, "K161 an orphan dentry is repaired");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "o", &dent) == EFS_ERR_NOT_FOUND, "the orphan dentry is gone");

    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "q", &q) == EFS_OK, "file q");
    sh = efs_kv_inode_shard(q);
    CHECK(efs_kv_key_inode(sh, q, key, &klen) == EFS_OK, "key q");
    CHECK(efs_kv_get(kv, key, klen, img, &n) == EFS_OK, "row image q");
    CHECK(efs_kv_del(kv, key, klen) == EFS_OK, "drop row of q");
    memset(&t, 0, sizeof(t));
    t.bytes[0] = 0x71;
    p = one_part(sh);
    CHECK(efs_txn_prepare_excl(kv, &t, &p, key, klen, 0, EFS_TXN_PUT, img, n) == EFS_OK, "intent on q");
    {
        struct efs_meta_dentry rd;
        struct efs_meta_row rr;
        /* the BUSY below must come from apply_orphan_unlink's efs_txn_key_busy(inode key), not from the resolve */
        CHECK(efs_meta_apply_resolve(kv, EFS_ROOT_INO, "q", &rd, &rr) != EFS_ERR_BUSY,
              "K161 the resolve of a dentry whose row is an intent does not itself answer BUSY");
    }
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "q", T0 + 1) == EFS_ERR_BUSY,
          "K161 a dentry whose inode row is an unresolved intent is BUSY, not repaired away");
    {
        struct efs_opid_req r = {.id = {.client_uuid = {73}, .session_epoch = 1, .seq = 1}};

        /* the apply's opid probe answers UNREGISTERED before it reads the row: the session must exist */
        CHECK(efs_session_create(kv, r.id.client_uuid, 1) == EFS_OK &&
              efs_session_register(kv, r.id.client_uuid, 1, sh) == EFS_OK &&
              efs_session_establish(kv, sh, r.id.client_uuid, 1) == EFS_OK, "hold session");
        CHECK(efs_lease_hold_apply(kv, q, 1, 1, &r) == EFS_ERR_BUSY,
              "K161 an open-hold of a file whose row is an unresolved intent is BUSY, not a receipted NOT_FOUND");
    }
    efs_kv_mem_free(kv);
}

static void test_k161_parent_row_intent(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t;
    struct efs_txn_parts p;
    efs_ino_t ino = 0, f = 0, made = 0, mdir = 0;
    uint32_t sh = 0;

    CHECK(kv != NULL && efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "f", &f) == EFS_OK, "file f");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "m", &mdir) == EFS_OK, "directory m to rename");
    k161_dir_as_intent(kv, &ino, &t, &p, &sh);
    /* undecided, then COMMIT decided and not yet resolved: every use of the directory as a parent is BUSY */
    for (int decided = 0; decided < 2; decided++) {
        if (decided)
            CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, EFS_TXN_COMMIT) == EFS_OK, "decide");
        CHECK(efs_meta_apply_create_file(kv, &g_at, ino, S_IFREG | 0644, "t", &made) == EFS_ERR_BUSY,
              "K161 create in an unresolved directory is BUSY");
        CHECK(efs_meta_apply_mkdir(kv, &g_at, ino, S_IFDIR | 0755, "e", &made) == EFS_ERR_BUSY,
              "K161 mkdir in an unresolved directory is BUSY");
        CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, "f", ino, "l", T0 + 1) == EFS_ERR_BUSY,
              "K161 link into an unresolved directory is BUSY");
        CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "f", ino, "g", T0 + 1) == EFS_ERR_BUSY,
              "K161 rename into an unresolved directory is BUSY");
        CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "m", ino, "m", T0 + 1) == EFS_ERR_BUSY,
              "K161 rename of a directory into an unresolved directory is BUSY");
        k161_subject_ops(kv, ino, EFS_ERR_BUSY);
    }
    CHECK(efs_txn_resolve(kv, &t, sh, EFS_TXN_COMMIT) == EFS_OK, "resolve commit");
    CHECK(efs_meta_apply_create_file(kv, &g_at, ino, S_IFREG | 0644, "t", &made) == EFS_OK && made,
          "K161 the create succeeds once the directory is resolved");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, "f", ino, "l", T0 + 1) == EFS_OK, "link after resolve");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "m", ino, "m", T0 + 1) == EFS_OK, "directory rename after resolve");
    {
        struct efs_meta_dentry moved;
        CHECK(efs_meta_apply_lookup(kv, ino, "m", &moved) == EFS_OK && moved.ino == mdir,
              "K161 the renamed directory is in its new parent");
    }
    k161_subject_ops(kv, ino, EFS_OK);
    efs_kv_mem_free(kv);

    /* ABORT decided: BUSY until RESOLVE, then the directory is genuinely absent */
    kv = efs_kv_mem_create();
    CHECK(kv != NULL && efs_meta_apply_init(kv, T0) == EFS_OK, "init 2");
    k161_dir_as_intent(kv, &ino, &t, &p, &sh);
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, EFS_TXN_ABORT) == EFS_OK, "decide abort");
    CHECK(efs_meta_apply_create_file(kv, &g_at, ino, S_IFREG | 0644, "t", &made) == EFS_ERR_BUSY,
          "K161 create under a decided-abort intent is BUSY");
    k161_subject_ops(kv, ino, EFS_ERR_BUSY);
    CHECK(efs_txn_resolve(kv, &t, sh, EFS_TXN_ABORT) == EFS_OK, "resolve abort");
    CHECK(efs_meta_apply_create_file(kv, &g_at, ino, S_IFREG | 0644, "t", &made) == EFS_ERR_NOT_FOUND,
          "K161 a directory whose mkdir aborted is NOT_FOUND once resolved");
    k161_subject_ops(kv, ino, EFS_ERR_NOT_FOUND);
    efs_kv_mem_free(kv);

    /* a pending reduction on the parent row leaves the create unchanged; a committed rmdir DEL intent leaves the parent read OK */
    kv = efs_kv_mem_create();
    CHECK(kv != NULL && efs_meta_apply_init(kv, T0) == EFS_OK, "init 3");
    {
        uint8_t key[EFS_KV_KEY_MAX];
        uint32_t klen = 0;
        struct efs_txn_ino_delta delta;
        struct efs_meta_row prow;
        uint64_t ver = 0;

        CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "d", &ino) == EFS_OK, "mkdir d");
        sh = efs_kv_inode_shard(ino);
        CHECK(efs_kv_key_inode(sh, ino, key, &klen) == EFS_OK, "key");
        memset(&t, 0, sizeof(t));
        t.bytes[0] = 0x62;
        p = one_part(sh);
        memset(&delta, 0, sizeof(delta));
        delta.d_nlink = 1;
        delta.d_nents = 1;
        CHECK(efs_txn_prepare_ino_delta(kv, &t, &p, key, klen, &delta) == EFS_OK, "reduce prep");
        CHECK(efs_meta_apply_create_file(kv, &g_at, ino, S_IFREG | 0644, "a", &made) == EFS_OK && made,
              "K161 a pending reduction on the parent does not make a create BUSY");
        CHECK(efs_txn_drop(kv, &t, sh) == EFS_OK, "drop reduce");
        t.bytes[0] = 0x63;
        CHECK(efs_txn_ver_get(kv, key, klen, &ver) == EFS_OK, "ver");
        CHECK(efs_txn_prepare_excl(kv, &t, &p, key, klen, ver, EFS_TXN_DEL, NULL, 0) == EFS_OK, "DEL intent");
        CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, EFS_TXN_COMMIT) == EFS_OK, "decide del");
        /* The reader only: whether a create may land under a directory whose rmdir is decided is the rmdir
         * guard's question and is not changed here, so no create is asserted. The row exists, so the probe must
         * not run: the answer is the plain read's OK, never a BUSY from the intent. */
        CHECK(efs_meta_apply_get_parent_row(kv, ino, &prow) == EFS_OK,
              "K161 a committed rmdir DEL intent on an existing row: the parent read is OK, never BUSY");
    }
    efs_kv_mem_free(kv);
}

/* K165: the rename's pin of a leased victim is an exclusive PUT of the row folded by efs_txn_ino_fold; after the
 * resolve the row and its version sidecar must equal the ones a REDUCE_INO of the same delta leaves, byte for byte
 * (nlink 1 and the clamp at 0, ctime lower, equal and higher than the row's). */
static void test_k165_ino_fold_exact(void)
{
    static const uint64_t dctime[3] = {1, 0, ~0ull}; /* 0: the row's own ctime; ~0: replaced by row ctime + 1000 */
    for (int nl = 0; nl < 2; nl++) {
        for (int ci = 0; ci < 3; ci++) {
            uint8_t rows[2][EFS_META_INO_BYTES], key[EFS_KV_KEY_MAX], packed[EFS_META_INO_BYTES];
            uint64_t vers[2] = {0, 0};
            struct efs_txn_ino_delta delta;
            struct efs_meta_row row;
            efs_ino_t ino = 0;
            uint32_t klen = 0, sh, n;

            for (int mode = 0; mode < 2; mode++) {
                struct efs_kv *kv = efs_kv_mem_create();
                struct efs_txid t;
                struct efs_txn_parts p;
                efs_ino_t made = 0;

                CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "k165 init");
                CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "f", &made) == EFS_OK && made,
                      "k165 create");
                ino = made;
                CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "k165 row");
                if (nl) {
                    row.nlink = 0; /* the clamp: nlink stays 0 */
                    CHECK(efs_meta_pack_inode(&row, packed, sizeof(packed)) == EFS_OK, "k165 pack");
                    sh = efs_kv_inode_shard(ino);
                    CHECK(efs_kv_key_inode(sh, ino, key, &klen) == EFS_OK, "k165 key0");
                    CHECK(efs_kv_put(kv, key, klen, packed, sizeof(packed)) == EFS_OK, "k165 put0");
                }
                sh = efs_kv_inode_shard(ino);
                CHECK(efs_kv_key_inode(sh, ino, key, &klen) == EFS_OK, "k165 key");
                CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "k165 row2");
                memset(&delta, 0, sizeof(delta));
                delta.d_nlink = -1;
                delta.max_ctime = dctime[ci] == ~0ull ? row.base_ctime + 1000 : dctime[ci] ? dctime[ci] : row.base_ctime;
                CHECK(efs_meta_pack_inode(&row, packed, sizeof(packed)) == EFS_OK, "k165 pack2");
                memset(&t, 0, sizeof(t));
                t.bytes[0] = (uint8_t)(0x65 + mode);
                p = one_part(sh);
                if (mode == 0) {
                    CHECK(efs_txn_prepare_ino_delta(kv, &t, &p, key, klen, &delta) == EFS_OK, "k165 reduce");
                } else {
                    struct efs_meta_row f = row;
                    uint8_t img[EFS_META_INO_BYTES];

                    efs_txn_ino_fold(&f, &delta);
                    CHECK(efs_meta_pack_inode(&f, img, sizeof(img)) == EFS_OK, "k165 pack fold");
                    CHECK(efs_txn_prepare_excl_value(kv, &t, &p, key, klen, packed, sizeof(packed), EFS_TXN_PUT,
                                                     img, sizeof(img)) == EFS_OK, "k165 excl value");
                }
                CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t, EFS_TXN_COMMIT) == EFS_OK, "k165 decide");
                CHECK(efs_txn_resolve(kv, &t, sh, EFS_TXN_COMMIT) == EFS_OK, "k165 resolve");
                n = sizeof(rows[mode]);
                CHECK(efs_kv_get(kv, key, klen, rows[mode], &n) == EFS_OK && n == EFS_META_INO_BYTES, "k165 read");
                CHECK(efs_txn_ver_get(kv, key, klen, &vers[mode]) == EFS_OK, "k165 ver");
                {
                    /* absolute: both sides share efs_txn_ino_fold, so a mutated fold would still agree with itself */
                    struct efs_meta_row got;
                    uint64_t want_ctime = delta.max_ctime > row.base_ctime ? delta.max_ctime : row.base_ctime;

                    CHECK(efs_meta_unpack_inode(rows[mode], EFS_META_INO_BYTES, &got) == EFS_OK, "k165 unpack");
                    CHECK(got.nlink == (row.nlink ? row.nlink - 1u : 0u), "K165 the fold takes nlink down by one and stops at 0");
                    CHECK(got.base_ctime == want_ctime, "K165 the fold raises ctime to the delta's and never lowers it");
                }
                efs_kv_mem_free(kv);
            }
            CHECK(!memcmp(rows[0], rows[1], EFS_META_INO_BYTES),
                  "K165 the exclusive PUT of the folded row equals the REDUCE_INO result byte for byte");
            CHECK(vers[0] == vers[1], "K165 the PUT resolve bumps the version sidecar as the reduce does");
        }
    }
}

/* Same window, on the dentry. rmdir lookup of a name whose creating txn
 * is COMMITted but not yet RESOLVEd must see the dentry; a plain lookup
 * must not. Sep 23 freeze: d-fcstor011-1-22 existed, rmdir returned
 * ENOENT. */
static void test_lookup_committed_unresolved_dentry(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_dentry dent;
    struct efs_meta_row root, row;
    struct efs_txid t;
    struct efs_txn_parts p;
    uint8_t key[EFS_KV_KEY_MAX], img[512];
    uint32_t klen = 0, n, sh, coord;
    efs_ino_t ino = 0;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "c",
                               &ino) == EFS_OK, "mkdir");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &root) == EFS_OK, "root");
    sh = root.layout == EFS_META_LAYOUT_LOCAL
             ? efs_kv_inode_shard(EFS_ROOT_INO)
             : efs_kv_dentry_shard(EFS_ROOT_INO, "c", EFS_META_LAYOUT_HASHED);
    CHECK(efs_kv_key_dentry(sh, EFS_ROOT_INO, "c", key, &klen) == EFS_OK, "key");
    n = sizeof(img);
    CHECK(efs_kv_get(kv, key, klen, img, &n) == EFS_OK, "dentry image");
    CHECK(efs_kv_del(kv, key, klen) == EFS_OK, "drop dentry");
    CHECK(efs_meta_apply_lookup_tx(kv, EFS_ROOT_INO, "c", coord_fn, &cc,
                                   &dent) == EFS_ERR_NOT_FOUND, "gone");

    memset(&t, 0, sizeof(t));
    t.bytes[0] = 0x5d;
    p = one_part(sh);
    CHECK(efs_txn_prepare_excl(kv, &t, &p, key, klen, 0, EFS_TXN_PUT, img, n) ==
              EFS_OK, "intent");
    CHECK(efs_meta_apply_lookup_tx(kv, EFS_ROOT_INO, "c", coord_fn, &cc,
                                   &dent) == EFS_ERR_NOT_FOUND, "undecided absent");
    CHECK(efs_meta_apply_lookup_row_tx(kv, &root, "c", coord_fn, &cc, &dent) ==
              EFS_ERR_NOT_FOUND, "batch undecided absent");
    cc.fail = 1;
    CHECK(efs_meta_apply_lookup_tx(kv, EFS_ROOT_INO, "c", coord_fn, &cc,
                                   &dent) == EFS_ERR_IO, "no authority = IO");
    CHECK(efs_meta_apply_lookup_row_tx(kv, &root, "c", coord_fn, &cc, &dent) ==
              EFS_ERR_IO, "batch no authority = IO");
    cc.fail = 0;
    coord = efs_txn_coordinator(&t, &p);
    CHECK(efs_txn_decide(kv, coord, &t, EFS_TXN_COMMIT) == EFS_OK, "decide");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "c", &dent) ==
              EFS_ERR_NOT_FOUND, "plain lookup still absent");
    CHECK(efs_meta_apply_lookup_tx(kv, EFS_ROOT_INO, "c", coord_fn, &cc,
                                   &dent) == EFS_OK && dent.ino == ino,
          "committed unresolved dentry visible");
    CHECK(efs_meta_apply_lookup_row_tx(kv, &root, "c", coord_fn, &cc, &dent) ==
              EFS_OK && dent.ino == ino, "batch committed unresolved visible");
    /* A materialized-only listing loses the same committed name that lookup
     * sees. Migration can leave precisely this cut after source RESOLVE. */
    struct efs_meta_dir_cursor dc = {0};
    struct efs_meta_dir_ent de[4];
    uint32_t dn = 0, budget = 64;
    CHECK(efs_meta_apply_readdir(kv, EFS_ROOT_INO, &dc, de, 4, &dn) == EFS_OK &&
              dn == 0, "reproduce materialized-only listing omission");
    memset(&dc, 0, sizeof(dc));
    CHECK(efs_meta_apply_readdir_tx_bounded(kv, EFS_ROOT_INO, &dc, de, 4, &dn,
              &budget, coord_fn, &cc) == EFS_OK && dn == 1 &&
              !strcmp(de[0].name, "c") && de[0].d.ino == ino && dc.done,
          "listing includes committed unresolved dentry");
    n = sizeof(img);
    CHECK(efs_kv_get(kv, key, klen, img, &n) == EFS_ERR_NOT_FOUND,
          "listing does not resolve or materialize intents");

    CHECK(efs_meta_apply_resolve_tx(kv, EFS_ROOT_INO, "c", coord_fn, &cc, &dent,
                                    &row) == EFS_OK && row.ino == ino,
          "resolve sees the row");
    CHECK(efs_txn_resolve(kv, &t, sh, EFS_TXN_COMMIT) == EFS_OK, "resolve");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "c", &dent) == EFS_OK &&
              dent.ino == ino, "materialized");
    efs_kv_mem_free(kv);
}

static void check_rename_lookup(struct coord_ctx *cc, efs_ino_t dir,
                                const char *name, efs_ino_t ino, int rc)
{
    struct efs_meta_dentry d;

    CHECK(efs_meta_apply_lookup_tx(cc->kv, dir, name, coord_fn, cc, &d) == rc &&
              (rc != EFS_OK || d.ino == ino), name);
}

static void check_rename_listing(struct coord_ctx *cc, efs_ino_t dir,
                                 const char *name, efs_ino_t ino, int rc)
{
    struct efs_meta_dir_cursor cur = {0};
    struct efs_meta_dir_ent entries[4];
    uint32_t n = 0, budget = 64;

    CHECK(efs_meta_apply_readdir_tx_bounded(cc->kv, dir, &cur, entries, 4,
              &n, &budget, coord_fn, cc) == (rc == EFS_ERR_NOT_FOUND ? EFS_OK : rc),
          name);
    if (rc != EFS_ERR_IO) {
        CHECK(cur.done && n == (rc == EFS_OK ? 1U : 0U), name);
        if (n)
            CHECK(!strcmp(entries[0].name, name) && entries[0].d.ino == ino, name);
    }
}

/* Model the rename's exact-value dentry DEL and PUT under one decision.
 * Neither participant is resolved, so the source still exists in the KV. */
static void check_unresolved_rename(
    void (*read_name)(struct coord_ctx *, efs_ino_t, const char *, efs_ino_t, int),
    int decision, int replace)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc = {.kv = kv};
    struct efs_txid t = {{0x5e}};
    struct efs_txn_parts parts = {.n = 1};
    struct efs_meta_dentry d;
    efs_ino_t src, dst, ino, victim = 0;
    uint8_t oldkey[EFS_KV_KEY_MAX], newkey[EFS_KV_KEY_MAX];
    uint8_t image[EFS_META_DENT_BYTES], prior[EFS_META_DENT_BYTES], raw[EFS_META_DENT_BYTES];
    uint32_t oldlen, newlen, dst_shard, prior_len = EFS_TXN_ABSENT;
    uint32_t raw_len = sizeof(raw);
    int prior_rc = replace ? EFS_OK : EFS_ERR_NOT_FOUND;

    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "init rename");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755,
                              "src", &src) == EFS_OK, "source directory");
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755,
                              "dst", &dst) == EFS_OK, "destination directory");
    CHECK(efs_meta_apply_create_file(kv, &g_at, src, S_IFREG | 0644,
                                    "old", &ino) == EFS_OK, "source file");
    CHECK(efs_meta_apply_lookup(kv, src, "old", &d) == EFS_OK &&
              d.ino == ino && efs_meta_pack_dentry(&d, image, sizeof(image)) == EFS_OK,
          "capture source dentry");
    parts.shard[0] = efs_kv_inode_shard(src);
    dst_shard = efs_kv_inode_shard(dst);
    if (dst_shard != parts.shard[0])
        parts.shard[parts.n++] = dst_shard;
    CHECK(efs_kv_key_dentry(parts.shard[0], src, "old", oldkey, &oldlen) == EFS_OK &&
              efs_kv_key_dentry(dst_shard, dst, "new", newkey, &newlen) == EFS_OK,
          "rename dentry keys");
    if (replace) {
        CHECK(efs_meta_apply_create_file(kv, &g_at, dst, S_IFREG | 0644,
                                        "new", &victim) == EFS_OK && victim != ino,
              "distinct destination file");
        prior_len = sizeof(prior);
        CHECK(efs_kv_get(kv, newkey, newlen, prior, &prior_len) == EFS_OK &&
                  prior_len == sizeof(prior), "capture destination dentry");
    }
    CHECK(efs_txn_prepare_excl_value(kv, &t, &parts, oldkey, oldlen, image,
                                    sizeof(image), EFS_TXN_DEL, NULL, 0) == EFS_OK &&
              efs_txn_prepare_excl_value(kv, &t, &parts, newkey, newlen,
                                        replace ? prior : NULL, prior_len, EFS_TXN_PUT, image,
                                        sizeof(image)) == EFS_OK,
          "prepare both rename participants");
    read_name(&cc, src, "old", ino, EFS_OK);
    read_name(&cc, dst, "new", victim, prior_rc);

    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &parts), &t, decision) == EFS_OK,
          "decide without resolving either participant");
    read_name(&cc, src, "old", ino, decision == EFS_TXN_COMMIT ? EFS_ERR_NOT_FOUND : EFS_OK);
    read_name(&cc, dst, "new", decision == EFS_TXN_COMMIT ? ino : victim,
              decision == EFS_TXN_COMMIT ? EFS_OK : prior_rc);
    cc.fail = 1;
    read_name(&cc, src, "old", ino, EFS_ERR_IO);
    read_name(&cc, dst, "new", ino, EFS_ERR_IO);

    CHECK(efs_meta_apply_lookup(kv, src, "old", &d) == EFS_OK && d.ino == ino,
          "source dentry remains materialized");
    CHECK(efs_kv_get(kv, newkey, newlen, raw, &raw_len) == prior_rc &&
              (!replace || (raw_len == prior_len && !memcmp(raw, prior, raw_len))),
          "raw destination dentry unchanged");
    efs_kv_mem_free(kv);
}

static void test_lookup_committed_unresolved_rename(void)
{
    for (int replace = 0; replace <= 1; ++replace) {
        check_unresolved_rename(check_rename_lookup, EFS_TXN_COMMIT, replace);
        check_unresolved_rename(check_rename_lookup, EFS_TXN_ABORT, replace);
    }
}

static void test_readdir_committed_unresolved_rename(void)
{
    for (int replace = 0; replace <= 1; ++replace) {
        check_unresolved_rename(check_rename_listing, EFS_TXN_COMMIT, replace);
        check_unresolved_rename(check_rename_listing, EFS_TXN_ABORT, replace);
    }
}

/* Cross-group migration has independently materialized participants. Cover
 * both source-first (committed PUT still an intent) and destination-first
 * (first-use bitmap still absent), without another write to repair the cut. */
static void test_readdir_migration_participant_cuts(void)
{
    for (unsigned source_first = 0; source_first < 2; ++source_first) {
        struct efs_kv *kv = efs_kv_mem_create();
        struct coord_ctx cc = {.kv = kv};
        struct efs_meta_row row;
        struct efs_meta_dir_cursor cur = {0};
        struct efs_meta_dir_ent out[4];
        struct efs_txid tx = {{0x78}};
        struct efs_txn_parts parts = {0};
        uint8_t loc[EFS_KV_KEY_MAX], dst[EFS_KV_KEY_MAX], ik[EFS_KV_KEY_MAX];
        uint8_t img[EFS_META_DENT_BYTES], iv[EFS_META_INO_BYTES];
        uint32_t ll, dl, il, len = sizeof(img), n, budget = 1024;
        uint64_t lv, dv;
        efs_ino_t ino;
        CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "migration init");
        const char *name = spread_name(EFS_ROOT_INO);
        uint32_t psh = efs_kv_inode_shard(EFS_ROOT_INO);
        uint32_t hsh = efs_kv_dentry_shard(EFS_ROOT_INO, name, EFS_META_LAYOUT_HASHED);
        CHECK(psh != hsh, "distinct migration participants");
        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                        name, &ino) == EFS_OK, "stable name");
        CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "begin split");
        CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &row) == EFS_OK, "row");
        if (source_first) {
            /* An already-used destination makes K48's bitmap cut unchanged. */
            row.used_shards |= 1ULL << efs_kv_dir_lane(name);
            CHECK(efs_kv_key_inode(psh, EFS_ROOT_INO, ik, &il) == EFS_OK &&
                  efs_meta_pack_inode(&row, iv, sizeof(iv)) == EFS_OK &&
                  efs_kv_put(kv, ik, il, iv, sizeof(iv)) == EFS_OK, "used lane");
        }
        CHECK(efs_kv_key_dentry(psh, EFS_ROOT_INO, name, loc, &ll) == EFS_OK &&
              efs_kv_key_dentry(hsh, EFS_ROOT_INO, name, dst, &dl) == EFS_OK,
              "migration keys");
        if (!source_first) {
            struct efs_meta_dentry tomb = {
                .generation = row.layout_epoch, .type = EFS_META_DENT_TOMBSTONE,
            };
            uint32_t page_budget = 8;
            CHECK(!(row.used_shards & (1ULL << efs_kv_dir_lane(name))),
                  "destination lane is not yet registered");
            CHECK(efs_meta_pack_dentry(&tomb, img, sizeof(img)) == EFS_OK &&
                  efs_kv_put(kv, dst, dl, img, sizeof(img)) == EFS_OK,
                  "install hashed tombstone over the local name");
            CHECK(efs_meta_apply_readdir_tx_bounded(kv, EFS_ROOT_INO, &cur, out, 1,
                      &n, &page_budget, coord_fn, &cc) == EFS_OK && !n && cur.done,
                  "hashed tombstone hides the local name before lane registration");

            struct efs_txid tomb_tx = {{0x79}};
            struct efs_txn_parts tomb_parts = one_part(hsh);
            struct efs_meta_dentry found;
            uint8_t live[EFS_META_DENT_BYTES], raw[EFS_META_DENT_BYTES];
            uint32_t live_len = sizeof(live), raw_len = sizeof(raw);
            CHECK(efs_kv_get(kv, loc, ll, live, &live_len) == EFS_OK &&
                  efs_kv_put(kv, dst, dl, live, live_len) == EFS_OK &&
                  efs_txn_ver_get(kv, dst, dl, &dv) == EFS_OK,
                  "store a live hashed row alongside the stale local row");
            CHECK(efs_txn_prepare_excl(kv, &tomb_tx, &tomb_parts, dst, dl, dv,
                      EFS_TXN_PUT, img, sizeof(img)) == EFS_OK &&
                  efs_txn_decide(kv, hsh, &tomb_tx, EFS_TXN_COMMIT) == EFS_OK,
                  "commit hashed tombstone without resolving it");
            memset(&cur, 0, sizeof(cur));
            page_budget = 8;
            CHECK(efs_meta_apply_readdir_tx_bounded(kv, EFS_ROOT_INO, &cur, out, 1,
                      &n, &page_budget, coord_fn, &cc) == EFS_OK && !n && cur.done,
                  "committed hashed tombstone hides both live base rows in listing");
            CHECK(efs_meta_apply_lookup_tx(kv, EFS_ROOT_INO, name, coord_fn, &cc,
                      &found) == EFS_ERR_NOT_FOUND,
                  "committed hashed tombstone hides both live base rows in lookup");
            CHECK(efs_kv_get(kv, loc, ll, raw, &raw_len) == EFS_OK &&
                  raw_len == live_len && !memcmp(raw, live, live_len),
                  "tombstone reads preserve the stale local bytes");
            raw_len = sizeof(raw);
            CHECK(efs_kv_get(kv, dst, dl, raw, &raw_len) == EFS_OK &&
                  raw_len == live_len && !memcmp(raw, live, live_len) &&
                  efs_txn_key_exclusive(kv, dst, dl) == EFS_ERR_BUSY,
                  "tombstone reads preserve the hashed live bytes and its intent");
            CHECK(efs_txn_resolve(kv, &tomb_tx, hsh, EFS_TXN_COMMIT) == EFS_OK,
                  "resolve the tested tombstone before setting up the move");
            CHECK(efs_kv_del(kv, dst, dl) == EFS_OK, "reset destination for migration");
            memset(&cur, 0, sizeof(cur));
        }
        CHECK(efs_kv_get(kv, loc, ll, img, &len) == EFS_OK &&
              efs_txn_ver_get(kv, loc, ll, &lv) == EFS_OK &&
              efs_txn_ver_get(kv, dst, dl, &dv) == EFS_OK, "capture source");
        parts.n = 2;
        parts.shard[0] = psh < hsh ? psh : hsh;
        parts.shard[1] = psh < hsh ? hsh : psh;
        CHECK(efs_txn_prepare_excl(kv, &tx, &parts, loc, ll, lv, EFS_TXN_DEL,
                                  NULL, 0) == EFS_OK &&
              efs_txn_prepare_excl(kv, &tx, &parts, dst, dl, dv, EFS_TXN_PUT,
                                  img, len) == EFS_OK, "prepare move");
        CHECK(efs_txn_decide(kv, efs_txn_coordinator(&tx, &parts), &tx,
                            EFS_TXN_COMMIT) == EFS_OK, "commit move");
        uint32_t listed = 0;
        for (unsigned page = 0; page < 4 && !cur.done; ++page) {
            uint32_t page_budget = 6;
            int rc = efs_meta_apply_readdir_tx_bounded(kv, EFS_ROOT_INO, &cur,
                         out, 1, &n, &page_budget, coord_fn, &cc);
            CHECK(rc == EFS_OK, "read page before either participant resolves");
            if (rc != EFS_OK)
                break;
            if (n)
                CHECK(n == 1 && !strcmp(out[0].name, name) && out[0].d.ino == ino,
                      "committed migration preserves the name and inode");
            listed += n;
        }
        CHECK(cur.done && listed == 1,
              "committed migration lists exactly once before either resolve");
        uint8_t stored[EFS_META_DENT_BYTES];
        uint32_t stored_len = sizeof(stored);
        CHECK(efs_kv_get(kv, loc, ll, stored, &stored_len) == EFS_OK &&
              stored_len == len && !memcmp(stored, img, len),
              "listing does not delete or rewrite the local base");
        stored_len = sizeof(stored);
        CHECK(efs_kv_get(kv, dst, dl, stored, &stored_len) == EFS_ERR_NOT_FOUND &&
              efs_txn_key_exclusive(kv, loc, ll) == EFS_ERR_BUSY &&
              efs_txn_key_exclusive(kv, dst, dl) == EFS_ERR_BUSY,
              "listing does not materialize the hashed base or resolve either intent");
        memset(&cur, 0, sizeof(cur));
        CHECK(efs_txn_resolve(kv, &tx, source_first ? psh : hsh,
                             EFS_TXN_COMMIT) == EFS_OK, "resolve only one side");
        if (source_first) {
            CHECK(efs_meta_apply_readdir(kv, EFS_ROOT_INO, &cur, out, 4, &n) ==
                      EFS_OK && !n, "reproduce stable migration omission");
            memset(&cur, 0, sizeof(cur));
        }
        CHECK(efs_meta_apply_readdir_tx_bounded(kv, EFS_ROOT_INO, &cur, out, 4,
                  &n, &budget, coord_fn, &cc) == EFS_OK && n == 1 && cur.done &&
                  !strcmp(out[0].name, name) && out[0].d.ino == ino,
              "stable name survives either participant cut");
        len = sizeof(img);
        CHECK(efs_kv_get(kv, source_first ? dst : loc, source_first ? dl : ll,
                         img, &len) == (source_first ? EFS_ERR_NOT_FOUND : EFS_OK),
              "listing leaves unresolved participant unchanged");
        efs_kv_mem_free(kv);
    }
}

/* The intent stream fills before the base stream. An invisible intent is
 * progress, not permission to jump the cursor to a later base name. */
static void check_readdir_intent_frontier(struct efs_kv *kv, int lsm)
{
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_dir_cursor cur = {0};
    struct efs_meta_dir_ent out[1];
    struct efs_meta_row root;
    efs_ino_t ino;
    uint8_t key[EFS_KV_KEY_MAX], img[512];
    uint32_t kl, vl, sh, n, budget;
    struct efs_txid tx[2] = {{{0}}};
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init frontier");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &root) == EFS_OK, "root");
    sh = efs_kv_inode_shard(EFS_ROOT_INO);
    struct efs_txn_parts parts = one_part(sh);
    if (lsm) {
        CHECK(efs_kv_lsm_apply_begin(kv) == EFS_OK, "begin staged view");
        CHECK(efs_kv_lsm_dir_revision(kv, sh) == UINT64_MAX, "staged view never reused");
        CHECK(efs_kv_lsm_apply_end(kv, NULL) == EFS_OK, "end staged view");
    }
    uint64_t rev = efs_kv_lsm_dir_revision(kv, sh);
    CHECK((rev != UINT64_MAX) == lsm, "only LSM proves a stable page");
    const char *names[] = {"a", "b", "z"};
    for (unsigned i = 0; i < 3; ++i) {
        CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755,
                                  names[i], &ino) == EFS_OK, "make frontier name");
        if (i == 2) break;
        CHECK(efs_kv_key_dentry(sh, EFS_ROOT_INO, names[i], key, &kl) == EFS_OK, "key");
        vl = sizeof(img);
        CHECK(efs_kv_get(kv, key, kl, img, &vl) == EFS_OK, "image");
        CHECK(efs_kv_del(kv, key, kl) == EFS_OK, "remove base");
        if (lsm) {
            uint64_t next = efs_kv_lsm_dir_revision(kv, sh);
            CHECK(next > rev && next != UINT64_MAX, "base write advances page revision");
            rev = next;
        }
        tx[i].bytes[0] = 0x70 + i;
        CHECK(efs_txn_prepare_excl(kv, &tx[i], &parts, key, kl, 0, EFS_TXN_PUT,
                                  img, vl) == EFS_OK, "prepare frontier");
        if (lsm) {
            uint64_t next = efs_kv_lsm_dir_revision(kv, sh);
            CHECK(next > rev && next != UINT64_MAX, "intent advances page revision");
            rev = next;
        }
        if (i == 1)
            CHECK(efs_txn_decide(kv, efs_txn_coordinator(&tx[i], &parts), &tx[i],
                                EFS_TXN_COMMIT) == EFS_OK, "commit b");
    }
    budget = 6;
    CHECK(efs_meta_apply_readdir_tx_bounded(kv, EFS_ROOT_INO, &cur, out, 1, &n,
              &budget, coord_fn, &cc) == EFS_OK && n == 0 && !cur.done &&
              !strcmp(cur.name, "a"), "invisible intent advances only to frontier");
    budget = 6;
    CHECK(efs_meta_apply_readdir_tx_bounded(kv, EFS_ROOT_INO, &cur, out, 1, &n,
              &budget, coord_fn, &cc) == EFS_OK && n == 1 &&
              !strcmp(out[0].name, "b"), "committed intent not skipped");
    budget = 6;
    CHECK(efs_meta_apply_readdir_tx_bounded(kv, EFS_ROOT_INO, &cur, out, 1, &n,
              &budget, coord_fn, &cc) == EFS_OK && n == 1 &&
              !strcmp(out[0].name, "z") && out[0].d.ino == ino && cur.done,
          "base stream not skipped");
}

static void test_readdir_intent_frontier(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    check_readdir_intent_frontier(kv, 0);
    efs_kv_mem_free(kv);
    char dir[EFS_TEST_PATH];
    efs_test_path(dir, sizeof(dir), "efs-readdir-cut-XXXXXX");
    CHECK(efs_test_mkdtemp(dir) != NULL, "readdir store dir");
    struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_NOSYNC, 0, 4, 0};
    kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(kv != NULL, "readdir store");
    if (!kv) return;
    check_readdir_intent_frontier(kv, 1);
    efs_kv_lsm_close(kv);
}

/* The owner is notified only for an existing stored value rejected by a
 * typed decoder. Exercise the shared serve readers, including scan callbacks. */
static unsigned damaged_calls;
static uint8_t damaged_key[EFS_KV_KEY_MAX];
static uint32_t damaged_len;
static int damaged_decode(void *ctx, const uint8_t *key, uint32_t len)
{
    (void)ctx;
    damaged_calls++;
    damaged_len = len;
    memcpy(damaged_key, key, len);
    return EFS_ERR_NOT_PRIMARY;
}

static void test_stored_decode_owner(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc = {.kv = kv};
    const struct efs_kv_ops *original = kv->ops;
    struct efs_kv_ops owned = *original;
    uint8_t key[EFS_KV_KEY_MAX], saved[EFS_META_INO_BYTES], bad[16] = {0};
    uint32_t kl, n = sizeof(saved), got;
    struct efs_meta_row row;
    struct efs_meta_dentry dent;
    struct efs_meta_stat st;
    struct efs_meta_dir_cursor cur = {0};
    struct efs_meta_dir_ent ent[4];
    efs_ino_t child = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "decode init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO,
          S_IFREG | 0644, "bad", &child) == EFS_OK, "decode child");
    owned.decode_error = damaged_decode;
    kv->ops = &owned;
    damaged_calls = 0;
    CHECK(efs_meta_apply_get_inode(kv, child, &row) == EFS_OK && !damaged_calls,
          "valid stored row does not notify");
    CHECK(efs_meta_unpack_inode(bad, sizeof(bad), &row) == EFS_ERR_PROTO && !damaged_calls,
          "pure wire decoder has no store side effect");
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO, key, &kl) == EFS_OK,
          "root key");
    CHECK(efs_kv_get(kv, key, kl, saved, &n) == EFS_OK, "save root");
    CHECK(efs_kv_put(kv, key, kl, bad, sizeof(bad)) == EFS_OK, "damage root");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &row) == EFS_ERR_NOT_PRIMARY,
          "inode decoder redirects");
    CHECK(efs_meta_apply_getattr(kv, EFS_ROOT_INO, coord_fn, &cc, &st) == EFS_ERR_NOT_PRIMARY,
          "getattr decoder redirects");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "bad", &dent) == EFS_ERR_NOT_PRIMARY,
          "lookup inode decoder redirects");
    CHECK(efs_meta_apply_readdir(kv, EFS_ROOT_INO, &cur, ent, 4, &got) == EFS_ERR_NOT_PRIMARY,
          "readdir inode decoder redirects");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
          "new", &child) == EFS_ERR_NOT_PRIMARY, "create parent decoder redirects");
    CHECK(damaged_calls == 5 && damaged_len == kl && !memcmp(damaged_key, key, kl),
          "owner receives exact root key for every failed reader");
    CHECK(efs_kv_put(kv, key, kl, saved, n) == EFS_OK, "restore root");
    CHECK(efs_kv_key_dentry(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO,
          "bad", key, &kl) == EFS_OK, "dentry key");
    CHECK(efs_kv_put(kv, key, kl, bad, 1) == EFS_OK, "damage dentry");
    damaged_calls = 0;
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "bad", &dent) == EFS_ERR_NOT_PRIMARY,
          "lookup dentry decoder redirects");
    memset(&cur, 0, sizeof(cur));
    CHECK(efs_meta_apply_readdir(kv, EFS_ROOT_INO, &cur, ent, 4, &got) == EFS_ERR_NOT_PRIMARY,
          "scan dentry decoder redirects");
    CHECK(damaged_calls == 2 && damaged_len == kl && !memcmp(damaged_key, key, kl),
          "scan reports exact damaged dentry key");
    /* Chunk and lane readers use the same owner path as inode/dentry reads. */
    uint32_t count = 0; uint64_t epoch = 0;
    struct efs_meta_chunk chunk;
    CHECK(efs_kv_key_chunk(efs_kv_lane_shard(child, 0), child, 1, 0, 0, key, &kl) == EFS_OK,
          "chunk key");
    CHECK(efs_kv_put(kv, key, kl, bad, 1) == EFS_OK, "damage chunk");
    CHECK(efs_meta_apply_get_chunk_row(kv, child, 1, 0, &chunk, NULL, 0, &count, NULL) ==
          EFS_ERR_NOT_PRIMARY, "chunk decoder redirects");
    CHECK(damaged_len == kl && !memcmp(damaged_key, key, kl), "exact chunk key");
    CHECK(efs_kv_key_lane(efs_kv_lane_shard(child, 0), child, 1, 0, key, &kl) == EFS_OK,
          "lane key");
    CHECK(efs_kv_put(kv, key, kl, bad, 1) == EFS_OK, "damage lane");
    CHECK(efs_meta_get_lane_epoch(kv, child, 1, 0, &epoch) == EFS_ERR_NOT_PRIMARY,
          "lane decoder redirects");
    CHECK(damaged_len == kl && !memcmp(damaged_key, key, kl), "exact lane key");
    kv->ops = original;
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "bad", &dent) == EFS_ERR_PROTO,
          "unowned memory KV preserves decoder error");
    efs_kv_mem_free(kv);
}

static void test_stat_collect(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_stat st;
    struct efs_txn_reduce red;
    efs_ino_t ino = 0;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "s",
                                     &ino) == EFS_OK, "create");

    /* A file nobody has written has no lanes at all: size and times come
     * straight off the row, and stat() costs one read. */
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.lanes == 0 && st.attempts == 1, "no lanes");
    CHECK(st.size == 0 && st.mtime == T0 && st.uid == 1000 && st.nlink == 1,
          "row attrs");
    CHECK((st.mode & S_IFMT) == S_IFREG, "mode");
    CHECK(st.alloc == 0, "no lanes, no present chunks");

    /* One lane. */
    pub(kv, ino, 0, 64, 0xA1, 0, T0 + 5, "publish lane 0");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.lanes == 1 && st.size == 64, "lane size");
    CHECK(st.mtime == T0 + 5 && st.ctime == T0 + 5, "write moved both times");
    CHECK(st.atime == T0, "noatime: reads do not move atime");
    CHECK(st.alloc == 1, "one present chunk");

    /* A second lane, on a different shard, with a larger high-water mark.
     * This is the case a single row could not represent. */
    pub(kv, ino, 1, 200, 0xB2, 0, T0 + 7, "publish lane 1");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.lanes == 2 && st.size == 200, "MAX over lanes");
    CHECK(st.mtime == T0 + 7, "newest write wins");
    CHECK(st.alloc == 2, "present counts sum across lanes");

    /* A replay of a landed publish is a no-op, count included. */
    pub(kv, ino, 0, 64, 0xA1, 0, T0 + 5, "replay publish lane 0");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.alloc == 2, "replay does not double count");

    /* Committed, not yet materialized: a transaction that has returned to
     * its caller. Ignoring it would report times older than that change.
     * D25: a reduction carries times only, never an EOF. */
    memset(&red, 0, sizeof(red));
    red.max_mtime = T0 + 9;
    red.max_ctime = T0 + 9;
    commit_reduce(kv, 1, ino, 1, 1, &red, 1);
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.size == 200 && st.mtime == T0 + 9, "committed reduction counted");
    CHECK(st.alloc == 2, "a reduction carries no present count");

    /* Prepared but undecided: NOT part of the state yet, and its mere
     * presence must not make the collect retry — the vector is still
     * consistent, so attempts stays 1. */
    memset(&red, 0, sizeof(red));
    red.max_mtime = T0 + 50;
    commit_reduce(kv, 2, ino, 1, 0, &red, 0);
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.size == 200 && st.mtime == T0 + 9, "undecided excluded");
    CHECK(st.attempts == 1, "undecided alone is not a retry");

    /* An unreachable authority is a resource failure. Answering "absent"
     * here would publish a size the file may not have (I9). */
    cc.fail = 1;
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_ERR_IO,
          "I9: never absent");
    cc.fail = 0;

    /* Once that transaction's decision lands it counts, without anything
     * having to materialize it. */
    {
        struct efs_txn_parts p = one_part(efs_kv_lane_shard(ino, 0));
        struct efs_txid t;

        memset(&t, 0, sizeof(t));
        t.bytes[0] = 2;
        CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &p), &t,
                             EFS_TXN_COMMIT) == EFS_OK, "late decide");
    }
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.size == 200 && st.mtime == T0 + 50, "decision is the visibility");

    /* More undecided transactions than the collect can track. It cannot
     * prove its vector held, so it must not answer: a plausible-looking size
     * that no serialization produced is worse than a retry. */
    {
        int i;

        for (i = 0; i < EFS_TXN_MAX_PENDING + 1; i++) {
            struct efs_txn_reduce r2;

            memset(&r2, 0, sizeof(r2));
            r2.max_mtime = T0 + 1000 + (uint64_t)i;
            commit_reduce(kv, (uint8_t)(20 + i), ino, 1, 0, &r2, 0);
        }
    }
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_ERR_BUSY,
          "unvalidatable read retries, then gives up");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* Writes a row back. Truncate is not built yet, so the test stands in for
 * the row half of what it will commit. utimens has its own apply. */
static void put_row(struct efs_kv *kv, const struct efs_meta_row *r)
{
    uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_INO_BYTES];
    uint32_t klen = 0;

    CHECK(efs_kv_key_inode(efs_kv_inode_shard(r->ino), r->ino, key, &klen) ==
              EFS_OK, "ino key");
    CHECK(efs_meta_pack_inode(r, val, sizeof(val)) == EFS_OK, "pack row");
    CHECK(efs_kv_put(kv, key, klen, val, sizeof(val)) == EFS_OK, "put row");
}

/* LOOKUP_PATH has to walk directories, but MKDIR is a 2-shard txn and is
 * not this module. A planted LOCAL dir is enough to exercise the walk. */
static void plant_dir(struct efs_kv *kv, efs_ino_t parent, const char *name,
                      efs_ino_t ino, uint32_t mode)
{
    struct efs_meta_row r;
    struct efs_meta_dentry d;
    uint8_t k_dent[EFS_KV_KEY_MAX], v_dent[EFS_META_DENT_BYTES];
    uint32_t kd = 0;

    memset(&r, 0, sizeof(r));
    r.ino = ino;
    r.generation = 1;
    r.mode = mode;
    r.nlink = S_ISDIR(mode) ? 2 : 1;
    r.parent = parent;
    r.uid = 1000;
    r.gid = 1000;
    r.base_mtime = r.base_atime = r.base_ctime = T0;
    put_row(kv, &r);
    memset(&d, 0, sizeof(d));
    d.ino = ino;
    d.generation = 1;
    d.type = mode & S_IFMT;
    CHECK(efs_kv_key_dentry(efs_kv_inode_shard(parent), parent, name, k_dent,
                            &kd) == EFS_OK,
          "dent key");
    CHECK(efs_meta_pack_dentry(&d, v_dent, sizeof(v_dent)) == EFS_OK, "pack dent");
    CHECK(efs_kv_put(kv, k_dent, kd, v_dent, sizeof(v_dent)) == EFS_OK, "put dent");
}

/* Same-dir directory rename bumps parent_version and keeps the inode. */
static void test_dir_rename(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row r;
    efs_ino_t d = 17;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    plant_dir(kv, EFS_ROOT_INO, "d", d, S_IFDIR | 0755);
    CHECK(efs_meta_apply_get_inode(kv, d, &r) == EFS_OK && r.parent_version == 0,
          "pver0");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "d", EFS_ROOT_INO, "e", T0 + 1) ==
              EFS_OK,
          "rename");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "d", &dent) == EFS_ERR_NOT_FOUND,
          "old gone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "e", &dent) == EFS_OK &&
              dent.ino == d && (dent.type & S_IFMT) == S_IFDIR,
          "new name");
    CHECK(efs_meta_apply_get_inode(kv, d, &r) == EFS_OK && r.parent == EFS_ROOT_INO &&
              r.parent_version == 1 && S_ISDIR(r.mode),
          "pver");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "e", EFS_ROOT_INO, "e", T0 + 1) ==
              EFS_OK,
          "self");
    efs_kv_mem_free(kv);
}

/* Cross-dir file rename: dest parent changes, src name gone.
 * Plant the file too: create_file's first ino on shard S is S itself, which
 * would clobber a planted parent at 21/37. */
static void test_rename_cross_dir(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row r;
    efs_ino_t a = 21, b = 37, f = 53;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    plant_dir(kv, EFS_ROOT_INO, "a", a, S_IFDIR | 0755);
    plant_dir(kv, EFS_ROOT_INO, "b", b, S_IFDIR | 0755);
    plant_dir(kv, a, "f", f, S_IFREG | 0644);
    CHECK(efs_meta_apply_rename(kv, a, "f", b, "g", T0 + 1) == EFS_OK, "cross");
    CHECK(efs_meta_apply_lookup(kv, a, "f", &dent) == EFS_ERR_NOT_FOUND,
          "src gone");
    CHECK(efs_meta_apply_lookup(kv, b, "g", &dent) == EFS_OK && dent.ino == f,
          "dest");
    CHECK(efs_meta_apply_get_inode(kv, f, &r) == EFS_OK && r.parent == b,
          "parent");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "a", a, "x", T0 + 2) ==
              EFS_ERR_INVAL,
          "into self");
    efs_kv_mem_free(kv);
}

/* HASHED same-dir file rename: dest name on a distinct off-home lane,
 * src gone, parent row times stay on dir-lanes. */
static void test_rename_hashed(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row r;
    struct efs_meta_attrs at;
    efs_ino_t f = 0;
    char na[16], nb[16];
    uint64_t born;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "two lanes");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "root");
    born = r.base_mtime;
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK, "HASHED");
    memset(&at, 0, sizeof(at));
    at.uid = 1000;
    at.gid = 1000;
    at.now = T0 + 1;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, na,
                                     &f) == EFS_OK &&
              f,
          "create");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, na, EFS_ROOT_INO, nb, T0 + 2) ==
              EFS_OK,
          "hashed rename");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, na, &dent) ==
              EFS_ERR_NOT_FOUND,
          "old gone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, nb, &dent) == EFS_OK &&
              dent.ino == f,
          "new name");
    CHECK(efs_meta_apply_get_inode(kv, f, &r) == EFS_OK &&
              r.parent == EFS_ROOT_INO,
          "parent");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              r.layout == EFS_META_LAYOUT_HASHED && r.base_mtime == born,
          "hashed rename did not stamp the inode row's times");
    efs_kv_mem_free(kv);
}

/* HASHED parent last-link unlink: src gone, parent row times stay on
 * dir-lanes. */
static void test_unlink_hashed(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row r;
    struct efs_meta_attrs at;
    efs_ino_t f = 0;
    char na[16], nb[16];
    uint64_t born;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "two lanes");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "root");
    born = r.base_mtime;
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK, "HASHED");
    memset(&at, 0, sizeof(at));
    at.uid = 1000;
    at.gid = 1000;
    at.now = T0 + 1;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, na,
                                     &f) == EFS_OK &&
              f,
          "create");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, na, T0 + 2) == EFS_OK,
          "hashed unlink");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, na, &dent) ==
              EFS_ERR_NOT_FOUND,
          "gone");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              r.layout == EFS_META_LAYOUT_HASHED && r.base_mtime == born,
          "hashed unlink did not stamp the inode row's times");
    efs_kv_mem_free(kv);
}

/* HASHED dest LINK: alias on a distinct off-home lane, nlink=2, parent
 * row times stay on dir-lanes. */
static void test_link_hashed(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row r;
    struct efs_meta_attrs at;
    efs_ino_t f = 0;
    char na[16], nb[16];
    uint64_t born;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "two lanes");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "root");
    born = r.base_mtime;
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK, "HASHED");
    memset(&at, 0, sizeof(at));
    at.uid = 1000;
    at.gid = 1000;
    at.now = T0 + 1;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, na,
                                     &f) == EFS_OK &&
              f,
          "create");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, na, EFS_ROOT_INO, nb, T0 + 2) ==
              EFS_OK,
          "hashed link");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, nb, &dent) == EFS_OK &&
              dent.ino == f,
          "alias");
    CHECK(efs_meta_apply_get_inode(kv, f, &r) == EFS_OK && r.nlink == 2,
          "nlink 2");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              r.layout == EFS_META_LAYOUT_HASHED && r.base_mtime == born,
          "hashed link did not stamp the inode row's times");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, na, EFS_ROOT_INO, nb, T0 + 2) ==
              EFS_ERR_EXIST,
          "dup dest");
    efs_kv_mem_free(kv);
}

/* SPLITTING dest LINK writes hashed. Tombstone dest is not EXIST. */
static void test_link_splitting(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row r;
    struct efs_meta_attrs at;
    efs_ino_t f = 0, pre = 0;
    char na[16], nb[16];
    uint64_t born;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    memset(&at, 0, sizeof(at));
    at.uid = 1000;
    at.gid = 1000;
    at.now = T0 + 1;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, "pre",
                                     &pre) == EFS_OK &&
              pre,
          "pre");
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              r.layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    born = r.base_mtime;
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "two lanes");
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, na,
                                     &f) == EFS_OK &&
              f,
          "create hashed");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, na, EFS_ROOT_INO, nb, T0 + 2) ==
              EFS_OK,
          "splitting dest link");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, nb, &dent) == EFS_OK &&
              dent.ino == f,
          "alias");
    CHECK(efs_meta_apply_get_inode(kv, f, &r) == EFS_OK && r.nlink == 2,
          "nlink 2");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              r.layout == EFS_META_LAYOUT_SPLITTING && r.base_mtime == born,
          "splitting dest link did not stamp the inode row's times");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, na, EFS_ROOT_INO, nb, T0 + 2) ==
              EFS_ERR_EXIST,
          "dup dest");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, na, EFS_ROOT_INO, "pre",
                              T0 + 2) == EFS_ERR_EXIST,
          "local leftover dest");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, na, T0 + 3) == EFS_OK,
          "unlink src");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, nb, EFS_ROOT_INO, na, T0 + 4) ==
              EFS_OK,
          "link onto tombstone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, na, &dent) == EFS_OK &&
              dent.ino == f,
          "tombstone dest");
    CHECK(efs_meta_apply_get_inode(kv, f, &r) == EFS_OK && r.nlink == 2,
          "nlink 2 after tombstone dest");
    efs_kv_mem_free(kv);
}

/* SPLITTING dest RENAME writes hashed. Src drop is I8. Apply helper
 * does not replace (EXIST); leftover dest stays. Leftover src can
 * move onto a tombstone dest. */
static void test_rename_splitting(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row r;
    struct efs_meta_attrs at;
    efs_ino_t f = 0, pre = 0, q = 0;
    char na[16], nb[16];

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    memset(&at, 0, sizeof(at));
    at.uid = 1000;
    at.gid = 1000;
    at.now = T0 + 1;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, "pre",
                                     &pre) == EFS_OK &&
              pre,
          "pre");
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, "q",
                                     &q) == EFS_OK &&
              q,
          "q");
    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK &&
              r.layout == EFS_META_LAYOUT_SPLITTING,
          "SPLITTING");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "two lanes");
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, na,
                                     &f) == EFS_OK &&
              f,
          "create hashed");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, na, EFS_ROOT_INO, nb, T0 + 2) ==
              EFS_OK,
          "hashed dest");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, na, &dent) ==
              EFS_ERR_NOT_FOUND,
          "src gone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, nb, &dent) == EFS_OK &&
              dent.ino == f,
          "hashed dest");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, nb, EFS_ROOT_INO, "q",
                                T0 + 3) == EFS_ERR_EXIST,
          "leftover dest EXIST");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "pre", EFS_ROOT_INO, na,
                                T0 + 4) == EFS_OK,
          "leftover src onto tombstone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "pre", &dent) ==
              EFS_ERR_NOT_FOUND,
          "pre gone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, na, &dent) == EFS_OK &&
              dent.ino == pre,
          "tombstone dest");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "q", &dent) == EFS_OK &&
              dent.ino == q,
          "leftover dest still");
    efs_kv_mem_free(kv);
}

/* HASHED empty child rmdir from a LOCAL parent. */
static void test_rmdir_hashed(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row r;
    efs_ino_t d = 41;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    plant_dir(kv, EFS_ROOT_INO, "hd", d, S_IFDIR | 0755);
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "root");
    r.nlink++;
    put_row(kv, &r);
    CHECK(efs_meta_dir_begin_split(kv, d) == EFS_OK, "split");
    while (efs_meta_dir_migrate_one(kv, d) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, d) == EFS_OK, "HASHED child");
    CHECK(efs_meta_apply_rmdir(kv, EFS_ROOT_INO, "hd", T0 + 1) == EFS_OK,
          "rmdir hashed");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "hd", &dent) ==
              EFS_ERR_NOT_FOUND,
          "gone");
    efs_kv_mem_free(kv);
}

/* Apply-time replacement of a captured local victim by a foreign victim
 * must refuse before touching that inode; copying only own-group state to
 * a second memory KV gives the same verdict. This is not live snapshot IO. */
static void test_k136_retired_parent(void)
{
    struct efs_kv *kv=efs_kv_mem_create(), *snapshot=efs_kv_mem_create();
    struct efs_meta_row dir;
    struct efs_meta_create_parent capture={.generation=1};
    uint8_t lane=0;uint32_t shard=0;char name[32];
    CHECK(kv && snapshot,"lifetime KVs");
    CHECK(!efs_meta_apply_init(kv,T0),"lifetime init");
    plant_dir(kv,1,"removed-dir",3,S_IFDIR|0755);
    CHECK(!efs_meta_apply_get_inode(kv,3,&dir),"lifetime directory");
    for(unsigned i=0;i<10000;i++) {
        snprintf(name,sizeof(name),"late%u",i);lane=efs_kv_dir_lane(name);
        shard=efs_kv_lane_shard(3,lane);
        if(efs_raft_shard_group(shard)!=efs_raft_shard_group(3))break;
    }
    CHECK(efs_raft_shard_group(shard)!=efs_raft_shard_group(3),"foreign directory lane");
    dir.layout=EFS_META_LAYOUT_HASHED;dir.used_shards=1ull<<lane;put_row(kv,&dir);
    capture.group=efs_raft_shard_group(shard);capture.mtime_gen=dir.mtime_gen;
    uint8_t lane_key[EFS_KV_KEY_MAX],before[EFS_META_LANE_BYTES],after[EFS_META_LANE_BYTES];
    uint8_t inode[EFS_KV_KEY_MAX],image[EFS_META_INO_BYTES],dseq[EFS_KV_KEY_MAX];
    uint32_t kl=0,bn=0,il=0,dl=0;
    CHECK(!efs_meta_capture_dir_retire_lane(kv,&dir,lane,lane_key,&kl,before,&bn,after),"capture lane retirement");
    CHECK(!efs_kv_key_inode(3,3,inode,&il) && !efs_meta_pack_inode(&dir,image,sizeof(image)),"capture victim lifetime image");
    CHECK(!efs_kv_key_dseq(shard,3,lane,dseq,&dl),"capture emptiness witness");
    struct efs_txid tx={{113}};struct efs_txn_parts parts={.n=2,.shard={3,shard}};
    CHECK(!efs_txn_prepare_excl_value(kv,&tx,&parts,inode,il,image,sizeof(image),EFS_TXN_DEL,NULL,0),"prepare exact victim deletion");
    CHECK(!efs_txn_prepare_guard(kv,&tx,&parts,dseq,dl,0),"prepare emptiness witness");
    CHECK(!efs_txn_prepare_excl_value(kv,&tx,&parts,lane_key,kl,bn==EFS_TXN_ABSENT?NULL:before,bn,
                                    EFS_TXN_PUT,after,sizeof(after)),"prepare owned lane retirement");
    efs_ino_t want=shard+(1ull<<EFS_KV_SHARD_BITS),got=0;
    CHECK(efs_meta_apply_create_file_captured(kv,&g_at,3,S_IFREG|0644,name,want,&capture,NULL,NULL,0,0,&got)==EFS_ERR_BUSY,
          "captured CREATE cannot pass prepared removal");
    CHECK(!efs_txn_resolve(kv,&tx,3,EFS_TXN_COMMIT),"resolve victim deletion");
    CHECK(!efs_txn_resolve(kv,&tx,shard,EFS_TXN_COMMIT),"resolve lane retirement");
    CHECK(efs_meta_apply_create_file_captured(kv,&g_at,3,S_IFREG|0644,name,want,&capture,NULL,NULL,0,0,&got)==EFS_ERR_NOT_FOUND,
          "captured CREATE cannot land under removed parent");
    CHECK(!efs_kv_put(snapshot,lane_key,kl,after,sizeof(after)),"snapshot only own lane authority");
    CHECK(efs_meta_apply_create_file_captured(snapshot,&g_at,3,S_IFREG|0644,name,want,&capture,NULL,NULL,0,0,&got)==EFS_ERR_NOT_FOUND,
          "own-group snapshot continuation refuses removed parent");
    struct efs_txn_ino_delta delta={.d_nents=1};struct efs_txid late={{114}};
    CHECK(efs_txn_prepare_ino_delta(kv,&late,&parts,inode,il,&delta)==EFS_ERR_NOT_FOUND,
          "first-use transaction cannot prepare a removed parent's reduce");
    /* Deliberately violate the prepared-image guard to verify fail-closed
     * resolve: a missing inode must never silently drop a committed fold. */
    put_row(kv,&dir);
    CHECK(!efs_txn_prepare_ino_delta(kv,&late,&parts,inode,il,&delta),"prepare live parent reduce");
    CHECK(!efs_kv_del(kv,inode,il),"inject violated lifetime guard");
    CHECK(efs_txn_resolve(kv,&late,3,EFS_TXN_COMMIT)==EFS_ERR_PROTO,"missing committed inode fold fails closed");
    efs_kv_mem_free(kv);efs_kv_mem_free(snapshot);
}

/* N2: a HASHED directory removed on the single-group log path leaves retired
 * lanes keyed (ino, generation 1). Reusing that inode would refuse every
 * stamp of the new directory for good, so the allocator must skip it. */
static void test_k136_alloc_skips_removed_hashed(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    struct efs_meta_row dir,root;
    uint8_t k[EFS_KV_KEY_MAX],v[8];uint32_t kl=0;efs_ino_t peek=0;
    CHECK(kv && !efs_meta_apply_init(kv,T0),"reuse init");
    plant_dir(kv,EFS_ROOT_INO,"gone",3,S_IFDIR|0755);
    CHECK(!efs_meta_apply_get_inode(kv,3,&dir),"reuse directory");
    dir.layout=EFS_META_LAYOUT_HASHED;dir.used_shards=1ull<<5;put_row(kv,&dir);
    CHECK(!efs_meta_apply_get_inode(kv,EFS_ROOT_INO,&root),"reuse root");
    root.nlink+=2;put_row(kv,&root);
    CHECK(!efs_meta_apply_rmdir_op(kv,EFS_ROOT_INO,"gone",T0,NULL),"log-path rmdir of hashed directory");
    CHECK(!efs_kv_key_alloc(efs_kv_inode_shard(3),k,&kl),"reuse alloc key");
    wr64_test(v,3);CHECK(!efs_kv_put(kv,k,kl,v,8),"rewind watermark");
    CHECK(!efs_meta_apply_peek_alloc(kv,efs_kv_inode_shard(3),&peek) && peek && peek!=3,
          "allocator skips an inode with retired lanes");
    efs_kv_mem_free(kv);
}

static void test_k136_rmdir_group(void)
{
    struct efs_kv *a=efs_kv_mem_create(), *b=efs_kv_mem_create();
    struct efs_meta_row row;
    struct efs_meta_dentry dent;
    uint8_t key[EFS_KV_KEY_MAX]; uint32_t kn=0;
    CHECK(a && b,"K136 kv");
    CHECK(!efs_meta_apply_init(a,T0) && !efs_meta_apply_init(b,T0),"K136 init");
    plant_dir(a,EFS_ROOT_INO,"changed",2,S_IFDIR|0755);
    plant_dir(b,EFS_ROOT_INO,"changed",2,S_IFDIR|0755);
    CHECK(!efs_kv_key_inode(efs_kv_inode_shard(2),2,key,&kn),"victim key");
    CHECK(!efs_kv_del(b,key,kn),"absent foreign victim replica");
    uint8_t group=efs_raft_shard_group(efs_kv_inode_shard(EFS_ROOT_INO));
    CHECK(efs_meta_apply_rmdir_group(a,EFS_ROOT_INO,"changed",T0,NULL,group)==EFS_ERR_BUSY,
          "present foreign victim refused");
    CHECK(efs_meta_apply_rmdir_group(b,EFS_ROOT_INO,"changed",T0,NULL,group)==EFS_ERR_BUSY,
          "absent foreign victim refused equally");
    CHECK(!efs_meta_apply_lookup(a,EFS_ROOT_INO,"changed",&dent) && dent.ino==2,
          "refusal retains name");
    plant_dir(a,EFS_ROOT_INO,"local",3,S_IFDIR|0755);
    CHECK(!efs_meta_apply_get_inode(a,EFS_ROOT_INO,&row),"root");
    row.nlink+=2;put_row(a,&row);
    CHECK(!efs_meta_apply_rmdir_group(a,EFS_ROOT_INO,"local",T0,NULL,group),
          "same-group local victim removed");
    CHECK(efs_meta_apply_lookup(a,EFS_ROOT_INO,"local",&dent)==EFS_ERR_NOT_FOUND,
          "same-group name gone");
    efs_kv_mem_free(a);efs_kv_mem_free(b);
}

static void test_lookup_path(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_path_hop hops[EFS_META_PATH_MAX];
    uint32_t n = 0;
    efs_ino_t a = 100, b = 200, f = 300;
    uint8_t k_ino[EFS_KV_KEY_MAX];
    uint32_t ki = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    plant_dir(kv, EFS_ROOT_INO, "a", a, S_IFDIR | 0755);
    plant_dir(kv, a, "b", b, S_IFDIR | 0700);
    plant_dir(kv, b, "f", f, S_IFREG | 0644);

    CHECK(efs_meta_apply_lookup_path(kv, 0, "/", hops, 8, &n) == EFS_OK &&
              n == 1 && hops[0].ino == EFS_ROOT_INO,
          "empty is start");
    CHECK(efs_meta_apply_lookup_path(kv, 0, "/a/b/f", hops, 8, &n) == EFS_OK &&
              n == 3,
          "deep");
    CHECK(hops[0].ino == a && S_ISDIR(hops[0].mode), "a");
    CHECK(hops[1].ino == b && (hops[1].mode & 07777u) == 0700, "b mode");
    CHECK(hops[2].ino == f && S_ISREG(hops[2].mode) && hops[2].uid == 1000, "f");

    /* Resume: cap 2 of a 3-component path, then continue from the terminal. */
    CHECK(efs_meta_apply_lookup_path(kv, 0, "/a/b/f", hops, 2, &n) == EFS_OK &&
              n == 2 && hops[1].ino == b,
          "first batch");
    CHECK(efs_meta_apply_lookup_path(kv, hops[1].ino, "f", hops, 8, &n) ==
              EFS_OK &&
              n == 1 && hops[0].ino == f,
          "resume");

    CHECK(efs_meta_apply_lookup_path(kv, 0, "/a//b/", hops, 8, &n) == EFS_OK &&
              n == 2 && hops[1].ino == b,
          "extra slashes");
    CHECK(efs_meta_apply_lookup_path(kv, 0, "/a/nope", hops, 8, &n) ==
              EFS_ERR_NOT_FOUND,
          "missing");
    CHECK(efs_meta_apply_lookup_path(kv, 0, "/a/b/f/x", hops, 8, &n) ==
              EFS_ERR_INVAL,
          "through a file");

    {
        char longn[EFS_MAX_NAME + 8];
        memset(longn, 'x', sizeof(longn) - 1);
        longn[0] = '/';
        longn[sizeof(longn) - 1] = '\0';
        CHECK(efs_meta_apply_lookup_path(kv, 0, longn, hops, 8, &n) ==
                  EFS_ERR_NAMETOOLONG,
              "component too long");
    }

    /* I9: the name exists, the inode does not. Absence would let a CREATE
     * mint a second ino for a live object. */
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(b), b, k_ino, &ki) == EFS_OK,
          "b key");
    CHECK(efs_kv_del(kv, k_ino, ki) == EFS_OK, "drop b");
    CHECK(efs_meta_apply_lookup_path(kv, 0, "/a/b/f", hops, 8, &n) == EFS_ERR_IO,
          "I9");
    efs_kv_mem_free(kv);
}

/* K373: the largest epoch-fence batch, the inode row, every lane and the K208
 * history row. Only a sanitizer build sees an overrun. */
static void test_k373_fence_all_lanes(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r;
    efs_ino_t ino = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a",
                                     &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_activate_lanes(kv, ino, ~0ULL) == EFS_OK, "activate");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.active_lanes == ~0ULL, "row");
    for (int lane = 0; lane < EFS_META_LANES; lane++)
        CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r.generation, (uint8_t)lane,
                                            r.content_epoch) == EFS_OK, "bootstrap lane");
    CHECK(efs_meta_apply_epoch_fence(kv, ino) == EFS_OK, "fence");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.content_epoch == 1, "epoch 1");
    efs_kv_mem_free(kv);
}

static void test_stat_fence_and_gen(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_stat st;
    struct efs_meta_row r;
    efs_ino_t ino = 0;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "t",
                                     &ino) == EFS_OK, "create");
    pub(kv, ino, 0, 64, 0xA1, 0, T0 + 5, "lane 0");
    pub(kv, ino, 1, 4096, 0xB2, 0, T0 + 6, "lane 1");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.size == 4096, "grown");

    /* Truncate's fence has to reach every active lane. A lane it skipped
     * would keep claiming the pre-truncate high-water mark and win the MAX,
     * undoing the truncate — and lane 1 is not on the inode's shard, so
     * "fence the inode's lane" is not enough. */
    CHECK(efs_meta_apply_epoch_fence(kv, ino) == EFS_OK, "fence");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    r.base_size = 10; /* what a truncate to 10 writes on the row */
    put_row(kv, &r);
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.size == 10, "no lane resurrects the old size");
    CHECK(st.mtime == T0 + 6, "a truncate does not move time backwards");

    /* utimens fences lane mtimes by generation, because it is the only
     * setter that can move a time BACKWARDS. A lane stamped before the bump
     * must not win the MAX against the value utimens wrote. */
    CHECK(utimens_at(kv, ino, T0 + 2, EFS_META_SET_MTIME, T0 + 2, 0) == EFS_OK,
          "utimens");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.mtime == T0 + 2, "utimens wins over stale lane mtimes");

    /* A write after the bump re-stamps its lane at the new generation and is
     * visible again. */
    pub(kv, ino, 1, 4096, 0xC3, 0xB2, T0 + 20, "post-utimens write");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.mtime == T0 + 20, "new write visible");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_stat_dir_hashed(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_stat st;
    struct efs_meta_row r;
    struct efs_meta_attrs at;
    struct efs_meta_setattr sa;
    struct efs_txn_reduce red;
    efs_ino_t a = 0, b = 0;
    char na[16], nb[16];
    uint64_t born;
    uint8_t lane_b;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(hashed_pair(EFS_ROOT_INO, na, nb) == 0, "two lanes");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "root");
    born = r.base_mtime;

    CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
    while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK, "HASHED");

    /* A LOCAL getattr is the row. After HASHED, creates must not funnel
     * times back onto that row or the spread was a no-op. */
    memset(&at, 0, sizeof(at));
    at.uid = 1000;
    at.gid = 1000;
    at.now = T0 + 10;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, na,
                                     &a) == EFS_OK,
          "create a");
    at.now = T0 + 20;
    CHECK(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, nb,
                                     &b) == EFS_OK,
          "create b");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "row");
    CHECK(r.layout == EFS_META_LAYOUT_HASHED, "still HASHED");
    CHECK(r.base_mtime == born && r.base_ctime == born,
          "hashed create did not touch the inode row's times");
    CHECK(efs_meta_apply_getattr(kv, EFS_ROOT_INO, coord_fn, &cc, &st) == EFS_OK,
          "stat");
    CHECK(st.mtime == T0 + 20 && st.ctime == T0 + 20, "MAX over dir lanes");
    CHECK(st.lanes >= 2, "both lanes collected");
    CHECK(st.size == r.base_size, "dir size is not a lane MAX");

    /* chmod still lives on the row (ctime, not mtime) and wins the MAX. */
    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0700;
    CHECK(efs_meta_apply_setattr(kv, EFS_ROOT_INO, T0 + 30, &sa) == EFS_OK,
          "chmod dir");
    CHECK(efs_meta_apply_getattr(kv, EFS_ROOT_INO, coord_fn, &cc, &st) == EFS_OK,
          "stat");
    CHECK(st.mtime == T0 + 20, "chmod left mtime");
    CHECK(st.ctime == T0 + 30, "chmod ctime on the row");
    CHECK((st.mode & 07777u) == 0700, "mode");

    /* Committed reduction on a dir lane counts before materialization. */
    lane_b = efs_kv_dir_lane(nb);
    memset(&red, 0, sizeof(red));
    red.max_mtime = T0 + 40;
    red.max_ctime = T0 + 40;
    commit_reduce(kv, 3, EFS_ROOT_INO, r.generation, lane_b, &red, 1);
    CHECK(efs_meta_apply_getattr(kv, EFS_ROOT_INO, coord_fn, &cc, &st) == EFS_OK,
          "stat");
    CHECK(st.mtime == T0 + 40 && st.ctime == T0 + 40, "dir-lane reduction");

    /* dir_mtime_gen is the row's mtime_gen: a backwards utimens hides older
     * lane mtimes the same way a file's does. */
    CHECK(utimens_at(kv, EFS_ROOT_INO, T0 + 3, EFS_META_SET_MTIME, T0 + 3, 0) ==
              EFS_OK,
          "utimens dir");
    CHECK(efs_meta_apply_getattr(kv, EFS_ROOT_INO, coord_fn, &cc, &st) == EFS_OK,
          "stat");
    CHECK(st.mtime == T0 + 3, "utimens wins over stale dir-lane mtimes");

    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, na, T0 + 50) == EFS_OK,
          "unlink");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK, "row");
    CHECK(r.base_mtime == T0 + 3, "unlink did not touch the row");
    CHECK(efs_meta_apply_getattr(kv, EFS_ROOT_INO, coord_fn, &cc, &st) == EFS_OK,
          "stat");
    CHECK(st.mtime == T0 + 50, "unlink stamped its dir lane");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_utimens_fence(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_stat st;
    struct efs_meta_row r;
    struct efs_meta_setattr sa;
    struct efs_meta_utimens u;
    efs_ino_t ino = 0;
    uint64_t gen;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "u",
                                     &ino) == EFS_OK, "create");
    pub(kv, ino, 0, 64, 0xA1, 0, T0 + 10, "lane 0");
    pub(kv, ino, 1, 4096, 0xB2, 0, T0 + 11, "lane 1");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.mtime == T0 + 11, "write mtime");

    /* atime-only does not fence: lane mtimes must still win. */
    CHECK(utimens_at(kv, ino, T0 + 12, EFS_META_SET_ATIME, 0, T0 + 1) == EFS_OK,
          "atime only");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.mtime_gen == 0, "atime did not bump mtime_gen");
    CHECK(r.base_atime == T0 + 1, "atime assigned exactly");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.mtime == T0 + 11, "lane mtime still visible");
    CHECK(st.atime == T0 + 1, "getattr atime");

    CHECK(utimens_at(kv, ino, T0 + 13, EFS_META_SET_MTIME, T0 + 2, 0) == EFS_OK,
          "backwards");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.mtime_gen == 1 && r.base_mtime == T0 + 2, "row");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.mtime == T0 + 2, "utimens wins");
    CHECK(st.ctime == T0 + 13, "utimens moved ctime");

    /* chmod after utimens must not hide the explicit mtime: it does not bump
     * mtime_gen, so a generation that guarded both times would be a bug. */
    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = 0600;
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 20, &sa) == EFS_OK, "chmod");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.mtime == T0 + 2, "chmod left utimens mtime");
    CHECK(st.ctime == T0 + 20, "chmod ctime");

    /* Re-applying the same generation is a no-op (Raft replay). */
    gen = r.mtime_gen;
    memset(&u, 0, sizeof(u));
    u.mask = EFS_META_SET_MTIME;
    u.mtime = T0 + 2;
    u.mtime_gen = gen;
    u.expect_gen = r.generation;
    CHECK(efs_meta_apply_utimens(kv, ino, T0 + 13, &u) == EFS_OK, "replay");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.mtime_gen == gen, "replay did not bump");

    memset(&u, 0, sizeof(u));
    u.mask = EFS_META_SET_MTIME;
    u.mtime = T0 + 4;
    u.mtime_gen = gen + 1;
    u.expect_gen = r.generation + 1;
    CHECK(efs_meta_apply_utimens(kv, ino, T0 + 14, &u) == EFS_ERR_STALE,
          "stale handle");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "get");
    CHECK(r.base_mtime == T0 + 2, "stale changed nothing");

    pub(kv, ino, 1, 4096, 0xC3, 0xB2, T0 + 30, "write after fence");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK, "stat");
    CHECK(st.mtime == T0 + 30, "new write visible");

    memset(&u, 0, sizeof(u));
    CHECK(efs_meta_apply_utimens(kv, ino, T0, &u) == EFS_ERR_INVAL, "empty mask");
    u.mask = EFS_META_SET_MTIME;
    u.mtime_gen = 0;
    CHECK(efs_meta_apply_utimens(kv, ino, T0, &u) == EFS_ERR_INVAL, "gen 0");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_writer_authority_view(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row row;
    struct efs_meta_writer_view v, sentinel;
    struct efs_fence_history h = {0};
    uint8_t key[EFS_KV_KEY_MAX], value[EFS_META_FENCE_BYTES];
    uint32_t kl = 0, vl = 0;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                    "writer-view", &ino) == EFS_OK &&
          efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "writer view fixture");
    CHECK(efs_meta_get_writer_view_tx(kv, ino, row.generation, NULL, NULL, &v) == EFS_OK &&
          v.ino == ino && v.generation == row.generation && !v.authority_epoch &&
          !v.oldest_complete_epoch && !v.history.count && !row.active_lanes,
          "writer authority covers a new file without lanes or chunks");
    for (uint64_t epoch = 1; epoch <= 3; ++epoch)
        CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
              EFS_META_FENCE_INODE, epoch - 1, epoch, 100 / epoch, T0 + epoch) == EFS_OK,
              "writer view append fences");
    CHECK(efs_meta_get_writer_view_tx(kv, ino, row.generation, NULL, NULL, &v) == EFS_OK &&
          v.authority_epoch == 3 && !v.oldest_complete_epoch && v.history.count == 3,
          "writer complete history reaches epoch zero");
    CHECK(efs_kv_key_lane(efs_kv_inode_shard(ino), ino, row.generation,
                          EFS_META_FENCE_INODE, key, &kl) == EFS_OK, "writer history key");
    key[2] = EFS_KV_KIND_CONTENT_FENCE;
    h.count = 2; h.entries[0] = v.history.entries[0]; h.entries[1] = v.history.entries[2];
    CHECK(efs_meta_pack_fence_history(&h, value, sizeof(value), &vl) == EFS_OK &&
          efs_kv_put(kv, key, kl, value, vl) == EFS_OK &&
          efs_meta_get_writer_view_tx(kv, ino, row.generation, NULL, NULL, &v) == EFS_OK &&
          v.oldest_complete_epoch == 2, "retired interior fence raises completeness floor");
    CHECK(efs_kv_del(kv, key, kl) == EFS_OK &&
          efs_meta_get_writer_view_tx(kv, ino, row.generation, NULL, NULL, &v) == EFS_OK &&
          v.oldest_complete_epoch == 3, "empty retired history is not complete from zero");
    memset(&sentinel, 0xa5, sizeof(sentinel)); v = sentinel;
    CHECK(efs_meta_get_writer_view_tx(kv, ino, row.generation + 1, NULL, NULL, &v) == EFS_ERR_STALE &&
          !memcmp(&v, &sentinel, sizeof(v)), "writer wrong FileID leaves output unchanged");
    h.count = 1; h.entries[0] = (struct efs_content_fence){4, 1, 0};
    CHECK(efs_meta_pack_fence_history(&h, value, sizeof(value), &vl) == EFS_OK &&
          efs_kv_put(kv, key, kl, value, vl) == EFS_OK &&
          efs_meta_get_writer_view_tx(kv, ino, row.generation, NULL, NULL, &v) == EFS_ERR_PROTO &&
          !memcmp(&v, &sentinel, sizeof(v)), "writer rejects history newer than authority");
    efs_kv_mem_free(kv);
}

static void test_writer_lane_authority(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx coord = {0};
    struct efs_meta_row row;
    struct efs_meta_writer_view view, saved;
    efs_ino_t ino = 0;
    coord.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                    "writer-lane", &ino) == EFS_OK &&
          efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "writer lane fixture");
    CHECK(efs_meta_get_writer_chunk_view_tx(kv, ino, row.generation, 17,
              coord_fn, &coord, &view) == EFS_OK && !view.authority_epoch,
          "writer absent lane epoch zero");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0x5980, 0, T0 + 1, "writer lane base");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
              EFS_META_FENCE_INODE, 0, 1, 100, T0 + 2) == EFS_OK,
          "writer lane advance inode authority");
    CHECK(efs_meta_get_writer_chunk_view_tx(kv, ino, row.generation, 17,
              coord_fn, &coord, &view) == EFS_OK && view.authority_epoch == 1,
          "writer absent inactive lane inherits current inode authority");
    saved = view;
    CHECK(efs_meta_get_writer_chunk_view_tx(kv, ino, row.generation, 0,
              coord_fn, &coord, &view) == EFS_ERR_BUSY && !memcmp(&view, &saved, sizeof(view)),
          "writer populated lagging lane fails closed");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation, 0, 0, 1,
              100, T0 + 2) == EFS_OK &&
          efs_meta_get_writer_chunk_view_tx(kv, ino, row.generation, 0,
              coord_fn, &coord, &view) == EFS_OK && view.authority_epoch == 1,
          "writer matching lane accepts current epoch");
    {
        struct efs_meta_pub first = {0};
        first.ino = ino; first.chunk_index = 18; first.candidate_gen = 0x5981;
        first.content_epoch = view.authority_epoch; first.new_size = 100;
        first.now = T0 + 3; first.coding_profile_id = EFS_META_PROFILE_K2F1;
        fill_ch(&first.ch);
        CHECK(efs_meta_apply_publish(kv, &first) == EFS_OK &&
              efs_meta_get_writer_chunk_view_tx(kv, ino, row.generation, 18,
                  coord_fn, &coord, &view) == EFS_OK && view.authority_epoch == 1,
              "writer first publication stamps absent lane at captured global epoch");
        first.expected_gen = 0x5981; first.candidate_gen = 0x5982; first.content_epoch = 0;
        CHECK(efs_meta_apply_publish(kv, &first) == EFS_ERR_STALE,
              "writer first lane publication rejects stale captured epoch");
    }
    CHECK(efs_meta_apply_activate_lanes(kv, ino, 1ull << 17) == EFS_OK,
          "writer activate lane without stamp fixture");
    saved = view;
    CHECK(efs_meta_get_writer_chunk_view_tx(kv, ino, row.generation, 17,
              coord_fn, &coord, &view) == EFS_ERR_BUSY && !memcmp(&view, &saved, sizeof(view)),
          "writer missing active lane is not a new lane");
    efs_kv_mem_free(kv);
}

static void test_sparse_grow_tail_epoch(void)
{
    /* D25: a sparse extend is a size change only. It records no history
     * entry and does not move the epoch, so a writer that read the file
     * before it still publishes. */
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row row;
    struct efs_meta_pub write = {0};
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "sparse epoch init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "sparse-epoch", &ino) == EFS_OK, "sparse epoch create");
    CHECK(trunc_to(kv, ino, 8192) == EFS_OK, "sparse extend");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK && row.base_size == 8192 &&
              row.content_epoch == 0 && !row.active_lanes,
          "sparse extend: size only, no lane, no epoch");
    write.ino = ino; write.expected_gen = 0; write.candidate_gen = 0x5902;
    write.new_size = 4096; write.content_epoch = 0;
    write.now = T0 + 2; write.coding_profile_id = EFS_META_PROFILE_K2F1;
    fill_ch(&write.ch);
    CHECK(efs_meta_apply_publish(kv, &write) == EFS_OK,
          "writer from before the extend publishes");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK && row.base_size == 8192,
          "a shorter write keeps the extended size");
    efs_kv_mem_free(kv);
}

/* Bytes of chunk ci's base object a reader still sees: 0 is what efs_client_rpc_object_live calls gone. */
static uint32_t view_len(struct efs_kv *kv, efs_ino_t ino, uint32_t ci)
{
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_row r;
    struct efs_fence_history h;
    struct efs_meta_chunk_view v;
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r, &h) == EFS_OK &&
              efs_meta_get_chunk_view_auth(kv, ino, r.generation, ci, EFS_MIN_CHUNK_SIZE, r.content_epoch, &h,
                                           &v) == EFS_OK,
          "view");
    return v.bytes.parts[0].len;
}

static void test_truncate_range_del(void)
{
    /* D25: the truncate entry masks; the sweep deletes and clips. */
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row r;
    struct efs_meta_chunk got, ch;
    struct efs_meta_pub p;
    struct coord_ctx cc;
    struct efs_meta_stat st;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "t", &ino)
              == EFS_OK,
          "create");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xA1, 0, T0 + 1, "pub0");
    pub(kv, ino, 64, 2ULL * EFS_MIN_CHUNK_SIZE, 0xA2, 0, T0 + 2, "pub64");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 2, "two chunks present");

    CHECK(trunc_to(kv, ino, 0) == EFS_OK, "to zero");
    CHECK(view_len(kv, ino, 0) == 0 && view_len(kv, ino, 64) == 0, "truncate masks the view"); /* K490 */
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.base_size == 0 &&
              r.content_epoch == 1,
          "epoch+size");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 64, &got) == EFS_OK,
          "rows stay until the sweep");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK && st.size == 0,
          "size 0 at once");
    sweep_all(kv, ino);
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_ERR_NOT_FOUND,
          "c0 deleted");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 64, &got) == EFS_ERR_NOT_FOUND,
          "c64 deleted");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 0, "the sweep subtracts every chunk");

    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.new_size = 64;
    p.expected_gen = 0;
    p.candidate_gen = 0xB1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = 0;
    p.now = T0 + 11;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "old epoch blocked");
    p.content_epoch = 1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "new epoch ok");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 1, "post-truncate publish counts again");

    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "u", &ino)
              == EFS_OK,
          "create2");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xC1, 0, T0 + 1, "pub0b");
    pub(kv, ino, 64, 2ULL * EFS_MIN_CHUNK_SIZE, 0xC2, 0, T0 + 2, "pub64b");
    CHECK(trunc_to(kv, ino, EFS_MIN_CHUNK_SIZE) == EFS_OK, "aligned");
    CHECK(view_len(kv, ino, 0) == EFS_MIN_CHUNK_SIZE && view_len(kv, ino, 64) == 0,
          "a truncate below a chunk's start masks it"); /* K490 */
    sweep_all(kv, ino);
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK && got.base_clip == 0,
          "prefix kept whole");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 64, &got) == EFS_ERR_NOT_FOUND,
          "suffix deleted");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 1, "aligned truncate subtracts the suffix");

    /* Unaligned: no tail rewrite; the boundary row is clipped in place. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "v", &ino)
              == EFS_OK,
          "create3");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xD1, 0, T0 + 1, "pub0c");
    CHECK(trunc_to(kv, ino, 4096) == EFS_OK, "partial");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xD1 && got.base_clip == 0,
          "boundary row unchanged before the sweep");
    sweep_all(kv, ino);
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xD1 && got.base_clip == 4096,
          "boundary row clipped");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.base_size == 4096,
          "partial size");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 1, "a clip keeps the present count");

    /* Multi-lane: ci 0/64 are lane 0, ci 1/65 are lane 1, so a truncate to
     * 2 chunks removes one row from EACH lane. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "m", &ino)
              == EFS_OK,
          "create4");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xE1, 0, T0 + 1, "pub0m");
    pub(kv, ino, 1, 2ULL * EFS_MIN_CHUNK_SIZE, 0xE2, 0, T0 + 2, "pub1m");
    pub(kv, ino, 64, 65ULL * EFS_MIN_CHUNK_SIZE, 0xE3, 0, T0 + 3, "pub64m");
    pub(kv, ino, 65, 66ULL * EFS_MIN_CHUNK_SIZE, 0xE4, 0, T0 + 4, "pub65m");
    CHECK(trunc_to(kv, ino, 2ULL * EFS_MIN_CHUNK_SIZE) == EFS_OK, "multi-lane");
    sweep_all(kv, ino);
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK, "m c0 kept");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 1, &got) == EFS_OK, "m c1 kept");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 64, &got) == EFS_ERR_NOT_FOUND,
          "m c64 deleted");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 65, &got) == EFS_ERR_NOT_FOUND,
          "m c65 deleted");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 2, "multi-lane sweep subtracts per lane");

    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void mkop(struct efs_opid *op, uint8_t id, uint64_t seq)
{
    memset(op, 0, sizeof(*op));
    op->client_uuid[15] = id;
    op->session_epoch = 1;
    op->seq = seq;
}

/* K510 (lead, Dec 28): a shrink that applied, and the same operation id again while a publication is staged on the file.
 * The apply keeps 1.0.1's order (pinned check first, BUSY); the handler answers the receipt before any entry. */
static void pin_publication(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    /* the pin key of efs_meta_pub_pinned's prefix, then the publication's txid (pub_stage.c pub_pin_prefix) */
    uint8_t pk[24 + EFS_TXN_ID_LEN];
    uint32_t shard = efs_kv_inode_shard(ino);
    uint8_t val = 1;
    memset(pk, 0, sizeof(pk));
    pk[0] = (uint8_t)(shard >> 8);
    pk[1] = (uint8_t)shard;
    pk[2] = EFS_KV_KIND_PUB_STAGE;
    efs_store_be64(pk + 3, ino);
    efs_store_be64(pk + 11, gen);
    pk[19] = EFS_PUB_STAGE_PIN_LANE;
    pk[20] = pk[21] = pk[22] = pk[23] = 0xff;
    memset(pk + 24, 0x33, EFS_TXN_ID_LEN);
    CHECK(efs_kv_put(kv, pk, sizeof(pk), &val, 1) == EFS_OK, "pin fixture");
}

static void test_truncate_pinned_replay_busy(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r, before;
    struct efs_meta_truncate_lazy t;
    uint64_t e1 = 0, e2 = 0;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, 1, S_IFREG | 0644, "receipt-before-pin", &ino) == EFS_OK,
          "receipt fixture");
    CHECK(trunc_to(kv, ino, 4096) == EFS_OK, "extend to 4 KiB");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row before shrink");
    memset(&t, 0, sizeof(t));
    t.ino = ino;
    t.inode_gen = r.generation;
    t.expect_epoch = r.content_epoch;
    t.expect_base_size = r.base_size;
    t.size = 0;
    t.mtime_ns = (T0 + 60) * 1000000000ull;
    t.kind = EFS_META_TRUNCATE_SHRINK;
    t.q.id.client_uuid[15] = 0x7f;
    t.q.id.session_epoch = 1;
    t.q.id.seq = 900;
    t.q.ack = 899;
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &e1) == EFS_OK, "the shrink applies");
    CHECK(efs_meta_apply_get_inode(kv, ino, &before) == EFS_OK, "row after the shrink");

    /* a publication is staged on the file: the shrink's pin check now says BUSY for a new operation */
    pin_publication(kv, ino, r.generation);
    CHECK(efs_meta_pub_pinned(kv, ino, r.generation) == EFS_ERR_BUSY, "the staged publication pins the file");
    /* 1.0.1 order at the apply: the pinned check runs before the receipt, so the replay is BUSY and writes nothing.
     * The handler answers the receipt before any entry (host_truncate_lazy); the apply does not. */
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &e2) == EFS_ERR_BUSY,
          "the same operation id again is BUSY at the apply while the publication is pinned (1.0.1 order)");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.content_epoch == before.content_epoch &&
          r.base_size == before.base_size && r.generation == before.generation,
          "a refused replay writes nothing: the row is the same");

    /* a generation miss stays STALE ahead of the receipt; a new operation under the pin is still BUSY */
    t.inode_gen = before.generation + 1;
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &e2) == EFS_ERR_STALE, "a generation miss stays STALE");
    t.inode_gen = before.generation;
    t.q.id.seq = 901;
    t.q.ack = 900;
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &e2) == EFS_ERR_BUSY, "a new shrink under the pin is still BUSY");
    efs_kv_mem_free(kv);
}

static void test_truncate_append_cursor(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    struct coord_ctx cc={.kv=kv};
    struct efs_opid op;struct efs_meta_row before,after;
    efs_ino_t ino=0;uint64_t off=0;
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK &&
          efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0644,"append-truncate",&ino)==EFS_OK,
          "append truncate fixture");
    session_everywhere(kv,7);
    mkop(&op,7,1);
    CHECK(efs_meta_apply_append_reserve(kv,ino,6,&op,coord_fn,&cc,&off)==EFS_OK && off==0,
          "append truncate reserve");
    CHECK(efs_meta_apply_get_inode(kv,ino,&before)==EFS_OK,"append truncate before");
    CHECK(trunc_to(kv,ino,0)==EFS_ERR_BUSY,
          "truncate refuses outstanding append ranges");
    CHECK(efs_meta_apply_get_inode(kv,ino,&after)==EFS_OK &&
          after.content_epoch==before.content_epoch && after.base_size==before.base_size,
          "refused truncate leaves epoch and size unchanged");
    CHECK(efs_meta_apply_append_resolve(kv,ino,off,EFS_META_APPEND_COMPLETED)==EFS_OK,
          "append completes before truncate retry");
    uint8_t key[EFS_KV_KEY_MAX],value[24]={0};uint32_t kl=0,vl=sizeof(value);
    value[7]=64;value[15]=64;
    CHECK(efs_kv_key_append_cur(efs_kv_inode_shard(ino),ino,before.generation,key,&kl)==EFS_OK &&
          efs_kv_put(kv,key,kl,value,sizeof(value))==EFS_OK,"closed cursor fixture");
    CHECK(trunc_to(kv,ino,0)==EFS_OK,"truncate after completion");
    CHECK(efs_kv_get(kv,key,kl,value,&vl)==EFS_ERR_NOT_FOUND,"truncate retires closed watermark");
    mkop(&op,7,2);
    CHECK(efs_meta_apply_append_reserve(kv,ino,6,&op,coord_fn,&cc,&off)==EFS_OK && off==0,
          "next append uses truncated EOF without zero gap");
    efs_kv_mem_free(kv);
}

static void test_append_reserve(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_opid op;
    struct efs_meta_stat st;
    struct efs_meta_pub p;
    struct efs_meta_chunk ch;
    struct efs_txn_reduce red;
    efs_ino_t ino = 0;
    uint64_t off = 0, off2 = 0;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    session_everywhere(kv, 7);
    session_everywhere(kv, 8);
    session_everywhere(kv, 9);
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a",
                                     &ino) == EFS_OK,
          "create");

    mkop(&op, 7, 1);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 64, &op, coord_fn, &cc, &off) ==
                  EFS_OK &&
              off == 0,
          "empty eof");
    CHECK(efs_meta_apply_append_reserve(kv, ino, 64, &op, coord_fn, &cc, &off2) ==
                  EFS_OK &&
              off2 == 0,
          "i16 replay");
    pub(kv, ino, 0, 64, 0xA1, 0, T0 + 1, "within bar");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 0,
          "frontier hides pub");
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = 0;
    p.new_size = 128;
    p.expected_gen = 0xA1;
    p.candidate_gen = 0xA2;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.now = T0 + 2;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_BUSY, "past watermark");
    CHECK(efs_kv_mem_fail_next_batch(kv) == EFS_OK, "fail append completion batch");
    CHECK(efs_meta_apply_append_resolve(kv, ino, off, EFS_META_APPEND_COMPLETED) ==
              EFS_ERR_IO, "failed completion remains retryable");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 0, "failed completion retains frontier barrier");
    CHECK(efs_meta_apply_append_reserve(kv, ino, 64, &op, coord_fn, &cc, &off2) ==
              EFS_OK && off2 == off, "failed completion retains reservation identity");
    CHECK(efs_meta_apply_append_resolve(kv, ino, off, EFS_META_APPEND_COMPLETED) ==
              EFS_OK,
          "complete");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 64,
          "visible after resolve");
    CHECK(efs_meta_apply_append_resolve(kv, ino, off, EFS_META_APPEND_COMPLETED) ==
              EFS_OK,
          "resolve replay");

    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "b",
                                     &ino) == EFS_OK,
          "create b");
    pub(kv, ino, 0, 64, 0xB1, 0, T0 + 1, "pwrite");
    mkop(&op, 7, 2);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 64, &op, coord_fn, &cc, &off) ==
                  EFS_OK &&
              off == 64,
          "pwrite then reserve");
    mkop(&op, 7, 3);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 32, &op, coord_fn, &cc, &off2) ==
                  EFS_OK &&
              off2 == 128,
          "serial offsets");
    pub(kv, ino, 0, 96, 0xB2, 0xB1, T0 + 2, "within two");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 64,
          "cap at frontier");
    CHECK(efs_meta_apply_append_resolve(kv, ino, off, EFS_META_APPEND_COMPLETED) ==
              EFS_OK,
          "A done");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 128,
          "B still hidden");
    CHECK(efs_meta_apply_append_resolve(kv, ino, off2,
                                       EFS_META_APPEND_COMPLETED) == EFS_OK,
          "B done");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 160,
          "burst drained");

    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "h",
                                     &ino) == EFS_OK,
          "create h");
    mkop(&op, 7, 4);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 64, &op, coord_fn, &cc, &off) ==
              EFS_OK,
          "hole rsv");
    CHECK(efs_meta_apply_append_resolve(kv, ino, off,
                                       EFS_META_APPEND_ABORTED_HOLE) == EFS_OK,
          "aborted");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 64,
          "hole in size");

    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "z",
                                     &ino) == EFS_OK,
          "create z");
    mkop(&op, 9, 5);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 64, &op, coord_fn, &cc, &off) ==
              EFS_OK,
          "fenced rsv");
    mkop(&op, 8, 1);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 32, &op, coord_fn, &cc, &off2) ==
              EFS_ERR_BUSY,
          "other session rsv blocked");
    {
        uint8_t u9[EFS_OPID_UUID_LEN];
        uint32_t nopen = 99;

        memset(u9, 0, sizeof(u9));
        u9[15] = 9;
        CHECK(efs_meta_apply_append_drop_session(kv, efs_kv_inode_shard(ino), u9,
                                                 1) == EFS_OK,
              "fenced drop");
        CHECK(efs_meta_apply_append_state(kv, ino, NULL, NULL, &nopen) == EFS_OK &&
                  nopen == 0,
              "dropped session cleared nopen");
        CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
                  st.size == 64,
              "fenced hole in size");
        CHECK(efs_meta_apply_append_drop_session(kv, efs_kv_inode_shard(ino), u9,
                                                 1) == EFS_OK,
              "drop replay");
        CHECK(efs_meta_apply_append_reserve(kv, ino, 32, &op, coord_fn, &cc,
                                            &off2) == EFS_OK &&
                  off2 == 64,
              "other session after drop");
    }

    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "r",
                                     &ino) == EFS_OK,
          "create r");
    pub(kv, ino, 0, 64, 0xC1, 0, T0 + 1, "lane for reduce");
    memset(&red, 0, sizeof(red));
    red.max_mtime = T0 + 9;
    red.max_ctime = T0 + 9;
    commit_reduce(kv, 3, ino, 1, 0, &red, 1);
    mkop(&op, 7, 5);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 16, &op, coord_fn, &cc, &off) ==
                  EFS_OK &&
              off == 64,
          "D25: a pending reduction never moves eof");
    {
        efs_ino_t zino = 0;
        struct efs_opid zop;
        uint64_t zoff = 0, wm = 0, fr = 0;
        uint32_t nopen = 0;

        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                         "s", &zino) == EFS_OK,
              "create unidentified target");
        memset(&zop, 0, sizeof(zop));
        /* K5: there is no stand-in appender; no identity, no reservation. */
        CHECK(efs_meta_apply_append_reserve(kv, zino, 64, &zop, coord_fn, &cc,
                                            &zoff) == EFS_ERR_UNREGISTERED &&
                  zoff == 0,
              "zero uuid reserve refused");
        CHECK(efs_meta_apply_append_state(kv, zino, &wm, &fr, &nopen) == EFS_OK &&
                  wm == 0 && nopen == 0,
              "zero uuid leaves no reservation");
    }
    {
        uint64_t watermark, frontier;
        uint32_t nopen;
        mkop(&op, 7, 6);
        CHECK(efs_meta_apply_append_reserve(kv, ino, UINT64_MAX, &op,
                                           coord_fn, &cc, &off2) == EFS_ERR_INVAL,
              "overflowing reserve refused");
        CHECK(efs_meta_apply_append_state(kv, ino, &watermark, &frontier,
                                         &nopen) == EFS_OK &&
                  watermark == 80 && nopen == 1,
              "overflow refusal leaves reservation state intact");
        CHECK(efs_meta_apply_append_resolve(kv, ino, off,
                                           EFS_META_APPEND_COMPLETED) == EFS_OK,
              "prior reservation still resolves after overflow refusal");
        CHECK(efs_meta_apply_append_reserve(kv, ino, 16, &op,
                                           coord_fn, &cc, &off2) == EFS_OK &&
                  off2 == 80,
              "same identity may retry a refused reserve");
    }
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_link_nlink(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t a = 0;
    struct efs_meta_dentry dent;
    struct efs_meta_row r;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a",
                                     &a) == EFS_OK &&
              a,
          "create");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, "a", EFS_ROOT_INO, "b", T0 + 1) ==
              EFS_OK,
          "link");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "b", &dent) == EFS_OK &&
              dent.ino == a,
          "alias");
    CHECK(efs_meta_apply_get_inode(kv, a, &r) == EFS_OK && r.nlink == 2,
          "nlink 2");
    CHECK(efs_meta_apply_link(kv, EFS_ROOT_INO, "a", EFS_ROOT_INO, "b", T0 + 1) ==
              EFS_ERR_EXIST,
          "dup dest");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "a", T0 + 2) == EFS_OK,
          "unlink src");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "a", &dent) == EFS_ERR_NOT_FOUND,
          "src gone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "b", &dent) == EFS_OK &&
              dent.ino == a,
          "alias lives");
    CHECK(efs_meta_apply_get_inode(kv, a, &r) == EFS_OK && r.nlink == 1,
          "nlink 1");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "b", T0 + 3) == EFS_OK,
          "last link");
    CHECK(efs_meta_apply_get_inode(kv, a, &r) == EFS_ERR_NOT_FOUND, "inode gone");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_rmdir_rename(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t f = 0;
    struct efs_meta_dentry dent;
    struct efs_meta_row r;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "f",
                                     &f) == EFS_OK,
          "file");
    CHECK(efs_meta_apply_rmdir(kv, EFS_ROOT_INO, "f", T0) == EFS_ERR_INVAL,
          "rmdir file");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "f", EFS_ROOT_INO, "g", T0 + 1) ==
              EFS_OK,
          "rename");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "f", &dent) == EFS_ERR_NOT_FOUND,
          "old gone");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "g", &dent) == EFS_OK &&
              dent.ino == f,
          "new name");
    CHECK(efs_meta_apply_get_inode(kv, f, &r) == EFS_OK && r.parent == EFS_ROOT_INO,
          "parent");
    CHECK(efs_meta_apply_rename(kv, EFS_ROOT_INO, "g", EFS_ROOT_INO, "g", T0 + 1) ==
              EFS_OK,
          "self");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_export_salt(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_kv *kv2 = efs_kv_mem_create();
    struct efs_kv *kv3 = efs_kv_mem_create();
    uint64_t salt = 1;
    const uint64_t golden = 0x9e3779b97f4a7c15ULL;

    CHECK(kv && kv2 && kv3, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_export_salt(kv, &salt) == EFS_OK && salt == 0,
          "init salt 0");
    CHECK(efs_meta_apply_mkfs(kv2, T0, golden, 0, 0) == EFS_OK, "mkfs salt");
    CHECK(efs_meta_apply_export_salt(kv2, &salt) == EFS_OK && salt == golden,
          "stored");
    CHECK(efs_meta_apply_mkfs(kv2, T0, golden ^ 1, 0, 0) == EFS_OK, "idempotent");
    CHECK(efs_meta_apply_export_salt(kv2, &salt) == EFS_OK && salt == golden,
          "salt not overwritten");
    /* The root belongs to whoever formed the cluster; a second mkfs keeps it. */
    {
        struct efs_meta_row r;
        CHECK(efs_meta_apply_mkfs(kv, T0, 0, 1234, 5678) == EFS_OK, "mkfs again");
        CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &r) == EFS_OK && r.uid == 0 && r.gid == 0,
              "first owner kept");
        CHECK(efs_meta_apply_mkfs(kv3, T0, 0, 1234, 5678) == EFS_OK, "mkfs owner");
        CHECK(efs_meta_apply_get_inode(kv3, EFS_ROOT_INO, &r) == EFS_OK && r.uid == 1234 &&
              r.gid == 5678 && (r.mode & 07777) == 0755, "root owned by the forming uid/gid");
    }
    efs_kv_mem_free(kv);
    efs_kv_mem_free(kv2);
    efs_kv_mem_free(kv3);
}

/* The even-group salt record (EFS_MD_CMD_SALT): a node hosting only the
 * even group never applies MKFS, so its salt must come from the anchor-2
 * record — and the salted MKDIR placement must match the group-0 node's. */
static void test_export_salt_anchor(void)
{
    struct efs_kv *g0 = efs_kv_mem_create();
    struct efs_kv *g2 = efs_kv_mem_create();
    uint64_t salt0 = 0, salt2 = 0;
    const uint64_t golden = 0x9e3779b97f4a7c15ULL;

    CHECK(g0 && g2, "kv");
    /* No record anywhere: NOT_FOUND, never a guessed 0. */
    CHECK(efs_meta_apply_export_salt(g2, &salt2) == EFS_ERR_NOT_FOUND,
          "absent is NOT_FOUND");
    CHECK(efs_meta_apply_mkfs(g0, T0, golden, 0, 0) == EFS_OK, "mkfs g0");
    CHECK(efs_meta_apply_salt_record(g2, efs_kv_anchor_shard(2), golden) ==
              EFS_OK,
          "salt record g2");
    CHECK(efs_meta_apply_export_salt(g0, &salt0) == EFS_OK && salt0 == golden,
          "g0 salt");
    CHECK(efs_meta_apply_export_salt(g2, &salt2) == EFS_OK && salt2 == golden,
          "g2 salt via anchor");
    /* Idempotent replay; mismatch is refused, never overwritten. */
    CHECK(efs_meta_apply_salt_record(g2, efs_kv_anchor_shard(2), golden) ==
              EFS_OK,
          "replay ok");
    CHECK(efs_meta_apply_salt_record(g2, efs_kv_anchor_shard(2), golden ^ 1) ==
              EFS_ERR_PROTO,
          "mismatch refused");
    CHECK(efs_meta_apply_export_salt(g2, &salt2) == EFS_OK && salt2 == golden,
          "still golden");
    /* Placement parity across several names: the hash computed from g2's
     * anchor record matches g0's for every name. */
    {
        static const char *const names[] = { "d", "mdtest-easy", "x0",
                                             "a-much-longer-directory-name" };
        size_t i;

        for (i = 0; i < sizeof(names) / sizeof(names[0]); i++)
            CHECK(efs_kv_mkdir_shard(EFS_ROOT_INO, names[i], salt2) ==
                      efs_kv_mkdir_shard(EFS_ROOT_INO, names[i], salt0),
                  "placement parity");
    }
    efs_kv_mem_free(g0);
    efs_kv_mem_free(g2);
}

/* Y1: a symlink exists only with its target, written atomically with CREATE.
 * A targetless S_IFLNK CREATE is refused, and a symlink inode never takes a
 * published chunk, so its target cannot be shadowed or resized. */
static void test_symlink(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry d;
    struct efs_meta_pub p;
    struct efs_meta_chunk ch;
    efs_ino_t ino = 0, link = 0;
    struct efs_opid_req q = {.id = {.client_uuid = {92}, .session_epoch = 1, .seq = 1}};
    const uint8_t target[] = "target";

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFLNK | 0777,
                                     "s", &ino) == EFS_ERR_INVAL && !ino,
          "targetless symlink CREATE refused in apply");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "s", &d) == EFS_ERR_NOT_FOUND,
          "refused symlink leaves no name");
    CHECK(efs_session_establish(kv, efs_kv_inode_shard(EFS_ROOT_INO), q.id.client_uuid, 1) == EFS_OK,
          "session");
    CHECK(efs_meta_apply_create_symlink(kv, &g_at, EFS_ROOT_INO, "l", target, sizeof(target) - 1,
                                        &q, 0, -1, NULL, &link) == EFS_OK && link,
          "symlink with target");
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = link;
    p.chunk_index = 0;
    p.new_size = 11;
    p.candidate_gen = 0x51;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.ch = ch;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_INVAL, "symlink takes no published chunk");
    p.ino = EFS_ROOT_INO;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_INVAL, "dir");
    efs_kv_mem_free(kv);
}

/* Cross-group lane machinery (a group's log only writes its own shards'
 * keys): ACTIVATE_LANE on the inode group, BOOTSTRAP and TRUNC_SWEEP on
 * the lane's group, and lane-local publishes that never touch the inode row. One KV here —
 * the group split is the host's routing concern; what is tested is that the
 * three applies compose and are idempotent. */
static void test_cross_group_lane(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row r;
    struct efs_meta_chunk got, ch;
    struct efs_meta_pub p;
    struct coord_ctx cc;
    struct efs_meta_stat st;
    uint8_t lane;
    uint32_t ci;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "x", &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    CHECK(r.active_lanes == 0, "no lanes yet");

    /* ACTIVATE_LANE: sets the bit, idempotent, NOT_FOUND is a no-op. */
    lane = 1;
    ci = lane; /* first chunk on lane 1 */
    CHECK(efs_meta_apply_activate_lane(kv, ino, lane) == EFS_OK, "activate");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK &&
              (r.active_lanes & (1ULL << lane)) != 0,
          "bit set");
    CHECK(efs_meta_apply_activate_lane(kv, ino, lane) == EFS_OK, "replay");
    CHECK(efs_meta_apply_activate_lane(kv, 999999, lane) == EFS_OK,
          "deleted ino no-op");
    CHECK(efs_meta_apply_activate_lanes(kv, ino, (1ULL << 3) | (1ULL << 5))
              == EFS_OK,
          "mask");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK &&
              (r.active_lanes & ((1ULL << 1) | (1ULL << 3) | (1ULL << 5)))
                  == ((1ULL << 1) | (1ULL << 3) | (1ULL << 5)),
          "mask bits");

    /* Lane-local publish: no row read, no row touch — the bitmap bit came
     * from ACTIVATE_LANE, and base_size must not move for a lane that is
     * not the inode's own shard. */
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = ci;
    p.new_size = 2ULL * EFS_MIN_CHUNK_SIZE;
    p.expected_gen = 0;
    p.candidate_gen = 0xF1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = 0;
    p.now = T0 + 1;
    p.ch = ch;
    p.lane_local = 1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_INVAL, "gen 0 inval");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row2");
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_BUSY,
          "D25: lane-local publish needs a bootstrapped stamp");
    CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r.generation, lane,
                                        r.content_epoch) == EFS_OK, "bootstrap");
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "lane-local pub");
    CHECK(efs_meta_apply_get_chunk(kv, ino, ci, &got) == EFS_OK &&
              got.generation == 0xF1,
          "chunk visible");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 1, "lane-local publish counts");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK &&
              r.base_size == 0,
          "base_size untouched");
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "lane-local replay");

    /* Truncate to 0, then the lane's sweep: deletes the lane's chunk,
     * adopts the epoch; a repeated sweep keeps a later publish. */
    CHECK(trunc_to(kv, ino, 0) == EFS_OK, "truncate");
    sweep_all(kv, ino);
    CHECK(efs_meta_apply_get_chunk(kv, ino, ci, &got) == EFS_ERR_NOT_FOUND,
          "lane chunk deleted");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 0, "sweep subtracts");
    p.candidate_gen = 0xF2;
    p.expected_gen = 0;
    p.content_epoch = 0; /* pre-truncate epoch: must be rejected by the lane */
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE, "adopted lane rejects");
    p.content_epoch = 1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "post-truncate pub");
    sweep_all(kv, ino);
    CHECK(efs_meta_apply_get_chunk(kv, ino, ci, &got) == EFS_OK &&
              got.generation == 0xF2,
          "repeated sweep kept newer pub");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 1, "repeated sweep does not subtract again");

    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* 0a: a cross-group lane's stamp must never fall behind the inode's
 * content_epoch. GETCHUNKS hands the lane stamp to the writer as its
 * captured authority and the host checks it against the inode, so a
 * lagging stamp STALEs every later publish on that lane forever (C1:
 * `pub-stale why=authority epoch=2 want=3`, publish-stalled, EIO). */
static void test_lane_epoch_never_lags(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row r, after;
    struct efs_meta_pub p;
    struct efs_meta_chunk_view view;
    uint64_t e0;

    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "lag", &ino) == EFS_OK, "lag fixture");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "lag row");
    e0 = r.content_epoch;

    /* (1) A lane registered but never published has no stamp: a
     * lane-local publish waits for BOOTSTRAP, which stamps the inode's
     * epoch, so a publish checked before the truncate cannot create the
     * lane under the old epoch afterwards. */
    CHECK(efs_meta_apply_activate_lanes_at(kv, ino, 1ULL << 1, e0) == EFS_OK,
          "activate at the current epoch");
    CHECK(trunc_to(kv, ino, 3 * EFS_MIN_CHUNK_SIZE) == EFS_OK &&
              trunc_to(kv, ino, 0) == EFS_OK, "extend then shrink");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK &&
          r.content_epoch == e0 + 1, "shrink moved the epoch");
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = 1;
    p.new_size = 2ULL * EFS_MIN_CHUNK_SIZE;
    p.candidate_gen = 0xA1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.now = T0 + 1;
    fill_ch(&p.ch);
    p.lane_local = 1;
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    p.content_epoch = e0;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_BUSY,
          "no stamp: the publish waits for BOOTSTRAP");
    CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r.generation, 1, r.content_epoch) == EFS_OK,
          "bootstrap at the inode epoch");
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE,
          "pre-truncate publish cannot create the lane at the old epoch");
    p.content_epoch = e0 + 1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "current-epoch publish");
    CHECK(efs_meta_get_chunk_view(kv, ino, r.generation, 1, EFS_MIN_CHUNK_SIZE,
                                  &view) == EFS_OK && view.fence_epoch == e0 + 1,
          "lane stamp is the truncate epoch");

    /* (2) Registering a lane after a truncate the publish predates. */
    CHECK(efs_meta_apply_activate_lanes_at(kv, ino, 1ULL << 5, e0) == EFS_ERR_STALE,
          "activation checked before the truncate is refused");
    CHECK(efs_meta_apply_get_inode(kv, ino, &after) == EFS_OK &&
          !(after.active_lanes & (1ULL << 5)), "refused activation sets nothing");
    CHECK(efs_meta_apply_activate_lanes_at(kv, ino, 1ULL << 5, e0 + 1) == EFS_OK,
          "activation at the current epoch");
    CHECK(efs_meta_apply_activate_lanes_at(kv, ino, 1ULL << 5, e0) == EFS_OK,
          "already-registered lane stays OK");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "lag check");
    efs_kv_mem_free(kv);
}

/* A lane with many rows past the new size: the truncate entry is O(1);
 * bounded TRUNC_SWEEP entries drain the lane, rows below the size stay,
 * and a repeated sweep never deletes a row written under the new epoch. */
static void lane_fill(struct efs_kv *kv, efs_ino_t ino, uint8_t lane,
                            uint32_t rows)
{
    struct efs_meta_row r;
    struct efs_meta_pub p;
    struct efs_meta_chunk ch;
    int ok = 1;

    CHECK(efs_meta_apply_activate_lane(kv, ino, lane) == EFS_OK, "activate");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r.generation, lane,
                                        r.content_epoch) == EFS_OK, "bootstrap");
    fill_ch(&ch);
    for (uint32_t j = 0; j < rows; j++) {
        memset(&p, 0, sizeof(p));
        p.ino = ino;
        p.chunk_index = lane + EFS_META_LANES * j;
        p.new_size = ((uint64_t)p.chunk_index + 1) * EFS_MIN_CHUNK_SIZE;
        p.candidate_gen = 0x10000 + j;
        p.coding_profile_id = EFS_META_PROFILE_K2F1;
        p.now = T0 + 1;
        p.ch = ch;
        p.lane_local = 1;
        p.inode_gen = r.generation;
        p.mtime_gen = r.mtime_gen;
        ok &= efs_meta_apply_publish(kv, &p) == EFS_OK;
    }
    CHECK(ok, "fill lane");
}

static void test_lane_sweep_bounded(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r;
    struct efs_meta_chunk got, ch;
    struct efs_meta_pub p;
    struct efs_meta_stat st;
    struct coord_ctx cc;
    efs_ino_t ino = 0, ino2 = 0;
    const uint8_t lane = 1;
    const uint32_t rows = 1000;
    uint32_t keep = rows / 3;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "big", &ino) == EFS_OK, "create");
    lane_fill(kv, ino, lane, rows);
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    CHECK(trunc_to(kv, ino, 0) == EFS_OK, "truncate to 0");
    CHECK(efs_meta_apply_get_chunk(kv, ino, lane + EFS_META_LANES * (rows - 1),
                                   &got) == EFS_OK, "the entry deletes nothing");
    sweep_all(kv, ino);
    CHECK(efs_meta_apply_get_chunk(kv, ino, lane, &got) == EFS_ERR_NOT_FOUND &&
              efs_meta_apply_get_chunk(kv, ino, lane + EFS_META_LANES * (rows - 1),
                                       &got) == EFS_ERR_NOT_FOUND,
          "every row deleted");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 0, "present count follows every page");
    /* A publish under the new epoch survives a late resume of the fence. */
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = lane;
    p.new_size = 2ULL * EFS_MIN_CHUNK_SIZE;
    p.candidate_gen = 0xF7;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = 1;
    p.now = T0 + 2;
    p.ch = ch;
    p.lane_local = 1;
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "post-truncate publish");
    sweep_all(kv, ino);
    CHECK(efs_meta_apply_get_chunk(kv, ino, lane, &got) == EFS_OK &&
              got.generation == 0xF7,
          "repeated sweep keeps the new-epoch row");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == 1, "repeated sweep does not subtract");

    /* Partial truncate: rows below the size stay, rows from it go. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "big2", &ino2) == EFS_OK, "create 2");
    lane_fill(kv, ino2, lane, rows);
    CHECK(efs_meta_apply_get_inode(kv, ino2, &r) == EFS_OK, "row 2");
    CHECK(trunc_to(kv, ino2, (uint64_t)(lane + EFS_META_LANES * keep) *
                                 EFS_MIN_CHUNK_SIZE) == EFS_OK, "partial truncate");
    sweep_all(kv, ino2);
    CHECK(efs_meta_apply_get_chunk(kv, ino2, lane + EFS_META_LANES * (keep - 1),
                                   &got) == EFS_OK &&
              efs_meta_apply_get_chunk(kv, ino2, lane + EFS_META_LANES * keep,
                                       &got) == EFS_ERR_NOT_FOUND &&
              efs_meta_apply_get_chunk(kv, ino2, lane + EFS_META_LANES * (rows - 1),
                                       &got) == EFS_ERR_NOT_FOUND,
          "rows below the size kept, the rest deleted");
    CHECK(efs_meta_apply_getattr(kv, ino2, coord_fn, &cc, &st) == EFS_OK &&
              st.alloc == keep, "partial present count");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* ---- data-plane GC (L7): records, acks, lane sweep, reap ---- */

static uint64_t gc_rd64(const uint8_t *p)
{
    uint64_t v = 0;
    int i;

    for (i = 0; i < 8; i++)
        v = (v << 8) | p[i];
    return v;
}

struct gc_probe {
    int n;
    uint64_t gen[8];   /* chunk generation from the record key */
    uint8_t lane[8];
    uint32_t ci[8];
    uint8_t val[EFS_META_GC_VAL];
};

static int gc_probe_cb(void *user, const uint8_t *key, uint32_t klen,
                       const uint8_t *val, uint32_t vlen)
{
    struct gc_probe *p = user;

    if (klen < 24 || vlen < EFS_META_GC_VAL || p->n >= 8)
        return 0;
    if (p->n == 0)
        memcpy(p->val, val, EFS_META_GC_VAL);
    p->gen[p->n] = gc_rd64(key + 11);
    p->lane[p->n] = key[19];
    p->ci[p->n] = ((uint32_t)key[20] << 24) | ((uint32_t)key[21] << 16) |
                  ((uint32_t)key[22] << 8) | (uint32_t)key[23];
    p->n++;
    return 0;
}

/* Every GC record lives on one of the two anchor shards (1 = odd group,
 * 2 = even group); the single test KV holds both. */
static int gc_probe(struct efs_kv *kv, struct gc_probe *p)
{
    uint8_t pre[EFS_KV_KEY_MAX];
    uint32_t plen = 0;

    memset(p, 0, sizeof(*p));
    if (efs_kv_key_gc_prefix(1, pre, &plen) != EFS_OK)
        return -1;
    if (efs_kv_scan_prefix(kv, pre, plen, gc_probe_cb, p) != EFS_OK)
        return -1;
    if (efs_kv_key_gc_prefix(2, pre, &plen) != EFS_OK)
        return -1;
    if (efs_kv_scan_prefix(kv, pre, plen, gc_probe_cb, p) != EFS_OK)
        return -1;
    /* K133: the live count gc-status reports equals the records in the KV. */
    uint64_t a1 = 0, a2 = 0;
    if (efs_ledger_count(kv, 1, 0, &a1) != EFS_OK || efs_ledger_count(kv, 2, 0, &a2) != EFS_OK ||
        a1 + a2 != (uint64_t)p->n)
        return -1;
    return 0;
}

static int gc_probe_find(const struct gc_probe *p, uint64_t gen, uint8_t lane,
                         uint32_t ci)
{
    int i;

    for (i = 0; i < p->n; i++) {
        if (p->gen[i] == gen && p->lane[i] == lane && p->ci[i] == ci)
            return 1;
    }
    return 0;
}

static void gc_ack_all(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                       uint8_t lane, uint32_t ci, const char *msg)
{
    struct efs_gc_ack_item items[EFS_NUM_FRAGMENTS];
    int i;

    for (i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        items[i].ino = ino;
        items[i].gen = gen;
        items[i].lane = lane;
        items[i].ci = ci;
        items[i].frag = (uint8_t)i;
    }
    CHECK(efs_meta_apply_gc_ack(kv, items, EFS_NUM_FRAGMENTS) == EFS_OK, msg);
}

/* Raw chunk-key presence probe: after an unlink the inode row is gone, so
 * efs_meta_apply_get_chunk (which resolves the row first) cannot speak for
 * the orphaned chunk keys the reaper inherits. */
static int chunk_present(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                         uint32_t ci)
{
    uint8_t key[EFS_KV_KEY_MAX], val[2048];
    uint32_t kl = 0, vl = sizeof(val);
    uint8_t lane = (uint8_t)(ci % EFS_META_LANES);

    if (efs_kv_key_chunk(efs_kv_lane_shard(ino, lane), ino, gen, lane, ci,
                         key, &kl) != EFS_OK)
        return -1;
    return efs_kv_get(kv, key, kl, val, &vl) == EFS_OK;
}

static void test_gc_reap(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0, ino2 = 0;
    struct efs_meta_row r;
    struct efs_meta_chunk got;
    struct gc_probe pr;
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    uint8_t ack_bits = 0xff;
    uint8_t k_reap[EFS_KV_KEY_MAX], v[EFS_META_REAP_VAL];
    uint32_t krl = 0, vl;
    uint64_t gen = 0, gen2 = 0;
    int i;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "g", &ino) == EFS_OK && ino,
          "create");
    /* lane = ci % 64: ci 0 -> lane 0, ci 1 -> lane 1. */
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xA1, 0, T0 + 1, "pub0");
    pub(kv, ino, 1, 2ULL * EFS_MIN_CHUNK_SIZE, 0xA2, 0, T0 + 2, "pub1");

    /* Publish CAS supersede: the old generation's fragment set must
     * survive the chunk key as a GC record. The overwrite carries NEW
     * content (different checksums) — an identical fragment set would be
     * an alias (the truncate tail stub), which must NOT emit a record. */
    {
        struct efs_meta_chunk newc;

        fill_ch(&newc);
        for (i = 0; i < EFS_NUM_FRAGMENTS; i++)
            newc.checksums[i][0] = (uint8_t)(0x50 + i);
        pub_ch(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xB2, 0xA1, T0 + 3, &newc,
               "re-pub0");
    }
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 1, "one GC record");
    CHECK(gc_probe_find(&pr, 0xA1, 0, 0), "record is the superseded gen");
    CHECK(efs_meta_unpack_gc(pr.val, EFS_META_GC_VAL, nodes, &ack_bits,
                             sums) == EFS_OK,
          "unpack");
    CHECK(ack_bits == 0, "no acks yet");
    for (i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        CHECK(nodes[i] == (efs_node_id_t)(i + 1), "nodes carried");
        CHECK(sums[i][0] == (uint8_t)(0x10 + i), "sums carried");
    }
    /* A partial ack keeps the record; the last ack retires it. */
    {
        struct efs_gc_ack_item one;

        one.ino = ino;
        one.gen = 0xA1;
        one.lane = 0;
        one.ci = 0;
        one.frag = 0;
        CHECK(efs_meta_apply_gc_ack(kv, &one, 1) == EFS_OK, "ack 1");
        CHECK(gc_probe(kv, &pr) == 0 && pr.n == 1, "record survives 1 ack");
    }
    {
        struct efs_gc_ack_item two[2];

        for (i = 0; i < 2; i++) {
            two[i].ino = ino;
            two[i].gen = 0xA1;
            two[i].lane = 0;
            two[i].ci = 0;
            two[i].frag = (uint8_t)(i + 1);
        }
        CHECK(efs_meta_apply_gc_ack(kv, two, 2) == EFS_OK, "ack 2+3");
        CHECK(gc_probe(kv, &pr) == 0 && pr.n == 0, "record retired");
    }

    /* Unlink the last link: the row goes, the reap marker appears, and
     * the chunk keys are still there (the sweep has not run yet). */
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row pre-unlink");
    gen = r.generation;
    CHECK(r.active_lanes == 0x3, "lanes 0+1 active");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "g", T0 + 4) == EFS_OK,
          "unlink");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_ERR_NOT_FOUND,
          "row gone");
    CHECK(efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)), ino,
                          k_reap, &krl) == EFS_OK,
          "reap key");
    vl = sizeof(v);
    CHECK(efs_kv_get(kv, k_reap, krl, v, &vl) == EFS_OK, "marker present");
    {
        uint64_t mgen = 0, mlanes = 0;

        CHECK(efs_meta_unpack_reap(v, vl, &mgen, &mlanes) == EFS_OK,
              "marker unpack");
        CHECK(mgen == gen && mlanes == 0x3, "marker carries gen+lanes");
    }
    CHECK(chunk_present(kv, ino, gen, 0) == 1, "c0 pre-sweep");
    CHECK(chunk_present(kv, ino, gen, 1) == 1, "c1 pre-sweep");

    /* Lane sweep: the lane's chunk keys go, one GC record per chunk. */
    CHECK(efs_meta_apply_lane_sweep(kv, ino, gen, 0) == EFS_OK,
          "sweep lane0");
    CHECK(chunk_present(kv, ino, gen, 0) == 0, "c0 swept");
    CHECK(chunk_present(kv, ino, gen, 1) == 1, "c1 intact");
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 1 &&
          gc_probe_find(&pr, 0xB2, 0, 0),
          "sweep emits GC (0xB2)");
    CHECK(efs_meta_apply_lane_sweep(kv, ino, gen, 1) == EFS_OK,
          "sweep lane1");
    CHECK(chunk_present(kv, ino, gen, 1) == 0, "c1 swept");
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 2 &&
          gc_probe_find(&pr, 0xA2, 1, 1),
          "sweep emits GC (0xA2)");
    /* Idempotent: a replayed sweep finds an empty lane, adds nothing. */
    CHECK(efs_meta_apply_lane_sweep(kv, ino, gen, 0) == EFS_OK,
          "sweep replay");
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 2, "no new records");

    /* REAP_DONE: the marker goes; a replay is a no-op. */
    CHECK(efs_meta_apply_reap_done(kv, ino, gen) == EFS_OK, "reap done");
    vl = sizeof(v);
    CHECK(efs_kv_get(kv, k_reap, krl, v, &vl) == EFS_ERR_NOT_FOUND,
          "marker gone");
    CHECK(efs_meta_apply_reap_done(kv, ino, gen) == EFS_OK, "reap replay");

    /* Acks drain the swept records. */
    gc_ack_all(kv, ino, 0xB2, 0, 0, "ack 0xB2");
    gc_ack_all(kv, ino, 0xA2, 1, 1, "ack 0xA2");
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 0, "all records retired");

    /* Truncate-to-zero emits one GC record per deleted chunk. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "t2", &ino2) == EFS_OK && ino2,
          "create2");
    pub(kv, ino2, 0, EFS_MIN_CHUNK_SIZE, 0xC1, 0, T0 + 5, "t2 pub0");
    pub(kv, ino2, 1, 2ULL * EFS_MIN_CHUNK_SIZE, 0xC2, 0, T0 + 6, "t2 pub1");
    CHECK(efs_meta_apply_get_inode(kv, ino2, &r) == EFS_OK, "row2");
    gen2 = r.generation;
    CHECK(trunc_to(kv, ino2, 0) == EFS_OK, "trunc0");
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 0, "the entry emits no GC");
    sweep_all(kv, ino2);
    CHECK(efs_meta_apply_get_chunk(kv, ino2, 0, &got) == EFS_ERR_NOT_FOUND,
          "t2 c0 gone");
    CHECK(efs_meta_apply_get_chunk(kv, ino2, 1, &got) == EFS_ERR_NOT_FOUND,
          "t2 c1 gone");
    CHECK(chunk_present(kv, ino2, gen2, 0) == 0, "t2 c0 key gone");
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 2 &&
          gc_probe_find(&pr, 0xC1, 0, 0) && gc_probe_find(&pr, 0xC2, 1, 1),
          "the sweep emits GC per chunk");

    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* W54: a fold can publish the same object as a span, or alias its fragment
 * set under another generation. Neither live spans nor replay tombstones
 * may queue a fragment set still named by the replacement base. */
static void test_content_fence_prepared_writers(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row row, decoded;
    struct efs_txid t = {{0x26}}, other = {{0x27}};
    struct efs_txn_parts parts;
    struct efs_meta_chunk_view view;
    struct efs_meta_pub publish = {0};
    struct efs_meta_setattr sa = {.mask = EFS_META_SET_UID, .uid = 42};
    struct efs_fence_history history;
    struct coord_ctx ctx = {kv, 0};
    struct gc_probe gc;
    uint8_t lk[EFS_KV_KEY_MAX], ik[EFS_KV_KEY_MAX], raw[128];
    uint32_t kl = 0, il = 0, n;
    uint64_t seq;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "D25 prepared init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "prepared-fence", &ino) == EFS_OK,
          "D25 prepared create");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0x2601, 0, T0 + 1, "D25 prepared base");
    pub(kv, ino, 64, 65ull * EFS_MIN_CHUNK_SIZE, 0x2602, 0, T0 + 2,
        "D25 prepared distant base");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK && row.active_lanes == 1,
          "D25 captured participant set");
    parts = one_part(efs_kv_inode_shard(ino));
    CHECK(efs_meta_apply_activate_lane(kv, ino, 1) == EFS_OK,
          "D25 activation races participant capture");
    CHECK(efs_meta_prepare_content_fence(kv, &t, &parts, ino, row.generation,
              EFS_META_FENCE_INODE, 0, 0, 1, row.base_size, 1, 100, T0 + 3) == EFS_ERR_STALE,
          "D25 stale participant bitmap cannot prepare inode");
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(ino), ino, ik, &il) == EFS_OK &&
              efs_txn_key_exclusive(kv, ik, il) == EFS_OK,
          "D25 failed bitmap prepare leaves no intent");
    CHECK(efs_meta_prepare_content_fence(kv, &t, &parts, ino, row.generation,
              EFS_META_FENCE_INODE, 0, 0, 3, row.base_size, 1, 100, T0 + 3) == EFS_ERR_INVAL,
          "D25 participant list must include every active lane shard");
    CHECK(efs_meta_prepare_content_fence(kv, &t, &parts, ino, row.generation,
              EFS_META_FENCE_INODE, 0, 0, 3, row.base_size + 1, 1, 100,
              T0 + 3) == EFS_ERR_STALE &&
              efs_txn_key_exclusive(kv, ik, il) == EFS_OK,
          "D25 stale base size cannot misclassify shrink versus extension");
    parts.n = 2; parts.shard[1] = efs_kv_lane_shard(ino, 1);
    CHECK(efs_meta_prepare_content_fence(kv, &t, &parts, ino, row.generation,
              EFS_META_FENCE_INODE, 0, 0, 3, row.base_size, 1, 100, T0 + 3) == EFS_OK,
          "D25 inode stamp/history prepared atomically");
    CHECK(efs_meta_prepare_content_fence(kv, &t, &parts, ino, row.generation,
              EFS_META_FENCE_INODE, 0, 0, 3, row.base_size, 1, 100, T0 + 3) == EFS_OK,
          "D25 matching inode prepare replays");
    CHECK(efs_meta_prepare_content_fence(kv, &other, &parts, ino, row.generation,
              EFS_META_FENCE_INODE, 0, 0, 3, row.base_size, 1, 50, T0 + 3) == EFS_ERR_BUSY,
          "D25 competing truncate cannot steal inode intent");
    CHECK(efs_meta_apply_activate_lane(kv, ino, 2) == EFS_ERR_BUSY,
          "D25 prepared inode excludes new lane activation");
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 4, &sa) == EFS_ERR_BUSY,
          "D25 prepared inode excludes setattr overwrite");
    CHECK(utimens_at(kv, ino, T0 + 4, EFS_META_SET_MTIME, T0 + 4, 0) == EFS_ERR_BUSY,
          "D25 prepared inode excludes utimens overwrite");
    CHECK(trunc_to(kv, ino, 0) == EFS_ERR_BUSY,
          "D25 prepared inode excludes truncate");
    CHECK(efs_kv_key_lane(efs_kv_lane_shard(ino, 0), ino, row.generation, 0,
                          lk, &kl) == EFS_OK, "D25 lane stamp key");
    n = sizeof(raw);
    CHECK(efs_kv_get(kv, lk, kl, raw, &n) == EFS_OK, "D25 observed lane stamp");
    seq = gc_rd64(raw + 24);
    CHECK(efs_meta_prepare_content_fence(kv, &t, &parts, ino, row.generation,
              0, 0, seq - 1, 0, 0, 1, 100, T0 + 3) == EFS_ERR_STALE &&
              efs_txn_key_exclusive(kv, lk, kl) == EFS_OK,
          "D25 stale publication sequence leaves lane unlocked");
    CHECK(efs_meta_prepare_content_fence(kv, &t, &parts, ino, row.generation,
              0, 0, seq, 0, 0, 1, 100, T0 + 3) == EFS_OK,
          "D25 lane stamp/history prepared atomically");
    {
        struct efs_meta_fence_prepare request = {ino, row.generation, 1, 0, 0, 0, 0,
                                                  100, T0 + 3};
        uint8_t pay[EFS_META_FENCE_PREPARE_BYTES], key[EFS_KV_KEY_MAX];
        uint32_t klen = 0;
        CHECK(efs_meta_encode_fence_prepare(&request, key, &klen, pay) == EFS_OK,
              "D25 encode participant fence PREPARE");
        CHECK(efs_txn_apply_prepare(kv, EFS_TXN_CONTENT_FENCE, &t, &parts,
                                    key, klen, pay, sizeof(pay) - 1) == EFS_ERR_PROTO,
              "D25 truncated fence PREPARE rejected");
        key[0] ^= 1;
        CHECK(efs_txn_apply_prepare(kv, EFS_TXN_CONTENT_FENCE, &t, &parts,
                                    key, klen, pay, sizeof(pay)) == EFS_ERR_PROTO,
              "D25 command key cannot redirect writes to another shard");
        key[0] ^= 1;
        CHECK(efs_txn_apply_prepare(kv, EFS_TXN_CONTENT_FENCE, &t, &parts,
                                    key, klen, pay, sizeof(pay)) == EFS_OK,
              "D25 empty active lane prepared through common wire decoder");
    }
    publish.ino = ino; publish.expected_gen = 0x2601; publish.candidate_gen = 0x2603;
    publish.new_size = 100; publish.content_epoch = 0; publish.now = T0 + 4;
    publish.coding_profile_id = EFS_META_PROFILE_K2F1; fill_ch(&publish.ch);
    CHECK(efs_meta_apply_publish(kv, &publish) == EFS_ERR_BUSY,
          "D25 prepared lane excludes publication");
    CHECK(efs_meta_apply_lane_sweep(kv, ino, row.generation, 0) == EFS_ERR_BUSY,
          "D25 prepared lane excludes chunk-only unlink sweep batches");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_OK &&
              view.base.generation == 0x2601 && view.fence_epoch == 0,
          "D25 rejected writers leave old row unchanged");
    CHECK(gc_probe(kv, &gc) == 0 && !gc.n, "D25 blocked sweeps queue no live GC");
    CHECK(efs_meta_get_chunk_view_tx(kv, ino, row.generation, 0,
              EFS_MIN_CHUNK_SIZE, coord_fn, &ctx, &view) == EFS_OK &&
              view.fence_epoch == 0 && view.bytes.parts[0].len == EFS_MIN_CHUNK_SIZE,
          "D25 undecided fence preserves old captured byte view");
    {
        struct efs_meta_writer_view writer;
        CHECK(efs_meta_get_writer_view_tx(kv, ino, row.generation, coord_fn, &ctx,
                                          &writer) == EFS_OK && !writer.authority_epoch &&
              !writer.history.count && !writer.oldest_complete_epoch,
              "D25 undecided writer snapshot retains old authority");
        CHECK(efs_meta_get_writer_chunk_view_tx(kv, ino, row.generation, 0,
                  coord_fn, &ctx, &writer) == EFS_OK && !writer.authority_epoch,
              "D25 undecided writer lane snapshot retains old authority");
    }
    n = sizeof(raw);
    CHECK(efs_txn_read(kv, ik, il, coord_fn, &ctx, raw, &n) == EFS_OK &&
              efs_meta_unpack_inode(raw, n, &decoded) == EFS_OK && !decoded.content_epoch,
          "D25 prepared inode invisible before decision");
    {
        struct efs_meta_stat stat;
        uint64_t epoch = 99;
        CHECK(efs_meta_apply_getattr_rev(kv, ino, coord_fn, &ctx, &stat, NULL, &epoch) == EFS_OK &&
                  epoch == 0 && stat.size > 100,
              "K185 before the shrink: the old size with its own epoch");
    }
    {
        struct fence_decision_race race = {kv, 0, 9};
        CHECK(efs_meta_get_chunk_view_tx(kv, ino, row.generation, 0,
                  EFS_MIN_CHUNK_SIZE, fence_racing_coord, &race, &view) == EFS_OK &&
                  race.calls > race.commit_at && view.fence_epoch == 1 &&
                  view.bytes.parts[0].len == 100,
              "D25 decision moves after four old reads: whole view retries");
    }
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &parts), &t, EFS_TXN_COMMIT) == EFS_OK,
          "D25 durable fence decision");
    CHECK(efs_meta_apply_get_inode_tx(kv, ino, coord_fn, &ctx, &decoded) == EFS_OK &&
              decoded.content_epoch == 1 && decoded.base_size == 100,
          "D25 handler sees committed replacement of existing inode before resolve");
    {
        struct efs_meta_writer_view writer;
        CHECK(efs_meta_get_writer_view_tx(kv, ino, row.generation, coord_fn, &ctx,
                                          &writer) == EFS_OK && writer.authority_epoch == 1 &&
              writer.history.count == 1 && !writer.oldest_complete_epoch,
              "D25 writer snapshot sees committed inode and history before resolve");
        CHECK(efs_meta_get_writer_chunk_view_tx(kv, ino, row.generation, 0,
                  coord_fn, &ctx, &writer) == EFS_OK && writer.authority_epoch == 1,
              "D25 writer lane snapshot sees unresolved committed fence");
    }
    CHECK(efs_meta_get_chunk_view_tx(kv, ino, row.generation, 0,
              EFS_MIN_CHUNK_SIZE, coord_fn, &ctx, &view) == EFS_OK &&
              view.fence_epoch == 1 && view.bytes.parts[0].len == 100 &&
              view.base.content_epoch == 0,
          "D25 chunk view sees committed stamp and history before resolve");
    {
        struct efs_meta_stat stat;
        uint64_t epoch = 99;
        CHECK(efs_meta_apply_getattr_rev(kv, ino, coord_fn, &ctx, &stat, NULL, &epoch) == EFS_OK &&
                  stat.size == 100 && epoch == 1,
              "D25 stat cannot resurrect old lane max_end before resolve");
    }
    {
        struct efs_meta_chunk_view saved = view;
        ctx.fail = 1;
        CHECK(efs_meta_get_chunk_view_tx(kv, ino, row.generation, 0,
                  EFS_MIN_CHUNK_SIZE, coord_fn, &ctx, &view) == EFS_ERR_IO &&
                  !memcmp(&view, &saved, sizeof(view)),
              "D25 unreachable decision fails closed and preserves output");
        ctx.fail = 0;
    }
    n = sizeof(raw);
    CHECK(efs_txn_read(kv, ik, il, coord_fn, &ctx, raw, &n) == EFS_OK &&
              efs_meta_unpack_inode(raw, n, &decoded) == EFS_OK &&
              decoded.content_epoch == 1 && decoded.base_size == 100 &&
              decoded.active_lanes == 3,
          "D25 prepared inode visible at decision");
    for (uint32_t i = 0; i < parts.n; ++i)
        CHECK(efs_txn_resolve(kv, &t, parts.shard[i], EFS_TXN_COMMIT) == EFS_OK,
              "D25 resolves stamp/history pairs");
    CHECK(efs_meta_get_fence_history(kv, ino, row.generation, 0, &history) == EFS_OK &&
              history.count == 1 && history.entries[0].size == 100,
          "D25 resolved lane history durable");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_OK &&
              view.fence_epoch == 1 && view.bytes.parts[0].len == 100 &&
              view.base.content_epoch == 0,
          "D25 resolved fence masks retained base without restamping it");
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 5, &sa) == EFS_OK,
          "D25 writes resume after resolution");
    {
        struct efs_txid aborted = {{0x29}};
        n = sizeof(raw);
        CHECK(efs_kv_get(kv, lk, kl, raw, &n) == EFS_OK,
              "D25 observe lane before aborted shrink");
        CHECK(efs_meta_prepare_content_fence(kv, &aborted, &parts, ino,
                  row.generation, 0, 1, gc_rd64(raw + 24), 0, 0, 2, 50,
                  T0 + 6) == EFS_OK &&
                  efs_txn_decide(kv, efs_txn_coordinator(&aborted, &parts),
                                  &aborted, EFS_TXN_ABORT) == EFS_OK,
              "D25 prepare and abort next lane fence");
        CHECK(efs_meta_get_chunk_view_tx(kv, ino, row.generation, 0,
                  EFS_MIN_CHUNK_SIZE, coord_fn, &ctx, &view) == EFS_OK &&
                  view.fence_epoch == 1 && view.bytes.parts[0].len == 100,
              "D25 unresolved aborted replacement cannot mask additional bytes");
        for (uint32_t i = 0; i < parts.n; ++i)
            CHECK(efs_txn_resolve(kv, &aborted, parts.shard[i], EFS_TXN_ABORT) == EFS_OK,
                  "D25 abort releases participant holds");
    }
    publish.content_epoch = 0;
    CHECK(efs_meta_apply_publish(kv, &publish) == EFS_ERR_STALE,
          "D25 old epoch rejected after fence resolution");
    {
        struct efs_txid next = {{0x2a}};
        struct efs_meta_stat stat;
        struct fence_decision_race race = {kv, 0, 3};
        CHECK(efs_meta_apply_get_inode(kv, ino, &decoded) == EFS_OK,
              "D25 observe inode for next shrink");
        CHECK(efs_meta_prepare_content_fence(kv, &next, &parts, ino,
                  row.generation, EFS_META_FENCE_INODE, 1, 0, 3,
                  decoded.base_size, 2, 50, T0 + 7) == EFS_OK,
              "D25 prepare replacement of existing inode history");
        for (uint8_t authority = 0; authority < 2; ++authority) {
            uint8_t key[EFS_KV_KEY_MAX], value[EFS_META_LANE_BYTES];
            uint32_t len = 0, vn = sizeof(value);
            CHECK(efs_kv_key_lane(efs_kv_lane_shard(ino, authority), ino,
                      row.generation, authority, key, &len) == EFS_OK &&
                      efs_kv_get(kv, key, len, value, &vn) == EFS_OK &&
                      efs_meta_prepare_content_fence(kv, &next, &parts, ino,
                          row.generation, authority, 1, gc_rd64(value + 24),
                          0, 0, 2, 50, T0 + 7) == EFS_OK,
                  "D25 prepare replacement of existing lane history");
        }
        uint64_t epoch = 99;
        CHECK(efs_meta_apply_getattr_rev(kv, ino, fence_racing_coord, &race, &stat, NULL, &epoch) == EFS_OK &&
                  race.calls > race.commit_at && stat.size == 50 && stat.attempts > 1 && epoch == 2,
              "D25 stat retries commit between old inode and new lane collections");
        CHECK(efs_meta_get_chunk_view_tx(kv, ino, row.generation, 0,
                  EFS_MIN_CHUNK_SIZE, coord_fn, &ctx, &view) == EFS_OK &&
                  view.fence_epoch == 2 && view.bytes.parts[0].len == 50,
              "D25 committed replacement of existing history visible before resolve");
        CHECK(efs_txn_resolve(kv, &next, parts.shard[0], EFS_TXN_COMMIT) == EFS_OK &&
                  efs_meta_apply_getattr(kv, ino, coord_fn, &ctx, &stat) == EFS_OK &&
                  stat.size == 50,
              "D25 partial resolution does not mix epochs or resurrect size");
        for (uint32_t i = 0; i < parts.n; ++i)
            CHECK(efs_txn_resolve(kv, &next, parts.shard[i], EFS_TXN_COMMIT) == EFS_OK,
                  "D25 complete next shrink resolution");
    }
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "D25 prepared consistency");
    efs_kv_mem_free(kv);
}

static void test_content_fence_reductions_commute(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row row;
    struct efs_txid t = {{0x28}};
    struct efs_txn_parts parts;
    struct efs_txn_ino_delta delta = {.max_ctime = T0 + 10};
    struct efs_meta_setattr sa = {.mask = EFS_META_SET_UID, .uid = 42};
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "D25 reduce init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "reduce-commute", &ino) == EFS_OK,
          "D25 reduce create");
    parts = one_part(efs_kv_inode_shard(ino));
    CHECK(efs_kv_key_inode(parts.shard[0], ino, key, &kl) == EFS_OK,
          "D25 reduce inode key");
    CHECK(efs_txn_prepare_ino_delta(kv, &t, &parts, key, kl, &delta) == EFS_OK,
          "D25 prepare commutative inode reduction");
    CHECK(efs_txn_key_exclusive(kv, key, kl) == EFS_OK,
          "D25 reductions do not take exclusive writer guard");
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 2, &sa) == EFS_OK,
          "D25 ordinary setattr allowed with pending reduction");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &parts), &t, EFS_TXN_COMMIT) == EFS_OK &&
              efs_txn_resolve(kv, &t, parts.shard[0], EFS_TXN_COMMIT) == EFS_OK,
          "D25 fold pending reduction");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK && row.uid == 42 &&
              row.base_ctime == T0 + 10,
          "D25 reduction preserves ordinary mutation and its own timestamp");
    efs_kv_mem_free(kv);
}

/* W36: force unlink on each side of source PREPARE, including name reuse.
 * Drive the encoded exact-value subtype used by the server drop helper. */
static void test_w36_split_source_snapshots(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row parent;
    struct efs_meta_dentry dent, tomb = {0};
    struct efs_meta_dentry_drop drop;
    uint8_t value[EFS_META_DENT_BYTES], tv[EFS_META_DENT_BYTES];
    uint8_t lk[EFS_KV_KEY_MAX], hk[EFS_KV_KEY_MAX];
    uint32_t ll = 0, hl = 0;
    efs_ino_t ino = 0;
    const char *name = spread_name(EFS_ROOT_INO);
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
              efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                          name, &ino) == EFS_OK &&
              efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &parent) == EFS_OK &&
              efs_meta_apply_lookup(kv, EFS_ROOT_INO, name, &dent) == EFS_OK &&
              efs_meta_pack_dentry(&dent, value, sizeof(value)) == EFS_OK &&
              efs_kv_key_dentry(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO,
                                 name, lk, &ll) == EFS_OK &&
              efs_kv_key_dentry(efs_kv_dentry_shard(EFS_ROOT_INO, name,
                                 EFS_META_LAYOUT_HASHED), EFS_ROOT_INO,
                                 name, hk, &hl) == EFS_OK && memcmp(lk, hk, ll),
          "W36 split source fixture with distinct keys");
    parent.layout = EFS_META_LAYOUT_SPLITTING;
    CHECK(efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, name,
              &dent, &drop) == EFS_OK && drop.del_loc && drop.put_tomb &&
              drop.hash_len == EFS_TXN_ABSENT,
          "W36 unmigrated split source captures absent hashed destination");
    CHECK(efs_kv_put(kv, hk, hl, value, sizeof(value)) == EFS_OK &&
              efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, name,
                                             &dent, &drop) == EFS_OK &&
              drop.loc_len == sizeof(value) && drop.hash_len == sizeof(value),
          "W36 duplicate migration copies capture both exact images");
    CHECK(efs_kv_del(kv, lk, ll) == EFS_OK &&
              efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, name,
                                             &dent, &drop) == EFS_OK &&
              drop.loc_len == EFS_TXN_ABSENT,
          "W36 migrated split source permits absent local copy");
    parent.layout = EFS_META_LAYOUT_HASHED;
    CHECK(efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, name,
              &dent, &drop) == EFS_OK && drop.del_hash && !drop.del_loc,
          "W36 hashed source compares live hashed dentry");
    parent.layout = EFS_META_LAYOUT_SPLITTING;
    tomb.generation = parent.layout_epoch; tomb.type = EFS_META_DENT_TOMBSTONE;
    CHECK(efs_meta_pack_dentry(&tomb, tv, sizeof(tv)) == EFS_OK &&
              efs_kv_put(kv, hk, hl, tv, sizeof(tv)) == EFS_OK &&
              efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, name,
                                             &dent, &drop) == EFS_ERR_STALE,
          "W36 split tombstone alone cannot satisfy live source");
    CHECK(efs_kv_put(kv, lk, ll, value, sizeof(value)) == EFS_OK &&
              efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, name,
                                             &dent, &drop) == EFS_ERR_STALE,
          "W36 hashed tombstone masks a lingering local source");
    efs_kv_mem_free(kv);
}

/* K136 S2: unlink and rmdir probe the intents of the name's hashed key. When that key's shard is in the other Raft
 * group, an intent a member happens to have applied there changed the verdict (BUSY on one member, OK on another).
 * The name's own key carries every real hold; a hashed key of the entry's own group is still probed. */
static const char *group_name(efs_ino_t parent, int same_group)
{
    static char buf[32];
    int i;

    for (i = 0; i < 4096; i++) {
        uint32_t h;

        snprintf(buf, sizeof(buf), "g%d-%d", same_group, i);
        h = efs_kv_dentry_shard(parent, buf, EFS_META_LAYOUT_HASHED);
        if (h != efs_kv_inode_shard(parent) &&
            (efs_raft_shard_group(h) == efs_raft_shard_group(efs_kv_inode_shard(parent))) == same_group)
            return buf;
    }
    return NULL;
}

static void test_k136_unlink_probes_own_group_only(void)
{
    int pass, same;

    for (same = 0; same < 2; same++)
        for (pass = 0; pass < 2; pass++) {
            struct efs_kv *kv = efs_kv_mem_create();
            struct efs_meta_row parent;
            struct efs_txn_parts parts = {.n = 1};
            struct efs_txid t = {{0xd6}};
            uint8_t hk[EFS_KV_KEY_MAX];
            uint32_t hl = 0;
            efs_ino_t ino = 0;
            const char *nm = group_name(EFS_ROOT_INO, same);
            int rc;

            CHECK(nm != NULL, "K136 name");
            parts.shard[0] = efs_kv_dentry_shard(EFS_ROOT_INO, nm, EFS_META_LAYOUT_HASHED);
            CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
                      (pass ? efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, nm, &ino)
                            : efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, nm, &ino)) == EFS_OK &&
                      efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &parent) == EFS_OK &&
                      parent.layout == EFS_META_LAYOUT_LOCAL &&
                      efs_kv_key_dentry(parts.shard[0], EFS_ROOT_INO, nm, hk, &hl) == EFS_OK,
                  "K136 local fixture");
            CHECK(efs_txn_prepare_excl_value(kv, &t, &parts, hk, hl, NULL, EFS_TXN_ABSENT,
                                             EFS_TXN_PUT, (const uint8_t *)"x", 1) == EFS_OK,
                  "K136 intent on the hashed key");
            rc = pass ? efs_meta_apply_rmdir(kv, EFS_ROOT_INO, nm, T0 + 1)
                      : efs_meta_apply_unlink(kv, EFS_ROOT_INO, nm, T0 + 1);
            CHECK(rc == (same ? EFS_ERR_BUSY : EFS_OK),
                  same ? "K136 an intent on the hashed key of the entry's own group still holds"
                       : "K136 unlink/rmdir does not read the other group's hashed-key intent");
            efs_kv_mem_free(kv);
        }
}

/* K136 site 3 residue: UNLINK/RMDIR are proposed after a gate that saw the directory LOCAL. If it leaves LOCAL before
 * the apply, a name that hashes to the other group lives at a key this log does not order: the apply must answer
 * BUSY (the caller retries on the transaction path) instead of reading or overwriting it. */
static void test_k136_name_left_group(void)
{
    int same, pass;

    for (same = 0; same < 2; same++)
        for (pass = 0; pass < 2; pass++) {
            struct efs_kv *kv = efs_kv_mem_create();
            struct efs_meta_row parent;
            efs_ino_t ino = 0;
            const char *nm = group_name(EFS_ROOT_INO, same);
            uint8_t pg = efs_raft_shard_group(efs_kv_inode_shard(EFS_ROOT_INO));

            CHECK(nm != NULL, "K136 name");
            CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
                      (pass ? efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, nm, &ino)
                            : efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, nm, &ino)) == EFS_OK &&
                      efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &parent) == EFS_OK &&
                      parent.layout == EFS_META_LAYOUT_LOCAL,
                  "K136 LOCAL fixture");
            CHECK(efs_meta_apply_name_in_group(kv, EFS_ROOT_INO, nm, pg) == 1,
                  "K136 LOCAL: every name is the parent group's");
            CHECK(efs_meta_apply_name_in_group(kv, EFS_ROOT_INO, nm, (uint8_t)(pg ^ 2)) == 0,
                  "K136 an entry of another group never owns the parent row");
            CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "K136 split begins after the gate");
            while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
                ;
            CHECK(efs_meta_apply_name_in_group(kv, EFS_ROOT_INO, nm, pg) == same,
                  same ? "K136 hashed, same group: still this log's"
                       : "K136 hashed, other group: left this log (BUSY, retry on the txn path)");
            efs_kv_mem_free(kv);
        }
}

static void test_w36_unlink_before_rename_prepare(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_dentry dent;
    struct efs_meta_row row, parent;
    struct efs_meta_dentry_drop drop;
    struct efs_txn_parts parts = {.n = 1};
    struct efs_txid t = {{0xb6}};
    uint8_t key[EFS_KV_KEY_MAX], dst[EFS_KV_KEY_MAX];
    uint8_t expected[EFS_META_DENT_BYTES], pay[9 + EFS_META_DENT_BYTES];
    uint32_t kl = 0, dl = 0, pn = 0;
    uint64_t ver = 0, after = 0;
    efs_ino_t ino = 0, replacement = 0;
    parts.shard[0] = efs_kv_inode_shard(EFS_ROOT_INO);
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
              efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO,
                                          S_IFREG | 0644, "w36-a", &ino) == EFS_OK &&
              efs_meta_apply_lookup(kv, EFS_ROOT_INO, "w36-a", &dent) == EFS_OK &&
              efs_meta_pack_dentry(&dent, expected, sizeof(expected)) == EFS_OK &&
              efs_kv_key_dentry(parts.shard[0], EFS_ROOT_INO, "w36-a", key, &kl) == EFS_OK &&
              efs_kv_key_dentry(parts.shard[0], EFS_ROOT_INO, "w36-b", dst, &dl) == EFS_OK &&
              efs_txn_ver_get(kv, key, kl, &ver) == EFS_OK,
          "W36 captured rename source");
    CHECK(efs_meta_apply_get_inode(kv, EFS_ROOT_INO, &parent) == EFS_OK &&
              efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, "w36-a",
                                             &dent, &drop) == EFS_OK &&
              drop.del_loc && drop.loc_len == sizeof(expected) &&
              !memcmp(drop.loc_value, expected, sizeof(expected)),
          "W36 server uses captured source bytes");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "w36-a", T0 + 1) == EFS_OK &&
              efs_meta_apply_get_inode(kv, ino, &row) == EFS_ERR_NOT_FOUND &&
              efs_txn_ver_get(kv, key, kl, &after) == EFS_OK && after == ver,
          "W36 unlink before PREPARE removes inode without changing sidecar");
    CHECK(efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, "w36-a",
                                         &dent, &drop) == EFS_ERR_STALE,
          "W36 source removed before capture rejects stale lookup");
    CHECK(efs_txn_prepare_excl(kv, &t, &parts, key, kl, ver,
                                EFS_TXN_DEL, NULL, 0) == EFS_OK,
          "W36 reproduces old version-only source acceptance");
    CHECK(efs_txn_decide(kv, parts.shard[0], &t, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(kv, &t, parts.shard[0], EFS_TXN_ABORT) == EFS_OK,
          "W36 abort old unsafe preparation");
    ++t.bytes[0];
    CHECK(efs_txn_encode_excl_value(pay, sizeof(pay), &pn, expected, sizeof(expected),
                                    EFS_TXN_DEL, NULL, 0) == EFS_OK &&
              efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &t, &parts,
                                     key, kl, pay, pn) == EFS_ERR_STALE &&
              efs_txn_key_busy(kv, key, kl) == EFS_OK &&
              efs_meta_apply_lookup(kv, EFS_ROOT_INO, "w36-b", &dent) == EFS_ERR_NOT_FOUND,
          "W36 exact source rejects absent key without destination or holds");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                      "w36-a", &replacement) == EFS_OK && replacement != ino &&
              efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &t, &parts,
                                     key, kl, pay, pn) == EFS_ERR_STALE &&
              efs_meta_apply_lookup(kv, EFS_ROOT_INO, "w36-a", &dent) == EFS_OK &&
              dent.ino == replacement,
          "W36 exact source rejects unlink/recreate ABA and preserves new name");
    {
        struct efs_meta_dentry old = {.ino = ino, .generation = 1, .type = S_IFREG};
        CHECK(efs_meta_capture_dentry_drop(kv, &parent, EFS_ROOT_INO, "w36-a",
                                             &old, &drop) == EFS_ERR_STALE,
              "W36 source recreated before capture rejects original inode");
    }
    CHECK(efs_meta_pack_dentry(&dent, expected, sizeof(expected)) == EFS_OK &&
              efs_txn_encode_excl_value(pay, sizeof(pay), &pn, expected, sizeof(expected),
                                         EFS_TXN_DEL, NULL, 0) == EFS_OK &&
              efs_txn_apply_prepare(kv, EFS_TXN_EXCL_VALUE, &t, &parts,
                                     key, kl, pay, pn) == EFS_OK &&
              efs_meta_apply_unlink(kv, EFS_ROOT_INO, "w36-a", T0 + 2) == EFS_ERR_BUSY,
          "W36 source PREPARE before unlink still blocks log deletion");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "w36-b", T0 + 2) == EFS_ERR_NOT_FOUND,
          "K293 unlink of an absent name with no intent stays NOT_FOUND");
    CHECK(efs_txn_prepare_excl_value(kv, &t, &parts, dst, dl, NULL,
              EFS_TXN_ABSENT, EFS_TXN_PUT, expected, sizeof(expected)) == EFS_OK &&
              efs_txn_decide(kv, parts.shard[0], &t, EFS_TXN_COMMIT) == EFS_OK,
          "W36 rename decided");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "w36-b", T0 + 2) == EFS_ERR_BUSY,
          "K293 unlink of a decided, unresolved rename destination is retried");
    CHECK(efs_txn_resolve(kv, &t, parts.shard[0], EFS_TXN_COMMIT) == EFS_OK &&
              efs_meta_apply_unlink(kv, EFS_ROOT_INO, "w36-a", T0 + 3) == EFS_ERR_NOT_FOUND &&
              efs_meta_apply_resolve(kv, EFS_ROOT_INO, "w36-b", &dent, &row) == EFS_OK &&
              row.ino == replacement && row.nlink == 1,
          "W36 winning rename resolves to a live destination inode");
    efs_kv_mem_free(kv);
}

/* Retired PREPARE kind 9 is reserved: refused before any mutation. */
static void test_reserved_prepare_kind(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_txid t = {0};
    struct efs_txn_parts parts = {.n = 1};
    uint8_t key[3] = {0, 0, 1}, pay[74] = {0};
    CHECK(efs_txn_apply_prepare(kv, EFS_TXN_RESERVED_9, &t, &parts, key,
                                sizeof(key), pay, sizeof(pay)) == EFS_ERR_PROTO,
          "reserved PREPARE kind 9 refused");
    efs_kv_mem_free(kv);
}

static int content_fence_fail_batch(void *ctx, const struct efs_kv_item *items,
                                   uint32_t count)
{
    (void)ctx;
    CHECK(count == 2 && items[0].op == EFS_KV_PUT && items[1].op == EFS_KV_PUT,
          "D25 exactly one bounded history/stamp batch");
    CHECK(items[0].key[2] == EFS_KV_KIND_CONTENT_FENCE &&
              items[1].key[2] == EFS_KV_KIND_INODE,
          "D25 history and inode commit together");
    return EFS_ERR_IO;
}

static void test_content_fence_history(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row row, after;
    struct efs_fence_history h = {0}, decoded;
    struct efs_meta_chunk chunk;
    struct efs_meta_chunk_view view, saved_view;
    struct efs_meta_pub span = {0};
    struct gc_probe gc;
    uint8_t value[EFS_META_FENCE_BYTES];
    uint32_t len = 0;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "D25 init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "fenced", &ino) == EFS_OK, "D25 create");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0x2501, 0, T0 + 1, "D25 base");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "D25 row");
    CHECK(efs_meta_get_fence_history(kv, ino, row.generation,
                                    EFS_META_FENCE_INODE, &h) == EFS_OK && !h.count,
          "D25 legacy empty history");
    {
        const struct efs_kv_ops *original = kv->ops;
        struct efs_kv_ops fault = *original;
        fault.batch = content_fence_fail_batch;
        kv->ops = &fault;
        CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                           EFS_META_FENCE_INODE, 0, 1, 100, T0 + 2) == EFS_ERR_IO,
              "D25 storage failure propagated");
        kv->ops = original;
        CHECK(efs_meta_apply_get_inode(kv, ino, &after) == EFS_OK &&
                  !memcmp(&row, &after, sizeof(row)), "D25 failed batch leaves inode alone");
        CHECK(efs_meta_get_fence_history(kv, ino, row.generation,
                                        EFS_META_FENCE_INODE, &h) == EFS_OK && !h.count,
              "D25 failed batch leaves history alone");
    }
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, 0, 1, 100, T0 + 2) == EFS_OK,
          "D25 inode logical fence");
    CHECK(efs_meta_apply_get_inode(kv, ino, &after) == EFS_OK &&
              after.base_size == 100 && after.content_epoch == 1,
          "D25 inode stamped");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &chunk) == EFS_OK &&
              chunk.generation == 0x2501 && chunk.content_epoch == 0,
          "D25 fence neither deletes nor restamps old base");
    CHECK(gc_probe(kv, &gc) == 0 && !gc.n, "D25 no in-entry GC");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, 0, 1, 101, T0 + 3) == EFS_ERR_STALE,
          "D25 conflicting same epoch rejected");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation + 1,
                                       EFS_META_FENCE_INODE, 0, 1, 100, T0 + 3) == EFS_ERR_STALE,
          "D25 stale FileID rejected");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation, 0,
                                       0, 1, 100, T0 + 3) == EFS_OK,
          "D25 lane history and stamp atomic");
    CHECK(efs_meta_get_fence_history(kv, ino, row.generation, 0, &h) == EFS_OK &&
              h.count == 1 && h.entries[0].size == 100,
          "D25 lane durable history");
    CHECK(efs_meta_get_fence_history(kv, ino, row.generation + 1, 0, &h) == EFS_OK &&
              !h.count, "D25 FileID histories isolated");
    span.ino = ino;
    span.expected_gen = 0x2501;
    span.candidate_gen = 0x2502;
    span.new_size = 1000;
    span.now = T0 + 4;
    span.content_epoch = 1;
    span.coding_profile_id = EFS_META_PROFILE_K2F1;
    span.delta_off = 500;
    span.delta_len = 100;
    fill_ch(&span.ch);
    CHECK(efs_meta_apply_publish(kv, &span) == EFS_OK, "D25 mixed-age span");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, 1, 2, 700, T0 + 5) == EFS_OK,
          "D25 second inode fence");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation, 0,
                                       1, 2, 700, T0 + 5) == EFS_OK,
          "D25 second lane fence");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_OK,
          "D25 self-contained mixed-age view");
    CHECK(view.base.content_epoch == 0 && view.deltas[0].content_epoch == 1 &&
              view.bytes.parts[0].len == 100 &&
              view.bytes.parts[1].off == 500 && view.bytes.parts[1].len == 100 &&
              view.fence_epoch == 2,
          "D25 per-part epochs/masks captured together");
    saved_view = view;
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, 2, 3, 550, T0 + 6) == EFS_OK,
          "D25 third inode fence");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation, 0,
                                       2, 3, 550, T0 + 6) == EFS_OK,
          "D25 third lane fence");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_OK &&
              view.bytes.parts[0].len == 100 && view.bytes.parts[1].len == 50 &&
              saved_view.bytes.parts[1].len == 100,
          "D25 old view masks immutable across another fence");
    for (uint32_t epoch = 4; epoch <= EFS_FENCE_HISTORY_MAX; ++epoch)
        CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                           EFS_META_FENCE_INODE, epoch - 1, epoch,
                                           1000 - epoch, T0 + epoch) == EFS_OK,
              "D25 append repeated fence, never replace");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "D25 full row");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, row.content_epoch,
                                       row.content_epoch + 1, 0, T0 + 100) == EFS_ERR_BUSY,
          "D25 full history BUSY");
    CHECK(efs_meta_apply_get_inode(kv, ino, &after) == EFS_OK &&
              !memcmp(&row, &after, sizeof(row)), "D25 BUSY changes no inode bytes");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, 0, 1, 100, T0 + 100) == EFS_OK,
          "D25 older exact replay is a no-op even at capacity");
    CHECK(efs_meta_get_fence_history(kv, ino, row.generation,
                                    EFS_META_FENCE_INODE, &h) == EFS_OK &&
              h.count == EFS_FENCE_HISTORY_MAX && h.entries[0].size == 100,
          "D25 full history preserved");
    h.complete_from = 7; /* K208: persisted with the entries */
    CHECK(efs_meta_pack_fence_history(&h, value, sizeof(value), &len) == EFS_OK &&
              len == sizeof(value), "D25 format pack");
    CHECK(efs_meta_unpack_fence_history(value, len, &decoded) == EFS_OK &&
              !memcmp(&h, &decoded, sizeof(h)), "D25 format round trip");
    CHECK(efs_meta_unpack_fence_history(value, len - 1, &decoded) == EFS_ERR_PROTO,
          "D25 truncated history fails closed");
    value[3] = 1;
    CHECK(efs_meta_unpack_fence_history(value, len, &decoded) == EFS_ERR_PROTO,
          "D25 removed format 1 fails closed");
    value[3] = 2;
    CHECK(efs_meta_unpack_fence_history(value, len, &decoded) == EFS_ERR_PROTO,
          "K208 removed format 2 fails closed");
    value[3] = 4;
    CHECK(efs_meta_unpack_fence_history(value, len, &decoded) == EFS_ERR_PROTO,
          "D25 unknown format fails closed");
    value[3] = 3; value[7] = EFS_FENCE_HISTORY_MAX + 1;
    CHECK(efs_meta_unpack_fence_history(value, len, &decoded) == EFS_ERR_PROTO,
          "D25 corrupt count fails closed");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "D25 KV consistency");
    efs_kv_mem_free(kv);
}

/* A fence between the second history read and final lane read must force
 * a fresh collection. Repeated changes must terminate without exposing a
 * mixed snapshot or modifying the caller's previous view. */
static struct {
    struct efs_kv *kv;
    const struct efs_kv_ops *ops;
    efs_ino_t ino;
    uint64_t generation, epoch;
    unsigned history_reads, injected;
    uint8_t authority;
    int continuous;
} fence_read_race;

static int content_fence_racing_get(void *ctx, const uint8_t *key,
                                    uint32_t klen, uint8_t *value, uint32_t *len)
{
    int rc = fence_read_race.ops->get(ctx, key, klen, value, len);
    if (klen == 20 && key[2] == EFS_KV_KIND_CONTENT_FENCE && key[19] == fence_read_race.authority &&
        (++fence_read_race.history_reads % 2) == 0 &&
        (fence_read_race.continuous || !fence_read_race.injected)) {
        const struct efs_kv_ops *wrapped = fence_read_race.kv->ops;
        uint64_t before = fence_read_race.epoch++;
        fence_read_race.kv->ops = fence_read_race.ops;
        CHECK(efs_meta_apply_content_fence(fence_read_race.kv, fence_read_race.ino,
                  fence_read_race.generation, EFS_META_FENCE_INODE, before,
                  before + 1, 100 - before, T0 + before) == EFS_OK,
              "D25 racing inode fence");
        CHECK(efs_meta_apply_content_fence(fence_read_race.kv, fence_read_race.ino,
                  fence_read_race.generation, 0, before, before + 1,
                  100 - before, T0 + before) == EFS_OK, "D25 racing lane fence");
        fence_read_race.kv->ops = wrapped;
        ++fence_read_race.injected;
    }
    return rc;
}

static void test_writer_authority_race(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_kv_ops wrapped;
    struct efs_meta_row row;
    struct efs_meta_writer_view view, saved;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                    "writer-race", &ino) == EFS_OK &&
          efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "writer race fixture");
    memset(&fence_read_race, 0, sizeof(fence_read_race));
    fence_read_race.kv = kv; fence_read_race.ops = kv->ops;
    fence_read_race.ino = ino; fence_read_race.generation = row.generation;
    fence_read_race.authority = EFS_META_FENCE_INODE;
    wrapped = *kv->ops; wrapped.get = content_fence_racing_get; kv->ops = &wrapped;
    CHECK(efs_meta_get_writer_view_tx(kv, ino, row.generation, NULL, NULL, &view) == EFS_OK &&
          view.authority_epoch == 1 && view.history.count == 1 &&
          !view.oldest_complete_epoch && fence_read_race.injected == 1,
          "writer snapshot retries a concurrent fence");
    saved = view;
    fence_read_race.history_reads = fence_read_race.injected = 0;
    fence_read_race.continuous = 1;
    CHECK(efs_meta_get_writer_view_tx(kv, ino, row.generation, NULL, NULL, &view) == EFS_ERR_BUSY &&
          fence_read_race.injected == 4 && !memcmp(&view, &saved, sizeof(view)),
          "writer races are bounded and preserve previous snapshot");
    kv->ops = fence_read_race.ops;
    efs_kv_mem_free(kv);
}

static void test_content_fence_view_race(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_kv_ops wrapped;
    struct efs_meta_row row;
    struct efs_meta_chunk_view view, saved;
    uint8_t key[EFS_KV_KEY_MAX], bad[8] = {0};
    uint32_t kl = 0;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "D25 race init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                    "view-race", &ino) == EFS_OK, "D25 race create");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0x2530, 0, T0 + 1, "D25 race base");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "D25 race row");
    memset(&fence_read_race, 0, sizeof(fence_read_race));
    fence_read_race.kv = kv; fence_read_race.ops = kv->ops;
    fence_read_race.ino = ino; fence_read_race.generation = row.generation;
    wrapped = *kv->ops; wrapped.get = content_fence_racing_get; kv->ops = &wrapped;
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_OK &&
              view.fence_epoch == 1 && view.bytes.parts[0].len == 100 &&
              fence_read_race.injected == 1,
          "D25 fence race retries to a coherent new view");
    saved = view;
    fence_read_race.history_reads = fence_read_race.injected = 0;
    fence_read_race.continuous = 1;
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_ERR_BUSY &&
              fence_read_race.injected == 4 && !memcmp(&view, &saved, sizeof(view)),
          "D25 continual fence races terminate and leave output alone");
    kv->ops = fence_read_race.ops;
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "D25 raced KV valid");
    CHECK(efs_kv_key_lane(efs_kv_lane_shard(ino, 0), ino, row.generation,
                          0, key, &kl) == EFS_OK, "D25 malformed key");
    key[2] = EFS_KV_KIND_CONTENT_FENCE;
    CHECK(efs_kv_put(kv, key, kl, bad, sizeof(bad)) == EFS_OK,
          "D25 inject malformed durable history");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_ERR_PROTO &&
              !memcmp(&view, &saved, sizeof(view)), "D25 malformed history fails closed");
    CHECK(efs_meta_apply_check(kv) == EFS_ERR_PROTO,
          "D25 consistency check rejects malformed history");
    efs_kv_mem_free(kv);
}

static int content_sweep_fail_batch(void *ctx, const struct efs_kv_item *items,
                                    uint32_t count)
{
    (void)ctx;
    CHECK(count <= 3 + EFS_CHUNK_DELTA_MAX && count >= 3,
          "D25 sweep has a fixed mutation bound including GC");
    CHECK(items[0].key[2] == EFS_KV_KIND_CHUNK &&
              items[1].key[2] == EFS_KV_KIND_LANE,
          "D25 sweep commits row, stamp and GC together");
    return EFS_ERR_IO;
}

static void test_content_fence_sweep_cas(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row row;
    struct efs_meta_chunk_view old, view;
    struct efs_meta_chunk replacement;
    struct efs_meta_pub span = {0};
    struct gc_probe gc;
    efs_ino_t ino = 0;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "D25 CAS init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "sweep-cas", &ino) == EFS_OK, "D25 CAS create");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0x2510, 0, T0 + 1, "D25 CAS base");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "D25 CAS row");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, 0, 1, 100, T0 + 2) == EFS_OK,
          "D25 CAS inode fence");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation, 0,
                                       0, 1, 100, T0 + 2) == EFS_OK, "D25 CAS lane fence");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &old) == EFS_OK, "D25 CAS old view");
    fill_ch(&replacement); replacement.generation = 0x2511; replacement.content_epoch = 1;
    replacement.coding_profile_id = EFS_META_PROFILE_K2F1;
    CHECK(efs_meta_apply_sweep_chunk(kv, ino, row.generation, 0, &old, NULL) == EFS_ERR_INVAL,
          "D25 retained prefix cannot be deleted");
    span.ino = ino; span.expected_gen = 0x2510; span.candidate_gen = 0x2511;
    span.new_size = 600; span.content_epoch = 1; span.now = T0 + 3;
    span.coding_profile_id = EFS_META_PROFILE_K2F1;
    span.delta_off = 500; span.delta_len = 100; fill_ch(&span.ch);
    CHECK(efs_meta_apply_publish(kv, &span) == EFS_OK, "D25 CAS concurrent span");
    CHECK(efs_meta_apply_sweep_chunk(kv, ino, row.generation, 0, &old,
                                    &replacement) == EFS_ERR_STALE,
          "D25 stale row cannot sweep a newer publication");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &old) == EFS_OK, "D25 CAS new view");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, 1, 2, 550, T0 + 4) == EFS_OK,
          "D25 CAS newer inode fence");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation, 0,
                                       1, 2, 550, T0 + 4) == EFS_OK, "D25 CAS newer lane fence");
    CHECK(efs_meta_apply_sweep_chunk(kv, ino, row.generation, 0, &old,
                                    &replacement) == EFS_ERR_STALE,
          "D25 stale fence revision cannot publish old materialization");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_OK, "D25 CAS current view");
    replacement.content_epoch = 2;
    replacement.image_owner = (struct efs_opid){.client_uuid = {9}, .session_epoch = 1, .seq = 77}; /* K122: the sweep clears it */
    {
        const struct efs_kv_ops *original = kv->ops;
        struct efs_kv_ops fault = *original;
        struct efs_meta_chunk fresh = replacement;
        struct efs_meta_chunk_view unchanged;
        uint8_t lk[EFS_KV_KEY_MAX], before[EFS_META_LANE_BYTES], after[EFS_META_LANE_BYTES];
        uint32_t kl = 0, bn = sizeof(before), an = sizeof(after);
        fresh.content_epoch = 2; fresh.generation = 0x2519;
        for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; ++i) {
            fresh.nodes[i] += 10;
            fresh.checksums[i][0] ^= 0xff;
        }
        CHECK(efs_kv_key_lane(efs_kv_lane_shard(ino, 0), ino, row.generation,
                              0, lk, &kl) == EFS_OK &&
                  efs_kv_get(kv, lk, kl, before, &bn) == EFS_OK,
              "D25 sweep failure prior lane stamp");
        fault.batch = content_sweep_fail_batch; kv->ops = &fault;
        CHECK(efs_meta_apply_sweep_chunk(kv, ino, row.generation, 0, &view,
                                        &fresh) == EFS_ERR_IO,
              "D25 sweep storage failure propagated");
        kv->ops = original;
        CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                      EFS_MIN_CHUNK_SIZE, &unchanged) == EFS_OK &&
                  !memcmp(&view, &unchanged, sizeof(view)),
              "D25 failed sweep leaves source row intact");
        CHECK(efs_kv_get(kv, lk, kl, after, &an) == EFS_OK && bn == an &&
                  !memcmp(before, after, bn), "D25 failed sweep leaves lane intact");
        CHECK(gc_probe(kv, &gc) == 0 && !gc.n,
              "D25 failed sweep cannot expose live fragments to GC");
    }
    CHECK(efs_meta_apply_sweep_chunk(kv, ino, row.generation, 0, &view,
                                    &replacement) == EFS_OK, "D25 materialized base CAS");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 0,
                                  EFS_MIN_CHUNK_SIZE, &old) == EFS_OK &&
              old.base.generation == 0x2511 && old.base.content_epoch == 2 && !old.ndelta,
          "D25 materialization installs stamped base and clears spans");
    CHECK(old.base.image_stamp > view.base.image_stamp && !old.base.image_owner.seq,
          "K122 sweep_chunk sets image_stamp to the lane seq and clears the owner");
    CHECK(gc_probe(kv, &gc) == 0 && !gc.n, "D25 W54 aliases never queued");
    CHECK(efs_meta_apply_sweep_chunk(kv, ino, row.generation, 0, &view,
                                    &replacement) == EFS_ERR_STALE,
          "D25 old source no longer matches after CAS");
    pub(kv, ino, 64, 65ull * EFS_MIN_CHUNK_SIZE, 0x2520, 0, T0 + 5, "D25 distant row");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation,
                                       EFS_META_FENCE_INODE, 2, 3, 100, T0 + 6) == EFS_OK,
          "D25 CAS delete inode fence");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation, 0,
                                       2, 3, 100, T0 + 6) == EFS_OK, "D25 CAS delete lane fence");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 64,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_OK &&
              !view.bytes.parts[0].len, "D25 distant row wholly fenced");
    CHECK(efs_meta_apply_sweep_chunk(kv, ino, row.generation, 64, &view, NULL) == EFS_OK,
          "D25 versioned dead-row delete");
    CHECK(efs_meta_get_chunk_view(kv, ino, row.generation, 64,
                                  EFS_MIN_CHUNK_SIZE, &view) == EFS_ERR_NOT_FOUND,
          "D25 deleted row absent");
    CHECK(gc_probe(kv, &gc) == 0 && gc.n == 1 && gc_probe_find(&gc, 0x2520, 0, 64),
          "D25 dead object queued for GC");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "D25 CAS consistency");
    efs_kv_mem_free(kv);
}

static void test_gc_fold_live_alias(void)
{
    for (unsigned variant = 0; variant < 6; ++variant) {
        struct efs_kv *kv = efs_kv_mem_create();
        efs_ino_t ino = 0;
        struct efs_meta_pub p = {0};
        struct efs_meta_chunk got;
        struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
        struct gc_probe pr;
        uint32_t nd = 0;
        uint64_t newest = 0;
        const uint64_t span_gen = 0x5401;
        int tombstone = variant == 2 || variant == 3;
        int same_gen = variant == 0 || variant == 2;

        CHECK(kv != NULL, "W54 kv");
        CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "W54 init");
        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO,
                                        S_IFREG | 0644, "fold", &ino) == EFS_OK,
              "W54 create");
        p.ino = ino;
        p.new_size = EFS_MIN_CHUNK_SIZE;
        p.now = T0 + 1;
        p.candidate_gen = span_gen;
        p.coding_profile_id = EFS_META_PROFILE_K2F1;
        p.delta_off = 100;
        p.delta_len = 200;
        fill_ch(&p.ch);
        CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "W54 span");
        CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds,
                                             EFS_CHUNK_DELTA_MAX, &nd,
                                             &newest) == EFS_OK && nd == 1,
              "W54 span observation");
        p.delta_off = p.delta_len = 0;
        p.delta_base_n = nd;
        p.delta_base_seq = newest;
        if (tombstone) {
            p.candidate_gen = 0x5402;
            CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK,
                  "W54 initial alias fold");
            CHECK(gc_probe(kv, &pr) == 0 && pr.n == 0,
                  "W54 initial alias fold keeps live fragments");
            CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds,
                                                 EFS_CHUNK_DELTA_MAX, &nd,
                                                 &newest) == EFS_OK && nd == 1 &&
                      ds[0].len == 0,
                  "W54 tombstone retained");
            p.expected_gen = 0x5402;
            p.delta_base_n = nd;
            p.delta_base_seq = newest;
        }
        p.candidate_gen = same_gen ? span_gen : 0x5403;
        p.fresh_object = variant == 5; /* identical bytes, separate PUT objects */
        if (variant == 0 || variant == 4) {
            /* Same-generation protection is independent of the placement
             * alias check; the distinct-generation control is truly dead. */
            for (unsigned f = 0; f < EFS_NUM_FRAGMENTS; ++f)
                p.ch.checksums[f][0] ^= 0x80;
        }
        CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "W54 fold");
        CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
                  got.generation == p.candidate_gen,
              "W54 replacement base installed");
        CHECK(gc_probe(kv, &pr) == 0 &&
                  pr.n == (variant >= 4 ? 1 : 0),
              "W54 only distinct dead objects queued");
        CHECK(!gc_probe_find(&pr, p.candidate_gen, 0, 0),
              "W54 no GC for live base identity");
        if (variant >= 4)
            CHECK(gc_probe_find(&pr, span_gen, 0, 0),
                  "W54 dead span still reclaimed");
        CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK,
              "W54 fold replay idempotent");
        CHECK(gc_probe(kv, &pr) == 0 &&
                  pr.n == (variant >= 4 ? 1 : 0),
              "W54 replay adds no GC");
        CHECK(efs_meta_apply_check(kv) == EFS_OK, "W54 metadata check");
        efs_kv_mem_free(kv);
    }
}

struct gc_many_probe { efs_ino_t ino; unsigned n; uint16_t bits[420]; };
static int gc_many_cb(void *arg, const uint8_t *key, uint32_t kl,
                       const uint8_t *val, uint32_t vl)
{
    struct gc_many_probe *p = arg;
    (void)val; (void)vl;
    if (kl < 24 || gc_rd64(key + 3) != p->ino) return 0;
    uint32_t ci = ((uint32_t)key[20] << 24) | ((uint32_t)key[21] << 16) |
                  ((uint32_t)key[22] << 8) | key[23];
    uint64_t gen = gc_rd64(key + 11);
    unsigned chunk = ci / EFS_META_LANES;
    CHECK(chunk < 420 && gen >= 0x6200 + chunk * 16 &&
              gen <= 0x6208 + chunk * 16, "W62 exact dead identity");
    if (chunk < 420 && gen >= 0x6200 + chunk * 16 && gen <= 0x6208 + chunk * 16)
        p->bits[chunk] |= (uint16_t)(1u << (gen - (0x6200 + chunk * 16)));
    p->n++; return 0;
}
static void test_gc_delta_batch_boundary(void)
{
    /* truncate=1: the D25 sweep after a truncate to 0 reclaims every base
     * and delta, and a failed sweep batch keeps every reference. */
    for (int truncate = 0; truncate < 2; truncate++) {
        struct efs_kv *kv = efs_kv_mem_create();
        efs_ino_t ino = 0; struct efs_meta_row row;
        struct gc_many_probe probe = {0};
        uint8_t prefix[3]; uint32_t plen;
        CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "W62 init");
        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                         "gc-many", &ino) == EFS_OK, "W62 create");
        CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "W62 row");
        for (unsigned c = 0; c < 13u; c++) {
            uint32_t ci = c * EFS_META_LANES;
            uint64_t base = 0x6200 + c * 16;
            pub(kv, ino, ci, (uint64_t)(ci + 1) * EFS_MIN_CHUNK_SIZE,
                base, 0, T0 + 1, "W62 base");
            for (unsigned d = 1; d <= EFS_CHUNK_DELTA_MAX; d++) {
                struct efs_meta_pub span = {0};
                span.ino = ino; span.chunk_index = ci; span.expected_gen = base;
                span.candidate_gen = base + d; span.delta_off = d * 100;
                span.delta_len = 10; span.content_epoch = row.content_epoch;
                span.coding_profile_id = EFS_META_PROFILE_K2F1;
                span.new_size = (uint64_t)(ci + 1) * EFS_MIN_CHUNK_SIZE;
                span.now = T0 + 1 + d; fill_ch(&span.ch);
                CHECK(efs_meta_apply_publish(kv, &span) == EFS_OK, "W62 delta");
            }
        }
        if (!truncate) CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "gc-many", T0+20) == EFS_OK, "W62 unlink");
        else CHECK(trunc_to(kv, ino, 0) == EFS_OK, "W62 truncate");
        CHECK(efs_kv_mem_fail_next_batch(kv) == EFS_OK, "W62 fail batch");
        uint32_t selected[EFS_META_SWEEP_BATCH_MAX], count = 0;
        if (!truncate)
            CHECK(efs_meta_lane_sweep_select(kv,ino,row.generation,0,selected,&count)==EFS_OK && count==8,
                  "bounded sweep selects eight exact keys");
        int rc = truncate ? sweep_once(kv, ino, 0) :
            efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,selected,count);
        CHECK(rc == EFS_ERR_IO, "W62 failed cleanup visible");
        CHECK(chunk_present(kv, ino, row.generation, 0), "W62 failure retains reference");
        if (truncate) {
            sweep_all(kv, ino);
        } else {
            CHECK(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,selected,count)==EFS_ERR_BUSY,
                  "one bounded batch retains remaining work");
            CHECK(!chunk_present(kv,ino,row.generation,7*EFS_META_LANES) &&
                  chunk_present(kv,ino,row.generation,8*EFS_META_LANES),"exact batch boundary");
            CHECK(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,selected,count)==EFS_ERR_BUSY,
                  "replaying exact batch cannot consume next batch");
            CHECK(chunk_present(kv,ino,row.generation,8*EFS_META_LANES),"replay preserves next batch");
            uint32_t bad[2]={selected[1],selected[0]};
            CHECK(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,bad,2)==EFS_ERR_INVAL,
                  "reject unsorted key set before writes");
            CHECK(efs_meta_lane_sweep_select(kv,ino,row.generation,0,selected,&count)==EFS_OK && count==5,
                  "next proposal selects remaining keys");
            CHECK(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,selected,count)==EFS_OK,
                  "last bounded batch drains lane");
            CHECK(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,selected,count)==EFS_OK,
                  "last batch replay is idempotent");
        }
        probe.ino = ino;
        for (unsigned anchor = 1; anchor <= 2; anchor++) {
            CHECK(efs_kv_key_gc_prefix(anchor, prefix, &plen) == EFS_OK, "W62 prefix");
            CHECK(efs_kv_scan_prefix(kv, prefix, plen, gc_many_cb, &probe) == EFS_OK, "W62 scan");
        }
        CHECK(probe.n == 13 * (1 + EFS_CHUNK_DELTA_MAX), "W62 no missing GC generations");
        for (unsigned c = 0; c < 13; c++) {
            CHECK(probe.bits[c] == 0x1ff, "W62 all base and eight deltas queued");
            CHECK(!chunk_present(kv, ino, row.generation, c * EFS_META_LANES), "W62 row deleted");
            for (unsigned d = 0; d <= EFS_CHUNK_DELTA_MAX; d++)
                gc_ack_all(kv, ino, 0x6200 + c*16 + d, 0, c*EFS_META_LANES, "W62 collect");
        }
        probe.n=0;
        for (unsigned anchor=1;anchor<=2;anchor++) {
            efs_kv_key_gc_prefix(anchor,prefix,&plen);
            efs_kv_scan_prefix(kv,prefix,plen,gc_many_cb,&probe);
        }
        CHECK(!probe.n, "W62 all identities retired");
        efs_kv_mem_free(kv);
    }
}

/* D25: a shrink into a chunk clips the boundary row in place; its
 * fragment set stays live (no GC record), and an unlink still reclaims it
 * through the row's real checksums. */
static void test_gc_tail_alias(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row r;
    struct efs_meta_chunk got;
    struct gc_probe pr;
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    uint8_t ack_bits = 0;
    uint64_t gen = 0;
    int i;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "ta", &ino) == EFS_OK && ino,
          "create");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xD1, 0, T0 + 1, "pub0");
    CHECK(trunc_to(kv, ino, 4000) == EFS_OK, "shrink into the chunk");
    sweep_all(kv, ino);
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 0, "a clip emits no GC record");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK &&
              got.generation == 0xD1 && got.base_clip == 4000,
          "boundary row live and clipped");

    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row pre-unlink");
    gen = r.generation;
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "ta", T0 + 3) == EFS_OK,
          "unlink");
    CHECK(efs_meta_apply_lane_sweep(kv, ino, gen, 0) == EFS_OK, "sweep");
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 1 &&
          gc_probe_find(&pr, 0xD1, 0, 0),
          "unlink sweep records the clipped gen");
    CHECK(efs_meta_unpack_gc(pr.val, EFS_META_GC_VAL, nodes, &ack_bits,
                             sums) == EFS_OK,
          "unpack");
    for (i = 0; i < EFS_NUM_FRAGMENTS; i++)
        CHECK(sums[i][0] == (uint8_t)(0x10 + i), "real sums swept");
    gc_ack_all(kv, ino, 0xD1, 0, 0, "ack 0xD1");
    CHECK(gc_probe(kv, &pr) == 0 && pr.n == 0, "retired");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* D26: the pending-GC watermark tracks records through insert (publish
 * supersede, lane sweep) and removal (GC_ACK retire), folds inserts that
 * land while unknown into the derive (upward only, never undercounts),
 * and clamps back to zero via zero_if only when nothing raced. */
static int wm_count_cb(void *user, const uint8_t *key, uint32_t klen,
                       const uint8_t *val, uint32_t vlen)
{
    uint64_t *n = user;

    (void)key;
    (void)val;
    if (klen == 24 && vlen >= EFS_META_GC_VAL)
        (*n)++;
    return 0;
}

static uint64_t wm_count_anchor(struct efs_kv *kv, uint32_t anch)
{
    uint8_t pre[EFS_KV_KEY_MAX];
    uint32_t plen = 0;
    uint64_t n = 0;

    if (efs_kv_key_gc_prefix(anch, pre, &plen) != EFS_OK)
        return UINT64_MAX;
    if (efs_kv_scan_prefix(kv, pre, plen, wm_count_cb, &n) != EFS_OK)
        return UINT64_MAX;
    return n;
}

static void test_gc_watermark(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r;
    struct efs_gc_ack_item ack;
    efs_ino_t ino = 0;
    uint64_t gen = 0;
    uint32_t anch;
    int64_t p0;
    int i;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "wm", &ino) == EFS_OK && ino, "create");
    anch = efs_kv_anchor_shard(efs_kv_lane_shard(ino, 0));

    /* Unknown (post-recovery/import) state: inserts accumulate out of
     * sight of a peek until the derive folds them in. */
    efs_meta_gc_pending_invalidate(anch);
    CHECK(efs_meta_gc_pending_peek(anch) < 0, "unknown after invalidate");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xF1, 0, T0 + 1, "pub0");
    CHECK(efs_meta_gc_pending_peek(anch) < 0, "first publish queues no GC");
    {
        struct efs_meta_chunk newc;

        fill_ch(&newc);
        for (i = 0; i < EFS_NUM_FRAGMENTS; i++)
            newc.checksums[i][0] = (uint8_t)(0x60 + i);
        pub_ch(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xF2, 0xF1, T0 + 2, &newc,
               "re-pub0");
    }
    CHECK(efs_meta_gc_pending_peek(anch) < 0, "bump while unknown stays hidden");
    CHECK(wm_count_anchor(kv, anch) == 1, "scan sees the superseded record");
    efs_meta_gc_pending_derived(anch, 1);
    p0 = efs_meta_gc_pending_peek(anch);
    /* The scan counted the record and the fold adds the queued bump:
     * upward only, never undercounts. */
    CHECK(p0 == 2, "insert while unknown folds into the derive");

    /* A partial ack keeps the record and the watermark; retiring lowers.
     * A replayed ack is a no-op for the count. */
    memset(&ack, 0, sizeof(ack));
    ack.ino = ino;
    ack.gen = 0xF1;
    ack.lane = 0;
    ack.ci = 0;
    ack.frag = 0;
    CHECK(efs_meta_apply_gc_ack(kv, &ack, 1) == EFS_OK, "ack 1");
    CHECK(efs_meta_gc_pending_peek(anch) == p0, "partial ack keeps count");
    ack.frag = 1;
    CHECK(efs_meta_apply_gc_ack(kv, &ack, 1) == EFS_OK, "ack 2");
    ack.frag = 2;
    CHECK(efs_meta_apply_gc_ack(kv, &ack, 1) == EFS_OK, "ack 3");
    CHECK(wm_count_anchor(kv, anch) == 0, "record retired");
    CHECK(efs_meta_gc_pending_peek(anch) == p0 - 1, "retire lowers");
    CHECK(efs_meta_apply_gc_ack(kv, &ack, 1) == EFS_OK, "ack replay");
    CHECK(efs_meta_gc_pending_peek(anch) == p0 - 1, "replay keeps count");

    /* Lane sweep bumps per swept record; its acks lower. */
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row pre-unlink");
    gen = r.generation;
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "wm", T0 + 3) == EFS_OK,
          "unlink");
    CHECK(efs_meta_apply_lane_sweep(kv, ino, gen, 0) == EFS_OK, "sweep");
    CHECK(efs_meta_gc_pending_peek(anch) == p0, "sweep bumps one");
    gc_ack_all(kv, ino, 0xF2, 0, 0, "ack swept");
    CHECK(efs_meta_gc_pending_peek(anch) == p0 - 1, "ack lowers again");
    CHECK(wm_count_anchor(kv, anch) == 0, "drained");

    /* Upward drift clamps only when a full pass found nothing and no
     * note raced it (a stale expect fails). */
    efs_meta_gc_pending_note(anch, 1); /* counted, nothing live */
    CHECK(efs_meta_gc_pending_zero_if(anch, p0 - 1) == 0,
          "stale expect fails");
    CHECK(efs_meta_gc_pending_zero_if(anch, p0) == 1, "zeroed");
    CHECK(efs_meta_gc_pending_peek(anch) == 0, "empty pass is a peek");

    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* D26: a follower applies GC records for a whole tenure while its
 * watermark is unknown (it never derives). The derive on election must
 * not add those inserts on top of a scan that already counts them: only
 * the latest apply's inserts (perhaps uncommitted) are folded in. */
static void test_gc_pending_follower_derive(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_chunk newc;
    efs_ino_t ino = 0;
    uint32_t anch;
    int i, f;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "gcp", &ino) == EFS_OK && ino, "create");
    anch = efs_kv_anchor_shard(efs_kv_lane_shard(ino, 0));
    efs_meta_gc_pending_invalidate(anch);

    /* Follower tenure: three superseding publishes queue three records;
     * the first is retired (its acks' lowers are dropped while unknown). */
    efs_meta_gc_pending_apply_start();
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xA1, 0, T0 + 1, "gcp0");
    for (i = 0; i < 3; i++) {
        efs_meta_gc_pending_apply_start();
        fill_ch(&newc);
        for (f = 0; f < EFS_NUM_FRAGMENTS; f++)
            newc.checksums[f][0] = (uint8_t)(0x80 + 0x10 * i + f);
        pub_ch(kv, ino, 0, EFS_MIN_CHUNK_SIZE, (uint64_t)0xA2 + i,
               (uint64_t)0xA1 + i, T0 + 2 + i, &newc, "gcp re-pub");
    }
    efs_meta_gc_pending_apply_start();
    gc_ack_all(kv, ino, 0xA1, 0, 0, "gcp ack");
    CHECK(wm_count_anchor(kv, anch) == 2, "two records live");

    /* Elected: begin, scan, derive. All inserts were before the latest
     * apply began, so the scan's count stands (was 2 + 3 = 5). */
    efs_meta_gc_pending_begin(anch);
    efs_meta_gc_pending_derived(anch, wm_count_anchor(kv, anch));
    CHECK(efs_meta_gc_pending_peek(anch) == 2, "derive equals live records");

    /* An insert in the latest apply may be uncommitted at scan time:
     * begin keeps it (upward only), never drops it. */
    efs_meta_gc_pending_invalidate(anch);
    efs_meta_gc_pending_apply_start();
    fill_ch(&newc);
    for (f = 0; f < EFS_NUM_FRAGMENTS; f++)
        newc.checksums[f][0] = (uint8_t)(0xE0 + f);
    pub_ch(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xA5, 0xA4, T0 + 9, &newc,
           "gcp in-flight");
    efs_meta_gc_pending_begin(anch);
    efs_meta_gc_pending_derived(anch, 2); /* scan missed the new record */
    CHECK(efs_meta_gc_pending_peek(anch) == 3, "in-flight insert kept");

    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* ---- W154 degraded marks ---- */
struct dg_collect {
    uint64_t n;
    struct efs_meta_degraded last;
    int bad;
};

static int dg_collect_cb(void *user, const uint8_t *key, uint32_t klen,
                         const uint8_t *val, uint32_t vlen)
{
    struct dg_collect *c = user;

    c->n++;
    if (efs_meta_unpack_degraded(key, klen, val, vlen, &c->last) != EFS_OK)
        c->bad++;
    return 0;
}

static struct dg_collect dg_scan(struct efs_kv *kv, uint32_t anch)
{
    struct dg_collect c;
    uint8_t pre[EFS_KV_KEY_MAX];
    uint32_t plen = 0;

    memset(&c, 0, sizeof(c));
    if (efs_kv_key_degraded_prefix(anch, pre, &plen) != EFS_OK ||
        efs_kv_scan_prefix(kv, pre, plen, dg_collect_cb, &c) != EFS_OK)
        c.bad = -1;
    return c;
}

static int dg_pub(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, uint64_t expect,
                  uint8_t missing, uint32_t doff, uint32_t dlen, uint32_t base_n,
                  uint64_t base_seq, uint8_t tag)
{
    struct efs_meta_pub p;
    struct efs_meta_row r;

    memset(&p, 0, sizeof(p));
    if (efs_meta_apply_get_inode(kv, ino, &r) != EFS_OK)
        return EFS_ERR_NOT_FOUND;
    p.ino = ino;
    p.new_size = 128 * 1024;
    p.expected_gen = expect;
    p.candidate_gen = gen;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = r.content_epoch;
    p.now = T0 + gen;
    fill_ch(&p.ch);
    p.ch.checksums[0][1] = tag;
    p.delta_off = doff;
    p.delta_len = dlen;
    p.delta_base_n = base_n;
    p.delta_base_seq = base_seq;
    if (!dlen && !base_n) {
        /* A full image folds whatever list (tombstones too) is there. */
        struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
        if (efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX,
                                            &p.delta_base_n, &p.delta_base_seq) != EFS_OK)
            p.delta_base_n = 0, p.delta_base_seq = 0;
    }
    p.missing_mask = missing;
    return efs_meta_apply_publish(kv, &p);
}

static void dg_from(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, uint8_t missing,
                    uint8_t tag, struct efs_meta_degraded *d)
{
    struct efs_meta_row r;

    memset(d, 0, sizeof(*d));
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "dg row");
    d->ino = ino;
    d->inode_gen = r.generation;
    d->object_gen = gen;
    d->missing_mask = missing;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        d->nodes[i] = (efs_node_id_t)(i + 1);
        d->checksums[i][0] = (uint8_t)(0x10 + i);
    }
    d->checksums[0][1] = tag;
}

static int dg_gc_bits(struct efs_kv *kv, uint32_t anch, efs_ino_t ino, uint64_t gen,
                      uint8_t *bits)
{
    uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_GC_VAL], sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint32_t kl = 0, vl = sizeof(val);
    int rc = efs_kv_key_gc(anch, ino, gen, 0, 0, key, &kl);

    if (rc == EFS_OK)
        rc = efs_kv_get(kv, key, kl, val, &vl);
    if (rc == EFS_OK)
        rc = efs_meta_unpack_gc(val, vl, nodes, bits, sums);
    return rc;
}

static void test_degraded_marks(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_degraded d;
    struct dg_collect c;
    struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
    efs_ino_t ino = 0, ino2 = 0;
    uint32_t anch, nd = 0;
    uint64_t newest = 0;
    uint8_t bits = 0;
    int out = -1;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "dg", &ino) == EFS_OK && ino, "create");
    anch = efs_kv_anchor_shard(efs_kv_lane_shard(ino, 0));
    efs_meta_degraded_count_invalidate(anch);
    efs_meta_degraded_count_derived(anch, 0);

    /* A degraded publication records exactly one mark in its own batch. */
    CHECK(dg_pub(kv, ino, 0xA1, 0, 3, 0, 0, 0, 0, 1) == EFS_ERR_INVAL,
          "two missing fragments are refused");
    CHECK(dg_scan(kv, anch).n == 0, "refused publish writes nothing");
    CHECK(dg_pub(kv, ino, 0xA1, 0, 4, 0, 0, 0, 0, 1) == EFS_OK, "degraded base");
    c = dg_scan(kv, anch);
    CHECK(c.n == 1 && !c.bad, "one mark");
    CHECK(c.last.ino == ino && c.last.object_gen == 0xA1 && c.last.missing_mask == 4 &&
              c.last.chunk_index == 0 && c.last.nodes[2] == 3 &&
              c.last.checksums[0][1] == 1, "mark names object and placement");
    CHECK(efs_meta_degraded_count_peek(anch) == 1, "count 1");
    CHECK(efs_meta_degraded_live(kv, &c.last) == 1, "base object live");
    CHECK(dg_pub(kv, ino, 0xA1, 0, 4, 0, 0, 0, 0, 1) == EFS_OK, "replay");
    CHECK(dg_scan(kv, anch).n == 1 && efs_meta_degraded_count_peek(anch) == 1,
          "replay adds no mark");

    /* A rewrite of the chunk retires the superseded object's mark. */
    CHECK(dg_pub(kv, ino, 0xB2, 0xA1, 0, 0, 0, 0, 0, 2) == EFS_OK, "clean rewrite");
    CHECK(dg_scan(kv, anch).n == 0, "rewrite retired the mark");
    CHECK(efs_meta_degraded_count_peek(anch) == 0, "count 0");

    /* A degraded span is marked; the fold that supersedes it retires it. */
    CHECK(dg_pub(kv, ino, 0xC3, 0xB2, 1, 0, 4096, 0, 0, 3) == EFS_OK, "degraded span");
    c = dg_scan(kv, anch);
    CHECK(c.n == 1 && c.last.object_gen == 0xC3 && c.last.missing_mask == 1, "span mark");
    CHECK(efs_meta_degraded_live(kv, &c.last) == 1, "span live");
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX, &nd,
                                          &newest) == EFS_OK && nd == 1, "one span");
    CHECK(dg_pub(kv, ino, 0xD4, 0xB2, 2, 0, 0, nd, newest, 4) == EFS_OK,
          "degraded fold");
    c = dg_scan(kv, anch);
    CHECK(c.n == 1 && c.last.object_gen == 0xD4 && c.last.missing_mask == 2,
          "fold retired the span's mark and recorded its own");
    CHECK(efs_meta_degraded_count_peek(anch) == 1, "count follows");

    /* Rebuilt while live: the mark goes, no GC record; then idempotent. */
    dg_from(kv, ino, 0xD4, 2, 4, &d);
    CHECK(efs_meta_degraded_live(kv, &d) == 1, "fold live");
    CHECK(efs_meta_apply_degraded_clear(kv, &d, 1, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_CLEARED, "clear rebuilt");
    CHECK(dg_scan(kv, anch).n == 0 && efs_meta_degraded_count_peek(anch) == 0, "cleared");
    CHECK(dg_gc_bits(kv, anch, ino, 0xD4, &bits) == EFS_ERR_NOT_FOUND,
          "live rebuild queues no GC");
    CHECK(efs_meta_apply_degraded_clear(kv, &d, 1, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_ABSENT, "clear replay is a no-op");


    /* A clear decided for other content never deletes a newer mark. */
    CHECK(dg_pub(kv, ino, 0xE5, 0xD4, 1, 0, 0, 0, 0, 5) == EFS_OK, "degraded E5");
    dg_from(kv, ino, 0xE5, 1, 6, &d); /* wrong checksum tag */
    CHECK(efs_meta_apply_degraded_clear(kv, &d, 0, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_ABSENT, "mismatched clear refused");
    CHECK(dg_scan(kv, anch).n == 1, "mark kept");
    CHECK(efs_meta_degraded_live(kv, &d) == EFS_ERR_PROTO,
          "a row disagreeing with the mark fails closed");

    /* Rebuild racing a rewrite: the rewrite retires the mark and queues GC
     * for the dead object; the GC already visited the rebuilt node (its
     * bit acked) when the rebuild's clear applies: the bit is reset. */
    dg_from(kv, ino, 0xE5, 1, 5, &d);
    CHECK(dg_pub(kv, ino, 0xF6, 0xE5, 0, 0, 0, 0, 0, 7) == EFS_OK, "rewrite wins");
    CHECK(dg_scan(kv, anch).n == 0, "mark retired by the rewrite");
    CHECK(efs_meta_degraded_live(kv, &d) == 0, "E5 dead");
    CHECK(dg_gc_bits(kv, anch, ino, 0xE5, &bits) == EFS_OK && bits == 0, "GC queued");
    {
        struct efs_gc_ack_item a = {.ino = ino, .gen = 0xE5, .lane = 0, .ci = 0, .frag = 0};
        CHECK(efs_meta_apply_gc_ack(kv, &a, 1) == EFS_OK, "GC acked fragment 0");
    }
    CHECK(efs_meta_apply_degraded_clear(kv, &d, 1, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_ORPHANED, "late rebuild is orphaned");
    CHECK(dg_gc_bits(kv, anch, ino, 0xE5, &bits) == EFS_OK && bits == 0,
          "fragment 0 queued again");
    gc_ack_all(kv, ino, 0xE5, 0, 0, "drain E5");
    CHECK(dg_gc_bits(kv, anch, ino, 0xE5, &bits) == EFS_ERR_NOT_FOUND, "E5 drained");
    CHECK(efs_meta_apply_degraded_clear(kv, &d, 1, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_ORPHANED, "after the GC retired");
    CHECK(dg_gc_bits(kv, anch, ino, 0xE5, &bits) == EFS_OK && bits == 6,
          "one-fragment GC record for the rebuilt copy");
    gc_ack_all(kv, ino, 0xE5, 0, 0, "drain again");

    /* A mark whose object went with an unlink is stale: retired, no GC. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "dg2", &ino2) == EFS_OK && ino2, "create 2");
    CHECK(dg_pub(kv, ino2, 0x71, 0, 4, 0, 0, 0, 0, 8) == EFS_OK, "degraded 2");
    c = dg_scan(kv, efs_kv_anchor_shard(efs_kv_lane_shard(ino2, 0)));
    CHECK(c.n == 1, "mark 2");
    d = c.last;
    {
        struct efs_meta_row r;
        CHECK(efs_meta_apply_get_inode(kv, ino2, &r) == EFS_OK, "row 2");
        CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "dg2", T0 + 9) == EFS_OK, "unlink 2");
        CHECK(efs_meta_apply_lane_sweep(kv, ino2, r.generation, 0) == EFS_OK, "sweep 2");
    }
    CHECK(efs_meta_degraded_live(kv, &d) == 0, "unlinked object is not live");
    CHECK(efs_meta_apply_degraded_clear(kv, &d, 0, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_CLEARED, "stale mark retired");
    CHECK(dg_scan(kv, efs_kv_anchor_shard(efs_kv_lane_shard(ino2, 0))).n == 0, "gone");

    /* Malformed rows fail closed. */
    {
        uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_DEGRADED_VAL];
        uint32_t kl = 0;
        dg_from(kv, ino, 0x99, 4, 0, &d);
        efs_meta_pack_degraded(val, &d);
        CHECK(efs_kv_key_degraded(anch, ino, 0x99, 0, 0, key, &kl) == EFS_OK, "key");
        CHECK(efs_meta_unpack_degraded(key, kl, val, sizeof(val), &d) == EFS_OK, "round trip");
        val[8] = 6;
        CHECK(efs_meta_unpack_degraded(key, kl, val, sizeof(val), &d) == EFS_ERR_PROTO,
              "two-fragment mask refused");
        val[8] = 4;
        CHECK(efs_meta_unpack_degraded(key, kl, val, sizeof(val) - 1, &d) == EFS_ERR_PROTO,
              "short row refused");
        key[19] = 1;
        CHECK(efs_meta_unpack_degraded(key, kl, val, sizeof(val), &d) == EFS_ERR_PROTO,
              "lane that does not match the chunk refused");
    }
    /* A mark applied while the count is unknown (a follower, before any
     * pass) is in the rows the derive scan counts: it must not count twice,
     * or the leader reports marks that are gone (k37 step 3, `Degraded
     * chunks: 8` with every mark retired). An insert during the scan may
     * still overshoot, never undershoot. */
    {
        efs_ino_t ino3 = 0;
        uint32_t a3;
        int64_t rows;

        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                         "dg-unknown", &ino3) == EFS_OK && ino3, "create 3");
        a3 = efs_kv_anchor_shard(efs_kv_lane_shard(ino3, 0));
        efs_meta_degraded_count_invalidate(a3);
        CHECK(dg_pub(kv, ino3, 0x1E5, 0, 4, 0, 0, 0, 0, 7) == EFS_OK, "mark while unknown");
        CHECK(efs_meta_degraded_count_peek(a3) == -1, "count unknown");
        efs_meta_gc_pending_apply_start(); /* a later apply began: the mark is committed */
        efs_meta_degraded_count_begin(a3);
        rows = (int64_t)dg_scan(kv, a3).n;
        efs_meta_degraded_count_derived(a3, (uint64_t)rows);
        CHECK(rows >= 1 && efs_meta_degraded_count_peek(a3) == rows, "derived once, not twice");
        dg_from(kv, ino3, 0x1E5, 4, 7, &d);
        CHECK(efs_meta_apply_degraded_clear(kv, &d, 1, &out) == EFS_OK &&
                  out == EFS_META_DEGRADED_CLEARED, "clear the unknown-time mark");
        CHECK(efs_meta_degraded_count_peek(a3) == (int64_t)dg_scan(kv, a3).n,
              "count follows the rows");
        efs_meta_degraded_count_invalidate(a3);
        efs_meta_degraded_count_begin(a3);
        rows = (int64_t)dg_scan(kv, a3).n;
        CHECK(dg_pub(kv, ino3, 0x1F6, 0x1E5, 4, 0, 0, 0, 0, 8) == EFS_OK, "mark during the scan");
        efs_meta_degraded_count_derived(a3, (uint64_t)rows); /* the scan missed it */
        CHECK(efs_meta_degraded_count_peek(a3) == rows + 1, "an insert during the scan is kept");
    }
    /* A mark is noted after its batch is staged but before the apply scope
     * commits (efs_kv_lsm_apply_end), and the derive scan reads the committed
     * table: begin must keep the latest apply's mark, or the count misses it
     * and the rebuild pass may treat the anchor as clean. */
    {
        efs_ino_t ino4 = 0;
        uint32_t a4;
        int64_t rows;

        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                         "dg-inflight", &ino4) == EFS_OK && ino4, "create 4");
        a4 = efs_kv_anchor_shard(efs_kv_lane_shard(ino4, 0));
        efs_meta_degraded_count_invalidate(a4);
        rows = (int64_t)dg_scan(kv, a4).n; /* the committed table, before the apply */
        efs_meta_gc_pending_apply_start();
        CHECK(dg_pub(kv, ino4, 0x2A1, 0, 4, 0, 0, 0, 0, 9) == EFS_OK, "mark in the latest apply");
        efs_meta_degraded_count_begin(a4);
        efs_meta_degraded_count_derived(a4, (uint64_t)rows); /* the scan missed it */
        CHECK(efs_meta_degraded_count_peek(a4) == rows + 1, "the in-flight mark is kept");
        CHECK(efs_meta_degraded_count_peek(a4) == (int64_t)dg_scan(kv, a4).n,
              "count equals the rows once committed");
    }
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* K35: a client fsync marks a published object degraded when COMMIT proved
 * two of its fragments durable but not the third (EFS_MD_CMD_DEGRADED_MARK). */
static void test_degraded_mark_after_publish(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r;
    struct dg_collect c;
    struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
    efs_ino_t ino = 0;
    uint32_t anch, nd = 0;
    uint64_t newest = 0;
    int added = -1, out = -1;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "k35", &ino) == EFS_OK && ino, "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    anch = efs_kv_anchor_shard(efs_kv_lane_shard(ino, 0));
    efs_meta_degraded_count_invalidate(anch);
    efs_meta_degraded_count_derived(anch, 0);
    CHECK(dg_pub(kv, ino, 0xA1, 0, 0, 0, 0, 0, 0, 1) == EFS_OK, "full base");
    CHECK(dg_scan(kv, anch).n == 0, "no mark for a full stripe");

    /* Invalid requests write nothing. */
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xA1, 0, 3, 3, &added) ==
              EFS_ERR_INVAL && !added, "fragment index out of range");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xA1, 0, 2, 0, &added) ==
              EFS_ERR_INVAL, "node 0");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0, 0, 2, 3, &added) ==
              EFS_ERR_INVAL, "object 0");
    /* Not the published version: nothing to mark. */
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0x55, 0, 2, 3, &added) ==
              EFS_ERR_NOT_FOUND && !added, "unknown object");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation + 1, 0xA1, 0, 2, 3, &added) ==
              EFS_ERR_NOT_FOUND, "another inode generation");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xA1, 1, 2, 3, &added) ==
              EFS_ERR_NOT_FOUND, "another chunk");
    /* The row names another node for that fragment. */
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xA1, 0, 2, 9, &added) ==
              EFS_ERR_STALE && dg_scan(kv, anch).n == 0, "placement disagrees");

    /* Fragment 2 (node 3) unproven: one mark from the row, counted once. */
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xA1, 0, 2, 3, &added) ==
              EFS_OK && added == 1, "mark");
    c = dg_scan(kv, anch);
    CHECK(c.n == 1 && !c.bad && c.last.object_gen == 0xA1 && c.last.missing_mask == 4 &&
              c.last.inode_gen == r.generation && c.last.nodes[0] == 1 &&
              c.last.nodes[2] == 3 && c.last.checksums[0][1] == 1 &&
              c.last.checksums[2][0] == 0x12, "mark names the row's placement");
    CHECK(efs_meta_degraded_count_peek(anch) == 1, "count 1");
    CHECK(efs_meta_degraded_live(kv, &c.last) == 1, "the rebuild pass sees it live");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xA1, 0, 2, 3, &added) ==
              EFS_OK && !added && efs_meta_degraded_count_peek(anch) == 1, "replay");
    /* Another fragment on top would leave one: refused. */
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xA1, 0, 1, 2, &added) ==
              EFS_ERR_STALE && dg_scan(kv, anch).n == 1, "second fragment refused");
    /* The rebuild on return clears it like a published mark. */
    CHECK(efs_meta_apply_degraded_clear(kv, &c.last, 1, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_CLEARED, "rebuilt and cleared");
    CHECK(dg_scan(kv, anch).n == 0 && efs_meta_degraded_count_peek(anch) == 0, "cleared");

    /* A span: marked from its own placement. */
    CHECK(dg_pub(kv, ino, 0xC3, 0xA1, 0, 0, 4096, 0, 0, 3) == EFS_OK, "span");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xC3, 0, 0, 1, &added) ==
              EFS_OK && added == 1, "span mark");
    c = dg_scan(kv, anch);
    CHECK(c.n == 1 && c.last.object_gen == 0xC3 && c.last.missing_mask == 1 &&
              c.last.checksums[0][1] == 3, "span mark names the span");
    /* A fold supersedes the span: its mark goes, a late request is moot. */
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX, &nd,
                                          &newest) == EFS_OK && nd == 1, "one span");
    CHECK(dg_pub(kv, ino, 0xD4, 0xA1, 0, 0, 0, nd, newest, 4) == EFS_OK, "fold");
    CHECK(dg_scan(kv, anch).n == 0, "fold retired the span's mark");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xC3, 0, 0, 1, &added) ==
              EFS_ERR_NOT_FOUND, "superseded span");
    /* Published degraded already: the same fragment is a no-op, another is
     * refused. */
    CHECK(dg_pub(kv, ino, 0xE5, 0xD4, 2, 0, 0, 0, 0, 5) == EFS_OK, "degraded rewrite");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xE5, 0, 1, 2, &added) ==
              EFS_OK && !added, "already published degraded");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xE5, 0, 0, 1, &added) ==
              EFS_ERR_STALE, "a second missing fragment refused");
    /* K125: the client reads the leader's rebuild from this verdict. Once the
     * clear of fragment 1's mark (rebuilt) applied, the mark of another
     * fragment goes through, so a stripe resting on the rebuilt fragment and
     * one more is provable; before it the same request is STALE (above). */
    struct efs_meta_degraded e5;
    dg_from(kv, ino, 0xE5, 2, 5, &e5);
    CHECK(efs_meta_apply_degraded_clear(kv, &e5, 1, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_CLEARED && dg_scan(kv, anch).n == 0, "rebuilt E5");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xE5, 0, 0, 1, &added) ==
              EFS_OK && added == 1, "another fragment after the rebuild");
    /* That mark is the new fragment-0 mark (added == 1 above), the only one. */
    c = dg_scan(kv, anch);
    CHECK(c.n == 1 && c.last.object_gen == 0xE5 && c.last.missing_mask == 1 &&
              efs_meta_degraded_count_peek(anch) == 1, "one mark");
    /* The other half: a rewrite retires E5 (its mark goes with it); a clear
     * decided for the dead object queues no mark and a mark request for it is
     * NOT_FOUND, never OK, so the client cannot prove a dead object. */
    CHECK(dg_pub(kv, ino, 0xF6, 0xE5, 0, 0, 0, 0, 0, 6) == EFS_OK, "rewrite E5");
    CHECK(efs_meta_apply_degraded_clear(kv, &c.last, 0, &out) == EFS_OK &&
              dg_scan(kv, anch).n == 0, "clear of the dead object");
    CHECK(efs_meta_apply_degraded_mark(kv, ino, r.generation, 0xE5, 0, 1, 2, &added) ==
              EFS_ERR_NOT_FOUND && added == 0 && dg_scan(kv, anch).n == 0,
          "mark of a dead object is NOT_FOUND");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* ---- K36 recovery inventory and marks ---- */
struct refs_collect {
    uint32_t n, stop_at;
    struct efs_meta_degraded r[4];
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen;
};

static int refs_cb(void *user, const struct efs_meta_degraded *ref, const uint8_t *key,
                   uint32_t klen)
{
    struct refs_collect *c = user;
    if (c->stop_at && c->n == c->stop_at)
        return 7;
    if (c->n < 4)
        c->r[c->n] = *ref;
    c->n++;
    memcpy(c->key, key, klen);
    c->klen = klen;
    return 0;
}

static void test_recovery_marks(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct refs_collect c;
    struct efs_meta_degraded d;
    struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
    efs_ino_t ino = 0;
    uint32_t anch, shard, nd = 0;
    uint64_t newest = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "rv", &ino) == EFS_OK && ino, "create");
    shard = efs_kv_lane_shard(ino, 0);
    anch = efs_kv_anchor_shard(shard);
    efs_meta_degraded_count_invalidate(anch);
    efs_meta_degraded_count_derived(anch, 0);
    CHECK(dg_pub(kv, ino, 0xA1, 0, 0, 0, 0, 0, 0, 1) == EFS_OK, "clean base");

    /* Every object placing a fragment on node 2 (fragment 1), as its mark. */
    memset(&c, 0, sizeof(c));
    CHECK(efs_meta_chunk_refs_scan(kv, shard, NULL, 0, 2, refs_cb, &c) == EFS_OK && c.n == 1,
          "one ref for node 2");
    CHECK(c.r[0].ino == ino && c.r[0].object_gen == 0xA1 && c.r[0].missing_mask == 2 &&
              c.r[0].chunk_index == 0 && c.r[0].lane == 0 && c.r[0].nodes[1] == 2 &&
              c.r[0].checksums[1][0] == 0x11 && c.klen == EFS_KV_CHUNK_KEY_LEN,
          "ref names object, fragment and placement");
    memset(&c, 0, sizeof(c));
    CHECK(efs_meta_chunk_refs_scan(kv, shard, NULL, 0, 9, refs_cb, &c) == EFS_OK && !c.n,
          "no ref for a node outside the placement");
    /* A live span is a second object of the same row. */
    CHECK(dg_pub(kv, ino, 0xC3, 0xA1, 0, 0, 4096, 0, 0, 3) == EFS_OK, "span");
    CHECK(efs_meta_apply_get_chunk_deltas(kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX, &nd,
                                          &newest) == EFS_OK && nd == 1, "one span");
    memset(&c, 0, sizeof(c));
    CHECK(efs_meta_chunk_refs_scan(kv, shard, NULL, 0, 3, refs_cb, &c) == EFS_OK && c.n == 2 &&
              c.r[0].object_gen == 0xA1 && c.r[1].object_gen == 0xC3 &&
              c.r[1].missing_mask == 4, "base and span for node 3");
    /* A callback stop is returned; a resume after the row key sees nothing. */
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen = c.klen;
    memcpy(key, c.key, klen);
    memset(&c, 0, sizeof(c));
    c.stop_at = 1;
    CHECK(efs_meta_chunk_refs_scan(kv, shard, NULL, 0, 3, refs_cb, &c) == 7 && c.n == 1,
          "callback stop returned");
    memset(&c, 0, sizeof(c));
    CHECK(efs_meta_chunk_refs_scan(kv, shard, key, klen, 3, refs_cb, &c) == EFS_OK && !c.n,
          "resume after the last row");

    /* The recovering node's mark: written once, idempotent, never over a
     * mark for another fragment, and only for a live object. */
    dg_from(kv, ino, 0xA1, 2, 1, &d);
    CHECK(efs_meta_apply_recovery_mark(kv, &d) == EFS_OK, "mark written");
    CHECK(dg_scan(kv, anch).n == 1 && efs_meta_degraded_count_peek(anch) == 1, "one mark");
    CHECK(efs_meta_degraded_live(kv, &d) == 1, "marked object live");
    CHECK(efs_meta_apply_recovery_mark(kv, &d) == EFS_OK && dg_scan(kv, anch).n == 1 &&
              efs_meta_degraded_count_peek(anch) == 1, "replay adds nothing");
    dg_from(kv, ino, 0xA1, 4, 1, &d);
    CHECK(efs_meta_apply_recovery_mark(kv, &d) == EFS_ERR_STALE, "second loss refused");
    dg_from(kv, ino, 0x55, 2, 1, &d);
    CHECK(efs_meta_apply_recovery_mark(kv, &d) == EFS_ERR_NOT_FOUND, "dead object not marked");
    dg_from(kv, ino, 0xA1, 2, 9, &d);
    CHECK(efs_meta_apply_recovery_mark(kv, &d) == EFS_ERR_PROTO,
          "a mark disagreeing with the row fails closed");
    dg_from(kv, ino, 0xA1, 3, 1, &d);
    CHECK(efs_meta_apply_recovery_mark(kv, &d) == EFS_ERR_INVAL, "two fragments refused");
    /* W154 then retires it like a publication's own mark. */
    dg_from(kv, ino, 0xA1, 2, 1, &d);
    int out = -1;
    CHECK(efs_meta_apply_degraded_clear(kv, &d, 1, &out) == EFS_OK &&
              out == EFS_META_DEGRADED_CLEARED && dg_scan(kv, anch).n == 0 &&
              efs_meta_degraded_count_peek(anch) == 0, "rebuilt and retired");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static void test_xattr_replay_backend(int durable)
{
    char dir[EFS_TEST_PATH];
    struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_SYNC,0,4,0};
    if (durable) {
        efs_test_path(dir,sizeof(dir),"efs-xattr-replay-XXXXXX");
        CHECK(efs_test_mkdtemp(dir)!=NULL,"durable directory");
    }
    struct efs_kv *kv = durable ? efs_kv_lsm_open(dir,&cfg) : efs_kv_mem_create();
    struct efs_opid_req q = {.id = {.client_uuid = {71}, .session_epoch = 1, .seq = 1}};
    efs_ino_t ino = 0;
    const uint8_t *name = (const uint8_t *)"user.replay";
    uint8_t got[8]; uint32_t n;
    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "xattr-replay", &ino) == EFS_OK, "create");
    uint32_t shard = efs_kv_inode_shard(ino);
    CHECK(efs_session_create(kv,q.id.client_uuid,1)==EFS_OK &&
          efs_session_register(kv,q.id.client_uuid,1,shard)==EFS_OK &&
          efs_session_establish(kv,shard,q.id.client_uuid,1)==EFS_OK,"session");
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0,EFS_XATTR_SET,0,name,11,
                                   (const uint8_t *)"a",1,&q)==EFS_OK,"set");
    q.ack=1; q.id.seq=2;
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+1,EFS_XATTR_REMOVE,0,name,11,
                                   NULL,0,&q)==EFS_OK,"first remove");
    if (durable) {
        efs_kv_lsm_close(kv);
        kv=efs_kv_lsm_open(dir,&cfg);
        CHECK(kv!=NULL,"reopen after lost reply");
        if (!kv) return;
    }
    /* First successful reply is discarded: resend the same identity. */
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+2,EFS_XATTR_REMOVE,0,name,11,
                                   NULL,0,&q)==EFS_OK,"lost-reply replay");
    q.ack=2; q.id.seq=3;
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+3,EFS_XATTR_REMOVE,0,name,11,
                                   NULL,0,&q)==EFS_ERR_NODATA,"fresh remove absent");
    CHECK(efs_meta_apply_xattr(kv,ino,T0+4,EFS_XATTR_SET,0,name,11,
                              (const uint8_t *)"b",1)==EFS_OK,"recreate");
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+5,EFS_XATTR_REMOVE,0,name,11,
                                   NULL,0,&q)==EFS_ERR_NODATA,"refusal replay");
    n=sizeof(got);
    CHECK(efs_meta_xattr_get(kv,ino,name,11,got,&n)==EFS_OK && n==1 && got[0]=='b',
          "refusal replay must not remove recreated value");
    q.id.seq=1000; /* Beyond the bounded window: no mutation without receipt. */
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+6,EFS_XATTR_REMOVE,0,name,11,
                                   NULL,0,&q)==EFS_ERR_BUSY,"full window refused");
    n=sizeof(got);
    CHECK(efs_meta_xattr_get(kv,ino,name,11,got,&n)==EFS_OK && got[0]=='b',"retained");
    q.ack=3; q.id.seq=4;
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+7,EFS_XATTR_SET,EFS_XATTR_CREATE,
                                   name,11,(const uint8_t *)"c",1,&q)==EFS_ERR_EXIST,
          "CREATE refusal receipt");
    CHECK(efs_meta_apply_xattr(kv,ino,T0+8,EFS_XATTR_REMOVE,0,name,11,NULL,0)==EFS_OK,
          "remove externally");
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+9,EFS_XATTR_SET,EFS_XATTR_CREATE,
                                   name,11,(const uint8_t *)"c",1,&q)==EFS_ERR_EXIST,
          "replay CREATE refusal after deletion");
    n=sizeof(got);
    CHECK(efs_meta_xattr_get(kv,ino,name,11,got,&n)==EFS_ERR_NODATA,"not recreated");
    q.ack=q.id.seq;
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+10,EFS_XATTR_SET,0,name,11,
                                   (const uint8_t *)"d",1,&q)==EFS_ERR_INVAL,
          "ack cannot acknowledge in-flight request");
    q.ack=4; q.id.seq=5;
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+11,EFS_XATTR_SET,EFS_XATTR_REPLACE,
                                   name,11,(const uint8_t *)"e",1,&q)==EFS_ERR_NODATA,
          "REPLACE refusal receipt");
    CHECK(efs_meta_apply_xattr(kv,ino,T0+12,EFS_XATTR_SET,0,name,11,
                              (const uint8_t *)"f",1)==EFS_OK,"external recreate");
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+13,EFS_XATTR_SET,EFS_XATTR_REPLACE,
                                   name,11,(const uint8_t *)"e",1,&q)==EFS_ERR_NODATA,
          "replayed REPLACE refusal cannot overwrite new value");
    n=sizeof(got);
    CHECK(efs_meta_xattr_get(kv,ino,name,11,got,&n)==EFS_OK && got[0]=='f',"new value retained");
    q.id.seq=0;
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+14,EFS_XATTR_REMOVE,0,name,11,
                                   NULL,0,&q)==EFS_ERR_INVAL,"zero sequence rejected");
    q.id.seq=6; q.id.session_epoch=0;
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+14,EFS_XATTR_REMOVE,0,name,11,
                                   NULL,0,&q)==EFS_ERR_INVAL,"zero epoch rejected");
    q.id.session_epoch=1; q.id.client_uuid[0]=0;
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+14,EFS_XATTR_REMOVE,0,name,11,
                                   NULL,0,&q)==EFS_ERR_INVAL,"zero UUID rejected");
    q.id.client_uuid[0]=71; q.id.seq=5;
    CHECK(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_OK,"fence");
    CHECK(efs_meta_apply_xattr_op(kv,ino,T0+11,EFS_XATTR_SET,EFS_XATTR_CREATE,
                                   name,11,(const uint8_t *)"c",1,&q)==EFS_ERR_FENCED,
          "fenced session cannot replay");
    if (durable) efs_kv_lsm_close(kv); else efs_kv_mem_free(kv);
}

static void test_xattr_replay(void)
{
    test_xattr_replay_backend(0);
    test_xattr_replay_backend(1);
}

static void test_xattr(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row row;
    efs_ino_t a = 0;
    uint8_t got[8], list[64], key[EFS_KV_KEY_MAX];
    uint32_t n, kl = 0;
    const uint8_t *efs = (const uint8_t *)"user.efs";
    const uint8_t *other = (const uint8_t *)"user.other";

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_xattr(kv, 999999, T0, EFS_XATTR_SET, 0, efs, 8,
                               (const uint8_t *)"1", 1) == EFS_ERR_NOT_FOUND,
          "missing inode");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "xa", &a) == EFS_OK && a,
          "create");
    CHECK(efs_meta_apply_xattr(kv, a, T0 + 5, EFS_XATTR_SET, 0, efs, 8,
                               (const uint8_t *)"1", 1) == EFS_OK,
          "set");
    n = sizeof(got);
    CHECK(efs_meta_xattr_get(kv, a, efs, 8, got, &n) == EFS_OK && n == 1 &&
              got[0] == '1',
          "get");
    CHECK(efs_meta_apply_xattr(kv, a, T0 + 6, EFS_XATTR_SET, EFS_XATTR_CREATE,
                               efs, 8, (const uint8_t *)"2", 1) == EFS_ERR_EXIST,
          "create flag");
    CHECK(efs_meta_apply_xattr(kv, a, T0 + 6, EFS_XATTR_SET, EFS_XATTR_REPLACE,
                               other, 10, (const uint8_t *)"z", 1) ==
              EFS_ERR_NODATA,
          "replace missing");
    CHECK(efs_meta_apply_xattr(kv, a, T0 + 6, EFS_XATTR_SET, 0, other, 10,
                               (const uint8_t *)"ab", 2) == EFS_OK,
          "second");
    n = sizeof(got);
    CHECK(efs_meta_xattr_get(kv, a, efs, 8, got, &n) == EFS_OK && n == 1 &&
              got[0] == '1',
          "first kept");
    n = sizeof(list);
    CHECK(efs_meta_xattr_list(kv, a, list, &n) == EFS_OK && n > 0, "list");
    CHECK(efs_meta_apply_xattr(kv, a, T0 + 7, EFS_XATTR_REMOVE, 0, efs, 8,
                               NULL, 0) == EFS_OK,
          "remove");
    n = sizeof(got);
    CHECK(efs_meta_xattr_get(kv, a, efs, 8, got, &n) == EFS_ERR_NODATA, "gone");
    n = sizeof(got);
    CHECK(efs_meta_xattr_get(kv, a, other, 10, got, &n) == EFS_OK && n == 2 &&
              got[0] == 'a' && got[1] == 'b',
          "other kept");
    CHECK(efs_meta_apply_xattr(kv, a, T0 + 8, EFS_XATTR_REMOVE, 0,
                               (const uint8_t *)"user.nope", 9, NULL, 0) ==
              EFS_ERR_NODATA,
          "remove missing");
    CHECK(efs_meta_apply_get_inode(kv, a, &row) == EFS_OK &&
              row.base_ctime >= T0 + 5,
          "ctime");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "xa", T0 + 9) == EFS_OK,
          "unlink");
    CHECK(efs_kv_key_xattr(efs_kv_inode_shard(a), a, key, &kl) == EFS_OK, "key");
    n = sizeof(got);
    CHECK(efs_kv_get(kv, key, kl, got, &n) == EFS_ERR_NOT_FOUND, "key deleted");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

static int lane_bootstrap_part(struct efs_kv *kv, const struct efs_txid *t,
                                const struct efs_txn_parts *parts,
                                const struct efs_meta_lane_bootstrap *q, uint8_t authority)
{
    uint8_t key[EFS_KV_KEY_MAX], pay[EFS_META_LANE_BOOTSTRAP_BYTES];
    uint32_t kl;
    int rc = efs_meta_encode_lane_bootstrap(q, authority, key, &kl, pay);
    return rc == EFS_OK ? efs_txn_apply_prepare(kv, EFS_TXN_LANE_BOOTSTRAP,
                                               t, parts, key, kl, pay, sizeof(pay)) : rc;
}

static const struct efs_kv_ops *lane_only_ops;
static uint32_t lane_only_shard;
static unsigned lane_foreign_reads;
static int lane_only_get(void *ctx, const uint8_t *key, uint32_t kl, uint8_t *v, uint32_t *len)
{
    if (kl < 3 || (((uint32_t)key[0] << 8) | key[1]) != lane_only_shard ||
        key[2] == EFS_KV_KIND_INODE || key[2] == EFS_KV_KIND_DECISION) {
        ++lane_foreign_reads;
        return EFS_ERR_IO;
    }
    return lane_only_ops->get(ctx, key, kl, v, len);
}

static struct {
    struct efs_kv *kv;
    const struct efs_kv_ops *ops;
    efs_ino_t ino;
    uint64_t generation, epoch;
    unsigned reads, injections;
    int continuous;
} lane_admission_race;
static int lane_admission_racing_get(void *ctx, const uint8_t *key, uint32_t kl,
                                      uint8_t *v, uint32_t *len)
{
    int rc = lane_admission_race.ops->get(ctx, key, kl, v, len);
    if (kl == 20 && key[2] == EFS_KV_KIND_CONTENT_FENCE && key[19] == 17 &&
        (++lane_admission_race.reads % 2) == 1 &&
        (lane_admission_race.continuous || !lane_admission_race.injections)) {
        const struct efs_kv_ops *wrapped = lane_admission_race.kv->ops;
        lane_admission_race.kv->ops = lane_admission_race.ops;
        uint64_t epoch = lane_admission_race.epoch++;
        CHECK(efs_meta_apply_content_fence(lane_admission_race.kv, lane_admission_race.ino,
                  lane_admission_race.generation, 17, epoch, epoch + 1, 10, T0) == EFS_OK,
              "inject lane admission fence race");
        ++lane_admission_race.injections;
        lane_admission_race.kv->ops = wrapped;
    }
    return rc;
}
static int lane_bootstrap_fail_batch(void *ctx, const struct efs_kv_item *items, uint32_t count)
{
    (void)ctx; (void)items;
    CHECK(count == 3, "bootstrap authority/stamp/history install has bounded atomic batch");
    return EFS_ERR_IO;
}

static int lane_truncate_fail_batch(void *ctx, const struct efs_kv_item *items, uint32_t count)
{
    (void)ctx; (void)items; (void)count;
    return EFS_ERR_IO;
}

static void test_lane_local_writer_views(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx coord = {.kv = kv};
    struct efs_meta_row row;
    struct efs_meta_lane_bootstrap q;
    struct efs_meta_writer_view view, saved;
    efs_ino_t ino = 0;
    struct efs_txid t = {{0x71}}, fence = {{0x72}}, aborted = {{0x73}};
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                    "lane-local", &ino) == EFS_OK &&
          efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "lane local fixture");
    CHECK(efs_meta_apply_content_fence(kv, ino, row.generation, EFS_META_FENCE_INODE,
              0, 1, 100, T0 + 1) == EFS_OK, "lane bootstrap current global fence");
    memset(&view, 0x5a, sizeof(view)); saved = view;
    CHECK(efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_ERR_NOT_FOUND && !memcmp(&view, &saved, sizeof(view)),
          "absent chunk/lane never synthesizes authority");
    CHECK(efs_meta_capture_lane_bootstrap(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              coord_fn, &coord, &q) == EFS_OK && q.view.authority_epoch == 1 &&
              q.view.history.count == 1 && !q.lane_present, "cold bootstrap captures history of absent lane");
    struct efs_txn_parts parts = {0};
    parts.shard[parts.n++] = efs_kv_inode_shard(ino);
    uint32_t lsh = efs_kv_lane_shard(ino, 17);
    if (lsh != parts.shard[0]) parts.shard[parts.n++] = lsh;
    CHECK(lane_bootstrap_part(kv, &t, &parts, &q, EFS_META_FENCE_INODE) == EFS_OK &&
          lane_bootstrap_part(kv, &t, &parts, &q, 17) == EFS_OK,
          "bootstrap prepares inode guard and lane triple");
    CHECK(lane_bootstrap_part(kv, &t, &parts, &q, 17) == EFS_OK, "bootstrap prepare replay idempotent");
    CHECK(efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_ERR_BUSY && !memcmp(&view, &saved, sizeof(view)),
          "undecided bootstrap is local BUSY");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &parts), &t, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_ERR_BUSY, "committed unresolved bootstrap does not query coordinator");
    CHECK(efs_txn_resolve(kv, &t, lsh, EFS_TXN_COMMIT) == EFS_OK,
          "resolve only lane participant first");
    lane_only_ops = kv->ops; lane_only_shard = lsh; lane_foreign_reads = 0;
    struct efs_kv_ops wrapped = *kv->ops; wrapped.get = lane_only_get; kv->ops = &wrapped;
    CHECK(efs_meta_get_lane_writer_view(kv, ino, row.generation, 17 + 64, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_OK && view.authority_epoch == 1 && !view.oldest_complete_epoch &&
              view.history.count == 1 && !lane_foreign_reads,
          "steady lane admission reads neither inode nor transaction coordinator, including holes");
    saved = view;
    CHECK(efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE * 2,
              &view) == EFS_ERR_STALE && !memcmp(&view, &saved, sizeof(view)), "geometry mismatch retains output");
    CHECK(efs_meta_get_lane_writer_view(kv, ino, row.generation + 1, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_ERR_NOT_FOUND && !memcmp(&view, &saved, sizeof(view)), "FileID cannot inherit lane authority");
    kv->ops = lane_only_ops;
    CHECK(efs_txn_resolve(kv, &t, parts.shard[0], EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK && (row.active_lanes & (1ull << 17)),
          "bootstrap durable bitmap includes adopted lane");
    uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_LANE_BYTES]; uint32_t kl, vl = sizeof(val);
    efs_kv_key_lane(lsh, ino, row.generation, 17, key, &kl);
    CHECK(efs_kv_get(kv, key, kl, val, &vl) == EFS_OK, "lane stamp after bootstrap");
    uint64_t seq = 0; for (unsigned i = 24; i < 32; ++i) seq = (seq << 8) | val[i];
    CHECK(efs_meta_prepare_content_fence(kv, &fence, &parts, ino, row.generation,
              17, 1, seq, 0, 0, 2, 50, T0 + 2) == EFS_OK &&
          efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_ERR_BUSY, "fence holds admission stamp and history together");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&fence, &parts), &fence, EFS_TXN_COMMIT) == EFS_OK &&
          efs_txn_resolve(kv, &fence, lsh, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_OK && view.authority_epoch == 2 && view.history.count == 2 &&
              !view.oldest_complete_epoch, "resolved fence advances matching lane authority");
    saved = view;
    CHECK(efs_meta_prepare_content_fence(kv, &aborted, &parts, ino, row.generation,
              17, 2, seq + 1, 0, 0, 3, 25, T0 + 3) == EFS_OK &&
          efs_txn_decide(kv, efs_txn_coordinator(&aborted, &parts), &aborted, EFS_TXN_ABORT) == EFS_OK &&
          efs_txn_resolve(kv, &aborted, lsh, EFS_TXN_ABORT) == EFS_OK &&
          efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_OK && !memcmp(&view, &saved, sizeof(view)), "aborted fence preserves view");
    key[2] = EFS_KV_KIND_CONTENT_FENCE;
    uint8_t hv[EFS_META_FENCE_BYTES]; uint32_t hl;
    struct efs_fence_history retired = {.count = 1, .entries = {{2, 50}}};
    CHECK(efs_meta_pack_fence_history(&retired, hv, sizeof(hv), &hl) == EFS_OK &&
          efs_kv_put(kv, key, kl, hv, hl) == EFS_OK &&
          efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_ERR_PROTO && !memcmp(&view, &saved, sizeof(view)),
          "retired history cannot keep an obsolete complete floor");
    CHECK(efs_meta_pack_fence_history(&saved.history, hv, sizeof(hv), &hl) == EFS_OK &&
          efs_kv_put(kv, key, kl, hv, hl) == EFS_OK, "restore complete lane history");
    memset(&lane_admission_race, 0, sizeof(lane_admission_race));
    lane_admission_race.kv = kv; lane_admission_race.ops = kv->ops;
    lane_admission_race.ino = ino; lane_admission_race.generation = row.generation;
    lane_admission_race.epoch = 2;
    wrapped = *kv->ops; wrapped.get = lane_admission_racing_get; kv->ops = &wrapped;
    CHECK(efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_OK && view.authority_epoch == 3 && lane_admission_race.injections == 1,
          "lane admission retries changed authority/history without mixed view");
    saved = view; lane_admission_race.continuous = 1;
    lane_admission_race.injections = lane_admission_race.reads = 0;
    CHECK(efs_meta_get_lane_writer_view(kv, ino, row.generation, 17, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_ERR_BUSY && lane_admission_race.injections == 4 &&
              !memcmp(&view, &saved, sizeof(view)), "lane admission race bound preserves prior snapshot");
    kv->ops = lane_admission_race.ops;
    struct efs_txid fail = {{0x74}};
    CHECK(efs_meta_capture_lane_bootstrap(kv, ino, row.generation, 18, EFS_MIN_CHUNK_SIZE,
              coord_fn, &coord, &q) == EFS_OK, "new bootstrap failure fixture");
    parts.n = 1; parts.shard[0] = efs_kv_inode_shard(ino);
    lsh = efs_kv_lane_shard(ino, 18);
    if (lsh != parts.shard[0]) parts.shard[parts.n++] = lsh;
    CHECK(lane_bootstrap_part(kv, &fail, &parts, &q, EFS_META_FENCE_INODE) == EFS_OK,
          "freeze inode before failing lane storage");
    const struct efs_kv_ops *base = kv->ops;
    wrapped = *base; wrapped.batch = lane_bootstrap_fail_batch; kv->ops = &wrapped;
    CHECK(lane_bootstrap_part(kv, &fail, &parts, &q, 18) == EFS_ERR_IO,
          "bootstrap propagates atomic lane storage failure");
    kv->ops = base;
    CHECK(efs_meta_get_lane_writer_view(kv, ino, row.generation, 18, EFS_MIN_CHUNK_SIZE,
              &view) == EFS_ERR_NOT_FOUND, "failed bootstrap never leaves partial authority");
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&fail, &parts), &fail, EFS_TXN_ABORT) == EFS_OK,
          "abort failed bootstrap durably");
    for (uint32_t i = 0; i < parts.n; ++i)
        CHECK(efs_txn_resolve(kv, &fail, parts.shard[i], EFS_TXN_ABORT) == EFS_OK,
              "failed bootstrap releases inode/history holds");
    efs_ino_t local=0;struct efs_meta_row local_row;
    CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"local-truncate",&local)==EFS_OK &&
          efs_meta_apply_get_inode(kv,local,&local_row)==EFS_OK,"same-group truncate fixture");
    struct efs_txid local_tx={{0x75}};
    CHECK(efs_meta_capture_lane_bootstrap(kv,local,local_row.generation,5,EFS_MIN_CHUNK_SIZE,
          coord_fn,&coord,&q)==EFS_OK,"same-group lane capture");
    parts.n=1;parts.shard[0]=efs_kv_inode_shard(local);lsh=efs_kv_lane_shard(local,5);
    if(lsh!=parts.shard[0])parts.shard[parts.n++]=lsh;
    CHECK(lane_bootstrap_part(kv,&local_tx,&parts,&q,EFS_META_FENCE_INODE)==EFS_OK &&
          lane_bootstrap_part(kv,&local_tx,&parts,&q,5)==EFS_OK &&
          efs_txn_decide(kv,efs_txn_coordinator(&local_tx,&parts),&local_tx,EFS_TXN_COMMIT)==EFS_OK,
          "same-group bootstrap prepares/commits");
    for(uint32_t i=0;i<parts.n;i++)CHECK(efs_txn_resolve(kv,&local_tx,parts.shard[i],EFS_TXN_COMMIT)==EFS_OK,
          "same-group bootstrap resolves");
    struct efs_fence_history lh;
    CHECK(trunc_to(kv,local,10)==EFS_OK,"same-group extend");
    CHECK(efs_meta_get_lane_writer_view(kv,local,local_row.generation,5,EFS_MIN_CHUNK_SIZE,&saved)==EFS_OK,
          "same-group initial complete view");
    wrapped=*base;wrapped.batch=lane_truncate_fail_batch;kv->ops=&wrapped;
    CHECK(trunc_to(kv,local,0)==EFS_ERR_IO,"same-group failed batch");
    kv->ops=base;
    CHECK(efs_meta_get_lane_writer_view(kv,local,local_row.generation,5,EFS_MIN_CHUNK_SIZE,&view)==EFS_OK &&
          !memcmp(&view,&saved,sizeof(view)) &&
          efs_meta_apply_get_inode(kv,local,&local_row)==EFS_OK && local_row.content_epoch==0,
          "same-group failed batch retains authority");
    /* D25: the truncate entry writes the inode's history only; the lane
     * adopts lazily. */
    CHECK(trunc_to(kv,local,0)==EFS_OK &&
          efs_meta_apply_get_inode(kv,local,&local_row)==EFS_OK && local_row.content_epoch==1 &&
          efs_meta_get_fence_history(kv,local,local_row.generation,EFS_META_FENCE_INODE,&lh)==EFS_OK &&
          lh.count==1 && !lh.entries[0].size,
          "same-group truncate advances the inode epoch and history atomically");
    efs_kv_mem_free(kv);
}

static void test_orphan_unlink(void)
{
    struct efs_kv *kv=efs_kv_mem_create();efs_ino_t ino=0;
    struct efs_meta_dentry dent;struct efs_meta_row parent;
    uint8_t keys[4][EFS_KV_KEY_MAX];uint32_t lens[4];
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"orphan init");
    CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"orphan",&ino)==EFS_OK,"orphan create");
    uint32_t sh=efs_kv_inode_shard(ino);
    CHECK(efs_kv_key_inode(sh,ino,keys[0],&lens[0])==EFS_OK,"inode key");
    CHECK(efs_kv_key_inode(sh,EFS_ROOT_INO,keys[1],&lens[1])==EFS_OK,"parent key");
    CHECK(efs_kv_key_dentry(sh,EFS_ROOT_INO,"orphan",keys[2],&lens[2])==EFS_OK,"name key");
    CHECK(efs_kv_key_dseq(sh,EFS_ROOT_INO,0,keys[3],&lens[3])==EFS_OK,"sequence key");
    CHECK(efs_kv_del(kv,keys[0],lens[0])==EFS_OK,"inject legacy missing inode");
    struct efs_txn_parts parts={.n=1};parts.shard[0]=sh;
    for(unsigned i=0;i<4;i++) {
        struct efs_txid t={{0xd1}};t.bytes[1]=i;
        uint64_t version;
        CHECK(efs_txn_ver_get(kv,keys[i],lens[i],&version)==EFS_OK,"version");
        CHECK(efs_txn_prepare_excl(kv,&t,&parts,keys[i],lens[i],version,EFS_TXN_DEL,NULL,0)==EFS_OK,"pending repair guard");
        CHECK(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"orphan",T0+1)==EFS_ERR_BUSY,"repair retains pending intent");
        CHECK(efs_txn_resolve(kv,&t,sh,EFS_TXN_ABORT)==EFS_OK,"abort pending intent");
        CHECK(efs_meta_apply_lookup(kv,EFS_ROOT_INO,"orphan",&dent)==EFS_OK,"name retained");
    }
    uint8_t value[EFS_META_DENT_BYTES];
    CHECK(efs_meta_apply_lookup(kv,EFS_ROOT_INO,"orphan",&dent)==EFS_OK,"capture original orphan");
    struct efs_meta_dentry changed=dent;changed.type=S_IFDIR;
    CHECK(efs_meta_pack_dentry(&changed,value,sizeof(value))==EFS_OK &&
          efs_kv_put(kv,keys[2],lens[2],value,sizeof(value))==EFS_OK,"directory orphan fixture");
    CHECK(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"orphan",T0+1)==EFS_ERR_IO,"directory corruption remains visible");
    changed=dent;changed.ino^=1;
    CHECK(efs_meta_pack_dentry(&changed,value,sizeof(value))==EFS_OK &&
          efs_kv_put(kv,keys[2],lens[2],value,sizeof(value))==EFS_OK,"foreign shard orphan fixture");
    CHECK(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"orphan",T0+1)==EFS_ERR_IO,"foreign shard absence cannot authorize repair");
    CHECK(efs_meta_pack_dentry(&dent,value,sizeof(value))==EFS_OK &&
          efs_kv_put(kv,keys[2],lens[2],value,sizeof(value))==EFS_OK,"restore orphan fixture");
    struct efs_opid_req q={0};q.id.client_uuid[0]=1;q.id.session_epoch=1;q.id.seq=1;
    CHECK(efs_meta_apply_get_inode(kv,EFS_ROOT_INO,&parent)==EFS_OK &&
          efs_session_establish(kv,efs_kv_dentry_shard(EFS_ROOT_INO,"orphan",parent.layout),
                                q.id.client_uuid,1)==EFS_OK,"repair session established (K5)");
    CHECK(efs_meta_apply_unlink_op(kv,EFS_ROOT_INO,"orphan",T0+2,&q)==EFS_OK,"repair orphan");
    CHECK(efs_meta_apply_lookup(kv,EFS_ROOT_INO,"orphan",&dent)==EFS_ERR_NOT_FOUND,"no dangling name");
    CHECK(efs_meta_apply_unlink_op(kv,EFS_ROOT_INO,"orphan",T0+3,&q)==EFS_OK,"repair opid replay");
    CHECK(efs_meta_apply_get_inode(kv,EFS_ROOT_INO,&parent)==EFS_OK && parent.base_mtime==T0+2 && parent.nents==0,"parent updates once");
    CHECK(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"orphan",T0+4)==EFS_ERR_NOT_FOUND,"missing name stays missing");
    CHECK(efs_meta_apply_check(kv)==EFS_OK,"repaired metadata consistent");
    efs_kv_mem_free(kv);
}

static void test_gc_last_close_before_resolve(void)
{
    for (int held = 0; held < 3; held++) {
        struct efs_kv *kv = efs_kv_mem_create();
        efs_ino_t ino = 0; struct efs_meta_row row;
        uint8_t uuid[16] = {1}, key[EFS_KV_KEY_MAX], orphan[EFS_KV_KEY_MAX], val[8];
        uint32_t kl = 0, ol = 0, vl = sizeof(val);
        CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"orphan init");
        CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"orphan-race",&ino)==EFS_OK,"orphan create");
        CHECK(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK,"orphan row");
        uint64_t gen = row.generation;
        uint32_t shard = efs_kv_inode_shard(ino);
        struct efs_txn_parts parts = {.n=1,.shard={shard}};
        struct efs_txid tx = {{1}}, link = {{2}};
        struct efs_txn_ino_delta delta = {.d_nlink=-1};
        CHECK(efs_kv_key_inode(shard,ino,key,&kl)==EFS_OK,"orphan key");
        CHECK(efs_session_establish(kv,shard,uuid,1)==EFS_OK,"orphan lease session (K5)");
        CHECK(efs_lease_open(kv,ino,gen,uuid,1)==EFS_OK,"orphan lease open");
        CHECK(efs_txn_prepare_ino_delta(kv,&tx,&parts,key,kl,&delta)==EFS_OK,"orphan prepare");
        if (!held) {
            CHECK(efs_lease_close(kv,ino,gen,uuid,1)==EFS_OK,"close before resolve");
            CHECK(efs_meta_apply_reclaim(kv,ino)==EFS_ERR_BUSY,"linked row survives early close");
        }
        CHECK(efs_txn_resolve(kv,&tx,shard,EFS_TXN_COMMIT)==EFS_OK,"orphan resolve");
        CHECK(efs_kv_key_reap(efs_kv_anchor_shard(shard),ino,orphan,&ol)==EFS_OK,"orphan anchor");
        orphan[2]=EFS_KV_KIND_ORPHAN;
        CHECK(efs_kv_get(kv,orphan,ol,val,&vl)==EFS_OK && vl==8,"resolve atomically indexes zero-link row");
        CHECK(efs_meta_apply_orphan_reclaim(kv,ino,gen+1)==EFS_ERR_STALE,"wrong generation cannot clear candidate");
        if (held) {
            CHECK(efs_meta_apply_orphan_reclaim(kv,ino,gen)==EFS_ERR_BUSY,"open unlinked row stays readable");
            if (held==2) {
                delta.d_nlink=1;
                CHECK(efs_txn_prepare_ino_delta(kv,&link,&parts,key,kl,&delta)==EFS_OK,"pending LINK");
            }
            CHECK(efs_lease_close(kv,ino,gen,uuid,1)==EFS_OK,"last close");
            if (held==2) {
                CHECK(efs_meta_apply_reclaim(kv,ino)==EFS_ERR_BUSY,"pending LINK protects row");
                CHECK(efs_txn_resolve(kv,&link,shard,EFS_TXN_COMMIT)==EFS_OK,"LINK resolve");
            }
        }
        CHECK(efs_meta_apply_orphan_reclaim(kv,ino,gen)==EFS_OK,"orphan retry");
        CHECK(efs_kv_get(kv,orphan,ol,val,&vl)==EFS_ERR_NOT_FOUND,"candidate retired atomically");
        int rc=efs_meta_apply_get_inode(kv,ino,&row);
        CHECK(held==2 ? rc==EFS_OK && row.nlink==1 : rc==EFS_ERR_NOT_FOUND,"only dead unheld row reclaimed");
        efs_kv_mem_free(kv);
    }
}


static int (*create_batch_original)(void *,const struct efs_kv_item *,uint32_t);
static int create_batch_fail,create_batch_calls,create_lease_items,create_symlink_items;
static int create_batch_fault(void *ctx,const struct efs_kv_item *items,uint32_t n)
{
    create_batch_calls++;create_lease_items=0;create_symlink_items=0;
    for(uint32_t i=0;i<n;i++)if(items[i].klen>=3 && items[i].key[2]==EFS_KV_KIND_SYMLINK)create_symlink_items++;
    for(uint32_t i=0;i<n;i++)if(items[i].klen>=3 && items[i].key[2]==EFS_KV_KIND_LEASE)create_lease_items++;
    if(create_batch_fail)return EFS_ERR_IO;
    return create_batch_original(ctx,items,n);
}
static void test_atomic_symlink_backend(int durable)
{
    char dir[EFS_TEST_PATH];
    struct efs_kv_lsm_cfg cfg={EFS_KV_LSM_SYNC,0,4,0};
    if(durable) {
        efs_test_path(dir,sizeof(dir),"efs-atomic-symlink-XXXXXX");
        CHECK(efs_test_mkdtemp(dir)!=NULL,"symlink durable directory");
    }
    struct efs_kv *kv=durable?efs_kv_lsm_open(dir,&cfg):efs_kv_mem_create();
    CHECK(kv && efs_meta_apply_init(kv,T0)==EFS_OK,"symlink init");
    if(!kv)return;
    struct efs_opid_req q={.id={.client_uuid={91},.session_epoch=1,.seq=1}};
    uint32_t shard=efs_kv_inode_shard(EFS_ROOT_INO);
    CHECK(efs_session_establish(kv,shard,q.id.client_uuid,1)==EFS_OK,"symlink session");
    efs_ino_t out=0,original=0;
    struct efs_meta_dentry dent;struct efs_meta_row row;struct efs_opid_reply reply;
    const uint8_t target[]="../target";uint8_t got[EFS_META_SYMLINK_MAX];uint32_t n;
    const struct efs_kv_ops *ops=kv->ops;struct efs_kv_ops fault=*ops;
    create_batch_original=ops->batch;fault.batch=create_batch_fault;
    create_batch_calls=0;create_batch_fail=1;kv->ops=&fault;
    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"atomic-link",target,sizeof(target)-1,&q,0,-1,NULL,&out)==EFS_ERR_IO,"symlink failed atomic batch");
    kv->ops=ops;create_batch_fail=0;
    CHECK(!out && create_batch_calls==1 && create_symlink_items==1,"target in one refused batch, no returned inode");
    CHECK(efs_meta_apply_lookup(kv,1,"atomic-link",&dent)==EFS_ERR_NOT_FOUND,"failed batch exposes no name");
    CHECK(efs_meta_apply_opid_probe(kv,shard,&q.id,&reply)==0,"failed batch has no success receipt");
    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"atomic-link",target,sizeof(target)-1,&q,0,-1,NULL,&out)==EFS_OK && out,"atomic symlink create");
    original=out;
    if(durable) {
        char manifest[EFS_TEST_PATH+16],line[128];unsigned long long seq;unsigned req=0;
        snprintf(manifest,sizeof(manifest),"%s/MANIFEST",dir);
        FILE *f=fopen(manifest,"r");CHECK(f!=NULL,"symlink manifest");
        if(f) {CHECK(fgets(line,sizeof(line),f)!=NULL && sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && (req&EFS_KV_READER_SYMLINK),"CREATE establishes durable reader gate");fclose(f);}
    }
    if(durable) {efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,&cfg);CHECK(kv!=NULL,"symlink reopen");if(!kv)return;}
    CHECK(efs_meta_apply_lookup(kv,1,"atomic-link",&dent)==EFS_OK && dent.ino==original,"name and inode durable");
    CHECK(efs_meta_apply_get_inode(kv,original,&row)==EFS_OK && S_ISLNK(row.mode) && row.base_size==sizeof(target)-1,"target size atomic");
    n=sizeof(got);CHECK(efs_meta_apply_readlink(kv,original,got,&n)==EFS_OK && n==sizeof(target)-1 && !memcmp(got,target,n),"target durable");
    uint8_t target_key[EFS_KV_KEY_MAX];uint32_t target_kl=0;
    CHECK(efs_kv_key_symlink(shard,original,row.generation,target_key,&target_kl)==EFS_OK,"target key");
    CHECK(efs_meta_apply_reap_done(kv,original,row.generation)==EFS_OK,"stale reap of live symlink");
    n=sizeof(got);CHECK(efs_meta_apply_readlink(kv,original,got,&n)==EFS_OK,"live target survives stale reap");
    CHECK(efs_kv_put(kv,target_key,target_kl,"xx",2)==EFS_OK,"corrupt target fixture");
    n=sizeof(got);CHECK(efs_meta_apply_readlink(kv,original,got,&n)==EFS_ERR_PROTO,"malformed target fails closed");
    CHECK(efs_kv_put(kv,target_key,target_kl,target,sizeof(target)-1)==EFS_OK,"restore target fixture");
    n=1;CHECK(efs_meta_apply_readlink(kv,original,got,&n)==EFS_ERR_OVERFLOW && n==sizeof(target)-1,"bounded target read");
    out=0;
    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"atomic-link",(const uint8_t*)"changed",7,&q,0,-1,NULL,&out)==EFS_OK && out==original,"lost reply returns prior inode");
    n=sizeof(got);CHECK(efs_meta_apply_readlink(kv,original,got,&n)==EFS_OK && !memcmp(got,target,n),"replay never changes target");
    q.id.seq=2;q.ack=1;out=0;
    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"atomic-link",target,sizeof(target)-1,&q,0,-1,NULL,&out)==EFS_ERR_EXIST,"distinct create sees existing");
    CHECK(efs_meta_apply_unlink(kv,1,"atomic-link",T0+1)==EFS_OK,"remove private name");
    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"atomic-link",target,sizeof(target)-1,&q,0,-1,NULL,&out)==EFS_ERR_EXIST,"negative replay cannot recreate");
    CHECK(efs_meta_apply_lookup(kv,1,"atomic-link",&dent)==EFS_ERR_NOT_FOUND,"negative replay keeps absent");
    uint8_t reap_key[EFS_KV_KEY_MAX];uint32_t reap_kl=0;
    CHECK(efs_kv_key_reap(efs_kv_anchor_shard(shard),original,reap_key,&reap_kl)==EFS_OK,"symlink reap key");
    n=sizeof(got);CHECK(efs_kv_get(kv,target_key,target_kl,got,&n)==EFS_OK,"target retained until reap completes");
    ops=kv->ops;fault=*ops;create_batch_original=ops->batch;
    fault.batch=create_batch_fault;create_batch_fail=1;create_batch_calls=0;kv->ops=&fault;
    CHECK(efs_meta_apply_reap_done(kv,original,row.generation)==EFS_ERR_IO,"reap batch failure");
    kv->ops=ops;create_batch_fail=0;
    CHECK(create_batch_calls==1 && create_symlink_items==1,"target deletion shares final reap batch");
    n=sizeof(got);CHECK(efs_kv_get(kv,target_key,target_kl,got,&n)==EFS_OK,"failed reap retains target");
    n=sizeof(got);CHECK(efs_kv_get(kv,reap_key,reap_kl,got,&n)==EFS_OK,"failed reap retains marker for retry");
    CHECK(efs_meta_apply_reap_done(kv,original,row.generation)==EFS_OK,"retry completes target reap");
    if(durable) {efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,&cfg);CHECK(kv!=NULL,"reap reopen");if(!kv)return;}
    n=sizeof(got);CHECK(efs_kv_get(kv,target_key,target_kl,got,&n)==EFS_ERR_NOT_FOUND,"target deletion durable");
    n=sizeof(got);CHECK(efs_kv_get(kv,reap_key,reap_kl,got,&n)==EFS_ERR_NOT_FOUND,"marker deletion durable");
    CHECK(efs_meta_apply_reap_done(kv,original,row.generation)==EFS_OK,"target reap idempotent");

    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"invalid",target,0,&q,0,-1,NULL,&out)==EFS_ERR_INVAL,"empty target refused");
    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"invalid",(const uint8_t*)"a\0b",3,&q,0,-1,NULL,&out)==EFS_ERR_INVAL,"embedded nul refused");
    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"invalid",target,EFS_META_SYMLINK_MAX+1,&q,0,-1,NULL,&out)==EFS_ERR_INVAL,"oversize before target read");
    if(durable)efs_kv_lsm_close(kv);else efs_kv_mem_free(kv);
}
static void test_readlink_committed_unresolved(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    CHECK(kv && efs_meta_apply_init(kv,T0)==EFS_OK,"readlink txn init");
    if(!kv)return;
    uint32_t shard=efs_kv_inode_shard(EFS_ROOT_INO);
    struct efs_opid_req q={.id={.client_uuid={93},.session_epoch=1,.seq=1}};
    CHECK(efs_session_establish(kv,shard,q.id.client_uuid,1)==EFS_OK,"readlink txn session");
    const uint8_t target[]="../unresolved";efs_ino_t ino=0;
    CHECK(efs_meta_apply_create_symlink(kv,&g_at,1,"tx-link",target,sizeof(target)-1,&q,0,-1,NULL,&ino)==EFS_OK,"make row image");
    uint8_t ik[EFS_KV_KEY_MAX],tk[EFS_KV_KEY_MAX],img[EFS_META_INO_BYTES],got[64];
    uint32_t il=0,tl=0,n=sizeof(img);
    CHECK(efs_kv_key_inode(shard,ino,ik,&il)==EFS_OK,"inode key");
    CHECK(efs_kv_key_symlink(shard,ino,1,tk,&tl)==EFS_OK,"target key");
    CHECK(efs_kv_get(kv,ik,il,img,&n)==EFS_OK,"inode image");
    CHECK(efs_kv_del(kv,ik,il)==EFS_OK && efs_kv_del(kv,tk,tl)==EFS_OK,"replace rows with intents");
    struct efs_txid t={.bytes={95}};struct efs_txn_parts parts=one_part(shard);
    struct coord_ctx cc={.kv=kv};
    CHECK(efs_txn_prepare_excl(kv,&t,&parts,ik,il,0,EFS_TXN_PUT,img,n)==EFS_OK,"inode intent");
    CHECK(efs_txn_prepare_excl(kv,&t,&parts,tk,tl,0,EFS_TXN_PUT,target,sizeof(target)-1)==EFS_OK,"target intent");
    uint32_t size=sizeof(got);
    CHECK(efs_meta_apply_readlink_tx(kv,ino,coord_fn,&cc,got,&size)==EFS_ERR_NOT_FOUND,"undecided inode invisible");
    cc.fail=1;size=sizeof(got);
    CHECK(efs_meta_apply_readlink_tx(kv,ino,coord_fn,&cc,got,&size)==EFS_ERR_IO,"unavailable inode authority is IO");cc.fail=0;
    CHECK(efs_txn_decide(kv,efs_txn_coordinator(&t,&parts),&t,EFS_TXN_COMMIT)==EFS_OK,"commit creation");
    size=sizeof(got);CHECK(efs_meta_apply_readlink(kv,ino,got,&size)==EFS_ERR_NOT_FOUND,"plain read still absent");
    size=sizeof(got);CHECK(efs_meta_apply_readlink_tx(kv,ino,coord_fn,&cc,got,&size)==EFS_OK && size==sizeof(target)-1 && !memcmp(got,target,size),"committed unresolved target visible");
    CHECK(efs_kv_put(kv,ik,il,img,n)==EFS_OK,"inode materialized before target");
    cc.fail=1;size=sizeof(got);CHECK(efs_meta_apply_readlink_tx(kv,ino,coord_fn,&cc,got,&size)==EFS_ERR_IO,"target authority failure is IO");cc.fail=0;
    size=1;CHECK(efs_meta_apply_readlink_tx(kv,ino,coord_fn,&cc,got,&size)==EFS_ERR_OVERFLOW && size==sizeof(target)-1,"intent target buffer bound");
    CHECK(efs_txn_resolve(kv,&t,shard,EFS_TXN_COMMIT)==EFS_OK,"resolve creation");
    size=sizeof(got);CHECK(efs_meta_apply_readlink(kv,ino,got,&size)==EFS_OK && !memcmp(got,target,size),"resolved plain target");
    efs_kv_mem_free(kv);
}

static void test_atomic_symlink(void)
{
    test_atomic_symlink_backend(0);
    test_atomic_symlink_backend(1);
}

static int test_create_lease_apply(int pending, struct efs_kv *kv,
                                    const struct efs_opid_req *q,
                                    const uint8_t *uuid, efs_ino_t *out)
{
    if (pending)
        return efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,
                                      "atomic",0,-1,q,uuid,1,out);
    return efs_meta_apply_create_file_log_lease(kv,&g_at,1,S_IFREG|0600,
                                      "atomic",0,-1,q,uuid,1,out);
}
static void test_create_negative_replay(void)
{
  for (int pending = 0; pending < 2; pending++) {
    struct efs_kv *kv=efs_kv_mem_create();
    CHECK(kv && efs_meta_apply_init(kv,T0)==EFS_OK,"negative CREATE init");
    efs_ino_t existing=0,out=0;struct efs_meta_dentry dent;struct efs_opid_reply rep;
    CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"atomic",&existing)==EFS_OK,"existing name");
    uint8_t uuid[EFS_OPID_UUID_LEN]={19};struct efs_opid_req q={0};
    memcpy(q.id.client_uuid,uuid,sizeof(uuid));q.id.session_epoch=1;q.id.seq=1;
    CHECK(efs_session_create(kv,uuid,1)==EFS_OK&&efs_session_register(kv,uuid,1,1)==EFS_OK&&efs_session_establish(kv,1,uuid,1)==EFS_OK,"negative pending session admission");
    struct efs_kv_ops ops=*kv->ops;const struct efs_kv_ops *original=kv->ops;
    create_batch_original=ops.batch;ops.batch=create_batch_fault;kv->ops=&ops;
    create_batch_fail=1;create_batch_calls=0;
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&out)==EFS_ERR_IO,"failed negative verdict remains ambiguous");
    CHECK(create_batch_calls==1 && !create_lease_items,"negative verdict has no ownership effect");
    CHECK(efs_meta_apply_opid_probe(kv,1,&q.id,&rep)==0,"failed negative batch has no replay verdict");
    create_batch_fail=0;
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&out)==EFS_ERR_EXIST && !out,"negative CREATE recorded");
    CHECK(efs_meta_apply_opid_probe(kv,1,&q.id,&rep)==1 && rep.rc==EFS_ERR_EXIST && !rep.ino,"durable negative verdict");
    CHECK(efs_meta_apply_unlink(kv,1,"atomic",T0+1)==EFS_OK,"remove conflicting name");
    create_batch_calls=0;
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&out)==EFS_ERR_EXIST && !out,"late CREATE cannot acquire abandoned ownership");
    CHECK(!create_batch_calls && efs_meta_apply_lookup(kv,1,"atomic",&dent)==EFS_ERR_NOT_FOUND,"negative replay cannot recreate removed name");
    efs_ino_t replacement=0;
    CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"atomic",&replacement)==EFS_OK,
          "another request reuses negatively replayed name");
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&out)==EFS_ERR_EXIST && !out,
          "negative replay retains verdict after name reuse");
    CHECK(efs_meta_apply_lookup(kv,1,"atomic",&dent)==EFS_OK && dent.ino==replacement,
          "negative replay preserves replacement inode");
    CHECK(efs_meta_apply_unlink(kv,1,"atomic",T0+2)==EFS_OK,"remove replacement");
    q.id.seq=2;q.ack=1;
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&out)==EFS_OK && out,"new request can create after negative retirement");
    kv->ops=original;efs_kv_mem_free(kv);
  }
}
static void test_create_initial_lease_atomic(void)
{
  for (int pending = 0; pending < 2; pending++) {
    struct efs_kv *kv=efs_kv_mem_create();
    CHECK(kv!=NULL,"atomic create KV");
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"atomic create init");
    struct efs_kv_ops ops=*kv->ops;
    create_batch_original=ops.batch;ops.batch=create_batch_fault;
    const struct efs_kv_ops *original=kv->ops;kv->ops=&ops;
    uint8_t uuid[EFS_OPID_UUID_LEN]={5};
    struct efs_opid_req q={0};memcpy(q.id.client_uuid,uuid,sizeof(uuid));q.id.session_epoch=1;q.id.seq=1;
    efs_ino_t ino=0;struct efs_meta_dentry dent;struct efs_opid_reply reply;
    /* K5: both the pending and the CREATE-time open lease are session-owned. */
    create_batch_fail=0;
    CHECK(efs_session_create(kv,uuid,1)==EFS_OK&&efs_session_register(kv,uuid,1,1)==EFS_OK&&efs_session_establish(kv,1,uuid,1)==EFS_OK,"atomic CREATE session admission");
    if (pending) {
        CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,
              "atomic",0,-1,NULL,uuid,1,&ino)==EFS_ERR_INVAL,
              "pending CREATE requires durable request identity");
        CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,
              "atomic",0,-1,&q,uuid,2,&ino)==EFS_ERR_INVAL,
              "pending CREATE refuses mismatched lease session");
        struct efs_opid_req invalid = q;
        invalid.ack = invalid.id.seq;
        CHECK(test_create_lease_apply(1,kv,&invalid,uuid,&ino)==EFS_ERR_INVAL,
              "pending CREATE refuses pre-acknowledged sequence");
        invalid = q; invalid.id.seq = EFS_OPID_BITMAP_BITS + 1;
        CHECK(test_create_lease_apply(1,kv,&invalid,uuid,&ino)==EFS_ERR_BUSY,
              "pending CREATE refuses exhausted replay window");
        CHECK(efs_meta_apply_lookup(kv,1,"atomic",&dent)==EFS_ERR_NOT_FOUND,
              "replay pressure cannot create unprotected pending ownership");
    }
    struct efs_opid_req pressure = q;
    pressure.id.seq = EFS_OPID_BITMAP_BITS + 1;
    create_batch_fail=0;create_batch_calls=0;
    CHECK(test_create_lease_apply(pending,kv,&pressure,uuid,&ino)==EFS_ERR_BUSY,
          "ordinary and pending CREATE refuse missing replay capacity");
    CHECK(!create_batch_calls && !ino &&
          efs_meta_apply_lookup(kv,1,"atomic",&dent)==EFS_ERR_NOT_FOUND,
          "replay pressure has no namespace or lease effects");
    create_batch_calls=0;create_batch_fail=1;
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&ino)==EFS_ERR_IO,
          "failed combined CREATE reports error");
    CHECK(create_batch_calls==1 && create_lease_items==1,"lease shares the sole atomic namespace batch");
    CHECK(efs_meta_apply_lookup(kv,1,"atomic",&dent)==EFS_ERR_NOT_FOUND,"no name after failed combined batch");
    CHECK(efs_meta_apply_opid_probe(kv,1,&q.id,&reply)==0,"failed batch records no successful replay verdict");
    create_batch_fail=0;create_batch_calls=0;
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&ino)==EFS_OK && ino,
          "combined create succeeds after retry");
    CHECK(create_batch_calls==1 && create_lease_items==1 && efs_lease_any(kv,ino,1)==1,
          "created inode already protected by atomic lease");
    CHECK(efs_meta_apply_unlink(kv,1,"atomic",T0+1)==EFS_OK,"unlink held created inode");
    struct efs_meta_row row;
    CHECK(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK && row.nlink==0,"open-unlinked inode survives");
    if (pending) {
        CHECK(efs_lease_pending_close(kv,ino,1,uuid,1,q.id.seq+1,1)==EFS_ERR_STALE,
              "atomic pending token comes from CREATE sequence");
        CHECK(efs_lease_close(kv,ino,1,uuid,1)==EFS_OK && efs_lease_any(kv,ino,1)==1,
              "normal close preserves atomic pending ownership");
        CHECK(efs_lease_pending_close(kv,ino,1,uuid,1,q.id.seq,1)==EFS_OK,
              "matching cleanup releases atomic pending token");
    } else CHECK(efs_lease_close(kv,ino,1,uuid,1)==EFS_OK,"close initial lease");
    CHECK(efs_lease_any(kv,ino,1)==0,"initial ownership removed");
    create_batch_calls=0;efs_ino_t replay=0;
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&replay)==EFS_OK && replay==ino,
          "CREATE replay returns original inode after unlink");
    CHECK(!create_batch_calls && efs_lease_any(kv,ino,1)==0,"old replay does not recreate a closed lease");
    efs_ino_t replacement=0;
    CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"atomic",&replacement)==EFS_OK && replacement!=ino,
          "another request reuses successfully replayed name");
    replay=0;create_batch_calls=0;
    CHECK(test_create_lease_apply(pending,kv,&q,uuid,&replay)==EFS_OK && replay==ino,
          "successful CREATE replay cannot become EEXIST or return replacement");
    CHECK(!create_batch_calls && efs_lease_any(kv,ino,1)==0 &&
          efs_meta_apply_lookup(kv,1,"atomic",&dent)==EFS_OK && dent.ino==replacement,
          "successful replay preserves replacement and closed ownership");
    CHECK(efs_meta_apply_unlink(kv,1,"atomic",T0+2)==EFS_OK,"remove successful replay replacement");
    if (pending) {
        struct efs_opid_req later = q;
        later.id.seq++; later.ack = q.id.seq;
        efs_ino_t new_ino = 0;
        CHECK(test_create_lease_apply(1,kv,&later,uuid,&new_ino)==EFS_OK && new_ino,
              "later CREATE retires old replay receipt");
        replay = 0;
        CHECK(test_create_lease_apply(1,kv,&q,uuid,&replay)==EFS_ERR_STALE && !replay,
              "retired CREATE receipt cannot grant unknown adoption");
        CHECK(efs_lease_any(kv,new_ino,1)==1,
              "retired old request cannot affect later CREATE ownership");
    }
    kv->ops=original;efs_kv_mem_free(kv);
  }
}

static void test_reap_bounded_exact_keys(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    efs_ino_t ino=70001; uint64_t gen=9;
    uint8_t key[EFS_KV_KEY_MAX], marker[EFS_META_REAP_VAL], value[64]={0};
    uint32_t kl,vl; struct efs_kv_item item={.op=EFS_KV_PUT};
    struct efs_meta_reap_key keys[EFS_META_REAP_BATCH_MAX], retry[EFS_META_REAP_BATCH_MAX];
    uint32_t n=0;
    CHECK(kv != NULL,"bounded reap KV");
    efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)),ino,key,&kl);
    efs_meta_pack_reap(marker,gen,0);
    item.key=key;item.klen=kl;item.val=marker;item.vlen=sizeof(marker);
    CHECK(efs_kv_batch(kv,&item,1)==EFS_OK,"bounded reap marker");
    for (unsigned i=0;i<19;i++) {
        if (i<13) efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,gen,i,key,&kl);
        else {
            efs_kv_key_inode(efs_kv_inode_shard(ino),ino,key,&kl);
            key[2]=EFS_KV_KIND_APPEND_RECEIPT;
            memset(key+kl,0,20);key[kl]=(uint8_t)i;key[kl+19]=1;kl+=20;
        }
        item.key=key;item.klen=kl;item.val=value;item.vlen=1;
        CHECK(efs_kv_batch(kv,&item,1)==EFS_OK,"bounded reap seed");
    }
    CHECK(efs_meta_reap_select(kv,ino,gen,keys,&n)==EFS_OK && n==8,"bounded reap selects eight");
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,NULL,0)==EFS_ERR_BUSY,
          "empty proposal cannot skip reservations");
    efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)),ino,key,&kl);
    vl=sizeof(value);
    CHECK(efs_kv_get(kv,key,kl,value,&vl)==EFS_OK && vl==sizeof(marker) &&
          !memcmp(value,marker,vl),"busy reap retains marker with reservations");
    memcpy(retry,keys,sizeof(keys));
    CHECK(efs_kv_mem_fail_next_batch(kv)==EFS_OK,"bounded reap fail atomic write");
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,keys,n)==EFS_ERR_IO,"bounded reap failure propagated");
    vl=sizeof(value);
    CHECK(efs_kv_get(kv,keys[0].key,keys[0].len,value,&vl)==EFS_OK,"failed reap preserved selected key");
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,keys,n)==EFS_ERR_BUSY,"bounded reap partial progress");
    CHECK(efs_meta_reap_select(kv,ino,gen,keys,&n)==EFS_OK && n==8,"bounded reap next keys");
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,retry,8)==EFS_ERR_BUSY,"exact replay cannot consume next batch");
    vl=sizeof(value);
    CHECK(efs_kv_get(kv,keys[0].key,keys[0].len,value,&vl)==EFS_OK,"replay preserved next batch");
    retry[0]=keys[0];retry[0].key[3]^=1;
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,retry,1)==EFS_ERR_INVAL,"cross inode key rejected");
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,keys,n)==EFS_ERR_BUSY,"second batch retains marker");
    CHECK(efs_meta_reap_select(kv,ino,gen,keys,&n)==EFS_OK && n==3,"last receipt batch");
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,NULL,0)==EFS_ERR_BUSY,
          "empty proposal cannot skip remaining receipts");
    efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)),ino,key,&kl);
    vl=sizeof(value);
    CHECK(efs_kv_get(kv,key,kl,value,&vl)==EFS_OK && vl==sizeof(marker) &&
          !memcmp(value,marker,vl),"busy reap retains marker with remaining receipts");
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,keys,n)==EFS_OK,"last batch finalizes");
    CHECK(efs_meta_apply_reap_batch(kv,ino,gen,keys,n)==EFS_OK,"last batch replay");
    efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)),ino,key,&kl);vl=sizeof(value);
    CHECK(efs_kv_get(kv,key,kl,value,&vl)==EFS_ERR_NOT_FOUND,"bounded reap removed marker only at end");
    efs_kv_mem_free(kv);
}

/* Reaping an unreferenced inode never schedules a query refresh: its
 * lane, inode and append-cursor deletes advance only the query revisions
 * that make the next (otherwise triggered) rebuild of those shards exact. */
static void test_reap_cleanup_deferred(void)
{
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-meta-reap-cleanup-XXXXXX");
    CHECK(efs_test_mkdtemp(dir) != NULL,"cleanup store dir");
    struct efs_kv_lsm_cfg cfg={EFS_KV_LSM_NOSYNC,0,4,0};
    struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);
    CHECK(kv != NULL,"cleanup store");if(!kv)return;
    efs_ino_t ino=0;struct efs_meta_row row;
    uint8_t key[EFS_KV_KEY_MAX],value[EFS_META_INO_BYTES],lane[EFS_META_LANE_BYTES]={0},cur[24]={0};
    uint8_t marker[EFS_META_REAP_VAL];uint32_t kl;
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"cleanup init");
    CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"z",&ino)==EFS_OK,"cleanup create");
    CHECK(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK,"cleanup row");
    uint32_t ish=efs_kv_inode_shard(ino),lsh=efs_kv_lane_shard(ino,1);
    CHECK(ish!=lsh,"lane 1 in another shard");
    /* The state an unlink leaves for the reaper: nlink 0 row, marker. */
    row.nlink=0;row.active_lanes=2;
    efs_kv_key_inode(ish,ino,key,&kl);efs_meta_pack_inode(&row,value,sizeof(value));
    CHECK(efs_kv_put(kv,key,kl,value,sizeof(value))==EFS_OK,"dead row");
    efs_kv_key_lane(lsh,ino,row.generation,1,key,&kl);
    CHECK(efs_kv_put(kv,key,kl,lane,sizeof(lane))==EFS_OK,"dead lane");
    efs_kv_key_append_cur(ish,ino,row.generation,key,&kl);
    CHECK(efs_kv_put(kv,key,kl,cur,sizeof(cur))==EFS_OK,"dead cursor");
    efs_kv_key_reap(efs_kv_anchor_shard(ish),ino,key,&kl);efs_meta_pack_reap(marker,row.generation,2);
    CHECK(efs_kv_put(kv,key,kl,marker,sizeof(marker))==EFS_OK,"reap marker");
    static uint64_t m0[4096],m1[4096],q0[4096],q1[4096];uint64_t id[2];
    struct efs_kv_lsm_snapshot *snap=NULL;
    CHECK(efs_kv_lsm_metadata_revisions(kv,m0,4096)==EFS_OK,"trigger before");
    CHECK(efs_kv_lsm_snapshot_pin(kv,1<<20,&snap)==EFS_OK && efs_kv_lsm_snapshot_query_revisions(snap,id,q0)==EFS_OK,"content before");
    efs_kv_lsm_snapshot_release(snap);snap=NULL;
    uint64_t deferred=efs_kv_lsm_cleanup_deferred(kv);
    /* As Raft apply does: each command stages in an apply scope and commits
     * at apply_end, after the cleanup scope inside the apply has closed. */
    uint8_t ck[]={'c','u','r'},cv[]={1};
    struct efs_kv_item cursor={EFS_KV_PUT,ck,sizeof(ck),cv,sizeof(cv)};
    CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"sweep apply scope");
    CHECK(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,1,NULL,0)==EFS_OK,"sweep dead lane");
    CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_OK,"sweep committed");
    CHECK(efs_kv_lsm_apply_begin(kv)==EFS_OK,"reap apply scope");
    CHECK(efs_meta_apply_reap_done(kv,ino,row.generation)==EFS_OK,"reap dead inode");
    CHECK(efs_kv_lsm_apply_end(kv,&cursor)==EFS_OK,"reap committed");
    CHECK(efs_meta_apply_get_inode(kv,ino,&row)==EFS_ERR_NOT_FOUND,"dead row removed");
    CHECK(efs_kv_lsm_metadata_revisions(kv,m1,4096)==EFS_OK && !memcmp(m0,m1,sizeof(m0)),
          "reap schedules no query refresh");
    CHECK(efs_kv_lsm_snapshot_pin(kv,1<<20,&snap)==EFS_OK && efs_kv_lsm_snapshot_query_revisions(snap,id,q1)==EFS_OK,"content after");
    efs_kv_lsm_snapshot_release(snap);
    CHECK(q1[ish]>q0[ish] && q1[lsh]>q0[lsh],"reaped shards still invalidate catalog reuse");
    CHECK(efs_kv_lsm_cleanup_deferred(kv)>=deferred+3,"lane, row and cursor deletes deferred");
    efs_kv_lsm_close(kv);
}
/* W124: a reaped inode's lane sweep deletes its chunk rows and then the lane
 * key, but queues no per-chunk GC record: the members' reclaim journals
 * delete the inode's fragments whole. */
static void test_reaped_sweep_no_gc(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0; struct efs_meta_row row;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "W124 init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "reaped", &ino) == EFS_OK, "W124 create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "W124 row");
    for (unsigned c = 0; c < 20; c++) {
        uint32_t ci = c * EFS_META_LANES;
        pub(kv, ino, ci, (uint64_t)(ci + 1) * EFS_MIN_CHUNK_SIZE, 0x7100 + c, 0, T0 + 1, "W124 chunk");
    }
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "reaped", T0 + 2) == EFS_OK, "W124 unlink");
    uint32_t sel[EFS_META_SWEEP_BATCH_MAX], n = 0;
    int rc = EFS_ERR_BUSY, rounds = 0;
    while (rc == EFS_ERR_BUSY && rounds++ < 10) {
        CHECK(efs_meta_lane_sweep_select(kv, ino, row.generation, 0, sel, &n) == EFS_OK, "W124 select");
        rc = efs_meta_apply_lane_sweep_reaped(kv, ino, row.generation, 0, sel, n);
        if (rc == EFS_OK)
            CHECK(efs_meta_apply_lane_sweep_reaped(kv, ino, row.generation, 0, sel, n) == EFS_OK,
                  "W124 replay of the last batch is idempotent");
    }
    CHECK(rc == EFS_OK && rounds == 3, "W124 twenty chunks drain in three bounded batches");
    for (unsigned c = 0; c < 20; c++)
        CHECK(!chunk_present(kv, ino, row.generation, c * EFS_META_LANES), "W124 chunk row deleted");
    uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_LANE_BYTES]; uint32_t kl, vl = sizeof(val);
    efs_kv_key_lane(efs_kv_lane_shard(ino, 0), ino, row.generation, 0, key, &kl);
    CHECK(efs_kv_get(kv, key, kl, val, &vl) == EFS_ERR_NOT_FOUND, "W124 lane key deleted last");
    for (unsigned anchor = 1; anchor <= 2; anchor++) {
        struct gc_probe none; uint8_t pre[EFS_KV_KEY_MAX]; uint32_t plen = 0;
        memset(&none, 0, sizeof(none));
        CHECK(efs_kv_key_gc_prefix(anchor, pre, &plen) == EFS_OK &&
              efs_kv_scan_prefix(kv, pre, plen, gc_probe_cb, &none) == EFS_OK && !none.n,
              "W124 no per-chunk GC record");
    }
    efs_kv_mem_free(kv);
}
/* D25 step 2: one adoption transition, the absent-stamp floor, the
 * epoch-filtered lane EOF and the inode-authority chunk view. The inode
 * epoch is moved directly (put_row) to stand in for a lazy truncate that
 * fences no lane. */
static void test_lane_adoption(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_stat st;
    struct efs_meta_row r;
    struct efs_meta_pub p;
    struct efs_fence_history h;
    struct efs_meta_chunk_view view;
    efs_ino_t ino = 0;
    uint64_t e = 0;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "adopt", &ino) == EFS_OK, "create");
    pub(kv, ino, 3, 1u << 20, 0xD1, 0, T0 + 1, "1 MiB at epoch 0");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 1u << 20, "lane EOF counted at its epoch");

    /* Shrink to 100 at epoch 1 without touching the lane. */
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    r.content_epoch = 1;
    r.base_size = 100;
    put_row(kv, &r);
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 100, "lagging lane EOF ignored");

    /* BOOTSTRAP of the existing lane: the old maximum must not reappear. */
    CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r.generation, 3, 1) == EFS_OK,
          "bootstrap existing lane");
    CHECK(efs_meta_get_lane_epoch(kv, ino, r.generation, 3, &e) == EFS_OK && e == 1,
          "adopted");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 100, "bootstrap cleared the old EOF");

    /* A write at epoch 1, then a duplicate bootstrap keeps its maximum. */
    pub(kv, ino, 3, 4096, 0xD2, 0xD1, T0 + 2, "write at epoch 1");
    CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r.generation, 3, 1) == EFS_OK,
          "duplicate bootstrap");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 4096, "duplicate bootstrap keeps current writes");
    CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r.generation, 3, 0) == EFS_OK &&
              efs_meta_get_lane_epoch(kv, ino, r.generation, 3, &e) == EFS_OK &&
              e == 1, "obsolete bootstrap never lowers the epoch");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 4096, "obsolete bootstrap keeps the maximum");

    /* Publish adoption: epoch 2 on a lane at 1 resets that lane's EOF. */
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row 2");
    r.content_epoch = 2;
    r.base_size = 10;
    put_row(kv, &r);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = 3;
    p.new_size = 20;
    p.expected_gen = 0xD2;
    p.candidate_gen = 0xD3;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = 1;
    p.now = T0 + 3;
    fill_ch(&p.ch);
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE,
          "row epoch still refuses an old same-group publish");
    p.content_epoch = 2;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "publish adopts epoch 2");
    CHECK(efs_meta_get_lane_epoch(kv, ino, r.generation, 3, &e) == EFS_OK && e == 2,
          "publish adopted");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 20, "adoption reset the epoch-1 maximum");

    /* Inode-authority view: masks from the inode history, epoch from the
     * inode, and BUSY when a part is newer than the captured epoch. */
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r, &h) ==
              EFS_OK && r.content_epoch == 2 && h.count == 0, "authority");
    CHECK(efs_meta_get_chunk_view_auth(kv, ino, r.generation, 3,
              EFS_MIN_CHUNK_SIZE, 2, &h, &view) == EFS_OK &&
              view.fence_epoch == 2 && view.bytes.fence_epoch == 2,
          "view carries the inode epoch");
    CHECK(efs_meta_get_chunk_view_auth(kv, ino, r.generation, 3,
              EFS_MIN_CHUNK_SIZE, 1, &h, &view) == EFS_ERR_BUSY,
          "part newer than the captured authority");
    h.count = 1;
    h.entries[0].epoch = 2;
    h.entries[0].size = 3ull * EFS_MIN_CHUNK_SIZE + 7;
    CHECK(efs_meta_get_chunk_view_auth(kv, ino, r.generation, 3,
              EFS_MIN_CHUNK_SIZE, 2, &h, &view) == EFS_OK &&
              view.bytes.parts[0].len == EFS_MIN_CHUNK_SIZE,
          "a fence at the part's own epoch does not mask it");
    h.entries[0].epoch = 3;
    CHECK(efs_meta_get_chunk_view_auth(kv, ino, r.generation, 3,
              EFS_MIN_CHUNK_SIZE, 3, &h, &view) == EFS_OK &&
              view.bytes.parts[0].len == 7,
          "a later fence masks an older part at its size");

    /* Floor: a lane-local publish never creates a stamp. */
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = 5;
    p.new_size = 5ull * EFS_MIN_CHUNK_SIZE + 1;
    p.candidate_gen = 0xD5;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = 2;
    p.now = T0 + 4;
    p.lane_local = 1;
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    fill_ch(&p.ch);
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_BUSY, "absent stamp is BUSY");
    CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r.generation, 5, 2) == EFS_OK,
          "bootstrap lane 5");
    p.content_epoch = 1;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_ERR_STALE,
          "bootstrap floor refuses an older publish");
    p.content_epoch = 2;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "current publish lands");
    efs_kv_mem_free(kv);
}

/* D25 step 3: the single-entry logical truncate apply. */
static int lazy_trunc(struct efs_kv *kv, efs_ino_t ino, uint8_t kind,
                      uint64_t size, uint64_t seq, uint64_t ack, uint64_t *epoch)
{
    struct efs_meta_row r;
    struct efs_meta_truncate_lazy t;
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row for lazy");
    memset(&t, 0, sizeof(t));
    t.ino = ino;
    t.inode_gen = r.generation;
    t.expect_epoch = r.content_epoch;
    t.expect_base_size = r.base_size;
    t.size = size;
    t.mtime_ns = T0 + 100 + seq;
    t.kind = kind;
    t.q.id.client_uuid[15] = 9;
    t.q.id.session_epoch = 1;
    t.q.id.seq = seq;
    t.q.ack = ack;
    return efs_meta_apply_truncate_lazy(kv, &t, epoch);
}

static void test_truncate_lazy(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_stat st;
    struct efs_meta_row r, again;
    struct efs_fence_history h;
    struct efs_meta_chunk_view view;
    struct efs_meta_truncate_lazy t;
    efs_ino_t ino = 0, b = 0;
    uint64_t e = 0;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "lazy", &ino) == EFS_OK, "create");
    for (uint32_t ci = 0; ci < 4; ci++)
        pub(kv, ino, ci * 64, (ci * 64 + 1) * cs, 0xE0 + ci, 0, T0 + 1, "fill");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 193 * cs, "4 chunks, one lane");
    {
        uint64_t gen = 0, ep = 9, floor = 0;
        CHECK(efs_meta_apply_size_floor(kv, ino, 1, &gen, &ep, &floor) == EFS_OK && gen == st.generation &&
                  ep == 0 && floor == 193 * cs, "K190: floor is the lane's claim");
        pub(kv, ino, 1, 300 * cs, 0xE8, 0, T0 + 1, "K190: another lane");
        CHECK(efs_meta_apply_size_floor(kv, ino, 1, &gen, &ep, &floor) == EFS_OK && floor == 193 * cs &&
                  efs_meta_apply_size_floor(kv, ino, 3, &gen, &ep, &floor) == EFS_OK && floor == 300 * cs,
              "K190: only the lanes asked");
    }

    /* Shrink to an unaligned size inside chunk 64: one entry, no deletes. */
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1, 0, &e) ==
              EFS_OK && e == 1, "shrink commits epoch 1");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r, &h) == EFS_OK &&
              r.content_epoch == 1 && r.base_size == 64 * cs + 100 && h.count == 1 &&
              h.entries[0].epoch == 1 && h.revision == 1, "history entry and revision");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 64 * cs + 100, "lagging lane EOF ignored");
    {
        uint64_t gen = 0, ep = 0, floor = 0;
        CHECK(efs_meta_apply_size_floor(kv, ino, 3, &gen, &ep, &floor) == EFS_OK && ep == 1 &&
                  floor == 64 * cs + 100, "K190: floor ignores claims of an older epoch");
        CHECK(efs_meta_apply_size_floor(kv, ino + 99, 3, &gen, &ep, &floor) == EFS_ERR_NOT_FOUND,
              "K190: no file, no floor");
    }
    CHECK(efs_meta_get_chunk_view_auth(kv, ino, r.generation, 128, cs, 1, &h, &view) ==
              EFS_OK && view.bytes.parts[0].len == 0, "row past the size is dead, not deleted");
    CHECK(efs_meta_get_chunk_view_auth(kv, ino, r.generation, 64, cs, 1, &h, &view) ==
              EFS_OK && view.bytes.parts[0].len == 100, "boundary row masked");
    {
        uint8_t k[11] = {0};
        uint8_t v[8];
        uint32_t vn = sizeof(v);
        uint32_t sh = efs_kv_anchor_shard(efs_kv_inode_shard(ino));
        k[0] = (uint8_t)(sh >> 8); k[1] = (uint8_t)sh; k[2] = EFS_KV_KIND_TRUNC_PENDING;
        for (int i = 0; i < 8; i++) k[3 + i] = (uint8_t)(ino >> (56 - 8 * i));
        CHECK(efs_kv_get(kv, k, sizeof(k), v, &vn) == EFS_OK && vn == 8,
              "TRUNC_PENDING committed with the shrink");
    }

    /* Retry of the committed identity: receipt before preconditions. */
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    memset(&t, 0, sizeof(t));
    t.ino = ino; t.inode_gen = r.generation; t.expect_epoch = 0; t.expect_base_size = 7;
    t.size = 64 * cs + 100; t.kind = EFS_META_TRUNCATE_SHRINK;
    t.q.id.client_uuid[15] = 9; t.q.id.session_epoch = 1; t.q.id.seq = 1;
    e = 0;
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &e) == EFS_OK && e == 1,
          "lost-reply retry answers the first result");
    CHECK(efs_meta_apply_get_inode(kv, ino, &again) == EFS_OK &&
              again.content_epoch == 1, "and applies nothing twice");
    t.q.id.seq = 2;
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &e) == EFS_ERR_STALE,
          "a new identity with stale preconditions is STALE");

    /* A write at epoch 1 past the boundary, then a distinct truncate to the
     * same size truncates again. */
    pub(kv, ino, 64, 64 * cs + 4000, 0xF1, 0xE1, T0 + 2, "rewrite at epoch 1");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 64 * cs + 4000, "write extends at epoch 1");
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 3, 0, &e) ==
              EFS_OK && e == 2, "distinct same-size truncate");
    CHECK(efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 64 * cs + 100, "write's EOF discarded");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r, &h) == EFS_OK &&
              h.count == 1 && h.entries[0].epoch == 2, "dominated entry pruned");

    /* Extend: size only, no epoch, no history; refused below base_size. */
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_EXTEND, 10, 4, 0, &e) == EFS_ERR_INVAL,
          "extend below base_size");
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_EXTEND, 200 * cs, 5, 0, &e) == EFS_OK &&
              e == 2, "extend");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r, &h) ==
              EFS_OK && r.base_size == 200 * cs && h.count == 1 &&
              h.revision == 2, "extend keeps the history");
    CHECK(efs_meta_get_chunk_view_auth(kv, ino, r.generation, 64, cs, 2, &h, &view) ==
              EFS_OK && view.bytes.parts[0].len == 100,
          "extend never exposes the discarded tail");

    /* Shrink to 0 leaves one entry. */
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK, 0, 6, 0, &e) == EFS_OK && e == 3,
          "truncate to 0");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r, &h) == EFS_OK &&
              h.count == 1 && h.entries[0].size == 0, "one (E,0) entry");

    /* Acknowledged duplicate: seq 7 acks 1..6, then seq 1 is STALE. */
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_EXTEND, 10, 7, 6, &e) == EFS_OK,
          "ack advances the window");
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1, 0, &e) ==
              EFS_ERR_STALE, "acknowledged duplicate is STALE, never a stub success");

    /* Receipt capacity: a sequence past the window refuses with nothing
     * written (never applied unrecorded). */
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK, 5, 7 + 200, 6, &e) == EFS_ERR_BUSY,
          "beyond the window bitmap: BUSY");
    CHECK(efs_meta_apply_get_inode(kv, ino, &again) == EFS_OK &&
              again.content_epoch == r.content_epoch && again.base_size == r.base_size,
          "refused truncate changed nothing");

    /* History bound: 32 non-dominated entries, the 33rd is BUSY. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "full", &b) == EFS_OK, "create b");
    for (uint64_t i = 0; i < 32; i++)
        CHECK(lazy_trunc(kv, b, EFS_META_TRUNCATE_SHRINK, i + 1, 100 + i, 99 + i, &e) ==
                  EFS_OK, "non-dominated shrink");
    CHECK(lazy_trunc(kv, b, EFS_META_TRUNCATE_SHRINK, 64, 140, 139, &e) == EFS_ERR_BUSY,
          "full history is BUSY");
    CHECK(lazy_trunc(kv, b, EFS_META_TRUNCATE_SHRINK, 0, 141, 140, &e) == EFS_OK,
          "a dominating shrink still prunes and commits");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* K114 fix 1: a SETATTR truncate sent twice under one identity has one effect,
 * in every order a false cut can produce. The host builds each copy's
 * preconditions from the row it reads when it proposes, so a copy is modelled
 * with the preconditions of its own moment. */
static int k114_trunc(struct efs_kv *kv, efs_ino_t ino, uint8_t who, uint8_t kind,
                      uint64_t size, uint64_t seq, uint64_t ack,
                      const struct efs_meta_row *seen, uint64_t *e)
{
    struct efs_meta_truncate_lazy t;
    memset(&t, 0, sizeof(t));
    t.ino = ino;
    t.inode_gen = seen->generation;
    t.expect_epoch = seen->content_epoch;
    t.expect_base_size = seen->base_size;
    t.size = size;
    t.mtime_ns = T0 + 100 + seq;
    t.kind = kind;
    t.q.id.client_uuid[15] = who;
    t.q.id.session_epoch = 1;
    t.q.id.seq = seq;
    t.q.ack = ack;
    return efs_meta_apply_truncate_lazy(kv, &t, e);
}

static void test_k114_truncate_identity(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_row r0, r1, r2, r3, now;
    struct efs_meta_stat st;
    struct efs_fence_history h;
    efs_ino_t ino = 0;
    uint64_t e = 0;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "k114", &ino) == EFS_OK, "create");
    for (uint32_t ci = 0; ci < 4; ci++)
        pub(kv, ino, ci * 64, (ci * 64 + 1) * cs, 0xE0 + ci, 0, T0 + 1, "fill");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r0) == EFS_OK, "row");

    /* (i) the second copy after the first was applied: the first answer, one
     * effect. The client maps EFS_OK to success (efs_client_rpc_setattr). */
    CHECK(k114_trunc(kv, ino, 9, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1, 0,
                     &r0, &e) == EFS_OK && e == 1, "first copy shrinks, epoch 1");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r1, &h) == EFS_OK &&
              r1.content_epoch == 1 && h.count == 1 && h.revision == 1, "one epoch");
    e = 0;
    CHECK(k114_trunc(kv, ino, 9, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1, 0,
                     &r1, &e) == EFS_OK && e == 1, "second copy gets the first answer");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &now, &h) == EFS_OK &&
              now.content_epoch == 1 && now.base_size == r1.base_size &&
              h.count == 1 && h.revision == 1, "and changes nothing");

    /* (ii) another client truncates between the two copies: the repeat does
     * not undo it and does not run again. */
    CHECK(k114_trunc(kv, ino, 10, EFS_META_TRUNCATE_SHRINK, 10 * cs, 1, 0, &r1, &e) ==
              EFS_OK && e == 2, "other client shrinks, epoch 2");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r2, &h) == EFS_OK &&
              r2.content_epoch == 2, "epoch 2");
    e = 0;
    CHECK(k114_trunc(kv, ino, 9, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1, 0,
                     &r2, &e) == EFS_OK && e == 1,
          "repeat after the other change still answers its own first result");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &now, &h) == EFS_OK &&
              now.content_epoch == 2 && now.base_size == r2.base_size &&
              efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 10 * cs, "other client's size and epoch stand");

    /* (iii) false cut: the repeat is applied first, the client goes on, the
     * original copy (built from an older row) arrives last. */
    CHECK(k114_trunc(kv, ino, 9, EFS_META_TRUNCATE_SHRINK, 5 * cs, 2, 1, &r2, &e) ==
              EFS_OK && e == 3, "repeat of seq 2 applied first, epoch 3");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r3, &h) == EFS_OK &&
              r3.content_epoch == 3, "epoch 3");
    e = 0;
    CHECK(k114_trunc(kv, ino, 9, EFS_META_TRUNCATE_SHRINK, 5 * cs, 2, 1, &r2, &e) ==
              EFS_OK && e == 3, "late original, client not yet acknowledged: same answer");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &now, &h) == EFS_OK &&
              now.content_epoch == 3, "still epoch 3");
    CHECK(k114_trunc(kv, ino, 9, EFS_META_TRUNCATE_SHRINK, 2 * cs, 3, 2, &r3, &e) ==
              EFS_OK && e == 4, "client goes on: seq 3 acknowledges seq 2, epoch 4");
    CHECK(k114_trunc(kv, ino, 9, EFS_META_TRUNCATE_SHRINK, 5 * cs, 2, 1, &r2, &e) ==
              EFS_ERR_STALE, "late original after the acknowledgement is refused");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &now, &h) == EFS_OK &&
              now.content_epoch == 4 &&
              efs_meta_apply_getattr(kv, ino, coord_fn, &cc, &st) == EFS_OK &&
              st.size == 2 * cs, "no second effect");
    efs_kv_mem_free(kv);
}

/* K121: a truncate names what its caller observed (revision, content epoch,
 * size). The leader's check refuses it, with no effect and no receipt, when
 * the state moved; the apply re-checks the row's epoch and base size. These
 * are the cases, at the meta-apply layer. */
struct k121_seen {
    uint64_t rev, epoch, size;
    struct efs_meta_row row;
};

static void k121_look(struct efs_kv *kv, struct coord_ctx *cc, efs_ino_t ino,
                      struct k121_seen *v)
{
    struct efs_meta_stat st;
    CHECK(efs_meta_apply_getattr_rev(kv, ino, coord_fn, cc, &st, &v->rev, NULL) == EFS_OK &&
              v->rev != 0, "getattr with a revision, never zero");
    CHECK(efs_meta_apply_get_inode(kv, ino, &v->row) == EFS_OK, "row");
    v->epoch = v->row.content_epoch;
    v->size = st.size;
}

static int k121_precond(struct efs_kv *kv, struct coord_ctx *cc, efs_ino_t ino,
                        uint8_t who, uint64_t seq, uint64_t ack,
                        const struct k121_seen *asked)
{
    struct k121_seen now;
    struct efs_meta_trunc_expect ex = {asked->rev, asked->epoch, asked->size, 0};
    struct efs_opid_req q;

    memset(&q, 0, sizeof(q));
    q.id.client_uuid[15] = who;
    q.id.session_epoch = 1;
    q.id.seq = seq;
    q.ack = ack;
    k121_look(kv, cc, ino, &now);
    return efs_meta_apply_truncate_precond(kv, ino, &q, &ex, now.rev, now.epoch,
                                           now.size, NULL);
}

static void test_k121_truncate_precond(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct k121_seen a, b, c2;
    struct efs_meta_row row;
    efs_ino_t ino = 0;
    uint64_t e = 0, rev0;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "k121", &ino) == EFS_OK, "create");
    k121_look(kv, &cc, ino, &a);
    rev0 = a.rev;
    for (uint32_t ci = 0; ci < 4; ci++)
        pub(kv, ino, ci * 64, (ci * 64 + 1) * cs, 0xE0 + ci, 0, T0 + 1, "fill");
    k121_look(kv, &cc, ino, &a);
    CHECK(a.rev > rev0, "publications move the revision");

    /* (1) a matching tuple passes and the truncate applies. */
    CHECK(k121_precond(kv, &cc, ino, 7, 1, 0, &a) == EFS_OK, "matching tuple passes");
    CHECK(k114_trunc(kv, ino, 7, EFS_META_TRUNCATE_SHRINK, 100 * cs, 1, 0, &a.row, &e) ==
              EFS_OK && e == 1, "and applies");

    /* (2) the tuple observed before that truncate is stale now: refused, and
     * the apply, given the old row's preconditions, changes nothing. */
    CHECK(k121_precond(kv, &cc, ino, 8, 1, 0, &a) == EFS_ERR_STALE,
          "stale tuple (epoch moved) refused");
    k121_look(kv, &cc, ino, &b);
    CHECK(k114_trunc(kv, ino, 8, EFS_META_TRUNCATE_SHRINK, 10 * cs, 1, 0, &a.row, &e) ==
              EFS_ERR_STALE, "apply with the old row's epoch refuses too");
    k121_look(kv, &cc, ino, &c2);
    CHECK(c2.rev == b.rev && c2.epoch == b.epoch && c2.size == b.size,
          "a refused truncate changed nothing");

    /* (3) the same identity after success answers the recorded result even
     * though the state moved on. */
    CHECK(k121_precond(kv, &cc, ino, 7, 1, 0, &a) == EFS_OK,
          "recorded identity passes the check although the state moved");
    e = 0;
    CHECK(k114_trunc(kv, ino, 7, EFS_META_TRUNCATE_SHRINK, 100 * cs, 1, 0, &b.row, &e) ==
              EFS_OK && e == 1, "and the apply answers the recorded result");
    k121_look(kv, &cc, ino, &c2);
    CHECK(c2.rev == b.rev && c2.epoch == b.epoch && c2.size == b.size,
          "with no second effect");

    /* (4) a refused copy leaves no receipt: the same identity with a fresh
     * tuple, and a later identity, both apply. */
    CHECK(k121_precond(kv, &cc, ino, 8, 1, 0, &b) == EFS_OK, "fresh tuple passes");
    CHECK(k114_trunc(kv, ino, 8, EFS_META_TRUNCATE_SHRINK, 10 * cs, 1, 0, &b.row, &e) ==
              EFS_OK, "the refused identity applies later with a fresh tuple");
    k121_look(kv, &cc, ino, &b);
    CHECK(k121_precond(kv, &cc, ino, 9, 1, 0, &a) == EFS_ERR_STALE, "refused again");
    CHECK(k114_trunc(kv, ino, 9, EFS_META_TRUNCATE_SHRINK, 5 * cs, 1, 0, &b.row, &e) ==
              EFS_OK, "a later valid truncate is not blocked by the refused one");

    /* (5) extend: only the base size changed (no lane, no epoch). */
    k121_look(kv, &cc, ino, &a);
    CHECK(k114_trunc(kv, ino, 11, EFS_META_TRUNCATE_EXTEND, 300 * cs, 1, 0, &a.row, &e) ==
              EFS_OK, "another client extends");
    CHECK(k121_precond(kv, &cc, ino, 12, 1, 0, &a) == EFS_ERR_STALE,
          "check: size moved with only the base size changed");
    CHECK(k114_trunc(kv, ino, 12, EFS_META_TRUNCATE_EXTEND, 400 * cs, 1, 0, &a.row, &e) ==
              EFS_ERR_STALE, "apply: base size moved");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK && row.base_size == 300 * cs,
          "and nothing changed");

    /* (6) an overwrite inside the file: size and epoch unchanged, one lane's
     * sequence moved. */
    k121_look(kv, &cc, ino, &a);
    pub(kv, ino, 0, cs, 0xF0, 0xE0, T0 + 5, "overwrite inside the file");
    k121_look(kv, &cc, ino, &b);
    CHECK(b.size == a.size && b.epoch == a.epoch && b.rev != a.rev,
          "overwrite moves the revision only");
    CHECK(k121_precond(kv, &cc, ino, 13, 1, 0, &a) == EFS_ERR_STALE,
          "check refuses a truncate decided before the overwrite");
    CHECK(k121_precond(kv, &cc, ino, 13, 1, 0, &b) == EFS_OK, "and passes a fresh one");
    {   /* zero is never a match */
        struct k121_seen z = b;
        z.rev = 0;
        CHECK(k121_precond(kv, &cc, ino, 14, 1, 0, &z) == EFS_ERR_STALE,
              "unknown revision refused");
    }
    efs_kv_mem_free(kv);
}

/* K121 round 3: the apply-side session check. An entry proposed while its
 * session was established, applied after the session was revoked, is refused
 * and writes nothing. */
static void test_k121_session_at_apply(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct k121_seen a, b;
    struct efs_meta_truncate_lazy t;
    uint8_t uuid[EFS_OPID_UUID_LEN] = {0};
    efs_ino_t ino = 0;
    uint64_t e = 0;
    uint32_t shard;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "k121s", &ino) == EFS_OK, "create");
    for (uint32_t ci = 0; ci < 4; ci++)
        pub(kv, ino, ci * 64, (ci * 64 + 1) * cs, 0xE0 + ci, 0, T0 + 1, "fill");
    shard = efs_kv_inode_shard(ino);
    uuid[15] = 7;
    CHECK(efs_session_establish(kv, shard, uuid, 1) == EFS_OK, "establish");
    k121_look(kv, &cc, ino, &a);
    memset(&t, 0, sizeof(t));
    t.ino = ino;
    t.inode_gen = a.row.generation;
    t.expect_epoch = a.row.content_epoch;
    t.expect_base_size = a.row.base_size;
    t.size = 100 * cs;
    t.mtime_ns = T0 + 100;
    t.kind = EFS_META_TRUNCATE_SHRINK;
    memcpy(t.q.id.client_uuid, uuid, sizeof(uuid));
    t.q.id.session_epoch = 1;
    t.q.id.seq = 1;

    /* proposed while established, the session is revoked before it applies */
    CHECK(efs_session_fence_local(kv, shard, uuid, 2) == EFS_OK, "revoke the session");
    CHECK(efs_meta_apply_truncate_checked(kv, &t, &e) == EFS_ERR_FENCED,
          "a revoked session's late entry is refused");
    k121_look(kv, &cc, ino, &b);
    CHECK(b.rev == a.rev && b.epoch == a.epoch && b.size == a.size,
          "and writes nothing");
    /* no receipt either: the unchecked apply of the same identity still applies */
    CHECK(efs_meta_apply_truncate_lazy(kv, &t, &e) == EFS_OK && e == 1,
          "the refusal left no receipt");

    /* a session that was never established here is refused too */
    t.q.id.client_uuid[15] = 9;
    t.q.id.seq = 2;
    t.expect_epoch = e;
    CHECK(efs_meta_apply_truncate_checked(kv, &t, &e) == EFS_ERR_UNREGISTERED,
          "an unknown session is refused");
    efs_kv_mem_free(kv);
}

/* K121 round 3, the assumption behind a revision check at apply: every
 * publication that is acknowledged bumps the materialized `seq` of its lane
 * before the acknowledgement. One case per kind. The lane value keeps seq in
 * bytes 24..31 (rows.c unpack_lane). The staged kind is in test_pub_stage.c. */
static uint64_t k121_lane_seq(struct efs_kv *kv, efs_ino_t ino, uint8_t lane)
{
    struct efs_meta_row r;
    uint8_t k[EFS_KV_KEY_MAX], v[256];
    uint32_t kl = 0, vl = sizeof(v);
    uint64_t seq = 0;

    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    CHECK(efs_kv_key_lane(efs_kv_lane_shard(ino, lane), ino, r.generation, lane, k, &kl) ==
              EFS_OK, "lane key");
    if (efs_kv_get(kv, k, kl, v, &vl) != EFS_OK || vl < 32)
        return 0;
    for (int i = 0; i < 8; i++)
        seq = (seq << 8) | v[24 + i];
    return seq;
}

static void test_k121_publication_bumps_seq(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_pub p;
    struct efs_meta_chunk ch;
    struct coord_ctx cc;
    struct efs_opid op;
    efs_ino_t ino = 0;
    uint64_t before, after, off = 0;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    session_everywhere(kv, 7);
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k121q",
                                     &ino) == EFS_OK, "create");

    /* whole-chunk image: first publication, then a replacement */
    before = k121_lane_seq(kv, ino, 1);
    pub(kv, ino, 1, 2 * EFS_MIN_CHUNK_SIZE, 0xB1, 0, T0 + 1, "image");
    after = k121_lane_seq(kv, ino, 1);
    CHECK(after > before, "whole-chunk image publication bumps its lane seq");
    before = after;
    pub(kv, ino, 1, 2 * EFS_MIN_CHUNK_SIZE, 0xB2, 0xB1, T0 + 2, "replacement image");
    after = k121_lane_seq(kv, ino, 1);
    CHECK(after > before, "replacement image publication bumps its lane seq");

    /* delta span, twice (two spans on one chunk) */
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = 2;
    p.new_size = 3 * EFS_MIN_CHUNK_SIZE;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.ch = ch;
    p.now = T0 + 3;
    p.delta_off = 0;
    p.delta_len = 47008;
    p.candidate_gen = 0xD1;
    before = k121_lane_seq(kv, ino, 2);
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "span0");
    after = k121_lane_seq(kv, ino, 2);
    CHECK(after > before, "first delta span bumps its lane seq");
    before = after;
    p.delta_off = 47008;
    p.candidate_gen = 0xD2;
    CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "span1");
    after = k121_lane_seq(kv, ino, 2);
    CHECK(after > before, "second delta span bumps its lane seq");

    /* append: reserve, publish below the bar, resolve COMPLETED (the file's
     * own lane 0 carries chunk 0); the completion is the open case below */
    mkop(&op, 7, 1);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 64, &op, coord_fn, &cc, &off) == EFS_OK,
          "reserve");
    before = k121_lane_seq(kv, ino, 0);
    pub(kv, ino, 0, 64, 0xA1, 0, T0 + 4, "append publication within the bar");
    after = k121_lane_seq(kv, ino, 0);
    CHECK(after > before, "an append's publication bumps its lane seq");
    efs_kv_mem_free(kv);
}

/* K121 round 3, OPEN (UNWIRED: fails by design, run it by name:
 * `./tests/test_meta_apply test_k121_append_completion_open`). An append
 * becomes visible when its reservation is resolved COMPLETED. That step moves
 * the visible size (the frontier) without bumping any lane seq, so the
 * revision does not change while stat() does. */
static void test_k121_append_completion_open(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_opid op;
    struct k121_seen a, b;
    efs_ino_t ino = 0;
    uint64_t off = 0, s0, s1;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    session_everywhere(kv, 7);
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k121c",
                                     &ino) == EFS_OK, "create");
    mkop(&op, 7, 1);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 64, &op, coord_fn, &cc, &off) == EFS_OK,
          "reserve");
    pub(kv, ino, 0, 64, 0xA1, 0, T0 + 4, "append publication within the bar");
    s0 = k121_lane_seq(kv, ino, 0);
    k121_look(kv, &cc, ino, &a);
    CHECK(efs_meta_apply_append_resolve(kv, ino, off, EFS_META_APPEND_COMPLETED) == EFS_OK,
          "complete");
    s1 = k121_lane_seq(kv, ino, 0);
    k121_look(kv, &cc, ino, &b);
    CHECK(b.size != a.size, "the completion moved the visible size");
    CHECK(s1 > s0, "OPEN: an append's completion bumps its lane seq");
    CHECK(b.rev != a.rev, "OPEN: the completion moves the revision");
    efs_kv_mem_free(kv);
}

/* K121 stages 2 and 3, the guard of a truncate whose caller may give up: capture, compare,
 * decision row in the effect's batch, pins on the other group's lanes (stage 2 primitives).
 * One kv stands for both Raft groups here, so a "pin" is the transaction's exact-value
 * PREPARE and "the other group" is only which lanes the capture pins. */
struct gfix {
    struct efs_kv *kv;
    struct coord_ctx cc;
    efs_ino_t ino;
    uint32_t shard;
    uint8_t uuid[EFS_OPID_UUID_LEN];
    int own_lane, other_lane;      /* lanes of the inode's group / of the other group */
    struct efs_meta_pin_plan plan;
    struct efs_meta_pin_guard g;
    struct efs_meta_truncate_lazy t;
    struct efs_txid txid;
    uint64_t last_gen[EFS_META_LANES]; /* the chunk of a lane as last published */
};

static uint64_t gfix_gen;
static int gfix_lane_publish(struct gfix *f, int lane)
{
    struct efs_meta_pub p;
    struct efs_meta_chunk ch;
    struct efs_meta_row r;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &r) == EFS_OK, "row");
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = f->ino;
    p.chunk_index = (uint32_t)lane;
    p.new_size = ((uint64_t)lane + 1) * cs;
    p.expected_gen = f->last_gen[lane];
    p.candidate_gen = 0xF0 + (uint64_t)lane + 0x100 * ++gfix_gen;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = r.content_epoch;
    p.now = T0 + 5;
    p.ch = ch;
    p.lane_local = 1;
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    int prc = efs_meta_apply_publish(f->kv, &p);
    if (prc == EFS_OK)
        f->last_gen[lane] = p.candidate_gen;
    return prc;
}

static void gfix_lane_open(struct gfix *f, int lane)
{
    struct efs_meta_row r;

    CHECK(efs_meta_apply_activate_lanes(f->kv, f->ino, 1ULL << lane) == EFS_OK, "activate lane");
    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &r) == EFS_OK, "row");
    CHECK(efs_meta_apply_bootstrap_lane(f->kv, f->ino, r.generation, (uint8_t)lane,
                                        r.content_epoch) == EFS_OK, "bootstrap lane");
    CHECK(gfix_lane_publish(f, lane) == EFS_OK, "first publication on the lane");
}

static void gfix_make(struct gfix *f, const char *name, int with_other)
{
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;
    uint8_t ig;

    memset(f, 0, sizeof(*f));
    f->kv = efs_kv_mem_create();
    f->cc.kv = f->kv;
    CHECK(f->kv != NULL, "kv");
    CHECK(efs_meta_apply_init(f->kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(f->kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, name,
                                     &f->ino) == EFS_OK, "create");
    for (uint32_t ci = 0; ci < 4; ci++)
        pub(f->kv, f->ino, ci * 64, (ci * 64 + 1) * cs, 0xE0 + ci, 0, T0 + 1, "fill lane 0");
    f->shard = efs_kv_inode_shard(f->ino);
    f->uuid[15] = 7;
    CHECK(efs_session_establish(f->kv, f->shard, f->uuid, 1) == EFS_OK, "establish");
    ig = efs_raft_shard_group(f->shard);
    f->own_lane = f->other_lane = -1;
    for (int lane = 1; lane < EFS_META_LANES; lane++) {
        int same = efs_raft_shard_group(efs_kv_lane_shard(f->ino, (uint8_t)lane)) == ig;
        if (same && f->own_lane < 0)
            f->own_lane = lane;
        if (!same && f->other_lane < 0)
            f->other_lane = lane;
    }
    CHECK(f->own_lane > 0 && f->other_lane > 0, "the inode has lanes in both groups");
    gfix_lane_open(f, f->own_lane);
    if (with_other)
        gfix_lane_open(f, f->other_lane);
}

/* Capture, choose a txid whose coordinator is the inode's shard, build the entry. */
static void gfix_capture(struct gfix *f, uint8_t kind, uint64_t size, uint64_t seq)
{
    struct efs_meta_row r;

    CHECK(efs_meta_capture_lane_pins(f->kv, f->ino, coord_fn, &f->cc, &f->plan) == EFS_OK,
          "capture");
    CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &r) == EFS_OK, "row");
    memset(&f->g, 0, sizeof(f->g));
    f->g.cmp = f->plan.cmp;
    f->g.has_txn = f->plan.npins > 0;
    if (f->g.has_txn) {
        f->g.parts = f->plan.parts;
        memset(&f->txid, 0, sizeof(f->txid));
        for (int i = 1; i < 256; i++) {
            f->txid.bytes[0] = (uint8_t)i;
            f->txid.bytes[1] = (uint8_t)seq;
            if (efs_txn_coordinator(&f->txid, &f->plan.parts) == f->shard)
                break;
        }
        CHECK(efs_txn_coordinator(&f->txid, &f->plan.parts) == f->shard,
              "a txid whose coordinator is the inode shard exists");
        f->g.txid = f->txid;
    }
    memset(&f->t, 0, sizeof(f->t));
    f->t.ino = f->ino;
    f->t.inode_gen = r.generation;
    f->t.expect_epoch = r.content_epoch;
    f->t.expect_base_size = r.base_size;
    f->t.size = size;
    f->t.mtime_ns = T0 + 100 + seq;
    f->t.kind = kind;
    memcpy(f->t.q.id.client_uuid, f->uuid, sizeof(f->uuid));
    f->t.q.id.session_epoch = 1;
    f->t.q.id.seq = seq;
    if (kind == EFS_META_TRUNCATE_SHRINK) /* as the handler */
        CHECK(efs_meta_pin_stamp(&f->plan, r.content_epoch + 1) == EFS_OK, "stamp");
    /* The REPORT packer takes a row and a lane 0 of the inode's own shard from one log: no lane of the inode's group
     * may be stamped ahead of the row's entry, so none is ever a pin. */
    for (uint8_t lane = 0; lane < EFS_META_LANES; lane++) {
        uint32_t sh = efs_kv_lane_shard(f->ino, lane), kl = 0;
        uint8_t key[EFS_KV_KEY_MAX];

        if (efs_raft_shard_group(sh) != efs_raft_shard_group(f->shard))
            continue;
        CHECK(efs_kv_key_lane(sh, f->ino, r.generation, lane, key, &kl) == EFS_OK, "lane key");
        for (uint32_t i = 0; i < f->plan.npins; i++)
            CHECK(f->plan.pins[i].klen != kl || memcmp(f->plan.pins[i].key, key, kl), "no pin of an own-group lane");
    }
}

/* For a COMMIT with no shrink entry behind it: stamped pins never meet one (the handler pins on a tuple match only). */
static void gfix_unstamp(struct gfix *f)
{
    for (uint32_t i = 0; i < f->plan.npins; i++) {
        struct efs_meta_mtime_image *im = &f->plan.pins[i];

        im->new_len = im->expected_len;
        if (im->expected_len != EFS_TXN_ABSENT)
            memcpy(im->value, im->expected, im->expected_len);
    }
}

static void gfix_pin(struct gfix *f)
{
    for (uint32_t i = 0; i < f->plan.npins; i++) {
        const struct efs_meta_mtime_image *im = &f->plan.pins[i];
        int absent = im->new_len == EFS_TXN_ABSENT; /* as host_mtime_prepare: a stamped absent lane is a PUT */

        CHECK(efs_txn_prepare_excl_value(f->kv, &f->txid, &f->plan.parts, im->key, im->klen,
                  im->expected, im->expected_len, absent ? EFS_TXN_DEL : EFS_TXN_PUT,
                  im->value, absent ? 0 : im->new_len) == EFS_OK, "pin prepared");
    }
}

static void gfix_resolve(struct gfix *f, int decision)
{
    for (uint32_t i = 0; i < f->plan.parts.n; i++)
        if (f->plan.parts.shard[i] != f->shard)
            CHECK(efs_txn_resolve(f->kv, &f->txid, f->plan.parts.shard[i], decision) == EFS_OK,
                  "pin resolved");
}

static void gfix_unchanged(struct gfix *f, const struct k121_seen *a, const char *why)
{
    struct k121_seen b;

    k121_look(f->kv, &f->cc, f->ino, &b);
    CHECK(b.rev == a->rev && b.epoch == a->epoch && b.size == a->size && !memcmp(&b.row, &a->row, sizeof(b.row)), why);
}

static int gfix_decision(struct gfix *f)
{
    int d = 0;

    return efs_txn_decision_get(f->kv, f->shard, &f->txid, &d) == EFS_OK ? d : 0;
}

/* K204: the request guard of a truncate's mark transaction. Two transactions hold it at once, neither verdict moves the
 * key's version (a repeat of the request prepares it again with observed 0), a second ABORT RESOLVE is harmless, and the
 * entry of an aborted transaction changes nothing while its decision is live, retired or reclaimed. */
static void test_k204_req_guard(void)
{
    struct gfix f;
    struct k121_seen a;
    uint8_t key[EFS_KV_KEY_MAX], gk[EFS_KV_KEY_MAX], buf[EFS_TXN_RECORD_MAX];
    uint32_t kl = 0, gl = 0, bl, sh;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE, now = T0 + 1000000;
    struct efs_txid first, second;
    struct efs_txn_parts parts;
    uint64_t e = 0, ver = 77;

    gfix_make(&f, "k204g", 1);
    gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
    CHECK(f.plan.parts.n == 2 && f.plan.parts.shard[0] == f.shard, "the inode shard is the first participant");
    sh = f.plan.parts.shard[1];
    first = f.txid;
    second = f.txid;
    second.bytes[7] ^= 1;
    parts = f.plan.parts;
    CHECK(efs_kv_key_trunc_req(sh, f.ino, f.uuid, 1, 1, key, &kl) == EFS_OK, "request key");
    CHECK(efs_txn_prepare_guard(f.kv, &first, &parts, key, kl, 0) == EFS_OK &&
              efs_txn_prepare_guard(f.kv, &first, &parts, key, kl, 0) == EFS_OK &&
              efs_txn_prepare_guard(f.kv, &second, &parts, key, kl, 0) == EFS_OK,
          "shared: a repeat and a second transaction prepare it");
    gfix_unstamp(&f); /* the COMMIT below is of the guard; no entry applies */
    gfix_pin(&f);
    CHECK(efs_txn_resolve(f.kv, &first, sh, EFS_TXN_COMMIT) == EFS_OK, "commit resolve");
    CHECK(efs_kv_key_guard(key, kl, first.bytes, gk, &gl) == EFS_OK, "guard key");
    bl = sizeof(buf);
    CHECK(efs_kv_get(f.kv, gk, gl, buf, &bl) == EFS_ERR_NOT_FOUND, "RESOLVE removes the guard");
    CHECK(efs_txn_ver_get(f.kv, key, kl, &ver) == EFS_OK && ver == 0 &&
              efs_txn_prepare_guard(f.kv, &first, &parts, key, kl, 0) == EFS_OK,
          "a COMMIT leaves the version at 0");
    CHECK(efs_txn_resolve(f.kv, &first, sh, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(f.kv, &first, sh, EFS_TXN_ABORT) == EFS_OK &&
              efs_txn_resolve(f.kv, &second, sh, EFS_TXN_ABORT) == EFS_OK,
          "ABORT resolves twice");
    CHECK(efs_txn_ver_get(f.kv, key, kl, &ver) == EFS_OK && ver == 0, "and an ABORT");
    k121_look(f.kv, &f.cc, f.ino, &a);
    CHECK(efs_txn_decide_parts(f.kv, f.shard, &first, &parts, EFS_TXN_ABORT) == EFS_OK, "the retry decides ABORT");
    CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e) == EFS_ERR_STALE, "live ABORT refuses the entry");
    CHECK(efs_txn_retire(f.kv, f.shard, &first, now) == EFS_OK, "retired");
    CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e) == EFS_ERR_STALE, "a retired ABORT refuses it");
    {
        struct efs_txid later = first;
        int d = 0;

        later.bytes[7] ^= 2;
        CHECK(efs_txn_decide_parts(f.kv, f.shard, &later, &parts, EFS_TXN_ABORT) == EFS_OK &&
                  efs_txn_retire(f.kv, f.shard, &later, now + EFS_TXN_DECISION_RETAIN_NS + 1) == EFS_OK,
              "a later retire reclaims the first tombstone");
        CHECK(efs_txn_decision_get(f.kv, f.shard, &first, &d) == EFS_ERR_STALE, "reclaimed");
    }
    CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e) == EFS_ERR_STALE, "a reclaimed one refuses it too");
    gfix_unchanged(&f, &a, "no effect on the file");
    efs_kv_mem_free(f.kv);
}

/* K510: a guarded entry with a transaction whose identity has a receipt (an earlier copy applied without the transaction),
 * and a publication is staged on the file, with no decision yet. The 1.0.1 order: the pinned check is BUSY before the
 * receipt, so the entry decides ABORT and writes no rows. A receipt-first apply (878ffedcc0) answers OK and decides
 * COMMIT: this is red with that change put back. */
static void test_k510_guarded_receipt_pinned(void)
{
    struct gfix f;
    struct efs_meta_pin_guard g0;
    struct efs_meta_row before, after;
    uint64_t e = 0;
    int d = -1;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    gfix_make(&f, "k510rc", 1);
    gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
    CHECK(f.plan.npins == 1 && f.g.has_txn, "one pin: the entry carries a transaction");
    memset(&g0, 0, sizeof(g0));
    g0.cmp = f.plan.cmp;
    CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &g0, &e) == EFS_OK, "an earlier copy without the transaction applies");
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &before) == EFS_OK, "row after the applied copy");
    pin_publication(f.kv, f.ino, f.t.inode_gen);
    CHECK(efs_meta_pub_pinned(f.kv, f.ino, f.t.inode_gen) == EFS_ERR_BUSY, "the staged publication pins the file");
    CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e) == EFS_ERR_BUSY,
          "the transaction entry is BUSY at the apply (1.0.1 order: pinned before the receipt)");
    CHECK(efs_txn_decision_get(f.kv, f.shard, &f.txid, &d) == EFS_OK && d == EFS_TXN_ABORT,
          "its decision is ABORT (red with the receipt-first apply: COMMIT)");
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &after) == EFS_OK && !memcmp(&after, &before, sizeof(after)),
          "no row is written by the refused entry");
    efs_kv_mem_free(f.kv);
}

/* K510: the same operation identity applied again: one effect, the recorded answer to every later copy. Variants: a guard
 * with or without a transaction, a staged publication pinning the file at the first copy or not. */
static void unpin_publication(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    uint8_t pk[24 + EFS_TXN_ID_LEN];
    uint32_t shard = efs_kv_inode_shard(ino);
    memset(pk, 0, sizeof(pk));
    pk[0] = (uint8_t)(shard >> 8);
    pk[1] = (uint8_t)shard;
    pk[2] = EFS_KV_KIND_PUB_STAGE;
    efs_store_be64(pk + 3, ino);
    efs_store_be64(pk + 11, gen);
    pk[19] = EFS_PUB_STAGE_PIN_LANE;
    pk[20] = pk[21] = pk[22] = pk[23] = 0xff;
    memset(pk + 24, 0x33, EFS_TXN_ID_LEN);
    CHECK(efs_kv_del(kv, pk, sizeof(pk)) == EFS_OK, "unpin fixture");
}

static void test_k510_second_copy_once(void)
{
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;
    for (int txn = 0; txn < 2; txn++) {
        for (int pinned = 0; pinned < 2; pinned++) {
            struct gfix f;
            struct efs_meta_pin_guard g0;
            const struct efs_meta_pin_guard *g;
            struct efs_meta_row row2, row3;
            uint64_t e1 = 0, e2 = 0, e3 = 0;
            int rc1, rc2, rc3;

            gfix_make(&f, txn ? "k510dupt" : "k510dupn", 1);
            gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
            memset(&g0, 0, sizeof(g0));
            g0.cmp = f.plan.cmp;
            g = txn ? &f.g : &g0;
            if (pinned)
                pin_publication(f.kv, f.ino, f.t.inode_gen);
            /* the first copy: refused by the pin (BUSY) or applied */
            rc1 = efs_meta_apply_truncate_guarded(f.kv, &f.t, g, &e1);
            CHECK(pinned ? rc1 == EFS_ERR_BUSY : rc1 == EFS_OK,
                  "first copy: BUSY while pinned, applied otherwise");
            if (pinned) {
                unpin_publication(f.kv, f.ino, f.t.inode_gen);
                /* the first copy's transaction is decided ABORT (STALE to a repeat of it): the next attempt re-plans with a
                 * fresh transaction id, as the handler's retry does */
                if (txn)
                    gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 2);
            }
            /* the second copy, same identity: applied once (or answered from the first copy's receipt) */
            rc2 = efs_meta_apply_truncate_guarded(f.kv, &f.t, g, &e2);
            CHECK(rc2 == EFS_OK, "second copy: OK once the pin is gone");
            CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &row2) == EFS_OK, "row after the second copy");
            CHECK(e2 == 1, "second copy: one epoch step for the identity (the first copy wrote none)");
            /* the third copy, same identity: the recorded answer, no second effect */
            rc3 = efs_meta_apply_truncate_guarded(f.kv, &f.t, g, &e3);
            CHECK(rc3 == EFS_OK && e3 == e2, "third copy: the recorded answer, the same epoch");
            CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &row3) == EFS_OK && !memcmp(&row2, &row3, sizeof(row2)),
                  "third copy writes no row (one effect)");
            efs_kv_mem_free(f.kv);
        }
    }
}

static void test_k121_guard(void)
{
    struct gfix f;
    struct k121_seen a;
    uint64_t e = 0, e2 = 0;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;
    uint8_t buf[EFS_META_PIN_WIRE_MAX];
    uint32_t n = 0;
    struct efs_meta_pin_guard back;

    /* 0 the guard of a truncate whose file has one lane (a one-chunk file) is 33 bytes (has_txn 1, digest 16, own_mask 8, one
     * seq 8), the entry 86 + 33 = 119; tests/test_truncate_read_reuse.py stubs the packer at that size */
    {
        struct efs_kv *kv = efs_kv_mem_create();
        struct coord_ctx cc;
        struct efs_meta_pin_plan plan;
        struct efs_meta_pin_guard g1;
        efs_ino_t ino = 0;

        memset(&cc, 0, sizeof(cc));
        cc.kv = kv;
        CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "init");
        CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k121one", &ino) == EFS_OK, "create");
        pub(kv, ino, 0, cs, 0xE0, 0, T0 + 1, "one chunk");
        CHECK(efs_meta_capture_lane_pins(kv, ino, coord_fn, &cc, &plan) == EFS_OK, "capture");
        memset(&g1, 0, sizeof(g1));
        g1.cmp = plan.cmp;
        CHECK(plan.npins == 0 && plan.cmp.own_mask == 1 &&
                  efs_meta_pin_guard_pack(&g1, buf, sizeof(buf), &n) == EFS_OK && n == 33,
              "the guard of a one-chunk truncate is 33 bytes");
        efs_kv_mem_free(kv);
    }

    /* 1 a match with no lane in the other group: one entry, no transaction */
    gfix_make(&f, "k121g1", 0);
    gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
    CHECK(f.plan.npins == 0 && !f.g.has_txn && f.plan.cmp.own_mask != 0,
          "no pin without a lane of the other group; own lanes are compared");
    CHECK(efs_meta_pin_guard_pack(&f.g, buf, sizeof(buf), &n) == EFS_OK &&
              n == 25u + 8u * (uint32_t)__builtin_popcountll(f.plan.cmp.own_mask), "the guard is 25 bytes and 8 per own lane");
    CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e) == EFS_OK && e == 1,
          "match commits");
    CHECK(f.plan.parts.n == 1, "the plan's only participant is the inode shard");
    efs_kv_mem_free(f.kv);

    /* 2 a match with a pinned lane: pins refuse the writer until RESOLVE, then it succeeds */
    gfix_make(&f, "k121g2", 1);
    gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
    CHECK(f.plan.npins == 1 && f.g.has_txn && f.plan.parts.n == 2,
          "one pin, two participants");
    CHECK(efs_meta_pin_guard_pack(&f.g, buf, sizeof(buf), &n) == EFS_OK &&
              efs_meta_pin_guard_unpack(buf, n, &back) == EFS_OK && back.has_txn &&
              !memcmp(back.txid.bytes, f.g.txid.bytes, EFS_TXN_ID_LEN) &&
              back.parts.n == f.g.parts.n && !memcmp(back.cmp.digest, f.g.cmp.digest, sizeof(back.cmp.digest)) && back.cmp.own_mask == f.g.cmp.own_mask &&
              !memcmp(back.cmp.own_seq, f.g.cmp.own_seq, sizeof(back.cmp.own_seq)),
          "the guard's wire form round-trips");
    CHECK(efs_meta_pin_guard_unpack(buf, n - 1, &back) == EFS_ERR_PROTO &&
              efs_meta_pin_guard_unpack(buf, n + 0, &back) == EFS_OK, "a short guard is refused");
    buf[n] = 0;
    CHECK(efs_meta_pin_guard_unpack(buf, n + 1, &back) == EFS_ERR_PROTO,
          "a guard with a trailing byte is refused (the length is exact)");
    {
        uint8_t big[EFS_META_PIN_WIRE_MAX + 8];

        memcpy(big, buf, n);
        big[1 + EFS_TXN_ID_LEN] = 0xff; /* a part count the array cannot hold: refused before it is read */
        memset(big + n, 0, sizeof(big) - n);
        memset(big + 1 + EFS_TXN_ID_LEN + 1, 0x5a, sizeof(big) - (1 + EFS_TXN_ID_LEN + 1));
        CHECK(efs_meta_pin_guard_unpack(big, sizeof(big), &back) == EFS_ERR_PROTO &&
                  back.cmp.own_mask == 0 && back.cmp.digest[0] == 0 && back.parts.shard[0] == 0,
              "a part count over the maximum is refused before the shards are read (nothing was read into the guard)");
    }
    gfix_pin(&f);
    CHECK(gfix_lane_publish(&f, f.other_lane) == EFS_ERR_BUSY,
          "PIN: a pinned lane refuses a writer's publication");
    k121_look(f.kv, &f.cc, f.ino, &a);
    {
        uint64_t b0 = efs_kv_mem_batches(f.kv);

        CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e) == EFS_OK && e == 1,
              "match commits");
        /* ATOMICITY: the effect and its COMMIT decision are ONE batch; two batches would leave a
         * decision-less effect (or an effect-less decision) when the second one fails. */
        CHECK(efs_kv_mem_batches(f.kv) - b0 == 1, "the effect and the decision row are one batch");
    }
    CHECK(gfix_decision(&f) == EFS_TXN_COMMIT, "the COMMIT decision row came with the effect");
    CHECK(gfix_lane_publish(&f, f.other_lane) == EFS_ERR_BUSY,
          "the lane stays pinned until its RESOLVE");
    gfix_resolve(&f, EFS_TXN_COMMIT);
    CHECK(gfix_lane_publish(&f, f.other_lane) == EFS_OK,
          "after the RESOLVE the publication succeeds");
    /* 3 a decision applied twice is idempotent: the receipt answers, nothing moves */
    {
        struct efs_meta_row r1, r2;

        CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &r1) == EFS_OK, "row");
        CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e2) == EFS_OK && e2 == e,
              "the same entry again is the recorded result");
        CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &r2) == EFS_OK && !memcmp(&r1, &r2, sizeof(r1)),
              "and changes nothing");
        CHECK(gfix_decision(&f) == EFS_TXN_COMMIT, "the decision stays COMMIT");
    }
    /* 3b the same identity retried under a NEW transaction (a client retry, a new capture and pin):
     * the receipt answers OK with no effect; the handler resolves every OK answer COMMIT, so the
     * decision row is COMMIT too. The pins hold the lanes' own values here (no row changes): since K121 the handler
     * pins nothing on a receipt, and a stamped pin meets only the entry that raises the row. */
    {
        struct efs_meta_row r1, r2;
        struct efs_txid first = f.txid;
        uint64_t e3 = 0, seq = f.t.q.id.seq;

        gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, seq + 1);
        f.t.q.id.seq = seq;
        f.t.q.ack = 0;
        CHECK(memcmp(f.txid.bytes, first.bytes, EFS_TXN_ID_LEN) != 0, "a new transaction");
        gfix_unstamp(&f);
        gfix_pin(&f);
        CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &r1) == EFS_OK, "row");
        CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e3) == EFS_OK && e3 == e,
              "the receipt answers the retried identity");
        CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &r2) == EFS_OK && !memcmp(&r1, &r2, sizeof(r1)),
              "with no effect");
        CHECK(gfix_decision(&f) == EFS_TXN_COMMIT, "a receipt replay is decided COMMIT, as the handler resolves it");
        gfix_resolve(&f, EFS_TXN_COMMIT);
        CHECK(gfix_lane_publish(&f, f.other_lane) == EFS_OK, "nothing stays pinned");
    }
    efs_kv_mem_free(f.kv);

    /* 4 each single mismatch aborts with no effect and an ABORT decision */
    for (int what = 0; what < 7; what++) {
        static const char *const why[] = {"inode row bytes", "own-group lane seq",
                                          "active_lanes", "session fenced",
                                          "transaction already ABORT", "no pin: row bytes",
                                          "no pin: a same-size rewrite moves an own lane seq (only the compare refuses it)"};
        static const char *const nm[] = {"k121m0", "k121m1", "k121m2", "k121m3", "k121m4", "k121m5", "k121m6"};
        int rc;

        gfix_make(&f, nm[what], what < 5);
        gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
        gfix_pin(&f);
        k121_look(f.kv, &f.cc, f.ino, &a);
        if (what == 0 || what == 5) {
            uint64_t ex = 0;
            CHECK(lazy_trunc(f.kv, f.ino, EFS_META_TRUNCATE_EXTEND, 300 * cs, 1, 0, &ex) == EFS_OK, "row moves");
        }
        else if (what == 1 || what == 6)
            CHECK(gfix_lane_publish(&f, f.own_lane) == EFS_OK, "an own-group lane publishes");
        else if (what == 2) {
            int extra = 5;
            while (extra == f.own_lane || extra == f.other_lane)
                extra++;
            CHECK(efs_meta_apply_activate_lanes(f.kv, f.ino, 1ULL << extra) == EFS_OK, "a lane activates");
        } else if (what == 3)
            CHECK(efs_session_fence_local(f.kv, f.shard, f.uuid, 2) == EFS_OK, "session fenced");
        else
            CHECK(efs_txn_decide_parts(f.kv, f.shard, &f.txid, &f.plan.parts, EFS_TXN_ABORT) == EFS_OK,
                  "recovery decided ABORT first");
        k121_look(f.kv, &f.cc, f.ino, &a);
        rc = efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e);
        CHECK(what == 3 ? rc == EFS_ERR_FENCED : rc == EFS_ERR_STALE, why[what]);
        gfix_unchanged(&f, &a, "no effect on the file");
        if (f.g.has_txn) {
            CHECK(gfix_decision(&f) == EFS_TXN_ABORT, "the entry decided ABORT");
            gfix_resolve(&f, EFS_TXN_ABORT);
            CHECK(gfix_lane_publish(&f, f.other_lane) == EFS_OK, "the pin is gone after the ABORT RESOLVE");
            CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e2) == EFS_ERR_STALE,
                  "a late copy of the entry changes nothing either");
        }
        efs_kv_mem_free(f.kv);
    }
}

/* K121 residual window, the APPLY half (the handler half, one read of the state the entry
 * compares, is tests/test_k121_late_entry.py with its three hold points). The entry is built from
 * ONE capture and the caller's tuple is checked on it; before the entry commits a newer
 * acknowledged publication lands on a lane. Two cases, by the lane's Raft group:
 *   own group: the entry's apply compares the lane `seq` and refuses (STALE, no effect);
 *   other group: the apply cannot see it, so the capture is pinned first: a publication that
 *   landed after the capture makes the pin's exact-value PREPARE refuse (STALE), and one that
 *   comes after the pin is refused until the RESOLVE. Either way the newer publication stands. */
/* The capture itself: a transaction that decides while the capture reads moves it (BUSY, never a
 * stale image); and an apply reads only its own group's keys (a guard naming another group's lane
 * is refused, a part count the array cannot hold is refused before it is read). */
struct flip_ctx {
    struct efs_kv *kv;
    int asks, flip_at; /* answers before ask number flip_at are "undecided", the rest "committed" */
};

static int flip_coord(void *user, const struct efs_txid *t, uint32_t shard, int *dec)
{
    struct flip_ctx *c = user;

    (void)t;
    (void)shard;
    *dec = c->asks++ < c->flip_at ? EFS_TXN_UNDECIDED : EFS_TXN_COMMIT;
    return EFS_OK;
}

static void test_k121_guard_edges(void)
{
    struct gfix f;
    struct flip_ctx fc;
    struct efs_meta_pin_plan plan;
    struct efs_meta_pin_cmp bad;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    /* R6: a lane pinned by an undecided transaction is read as before; the transaction decides
     * before the capture ends, so the recheck refuses the capture */
    gfix_make(&f, "k121e1", 1);
    gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
    gfix_pin(&f);
    CHECK(efs_meta_capture_lane_pins(f.kv, f.ino, coord_fn, &f.cc, &plan) == EFS_OK,
          "an undecided pin reads as before: the capture succeeds");
    /* count the asks of a capture that stays undecided; the transaction then decides at the LAST
     * of them, the recheck's, after every read is done */
    fc.kv = f.kv;
    fc.asks = 0;
    fc.flip_at = 1 << 20;
    CHECK(efs_meta_capture_lane_pins(f.kv, f.ino, flip_coord, &fc, &plan) == EFS_OK && fc.asks >= 2,
          "the read asked, and the recheck asked again");
    fc.flip_at = fc.asks - 1;
    fc.asks = 0;
    CHECK(efs_meta_capture_lane_pins(f.kv, f.ino, flip_coord, &fc, &plan) == EFS_ERR_BUSY,
          "a transaction that decided under the capture moves it (BUSY)");
    gfix_resolve(&f, EFS_TXN_ABORT);

    /* K136: the compare reads the lanes the mask names, so the mask may name only the inode group's */
    bad = f.plan.cmp;
    bad.own_mask |= 1ULL << f.other_lane;
    bad.own_seq[f.other_lane] = 1;
    CHECK(efs_meta_pin_compare(f.kv, f.ino, &bad) == EFS_ERR_INVAL,
          "an own_mask naming a lane of the other group is refused, not read");
    CHECK(efs_meta_pin_compare(f.kv, f.ino, &f.plan.cmp) == EFS_OK, "the genuine capture still matches");
    efs_kv_mem_free(f.kv);
}

static void test_k121_window_open(void)
{
    struct gfix f;
    struct k121_seen a;
    struct efs_meta_stat st;
    uint64_t e = 0;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    /* own-group lane moves after the capture: the apply refuses */
    gfix_make(&f, "k121w1", 1);
    gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
    gfix_pin(&f);
    CHECK(gfix_lane_publish(&f, f.own_lane) == EFS_OK, "a newer publication on an own-group lane");
    k121_look(f.kv, &f.cc, f.ino, &a);
    CHECK(efs_meta_apply_truncate_guarded(f.kv, &f.t, &f.g, &e) == EFS_ERR_STALE,
          "the apply refuses an entry decided before the newer publication");
    gfix_unchanged(&f, &a, "and the newer publication stands, nothing was cut");
    gfix_resolve(&f, EFS_TXN_ABORT);
    efs_kv_mem_free(f.kv);

    /* other-group lane moves after the capture, before the pin: the pin refuses */
    gfix_make(&f, "k121w2", 1);
    gfix_capture(&f, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1);
    CHECK(gfix_lane_publish(&f, f.other_lane) == EFS_OK, "a newer publication on the other group's lane");
    for (uint32_t i = 0; i < f.plan.npins; i++) {
        const struct efs_meta_mtime_image *im = &f.plan.pins[i];
        CHECK(efs_txn_prepare_excl_value(f.kv, &f.txid, &f.plan.parts, im->key, im->klen,
                  im->expected, im->expected_len, EFS_TXN_PUT, im->value, im->new_len) == EFS_ERR_STALE,
              "the pin's exact-value PREPARE refuses a lane that moved");
    }
    CHECK(efs_meta_apply_getattr(f.kv, f.ino, coord_fn, &f.cc, &st) == EFS_OK && st.size > 64 * cs + 100,
          "the newer publication is visible and was not cut");
    efs_kv_mem_free(f.kv);
}

/* K121: truncate() returned EIO with its barrier's END lost, the program then writes and fsync()s, and the first copy of
 * the shrink applies late. The written chunk is past the new size, on a lane of the other group (no new fence there). */
struct k121_late {
    struct gfix f;
    uint64_t old_epoch, end;
    uint32_t ci;
    uint64_t seq; /* request number: a repeated one is answered from the receipt and shrinks nothing */
};

static void k121_late_setup(struct k121_late *l, const char *name)
{
    struct efs_delegation d;
    struct efs_meta_row r;
    struct efs_opid id;

    gfix_make(&l->f, name, 1);
    l->seq = 0;
    l->ci = (uint32_t)l->f.other_lane + 2 * EFS_META_LANES;
    l->end = (uint64_t)(l->ci + 1) * EFS_MIN_CHUNK_SIZE;
    CHECK(efs_meta_apply_get_inode(l->f.kv, l->f.ino, &r) == EFS_OK, "row");
    l->old_epoch = r.content_epoch;
    memset(&id, 0, sizeof(id));
    memcpy(id.client_uuid, l->f.uuid, sizeof(l->f.uuid));
    id.session_epoch = 1;
    id.seq = 500;
    CHECK(efs_delegation_get(l->f.kv, l->f.ino, r.generation, &d) == EFS_OK, "delegation");
    CHECK(efs_delegation_apply(l->f.kv, l->f.ino, r.generation, &id, EFS_DELEG_BARRIER_BEGIN,
                               d.revision, 0) == EFS_OK, "the truncate's barrier begins");
    CHECK(efs_delegation_get(l->f.kv, l->f.ino, r.generation, &d) == EFS_OK &&
              d.phase == EFS_DELEG_PAUSED, "the file is paused under it");
}

/* One publication on the other group's lane at a given content epoch, as a REPORT packed under that epoch carries it. */
static int k121_late_record(struct k121_late *l, uint64_t epoch)
{
    struct efs_meta_row r;
    struct efs_meta_chunk ch;
    struct efs_meta_pub p;

    CHECK(efs_meta_apply_get_inode(l->f.kv, l->f.ino, &r) == EFS_OK, "row");
    fill_ch(&ch);
    memset(&p, 0, sizeof(p));
    p.ino = l->f.ino;
    p.chunk_index = l->ci;
    p.new_size = l->end;
    p.candidate_gen = 0xBEEF;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = epoch;
    p.now = T0 + 6;
    p.ch = ch;
    p.lane_local = 1;
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    return efs_meta_apply_publish(l->f.kv, &p);
}

/* The late copy of a shrink to 64 chunks + 100, as the handler builds it when it finally runs. */
static void k121_late_copy_build(struct k121_late *l)
{
    gfix_capture(&l->f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, 1);
    l->f.t.barrier_seq = 500;
}

static int k121_inv(struct k121_late *l); /* declared early: every order cell ends with it */

static void test_k121_late_copy_then_record(void)
{
    struct k121_late l;
    struct k121_seen a;
    uint64_t e = 0;

    k121_late_setup(&l, "k121late1");
    k121_late_copy_build(&l);
    gfix_pin(&l.f);
    CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_OK, "END lost: the late copy applies");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    int rc = k121_late_record(&l, l.old_epoch);
    k121_look(l.f.kv, &l.f.cc, l.f.ino, &a);
    printf("K121 late copy then record: record rc=%d, size %llu, record ends at %llu\n", rc,
           (unsigned long long)a.size, (unsigned long long)l.end);
    CHECK(rc != EFS_OK || a.size >= l.end, "a record the server accepts is visible (else fsync() 0, bytes missing)");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

static void test_k121_late_record_then_copy(void)
{
    struct k121_late l;
    struct k121_seen before, a;

    /* the copy was built before the record: its pins and compare are older than the record */
    k121_late_setup(&l, "k121late2");
    k121_late_copy_build(&l);
    k121_look(l.f.kv, &l.f.cc, l.f.ino, &before);
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_OK, "the record is accepted");
    for (uint32_t i = 0; i < l.f.plan.npins; i++) {
        const struct efs_meta_mtime_image *im = &l.f.plan.pins[i];
        CHECK(efs_txn_prepare_excl_value(l.f.kv, &l.f.txid, &l.f.plan.parts, im->key, im->klen, im->expected,
                  im->expected_len, EFS_TXN_PUT, im->value, im->new_len) == EFS_ERR_STALE,
              "the late copy's pin refuses the moved lane");
    }
    /* the copy had not reached the handler: its tuple is the one the caller saw before the record */
    CHECK(k121_precond(l.f.kv, &l.f.cc, l.f.ino, 7, 2, 0, &before) == EFS_ERR_STALE,
          "the handler refuses the caller's old tuple");
    k121_look(l.f.kv, &l.f.cc, l.f.ino, &a);
    CHECK(a.size >= l.end, "the record's bytes are visible");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

static void test_k121_late_copy_after_end(void)
{
    struct k121_late l;
    struct k121_seen a;
    struct efs_delegation d;
    struct efs_meta_row r;
    struct efs_opid id;
    uint64_t e = 0;

    k121_late_setup(&l, "k121late3");
    k121_late_copy_build(&l);
    memset(&id, 0, sizeof(id));
    memcpy(id.client_uuid, l.f.uuid, sizeof(l.f.uuid));
    id.session_epoch = 1;
    id.seq = 500;
    CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
    CHECK(efs_delegation_get(l.f.kv, l.f.ino, r.generation, &d) == EFS_OK, "delegation");
    CHECK(efs_delegation_apply(l.f.kv, l.f.ino, r.generation, &id, EFS_DELEG_BARRIER_CANCEL, d.revision, 0) == EFS_OK,
          "the barrier is cancelled, as efs_metadata_end does");
    gfix_pin(&l.f);
    CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_ERR_STALE, "the late copy is refused");
    gfix_resolve(&l.f, EFS_TXN_ABORT);
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_OK, "the record is accepted");
    k121_look(l.f.kv, &l.f.cc, l.f.ino, &a);
    CHECK(a.size >= l.end, "the record's bytes are visible");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* the copy is late as an entry: its pins stand when the record arrives */
static void test_k121_late_record_under_pins(void)
{
    struct k121_late l;
    uint64_t e = 0;

    k121_late_setup(&l, "k121late4");
    k121_late_copy_build(&l);
    gfix_pin(&l.f);
    int rc = k121_late_record(&l, l.old_epoch);
    printf("K121 record under the pins: rc=%d\n", rc);
    CHECK(rc != EFS_OK, "a pinned lane takes no record");
    CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_OK, "the entry applies");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* no late copy and no barrier: a truncate that succeeds, then a record still carrying the old epoch */
static void test_k121_shrink_then_record(void)
{
    struct k121_late l;
    struct k121_seen a;
    struct efs_meta_row r;
    uint64_t e = 0;

    gfix_make(&l.f, "k121ctl", 1);
    l.ci = (uint32_t)l.f.other_lane + 2 * EFS_META_LANES;
    l.end = (uint64_t)(l.ci + 1) * EFS_MIN_CHUNK_SIZE;
    CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
    l.old_epoch = r.content_epoch;
    gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, 1);
    gfix_pin(&l.f);
    CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_OK, "the shrink applies");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    int rc = k121_late_record(&l, l.old_epoch);
    k121_look(l.f.kv, &l.f.cc, l.f.ino, &a);
    printf("K121 plain shrink then record: record rc=%d, size %llu, record ends at %llu\n", rc,
           (unsigned long long)a.size, (unsigned long long)l.end);
    CHECK(rc == EFS_ERR_STALE && a.size < l.end, "the stamped lane refuses the old epoch");
    efs_kv_mem_free(l.f.kv);
}

/* The 1.0.2 repair's order table: one shrink and one record on the other group's lane. The host's pack reads the row
 * before the shrink's inode entry (old epoch) or after it (relabelled: old + 1); the record applies before the lane's
 * pin, under it, or after its RESOLVE. */
static void k121_order_setup(struct k121_late *l, const char *name)
{
    struct efs_meta_row r;

    gfix_make(&l->f, name, 1);
    l->seq = 0;
    l->ci = (uint32_t)l->f.other_lane + 2 * EFS_META_LANES;
    l->end = (uint64_t)(l->ci + 1) * EFS_MIN_CHUNK_SIZE;
    CHECK(efs_meta_apply_get_inode(l->f.kv, l->f.ino, &r) == EFS_OK, "row");
    l->old_epoch = r.content_epoch;
}

static void k121_shrink(struct k121_late *l, int resolve)
{
    uint64_t e = 0;

    gfix_capture(&l->f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, ++l->seq);
    gfix_pin(&l->f);
    CHECK(efs_meta_apply_truncate_guarded(l->f.kv, &l->f.t, &l->f.g, &e) == EFS_OK, "the shrink applies");
    CHECK(e == l->f.t.expect_epoch + 1, "a new shrink, not a replay");
    if (resolve)
        gfix_resolve(&l->f, EFS_TXN_COMMIT);
}

/* old epoch before the pin: accepted, then cut by the shrink */
static void test_k121_order_old_before_pin(void)
{
    struct k121_late l;
    struct k121_seen a;

    k121_order_setup(&l, "k121o1");
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_OK, "accepted before the shrink");
    k121_shrink(&l, 1);
    k121_look(l.f.kv, &l.f.cc, l.f.ino, &a);
    CHECK(a.size == 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, "the shrink cuts it");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* relabelled: under the pin it waits, after RESOLVE it is applied and visible */
static void test_k121_order_relabelled(void)
{
    struct k121_late l;
    struct k121_seen a;

    k121_order_setup(&l, "k121o2");
    k121_shrink(&l, 0);
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_ERR_BUSY, "row new, lane not yet resolved: the record waits");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_OK, "after RESOLVE it applies");
    k121_look(l.f.kv, &l.f.cc, l.f.ino, &a);
    CHECK(a.size >= l.end, "and is visible");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* old epoch after RESOLVE: must be refused. RED before the repair. */
static void test_k121_order_old_after_resolve(void)
{
    struct k121_late l;

    k121_order_setup(&l, "k121o3");
    k121_shrink(&l, 1);
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_ERR_STALE, "old epoch after the shrink's RESOLVE is refused");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* two shrinks: a record relabelled to the first epoch meets the second's stamp. RED before the repair. */
static void test_k121_order_two_shrinks(void)
{
    struct k121_late l;

    k121_order_setup(&l, "k121o4");
    k121_shrink(&l, 1);
    k121_shrink(&l, 1);
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_ERR_STALE, "first epoch after the second RESOLVE is refused");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* An active lane of the other group with no row yet: its bootstrap, packed under the old epoch, applies after the
 * shrink. The old record that follows must be refused. RED before the repair. */
static void test_k121_order_absent_row(void)
{
    struct k121_late l;
    struct efs_meta_row r;
    int lane;

    k121_order_setup(&l, "k121o5");
    for (lane = l.f.other_lane + 1; lane < EFS_META_LANES; lane++)
        if (efs_raft_shard_group(efs_kv_lane_shard(l.f.ino, (uint8_t)lane)) !=
            efs_raft_shard_group(efs_kv_inode_shard(l.f.ino)))
            break;
    CHECK(lane < EFS_META_LANES, "a second lane in the other group");
    CHECK(efs_meta_apply_activate_lanes_at(l.f.kv, l.f.ino, 1ull << lane, l.old_epoch) == EFS_OK, "activated");
    CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
    l.ci = (uint32_t)lane + 2 * EFS_META_LANES;
    k121_shrink(&l, 1);
    CHECK(efs_meta_apply_bootstrap_lane(l.f.kv, l.f.ino, r.generation, (uint8_t)lane, l.old_epoch) == EFS_OK,
          "the bootstrap applies late");
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_ERR_STALE, "an old record on the late-bootstrapped lane is refused");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* Documents what the apply does with the captured epoch (green): an unconditional image is refused while another
 * writer's unseen span is of its epoch or newer, and replaces it once the image is labelled with a later one. So the
 * host must not relabel a record and keep it unconditional. */
static void test_k121_order_unconditional_span(void)
{
    struct k121_late l;
    struct efs_meta_row r;
    struct efs_meta_pub p;

    k121_order_setup(&l, "k121o6");
    CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
    l.ci = (uint32_t)l.f.other_lane;
    memset(&p, 0, sizeof(p));
    p.ino = l.f.ino;
    p.chunk_index = l.ci;
    p.new_size = (uint64_t)(l.ci + 1) * EFS_MIN_CHUNK_SIZE;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = l.old_epoch;
    p.now = T0 + 6;
    fill_ch(&p.ch);
    p.lane_local = 1;
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    p.candidate_gen = 0x5A;
    p.delta_off = 4096;
    p.delta_len = 4096;
    CHECK(efs_meta_apply_publish(l.f.kv, &p) == EFS_OK, "another writer's span");
    p.delta_off = p.delta_len = 0;
    p.candidate_gen = 0xF0;
    p.unconditional = 1;
    CHECK(efs_meta_apply_publish(l.f.kv, &p) == EFS_ERR_STALE, "at its own epoch the image is refused");
    p.content_epoch = l.old_epoch + 1;
    CHECK(efs_meta_apply_publish(l.f.kv, &p) == EFS_OK, "labelled later it replaces the span");
    efs_kv_mem_free(l.f.kv);
}

/* The cells below put the repair's stamp into the captured pins by hand (lane_adopt, an absent row created) and run the
 * real PREPARE, entry, RESOLVE and publish over it. They are green today: they test the design, not product code. */
static void k121_stamp(struct k121_late *l)
{
    CHECK(efs_meta_pin_stamp(&l->f.plan, l->f.t.expect_epoch + 1) == EFS_OK, "stamp");
}

static void k121_stamped_pin(struct k121_late *l)
{
    for (uint32_t i = 0; i < l->f.plan.npins; i++) {
        const struct efs_meta_mtime_image *im = &l->f.plan.pins[i];

        CHECK(efs_txn_prepare_excl_value(l->f.kv, &l->f.txid, &l->f.plan.parts, im->key, im->klen, im->expected,
                                         im->expected_len, EFS_TXN_PUT, im->value, im->new_len) == EFS_OK,
              "stamped pin prepared");
    }
}

static void k121_stamped_shrink(struct k121_late *l, int decision)
{
    uint64_t e = 0;

    gfix_capture(&l->f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, ++l->seq);
    k121_stamp(l);
    k121_stamped_pin(l);
    if (decision == EFS_TXN_COMMIT) {
        CHECK(efs_meta_apply_truncate_guarded(l->f.kv, &l->f.t, &l->f.g, &e) == EFS_OK, "the shrink applies");
        CHECK(e == l->f.t.expect_epoch + 1, "a new shrink, not a replay");
    }
    gfix_resolve(&l->f, decision);
}

static uint32_t k121_lane_bytes(struct k121_late *l, uint8_t *out)
{
    struct efs_meta_row r;
    uint8_t key[EFS_KV_KEY_MAX], lane = (uint8_t)(l->ci % EFS_META_LANES);
    uint32_t kl = 0, len = LANE_VAL;

    CHECK(efs_meta_apply_get_inode(l->f.kv, l->f.ino, &r) == EFS_OK, "row");
    CHECK(efs_kv_key_lane(efs_kv_lane_shard(l->f.ino, lane), l->f.ino, r.generation, lane, key, &kl) == EFS_OK, "key");
    return efs_kv_get(l->f.kv, key, kl, out, &len) == EFS_OK ? len : 0;
}

/* A record on another chunk of the lane: it makes the lane's row, and the cell's own record stays unpublished. */
static void k121_lane_row(struct k121_late *l)
{
    l->ci += EFS_META_LANES;
    CHECK(k121_late_record(l, l->old_epoch) == EFS_OK, "a row on the lane");
    l->ci -= EFS_META_LANES;
}

/* stamped: old refused after RESOLVE, the relabelled epoch applies; a second shrink moves both on */
static int k121_inv(struct k121_late *l); /* no lane fence above the row's epoch */

static void test_k121_design_orders(void)
{
    struct k121_late l;
    struct k121_seen a;

    k121_order_setup(&l, "k121d1");
    k121_lane_row(&l);
    k121_stamped_shrink(&l, EFS_TXN_COMMIT);
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_ERR_STALE, "old epoch refused");
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_OK, "relabelled applies");
    k121_look(l.f.kv, &l.f.cc, l.f.ino, &a);
    CHECK(a.size >= l.end, "and is visible");
    k121_stamped_shrink(&l, EFS_TXN_COMMIT);
    l.ci += 2 * EFS_META_LANES; /* another object of the same lane, past the cut */
    l.end = (uint64_t)(l.ci + 1) * EFS_MIN_CHUNK_SIZE;
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_ERR_STALE, "first epoch refused after the second shrink");
    CHECK(k121_late_record(&l, l.old_epoch + 2) == EFS_OK, "second epoch applies");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* an aborted shrink leaves the lane byte-equal; an extend's capture leaves the pinned values equal */
static void test_k121_design_abort_extend(void)
{
    struct k121_late l;
    uint8_t before[LANE_VAL], after[LANE_VAL];

    k121_order_setup(&l, "k121d2");
    k121_lane_row(&l);
    uint32_t n = k121_lane_bytes(&l, before);
    k121_stamped_shrink(&l, EFS_TXN_ABORT);
    CHECK(n && k121_lane_bytes(&l, after) == n && !memcmp(before, after, n), "ABORT: the lane is byte-equal");
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_OK, "and takes the old epoch");
    gfix_capture(&l.f, EFS_META_TRUNCATE_EXTEND, 100 * (uint64_t)EFS_MIN_CHUNK_SIZE, 2);
    for (uint32_t i = 0; i < l.f.plan.npins; i++) {
        const struct efs_meta_mtime_image *im = &l.f.plan.pins[i];
        CHECK(im->new_len == im->expected_len &&
                  (im->expected_len == EFS_TXN_ABSENT || !memcmp(im->value, im->expected, im->expected_len)),
              "an extend's pins keep the lanes");
    }
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* two shrinks captured from one row: the second's pin and entry are refused */
static void test_k121_design_two_captures(void)
{
    struct k121_late l;
    struct gfix second;
    uint64_t e = 0;

    k121_order_setup(&l, "k121d3");
    k121_lane_row(&l);
    gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, 63 * (uint64_t)EFS_MIN_CHUNK_SIZE, 2);
    k121_stamp(&l);
    second = l.f;
    k121_stamped_shrink(&l, EFS_TXN_COMMIT);
    int pin_refused = 0;
    for (uint32_t i = 0; i < second.plan.npins; i++) {
        const struct efs_meta_mtime_image *im = &second.plan.pins[i];
        pin_refused |= efs_txn_prepare_excl_value(second.kv, &second.txid, &second.plan.parts, im->key, im->klen,
                           im->expected, im->expected_len, EFS_TXN_PUT, im->value, im->new_len) == EFS_ERR_STALE;
    }
    CHECK(pin_refused, "the lane moved: the second pin is refused");
    CHECK(efs_meta_apply_truncate_guarded(second.kv, &second.t, &second.g, &e) == EFS_ERR_STALE,
          "and its entry: the row's epoch moved");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* an absent row created by the stamp: the late bootstrap changes nothing, later writes and bootstraps work */
static void test_k121_design_absent_row(void)
{
    struct k121_late l;
    struct efs_meta_row r;
    struct efs_meta_lane_bootstrap q;
    uint8_t before[LANE_VAL], after[LANE_VAL];
    int lane;

    k121_order_setup(&l, "k121d4");
    for (lane = l.f.other_lane + 1; lane < EFS_META_LANES; lane++)
        if (efs_raft_shard_group(efs_kv_lane_shard(l.f.ino, (uint8_t)lane)) !=
            efs_raft_shard_group(efs_kv_inode_shard(l.f.ino)))
            break;
    CHECK(efs_meta_apply_activate_lanes_at(l.f.kv, l.f.ino, 1ull << lane, l.old_epoch) == EFS_OK, "activated");
    CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
    l.ci = (uint32_t)lane + 2 * EFS_META_LANES;
    l.end = (uint64_t)(l.ci + 1) * EFS_MIN_CHUNK_SIZE;
    k121_stamped_shrink(&l, EFS_TXN_COMMIT);
    uint32_t n = k121_lane_bytes(&l, before);
    CHECK(n == LANE_VAL, "the stamp created the row");
    CHECK(efs_meta_apply_bootstrap_lane(l.f.kv, l.f.ino, r.generation, (uint8_t)lane, l.old_epoch) == EFS_OK &&
              k121_lane_bytes(&l, after) == n && !memcmp(before, after, n), "the late bootstrap changes nothing");
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_ERR_STALE, "old refused");
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_OK, "relabelled applies: the lane is not stuck");
    int rc = efs_meta_capture_lane_bootstrap(l.f.kv, l.f.ino, r.generation, l.ci, EFS_MIN_CHUNK_SIZE, coord_fn,
                                             &l.f.cc, &q);
    printf("K121 durable bootstrap capture on a stamped lane: rc=%d\n", rc);
    CHECK(rc == EFS_OK, "the durable bootstrap captures on it");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* a relabelled record packed conditional (expected_gen read by the host, the writer's span list): the three common
 * cases pass at once, a second copy answers OK, an unseen span is kept. Both kinds of lane. */
static void test_k121_design_conditional(void)
{
    for (int own = 0; own < 2; own++) {
        struct k121_late l;
        struct efs_meta_row r;
        struct efs_meta_pub p;

        k121_order_setup(&l, own ? "k121d6" : "k121d5");
        l.ci = (uint32_t)(own ? l.f.own_lane : l.f.other_lane);
        CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
        memset(&p, 0, sizeof(p));
        p.ino = l.f.ino;
        p.chunk_index = l.ci + 5 * EFS_META_LANES;  /* no row yet */
        p.new_size = (uint64_t)(p.chunk_index + 1) * EFS_MIN_CHUNK_SIZE;
        p.coding_profile_id = EFS_META_PROFILE_K2F1;
        p.content_epoch = l.old_epoch;
        p.now = T0 + 6;
        fill_ch(&p.ch);
        p.lane_local = !own;
        p.inode_gen = r.generation;
        p.mtime_gen = r.mtime_gen;
        p.candidate_gen = 0xA1;
        p.expected_gen = 0;
        CHECK(efs_meta_apply_publish(l.f.kv, &p) == EFS_OK, "a chunk without a row passes");
        CHECK(efs_meta_apply_publish(l.f.kv, &p) == EFS_OK, "its second copy answers OK");
        p.candidate_gen = 0xA2;
        p.expected_gen = 0xA1;
        CHECK(efs_meta_apply_publish(l.f.kv, &p) == EFS_OK, "a whole image over a base without spans passes");
        p.delta_off = p.delta_len = 4096;
        p.candidate_gen = 0x5A;
        CHECK(efs_meta_apply_publish(l.f.kv, &p) == EFS_OK, "another writer's span");
        p.delta_off = p.delta_len = 0;
        p.candidate_gen = 0xA3;
        p.expected_gen = 0xA2;
        CHECK(efs_meta_apply_publish(l.f.kv, &p) == EFS_ERR_STALE, "a writer that did not see the span is refused");
        CHECK(k121_inv(&l), "no lane fence above the row");
        efs_kv_mem_free(l.f.kv);
    }
}

/* stamped pins standing and the entry applied; the RESOLVE is the caller's */
static void k121_stamped_entry(struct k121_late *l, uint64_t seq)
{
    uint64_t e = 0;

    gfix_capture(&l->f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, seq);
    k121_stamp(l);
    k121_stamped_pin(l);
    CHECK(efs_meta_apply_truncate_guarded(l->f.kv, &l->f.t, &l->f.g, &e) == EFS_OK, "the entry applies");
    CHECK(e == l->f.t.expect_epoch + 1, "a new shrink, not a replay");
    l->seq = seq;
}

static void k121_stat(struct k121_late *l, struct efs_meta_stat *st)
{
    uint64_t rev = 0;

    CHECK(efs_meta_apply_getattr_rev(l->f.kv, l->f.ino, coord_fn, &l->f.cc, st, &rev, NULL) == EFS_OK, "stat");
}

/* the second shrink: a relabelled record before its pin is applied and cut; under the pin it waits; after it, refused */
static void test_k121_design_second_shrink(void)
{
    struct k121_late l;
    struct efs_meta_stat st;

    k121_order_setup(&l, "k121e1");
    k121_lane_row(&l);
    k121_stamped_shrink(&l, EFS_TXN_COMMIT);
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_OK, "before the second pin it applies");
    k121_stamped_entry(&l, 2);
    l.ci += 2 * EFS_META_LANES;
    l.end = (uint64_t)(l.ci + 1) * EFS_MIN_CHUNK_SIZE;
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_ERR_BUSY, "between the pin and RESOLVE: the first epoch waits");
    CHECK(k121_late_record(&l, l.old_epoch + 2) == EFS_ERR_BUSY, "and so does the second");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_ERR_STALE, "after it the first epoch is refused");
    k121_stat(&l, &st);
    CHECK(st.size == 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, "the record before the second pin was cut");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* the handler dies after the entry: recovery resolves from the recorded decision, the stamp comes with it */
static void test_k121_design_recovery(void)
{
    struct k121_late l;
    int d = EFS_TXN_UNDECIDED;

    k121_order_setup(&l, "k121e2");
    k121_lane_row(&l);
    k121_stamped_entry(&l, 1);
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_ERR_BUSY, "intent standing");
    CHECK(efs_txn_decision_get(l.f.kv, l.f.shard, &l.f.txid, &d) == EFS_OK && d == EFS_TXN_COMMIT,
          "the entry recorded COMMIT");
    gfix_resolve(&l.f, d);
    CHECK(k121_late_record(&l, l.old_epoch) == EFS_ERR_STALE, "stamped by recovery's RESOLVE");
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_OK, "the new epoch applies");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* a lane activated between the capture and the entry has no pin: the entry is refused */
static void test_k121_design_late_activation(void)
{
    struct k121_late l;
    uint64_t e = 0;
    int lane;

    k121_order_setup(&l, "k121e3");
    gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, 1);
    for (lane = l.f.other_lane + 1; lane < EFS_META_LANES; lane++)
        if (efs_raft_shard_group(efs_kv_lane_shard(l.f.ino, (uint8_t)lane)) !=
            efs_raft_shard_group(efs_kv_inode_shard(l.f.ino)))
            break;
    CHECK(efs_meta_apply_activate_lanes_at(l.f.kv, l.f.ino, 1ull << lane, l.old_epoch) == EFS_OK, "activated late");
    k121_stamp(&l);
    k121_stamped_pin(&l);
    CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_ERR_STALE, "the entry is refused");
    gfix_resolve(&l.f, EFS_TXN_ABORT);
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* a second copy of an applied record, after a later shrink: answered as done, nothing changes */
static void test_k121_design_second_copy(void)
{
    struct k121_late l;
    struct efs_meta_stat before, after;

    k121_order_setup(&l, "k121e4");
    k121_lane_row(&l);
    k121_stamped_shrink(&l, EFS_TXN_COMMIT);
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_OK, "applied");
    k121_stamped_entry(&l, 2);
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    k121_stat(&l, &before);
    CHECK(k121_late_record(&l, l.old_epoch + 1) == EFS_OK, "the second copy answers as done");
    k121_stat(&l, &after);
    CHECK(after.size == before.size && after.alloc == before.alloc, "and changes nothing");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* the pins 1.0.1 writes (value = expected, an absent row stays absent) leave the lanes byte-equal under this apply */
static void test_k121_design_101_entry(void)
{
    struct k121_late l;
    uint8_t before[LANE_VAL], after[LANE_VAL];
    uint64_t e = 0;

    k121_order_setup(&l, "k121e5");
    k121_lane_row(&l);
    uint32_t n = k121_lane_bytes(&l, before);
    gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, 1);
    for (uint32_t i = 0; i < l.f.plan.npins; i++) { /* as 1.0.1 captured them, whatever the capture does now */
        struct efs_meta_mtime_image *im = &l.f.plan.pins[i];
        im->new_len = im->expected_len;
        if (im->expected_len != EFS_TXN_ABSENT)
            memcpy(im->value, im->expected, im->expected_len);
    }
    gfix_pin(&l.f);
    CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_OK, "the entry applies");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    CHECK(n && k121_lane_bytes(&l, after) == n && !memcmp(before, after, n), "the lane row is unchanged");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

/* size and st_blocks' source, with and without the stamp, after the RESOLVE and after the sweep */
static void test_k121_design_stat_sweep(void)
{
    uint64_t size[2][2], alloc[2][2];

    for (int stamped = 0; stamped < 2; stamped++) {
        struct k121_late l;
        struct efs_meta_stat st;
        struct efs_meta_row r;
        struct efs_fence_history h;

        k121_order_setup(&l, stamped ? "k121e7" : "k121e6");
        uint32_t past = l.ci;
        l.ci = (uint32_t)l.f.other_lane; /* a chunk below the cut */
        l.end = (uint64_t)(l.ci + 1) * EFS_MIN_CHUNK_SIZE;
        l.ci += EFS_META_LANES;
        l.end = (uint64_t)(l.ci + 1) * EFS_MIN_CHUNK_SIZE;
        CHECK(k121_late_record(&l, l.old_epoch) == EFS_OK, "below the cut");
        l.ci = past;
        l.end = (uint64_t)(l.ci + 1) * EFS_MIN_CHUNK_SIZE;
        CHECK(k121_late_record(&l, l.old_epoch) == EFS_OK, "past the cut");
        if (stamped)
            k121_stamped_shrink(&l, EFS_TXN_COMMIT);
        else
            k121_shrink(&l, 1);
        k121_stat(&l, &st);
        size[stamped][0] = st.size, alloc[stamped][0] = st.alloc;
        CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
        CHECK(efs_meta_get_fence_history(l.f.kv, l.f.ino, r.generation, EFS_META_FENCE_INODE, &h) == EFS_OK, "history");
        for (int pass = 0; pass < 4; pass++)
            for (int lane = 0; lane < EFS_META_LANES; lane++)
                if (r.active_lanes & (1ull << lane))
                    CHECK(efs_meta_apply_trunc_sweep(l.f.kv, l.f.ino, r.generation, (uint8_t)lane, r.content_epoch,
                                                     EFS_MIN_CHUNK_SIZE, &h) == EFS_OK, "swept");
        k121_stat(&l, &st);
        size[stamped][1] = st.size, alloc[stamped][1] = st.alloc;
        CHECK(k121_inv(&l), "no lane fence above the row");
        efs_kv_mem_free(l.f.kv);
    }
    printf("K121 size/alloc plain %llu/%llu then %llu/%llu, stamped %llu/%llu then %llu/%llu\n",
           (unsigned long long)size[0][0], (unsigned long long)alloc[0][0], (unsigned long long)size[0][1],
           (unsigned long long)alloc[0][1], (unsigned long long)size[1][0], (unsigned long long)alloc[1][0],
           (unsigned long long)size[1][1], (unsigned long long)alloc[1][1]);
    CHECK(!memcmp(size[0], size[1], sizeof(size[0])) && !memcmp(alloc[0], alloc[1], sizeof(alloc[0])),
          "size and alloc are the same with and without the stamp");
}

/* a set's stage standing on a chunk of the lane does not keep the shrink's pin out; its commit waits for RESOLVE and
 * then applies without moving the size */
/* `inode_pin`: the set's pin on the inode row, which the product's set prepares with its stages (host_pub_unit_stage). */
static void k121_standing_stage(int inode_pin)
{
    struct k121_late l;
    struct efs_meta_row r;
    struct efs_meta_pub p;
    struct efs_meta_stat st;
    struct efs_txid t;
    struct efs_txn_parts parts;
    struct efs_opid sender;
    uint8_t key[EFS_KV_KEY_MAX], pay[EFS_PUB_STAGE_PREPARE_LEN];
    uint32_t kl = 0;
    uint64_t born = T0;

    k121_order_setup(&l, inode_pin ? "k121e9" : "k121e8");
    k121_lane_row(&l);
    CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
    uint8_t lane = (uint8_t)l.f.other_lane;
    uint32_t lsh = efs_kv_lane_shard(l.f.ino, lane);
    memset(&p, 0, sizeof(p));
    p.ino = l.f.ino;
    p.chunk_index = lane;
    p.new_size = (uint64_t)(lane + 1) * EFS_MIN_CHUNK_SIZE;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = l.old_epoch;
    p.now = T0 + 6;
    fill_ch(&p.ch);
    p.lane_local = 1;
    p.unconditional = 1;
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    p.candidate_gen = 0x57;
    memset(&sender, 0, sizeof(sender));
    memcpy(sender.client_uuid, l.f.uuid, sizeof(l.f.uuid));
    sender.session_epoch = 1;
    struct efs_put_ticket tk;
    p.fresh_object = 1; /* a stage carries an admitted ticket */
    p.ticketed = 1;
    p.put_id = sender;
    p.put_id.seq = 0x57;
    p.candidate_gen = efs_meta_candidate_gen(sender.client_uuid, 1, 0x57, p.chunk_index, 0); /* the ticket's object */
    p.publication_id = p.put_id;
    p.put_fragment_len = EFS_MIN_CHUNK_SIZE / 2;
    p.put_member_mask = 7;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
        p.ch.nodes[i] = (efs_node_id_t)(i + 1);
    CHECK(efs_session_create(l.f.kv, sender.client_uuid, 1) == EFS_OK &&
              efs_session_register(l.f.kv, sender.client_uuid, 1, lsh) == EFS_OK &&
              efs_session_establish(l.f.kv, lsh, sender.client_uuid, 1) == EFS_OK, "session on the lane's shard");
    int arc = efs_put_ticket_from_pub(&p, &tk);
    arc = arc == EFS_OK ? efs_put_ticket_admit(l.f.kv, &tk) : arc;
    printf("K121 stage ticket admit rc=%d\n", arc);
    CHECK(arc == EFS_OK, "admitted");
    memcpy(t.bytes, &born, 8);
    memset(t.bytes + 8, 0x5E, 8);
    memset(&parts, 0, sizeof(parts));
    parts.n = 2;
    parts.shard[efs_txn_hash(&t) % 2] = l.f.shard;
    parts.shard[1 - efs_txn_hash(&t) % 2] = lsh;
    memset(pay, 0, sizeof(pay));
    CHECK(efs_meta_pub_stage_encode(&p, &sender, pay) == EFS_OK, "encode");
    CHECK(efs_kv_key_chunk(lsh, l.f.ino, r.generation, lane, lane, key, &kl) == EFS_OK, "key");
    CHECK(efs_txn_apply_prepare(l.f.kv, EFS_TXN_PUBLISH, &t, &parts, key, kl, pay, sizeof(pay)) == EFS_OK, "staged");
    if (inode_pin) {
        uint8_t ik[EFS_KV_KEY_MAX], pin[EFS_PUB_PIN_LEN];
        uint32_t il = 0;
        uint64_t e = 0;

        efs_meta_pub_pin_encode(r.generation, r.content_epoch, p.new_size, pin);
        CHECK(efs_kv_key_inode(l.f.shard, l.f.ino, ik, &il) == EFS_OK &&
              efs_txn_apply_prepare(l.f.kv, EFS_TXN_PUBLISH, &t, &parts, ik, il, pin, sizeof(pin)) == EFS_OK, "pin");
        gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, 1);
        k121_stamp(&l);
        k121_stamped_pin(&l);
        CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_ERR_BUSY,
              "the shrink is refused while the set's inode pin stands");
        gfix_resolve(&l.f, EFS_TXN_ABORT);
        CHECK(efs_meta_apply_txn_resolve(l.f.kv, &t, lsh, EFS_TXN_COMMIT) == EFS_OK &&
              efs_meta_apply_txn_resolve(l.f.kv, &t, l.f.shard, EFS_TXN_COMMIT) == EFS_OK, "the set commits");
        CHECK(k121_inv(&l), "no lane fence above the row");
        efs_kv_mem_free(l.f.kv);
        return;
    }
    k121_stamped_entry(&l, 1); /* the pin goes in beside the stage */
    CHECK(efs_meta_apply_txn_resolve(l.f.kv, &t, lsh, EFS_TXN_COMMIT) == EFS_ERR_BUSY, "the set's commit waits for the pin");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    CHECK(efs_meta_apply_txn_resolve(l.f.kv, &t, lsh, EFS_TXN_COMMIT) == EFS_OK, "then commits at its old epoch");
    CHECK(efs_meta_apply_chunk_holds(l.f.kv, l.f.ino, r.generation, p.chunk_index, p.candidate_gen, 0, 0, NULL) == 1,
          "and its chunk is there");
    k121_stat(&l, &st);
    CHECK(st.size == 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, "and takes no size");
    CHECK(k121_inv(&l), "no lane fence above the row");
    efs_kv_mem_free(l.f.kv);
}

static void test_k121_design_standing_stage(void)
{
    k121_standing_stage(0);
    k121_standing_stage(1);
}

/* the invariant: after a RESOLVE no lane's fence is above its inode row's epoch (a retired lane excepted) */
static int k121_inv(struct k121_late *l)
{
    struct efs_meta_row r;
    int ok = 1;

    CHECK(efs_meta_apply_get_inode(l->f.kv, l->f.ino, &r) == EFS_OK, "row");
    for (int lane = 0; lane < EFS_META_LANES; lane++) {
        uint8_t key[EFS_KV_KEY_MAX], v[LANE_VAL];
        uint32_t kl = 0, vn = sizeof(v);
        struct lane_rec ln;

        CHECK(efs_kv_key_lane(efs_kv_lane_shard(l->f.ino, (uint8_t)lane), l->f.ino, r.generation, (uint8_t)lane, key,
                              &kl) == EFS_OK, "lane key");
        if (efs_kv_get(l->f.kv, key, kl, v, &vn) != EFS_OK)
            continue;
        CHECK(unpack_lane(v, vn, &ln) == EFS_OK, "lane row");
        if (ln.fenced_epoch != UINT64_MAX && ln.fenced_epoch > r.content_epoch)
            ok = 0;
    }
    return ok;
}

static int k121_pub(struct k121_late *l, uint32_t ci, uint64_t obj, uint64_t epoch, uint64_t expected,
                    uint32_t delta_len, uint32_t base_n, uint64_t base_seq)
{
    struct efs_meta_row r;
    struct efs_meta_pub p;

    CHECK(efs_meta_apply_get_inode(l->f.kv, l->f.ino, &r) == EFS_OK, "row");
    memset(&p, 0, sizeof(p));
    fill_ch(&p.ch);
    p.ino = l->f.ino;
    p.chunk_index = ci;
    p.new_size = (uint64_t)(ci + 1) * EFS_MIN_CHUNK_SIZE;
    p.candidate_gen = obj;
    p.expected_gen = expected;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = epoch;
    p.now = T0 + 7;
    p.delta_len = delta_len;
    p.delta_base_n = base_n;
    p.delta_base_seq = base_seq;
    p.lane_local = efs_kv_lane_shard(l->f.ino, (uint8_t)(ci % EFS_META_LANES)) != l->f.shard;
    p.inode_gen = r.generation;
    p.mtime_gen = r.mtime_gen;
    return efs_meta_apply_publish(l->f.kv, &p);
}

/* passed by receipt: what the precondition is to report; today a tuple that cannot match passes only by receipt */
static int k121_by_receipt(struct k121_late *l, const struct efs_opid_req *q)
{
    struct efs_meta_trunc_expect none = {0};

    return efs_meta_apply_truncate_precond(l->f.kv, l->f.ino, q, &none, 1, 1, 1, NULL) == EFS_OK;
}

/* B captures; A (same request) applies as an EXTEND; a write takes size past T; B sees SHRINK and passes on A's
 * receipt. `early`: the receipt was looked up before B's size read (missed), not reported by that precondition. */
static void k121_replay_order(const char *name, int early)
{
    struct k121_late l;
    struct efs_meta_stat st;
    struct efs_meta_trunc_expect ex;
    const uint64_t T = 400ull * EFS_MIN_CHUNK_SIZE;
    uint64_t rev = 0, e = 0;

    k121_order_setup(&l, name);
    k121_lane_row(&l);
    CHECK(efs_meta_apply_getattr_rev(l.f.kv, l.f.ino, coord_fn, &l.f.cc, &st, &rev, NULL) == EFS_OK, "look");
    ex = (struct efs_meta_trunc_expect){rev, l.old_epoch, st.size, 0};
    CHECK(st.size < T, "below T: the first copy extends");

    gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, T, 2); /* B's capture, its own txid */
    l.f.t.q.id.seq = 1;                                  /* the same request as A */
    struct efs_meta_pin_plan bplan = l.f.plan;
    struct efs_meta_pin_guard bg = l.f.g;
    struct efs_meta_truncate_lazy bt = l.f.t;
    struct efs_txid bid = l.f.txid;
    CHECK(!k121_by_receipt(&l, &bt.q), "no receipt yet");

    gfix_capture(&l.f, EFS_META_TRUNCATE_EXTEND, T, 1); /* A */
    gfix_pin(&l.f);
    CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_OK, "A extends");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    CHECK(k121_pub(&l, (uint32_t)l.f.own_lane + 7 * EFS_META_LANES, 0x71, l.old_epoch, 0, 0, 0, 0) == EFS_OK,
          "a write past T");

    CHECK(efs_meta_apply_getattr_rev(l.f.kv, l.f.ino, coord_fn, &l.f.cc, &st, &rev, NULL) == EFS_OK && st.size > T,
          "B sees a shrink");
    CHECK(efs_meta_apply_truncate_precond(l.f.kv, l.f.ino, &bt.q, &ex, rev, l.old_epoch, st.size, NULL) == EFS_OK &&
              k121_by_receipt(&l, &bt.q), "B passes, by receipt");
    if (early) { /* B goes on: pins and entry */
        l.f.plan = bplan, l.f.g = bg, l.f.t = bt, l.f.txid = bid;
        k121_stamp(&l);
        k121_stamped_pin(&l);
        CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_OK, "the entry replays OK");
        gfix_resolve(&l.f, EFS_TXN_COMMIT);
    }
    CHECK(k121_inv(&l) == !early, "a stamp without its epoch exactly when B was let through");
    efs_kv_mem_free(l.f.kv);
}

static void test_k121_design_replay_ruled(void)
{
    k121_replay_order("k121f1", 0);
}

static void test_k121_design_replay_probe_early(void)
{
    k121_replay_order("k121f2", 1);
}

/* two copies capture before the first applies, one lane active with no row: the second's exact PREPAREs are refused */
static void test_k121_design_two_copies_absent(void)
{
    struct k121_late l;
    uint32_t i;
    int standing = 0, after = 0, absent = -1;

    k121_order_setup(&l, "k121f3");
    int lane = l.f.other_lane + 1;
    for (; lane < EFS_META_LANES; lane++)
        if (efs_raft_shard_group(efs_kv_lane_shard(l.f.ino, (uint8_t)lane)) != efs_raft_shard_group(l.f.shard))
            break;
    CHECK(efs_meta_apply_activate_lanes_at(l.f.kv, l.f.ino, 1ull << lane, l.old_epoch) == EFS_OK, "activated, no row");
    gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, 2);
    struct efs_meta_pin_plan bplan = l.f.plan;
    for (i = 0; i < bplan.npins; i++)
        if (bplan.pins[i].expected_len == EFS_TXN_ABSENT)
            absent = (int)i;
    CHECK(absent >= 0, "an absent lane is pinned");
    k121_stamped_entry(&l, 1);
    struct efs_meta_mtime_image *im = &bplan.pins[absent < 0 ? 0 : absent];
    struct efs_txid b;
    memset(&b, 0x42, sizeof(b));
    struct efs_txn_parts parts = bplan.parts;
    standing = efs_txn_prepare_excl_value(l.f.kv, &b, &parts, im->key, im->klen, im->expected, im->expected_len,
                                          EFS_TXN_PUT, im->value, LANE_VAL);
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    after = efs_txn_prepare_excl_value(l.f.kv, &b, &parts, im->key, im->klen, im->expected, im->expected_len,
                                       EFS_TXN_PUT, im->value, LANE_VAL);
    printf("K121 second copy's absent-lane pin: standing rc=%d, after RESOLVE rc=%d\n", standing, after);
    CHECK(standing == EFS_ERR_BUSY && after == EFS_ERR_STALE, "BUSY while the pin stands, STALE after");
    CHECK(k121_inv(&l), "no stamp without its epoch");
    struct lane_rec retired;
    memset(&retired, 0, sizeof(retired));
    retired.fenced_epoch = UINT64_MAX;
    (void)lane_adopt(&retired, 5);
    CHECK(retired.fenced_epoch == UINT64_MAX, "a retired lane is never lowered");
    efs_kv_mem_free(l.f.kv);
}

/* the copy of a truncate whose receipt was acknowledged, or that has none: refused, never OK without effect */
static void test_k121_design_reclaimed_receipt(void)
{
    struct k121_late l;
    uint64_t e = 0;

    k121_order_setup(&l, "k121f4");
    k121_lane_row(&l);
    k121_stamped_shrink(&l, EFS_TXN_COMMIT);
    struct efs_meta_truncate_lazy first = l.f.t;
    gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, 32 * (uint64_t)EFS_MIN_CHUNK_SIZE, 2);
    l.f.t.q.ack = 1;
    k121_stamp(&l);
    k121_stamped_pin(&l);
    CHECK(efs_meta_apply_truncate_guarded(l.f.kv, &l.f.t, &l.f.g, &e) == EFS_OK, "the next request acknowledges it");
    gfix_resolve(&l.f, EFS_TXN_COMMIT);
    CHECK(k121_by_receipt(&l, &first.q), "the precondition still says by receipt");
    CHECK(efs_meta_apply_truncate_lazy(l.f.kv, &first, &e) == EFS_ERR_STALE, "acknowledged: STALE");
    first.q.id.seq = 99; /* nothing of a receipt at all: the old tuple */
    CHECK(efs_meta_apply_truncate_lazy(l.f.kv, &first, &e) == EFS_ERR_STALE, "no receipt: refused");
    CHECK(k121_inv(&l), "no stamp without its epoch");
    efs_kv_mem_free(l.f.kv);
}

/* write 1, truncate, write 2, write 1's late record: what the relabel rule has to read */
static void test_k121_design_newer_image(void)
{
    for (int span = 0; span < 2; span++) {
        struct k121_late l;
        struct efs_meta_chunk c;
        struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
        uint32_t nd = 0;
        uint64_t newest = 0;

        k121_order_setup(&l, span ? "k121f6" : "k121f5");
        uint32_t ci = (uint32_t)l.f.other_lane; /* below the cut */
        CHECK(efs_meta_apply_get_chunk(l.f.kv, l.f.ino, ci, &c) == EFS_OK, "standing image");
        uint64_t base = c.generation;
        k121_stamped_shrink(&l, EFS_TXN_COMMIT);
        CHECK(k121_pub(&l, ci, 0x72, l.old_epoch + 1, base, span ? 16 : 0, 0, 0) == EFS_OK, "write 2");
        CHECK(efs_meta_apply_get_chunk(l.f.kv, l.f.ino, ci, &c) == EFS_OK, "chunk");
        CHECK(efs_meta_apply_get_chunk_deltas(l.f.kv, l.f.ino, ci, ds, EFS_CHUNK_DELTA_MAX, &nd, &newest) == EFS_OK,
              "spans");
        if (span)
            CHECK(c.content_epoch == l.old_epoch && nd == 1 && ds[0].content_epoch == l.old_epoch + 1,
                  "the newer epoch is on the span only");
        else
            CHECK(c.content_epoch == l.old_epoch + 1, "the newer epoch is on the image");
        /* relabelled with the generation the member reads now, the writer's own span list, and no newer-epoch rule */
        int rc = k121_pub(&l, ci, 0x71, l.old_epoch + 1, c.generation, 0, 0, 0);
        printf("K121 relabel without the rule over write 2 (%s): rc=%d\n", span ? "span" : "image", rc);
        CHECK(rc == (span ? EFS_ERR_STALE : EFS_OK), "an image is replaced; the writer's list guards a span");
        efs_kv_mem_free(l.f.kv);
    }
}

/* the own group, as today: an old record claiming below the cut in the cut chunk applies, and stays masked past it */
static void test_k121_design_own_cut_chunk(void)
{
    struct k121_late l;
    struct efs_meta_chunk c;
    struct efs_fence_history h;
    struct efs_meta_row r;
    const uint64_t T = 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100;

    k121_order_setup(&l, "k121f7");
    CHECK(efs_meta_apply_get_chunk(l.f.kv, l.f.ino, 64, &c) == EFS_OK, "chunk 64");
    uint64_t base = c.generation;
    k121_stamped_shrink(&l, EFS_TXN_COMMIT);
    CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
    struct efs_meta_pub p;
    memset(&p, 0, sizeof(p));
    fill_ch(&p.ch);
    p.ino = l.f.ino;
    p.chunk_index = 64;
    p.new_size = T - 50;
    p.candidate_gen = 0x73;
    p.expected_gen = base;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = l.old_epoch;
    p.now = T0 + 7;
    p.inode_gen = r.generation;
    int rc = efs_meta_apply_publish(l.f.kv, &p);
    printf("K121 own-group old record in the cut chunk: rc=%d\n", rc);
    CHECK(efs_meta_apply_get_chunk(l.f.kv, l.f.ino, 64, &c) == EFS_OK, "chunk");
    CHECK(rc == EFS_OK && c.generation == 0x73 && c.content_epoch == l.old_epoch, "it applied, at its old epoch");
    CHECK(efs_meta_get_fence_history(l.f.kv, l.f.ino, r.generation, EFS_META_FENCE_INODE, &h) == EFS_OK, "history");
    CHECK(efs_fence_valid_end(&h, c.content_epoch) <= T, "nothing past the cut is readable");
    efs_kv_mem_free(l.f.kv);
}

/* K628: what the library hands the host's callback, and the read after it */
static struct k628_ask {
    struct k121_late *apply; /* non-null: the read index brings the inode entry here */
    unsigned calls, refusals;
} k628;
static int k628_above(struct efs_kv *kv, efs_ino_t ino, uint8_t lane, uint64_t lane_epoch, uint64_t row_epoch,
                      unsigned rises, int refuse)
{
    uint64_t e = 0;

    (void)lane;
    CHECK(kv && ino && lane_epoch > row_epoch && rises <= 1, "the callback's arguments");
    k628.calls++;
    k628.refusals += !!refuse;
    if (!refuse && k628.apply)
        CHECK(efs_meta_apply_truncate_guarded(k628.apply->f.kv, &k628.apply->f.t, &k628.apply->f.g, &e) == EFS_OK,
              "the inode entry applies");
    return EFS_OK;
}

/* a member whose lane group applied RESOLVE and whose inode group has not applied the entry: stat() must not
 * answer a size that is neither the old nor the new one */
static void test_k121_stat_lagging_row(void)
{
    struct k121_late l;
    struct efs_meta_stat before, st;
    uint64_t rev = 0;

    k121_order_setup(&l, "k121f8");
    CHECK(k121_pub(&l, (uint32_t)l.f.other_lane + 7 * EFS_META_LANES, 0x74, l.old_epoch, 0, 0, 0, 0) == EFS_OK,
          "the end of file is on an other-group lane");
    k121_stat(&l, &before);
    gfix_capture(&l.f, EFS_META_TRUNCATE_SHRINK, 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100, 1);
    k121_stamp(&l);
    k121_stamped_pin(&l);
    gfix_resolve(&l.f, EFS_TXN_COMMIT); /* and no entry: the row lags */
    int rc = efs_meta_apply_getattr_rev(l.f.kv, l.f.ino, coord_fn, &l.f.cc, &st, &rev, NULL);
    printf("K121 stat over a lagging row: rc=%d size=%llu before=%llu\n", rc, (unsigned long long)st.size,
           (unsigned long long)before.size);
    CHECK(rc == EFS_ERR_BUSY, "no size without a way to read the index again");
    memset(&k628, 0, sizeof(k628));
    efs_meta_stat_on_lane_above(k628_above);
    rc = efs_meta_apply_getattr_rev(l.f.kv, l.f.ino, coord_fn, &l.f.cc, &st, &rev, NULL);
    CHECK(rc == EFS_ERR_BUSY && k628.calls == 2 && k628.refusals == 1,
          "a row that stays behind: one read again, then busy");
    memset(&k628, 0, sizeof(k628));
    k628.apply = &l;
    rc = efs_meta_apply_getattr_rev(l.f.kv, l.f.ino, coord_fn, &l.f.cc, &st, &rev, NULL);
    CHECK(rc == EFS_OK && k628.calls == 1 && st.size == 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100,
          "the row caught up: the new size");
    efs_meta_stat_on_lane_above(NULL);
    efs_kv_mem_free(l.f.kv);
}

/* the state today's sweep leaves on a member whose inode replica lags: the lane swept to e+1 from the command's
 * history, the row still at e. A stat() there must not answer a size; an O_APPEND capture refuses. */
static void test_k121_sweep_lagging_row(void)
{
    struct k121_late l;
    struct efs_meta_stat before, st;
    struct efs_fence_history h;
    struct efs_meta_row r;
    static struct efs_meta_append_plan plan;
    struct efs_opid_req q;
    uint64_t rev = 0;

    k121_order_setup(&l, "k121g1");
    CHECK(k121_pub(&l, (uint32_t)l.f.other_lane + 7 * EFS_META_LANES, 0x75, l.old_epoch, 0, 0, 0, 0) == EFS_OK,
          "the end of file is on an other-group lane");
    k121_stat(&l, &before);
    CHECK(efs_meta_apply_get_inode(l.f.kv, l.f.ino, &r) == EFS_OK, "row");
    memset(&h, 0, sizeof(h));
    h.count = 1;
    h.entries[0].epoch = l.old_epoch + 1;
    h.entries[0].size = 64 * (uint64_t)EFS_MIN_CHUNK_SIZE + 100;
    CHECK(efs_meta_apply_trunc_sweep(l.f.kv, l.f.ino, r.generation, (uint8_t)l.f.other_lane, l.old_epoch + 1,
                                     EFS_MIN_CHUNK_SIZE, &h) == EFS_OK, "swept");
    int rc = efs_meta_apply_getattr_rev(l.f.kv, l.f.ino, coord_fn, &l.f.cc, &st, &rev, NULL);
    printf("K121 stat after a sweep, row lagging: rc=%d size=%llu before=%llu\n", rc, (unsigned long long)st.size,
           (unsigned long long)before.size);
    memset(&q, 0, sizeof(q));
    memcpy(q.id.client_uuid, l.f.uuid, sizeof(l.f.uuid));
    q.id.session_epoch = 1;
    q.id.seq = 9;
    int ac = efs_meta_capture_append(l.f.kv, l.f.ino, 10, &q, coord_fn, &l.f.cc, &plan);
    printf("K121 append capture over the lagging row: rc=%d\n", ac);
    CHECK(ac == EFS_ERR_BUSY, "O_APPEND gets no offset");
    CHECK(rc != EFS_OK || st.size == before.size, "after a sweep: old size or no answer");
    efs_kv_mem_free(l.f.kv);
}

/* K121 stage 4 (UNLINK): a file whose dentry, parent and inode row share one group, with lanes in both. */
static void gfix_make_u(struct gfix *f, const char *name, int with_other)
{
    uint32_t psh = efs_kv_inode_shard(EFS_ROOT_INO), dsh = efs_kv_dentry_shard(EFS_ROOT_INO, name, EFS_META_LAYOUT_LOCAL);
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;
    uint8_t ig;
    int tries;

    memset(f, 0, sizeof(*f));
    f->kv = efs_kv_mem_create();
    f->cc.kv = f->kv;
    CHECK(f->kv && efs_meta_apply_init(f->kv, T0) == EFS_OK, "init");
    for (tries = 0; tries < 64; tries++) {
        char pad[32];
        efs_ino_t spare;

        CHECK(efs_meta_apply_create_file(f->kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, name, &f->ino) == EFS_OK, "create");
        if (efs_raft_shard_group(efs_kv_inode_shard(f->ino)) == efs_raft_shard_group(dsh) &&
            efs_raft_shard_group(psh) == efs_raft_shard_group(dsh))
            break;
        CHECK(efs_meta_apply_unlink(f->kv, EFS_ROOT_INO, name, T0 + 1) == EFS_OK, "remove the misplaced file");
        snprintf(pad, sizeof(pad), "pad%d", tries);
        CHECK(efs_meta_apply_create_file(f->kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, pad, &spare) == EFS_OK, "pad");
    }
    CHECK(tries < 64, "an inode in the dentry's group exists");
    for (uint32_t ci = 0; ci < 4; ci++)
        pub(f->kv, f->ino, ci * 64, (ci * 64 + 1) * cs, 0xE0 + ci, 0, T0 + 1, "fill lane 0");
    f->shard = efs_kv_inode_shard(f->ino);
    f->uuid[15] = 7;
    CHECK(efs_session_establish(f->kv, f->shard, f->uuid, 1) == EFS_OK, "establish");
    ig = efs_raft_shard_group(f->shard);
    f->own_lane = f->other_lane = -1;
    for (int lane = 1; lane < EFS_META_LANES; lane++) {
        int same = efs_raft_shard_group(efs_kv_lane_shard(f->ino, (uint8_t)lane)) == ig;
        if (same && f->own_lane < 0)
            f->own_lane = lane;
        if (!same && f->other_lane < 0)
            f->other_lane = lane;
    }
    CHECK(f->own_lane > 0 && f->other_lane > 0, "the inode has lanes in both groups");
    gfix_lane_open(f, f->own_lane);
    if (with_other)
        gfix_lane_open(f, f->other_lane);
}

static void gfix_capture_u(struct gfix *f, uint64_t seq)
{
    CHECK(efs_meta_capture_lane_pins(f->kv, f->ino, coord_fn, &f->cc, &f->plan) == EFS_OK, "capture");
    memset(&f->g, 0, sizeof(f->g));
    f->g.cmp = f->plan.cmp;
    f->g.has_txn = f->plan.npins > 0;
    if (f->g.has_txn) {
        f->g.parts = f->plan.parts;
        memset(&f->txid, 0, sizeof(f->txid));
        for (int i = 1; i < 256; i++) {
            f->txid.bytes[0] = (uint8_t)i;
            f->txid.bytes[1] = (uint8_t)seq;
            if (efs_txn_coordinator(&f->txid, &f->plan.parts) == f->shard)
                break;
        }
        CHECK(efs_txn_coordinator(&f->txid, &f->plan.parts) == f->shard, "a txid with the inode shard as coordinator");
        f->g.txid = f->txid;
    }
}

static int gfix_alive(struct gfix *f, const char *name)
{
    struct efs_meta_dentry d;

    return efs_meta_apply_lookup(f->kv, EFS_ROOT_INO, name, &d) == EFS_OK;
}

static void test_k121_unlink_guard(void)
{
    struct gfix f;
    struct efs_opid_req q;
    uint64_t ex = 0;

    memset(&q, 0, sizeof(q));
    /* 1 no lane in the other group: one entry, compare only, no transaction */
    gfix_make_u(&f, "k121u1", 0);
    gfix_capture_u(&f, 1);
    CHECK(f.plan.npins == 0 && !f.g.has_txn, "no pin, no transaction");
    CHECK(efs_meta_apply_unlink_guarded(f.kv, EFS_ROOT_INO, "k121u1", T0 + 9, NULL, f.ino, &f.g) == EFS_OK &&
              !gfix_alive(&f, "k121u1"), "a match unlinks");
    efs_kv_mem_free(f.kv);

    /* 2 with a pin: the writer is refused until RESOLVE; the COMMIT decision row comes with the unlink; a replay is OK */
    gfix_make_u(&f, "k121u2", 1);
    gfix_capture_u(&f, 1);
    CHECK(f.plan.npins == 1 && f.g.has_txn, "one pin");
    gfix_pin(&f);
    CHECK(gfix_lane_publish(&f, f.other_lane) == EFS_ERR_BUSY, "PIN: a pinned lane refuses a publication");
    memcpy(q.id.client_uuid, f.uuid, sizeof(f.uuid));
    q.id.session_epoch = 1;
    q.id.seq = 1;
    CHECK(efs_meta_apply_unlink_guarded(f.kv, EFS_ROOT_INO, "k121u2", T0 + 9, &q, f.ino, &f.g) == EFS_OK &&
              !gfix_alive(&f, "k121u2"), "a match unlinks");
    CHECK(gfix_decision(&f) == EFS_TXN_COMMIT, "the COMMIT decision row came with the unlink");
    CHECK(efs_meta_apply_unlink_guarded(f.kv, EFS_ROOT_INO, "k121u2", T0 + 9, &q, f.ino, &f.g) == EFS_OK &&
              gfix_decision(&f) == EFS_TXN_COMMIT, "the same entry again: the receipt answers, the decision stays COMMIT");
    gfix_resolve(&f, EFS_TXN_COMMIT);
    /* the same identity retried under a NEW transaction: the receipt answers OK with no effect, and
     * the decision is COMMIT because the handler resolves every OK answer COMMIT */
    for (int i = 1; i < 256; i++) {
        f.txid.bytes[0] = (uint8_t)i;
        f.txid.bytes[1] = 9;
        if (efs_txn_coordinator(&f.txid, &f.plan.parts) == f.shard)
            break;
    }
    f.g.txid = f.txid;
    gfix_pin(&f);
    CHECK(efs_meta_apply_unlink_guarded(f.kv, EFS_ROOT_INO, "k121u2", T0 + 9, &q, f.ino, &f.g) == EFS_OK &&
              gfix_decision(&f) == EFS_TXN_COMMIT, "a receipt replay under a new transaction is decided COMMIT");
    gfix_resolve(&f, EFS_TXN_COMMIT);
    efs_kv_mem_free(f.kv);

    /* 3 each single mismatch: no effect, ABORT decision, the file intact, a late copy changes nothing */
    for (int what = 0; what < 8; what++) {
        static const char *const why[] = {"inode row bytes", "own-group lane seq", "the name points elsewhere",
                                          "transaction already ABORT", "no pin: lane seq",
                                          "the name is another file's, the guard still matches the victim",
                                          "a hard link landed after the capture, with a pin (was INVAL, which the handler passed to the caller)",
                                          "a hard link landed after the capture, no pin"};
        static const char *const nm[] = {"k121v0", "k121v1", "k121v2", "k121v3", "k121v4", "k121v5", "k121v6", "k121v7"};
        struct k121_seen a;
        int rc;

        gfix_make_u(&f, nm[what], what != 4 && what != 7);
        gfix_capture_u(&f, 1);
        if (f.g.has_txn)
            gfix_pin(&f);
        if (what == 0)
            CHECK(lazy_trunc(f.kv, f.ino, EFS_META_TRUNCATE_EXTEND, 300 * EFS_MIN_CHUNK_SIZE, 1, 0, &ex) == EFS_OK, "row moves");
        else if (what == 1 || what == 4)
            CHECK(gfix_lane_publish(&f, f.own_lane) == EFS_OK, "an own-group lane publishes");
        else if (what == 2) {
            efs_ino_t other;
            CHECK(efs_meta_apply_unlink(f.kv, EFS_ROOT_INO, nm[what], T0 + 8) == EFS_OK &&
                      efs_meta_apply_create_file(f.kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, nm[what], &other) == EFS_OK,
                  "the name is re-created: another inode");
        } else if (what == 6 || what == 7) {
            CHECK(efs_meta_apply_link(f.kv, EFS_ROOT_INO, nm[what], EFS_ROOT_INO, "k121lnk", T0 + 8) == EFS_OK, "a link lands: nlink 2");
        } else if (what == 5) {
            efs_ino_t other;

            /* the entry is asked to unlink another file's name with this victim's guard (everything the guard
             * compares still matches): only the dentry check tells it that the name is not the victim */
            CHECK(efs_meta_apply_create_file(f.kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k121v5o", &other) == EFS_OK, "another file");
        } else
            CHECK(efs_txn_decide_parts(f.kv, f.shard, &f.txid, &f.plan.parts, EFS_TXN_ABORT) == EFS_OK, "recovery decided ABORT");
        if (what != 2)
            k121_look(f.kv, &f.cc, f.ino, &a);
        rc = efs_meta_apply_unlink_guarded(f.kv, EFS_ROOT_INO, what == 5 ? "k121v5o" : nm[what], T0 + 9, NULL, f.ino, &f.g);
        CHECK(rc == EFS_ERR_STALE, why[what]);
        CHECK(gfix_alive(&f, what == 5 ? "k121v5o" : nm[what]), "the name is still there");
        if (what != 2)
            gfix_unchanged(&f, &a, "no effect on the file");
        if (what == 5)
            CHECK(gfix_alive(&f, nm[what]), "the victim is untouched");
        if (f.g.has_txn) {
            CHECK(gfix_decision(&f) == EFS_TXN_ABORT, "the entry decided ABORT");
            gfix_resolve(&f, EFS_TXN_ABORT);
            CHECK(efs_meta_apply_unlink_guarded(f.kv, EFS_ROOT_INO, nm[what], T0 + 9, NULL, f.ino, &f.g) == EFS_ERR_STALE &&
                      gfix_alive(&f, nm[what]), "a late copy of the entry changes nothing either");
        }
        efs_kv_mem_free(f.kv);
    }

    /* 4 the guarded DECIDE (transaction path): compare, then the verdict; reads only the inode's group */
    for (int what = 0; what < 4; what++) {
        static const char *const nm[] = {"k121d0", "k121d1", "k121d2", "k121d3"};
        int rc;

        gfix_make_u(&f, nm[what], 1);
        gfix_capture_u(&f, 1);
        gfix_pin(&f);
        if (what == 1)
            CHECK(gfix_lane_publish(&f, f.own_lane) == EFS_OK, "an own-group lane publishes");
        else if (what == 2)
            CHECK(lazy_trunc(f.kv, f.ino, EFS_META_TRUNCATE_EXTEND, 300 * EFS_MIN_CHUNK_SIZE, 1, 0, &ex) == EFS_OK, "row moves");
        else if (what == 3)
            CHECK(efs_txn_decide_parts(f.kv, f.shard, &f.txid, &f.plan.parts, EFS_TXN_ABORT) == EFS_OK, "recovery ABORT first");
        rc = efs_meta_apply_decide_guarded(f.kv, f.ino, &f.g);
        if (what == 0) {
            CHECK(rc == EFS_OK && gfix_decision(&f) == EFS_TXN_COMMIT, "a match decides COMMIT");
            CHECK(efs_meta_apply_decide_guarded(f.kv, f.ino, &f.g) == EFS_OK, "the same decision again is OK");
        } else if (what == 3) {
            CHECK(rc == EFS_ERR_PROTO && gfix_decision(&f) == EFS_TXN_ABORT, "an earlier ABORT stands (PROTO)");
        } else {
            CHECK(rc == EFS_ERR_STALE && gfix_decision(&f) == EFS_TXN_ABORT, "a moved victim decides ABORT");
            CHECK(efs_meta_apply_decide_guarded(f.kv, f.ino, &f.g) == EFS_ERR_PROTO, "a late copy cannot commit it");
        }
        gfix_resolve(&f, what == 0 ? EFS_TXN_COMMIT : EFS_TXN_ABORT);
        efs_kv_mem_free(f.kv);
    }

    /* 5 groups that differ: the entry cannot read both, so it is refused before the read that would
     * cross (INVAL when the parent's group differs from the inode's: the handler never builds that entry; STALE when the
     * directory's layout moved after the capture: a split began or finished, the handler captures again), even though the capture would match; the transaction path (guarded DECIDE) is the one for these.
     * what 0: hashed directory, the name's dentry and the inode placed with it in another group than the parent's
     * row; what 1: a file made in a local directory whose dentry migrated to a hashed shard of the other group */
    for (int what = 0; what < 3; what++) {
        struct efs_kv *kv = efs_kv_mem_create();
        struct coord_ctx cc;
        struct efs_meta_pin_plan plan;
        struct efs_meta_pin_guard g;
        struct efs_meta_dentry d;
        efs_ino_t ino = 0, foo = 0;
        char nm[32] = "";
        int i;

        memset(&cc, 0, sizeof(cc));
        cc.kv = kv;
        CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "init");
        for (i = 0; i < 4096; i++) {
            snprintf(nm, sizeof(nm), "n%d", i);
            if (efs_raft_shard_group(efs_kv_dentry_shard(EFS_ROOT_INO, nm, EFS_META_LAYOUT_HASHED)) !=
                efs_raft_shard_group(efs_kv_inode_shard(EFS_ROOT_INO)))
                break;
        }
        CHECK(i < 4096, "a name whose hashed dentry is in the other group than the parent exists");
        if (what >= 1)
            CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, nm, &ino) == EFS_OK, "create");
        else
            CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "foo", &foo) == EFS_OK, "foo");
        CHECK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO) == EFS_OK, "split");
        if (what != 2) { /* what 2: the split began and the capture is older: the directory is SPLITTING at the apply */
            while (efs_meta_dir_migrate_one(kv, EFS_ROOT_INO) == EFS_OK)
                ;
            CHECK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO) == EFS_OK, "HASHED");
        }
        if (what == 0)
            CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, nm, &ino) == EFS_OK, "create");
        CHECK(efs_meta_capture_lane_pins(kv, ino, coord_fn, &cc, &plan) == EFS_OK, "capture");
        memset(&g, 0, sizeof(g));
        g.cmp = plan.cmp;
        CHECK(efs_meta_apply_unlink_guarded(kv, EFS_ROOT_INO, nm, T0 + 9, NULL, ino, &g) == (what ? EFS_ERR_STALE : EFS_ERR_INVAL),
              what == 2 ? "STALE: the directory is SPLITTING, its hashed dentry shard is in another group" :
              what == 1 ? "STALE: the dentry is in another group than the inode" :
                          "INVAL: the parent is in another group than the inode");
        CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, nm, &d) == EFS_OK, "the name is still there");
        efs_kv_mem_free(kv);
    }
}

/* D25 step 4: the truncate sweep, SWEEP_DONE and RETIRE. */
static int sweep_lane(struct efs_kv *kv, efs_ino_t ino, uint8_t lane)
{
    struct efs_meta_row r;
    struct efs_fence_history h;
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row for sweep");
    CHECK(efs_meta_get_fence_history(kv, ino, r.generation, EFS_META_FENCE_INODE, &h) ==
              EFS_OK && h.count, "history for sweep");
    return efs_meta_apply_trunc_sweep(kv, ino, r.generation, lane,
                                      h.entries[h.count - 1].epoch, EFS_MIN_CHUNK_SIZE, &h);
}

static void test_trunc_sweep(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_row r;
    struct efs_fence_history h;
    struct efs_meta_chunk_view view;
    struct efs_meta_chunk got;
    struct gc_probe gc;
    efs_ino_t ino = 0, big = 0;
    uint64_t e = 0, swept = 0;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "sweep", &ino) == EFS_OK, "create");
    /* Lane 0: chunks 0, 64, 128, 192; lane 1: chunk 1. */
    for (uint32_t k = 0; k < 4; k++)
        pub(kv, ino, k * 64, (k * 64 + 1) * cs, 0xA0 + k, 0, T0 + 1, "fill lane 0");
    pub(kv, ino, 1, 2 * cs, 0xB1, 0, T0 + 1, "fill lane 1");
    CHECK(gc_probe(kv, &gc) == 0 && gc.n == 0, "no GC before");
    /* Shrink inside chunk 64 (lane 0). */
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1, 0, &e) == EFS_OK &&
              e == 1, "shrink");
    /* A write at the new epoch past the boundary, before the sweep: kept. */
    pub(kv, ino, 192, 192 * cs + 50, 0xC1, 0xA3, T0 + 2, "new-epoch rewrite of chunk 192");
    CHECK(sweep_lane(kv, ino, 0) == EFS_OK, "sweep lane 0");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 128, &got) == EFS_ERR_NOT_FOUND,
          "dead row deleted");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 0, &got) == EFS_OK && got.base_clip == 0,
          "row below the boundary untouched");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 64, &got) == EFS_OK && got.base_clip == 100,
          "boundary base clipped in metadata");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 192, &got) == EFS_OK && got.generation == 0xC1,
          "new-epoch row never swept");
    /* The rewrite reused the fill's fragment set (an alias), so the swept
     * dead row is the only GC record. */
    CHECK(gc_probe(kv, &gc) == 0 && gc.n == 1 && gc_probe_find(&gc, 0xA2, 0, 128),
          "GC record for the swept dead row");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK &&
              efs_meta_get_lane_swept(kv, ino, r.generation, 0, &swept) == EFS_OK && swept == 1,
          "lane 0 swept for epoch 1");
    CHECK(sweep_lane(kv, ino, 0) == EFS_OK &&
              efs_meta_apply_get_chunk(kv, ino, 64, &got) == EFS_OK && got.base_clip == 100,
          "a repeated sweep changes nothing");
    {
        struct efs_fence_history old = {0};
        old.count = 1; old.entries[0].epoch = 0;
        CHECK(efs_meta_apply_trunc_sweep(kv, ino, r.generation, 0, 0, cs, &old) ==
                  EFS_ERR_INVAL, "target 0 refused");
    }
    /* Retirement waits for every active lane. */
    CHECK(efs_meta_apply_sweep_done(kv, ino, r.generation, 1u, 1) == EFS_OK, "done lane 0");
    CHECK(efs_meta_apply_retire(kv, ino, r.generation, 1) == EFS_ERR_INVAL,
          "retire refused while lane 1 is not done");
    CHECK(sweep_lane(kv, ino, 1) == EFS_OK &&
              efs_meta_apply_get_chunk(kv, ino, 1, &got) == EFS_OK && got.base_clip == 0,
          "lane 1 row lies below the boundary");
    CHECK(efs_meta_apply_sweep_done(kv, ino, r.generation, 2u, 1) == EFS_OK, "done lane 1");
    CHECK(efs_meta_apply_sweep_done(kv, ino, r.generation, 2u, 7) == EFS_OK,
          "evidence for an unknown target is OK with no change");
    CHECK(efs_meta_apply_retire(kv, ino, r.generation, 1) == EFS_OK, "retire");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r, &h) == EFS_OK &&
              h.count == 0 && h.revision == 2, "history empty, revision kept and advanced");
    CHECK(efs_meta_get_chunk_view_auth(kv, ino, r.generation, 64, cs, r.content_epoch, &h,
              &view) == EFS_OK && view.bytes.parts[0].len == 100,
          "after retirement the clip alone masks the tail");
    {
        uint8_t k[11] = {0}, v[8];
        uint32_t vn = sizeof(v), sh = efs_kv_anchor_shard(efs_kv_inode_shard(ino));
        k[0] = (uint8_t)(sh >> 8); k[1] = (uint8_t)sh; k[2] = EFS_KV_KIND_TRUNC_PENDING;
        for (int i = 0; i < 8; i++) k[3 + i] = (uint8_t)(ino >> (56 - 8 * i));
        CHECK(efs_kv_get(kv, k, sizeof(k), v, &vn) == EFS_ERR_NOT_FOUND,
              "TRUNC_PENDING gone with the last entry");
    }
    /* Activation after a fence is done for it at once. */
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK, 10, 2, 1, &e) == EFS_OK && e == 2,
          "second shrink");
    CHECK(efs_meta_apply_activate_lanes_at(kv, ino, 1ull << 5, 2) == EFS_OK, "activate lane 5");
    CHECK(efs_meta_get_inode_authority_tx(kv, ino, coord_fn, &cc, &r, &h) == EFS_OK &&
              h.count == 1 && (h.entries[0].done & (1ull << 5)), "new lane done for the fence");

    /* Cursor bound: 300 rows on one lane take two sweeps. */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "big", &big) == EFS_OK, "create big");
    for (uint32_t k = 0; k < 300; k++)
        pub(kv, big, k * 64, (k * 64 + 1) * cs, 0x10000 + k, 0, T0 + 1, "fill big");
    CHECK(lazy_trunc(kv, big, EFS_META_TRUNCATE_SHRINK, 0, 50, 0, &e) == EFS_OK, "big to 0");
    CHECK(sweep_lane(kv, big, 0) == EFS_OK && efs_meta_apply_get_inode(kv, big, &r) == EFS_OK &&
              efs_meta_get_lane_swept(kv, big, r.generation, 0, &swept) == EFS_OK && swept == 0,
          "first sweep stops at its bound");
    {
        /* 64 changed rows per entry: 300 dead rows take five entries. */
        int sweeps = 1;
        while (swept == 0 && sweeps < 10) {
            CHECK(sweep_lane(kv, big, 0) == EFS_OK, "next sweep");
            CHECK(efs_meta_get_lane_swept(kv, big, r.generation, 0, &swept) == EFS_OK, "swept");
            sweeps++;
        }
        CHECK(swept == 1 && sweeps == 5, "bounded sweeps reach the end");
    }
    CHECK(efs_meta_apply_get_chunk(kv, big, 299 * 64, &got) == EFS_ERR_NOT_FOUND,
          "every dead row deleted");
    /* Unlinked file: RETIRE removes its pending key. */
    CHECK(efs_meta_apply_retire(kv, big + 1000, 1, 1) == EFS_OK, "retire of an unknown inode");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* ---- Task DL: one case per area of src/meta/meta_apply/ that had none here,
 * through the public headers (efs/meta_apply.h, efs/pack_mapping.h). ---- */

/* publish.c: a durable receipt across a BASE_CAS STALE and the retires. A
 * STALE writes its verdict and no mark; retiring a receipt touches no mark,
 * so the degraded count still matches the marks (gc.c). */
static struct efs_meta_pub dl_durable_pub(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                                          uint64_t expect, uint8_t missing)
{
    struct efs_meta_pub p;
    struct efs_meta_row r;

    memset(&p, 0, sizeof(p));
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "receipt row");
    p.ino = ino;
    p.inode_gen = r.generation;
    p.new_size = 4096;
    p.expected_gen = expect;
    p.candidate_gen = gen;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = r.content_epoch;
    p.now = T0 + gen;
    fill_ch(&p.ch);
    p.missing_mask = missing;
    p.durable_result = 1;
    p.publication_id.client_uuid[0] = 7;
    p.publication_id.session_epoch = 1;
    p.publication_id.seq = gen;
    p.receipt_locator = (struct efs_publication_locator){0, 100 + gen, 1};
    return p;
}

static void test_publication_receipt_stale_retire(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    uint8_t uuid[EFS_OPID_UUID_LEN] = {7};
    efs_ino_t ino = 0;
    uint32_t anch, shard;
    int v = -1;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "dl-receipt",
                                     &ino) == EFS_OK && ino, "create");
    shard = efs_kv_lane_shard(ino, 0);
    CHECK(efs_session_create(kv, uuid, 1) == EFS_OK && efs_session_register(kv, uuid, 1, shard) ==
              EFS_OK && efs_session_establish(kv, shard, uuid, 1) == EFS_OK, "session");
    anch = efs_kv_anchor_shard(shard);
    efs_meta_degraded_count_invalidate(anch);
    efs_meta_degraded_count_derived(anch, 0);
    struct efs_meta_pub first = dl_durable_pub(kv, ino, 0xB1, 0, 1);
    struct efs_meta_pub stale = dl_durable_pub(kv, ino, 0xB2, 0xEE, 0);
    CHECK(efs_meta_apply_publish(kv, &first) == EFS_OK, "degraded publish");
    CHECK(dg_scan(kv, anch).n == 1 && efs_meta_degraded_count_peek(anch) == 1, "one mark");
    CHECK(efs_meta_apply_publish(kv, &stale) == EFS_ERR_STALE &&
              efs_meta_apply_publish_stale_why() == EFS_PUB_STALE_BASE_CAS, "image-base STALE");
    CHECK(efs_meta_publication_result(kv, &stale, &v) == EFS_OK && v == EFS_ERR_STALE,
          "the STALE verdict is durable");
    CHECK(dg_scan(kv, anch).n == 1 && efs_meta_degraded_count_peek(anch) == 1,
          "a STALE writes no mark and moves no count");
    CHECK(efs_meta_apply_publication_retire(kv, &stale) == EFS_ERR_BUSY,
          "the older receipt retires first");
    CHECK(efs_meta_apply_publication_retire(kv, &first) == EFS_OK &&
              efs_meta_apply_publication_retire(kv, &stale) == EFS_OK, "retire both");
    CHECK(efs_meta_publication_result(kv, &stale, &v) == EFS_OK &&
              v == EFS_META_PUBLICATION_RETIRED, "retired");
    CHECK(dg_scan(kv, anch).n == 1 && efs_meta_degraded_count_peek(anch) == 1,
          "a retire leaves the mark and its count");
    struct efs_meta_pub refused = dl_durable_pub(kv, ino, 0xB3, first.candidate_gen, 0);
    refused.delegation_grant = 41;
    CHECK(efs_meta_apply_publication_admit(kv, &refused) == EFS_OK, "admit immutable identity");
    CHECK(efs_meta_apply_publish(kv, &refused) == EFS_ERR_DELEGATION, "old grant refused");
    CHECK(efs_meta_publication_result(kv, &refused, &v) == EFS_OK && v == EFS_ERR_DELEGATION,
          "terminal grant refusal survives reply loss");
    CHECK(efs_meta_apply_publish(kv, &refused) == EFS_ERR_DELEGATION, "refusal replay");
    CHECK(efs_meta_apply_publication_retire(kv, &refused) == EFS_OK, "retire grant refusal");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* pub_stage.c: the stage record codec and the empty-store queries. */
static void test_pub_stage_record(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_pub p, back;
    struct efs_opid session, got;
    struct efs_txid t;
    struct efs_txn_parts parts;
    uint8_t rec[EFS_PUB_STAGE_LEN];
    efs_ino_t ino = 0;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "dl-stage",
                                     &ino) == EFS_OK && ino, "create");
    memset(&p, 0, sizeof(p));
    memset(&session, 0, sizeof(session));
    session.client_uuid[0] = 9;
    session.session_epoch = 3;
    p.ino = ino;
    p.inode_gen = 5;
    p.chunk_index = 2;
    p.new_size = 3 * 4096;
    p.candidate_gen = 0xC1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.missing_mask = 2;
    p.ticketed = 1;
    p.fresh_object = 1;
    p.put_id = session;
    p.put_id.seq = 11;
    fill_ch(&p.ch);
    CHECK(efs_meta_pub_stage_encode(&p, &session, rec) == EFS_OK, "encode");
    CHECK(efs_meta_pub_stage_decode(rec, sizeof(rec), &back, &got) == EFS_OK &&
              back.ino == ino && back.inode_gen == 5 && back.chunk_index == 2 &&
              back.candidate_gen == 0xC1 && back.missing_mask == 2 && back.ticketed &&
              back.fresh_object && back.put_id.seq == 11 &&
              !memcmp(back.ch.checksums, p.ch.checksums, sizeof(p.ch.checksums)) &&
              got.session_epoch == 3 && got.client_uuid[0] == 9, "round trip");
    CHECK(efs_meta_pub_stage_decode(rec, sizeof(rec) - 1, &back, &got) == EFS_ERR_PROTO,
          "short record");
    rec[0]++;
    CHECK(efs_meta_pub_stage_decode(rec, sizeof(rec), &back, &got) == EFS_ERR_PROTO,
          "unknown version");
    p.durable_result = 1;
    CHECK(efs_meta_pub_stage_encode(&p, &session, rec) == EFS_ERR_INVAL, "receipts are not staged");
    p.durable_result = 0;
    p.ticketed = 0;
    CHECK(efs_meta_pub_stage_encode(&p, &session, rec) == EFS_ERR_INVAL, "a ticket is mandatory");
    p.ticketed = 1;
    session.session_epoch = 4;
    CHECK(efs_meta_pub_stage_encode(&p, &session, rec) == EFS_ERR_INVAL,
          "the ticket stream is the stage session's");
    CHECK(efs_meta_pub_stage_peek(kv, ino, 5, 2, &t, &parts) == EFS_ERR_NOT_FOUND, "no stage");
    CHECK(efs_meta_pub_pinned(kv, ino, 5) == EFS_OK, "no pin");
    CHECK(efs_meta_pub_pinned(kv, 0, 5) == EFS_ERR_INVAL, "inode 0");
    efs_kv_mem_free(kv);
}

/* mtime.c: capture freezes the inode and every active lane; execute
 * validates the plan, prepares each image, aborts on the first refusal and
 * commits otherwise. */
struct dl_mtime_ops { uint32_t prepared, fail_at; int decided, resolved; };

static int dl_mtime_prepare(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p,
                            const struct efs_meta_mtime_image *image)
{
    struct dl_mtime_ops *o = ctx;

    (void)t; (void)p; (void)image;
    return ++o->prepared == o->fail_at ? EFS_ERR_BUSY : EFS_OK;
}

static int dl_mtime_decide(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p,
                           int decision)
{
    (void)t; (void)p;
    ((struct dl_mtime_ops *)ctx)->decided = decision;
    return EFS_OK;
}

static int dl_mtime_resolve(void *ctx, const struct efs_txid *t, const struct efs_txn_parts *p,
                            int decision)
{
    (void)t; (void)p;
    ((struct dl_mtime_ops *)ctx)->resolved = decision;
    return EFS_OK;
}

static void test_mtime_capture_execute(void)
{
    static const struct efs_meta_mtime_ops ops = {dl_mtime_prepare, dl_mtime_decide,
                                                  dl_mtime_resolve};
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc;
    struct efs_meta_mtime_plan plan, bad;
    struct efs_txid t;
    struct dl_mtime_ops o;
    efs_ino_t ino = 0;

    CHECK(kv != NULL, "kv");
    memset(&cc, 0, sizeof(cc));
    cc.kv = kv;
    memset(&t, 0, sizeof(t));
    t.bytes[0] = 1;
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "dl-mtime",
                                     &ino) == EFS_OK && ino, "create");
    CHECK(efs_meta_apply_activate_lanes(kv, ino, (1ull << 3) | (1ull << 9)) == EFS_OK, "lanes");
    CHECK(efs_meta_capture_mtime(kv, ino, T0 + 5, EFS_META_SET_ATIME, 1, 1, coord_fn, &cc,
                                 &plan) == EFS_ERR_INVAL, "mtime is mandatory");
    /* K114/U4: a directory takes the same exact-image capture (UTIMENS receipt); a local root has no lanes. */
    CHECK(efs_meta_capture_mtime(kv, EFS_ROOT_INO, T0 + 5, EFS_META_SET_MTIME, 1, 0, coord_fn,
                                 &cc, &plan) == EFS_OK && plan.count == 1, "directory: inode image only");
    CHECK(efs_meta_capture_mtime(kv, EFS_ROOT_INO, T0 + 5, EFS_META_SET_ATIME, 1, 0, coord_fn,
                                 &cc, &plan) == EFS_ERR_INVAL, "a directory also needs the mtime bit");
    CHECK(efs_meta_capture_mtime(kv, ino, T0 + 5, EFS_META_SET_MTIME, T0 + 4, 0, coord_fn, &cc,
                                 &plan) == EFS_OK && plan.count == 3, "inode plus two lanes");
    bad = plan;
    bad.images[0].value[0] ^= 1;
    memset(&o, 0, sizeof(o));
    CHECK(efs_meta_execute_mtime(&bad, &t, &ops, &o) == EFS_ERR_INVAL && !o.prepared,
          "a changed plan prepares nothing");
    memset(&o, 0, sizeof(o));
    o.fail_at = 2;
    CHECK(efs_meta_execute_mtime(&plan, &t, &ops, &o) == EFS_ERR_BUSY && o.prepared == 2 &&
              o.decided == EFS_TXN_ABORT && o.resolved == EFS_TXN_ABORT, "refusal aborts");
    memset(&o, 0, sizeof(o));
    CHECK(efs_meta_execute_mtime(&plan, &t, &ops, &o) == EFS_OK && o.prepared == 3 &&
              o.decided == EFS_TXN_COMMIT && o.resolved == EFS_TXN_COMMIT, "commit");
    efs_kv_mem_free(kv);
}

/* pack.c: the backfill cursor and its refusals; a refused INDEX writes
 * nothing, and cancelling an unknown object is NOT_FOUND. */
static void test_pack_index_cursor(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_pack_index_item root = {1, EFS_ROOT_INO, 1};
    uint32_t next = 9;
    int done = 9;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_pack_backfill_cursor(kv, EFS_RAFT_GROUP_SHARD, &next, &done) == EFS_OK &&
              !next && !done, "no cursor yet");
    CHECK(efs_meta_apply_pack_index(kv, EFS_RAFT_GROUP_SHARD, 64, 0, NULL, 0) == EFS_OK &&
              efs_meta_pack_backfill_cursor(kv, EFS_RAFT_GROUP_SHARD, &next, &done) == EFS_OK &&
              next == 64 && !done, "cursor advances");
    CHECK(efs_meta_apply_pack_index(kv, EFS_RAFT_GROUP_SHARD, 128, 0, &root, 1) == EFS_ERR_INVAL &&
              efs_meta_pack_backfill_cursor(kv, EFS_RAFT_GROUP_SHARD, &next, &done) == EFS_OK &&
              next == 64 && !done, "the root is never a candidate; nothing written");
    CHECK(efs_meta_apply_pack_index(kv, 7, 1, 0, NULL, 0) == EFS_ERR_INVAL, "not a data group");
    CHECK(efs_meta_apply_pack_index(kv, EFS_RAFT_GROUP_SHARD, 0, 1, NULL, 0) == EFS_OK &&
              efs_meta_pack_backfill_cursor(kv, EFS_RAFT_GROUP_SHARD, &next, &done) == EFS_OK &&
              done, "backfill done");
    CHECK(efs_meta_apply_pack_cancel(kv, EFS_RAFT_GROUP_SHARD, 77, 1) == EFS_ERR_NOT_FOUND,
          "unknown pack object");
    CHECK(efs_meta_apply_check(kv) == EFS_OK, "check");
    efs_kv_mem_free(kv);
}

/* Case filter: with no argument every case runs; otherwise a case runs when
 * some argument is a substring of its name.  --list prints the case names and
 * exits 0; an argument that matches no case exits 2, so a misspelling is not
 * a silent pass. */
static int g_argc, g_list;
static char **g_argv;
static char *g_used;

/* K372 (half 2): the name cannot appear after the caller's EIO. The seal row is the only layer that refuses a late
 * CREATE: efs_session_accept (create.c:173) only reads, so an established session passes it, and the CREATE then
 * misses or hits the replay probe (create.c:179). The mutant never applies the seal (the effect of skipping its
 * opid_item at create.c:33-34: the refusal call is simply not made). If the name stays absent without the seal,
 * another layer holds, and the case reports NOTRUN instead of a pass. */
static void test_k372_seal_before_late_create(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"init k372");
    session_everywhere(kv,172);
    uint32_t sh=efs_kv_inode_shard(EFS_ROOT_INO);
    struct efs_opid_req q={.id={.client_uuid={[15]=172},.session_epoch=1,.seq=1}};
    efs_ino_t want=(efs_ino_t)sh+(1u<<EFS_KV_SHARD_BITS), ino=0;
    struct efs_meta_dentry d;
    CHECK(efs_meta_apply_create_refusal(kv,sh,&q,EFS_ERR_STALE)==EFS_ERR_STALE,"K372: seal");
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"k372-sealed",want,
          EFS_META_LAYOUT_LOCAL,&q,q.id.client_uuid,1,&ino)==EFS_ERR_STALE && !ino,
          "K372: a late CREATE is refused with the sealed verdict");
    CHECK(efs_meta_apply_lookup(kv,EFS_ROOT_INO,"k372-sealed",&d)==EFS_ERR_NOT_FOUND,
          "K372: the name is absent after the caller's EIO");
    printf("K372 seal (sealed opid): late CREATE refused with the sealed verdict, name absent\n");
    /* boundary: a different opid for the same name is an ordinary create; only the sealed opid is refused */
    q.id.seq=2;
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"k372-sealed",want,
          EFS_META_LAYOUT_LOCAL,&q,q.id.client_uuid,1,&ino)==EFS_OK && ino,
          "K372 boundary: a different opid for the sealed name is an ordinary create");
    CHECK(efs_meta_apply_lookup(kv,EFS_ROOT_INO,"k372-sealed",&d)==EFS_OK,
          "K372 boundary: the ordinary create's name is present");
    printf("K372 boundary (different opid, same name, after the seal): ordinary create applied, name present\n");
    /* mutant: no seal reaches the log; the same late CREATE on a fresh store */
    struct efs_kv *mk=efs_kv_mem_create();
    CHECK(efs_meta_apply_init(mk,T0)==EFS_OK,"init k372 mutant");
    session_everywhere(mk,173);
    struct efs_opid_req mq={.id={.client_uuid={[15]=173},.session_epoch=1,.seq=1}};
    efs_ino_t mino=0;
    int rc=efs_meta_apply_create_file_log_pending(mk,&g_at,EFS_ROOT_INO,S_IFREG|0644,"k372-sealed",want,
          EFS_META_LAYOUT_LOCAL,&mq,mq.id.client_uuid,1,&mino);
    if (efs_meta_apply_lookup(mk,EFS_ROOT_INO,"k372-sealed",&d)!=EFS_OK) {
        fprintf(stderr,"NOTRUN: K372 seal layer: without the seal the late CREATE (rc %d) leaves the name absent; "
                "the layer that held is not the seal row (session accept or a replay row from another path)\n",rc);
        efs_kv_mem_free(mk);
        efs_kv_mem_free(kv);
        return;
    }
    CHECK(rc==EFS_OK && mino,"K372 mutant: the unsealed late CREATE applies and the name appears");
    printf("K372 seal mutant (seal row never applied; harness-only: the refusal call is not made): "
           "name appears = RED (create rc %d)\n", rc);
    efs_kv_mem_free(mk);
    efs_kv_mem_free(kv);
}

static void run_init(int argc, char **argv)
{
    g_argc = argc;
    g_argv = argv;
    g_list = argc == 2 && !strcmp(argv[1], "--list");
    g_used = calloc((size_t)argc, 1);
    if (!g_used)
        abort();
}

static int run_case(const char *name)
{
    int hit = g_argc == 1;

    if (g_list) {
        puts(name);
        return 0;
    }
    for (int i = 1; i < g_argc; i++)
        if (strstr(name, g_argv[i]))
            hit = g_used[i] = 1;
    return hit;
}
/* K269: GETATTR answered from the last reduction. Each case primes the table,
 * changes the file, and requires the cached answer to equal a fresh reduction
 * of the same store: another mount's stat() must not show the old file. */
static struct {
    struct efs_kv *kv;
    const struct efs_kv_ops *real;
    struct efs_kv_ops wrapped;
    unsigned gets, scans;
    efs_ino_t chmod_on_scan; /* a commit landing inside the reduction */
    struct { uint8_t key[EFS_KV_KEY_MAX]; uint32_t kl; int prefix; } read[1024];
    unsigned nread;
    uint8_t kinds[256]; /* every key kind any probed reduction read */
} k269;
static void k269_note(const uint8_t *key, uint32_t kl, int prefix)
{
    CHECK(k269.nread < 1024 && kl >= 3 && kl < EFS_KV_KEY_MAX, "k269 read log");
    if (k269.nread >= 1024 || kl >= EFS_KV_KEY_MAX)
        return;
    memcpy(k269.read[k269.nread].key, key, kl);
    k269.read[k269.nread].kl = kl;
    k269.read[k269.nread++].prefix = prefix;
}
static int k269_get(void *ctx, const uint8_t *key, uint32_t kl, uint8_t *v, uint32_t *len)
{
    k269.gets++;
    k269_note(key, kl, 0);
    return k269.real->get(ctx, key, kl, v, len);
}
static int k269_scan(void *ctx, const uint8_t *p, uint32_t pl,
                     int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t),
                     void *user)
{
    k269_note(p, pl, 1);
    int rc = k269.real->scan_prefix(ctx, p, pl, cb, user);
    k269.scans++;
    if (k269.chmod_on_scan) {
        struct efs_meta_setattr sa = {.mask = EFS_META_SET_MODE, .mode = 0600};
        efs_ino_t ino = k269.chmod_on_scan;
        k269.chmod_on_scan = 0;
        k269.kv->ops = k269.real;
        CHECK(efs_meta_apply_setattr(k269.kv, ino, T0 + 900, &sa) == EFS_OK, "k269 racing chmod");
        k269.kv->ops = &k269.wrapped;
    }
    return rc;
}
static uint64_t k269_rev(struct efs_kv *kv, efs_ino_t ino)
{
    const struct efs_kv_ops *now = kv->ops;
    kv->ops = k269.real; /* the reader knows the store by its ops */
    uint64_t v = efs_kv_lsm_ino_revision(kv, ino);
    kv->ops = now;
    return v;
}
static void k269_wrap(struct efs_kv *kv)
{
    k269.kv = kv;
    k269.real = kv->ops;
    k269.wrapped = *kv->ops;
    k269.wrapped.get = k269_get;
    k269.wrapped.scan_prefix = k269_scan;
    /* A reduction that used another read would escape the log: make it fail. */
    k269.wrapped.scan = NULL;
    k269.wrapped.scan_from = NULL;
}
/* An empty proposal must prove both append prefixes empty locally, once.
 * Reuse the read log to distinguish a duplicate scan from a missing check. */
static void test_reap_empty_scans(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    CHECK(kv != NULL, "empty reap store");
    if (!kv) return;
    k269_wrap(kv);
    k269.gets = k269.scans = k269.nread = 0;
    kv->ops = &k269.wrapped;
    int rc = efs_meta_apply_reap_batch(kv, 70001, 9, NULL, 0);
    kv->ops = k269.real;
    unsigned reservations = 0, receipts = 0;
    for (unsigned i = 0; i < k269.nread; i++) {
        if (!k269.read[i].prefix) continue;
        reservations += k269.read[i].key[2] == EFS_KV_KIND_APPEND_RSV;
        receipts += k269.read[i].key[2] == EFS_KV_KIND_APPEND_RECEIPT;
    }
    CHECK(rc == EFS_OK && reservations == 1 && receipts == 1,
          "one local scan of each append prefix for an empty reap");
    efs_kv_mem_free(kv);
}

/* One cached GETATTR; returns the KV calls it made. */
static unsigned k269_ask(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_stat *st,
                         uint64_t *rev, uint64_t *epoch, int *rc)
{
    struct coord_ctx cc = {.kv = kv};
    k269_wrap(kv);
    kv->ops = &k269.wrapped;
    k269.gets = k269.scans = k269.nread = 0;
    memset(st, 0, sizeof(*st));
    *rev = *epoch = 0;
    *rc = efs_meta_apply_getattr_cached(kv, ino, k269_rev, coord_fn, &cc, st, rev, epoch);
    kv->ops = k269.real;
    return k269.gets + k269.scans;
}
static void k269_prime(struct efs_kv *kv, efs_ino_t ino, const char *what)
{
    struct efs_meta_stat st;
    uint64_t rev, epoch;
    int rc;
    k269_ask(kv, ino, &st, &rev, &epoch, &rc);
    unsigned n = k269_ask(kv, ino, &st, &rev, &epoch, &rc);
    if (rc != EFS_OK || n) {
        fprintf(stderr, "FAIL k269 %s: not primed (rc %d, %u KV calls)\n", what, rc, n);
        failures++;
    }
}
/* The coordinator's reads are not the reduction's: a result that asked it is
 * never stored, so they stay out of the log. */
static int k269_coord(void *user, const struct efs_txid *t, uint32_t shard, int *dec)
{
    struct coord_ctx *cc = user;
    const struct efs_kv_ops *now = cc->kv->ops;
    cc->kv->ops = k269.real;
    int rc = coord_fn(user, t, shard, dec);
    cc->kv->ops = now;
    return rc;
}
/* Completeness of the bump: take the keys one reduction really read, and
 * require a put AND a delete of each to move the file's revision. A new key
 * kind in the reduction that ino_dirty() does not count fails here. */
static void k269_covers(struct efs_kv *kv, efs_ino_t ino, const char *what)
{
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_stat st;
    uint64_t rev, epoch;
    k269_wrap(kv);
    kv->ops = &k269.wrapped;
    k269.nread = 0;
    int rc = efs_meta_apply_getattr_rev(kv, ino, k269_coord, &cc, &st, &rev, &epoch);
    kv->ops = k269.real;
    CHECK(rc == EFS_OK && k269.nread, what);
    for (unsigned i = 0; i < k269.nread; i++) {
        uint8_t key[EFS_KV_KEY_MAX], old[4096], junk = 0;
        uint32_t kl = k269.read[i].kl, vl = sizeof(old);
        memcpy(key, k269.read[i].key, kl);
        if (k269.read[i].prefix)
            key[kl++] = 0xff; /* a record under the scanned prefix */
        k269.kinds[key[2]] = 1;
        int got = efs_kv_get(kv, key, kl, old, &vl);
        CHECK(got == EFS_OK || got == EFS_ERR_NOT_FOUND, "k269 probe get");
        uint64_t a = efs_kv_lsm_ino_revision(kv, ino);
        CHECK(efs_kv_put(kv, key, kl, got == EFS_OK ? old : &junk, got == EFS_OK ? vl : 1) == EFS_OK, "k269 put");
        uint64_t b = efs_kv_lsm_ino_revision(kv, ino);
        CHECK(efs_kv_del(kv, key, kl) == EFS_OK, "k269 del");
        uint64_t c = efs_kv_lsm_ino_revision(kv, ino);
        if (got == EFS_OK)
            CHECK(efs_kv_put(kv, key, kl, old, vl) == EFS_OK, "k269 restore");
        if (a == b || b == c) {
            fprintf(stderr, "FAIL k269 %s: kind %u read but %s does not move the revision\n",
                    what, key[2], a == b ? "a put" : "a delete");
            failures++;
            return;
        }
    }
}
/* Nothing changed the rows: still answered from the table, and still right. */
static void k269_still(struct efs_kv *kv, efs_ino_t ino, const char *what)
{
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_stat got, want = {0};
    uint64_t rev, epoch, wrev = 0, wepoch = 0;
    int rc;
    unsigned n = k269_ask(kv, ino, &got, &rev, &epoch, &rc);
    int wrc = efs_meta_apply_getattr_rev(kv, ino, coord_fn, &cc, &want, &wrev, &wepoch);
    got.attempts = want.attempts = 0;
    if (n || rc || wrc || memcmp(&got, &want, sizeof(got)) || rev != wrev || epoch != wepoch) {
        fprintf(stderr, "FAIL k269 %s: %u KV calls, rc %d/%d\n", what, n, rc, wrc);
        failures++;
    }
}
/* The next GETATTR reduces again and answers what the store holds now. */
static struct efs_meta_stat k269_same(struct efs_kv *kv, efs_ino_t ino, const char *what)
{
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_stat got, want = {0};
    uint64_t rev, epoch, wrev = 0, wepoch = 0;
    int rc, wrc;
    unsigned n = k269_ask(kv, ino, &got, &rev, &epoch, &rc);
    wrc = efs_meta_apply_getattr_rev(kv, ino, coord_fn, &cc, &want, &wrev, &wepoch);
    got.attempts = want.attempts = 0;
    if (!n || rc != wrc || (!rc && (memcmp(&got, &want, sizeof(got)) || rev != wrev || epoch != wepoch))) {
        fprintf(stderr, "FAIL k269 %s: %u KV calls, rc %d/%d size %llu/%llu mtime %llu/%llu "
                "ctime %llu/%llu rev %llu/%llu mode %o/%o\n", what, n, rc, wrc,
                (unsigned long long)got.size, (unsigned long long)want.size,
                (unsigned long long)got.mtime, (unsigned long long)want.mtime,
                (unsigned long long)got.ctime, (unsigned long long)want.ctime,
                (unsigned long long)rev, (unsigned long long)wrev, got.mode, want.mode);
        failures++;
    }
    return want;
}
static void test_k269_stat_cache(void)
{
    char dir[EFS_TEST_PATH];
    struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_SYNC, 0, 4, 0};
    efs_test_path(dir, sizeof(dir), "efs-k269-XXXXXX");
    CHECK(efs_test_mkdtemp(dir) != NULL, "k269 dir");
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    struct efs_meta_stat st;
    struct efs_meta_row r;
    uint64_t rev, epoch, seq;
    efs_ino_t ino = 0, other = 0, d = 0;
    int rc;
    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k269", &ino) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "other", &other) == EFS_OK,
          "k269 fixture");
    session_everywhere(kv, 7);

    for (uint32_t ci = 0; ci < EFS_META_LANES; ci++)
        pub(kv, ino, ci, (ci + 1) * (uint64_t)EFS_MIN_CHUNK_SIZE, 0x100 + ci, 0, T0 + 10, "k269 fill");
    unsigned n = k269_ask(kv, ino, &st, &rev, &epoch, &rc);
    CHECK(rc == EFS_OK && st.lanes == 64 && n == 4 * 64 + 5 + 64 && k269.scans == 64,
          "64 lanes reduce with 261 gets and 64 scans");
    n = k269_ask(kv, ino, &st, &rev, &epoch, &rc);
    CHECK(rc == EFS_OK && n == 0 && st.size == 64 * (uint64_t)EFS_MIN_CHUNK_SIZE,
          "the second GETATTR makes no KV call");
    k269_covers(kv, ino, "64 lanes");

    /* Flush and compaction move rows without changing them. */
    k269_prime(kv, ino, "flush");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "k269 flush");
    k269_still(kv, ino, "after a flush");
    CHECK(efs_kv_lsm_compact(kv) == EFS_OK, "k269 compact");
    k269_still(kv, ino, "after a compaction");

    /* Raft apply, as a follower catching up runs it: rows staged in a scope,
     * visible to this thread only, committed (and counted) at its end. */
    {
        uint8_t ck[] = {0xff, 0xff, 0xff, 'c'}, cv[] = {1};
        struct efs_kv_item cursor = {EFS_KV_PUT, ck, sizeof(ck), cv, sizeof(cv)};
        struct efs_meta_setattr m = {.mask = EFS_META_SET_MODE, .mode = 0611};
        struct efs_meta_stat in;
        uint64_t irev, iepoch;
        int irc;
        k269_prime(kv, ino, "apply scope");
        CHECK(efs_kv_lsm_apply_begin(kv) == EFS_OK && efs_meta_apply_setattr(kv, ino, T0 + 12, &m) == EFS_OK,
              "k269 staged chmod");
        k269_ask(kv, ino, &in, &irev, &iepoch, &irc);
        CHECK(irc == EFS_OK && (in.mode & 07777) == 0611, "the scope sees its own rows");
        CHECK(efs_kv_lsm_apply_end(kv, NULL) == EFS_OK, "k269 abandon");
        k269_ask(kv, ino, &in, &irev, &iepoch, &irc);
        CHECK(irc == EFS_OK && (in.mode & 07777) == 0644, "an abandoned scope's rows were not kept");
        k269_prime(kv, ino, "apply scope commit");
        CHECK(efs_kv_lsm_apply_begin(kv) == EFS_OK && efs_meta_apply_setattr(kv, ino, T0 + 13, &m) == EFS_OK &&
              efs_kv_lsm_apply_end(kv, &cursor) == EFS_OK, "k269 apply");
        CHECK((k269_same(kv, ino, "applied entry").mode & 07777) == 0611, "applied mode");
        m.mode = 0644;
        CHECK(efs_meta_apply_setattr(kv, ino, T0 + 14, &m) == EFS_OK, "k269 mode back");
    }

    /* Another file's write leaves the entry alone. */
    k269_prime(kv, ino, "other file");
    pub(kv, other, 0, 10, 0x900, 0, T0 + 11, "k269 other");
    CHECK(k269_ask(kv, ino, &st, &rev, &epoch, &rc) == 0, "another file's publish keeps the entry");

    pub(kv, ino, 64, 65 * (uint64_t)EFS_MIN_CHUNK_SIZE, 0x300, 0, T0 + 20, "k269 new chunk");
    st = k269_same(kv, ino, "publish new");
    CHECK(st.size == 65 * (uint64_t)EFS_MIN_CHUNK_SIZE && st.mtime == T0 + 20, "publish new values");

    k269_prime(kv, ino, "rewrite");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0x301, 0x100, T0 + 30, "k269 rewrite");
    CHECK(k269_same(kv, ino, "rewrite").mtime == T0 + 30, "rewrite mtime");

    /* A transaction on a lane: never stored while a record is there. */
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "k269 row");
    struct efs_txn_reduce red = {.max_mtime = T0 + 40, .max_ctime = T0 + 40};
    k269_prime(kv, ino, "prepare");
    commit_reduce(kv, 0x61, ino, r.generation, 3, &red, 0);
    k269_same(kv, ino, "prepared reduction");
    k269_same(kv, ino, "prepared reduction is not stored");
    k269_covers(kv, ino, "prepared reduction");
    struct efs_txid t = {{0x61}};
    struct efs_txn_parts parts = one_part(efs_kv_lane_shard(ino, 3));
    CHECK(efs_txn_decide(kv, efs_txn_coordinator(&t, &parts), &t, EFS_TXN_COMMIT) == EFS_OK, "k269 decide");
    CHECK(k269_same(kv, ino, "decided, not folded").mtime == T0 + 40, "decision shows");
    CHECK(efs_txn_resolve(kv, &t, parts.shard[0], EFS_TXN_COMMIT) == EFS_OK, "k269 fold");
    CHECK(k269_same(kv, ino, "fold").mtime == T0 + 40, "fold values");

    /* An exclusive intent on the inode key (a namespace transaction): the
     * prepare, the decision and the resolve each change what stat() may say. */
    {
        uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_INO_BYTES], now[EFS_META_INO_BYTES];
        uint32_t kl = 0, nl = sizeof(now), sh = efs_kv_inode_shard(ino);
        struct efs_txid xt = {{0x62}};
        struct efs_txn_parts xp = one_part(sh);
        struct efs_meta_row nr;
        CHECK(efs_meta_apply_get_inode(kv, ino, &nr) == EFS_OK &&
              efs_kv_key_inode(sh, ino, key, &kl) == EFS_OK &&
              efs_kv_get(kv, key, kl, now, &nl) == EFS_OK, "k269 inode row");
        nr.mode = S_IFREG | 0604;
        CHECK(efs_meta_pack_inode(&nr, val, sizeof(val)) >= 0, "k269 pack");
        k269_prime(kv, ino, "exclusive prepare");
        CHECK(efs_txn_prepare_excl_value(kv, &xt, &xp, key, kl, now, nl, EFS_TXN_PUT, val,
                                         sizeof(val)) == EFS_OK, "k269 prepare exclusive");
        CHECK((k269_same(kv, ino, "exclusive prepared").mode & 07777) == 0644, "old mode");
        k269_covers(kv, ino, "exclusive prepared");
        CHECK(efs_txn_decide(kv, efs_txn_coordinator(&xt, &xp), &xt, EFS_TXN_COMMIT) == EFS_OK, "k269 x decide");
        CHECK((k269_same(kv, ino, "exclusive decided").mode & 07777) == 0604, "decided mode");
        CHECK(efs_txn_resolve(kv, &xt, sh, EFS_TXN_COMMIT) == EFS_OK, "k269 x resolve");
        CHECK((k269_same(kv, ino, "exclusive resolved").mode & 07777) == 0604, "resolved mode");
    }

    /* A span (delta publication) on a published chunk. */
    k269_prime(kv, ino, "span");
    {
        struct efs_meta_pub p;
        struct efs_meta_row now;
        CHECK(efs_meta_apply_get_inode(kv, ino, &now) == EFS_OK, "k269 span row");
        memset(&p, 0, sizeof(p));
        p.ino = ino;
        p.chunk_index = 1;
        p.new_size = EFS_MIN_CHUNK_SIZE + 100;
        p.candidate_gen = 0x302;
        p.coding_profile_id = EFS_META_PROFILE_K2F1;
        p.content_epoch = now.content_epoch;
        p.now = T0 + 45;
        p.delta_len = 100;
        fill_ch(&p.ch);
        CHECK(efs_meta_apply_publish(kv, &p) == EFS_OK, "k269 span publish");
    }
    CHECK(k269_same(kv, ino, "span").mtime == T0 + 45, "span mtime");

    k269_prime(kv, ino, "chmod");
    struct efs_meta_setattr sa = {.mask = EFS_META_SET_MODE, .mode = 0640};
    CHECK(efs_meta_apply_setattr(kv, ino, T0 + 50, &sa) == EFS_OK, "k269 chmod");
    CHECK((k269_same(kv, ino, "setattr").mode & 07777) == 0640, "setattr mode");

    k269_prime(kv, ino, "utimens");
    CHECK(utimens_at(kv, ino, T0 + 60, EFS_META_SET_MTIME, T0 + 3, 0) == EFS_OK, "k269 utimens");
    CHECK(k269_same(kv, ino, "utimens").mtime == T0 + 3, "utimens mtime");

    k269_prime(kv, ino, "truncate");
    CHECK(trunc_to(kv, ino, 5 * (uint64_t)EFS_MIN_CHUNK_SIZE) == EFS_OK, "k269 shrink");
    CHECK(k269_same(kv, ino, "truncate shrink").size == 5 * (uint64_t)EFS_MIN_CHUNK_SIZE, "shrunk size");

    k269_prime(kv, ino, "sweep");
    CHECK(efs_meta_get_lane_swept(kv, ino, r.generation, 0, &seq) != EFS_ERR_IO, "k269 swept");
    sweep_all(kv, ino);
    k269_same(kv, ino, "lane sweep");

    k269_prime(kv, ino, "extend");
    CHECK(trunc_to(kv, ino, 9 * (uint64_t)EFS_MIN_CHUNK_SIZE) == EFS_OK, "k269 extend");
    CHECK(k269_same(kv, ino, "truncate extend").size == 9 * (uint64_t)EFS_MIN_CHUNK_SIZE, "extended size");

    k269_prime(kv, ino, "epoch fence");
    CHECK(efs_meta_apply_epoch_fence(kv, ino) == EFS_OK, "k269 fence");
    k269_same(kv, ino, "epoch fence");

    k269_prime(kv, other, "activate lanes");
    CHECK(efs_meta_apply_activate_lanes(kv, other, 0xF0) == EFS_OK, "k269 activate");
    CHECK(k269_same(kv, other, "activate lanes").lanes == 5, "activated lanes");

    /* A commit inside the reduction: the result may be the old one, the next
     * GETATTR may not. */
    pub(kv, other, 0, 20, 0x901, 0x900, T0 + 70, "k269 other again");
    k269_wrap(kv);
    k269.chmod_on_scan = other;
    k269_ask(kv, other, &st, &rev, &epoch, &rc);
    CHECK(!k269.chmod_on_scan, "chmod ran inside the reduction");
    CHECK((k269_same(kv, other, "commit during the reduction").mode & 07777) == 0600, "chmod shows");

    /* append(): the cursor's frontier is a size. */
    efs_ino_t ap = 0;
    struct efs_opid op;
    uint64_t off = 0;
    struct coord_ctx cc = {.kv = kv};
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "ap", &ap) == EFS_OK, "k269 ap");
    k269_prime(kv, ap, "append reserve");
    mkop(&op, 7, 1);
    CHECK(efs_meta_apply_append_reserve(kv, ap, 6, &op, coord_fn, &cc, &off) == EFS_OK, "k269 reserve");
    k269_same(kv, ap, "append reserve");
    k269_covers(kv, ap, "append reserved");
    {
        unsigned n_kinds = 0;
        for (unsigned i = 0; i < 256; i++)
            n_kinds += k269.kinds[i];
        CHECK(n_kinds == 5 && k269.kinds[EFS_KV_KIND_INODE] && k269.kinds[EFS_KV_KIND_LANE] &&
              k269.kinds[EFS_KV_KIND_INTENT] && k269.kinds[EFS_KV_KIND_REDUCE] &&
              k269.kinds[EFS_KV_KIND_APPEND_CUR], "the probes read the five kinds of a reduction");
    }
    k269_prime(kv, ap, "append resolve");
    CHECK(efs_meta_apply_append_resolve(kv, ap, off, EFS_META_APPEND_COMPLETED) == EFS_OK, "k269 resolve");
    k269_same(kv, ap, "append resolve");

    /* Reopen: the same values, but nothing carried over. */
    k269_prime(kv, ino, "restart");
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(kv != NULL, "k269 reopen");
    if (!kv)
        return;
    k269_same(kv, ino, "replay after restart");

    /* With the WAL empty, two opens count alike: only the per-open stamp keeps
     * an entry of the earlier open from being served. */
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "k269 flush before reopen");
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(kv != NULL, "k269 reopen empty WAL");
    if (!kv)
        return;
    k269_prime(kv, ino, "reopen twice");
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(dir, &cfg);
    CHECK(kv != NULL, "k269 reopen again");
    if (!kv)
        return;
    k269_same(kv, ino, "second open of an unchanged store");

    k269_prime(kv, ino, "unlink");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "k269", T0 + 80) == EFS_OK, "k269 unlink");
    k269_same(kv, ino, "unlink");

    /* Directories are never stored. */
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "kd", &d) == EFS_OK, "k269 mkdir");
    k269_same(kv, d, "directory");
    k269_same(kv, d, "directory again");

    /* Snapshot install: a store that is ahead replaces this one's group rows. */
    char adir[EFS_TEST_PATH];
    efs_test_path(adir, sizeof(adir), "efs-k269b-XXXXXX");
    CHECK(efs_test_mkdtemp(adir) != NULL, "k269 dir b");
    struct efs_kv *b = efs_kv_lsm_open(adir, &cfg);
    efs_ino_t bino = 0, cino = 0;
    CHECK(b && efs_meta_apply_init(b, T0) == EFS_OK &&
          efs_meta_apply_create_file(b, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "s", &bino) == EFS_OK,
          "k269 source");
    pub(b, bino, 0, 4000, 0x700, 0, T0 + 90, "k269 source write");
    pub(b, bino, 0, 4000, 0x701, 0x700, T0 + 95, "k269 source rewrite");
    efs_kv_lsm_close(kv);
    efs_test_path(adir, sizeof(adir), "efs-k269c-XXXXXX");
    CHECK(efs_test_mkdtemp(adir) != NULL, "k269 dir c");
    kv = efs_kv_lsm_open(adir, &cfg);
    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "s", &cino) == EFS_OK &&
          cino == bino, "k269 target");
    pub(kv, cino, 0, 4000, 0x700, 0, T0 + 90, "k269 target write"); /* behind by one rewrite */
    efs_ino_t gone = 0; /* the snapshot does not have it: install deletes it */
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "gone", &gone) == EFS_OK,
          "k269 gone");
    k269_prime(kv, cino, "snapshot install");
    k269_prime(kv, gone, "snapshot delete");
    const uint8_t groups[2] = {EFS_RAFT_GROUP_SHARD, EFS_RAFT_GROUP_SHARD2};
    for (int g = 0; g < 2; g++) {
        char in[EFS_TEST_PATH + 16], loc[EFS_TEST_PATH + 16];
        snprintf(in, sizeof(in), "%s/in%d.kvx", dir, g);
        snprintf(loc, sizeof(loc), "%s/loc%d.kvx", dir, g);
        struct efs_kv *src[2] = {b, kv};
        const char *path[2] = {in, loc};
        for (int i = 0; i < 2; i++) {
            struct efs_kv_lsm_view *view = NULL;
            CHECK(efs_kv_lsm_flush(src[i]) == EFS_OK && efs_kv_lsm_view_pin(src[i], &view) == EFS_OK &&
                  efs_kv_lsm_view_export(view, groups[g], path[i]) == EFS_OK, "k269 export");
            efs_kv_lsm_view_unpin(view);
        }
        struct efs_kv_import *im = NULL;
        int done = 0;
        CHECK(efs_kv_import_open(kv, groups[g], in, loc, &im) == EFS_OK, "k269 import");
        while (im && !done)
            if (efs_kv_import_step(im, &done) != EFS_OK) {
                CHECK(0, "k269 import step");
                break;
            }
        efs_kv_import_close(im);
    }
    CHECK(k269_same(kv, cino, "snapshot install").mtime == T0 + 95, "installed mtime");
    k269_same(kv, gone, "snapshot delete");
    {
        struct efs_meta_row gr;
        CHECK(efs_meta_apply_get_inode(kv, gone, &gr) == EFS_ERR_NOT_FOUND, "install removed the row");
    }
    efs_kv_lsm_close(kv);
    efs_kv_lsm_close(b);
}

#define RUN(fn) do { if (run_case(#fn)) fn(); } while (0)

static int run_unmatched(void)
{
    int bad = 0;

    for (int i = 1; i < g_argc && !g_list; i++)
        if (!g_used[i]) {
            fprintf(stderr, "%s: no case matches '%s' (see --list)\n", g_argv[0], g_argv[i]);
            bad = 1;
        }
    return bad;
}

/* K122: image_stamp survives the rebuild paths that keep the image (a span append, a truncate sweep clip) and is
 * set by the image publish. The server-made images (sweep_chunk, pack switch) are asserted in their own tests. */
static void test_k122_stamp_survives(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_chunk a, b, c;
    struct efs_meta_pub span = {0};
    efs_ino_t ino = 0;
    uint64_t e = 0;
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;
    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k122", &ino) == EFS_OK, "create");
    pub(kv, ino, 64, 65 * cs, 0xA1, 0, T0 + 1, "image on chunk 64");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 64, &a) == EFS_OK && a.image_stamp != 0, "an image publish sets the stamp");
    pub(kv, ino, 128, 129 * cs, 0xB1, 0, T0 + 1, "image on chunk 128 (same lane, beyond the cut)");
    /* span append on the same chunk keeps the stamp */
    span.ino = ino; span.chunk_index = 64; span.expected_gen = 0xA1; span.candidate_gen = 0xA2;
    span.new_size = 64 * cs + 200; span.content_epoch = 1; span.now = T0 + 2;
    span.coding_profile_id = EFS_META_PROFILE_K2F1; span.delta_off = 100; span.delta_len = 50;
    fill_ch(&span.ch);
    CHECK(efs_meta_apply_publish(kv, &span) == EFS_OK, "span");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 64, &b) == EFS_OK && b.image_stamp == a.image_stamp &&
          !memcmp(&b.image_owner, &a.image_owner, sizeof(a.image_owner)), "a span append keeps the stamp");
    /* a truncate sweep that only clips the boundary base keeps it */
    CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK, 64 * cs + 100, 1, 0, &e) == EFS_OK, "shrink");
    CHECK(sweep_lane(kv, ino, 0) == EFS_OK, "sweep");
    CHECK(efs_meta_apply_get_chunk(kv, ino, 64, &c) == EFS_OK && c.base_clip == 100 && c.image_stamp == a.image_stamp,
          "a truncate sweep clip keeps the stamp");
    /* a base the sweep removes takes its stamp with it: the row is gone or empty, never a stamp without an image */
    {
        int rc = efs_meta_apply_get_chunk(kv, ino, 128, &c);
        CHECK(rc == EFS_ERR_NOT_FOUND || (rc == EFS_OK && !c.generation && !c.image_stamp && !c.image_owner.seq),
              "a truncate sweep that removes the base resets the stamp");
    }
    efs_kv_mem_free(kv);
}

/* K136 site 4: foreign parent presence/value cannot affect CREATE bytes.
 * Clone only this group's rows to model an installed group snapshot, then
 * continue the same logged command. This is an apply unit, not a live
 * snapshot transport test. */
struct k136_copy { struct efs_kv *dst; uint8_t group; int compare; };
static int k136_copy_row(void *arg, const uint8_t *key, uint32_t kn,
                         const uint8_t *val, uint32_t vn)
{
    struct k136_copy *c=arg;
    if(kn<3 || efs_raft_shard_group(((uint32_t)key[0]<<8)|key[1])!=c->group)
        return EFS_OK;
    if(c->compare) {
        uint8_t got[2048];uint32_t n=sizeof(got);
        CHECK(efs_kv_get(c->dst,key,kn,got,&n)==EFS_OK && n==vn &&
              !memcmp(got,val,vn), "same own-group bytes");
    } else CHECK(efs_kv_put(c->dst,key,kn,val,vn)==EFS_OK,"snapshot own rows");
    return EFS_OK;
}
/* K189: a MKDIR log entry proposed in a LOCAL directory that applies after the split moved its name writes nothing
 * and records nothing; the same identity resent on the new route succeeds. A name that did not move applies. */
static void test_k189_mkdir_moved_route(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"init k189");
    session_everywhere(kv,189);
    efs_ino_t dir=0, want=0, made=0;
    uint64_t salt=0;
    CHECK(efs_meta_apply_mkdir(kv,&g_at,EFS_ROOT_INO,S_IFDIR|0755,"p",&dir)==EFS_OK,"parent");
    CHECK(efs_meta_dir_begin_split(kv,dir)==EFS_OK,"split begins");
    CHECK(efs_meta_apply_export_salt(kv,&salt)==EFS_OK,"salt");
    uint32_t home=efs_kv_inode_shard(dir);
    char moved[16], stays[16];
    for(int i=0;;i++) {
        snprintf(moved,sizeof(moved),"m%d",i);
        if(efs_kv_dentry_shard(dir,moved,EFS_META_LAYOUT_HASHED)!=home)break;
    }
    for(int i=0;;i++) {
        snprintf(stays,sizeof(stays),"s%d",i);
        if(efs_kv_dentry_shard(dir,stays,EFS_META_LAYOUT_HASHED)==home)break;
    }
    struct efs_opid_req q={.id={.client_uuid={[15]=189},.session_epoch=1,.seq=1}};
    struct efs_meta_row before, after;
    struct efs_meta_dentry d;
    CHECK(efs_meta_apply_get_inode(kv,dir,&before)==EFS_OK,"parent before");
    CHECK(efs_meta_apply_peek_alloc(kv,efs_kv_mkdir_shard(dir,moved,salt),&want)==EFS_OK && want,"peek moved");
    uint64_t writes=efs_kv_mem_batches(kv);
    CHECK(efs_meta_apply_mkdir_log_op(kv,&g_at,dir,S_IFDIR|0755,moved,want,EFS_META_LAYOUT_LOCAL,&q,&made)==
          EFS_ERR_STALE,"the old route is refused");
    CHECK(efs_kv_mem_batches(kv)==writes && efs_meta_apply_lookup(kv,dir,moved,&d)==EFS_ERR_NOT_FOUND &&
          efs_meta_apply_get_inode(kv,dir,&after)==EFS_OK && after.nlink==before.nlink,"and writes nothing");
    CHECK(efs_meta_apply_mkdir_log_op(kv,&g_at,dir,S_IFDIR|0755,moved,want,EFS_META_LAYOUT_SPLITTING,&q,&made)==
          EFS_OK && made==want,"the same identity succeeds on the new route");
    q.id.seq=2;
    CHECK(efs_meta_apply_peek_alloc(kv,efs_kv_mkdir_shard(dir,stays,salt),&want)==EFS_OK && want,"peek stays");
    CHECK(efs_meta_apply_mkdir_log_op(kv,&g_at,dir,S_IFDIR|0755,stays,want,EFS_META_LAYOUT_LOCAL,&q,&made)==
          EFS_OK,"a name whose key did not move applies");
    efs_kv_mem_free(kv);
}
/* K189: a transaction's PREPARE of a name it creates; the entry rows do not show it before RESOLVE. */
static void k189_intent(struct efs_kv *kv, struct efs_txid *t, uint8_t id, uint32_t sh, efs_ino_t dir,
                        const char *name)
{
    uint8_t key[EFS_KV_KEY_MAX], img[EFS_META_DENT_BYTES];
    uint32_t klen = 0;
    struct efs_meta_dentry d = {.ino = (efs_ino_t)sh + (7u << EFS_KV_SHARD_BITS), .generation = 1, .type = S_IFLNK};
    struct efs_txn_parts p = one_part(sh);
    memset(t, 0, sizeof(*t));
    t->bytes[0] = id;
    CHECK(efs_kv_key_dentry(sh, dir, name, key, &klen) == EFS_OK &&
              efs_meta_pack_dentry(&d, img, sizeof(img)) == EFS_OK &&
              efs_txn_prepare_excl(kv, t, &p, key, klen, 0, EFS_TXN_PUT, img, sizeof(img)) == EFS_OK,
          "name intent");
}

/* K189: every log entry that creates a name answers BUSY while a transaction holds an intent on that name: nothing is
 * written or recorded, so the same identity applies after a DROP, and answers EEXIST after a RESOLVE. */
static void test_k189_name_intent_busy(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init k189 intent");
    session_everywhere(kv, 190);
    uint32_t root = efs_kv_inode_shard(EFS_ROOT_INO);
    struct efs_opid_req q = {.id = {.client_uuid = {[15] = 190}, .session_epoch = 1, .seq = 1}};
    struct efs_meta_dentry d;
    struct efs_txid t;
    efs_ino_t ino = 0;
    for (int kind = 0; kind < 3; kind++) { /* file, symlink, mkdir */
        const char *name = kind == 0 ? "bf" : kind == 1 ? "bs" : "bd";
        for (int commit = 0; commit < 2; commit++, q.id.seq++) {
            char full[16];
            snprintf(full, sizeof(full), "%s%d", name, commit);
            k189_intent(kv, &t, (uint8_t)(1 + 2 * kind + commit), root, EFS_ROOT_INO, full);
            if (commit)
                CHECK(efs_txn_decide(kv, root, &t, EFS_TXN_COMMIT) == EFS_OK, "decided, unresolved");
            for (int after = 0; after < 2; after++) {
                uint64_t writes = efs_kv_mem_batches(kv);
                int rc = kind == 0 ? efs_meta_apply_create_file_log_op(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, full,
                                                                       0, -1, &q, &ino)
                         : kind == 1 ? efs_meta_apply_create_symlink(kv, &g_at, EFS_ROOT_INO, full,
                                           (const uint8_t *)"to", 2, &q, 0, -1, NULL, &ino)
                                     : efs_meta_apply_mkdir_log_op(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, full, 0,
                                                                   -1, &q, &ino);
                if (!after) {
                    CHECK(rc == EFS_ERR_BUSY, "a name with a pending intent is BUSY");
                    CHECK(efs_kv_mem_batches(kv) == writes &&
                              efs_meta_apply_lookup(kv, EFS_ROOT_INO, full, &d) == EFS_ERR_NOT_FOUND,
                          "and writes nothing");
                    CHECK((commit ? efs_txn_resolve(kv, &t, root, EFS_TXN_COMMIT)
                                  : efs_txn_drop(kv, &t, root)) == EFS_OK, "the transaction ends");
                } else
                    CHECK(rc == (commit ? EFS_ERR_EXIST : EFS_OK), "the resend gets the final answer");
            }
        }
    }
    /* a create whose parent is in the other group: the entry key is the hashed one, in the applying group */
    char name[32];
    uint32_t sh = 0;
    for (unsigned i = 0;; i++) {
        snprintf(name, sizeof(name), "bc%u", i);
        sh = efs_kv_dentry_shard(EFS_ROOT_INO, name, EFS_META_LAYOUT_HASHED);
        if (efs_raft_shard_group(sh) != efs_raft_shard_group(root))
            break;
    }
    struct efs_meta_create_parent capture = {.generation = 1, .mtime_gen = 7, .group = efs_raft_shard_group(sh)};
    efs_ino_t want = (efs_ino_t)sh + (9u << EFS_KV_SHARD_BITS);
    k189_intent(kv, &t, 21, sh, EFS_ROOT_INO, name);
    CHECK(efs_meta_apply_create_file_captured(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, name, want, &capture, &q, NULL,
                                              0, 0, &ino) == EFS_ERR_BUSY, "captured-parent create is BUSY");
    CHECK(efs_txn_drop(kv, &t, sh) == EFS_OK, "drop");
    CHECK(efs_meta_apply_create_file_captured(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, name, want, &capture, &q, NULL,
                                              0, 0, &ino) == EFS_OK && ino == want, "and applies after");
    q.id.seq++;
    /* during a split the name has two keys: an intent on the parent's own key refuses too */
    efs_ino_t dir = 0;
    CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "bsplit", &dir) == EFS_OK, "parent");
    CHECK(efs_meta_dir_begin_split(kv, dir) == EFS_OK, "split begins");
    uint32_t home = efs_kv_inode_shard(dir);
    for (unsigned i = 0;; i++) {
        snprintf(name, sizeof(name), "bm%u", i);
        sh = efs_kv_dentry_shard(dir, name, EFS_META_LAYOUT_HASHED);
        if (sh != home && efs_raft_shard_group(sh) == efs_raft_shard_group(home))
            break;
    }
    k189_intent(kv, &t, 22, home, dir, name);
    CHECK(efs_meta_apply_create_file_log_op(kv, &g_at, dir, S_IFREG | 0644, name, 0, -1, &q, &ino) == EFS_ERR_BUSY,
          "file create is BUSY under an old-key intent");
    CHECK(efs_meta_apply_mkdir_log_op(kv, &g_at, dir, S_IFDIR | 0755, name, 0, -1, &q, &ino) == EFS_ERR_BUSY,
          "mkdir is BUSY under an old-key intent");
    CHECK(efs_txn_drop(kv, &t, home) == EFS_OK, "drop");
    CHECK(efs_meta_apply_mkdir_log_op(kv, &g_at, dir, S_IFDIR | 0755, name, 0, -1, &q, &ino) == EFS_OK,
          "and applies after");
    efs_kv_mem_free(kv);
}

/* K189: split FINISH waits for a pending PUT on an old key that the split moves: at RESOLVE it adds an entry where
 * nothing looks any more. A pending DEL adds none and a lane-0 name keeps its key: neither holds the split. */
static void test_k189_split_finish_waits(void)
{
    for (int kind = 0; kind < 4; kind++) { /* moved PUT undecided, moved PUT committed, moved DEL, lane-0 PUT */
        struct efs_kv *kv = efs_kv_mem_create();
        CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init k189 finish");
        session_everywhere(kv, 191);
        efs_ino_t dir = 0;
        CHECK(efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "p", &dir) == EFS_OK &&
                  efs_meta_dir_begin_split(kv, dir) == EFS_OK, "a splitting directory");
        uint32_t home = efs_kv_inode_shard(dir), klen = 0;
        char name[32];
        for (int i = 0;; i++) {
            snprintf(name, sizeof(name), "n%d", i);
            if ((efs_kv_dir_lane(name) == 0) == (kind == 3))
                break;
        }
        uint8_t key[EFS_KV_KEY_MAX];
        struct efs_txid t = {{(uint8_t)(40 + kind)}};
        struct efs_txn_parts p = one_part(home);
        struct efs_meta_row row;
        if (kind == 2)
            CHECK(efs_kv_key_dentry(home, dir, name, key, &klen) == EFS_OK &&
                      efs_txn_prepare_excl(kv, &t, &p, key, klen, 0, EFS_TXN_DEL, NULL, 0) == EFS_OK, "DEL intent");
        else
            k189_intent(kv, &t, (uint8_t)(40 + kind), home, dir, name);
        if (kind == 1)
            CHECK(efs_txn_decide(kv, home, &t, EFS_TXN_COMMIT) == EFS_OK, "decided, unresolved");
        if (kind < 2) {
            uint64_t writes = efs_kv_mem_batches(kv);
            CHECK(efs_meta_dir_finish_hashed(kv, dir) == EFS_ERR_BUSY && efs_kv_mem_batches(kv) == writes,
                  "FINISH is BUSY and writes nothing");
            CHECK(efs_txn_drop(kv, &t, home) == EFS_OK, "the transaction ends");
        }
        CHECK(efs_meta_dir_finish_hashed(kv, dir) == EFS_OK &&
                  efs_meta_apply_get_inode(kv, dir, &row) == EFS_OK && row.layout == EFS_META_LAYOUT_HASHED,
              "FINISH applies");
        efs_kv_mem_free(kv);
    }
}
/* K184: the refusal that seals a retained CREATE whose route moved. Same log as the CREATE: whichever applies first
 * decides, and the other changes nothing; a transaction's pending receipt is never overruled. */
static void test_k184_create_refusal(void)
{
    struct efs_kv *kv=efs_kv_mem_create();
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"init k184");
    session_everywhere(kv,184);
    uint32_t sh=efs_kv_inode_shard(EFS_ROOT_INO);
    struct efs_opid_req q={.id={.client_uuid={[15]=184},.session_epoch=1,.seq=1}};
    efs_ino_t want=(efs_ino_t)sh+(1u<<EFS_KV_SHARD_BITS), ino=0;
    struct efs_meta_dentry d;
    CHECK(efs_meta_apply_create_refusal(kv,sh,&q,EFS_ERR_IO)==EFS_ERR_INVAL,"only a negative verdict");
    CHECK(efs_meta_apply_create_refusal(kv,sh,&q,EFS_ERR_STALE)==EFS_ERR_STALE,"seal first");
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"sealed",want,
          EFS_META_LAYOUT_LOCAL,&q,q.id.client_uuid,1,&ino)==EFS_ERR_STALE,"a late CREATE meets the seal");
    CHECK(efs_meta_apply_lookup(kv,EFS_ROOT_INO,"sealed",&d)==EFS_ERR_NOT_FOUND,"and creates nothing");
    uint64_t writes=efs_kv_mem_batches(kv);
    CHECK(efs_meta_apply_create_refusal(kv,sh,&q,EFS_ERR_STALE)==EFS_ERR_STALE &&
          efs_kv_mem_batches(kv)==writes,"seal replay writes nothing");
    q.id.seq=2;
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"first",want,
          EFS_META_LAYOUT_LOCAL,&q,q.id.client_uuid,1,&ino)==EFS_OK && ino,"CREATE first");
    writes=efs_kv_mem_batches(kv);
    CHECK(efs_meta_apply_create_refusal(kv,sh,&q,EFS_ERR_STALE)==EFS_OK &&
          efs_kv_mem_batches(kv)==writes,"the recorded CREATE answers the late seal");
    q.id.seq=3;
    struct efs_txid t={{1,2,3}};
    struct efs_txn_parts parts={.n=1,.shard={sh}};
    struct efs_opid_reply reply={.seq=3,.rc=EFS_OK,.ino=want};
    uint8_t key[EFS_KV_KEY_MAX];uint32_t kn=0;
    CHECK(efs_kv_key_opid(sh,q.id.client_uuid,1,key,&kn)==EFS_OK &&
          efs_txn_prepare_opid(kv,&t,&parts,key,kn,&q,&reply)==EFS_OK,"pending transaction receipt");
    writes=efs_kv_mem_batches(kv);
    CHECK(efs_meta_apply_create_refusal(kv,sh,&q,EFS_ERR_STALE)==EFS_ERR_BUSY &&
          efs_meta_apply_create_refusal(kv,sh,&q,EFS_ERR_EXIST)==EFS_ERR_BUSY &&
          efs_kv_mem_batches(kv)==writes,"a pending transaction is not overruled");
    q.id.seq=4; /* K199: a create too large to apply is refused for good */
    CHECK(efs_meta_apply_create_refusal(kv,sh,&q,EFS_ERR_OVERFLOW)==EFS_ERR_OVERFLOW,"record the overflow");
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,EFS_ROOT_INO,S_IFREG|0644,"large",want,
          EFS_META_LAYOUT_LOCAL,&q,q.id.client_uuid,1,&ino)==EFS_ERR_OVERFLOW &&
          efs_meta_apply_lookup(kv,EFS_ROOT_INO,"large",&d)==EFS_ERR_NOT_FOUND,"the identity never creates");
    efs_kv_mem_free(kv);
}

/* K372 (b): what the abandon seal (host_create_refuse, STALE) applies to the identity's shard. Each case is one log
 * entry of the seal or of the held CREATE, on a fresh store. */
static void test_k372_abandon_seal(void)
{
    struct efs_meta_dentry d;
    efs_ino_t want, ino = 0;
    uint32_t sh;
    struct efs_opid_req q;
    struct efs_kv *kv;
    /* (a) seal first: the held CREATE applies after it, is refused and creates nothing */
    kv = efs_kv_mem_create();
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init k372 a");
    session_everywhere(kv, 172);
    sh = efs_kv_inode_shard(EFS_ROOT_INO);
    want = (efs_ino_t)sh + (1u << EFS_KV_SHARD_BITS);
    memset(&q, 0, sizeof(q));
    q.id.client_uuid[15] = 172; q.id.session_epoch = 1; q.id.seq = 1;
    CHECK(efs_meta_apply_create_refusal(kv, sh, &q, EFS_ERR_STALE) == EFS_ERR_STALE, "(a) seal applies STALE");
    CHECK(efs_meta_apply_create_file_log_pending(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "held", want,
          EFS_META_LAYOUT_LOCAL, &q, q.id.client_uuid, 1, &ino) == EFS_ERR_STALE, "(a) late CREATE refused");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "held", &d) == EFS_ERR_NOT_FOUND, "(a) nothing created");
    efs_kv_mem_free(kv);
    /* (b) the CREATE applied first: the seal answers the recorded verdict, writes nothing, and the file exists */
    kv = efs_kv_mem_create();
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init k372 b");
    session_everywhere(kv, 172);
    CHECK(efs_meta_apply_create_file_log_pending(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "made", want,
          EFS_META_LAYOUT_LOCAL, &q, q.id.client_uuid, 1, &ino) == EFS_OK && ino, "(b) CREATE applies");
    uint64_t writes = efs_kv_mem_batches(kv);
    CHECK(efs_meta_apply_create_refusal(kv, sh, &q, EFS_ERR_STALE) == EFS_OK &&
          efs_kv_mem_batches(kv) == writes, "(b) seal answers created, writes nothing");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "made", &d) == EFS_OK, "(b) file exists");
    efs_kv_mem_free(kv);
    /* (c) a transaction of the identity still pending: the seal answers BUSY, is not recorded, and writes nothing */
    kv = efs_kv_mem_create();
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init k372 c");
    session_everywhere(kv, 172);
    q.id.seq = 2;
    struct efs_txid t = {{1, 2, 3}};
    struct efs_txn_parts parts = {.n = 1, .shard = {sh}};
    struct efs_opid_reply reply = {.seq = 2, .rc = EFS_OK, .ino = want};
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kn = 0;
    CHECK(efs_kv_key_opid(sh, q.id.client_uuid, 1, key, &kn) == EFS_OK &&
          efs_txn_prepare_opid(kv, &t, &parts, key, kn, &q, &reply) == EFS_OK, "(c) pending transaction");
    writes = efs_kv_mem_batches(kv);
    CHECK(efs_meta_apply_create_refusal(kv, sh, &q, EFS_ERR_STALE) == EFS_ERR_BUSY &&
          efs_kv_mem_batches(kv) == writes, "(c) seal is BUSY, writes nothing");
    efs_kv_mem_free(kv);
}

static void test_k136_create_captured_parent(void)
{
    struct efs_kv *a=efs_kv_mem_create(), *b=efs_kv_mem_create(), *snap=efs_kv_mem_create();
    struct efs_meta_row parent;
    struct efs_meta_attrs at=g_at;
    char name[32];uint32_t sh=0;
    CHECK(efs_meta_apply_init(a,T0)==EFS_OK,"init captured");
    session_everywhere(a,211);
    for(unsigned i=0;;i++) {
        snprintf(name,sizeof(name),"capture%u",i);
        sh=efs_kv_dentry_shard(EFS_ROOT_INO,name,EFS_META_LAYOUT_HASHED);
        if(efs_raft_shard_group(sh)!=efs_raft_shard_group(efs_kv_inode_shard(EFS_ROOT_INO)))break;
    }
    uint8_t group=efs_raft_shard_group(sh);
    uint8_t tomb_key[EFS_KV_KEY_MAX],tomb_value[EFS_META_DENT_BYTES];uint32_t tomb_len=0;
    struct efs_meta_dentry tomb={.type=EFS_META_DENT_TOMBSTONE};
    CHECK(efs_kv_key_dentry(sh,EFS_ROOT_INO,name,tomb_key,&tomb_len)==EFS_OK &&
          efs_meta_pack_dentry(&tomb,tomb_value,sizeof(tomb_value))==EFS_OK &&
          efs_kv_put(a,tomb_key,tomb_len,tomb_value,sizeof(tomb_value))==EFS_OK,"remaining migration tombstone");
    struct k136_copy copy={b,group,0};
    CHECK(efs_kv_scan(a,k136_copy_row,&copy)==EFS_OK,"copy own state");
    copy.dst=snap;CHECK(efs_kv_scan(a,k136_copy_row,&copy)==EFS_OK,"install own snapshot");
    CHECK(efs_meta_apply_get_inode(a,EFS_ROOT_INO,&parent)==EFS_OK,"parent capture fixture");
    parent.layout=EFS_META_LAYOUT_LOCAL;parent.mtime_gen=99;put_row(a,&parent);
    /* b/snap have no foreign parent at all; a has a contradictory one. */
    struct efs_meta_create_parent capture={.generation=1,.mtime_gen=7,.group=group};
    struct efs_opid_req q={.id={.client_uuid={[15]=211},.session_epoch=1,.seq=1}};
    efs_ino_t want=(efs_ino_t)sh+(1u<<EFS_KV_SHARD_BITS), ino=0;
    struct efs_kv *replicas[]={a,b,snap};
    for(unsigned i=0;i<3;i++) {
        CHECK(efs_meta_apply_create_file_captured(replicas[i],&at,EFS_ROOT_INO,
            S_IFREG|0644,name,want,&capture,&q,NULL,0,0,&ino)==EFS_OK && ino==want,
            "captured create regardless of foreign parent");
        uint64_t writes=efs_kv_mem_batches(replicas[i]);
        CHECK(efs_meta_apply_create_file_captured(replicas[i],&at,EFS_ROOT_INO,
            S_IFREG|0644,name,want,&capture,&q,NULL,0,0,&ino)==EFS_OK && ino==want,
            "captured receipt replay");
        CHECK(efs_kv_mem_batches(replicas[i])==writes,"replay writes nothing");
        uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_LANE_BYTES];uint32_t kn=0,vn=sizeof(val);
        CHECK(efs_kv_key_dir_lane(sh,EFS_ROOT_INO,1,efs_kv_dir_lane(name),key,&kn)==EFS_OK &&
              efs_kv_get(replicas[i],key,kn,val,&vn)==EFS_OK &&
              efs_load_be32(val+44)==7,"captured lane generation");
    }
    CHECK(efs_meta_apply_get_inode(a,EFS_ROOT_INO,&parent)==EFS_OK &&
          parent.mtime_gen==99 && parent.layout==EFS_META_LAYOUT_LOCAL,"foreign parent unchanged");
    for(unsigned i=1;i<3;i++) {
        copy.dst=replicas[i];copy.compare=1;
        CHECK(efs_kv_scan(a,k136_copy_row,&copy)==EFS_OK,"replica bytes");
        copy.dst=a;CHECK(efs_kv_scan(replicas[i],k136_copy_row,&copy)==EFS_OK,"no extra rows");
    }
    capture.group=efs_raft_shard_group(efs_kv_inode_shard(EFS_ROOT_INO));
    CHECK(efs_meta_apply_create_file_captured(b,&at,EFS_ROOT_INO,S_IFREG|0644,
        name,want,&capture,NULL,NULL,0,0,&ino)==EFS_ERR_INVAL,"wrong applying group refused");
    efs_kv_mem_free(a);efs_kv_mem_free(b);efs_kv_mem_free(snap);
}

/* K373: each fixed-size apply batch at the most items its function can put in it, and one past where a count can
 * ask for more. The wrapper records what reaches the KV, so an ASan run is known to have filled the array. */
static struct {
    const struct efs_kv_ops *real;
    struct efs_kv_ops ops;
    uint32_t last, max, gc;
} g_k373;

static int k373_batch(void *ctx, const struct efs_kv_item *it, uint32_t n)
{
    g_k373.last = n;
    if (n > g_k373.max)
        g_k373.max = n;
    for (uint32_t i = 0; i < n; i++)
        g_k373.gc += it[i].op == EFS_KV_PUT && it[i].klen > 2 && it[i].key[2] == EFS_KV_KIND_GC;
    return g_k373.real->batch(ctx, it, n);
}

static void k373_count(struct efs_kv *kv)
{
    g_k373.real = kv->ops;
    g_k373.ops = *kv->ops;
    g_k373.ops.batch = k373_batch;
    kv->ops = &g_k373.ops;
    g_k373.last = g_k373.max = g_k373.gc = 0;
}

static void k373_done(struct efs_kv *kv)
{
    kv->ops = g_k373.real;
    efs_kv_mem_free(kv);
}

static void k373_all_lanes(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *r)
{
    CHECK(efs_meta_apply_activate_lanes(kv, ino, ~0ULL) == EFS_OK, "activate");
    CHECK(efs_meta_apply_get_inode(kv, ino, r) == EFS_OK && r->active_lanes == ~0ULL, "row");
    for (int lane = 0; lane < EFS_META_LANES; lane++)
        CHECK(efs_meta_apply_bootstrap_lane(kv, ino, r->generation, (uint8_t)lane,
                                            r->content_epoch) == EFS_OK, "bootstrap lane");
}

/* One publication of chunk `ci`: a span when dlen, else a full image over whatever list is there. */
static int k373_pub(struct efs_kv *kv, efs_ino_t ino, uint32_t ci, uint64_t end, uint64_t gen,
                    uint64_t expect, uint32_t doff, uint32_t dlen, uint8_t missing, int receipted)
{
    struct efs_meta_pub p;
    struct efs_meta_row r;

    memset(&p, 0, sizeof(p));
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "pub row");
    p.ino = ino;
    p.inode_gen = r.generation;
    p.chunk_index = ci;
    p.new_size = end;
    p.expected_gen = expect;
    p.candidate_gen = gen;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = r.content_epoch;
    p.now = T0 + gen;
    fill_ch(&p.ch);
    p.ch.checksums[0][1] = (uint8_t)gen; /* distinct fragments, so a replaced object is not an alias */
    p.ch.checksums[0][2] = (uint8_t)(gen >> 8);
    p.delta_off = doff;
    p.delta_len = dlen;
    p.missing_mask = missing;
    if (!dlen) {
        struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
        if (efs_meta_apply_get_chunk_deltas(kv, ino, ci, ds, EFS_CHUNK_DELTA_MAX,
                                            &p.delta_base_n, &p.delta_base_seq) != EFS_OK)
            p.delta_base_n = 0, p.delta_base_seq = 0;
    }
    if (receipted) {
        /* Ticket and durable receipt: two more items in the same batch. */
        struct efs_put_ticket t;
        p.fresh_object = 1;
        p.ticketed = 1;
        p.durable_result = 1;
        p.put_fragment_len = 2048;
        p.put_member_mask = 7;
        mkop(&p.put_id, 7, 1);
        mkop(&p.publication_id, 7, 2);
        p.candidate_gen = efs_meta_candidate_gen(p.put_id.client_uuid, 1, 1, ci, 0);
        p.receipt_locator.index = 1;
        p.receipt_locator.term = 1;
        CHECK(efs_put_ticket_from_pub(&p, &t) == EFS_OK && efs_put_ticket_admit(kv, &t) == EFS_OK, "admit");
    }
    return efs_meta_apply_publish(kv, &p);
}

/* publish: 27 slots. Most items: chunk, lane, inode, 9 GC records, 9 degraded marks retired, the new mark, ticket,
 * receipt and pack candidate. One past the span list is the 9th live span, refused. A client reaches it with eight
 * small pwrite()s into one chunk of a file of at most 16 KiB and then a whole rewrite, one fragment unacked. */
static void test_k373_limit_publish(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;

    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a", &ino) == EFS_OK, "create");
    session_everywhere(kv, 7);
    CHECK(k373_pub(kv, ino, 0, 4096, 0x100, 0, 0, 0, 1, 0) == EFS_OK, "base");
    for (uint32_t i = 0; i < EFS_CHUNK_DELTA_MAX; i++)
        CHECK(k373_pub(kv, ino, 0, 4096, 0x101 + i, 0x100, i * 100, 50, 1, 0) == EFS_OK, "span");
    k373_count(kv);
    CHECK(k373_pub(kv, ino, 0, 4096, 0x1ff, 0x100, 900, 50, 1, 0) == EFS_ERR_STALE && g_k373.max == 0,
          "9th live span refused, nothing written");
    CHECK(k373_pub(kv, ino, 0, 8192, 0x200, 0x100, 0, 0, 1, 1) == EFS_OK, "full image over 8 spans");
    CHECK(g_k373.last == 25 && g_k373.gc == 9, "publish batch");
    k373_done(kv);
}

/* rmdir: 77 slots. Most items: two dentry keys or one, inode, xattr, parent, parent lane stamp, dseq, op receipt,
 * 64 retired lanes and the version. No argument carries a count, so there is no "limit plus one" to ask for. A
 * client reaches it with rmdir() of an emptied directory that had grown hashed with entries on every lane. */
static void test_k373_limit_rmdir(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r;
    struct efs_opid_req q;
    efs_ino_t p = 0, c = 0;

    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR | 0755, "p", &p) == EFS_OK, "parent");
    CHECK(efs_meta_dir_begin_split(kv, p) == EFS_OK, "split parent");
    while (efs_meta_dir_migrate_one(kv, p) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, p) == EFS_OK &&
          efs_meta_apply_mkdir(kv, &g_at, p, S_IFDIR | 0755, "c", &c) == EFS_OK, "child");
    CHECK(efs_meta_dir_begin_split(kv, c) == EFS_OK, "split child");
    while (efs_meta_dir_migrate_one(kv, c) == EFS_OK)
        ;
    CHECK(efs_meta_dir_finish_hashed(kv, c) == EFS_OK &&
          efs_meta_apply_get_inode(kv, c, &r) == EFS_OK, "child hashed");
    r.used_shards = ~0ULL;
    put_row(kv, &r);
    CHECK(efs_meta_apply_xattr(kv, c, T0, EFS_XATTR_SET, 0, (const uint8_t *)"user.a", 6,
                               (const uint8_t *)"v", 1) == EFS_OK, "xattr");
    session_everywhere(kv, 7);
    memset(&q, 0, sizeof(q));
    mkop(&q.id, 7, 1);
    k373_count(kv);
    CHECK(efs_meta_apply_rmdir_op(kv, p, "c", T0 + 1, &q) == EFS_OK, "rmdir");
    CHECK(g_k373.last == 72, "rmdir batch");
    k373_done(kv);
}

/* GC ACK: EFS_META_GC_ACK_MAX (128) slots. A client reaches it by rm or overwrite of 128 chunks' worth of objects;
 * efsd's collector then acknowledges them in one entry. */
static void test_k373_limit_gc_ack(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_gc_ack_item a[EFS_META_GC_ACK_MAX + 1];
    efs_ino_t ino = 0;
    struct efs_meta_row r;

    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a", &ino) == EFS_OK &&
          efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "create");
    for (uint32_t i = 0; i <= EFS_META_GC_ACK_MAX; i++) {
        CHECK(k373_pub(kv, ino, i, (i + 1) * 4096ull, 0x1000 + i, 0, 0, 0, 0, 0) == EFS_OK, "fill");
        CHECK(k373_pub(kv, ino, i, (i + 1) * 4096ull, 0x2000 + i, 0x1000 + i, 0, 0, 0, 0) == EFS_OK, "overwrite");
        a[i] = (struct efs_gc_ack_item){.ino = ino, .gen = 0x1000 + i,
                                        .lane = (uint8_t)(i % EFS_META_LANES), .ci = i, .frag = 0};
    }
    k373_count(kv);
    CHECK(efs_meta_apply_gc_ack(kv, a, EFS_META_GC_ACK_MAX + 1) == EFS_ERR_INVAL && g_k373.max == 0,
          "129 refused, nothing written");
    CHECK(efs_meta_apply_gc_ack(kv, a, EFS_META_GC_ACK_MAX) == EFS_OK && g_k373.last == EFS_META_GC_ACK_MAX,
          "128 in one batch");
    k373_done(kv);
}

/* Tail sweep: 904 slots. A changed row costs at most its DEL and 9 GC records, and a call changes at most 64 rows,
 * so it holds 641 items; the 65th row and the 257th scanned row wait for the next call. A client reaches it with
 * ftruncate() of a large file whose chunks each carry eight small overwrites. */
static void test_k373_limit_tail_sweep(void)
{
    const uint64_t cs = EFS_MIN_CHUNK_SIZE;
    for (int shape = 0; shape < 2; shape++) {
        struct efs_kv *kv = efs_kv_mem_create();
        struct efs_meta_chunk got;
        struct efs_meta_row r;
        efs_ino_t ino = 0;
        uint64_t e = 0, swept = 0, gen = 0x1000;
        uint32_t rows = shape ? 257 : 65;

        CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
              efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a", &ino) == EFS_OK, "create");
        for (uint32_t i = 0; i < rows; i++) {
            uint32_t ci = i * EFS_META_LANES; /* all on lane 0 */
            uint64_t base = gen++;
            CHECK(k373_pub(kv, ino, ci, (ci + 1) * cs, base, 0, 0, 0, 0, 0) == EFS_OK, "row");
            for (uint32_t d = 0; !shape && d < EFS_CHUNK_DELTA_MAX; d++)
                CHECK(k373_pub(kv, ino, ci, (ci + 1) * cs, gen++, base, d * 100, 50, 0, 0) == EFS_OK, "span");
        }
        /* Cut everything, or only the tail of the last row. */
        CHECK(lazy_trunc(kv, ino, EFS_META_TRUNCATE_SHRINK,
                         shape ? (rows - 1) * EFS_META_LANES * cs + 100 : 0, 1, 0, &e) == EFS_OK, "shrink");
        CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
        k373_count(kv);
        CHECK(sweep_once(kv, ino, 0) == EFS_OK &&
              efs_meta_get_lane_swept(kv, ino, r.generation, 0, &swept) == EFS_OK && swept == 0,
              "first call stops short");
        CHECK(g_k373.last == (shape ? 1u : 641u) && g_k373.gc == (shape ? 0u : 576u), "first batch");
        CHECK(sweep_once(kv, ino, 0) == EFS_OK &&
              efs_meta_get_lane_swept(kv, ino, r.generation, 0, &swept) == EFS_OK && swept == e,
              "second call finishes");
        CHECK(g_k373.last == (shape ? 2u : 11u) && g_k373.gc == (shape ? 0u : 585u), "second batch");
        for (uint32_t i = 0; !shape && i < rows; i++)
            CHECK(efs_meta_apply_get_chunk(kv, ino, i * EFS_META_LANES, &got) == EFS_ERR_NOT_FOUND, "swept");
        k373_done(kv);
    }
}

static int k373_any(void *user, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    (void)k; (void)kl; (void)v; (void)vl;
    ++*(uint32_t *)user;
    return 0;
}

/* Reservation purge: two 32-slot batches in reap_done, leftover reservations and receipts; 33 takes two. */
static void test_k373_limit_purge(void)
{
    for (uint32_t count = 32; count <= 33; count++) {
        struct efs_kv *kv = efs_kv_mem_create();
        struct efs_meta_row r;
        efs_ino_t ino = 0;
        uint8_t key[EFS_KV_KEY_MAX], prefix[EFS_KV_KEY_MAX], val[48] = {0};
        uint32_t kl = 0, pl = 0, ish, left = 0;

        CHECK(efs_meta_apply_init(kv, T0) == EFS_OK &&
              efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a", &ino) == EFS_OK &&
              efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "create");
        ish = efs_kv_inode_shard(ino);
        for (uint32_t i = 0; i < count; i++) {
            CHECK(efs_kv_key_append_rsv(ish, ino, r.generation, i, key, &kl) == EFS_OK &&
                  efs_kv_put(kv, key, kl, val, sizeof(val)) == EFS_OK, "reservation");
            CHECK(efs_kv_key_inode(ish, ino, key, &kl) == EFS_OK, "receipt key");
            key[2] = EFS_KV_KIND_APPEND_RECEIPT;
            memset(key + kl, 0, 20);
            key[kl + 15] = (uint8_t)i;
            CHECK(efs_kv_put(kv, key, kl + 20, val, sizeof(val)) == EFS_OK, "receipt");
        }
        CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "a", T0) == EFS_OK, "unlink");
        k373_count(kv);
        CHECK(efs_meta_apply_reap_done(kv, ino, r.generation) == EFS_OK && g_k373.max == 32, "reap");
        CHECK(efs_kv_key_append_rsv_prefix(ish, ino, r.generation, prefix, &pl) == EFS_OK &&
              efs_kv_scan_prefix(kv, prefix, pl, k373_any, &left) == EFS_OK && left == 0, "no reservation left");
        CHECK(efs_kv_key_inode(ish, ino, prefix, &pl) == EFS_OK, "prefix");
        prefix[2] = EFS_KV_KIND_APPEND_RECEIPT;
        CHECK(efs_kv_scan_prefix(kv, prefix, pl, k373_any, &left) == EFS_OK && left == 0, "no receipt left");
        k373_done(kv);
    }
}

static int k373_emit(void *ctx, const struct efs_kv_item *it, uint32_t n)
{
    return efs_kv_batch(ctx, it, n);
}

/* Append on a file with all 64 lanes. reserve (68 slots) holds cursor, reservation, lanes and receipt: 67; the
 * capture efsd runs instead has 68 images (inode too); release (67) holds reservation, cursor, lanes and inode: 67.
 * None takes a count. */
static void test_k373_limit_append(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_append_plan *plan = calloc(1, sizeof(*plan));
    struct efs_meta_row r;
    struct efs_opid_req q;
    efs_ino_t ino = 0;
    uint64_t off = 1;
    int released = 0;

    CHECK(plan && efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "a", &ino) == EFS_OK, "create");
    k373_all_lanes(kv, ino, &r);
    session_everywhere(kv, 7);
    memset(&q, 0, sizeof(q));
    mkop(&q.id, 7, 1);
    k373_count(kv);
    CHECK(efs_meta_apply_append_reserve(kv, ino, 6, &q.id, coord_fn, &cc, &off) == EFS_OK && off == 0, "reserve");
    CHECK(g_k373.last == 67, "reserve batch");
    mkop(&q.id, 7, 2);
    q.ack = 1;
    CHECK(efs_meta_capture_append(kv, ino, 6, &q, coord_fn, &cc, plan) == EFS_OK && plan->count == EFS_META_LANES + 4,
          "capture fills every image");
    g_k373.last = 0;
    CHECK(efs_meta_collect_append_discard(kv, kv, ino, off, EFS_META_APPEND_FENCED_HOLE, 0, k373_emit, kv,
                                          &released) == EFS_OK && released == 1, "release");
    CHECK(g_k373.last == EFS_META_LANES + 3, "release batch");
    free(plan);
    k373_done(kv);
}

/* K379 names the truncate it retires by (inode, target content_epoch): within a file's life every shrink raises the
 * target, and a later create does not get a deleted regular file's number, even where the watermark offers it. */
static void test_k379_truncate_identity(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r;
    efs_ino_t ino = 0, next = 0;
    uint8_t k[EFS_KV_KEY_MAX], v[8];
    uint32_t kl = 0;
    uint64_t last = 0;

    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k379", &ino) == EFS_OK && ino, "create");
    for (int i = 0; i < 3; i++) {
        CHECK(trunc_to(kv, ino, 100) == EFS_OK && trunc_to(kv, ino, 10) == EFS_OK, "extend, shrink");
        CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK && r.content_epoch > last, "the target strictly increases");
        last = r.content_epoch;
    }
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "k379", T0) == EFS_OK, "unlink");
    CHECK(efs_kv_key_alloc(efs_kv_inode_shard(ino), k, &kl) == EFS_OK, "alloc key");
    wr64_test(v, ino);
    CHECK(efs_kv_put(kv, k, kl, v, 8) == EFS_OK, "rewind the watermark to the deleted number");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "again", &next) == EFS_OK && next &&
              next != ino && efs_kv_inode_shard(next) == efs_kv_inode_shard(ino),
          "a deleted regular file's number is not reused");
    efs_kv_mem_free(kv);
}


#if EFS_FAULTS
/* K019 hook: EFS_FAULT_LANE_SWEEP_FAIL_INO refuses the first lane-sweep apply of that inode with EIO before any scan.
 * The refused sweep removes nothing (the chunk is still present); the retry, the same call, sweeps it. */
static void test_k019_sweep_refusal(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row r;
    uint64_t gen = 0;
    char val[32];

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644,
                                     "k019", &ino) == EFS_OK && ino, "create");
    pub(kv, ino, 0, EFS_MIN_CHUNK_SIZE, 0xA1, 0, T0 + 1, "pub0");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    gen = r.generation;
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "k019", T0 + 2) == EFS_OK, "unlink");
    snprintf(val, sizeof(val), "%llu", (unsigned long long)ino);
    setenv("EFS_FAULT_LANE_SWEEP_FAIL_INO", val, 1);
    CHECK(efs_meta_apply_lane_sweep(kv, ino, gen, 0) == EFS_ERR_IO,
          "refused sweep answers EIO");
    CHECK(chunk_present(kv, ino, gen, 0) == 1, "refused sweep removed nothing");
    CHECK(efs_meta_apply_lane_sweep(kv, ino, gen, 0) == EFS_OK,
          "retry sweeps");
    CHECK(chunk_present(kv, ino, gen, 0) == 0, "retry removed the chunk");
    unsetenv("EFS_FAULT_LANE_SWEEP_FAIL_INO");
}
#endif

/* K628: a member whose inode replica is behind its lane replica. The TRUNC_SWEEP (history from the truncate's
 * committed inode entry) has applied on the lane, the inode entry has not applied here: the lane is at epoch e+1 and
 * the row at e. stat() drops the lane and answers a size neither before nor after the truncate(); read() on a mount
 * ends at that st_size. */
static void test_k628_lane_above_row(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc = {kv, 0};
    struct efs_meta_stat before, st;
    struct efs_fence_history h;
    struct efs_meta_row r;
    efs_ino_t ino = 0;
    uint64_t cs = EFS_MIN_CHUNK_SIZE, rev = 0, cut = cs + 100; /* the truncate() keeps less than the file holds */

    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k628", &ino) == EFS_OK, "create");
    uint8_t other = 0;
    while (efs_raft_shard_group(efs_kv_lane_shard(ino, other)) == efs_raft_shard_group(efs_kv_inode_shard(ino)))
        other++;
    pub(kv, ino, other + 64, (other + 64 + 1) * cs, 0xC1, 0, T0 + 1, "end of file on an other-group lane");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    CHECK(efs_meta_apply_getattr_rev(kv, ino, coord_fn, &cc, &before, &rev, NULL) == EFS_OK &&
          before.size == (other + 64 + 1) * cs, "size before");
    memset(&h, 0, sizeof(h));
    h.count = 1;
    h.entries[0].epoch = r.content_epoch + 1;
    h.entries[0].size = cut;
    CHECK(efs_meta_apply_trunc_sweep(kv, ino, r.generation, other, r.content_epoch + 1, EFS_MIN_CHUNK_SIZE, &h) ==
              EFS_OK, "swept");
    int rc = efs_meta_apply_getattr_rev(kv, ino, coord_fn, &cc, &st, &rev, NULL);
    printf("K628 lane above the row: rc=%d st_size=%llu before=%llu after=%llu\n", rc, (unsigned long long)st.size,
           (unsigned long long)before.size, (unsigned long long)cut);
    CHECK(rc == EFS_ERR_BUSY, "no size over a lane above the row");
    efs_kv_mem_free(kv);
}

/* The same state by the other route: a write() made after the truncate(), at the new epoch, applies on the lane
 * while the inode entry has not applied here. */
static void test_k628_new_epoch_write_above_row(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct coord_ctx cc = {kv, 0};
    struct efs_meta_stat before, st;
    struct efs_meta_row r;
    struct efs_meta_pub p;
    efs_ino_t ino = 0;
    uint64_t cs = EFS_MIN_CHUNK_SIZE, rev = 0;

    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "k628w", &ino) == EFS_OK, "create");
    uint8_t other = 0;
    while (efs_raft_shard_group(efs_kv_lane_shard(ino, other)) == efs_raft_shard_group(efs_kv_inode_shard(ino)))
        other++;
    pub(kv, ino, other + 64, (other + 64 + 1) * cs, 0xC1, 0, T0 + 1, "end of file on an other-group lane");
    CHECK(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK, "row");
    CHECK(efs_meta_apply_getattr_rev(kv, ino, coord_fn, &cc, &before, &rev, NULL) == EFS_OK &&
          before.size == (other + 64 + 1) * cs, "size before");
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.inode_gen = r.generation;
    p.chunk_index = other;
    p.new_size = (other + 1) * cs; /* smaller than the file: what the writer's truncate() left, plus its write */
    p.candidate_gen = 0xC2;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.content_epoch = r.content_epoch + 1;
    p.lane_local = 1; /* another group's lane: its apply reads no inode row */
    p.now = T0 + 2;
    fill_ch(&p.ch);
    int prc = efs_meta_apply_publish(kv, &p);
    CHECK(prc == EFS_OK, "the new-epoch publication applies on the lane");
    int rc = efs_meta_apply_getattr_rev(kv, ino, coord_fn, &cc, &st, &rev, NULL);
    printf("K628 new-epoch write above the row: publish=%d rc=%d st_size=%llu before=%llu\n", prc, rc,
           (unsigned long long)st.size, (unsigned long long)before.size);
    CHECK(rc == EFS_ERR_BUSY, "no size over a lane above the row");
    efs_kv_mem_free(kv);
}

int main(int argc, char **argv)
{
    run_init(argc, argv);
#if EFS_FAULTS
    RUN(test_k019_sweep_refusal);
#endif
    RUN(test_k379_truncate_identity);
    RUN(test_k165_ino_fold_exact);
    RUN(test_k269_stat_cache);
    RUN(test_k373_fence_all_lanes);
    RUN(test_k373_limit_publish);
    RUN(test_k373_limit_rmdir);
    RUN(test_k373_limit_gc_ack);
    RUN(test_k373_limit_tail_sweep);
    RUN(test_k373_limit_purge);
    RUN(test_k373_limit_append);
    RUN(test_trunc_sweep);
    RUN(test_k628_lane_above_row);
    RUN(test_k628_new_epoch_write_above_row);
    RUN(test_truncate_lazy);
    RUN(test_k114_truncate_identity);
    RUN(test_k122_stamp_survives);
    RUN(test_k121_truncate_precond);
    RUN(test_k121_session_at_apply);
    RUN(test_k121_publication_bumps_seq);
    RUN(test_k121_guard);
    RUN(test_k204_req_guard);
    RUN(test_k121_guard_edges);
    RUN(test_k121_window_open);
    RUN(test_k121_late_copy_then_record);
    RUN(test_k121_late_record_then_copy);
    RUN(test_k121_late_copy_after_end);
    RUN(test_k121_late_record_under_pins);
    RUN(test_k121_shrink_then_record);
    RUN(test_k121_order_old_before_pin);
    RUN(test_k121_order_relabelled);
    RUN(test_k121_order_old_after_resolve);
    RUN(test_k121_order_two_shrinks);
    RUN(test_k121_order_absent_row);
    RUN(test_k121_order_unconditional_span);
    RUN(test_k121_design_orders);
    RUN(test_k121_design_abort_extend);
    RUN(test_k121_design_two_captures);
    RUN(test_k121_design_absent_row);
    RUN(test_k121_design_conditional);
    RUN(test_k121_design_second_shrink);
    RUN(test_k121_design_recovery);
    RUN(test_k121_design_late_activation);
    RUN(test_k121_design_second_copy);
    RUN(test_k121_design_101_entry);
    RUN(test_k121_design_stat_sweep);
    RUN(test_k121_design_standing_stage);
    RUN(test_k121_design_replay_ruled);
    RUN(test_k121_design_replay_probe_early);
    RUN(test_k121_design_two_copies_absent);
    RUN(test_k121_design_reclaimed_receipt);
    RUN(test_k121_design_newer_image);
    RUN(test_k121_design_own_cut_chunk);
    RUN(test_k121_stat_lagging_row);
    RUN(test_k121_sweep_lagging_row);
    RUN(test_k121_unlink_guard);
    if (g_argc == 2 && !strcmp(g_argv[1], "test_k121_append_completion_open")) {
        g_used[1] = 1;
        test_k121_append_completion_open();
    }
    RUN(test_lane_adoption);
    RUN(test_reaped_sweep_no_gc);
    RUN(test_reap_cleanup_deferred);
    RUN(test_create_negative_replay);
    RUN(test_gc_last_close_before_resolve);
    RUN(test_orphan_unlink);
    RUN(test_create_initial_lease_atomic);
    RUN(test_stored_decode_owner);
    RUN(test_atomic_symlink);
    RUN(test_readlink_committed_unresolved);
    RUN(test_create_lookup_unlink);
    RUN(test_k136_create_captured_parent);
    RUN(test_k184_create_refusal);
    RUN(test_k372_seal_before_late_create);
    RUN(test_k372_abandon_seal);
    RUN(test_k189_mkdir_moved_route);
    RUN(test_k189_name_intent_busy);
    RUN(test_k189_split_finish_waits);
    RUN(test_xattr);
    RUN(test_xattr_replay);
    RUN(test_mkdir);
    RUN(test_mkdir_group_affinity);
    RUN(test_create_parent_once);
    RUN(test_create_remote_parent);
    RUN(test_create_log_at_matches);
    RUN(test_alloc_skips_live);
    RUN(test_alloc_skips_retired_version);
    RUN(test_k229_unlink_leaves_version);
    RUN(test_mkdir_log_at_matches);
    RUN(test_create_log_at_dup_hint);
    RUN(test_alloc_vs_txn_intent);
    RUN(test_log_delete_busy_under_intent);
    RUN(test_i9);
    RUN(test_batch_fail);
    RUN(test_create_stale_layout);
    RUN(test_i16_durable);
    RUN(test_publish);
    RUN(test_cas_i20_i21);
    RUN(test_publish_stale_then_retry);
    RUN(test_chunk_deltas);
    RUN(test_epoch_i22);
    RUN(test_evidence);
    RUN(test_i8_spread);
    RUN(test_row_attrs);
    RUN(test_readdir_local);
    RUN(test_readdir_tombstone_budget);
    RUN(test_readdir_spread);
    RUN(test_readdir_lane0);
    RUN(test_readdir_concurrent_split);
    RUN(test_readdir_intra_page_split);
    RUN(test_setattr_mode_owner);
    RUN(test_stat_collect);
    RUN(test_stat_committed_unresolved_row);
    RUN(test_k161_parent_row_intent);
    RUN(test_k161_orphan_unlink);
    RUN(test_lookup_committed_unresolved_dentry);
    RUN(test_lookup_committed_unresolved_rename);
    RUN(test_readdir_committed_unresolved_rename);
    RUN(test_readdir_intent_frontier);
    RUN(test_readdir_migration_participant_cuts);
    RUN(test_stat_fence_and_gen);
    RUN(test_stat_dir_hashed);
    RUN(test_utimens_fence);
    RUN(test_writer_authority_view);
    RUN(test_writer_lane_authority);
    RUN(test_lane_local_writer_views);
    RUN(test_lane_sweep_bounded);
    RUN(test_sparse_grow_tail_epoch);
    RUN(test_truncate_range_del);
    RUN(test_cross_group_lane);
    RUN(test_lane_epoch_never_lags);
    RUN(test_append_reserve);
    RUN(test_truncate_append_cursor);
    RUN(test_truncate_pinned_replay_busy);
    RUN(test_k510_guarded_receipt_pinned);
    RUN(test_k510_second_copy_once);
    RUN(test_link_nlink);
    RUN(test_rmdir_rename);
    RUN(test_export_salt);
    RUN(test_export_salt_anchor);
    RUN(test_symlink);
    RUN(test_dir_rename);
    RUN(test_rename_cross_dir);
    RUN(test_rename_hashed);
    RUN(test_unlink_hashed);
    RUN(test_rmdir_hashed);
    RUN(test_k136_rmdir_group);
    RUN(test_k136_retired_parent);
    RUN(test_k136_alloc_skips_removed_hashed);
    RUN(test_link_hashed);
    RUN(test_link_splitting);
    RUN(test_rename_splitting);
    RUN(test_lookup_path);
    RUN(test_gc_reap);
    RUN(test_reap_bounded_exact_keys);
    RUN(test_reap_empty_scans);
    RUN(test_gc_fold_live_alias);
    RUN(test_content_fence_prepared_writers);
    RUN(test_w36_split_source_snapshots);
    RUN(test_reserved_prepare_kind);
    RUN(test_w36_unlink_before_rename_prepare);
    RUN(test_k136_unlink_probes_own_group_only);
    RUN(test_k136_name_left_group);
    RUN(test_content_fence_reductions_commute);
    RUN(test_content_fence_history);
    RUN(test_content_fence_sweep_cas);
    RUN(test_writer_authority_race);
    RUN(test_content_fence_view_race);
    RUN(test_gc_delta_batch_boundary);
    RUN(test_gc_tail_alias);
    RUN(test_gc_watermark);
    RUN(test_gc_pending_follower_derive);
    RUN(test_degraded_marks);
    RUN(test_recovery_marks);
    RUN(test_degraded_mark_after_publish);
    RUN(test_publication_receipt_stale_retire);
    RUN(test_pub_stage_record);
    RUN(test_mtime_capture_execute);
    RUN(test_pack_index_cursor);
    if (g_list)
        return 0;
    if (run_unmatched())
        return 2;
    if (failures) {
        fprintf(stderr, "test_meta_apply: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_meta_apply: OK\n");
    return 0;
}

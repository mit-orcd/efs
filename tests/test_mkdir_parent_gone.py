#!/usr/bin/env python3
"""K679 and K652: mkdir() in a removed directory. The parent read answers NOT_FOUND, so nothing may be packed,
proposed or prepared from the row it did not fill. A first mkdir() answers ENOENT; one that was applied and is sent
again answers from its receipt. A new name in a directory that is there is still proposed.

The whole server_raft_host_mkdir() is cut out of src/server/raft_host.c and run with stubs that record every step
that writes or proposes. Each arm with all three shards in one group (one command) and in two (a transaction).
The receipt lookup is the real host_k652_receipt_gone() and host_opid_replay(): the receipt of a mkdir() whose child
is in the other group is still pending, so it is read through the coordinator, and a member without both groups forwards.
"""
import os, subprocess, tempfile
import csrc

s = csrc.module('raft_host')
a = s.index('void server_raft_host_mkdir(')
fn = s[a:s.index('\n}\n', a) + 3]
def body(sig):
    i = s.index(sig)
    return s[i:s.index('\n}\n', i) + 3]
lookup = body('static int host_opid_replay(') + body('static int host_k652_receipt_gone(')

head = r'''
#include <stdint.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#define EFS_OK 0
#define EFS_ERR_INVAL -1
#define EFS_ERR_NOT_FOUND -2
#define EFS_ERR_EXIST -3
#define EFS_ERR_PROTO -4
#define EFS_ERR_NOT_PRIMARY -5
#define EFS_INODE_RPC_OK 0
#define EFS_INODE_RPC_ERROR 1
#define EFS_INODE_RPC_INVAL 2
#define EFS_KV_KEY_MAX 64
#define EFS_META_DENT_BYTES 64
#define EFS_META_INO_BYTES 64
#define HOST_CMD_MAX 256
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
#define EFS_META_LAYOUT_LOCAL 0
#define EFS_META_LAYOUT_HASHED 1
#define EFS_META_LAYOUT_SPLITTING 2
#define EFS_TXN_EXCL 1
#define EFS_TXN_PUT 1
#define HOST_CREATE_F_MKDIR_ADMIT 0x20
typedef uint64_t efs_ino_t;
struct efs_meta_row { efs_ino_t ino, parent; uint32_t generation, mode, nlink, uid, gid, layout; uint64_t base_mtime, base_atime, base_ctime; };
struct efs_meta_dentry { efs_ino_t ino; uint32_t generation, type; };
struct efs_meta_stat { int x; };
struct efs_meta_attrs { uint32_t uid, gid; uint64_t now; };
struct efs_txid { int x; };
struct efs_txn_parts { int n; uint32_t shard[8]; };
struct efs_txn_ino_delta { int d_nlink, d_nents; uint64_t max_mtime, max_ctime, or_used_shards; };
struct efs_opid_req { struct { uint8_t client_uuid[16]; uint32_t session_epoch; uint64_t seq; } id; };
struct efs_opid_reply { int rc; efs_ino_t ino; };
#define EFS_MAX_NAME 64
struct efs_msg_inode_reply { int status; struct { efs_ino_t parent; char name[EFS_MAX_NAME]; } inode; };
struct host_idx_ref { int x; };
struct host_command_cohort { int x; };
struct efs_raft_host { void *kv, *telemetry; uint64_t obs_opid_replay; };
struct host_txn_read_context { struct efs_raft_host *host; uint8_t covered; int unhosted_coordinator; };
static struct efs_raft_host H, *g_host = &H;
static int two_groups, writes, parent_gone, receipt, coord_reads, coord_unhosted, one_group_only, forwards;
static int host_request_unhosted;
#define EFS_ERR_UNREGISTERED -6
static void wrote(const char *what) { if (parent_gone) fprintf(stderr, "  writes after the parent was not found: %s\n", what); writes++; }
static void set_inode_rc(struct efs_msg_inode_reply *o, int rc, int hint) { (void)hint; o->status = rc; }
static int host_accepting(void *h) { (void)h; return 1; }
static uint64_t now_ns(void) { return 1; }
static uint64_t now_us_(void) { return 1; }
static uint32_t efs_kv_inode_shard(efs_ino_t i) { (void)i; return 1; }
static uint8_t efs_raft_shard_group(uint32_t sh) { return two_groups && sh != 1 ? 2 : 0; }
static uint32_t efs_kv_mkdir_shard(efs_ino_t p, const char *n, uint64_t salt) { (void)p; (void)n; (void)salt; return 3; }
static uint32_t efs_kv_dentry_shard(efs_ino_t p, const char *n, uint32_t l) { (void)p; (void)n; (void)l; return 1; }
static uint32_t efs_kv_dir_lane(const char *n) { (void)n; return 0; }
#define host_namespace_leader_hint(...) (-1)
#define host_hosts(h, g) (!one_group_only || (g) == 0)
#define read_prof_on() 0
#define host_fwd_create(...) ((void)forwards++)
#define host_export_salt(...) 0
#define host_read_index_pair(...) 0
#define host_read_index(...) 0
static int host_get_dir_row(struct efs_raft_host *h, efs_ino_t i, uint8_t *c, struct efs_meta_row *r) { (void)h; (void)i; (void)c; if (parent_gone) return EFS_ERR_NOT_FOUND; memset(r, 0, sizeof(*r)); r->mode = S_IFDIR; return 0; }
#define host_need_both(n) ((void)(n))
#define bounce_add(...) ((void)0)
#define host_namespace_session_prepare(...) 0
static void host_opid_reply_ino(struct efs_raft_host *h, efs_ino_t p, const char *n, const struct efs_opid_reply *rep, int c, struct efs_msg_inode_reply *out) { (void)h; (void)p; (void)n; (void)c; out->status = rep->rc; }
#define host_rmdir_reply(...) ((void)0)
#define host_remove_reply(...) ((void)0)
#define host_namespace_session_admit_after_group(...) 0
#define efs_kv_lane_shard(p, l) 1u
#define efs_opid_req_valid(q) 1
#define efs_meta_apply_opid_probe(...) 0 /* not materialized yet: the transaction's RESOLVE has not run here */
#define efs_kv_key_opid(...) 0
static int efs_txn_opid_replay(void *kv, const uint8_t *k, uint32_t n, uint64_t seq, int coord, struct host_txn_read_context *t, struct efs_opid_reply *rep) {
    (void)kv; (void)k; (void)n; (void)seq; (void)coord; coord_reads++;
    if (coord_unhosted) { t->unhosted_coordinator = 1; return EFS_ERR_NOT_PRIMARY; }
    rep->rc = EFS_OK; rep->ino = 7; return receipt; }
#define host_txn_read_coord 0
#define efs_meta_apply_lookup_tx(...) EFS_ERR_NOT_FOUND
#define host_receipt_after_name_check(...) 0
static int efs_meta_apply_peek_alloc(void *kv, uint32_t sh, efs_ino_t *n) { (void)kv; (void)sh; *n = 7; return 0; }
static int pack_create_cmd(uint8_t *c, uint32_t *l, efs_ino_t p, uint32_t m, const char *n, const struct efs_meta_attrs *at, uint64_t o, efs_ino_t child, uint32_t layout, const struct efs_opid_req *q, int pend) {
    (void)p; (void)m; (void)n; (void)at; (void)o; (void)child; (void)q; (void)pend; (void)layout; c[1] = 0; *l = 2; wrote("a CREATE command packed with the parent row's layout"); return 0; }
static int host_propose_wait(void *h, uint8_t g, const uint8_t *c, uint32_t l, int *hint) { (void)h; (void)g; (void)c; (void)l; (void)hint; wrote("the command proposed"); return EFS_ERR_NOT_FOUND; }
static int host_parts_add(struct efs_txn_parts *p, uint32_t sh) { for (int i = 0; i < p->n; i++) if (p->shard[i] == sh) return 0; p->shard[p->n++] = sh; return 0; }
#define fill_txid(...) ((void)0)
static int host_mkdir_alloc_reserve(void *h, uint32_t sh, const void *t, const void *p, efs_ino_t *ino, int *hint) { (void)h; (void)t; (void)p; (void)hint; (void)sh; *ino = 7; wrote("an inode number reserved"); return 0; }
static uint32_t shard_of_new = 3;
#define efs_kv_inode_shard(i) ((i) == 7 ? shard_of_new : (efs_kv_inode_shard)(i))
#define host_drop_parts(...) 0
#define efs_meta_pack_dentry(...) 0
#define efs_meta_pack_inode(...) 0
#define efs_kv_key_dentry(...) 0
#define efs_kv_key_inode(...) 0
#define efs_kv_key_dseq(...) 0
#define host_dentry_capture_free(...) 0
#define host_old_key_capture(...) 0
#define host_command_cohort_begin(c, h) ((void)(c))
#define host_command_cohort_end(c, rc, hint) ((rc) ? (rc) : EFS_ERR_NOT_FOUND) /* a cohort: the parent delta's refusal comes back with the flush */
#define host_prep_dentry_value(...) (wrote("PREPARE of the directory entry"), 0)
#define host_prep_dseq_bump(...) 0
#define host_prep_lane_stamp(...) 0
#define host_has_opid(q) 0
#define host_prep_opid(...) 0
#define host_prep_ino_delta(...) (wrote("PREPARE of the parent delta"), 0)
#define host_old_key_prep(...) 0
#define host_prep_async(...) (wrote("PREPARE of the new inode"), 0)
#define host_wait_refs(...) 0
#define host_still_local(...) 0
#define efs_txn_coordinator(...) 0
#define host_txn_commit(...) 0
#define host_aborted_busy(h, t, c, rc) (rc)
#define host_stat_from_row(...) ((void)(st))
#define stat_to_inode(...) ((void)0)
#define dirop_fail_on(rc) 0
#define efs_telemetry_log(...) ((void)0)
#define efs_telemetry_printf(...) ((void)0)
'''
tail = r'''
static int run(const char *what, int want_status, int want_writes, int want_reads, int want_forwards) {
    struct efs_msg_inode_reply out;
    struct efs_opid_req q = {{{0}, 1, 5}};
    writes = coord_reads = forwards = 0; host_request_unhosted = 0;
    server_raft_host_mkdir(9, "d", 0755, 0, 0, &q, &out);
    int bad = want_writes ? !writes : (writes || out.status != want_status || forwards != want_forwards ||
                                       !coord_reads != !want_reads);
    printf("mkdir %s, %s: status=%d writes=%d coordinator reads=%d forwards=%d%s\n", what,
           two_groups ? "child in the other group" : "one group", out.status, writes, coord_reads, forwards,
           bad ? "  <-- FAIL" : "");
    return bad;
}
int main(void) {
    int fails = 0;
    for (two_groups = 0; two_groups < 2; two_groups++) {
        parent_gone = 1; receipt = 0;
        fails += run("first call, parent removed (ENOENT)", EFS_ERR_NOT_FOUND, 0, 1, 0);
        receipt = 1;
        fails += run("sent again, parent removed (the receipt)", EFS_OK, 0, 1, 0);
        coord_unhosted = 1;
        fails += run("sent again, coordinator not hosted (refusal, handler forwards)", EFS_ERR_NOT_PRIMARY, 0, 1, 0);
        fails += !host_request_unhosted;
        coord_unhosted = 0;
        parent_gone = 0; receipt = 0;
        fails += run("new name in a directory that is there (a proposal)", 0, 1, 0, 0);
    }
    two_groups = 0; parent_gone = 1; receipt = 1; one_group_only = 1;
    fails += run("sent again to a member of one group (forwards)", EFS_INODE_RPC_ERROR, 0, 0, 1);
    printf(fails ? "MKDIR PARENT GONE RED: %d cases\n" : "MKDIR PARENT GONE PASS\n", fails);
    return !!fails;
}
'''
with tempfile.TemporaryDirectory() as d:
    c = os.path.join(d, 't.c')
    open(c, 'w').write(head + lookup + fn + tail)
    cc = os.environ.get('CC', 'cc')
    subprocess.run([cc, '-std=gnu11', '-w', '-o', c[:-2], c], check=True)
    raise SystemExit(subprocess.run([c[:-2]]).returncode)

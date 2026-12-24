#!/usr/bin/env python3
"""K465: a directory listing that takes longer than one request's end (30 s) is not cut.

The page loop of efs_fuse_readdir_ino (getattr.c) over the real efs_client_rpc_readdir_cur and
efs_client_rpc_past_deadline (inode_rpc.c), inside a request end, on a fake clock: six pages of 10 s each.
"""
from pathlib import Path
import shlex, subprocess, tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
rpc = (root / 'src/client/inode_rpc.c').read_text()
get = (root / 'src/client/efs_fuse/getattr.c').read_text()


def fn(src, prefix):
    a = src.index(prefix)
    return src[a:src.index('\n}', a) + 2] + '\n'


a = get.index('    uint32_t src = 0, done = 0;', get.index('static int efs_fuse_readdir_ino(fuse_ino_t ino, struct readdir_collect_arg *col,\n'))
loop = get[a:get.index('    return 0;\n}', a)]

code = r'''
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct efs_conn { int id; }; static struct efs_conn conn0 = {1};
static uint64_t now = 1000, request_end; static int pages, listed;
static int rpc_past_deadline(void) { return 0; } /* a listing has no thread deadline */
static uint64_t efs_request_end_ms(void) { return request_end; }
static int efs_wait_cancelled(void) { return 0; } /* nobody kills the caller */
static struct { efs_export_id_t export_id; uint32_t node_count; } g_client = {1, 3};
static uint32_t raft_group_voters(uint8_t g, int n) { (void)g; (void)n; return 7; }
static struct efs_conn *rpc_owner_conn_shard(uint32_t s, efs_node_id_t *n) { (void)s; *n = 1; return &conn0; }
static struct efs_conn *raft_voter_conn_skip(uint32_t s, efs_node_id_t *n, efs_node_id_t k) { (void)k; return rpc_owner_conn_shard(s, n); }
static void rpc_retry_peer(uint32_t s, efs_node_id_t n, efs_node_id_t *t, efs_node_id_t *k, int f) { (void)s; (void)n; (void)t; (void)k; (void)f; assert(0); }
static void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; assert(0); }
static void efs_client_conn_release(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; }
/* K387: the checkout's pacing is test_metadata_retry_budget's; here every member gives a connection */
static struct efs_conn *rpc_paced_conn(uint32_t s, efs_node_id_t *t, efs_node_id_t k, efs_node_id_t *n, unsigned *p) { (void)t; (void)p; return raft_voter_conn_skip(s, n, k); }
static void efs_client_conn_await_reply(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; now += 10000; }
static int rpc_prof_enabled(void) { return 0; }
static unsigned long long rpc_prof_now_us(void) { return 0; }
static void rpc_prof_add(int t, unsigned long long a, unsigned long long b, unsigned long long c, unsigned long long d) { (void)t; (void)a; (void)b; (void)c; (void)d; }
static int rpc_writer_retry_pause(unsigned a) { (void)a; return 0; }
static int rpc_hintless_refused(uint32_t s, efs_node_id_t n, efs_node_id_t *t, efs_node_id_t *k, unsigned *r, unsigned a) { (void)s; (void)n; (void)t; (void)k; (void)r; (void)a; assert(0); return 0; }
static int rpc_status_to_efs(uint8_t s) { (void)s; return EFS_ERR_IO; }
static void rpc_note_leader(uint8_t g, efs_node_id_t n) { (void)g; (void)n; }
static void rpc_forget_leader(uint8_t g, efs_node_id_t n, efs_node_id_t h) { (void)g; (void)n; (void)h; }
void efs_readdir_trace(const char *w, uint32_t pe, uint64_t pa, uint32_t m, uint32_t as, const char *an, int rc, const struct efs_msg_inode_readdir_reply *r) { (void)w; (void)pe; (void)pa; (void)m; (void)as; (void)an; (void)rc; (void)r; }
int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *p, uint32_t n) { (void)c; (void)t; (void)p; (void)n; return 0; }
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *n)
{
    (void)c;
    struct efs_msg_inode_readdir_reply *r = calloc(1, sizeof(*r));
    assert(r);
    pages++;
    r->format = EFS_READDIR_FORMAT; r->status = EFS_INODE_RPC_OK; r->count = 1;
    r->next_src = 1; r->next_done = pages == 6;
    snprintf(r->next_name, sizeof(r->next_name), "n%d", pages);
    r->ents[0].ino = 100 + pages; r->ents[0].mode = 0100644;
    snprintf(r->ents[0].name, sizeof(r->ents[0].name), "n%d", pages);
    *p = r; *t = EFS_MSG_INODE_READDIR_REPLY; *n = efs_readdir_reply_len(r);
    return 0;
}
''' + fn(rpc, 'int efs_client_rpc_past_deadline(void)') + fn(rpc, 'int efs_client_rpc_readdir_cur(') + r'''
struct readdir_collect_arg { int n; };
static int readdir_collect_page(struct readdir_collect_arg *c, struct efs_inode *e, uint32_t n) { (void)c; (void)e; listed += n; return 0; }
static int fuse_stat_errno(int rc) { return -rc - 1000; }
static int listing(struct readdir_collect_arg *col)
{
    struct efs_inode parent = {0};
    parent.ino = 42;
    int rc;
''' + loop + r'''    return 0;
}
int main(void)
{
    struct readdir_collect_arg col = {0};
    request_end = now + 30000;
    int rc = listing(&col);
    assert(now > request_end + 20000);
    assert(rc == 0 && pages == 6 && listed == 6);
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k465-listing-') as d:
    c, exe = Path(d) / 't.c', Path(d) / 't'
    c.write_text(code)
    cc = shlex.split('cc') + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function'] + cflags()
    subprocess.run(cc + ['-I' + str(root / 'include'), str(c), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=10)
print('K465 long listing: six pages over 60 s inside a 30 s request end, all listed PASS')

#!/usr/bin/env python3
"""K465: a directory listing that takes longer than one request's end (30 s) is not cut.
K602: a page the members cannot serve is asked again until that end, which is EIO, never EBUSY; a killed caller leaves.

dirh_pages() (getattr.c), the listing's page loop, over the real efs_client_rpc_readdir_cur and
efs_client_rpc_past_deadline (inode_rpc.c), inside a request end, on a fake clock: six pages of 10 s each,
then a member that answers BUSY for 25 s, for ever, and a caller killed while it does.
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


hdr = (root / 'src/client/efs_fuse/getattr.h').read_text()
structs = hdr[hdr.index('struct readdir_ent {'):hdr.index('uint64_t fuse_now_us(void);')]

code = r'''
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include "efs/busy_pace.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
struct efs_conn { int id; }; static struct efs_conn conn0 = {1};
static uint64_t now = 1000, request_end, deadline, busy_until, killed_at; static int pages, listed;
static int rpc_past_deadline(void) { return deadline && now >= deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t ms) { deadline = ms; }
static uint64_t efs_request_end_ms(void) { return request_end; }
static void efs_request_end_renew(void) { request_end = now + 30000; }
static uint64_t efs_wait_now_ms(void) { return now; }
static int efs_wait_cancelled(void) { return killed_at && now >= killed_at; }
#define usleep(us) ((void)(now += (us) / 1000))
static struct { efs_export_id_t export_id; uint32_t node_count; } g_client = {1, 3};
static uint32_t raft_group_voters(uint8_t g, int n) { (void)g; (void)n; return 7; }
static struct efs_conn *rpc_owner_conn_shard(uint32_t s, efs_node_id_t *n) { (void)s; *n = 1; return &conn0; }
static struct efs_conn *raft_voter_conn_skip(uint32_t s, efs_node_id_t *n, efs_node_id_t k) { (void)k; return rpc_owner_conn_shard(s, n); }
static void rpc_retry_peer(uint32_t s, efs_node_id_t n, efs_node_id_t *t, efs_node_id_t *k, int f) { (void)s; (void)n; (void)t; (void)k; (void)f; assert(0); }
static void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; assert(0); }
static void efs_client_conn_release(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; }
/* K387: the checkout's pacing is test_metadata_retry_budget's; here every member gives a connection */
static struct efs_conn *rpc_paced_conn(uint32_t s, efs_node_id_t *t, efs_node_id_t k, efs_node_id_t *n, unsigned *p) { (void)t; (void)p; return raft_voter_conn_skip(s, n, k); }
static void efs_client_conn_await_reply(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; now += busy_until ? 500 : 10000; }
static int rpc_prof_enabled(void) { return 0; }
static unsigned long long rpc_prof_now_us(void) { return 0; }
static void rpc_prof_add(int t, unsigned long long a, unsigned long long b, unsigned long long c, unsigned long long d) { (void)t; (void)a; (void)b; (void)c; (void)d; }
static int rpc_writer_retry_pause(unsigned a) { now += EFS_BUSY_PACE_MS(a); return rpc_past_deadline() ? EFS_ERR_BUSY : EFS_OK; }
static int rpc_hintless_refused(uint32_t s, efs_node_id_t n, efs_node_id_t *t, efs_node_id_t *k, unsigned *r, unsigned a) { (void)s; (void)n; (void)t; (void)k; (void)r; (void)a; assert(0); return 0; }
static int rpc_status_to_efs(uint8_t s) { return s == EFS_INODE_RPC_BUSY ? EFS_ERR_BUSY : EFS_ERR_IO; }
static void rpc_note_leader(uint8_t g, efs_node_id_t n) { (void)g; (void)n; }
static void rpc_forget_leader(uint8_t g, efs_node_id_t n, efs_node_id_t h) { (void)g; (void)n; (void)h; }
void efs_readdir_trace(const char *w, uint32_t pe, uint64_t pa, uint32_t m, uint32_t as, const char *an, int rc, const struct efs_msg_inode_readdir_reply *r) { (void)w; (void)pe; (void)pa; (void)m; (void)as; (void)an; (void)rc; (void)r; }
int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *p, uint32_t n) { (void)c; (void)t; (void)p; (void)n; return 0; }
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *n)
{
    (void)c;
    struct efs_msg_inode_readdir_reply *r = calloc(1, sizeof(*r));
    assert(r);
    if (now < busy_until) {
        r->format = EFS_READDIR_FORMAT; r->status = EFS_INODE_RPC_BUSY;
        *p = r; *t = EFS_MSG_INODE_READDIR_REPLY; *n = efs_readdir_reply_len(r);
        return 0;
    }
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
typedef uint64_t fuse_ino_t;
''' + structs + r'''
static int readdir_collect_page(struct readdir_collect_arg *c, struct efs_inode *e, uint32_t n) { (void)e; c->count += n; listed += n; return 0; }
static int fuse_stat_errno(int rc) { return rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY ? -EBUSY : -EIO; }
''' + (fn(get, 'static int dirh_page(') if 'static int dirh_page(' in get else '') + fn(get, 'static int dirh_pages(struct efs_dirh *dh, size_t want)\n{') + r'''
static int list(uint64_t busy, uint64_t kill, uint64_t *took)
{
    struct efs_dirh dh = {.ino = 42};
    uint64_t start = now;
    pages = listed = 0; request_end = now + 30000;
    busy_until = busy ? now + busy : 0; killed_at = kill ? now + kill : 0;
    int rc = dirh_pages(&dh, SIZE_MAX);
    *took = now - start;
    assert(!deadline); /* the thread's deadline does not outlive the page */
    return rc;
}

int main(void)
{
    uint64_t took;
    int rc = list(0, 0, &took);
    assert(rc == 0 && pages == 6 && listed == 6 && took > 50000);
    rc = list(25000, 0, &took);
    printf("busy 25 s: rc %d, %d names, %llu ms\n", rc, listed, (unsigned long long)took);
    assert(rc == 0 && listed == 6);
    rc = list(1000000, 0, &took);
    printf("busy throughout: rc %d after %llu ms\n", rc, (unsigned long long)took);
    assert(rc == -EIO && !listed && took >= 30000 && took < 31000);
    rc = list(1000000, 5000, &took);
    printf("killed at 5 s: left after %llu ms\n", (unsigned long long)took);
    assert(rc < 0 && took < 6000);
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k465-listing-') as d:
    c, exe = Path(d) / 't.c', Path(d) / 't'
    c.write_text(code)
    cc = shlex.split('cc') + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function'] + cflags()
    subprocess.run(cc + ['-I' + str(root / 'include'), str(c), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=10)
print('K465 long listing: six pages over 60 s all listed; busy 25 s listed, busy throughout EIO at 30 s, killed caller leaves PASS')

#!/usr/bin/env python3
"""K488: a DELEGATE command (SURRENDER, GRANT_ACK, FLUSH_FAILED, quota attributes) sent to a member that halted is
cut by the K106 silence check and asked of another member; it did not wait the 30 s transport timeout, which the
release's own 30 s ended together with (release EIO). The rest of the revoke ladder keeps its raw exchange.

The real session_revoke_submit() and rpc_mkfs_exchange() of inode_rpc.c on a fake clock. Member 3 never answers:
efs_client_conn_await_reply() (the K106 check, stubbed) cuts it after 5.5 s; without it the recv ends after 30 s.
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
rpc = Path(os.environ.get('EFS_INODE_RPC_SOURCE', root / 'src/client/inode_rpc.c')).read_text()


def fn(prefix):
    a = rpc.index(prefix)
    return rpc[a:rpc.index('\n}', a) + 2] + '\n'


code = r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/metadata.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct efs_conn { efs_node_id_t node; int cut; };
static struct efs_conn conns[4] = {{0, 0}, {1, 0}, {2, 0}, {3, 0}};
static uint64_t now, deadline;
static int sends, waits, drops[4], releases[4];
static int efs_client_rpc_past_deadline(void) { return now >= deadline; }
static struct efs_conn *efs_client_conn_get(efs_node_id_t n) { return &conns[n]; }
static struct efs_conn *raft_voter_conn_skip(uint32_t s, efs_node_id_t *n, efs_node_id_t skip)
{ (void)s; *n = skip == 3 ? 1 : 3; return &conns[*n]; } /* the cached leader first */
static void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c) { assert(c->node == n); drops[n]++; }
static void efs_client_conn_release(efs_node_id_t n, struct efs_conn *c) { assert(!c->cut); releases[n]++; }
static void rpc_retry_peer(uint32_t s, efs_node_id_t n, efs_node_id_t *t, efs_node_id_t *skip, int failed)
{ (void)s; (void)failed; *t = 0; *skip = n; }
static int rpc_writer_retry_pause(unsigned a) { (void)a; now += 10; return 0; }
static int efs_session_busy_retry_ok(const uint8_t *p, uint32_t n) { (void)p; (void)n; return 0; }
static void efs_client_conn_await_reply(efs_node_id_t n, struct efs_conn *c)
{ waits++; if (n == 3) { now += 5500; c->cut = 1; } }
int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *p, uint32_t n)
{ (void)c; (void)p; (void)n; assert(t == EFS_MSG_RAFT_MKFS); sends++; return 0; }
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *n)
{
    if (c->node == 3) { if (!c->cut) now += 30000; return -1; }
    struct efs_msg_raft_mkfs_reply *r = calloc(1, sizeof(*r));
    assert(r);
    r->rc = EFS_OK;
    *t = EFS_MSG_RAFT_MKFS_REPLY; *p = r; *n = sizeof(*r);
    return 0;
}
''' + fn('static int rpc_mkfs_exchange(') + fn('static int session_revoke_submit(') + r'''
static int submit(uint8_t session_op)
{
    uint8_t p[1 + EFS_MD_DELEGATE_LEN] = {0};
    p[0] = EFS_RAFT_GROUP_SHARD; p[1] = EFS_MD_CMD_SESSION; p[2] = session_op;
    struct efs_msg_raft_mkfs_reply out;
    now = 1000; deadline = now + 30000; /* the release's own bound */
    sends = waits = 0; memset(drops, 0, sizeof(drops)); memset(releases, 0, sizeof(releases));
    memset(&conns[3].cut, 0, sizeof(conns[3].cut));
    return session_revoke_submit(NULL, p, sizeof(p), &out);
}
int main(void)
{
    int rc = submit(EFS_MD_SESS_DELEGATE);
    printf("DELEGATE: rc=%d after %llu ms, sends=%d\n", rc, (unsigned long long)(now - 1000), sends);
    assert(rc == EFS_OK && now - 1000 < 7000 && sends == 2);
    /* the cut connection is destroyed, never pooled: its late reply is read by nobody */
    assert(drops[3] == 1 && !releases[3] && releases[1] == 1);
    rc = submit(EFS_MD_SESS_BEGIN);
    printf("BEGIN: rc=%d after %llu ms, silence checks=%d\n", rc, (unsigned long long)(now - 1000), waits);
    assert(rc == EFS_ERR_BUSY && now - 1000 >= 30000 && !waits);
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k488-') as d:
    c, exe = Path(d) / 't.c', Path(d) / 't'
    c.write_text(code)
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function'] + cflags()
    subprocess.run(cc + ['-I' + str(root / 'include'), str(c), '-o', str(exe)], check=True)
    r = subprocess.run(wrap() + [str(exe)], timeout=20)
    if r.returncode:
        sys.exit(r.returncode & 255)
print('K488: a DELEGATE to a halted member is cut and asked of another; BEGIN keeps its raw exchange PASS')

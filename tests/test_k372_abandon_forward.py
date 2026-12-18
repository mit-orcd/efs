#!/usr/bin/env python3
"""K372 claim 1: an abandon that reaches a member not hosting the child's group must be forwarded, as CREATE is.

The abandon is sent to the parent's owner (inode_rpc.c), which need not host the child shard's group. The real
server_raft_host_retained_abandon is cut out of raft_host.c and run where host_hosts() is false for the child
group. Today it answers NOT_PRIMARY without asking any peer (red). Expected: it asks a peer that hosts the group,
and the peer's verdict is the answer. A mutant that drops the forward must fail, and a peer that also refuses
must not loop (the forward is bounded by the member count)."""
import os, re, shlex, subprocess, tempfile
from pathlib import Path
import csrc

root = Path(__file__).resolve().parents[1]
text = csrc.module('raft_host')


def cut(pattern, source):
    m = re.search(pattern, source, re.M)
    if not m:
        raise SystemExit('K372 claim 1 test: cannot find ' + pattern)
    return source[m.start():source.index('\n}', m.end()) + 2]


ABANDON = cut(r'^void server_raft_host_retained_abandon\(', text)
FWD = cut(r'^static void host_retained_abandon_forward\(', text)
MAP = cut(r'^static void host_abandon_map\(', text)

HARNESS = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/opid.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
struct efs_raft_host { int running; int n; int groups; };
#define host_accepting(h) ((h)->running)
static struct efs_raft_host *g_host;
static int child_group = 2;
static int peer_calls, peer_rc, seals;
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; return g != child_group; } /* this member lacks the child */
static uint8_t efs_raft_shard_group(uint16_t s) { return (uint8_t)(s % 4); }
int efs_opid_req_valid(const struct efs_opid_req *q) { (void)q; return 1; }
static void set_inode_rc(void *rpc, int rc, int hint) { (void)rpc; (void)rc; (void)hint; }
static int host_abandon_seal(struct efs_raft_host *h, uint16_t shard, const void *q, int *hint)
{ (void)h; (void)shard; (void)q; (void)hint; seals++; return EFS_ERR_NOT_PRIMARY; }
/* the forward: one peer per call, bounded by the member count, as host_retained_create_forward is */
static int __attribute__((unused)) host_pick_peer(struct efs_raft_host *h, const uint8_t *groups, int ng, int skip)
{ (void)h; (void)groups; (void)ng; return skip < 0 ? 1 : -1; }
static int __attribute__((unused)) host_inode_rpc_peer(struct efs_raft_host *h, int peer, uint8_t type, const void *req, uint32_t rl,
                               uint8_t expect, void *reply, uint32_t pl)
{
    (void)h; (void)peer; (void)type; (void)req; (void)rl; (void)expect;
    peer_calls++;
    struct efs_msg_retained_abandon_reply *r = reply;
    memset(r, 0, pl);
    r->known = (uint8_t)(peer_rc == EFS_OK);
    r->rpc.status = peer_rc == EFS_OK ? EFS_INODE_RPC_OK : EFS_INODE_RPC_NOT_PRIMARY;
    return 0;
}
''' + MAP + FWD + ABANDON + r'''
int main(void)
{
    struct efs_raft_host h = {1, 3, 4};
    struct efs_msg_retained_abandon req;
    struct efs_msg_retained_abandon_reply out;
    memset(&req, 0, sizeof(req));
    req.kind = EFS_RETAINED_OP_CREATE;
    req.shard = (uint16_t)(child_group);     /* child shard lands on group 2, not hosted here */
    req.q.id.session_epoch = 1; req.q.id.seq = 3;
    /* the peer that hosts group 2 answers with the seal's verdict */
    peer_rc = EFS_OK;
    g_host = &h;
    server_raft_host_retained_abandon(&req, &out);
    printf("K372 claim 1: peer_calls=%d known=%d status=%d\n", peer_calls, out.known, out.rpc.status);
    assert(peer_calls == 1 && out.known == 1);
    /* a peer that refuses too: the forward stops after one attempt per member, never loops */
    peer_calls = 0; peer_rc = EFS_ERR_NOT_PRIMARY;
    g_host = &h;
    server_raft_host_retained_abandon(&req, &out);
    assert(peer_calls <= h.n && out.known == 0);
    /* a forwarded request that reaches a member lacking the group is not forwarded again: no chain */
    peer_calls = 0; peer_rc = EFS_OK; req.routed = 1;
    g_host = &h;
    server_raft_host_retained_abandon(&req, &out);
    assert(peer_calls == 0 && out.known == 0);
    puts("K372 claim 1: forward on an unhosted group PASS");
    return 0;
}
'''
HARNESS = HARNESS.replace('#include <string.h>\n', '#include <string.h>\n#include "efs/session.h"\n', 1)

cc = shlex.split(os.environ.get('CC', 'cc'))
flags = ['-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/server')]

with tempfile.TemporaryDirectory(prefix='efs-k372-claim1-') as t:
    d = Path(t)
    src = d / 'claim1.c'
    src.write_text(HARNESS)
    cr = subprocess.run(cc + flags + [str(src), '-o', str(d / 'claim1')], capture_output=True, text=True)
    if cr.returncode:
        print(cr.stderr[:3000])
        raise SystemExit('K372 claim 1: harness does not compile')
    run = subprocess.run([str(d / 'claim1')], capture_output=True, text=True, timeout=60)
    print(run.stdout.strip() or run.stderr.strip())
    assert run.returncode == 0, 'K372 claim 1: the abandon at a member without the child group is not forwarded'

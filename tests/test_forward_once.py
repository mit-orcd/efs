#!/usr/bin/env python3
"""A command a member forwarded is never forwarded again (flake sweep, Oct 25).

tests/test_report_stepdown.py wrote for 5.2-6.0 s across a metadata leader
change in 5 of 28 runs beside a pool run. The call-level trace showed why:
data PUT admissions (PUT_TICKET_ADMIT, tag 39) forwarded between two
followers of the group whose leader had just stepped down, node 1 to the
old leader and the old leader on, each hop holding a peer-pool connection,
until both pools were full and every queued forward waited out the 5 s
checkout and failed BUSY (`propose-slow group=2 tag=39 ... ms=5000 rc=-13`
65 times on two nodes). The submit path answered a forwarded generic
command NOT_PRIMARY on a follower since Sep 21, but the ticket admission
branches propose before that check, and host_propose forwarded on.

Now host_rpc_submit marks a member's forward in the group byte
(HOST_SUBMIT_FORWARDED), server_raft_host_submit serves a marked command
with host_serving_forward set (migration planning excepted: it is bounced to a
dual-host on purpose), and host_propose refuses to forward while it is set:
NOT_PRIMARY with the leader it knows, never itself, for the forwarder's
host_remote_cmd to retry. A client's or this process's own submit still
forwards one hop.

This test compiles host_submit_serves_forward and host_forward_refused from
src/server/raft_host.c and checks their contract, then checks the wiring:
the sender sets the mark, the submit entry sets the flag from the helper
and restores it, and host_propose consults the helper before its forward.
The end-to-end evidence (loaded step-down loops before and after) is in
docs/status/2026-10/flake-sweep-20261025.md.
"""
import re, subprocess, tempfile
from pathlib import Path
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')


def fn(name):
    """The definition of name (not a prototype): its signature ends ')' + newline + '{'."""
    a = 0
    while True:
        a = s.index(name + '(', a)
        close = s.index(')', a)
        while s[close + 1:close + 3] != '\n{' and s[close + 1] != ';':
            close = s.index(')', close + 1)
        if s[close + 1:close + 3] == '\n{':
            break
        a = close
    a = s.rfind('\n', 0, a) + 1
    return s[a:s.index('\n}\n', a) + 3]


def define(name):
    m = re.search(rf'^#define {name} .*$', s, re.M)
    assert m, name
    return m.group(0) + '\n'


code = r'''
#include "efs/meta_cmd.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
''' + define('HOST_SUBMIT_FORWARDED') + define('HOST_DIR_LEN') + \
    r'''
struct efs_raft_host {int raft_id;};
static __thread int host_serving_forward;
static int g_leader = -1; /* what host_hint_leader returns: the remembered leader this member believes up */
static int host_hint_leader(struct efs_raft_host *h, uint8_t group) { (void)h; (void)group; return g_leader; }
''' + fn('static int host_submit_serves_forward') + fn('static int host_forward_refused') + r'''
int main(void)
{
    uint8_t p[1 + 16] = {0}, g = 0xff;
    /* A client's or this process's own submit: forwards one hop. */
    p[0] = 2; p[1] = 39;
    assert(!host_submit_serves_forward(p, 2, &g) && g == 2);
    p[0] = 0;
    assert(!host_submit_serves_forward(p, 2, &g) && g == 0);
    /* A member's forward: served here, never forwarded on. */
    p[0] = 2 | HOST_SUBMIT_FORWARDED;
    assert(host_submit_serves_forward(p, 2, &g) && g == 2);
    p[0] = 0 | HOST_SUBMIT_FORWARDED;
    assert(host_submit_serves_forward(p, 1, &g) && g == 0);
    /* A planning RPC may coordinate; its log command is one-hop apply only. */
    p[0] = 2 | HOST_SUBMIT_FORWARDED; p[1] = EFS_MD_CMD_DIR; p[2] = EFS_MD_DIR_MIGRATE;
    assert(host_submit_serves_forward(p, 1 + HOST_DIR_LEN, &g) && g == 2);
    p[1] = EFS_MD_REQ_DIR_MIGRATE; p[2] = 0;
    assert(!host_submit_serves_forward(p, 1 + HOST_DIR_LEN, &g) && g == 2);
    /* Truncated planning requests reach the strict decoder, not Raft. */
    assert(!host_submit_serves_forward(p, HOST_DIR_LEN, &g));
    assert(!host_submit_serves_forward(p, 0, &g) && g == 0);
    /* The expiry deletion (D43) is a cross-group unlink the inode group's
     * leader forwards to a dual-host: it may forward its own steps. */
    p[0] = 0 | HOST_SUBMIT_FORWARDED; p[1] = EFS_MD_REQ_EXPIRY_DELETE;
    assert(!host_submit_serves_forward(p, 2, &g) && g == 0);
    assert(host_submit_serves_forward(p, 1, &g)); /* a bare group byte is a forward */
    /* The refusal names the leader this member believes up (host_hint_leader computes it), never itself. */
    struct efs_raft_host h = {0};
    int hint = 7;
    host_serving_forward = 0; g_leader = 1;
    assert(!host_forward_refused(&h, 0, &hint) && hint == 7);
    host_serving_forward = 1;
    assert(host_forward_refused(&h, 0, &hint) && hint == 1);
    g_leader = -1;
    assert(host_forward_refused(&h, 0, &hint) && hint == -1);
    g_leader = 2;
    assert(host_forward_refused(&h, 0, NULL));
    puts("ok");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-fwd-once-') as d:
    src = Path(d) / 't.c'
    src.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                    str(src), '-o', str(src.with_suffix(''))], check=True)
    out = subprocess.run([str(src.with_suffix(''))], check=True, capture_output=True, text=True).stdout
    assert out.strip() == 'ok', out

# Wiring: the sender marks, the entry sets and restores, propose consults.
send = fn('static int host_rpc_submit')
assert 'payload[0] = (uint8_t)(group | HOST_SUBMIT_FORWARDED);' in send, send[:400]
entry = fn('void server_raft_host_submit')
# The marker is restored on every return (scope cleanup) and set from the
# helper before any branch can propose; the body never reads the raw byte.
assert re.search(r'\{\n    __attribute__\(\(cleanup\(host_serving_forward_restore\)\)\) int serving_outer = '
                 r'host_serving_forward;', entry), entry[:600]
assert 'host_serving_forward = *previous;' in fn('static void host_serving_forward_restore')
setter = entry.index('host_serving_forward = host_submit_serves_forward(payload, plen, &group);')
for first in ('host_propose', 'host_remote_cmd(', 'host_put_ticket_batch_submit('):
    assert entry.find(first) < 0 or entry.index(first) > setter, first
assert 'payload[0]' not in entry, 'the submit entry reads the marked group byte'
prop = fn('static int host_propose_impl')
refuse = prop.index('host_forward_refused(h, group, leader_hint)')
assert refuse < prop.index('rc = host_remote_cmd(h, group, cmd, clen, &rep, lid);'), 'forward before refusal'
print('forward once: a member-forwarded submit is served without a further forward (planning RPC '
      'excepted), client submits forward one hop, the refusal hints the known leader PASS')

# W166: execute the actual STATUS route block with controlled hosting/role
# snapshots. A forwarded wrong-target request (including an unhosted data
# member) must answer a hint without checking out another peer connection.
start = entry.index('        /* Route the whole exact-ticket')
stop = entry.index('\n        if(!host_hosts(h,group))', start)
route = entry[start:stop]
code = r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
struct group_views { int has, role, leader; }; /* the owner is stubbed: a settable answer */
struct efs_raft_host { int raft_id, hosted, retired; struct group_views gv; };
struct host_view { int has, role, leader; };
#define efs_telemetry_log(...) ((void)0)
static int host_submit_stopped, host_serving_forward, remote_calls, local_calls, remote_rc, last_hint;
static int host_hosts(struct efs_raft_host *h,uint8_t group){(void)group;return h->hosted;}
__attribute__((unused)) static int host_group_retired(struct efs_raft_host *h,uint8_t group){(void)group;return h->retired;}
static void host_view_get(struct group_views *gv,uint8_t group,struct host_view *v)
{(void)group;*v=(struct host_view){gv->has,gv->role,gv->leader};}
static int host_remote_cmd(struct efs_raft_host *h,uint8_t group,const uint8_t *cmd,
                          uint32_t clen,struct efs_msg_raft_mkfs_reply *out,int hint)
{(void)h;(void)out;last_hint=hint;assert(group==0 && clen==1 && cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS);remote_calls++;return remote_rc;}
static void run(struct efs_raft_host *h,struct efs_msg_raft_mkfs_reply *out)
{
    uint8_t body=EFS_MD_REQ_PUT_TICKET_STATUS,group=0;
    const uint8_t *cmd=&body;uint32_t clen=1;int rc,hint=-1;
''' + route + r'''
    local_calls++;
}
static void reset(void){remote_calls=local_calls=remote_rc=0;last_hint=-9;}
int main(void)
{
    struct efs_raft_host h={.raft_id=0,.hosted=1,.gv={.has=1,.role=EFS_RAFT_FOLLOWER,.leader=1}};
    struct efs_msg_raft_mkfs_reply out={0};
    reset();host_serving_forward=0;run(&h,&out);assert(remote_calls==1 && !local_calls);
    reset();host_serving_forward=1;run(&h,&out);assert(!remote_calls && !local_calls && out.rc==EFS_ERR_NOT_PRIMARY && out.leader_hint==1);
    reset();h.hosted=0;run(&h,&out);assert(!remote_calls && !local_calls && out.rc==EFS_ERR_NOT_PRIMARY && out.leader_hint==1);
    reset();h.gv.leader=0;run(&h,&out);assert(!remote_calls && out.leader_hint==-1);
    reset();h.gv.has=0;run(&h,&out);assert(!remote_calls && out.leader_hint==-1);
    reset();host_serving_forward=0;run(&h,&out);assert(remote_calls==1 && !local_calls);
    reset();remote_rc=EFS_ERR_STALE;run(&h,&out);assert(remote_calls==1 && out.rc==EFS_ERR_STALE);
    reset();h.hosted=h.gv.has=1;h.gv.role=EFS_RAFT_LEADER;host_serving_forward=1;run(&h,&out);assert(!remote_calls && local_calls==1);
    /* K204: a retired replica's leader is frozen at the one it heard when it formed; it must not steer the forward
     * (host_pick_peer, which avoids a member whose heartbeat missed, is asked instead) nor be handed on as a hint. */
    h.hosted=1;h.gv=(struct group_views){.has=1,.role=EFS_RAFT_FOLLOWER,.leader=1};h.retired=0;
    reset();host_serving_forward=0;run(&h,&out);assert(remote_calls==1 && last_hint==1);
    h.retired=1;
    reset();host_serving_forward=0;run(&h,&out);assert(remote_calls==1 && last_hint==-1);
    reset();host_serving_forward=1;run(&h,&out);assert(!remote_calls && out.rc==EFS_ERR_NOT_PRIMARY && out.leader_hint==-1);
    puts("STATUS route: hosted/unhosted one-hop refusal, unknown/self/retired hints, complete delegation and semantic refusal PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-status-forward-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)

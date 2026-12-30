#!/usr/bin/env python3
"""K387: readdir() and writer_view() when every voter closes exactly one dial and accepts the next, no conn held.

The real calls, voter walk and pause from src/client/inode_rpc.c. The checkout is a model of the real one in one of
two forms, each shown by test_node_waiter_cut.py dial_closed_once on that tree's node_cache.c:
  base: the closed dial gives NULL, the next call dials again (a down mark needs 4 such, EFS_NODE_DOWN_FAILS);
  head: the closed dial sets the full state, every call without a held conn gets NULL, undialled, until the
        background probe is answered (one a second), 1000 ms here.
EXPECT in both: each call, and the next one at once, succeeds; head within the pauses of 1550 ms."""
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile

root = pathlib.Path(__file__).resolve().parents[1]
src = (root / 'src/client/inode_rpc.c').read_text()


def fn(start, after=0):
    i = src.index(start, src.index(start) + 1 if after else 0)
    return src[i:src.index('\n}\n', i) + 3]


walk = src[src.index("/* First live voter of the shard's group, not `skip`"):
           src.index('static struct efs_conn *rpc_owner_conn_shard(')]
hint = src[src.index('static struct efs_conn *rpc_owner_conn_shard('):
           src.index('static int rpc_writer_retry_pause(unsigned attempt);')]
nc = (root / 'src/client/node_cache.c').read_text()
a = nc.index('efs_node_id_t efs_client_hold_members(')
hold = nc[a:nc.index('\n}\n', a) + 3]
paced = fn('static struct efs_conn *rpc_paced_conn(') if 'static struct efs_conn *rpc_paced_conn(' in src else ''

code = r'''
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include "metadata_read_route.h"
#include "efs/busy_pace.h"
#include <assert.h>
#define efs_wait_scope_end_ms() ((uint64_t)0) /* no wait scope here */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
struct efs_conn { unsigned node; };
static struct efs_conn conns[8];
static struct { uint32_t node_count; struct { efs_node_id_t id; } nodes[3]; } g_client;
static int down[8];
static unsigned armed;
static void node_keep_after_mark(efs_node_id_t n) { armed |= 1u << n; }
static unsigned released;
static struct efs_meta_read_routes g_read_routes = {.mu = PTHREAD_MUTEX_INITIALIZER};
static uint64_t now = 1000, full_until[8];
static int closes[8], head_model;
static unsigned dials, pauses;
static int flap; /* every conn got is lost on receive, and the voter closes its next 3 dials */
static unsigned g_group_leader[2];
static int fake_sleep(unsigned us) { now += us / 1000; pauses++; return 0; }
#define usleep fake_sleep
uint64_t efs_wait_now_ms(void) { return now; }
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
int efs_client_rpc_past_deadline(void) { return 0; }
static int efs_client_node_is_down(efs_node_id_t n) { return down[n]; }
#define efs_client_node_avoid efs_client_node_is_down
static int64_t monotonic_ms(void) { return (int64_t)now; }
static __attribute__((unused)) int full_unheld_model(efs_node_id_t n) { return head_model && now < full_until[n]; }
#define efs_client_node_full_unheld full_unheld_model
static struct efs_conn *efs_client_conn_get(efs_node_id_t n)
{
    if (head_model && now < full_until[n]) return NULL; /* not dialled */
    dials++;
    if (closes[n]) { closes[n]--; if (head_model) full_until[n] = now + 1000; return NULL; }
    conns[n].node = n;
    return &conns[n];
}
static void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; }
static void efs_client_conn_release(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; released++; }
static void efs_client_conn_await_reply(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; }
static void efs_client_node_note_fail(efs_node_id_t n) { (void)n; }
static efs_node_id_t rpc_leader_of(uint8_t g) { return (efs_node_id_t)g_group_leader[g >> 1]; }
void (*efs_client_leader_moved)(void);
/* DELEGATION_NEXT: who was asked, and whom each member names as leader (raft id) in its successful answer. */
static unsigned asked, last_asked;
static int names[8], refuses[8];
/* the watcher's park: park_at is the client's own; the pool's count and the gen sent are modelled */
static pthread_mutex_t parked_mu = PTHREAD_MUTEX_INITIALIZER;
static efs_node_id_t parked[2];
static int unparked;
static unsigned sent_gen;
static int counted_in_call;
static int may_park, park_count, lose_next; /* the real count: test_node_waiter_cut.py dial_only */
int efs_client_conn_park_take(efs_node_id_t n) { (void)n; park_count += may_park; return may_park; }
void efs_client_conn_park_give(efs_node_id_t n) { (void)n; park_count--; }
static int rpc_mkfs_exchange(efs_node_id_t nid, struct efs_conn *c, const void *p, uint32_t n, uint8_t *type,
                             void **reply, uint32_t *len)
{
    (void)c; (void)n;
    counted_in_call = park_count;
    sent_gen = ((const uint8_t *)p)[45]; /* the request's gen, low byte: 0 with no file asks to park */
    struct efs_msg_raft_mkfs_reply *r = calloc(1, sizeof(*r));
    r->rc = refuses[nid] ? EFS_ERR_NOT_PRIMARY : EFS_OK;
    r->leader_hint = names[nid];
    asked++, last_asked = nid;
    if (lose_next) { lose_next = 0; free(r); return -1; }
    *type = EFS_MSG_RAFT_MKFS_REPLY, *reply = r, *len = sizeof(*r);
    return 0;
}
static struct efs_conn *rpc_primary_conn(efs_node_id_t *n) { (void)n; return NULL; }
static int rpc_prof_enabled(void) { return 0; }
static unsigned long long rpc_prof_now_us(void) { return 0; }
static void rpc_prof_add(int t, unsigned long long a, unsigned long long b, unsigned long long c, unsigned long long d)
{ (void)t; (void)a; (void)b; (void)c; (void)d; }
void efs_readdir_trace(const char *who, uint32_t peer, uint64_t parent,
                       uint32_t max_ents, uint32_t after_src,
                       const char *after_name, int rc,
                       const struct efs_msg_inode_readdir_reply *r)
{ }
static void vic_mut(efs_ino_t i) { (void)i; }
static int rpc_status_to_efs(uint8_t s) { return s ? EFS_ERR_IO : EFS_OK; }
static uint8_t sent;
static struct efs_msg_inode_readdir sent_readdir;
static struct efs_msg_inode_writer_view sent_view;
int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *p, uint32_t n)
{
    (void)c; sent = type;
    if (type == EFS_MSG_INODE_READDIR) memcpy(&sent_readdir, p, n);
    else memcpy(&sent_view, p, n);
    return 0;
}
/* A reply the real validators accept is more than this unit is about: any well-typed receive stands for
 * success, so the calls end at their validator with PROTO; reaching it is what is counted. */
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *type, void **payload, uint32_t *len)
{
    (void)c; *type = 0;
    if (flap) { for (int i = 1; i <= 3; i++) closes[i] = 3; *payload = NULL; *len = 0; return -1; }
    *payload = calloc(1, 1); *len = 1;
    return 0;
}
''' + fn('static void rpc_note_leader(') + fn('static uint32_t raft_group_voters(') + src[src.index('#define RPC_BUSY_MOVE_N'):src.index('\n}', src.index('static void rpc_note_ok('))+3] + walk + hint + r'''
static int rpc_writer_retry_pause(unsigned attempt);
''' + fn('static void rpc_forget_leader(') + fn('static void rpc_retry_peer(') + fn('static int rpc_hintless_refused(') \
    + fn('static int rpc_writer_retry_pause(', 1) + paced + fn('int efs_client_rpc_readdir_cur(') \
    + fn('int efs_client_rpc_writer_view(') + fn('static int park_at(') + fn('static int delegation_query(') + hold + r'''
static void arm(void) { memset(full_until, 0, sizeof(full_until)); for (int i = 1; i <= 3; i++) closes[i] = 1; dials = pauses = 0; now = 1000; }
int main(void)
{
    g_client.node_count = 3;
    int bad = 0;
    for (head_model = 0; head_model < 2; head_model++) {
        const char *tree = head_model ? "head" : "base";
        for (int which = 0; which < 2; which++) {
            arm();
            for (int call = 1; call <= 2; call++) {
                uint64_t t0 = now;
                uint32_t count = 10;
                struct efs_msg_inode_writer_view_reply view;
                int rc = which ? efs_client_rpc_writer_view(7, 1, 0, &view)
                               : efs_client_rpc_readdir_cur(1, 7, NULL, &count, NULL, NULL, NULL);
                /* PROTO: a member was reached and its (stub) reply refused */
                printf("K387 oneshot %s %s call %d: %s after %llu ms, %u dials, %u pauses\n", tree,
                       which ? "writer_view" : "readdir_cur", call, rc == EFS_ERR_PROTO ? "reached a member" :
                       rc == EFS_ERR_NET ? "NET" : "other", (unsigned long long)(now - t0), dials, pauses);
                if (head_model && (rc != EFS_ERR_PROTO || now - t0 > 1600)) bad++;
                if (!head_model && call == 2 && rc != EFS_ERR_PROTO) bad++;
            }
        }
    }
    /* a state that lasts (head model): every voter closes every dial, then only the hinted one does */
    head_model = 1;
    for (int which = 0; which < 2; which++) {
        arm();
        for (int i = 1; i <= 3; i++) closes[i] = 1000;
        uint32_t count = 10;
        struct efs_msg_inode_writer_view_reply view;
        uint64_t t0 = now;
        int rc = which ? efs_client_rpc_writer_view(7, 1, 0, &view)
                       : efs_client_rpc_readdir_cur(1, 7, NULL, &count, NULL, NULL, NULL);
        printf("K387 oneshot head %s, every voter full for good: %s after %llu ms, %u pauses\n",
               which ? "writer_view" : "readdir_cur", rc == EFS_ERR_NET ? "NET" : "other", (unsigned long long)(now - t0), pauses);
        if (rc != EFS_ERR_NET || now - t0 > 10000) bad++;
    }
    /* a conn got and lost must not start the pauses again: one call, one series of 15 (no deadline set) */
    for (int which = 0; which < 2; which++) {
        arm();
        flap = 1;
        for (int i = 1; i <= 3; i++) closes[i] = 3;
        uint32_t count = 10;
        struct efs_msg_inode_writer_view_reply view;
        uint64_t t0 = now;
        int rc = which ? efs_client_rpc_writer_view(7, 1, 0, &view)
                       : efs_client_rpc_readdir_cur(1, 7, NULL, &count, NULL, NULL, NULL);
        flap = 0;
        printf("K387 oneshot head %s, conns got and lost: %s after %llu ms, %u pauses\n",
               which ? "writer_view" : "readdir_cur", rc == EFS_ERR_NET || rc == EFS_ERR_BUSY ? "gave up" : "other",
               (unsigned long long)(now - t0), pauses);
        if (pauses > 15) bad++;
    }
    arm();
    memset(closes, 0, sizeof(closes));
    closes[2] = 1000;
    efs_node_id_t target = 2, nid = 0;
    uint64_t t0 = now;
    struct efs_conn *conn = rpc_paced_conn(0, &target, 0, &nid, &(unsigned){0});
    printf("K387 oneshot head hinted member full for good, the others not: %s %u after %llu ms\n",
           conn ? "a conn to member" : "NULL", conn ? nid : 0, (unsigned long long)(now - t0));
    if (!conn || nid == 2 || now - t0 > 100) bad++;
    /* K387: the watcher's query. Member 1 (raft id 0) led and handed over to member 2; then an old name, two
     * followers naming each other, and a name that is no voter. One exchange a call throughout. */
    memset(closes, 0, sizeof(closes));
    memset(full_until, 0, sizeof(full_until));
    static const struct { const char *what; unsigned cached; int n1, n2, n3; unsigned q1, q2, q3; } dq[] = {
        {"member 1 handed over", 1, 1, 1, 1, 1, 2, 2},
        {"no leader noted", 0, 1, 1, 1, 1, 2, 2},
        {"an old name, then the leader", 0, 2, 1, 1, 1, 3, 2},
        {"two followers naming each other", 0, 2, 1, 0, 1, 3, 1},
        {"names no voter, or none", 0, -1, 1, 1, 1, 1, 1},
        {"names a member outside the group", 0, 7, 1, 1, 1, 1, 1},
    };
    for (unsigned t = 0; t < sizeof(dq) / sizeof(dq[0]); t++) {
        g_group_leader[efs_raft_shard_group(0) >> 1] = dq[t].cached;
        names[1] = dq[t].n1, names[2] = dq[t].n2, names[3] = dq[t].n3;
        struct efs_opid id = {.session_epoch = 1};
        struct efs_msg_raft_mkfs_reply rep;
        unsigned got[3], before = asked;
        for (int i = 0; i < 3; i++) {
            int rc = delegation_query(0, EFS_MD_REQ_DELEGATION_NEXT, 0, 0, &id, &rep, NULL);
            got[i] = rc == EFS_OK ? last_asked : 0;
        }
        printf("K387 watcher, %s: asked %u %u %u, %u exchanges\n", dq[t].what, got[0], got[1], got[2], asked - before);
        if (got[0] != dq[t].q1 || got[1] != dq[t].q2 || got[2] != dq[t].q3 || asked - before != 3) bad++;
    }
    /* The start's rule: a conn to every member that is not down, asked again while one refuses. */
    for (int i = 0; i < 3; i++) g_client.nodes[i].id = (efs_node_id_t)(i + 1);
    static const struct { const char *what; int c2, down3; unsigned want, rel; } st[] = {
        {"all accept", 0, 0, 0, 3}, {"member 2 closes two dials", 2, 0, 0, 3},
        {"member 2 closes every dial", 1000, 0, 2, 1}, {"member 3 is down", 0, 1, 0, 2},
    };
    for (unsigned t = 0; t < sizeof(st) / sizeof(st[0]); t++) {
        memset(closes, 0, sizeof(closes));
        memset(full_until, 0, sizeof(full_until));
        closes[2] = st[t].c2, down[3] = st[t].down3, released = 0, armed = 0;
        uint64_t s0 = now;
        unsigned got = (unsigned)efs_client_hold_members(now + 35000);
        printf("K387 start, %s: returns %u, %u held, after %llu ms\n", st[t].what, got, released,
               (unsigned long long)(now - s0));
        if (got != st[t].want || released != st[t].rel || armed != (st[t].down3 ? 1u << 3 : 0u) || (got && now - s0 < 35000)) bad++;
    }
    memset(closes, 0, sizeof(closes));
    down[3] = 0;
    /* A wrongly noted member that refuses: one refused exchange, then the member it names. */
    g_group_leader[efs_raft_shard_group(0) >> 1] = 3;
    names[2] = 1, names[3] = 1, refuses[3] = 1;
    struct efs_opid rid = {.session_epoch = 1};
    struct efs_msg_raft_mkfs_reply rr;
    unsigned before = asked;
    int rc3 = delegation_query(0, EFS_MD_REQ_DELEGATION_NEXT, 0, 0, &rid, &rr, NULL);
    printf("K387 watcher, a noted member refuses: rc %d, %u exchanges, last asked %u\n", rc3, asked - before, last_asked);
    if (rc3 != EFS_OK || asked - before != 2 || last_asked != 2) bad++;
    /* The watcher asks without parking where it may not park, and gives its count back on every way out. */
    memset(refuses, 0, sizeof(refuses)), names[1] = 0;
    static const struct { const char *what; int may, lost; unsigned ino, gen, sends, unparked_says, counted; } pk[] = {
        {"may park", 1, 0, 0, 0, 0, 0, 1},
        {"may not park", 0, 0, 0, 0, 1, 1, 0},
        {"walking events", 0, 0, 5, 7, 7, 0, 0},
        {"the exchange is lost while parked", 1, 1, 0, 0, 0, 0, 1},
    };
    for (unsigned t = 0; t < sizeof(pk) / sizeof(pk[0]); t++) {
        g_group_leader[efs_raft_shard_group(1) >> 1] = 1;
        may_park = pk[t].may, lose_next = pk[t].lost, park_count = 0;
        struct efs_opid id = {.session_epoch = 1};
        struct efs_msg_raft_mkfs_reply rep;
        int unparked = -1, before_ask = asked;
        (void)delegation_query(1, EFS_MD_REQ_DELEGATION_NEXT, pk[t].ino, pk[t].gen, &id, &rep, &unparked);
        printf("K387 park, %s: sent gen %u, unparked %d, counted while asking %d, after %d, %u exchanges\n", pk[t].what,
               sent_gen, unparked, counted_in_call, park_count, asked - before_ask);
        if (park_count || unparked != (int)pk[t].unparked_says || rep.term) bad++;
        if (!pk[t].lost && (sent_gen != pk[t].sends || counted_in_call != (int)pk[t].counted)) bad++;
        if (pk[t].lost && asked - before_ask < 2) bad++;
    }
    fflush(stdout);
    assert(!bad && "head fails where base reaches a member");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k387-oneshot-') as d:
    p = pathlib.Path(d) / 't.c'
    p.write_text(code)
    x = str(p.with_suffix(''))
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + shlex.split(os.environ.get('EFS_TEST_CFLAGS', '')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-unused-parameter', '-I' + str(root / 'include'),
                    '-I' + str(root / 'src/client'), str(p), '-pthread', '-o', x], check=True)
    r = subprocess.run([x], timeout=30)
    sys.exit(1 if r.returncode else 0)

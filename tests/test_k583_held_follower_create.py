#!/usr/bin/env python3
"""K583: two followers that hold their applies must not forward a retained CREATE to each other.

A follower whose apply is held cannot serve the parent read in time and gets NOT_PRIMARY with the leader's id.
server_raft_host_create_retained forwarded the request to a peer it picked, the other held follower, which forwarded it
back, until the client gave up (30 s, EIO). This cuts the real function and its forward out of raft_host.c and runs
them as three members with a virtual clock (a held follower costs 400 ms a visit):
  A  the parent read is refused by the held apply: the answer names the leader, the client gets OK after one read wait;
  B  the same refusal comes from the directory read (an intent's coordinator, apply held): the same answer;
  C  a member that does not host the coordinator's group still forwards;
  D  a held member that hosts only the parent's group names that group's leader."""
import os, re, shlex, subprocess, tempfile
from pathlib import Path
import csrc
root = Path(__file__).resolve().parents[1]
text = csrc.module('raft_host')


def cut(pattern):
    m = re.search(pattern, text, re.M)
    if not m:
        raise SystemExit('K583 test: cannot find ' + pattern)
    return text[m.start():text.index('\n}', m.end()) + 2]


# the hop bound, as raft_host.c has it
_i = text.find('static __thread int host_from_member;')
# source without the bound: the mark exists, nothing reads it, so the cases run and show the 30 s
HOP = text[_i:text.index('\n}', text.index('static int host_no_second_hop(', _i)) + 2] if _i >= 0 else 'static __thread int host_from_member;\n'
HOP += '\nstatic __thread __attribute__((unused)) int host_request_unhosted; /* K590: the sliced forward clears it */\n'
HOP += 'static __thread __attribute__((unused)) int host_request_proposed; /* K664: the sliced forward sets it */\n'

HARNESS = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include "efs/opid.h"
#include "efs/session.h"
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
struct efs_kv;
struct efs_raft_host { int running, n, raft_id; struct efs_kv *kv; };
#define host_accepting(h) ((h)->running)
#define efs_telemetry_log(...) ((void)0)
#define LEADER 2
static struct efs_raft_host members[3] = {{1, 3, 0, 0}, {1, 3, 1, 0}, {1, 3, 2, 0}};
static struct efs_raft_host *g_host;
static int now_ms, coord_held, unhosted, forwards, one_group, parent_hint = LEADER;
static int crossed; /* member 0 leads the parent's group and is behind in the other, member 2 the reverse; 1 is current */
static int crossed; /* member 0 leads the parent's group and is behind in the other, member 2 the reverse; 1 is current */
static int held(struct efs_raft_host *h) { return !crossed && h->raft_id != LEADER; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { return !((unhosted || one_group) && h->raft_id == 0 && g == 2); }
static uint8_t efs_raft_shard_group(uint32_t s) { (void)s; return 0; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint)
{
    (void)g; *hint = parent_hint;
    if (crossed) { *hint = 0; if (h->raft_id != 2) return EFS_OK; now_ms += 400; return EFS_ERR_NOT_PRIMARY; }
    if (!held(h)) return EFS_OK;
    now_ms += 400;
    return coord_held || unhosted ? EFS_OK : EFS_ERR_NOT_PRIMARY;
}
static int host_get_dir_row(struct efs_raft_host *h, efs_ino_t ino, uint8_t *cov, struct efs_meta_row *row)
{
    (void)ino; (void)cov; memset(row, 0, sizeof(*row)); row->mode = S_IFDIR | 0755;
    if (crossed) { if (h->raft_id != 0) return EFS_OK; now_ms += 400; return EFS_ERR_NOT_PRIMARY; }
    return held(h) && (coord_held || unhosted) ? EFS_ERR_NOT_PRIMARY : EFS_OK;
}
uint32_t efs_kv_dentry_shard(efs_ino_t p, const char *n, uint8_t l) { (void)p; (void)n; (void)l; return 3; }
int efs_opid_req_valid(const struct efs_opid_req *q) { return q->id.seq != 0; }
static void host_need_both(uint8_t *need) { need[0] = 0; need[1] = 2; }
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
static int host_namespace_leader_hint(struct efs_raft_host *h, uint8_t g)
{ (void)g; return !crossed && parent_hint == LEADER && h->raft_id != LEADER ? LEADER : -1; } /* one member leads both */
static int host_pick_peer(struct efs_raft_host *h, const uint8_t *g, int ng, int skip)
{
    (void)g; (void)ng;
    for (int i = 0; i < 3; i++) if (i != h->raft_id && i != skip) return i; /* as seen: the two held ones */
    return -1;
}
''' + HOP + r'''
void server_raft_host_create_retained(const struct efs_msg_create_retained *request,
                                      struct efs_msg_create_retained_reply *out);
static int host_inode_rpc_peer(struct efs_raft_host *h, int peer, int type, const void *req, size_t len, int rtype,
                               void *out, size_t olen)
{
    (void)type; (void)len; (void)rtype; (void)olen;
    if (now_ms >= 30000) return -1; /* the client's deadline: no answer */
    forwards++;
    g_host = &members[peer];
    int was = host_from_member; host_from_member = 1;
    server_raft_host_create_retained(req, out);
    host_from_member = was; g_host = h;
    return 0;
}
static int host_leader_cover_pick(struct efs_raft_host *h, uint8_t g, const uint8_t *need, int n)
{ (void)g; (void)need; (void)n; return held(h) ? LEADER : -1; }
static int host_retained_create_proof(struct efs_raft_host *h, const struct efs_msg_create_retained *r,
                                      struct efs_msg_create_retained_reply *out, int *hint, uint8_t *cov)
{ (void)h; (void)r; (void)out; (void)hint; (void)cov; return EFS_ERR_BUSY; }
static void host_create(efs_ino_t p, const char *n, uint32_t m, uint32_t u, uint32_t g, uint32_t f, uint64_t o,
                        const struct efs_opid_req *q, uint32_t es, int pr, uint8_t cov,
                        struct efs_msg_inode_reply *out, uint8_t *settled)
{ (void)p; (void)n; (void)m; (void)u; (void)g; (void)f; (void)o; (void)q; (void)es; (void)pr; (void)cov; (void)settled;
  out->status = EFS_INODE_RPC_OK; }
static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int hint)
{
    out->status = rc == EFS_OK ? EFS_INODE_RPC_OK : rc == EFS_ERR_NOT_PRIMARY ? EFS_INODE_RPC_NOT_PRIMARY : EFS_INODE_RPC_ERROR;
    out->primary_id = hint >= 0 ? (efs_node_id_t)(hint + 1) : 0;
}
static int host_create_refuse(struct efs_raft_host *h, uint32_t s, const struct efs_opid_req *q, int v, int *hint)
{ (void)h; (void)s; (void)q; (void)hint; return v; }
''' + cut(r'^static void host_retained_create_forward\(') + '\n' + cut(r'^void server_raft_host_create_retained\(') + r'''
/* The client: asks member 1, follows a named leader, gives up at 30 s. */
static int first;
static int ask(struct efs_msg_create_retained_reply *out)
{
    struct efs_msg_create_retained req;
    memset(&req, 0, sizeof(req));
    req.create.parent = 77; strcpy(req.create.name, "t"); req.create.mode = S_IFREG | 0644;
    req.create.flags = EFS_CREATE_F_PENDING;
    req.q.id.seq = 5; req.q.id.session_epoch = 1; req.q.ack = 4; req.routed = 1; req.shard = 3;
    now_ms = forwards = 0;
    for (int to = first; now_ms < 30000; ) {
        g_host = &members[to];
        server_raft_host_create_retained(&req, out);
        if (out->rpc.status != EFS_INODE_RPC_NOT_PRIMARY) break;
        to = out->rpc.primary_id ? (int)out->rpc.primary_id - 1 : (to + 1) % 3;
    }
    return out->rpc.status == EFS_INODE_RPC_OK;
}
int main(void)
{
    struct efs_msg_create_retained_reply out;
    int bad = 0, ok;
    ok = ask(&out);
    printf("A parent read held: ok=%d ms=%d forwards=%d\n", ok, now_ms, forwards); bad |= !ok || now_ms > 400 || forwards;
    coord_held = 1; ok = ask(&out);
    printf("B directory read held: ok=%d ms=%d forwards=%d\n", ok, now_ms, forwards); bad |= !ok || now_ms > 400 || forwards;
    coord_held = 0; unhosted = 1; ok = ask(&out);
    printf("C coordinator group not hosted: forwards=%d\n", forwards); bad |= !forwards;
    unhosted = 0; one_group = 1; ok = ask(&out);
    printf("D parent read held, one group hosted: ok=%d forwards=%d\n", ok, forwards); bad |= !ok || forwards;
    one_group = 0; coord_held = 1; parent_hint = 1; ok = ask(&out);
    printf("E groups led apart, directory read held: ok=%d ms=%d forwards=%d\n", ok, now_ms, forwards); bad |= !ok || now_ms > 800 || forwards > 2;
    coord_held = 0; parent_hint = LEADER; crossed = 1;
    for (first = 0; first < 3; first += 2) {
        ok = ask(&out);
        printf("F leaders crossed, via member %d: ok=%d ms=%d forwards=%d\n", first, ok, now_ms, forwards); bad |= !ok || now_ms > 800;
    }
    puts(bad ? "FAIL" : "PASS");
    return bad;
}
'''

# The same for stat() and lookup, with the two groups led by different members (member 0 leads group 0, member 2
# leads group 2). Member 0 is behind in group 2, member 1 in group 2 or in both. Member 2 can serve. The client follows
# a named leader and moves on when none is named.
READS = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
struct efs_kv;
struct server_stub { int id; };
struct efs_raft_host { int running, n, raft_id; struct efs_kv *kv; struct server_stub *s; int gv; };
struct host_view { int has; uint64_t applied; };
struct host_txn_read_context { struct efs_raft_host *host; int unhosted_coordinator; uint8_t covered; int coord_leader; };
static struct efs_raft_host members[3] = {{1, 3, 0}, {1, 3, 1}, {1, 3, 2}};
static struct efs_raft_host *g_host;
static int now_ms, forwards;
static __thread uint8_t t_lookup_group; static __thread uint64_t t_lookup_applied; static __thread int t_lookup_replaced;
static struct { uint64_t ga_fwd, lk_fwd, lk_total, lk_ri_parent, lk_kv, lk_lanes, lk_getattr; } g_read_prof;
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
#define host_accepting(h) ((h)->running)
#define read_prof_on() 0
#define read_prof_add(a, b) ((void)0)
#define read_prof_tick() ((void)0)
#define now_us_() 0ull
#define host_view_get(a, g, v) ((v)->has = 0)
#define host_uncached(h, i, g) ((void)(g), 0)
#define host_uncached_same(h, i, g, u) 0
#define stat_to_inode(a, b) ((void)0)
static int crossed; /* 1: member 1 current; 2: member 2 current, the forward tries the other leader first */
static int leader(int g) { return g == 0 ? 0 : crossed == 2 ? 1 : 2; }
static int both; /* 1: member 1 is behind in group 0 too */
static int behind(int m, int g) { if (crossed) return (m == 0 && g == 2) || (m == leader(2) && g == 0);
    return (m == 1 && (both || g == 2)) || (m == 0 && g == 2); }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static void host_need_both(uint8_t *n) { n[0] = 0; n[1] = 2; }
static uint8_t efs_raft_shard_group(uint32_t s) { return (uint8_t)s; }
uint32_t efs_kv_dentry_shard(efs_ino_t p, const char *n, uint8_t l) { (void)p; (void)n; (void)l; return 0; }
static int host_namespace_leader_hint(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return -1; } /* split */
static int host_local_leader(struct efs_raft_host *h, uint8_t g) { (void)h; return leader(g); }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint)
{
    *hint = leader(g);
    if (!behind(h->raft_id, g)) return EFS_OK;
    now_ms += 400; return EFS_ERR_NOT_PRIMARY;
}
static int host_read_inode_lanes_mask(struct efs_raft_host *h, efs_ino_t i, int *hint, uint8_t *cov)
{
    (void)i;
    for (uint8_t g = 0; g <= 2; g += 2) {
        if (*cov & (1u << g)) continue;
        int rc = host_read_index(h, g, hint);
        if (rc != EFS_OK) return rc;
        *cov |= (uint8_t)(1u << g);
    }
    return EFS_OK;
}
#define host_read_inode_lanes_reuse(h, i, hint, cov) host_read_inode_lanes_mask(h, i, hint, cov)
static int host_read_inode_lanes_covered(struct efs_raft_host *h, efs_ino_t i, int *hint, uint8_t cov)
{ return host_read_inode_lanes_mask(h, i, hint, &cov); }
static uint8_t host_lookup_plan_group(struct efs_raft_host *h, efs_ino_t p, const char *n, uint8_t pg)
{ (void)h; (void)p; (void)n; return pg; }
#define host_read_index_pair(h, a, b, hint) host_read_index(h, a, hint)
#define host_wait_applied(h, g, i, x) EFS_OK
static int host_txn_read_coord(void *u, const struct efs_txid *t, uint32_t s, int *d) { (void)u; (void)t; (void)s; (void)d; return EFS_OK; }
/* No store revision in this fixture. The parent must be read again. */
#define efs_kv_lsm_ino_revision(k,i) 0
#define efs_txn_key_exclusive(k,key,n) ((void)(key),(void)(n),EFS_ERR_BUSY)
#define efs_meta_apply_lookup_row_tx(k,p,n,c,u,d) efs_meta_apply_lookup_tx(k,(p)->ino,n,c,u,d)
#define efs_meta_apply_getattr_cached(kv, i, r, c, u, st, rev, ep) ((void)(st), EFS_OK)
#define efs_meta_apply_get_inode_tx(kv, i, c, u, row) ((row)->layout = EFS_META_LAYOUT_LOCAL, EFS_OK)
#define efs_meta_apply_lookup_tx(kv, p, n, c, u, d) ((d)->ino = 9, EFS_OK)
#define efs_meta_apply_getattr_rev(kv, i, c, u, st, rev, ep) ((void)(st), EFS_OK)
static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int hint)
{
    out->status = rc == EFS_OK ? EFS_INODE_RPC_OK : EFS_INODE_RPC_NOT_PRIMARY;
    out->primary_id = hint >= 0 ? (unsigned)hint + 1 : 0;
}
static int host_pick_peer(struct efs_raft_host *h, const uint8_t *g, int ng, int skip)
{
    (void)g; (void)ng;
    for (int i = 0; i < 3; i++) if (i != h->raft_id && i != skip) return i;
    return -1;
}
static void host_fwd_leader_note(uint8_t g, int r) { (void)g; (void)r; }
''' + HOP + r'''
union any { struct efs_msg_inode_lookup_reply l; struct efs_msg_inode_readlink_reply k; struct efs_msg_inode_lookup_path_reply p; };
#define EFS_ROOT_INO 1
#define efs_meta_apply_get_inode(kv, i, row) ((row)->mode = S_IFDIR, (row)->layout = EFS_META_LAYOUT_LOCAL, EFS_OK)
#define efs_meta_apply_getattr(kv, i, c, u, st) ((void)(st), EFS_OK)
#define efs_meta_apply_readlink_tx(kv, i, c, u, t, len) (*(len) = 0, EFS_OK)
#define host_txn_coord NULL
typedef void (*serve)(union any *);
static serve g_serve;
static void on(int peer, union any *r)
{
    struct efs_raft_host *was = g_host;
    g_host = &members[peer]; g_serve(r); g_host = was;
}
static int host_inode_rpc_peer(struct efs_raft_host *h, int peer, int type, const void *req, uint32_t len, int rtype,
                               void *out, uint32_t olen)
{
    (void)h; (void)type; (void)req; (void)len; (void)rtype;
    union any r;
    if (now_ms >= 30000 || ++forwards > 100) return -1; /* the client's deadline: no answer */
    int from = host_from_member; host_from_member = 1;
    on(peer, &r);
    host_from_member = from;
    memcpy(out, &r, olen);
    return 0;
}
'''

READS_MAIN = r'''
static void serve_stat(union any *r) { server_raft_host_getattr(7, &r->l.rpc); }
static void serve_lookup(union any *r) { host_lookup_once(1, "n", &r->l); }
static void serve_readlink(union any *r) { server_raft_host_readlink(7, &r->k); }
static void serve_path(union any *r) { server_raft_host_lookup_path(1, "n", &r->p); }
static const serve ops[] = {serve_stat, serve_lookup, serve_readlink, serve_path};
static const char *const names[] = {"stat", "lookup", "readlink", "path lookup"};
int main(void)
{
    int bad = 0;
    for (both = 0; both < 2; both++)
    for (int op = 0; op < 4; op++)
        for (int first = 0; first < 2; first++) {
            union any r;
            int at = first, tries = 0;
            g_serve = ops[op];
            now_ms = forwards = 0;
            do {
                on(at, &r);
                at = r.l.rpc.primary_id ? (int)r.l.rpc.primary_id - 1 : at == 0; /* as raft_voter_conn_skip: the lowest id but the refuser */
            } while (r.l.rpc.status != EFS_INODE_RPC_OK && ++tries < 16 && now_ms < 30000);
            int ok = r.l.rpc.status == EFS_INODE_RPC_OK;
            printf("%s via member %d, member 1 behind in %s: ok=%d ms=%d forwards=%d\n", names[op], first, both ? "both groups" : "group 2", ok, now_ms, forwards);
            bad |= !ok || now_ms > 800 || forwards > 2;
        }
    crossed = 1;
    for (int op = 0; op < 4; op++)
        for (int first = 0; first < 3; first += 2) {
            union any r;
            int at = first, tries = 0;
            g_serve = ops[op];
            now_ms = forwards = 0;
            do {
                on(at, &r);
                at = r.l.rpc.primary_id ? (int)r.l.rpc.primary_id - 1 : at == 0; /* as raft_voter_conn_skip: the lowest id but the refuser */
            } while (r.l.rpc.status != EFS_INODE_RPC_OK && ++tries < 100 && now_ms < 30000);
            printf("%s via member %d, leaders crossed: ok=%d ms=%d forwards=%d\n", names[op], first,
                   r.l.rpc.status == EFS_INODE_RPC_OK, now_ms, forwards);
            bad |= r.l.rpc.status != EFS_INODE_RPC_OK || now_ms > 800;
        }
    crossed = 2;
    for (int op = 0; op < 4; op++)
        for (int first = 0; first < 2; first++) {
            union any r;
            int at = first, tries = 0;
            g_serve = ops[op];
            now_ms = forwards = 0;
            do {
                on(at, &r);
                at = r.l.rpc.primary_id ? (int)r.l.rpc.primary_id - 1 : at == 0;
            } while (r.l.rpc.status != EFS_INODE_RPC_OK && ++tries < 100 && now_ms < 30000);
            printf("%s via member %d, crossed leaders tried first: ok=%d ms=%d forwards=%d\n", names[op], first,
                   r.l.rpc.status == EFS_INODE_RPC_OK, now_ms, forwards);
            bad |= r.l.rpc.status != EFS_INODE_RPC_OK || now_ms > 800;
        }
    puts(bad ? "FAIL" : "PASS");
    return bad;
}
'''
READS += cut(r'^static void host_inode_forward\(') + cut(r'^static void host_fwd_getattr\(')
READS += cut(r'^static void host_fwd_lookup\(')
READS += cut(r'^static void host_fwd_lookup_path\(')
READS += cut(r'^static void host_fwd_readlink\(')
READS += cut(r'^void server_raft_host_getattr\(') + cut(r'^static void host_lookup_once\(') + cut(r'^void server_raft_host_readlink\(') + cut(r'^void server_raft_host_lookup_path\(') + READS_MAIN


cc = shlex.split(os.environ.get('CC', 'cc'))
failed = 0
with tempfile.TemporaryDirectory(prefix='efs-k583-') as t:
    for name, code in (('create', HARNESS), ('reads', READS)):
        f = Path(t) / (name + '.c')
        f.write_text(code)
        subprocess.run(cc + ['-std=gnu11', '-O1', '-Wall', '-I' + str(root / 'include'),
                             '-I' + str(root / 'src/server'), str(f), '-o', str(f.with_suffix(''))], check=True)
        r = subprocess.run([str(f.with_suffix(''))], capture_output=True, text=True, timeout=60)
        print(r.stdout.strip() or r.stderr.strip())
        failed |= r.returncode != 0
raise SystemExit(failed)

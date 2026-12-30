#!/usr/bin/env python3
"""K161: a retained CREATE must read its parent through the intent-resolving reader.

A directory made a moment ago by a cross-group MKDIR can still be a PREPAREd intent on the parent's group when
the next CREATE inside it arrives. The plain row read (efs_meta_apply_get_inode) does not see an intent, so
server_raft_host_create_retained answered NOT_FOUND for a directory whose mkdir had succeeded (the
application's ENOENT on open(d/t, O_CREAT) right after mkdir(d)). This test cuts the real function out of
raft_host.c and runs it where the plain read misses and the transactional read finds the directory:
  A  the directory is only visible to the transactional read: the CREATE must be submitted;
  B  the transactional read says the directory is absent: NOT_FOUND stays the answer, nothing submitted;
  C  the intent's coordinator is on a group this replica does not host: the request is forwarded, never NOT_FOUND.
Two mutants of the source (plain read again; no forward on an unhosted coordinator) must make it fail.

Part 2 does the same for the shared reader of the other namespace handlers, host_get_dir_row (a directory that is only
an intent reads as present; an unhosted coordinator is NOT_PRIMARY, never absence; an absent row stays NOT_FOUND), with
two mutants, and Part 3 checks that mkdir, link, rename_at (the new parent) and readdir take their parent row from it."""
import os, re, shlex, subprocess, sys, tempfile
from pathlib import Path
import csrc
root = Path(__file__).resolve().parents[1]
text = csrc.module('raft_host')


def cut(pattern, source):
    m = re.search(pattern, source, re.M)
    if not m:
        raise SystemExit('K161 test: cannot find ' + pattern)
    return source[m.start():source.index('\n}', m.end()) + 2]


def struct(name, source):
    m = re.search(r'^struct ' + name + r' \{', source, re.M)
    return source[m.start():source.index('\n};', m.end()) + 4]


HARNESS = r'''
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include "efs/opid.h"
#include "efs/session.h"
#include "efs/txn.h"
#include "efs/kv_key.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
struct efs_kv;
struct efs_raft_host { int running; int n; struct efs_kv *kv; int raft_id; };
#define host_accepting(h) ((h)->running)
static struct efs_raft_host *g_host;
''' + struct('host_txn_read_context', text) + r'''
static int tx_rc, tx_unhosted, forwards, creates, tx_calls;
static uint8_t created_cov;
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out)
{ (void)kv; (void)ino; (void)out; return EFS_ERR_NOT_FOUND; }   /* a plain read does not see a PREPAREd intent */
int efs_meta_apply_get_inode_tx(struct efs_kv *kv, efs_ino_t ino, efs_txn_coord_fn coord, void *ctx, struct efs_meta_row *out)
{
    (void)kv; (void)ino; (void)coord; tx_calls++;
static int host_request_unhosted; /* raft_host.c's per-request flag (K590) */
    if (tx_unhosted) ((struct host_txn_read_context *)ctx)->unhosted_coordinator = 1;
    ((struct host_txn_read_context *)ctx)->covered |= 0x20;   /* the read's own authority */
    if (tx_rc == EFS_OK) { memset(out, 0, sizeof(*out)); out->mode = S_IFDIR | 0755; out->layout = EFS_META_LAYOUT_LOCAL; }
    return tx_rc;
}
static int host_txn_read_coord(void *u, const struct efs_txid *t, uint32_t s, int *d) { (void)u; (void)t; (void)s; (void)d; return EFS_OK; }
uint32_t efs_kv_dentry_shard(efs_ino_t p, const char *n, uint8_t layout) { (void)p; (void)n; (void)layout; return 3; }
static uint8_t efs_raft_shard_group(uint32_t s) { (void)s; return 0; }
static void host_need_both(uint8_t *need) { need[0] = 0; need[1] = 2; }
static void host_retained_create_forward(struct efs_raft_host *h, const struct efs_msg_create_retained *r,
                                         struct efs_msg_create_retained_reply *out, const uint8_t *g, int n)
{ (void)h; (void)r; (void)g; (void)n; forwards++; out->rpc.status = EFS_INODE_RPC_OK; }
static int host_leader_cover_pick(struct efs_raft_host *h, uint8_t g, const uint8_t *need, int n)
{ (void)h; (void)g; (void)need; (void)n; return -1; }
static int host_retained_create_proof(struct efs_raft_host *h, const struct efs_msg_create_retained *r,
                                      struct efs_msg_create_retained_reply *out, int *hint, uint8_t *cov)
{ (void)h; (void)r; (void)out; (void)hint; (void)cov; return EFS_ERR_BUSY; }
static void host_create(efs_ino_t p, const char *n, uint32_t m, uint32_t u, uint32_t g, uint32_t f, uint64_t o,
                        const struct efs_opid_req *q, uint32_t es, int pr, uint8_t cov,
                        struct efs_msg_inode_reply *out, uint8_t *settled)
{ (void)p; (void)n; (void)m; (void)u; (void)g; (void)f; (void)o; (void)q; (void)es; (void)pr; (void)settled;
  created_cov = cov; creates++; out->status = EFS_INODE_RPC_OK; }
static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int hint)
{ (void)hint; out->status = rc == EFS_OK ? EFS_INODE_RPC_OK : rc == EFS_ERR_NOT_FOUND ? EFS_INODE_RPC_NOT_FOUND : EFS_INODE_RPC_ERROR; }
int efs_opid_req_valid(const struct efs_opid_req *q) { return q->id.seq != 0; }
#define efs_telemetry_log(...) ((void)0)
static int host_create_refuse(struct efs_raft_host *h, uint32_t shard, const struct efs_opid_req *q, int verdict, int *hint)
{ (void)h; (void)shard; (void)q; (void)hint; return verdict; }
static int host_namespace_leader_hint(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return -1; } /* K583 */
''' + cut(r'^static int host_get_dir_row\(', text) + cut(r'^void server_raft_host_create_retained\(', text) + r'''
static int run(int rc, int unhosted, struct efs_msg_create_retained_reply *out)
{
    static struct efs_raft_host h = {.running = 1, .n = 3};
    struct efs_msg_create_retained req;
    memset(&req, 0, sizeof(req));
    g_host = &h; tx_rc = rc; tx_unhosted = unhosted; forwards = creates = 0;
    req.create.parent = 77; strcpy(req.create.name, "t"); req.create.mode = S_IFREG | 0644;
    req.create.flags = EFS_CREATE_F_PENDING;
    req.q.id.seq = 5; req.q.id.session_epoch = 1; req.q.ack = 4;
    req.routed = 1; req.shard = 3;
    server_raft_host_create_retained(&req, out);
    return 0;
}
int main(void)
{
    struct efs_msg_create_retained_reply out;
    run(EFS_OK, 0, &out);
    if (out.rpc.status != EFS_INODE_RPC_OK || creates != 1 || forwards != 0) { puts("A FAIL: directory visible only to the intent-resolving read was refused"); return 1; }
    run(EFS_ERR_NOT_FOUND, 0, &out);
    if (out.rpc.status != EFS_INODE_RPC_NOT_FOUND || creates != 0 || forwards != 0) { puts("B FAIL: absent directory must stay NOT_FOUND"); return 1; }
    run(EFS_ERR_IO, 1, &out);
    if (forwards != 1 || creates != 0 || out.rpc.status == EFS_INODE_RPC_NOT_FOUND) { puts("C FAIL: unhosted coordinator must forward"); return 1; }
    run(EFS_OK, 0, &out);
    if (!(created_cov & 0x20)) { puts("D FAIL: the parent read's coverage is dropped from the create"); return 1; }
    puts("K161 retained CREATE parent read: A B C D PASS");
    return 0;
}
'''

cc = shlex.split(os.environ.get('CC', 'cc'))
flags = ['-std=gnu11', '-O1', '-Wall', '-Wextra', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/server')]


def run(source, d, name):
    f = d / (name + '.c')
    f.write_text(source)
    subprocess.run(cc + flags + [str(f), '-o', str(d / name)], check=True)
    return subprocess.run([str(d / name)], capture_output=True, text=True, timeout=60)


plain = ('efs_meta_apply_get_inode_tx(h->kv, ino, host_txn_read_coord, &txn, row)',
         'efs_meta_apply_get_inode(h->kv, ino, row)')
nofwd = ('if(rc==EFS_ERR_NOT_PRIMARY) {', 'if(0) {')
nocov = ('*covered |= txn.covered;', ';')
with tempfile.TemporaryDirectory(prefix='efs-k161-') as t:
    d = Path(t)
    ok = run(HARNESS, d, 'fixed')
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K161: the production function fails its own cases'
    for label, (old, new) in (('plain-read', plain), ('no-forward', nofwd), ('no-covered', nocov)):
        assert old in HARNESS, 'K161 mutant ' + label + ': pattern missing'
        bad = run(HARNESS.replace(old, new), d, 'mut-' + label)
        assert bad.returncode != 0, 'K161 mutant %s survived: %s' % (label, bad.stdout)
        print('K161 mutant %s killed: %s' % (label, bad.stdout.strip().splitlines()[0]))

# ---- Part 2: the shared reader ------------------------------------------------------------------------------
HELPER = r'''
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include "efs/common.h"
#include "efs/meta_apply.h"
#include "efs/txn.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
struct efs_kv;
struct efs_raft_host { struct efs_kv *kv; };
''' + struct('host_txn_read_context', text) + r'''
static int tx_rc, tx_unhosted, tx_calls, plain_calls;
static uint8_t seen_cov;
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out)
{ (void)kv; (void)ino; (void)out; plain_calls++; return EFS_ERR_NOT_FOUND; }
int efs_meta_apply_get_inode_tx(struct efs_kv *kv, efs_ino_t ino, efs_txn_coord_fn coord, void *ctx, struct efs_meta_row *out)
{
    (void)kv; (void)ino; (void)coord; tx_calls++;
    seen_cov = ((struct host_txn_read_context *)ctx)->covered;
    ((struct host_txn_read_context *)ctx)->covered |= 0x10;
    if (tx_unhosted) ((struct host_txn_read_context *)ctx)->unhosted_coordinator = 1;
    if (tx_rc == EFS_OK) { memset(out, 0, sizeof(*out)); out->mode = S_IFDIR | 0755; }
    return tx_rc;
}
static int host_txn_read_coord(void *u, const struct efs_txid *t, uint32_t s, int *d) { (void)u; (void)t; (void)s; (void)d; return EFS_OK; }
''' + cut(r'^static int host_get_dir_row\(', text) + r'''
int main(void)
{
    struct efs_raft_host h = {0};
    struct efs_meta_row row;
    tx_rc = EFS_OK; tx_unhosted = 0;
    if (host_get_dir_row(&h, 9, NULL, &row) != EFS_OK || !S_ISDIR(row.mode)) { puts("H1 FAIL: a directory that is only an intent must read as present"); return 1; }
    tx_rc = EFS_ERR_NOT_FOUND;
    if (host_get_dir_row(&h, 9, NULL, &row) != EFS_ERR_NOT_FOUND) { puts("H2 FAIL: an absent row stays NOT_FOUND"); return 1; }
    tx_rc = EFS_ERR_IO; tx_unhosted = 1;
    if (host_get_dir_row(&h, 9, NULL, &row) != EFS_ERR_NOT_PRIMARY) { puts("H3 FAIL: an unhosted coordinator is NOT_PRIMARY"); return 1; }
    tx_unhosted = 0;
    if (host_get_dir_row(&h, 9, NULL, &row) != EFS_ERR_IO) { puts("H4 FAIL: a hosted failure keeps its own code"); return 1; }
    uint8_t cov = 0x01;
    tx_rc = EFS_OK; tx_unhosted = 0;
    if (host_get_dir_row(&h, 9, &cov, &row) != EFS_OK || seen_cov != 0x01 || cov != 0x11) { puts("H5 FAIL: the caller's coverage goes in and the read's comes back"); return 1; }
    puts("K161 shared parent reader: H1 H2 H3 H4 H5 PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k161h-') as t:
    d = Path(t)
    ok = run(HELPER, d, 'helper')
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K161: host_get_dir_row fails its own cases'
    for label, (old, new) in (
            ('helper-plain-read', ('efs_meta_apply_get_inode_tx(h->kv, ino, host_txn_read_coord, &txn, row)', 'efs_meta_apply_get_inode(h->kv, ino, row)')),
            ('helper-no-not-primary', ('if (rc != EFS_OK && txn.unhosted_coordinator)', 'if (0)')),
            ('helper-drops-covered-in', ('.covered = covered ? *covered : 0', '.covered = 0')),
            ('helper-drops-covered-out', ('*covered |= txn.covered;', ';'))):
        assert old in HELPER, 'K161 mutant ' + label + ': pattern missing'
        bad = run(HELPER.replace(old, new), d, 'mut-' + label)
        assert bad.returncode != 0, 'K161 mutant %s survived: %s' % (label, bad.stdout)
        print('K161 mutant %s killed: %s' % (label, bad.stdout.strip().splitlines()[0]))

# ---- Part 3: the handlers take their parent row from it -----------------------------------------------------
for name, var, plain_left in (('server_raft_host_mkdir', 'parent', 0), ('server_raft_host_link', 'new_parent', 0),
                              ('server_raft_host_rename_at', 'new_parent', 0), ('server_raft_host_readdir', 'parent', 0)):
    body = cut(r'^void ' + name + r'\(', text)
    assert 'host_get_dir_row(h, %s,' % var in body, 'K161: %s must read %s through host_get_dir_row' % (name, var)
    assert body.count('efs_meta_apply_get_inode(h->kv, %s,' % var) == plain_left, \
        'K161: %s still reads %s with the plain getter' % (name, var)
mk = cut(r'^void server_raft_host_mkdir\(', text)
assert 'host_get_dir_row(h, parent, &txn.covered,' in mk, 'K161: mkdir must pass its coverage to the parent read'
cr = cut(r'^void server_raft_host_create_retained\(', text)
assert 'host_get_dir_row(h,request->create.parent,&covered' in cr and 'efs_meta_apply_get_inode(' not in cr, \
    'K161: the retained CREATE reads its parent through host_get_dir_row only'
print('K161 handlers mkdir, link, rename_at (new parent), readdir read their parent through host_get_dir_row PASS')

# ---- Part 4: the expiry ancestor walk (a create under expiry folders) ----------------------------------------
# host_create_ex calls host_expiry_collect when expiry folders exist. Its ancestor read was the plain getter, so a
# create right after a cross-group mkdir still answered ENOENT there even though the handler's own read saw the
# directory. The walk: dir 50 (an intent only) under the root, which carries the expiry policy.
WALK = r'''
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include "efs/common.h"
#include "efs/meta_apply.h"
#include "efs/txn.h"
#include "efs/kv_key.h"
#include "efs/expiry.h"
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
struct efs_kv;
struct efs_raft_host { struct efs_kv *kv; };
''' + struct('host_txn_read_context', text) + struct('host_expiry_source', text) + struct('host_expiry_birth', text) + r'''
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out)
{ (void)kv; (void)ino; (void)out; return EFS_ERR_NOT_FOUND; }   /* the plain read misses the intent */
int efs_meta_apply_get_inode_tx(struct efs_kv *kv, efs_ino_t ino, efs_txn_coord_fn coord, void *ctx, struct efs_meta_row *out)
{
    (void)kv; (void)coord; (void)ctx;
    memset(out, 0, sizeof(*out)); out->mode = S_IFDIR | 0755; out->nlink = 2;
    out->parent = ino == EFS_ROOT_INO ? 0 : EFS_ROOT_INO;
    return EFS_OK;
}
static int host_txn_read_coord(void *u, const struct efs_txid *t, uint32_t s, int *d) { (void)u; (void)t; (void)s; (void)d; return EFS_OK; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
static uint8_t efs_raft_shard_group(uint32_t s) { (void)s; return 0; }
int efs_kv_key_pver(uint32_t shard, efs_ino_t ino, uint8_t *out, uint32_t *len) { (void)shard; out[0] = (uint8_t)ino; *len = 1; return EFS_OK; }
int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *key, uint32_t klen, uint64_t *ver) { (void)kv; (void)key; (void)klen; *ver = 7; return EFS_OK; }
void efs_expiry_policy_key(uint64_t root, uint64_t gen, uint8_t out[EFS_EXPIRY_KEY_BYTES]) { (void)gen; out[0] = (uint8_t)root; }
static int stub_kv_get(struct efs_kv *kv, const uint8_t *key, uint32_t klen, uint8_t *val, uint32_t *vlen)
{ (void)kv; (void)klen; (void)val; if (key[0] != EFS_ROOT_INO) return EFS_ERR_NOT_FOUND; *vlen = 1; return EFS_OK; }
#define efs_kv_get stub_kv_get
int efs_expiry_policy_decode(const uint8_t *v, uint32_t n, struct efs_expiry_policy *p) { (void)v; (void)n; (void)p; return EFS_OK; }
int efs_expiry_materialize(const struct efs_expiry_policy *p, uint64_t root, uint64_t gen, uint64_t now, struct efs_expiry_record *r)
{ (void)p; (void)root; (void)gen; (void)now; r->deadline_ns = 99; return EFS_OK; }
''' + cut(r'^static int host_get_dir_row\(', text) + cut(r'^static int host_expiry_collect\(h|^static int host_expiry_collect\(struct efs_raft_host \*h', text) + r'''
int main(void)
{
    struct efs_raft_host h = {0};
    struct host_expiry_birth *b = calloc(1, sizeof(*b));
    int hint = 0;
    int rc = host_expiry_collect(&h, 50, 1000, b, &hint);
    if (rc != EFS_OK || b->count != 2 || b->record.deadline_ns != 99) { printf("E1 FAIL: the expiry walk refused a directory that is only an intent (rc=%d)\n", rc); return 1; }
    puts("K161 expiry walk reads each ancestor through the intent-resolving reader: E1 PASS");
    return 0;
}
'''
WALK = WALK.replace('#include <string.h>', '#include <string.h>\n#include <stdlib.h>', 1)
with tempfile.TemporaryDirectory(prefix='efs-k161e-') as t:
    d = Path(t)
    ok = run(WALK, d, 'walk')
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K161: host_expiry_collect fails its own case'
    old, new = 'rc=host_get_dir_row(h,parent,NULL,&row)', 'rc=efs_meta_apply_get_inode(h->kv,parent,&row)'
    assert old in WALK, 'K161 mutant walk-plain-read: pattern missing'
    bad = run(WALK.replace(old, new), d, 'mut-walk-plain')
    assert bad.returncode != 0, 'K161 mutant walk-plain-read survived: %s' % bad.stdout
    print('K161 mutant walk-plain-read killed: %s' % bad.stdout.strip().splitlines()[0])

# ---- Part 5: the rename ancestry guard chain (rename a directory into a just-made directory) ----------------
CHAIN = r'''
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include "efs/common.h"
#include "efs/meta_apply.h"
#include "efs/txn.h"
#include "efs/kv_key.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
struct efs_kv;
struct efs_raft_host { struct efs_kv *kv; };
''' + struct('host_txn_read_context', text) + struct('host_pver_guard', text) + r'''
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out)
{ (void)kv; (void)ino; (void)out; return EFS_ERR_NOT_FOUND; }   /* the plain read misses the intent */
int efs_meta_apply_get_inode_tx(struct efs_kv *kv, efs_ino_t ino, efs_txn_coord_fn coord, void *ctx, struct efs_meta_row *out)
{
    (void)kv; (void)coord; (void)ctx;
    memset(out, 0, sizeof(*out)); out->mode = S_IFDIR | 0755; out->nlink = 2;
    out->parent = ino == EFS_ROOT_INO ? 0 : EFS_ROOT_INO;
    return EFS_OK;
}
static int host_txn_read_coord(void *u, const struct efs_txid *t, uint32_t s, int *d) { (void)u; (void)t; (void)s; (void)d; return EFS_OK; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
static uint8_t efs_raft_shard_group(uint32_t s) { (void)s; return 0; }
int efs_kv_key_pver(uint32_t shard, efs_ino_t ino, uint8_t *out, uint32_t *len) { (void)shard; out[0] = (uint8_t)ino; *len = 1; return EFS_OK; }
int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *key, uint32_t klen, uint64_t *ver) { (void)kv; (void)key; (void)klen; *ver = 7; return EFS_OK; }
static int host_parts_add(struct efs_txn_parts *p, uint32_t shard) { (void)p; (void)shard; return EFS_OK; }
static int host_namespace_capacity(const char *phase, uint32_t used) { (void)phase; (void)used; return EFS_ERR_BUSY; }
''' + cut(r'^static int host_get_dir_row\(', text) + cut(r'^static int host_pver_guard_chain\(', text) + r'''
int main(void)
{
    struct efs_raft_host h = {0};
    struct efs_txn_parts parts;
    struct host_pver_guard g[EFS_TXN_NAMESPACE_MAX_PART];
    int ng = 0, hint = 0;
    memset(&parts, 0, sizeof(parts));
    int rc = host_pver_guard_chain(&h, 50, 77, &parts, g, &ng, &hint);
    if (rc != EFS_OK || ng != 2) { printf("G1 FAIL: a rename into a directory that is only an intent was refused (rc=%d ng=%d)\n", rc, ng); return 1; }
    puts("K161 rename ancestry guard chain through a just-made directory: G1 PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k161g-') as t:
    d = Path(t)
    ok = run(CHAIN, d, 'chain')
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K161: host_pver_guard_chain fails its own case'
    old, new = 'rc = host_get_dir_row(h, cur, NULL, &r);', 'rc = efs_meta_apply_get_inode(h->kv, cur, &r);'
    assert old in CHAIN, 'K161 mutant chain-plain-read: pattern missing'
    bad = run(CHAIN.replace(old, new), d, 'mut-chain-plain')
    assert bad.returncode != 0, 'K161 mutant chain-plain-read survived: %s' % bad.stdout
    print('K161 mutant chain-plain-read killed: %s' % bad.stdout.strip().splitlines()[0])

# ---- Part 6: the audit as a test: every plain inode-row read left in raft_host.c is named, with its reason ----
# A directory a cross-group mkdir has committed but not resolved is only an intent. A handler that must see it reads
# through host_get_dir_row; the plain getter stays only where NOT_FOUND is the right answer. A new plain read in any
# function, or a fixed site turned back into a plain one, fails here until the table below says why.
PLAIN_OK = {
    'host_append_transaction': (1, 'cleanup page of a file with at least eight completed appends, not a directory parent; the row only supplies generation and content epoch, which the apply checks again (STALE becomes BUSY)'),
    'host_report_append_pack': (1, 'optional co-commit of a file REPORT with its append completion: any miss or mismatch proposes the ordinary REPORT entry'),
    'host_uncached': (1, 'NOT_FOUND means no proof: the client takes the long path'),
    'host_fault_remove_placement': (1, 'fault build only: a placement fault on an existing inode'),
    'host_lease_close_effects': (1, 'NOT_FOUND means the inode is gone: nothing to close (returns OK)'),
    'host_read_inode_lanes_mask': (1, 'a scheduling hint; the inode is re-read transactionally and fenced after it'),
    'host_gc_trunc_pass': (1, 'collection of reaped inodes: absent means nothing to collect'),
    'server_raft_host_status': (1, 'the root row, never an intent'),
    'host_still_local': (1, 'a miss reads again through host_get_dir_row, so a just-made directory is read as its intent (K189)'),
    'host_inode_row_state': (2, 'K546: a missing row is read again after the intent; NOT_FOUND under an intent answers BUSY'),
    'host_lookup_plan_group': (1, 'a routing hint only; the lookup itself runs through the resolving reader'),
    'host_retained_create_proof': (1, 'reads the row of an already created receipt (receipt.ino); absence is a plain miss of the proof'),
    'host_abandon_receipt': (1, 'K372 fix 1b: reads the row of the receipt a known seal answered (receipt.ino); absence leaves the reply without an inode and the client probes'),
    'host_dir_migrate_txn': (1, 'migration of an existing directory under the spread pass; the row exists before the pass names it'),
    'host_dir_migrate': (1, 'same: an existing directory; absence means the migration is moot'),
    'host_dir_spread_pass': (2, 'same: scans existing SPLITTING directories; absence skips, and after FINISH a failed read notes the directory again'),
    'host_expiry_update_txn': (1, 'the parent of an existing expiry record, which was born in a directory that was already resolved'),
    'server_raft_host_rmdir': (1, 'the parent of the removed name: a directory with a child is resolved (a create into an intent is BUSY), so NOT_FOUND is the true answer for a name that cannot exist yet'),
    'host_unlink_txn': (2, 'the parent of the removed name (as rmdir), and the expiry root of an existing record (NOT_FOUND maps to STALE)'),
    'host_unlink_impl': (1, 'the parent of the removed name (as rmdir)'),
    'host_remove_reply': (1, 'the reply stat of an inode just unlinked (a miss falls back to the receipt)'),
    'server_raft_host_setattr': (1, 'after a known receipt: NOT_FOUND answers OK because the effect already happened'),
    'server_raft_host_rename_at': (2, 'the source parent (a resolved directory, it holds the source name) and the replaced victim (NOT_FOUND becomes STALE, the client re-runs)'),
    'host_resolve_caught_up': (1, 'NOT_FOUND maps to BUSY: the caller retries'),
    'host_try_single_append_inode': (1, 'speculative append-file row after fresh inode-group proof, not a directory parent; an unhandled miss/error rejoins the full authority and reload, whose NOT_FOUND maps to BUSY'),
    'host_append_owner': (1, 'the content epoch for a granted reply, with no quorum read: a miss answers epoch 0, which only makes a later owed end refused'),
    'host_file_held': (1, 'the generation and active lanes of the file being truncated; a directory has none'),
    'host_locks_finish': (1, 'the generation and active lanes of the file being truncated; a directory has none'),
    'host_pins_finish': (1, 'the generation under which a shrink looks up publication pins; a directory has none'),
    'host_pub_pack_inner': (1, 'publication of a file that has a lane; directories are not published'),
    'host_report_repack_epoch': (1, 'the same publication, asked again after a STALE (K121): a file'),
    'host_pub_unit_stage': (1, 'publication of a file; directories are not published'),
    'host_pub_wave_joins': (1, 'the inode of a file that may join a wave; a miss is a deleted file, which does not join'),
    'host_pub_narrow': (1, 'the size floor of a file with several records in a REPORT; directories do not report, and a miss leaves every claim as it was'),
    'host_report_once': (2, 'REPORT is for files (lanes and sizes); directories do not report (K165: the body of server_raft_host_report, which only reruns it at the wait phase)'),
    'server_raft_host_lookup_path': (2, 'falls back to the per-component walk, whose lookups use the resolving reader'),
}
# functions whose directory reads go through host_get_dir_row, and how many such reads each holds
HELPER_USERS = {
    'server_raft_host_create_retained': 1, 'host_expiry_collect': 1, 'host_pver_guard_chain': 1,
    'host_expiry_policy_txn': 1, 'host_utimens': 1, 'server_raft_host_setattr': 1,
    'server_raft_host_mkdir': 2, 'server_raft_host_link': 2, 'server_raft_host_rename_at': 1,
    'server_raft_host_readdir': 2, 'server_raft_host_flock': 1, 'server_raft_host_hold': 1,
    'server_raft_host_submit': 3, 'host_still_local': 1,  # K296: the rights-holder query reads a file's generation after its ReadIndex
}


def census(src):
    plain, helper, fn = {}, {}, None
    for line in src.split('\n'):
        m = re.match(r'^(?:static |const )*[A-Za-z_][\w \*]*?\b(\w+)\([^;]*$', line)
        if m and not line.startswith(('    ', '\t', '#')):
            fn = m.group(1)
        if fn == 'host_get_dir_row':
            continue
        plain[fn] = plain.get(fn, 0) + len(re.findall(r'efs_meta_apply_get_inode(?:_image)?\(', line))  # K681: with the row's bytes
        helper[fn] = helper.get(fn, 0) + len(re.findall(r'host_get_dir_row\(', line))
    return ({k: v for k, v in plain.items() if v}, {k: v for k, v in helper.items() if v})


def audit(src):
    plain, helper = census(src)
    bad = ['%s: %d plain reads, table says %s' % (k, v, PLAIN_OK.get(k, (0,))[0]) for k, v in plain.items()
           if PLAIN_OK.get(k, (0,))[0] != v]
    bad += ['%s: table lists %d plain reads, source has %d' % (k, v[0], plain.get(k, 0))
            for k, v in PLAIN_OK.items() if plain.get(k, 0) != v[0]]
    bad += ['%s: %d helper reads, table says %s' % (k, v, HELPER_USERS.get(k, 0))
            for k, v in helper.items() if HELPER_USERS.get(k, 0) != v]
    bad += ['%s: table lists %d helper reads, source has %d' % (k, v, helper.get(k, 0))
            for k, v in HELPER_USERS.items() if helper.get(k, 0) != v]
    return bad


bad = audit(text)
assert not bad, 'K161 audit of raft_host.c: ' + '; '.join(bad)
print('K161 audit: %d plain inode-row reads in %d functions, all named; %d functions read through host_get_dir_row PASS'
      % (sum(v[0] for v in PLAIN_OK.values()), len(PLAIN_OK), len(HELPER_USERS)))
# mutants: turn one helper read of each function back into a plain read; the audit must notice
for func in HELPER_USERS:
    body = None
    for mm in re.finditer(r'^(?:static |const )*[A-Za-z_][\w \*]*?\b' + func + r'\(', text, re.M):
        cand = text[mm.start():text.index('\n}', mm.end()) + 2]
        if 'host_get_dir_row(' in cand:
            body = cand
            break
    assert body, 'K161 audit mutant %s: no definition with a helper call' % func
    m = re.search(r'host_get_dir_row\(\s*h\s*,\s*([^,]+?)\s*,\s*[^,]+?\s*,\s*([^)]+?)\)', body)
    assert m, 'K161 audit mutant %s: no helper call' % func
    mutated = body.replace(m.group(0), 'efs_meta_apply_get_inode(h->kv, %s, %s)' % (m.group(1), m.group(2)), 1)
    assert audit(text.replace(body, mutated, 1)), 'K161 audit mutant %s survived' % func
print('K161 audit mutants (%d functions, helper read turned plain) killed PASS' % len(HELPER_USERS))

# ---- Part 7: the applies and readers that take a directory (or any inode a client names) as their subject ----
# Each must read through efs_meta_apply_get_parent_row (an unresolved directory is BUSY, never NOT_FOUND, never
# receipted). The C cases in tests/test_meta_apply.c run them; this keeps a plain read from coming back.
APPLY_READERS = (
    ('src/meta/meta_apply/create.c', 'create_file_batch'), ('src/meta/meta_apply/create.c', 'mkdir_batch'),
    ('src/meta/meta_apply/namespace.c', 'efs_meta_apply_setattr'), ('src/meta/meta_apply/attr.c', 'efs_meta_apply_utimens'),
    ('src/meta/meta_apply/xattr.c', 'efs_meta_apply_xattr_op'), ('src/meta/meta_apply/xattr.c', 'efs_meta_xattr_get'),
    ('src/meta/meta_apply/xattr.c', 'efs_meta_xattr_list'), ('src/meta/meta_apply/readdir.c', 'readdir_impl'),
    ('src/meta/lock.c', 'check_gen'), ('src/meta/session.c', 'efs_lease_open'), ('src/meta/session.c', 'efs_lease_hold_apply'),
)


def fbody(src, func):
    m = re.search(r'^[A-Za-z_][\w \*]*?\b' + func + r'\([^;{]*\)\s*\n\{', src, re.M)
    assert m, 'K161 apply audit: no definition of ' + func
    return src[m.start():src.index('\n}\n', m.end()) + 3]


for path, func in APPLY_READERS:
    src = (root / path).read_text()
    body = fbody(src, func)
    assert 'efs_meta_apply_get_parent_row(' in body, 'K161: %s in %s must read through efs_meta_apply_get_parent_row' % (func, path)
    assert 'efs_meta_apply_get_inode(' not in body, 'K161: %s in %s still has a plain inode-row read' % (func, path)
    mut = body.replace('efs_meta_apply_get_parent_row(', 'efs_meta_apply_get_inode(', 1)
    assert 'efs_meta_apply_get_inode(' in mut, 'K161 apply audit mutant %s: not applicable' % func  # the mutant is what the two asserts above refuse
ns = (root / 'src/meta/meta_apply/namespace.c').read_text()
orph = fbody(ns, 'apply_orphan_unlink')
assert 'if (rc == EFS_OK) rc = efs_txn_key_busy(kv,ki,ni);' in orph, 'K161: apply_orphan_unlink must probe the inode key for an intent'
assert 'efs_txn_key_busy(kv,ki,ni)' not in orph.replace('if (rc == EFS_OK) rc = efs_txn_key_busy(kv,ki,ni);', ''), 'K161: probe pattern changed'
print('K161 apply readers (%d functions) read through efs_meta_apply_get_parent_row, no plain read left PASS' % len(APPLY_READERS))

# ---- Part 8: chmod and utimens right after mkdir: the handler must hand the apply's BUSY to the client ---------
# The apply refuses a directory that is still an intent with BUSY (and receipts nothing). A handler that only waits
# for its entry to settle (host_wait_settled) throws that verdict away, reads the unchanged row back and answers OK:
# a silent no-op. The harness runs the real server_raft_host_setattr (mode, and atime-only through host_utimens)
# with a directory that is only an intent and an apply that answers BUSY.
SETATTR = r'''
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/opid.h"
#include "efs/session.h"
#include "efs/txn.h"
#include "efs/kv_key.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "efs/meta_setattr_command.h"
#define HOST_SETATTR_LEN EFS_META_SETATTR_COMMAND_LEN
#define HOST_UTIMENS_LEN 109
struct efs_kv;
struct efs_raft_host { int running; struct efs_kv *kv; };
#define host_accepting(h) ((h)->running)
static struct efs_raft_host g_h = {.running = 1}, *g_host = &g_h;
''' + struct('host_txn_read_context', text) + r'''
static int verdict_rc, settled_rc, proposed;
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_regular_mtime(struct efs_raft_host *h, efs_ino_t i, struct efs_meta_utimens *u, const struct efs_opid_req *q, int *hint) { (void)h; (void)i; (void)u; (void)q; (void)hint; return EFS_OK; }
static int host_propose_wait(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n, int *hint) { (void)h; (void)g; (void)c; (void)n; (void)hint; return EFS_OK; }
static int host_txn_coord(void *u, const struct efs_txid *t, uint32_t s, int *d) { (void)u; (void)t; (void)s; (void)d; return EFS_OK; }
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out)
{ (void)kv; (void)ino; (void)out; return EFS_ERR_NOT_FOUND; }
int efs_meta_apply_get_inode_tx(struct efs_kv *kv, efs_ino_t ino, efs_txn_coord_fn coord, void *ctx, struct efs_meta_row *out)
{ (void)kv; (void)ino; (void)coord; (void)ctx; memset(out, 0, sizeof(*out)); out->mode = S_IFDIR | 0755; out->layout = EFS_META_LAYOUT_LOCAL; return EFS_OK; }
static int host_txn_read_coord(void *u, const struct efs_txid *t, uint32_t s, int *d) { (void)u; (void)t; (void)s; (void)d; return EFS_OK; }
static uint8_t efs_raft_shard_group(uint32_t s) { (void)s; return 0; }
static uint64_t now_ns(void) { return 1; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
static int host_sess_gate(struct efs_raft_host *h, efs_ino_t i, const uint8_t *u, uint32_t e) { (void)h; (void)i; (void)u; (void)e; return EFS_OK; }
int efs_session_floor_covers(struct efs_kv *kv, uint32_t shard, const uint8_t uuid[EFS_OPID_UUID_LEN], uint32_t epoch, int space, uint64_t seq) { (void)kv; (void)shard; (void)uuid; (void)epoch; (void)space; (void)seq; return 0; } /* K150: nothing is collected in this harness */
static int host_opid_replay(struct efs_raft_host *h, uint32_t sh, const struct efs_opid_req *q, struct efs_opid_reply *r) { (void)h; (void)sh; (void)q; (void)r; return 0; }
int efs_kv_key_opid(uint32_t sh, const uint8_t *u, uint32_t e, uint8_t *k, uint32_t *n) { (void)sh; (void)u; (void)e; k[0] = 0; *n = 1; return EFS_OK; }
int efs_txn_read(struct efs_kv *kv, const uint8_t *k, uint32_t kn, efs_txn_coord_fn c, void *x, uint8_t *v, uint32_t *vn) { (void)kv; (void)k; (void)kn; (void)c; (void)x; (void)v; (void)vn; return EFS_ERR_NOT_FOUND; }
static int host_row_lanes_hosted(struct efs_raft_host *h, efs_ino_t i, const struct efs_meta_row *r) { (void)h; (void)i; (void)r; return 1; }
static void host_need_both(uint8_t *n) { n[0] = 0; n[1] = 2; }
static void host_fwd_setattr(struct efs_raft_host *h, efs_ino_t i, uint32_t m, uint32_t mo, uint32_t u, uint32_t g, uint64_t s, uint64_t mt, uint32_t mn, uint64_t at, uint32_t an, uint64_t barrier_seq, const struct efs_opid_req *q, struct efs_msg_inode_reply *o, const uint8_t *nd, int nn)
{ (void)h; (void)i; (void)m; (void)mo; (void)u; (void)g; (void)s; (void)mt; (void)mn; (void)at; (void)an; (void)barrier_seq; (void)q; (void)o; (void)nd; (void)nn; }
static void host_truncate_lazy(efs_ino_t i, uint64_t s, uint64_t m, uint32_t n, const struct efs_meta_trunc_expect *e, const struct efs_opid_req *q, struct efs_msg_inode_reply *o)
{ (void)i; (void)s; (void)m; (void)n; (void)e; (void)q; (void)o; }
static int host_propose(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n, uint64_t *i, uint64_t *t, int *hint)
{ (void)h; (void)g; (void)c; (void)n; (void)hint; *i = 5; *t = 1; proposed++; return EFS_OK; }
static int host_wait_verdict(struct efs_raft_host *h, uint8_t g, uint64_t i, uint64_t t, int *hint)
{ (void)h; (void)g; (void)i; (void)t; (void)hint; return verdict_rc; }
static int host_wait_settled(struct efs_raft_host *h, uint8_t g, uint64_t i, uint64_t t, int *hint)
{ (void)h; (void)g; (void)i; (void)t; (void)hint; return settled_rc; }
static int host_read_inode_lanes_covered(struct efs_raft_host *h, efs_ino_t i, int *hint, uint8_t c) { (void)h; (void)i; (void)hint; (void)c; return EFS_OK; }
int efs_meta_apply_getattr(struct efs_kv *kv, efs_ino_t i, efs_txn_coord_fn c, void *x, struct efs_meta_stat *st)
{ (void)kv; (void)i; (void)c; (void)x; memset(st, 0, sizeof(*st)); st->mode = S_IFDIR | 0755; return EFS_OK; }
static void stat_to_inode(const struct efs_meta_stat *st, struct efs_inode *ino) { memset(ino, 0, sizeof(*ino)); ino->mode = st->mode; }
static int rc_to_status(int rc) { return rc == EFS_OK ? EFS_INODE_RPC_OK : rc == EFS_ERR_BUSY ? EFS_INODE_RPC_BUSY : EFS_INODE_RPC_ERROR; }
static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int hint) { (void)hint; out->status = rc_to_status(rc); }
int efs_opid_req_valid(const struct efs_opid_req *q) { return q->id.seq != 0; }
uint32_t efs_kv_lane_shard(efs_ino_t i, uint8_t lane) { (void)i; (void)lane; return 0; } /* host_utimens' mtime branch, not run here: gcc 15.2 keeps its call */
static int host_request_unhosted; /* K590 */
static int pack_setattr_cmd(uint8_t *out, uint32_t *len, efs_ino_t ino, uint64_t now, const struct efs_meta_setattr *sa, const struct efs_opid *id)
{ (void)out; (void)ino; (void)now; (void)sa; (void)id; *len = HOST_SETATTR_LEN; return EFS_OK; }
static int pack_utimens_cmd(uint8_t *out, uint32_t *len, efs_ino_t ino, uint64_t now, const struct efs_meta_utimens *u, const struct efs_opid_req *q)
{ (void)out; (void)ino; (void)now; (void)u; (void)q; *len = HOST_UTIMENS_LEN; return EFS_OK; }
''' + cut(r'^static int host_get_dir_row\(', text) + cut(r'^static void host_utimens\(', text) + cut(r'^void server_raft_host_setattr\(', text) + r'''
static int one(uint32_t mask)
{
    struct efs_msg_inode_reply out;
    struct efs_opid_req q;
    memset(&q, 0, sizeof(q));
    q.id.seq = 5; q.id.session_epoch = 1; q.ack = 4;
    verdict_rc = EFS_ERR_BUSY; settled_rc = EFS_OK; proposed = 0;
    server_raft_host_setattr(9, mask, 0700, 0, 0, 0, 7, 0, 7, 0, NULL, &q, &out);
    if (!proposed) return -1;
    return out.status;
}
int main(void)
{
    int st = one(EFS_SETATTR_MODE);
    if (st != EFS_INODE_RPC_BUSY) { printf("S1 FAIL: chmod right after mkdir answered %d, not BUSY (the apply's BUSY was dropped)\n", st); return 1; }
    st = one(EFS_SETATTR_ATIME);
    if (st != EFS_INODE_RPC_BUSY) { printf("S2 FAIL: an atime-only utimens right after mkdir answered %d, not BUSY\n", st); return 1; }
    puts("K161 chmod and utimens on a just-made directory hand the apply's BUSY to the client: S1 S2 PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k161s-') as t:
    d = Path(t)
    ok = run(SETATTR, d, 'setattr')
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K161: setattr/utimens handlers fail their own case'
    n = SETATTR.count('host_wait_verdict(h, g, idx, term, &hint);\ncollect')
    assert n == 2, 'K161: expected the verdict wait at both handler tails, found %d' % n
    bad = run(SETATTR.replace('host_wait_verdict(h, g, idx, term, &hint);\ncollect', 'host_wait_settled(h, g, idx, term, &hint);\ncollect'), d, 'mut-settled')
    assert bad.returncode != 0, 'K161 mutant settled-wait survived: %s' % bad.stdout
    print('K161 mutant settled-wait killed: %s' % bad.stdout.strip().splitlines()[0])

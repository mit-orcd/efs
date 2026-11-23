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
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include "efs/opid.h"
#include "efs/session.h"
#include "efs/txn.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
struct efs_kv;
struct efs_raft_host { int running; int n; struct efs_kv *kv; };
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
#include "efs/common.h"
#include "efs/meta_apply.h"
#include "efs/txn.h"
#include <assert.h>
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
                              ('server_raft_host_rename_at', 'new_parent', 0), ('server_raft_host_readdir', 'parent', 1)):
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

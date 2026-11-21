#!/usr/bin/env python3
"""K136: the server digest (kvd_cb in raft_host.c) covers every defined key kind.

Compiles the production kvd_* functions over two in-memory KVs. For each EFS_KV_KIND_* in kv_key.h two replicas
hold one row of every kind and differ in exactly one kind (a value; an extra row): the digest must name that
kind alone, and an extra row must move the `keys` total. Rows of the other group and the node-local apply cursor
are not counted; a 65th kind and a row too long for the digest are refused, never skipped. Mutants of the
callback (a kind left out of the digest, silent drop of the 65th kind, no key count) must fail the same program."""
import re, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import csrc

root = Path(__file__).resolve().parents[1]
src = csrc.module('raft_host')
all_kinds = [int(n) for n in re.findall(r'^#define EFS_KV_KIND_(?!RESERVED)\w+\s+(\d+)', (root / 'include/efs/kv_key.h').read_text(), re.M)]
assert len(all_kinds) == len(set(all_kinds)), 'two EFS_KV_KIND_* share a number: %s' % sorted(k for k in set(all_kinds) if all_kinds.count(k) > 1)
kinds = sorted(set(all_kinds))
assert len(kinds) >= 50, kinds
a = src.index('struct kvd_scan {')
b = src.index('void server_raft_host_kv_digest(')
body = src[a:b]

PROGRAM = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "efs/kv.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#include "efs/kv_snap.h"
''' + body + r'''
static const int KINDS[] = {%s};
#define NK (int)(sizeof(KINDS) / sizeof(KINDS[0]))
static int put(struct efs_kv *kv, uint32_t shard, int kind, int id, const char *val)
{
    uint8_t k[8] = {(uint8_t)(shard >> 8), (uint8_t)shard, (uint8_t)kind, (uint8_t)id, 1, 2, 3, 4};
    return efs_kv_put(kv, k, sizeof(k), (const uint8_t *)val, (uint32_t)strlen(val));
}
static void fill(struct efs_kv *kv)
{
    for (int i = 0; i < NK; i++) {
        assert(put(kv, 1, KINDS[i], 1, "same") == EFS_OK);
        assert(put(kv, 2, KINDS[i], 1, "other group") == EFS_OK);   /* the other group's row */
    }
    uint8_t cur[8] = {0xff, 0xff, 'r', 'a', 'f', 't', 0, 0};       /* node-local apply cursor */
    assert(efs_kv_put(kv, cur, sizeof(cur), (const uint8_t *)"7", 1) == EFS_OK);
}
static int digest(struct efs_kv *kv, struct efs_msg_kv_digest_reply *o)
{
    struct efs_msg_kv_digest req;
    memset(&req, 0, sizeof(req));
    req.kind = EFS_KV_DIGEST_DIGESTS_ONLY;
    struct kvd_scan s = {.out = o, .req = &req, .group = 0};
    memset(o, 0, sizeof(*o));
    return efs_kv_scan(kv, kvd_cb, &s);
}
/* kinds whose (count, digest) differ between two replies; -1 if the key totals differ without a kind difference */
static int diff(const struct efs_msg_kv_digest_reply *x, const struct efs_msg_kv_digest_reply *y, int *only)
{
    int n = 0;
    *only = -1;
    for (uint32_t i = 0; i < x->nkinds; i++) {
        const struct efs_kv_digest_kind *p = &x->kinds[i], *q = NULL;
        for (uint32_t j = 0; j < y->nkinds; j++)
            if (y->kinds[j].kind == p->kind) q = &y->kinds[j];
        if (!q || q->count != p->count || q->digest != p->digest) { n++; *only = (int)p->kind; }
    }
    if (x->nkinds != y->nkinds) n++;
    return n;
}
int main(void)
{
    struct efs_msg_kv_digest_reply ra, rb;
    int only;
    for (int i = 0; i < NK; i++) {
        struct efs_kv *a = efs_kv_mem_create(), *b = efs_kv_mem_create();
        fill(a); fill(b);
        assert(digest(a, &ra) == EFS_OK && digest(b, &rb) == EFS_OK);
        assert(ra.nkinds == (uint32_t)NK && ra.keys == (uint64_t)NK && !diff(&ra, &rb, &only) && ra.keys == rb.keys);
        assert(put(b, 1, KINDS[i], 1, "changed") == EFS_OK);          /* a value differs in kind i alone */
        assert(digest(b, &rb) == EFS_OK && diff(&ra, &rb, &only) == 1 && only == KINDS[i] && ra.keys == rb.keys);
        assert(put(b, 1, KINDS[i], 1, "same") == EFS_OK && put(b, 1, KINDS[i], 9, "extra") == EFS_OK);
        assert(digest(b, &rb) == EFS_OK && diff(&ra, &rb, &only) == 1 && only == KINDS[i] && rb.keys == ra.keys + 1);
        assert(put(b, 2, KINDS[i], 9, "foreign") == EFS_OK && put(a, 2, KINDS[i], 5, "foreign too") == EFS_OK);
        efs_kv_mem_free(a); efs_kv_mem_free(b);
    }
    {   /* a 65th kind, and a row longer than the digest key: refused */
        struct efs_kv *a = efs_kv_mem_create();
        for (int kd = 0; kd < 64; kd++) assert(put(a, 1, kd, 1, "v") == EFS_OK);
        assert(digest(a, &ra) == EFS_OK && ra.nkinds == 64);
        assert(put(a, 1, 64, 1, "v") == EFS_OK);
        assert(digest(a, &ra) != EFS_OK);
        efs_kv_mem_free(a);
        a = efs_kv_mem_create();
        uint8_t big[EFS_KV_DIGEST_KEY_MAX + 1] = {0, 1, 5};
        assert(efs_kv_put(a, big, sizeof(big), (const uint8_t *)"v", 1) == EFS_OK);
        assert(digest(a, &ra) != EFS_OK);
        efs_kv_mem_free(a);
    }
    puts("ok");
    return 0;
}
''' % ', '.join(map(str, kinds))


def run(program):
    with tempfile.TemporaryDirectory(prefix='efs-k136-kinds-') as d:
        c = Path(d) / 't.c'
        c.write_text(program)
        cc = ['cc', '-std=gnu11', '-g', '-Wall', '-Werror', '-Wno-unused-function', f'-I{root}/include',
              str(c), f'{root}/src/kv/kv_mem.c', '-o', str(c.with_suffix(''))]
        p = subprocess.run(cc, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr[-3000:]
        r = subprocess.run([str(c.with_suffix(''))], capture_output=True, text=True, timeout=60)
        return r.returncode == 0, (r.stdout + r.stderr)[-500:]


ok, out = run(PROGRAM)
assert ok, out
for name, old, new in [
    ('a kind left out of the digest', 'k->digest += kh;', 'if (key[2] != 29) k->digest += kh;'),
    ('the 65th kind silently dropped', 'return EFS_ERR_PROTO; /* a 65th', 'return 0; /* a 65th'),
    ('keys not counted', 'o->keys++;', ''),
    ('other group counted', 'if (!efs_kv_key_in_group(key, klen, s->group))', 'if (0)'),
    ('long row skipped', 'if (klen < 3 || klen > EFS_KV_DIGEST_KEY_MAX)\n        return EFS_ERR_PROTO;', 'if (klen < 3 || klen > EFS_KV_DIGEST_KEY_MAX)\n        return 0;'),
]:
    assert old in PROGRAM, name
    killed, _ = run(PROGRAM.replace(old, new, 1))
    assert not killed, f'mutant survived: {name}'
print(f'K136 digest kinds: {len(kinds)} kinds PASS (5 mutants killed)')

#!/usr/bin/env python3
"""K236: a stat on the mount that was just offered cache rights does not end that offer.

The third read() on a file asks for cache rights (ACCESS, the server answers OFFER). The kernel can send its own
GETATTR for the same file on another FUSE thread before this mount acknowledges. Before the fix, that GETATTR took a
metadata barrier (BARRIER_BEGIN), the server ended the offer (PAUSED, then SHARED at END), the mount had spent its
asks, and the following 1 MiB write() was published as a shared write instead of being cached (k171_idle_kick
failed 4 of 12 on amd). Required: a reading barrier observes this mount's own unacknowledged OFFER like a shared
file and sends nothing; the end check accepts the same revision. A foreign OFFER and every mutation still take the
barrier. Second race: the ACK lands while that read is still asking; a stat that then sees this mount's own EXCLUSIVE
before the file is marked exclusive locally waits for the ask (METADATA_LOCAL) instead of recalling the new grant; with
no ask in flight (a grant kept with retained data) it recalls as before. metadata_step, observable_view and efs_metadata_end's observation check are the production bodies.
EFS_OWN_OFFER_SOURCE selects another delegation.c (the old source must fail)."""
from pathlib import Path
import os
import subprocess
import tempfile
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
d = Path(os.environ.get('EFS_OWN_OFFER_SOURCE', root / 'src/client/efs_fuse/delegation.c')).read_text()


def func(signature):
    a = d.index(signature)
    return d[a:d.index('\n}', a) + 2] + '\n'


def struct(text, name):
    a = text.index('struct ' + name + ' {')
    return text[a:text.index('\n};', a) + 3] + '\n'


client = (root / 'src/client/client_internal.h').read_text()
has_observable = 'static int observable_view(' in d
end = d[d.index('int efs_metadata_end('):]
at = end.rindex('        return ', 0, end.index('b->shared_revision ?'))
end_check = end[at:end.index(';', at) + 1]

source = r'''
#include "delegation_wait.h"
#include "efs/protocol.h"
#include "efs_fuse/delegation.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
''' + struct(client, 'efs_delegation_view') + struct(d, 'barrier_cleanup') + r'''
enum { METADATA_WAIT = 1, METADATA_RECHECK = 2, METADATA_LOCAL = 3, METADATA_AFRESH = 4 };
static int asking;
__attribute__((unused)) static int ask_in_flight(efs_ino_t ino, uint64_t gen) { (void)ino; (void)gen; return asking; }
static struct efs_delegation_view view;
static int applied, applied_op;
__attribute__((unused)) static int own_release(efs_ino_t ino, uint64_t gen, struct efs_wait *w)
{ (void)ino; (void)gen; (void)w; return 0; } /* K301: no close() is running in these cases */
static int efs_dcache_trace_on(void) { return 0; }
uint64_t efs_net_deadline_ms(void) { return 0; }
static int efs_client_delegation_view(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                      struct efs_delegation_view *v)
{ (void)ino; (void)gen; (void)id; *v = view; return EFS_OK; }
static int efs_client_delegation_read_attrs(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                            struct efs_inode *a)
{ (void)ino; (void)gen; (void)id; (void)a; assert(0); return EFS_ERR_IO; }
static int efs_client_delegation_apply(efs_ino_t ino, uint64_t gen, const struct efs_opid *id, unsigned op,
                                       uint64_t expected, uint64_t detail)
{ (void)ino; (void)gen; (void)id; (void)expected; (void)detail; applied++; applied_op = (int)op; return EFS_OK; }
''' + func('static int election_in_progress(') + func('static int uncached_view(') + \
    (func('static int observable_view(') if has_observable else '#define observable_view uncached_view\n') + \
    func('static int metadata_step(') + r'''
/* efs_metadata_end's observation check, as in production. */
static int end_check(const struct efs_metadata_barrier *b, struct efs_delegation_view v)
{
''' + end_check + r'''
}

static int step(int reading, int allow, int phase, int owner, struct efs_metadata_barrier *b,
                struct barrier_cleanup *c)
{
    memset(b, 0, sizeof(*b));
    memset(c, 0, sizeof(*c));
    b->ino = 8193; b->generation = 1; b->cleanup = c; b->allow_shared_observation = allow;
    memset(&view, 0, sizeof(view));
    view.revision = 1; view.phase = phase; view.owner = owner; view.grant = phase == EFS_DELEG_OFFER;
    applied = 0;
    struct efs_wait w; efs_wait_begin(&w);
    struct recall_wait seen = {0};
    uint64_t last = UINT64_MAX;
    return metadata_step(b, reading, &seen, &w, &last);
}

int main(void)
{
    struct efs_metadata_barrier b;
    struct barrier_cleanup c;
    /* The kernel's GETATTR beside the asking read: this mount owns the unacknowledged OFFER. */
    int rc = step(1, 1, EFS_DELEG_OFFER, 1, &b, &c);
    if (applied) {
        fprintf(stderr, "FAIL: a stat on the offered mount sent op %d and ends its own offer\n", applied_op);
        return 1;
    }
    assert(rc == EFS_OK && b.observing_shared && b.shared_revision == 1);
    assert(end_check(&b, view) == EFS_OK);
    struct efs_delegation_view acked = view; acked.revision = 2; acked.phase = EFS_DELEG_EXCLUSIVE;
    assert(end_check(&b, acked) == EFS_ERR_STALE); /* the ACK landed during the read: read again */
    /* Another mount's OFFER still needs the barrier, and so does a mutation on our own. */
    rc = step(1, 1, EFS_DELEG_OFFER, 0, &b, &c);
    assert(applied == 1 && applied_op == EFS_DELEG_BARRIER_BEGIN && !b.observing_shared);
    rc = step(0, 0, EFS_DELEG_OFFER, 1, &b, &c);
    assert(applied == 1 && applied_op == EFS_DELEG_BARRIER_BEGIN && !b.observing_shared);
    rc = step(1, 0, EFS_DELEG_OFFER, 1, &b, &c); /* the non-optimistic retry takes the barrier */
    assert(applied == 1 && applied_op == EFS_DELEG_BARRIER_BEGIN);
    /* The ACK landed while the asking read has not yet marked the file exclusive: read locally, no recall. */
    asking = 1;
    rc = step(1, 0, EFS_DELEG_EXCLUSIVE, 1, &b, &c);
    if (applied) {
        fprintf(stderr, "FAIL: a stat during this mount's own ask sent op %d and recalls its new grant\n", applied_op);
        return 1;
    }
    assert(rc == METADATA_LOCAL);
    rc = step(0, 0, EFS_DELEG_EXCLUSIVE, 1, &b, &c); /* a mutation still recalls */
    assert(applied == 1 && applied_op == EFS_DELEG_BARRIER_BEGIN);
    asking = 0; /* no ask: a grant this mount keeps (retained data) is recalled as before */
    rc = step(1, 0, EFS_DELEG_EXCLUSIVE, 1, &b, &c);
    assert(applied == 1 && applied_op == EFS_DELEG_BARRIER_BEGIN);
    (void)rc;
    return 0;
}
'''

if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='efs-own-offer-') as name:
        path = Path(name) / 'own_offer.c'
        path.write_text(source)
        exe = path.with_suffix('')
        subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wextra', '-Werror', *cflags(),
                        f'-I{root}/include', f'-I{root}/src/client', str(path),
                        str(root / 'src/client/progress.c'), '-o', str(exe)], check=True)
        rc = subprocess.run(wrap() + [str(exe)], timeout=timeout(10)).returncode
    if rc:
        raise SystemExit(f'K236 own offer stat: FAIL (rc={rc})')
    print('K236 own offer stat: a stat beside the asking read keeps the offer; foreign offers and mutations take the barrier PASS')

#!/usr/bin/env python3
"""K189 family C: a namespace transaction routed while a directory was LOCAL commits only if it still is.

The key such a transaction writes in the directory's shard stops being the name's key once the directory splits. The
PREPARE apply accepts it (a replace or delete with the expected bytes still matches after the migration rewrote the
entry), so the coordinator reads the directory row again after its PREPAREs applied and before it proposes COMMIT.

  1  host_still_local, cut from raft_host.c: LOCAL passes; SPLITTING or HASHED is STALE; a name routed by another
     layout is not read; a directory only an intent is read through host_get_dir_row; a read error is returned.
  2  each of the six transactions calls it after its last PREPARE or PREPARE wait and before its COMMIT.
  3  no other function can commit one: every caller of host_txn_commit(_ex) is listed here, and every function that
     builds a DECIDE with the verdict it passes (the finisher and the recovery scan only abort).
  4  host_aborted_busy and host_commit_aborted, cut the same way, with a replica that shows the record only after a
     ReadIndex of the coordinator's group: PROTO is BUSY (the client resends) when ABORT is recorded, when the record is
     reclaimed and when the ReadIndex fails; a COMMIT record, no record after the ReadIndex and any other answer stay.
     Each of the six calls it after its commit, and each name call (rename, link, unlink, mkdir, rmdir, create,
     symlink) reaches one of the six: create and symlink share host_hashed_create_txn.

Mutants of the source must fail each part."""
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
import csrc

root = Path(__file__).resolve().parents[1]
text = csrc.module('raft_host')
HEAD = re.compile(r'^(?:static |const )*[A-Za-z_][\w \*]*?\b(\w+)\([^;]*$')


def functions(src):
    """name -> body of every function defined in src, comments removed"""
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    out, name, body = {}, None, []
    for line in src.split('\n'):
        m = HEAD.match(line)
        if name is None and m and not line.startswith((' ', '\t', '#')):
            name, body = m.group(1), []
        if name is not None:
            body.append(line)
            if line == '}':
                out[name], name = '\n'.join(body), None
    return out


# ---- 1: the check itself ----
HARNESS = r'''
#include "efs/common.h"
#include "efs/meta_apply.h"
#include <stdio.h>
struct efs_kv;
struct efs_raft_host { struct efs_kv *kv; };
static int plain_rc, helper_rc, plain_reads, helper_reads;
static uint8_t layout;
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out)
{ (void)kv; plain_reads++; if (ino != 7) return EFS_ERR_INVAL; if (!plain_rc) out->layout = layout; return plain_rc; }
static int host_get_dir_row(struct efs_raft_host *h, efs_ino_t ino, uint8_t *covered, struct efs_meta_row *row)
{ (void)h; helper_reads++; if (ino != 7 || covered) return EFS_ERR_INVAL; if (!helper_rc) row->layout = layout; return helper_rc; }
CHECK
static int bad;
static void is(const char *what, uint8_t routed, uint8_t now, int prc, int hrc, int want, int reads, int helpers)
{
    struct efs_raft_host h = {0};
    layout = now; plain_rc = prc; helper_rc = hrc; plain_reads = helper_reads = 0;
    int rc = host_still_local(&h, 7, routed);
    if (rc != want || plain_reads != reads || helper_reads != helpers) {
        printf("FAIL %s: rc=%d reads=%d helper=%d\n", what, rc, plain_reads, helper_reads); bad = 1;
    }
}
int main(void)
{
    uint8_t L = EFS_META_LAYOUT_LOCAL, S = EFS_META_LAYOUT_SPLITTING, H = EFS_META_LAYOUT_HASHED;
    is("still local", L, L, 0, 0, EFS_OK, 1, 0);
    is("split started", L, S, 0, 0, EFS_ERR_STALE, 1, 0);
    is("split finished", L, H, 0, 0, EFS_ERR_STALE, 1, 0);
    is("routed splitting", S, H, 0, 0, EFS_OK, 0, 0);
    is("routed hashed", H, H, 0, 0, EFS_OK, 0, 0);
    is("just made, local", L, L, EFS_ERR_NOT_FOUND, 0, EFS_OK, 1, 1);
    is("just made, split", L, S, EFS_ERR_NOT_FOUND, 0, EFS_ERR_STALE, 1, 1);
    is("just made, undecided", L, L, EFS_ERR_NOT_FOUND, EFS_ERR_BUSY, EFS_ERR_BUSY, 1, 1);
    is("read error", L, L, EFS_ERR_IO, 0, EFS_ERR_IO, 1, 0);
    if (!bad) puts("K189 family C: the directory-row check PASS");
    return bad;
}
'''


def run_check(src, tag, directory, name='host_still_local', harness=HARNESS):
    fns = functions(src)
    body = fns.get(name)
    assert body, f'K189: raft_host.c has no {name}'
    if name == 'host_aborted_busy':
        body = fns.get('host_commit_aborted', '') + '\n' + body
    p = Path(directory) / (tag + '.c')
    p.write_text(harness.replace('CHECK', body))
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                   ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    return subprocess.run([str(p.with_suffix(''))], capture_output=True, text=True)


# ---- 4: a COMMIT refused because ABORT is recorded ----
ABORT_HARNESS = r'''
#include "efs/common.h"
#include "efs/txn.h"
#include <stdio.h>
struct efs_kv;
struct efs_raft_host { struct efs_kv *kv; };
/* This replica lags: it has no record until a ReadIndex of the coordinator's group (here coord + 100) answered. */
static int read_rc, get_rc, recorded, proofs, reads, proven;
__attribute__((unused)) static uint8_t efs_raft_shard_group(uint32_t shard) { return (uint8_t)(shard + 100); }
__attribute__((unused)) static int host_read_index(struct efs_raft_host *h, uint8_t group, int *hint)
{
    (void)h;
    proofs++;
    if (group != 109 || !hint)
        return EFS_ERR_INVAL;
    proven = !read_rc;
    return read_rc;
}
int efs_txn_decision_get(struct efs_kv *kv, uint32_t coord, const struct efs_txid *t, int *decision)
{
    (void)kv;
    (void)t;
    reads++;
    if (coord != 9)
        return EFS_ERR_INVAL;
    if (!proven)
        return EFS_ERR_NOT_FOUND;
    if (!get_rc)
        *decision = recorded;
    return get_rc;
}
CHECK
static int bad;
static void is(const char *what, int rc, int prc, int grc, int dec, int want, int want_proofs, int want_reads)
{
    struct efs_raft_host h = {0};
    struct efs_txid t = {{0}};
    read_rc = prc; get_rc = grc; recorded = dec; proofs = reads = proven = 0;
    int got = host_aborted_busy(&h, &t, 9, rc);
    if (got != want || proofs != want_proofs || reads != want_reads) {
        printf("FAIL %s: rc=%d proofs=%d reads=%d\n", what, got, proofs, reads); bad = 1;
    }
}
int main(void)
{
    is("abort not yet on this replica", EFS_ERR_PROTO, 0, 0, EFS_TXN_ABORT, EFS_ERR_BUSY, 1, 1);
    is("record reclaimed", EFS_ERR_PROTO, 0, EFS_ERR_STALE, 0, EFS_ERR_BUSY, 1, 1);
    is("no leader for the read", EFS_ERR_PROTO, EFS_ERR_NOT_PRIMARY, 0, EFS_TXN_ABORT, EFS_ERR_BUSY, 1, 0);
    is("read ran out", EFS_ERR_PROTO, EFS_ERR_BUSY, 0, EFS_TXN_ABORT, EFS_ERR_BUSY, 1, 0);
    is("read failed", EFS_ERR_PROTO, EFS_ERR_IO, 0, EFS_TXN_ABORT, EFS_ERR_BUSY, 1, 0);
    is("commit recorded", EFS_ERR_PROTO, 0, 0, EFS_TXN_COMMIT, EFS_ERR_PROTO, 1, 1);
    is("no record after the read", EFS_ERR_PROTO, 0, EFS_ERR_NOT_FOUND, 0, EFS_ERR_PROTO, 1, 1);
    is("record unreadable", EFS_ERR_PROTO, 0, EFS_ERR_IO, 0, EFS_ERR_PROTO, 1, 1);
    is("committed", EFS_OK, 0, 0, EFS_TXN_ABORT, EFS_OK, 0, 0);
    is("wait ran out", EFS_ERR_BUSY, 0, 0, EFS_TXN_ABORT, EFS_ERR_BUSY, 0, 0);
    is("victim moved", EFS_ERR_STALE, 0, 0, EFS_TXN_ABORT, EFS_ERR_STALE, 0, 0);
    is("no leader", EFS_ERR_NOT_PRIMARY, 0, 0, EFS_TXN_ABORT, EFS_ERR_NOT_PRIMARY, 0, 0);
    if (!bad) puts("K189: a COMMIT refused by an ABORT this replica has not applied is BUSY PASS");
    return bad;
}
'''


# ---- 2 and 3: where the check stands, and who can commit ----
# transaction -> the directory-and-layout pairs it must check
CHECKED = {
    'host_hashed_create_txn': ['parent, prow->layout'],
    'server_raft_host_mkdir': ['parent, prow.layout'],
    'server_raft_host_rmdir': ['parent, prow.layout'],
    'host_unlink_txn': ['parent, prow.layout'],
    'server_raft_host_link': ['new_parent, dprow.layout'],
    'server_raft_host_rename_at': ['old_parent, prow.layout', 'new_parent, dprow.layout'],
}
# name call -> the transaction function whose commit answers it
NAME_CALLS = {
    'server_raft_host_rename_at': 'server_raft_host_rename_at', 'server_raft_host_link': 'server_raft_host_link',
    'host_unlink_impl': 'host_unlink_txn', 'server_raft_host_mkdir': 'server_raft_host_mkdir',
    'server_raft_host_rmdir': 'server_raft_host_rmdir',
    # create, mknod and symlink are one entry point
    'server_raft_host_create': 'host_create_ex', 'host_create_ex': 'host_hashed_create_txn',
}
# committers that write no name under a route read from the layout
OTHER_COMMITTERS = {
    'host_txn_commit': 'the wrapper of host_txn_commit_ex',
    'host_dir_migrate_txn': 'the migration itself: it moves the keys',
    'host_expiry_update_txn': 'expiry record and index keys',
    'host_expiry_policy_txn': 'expiry policy keys',
    'host_pub_unit_commit': 'publication of a file: no directory-entry key',
    'host_pub_wave_run': 'publication of the files of one REPORT: no directory-entry key',
}
# who builds a DECIDE, and with what verdict
DECIDERS = {
    'host_txn_commit_ex': {'EFS_TXN_COMMIT'},
    'host_fin_one': {'EFS_TXN_ABORT'},          # the finisher: aborts, or learns a COMMIT already decided
    'host_txn_recover_one': {'EFS_TXN_ABORT'},  # the recovery scan: the same
    'host_pub_unit_abort': {'EFS_TXN_ABORT'},
    'host_pub_wave_run': {'EFS_TXN_COMMIT'},        # K190: the files of one REPORT decided in one batch; a refused batch is decided again alone (decide-once)
    'host_resize_decide': {'decision'},         # truncate and append plans: no directory-entry key
}


def audit(src):
    fns, bad = functions(src), []
    committers = {n for n, b in fns.items() if re.search(r'\bhost_txn_commit(_ex)?\(', b.split('{', 1)[1])}
    for n in sorted(committers - set(CHECKED) - set(OTHER_COMMITTERS)):
        bad.append(f'{n} commits a transaction and is not listed: does it write a name routed by the layout?')
    for caller, callee in NAME_CALLS.items():
        if caller != callee and not re.search(rf'\b{callee}\(', fns.get(caller, '').split('{', 1)[-1]):
            bad.append(f'{caller} no longer reaches {callee}')
    for n, pairs in CHECKED.items():
        body = fns.get(n, '')
        commit = re.search(r'\bhost_txn_commit(_ex)?\(', body)
        if not commit:
            bad.append(f'{n}: no commit found')
            continue
        before = body[:commit.start()]
        prepared = max([m.start() for m in re.finditer(r'\bhost_(prep\w*|wait_refs|old_key_prep|ug_pin)\(', before)],
                       default=-1)
        if 'rc = host_aborted_busy(h, &t, coord, rc);' not in body[commit.start():]:
            bad.append(f'{n}: a COMMIT refused by a recorded ABORT is not turned into BUSY')
        for pair in pairs:
            at = before.find(f'rc = host_still_local(h, {pair});')
            if at < 0:
                bad.append(f'{n}: no host_still_local({pair}) before its commit')
            elif at < prepared:
                bad.append(f'{n}: host_still_local({pair}) stands before a PREPARE or its wait')
    return bad


def deciders(src):
    """name -> the verdicts it hands pack_decide"""
    out = {}
    for n, b in functions(src).items():
        for m in re.finditer(r'\bpack_decide\(\s*\w+,\s*[^,]+,\s*[^,]+,\s*([^,]+?),', b):
            if n != 'pack_decide':
                out.setdefault(n, set()).add(m.group(1))
    return out


with tempfile.TemporaryDirectory(prefix='efs-k189s-') as t:
    ok = run_check(text, 'check', t)
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K189: host_still_local fails its cases'
    for tag, old, new in (('never-stale', 'rc = EFS_ERR_STALE;', 'rc = EFS_OK;'),
                          ('no-intent-read', 'rc = host_get_dir_row(h, dir, NULL, &row);', '(void)host_get_dir_row;'),
                          ('always-read', 'return EFS_OK;', '(void)0;')):
        body = functions(text)['host_still_local']
        assert old in body, f'K189 mutant {tag}: pattern missing'
        mutant = run_check(body.replace(old, new, 1), tag, t)
        assert mutant.returncode != 0, f'K189 mutant {tag} survived'
        print(f'K189 mutant {tag} killed')

with tempfile.TemporaryDirectory(prefix='efs-k189a-') as t:
    ok = run_check(text, 'abort', t, 'host_aborted_busy', ABORT_HARNESS)
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K189: host_aborted_busy fails its cases'
    body = functions(text)['host_commit_aborted'] + '\n' + functions(text)['host_aborted_busy']
    for tag, old, new in (('any-record', 'decision == EFS_TXN_ABORT', '1'),
                          ('no-read-index', 'host_read_index(h, efs_raft_shard_group(coord), hint)', '(hint ? EFS_OK : 0)'),
                          ('reclaimed-stays', 'rc == EFS_ERR_STALE ? 2 : ', ''),
                          ('failed-read-stays', '!= EFS_OK || aborted', '== EFS_OK && aborted'),
                          ('never-busy', 'rc = EFS_ERR_BUSY;', '(void)0;'),
                          ('any-answer', 'rc == EFS_ERR_PROTO &&', 'rc != EFS_OK &&')):
        assert old in body, f'K189 mutant {tag}: pattern missing'
        mutant = run_check(body.replace(old, new, 1), tag, t, 'host_aborted_busy', ABORT_HARNESS)
        assert mutant.returncode != 0, f'K189 mutant {tag} survived'
        print(f'K189 mutant {tag} killed')

bad = audit(text)
assert not bad, 'K189: ' + '; '.join(bad)
for n, pairs in CHECKED.items():
    for pair in pairs:
        body = functions(text)[n]
        mutant = functions(text)
        stripped = body.replace(f'rc = host_still_local(h, {pair});', ';', 1)
        assert audit('\n'.join(stripped if k == n else v for k, v in mutant.items())), f'K189 mutant {n} {pair} survived'
print(f'K189 family C: {len(CHECKED)} transactions check the layout between PREPARE and COMMIT PASS')

assert deciders(text) == DECIDERS, f'K189: who decides a transaction changed: {deciders(text)}'
old, new = 'EFS_TXN_ABORT, &rec->parts', 'EFS_TXN_COMMIT, &rec->parts'
assert old in text and deciders(text.replace(old, new, 1)) != DECIDERS, 'K189 mutant recovery-commits survived'
extra = text + '\nstatic void host_resume_commit(struct efs_raft_host *h)\n{\n    host_txn_commit(h, 0, 0, 0, 0);\n}\n'
assert any('host_resume_commit' in x for x in audit(extra)), 'K189 mutant new-committer survived'
print('K189 family C: COMMIT of these transactions is proposed by host_txn_commit_ex only PASS')

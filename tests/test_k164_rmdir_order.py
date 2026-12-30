#!/usr/bin/env python3
"""K164: server_raft_host_rmdir observes its PREPARE witnesses BEFORE its emptiness check (source-order check; the live reproducer is
scripts/evidence/k164/rmdir_window.py, run on Linux).

The GUARDs of the rmdir PREPARE compare values (efs_txn_prepare_guard): the dseq of every used lane of a HASHED child, the dseq of a LOCAL child.
A create applied after the emptiness check but before a witness was taken is part of the witness, so the rmdir committed over a live child.
Required: in the handler, each witness is observed exactly once, before the first efs_meta_apply_readdir of the victim, and the fault hook
EFS_FAULT_RMDIR_HOLD_EMPTY_FILE (which parks the handler after the check) sits after the readdir and inside an EFS_FAULTS block.
Mutants (the old order and its variants) must each fail the check.

K681: rename() over a directory has the same order: the target's dseqs before its emptiness readdir. K681/K682: rename()'s
and unlink()'s DEL of a row compares the row image the decision was taken on (host_rmdir_victim_prepare), not a version
read afterwards. The live reds are scripts/evidence/rename-over-dir/."""
import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / 'src/server/raft_host.c').read_text()
FN = 'void server_raft_host_rmdir('


def body_of(s):
    a = s.index(FN)
    return s[a:s.index('\n}\n', a)]


def check(s):
    bad = []
    b = body_of(s)
    rd = [m.start() for m in re.finditer(r'efs_meta_apply_readdir\(\s*h->kv\s*,\s*row\.ino', b)]
    lane = [m.start() for m in re.finditer(r'efs_txn_dseq_observe\(\s*h->kv\s*,\s*gv\[ngv\]\.key', b)]
    loc = [m.start() for m in re.finditer(r'efs_txn_dseq_observe\(\s*h->kv\s*,\s*k_cdseq', b)]
    allobs = [m.start() for m in re.finditer(r'efs_txn_dseq_observe\s*\(', b)]
    if len(allobs) != 2:
        bad.append('the handler has %d efs_txn_dseq_observe calls, not exactly the two witnesses (lane, LOCAL child)' % len(allobs))
    for o in allobs:
        if rd and o > rd[0]:
            bad.append('a dseq observe follows the emptiness readdir (a create in between is part of the witness)')
    hook = [m.start() for m in re.finditer(r'EFS_FAULT_RMDIR_HOLD_EMPTY_FILE', b)]
    if len(rd) != 1: bad.append('the emptiness readdir is not exactly once (%d)' % len(rd))
    if len(lane) != 1: bad.append('the lane dseq observe is not exactly once (%d)' % len(lane))
    if len(loc) != 1: bad.append('the LOCAL child dseq observe is not exactly once (%d)' % len(loc))
    if len(hook) != 1: bad.append('the hold hook is not exactly once')
    if len(rd) == 1 and len(lane) == 1 and lane[0] > rd[0]:
        bad.append('the lane dseq observe follows the emptiness readdir (a create in between is part of the witness)')
    if len(rd) == 1 and len(loc) == 1 and loc[0] > rd[0]:
        bad.append('the LOCAL child dseq observe follows the emptiness readdir')
    if len(rd) == 1 and len(hook) == 1 and hook[0] < rd[0]:
        bad.append('the hold hook precedes the emptiness readdir')
    if hook:
        stack = []
        for line in b[:hook[0]].splitlines():
            t = line.strip()
            if t.startswith(('#if', '#ifdef', '#ifndef')): stack.append(t == '#if EFS_FAULTS')
            elif t.startswith('#endif') and stack: stack.pop()
        if not any(stack): bad.append('the hold hook is outside an EFS_FAULTS block')
    return bad


bad = check(SRC)
assert not bad, bad
b = body_of(SRC)
w0 = b.index('    /* K164: the witnesses the PREPARE validates')
r0 = b.index('    if (rc == EFS_OK) {\n        memset(&cur, 0, sizeof(cur));')
r1 = b.index('#if EFS_FAULTS\n    /* K164 test hook')
witness, readdir = b[w0:r0], b[r0:r1]
def sub(new_body): return SRC.replace(b, new_body, 1)
mutants = {
    'old order (readdir first)': (sub(b[:w0] + readdir + witness + b[r1:]), 'follows the emptiness readdir'),
    'LOCAL observe after the readdir': (sub(b.replace('    if (rc == EFS_OK && !hashed_child) {\n        rc = efs_kv_key_dseq(csh, row.ino, 0, k_cdseq, &kcs);\n        if (rc == EFS_OK)\n            rc = efs_txn_dseq_observe(h->kv, k_cdseq, kcs, &gver);\n    }\n', '', 1)
                                          .replace('#if EFS_FAULTS\n    /* K164 test hook', '    if (rc == EFS_OK && !hashed_child)\n        rc = efs_txn_dseq_observe(h->kv, k_cdseq, kcs, &gver);\n#if EFS_FAULTS\n    /* K164 test hook', 1)), 'LOCAL child dseq observe follows'),
    'hook before the readdir': (sub(b[:w0] + b[r1:b.index('    if (rc == EFS_OK) {\n        held =')] + witness + readdir + b[b.index('    if (rc == EFS_OK) {\n        held ='):]), 'hold hook precedes'),
    'second observe after the readdir, written differently': (sub(b.replace('#if EFS_FAULTS\n    /* K164 test hook', '    if (rc == EFS_OK)\n        rc = efs_txn_dseq_observe (h->kv,\n            gv[0].key, gv[0].klen, &gv[0].ver);\n#if EFS_FAULTS\n    /* K164 test hook', 1)), 'not exactly the two'),
    'hook outside the fault guard': (sub(b.replace('#if EFS_FAULTS\n    /* K164 test hook', '#if 1\n    /* K164 test hook', 1)), 'outside an EFS_FAULTS'),
}
for why, (text, want) in mutants.items():
    assert text != SRC, 'mutant did not apply: ' + why
    got = check(text)
    assert any(want in g for g in got), 'mutant survives: %s (%s)' % (why, got)
print('K164 rmdir order: witnesses are observed before the emptiness check; %d mutants killed PASS' % len(mutants))


def check681(s):
    def body(head):
        a = s.index(head)
        return s[a:s.index('\n}\n', a)]
    bad = []
    ren = body('void server_raft_host_rename_at(')
    unl = body('static void host_unlink_txn(')
    readdir = ren.index('efs_meta_apply_readdir(h->kv, nrow.ino')
    for witness in (r'efs_txn_dseq_observe\(\s*h->kv\s*,\s*xdseq\[nxd\]\.key', r'efs_txn_dseq_observe\(\s*h->kv\s*,\s*k_ndseq'):
        at = [m.start() for m in re.finditer(witness, ren)]
        if len(at) != 1 or at[0] > readdir:
            bad.append('rename() takes a witness after its emptiness readdir (%s %r)' % (witness, at))
    # the image is the bytes of the one read that gave the row: nothing else reads or packs it
    for who, b, read, row, image in (('rename()', ren, 'efs_meta_apply_get_inode_image(h->kv, ndent.ino, &nrow, nimage)', 'nrow', 'nimage'),
            ('unlink()', unl, 'efs_meta_apply_resolve_tx_image(h->kv, parent, name, host_txn_coord, h, &dent, &row, image)', 'row', 'image')):
        others = len(re.findall(r'efs_meta_apply_(?:get_inode|resolve)\w*\([^;]*&%s\b' % row, b.replace(read, '')))
        if b.count(read) != 1 or others or re.search(r'efs_meta_pack_inode\(&%s\b' % row, b):
            bad.append('%s: the DEL image is not the bytes of the read the decision is taken on' % who)
    # a version is read for a regular file only
    for who, b, key, row in (('rename()', ren, 'k_nino', 'nrow'), ('unlink()', unl, 'k_ino', 'row')):
        at = b.index('efs_txn_ver_get(h->kv, %s,' % key)
        if 'S_ISREG(%s.mode)' % row not in b[b.rindex('if (', 0, at):at]:
            bad.append('%s takes the version of a row that is not a regular file\'s, after the row' % who)
    for head, key, image in (('static int host_rename_txn_prepare(', 'c->k_nino', 'c->nimage'),
                             ('static int host_unlink_txn_prepare(', 'c->k_ino', 'c->image')):
        if not re.search(r'host_rmdir_victim_prepare\([^;]*%s[^;]*%s' % (re.escape(key), re.escape(image)), body(head)):
            bad.append('%s DELs without the row image' % head)
    return bad


bad = check681(SRC)
assert not bad, bad


def swap(old, new, count=1):
    assert SRC.count(old) >= 1, old
    return SRC.replace(old, new, count)


ren_at = SRC.index('void server_raft_host_rename_at(')
late = 'rc = efs_meta_apply_readdir(h->kv, nrow.ino, &cur, &one, 1, &nent);'
observe = 'rc = efs_txn_dseq_observe(h->kv, k_ndseq, knd, &gver2);'
assert SRC.index(observe, ren_at) < SRC.index(late, ren_at)
mutants681 = {
    'readdir before the observe': (swap(observe, 'rc = EFS_OK;').replace(late, late + '\n            ' + observe, 1),
                                   'after its emptiness readdir'),
    'version instead of the image (rename)': (swap('&& !ug.on && S_ISREG(nrow.mode))', '&& !ug.on)'), 'takes the version'),
    'version instead of the image (unlink)': (swap('!put_ino && S_ISREG(row.mode))', '!put_ino)'), 'takes the version'),
    'a second read of the row': (swap('host_victim_check(h, v, vic_ino,',
                                      'efs_meta_apply_get_inode_image(h->kv, ndent.ino, &nrow, nimage), host_victim_check(h, v, vic_ino,'),
                                 'not the bytes of the read'),
}
for why, (text, want) in mutants681.items():
    assert text != SRC, 'mutant did not apply: ' + why
    got = check681(text)
    assert any(want in g for g in got), 'mutant survives: %s (%s)' % (why, got)
print('K681/K682: rename() observes the target before its emptiness check; a directory or symlink is DELeted by the bytes '
      'of the row read; %d mutants killed PASS' % len(mutants681))

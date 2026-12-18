#!/usr/bin/env python3
"""K121 guard: mutants of the decision entry and its host path, each of which a named test must kill.

Run inside a source tree that builds (Linux): `python3 scripts/evidence/k121/guard_mutants.py [--only NAME] [--daemon]`.
Each mutant edits one source file, rebuilds what its test needs, runs the named test and expects it to FAIL; the file is
restored afterwards from a copy taken at the start. Unit mutants use tests/test_meta_apply and tests/test_txn (a few
seconds each); --daemon adds the daemon-level mutants (a rebuild of efsd and a test of about 15 s each).
Strict exit (Codex 501), POSIX-free: this is a source-level guard, its "calls" are the tests' own assertions.
A clean control comes first: on the unmutated tree every distinct test command of the selected mutants must exit 0,
else the run returns 1 before any mutant (a test that fails clean kills every mutant for free).
A mutant is KILLED only when its named test exits 1 AND prints its own assertion (C tests "FAIL file:line: msg",
Python tests "AssertionError"); a signal, a timeout, a traceback of another kind, a refusal or exit 2 is NOT a kill.
Exit 0 only when the control passed and every selected mutant was killed by assertion; build failures, survivors,
skipped patterns, non-assertion failures and timeouts return 1.
Build and test logs are retained under TMPDIR; a timeout is inconclusive, never a kill.
usage: guard_mutants.py [--only NAME] [--daemon] | --selftest (no build: judges synthetic outcomes)"""
import argparse, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
APPEND = 'src/meta/meta_apply/append.c'
PINS = 'src/meta/meta_apply/pins.c'
TXN = 'src/meta/txn.c'
NS = 'src/meta/meta_apply/namespace.c'
HOST = 'src/server/raft_host.c'
MA = ('tests/test_meta_apply', ['./tests/test_meta_apply', 'test_k121_guard'])
UG = ('tests/test_meta_apply', ['./tests/test_meta_apply', 'test_k121_unlink_guard'])
MW = ('tests/test_meta_apply', ['./tests/test_meta_apply', 'test_k121_window_open'])
TX = ('tests/test_txn', ['./tests/test_txn', 'test_decision_item'])
PR = ('tests/faults/efsd', ['python3', 'tests/test_k121_pin_recovery.py'])
LT = ('tests/faults/efsd', ['python3', 'tests/test_k121_late_truncate.py', 'slow'])
FW = ('tests/faults/efsd', ['python3', 'tests/test_k121_fwd.py'])
DU = ('tests/faults/efsd', ['python3', 'tests/test_k121_dup_entry.py'])
ME = ('tests/test_meta_apply', ['./tests/test_meta_apply', 'test_k121_guard_edges'])
DR = ('tests/faults/efsd', ['python3', 'tests/test_k121_decision_rows.py'])
LP = ('tests/faults/efsd', ['python3', 'tests/test_k121_late_entry.py', 'truncate', 'propose'])
LU = ('tests/faults/efsd', ['python3', 'tests/test_k121_late_entry.py', 'unlink', 'propose', 'single'])
RC = ('tests/faults/efsd', ['python3', 'tests/test_k121_recapture.py'])
LUC = ('tests/faults/efsd', ['python3', 'tests/test_k121_late_entry.py', 'unlink', 'captured', 'single'])
SA = ('tests/test_txn', ['python3', 'tests/test_k126_rename_split_absent.py'])
UL = ('tests/faults/efsd', ['python3', 'tests/test_k121_unlink_link.py'])
RN = ('tests/faults/efsd', ['python3', 'tests/test_k126_rename_guard.py'])

# name, file, old, new, (make target, test command), what kills it
MUTANTS = [
    ('rename-absent-split-dest-adds-del', HOST,
     "    if (!xist && dloc_bytes == EFS_TXN_ABSENT) {\n        old_guard = dest_del_loc;\n"
     "        dest_del_loc = 0;\n    }\n", "", SA,
     'test_k126_rename_split_absent: a rename onto an absent name in a splitting directory adds a DEL part'),
    ('row-bytes-compare-removed', PINS,
     "    if (memcmp(dg, cmp->digest, sizeof(dg)))\n        return EFS_ERR_STALE;\n", "", MA,
     'test_k121_guard: row-bytes and active_lanes mismatch cases'),
    ('own-lane-seq-compare-removed', PINS,
     "        if (seq != cmp->own_seq[lane])\n            return EFS_ERR_STALE;\n", "", MA,
     'test_k121_guard: own-group lane seq mismatch case'),
    ('decision-not-in-the-same-batch', APPEND,
     "rc = truncate_lazy_inner(kv, t, &g->cmp, &dec, &fresh, epoch_after);",
     "rc = truncate_lazy_inner(kv, t, &g->cmp, NULL, &fresh, epoch_after);", MA,
     'test_k121_guard: COMMIT decision row written with the effect'),
    ('abort-not-written', APPEND,
     "int drc = efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_ABORT);",
     "int drc = EFS_OK;", MA, 'test_k121_guard: mismatch writes the ABORT decision, a late copy changes nothing'),
    ('abort-decision-not-honoured', APPEND,
     "        if (have == EFS_TXN_ABORT)\n            return EFS_ERR_STALE;\n", "", MA,
     'test_k121_guard / window_open: an ABORT decided before the entry applies stops it'),
    ('session-check-removed-guarded', APPEND,
     "        rc = efs_session_accept(kv, coord, t->q.id.client_uuid, t->q.id.session_epoch);\n"
     "        if (rc == EFS_OK)\n            rc = truncate_lazy_inner(kv, t, &g->cmp, &dec, &fresh, epoch_after);",
     "        rc = EFS_OK;\n        if (rc == EFS_OK)\n            rc = truncate_lazy_inner(kv, t, &g->cmp, &dec, &fresh, epoch_after);", MA,
     'test_k121_guard: fenced session case'),
    ('decision-item-swaps-verdict', TXN,
     "    val[n++] = (uint8_t)decision;\n    val[n++] = parts ? parts->n : 0;\n    for (i = 0; parts && i < parts->n; i++) {\n        efs_store_be32(val + n, parts->shard[i]);\n        n += 4;\n    }\n    *it =",
     "    val[n++] = (uint8_t)(decision == EFS_TXN_COMMIT ? EFS_TXN_ABORT : decision);\n    val[n++] = parts ? parts->n : 0;\n    for (i = 0; parts && i < parts->n; i++) {\n        efs_store_be32(val + n, parts->shard[i]);\n        n += 4;\n    }\n    *it =",
     TX, 'test_txn test_decision_item'),
    ('unlink-compare-removed', NS,
     "        rc = efs_meta_pin_compare(kv, row.ino, &guard->cmp);\n        if (rc != EFS_OK)\n            return rc;\n", "", UG,
     'test_k121_unlink_guard: row bytes and lane seq mismatch cases'),
    ('unlink-decision-not-in-the-same-batch', NS,
     "        it[n++] = dec_item;\n", "", UG,
     'test_k121_unlink_guard: COMMIT decision row written with the effect'),
    ('unlink-abort-not-written', NS,
     "        int drc = efs_txn_decide_parts(kv, efs_kv_inode_shard(ino), &g->txid, &g->parts,\n                                       EFS_TXN_ABORT);",
     "        int drc = EFS_OK;", UG, 'test_k121_unlink_guard: a mismatch writes the ABORT decision'),
    ('unlink-parent-group-check-removed', NS,
     "        if (!gino || efs_raft_shard_group(p0) != efs_raft_shard_group(ish0))\n            return EFS_ERR_INVAL;\n",
     "        if (!gino)\n            return EFS_ERR_INVAL;\n", UG,
     'test_k121_unlink_guard case 5: a parent in another group than the inode is refused before it is read'),
    ('unlink-dentry-group-check-removed', NS,
     "        if (efs_raft_shard_group(dsh) != efs_raft_shard_group(ish0) ||\n",
     "        if (0 ||\n", UG,
     'test_k121_unlink_guard case 5: a dentry in another group than the inode is refused before it is read'),
    ('unlink-victim-named-check-removed', NS,
     "        if (rc == EFS_ERR_NOT_FOUND || (rc == EFS_OK && dent.ino != gino))\n            return EFS_ERR_STALE;\n", "", UG,
     'test_k121_unlink_guard: the name points elsewhere (the victim row is read only when the dentry names it)'),
    ('unlink-replay-abort-answers-ok', NS,
     "        return drc == EFS_ERR_PROTO ? EFS_ERR_STALE : drc;", "        return drc == EFS_ERR_PROTO ? EFS_OK : drc;", UG,
     'test_k121_unlink_guard case 3 "transaction already ABORT": an ABORT decided before the entry applies stops it'),
    ('decide-compare-removed', PINS,
     "    rc = efs_meta_pin_compare(kv, ino, &g->cmp);\n    if (rc == EFS_OK)\n        return efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_COMMIT);",
     "    return efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_COMMIT);", UG,
     'test_k121_unlink_guard: guarded DECIDE on a moved state decides ABORT'),
    ('decide-abort-not-written', PINS,
     "        int drc = efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_ABORT);\n\n        return drc == EFS_OK ? EFS_ERR_STALE : drc;",
     "        return EFS_ERR_STALE;", UG, 'test_k121_unlink_guard: guarded DECIDE mismatch writes the ABORT decision'),
    # review round (20261113-025): the reviewer's surviving mutants R2 to R6, each now killed by a named case
    ('no-pin-compare-skipped', APPEND,
     "truncate_lazy_inner(kv, t, &g->cmp, NULL, NULL, epoch_after) : rc;",
     "truncate_lazy_inner(kv, t, NULL, NULL, NULL, epoch_after) : rc;", MA,
     'test_k121_guard case 4 "no pin: a same-size rewrite moves an own lane seq" (R2)'),
    ('decision-in-a-second-batch', APPEND,
     "            rc = truncate_lazy_inner(kv, t, &g->cmp, &dec, &fresh, epoch_after);\n        if (rc == EFS_OK && fresh)\n            return EFS_OK;",
     "            rc = truncate_lazy_inner(kv, t, &g->cmp, NULL, &fresh, epoch_after);\n        if (rc == EFS_OK && fresh)\n            return efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_COMMIT);", MA,
     'test_k121_guard case 2: the effect and its decision are one batch (efs_kv_mem_batches) (R3)'),
    ('guard-trailing-bytes-accepted', PINS,
     "    if (n != off + 8u * bits)\n        return EFS_ERR_PROTO;", "    if (n < off + 8u * bits)\n        return EFS_ERR_PROTO;", MA,
     'test_k121_guard case 2: a guard with a trailing byte is refused (R4)'),
    ('part-count-not-validated-first', PINS,
     "g->parts.n > EFS_TXN_MAX_PART || ", "", MA,
     'test_k121_guard case 2: a part count over the maximum is refused before the shards are read'),
    ('receipt-replay-not-decided', APPEND,
     "        if (rc == EFS_OK)\n            return efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_COMMIT);\n    }",
     "        if (rc == EFS_OK)\n            return EFS_OK;\n    }", MA,
     'test_k121_guard case 3b: a receipt replay under a new transaction is decided COMMIT (R5)'),
    ('unlink-receipt-replay-not-decided', NS,
     "    if (rc == EFS_OK) {\n        int drc = efs_txn_decide_parts(kv, efs_kv_inode_shard(ino), &g->txid, &g->parts,\n                                       EFS_TXN_COMMIT);\n\n        return drc == EFS_ERR_PROTO ? EFS_ERR_STALE : drc;\n    }",
     "    if (rc == EFS_OK)\n        return EFS_OK;", UG,
     'test_k121_unlink_guard case 2: a receipt replay under a new transaction is decided COMMIT'),
    ('capture-skips-pending-recheck', PINS,
     "        rc = efs_txn_pending_recheck(&pending, coord, ctx, &moved);", "        rc = EFS_OK;", ME,
     'test_k121_guard_edges: a transaction that decided under the capture moves it (R6)'),
    ('own-mask-group-check-removed', PINS,
     "            efs_raft_shard_group(efs_kv_lane_shard(ino, lane)) != efs_raft_shard_group(efs_kv_inode_shard(ino)))\n            return EFS_ERR_INVAL;",
     "            0)\n            return EFS_ERR_INVAL;", ME,
     'test_k121_guard_edges: an own_mask naming a lane of the other group is refused (K136)'),
    ('unlink-guarded-apply-compare-removed', NS,
     "        rc = efs_meta_pin_compare(kv, row.ino, &guard->cmp);\n        if (rc != EFS_OK)\n            return rc;\n", "", UG,
     'test_k121_unlink_guard: the capture mismatch cases (end to end an unlink also carries its own victim tuple, so a chmod after the capture is refused by that as well: the daemon cannot isolate this compare)'),
]
DAEMON = [
    ('unlink-capture-from-a-second-read', HOST,
     "                host_fault_hold_file(\"EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE\");\n#endif\n                rc = host_propose(h, dg, gb, gn + clen, &idx, &term, &hint);",
     "                host_fault_hold_file(\"EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE\");\n#endif\n"
     "                rc = host_ug_capture(h, &ug, &row, &hint, (uint8_t)((1u << pg) | (1u << dg)));\n"
     "                if (rc == EFS_OK)\n                    rc = host_ug_pack(&ug, EFS_MD_CMD_UNLINK_GUARD, gb, 3 + 8 + EFS_META_PIN_WIRE_MAX, &gn);\n"
     "                if (rc == EFS_OK)\n                    rc = host_propose(h, dg, gb, gn + clen, &idx, &term, &hint);", LU,
     'test_k121_late_entry unlink/propose/single, variant nopin (no pin: the compare of a re-read capture would match the late write)'),
    ('unlink-apply-compare-skipped', NS,
     "        rc = efs_meta_pin_compare(kv, row.ino, &guard->cmp);\n        if (rc != EFS_OK)\n            return rc;\n", "", LU,
     'test_k121_late_entry unlink/propose/single, variant nopin kind own: only the compare of the own-group lane seqs refuses the late entry'),
    ('decide-guard-sent-as-plain-decide', HOST,
     "UNLINK_HOLD_PROPOSE_FILE\");\n#endif\n                if (rc == EFS_OK)\n                    rc = host_txn_commit_ex(h, &t, &parts, coord, &hint, gd, gn);",
     "UNLINK_HOLD_PROPOSE_FILE\");\n#endif\n                if (rc == EFS_OK)\n                    rc = host_txn_commit_ex(h, &t, &parts, coord, &hint, NULL, 0);", UL,
     'test_k121_unlink_link txn/captured: unlink succeeds, old name disappears, surviving link has nlink 1 and captured bytes'),
    ('unlink-link-after-capture-invalid', NS,
     "            return EFS_ERR_STALE; /* a link landed after the capture (the handler took the single path for nlink 1): capture again */",
     "            return EFS_ERR_INVAL;", UL,
     'test_k121_unlink_link: a link landing after the capture is a retry, not an error to the caller'),
    ('pins-not-prepared', HOST,
     "                rc = host_mtime_prepare(&pctx, &txid, &plan->parts, &plan->pins[i]);",
     "                rc = EFS_OK;", PR, 'test_k121_pin_recovery: no standing pin, no recovery line'),
    ('unlink-pins-not-prepared', HOST,
     "        rc = host_mtime_prepare(&pctx, &u->txid, &u->guard.parts, &u->plan->pins[i]);",
     "        rc = EFS_OK;", LU, 'test_k121_late_entry unlink/propose/single: a write to the other group\'s lane after the capture, nobody pinned it'),
    ('abort-not-decided-for-an-unproposed-entry', HOST,
     "                int drc = host_resize_decide(&rctx, &txid, &plan->parts, EFS_TXN_ABORT);\n                if (drc == EFS_ERR_PROTO) {",
     "                int drc = EFS_OK;\n                if (drc == EFS_ERR_PROTO) {", DR,
     'test_k121_decision_rows R8: a truncate refused before its proposal decides ABORT'),
    ('pins-not-resolved-after-the-entry', HOST,
     "            if (pins.n)\n                (void)host_resize_resolve_at(&rctx, &txid, &pins, efs_kv_inode_shard(ino), decided);",
     "            (void)decided;", DR, 'test_k121_decision_rows R10: the writer after the truncate waits under 3 s'),
    ('rename-decide-guard-sent-as-plain-decide', HOST,
     "                rc = host_ug_pack(&ug, EFS_MD_CMD_DECIDE_GUARD, gd, sizeof(gd), &gn);\n                if (rc == EFS_OK)\n                    rc = host_txn_commit_ex(h, &t, &parts, coord, &hint, gd, gn);",
     "                rc = host_ug_pack(&ug, EFS_MD_CMD_DECIDE_GUARD, gd, sizeof(gd), &gn);\n                if (rc == EFS_OK)\n                    rc = host_txn_commit(h, &t, &parts, coord, &hint);", RN,
     'test_k126_rename_guard: a late RENAME copy that decides without the compare loses the own-lane source (state)'),
    ('rename-foreign-pins-not-prepared', HOST,
     "                           xdseq[i].key, xdseq[i].klen, xdseq[i].ver, 0, NULL, 0,\n                           &hint);\n        if (rc == EFS_OK && ug.on && ug.plan->npins)\n            rc = host_ug_pin(h, &ug, &hint);",
     "                           xdseq[i].key, xdseq[i].klen, xdseq[i].ver, 0, NULL, 0,\n                           &hint);\n        if (rc == EFS_OK && ug.on && ug.plan->npins)\n            rc = EFS_OK;", RN,
     'test_k126_rename_guard: the other group\'s lane is not pinned, so a foreign-lane overwrite is lost (state)'),
    ('rename-decide-compare-skipped', PINS,
     "    rc = efs_meta_pin_compare(kv, ino, &g->cmp);\n    if (rc == EFS_OK)\n        return efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_COMMIT);",
     "    rc = EFS_OK;\n    if (rc == EFS_OK)\n        return efs_txn_decide_parts(kv, coord, &g->txid, &g->parts, EFS_TXN_COMMIT);", RN,
     'test_k126_rename_guard: the guarded DECIDE does not compare, so a late copy applies over newer bytes (state)'),
    ('retire-coordinator-from-the-pins', HOST,
     "(void)host_resize_resolve_at(&rctx, &txid, &pins, efs_kv_inode_shard(ino), decided);",
     "(void)host_resize_resolve(&rctx, &txid, &pins, decided);", DR,
     'test_k121_decision_rows: every RETIRE reaches the inode shard (a pin shard is the wrong coordinator)'),
]


def run(cmd, **kw):
    return subprocess.run(cmd, cwd=root, capture_output=True, text=True, **kw)


def function_range(path, name):
    """(first, last) line of the C function `name` in path, or None."""
    lines = (root / path).read_text().splitlines()
    for a, line in enumerate(lines, 1):
        if re.match(r'static \w+ %s\(' % re.escape(name), line):
            for b in range(a, len(lines) + 1):
                if lines[b - 1] == '}':
                    return a, b
    return None


def by_assertion(rc, out, cmd):
    """A kill is the NAMED test's own assertion (Codex 558): rc 1 plus either a C `FAIL file:line` inside the named case
    function, or a Python AssertionError whose traceback passes through the named script. Another case's or a helper's
    assertion is not a kill of this mutant."""
    if rc != 1:
        return False
    if cmd[0].startswith('./tests/'):
        rng = function_range(cmd[0][2:] + '.c', cmd[-1])
        return bool(rng) and any(rng[0] <= int(ln) <= rng[1] for _f, ln in re.findall(r'^FAIL (\S+):(\d+):', out, re.M))
    script = next((a for a in cmd if a.endswith('.py')), None)
    return bool(script) and 'AssertionError' in out and ('File "' in out) and any(
        fn.endswith(script) for fn in re.findall(r'File "([^"]+)"', out))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only')
    ap.add_argument('--daemon', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:   # the verdict rule on outcomes the old runner called kills (nonzero rc of any kind)
        MAc = ['./tests/test_meta_apply', 'test_k121_guard']
        lo, hi = function_range('tests/test_meta_apply.c', 'test_k121_guard')
        assert by_assertion(1, 'x\nFAIL tests/test_meta_apply.c:%d: msg\n' % lo, MAc)
        assert not by_assertion(1, 'FAIL tests/test_meta_apply.c:%d: other case\n' % (hi + 1), MAc)   # another case
        py = ['python3', 'tests/test_k121_fwd.py']
        assert by_assertion(1, 'Traceback\n  File "/x/tests/test_k121_fwd.py", line 3\nAssertionError: (1, 2)\n', py)
        assert not by_assertion(1, 'Traceback\n  File "/x/tests/test_other.py", line 3\nAssertionError: x\n', py)
        for rc, out in ((0, 'FAIL x'), (2, 'AssertionError'), (-11, 'FAIL x'), (139, ''), (1, 'Traceback\nKeyError: 3'),
                        (1, 'refused: no FUSE')):
            assert not by_assertion(rc, out, py) and not by_assertion(rc, out, MAc), (rc, out)
        print('selftest ok')
        return 0
    survived = 0
    logs = Path(tempfile.mkdtemp(prefix="k121-mutants-", dir=os.environ.get("TMPDIR")))
    print(f"retained logs: {logs}", flush=True)
    chosen = [m for m in MUTANTS + (DAEMON if a.daemon else []) if not a.only or a.only == m[0]]
    if not chosen:
        print(f'no mutant named {a.only!r}')
        return 1
    controls = {}
    for _, _, _, _, tc, _ in chosen:
        controls.setdefault((tc[0], tuple(tc[1])), tc)
    for n, (target, cmd) in enumerate(controls.values()):
        b = run(['make', '-j8', target])
        (logs / f'control{n}.build.log').write_text(b.stdout + b.stderr)
        if b.returncode:
            print(f'CONTROL BUILD FAILED for {target}\n{b.stderr[-600:]}')
            return 1
        try:
            r = run(cmd, timeout=300)
        except subprocess.TimeoutExpired:
            print(f'CONTROL TIMEOUT: {" ".join(cmd)}')
            return 1
        (logs / f'control{n}.test.log').write_text(r.stdout + r.stderr)
        print(f'control {" ".join(cmd)}: rc={r.returncode}', flush=True)
        if r.returncode or re.search(r'NOTRUN|SKIP', r.stdout + r.stderr):
            print('control failed or skipped on the clean tree: no mutant can be judged')
            return 1
    for name, path, old, new, (target, cmd), kill in MUTANTS + (DAEMON if a.daemon else []):
        if a.only and a.only != name:
            continue
        f = root / path
        orig = f.read_text()
        if orig.count(old) != 1:
            print(f'{name}: SKIP, pattern found {orig.count(old)} times in {path}')
            survived += 1
            continue
        f.write_text(orig.replace(old, new))
        try:
            b = run(['make', '-j8', target])
            (logs / (name + '.build.log')).write_text(b.stdout + b.stderr)
            if b.returncode:
                print(f'{name}: BUILD FAILED\n{b.stderr[-600:]}')
                survived += 1
                continue
            try:
                r = run(cmd, timeout=300)
                (logs / (name + '.test.log')).write_text(r.stdout + r.stderr)
                rc = r.returncode
                if rc == 0:
                    verdict = 'SURVIVED'
                elif by_assertion(rc, r.stdout + r.stderr, cmd):
                    verdict = 'KILLED'
                else:
                    verdict, rc = f'NOT A KILL (rc {rc} without the test\'s own assertion)', None
            except subprocess.TimeoutExpired as e:
                def decoded(v):
                    return v.decode(errors='replace') if isinstance(v, bytes) else (v or '')
                (logs / (name + '.test.log')).write_text(decoded(e.stdout) + decoded(e.stderr))
                rc, verdict = None, 'INCONCLUSIVE (timeout after 300 s; test failure)'
            (logs / (name + '.result')).write_text(f'{verdict} test_rc={rc}\n')
            survived += rc in (0, None)
            print(f'{name}: {verdict} by {kill}', flush=True)
        finally:
            f.write_text(orig)
    restored = run(['make', '-j8', 'tests/test_meta_apply', 'tests/test_txn', 'tests/faults/efsd'])
    (logs / 'restore-build.log').write_text(restored.stdout + restored.stderr)
    survived += restored.returncode != 0
    return 1 if survived else 0


if __name__ == '__main__':
    sys.exit(main())

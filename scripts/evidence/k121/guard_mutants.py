#!/usr/bin/env python3
"""K121 guard: mutants of the decision entry and its host path, each of which a named test must kill.

Run inside a source tree that builds (Linux): `python3 scripts/evidence/k121/guard_mutants.py [--only NAME] [--daemon]`.
Each mutant edits one source file, rebuilds what its test needs, runs the named test and expects it to FAIL; the file is
restored afterwards from a copy taken at the start. Unit mutants use tests/test_meta_apply and tests/test_txn (a few
seconds each); --daemon adds the daemon-level mutants (a rebuild of efsd and a test of about 15 s each).
Exit 0 when every mutant was killed, 1 when one survived.
usage: guard_mutants.py [--only NAME] [--daemon]"""
import argparse, shutil, subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parents[3]
APPEND = 'src/meta/meta_apply/append.c'
PINS = 'src/meta/meta_apply/pins.c'
TXN = 'src/meta/txn.c'
HOST = 'src/server/raft_host.c'
MA = ('tests/test_meta_apply', ['./tests/test_meta_apply', 'test_k121_guard'])
MW = ('tests/test_meta_apply', ['./tests/test_meta_apply', 'test_k121_window_open'])
TX = ('tests/test_txn', ['./tests/test_txn', 'test_decision_item'])
PR = ('tests/faults/efsd', ['python3', 'tests/test_k121_pin_recovery.py'])
LT = ('tests/faults/efsd', ['python3', 'tests/test_k121_late_truncate.py', 'slow'])
FW = ('tests/faults/efsd', ['python3', 'tests/test_k121_fwd.py'])

# name, file, old, new, (make target, test command), what kills it
MUTANTS = [
    ('row-bytes-compare-removed', PINS,
     "    if (memcmp(now, cmp->row, INO_VAL))\n        return EFS_ERR_STALE;\n", "", MA,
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
]
DAEMON = [
    ('pins-not-prepared', HOST,
     "                rc = host_mtime_prepare(&pctx, &txid, &plan->parts, &plan->pins[i]);",
     "                rc = EFS_OK;", PR, 'test_k121_pin_recovery: no standing pin, no recovery line'),
    ('guarded-apply-compare-removed', PINS,
     "    if (memcmp(now, cmp->row, INO_VAL))\n        return EFS_ERR_STALE;\n", "", FW,
     'test_k121_fwd (reported, not required: the epoch/base-size check at apply may still refuse)'),
]


def run(cmd, **kw):
    return subprocess.run(cmd, cwd=root, capture_output=True, text=True, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only')
    ap.add_argument('--daemon', action='store_true')
    a = ap.parse_args()
    survived = 0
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
            if b.returncode:
                print(f'{name}: BUILD FAILED\n{b.stderr[-600:]}')
                survived += 1
                continue
            r = run(cmd, timeout=300)
            verdict = 'KILLED' if r.returncode else 'SURVIVED'
            survived += r.returncode == 0
            print(f'{name}: {verdict} by {kill}', flush=True)
        finally:
            f.write_text(orig)
    run(['make', '-j8', 'tests/test_meta_apply', 'tests/test_txn', 'tests/faults/efsd'])
    return 1 if survived else 0


if __name__ == '__main__':
    sys.exit(main())

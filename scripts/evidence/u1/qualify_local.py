#!/usr/bin/env python3
"""Reproduce U1 source-splice regression/mutations; never a mounted gate.

Retain all generated sources, binaries, commands, failures and full hashes in
fresh --out outside Git. The baseline substitutes the pinned production worker
and job layout into the same ownership fixture; it is not a baseline daemon.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
BASE = '4648be9a2de631a693a655f630f217d36709642e'  # wave 105 (the tree before U1)
AUDIT_BASE = '4b7dcec08454028ae3a72939f588ce574e405979'


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--sanitizers', action='store_true', help='also run the owned fixture with local ASan/UBSan and TSan')
    a = ap.parse_args()
    out = a.out.resolve()
    if out == ROOT or ROOT in out.parents:
        ap.error('evidence must be outside Git')
    out.mkdir(parents=True, exist_ok=False)
    current = ROOT / 'src/client/write.c'
    candidate = out / 'candidate.c'
    candidate.write_bytes(current.read_bytes())
    baseline = out / 'baseline.c'
    baseline.write_bytes(subprocess.check_output(['git', '-C', str(ROOT), 'show', BASE + ':src/client/write.c']))
    (out / 'identity.json').write_text(json.dumps({
        'head': subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
        'status': subprocess.check_output(['git', '-C', str(ROOT), 'status', '--porcelain'], text=True),
        'candidate_source_sha256': sha(candidate), 'baseline': BASE,
        'baseline_source_sha256': sha(baseline), 'driver_sha256': sha(Path(__file__)),
        'platform': platform.platform(),
        'compiler': subprocess.check_output(['cc', '--version'], text=True)}, indent=2) + '\n')
    audit_base = out / 'pre-audit.c'
    audit_base.write_bytes(subprocess.check_output(['git', '-C', str(ROOT), 'show', AUDIT_BASE + ':src/client/write.c']))
    mutations = {
        'zero-order': ('snapshot.flush_seq, snapshot.flush_delta_off,', '0, snapshot.flush_delta_off,'),
        'pin-release': (' || e->snapshots)\n        return;', ' )\n        return;'),
        'failed-body': ('    else\n        dcache_flush_keep(job->ino, job->ci, *copy, len,',
                        '    else if (rc == EFS_OK)\n        dcache_flush_keep(job->ino, job->ci, *copy, len,'),
        'late-export': ('if (dcache_snapshot_superseded(ino, ci, snap_seq))',
                        'if (0 && dcache_snapshot_superseded(ino, ci, snap_seq))')}
    for name, (before, after) in mutations.items():
        s = candidate.read_text()
        assert s.count(before) == 1, (name, s.count(before))
        (out / (name + '.c')).write_text(s.replace(before, after))
    s = candidate.read_text()
    before = 'dcache_snapshot_done_locked(dcache_find_meta(s, ino, ci));'
    # Only the two locked legacy sites; wrapper retirement remains unchanged.
    assert s.count(before) == 3
    start = s.index('static int dcache_flush_slot_inner_budgeted(')
    head, tail = s[:start], s[start:]
    assert tail.count(before) == 2
    (out / 'bodyless-lookup.c').write_text(head + tail.replace(before, 'dcache_snapshot_done_locked(dcache_find(s, ino, ci));'))
    before = 'int committed = seq && e && e->committed_object && e->committed_seq > seq;'
    assert s.count(before) == 1
    (out / 'dirty-is-ack.c').write_text(s.replace(before, 'int committed = seq && e && e->snap_seq > seq;'))
    rows = []

    def execute(name, env, fold=False, expected=None):
        evidence = out / name
        controlled = {k: v for k, v in os.environ.items() if k not in (
            'U1_WORKER_SOURCE', 'U1_SUPPORT_SOURCE', 'U1_TEST_OUT',
            'FOLD_TEST_WRITE_SOURCE', 'FOLD_TEST_OUT', 'EFS_TEST_SANITIZE', 'EFS_TEST_TSAN',
            'U1_LEGACY_SOURCE', 'U1_COMPLETE_SOURCE', 'U1_AUDIT_CASE')}
        controlled.update(env)
        controlled['FOLD_TEST_OUT' if fold else 'U1_TEST_OUT'] = str(evidence)
        command = [sys.executable, str(ROOT / ('tests/test_fold_observation.py' if fold else 'tests/test_u1_owned_write.py'))]
        with (out / (name + '.log')).open('w') as log:
            try:
                rc = subprocess.run(command, cwd=ROOT, env=controlled, stdout=log,
                                    stderr=subprocess.STDOUT, timeout=30).returncode
            except subprocess.TimeoutExpired:
                rc = 'TIMEOUT'
        result_path = evidence / 'exit.json'
        result = json.loads(result_path.read_text()) if result_path.exists() else None
        text = (evidence / 'run.log').read_text() if (evidence / 'run.log').exists() else ''
        if expected is None:
            passed = rc == 0 and result == {'compile': 0, 'run': 0}
        else:
            # Require an actual assertion failure at the intended oracle:
            # no compiler failures, crashes elsewhere, hangs or setup kills.
            passed = rc not in (0, 'TIMEOUT') and result == {'compile': 0, 'run': -signal.SIGABRT} and expected in text
        rows.append({'name': name, 'command': command, 'env': env, 'outer_rc': rc,
                     'binary_result': result, 'expected_assertion': expected, 'check_pass': passed})
        (out / 'commands-exits.json').write_text(json.dumps(rows, indent=2) + '\n')
        return passed

    execute('candidate', {'U1_SUPPORT_SOURCE': str(candidate)})
    execute('baseline-worker', {'U1_SUPPORT_SOURCE': str(candidate), 'U1_WORKER_SOURCE': str(baseline)}, expected='last_order>old.flush_seq')
    execute('zero-order', {'U1_SUPPORT_SOURCE': str(out / 'zero-order.c')}, expected='last_order>old.flush_seq')
    execute('pin-release', {'U1_SUPPORT_SOURCE': str(out / 'pin-release.c')}, expected='e->pin_held')
    execute('failed-body', {'U1_SUPPORT_SOURCE': str(out / 'failed-body.c')}, expected='j.rc==EFS_ERR_IO&&g_dcache.e[0].dirty')
    execute('late-export', {'FOLD_TEST_WRITE_SOURCE': str(out / 'late-export.c')}, fold=True, expected='!replacements && !notes && !dirty_marks')
    execute('old-legacy-bodyless', {'U1_SUPPORT_SOURCE': str(candidate), 'U1_LEGACY_SOURCE': str(audit_base),
                                   'U1_AUDIT_CASE': 'legacy-acked'}, expected='!windows&&!e->snapshots')
    execute('old-legacy-pin', {'U1_SUPPORT_SOURCE': str(candidate), 'U1_LEGACY_SOURCE': str(audit_base),
                              'U1_AUDIT_CASE': 'legacy-noack'}, expected='e->pin_held')
    execute('old-legacy-base', {'U1_SUPPORT_SOURCE': str(candidate), 'U1_LEGACY_SOURCE': str(audit_base),
                               'U1_AUDIT_CASE': 'legacy-retained'}, expected='e->pin_held&&e->dirty&&e->base_gen==999')
    execute('old-pipeline-error', {'U1_SUPPORT_SOURCE': str(candidate), 'U1_COMPLETE_SOURCE': str(audit_base)},
            expected='dcache_flush_complete(&d->job,&d->copy,d->job.flush_len)==EFS_OK')
    execute('bodyless-lookup', {'U1_SUPPORT_SOURCE': str(out / 'bodyless-lookup.c')}, expected='!windows&&!e->snapshots')
    execute('dirty-is-ack', {'U1_SUPPORT_SOURCE': str(out / 'dirty-is-ack.c')},
            expected='rc==((acknowledged==1||acknowledged==2)?EFS_OK:put_error)')

    def execute_plain(name, script, env, expected=None):
        controlled = {k: v for k, v in os.environ.items() if k not in ('K122_FLUSH_DIRECT_SOURCE', 'U1_REFUSAL_SOURCE')}
        controlled.update(env)
        command = [sys.executable, str(ROOT / script)]
        with (out / (name + '.log')).open('w') as log:
            try:
                rc = subprocess.run(command, cwd=ROOT, env=controlled, stdout=log,
                                    stderr=subprocess.STDOUT, timeout=60).returncode
            except subprocess.TimeoutExpired:
                rc = 'TIMEOUT'
        text = (out / (name + '.log')).read_text()
        # A kill is the intended assertion aborting the built test, never a compile failure or hang.
        passed = rc == 0 if expected is None else (
            rc not in (0, 'TIMEOUT') and 'error:' not in text and 'Assertion' in text and expected in text)
        rows.append({'name': name, 'command': command, 'env': env, 'outer_rc': rc,
                     'binary_result': None, 'expected_assertion': expected, 'check_pass': passed})
        (out / 'commands-exits.json').write_text(json.dumps(rows, indent=2) + '\n')
        return passed

    def mutant(name, before, after):
        s = candidate.read_text()
        assert s.count(before) == 1, (name, s.count(before))
        (out / (name + '.c')).write_text(s.replace(before, after))
        return str(out / (name + '.c'))

    flush = 'tests/test_k122_flush_direct.py'
    execute_plain('flush-direct', flush, {'K122_FLUSH_DIRECT_SOURCE': str(candidate)})
    execute_plain('flush-direct-wave105', flush, {'K122_FLUSH_DIRECT_SOURCE': str(baseline)},
                  expected='direct PUT reached fragment transport')
    execute_plain('flush-direct-refusal-ok', flush, {'K122_FLUSH_DIRECT_SOURCE': mutant(
        'refusal-ok', 'job->rc = EFS_ERR_IO;\n        return NULL;', 'job->rc = EFS_OK;\n        return NULL;')},
        expected='j.rc==EFS_ERR_IO')
    execute_plain('flush-direct-caller-records', flush, {'K122_FLUSH_DIRECT_SOURCE': mutant(
        'caller-records', 'job->deferred = 1; /* the cache owner', 'job->deferred = 0; /* the cache owner')},
        expected='j.deferred')
    refusal = 'tests/test_u1_refusal_error.py'
    execute_plain('refusal', refusal, {'U1_REFUSAL_SOURCE': str(candidate)})
    execute_plain('refusal-no-record', refusal, {'U1_REFUSAL_SOURCE': mutant(
        'no-record', '        wb_error_record_lost(job->ino);\n', '        if (0)\n            wb_error_record_lost(job->ino);\n')}, expected='efs_wb_description_sync(a7,0)!=0')
    execute_plain('refusal-steal-sticky', refusal, {'U1_REFUSAL_SOURCE': mutant(
        'steal-sticky', '        job->rc = EFS_OK;\n        return NULL;\n    }\n    snapshot.rc',
        '        job->rc = st < 0 ? st : EFS_OK;\n        return NULL;\n    }\n    snapshot.rc')},
        expected='j5.rc==EFS_OK')
    if a.sanitizers:
        execute('asan-fixture', {'U1_SUPPORT_SOURCE': str(candidate), 'EFS_TEST_SANITIZE': '1'})
        execute('tsan-fixture', {'U1_SUPPORT_SOURCE': str(candidate), 'EFS_TEST_TSAN': '1'})
    (out / 'SHA256SUMS').write_text(''.join(sha(p) + '  ' + str(p.relative_to(out)) + '\n'
        for p in sorted(out.rglob('*')) if p.is_file() and p != out / 'SHA256SUMS'))
    good = all(r['check_pass'] for r in rows)
    print(json.dumps({'verdict': 'PASS' if good else 'FAIL', 'cases': len(rows), 'mounted_proof': 'NOTRUN', 'evidence': str(out)}))
    return 0 if good else 1


if __name__ == '__main__':
    sys.exit(main())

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
BASE = '00d306feaf35400913ce9c24749470b11b858164'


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
    rows = []

    def execute(name, env, fold=False, expected=None):
        evidence = out / name
        controlled = {k: v for k, v in os.environ.items() if k not in (
            'U1_WORKER_SOURCE', 'U1_SUPPORT_SOURCE', 'U1_TEST_OUT',
            'FOLD_TEST_WRITE_SOURCE', 'FOLD_TEST_OUT', 'EFS_TEST_SANITIZE', 'EFS_TEST_TSAN')}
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

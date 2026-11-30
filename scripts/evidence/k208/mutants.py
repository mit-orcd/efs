#!/usr/bin/env python3
"""K208 mutants: each writes one mutated copy of src/client/write.c and expects the named unit tests to fail."""
import os, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = (root / 'src/client/write.c').read_text()
CLASS = ('test_stale_recovery.py', ('OWNED_RETRY_SOURCE', 'STALE_CLASSIFIER_SOURCE'))
CYCLE = ('test_wb_runtime.py', ('WB_WRITE_SOURCE',))
REPLAY = ('test_k38_stale_span_replay.py', ('K38_WRITE_SOURCE',))
MUTANTS = [
    ('no-file-rule', CLASS, 'passed |= sx[at].ino == judged &&', 'passed |= 0 &&'),
    ('file-rule-at-equal', CLASS, '.publish_epoch < newest &&', '.publish_epoch <= newest &&'),
    ('file-rule-sticks', CLASS, '            passed = 0;\n', ''),
    ('file-rule-last-record', CLASS, 'passed |= sx[at].ino', 'passed = sx[at].ino'),
    ('file-rule-any-file', CLASS, 'sx[at].ino == judged &&', ''),
    ('file-rule-uncaptured', CLASS, '(sent[sx[at].idx].publish_flags & EFS_CHUNK_REC_F_CAPTURED_EPOCH);', '1;'),
    ('incomplete-table-trusted', CLASS, 'newest = efs_client_epoch_seen(judged, &seen) == EFS_OK ? seen : 0;',
     'seen = 0; (void)efs_client_epoch_seen(judged, &seen); newest = seen;'),
    ('no-own-rule', CLASS, 'passed || obj.publish_epoch < newest ? 0 :', 'passed ? 0 :'),
    ('own-rule-at-equal', CLASS, 'obj.publish_epoch < newest ? 0', 'obj.publish_epoch <= newest ? 0'),
    ('verdict-raw-epoch', CYCLE, 'uint64_t epoch = dcache_cycle_epoch(ino, ce->read_view.fence_epoch);',
     'uint64_t epoch = dcache_cycle_epoch(ino, ce->read_view.fence_epoch) * 0 + ce->read_view.fence_epoch;'),
    ('capture-raw-epoch', REPLAY, 'rebased_at = dcache_cycle_epoch(ino, obs.read_view.fence_epoch);',
     'rebased_at = obs.read_view.fence_epoch;'),
    ('capture-after-put', REPLAY, '.epoch = rebased_at,',
     '.epoch = rebased_at * 0 + dcache_cycle_epoch(ino, obs.read_view.fence_epoch),'),
    ('cycle-incomplete-table-trusted', CYCLE,
     'return efs_client_epoch_seen(ino, &seen) == EFS_OK && seen > observed ? seen : observed;',
     'seen = 0; (void)efs_client_epoch_seen(ino, &seen); return seen > observed ? seen : observed;'),
]


def main():
    survived = []
    with tempfile.TemporaryDirectory(prefix='efs-k208-mutants-') as work:
        for name, (test, variables), before, after in MUTANTS:
            assert src.count(before) == 1, f'{name}: its source line is not there once'
            mutated = Path(work) / f'{name}.c'
            mutated.write_text(src.replace(before, after))
            env = dict(os.environ, **{v: str(mutated) for v in variables})
            r = subprocess.run([sys.executable, str(root / 'tests' / test)], env=env, capture_output=True, text=True,
                               timeout=200)
            killed = r.returncode != 0 and 'Assertion' in r.stdout + r.stderr
            print(f"{name}: {'killed by ' + test if killed else 'SURVIVED or did not build'}", flush=True)
            if not killed:
                survived.append(name)
    print(f'{len(MUTANTS) - len(survived)} of {len(MUTANTS)} killed')
    sys.exit(1 if survived else 0)


main()

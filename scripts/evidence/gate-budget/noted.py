#!/usr/bin/env python3
"""Which times recorded in a row's note were measured on the test file as it is now.

  noted.py [REV]   from the repository root, REV the tree to compare with (default e7c7a374f)

FIGURES holds, for every row whose note records a passing time above its new value, the note text of each such time
(picked by reading the notes). For each it prints the first commit of tests/budgets.tsv whose row holds that text and
whether the test's source file differs between that commit and REV. A row keeps its old value when one of its times
was recorded on the file as it is (lower.py's NOTED); the check at the end holds the two lists together.
"""
import subprocess, sys

sys.path.insert(0, 'scripts/evidence/gate-budget')
from lower import NOTED

REV = sys.argv[1] if len(sys.argv) > 1 else 'e7c7a374f'


def BN(v):
    return 'BN: slowest median %s s' % v


def EN(v):
    return 'EN: gates w60-65 max %s s' % v


P = 'python3 tests/'
Q = 'EFS_QUERY_DELTA_PARENTS=64 EFS_QUERY_DELTA_LANES=1 EFS_QUERY_DELTA_MULTI_LANES=1 ./tests/test_query_delta'
FIGURES = {
    P + 'test_k33_client_view.py': [BN('25.0')],
    P + 'test_k33_payload.py': [BN('42.3')],
    P + 'test_k37_segment_rebuild.py': [EN('73.6'), 'fstor007 73.9/64.8/68.3', BN('228.5'), 'Task BM: 8-job loaded 156-192 s'],
    P + 'test_k38_protection_now.py': [EN('24.8'), 'fstor007 21.9/22.5/24.2', BN('23.7')],
    'EFS_B_PHASES=full python3 tests/test_b_geometry.py': [BN('87.4')],
    P + 'test_k195_read_unflushed_truncate.py': ['build of 9c89c6817: 6.9, 7.3'],
    P + 'test_k188_held_append.py rewrite': ['nuc: 8.0 to 11.2 s'],
    P + 'test_k188_held_append.py cut': ['nuc: 9.1 to 10.8 s'],
    P + 'test_stop_progress.py': [BN('137.5'), '(66 s alone'],
    P + 'test_operator_workflows.py': [BN('23.5')],
    'EFS_B6_MODES=down python3 tests/test_b6_unavailable.py': [EN('22.6'), 'fstor007 23.7/41.5/21.1', BN('47.6')],
    P + 'test_d4_progress.py': [BN('153.9'), '89-153 s on nuc'],
    P + 'test_pub_unit_forward_abort.py': [EN('16.0'), BN('18.5')],
    P + 'test_k43_coordinator_kill.py': [BN('57.3')],
    P + 'test_k36_recovery.py': [EN('55.4'), '(before 41.9/57.6 s)', 'fstor007 43.1/45.6/38.7', BN('52.2')],
    'EFS_QUERY_DELTA_DIRS=1 ./tests/test_query_delta': [BN('25.4')],
    './tests/test_append_transaction': [BN('13.5')],
    './tests/test_txn_retire': [EN('5.3'), BN('5.0')],
    P + 'test_query_subtree_negative.py': [EN('2.5'), BN('8.4')],
    P + 'test_query_sort_peak_negative.py': [EN('2.7'), BN('8.7')],
    Q: [BN('9.0')],
    './tests/test_kv_insertion_buffer': [BN('4.7')],
    './tests/test_query_disk_io': [BN('4.8')],
    P + 'test_k22_snapshot_import.py': [EN('171.4'), 'fstor007 107.5/134.5/168.4', BN('337.9')],
    P + 'test_k22_leader_admission.py': [BN('69.8')],
    P + 'test_w166_authority.py': [BN('38.1'), '28.8 s in the xorinox 8-job pool'],
    P + 'test_ao_readdir_live.py': [BN('21.6'), 'AO intel1 8-job gate measured 20.5s'],
    P + 'test_bench_published.py': [BN('7.7'), '7.7s in eight-job gate'],
    './tests/faults/test_follower_bound --stalled-compactor': [BN('1.7'), '1.2s at eight jobs'],
    P + 'test_put_quota_reclaim.py': [BN('33.2'), 'nuc 33.2 s at 8 jobs'],
    P + 'test_k109_stalled_member_unmount.py': ['three 8-job gates on xorinox 156.3', 'three solo runs on xorinox 124, 124, 126 s'],
    P + 'test_k122_same_chunk.py': ['xorinox Nov 12, 18.5-20.4 s'],
    P + 'test_k122_same_chunk.py 4k-disjoint': ['xorinox Nov 12, 14-15 s'],
    P + 'test_k122_same_chunk.py multi8': ['xorinox Nov 12, 17-19 s'],
    P + 'test_k122_same_chunk.py multi2': ['xorinox Nov 12, 20-21 s'],
    P + 'test_k120_flock_resend.py leader': ['slowest 8.20 s'],
    P + 'test_k206_namespace_live.py': ['slowest of 20 solo runs on fcstor010, 3.6 to 9.3'],
}


def git(*a):
    return subprocess.run(('git',) + a, capture_output=True, text=True).stdout


def source(cmd):
    if 'faults/test_follower_bound' in cmd:
        return 'tests/test_follower_bound.c'
    word = next(w for w in cmd.split() if w.startswith(('tests/', './tests/')))
    return word if word.endswith('.py') else word[2:] + '.c'


history = []
for rev in git('rev-list', '--reverse', '--date-order', '--full-history', REV, '--', 'tests/budgets.tsv').split():
    rows = (l.split('\t') for l in git('show', rev + ':tests/budgets.tsv').split('\n'))
    history.append((rev, {f[0].strip(): f[3] for f in rows if len(f) >= 4}))
kept = set()
for cmd, texts in FIGURES.items():
    path = source(cmd)
    print(cmd)
    for text in texts:
        first = next(r for r, notes in history if text in notes.get(cmd, ''))
        if '9c89c6817' in text:
            first = git('rev-parse', '9c89c6817').strip()
        then = git('rev-parse', '-q', '--verify', '%s:%s' % (first, path)).strip()
        same = bool(then) and then == git('rev-parse', '%s:%s' % (REV, path)).strip()
        if same:
            kept.add(cmd)
        changed = '' if same else ' (last change %s)' % git('log', '-1', '--format=%h %ad', '--date=short', REV, '--', path).strip()
        print('   %s | %s %s | %s%s' % (text, first[:9], git('log', '-1', '--format=%ad', '--date=short', first).strip(),
                                         'same file' if same else 'file changed', changed))
named = {c for c in FIGURES if any(k in c.split() or c.endswith(k) for k in NOTED)}
assert kept == named, (sorted(kept - named), sorted(named - kept))
print('rows with a time on the unchanged file: %d, voided: %d; agrees with lower.py' % (len(kept), len(FIGURES) - len(kept)))

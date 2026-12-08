#!/usr/bin/env python3
"""Lower test-long rows of tests/budgets.tsv to 1.5 x the slowest time in the given gate runs.

  lower.py GATE_DIR...   from the repository root; each directory holds timings.tsv and summary.txt.
                         Rewrites only the budget column of tests/budgets.tsv.

A row is lowered when its budget is above 1.5 x its slowest time in every given run: new =
that, rounded up to the next 0.25 s, never below 0.75 s. `test` rows are not touched: the
gate model charges them a fixed 0.75 s, so lowering them frees nothing. Left as they are: the
KEEP, NOTE and NOTED rows, rows NOTRUN in or missing from a run, and rows whose test file differs on an unmerged claude/*
branch (--all-branches-merged skips that check).
"""
import math, re, subprocess, sys

KEEP = {
    'test_k96_status_slots_live.py': 'gate-load outlier this week (named in the request)',
    'test_pump_logging.py': 'gate-load outlier this week (named in the request)',
    'test_k131_rename_open.py': 'gate-load outlier this week (named in the request)',
    'test_k122_late_report.py': '76 to 77 s in wave 204 on both hosts, above the new value',
    'test_k54_member2_unmount.py': '10.1 s in wave 197, above the new value',
    'test_k171_idle_kick.py': 'its 20 s lets a failing run reach its own 10 s bound',
}
# The coordinator's second strike (Dec 1): the row's note records a slower time than the ten runs.
NOTE = {
    'EFS_B6_MODES=full python3 tests/test_b6_unavailable.py': 318,
    'EFS_B6_MODES=refuse python3 tests/test_b6_unavailable.py': 42.2,
    'tests/test_k201_twoends.py': 90.6,
    'tests/test_report_stepdown.py': 350,
    'tests/test_k188_held_append.py open closed': 27.6,
    'tests/test_mount_silent_member.py': 163,
    'tests/test_k35_fsync_degraded.py': 160.9,
    'tests/test_k192_mknod_burst.py': 14.8,
    'tests/test_k33_interrupt.py': 93.6,
    'tests/test_k36_segment_recovery.py': 77.2,
    'tests/test_d39_model.py --shard 0/3': 36.3,
    'tests/test_d39_model.py --shard 1/3': 20.6,
}
# The ruled rule (Dec 1): the row's own note records a passing time above the new value, measured on the test file as
# it is today (noted.py checks that part).
NOTED = {
    'tests/test_stop_progress.py': 125.3,
    'tests/test_operator_workflows.py': 11.4,
    'EFS_QUERY_DELTA_DIRS=1 ./tests/test_query_delta': 25.4,
    'EFS_QUERY_DELTA_PARENTS=64 EFS_QUERY_DELTA_LANES=1 EFS_QUERY_DELTA_MULTI_LANES=1 ./tests/test_query_delta': 9.0,
    './tests/test_kv_insertion_buffer': 4.7,
    'tests/test_w166_authority.py': 38.1,
    'tests/test_bench_published.py': 7.7,
    './tests/faults/test_follower_bound --stalled-compactor': 1.7,
    'tests/test_put_quota_reclaim.py': 33.2,
    'tests/test_k109_stalled_member_unmount.py': 156.3,
    'tests/test_k122_same_chunk.py 4k-disjoint': 15,
    'tests/test_k122_same_chunk.py multi8': 19,
    'tests/test_k122_same_chunk.py multi2': 21,
    'tests/test_k206_namespace_live.py': 9.3,
}


def new_budget(slowest):
    return max(0.75, math.ceil(1.5 * slowest * 4 - 1e-9) / 4)


def git(*a):
    return subprocess.run(('git',) + a, capture_output=True, text=True, check=True).stdout


def main(args):
    check = '--all-branches-merged' not in args
    dirs = [a for a in args if not a.startswith('--')]
    if not dirs:
        sys.exit(__doc__)
    runs, notrun = [], set()
    for d in dirs:
        t = {}
        skipped = {l.split('\t')[1] for l in open(d + '/summary.txt', errors='replace') if l.startswith('NOTRUN\t')}
        for line in open(d + '/timings.tsv', errors='replace').read().split('\n')[1:]:
            f = line.split('\t')
            if len(f) >= 4:
                key = f[3].strip()[:150]
                t[key] = max(t.get(key, 0.0), float(f[1]))
                if f[0] in skipped:  # a NOTRUN command measured nothing
                    notrun.add(key)
        runs.append(t)
    unmerged = {}
    if check:
        for br in git('branch', '--no-merged', 'HEAD', '--format=%(refname:short)', '--list', 'claude/*').split():
            for p in git('diff', '--name-only', 'HEAD...' + br, '--', 'tests').split():
                unmerged.setdefault(p, []).append(br)
    out, done, left = [], [], []
    for line in open('tests/budgets.tsv').read().split('\n'):
        f = line.split('\t')
        if len(f) >= 7 and not line.startswith('#') and f[4] == 'test-long':
            cmd, old = f[0].strip(), float(f[1])
            got = [r[cmd[:150]] for r in runs if cmd[:150] in r]
            if not got:
                left.append((cmd, 'in no run'))
            elif old > 1.5 * max(got) and new_budget(max(got)) < old:
                m = re.search(r'tests/[\w./-]+\.py', cmd) or re.search(r'\./(tests/[\w/-]+)', cmd)
                path = (m.group(1) + '.c' if m.groups() else m.group(0)) if m else None
                why = next((v for k, v in KEEP.items() if 'tests/' + k in cmd), None)
                why = why or next(('struck by name by the coordinator: its note records %g s' % v
                                   for k, v in NOTE.items() if k in cmd), None)
                why = why or next(('its note records %g s on this test file, above the new value %g' % (v, new_budget(max(got)))
                                   for k, v in NOTED.items() if k in cmd and v > new_budget(max(got))), None)
                if not why and cmd[:150] in notrun:
                    why = 'NOTRUN in a run'
                if not why and len(got) < len(runs):
                    why = 'in %d of %d runs' % (len(got), len(runs))
                if not why and path in unmerged:
                    why = 'test file changed on %s' % ', '.join(unmerged[path])
                if why:
                    left.append((cmd, why))
                else:
                    f[1] = '%g' % new_budget(max(got))
                    done.append((float(f[1]), old, max(got), cmd))
        out.append('\t'.join(f))
    open('tests/budgets.tsv', 'w').write('\n'.join(out))
    print('runs %d, rows lowered %d, left %d' % (len(runs), len(done), len(left)))
    print('\n| New | Old | Slowest | Command |\n|---|---|---|---|')
    for new, old, top, cmd in sorted(done, key=lambda r: r[0] - r[1]):
        print('| %g | %g | %.1f | `%s` |' % (new, old, top, cmd.replace('|', '\\|')))
    print('\n| Left as it is | Why |\n|---|---|')
    for cmd, why in left:
        print('| `%s` | %s |' % (cmd.replace('|', '\\|'), why))


assert new_budget(0.1) == 0.75 and new_budget(1.0) == 1.5 and new_budget(5.4) == 8.25
if __name__ == '__main__':
    main(sys.argv[1:])

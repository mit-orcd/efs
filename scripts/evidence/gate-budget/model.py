#!/usr/bin/env python3
"""What changes the budgeted gate total of tests/test_make_test_recipe.py.

  model.py                      from the repository root: the total today, and with
                                the name-matched exclusive commands in the pool
  model.py --refit REFIT.tsv    also with the rows of REFIT.tsv (from
                                timings.py --refit) lowered. Nothing is written.
"""
import contextlib, heapq, io, re, runpy, sys

with contextlib.redirect_stdout(io.StringIO()):
    g = runpy.run_path('tests/test_make_test_recipe.py')
cmds = [c.strip() for c in g['cmds'] if g['modeled_runs'](c)]


def total(budgets, exclusive):
    pool, alone = [], 0.0
    for c in cmds:
        b, s = budgets.get(c, (g['FAST_DEFAULT_S'], 1))[:2]
        if exclusive(c):
            alone += b
        else:
            pool.append((b, min(s, g['JOBS'])))
    pending = sorted(pool, key=lambda x: (-x[1], -x[0]))
    running, free, now = [], g['JOBS'], 0.0
    while pending:
        k = next((k for k, x in enumerate(pending) if x[1] <= free), None)
        if k is None:
            now, got = heapq.heappop(running)
            free += got
            continue
        b, s = pending.pop(k)
        heapq.heappush(running, (now + b, s))
        free -= s
    return max(e for e, _ in running) + alone


today = lambda c: bool(g['exclusive'].search(c))
# name matches that are not timing tests: RDMA unit tests and build introspection
rdma = lambda c: bool(re.search(r'rdma', c)) and c not in g['budgets']
intro = lambda c: bool(re.search(r'test_(bench_cli|bench_profile|storage_root_inventory|leak_gate|stage_evict_lru|make_test_recipe)\.py', c))
B = g['budgets']
base = total(B, today)
print('today %.0f' % base)
for name, drop in (('fast rdma-named commands pooled', rdma), ('six build-introspection rows pooled', intro),
                   ('both', lambda c: rdma(c) or intro(c))):
    print('%s: %.0f (-%.0f), commands %d' % (name, total(B, lambda c: today(c) and not drop(c)),
          base - total(B, lambda c: today(c) and not drop(c)), sum(today(c) and drop(c) for c in cmds)))
# the two unit tests that ran over 5 s, run alone; the build-introspection rows
# with no timing assertion and no recorded pool failure
victim = lambda c: bool(re.search(r'EFS_QUERY_DELTA_DIRS=1 |test_kv_lsm\s*$', c))
three = lambda c: bool(re.search(r'test_(make_test_recipe|storage_root_inventory|leak_gate)\.py', c))
# the three unit tests that write 190 to 340 MiB each within seconds
writer = lambda c: bool(re.search(r'test_kv_snap_import\s*$|test_snap_import_pump\s*$|test_raft_rotate_stall\.py', c))
for c in cmds:
    if writer(c) or three(c):
        print('row %s: %s' % (c, B[c][:3] if c in B else 'no row (fast)'))
print('victims: %s' % [c for c in cmds if victim(c)])
for name, ex in (('victims exclusive', lambda c: today(c) or victim(c)),
                 ('victims exclusive + three pooled', lambda c: victim(c) or (today(c) and not three(c))),
                 ('victims exclusive + three + rdma pooled', lambda c: victim(c) or (today(c) and not (three(c) or rdma(c)))),
                 ('writers exclusive', lambda c: today(c) or writer(c)),
                 ('writers exclusive + three pooled', lambda c: writer(c) or (today(c) and not three(c))),
                 ('writers exclusive + three + rdma pooled', lambda c: writer(c) or (today(c) and not (three(c) or rdma(c)))),
                 ('victims exclusive + six pooled', lambda c: victim(c) or (today(c) and not intro(c))),
                 ('victims exclusive + six + rdma pooled', lambda c: victim(c) or (today(c) and not (intro(c) or rdma(c))))):
    print('%s: %.0f (%+.0f)' % (name, total(B, ex), total(B, ex) - base))
# a second lane for two timer-bound exclusive tests: their 70 budget seconds run beside the rest
lane = lambda c: bool(re.search(r'test_read_proof_shutdown|test_opid_admission', c))
runner_b = lambda c: writer(c) or (today(c) and not three(c))
runner_br = lambda c: writer(c) or (today(c) and not (three(c) or rdma(c)))
rest = total(B, runner_b) - sum(B[c][0] for c in cmds if lane(c))  # assumes the other lane stays the longer one
print('second lane for %s + writers exclusive + three pooled (estimate): %.0f (%+.0f)' % (
    [c for c in cmds if lane(c)], rest, rest - base))
if sys.argv[1:2] == ['--refit']:
    rows = [l.rsplit('\t', 2) for l in open(sys.argv[2]).read().split('\n') if l]
    rows = [(k, float(b), flag) for c, b, flag in rows for k in B if k[:150] == c and float(b) < B[k][0]]
    def lowered(picked):
        new = dict(B)
        for k, b, _ in picked:
            new[k] = (b,) + B[k][1:]
        return new
    ok = [r for r in rows if r[2] == 'ok']
    for label, picked in (('rows without a slower host in their note', ok), ('all rows', rows)):
        for run, ex in (('today', today), ('writers excl + three pooled', runner_b), ('the same + rdma pooled', runner_br)):
            t = total(lowered(picked), ex)
            print('refit %d %s, runner %s: %.0f (%+.0f)' % (len(picked), label, run, t, t - base))
    # the fewest rows (greedy) that free 70 s with runner B
    got, left = [], list(ok)
    while left and base - total(lowered(got), runner_b) < 70:
        best = min(left, key=lambda r: (total(lowered(got + [r]), runner_b), r[1] - B[r[0]][0]))
        got.append(best)
        left.remove(best)
    print('greedy: %d rows + runner B: %.0f' % (len(got), total(lowered(got), runner_b)))
    for k, b, _ in got:
        print('  %g <- %g s=%d %s' % (b, B[k][0], B[k][1], k))

#!/usr/bin/env python3
"""K397: fsync() on a cluster with a working majority returns within D64's one 30 s no-progress budget (red until the fix).

POSIX terms. Call: fsync(fd) on a mount whose six-member cluster (tests/test_k106_accept_starved.py `sixcut`: member 1 restarted
first, members 2 and 3 starved of accept(), leaders handed over) still has a majority. Condition: the put-ticket admission is
tried again up to 50 times after each try ended with no progress. Required result (D64, docs/status/k/K397.md invariant): the
call returns 0, or EIO after ONE 30 s budget in which nothing moved for it; it never runs on for minutes, and it always
returns. Linux on xfs has no such wait at all (fsync() returns when the data is durable). Observed on devel: 260 s and 290 s,
not returned (xefs1).

This cell is the K106 `sixcut` scenario with one added assertion, made by reading the scenario's source and inserting the
check after its `wr.lost` assertion (the scenario's own file is another row's and stays untouched): every fsync() of the
writers must have ended within 30 s (+5 s of scheduling slack, times the harness SLOW factor); a call that never returns is
already a failure of the scenario (`wr.lost`, 120 s join). The 30 s is D64's budget, not a tuned bound.
usage (built tree, Linux, TMPDIR and EFS_STORE_ROOT set): python3 scripts/evidence/k397/sixcut_fsync_budget.py
A host-run driver (long: sixcut runs up to four episodes of about a minute each), so it is not in a make target.
Exit 0 only when the scenario passed with the check; the scenario's own failures (K395's hand-overs) also exit non-zero."""
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[3] / 'tests'
src = TESTS / 'test_k106_accept_starved.py'
text = src.read_text()
ANCHOR = "            if wr:\n                assert not wr.lost, f'write()/fsync()/close() failed: (start s, call, duration s, errno) {wr.lost}'\n"
CHECK = ("            if wr and CUT:\n"
         "                held = [(round(o[0] - wr.ops[0][0], 1), round(o[1], 1), o[2]) for o in wr.ops\n"
         "                        if o[3] == 'fsync' and o[1] > 30 * k.SLOW + 5]\n"
         "                assert not held, f'K397: fsync() ran past the 30 s budget (start s, duration s, errno): {held}'\n")
if text.count(ANCHOR) != 1:
    sys.exit('K397 cell: the anchor in test_k106_accept_starved.py moved (%d matches): update this cell' % text.count(ANCHOR))
sys.argv = [str(src), 'sixcut']
sys.path.insert(0, str(TESTS))
exec(compile(text.replace(ANCHOR, ANCHOR + CHECK), str(src), 'exec'), {'__name__': '__main__', '__file__': str(src)})

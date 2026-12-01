#!/usr/bin/env python3
"""python3 held_copy.py <run dir>: what became of the held PREPARE in one forced_prepare.py run of a tree patched by
trace_prepare_apply.py. Prints the release, member 3's lines about the copy, and every lane PREPARE verdict of that
transaction counted by member, lane group, coordinator group, rc and before or after the release; for an after-abort
run also the recovery lines."""
import collections, glob, json, re, sys
from pathlib import Path

d = Path(sys.argv[1])
logs = {Path(f).stem: Path(f).read_text(errors='replace').splitlines() for f in glob.glob(str(d / 'n[1-6].log'))}
run = (d / 'run.log').read_text()
out = json.loads(run.split('K205 forced ', 1)[1].splitlines()[0])
if out['case'].startswith('after-abort'):
    step = next(x for x in (d / 'steps.log').read_text().splitlines() if 'release efs_fault_fwd_hold_resend_file' in x)
    released, tx = step.split()[1], out['tx']
    print('second copy released', released, 'tx', tx)
else:
    n3 = logs['n3']
    # from `released`: the copy's answer can be logged before the `dispatched` line
    at = next(i for i, x in enumerate(n3) if 'HOLD_REQUEST_FILE released' in x)
    released = n3[at][11:23]
    print('held copy released', released)
    about = [x for x in n3[at:] if 'forwarded PREPARE refused' in x or 'k205-late answer' in x]
    if not about:
        sys.exit('member 3 logged nothing about the copy')
    print(' member 3:', about[0][11:200])
    tx = about[0].rsplit('tx=', 1)[1][:32]
seen = collections.Counter()
for node, lines in logs.items():
    for x in lines:
        m = re.search(r'k205-apply prepare kind=(\d+) lane=\d+ group=(\d+) coord_group=(-?\d+) rc=(-?\d+) tx=' + tx, x)
        if m:
            seen[(node, 'kind=' + m[1], 'group=' + m[2], 'coord_group=' + m[3], 'rc=' + m[4],
                  'after' if x[11:23] >= released else 'before')] += 1
for key, n in sorted(seen.items()):
    print(' ', *key, 'lanes', n)
if out['case'].startswith('after-abort'):
    for x in sorted(x for lines in logs.values() for x in lines if 'txn-recover ' in x and tx in x):
        print(' ', x[11:200])

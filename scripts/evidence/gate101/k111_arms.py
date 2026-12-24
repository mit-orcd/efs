#!/usr/bin/env python3
"""Count one K111 arm across driver calls (gate 6e). Each file is the stdout of one call of
scripts/evidence/k111/second_kill.py for this arm, in call order. A round counts as reached when a put
was in flight at the kill (first_put_seen), the member was killed (t_kill_M) and the write returned ok.
Every round counts for failures, reached or not: a VERDICT FAIL, a non-zero driver exit or a run with no
VERDICT line is a failure. Prints one line per call, a COUNT line, and a last line 'NEXT k': the rounds
to ask the next call for (0 when the arm is done). Exit 1 on any failure, 0 when reached >= target,
3 (NOTRUN) when the cap is reached with fewer than target reached, 2 while more calls are needed.
Usage: k111_arms.py --target 60 --cap 75 --arm 3 [--rc N:FILE ...] OUT [OUT ...]
A file's rc is read from the line 'RC <n>' the gate writes after each call (missing: counted as a failure)."""
import argparse, json, re, sys

ap = argparse.ArgumentParser()
ap.add_argument('--target', type=int, default=60)
ap.add_argument('--cap', type=int, default=75)
ap.add_argument('--arm', type=int, required=True)
ap.add_argument('files', nargs='*')
a = ap.parse_args()

reached = total = 0
failed = []
for n, path in enumerate(a.files, 1):
    rows, verdict, rc = [], None, None
    try:
        text = open(path, errors='replace').read()
    except OSError as e:
        text = ''; failed.append(f'call {n}: cannot read {path}: {e}')
    for line in text.splitlines():
        if line.startswith('{"round"'):
            rows.append(json.loads(line))
        elif line.startswith('VERDICT K111 '):
            verdict = line.split()[2]
        m = re.match(r'RC (\d+)$', line)
        if m:
            rc = int(m.group(1))
    got = sum(1 for r in rows if r.get('first_put_seen') and r.get('t_kill_M') and r.get('write') == 'ok')
    reached += got; total += len(rows)
    bad = verdict != 'PASS' or rc not in (0, None) or rc is None
    if bad:
        failed.append(f'call {n}: verdict {verdict} rc {rc}')
    print(f'CALL {n} arm {a.arm}: rows {len(rows)}, reached {got}, verdict {verdict}, rc {rc}')

need = max(0, a.target - reached)
room = max(0, a.cap - total)
nxt = min(need, room)
print(f'COUNT K111 arm {a.arm}: reached {reached} of {total} run (target {a.target}, cap {a.cap}; failures {len(failed)})')
for f in failed:
    print(f'FAILURE K111 arm {a.arm}: {f}')
if failed:
    rc_out = 1
elif reached >= a.target:
    rc_out = 0
elif nxt == 0:
    rc_out = 3
else:
    rc_out = 2
print(f'NEXT {nxt if rc_out == 2 else 0}')
sys.exit(rc_out)

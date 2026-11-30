#!/usr/bin/env python3
"""K209: scripts/evidence/k208/stuck_resolve.py with three counts taken from the members before the run's directory goes.

From the root of the built tree to measure:  python3 <this file> [seconds] [files]   (K208_GAP_S as there)
Printed after the members stop: order.py's census of each member's raft.log (log order, not apply verdicts: a late
PREPARE that apply answers without a stage still counts there); the `k209ev` lines of restage_hooks.py, if the tree
has them; and, with K209_STATE=<stuck_state binary>, the stages left in a copy of each member's store, with those
whose PUT ticket is PUBLISHED or RETIRED (a stage over an applied record: it can only be a stranded or a not yet
resolved re-stage). Exit status is stuck_resolve.py's.
"""
import collections, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
target, census = here.parent / 'k208/stuck_resolve.py', here / 'order.py'
src = target.read_text()
stop = '    c.stop_all()\n'
assert src.count(stop) == 1, 'stuck_resolve.py changed: the counts have no place to run'
src = src.replace(stop, stop + '    count_all(c.dir)\n')


def count_all(where):
    where = Path(where)
    for log in sorted(where.glob('n[0-9]/mdraft/log/raft.log')):
        print(f'{log.parts[-4]}:', flush=True)
        subprocess.run([sys.executable, str(census), str(log)], check=False)
    seen = collections.Counter()
    for log in where.glob('n[0-9].log'):
        seen.update(m.decode() for m in re.findall(rb'k209ev (\S+(?: ino=\S+ ci=\S+ ticket=\d+)?)', log.read_bytes()))  # a member's line starts with its time
    kinds = collections.Counter()
    for line, n in seen.items():
        word = line.split()[0]
        kinds[word + (' ' + line.split()[-1] if word == 'restaged' else '')] += n
    print(f'k209ev (summed over the members): {dict(sorted(kinds.items()))}', flush=True)
    state = os.environ.get('K209_STATE')
    for kv in sorted(where.glob('n[0-9]/mdraft/kv')) if state else []:
        with tempfile.TemporaryDirectory(prefix='efs-k209-kv-') as tmp:
            shutil.copytree(kv, f'{tmp}/kv')
            out = subprocess.run([state, f'{tmp}/kv'], capture_output=True, text=True, check=True).stdout
        states = re.findall(r'ticket rc=-?\d+ state=(\d+)', out)
        print(f'{kv.parts[-3]}: stages left {len(re.findall("^stage ", out, re.M))}, over a published or retired record '
              f'{sum(s in ("2", "4") for s in states)}', flush=True)


sys.argv = [str(target)] + sys.argv[1:]
exec(compile(src, str(target), 'exec'), {'__name__': '__main__', '__file__': str(target), 'count_all': count_all})

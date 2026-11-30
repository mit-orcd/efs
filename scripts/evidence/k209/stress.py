#!/usr/bin/env python3
"""K209: session K171's scripts/evidence/k208/stuck_resolve.py with the log census run on each member's raft.log
before the run's directory goes away.

From the root of the built tree to measure:  python3 <this file> <path of stuck_resolve.py> [seconds] [files]
(the script is on branch claude/k208-fsync-beside-shrink; K208_GAP_S as there). Exit status is that script's.
"""
import subprocess, sys
from pathlib import Path

target, census = Path(sys.argv[1]), Path(__file__).resolve().with_name('order.py')
src = target.read_text()
stop = '    c.stop_all()\n'
assert src.count(stop) == 1, 'stuck_resolve.py changed: the census has no place to run'
src = src.replace(stop, stop + '    census_all(c.dir)\n')


def census_all(where):
    for log in sorted(Path(where).glob('n[0-9]/mdraft/log/raft.log')):
        print(f'{log.parts[-4]}:', flush=True)
        subprocess.run([sys.executable, str(census), str(log)], check=False)


sys.argv = [str(target)] + sys.argv[2:]
exec(compile(src, str(target), 'exec'), {'__name__': '__main__', '__file__': str(target), 'census_all': census_all})

#!/usr/bin/env python3
"""python3 long.py <built tree> [seconds]: one process calling utimens() on one file, calls per second for each minute.

The cluster and environment of scripts/evidence/k205/rates.py (six members, one mount). Each minute prints the calls
that returned 0, the failures, and for every member the flushes slower than 100 ms and the compactions it logged in
that minute, as range/l0only x count (l0only=1 keeps deleted records, l0only=0 rewrites L1 and drops them), then its
last L0 and L1 file counts; stores_mib is each member directory's file bytes. EFS_K218_STOP=<path>: stop after the minute in which the path exists."""
from pathlib import Path

rates = Path(__file__).resolve().parent.parent / 'k205' / 'rates.py'
HEAD, TAIL = "    for op, n in CELLS:\n", "    assert c.leader_placement(1)"
LOOP = r"""    import re
    f = m.path / 'long'
    f.write_bytes(b'x')
    child = '''
import errno, os, sys, time
path, minutes, stop = sys.argv[1], int(sys.argv[2]), sys.argv[3]
start, v = time.monotonic(), 1700000000000000000
for minute in range(1, minutes + 1):
    done, failed = 0, []
    while time.monotonic() < start + 60 * minute:
        try:
            os.utime(path, ns=(v, v))
            done += 1
        except OSError as e:
            failed.append(errno.errorcode.get(e.errno, str(e.errno)))
        v += 1
    print(minute, done, len(failed), ','.join(sorted(set(failed))) or '-', flush=True)
    if os.path.exists(stop):
        break
'''
    at = {i: 0 for i in IDS}
    p = subprocess.Popen([sys.executable, '-c', child, str(f), str(int(SECONDS // 60)),
                          os.environ.get('EFS_K218_STOP', '/nonexistent')], stdout=subprocess.PIPE, text=True)
    for line in p.stdout:
        minute, done, failed, errs = line.split()
        said = []
        sizes = []
        for i in IDS:
            total = 0
            for d, _, names in os.walk(c.dir / f'n{i}'):
                for name in names:
                    try:
                        total += os.path.getsize(os.path.join(d, name))
                    except OSError:
                        pass
            sizes.append(f'{total / 2**20:.0f}')
            with open(c.dir / f'n{i}.log', 'rb') as h:
                h.seek(at[i])
                new = h.read()
                new = new[:new.rfind(b'\n') + 1]
                at[i] += len(new)
            new = new.decode(errors='replace')
            runs = collections.Counter(re.findall(r'kv-compact: start .*?range=(-?\d+) l0only=(\d)', new))
            last = re.findall(r'kv-compact: end .*?l0=(\d+) l1=(\d+) rc=0', new)
            slow = new.count('kv-flush: files=')
            if runs or slow:
                said.append(f'n{i}[flush>=100ms {slow}; ' + ' '.join(f'r{r}/{o}x{x}' for (r, o), x in sorted(runs.items()))
                            + (f'; l0={last[-1][0]} l1={last[-1][1]}' if last else '') + ']')
        print(f'LONG minute={minute} per_s={int(done) / 60:.1f} failed={failed} {errs} stores_mib={",".join(sizes)} '
              + ' '.join(said), flush=True)
    assert p.wait() == 0, 'the worker failed'
"""
source = rates.read_text()
assert source.count(HEAD) == 1 and source.count(TAIL) == 1, 'rates.py changed: anchor gone'
before, rest = source.split(HEAD)
source = before + LOOP + TAIL + rest.split(TAIL)[1]
exec(compile(source, str(rates), 'exec'))

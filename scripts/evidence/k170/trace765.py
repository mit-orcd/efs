"""Count IOR calls on workload files only. Run in the trace directory."""
import collections, re, sys
from pathlib import Path

for tag in sys.argv[1:]:
    calls = collections.defaultdict(list)
    times = []
    for rank in range(16):
        path = Path(f'{tag}.{rank}.trace')
        target = f'/mnt-0/{tag}.{rank:08d}>'
        count = 0
        for line in path.read_text().splitlines():
            if target not in line:
                continue
            m = re.fullmatch(r'(\d+\.\d+) (\w+)\(.*\)\s+= (-?\d+)(.*?) <([\d.]+)>',line)
            assert m, line
            start, kind, ret, reason, elapsed = m.groups()
            calls[kind].append((int(ret),reason.strip(),float(elapsed)))
            if kind == 'write':
                count += 1
                times.append((float(start), float(start)+float(elapsed)))
        assert count == 256, (path, count)
    print(tag, 'write-span', min(x for x,y in times),max(y for x,y in times))
    for kind, rows in calls.items():
        print(tag,kind,len(rows),collections.Counter((ret,why) for ret,why,t in rows),
              'longest_s',max(t for ret,why,t in rows))

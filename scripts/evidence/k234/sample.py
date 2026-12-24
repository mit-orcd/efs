#!/usr/bin/env python3
"""K234: sample a kept stalled cluster (many_files.py with K234_KEEP=1). Run from a built tree.
sample.py WORKDIR SECONDS [INTERVAL]   WORKDIR/stalled names the members and the reader mount. Every INTERVAL s (10):
per member and group: role, leader, term, commit, applied (efs-mgmt raft-status); one stat() of a file on the reader
mount in a thread (rc/errno, ms; EIO comes after 30 s); free memory; new dmesg lines about oom, hung task, blocked."""
import ast, re, subprocess, sys, threading, time, os
from pathlib import Path

work, secs = Path(sys.argv[1]), int(sys.argv[2])
step = int(sys.argv[3]) if len(sys.argv) > 3 else 10
info = dict(x.split('=', 1) for x in re.findall(r'(\w+=\S+(?: \[[^\]]*\])?)', (work / 'stalled').read_text()))
nodes = ast.literal_eval(re.search(r'nodes=(\[.*\])', (work / 'stalled').read_text()).group(1))
reader = Path(re.search(r'reader=(\S+)', (work / 'stalled').read_text()).group(1)) if 'reader=' in (work / 'stalled').read_text() else None
t0 = time.monotonic()
seen = set()


def stat_one(t, name):
    b = time.monotonic()
    try:
        os.stat(reader / name)
        r = 'rc=0'
    except OSError as e:
        r = f'rc=-1 errno={e.errno}'
    print(f'{t:5.0f}s stat {name} {r} ms={(time.monotonic() - b) * 1000:.0f}', flush=True)


i = 0
while time.monotonic() - t0 < secs:
    t = time.monotonic() - t0
    for n, ep in enumerate(nodes, 1):
        out = subprocess.run(['./efs-mgmt', 'raft-status', ep], capture_output=True, text=True).stdout
        for g in re.finditer(r'group (\d+) hosted=\d+ role=(\w+) leader=(-?\d+) term=(\d+) commit=(\d+) applied=(\d+)', out):
            print(f'{t:5.0f}s n{n} group{g[1]} role={g[2]} leader={g[3]} term={g[4]} commit={g[5]} applied={g[6]}', flush=True)
        if not out:
            print(f'{t:5.0f}s n{n} raft-status: no answer', flush=True)
    if reader:
        threading.Thread(target=stat_one, args=(t, f'stop-800-1-{(i * 37) % 800}'), daemon=True).start()
    mem = subprocess.run(['free', '-m'], capture_output=True, text=True).stdout.splitlines()[1].split()
    dm = [x for x in subprocess.run(['sudo', '-n', 'dmesg'], capture_output=True, text=True).stdout.splitlines()
          if re.search(r'(?i)oom|hung task|blocked for more|out of memory', x) and x not in seen]
    seen.update(dm)
    print(f'{t:5.0f}s mem total={mem[1]} used={mem[2]} free={mem[3]} avail={mem[6]} dmesg_new={dm[:3]}', flush=True)
    i += 1
    time.sleep(step)

#!/usr/bin/env python3
"""Read-only host/interference capture; output outside Git. No quiet verdict inferred."""
import argparse
import json
from pathlib import Path
import subprocess
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--count', type=int, default=1, choices=range(1, 61))
a = p.parse_args()
commands = [ ['date', '-u'], ['uname', '-a'], ['lscpu'], ['uptime'],
    ['ps', '-eo', 'user,pid,ppid,etimes,pcpu,pmem,args', '--sort=-pcpu'],
    ['findmnt'], ['ss', '-lntup'], ['df', '-hT'], ['free', '-m'] ]
paths = ['/proc/stat', '/proc/diskstats', '/proc/meminfo', '/proc/vmstat',
         '/proc/pressure/cpu', '/proc/pressure/io', '/proc/pressure/memory',
         '/sys/fs/xfs/dm-2/stats/stats', '/sys/fs/xfs/dm-2/log/log_head_lsn',
         '/sys/fs/xfs/dm-2/log/log_tail_lsn', '/sys/fs/xfs/sda/stats/stats']
for sample in range(a.count):
    started = time.monotonic()
    print(json.dumps(dict(sample=sample, monotonic=started, unix=time.time())), flush=True)
    for cmd in commands:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
            print(json.dumps(dict(command=cmd, rc=r.returncode, stdout=r.stdout, stderr=r.stderr)), flush=True)
        except (OSError, subprocess.TimeoutExpired) as e:
            print(json.dumps(dict(command=cmd, error=str(e))), flush=True)
    for path in paths:
        try:
            print(json.dumps(dict(path=path, text=Path(path).read_text())), flush=True)
        except OSError as e:
            print(json.dumps(dict(path=path, error=str(e))), flush=True)
    if sample + 1 < a.count:
        time.sleep(max(0, 5 - (time.monotonic() - started)))

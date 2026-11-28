#!/usr/bin/env python3
"""K171: run the unit tests that read client sources, as the Makefile invokes them.

usage: sliced_run.py <log directory> <jobs> <seconds per command>   (from the source root)

Selects every tests/test_*.py that names one of FILES, leaves out the ones that
start daemons or mounts, takes their command lines from `make -n test-all` and
runs each in its own process group under the time limit.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import signal
import subprocess
import sys
import time

FILES = (r'(write|bufpool|append|inode_rpc|node_cache|put_window|put_ticket_owner|'
         r'writeback|open|data_commit|ops|progress)\.c\b')
DAEMONS = {'test_k106_halt_fsync_live.py', 'test_k106_inflight_live.py',
           'test_k110_barrier_history.py', 'test_k129_dead_appender.py',
           'test_k171_close_slow_put.py', 'test_put_drain.py', 'test_u1_flush_direct_mounted.py'}

logs, jobs, limit = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
logs.mkdir(parents=True, exist_ok=True)
tests = sorted(str(p) for p in Path('tests').glob('test_*.py')
               if p.name not in DAEMONS and
               (re.search(FILES, p.read_text()) or re.match(r'test_k17[01]_', p.name)))
recipe = subprocess.run(['make', '-n', 'test-all'], check=True, capture_output=True,
                        text=True).stdout.splitlines()
commands, unwired = {}, []
for t in tests:
    found = [line.strip() for line in recipe if re.search(re.escape(t) + r'(?!\w)', line)]
    if not found:
        unwired.append(t)
    commands.update(dict.fromkeys(found))


def run(item):
    n, command = item
    start = time.time()
    with open(logs / f'{n:03}.log', 'w') as f:
        print(command, file=f, flush=True)
        child = subprocess.Popen(['bash', '-c', command], stdout=f, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        try:
            rc = child.wait(limit)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            rc = 'timeout'
    return n, rc, time.time() - start, command


with ThreadPoolExecutor(jobs) as pool:
    results = list(pool.map(run, enumerate(commands)))
for n, rc, seconds, command in results:
    print(f'{rc}\t{seconds:.1f}\t{n:03}\t{command}')
print(f'{len(tests)} test files, {len(unwired)} not in the recipe: {" ".join(unwired)}')
failed = sum(r[1] != 0 for r in results)
print(f'{len(results) - failed} of {len(results)} commands passed')
sys.exit(1 if failed else 0)

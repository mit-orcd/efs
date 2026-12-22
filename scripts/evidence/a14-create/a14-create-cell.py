# Run: python3.9 scripts/evidence/a14-create/a14-create-cell.py {setup,run} MOUNT NAME DIRS WORKERS SYNC_FLAG. Page: docs/status/2026-12/a14-lock-physical-empty-create-baseline.md.
import concurrent.futures
import json
import math
import os
from pathlib import Path
import sys
import threading
import time

mode, mount, name, dirs_arg, workers_arg, sync_arg = sys.argv[1:]
dirs, workers, use_sync = int(dirs_arg), int(workers_arg), int(sync_arg)
mount = Path(mount)
if not os.path.ismount(mount):
    raise RuntimeError(f'Not a mount: {mount}')
root = mount / name
parents = [root / f'd{i:02d}' for i in range(dirs)]
if mode == "setup":
    root.mkdir()
    for parent in parents:
        parent.mkdir()
    sys.exit(0)

def percentile(samples, n):
    ordered = sorted(samples)
    return ordered[math.ceil(len(ordered) * n) - 1] / 1e6

def run(count, prefix):
    ready = threading.Barrier(workers + 1)
    def worker(w):
        open_ns, sync_ns, total_ns = [], [], []
        ready.wait(timeout=120)
        for i in range(w, count, workers):
            file = parents[i % dirs] / f'{prefix}{i:08d}'
            start = time.perf_counter_ns()
            fd = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            opened = time.perf_counter_ns()
            try:
                if use_sync:
                    os.fsync(fd)
                synced = time.perf_counter_ns()
            finally:
                os.close(fd)
            end = time.perf_counter_ns()
            open_ns.append(opened - start)
            if use_sync:
                sync_ns.append(synced - opened)
            total_ns.append(end - start)
        return open_ns, sync_ns, total_ns
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = [pool.submit(worker, w) for w in range(workers)]
        start = time.perf_counter_ns()
        ready.wait(timeout=120)
        rows = [t.result() for t in tasks]
        duration = (time.perf_counter_ns() - start) / 1e9
    return duration, [[t for row in rows for t in row[k]] for k in range(3)]

duration, stages = run(1024, 'm')
print(json.dumps(dict(name=name, dirs=dirs, workers=workers, fsync=bool(use_sync),
    successful=1024, seconds=duration, creates_per_second=1024/duration,
    latency_ms={stage: [percentile(times, .5), percentile(times, .99)] if times else None
                for stage, times in zip(('create', 'fsync', 'cycle'), stages)})))

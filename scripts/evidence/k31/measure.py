import concurrent.futures
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

mount, peer, output = sys.argv[1:]
start = threading.Barrier(8)


def run(copy):
    command = [
        sys.executable, "tests/k31_rdma_mount_cell.py", mount, peer,
        "--rdma-dev", "mlx5_2", "--run-tag", f"k31-budget-{copy}",
    ]
    start.wait()
    began = time.monotonic()
    with (Path(output) / f"budget-{copy}.log").open("x") as log:
        rc = subprocess.call(command, stdout=log, stderr=subprocess.STDOUT)
    ended = time.monotonic()
    (Path(output) / f"budget-{copy}.rc").write_text(f"{rc}\n")
    return dict(copy=copy, start=began, end=ended, seconds=ended-began, rc=rc)


with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    results = list(pool.map(run, range(1, 9)))
wall_seconds = max(r["end"] for r in results) - min(r["start"] for r in results)
overlapped = max(r["start"] for r in results) < min(r["end"] for r in results)
print(json.dumps(dict(results=results, wall_seconds=wall_seconds, overlapped=overlapped)))
sys.exit(0 if overlapped and all(result["rc"] == 0 for result in results) else 1)

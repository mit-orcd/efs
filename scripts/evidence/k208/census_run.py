#!/usr/bin/env python3
"""K208 rerun: count how often a mounted run meets K209. Runs a script and, each time one of its clusters stops, prints
K209's census of that cluster's longest member raft.log (publication txids, chunk stages written again after their
RESOLVE, and TXN_RETIREs over such a stage) and the member log lines that refuse a decided publication.

    K209_ORDER=/path/order.py python3 census_run.py SCRIPT [ARGS]      (from the root of the built tree)

order.py is session K204's: git show claude/k204-truncate-pins-8bdca0:scripts/evidence/k209/order.py. A cluster whose
raft logs cannot be read prints "K209-census ... unreadable", never zeros."""
import os, re, runpy, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402

ORDER = os.environ['K209_ORDER']
REFUSED = re.compile(rb'txn-(?:finish|recover)[^\n]*resolve sh=\d+ dec=1 rc=-14')
stop_all = k33_daemons.Cluster.stop_all
seen = set()


def census(cluster):
    stop_all(cluster)
    top = Path(cluster.dir)
    logs = sorted(top.rglob('raft.log'), key=lambda p: p.stat().st_size)
    if top in seen or not top.exists():
        return
    seen.add(top)
    out = subprocess.run([sys.executable, ORDER, str(logs[-1])], capture_output=True, text=True) if logs else None
    line = next((x for x in (out.stdout.splitlines() if out else []) if x.startswith('census:')), 'unreadable')
    refused = sum(len(REFUSED.findall(p.read_bytes())) for p in top.rglob('n[0-9].log'))
    print(f'K209-census {top.parent.name}/{top.name} refused_lines={refused} {line}', flush=True)


k33_daemons.Cluster.stop_all = census
sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).resolve().parent))
runpy.run_path(sys.argv[0], run_name='__main__')

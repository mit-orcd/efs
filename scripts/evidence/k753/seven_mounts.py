#!/usr/bin/env python3
"""Run the existing K21 workload with K300 split placement and retain its logs."""

import os
from pathlib import Path
import runpy
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/evidence/v1"))

import common
import k33_daemons
from store_root import store_root

# Use the daemon built from stock devel. This workload uses no fault hooks.
k33_daemons.EFSD = ROOT / "efsd"
# The historical helper detaches lazily if the harness exits unexpectedly.
k33_daemons.JANITOR = k33_daemons.JANITOR.replace("'-uz'", "'-u'")

mount_base = Path(os.environ["K753_MOUNT_BASE"])
k33_daemons.mount_path = lambda work: mount_base / work.name

def separate_stores(log_dir):
    """Keep logs beside the test results and member stores on the data slot."""
    backing = Path(store_root())
    log_dir.mkdir()
    for node in range(1, 4):
        store = backing / f"n{node}"
        store.mkdir()
        (log_dir / store.name).symlink_to(store, target_is_directory=True)
    return log_dir


k33_daemons.store_dir = separate_stores
form_cluster = common.form
start_member = k33_daemons.Cluster.start
stop_cluster = k33_daemons.Cluster.stop_all


def record_phase(label, cluster):
    print(f"K753 {label} unix={time.time():.6f}", flush=True)
    for node in cluster.procs:
        log = cluster.dir / f"n{node}.log"
        if log.is_file():
            print(f"K753 {label} {log} bytes={log.stat().st_size}", flush=True)


def form(cluster, *args, **kwargs):
    form_cluster(cluster, *args, **kwargs)
    for group, member in zip((0, 2), map(int, os.environ["K300_PLACE"].split(","))):
        common.place_leaders(cluster, member, groups=(group,))
    record_phase("workload-start", cluster)


def start(cluster, node, *args, **kwargs):
    kwargs["store"] = str(Path(os.environ["EFS_STORE_ROOT"]) / f"n{node}")
    return start_member(cluster, node, *args, **kwargs)


def stop(cluster):
    record_phase("member-stop", cluster)
    stop_cluster(cluster)


common.form = form
k33_daemons.Cluster.start = start
k33_daemons.Cluster.stop_all = stop
entry = ROOT / "scripts/evidence/k21/seven_clients.py"
sys.argv[0] = str(entry)
runpy.run_path(str(entry), run_name="__main__")

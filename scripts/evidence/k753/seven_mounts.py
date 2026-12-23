#!/usr/bin/env python3
"""Attach the existing K21 seven-mount workload to three private members."""

import os
from pathlib import Path
import runpy
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/evidence/v1"))

import common
import k33_daemons

# Only the seven mounts are owned by this process. The controller handles members.
k33_daemons.JANITOR = k33_daemons.JANITOR.replace("'-uz'", "'-u'")


class AttachedCluster(k33_daemons.Cluster):
    def __init__(self, work, env):
        self.dir = Path(os.environ["K753_NODE_LOGS"])
        self.mnt = Path(os.environ["K753_MOUNT_BASE"]) / work.name
        self.env = env
        endpoints = os.environ["K753_ENDPOINTS"].split(",")
        self.hosts = {i: endpoint.rsplit(":", 1)[0] for i, endpoint in enumerate(endpoints, 1)}
        self.ports = {i: int(endpoint.rsplit(":", 1)[1]) for i, endpoint in enumerate(endpoints, 1)}
        assert len(self.ports) == 3
        self.procs = {}
        self.mounts = []
        self.mount_logs = []
        self.notes = []
        self.unmount_failures = []
        self.dead = None
        self._log_starts = {}

    def stop_all(self):
        record_phase("member-stop", self)
        self._cleanup_mounts()
        self._report()
        if self.unmount_failures:
            print("VERDICT K753-cleanup FAIL " + "; ".join(self.unmount_failures), flush=True)


def record_phase(label, cluster):
    print(f"K753 {label} unix={time.time():.6f}", flush=True)
    for node in cluster.ports:
        log = cluster.dir / f"n{node}.log"
        print(f"K753 {label} {log} bytes={log.stat().st_size}", flush=True)


def attach(args, name, ids, env):
    assert len(ids) == 3
    return AttachedCluster(args.work, env)


def form(cluster, ids, **kwargs):
    for node in ids:
        cluster.wait_log(node, r"raft-host: formed: 3 members")
    for group, member in zip((0, 2), map(int, os.environ["K300_PLACE"].split(","))):
        common.place_leaders(cluster, member, groups=(group,))
    placement = cluster.leader_placement(1)
    print(f"K753 placement {placement}", flush=True)
    record_phase("workload-start", cluster)


common.cluster = attach
common.form = form
entry = ROOT / "scripts/evidence/k21/seven_clients.py"
sys.argv[0] = str(entry)
runpy.run_path(str(entry), run_name="__main__")

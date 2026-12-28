#!/usr/bin/env python3
"""Client mounts and isolated member snapshots, adapted from the #619 harness."""
from contextlib import contextmanager
import re
import subprocess
import time


def call(args, env=None, timeout=45):
    return subprocess.run(args, env=env, timeout=timeout, check=True,
                          capture_output=True, text=True).stdout


@contextmanager
def mounted(binary, endpoints, root, log, env):
    root.mkdir()
    with log.open("xb") as output:
        proc = subprocess.Popen([binary, *endpoints, root, "-f"],
                                env=env, stdout=output, stderr=output)
        completed = False
        try:
            for _ in range(400):
                if proc.poll() is not None:
                    raise RuntimeError(f"mount exited: {log}")
                if root.is_mount():
                    break
                time.sleep(0.1)
            else:
                raise TimeoutError(f"mount readiness: {log}")
            yield root
            completed = True
        finally:
            if root.is_mount():
                call(["fusermount3", "-u", root], timeout=60)
            if proc.poll() is None:
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=20)
            root.rmdir()
            if completed and proc.returncode:
                raise RuntimeError(f"client exited {proc.returncode} during unmount: {log}")


def snapshot(mgmt, endpoints, env):
    counters = {}
    commits = {}
    rdma_rx_bytes = {}
    for endpoint in endpoints:
        out = call([mgmt, "io-stats", endpoint], env)
        counters[endpoint] = {
            name: {"ops": int(ops), "bytes": int(count), "errors": int(errors)}
            for name, ops, count, errors in re.findall(
                r"^\s*(put_chunk|get_chunk)\s+ops=(\d+) bytes=(\d+) errors=(\d+)",
                out, re.M)
        }
        rx = re.search(r"\bdata_rx_bytes=(\d+)", out)
        if rx:
            rdma_rx_bytes[endpoint] = int(rx[1])
        if set(counters[endpoint]) != {"put_chunk", "get_chunk"}:
            raise ValueError(f"missing member IO counters: {endpoint}")
        status = call([mgmt, "raft-status", endpoint], env)
        for group, commit in re.findall(
            r"group (\d+) hosted=1 role=\S+ leader=-?\d+ term=\d+ commit=(\d+)", status
        ):
            commits[group] = max(commits.get(group, 0), int(commit))
    if not commits:
        raise ValueError("missing Raft commit counters")
    return {"members": counters, "commits": commits, "rdma_rx_bytes": rdma_rx_bytes}

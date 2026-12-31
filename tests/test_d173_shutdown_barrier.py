#!/usr/bin/env python3
"""D173: a member that cannot make its metadata durable at shutdown exits 4 with barrier-failed."""
import os
from pathlib import Path
import subprocess
import sys
from fixture_work import fixture_work
import tempfile
import time

from k33_daemons import MGMT, Cluster

# Every sync of the KV log (mdraft/kv/) fails once the file D173_FAIL_SYNC names exists.
FAIL_SYNC = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static int failing(int fd) {
    const char *gate = getenv("D173_FAIL_SYNC");
    char link[64], path[4096];
    if (!gate || access(gate, F_OK)) return 0;
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, path, sizeof(path) - 1);
    if (n < 0) return 0;
    path[n] = 0;
    return strstr(path, "/mdraft/kv/") != NULL;
}
#define FAIL_OR_CALL(name) \
    int name(int fd) { \
        static int (*real)(int); \
        if (!real) real = (int (*)(int))dlsym(RTLD_NEXT, #name); \
        if (failing(fd)) { errno = EIO; return -1; } \
        return real(fd); \
    }
FAIL_OR_CALL(fsync)
FAIL_OR_CALL(fdatasync)
"""


def main(work, metadata):
    mode = "metadata-only" if metadata else "full"
    options = dict(quota=None, args=("--metadata-only",)) if metadata else {}
    shim = work / "fail_sync.so"
    subprocess.run([os.environ.get("CC", "cc"), "-shared", "-fPIC", "-x", "c", "-", "-o", str(shim), "-ldl"],
                   input=FAIL_SYNC, text=True, check=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("EFS_FAULT_")}
    env["EFS_TRANSPORT"] = "tcp"
    gate = work / "fail"
    cluster = Cluster(work, "barrier", [1, 2, 3], env)

    def mgmt(*args):
        return subprocess.run([str(MGMT), *args], env=env, capture_output=True, text=True, timeout=60)

    try:
        preload = {"LD_PRELOAD": str(shim), "D173_FAIL_SYNC": str(gate)}
        cluster.start(1, **options)
        cluster.start(2, join=1, **options)
        cluster.start(3, join=1, extra_env=preload, **options)
        cluster.wait_voters([1, 2, 3], lambda i, g: len(g) >= 2 and all(v == 7 for _, v in g.values()))
        deadline = time.monotonic() + 40  # as test_w153_formation: mkfs answers once a leader is elected
        while "raft-mkfs rc=0 " not in mgmt("raft-mkfs", cluster.ep(1)).stdout:
            assert time.monotonic() < deadline, cluster.last_run(1)[-3000:]
            time.sleep(0.5)
        gate.touch()  # before the create: member 3 applies it and can never make it durable
        mgmt("raft-create", cluster.ep(1), "1", "f")
        cluster.wait_log(3, r"raft-host: kv wal fsync failed|captured KV prefix persistence failed", timeout=40)
        process = cluster.procs.pop(3)
        process.terminate()
        rc = process.wait(timeout=60)
        root = cluster.store / "n3"
        record = ((root / "mdraft" if metadata else root) / "log/efsd.exit").read_text()
        log = cluster.last_run(3)
        assert "shutdown durability failed" in log or "persistence failed during drain" in log, log[-3000:]
        assert rc == 4 and "outcome=barrier-failed" in record and "metadata_persist=failed" in record, (rc, record)
        print(f"{mode} unpersisted metadata at shutdown: exit 4, barrier-failed PASS")
    finally:
        cluster.stop_all()


if __name__ == "__main__":
    if sys.platform != "linux":
        sys.exit("D173 shutdown-barrier test requires Linux")
    for metadata in (False, True):
        with fixture_work(prefix="d173-barrier-") as tmp:
            main(Path(tmp), metadata)

#!/usr/bin/env python3
"""Self-test: the destructive cluster scripts refuse without EFS_EXCLUSIVE_HOSTS.

Mac only, no host. Every script runs with stub ssh, rsync, pkill, killall,
fusermount3, edelete and a recording EFS_SSH on PATH, and with HOME set to an
empty temp dir, so a missing guard cannot reach a real host. Each case must
exit 2 and record no call. Cases: no variable; a list missing one host.
"""
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUBS = ["ssh", "rsync", "pkill", "killall", "fusermount3", "edelete"]

SERVERS = ["fcstor003", "fcstor004", "fcstor005", "fcstor006"]
# wipe_cluster.sh and run_tests.sh name hosts with the .ib suffix
IB_CLIENTS = [f"fcstor{n:03d}.ib" for n in range(3, 16)]
IB_SERVERS = [f"{h}.ib" for h in SERVERS]
WIPE_FULL = IB_CLIENTS + IB_SERVERS  # clients include the servers
WIPE_PARTIAL = [h for h in WIPE_FULL if h != "fcstor015.ib"]
RUN_TESTS_FULL = [f"fcstor{n:03d}.ib" for n in range(7, 16)] + IB_SERVERS + ["node9901.ib"]
RUN_TESTS_PARTIAL = [h for h in RUN_TESTS_FULL if h != "node9901.ib"]
# cluster.sh and roll_efsd.sh name hosts without the suffix
CLUSTER_FULL = SERVERS + [f"fcstor{n:03d}" for n in range(3, 16)]
CLUSTER_PARTIAL = [h for h in CLUSTER_FULL if h != "fcstor015"]
ROLL_PARTIAL = SERVERS[:3]  # missing fcstor006


def make_stubs(d: Path, log: Path) -> None:
    d.mkdir(parents=True, exist_ok=True)
    for name in STUBS:
        p = d / name
        p.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\nexit 0\n')
        p.chmod(p.stat().st_mode | stat.S_IEXEC)


def run(script: str, args: list[str], exclusive: str | None, stubdir: Path,
        log: Path, home: Path) -> subprocess.CompletedProcess:
    env = {
        "PATH": f"{stubdir}:/usr/bin:/bin",
        "HOME": str(home),
        "EFS_SSH": str(stubdir / "ssh"),
    }
    if exclusive is not None:
        env["EFS_EXCLUSIVE_HOSTS"] = exclusive
    cmd = ["bash", str(ROOT / script), *args]
    return subprocess.run(cmd, env=env, capture_output=True, text=True,
                          timeout=60, cwd=str(home))


def cases():
    # (label, script, args, EFS_EXCLUSIVE_HOSTS value or None)
    partial_roll = " ".join(ROLL_PARTIAL)
    partial_wipe = " ".join(WIPE_PARTIAL)
    partial_run = " ".join(RUN_TESTS_PARTIAL)
    yield "roll_efsd no hosts", "tests/roll_efsd.sh", [], None
    yield "roll_efsd no variable", "tests/roll_efsd.sh", ["1", "2", "3", "4"], None
    yield "roll_efsd list missing fcstor006", "tests/roll_efsd.sh", ["1", "2", "3", "4"], partial_roll
    yield "cluster start no variable", "tests/cluster.sh", ["start"], None
    yield "cluster start missing fcstor015", "tests/cluster.sh", ["start"], " ".join(CLUSTER_PARTIAL)
    yield "run_tests posix no variable", "tests/run_tests.sh", ["posix"], None
    yield "run_tests posix missing node9901", "tests/run_tests.sh", ["posix"], partial_run
    yield "wipe no run name", "tests/wipe_cluster.sh", [], None
    yield "wipe run name with slash", "tests/wipe_cluster.sh", ["a/b"], None
    yield "wipe run name star", "tests/wipe_cluster.sh", ["*"], None
    yield "wipe no variable", "tests/wipe_cluster.sh", ["runx"], None
    yield "wipe list missing fcstor015", "tests/wipe_cluster.sh", ["runx"], partial_wipe
    yield "run_fs_matrix no variable", "tests/perf/tcp_rdma/run_fs_matrix.sh", [], None
    yield "run_fs_matrix list missing writer", "tests/perf/tcp_rdma/run_fs_matrix.sh", [], "fcstor007.ib"


def main() -> int:
    failures = []
    with tempfile.TemporaryDirectory(prefix="guard-selftest-") as td:
        base = Path(td)
        stubdir = base / "bin"
        log = base / "calls.log"
        home = base / "home"
        home.mkdir()
        make_stubs(stubdir, log)
        n = 0
        for label, script, args, excl in cases():
            n += 1
            if log.exists():
                log.unlink()
            r = run(script, args, excl, stubdir, log, home)
            calls = log.read_text() if log.exists() else ""
            ok = r.returncode == 2 and not calls.strip()
            if not ok:
                failures.append(f"{label}: rc={r.returncode} calls={calls!r} err={r.stderr.strip()!r}")
            print(("PASS" if ok else "FAIL"), label, f"rc={r.returncode}", r.stderr.strip().splitlines()[-1:] or [""])
        print(f"{n - len(failures)}/{n} guard cases refused with exit 2 and no calls")
    for f in failures:
        print("FAIL", f, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

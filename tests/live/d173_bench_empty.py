"""Create and read past the old report limit on a running metadata-only cluster.

Run with one seed address. Leaves ten new directories and 10,000 empty files.
"""
from pathlib import Path
import argparse
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", help="member address:port")
    seed = parser.parse_args().seed
    status = subprocess.check_output([ROOT / "efs-mgmt", "status", seed],
                                     text=True, timeout=30)
    if "Fragments: metadata only" not in status or "group 0 ready, group 2 ready" not in status:
        sys.exit("requires a ready metadata-only test cluster")

    # Generic data staging used to fill 8,192 slots and wait for a report
    # that metadata-only members will never accept.
    run = subprocess.run([ROOT / "efs-bench", "--meta", seed, "--files", "10000",
                          "--dirs", "10", "--workers", "4", "--phases",
                          "create,stat,readdir", "--keep"],
                         capture_output=True, text=True, timeout=450)
    print(run.stdout, end="")
    for line in run.stderr.splitlines():
        if not line.startswith("session uuid="):
            print(line, file=sys.stderr)
    run.check_returncode()
    if any(marker in run.stderr for marker in ("report-pressure", "report-admission timeout",
                                               "proto type=67 rtype=251")):
        sys.exit("unexpected chunk report activity")
    phases = {}
    for line in run.stdout.splitlines():
        if line.startswith("BENCH_OK kind=meta "):
            fields = dict(re.findall(r"(\w+)=(\S+)", line))
            phases[fields["phase"]] = (int(fields["ops"]), int(fields["fail"]))
    if phases != {"mkdir": (10, 0), "create": (10000, 0),
                  "stat": (10000, 0), "readdir": (10000, 0)}:
        sys.exit(f"unexpected operation totals: {phases}")
    print("PASS 10000 empty creates, lookups and listed entries")


if __name__ == "__main__":
    main()

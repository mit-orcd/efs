#!/usr/bin/env python3
"""Read and validate authoritative settled A11-FRAG representation."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time


def resolve(mgmt, endpoints, length, inode):
    deadline = time.monotonic() + 20
    while True:
        rows = try_resolve(mgmt, endpoints, length, inode)
        if rows is not False:
            return rows
        if time.monotonic() >= deadline:
            raise ValueError(f"no successful authoritative mapping for {length}, inode {inode}")
        time.sleep(1)


def try_resolve(mgmt, endpoints, length, inode):
    for endpoint in endpoints:
        try:
            reply = subprocess.run(
                [mgmt, "raft-getchunks", endpoint, str(inode)],
                capture_output=True, text=True, timeout=8, check=False,
            )
        except subprocess.TimeoutExpired:
            continue
        if reply.returncode == 0 and reply.stdout.startswith("raft-getchunks status=0 "):
            rows = [line.strip() for line in reply.stdout.splitlines()[1:]]
            chunk_ids = [int(match[1]) for row in rows
                         if (match := re.match(r"ci=(\d+) ", row))]
            if chunk_ids != list(range((length + 131071) // 131072)):
                raise ValueError(f"unexpected chunk indexes for {length}: {rows}")
            packed = [row for row in rows if row.startswith("packed segment=")]
            if bool(packed) != (length <= 16384):
                return None
            return rows
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("mgmt")
    parser.add_argument("endpoints", nargs="+")
    parser.add_argument("--wait", type=int, default=0)
    args = parser.parse_args()
    cohort = [tuple(map(int, row.split())) for row in args.manifest.read_text().splitlines()]
    if [name for name, _, _ in cohort] != [1, 4095, 4096, 4097, 16384, 23552, 115712, 1048576]:
        raise ValueError("unexpected settled test manifest")
    deadline = time.monotonic() + args.wait
    while True:
        snapshot = {}
        for name, inode, length in cohort:
            if name != length:
                raise ValueError("invalid seed manifest")
            rows = resolve(args.mgmt, args.endpoints, length, inode)
            if rows is None:
                break
            snapshot[length] = {"inode": inode, "rows": rows}
        else:
            print(json.dumps(snapshot, sort_keys=True, indent=2))
            return
        if time.monotonic() >= deadline:
            raise TimeoutError(f"representation did not settle at length {length}")
        time.sleep(2)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Capture a private cohort's publication times, mappings and store objects."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

SLOT = Path("/data1/09")
STORE = SLOT / "a11_frag_steadycost_1218"


def seed(mount, length):
    if not mount.is_mount():
        raise ValueError("expected the exact private EFS mount")
    folder = mount / f"a11_frag_steadycost_{length}"
    folder.mkdir()
    rows = []
    for i in range(16):
        body = bytes(1 + ((j * 71 + i * 13) % 251) for j in range(length))
        with (folder / str(i)).open("xb") as file:
            file.write(body)
            file.flush()
            os.fsync(file.fileno())
            rows.append({"inode": os.fstat(file.fileno()).st_ino,
                         "fsync_ns": time.monotonic_ns()})
        if (folder / str(i)).read_bytes() != body:
            raise IOError("seed payload mismatch")
    return rows


def maps(kg, endpoints, manifest):
    result = {}
    for file in manifest:
        inode = file["inode"]
        for endpoint in endpoints:
            call = subprocess.run([kg, "raft-getchunks", endpoint, str(inode)],
                                  capture_output=True, text=True, timeout=8)
            if call.returncode == 0 and call.stdout.startswith("raft-getchunks status=0 "):
                break
        else:
            raise ValueError(f"no authoritative mapping for {inode}")
        refs = re.findall(r"packed segment=(\d+) gen=(\d+) group=(\d+) offset=(\d+) len=(\d+)", call.stdout)
        if len(refs) > 1 or "packed reference malformed" in call.stdout:
            raise ValueError(f"unexpected packed references for {inode}")
        result[inode] = {"at_ns": time.monotonic_ns(),
                         "packed": list(map(int, refs[0])) if refs else None,
                         "rows": call.stdout.splitlines()[1:]}
    return result


def scan():
    if not SLOT.is_mount() or not STORE.is_dir() or STORE.resolve() != STORE:
        raise ValueError("expected the exact owned mounted-store path")
    before = os.statvfs(SLOT)
    chunks, segments = {}, {}
    for path in (STORE / "data").rglob("*"):
        try:
            status = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(status.st_mode):
            continue
        rel = path.relative_to(STORE)
        parts = rel.parts
        count = None
        if parts[:3] == ("data", "exports", "1") and len(parts) == 10:
            inode = str(int("".join(parts[3:8])))
            chunks[inode] = chunks.get(inode, 0) + status.st_blocks * 512
        if parts[:2] == ("data", "segments") and len(parts) == 5:
            sid, gen, role = map(lambda x: int(x, 16), parts[-1].split("."))
            if role == 0:
                with path.open("rb") as file:
                    header = file.read(28)
                if len(header) != 28 or header[:8] != b"EFSPACK1":
                    raise IOError(f"invalid packed header {rel}")
                count = int.from_bytes(header[24:28], "big")
            segments[f"{sid}/{gen}/{int(parts[2][1:])}/{role}"] = [status.st_blocks * 512, count]
    after = os.statvfs(SLOT)
    return {"free_before_bytes": before.f_bfree * before.f_frsize,
            "free_after_bytes": after.f_bfree * after.f_frsize,
            "chunks": chunks, "segments": segments}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="mode", required=True)
    put = sub.add_parser("seed")
    put.add_argument("mount", type=Path)
    put.add_argument("length", type=int, choices=(1, 4095, 4096, 4097, 16384, 23552, 115712))
    mapping = sub.add_parser("map")
    mapping.add_argument("mgmt")
    mapping.add_argument("manifest", type=Path)
    mapping.add_argument("endpoints", nargs="+")
    sub.add_parser("scan")
    args = ap.parse_args()
    if args.mode == "seed":
        result = seed(args.mount, args.length)
    elif args.mode == "map":
        result = maps(args.mgmt, args.endpoints, json.loads(args.manifest.read_text()))
    else:
        result = scan()
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Emit raw JSON for one mounted cohort or one backing-slot snapshot."""
import argparse
import json
import os
from pathlib import Path
import re
import stat

LENGTHS = (1, 4095, 4096, 4097, 16 * 1024, 23 * 1024, 113 * 1024, 1024 * 1024)


def census(slot, run):
    if not re.fullmatch(r"/data1/[0-9]{2}", str(slot)) or not slot.is_mount():
        raise ValueError("expected an exact numbered backing-slot mount")
    store = slot / run
    if not run.startswith("a11_frag_") or Path(run).name != run or not store.is_dir():
        raise ValueError("expected an existing task-specific store under the slot")
    before = os.statvfs(slot)
    objects = []
    for path in sorted((store / "data").rglob("*")):
        entry = path.lstat()
        if stat.S_ISREG(entry.st_mode):
            objects.append({
                "path": str(path.relative_to(store)),
                "apparent_bytes": entry.st_size,
                "allocated_bytes": entry.st_blocks * 512,
            })
    after = os.statvfs(slot)
    return {
        "slot": str(slot),
        "before_free_bytes": before.f_bfree * before.f_frsize,
        "after_free_bytes": after.f_bfree * after.f_frsize,
        "objects": objects,
    }


def write_cohort(mount, length, count):
    if not mount.is_mount():
        raise ValueError("expected one private EFS mount")
    cohort = mount / f"a11_frag_cohort_{length}"
    cohort.mkdir()
    objects = []
    for index in range(count):
        data = bytes(1 + ((i * 71 + index * 13) % 251) for i in range(length))
        path = cohort / str(index)
        with path.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        entry = path.stat()
        if entry.st_size != length or path.read_bytes() != data:
            raise IOError(f"cohort readback mismatch at {path}")
        objects.append({"path": str(path.relative_to(mount)), "inode": entry.st_ino})
    return {"length": length, "count": count, "files": objects}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="mode", required=True)
    snapshot = subparsers.add_parser("snapshot")
    snapshot.add_argument("slot", type=Path)
    snapshot.add_argument("run")
    create = subparsers.add_parser("create")
    create.add_argument("mount", type=Path)
    create.add_argument("length", type=int, choices=LENGTHS)
    create.add_argument("count", type=int)
    args = parser.parse_args()
    if args.mode == "snapshot":
        result = census(args.slot, args.run)
    else:
        if args.count < 1:
            parser.error("cohort count must be positive")
        result = write_cohort(args.mount, args.length, args.count)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()

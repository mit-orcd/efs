#!/usr/bin/env python3
"""Reduce per-member settled allocation and poll-observed transition times."""
import argparse
import json
from pathlib import Path
from statistics import median

from a11_frag_steadycost_live import HOSTS, LENGTHS, bytes_for


def seconds(values):
    return f"{min(values):.2f}/{median(values):.2f}/{max(values):.2f}"


def summaries(row):
    length, manifest, frames = row["length"], row["manifest"], row["history"]
    first, last = frames[0], frames[-1]
    initial = bytes_for(manifest, first)
    settled = bytes_for(manifest, last)
    ids = {str(row["inode"]) for row in manifest}
    first_packed = next((frame for frame in frames if all(
        frame["mapping"][ino]["packed"] for ino in ids)), None)
    retained = bytes_for(manifest, first_packed) if first_packed else None
    for host in HOSTS:
        base = row["before"][host]["free_after_bytes"]
        start = first["members"][host]["free_after_bytes"]
        end = last["members"][host]["free_after_bytes"]
        init = sum(initial[host]["originals"].values()) / 16
        segment = sum(settled[host]["segments"].values()) / 16
        original = sum(settled[host]["originals"].values()) / 16
        retained_at_switch = sum(retained[host]["originals"].values()) / 16 if retained else 0
        yield (f"| {length} | {host} | {init:.2f} | {(base-start)/16:.2f} | "
               f"{segment:.2f} | {retained_at_switch:.2f} | {original:.2f} | {(base-end)/16:.2f} |")


def timing(row):
    if row["length"] > 16384:
        return
    pack, reclaimed = [], []
    for file in row["manifest"]:
        inode, start = str(file["inode"]), file["fsync_ns"]
        packed = next((frame for frame in row["history"] if frame["mapping"][inode]["packed"]), None)
        if packed is None:
            return
        freed = next((frame for frame in row["history"] if frame["mapping"][inode]["packed"]
                      and all(inode not in snap["chunks"] for snap in frame["members"].values())), None)
        if freed is None:
            return
        pack.append((packed["mapping"][inode]["at_ns"] - start) / 1e9)
        reclaimed.append((freed["at_ns"] - start) / 1e9)
    print(f"| {row['length']} | {seconds(pack)} | {seconds(reclaimed)} |")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("raw", type=Path)
    args = ap.parse_args()
    rows = [json.loads((args.raw / f"{size}.json").read_text())
            for size in LENGTHS if (args.raw / f"{size}.json").is_file()]
    for row in rows:
        print(*summaries(row), sep="\n")
    for row in rows:
        timing(row)


if __name__ == "__main__":
    main()

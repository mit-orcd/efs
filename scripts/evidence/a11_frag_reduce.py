#!/usr/bin/env python3
"""Validate all cohort stripes and summarize each member's allocation."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

HOSTS = ("fcstor011", "fcstor012", "fcstor013")
LENGTHS = (1, 4095, 4096, 4097, 16384, 23552, 115712, 1048576)
CHUNK = 128 * 1024


def read(path):
    return json.loads(path.read_text())


def cohort_row(directory, length):
    cohort = read(directory / f"cohort-{length}.json")
    count = cohort["count"]
    inodes = {file["inode"] for file in cohort["files"]}
    if cohort["length"] != length or len(inodes) != count:
        raise ValueError(f"invalid cohort manifest at length {length}")
    chunks = (length + CHUNK - 1) // CHUNK
    stripes = defaultdict(list)
    cells = []
    for host in HOSTS:
        before = read(directory / f"{host}-{length}-before.json")
        after = read(directory / f"{host}-{length}-after.json")
        old = {entry["path"] for entry in before["objects"]}
        current = {entry["path"]: entry for entry in after["objects"]}
        if not old <= current.keys():
            raise ValueError(f"object disappeared on {host} at length {length}")
        allocated = 0
        for path in current.keys() - old:
            parts = Path(path).parts
            if parts[:3] != ("data", "exports", "1") or len(parts) != 10:
                raise ValueError(f"unexpected new object {path}")
            inode = int("".join(parts[3:8]))
            chunk, role, generation = (int(value) for value in parts[-1].split("."))
            if inode not in inodes or chunk not in range(chunks):
                raise ValueError(f"object outside cohort {path}")
            stripes[inode, chunk].append((host, role, generation))
            record = current[path]
            if record["apparent_bytes"] != CHUNK // 2 + 4096:
                raise ValueError(f"unexpected fragment length {path}")
            allocated += record["allocated_bytes"]
        delta = before["after_free_bytes"] - after["after_free_bytes"]
        cells.extend((allocated // count, delta // count))
    if len(stripes) != count * chunks:
        raise ValueError(f"missing stripes at length {length}")
    for key, values in stripes.items():
        if (len(values) != 3 or {row[0] for row in values} != set(HOSTS)
                or {row[1] for row in values} != {0, 1, 2}
                or len({row[2] for row in values}) != 1):
            raise ValueError(f"invalid stripe {key}: {values}")
    return length, *cells


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    print("idle delta bytes:", *(
        read(directory / f"{host}-idle0.json")["after_free_bytes"]
        - read(directory / f"{host}-idle1.json")["after_free_bytes"]
        for host in HOSTS
    ))
    for length in LENGTHS:
        print("| " + " | ".join(map(str, cohort_row(directory, length))) + " |")


if __name__ == "__main__":
    main()

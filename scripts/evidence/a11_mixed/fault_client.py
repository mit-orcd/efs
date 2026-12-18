#!/usr/bin/env python3
"""Pause a deterministic candidate write at an external test latch."""
import argparse
import hashlib
import os
from pathlib import Path
import time

BLOCK = hashlib.shake_256(b"A11-PROOF-WRITE fault fixture").digest(65536)
LENGTH = 384 << 20
PAUSE = 1 << 20


def wait(path):
    limit = time.monotonic() + 90
    while not path.is_file():
        if time.monotonic() >= limit:
            raise TimeoutError(f"test latch not released: {path}")
        time.sleep(0.05)


def write(mount, state, target):
    path = mount / target
    with path.open("xb", buffering=0) as file:
        (state / "inode").write_text(str(os.fstat(file.fileno()).st_ino))
        wait(state / "armed")
        for offset in range(0, LENGTH, len(BLOCK)):
            if file.write(BLOCK) != len(BLOCK):
                raise IOError("short fixture write")
            if offset + len(BLOCK) == PAUSE:
                (state / "pause").touch(exist_ok=False)
                wait(state / "resume")
        os.fsync(file.fileno())
        print(f"fsync successful length={LENGTH}", flush=True)


def verify(mount, target):
    path = mount / target
    target_digest, actual_digest = hashlib.sha256(), hashlib.sha256()
    for _ in range(LENGTH // len(BLOCK)):
        target_digest.update(BLOCK)
    count = 0
    with path.open("rb", buffering=0) as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            actual_digest.update(block)
            count += len(block)
    if count != LENGTH or actual_digest.digest() != target_digest.digest():
        raise ValueError(f"second mount verification failed (length={count})")
    print(f"verified {count} bytes from second mount")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mount", type=Path)
    ap.add_argument("state", type=Path)
    ap.add_argument("target", choices=("failed-publication", "stopped-member"))
    ap.add_argument("action", choices=("write", "verify"))
    args = ap.parse_args()
    if not args.mount.is_mount():
        ap.error("expected the private EFS fixture")
    if args.action == "write":
        write(args.mount, args.state, args.target)
    else:
        verify(args.mount, args.target)


if __name__ == "__main__":
    main()

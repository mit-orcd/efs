#!/usr/bin/env python3
"""Write and verify the current-format A11-FRAG degraded-read fixture."""
import argparse
import errno
import os
from pathlib import Path

LENGTHS = (1, 4095, 4096, 4097, 16384, 23552, 115712, 1048576)
FAULT_FILES = ("truncate", "payload-padding", "tail-padding")
FAULT_LENGTH = 32 * 1024


def payload(length):
    return (bytes(range(1, 252)) * ((length + 250) // 251))[:length]


def create(mount, name, length):
    path = mount / name
    with path.open("xb") as stream:
        stream.write(payload(length))
        stream.flush()
        os.fsync(stream.fileno())
    print(f"{name} {path.stat().st_ino} {length}", flush=True)


def verify(mount, name, length, allow_eio=False):
    try:
        actual = (mount / name).read_bytes()
    except OSError as error:
        if allow_eio and error.errno == errno.EIO:
            print(f"{name} EIO", flush=True)
            return
        raise
    if actual != payload(length):
        raise AssertionError(f"{name}: {len(actual)} bytes returned, content differs")
    print(f"{name} exact {length} bytes", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mount", type=Path)
    parser.add_argument("mode", choices=("create", "pair", "fault"))
    parser.add_argument("case", nargs="?")
    args = parser.parse_args()
    if not args.mount.is_mount():
        parser.error("expected an active dedicated EFS mount")
    if args.mode == "create":
        name = args.case
        size = name.removeprefix("put-") if name else ""
        is_fault = name and name.removeprefix("ordinary-") in FAULT_FILES
        if not is_fault and size not in {str(length) for length in LENGTHS}:
            parser.error("unknown fixture file")
        create(args.mount, name, FAULT_LENGTH if is_fault else int(size))
    elif args.mode == "pair":
        for length in LENGTHS:
            verify(args.mount, str(length), length)
    else:
        if not args.case or args.case.removeprefix("ordinary-") not in FAULT_FILES:
            parser.error("unknown fault case")
        verify(args.mount, args.case, FAULT_LENGTH, allow_eio=True)


if __name__ == "__main__":
    main()

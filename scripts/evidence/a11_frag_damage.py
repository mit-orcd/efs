#!/usr/bin/env python3
"""Inject exactly one current-format fault into a disposable A11 test object."""
import argparse
import os
from pathlib import Path

STORE = Path("/data1/09/a11_frag_pairs_1218")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inode", type=int)
    parser.add_argument("fault", choices=("truncate", "payload-padding", "tail-padding"))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not STORE.parent.is_mount() or STORE.resolve() != STORE:
        parser.error("expected the exact owned numbered-slot run directory")
    digits = f"{args.inode:020d}"
    if len(digits) != 20 or not digits.isdecimal():
        parser.error("invalid mounted inode")
    parent = STORE.joinpath("data", "exports", "1", *(digits[i:i+4] for i in range(0, 20, 4)), "0")
    matches = list(parent.glob("0.0.*"))
    if not matches and not args.apply:
        return
    if len(matches) != 1:
        raise ValueError("expected exactly one role-zero object")
    path = matches[0]
    if path.resolve() != path or not path.is_file() or path.stat().st_size != 69632:
        raise ValueError(f"unexpected task object {path}")
    if args.apply:
        with path.open("r+b", buffering=0) as file:
            if args.fault == "truncate":
                file.truncate(69631)
            else:
                offset = 32768 if args.fault == "payload-padding" else 65536 + 128
                file.seek(offset)
                if file.read(1) != b"\0":
                    raise ValueError("fault offset did not contain zero padding")
                file.seek(offset)
                if file.write(b"\xa5") != 1:
                    raise IOError("short fault injection write")
            os.fsync(file.fileno())
            if args.fault == "truncate":
                if os.fstat(file.fileno()).st_size != 69631:
                    raise IOError("truncation was not observed")
            else:
                file.seek(offset)
                if file.read(1) != b"\xa5":
                    raise IOError("injected padding byte was not observed")
    print(path)


if __name__ == "__main__":
    main()

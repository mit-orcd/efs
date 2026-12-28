#!/usr/bin/env python3
"""G1 visible bytes on a dedicated EFS mount, with a separate reader mount.

Usage: python3 scripts/evidence/a11_frag/test_a11_frag_io.py WRITER_MOUNT READER_MOUNT
The fixture operator must verify both mounts target the same private export.
"""
import argparse
import os
from pathlib import Path
import tempfile

CHUNK = 128 * 1024
LENGTHS = (1, 4095, 4096, 4097, 16 * 1024, 23 * 1024, 113 * 1024, 1024 * 1024)
OFFSETS = (0, 37, CHUNK - 17, CHUNK + 37)


def check_case(path, peer, length, offset, with_base):
    base = b"\x93" * (2 * CHUNK) if with_base else b""
    data = bytes(1 + (i * 71 % 251) for i in range(length))
    expected = bytearray(max(len(base), offset + length))
    expected[:len(base)] = base
    expected[offset:offset + length] = data
    with path.open("xb", buffering=0) as f:
        if base:
            if f.write(base) != len(base):
                raise IOError("short base write")
            os.fsync(f.fileno())
    with path.open("r+b", buffering=0) as f:
        if os.pwrite(f.fileno(), data, offset) != length:
            raise IOError("short patch write")
        os.fsync(f.fileno())
    actual = peer.read_bytes()
    if actual != expected:
        raise AssertionError(
            f"length={length} offset={offset} base={with_base}: "
            f"expected {len(expected)} bytes, got {len(actual)} with unequal contents"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("writer", type=Path)
    parser.add_argument("reader", type=Path)
    args = parser.parse_args()
    writer, reader = args.writer.resolve(), args.reader.resolve()
    if writer == reader or not writer.is_mount() or not reader.is_mount():
        parser.error("supply two distinct mount roots for the same private EFS export")
    with tempfile.TemporaryDirectory(prefix="a11_frag_", dir=writer) as directory:
        root = Path(directory)
        for length in LENGTHS:
            for offset in OFFSETS:
                for with_base in (False, True):
                    name = f"{length}-{offset}-{int(with_base)}"
                    check_case(root / name, reader / root.name / name, length, offset, with_base)
    print("PASS: 64 mounted sparse and base/overwrite cases")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Generate byte-identical local inputs and an independently checked manifest."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import tarfile

MIB = 1 << 20


def contents(name, index, length):
    key = f"A11-TOOLS-v1:{name}:{index}".encode()
    return hashlib.shake_256(key).digest(length)


class Input:
    def __init__(self, name, length):
        self.name = name
        self.remaining = length
        self.index = 0
        self.hash = hashlib.sha256()

    def read(self, count):
        count = min(count, self.remaining)
        data = contents(self.name, self.index, count)
        self.remaining -= count
        self.index += 1
        self.hash.update(data)
        return data


def generate(root, scale):
    root.mkdir(exist_ok=False)
    big_bytes = 1024 * MIB // scale
    source = Input("sequential", big_bytes)
    with (root / "sequential.bin").open("xb") as out:
        while source.remaining:
            out.write(source.read(MIB))
    entries = {f"small/{kib:02d}-{index:03d}.bin": kib * 1024
               for kib in (4, 8, 16, 32, 64) for index in range(64)}
    entries.update({f"large/{index:02d}.bin": 128 * MIB // scale for index in range(4)})
    tree = {}
    with tarfile.open(root / "tree.tar", "x") as archive:
        for name, size in entries.items():
            entry = tarfile.TarInfo(name)
            entry.mode = 0o644
            entry.size = size
            data = Input(name, size)
            archive.addfile(entry, data)
            tree[name] = {"size": size, "sha256": data.hash.hexdigest()}
    manifest = {"sequential": {"size": big_bytes, "sha256": source.hash.hexdigest()}, "tree": tree}
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("--scale", type=int, choices=(1, 128), default=1,
                    help="128 is a local harness smoke fixture only")
    args = ap.parse_args()
    generate(args.root, args.scale)

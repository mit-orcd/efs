#!/usr/bin/env python3
"""Ordinary buffered-write workloads on a dedicated EFS export."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from bench import mounted, snapshot

ARMS = ("plain", "gate16", "largest")
CELLS = ("cp", "cp-fsync", "cp-mount", "cp-mount-fsync", "dd-64K", "dd-64K-fsync", "dd-100K", "dd-100K-fsync",
         "dd-1M", "dd-1M-fsync", "tar")


def checksum(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
        return digest.hexdigest()


def fsync_file(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def tool(cell, source, output, tree, mount_source=None):
    if cell == "tar":
        command = ["tar", "-xf", str(source / "tree.tar"), "-C", str(output)]
    elif cell.startswith("cp"):
        command = ["cp", "--reflink=never", "--sparse=never",
                   str(mount_source if cell.startswith("cp-mount") else source / "sequential.bin"),
                   str(output / "payload")]
    else:
        block = cell.split("-")[1]
        command = ["dd", f"if={source / 'sequential.bin'}", f"of={output / 'payload'}",
                   f"bs={block}", "status=none"]
        if cell.endswith("-fsync"):
            command.append("conv=fsync")
    start = time.monotonic_ns()
    subprocess.run(command, check=True)
    exit_ns = time.monotonic_ns()
    if cell in {"cp-fsync", "cp-mount-fsync"}:
        fsync_file(output / "payload")
    if cell == "tar":
        for name in tree:
            fsync_file(output / name)
        subprocess.run(["sync", "-f", str(output)], check=True)
    through_ns = time.monotonic_ns() if cell in {"cp-fsync", "cp-mount-fsync", "tar"} else exit_ns
    return command, exit_ns - start, through_ns - start


def verify_tree(output, expected):
    files = {}
    actual_dirs = set()
    for directory, dirs, names in os.walk(output, followlinks=False):
        folder = Path(directory)
        for name in dirs:
            path = folder / name
            if path.is_symlink():
                raise ValueError(f"unexpected directory link: {path}")
            actual_dirs.add(path.relative_to(output))
        for name in names:
            path = folder / name
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"expected a regular file: {path}")
            files[str(path.relative_to(output))] = path
    directories = {parent for name in expected for parent in Path(name).parents
                   if parent != Path(".")}
    if files.keys() != expected.keys() or actual_dirs != directories:
        raise ValueError(f"{output}: output path set differs from the manifest")
    for name, path in files.items():
        entry = expected[name]
        if path.stat().st_size != entry["size"] or checksum(path) != entry["sha256"]:
            raise ValueError(f"{path}: length or SHA-256 mismatch")


def traces(text):
    callbacks = Counter()
    occupancy_ns = Counter()
    for form, byte_count, ns in re.findall(r"A11_TOOLS_(WRITE(?:_BUF)?|READ|FSYNC|FLUSH) size=(\d+) ns=(\d+)", text):
        callbacks[(form, int(byte_count))] += 1
        occupancy_ns[form] += int(ns)
    writes = {key: count for key, count in callbacks.items() if key[0].startswith("WRITE")}
    reports = [(int(count), int(size), int(ns)) for count, size, ns in
               re.findall(r"A11_TOOLS_REPORT records=(\d+) bytes=(\d+) ns=(\d+)", text)]
    return dict(write_sizes={f"{form}/{size}": n for (form, size), n in sorted(writes.items())},
                fuse_bytes=sum(size * n for (_, size), n in writes.items()),
                read_sizes={str(size): n for (form, size), n in sorted(callbacks.items()) if form == "READ"},
                callback_service_ns=dict(occupancy_ns),
                fsync_callbacks=callbacks[("FSYNC", 0)],
                record_reports=len(reports),
                report_records=sum(count for count, _, _ in reports),
                report_bytes=sum(size for _, size, _ in reports),
                report_service_ns=sum(ns for _, _, ns in reports))


def run_arm(args, arm, cell, round_no, stage, env, manifest, rows):
    tag = f"a11_tools-{stage}-{cell}-{round_no}-{arm}"
    root = args.mounts / tag
    writer_log = args.logs / f"{tag}-writer.log"
    expected = manifest["tree"] if cell == "tar" else {"payload": manifest["sequential"]}
    write_builds = args.timed if stage == "timed" else args.diag
    before = snapshot(args.mgmt, args.endpoints, env)
    with mounted(write_builds[ARMS.index(arm)], args.endpoints, root, writer_log, env) as writer:
        output = writer / tag
        output.mkdir()
        command, exit_ns, sync_ns = tool(cell, args.source, output, expected, writer / args.seed_dir / "payload")
    after = snapshot(args.mgmt, args.endpoints, env)
    text = writer_log.read_text(errors="replace")
    trace = traces(text) if stage == "diag" else {}
    with mounted(args.timed[0], args.endpoints, args.mounts / f"{tag}-verify",
                 args.logs / f"{tag}-reader.log", env) as reader:
        verify_tree(reader / tag, expected)
        after_read = snapshot(args.mgmt, args.endpoints, env)
        errors = [(node, kind) for node, ops in before["members"].items()
                  for kind, stats in ops.items()
                  if after_read["members"][node][kind]["errors"] != stats["errors"]]
        degraded = bool(re.search("degraded acknowledgement", text))
        record = dict(tag=tag, stage=stage, cell=cell, arm=arm, round=round_no, command=command,
                      tool_ns=exit_ns, through_sync_ns=sync_ns, before=before, after=after,
                      after_read=after_read, trace=trace, member_errors=errors, degraded=degraded,
                      verified_files=len(expected), verified_bytes=sum(r["size"] for r in expected.values()))
        print(json.dumps(record), file=rows, flush=True)
        print(f"{tag} tool={exit_ns/1e9:.3f}s sync={sync_ns/1e9:.3f}s "
              f"verified={len(expected)}", flush=True)
        if errors or degraded:
            raise RuntimeError(f"{tag}: I/O guard failed")
        if trace and (not trace["fuse_bytes"] or not trace["record_reports"]
                      or (cell in {"cp-fsync", "tar"} or cell.endswith("-fsync"))
                      and not trace["fsync_callbacks"]):
            raise RuntimeError(f"{tag}: expected WRITE, REPORT and requested FSYNC trace")
        for name in expected:
            (reader / tag / name).unlink()
        directories = {parent for name in expected for parent in Path(name).parents if parent != Path(".")}
        for directory in sorted(directories, key=lambda p: -len(p.parts)):
            (reader / tag / directory).rmdir()
        (reader / tag).rmdir()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--transport", choices=("tcp", "rdma"), required=True)
    cli.add_argument("--source", type=Path, required=True)
    cli.add_argument("--mounts", type=Path, required=True)
    cli.add_argument("--logs", type=Path, required=True)
    cli.add_argument("--mgmt", type=Path, required=True)
    cli.add_argument("--timed", type=Path, nargs=3, required=True)
    cli.add_argument("--diag", type=Path, nargs=3, required=True)
    cli.add_argument("--cells", nargs="+", choices=CELLS, default=CELLS)
    cli.add_argument("endpoints", nargs=3)
    args = cli.parse_args()
    args.source = args.source.resolve()
    manifest = json.loads((args.source / "manifest.json").read_text())
    if manifest["sequential"]["size"] != 1 << 30:
        cli.error("expected the full 1 GiB input")
    if checksum(args.source / "sequential.bin") != manifest["sequential"]["sha256"]:
        cli.error("source checksum differs from the manifest")
    args.mounts.mkdir(exist_ok=False)
    args.logs.mkdir(exist_ok=False)
    args.seed_dir = args.mounts.name + "-cp-source"
    env = dict(os.environ, EFS_TRANSPORT=args.transport)
    if args.transport == "rdma":
        env["EFS_RDMA_DEV"] = "mlx5_2"
    if any(cell.startswith("cp-mount") for cell in args.cells):
        with mounted(args.timed[0], args.endpoints, args.mounts / "seed-write",
                     args.logs / "seed-write.log", env) as writer:
            seed = writer / args.seed_dir
            seed.mkdir()
            tool("cp-fsync", args.source, seed, {})
        with mounted(args.timed[0], args.endpoints, args.mounts / "seed-verify",
                     args.logs / "seed-verify.log", env) as reader:
            verify_tree(reader / args.seed_dir, {"payload": manifest["sequential"]})
    try:
        with (args.logs / "tools.jsonl").open("x") as rows:
            for stage, rounds in (("timed", 5), ("diag", 1)):
                for cell in args.cells:
                    for round_no in range(1, rounds + 1):
                        arms = ARMS if round_no % 2 else ARMS[::-1]
                        for arm in arms:
                            run_arm(args, arm, cell, round_no, stage, env, manifest, rows)
    finally:
        args.mounts.rmdir()
    if any(cell.startswith("cp-mount") for cell in args.cells):
        args.mounts.mkdir()
        try:
            with mounted(args.timed[0], args.endpoints, args.mounts / "seed-remove",
                         args.logs / "seed-remove.log", env) as mount:
                (mount / args.seed_dir / "payload").unlink()
                (mount / args.seed_dir).rmdir()
        finally:
            args.mounts.rmdir()


if __name__ == "__main__":
    main()

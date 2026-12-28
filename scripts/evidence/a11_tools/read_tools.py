#!/usr/bin/env python3
"""Run ordinary read tools through plain and exact K401 Part A client mounts."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import time

from bench import mounted, snapshot

TOOLS = ("grep", "sha256sum", "gzip")
ARMS = ("plain", "part-a")
MARKER = b"A11-MATCH"
LINE_BYTES = 4096
BLOCK = 1 << 20


def hash_stream(stream):
    size = 0
    digest = hashlib.sha256()
    for data in iter(lambda: stream.read(BLOCK), b""):
        size += len(data)
        digest.update(data)
    return size, digest.hexdigest()


def prepare(source, length):
    if length <= 0 or length % LINE_BYTES:
        raise ValueError("seed length must be a positive multiple of 4096")
    total = hashlib.sha256()
    matches = 0
    alphabet = b"abcdefghijklmnopqrstuvwxyz0123456789_-"
    translation = bytes(alphabet[i % len(alphabet)] for i in range(256))
    with source.open("xb") as output:
        for index in range(length // LINE_BYTES):
            prefix = MARKER if index % 16 == 0 else b"ordinary-"
            rng = hashlib.shake_256(f"A11-TOOLS-read-v1/{index}".encode())
            line = prefix + rng.digest(LINE_BYTES - len(prefix) - 1).translate(translation) + b"\n"
            output.write(line)
            total.update(line)
            matches += prefix == MARKER
    return dict(size=length, sha256=total.hexdigest(), grep_count=matches, marker=MARKER.decode())


def verify_tool(tool, output, manifest):
    if tool == "grep":
        terms = output.read_text(encoding="ascii").splitlines()
        if terms != [str(manifest["grep_count"])]:
            raise ValueError("grep count differs from the verified seed")
    elif tool == "sha256sum":
        lines = output.read_text(encoding="ascii").splitlines()
        fields = lines[0].split(maxsplit=1) if len(lines) == 1 else []
        if len(fields) != 2 or fields[0] != manifest["sha256"]:
            raise ValueError("sha256sum digest differs from the verified seed")
    else:
        with gzip.open(output, "rb") as stream:
            verified = hash_stream(stream)
        if verified != (manifest["size"], manifest["sha256"]):
            raise ValueError("decompressed gzip bytes differ from the verified seed")


def run_tool(tool, source, output, manifest):
    if tool == "grep":
        argv = ["grep", "-aFc", "--", manifest["marker"], str(source)]
    elif tool == "sha256sum":
        argv = ["sha256sum", str(source)]
    else:
        argv = ["gzip", "-n", "-c", str(source)]
    with output.open("xb") as results:
        start = time.monotonic_ns()
        subprocess.run(argv, stdout=results, check=True)
        elapsed = time.monotonic_ns() - start
    return elapsed


def histogram(path):
    raw = path.read_bytes()
    if len(raw) != 257 * 16:
        raise ValueError("unexpected #635 histogram format")
    result = sorted((key - 1, count) for key, count in struct.iter_unpack("<QQ", raw) if key)
    if not result or any(not count for _, count in result):
        raise ValueError("FUSE histogram absent or incomplete")
    return result


def trial(args, tool, arm, pair, phase, manifest, env, rows):
    tag = f"{tool}-{arm}-{phase}-{pair}"
    output = args.output / (tag + ".result")
    probe = args.output / (tag + ".hist")
    env = env.copy()
    if phase == "diag":
        env["EFS_A11_BUFFERED_HISTOGRAM"] = str(probe)
    build = (args.timed if phase == "timed" else args.diag)[ARMS.index(arm)]
    before = snapshot(args.mgmt, args.endpoints, env)
    with mounted(build, args.endpoints, args.mounts / tag, args.output / (tag + ".log"), env) as reader:
        elapsed = run_tool(tool, reader / args.source, output, manifest)
    after = snapshot(args.mgmt, args.endpoints, env)
    verify_tool(tool, output, manifest)
    counts = {endpoint: {key: counters["get_chunk"][key] -
                         before["members"][endpoint]["get_chunk"][key]
                         for key in ("ops", "bytes", "errors")}
              for endpoint, counters in after["members"].items()}
    received = sum(node["bytes"] for node in counts.values())
    if received < 0.95 * manifest["size"] or any(node["errors"] for node in counts.values()):
        raise ValueError(f"{tag}: insufficient member GET bytes or nonzero GET errors")
    rdma = {endpoint: amount - before["rdma_rx_bytes"].get(endpoint, 0)
            for endpoint, amount in after["rdma_rx_bytes"].items()}
    if args.transport == "rdma" and not any(amount > 0 for amount in rdma.values()):
        raise ValueError(f"{tag}: no member RDMA data-frame activity")
    row = dict(tool=tool, arm=arm, round=pair, phase=phase, elapsed_ns=elapsed,
               verified_source_bytes=manifest["size"], output_bytes=output.stat().st_size,
               members=counts, rdma_rx_delta=rdma,
               histogram=histogram(probe) if phase == "diag" else None)
    print(json.dumps(row), file=rows, flush=True)
    output.unlink()


def measure(args):
    args.output = args.output.resolve()
    args.mounts = args.mounts.resolve()
    if Path(args.source).name != args.source or args.source in {".", ".."}:
        raise ValueError("source must be one named file in the owned export")
    manifest = json.loads(args.manifest.read_text())
    if manifest["marker"] != MARKER.decode() or manifest["size"] != 1 << 30:
        raise ValueError("live matrix requires the full prepared seed")
    args.output.mkdir(exist_ok=False)
    args.mounts.mkdir(exist_ok=False)
    env = dict(os.environ, EFS_TRANSPORT=args.transport)
    env.pop("EFS_A11_BUFFERED_HISTOGRAM", None)
    if args.transport == "rdma":
        env["EFS_RDMA_DEV"] = "mlx5_2"
    versions = {tool: subprocess.check_output([tool, "--version"], text=True).splitlines()[0]
                for tool in TOOLS}
    (args.output / "versions.json").write_text(json.dumps(versions, indent=2) + "\n")
    try:
        with mounted(args.timed[0], args.endpoints, args.mounts / "seed-verification",
                     args.output / "seed-verification.log", env) as reader:
            with (reader / args.source).open("rb") as source:
                if hash_stream(source) != (manifest["size"], manifest["sha256"]):
                    raise ValueError("preseeded EFS source differs from the local manifest")
        with (args.output / "read-tools.jsonl").open("x") as rows:
            for phase, rounds in (("timed", 5), ("diag", 1)):
                for tool in TOOLS:
                    for pair in range(1, rounds + 1):
                        for arm in (ARMS if pair % 2 else ARMS[::-1]):
                            trial(args, tool, arm, pair, phase, manifest, env, rows)
    finally:
        args.mounts.rmdir()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    seed = commands.add_parser("prepare")
    seed.add_argument("source", type=Path)
    seed.add_argument("manifest", type=Path)
    seed_export = commands.add_parser("seed-export")
    seed_export.add_argument("source", type=Path)
    seed_export.add_argument("mount", type=Path)
    seed_export.add_argument("client", type=Path)
    seed_export.add_argument("log", type=Path)
    seed_export.add_argument("name")
    seed_export.add_argument("endpoints", nargs=3)
    live = commands.add_parser("measure")
    live.add_argument("--transport", choices=("tcp", "rdma"), required=True)
    live.add_argument("--source", required=True)
    live.add_argument("--manifest", type=Path, required=True)
    live.add_argument("--output", type=Path, required=True)
    live.add_argument("--mounts", type=Path, required=True)
    live.add_argument("--mgmt", type=Path, required=True)
    live.add_argument("--timed", type=Path, nargs=2, metavar=("PLAIN", "PART_A"), required=True)
    live.add_argument("--diag", type=Path, nargs=2, metavar=("PLAIN", "PART_A"), required=True)
    live.add_argument("endpoints", nargs=3)
    args = cli.parse_args()
    if args.action == "prepare":
        with args.manifest.open("x") as out:
            print(json.dumps(prepare(args.source, 1 << 30), indent=2), file=out)
    elif args.action == "seed-export":
        if not args.name.startswith("a11_tools_") or Path(args.name).name != args.name:
            raise ValueError("seed export name must be an owned leaf")
        env = dict(os.environ)
        with mounted(args.client, args.endpoints, args.mount, args.log, env) as writer:
            target = writer / args.name
            if target.exists():
                raise FileExistsError(target)
            subprocess.run(["cp", "--reflink=never", "--sparse=never", args.source, target],
                           check=True)
            with target.open("rb") as opened:
                os.fsync(opened.fileno())
    else:
        measure(args)

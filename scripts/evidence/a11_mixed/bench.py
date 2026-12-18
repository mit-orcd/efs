#!/usr/bin/env python3
"""Run alternating K365 arms on an isolated real EFS fixture."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time

GIB = 1 << 30


def call(args, env=None, timeout=45):
    return subprocess.run(args, env=env, timeout=timeout, check=True,
                          capture_output=True, text=True).stdout


@contextmanager
def mounted(binary, endpoints, root, log, env):
    root.mkdir()
    with log.open("xb") as output:
        proc = subprocess.Popen([binary, *endpoints, root, "-f"],
                                env=env, stdout=output, stderr=output)
        try:
            for _ in range(400):
                if proc.poll() is not None:
                    raise RuntimeError(f"mount exited: {log}")
                if root.is_mount():
                    break
                time.sleep(0.1)
            else:
                raise TimeoutError(f"mount readiness: {log}")
            yield root
        finally:
            if root.is_mount():
                call(["fusermount3", "-u", root], timeout=60)
            if proc.poll() is None:
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=20)
            root.rmdir()


def payload(size, stream):
    key = f"A11-PROOF-WRITE stream {stream}".encode()
    return hashlib.shake_256(key).digest(size)


def digest_for(block, length):
    repeat, tail = divmod(length, len(block))
    hasher = hashlib.sha256()
    for _ in range(repeat):
        hasher.update(block)
    hasher.update(block[:tail])
    return hasher.hexdigest()


def verify(path, expect, length):
    hasher = hashlib.sha256()
    got = 0
    with path.open("rb", buffering=0) as stream:
        for data in iter(lambda: stream.read(1 << 20), b""):
            got += len(data)
            hasher.update(data)
    if got != length or hasher.hexdigest() != expect:
        raise ValueError(f"incorrect second-mount readback for {path}: length {got}")


def write_files(mount, tag, size, writers, length):
    barrier = threading.Barrier(writers + 1)
    names = [f"{tag}-{i}" for i in range(writers)]
    blocks = [payload(size, i) for i in range(writers)]

    def worker(index):
        block = memoryview(blocks[index])
        barrier.wait(timeout=15)
        fd = os.open(mount / names[index], os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600)
        calls = 0
        try:
            inode = os.fstat(fd).st_ino
            for offset in range(0, length, size):
                view = block[:min(size, length - offset)]
                while view:
                    wrote = os.write(fd, view)
                    calls += 1
                    if wrote <= 0:
                        raise IOError("write made no progress")
                    view = view[wrote:]
            start_fsync = time.monotonic_ns()
            os.fsync(fd)
            elapsed_fsync = time.monotonic_ns() - start_fsync
        finally:
            os.close(fd)
        return {"inode": inode, "write_calls": calls, "fsync_ns": elapsed_fsync,
                "end_ns": time.monotonic_ns()}

    with ThreadPoolExecutor(writers) as pool:
        jobs = [pool.submit(worker, i) for i in range(writers)]
        started = time.monotonic_ns()
        barrier.wait(timeout=15)
        result = [job.result() for job in jobs]
    ended = max(row["end_ns"] for row in result)
    return names, blocks, result, ended - started


def snapshot(mgmt, endpoints, env):
    counters = {}
    commits = {}
    rdma_rx_bytes = {}
    for endpoint in endpoints:
        out = call([mgmt, "io-stats", endpoint], env)
        counters[endpoint] = {
            name: {"ops": int(ops), "bytes": int(count), "errors": int(errors)}
            for name, ops, count, errors in re.findall(
                r"^\s*(put_chunk|get_chunk)\s+ops=(\d+) bytes=(\d+) errors=(\d+)",
                out, re.M)
        }
        rx = re.search(r"\bdata_rx_bytes=(\d+)", out)
        if rx:
            rdma_rx_bytes[endpoint] = int(rx[1])
        if set(counters[endpoint]) != {"put_chunk", "get_chunk"}:
            raise ValueError(f"missing member IO counters: {endpoint}")
        status = call([mgmt, "raft-status", endpoint], env)
        for group, commit in re.findall(
            r"group (\d+) hosted=1 role=\S+ leader=-?\d+ term=\d+ commit=(\d+)", status
        ):
            commits[group] = max(commits.get(group, 0), int(commit))
    if not commits:
        raise ValueError("missing Raft commit counters")
    return {"members": counters, "commits": commits, "rdma_rx_bytes": rdma_rx_bytes}


def arm(args, reader, env, size, writers, pair, flavor):
    tag = f"{args.transport}-{args.phase}-{size}-{writers}-{pair}-{flavor}"
    log = args.logs / f"{tag}.log"
    build = f"{flavor}-diag" if args.phase.startswith("diag") else flavor
    binary = args.binaries / f"{args.prefix}-a11w-{build}" / "efs-fuse"
    env = env.copy()
    if args.phase.startswith("diag"):
        env["EFS_REPORT_DBG"] = "1"
        env["EFS_PUT_TICKET_DBG"] = "1"
        env["EFS_A11_PROOF_DIAG"] = "1"
    mixed = args.phase.endswith("mixed")
    if mixed:
        from mixed_bench import PREFIX, expected_digest, mixed_write, suffix_counts
        valid_bytes = (GIB + PREFIX) * writers
    else:
        before = snapshot(args.mgmt, args.endpoints, env)
        valid_bytes = GIB
    with mounted(binary, args.endpoints, args.mounts / tag, log, env) as writer:
        if mixed:
            names, samples, elapsed, before, log_boundary = mixed_write(
                args, writer, tag, writers, log, env)
        else:
            names, blocks, samples, elapsed = write_files(writer, tag, size, writers, GIB // writers)
    after = snapshot(args.mgmt, args.endpoints, env)
    for index, name in enumerate(names):
        length = GIB + PREFIX if mixed else GIB // writers
        expected = expected_digest(index) if mixed else digest_for(blocks[index], length)
        verify(reader / name, expected, length)
    after_read = snapshot(args.mgmt, args.endpoints, env)
    text = log.read_text(errors="replace")
    degraded = text.count(": degraded acknowledgement, fragment ") + sum(
        map(int, re.findall(r"put_fragments: (\d+) more degraded acknowledgements", text))
    )
    if args.transport == "rdma" and not any(
        count > before["rdma_rx_bytes"].get(endpoint, 0)
        for endpoint, count in after["rdma_rx_bytes"].items()
    ):
        raise ValueError("no member RDMA data RX growth during RDMA arm")
    diagnostic = {}
    if args.phase.startswith("diag"):
        diagnostic = {
            "piece_completed_objects": len(set(re.findall(r"A11_PIECE ino=(\d+) chunk=(\d+)", text))),
            "early_flush_claims": text.count("A11_EARLY "),
            "qualified_chunks": len(set(re.findall(r"A11_QUAL ino=(\d+) chunk=(\d+)", text))),
            "record_reports": text.count("A11_REPORT "),
            "report_records": sum(map(int, re.findall(r"A11_REPORT records=(\d+)", text))),
            "report_wire_bytes": sum(map(int, re.findall(r"A11_REPORT records=\d+ bytes=(\d+)", text))),
        }
    if mixed and args.phase.startswith("diag"):
        suffix_text = log.read_bytes()[log_boundary:].decode(errors="replace")
        diagnostic.update(suffix_counts(text, suffix_text))
    if degraded:
        raise RuntimeError(f"unexpected degraded acknowledgement in {tag}")
    evidence = {
        "tag": tag, "phase": args.phase, "transport": args.transport,
        "size": size, "writers": writers, "pair": pair, "flavor": flavor,
        "bytes": GIB * writers if mixed else GIB, "verified_bytes": valid_bytes,
        "throughput_gib_s": 1e9 * (writers if mixed else 1) / elapsed,
        "samples": samples, "before": before, "after": after, "after_read": after_read,
        "diagnostic": diagnostic,
        "degraded_ack_log_count": degraded, "verified_files": len(names),
    }
    with (args.logs / f"{args.phase}.jsonl").open("a") as stream:
        print(json.dumps(evidence, sort_keys=True), file=stream, flush=True)
    print(f"{tag} {evidence['throughput_gib_s']:.6f} GiB/s verified={writers}", flush=True)
    for name in names:
        (reader / name).unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transport", choices=("tcp", "rdma"))
    parser.add_argument("phase", choices=("first4", "priority", "first16", "decision", "diag", "diag16", "diag-decision", "largest", "diag-largest", "mixed", "diag-mixed"))
    parser.add_argument("prefix")
    parser.add_argument("binaries", type=Path)
    parser.add_argument("logs", type=Path)
    parser.add_argument("mounts", type=Path)
    parser.add_argument("endpoints", nargs=3)
    args = parser.parse_args()
    args.mgmt = args.binaries / f"{args.prefix}-a11w-plain" / "efs-mgmt"
    env = os.environ.copy()
    env["EFS_TRANSPORT"] = args.transport
    if args.transport == "rdma":
        env["EFS_RDMA_DEV"] = "mlx5_2"
    sizes_by_phase = {"first4": (4096,), "priority": (131072, 1048576),
                      "first16": (16384,), "decision": (65536, 102400), "diag": (4096,),
                      "diag16": (16384,), "diag-decision": (65536, 102400),
                      "largest": (4096, 16384, 65536, 102400),
                      "diag-largest": (4096, 16384, 65536, 102400),
                      "mixed": (4096,), "diag-mixed": (4096,)}
    arms_by_phase = {
        "first4": ("plain", "k365", "gate16"),
        "priority": ("plain", "k365"),
        "first16": ("plain", "k365", "gate16"),
        "decision": ("plain", "k365", "gate16"),
        "diag": ("plain", "k365", "gate16"),
        "diag16": ("plain", "k365", "gate16"),
        "diag-decision": ("plain", "k365", "gate16"),
        "largest": ("plain", "largest"),
        "diag-largest": ("plain", "largest"),
        "mixed": ("plain", "largest"),
        "diag-mixed": ("plain", "largest"),
    }
    sizes, arms = sizes_by_phase[args.phase], arms_by_phase[args.phase]
    rounds = 1 if args.phase == "diag-largest" else 5
    worker_counts = (4, 8) if args.transport == "tcp" else (1,)
    reader = args.binaries / f"{args.prefix}-a11w-plain" / "efs-fuse"
    with mounted(reader, args.endpoints, args.mounts / f"{args.phase}-reader",
                 args.logs / f"{args.phase}-reader.log", env) as peer:
        for size in sizes:
            for writers in worker_counts:
                for pair in range(1, rounds + 1):
                    order = arms if pair % 2 else arms[::-1]
                    for flavor in order:
                        arm(args, peer, env, size, writers, pair, flavor)


if __name__ == "__main__":
    main()

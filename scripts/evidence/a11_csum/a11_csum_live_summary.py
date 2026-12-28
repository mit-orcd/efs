"""Count perf user-CPU samples within the workload's realtime windows."""
from collections import Counter
from pathlib import Path
import csv
import re
import sys

root = Path(sys.argv[1])
blocks = int(sys.argv[2])
guard_ns = int(sys.argv[3]) * 1_000_000 if len(sys.argv) > 3 else 0
windows = []
for p in sorted((root / "003").glob("*.err")):
    if not p.stem.startswith("sequential-"):
        continue
    starts = []
    ends = []
    for line in p.read_text().splitlines():
        tag, ns = line.split()
        (starts if tag == "window-start" else ends).append(int(ns))
    assert len(starts) == 1 and len(ends) == 8, p
    with p.with_suffix(".csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 8 * blocks and all(int(row["returned_bytes"]) == 131072 for row in rows)
    windows.append((p.stem, starts[0], max(ends)))
assert len(windows) == 6

STAGES = [
    ("data_prove", ("server_store_prove", "server_data_prove")),
    ("put", ("put_upload",)),
    ("stored_get", ("fragment_read_root", "server_segment_read")),
    ("receive_get", ("fragment_reply_verified", "get_one_reply", "efs_client_get_fragment", "efs_packed_fragment_verify", "efs_client_decode_placed_chunk_attempts")),
    ("write_hash", ("hash_write_fragments", "dcache_put_now_budgeted")),
]

def classify(frames):
    if not frames:
        return "no_stack", ""
    first_ip = frames[0].split()[0]
    leaf = " ".join(frame for frame in frames if frame.split()[0] == first_ip)
    if "xor_into" in leaf and any("efs_encode_chunk" in frame for frame in frames):
        return "encode_parity_xor", ""
    if "efs_encode_chunk" in leaf:
        return "encode_glue", ""
    if not any(x in leaf for x in ("blake3", "efs_sum", "efs_hash")):
        return "other", ""
    isa = next((x for x in ("avx512", "avx2", "sse41", "sse2") if x in leaf), "")
    if any(re.search(r"\befs_hash\b", frame) for frame in frames):
        return "other_blake3", isa
    for stage, names in STAGES:
        if any(x in frame for frame in frames[1:] for x in names):
            return stage, isa
    if any(re.search(r"\befs_sum\b", frame) for frame in frames):
        return "fragment_unattributed", isa
    return "unattributed_hash", isa

def samples(path):
    stamp, frames = None, []
    with path.open() as f:
        for line in f:
            m = re.match(r"^\s*(\d+)\.(\d{9}):\s+cpu-clock", line)
            if m:
                if stamp is not None:
                    yield stamp, frames
                stamp = int(m[1]) * 10**9 + int(m[2])
                frames = []
            elif line.strip():
                frames.append(line.strip())
        if stamp is not None:
            yield stamp, frames

for host in ("003", "007", "008", "009"):
    table = {name: Counter() for name, _, _ in windows}
    for stamp, frames in samples(root / host / "stacks"):
        for name, start, end in windows:
            if start + guard_ns <= stamp <= end - guard_ns:
                category, isa = classify(frames)
                table[name][category] += 1
                table[name]["total"] += 1
                if isa:
                    table[name][f"ISA:{isa}"] += 1
    for name, start, end in windows:
        print(host, name, f"{(end-start)/10**9:.3f}s", dict(table[name]))
    for op in ("read", "write"):
        agg = Counter()
        for name, counts in table.items():
            if f"-{op}-" in name:
                agg.update(counts)
        print(host, op, dict(agg))

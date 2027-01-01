"""Validate T1_RESUME accounting per mount and display stage distributions.

Pass one or more write.mount.log paths or evidence folders. Also accepts
mixed workload logs explicitly. JSON contains native nanoseconds and counts.
Do not average or add quantiles across rows or mounts.
"""
import argparse
import json
import math
import re
from pathlib import Path

PARTS = ("callback", "lock", "enqueue", "ready", "pickup")
BINS = ("ready_idle", "ready_busy", "ready_one", "ready_many")
DESTINATIONS = ("ready_home", "ready_redirect")
STAGES = ("sync", "async", *PARTS, "depth", *BINS, *DESTINATIONS)
MARKER = re.compile(r"\b(T1_RESUME|T1_POOL|ADMIT_SPLIT)\s+")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def parse(lines):
    groups, split, stages = {}, {}, {}
    total = pool = None
    for line in lines:
        marker = MARKER.search(line)
        if not marker:
            continue
        tag = marker.group(1)
        words = line[marker.end():].split()
        if tag == "ADMIT_SPLIT":
            # Group, tickets, queue, dispatch, shared RPC, return, ...
            require(len(words) >= 6, "truncated ADMIT_SPLIT")
            g, n, _, _, _, ns = map(int, words[:6])
            require(g not in split, "duplicate ADMIT_SPLIT")
            split[g] = n, ns
            continue
        fields = dict(word.split("=", 1) for word in words)
        stage = fields.pop("stage", None)
        d = {k: (float(v) if k == "mean" else int(v)) for k, v in fields.items()}
        require(all(v >= 0 for v in d.values()), f"negative or NaN {tag}")
        if tag == "T1_POOL":
            require(pool is None, "duplicate T1_POOL")
            pool = d
        elif stage:
            require(stage in STAGES and stage not in stages, f"unexpected or duplicate {stage}")
            require(d["n"] > 0 and math.isclose(d["mean"], d["sum"] / d["n"], abs_tol=.00051),
                    f"bad mean for {stage}")
            require(d["p50"] <= d["p95"] <= d["p99"] <= d["max"] <= d["sum"],
                    f"bad quantiles for {stage}")
            stages[stage] = d
        elif "group" in d:
            g = d.pop("group")
            require(g not in groups and d["async"] <= d["n"], f"bad group {g}")
            groups[g] = d
        else:
            require(total is None and "samples" in d, "duplicate or invalid sample header")
            total = d
    require(total is not None, "missing T1_RESUME")
    require(not total["invalid"] and not total["dropped"], f"lost samples {total}")
    require(pool is not None and pool["left"] == 0, "missing or undrained T1_POOL")
    require(split == {g: (d["n"], d["sum"]) for g, d in groups.items()},
            "per-group ticket counts or RETURN_NS disagree with ADMIT_SPLIT")
    count = sum(d["n"] for d in groups.values())
    parked = sum(d["async"] for d in groups.values())
    ns = sum(d["sum"] for d in groups.values())
    require(total["samples"] == count and parked == pool["parked"], "sample or parked count mismatch")

    def num(stage, key):
        return stages.get(stage, {}).get(key, 0)

    require(num("sync", "n") == count - parked, "sync participant count mismatch")
    for stage in ("async", *PARTS, "depth"):
        require(num(stage, "n") == parked, f"{stage} sample count mismatch")
    require(num("sync", "sum") + num("async", "sum") == ns, "combined RETURN_NS mismatch")
    require(sum(num(k, "sum") for k in PARTS) == num("async", "sum"), "async component mismatch")
    for key in ("n", "sum"):
        require(sum(num(k, key) for k in BINS) == num("ready", key), f"ready bin {key} mismatch")
        require(sum(num(k, key) for k in DESTINATIONS) == num("ready", key),
                f"ready destination {key} mismatch")
    many, one = num("ready_many", "n"), num("ready_one", "n")
    require(one + many * 2 <= num("depth", "sum") <= one + many * num("depth", "max"),
            "ready depth inconsistent with bins")
    return dict(tickets=count, return_ns=ns, pool=pool, groups=groups, stages=stages)


def analyze(path):
    with Path(path).open(errors="replace") as f:
        return parse(f)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = {}
    for source in args.logs:
        paths = sorted(source.rglob("write.mount.log")) if source.is_dir() else [source]
        if not paths:
            parser.error(f"{source} contains no write.mount.log")
        for path in paths:
            try:
                report = analyze(path)
            except (OSError, KeyError, ValueError) as e:
                parser.error(f"{path}: {e}")
            result[str(path)] = report
            if args.json:
                continue
            print(f"{path}  {report['tickets']} tickets, RETURN_NS={report['return_ns']} verified")
            print("stage              n     mean       p50       p95       p99       max   unit")
            for k in STAGES:
                if k not in report["stages"]:
                    continue
                d = report["stages"][k]
                scale, unit = (1, "jobs") if k == "depth" else (1000, "us")
                numbers = " ".join(f"{d[m]/scale:9.3f}" for m in ("mean", "p50", "p95", "p99", "max"))
                print(f"{k:13s} {d['n']:6d} {numbers}   {unit}")
    if args.json:
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

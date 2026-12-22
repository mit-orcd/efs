#!/usr/bin/env python3
# Run: python3.9 scripts/evidence/m2/m2-fixed-count-cohort.py BENCH ENDPOINT EXPORT OUT --files N --first-id ID --clients N --devices DEV1 DEV2 DEV3. Page: docs/status/2026-12/astra-evidence-review-20261222.md @ 11bbb7c1a (review-only).
"""Run one M2 cohort against an already-authorized private fixture."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import time

LABEL = "private patch 5acf56bd2 on 901f874c5af7"
PHASES = {"mkdir": 1, "create": 1, "stat": 1, "rename": 2, "unlink": 1}


def diskstats(devices):
    result = {}
    for line in Path("/proc/diskstats").read_text().splitlines():
        columns = line.split()
        if columns[2] in devices:
            result[columns[2]] = {
                "flushes": int(columns[18]), "flush_ms": int(columns[19])
            }
    if result.keys() != set(devices):
        raise ValueError("Missing flush counters for one or more drives")
    return result


def collect(proc, command, log):
    with log.open("x") as output:
        rows = {}
        for line in proc.stdout:
            received = time.monotonic()
            output.write(line)
            if line.startswith("BENCH_OK kind=meta "):
                row = dict(word.split("=", 1) for word in line.split()[1:])
                phase = row["phase"]
                if phase in rows:
                    raise ValueError(f"Duplicate phase {phase} in {log}")
                rows[phase] = {
                    "ops": int(row["ops"]), "fail": int(row["fail"]),
                    "wall_s": float(row["wall_s"]), "received": received,
                }
        rc = proc.wait()
    return {"command": command, "rc": rc, "phases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bench", type=Path)
    parser.add_argument("endpoint")
    parser.add_argument("export")
    parser.add_argument("out", type=Path)
    parser.add_argument("--files", type=int, required=True)
    parser.add_argument("--first-id", type=int, required=True)
    parser.add_argument("--clients", type=int, choices=(1, 4, 16, 64), required=True)
    parser.add_argument("--devices", nargs=3, required=True)
    args = parser.parse_args()
    if args.files < 1 or args.files >= 2**32:
        parser.error("--files must be between 1 and 4294967295")
    if not 0 <= args.first_id <= 2**64 - args.clients:
        parser.error("--first-id must leave space for all client IDs")
    if len(set(args.devices)) != 3:
        parser.error("--devices must name three distinct drives")
    diskstats(args.devices)
    args.out.mkdir()
    env = dict(os.environ, EFS_TRANSPORT="tcp")
    clients = []
    for i in range(args.clients):
        command = [
            str(args.bench.resolve()), args.endpoint, "--meta", "--export", args.export,
            "--dirs", "1", "--files", str(args.files), "--workers", "1",
            "--id", str(args.first_id + i), "--phases", "create,stat,rename,unlink",
        ]
        with (args.out / f"client-{i}.stderr").open("x") as stderr:
            proc = subprocess.Popen(
                ["sh", "-c", 'read -r go && exec "$@"', "m2-gate", *command],
                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=stderr, text=True,
            )
        clients.append((proc, command, args.out / f"client-{i}.stdout"))

    with ThreadPoolExecutor(max_workers=args.clients) as readers:
        work = [readers.submit(collect, *entry) for entry in clients]
        before = diskstats(args.devices)
        started = time.monotonic()
        for proc, _, _ in clients:
            proc.stdin.write("go\n")
            proc.stdin.close()
        released = time.monotonic()
        results = [job.result() for job in work]
        finished = time.monotonic()
    after = diskstats(args.devices)
    elapsed = finished - started
    drives = {}
    for dev in args.devices:
        flushes = after[dev]["flushes"] - before[dev]["flushes"]
        flush_ms = after[dev]["flush_ms"] - before[dev]["flush_ms"]
        if min(flushes, flush_ms) < 0:
            raise ValueError(f"Flush counter reset on {dev}")
        drives[dev] = {
            "before": before[dev], "after": after[dev],
            "flushes_per_s": flushes / elapsed,
            "ms_per_flush": flush_ms / flushes if flushes else None,
        }

    valid = all(
        result["rc"] == 0 and result["phases"].keys() == PHASES.keys() and
        all(row["fail"] == 0 and row["wall_s"] > 0 and
            row["ops"] == (1 if phase == "mkdir" else args.files * PHASES[phase])
            for phase, row in result["phases"].items())
        for result in results
    )
    phases = {}
    if valid:
        for phase in PHASES:
            rows = [r["phases"][phase] for r in results]
            ops = sum(row["ops"] for row in rows)
            start_estimate = min(row["received"] - row["wall_s"] for row in rows)
            end_observed = max(row["received"] for row in rows)
            duration = end_observed - start_estimate
            phases[phase] = {
                "ops": ops,
                "client_wall_s": [row["wall_s"] for row in rows],
                "estimated_envelope_s": duration,
                "estimated_ops_per_s": ops / duration if duration else None,
            }
    summary = {
        "label": LABEL, "valid": valid, "clients": results, "phases": phases,
        "release_span_s": released - started, "cohort_wall_s": elapsed, "drives": drives,
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())

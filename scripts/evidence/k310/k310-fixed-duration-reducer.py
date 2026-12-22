#!/usr/bin/env python3
# Run: python3.9 scripts/evidence/k310/k310-fixed-duration-reducer.py INPUT_JSON [--synthetic]. Page: docs/status/2026-12/client-scaling-k310.md.
"""Reduce a complete fixed-duration scaling run and separate counter passes."""
import argparse
from collections import defaultdict
import itertools
import json
import statistics

ROWS = {
    "K310": ("daemon_read", ("read_cache_hit",)),
    "K311": ("daemon_write", ("dirty_accounting", "reclaim_kick")),
    "K314": ("daemon_getattr", ("lookup_memo_access",)),
    "K315": ("daemon_write", ("buffer_pool_access",)),
    "K316": ("daemon_write", ("unit_wake",)),
}
WORKERS = (1, 4, 16, 64)
REPEATS = (1, 2, 3)
PLACE = ("host", "devices", "transport", "leaders", "members", "mount_member", "io_mode")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def spread(values):
    return dict(median=statistics.median(values), minimum=min(values), maximum=max(values))


def reduce(data, provenance):
    require(data["provenance"] == provenance, "wrong input provenance")
    expected = {(arm, row, workers, repeat) for row, workers in itertools.product(ROWS, WORKERS)
                for arm, repeats in (("stock", REPEATS), ("counters", (1,))) for repeat in repeats}
    cells = {}
    first = None
    builds = data["builds"]
    require(set(builds) == {"stock","counters"} and builds["stock"] != builds["counters"],
            "distinct verified stock and counter binary identities required")
    for arm in builds:
        require(len(builds[arm]) == 64 and all(c in "0123456789abcdef" for c in builds[arm]),
                "build IDs must be lowercase SHA-256 values")
    for record in data["cells"]:
        key = tuple(record[field] for field in ("arm","row","workers","repeat"))
        require(key in expected and key not in cells, f"unexpected or duplicate cell {key}")
        arm, row, workers, _ = key
        require(record["verified"] is True and record["rc"] == 0, f"failed arm {key}")
        require(record["source_base"] == data["source_base"] and
                record["binary_sha256"] == builds[arm], f"build mismatch {key}")
        require(record["before"] == record["after"], f"placement or term changed in {key}")
        before = record["before"]
        require(all(before.get(k) not in (None,"",[],{}) for k in PLACE), f"missing placement {key}")
        require(set(before["leaders"]) == {"0","2"} and
                all(v in before["members"] for v in before["leaders"].values()) and
                before["mount_member"] in before["members"], f"invalid placement {key}")
        match = tuple(before[k] for k in PLACE)
        if first is None:
            first = match
        require(match == first, f"not a matched fixture {key}")
        require(type(record["calls"]) is int and record["calls"] > 0, f"missing calls {key}")
        if arm == "stock":
            require((record["warm_seconds"],record["measured_seconds"]) == (2,10),
                    f"not a 2+10 second cell {key}")
            require(record.get("events") is None, f"stock emitted counter evidence {key}")
        else:
            require(record.get("measured_seconds") is None and
                    record["counter_interval"] == record["call_interval"] == "process-lifetime",
                    f"counter interval differs from denominator {key}")
            require(type(record["lost"]) is int and record["lost"] == 0, f"lost events {key}")
            denom, targets = ROWS[row]
            counts = record["events"]
            require(all(type(counts.get(k)) is int and counts[k] > 0 for k in (denom,*targets)),
                    f"zero or missing activation event {key}")
        cells[key] = record
    require(set(cells) == expected, f"missing cells: {sorted(expected-set(cells))}")
    stock_order = [(r["row"],r["workers"],r["repeat"]) for r in data["cells"] if r["arm"]=="stock"]
    planned = [(row,w,repeat) for repeat in REPEATS
               for row in (ROWS if repeat != 2 else reversed(ROWS))
               for w in (WORKERS if repeat != 2 else reversed(WORKERS))]
    require(stock_order == planned, "stock repeats do not follow the alternating schedule")
    require(all(r["arm"]=="stock" for r in data["cells"][:60]), "counter pass interleaved with stock")

    summaries, ranking = [], []
    for row, (denom, targets) in ROWS.items():
        rates = defaultdict(list)
        plateaus = []
        uncertain = []
        for workers in WORKERS:
            for repeat in REPEATS:
                rates[workers].append(cells["stock",row,workers,repeat]["calls"]/10)
            counters = cells["counters",row,workers,1]["events"]
            summary = dict(row=row,workers=workers,calls_s=spread(rates[workers]),
                           scale_vs_one=spread([v/b for v,b in zip(rates[workers],rates[1])]),
                           call_event=denom,observed_calls=counters[denom],
                           process_events={k:counters[k] for k in targets},
                           events_per_call={k:counters[k]/counters[denom] for k in targets})
            if workers != 1:
                previous = WORKERS[WORKERS.index(workers)-1]
                ratios = [a/b for a,b in zip(rates[workers],rates[previous])]
                summary["gain_vs_previous"] = spread(ratios)
                if max(ratios) <= 1.02:
                    plateaus.append(workers)
                elif min(ratios) <= 1.02:
                    uncertain.append(workers)
            summaries.append(summary)
        ranking.append(dict(row=row, first_confirmed_flat_step=plateaus[0] if plateaus else None,
                            flat_steps=plateaus, inconclusive_steps=uncertain,
                            scale_64_vs_one=spread([v/b for v,b in zip(rates[64],rates[1])]),
                            events_per_call_at_64=summaries[-1]["events_per_call"]))
    ranking.sort(key=lambda r:(r["first_confirmed_flat_step"] or 999,
                               r["scale_64_vs_one"]["median"],r["row"]))
    return dict(provenance=provenance,summaries=summaries,scaling_limit_order=ranking)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input")
    parser.add_argument("--synthetic",action="store_true")
    args=parser.parse_args()
    try:
        with open(args.input, encoding="utf-8") as stream:
            data=json.load(stream)
        print(json.dumps(reduce(data,"synthetic" if args.synthetic else "physical"),indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2,f"input rejected: {error}\n")


if __name__=="__main__":
    main()

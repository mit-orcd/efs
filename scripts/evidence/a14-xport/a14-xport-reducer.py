#!/usr/bin/env python3
# Run: python3.9 scripts/evidence/a14-xport/a14-xport-reducer.py NORMALIZED_ARMS_JSON [--synthetic]. Page: docs/status/2026-12/a14-xport-physical-echo-floor.md.
"""Offline queue-69 reducer. Reads normalized JSON, never starts experiments."""
import argparse
from collections import defaultdict
import json
import math
import statistics

KINDS = ("ae_empty", "ae_entries", "ae_rep", "transport_receipt")
MATCH = ("commit", "build", "hosts", "devices", "transport", "leaders", "mount_member",
         "members", "workload", "depth", "tool")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value, label, minimum=0):
    require(type(value) in (int, float) and math.isfinite(value) and value >= minimum,
            f"invalid {label}")
    return value


def integer(value, label, minimum=0):
    require(type(value) is int and value >= minimum, f"invalid {label}")
    return value


def stats(values):
    require(bool(values), "empty distribution")
    ordered = sorted(values)
    return dict(n=len(values), p50=statistics.median(ordered),
                p99=ordered[math.ceil(.99 * len(ordered)) - 1],
                minimum=ordered[0], maximum=ordered[-1])


def histogram(frames):
    require(set(frames) == set(KINDS), "AE, AE_REP and receipt evidence required separately")
    result = {}
    for kind in KINDS:
        bins = frames[kind]
        count = total_bytes = entries = 0
        payload_counts = {}
        for entry in bins:
            size = integer(entry["payload_bytes"], "payload bytes")
            n = integer(entry["count"], "histogram count", 1)
            per_frame = integer(entry["entries_per_frame"], "entries per frame")
            require(size not in payload_counts or kind == "ae_entries", "duplicate histogram size")
            require((kind == "ae_entries") == (per_frame > 0), "entries outside populated AE")
            if kind == "transport_receipt":
                require(size == 0, "transport receipt body must be empty")
            else:
                require(size >= 80, "Raft body shorter than its fixed header")
            count += n
            total_bytes += (size + 5) * n
            entries += per_frame * n
            payload_counts[size] = payload_counts.get(size, 0) + n
        median = None
        running = 0
        for size, n in sorted(payload_counts.items()):
            running += n
            if running >= (count + 1) // 2:
                median = size
                break
        result[kind] = dict(frames=count, framed_bytes=total_bytes, entries=entries,
                            median_observed_payload_bytes=median,
                            sizes=sorted(payload_counts),
                            entries_per_frame=entries / count if count else None)
    return result


def echo_summary(record, frames, transport):
    cap = record.get("rdma_cap_bytes")
    if transport == "rdma":
        integer(cap, "negotiated RDMA frame cap", 5)
    else:
        require(cap is None, "TCP record carries an RDMA cap")
    observations = {}
    expected = {size for values in frames.values() for size in values["sizes"]}
    for sample in record["echo"]:
        size = integer(sample["payload_bytes"], "echo payload")
        require(size not in observations, "duplicate echo size")
        require(sample["transport"] == transport, "echo transport mismatch")
        exclusion = "CLI ceiling" if size > 1024 * 1024 else None
        if not exclusion and transport == "rdma" and size + 5 > cap:
            exclusion = "negotiated RDMA cap"
        durations = sample["rtt_us"]
        if exclusion:
            require(sample["status"] == "excluded" and not durations,
                    "unsupported echo size must be explicitly excluded")
            observations[size] = dict(status="excluded", reason=exclusion)
        else:
            require(sample["status"] == "measured", "supported echo sample missing")
            require(sample["evidence"] == "timed_echo_request_reply", "echo evidence is not actual RTT")
            observations[size] = dict(status="measured",
                                      rtt_us=stats([number(x, "echo RTT", 1e-9) for x in durations]))
    require(expected <= observations.keys(), "missing echo sizes or cap exclusions")
    return observations


def union_length(intervals):
    cursor = total = 0
    for start, end in sorted(intervals):
        if end > cursor:
            total += end - max(start, cursor)
            cursor = end
    return total


def share(commit_rows):
    for row in commit_rows:
        start = row.get("proposal_boundary")
        end = row.get("durable_quorum_boundary")
        if (row.get("matched_durable_boundaries") is not True
                or not isinstance(start, dict) or not isinstance(end, dict)
                or set(start) != {"group", "term", "index"}
                or start != end
                or any(type(start[key]) is not int or start[key] < 0 for key in start)):
            return {"status": "share unknown", "reason": "unmatched durable boundaries"}
    if not all("critical_transport_intervals_us" in row for row in commit_rows):
        return {"status": "share unknown", "reason": "missing critical-path intervals"}
    percentages = []
    for row in commit_rows:
        durations = []
        for a, b in row["critical_transport_intervals_us"]:
            number(a, "interval start")
            number(b, "interval end")
            require(a < b <= row["wall_us"], "critical-path interval outside matched commit")
            durations.append((a, b))
        percentages.append(100 * union_length(durations) / row["wall_us"])
    dist = stats(percentages)
    return {"status": "measured from matched intervals", "percentage": dist,
            "above_five_percent_at_p50": dist["p50"] > 5}


def summarize(record, provenance):
    require(record.get("provenance") == provenance, "synthetic/physical provenance mismatch")
    mode = record["condition"]
    require(mode in ("idle", "loaded"), "expected idle or loaded")
    context = record["context"]
    require(all(key in context and context[key] not in (None, "", [], {}) for key in MATCH),
            "missing build, placement or tool evidence")
    require(context["transport"] in ("tcp", "rdma"), "invalid transport")
    require(set(context["leaders"]) == {"0", "2"}, "both leaders required")
    require(all(member in context["members"] for member in
                (*context["leaders"].values(), context["mount_member"])), "leader/member mismatch")
    require(record["observed_before"] == context == record["observed_after"],
            "mixed leader, placement, build or transport observations")
    require(record["counter_coverage"] == "complete_window", "missing counter coverage")
    seconds = number(record["seconds"], "window seconds", 1e-9)
    frames = histogram(record["frames"])
    echoes = echo_summary(record, frames, context["transport"])
    require(record["batches"], "missing timed sender batches")
    batch_frames, batch_time = [], []
    for batch in record["batches"]:
        batch_frames.append(integer(batch["acknowledged_frames"], "batch ACKs", 1))
        require(batch_frames[-1] <= min(8, integer(context["depth"], "depth", 1)),
                "batch exceeds observed depth")
        batch_time.append(number(batch["elapsed_us"], "batch elapsed", 1e-9))
    individually_timed = record.get("individual_frame_timing", [])
    require(all(t["kind"] in KINDS and t["evidence"] == "timed_frame_request_reply"
                for t in individually_timed), "invalid individual frame RTT proof")
    frame_rtt = {kind: stats([number(t["rtt_us"], "frame RTT", 1e-9) for t in individually_timed
                             if t["kind"] == kind]) for kind in KINDS
                 if any(t["kind"] == kind for t in individually_timed)}
    committed = integer(record["committed_entries"], "committed entries")
    require(mode != "loaded" or committed > 0, "loaded baseline has no durable commits")
    commits = record["commit_samples"]
    require(len({r["id"] for r in commits}) == len(commits) <= committed,
            "duplicate or excess commit samples")
    require(commits or mode == "idle", "missing commit wall samples")
    for commit in commits:
        number(commit["wall_us"], "durable wall time", 1e-9)
    counters = record["counters"]
    for key in ("send_posts", "receive_reposts", "completion_polls", "completions"):
        integer(counters[key], key)
    for key in ("posting_us", "polling_us"):
        number(counters[key], key)
    posts = counters["send_posts"]
    for values in frames.values():
        values["frames_per_commit"] = values["frames"] / committed if committed else None
        median_size = values["median_observed_payload_bytes"]
        values["median_size_echo"] = echoes.get(median_size)
    return dict(condition=mode, committed_entries=committed, frames=frames, echo=echoes,
                elapsed_batch_us=stats(batch_time), acknowledged_frames_per_batch=stats(batch_frames),
                amortized_batch_us_per_ack=sum(batch_time) / sum(batch_frames),
                individually_timed_rtt_us=frame_rtt,
                commit_wall_us=stats([r["wall_us"] for r in commits]) if commits else None,
                posting_and_polling_us_per_commit=(counters["posting_us"] + counters["polling_us"]) / committed if committed else None,
                send_posts_per_second=posts / seconds,
                send_posts_per_commit=posts / committed if committed else None,
                receive_reposts_per_second=counters["receive_reposts"] / seconds,
                completions_per_poll=counters["completions"] / counters["completion_polls"] if counters["completion_polls"] else None,
                commit_transport_share=share(commits) if commits else {"status":"share unknown", "reason":"no durable commit samples"})


def reduce(records, provenance):
    pairs = defaultdict(dict)
    require(bool(records), "no input records")
    for record in records:
        pair = record["pair_id"]
        require(isinstance(pair, str) and bool(pair), "missing pair ID")
        condition = record["condition"]
        require(condition not in pairs[pair], "duplicate idle/loaded cell")
        pairs[pair][condition] = record
    rows = []
    for pair, arms in pairs.items():
        require(set(arms) == {"idle", "loaded"}, f"missing idle or loaded evidence for {pair}")
        idle, loaded = arms["idle"], arms["loaded"]
        require(idle["context"] == loaded["context"], f"mixed leader, transport or fixture in {pair}")
        require(idle.get("rdma_cap_bytes") == loaded.get("rdma_cap_bytes"), f"RDMA cap mismatch in {pair}")
        require((idle["sequence"], loaded["sequence"]) in ((1,2),(2,1)), "invalid pair order")
        require(not idle["data_load"] and bool(loaded["data_load"]), "missing loaded/idle conditions")
        rows.append(dict(pair_id=pair, context=idle["context"], loaded_condition=loaded["data_load"],
                         idle=summarize(idle, provenance), loaded=summarize(loaded, provenance)))
    return dict(provenance=provenance, paired_cells=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="JSON array of normalized arm records")
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    try:
        with open(args.input, encoding="utf-8") as stream:
            records = json.load(stream)
        print(json.dumps(reduce(records, "synthetic" if args.synthetic else "physical"), indent=2))
    except (OSError, TypeError, ValueError, KeyError) as error:
        parser.exit(2, f"input rejected: {error}\n")


if __name__ == "__main__":
    main()

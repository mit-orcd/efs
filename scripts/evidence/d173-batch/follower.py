#!/usr/bin/env python3
"""D173. Attribute replication delays using only same-machine intervals."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path

from analyze import FOLLOWER, analyze, require, stats, write_table


def group_by_key(events):
    """Data keys contain the full interval, reply keys contain a match.
    Keep every occurrence in source order. No offset between clocks assumed.
    """
    by_key = defaultdict(lambda: defaultdict(list))
    for node, ev in enumerate(events):
        for stage in "EWYORGJ":
            for t, g, src, dst, lo, hi, context in ev[stage]:
                require(node == (src if stage in "EWYO" else dst), ("misrouted", stage))
                # host_read_probe can clear the read context between E and W
                # when a separate probe already carries it. The data range
                # and FIFO order stay unchanged (raft_host.c:1766-1800).
                by_key[g, src, dst, lo, hi, 0 if lo else context][stage].append(t)
    return by_key


def windows(events):
    # Queue attempts, exact Raft timer state and reason, before installing
    # the new outstanding range. A positive reply may retire only a prefix.
    out = defaultdict(list)
    partial = defaultdict(list)
    for lid, ev in enumerate(events):
        require(len(ev["U"]) == len(ev["T"]), "missing timer state")
        for u, entry in zip(ev["U"], ev["T"]):
            t, g, term, lo, hi, peer, who = entry
            at, ug, to, inflight, end, ticks, timeout = u
            require((who, g, peer) == (lid, ug, to) and at <= t, "bad timer join")
            require(not timeout or (inflight and ticks >= 10), "early retry")
            out[g, lid, peer, lo, hi].append((t, inflight, end, ticks, timeout))
        for t, g, peer, lo, hi, match, ok in ev["Z"]:
            if ok and lo and lo <= match < hi:
                partial[g, lid, peer, match+1].append((t, hi))
    return out, partial


class Intervals:
    """Single Raft pump intervals. A wait can span several barriers."""
    def __init__(self, ev, disk=False):
        if disk:
            self.segments = [(a, b, None) for _, _, _, _, a, b, _ in ev["S"]]
        else:
            # A paired barrier belongs to both groups. Count its interval
            # once, never as time spent solely on the other group.
            self.segments = sorted((a, b, (g, extra[0]-1) if extra and extra[0] else (g,))
                                   for b, g, a, rc, *extra in ev["P"])
        self.ends = [b for _, b, _ in self.segments]
        require(all(not row[3] for row in ev["P"]), "failed receive persistence")
        require(all(a <= b and (not i or a >= self.ends[i-1])
                    for i, (a, b, _) in enumerate(self.segments)), "overlapping pump work")

    def overlap(self, start, end, group):
        same = other = 0
        j = bisect_right(self.ends, start)
        while j < len(self.segments):
            a, b, g = self.segments[j]
            if a >= end:
                break
            us = min(b, end)-max(a, start)
            if g is not None and group in g:
                same += us
            else:
                other += us
            j += 1
        return same, other


def join_frames(events, floors=None):
    timers, partial = windows(events)
    floors = floors or {}
    frames, replies = [], defaultdict(list)
    for key, stages in group_by_key(events).items():
        g, src, dst, lo, hi, context = key
        # Exclude initial formation sends to members not yet listening.
        # Retain any frame that reaches even one measured index.
        if hi < floors.get(g, 0):
            continue
        needed = "EWYORGJ" if lo else "WYOR"
        require(len({len(stages[tag]) for tag in needed}) == 1, ("stage counts", key,
                {k: len(v) for k, v in stages.items()}))
        for j, sent in enumerate(stages["W"]):
            e = {tag: stages[tag][j] for tag in needed}
            require(sent <= e["Y"] <= e["O"], ("transport completion", key))
            if not lo:
                # A later identical reply can replace a queued one. Use
                # the last enqueue before this send and record ambiguity.
                enq = stages["E"]
                k = bisect_right(enq, sent)-1
                require(k >= 0, ("reply enqueue", key))
                e["E"] = enq[k]
                e["unique"] = len(enq) == 1
                replies[g, dst, src, hi].append(e)
                continue
            require(e["E"] <= sent and e["R"] <= e["G"] <= e["J"], ("data order", key))
            frames.append(dict(group=g, leader=src+1, peer=dst+1, lo=lo, hi=hi, **e))
    frames.sort(key=lambda r: (r["leader"], r["E"]))
    previous = {}
    for r in frames:
        g, lid, peer, lo, hi = r["group"], r["leader"]-1, r["peer"]-1, r["lo"], r["hi"]
        queue = timers[g, lid, peer, lo, hi]
        require(queue, "unmatched timer")
        t, inflight, end, ticks, timeout = queue.pop(0)
        require(t >= r["E"], ("outbox timestamp", g, lo))
        candidates = [x for x, prior_end in partial[g, lid, peer, lo]
                      if x <= r["E"] and prior_end >= lo]
        if timeout:
            prev = previous[g, lid, peer]
            require(prev["lo"] <= inflight == lo <= end == prev["hi"], "wrong timeout range")
            if inflight != prev["lo"]:
                # A retained suffix inherits the original send tick. Prove
                # its new start with a reply covering exactly through lo-1.
                require(any(prev["E"] <= x <= r["E"] and prior_end == end
                            for x, prior_end in partial[g, lid, peer, lo]),
                        "missing suffix acknowledgement")
        r["age"] = r["E"]-previous[g, lid, peer]["E"] if timeout else None
        previous[g, lid, peer] = r
        r.update(outstanding=inflight, previous_end=end, ticks=ticks if inflight else 0,
                 timeout=timeout, partial_us=r["E"]-max(candidates) if candidates else None)
    require(not any(v for (g, _, _, _, hi), v in timers.items() if hi >= floors.get(g, 0)),
            "unmatched Raft sends")
    # Only a received Raft reply that actually advances match provides a vote.
    progress = {}
    for lid, ev in enumerate(events):
        for t, g, term, old, new, peer, who in ev["A"]:
            require(who == lid, "wrong member")
            if new < floors.get(g, 0):
                continue
            candidates = [x for x in replies[g, lid, peer, new] if x["R"] <= t]
            require(candidates, ("missing ack", lid, peer, g, new))
            answer = min(candidates, key=lambda x: x["R"])
            for idx in range(old+1, new+1):
                progress[g, lid, peer, idx] = dict(answer, advance=t)
    return frames, progress


def phase(repeat, reply, start, published):
    # All four tests use the follower's clock at arrival of a repeated entry.
    if repeat < start:
        return "before_sync"
    if repeat < published:
        return "in_sync"
    if repeat < reply["W"]:
        return "covered"
    return "reply_started"


def classify(frames, progress, files, ledgers):
    owners = {(r["group"], r["index"]): r["workers"] for r in files}
    terms = {(r["group"], r["index"]): r["term"] for r in files}
    first = {}
    for r in frames:
        g, lid, peer = r["group"], r["leader"]-1, r["peer"]-1
        counts = Counter()
        arms = set()
        for idx in range(r["lo"], r["hi"]+1):
            key = g, lid, peer, idx
            arm = owners.get((g, idx))
            if arm:
                arms.add(arm)
                counts["files"] += 1
            if key not in first:
                first[key] = r
                continue
            prior = first[key]
            counts["repeated"] += 1
            if not arm:
                continue
            counts["extra"] += 1
            reply = progress[key]
            counts["ack_at_leader"] += int(reply["R"] <= r["E"])
            counts["processed_before_retry"] += int(reply["advance"] <= r["E"])
            written, start, _, published, _, _ = ledgers[peer][0][g, terms[g, idx], idx]
            require(prior["R"] <= r["R"] and prior["J"] <= r["J"], "out of order")
            counts[phase(r["R"], reply, start, published)] += 1
            counts["written_by_dispatch"] += int(written <= r["J"])
            counts["durable_by_dispatch"] += int(published <= r["J"])
            counts["prior_transport_done"] += int(prior["O"] <= r["E"])
        require(len(arms) <= 1, "mixed experiments")
        reason = ("timer" if r["timeout"] else "partial" if counts["repeated"] and
                  r["partial_us"] is not None else "other" if counts["repeated"] else "new")
        prev = r["previous_end"]
        require(reason != "partial" or (not r["outstanding"] and r["previous_end"] >= r["lo"]),
                "partial response cleared a different batch")
        r.update(arm=next(iter(arms), "setup"), reason=reason,
                 adds_suffix=int(counts["repeated"] < r["hi"]-r["lo"]+1),
                 extends=int(r["timeout"] and r["hi"] > prev))
        for k in ("files", "repeated", "extra", "ack_at_leader", "processed_before_retry",
                  "before_sync", "in_sync", "covered", "reply_started", "written_by_dispatch", "durable_by_dispatch",
                  "prior_transport_done"):
            r[k] = counts[k]
    return first

def timings(events, ledgers, files, first, progress):
    pumps = [Intervals(ev) for ev in events]
    disks = [Intervals(ev, disk=True) for ev in events]
    for f in files:
        g, idx, lid, term = f["group"], f["index"], f["leader"]-1, f["term"]
        for peer in range(3):
            if peer == lid:
                continue
            key = g, lid, peer, idx
            req, rep = first[key], progress[key]
            write, begin, ret, pub, slot, _ = ledgers[peer][0][g, term, idx]
            require(req["J"] <= write <= begin <= ret <= pub <= rep["E"] <= rep["W"],
                    ("unproven prefix", key, req, rep, write, pub))
            require(f["append_us"] <= req["E"] <= req["W"] <= rep["R"] <= rep["advance"],
                    ("leader timing", key))
            same, other = pumps[peer].overlap(req["R"], req["J"], g)
            same2, other2 = pumps[lid].overlap(rep["R"], rep["advance"], g)
            transport = (rep["R"]-req["W"])-(rep["W"]-req["R"])
            parts = dict(to_outbox=req["E"]-f["append_us"],
                         outbox=req["W"]-req["E"], transport=transport,
                         follower_wait=req["J"]-req["R"], write=write-req["J"],
                         sync_queue=begin-write, sync=ret-begin,
                         after_sync=rep["E"]-ret, reply_outbox=rep["W"]-rep["E"],
                         leader_wait=rep["advance"]-rep["R"])
            total = rep["advance"]-f["append_us"]
            chosen = peer+1 == f["first_peer"]
            require(sum(parts.values()) == total and (not chosen or total == f["append_peer"]),
                    ("interval sum", key))
            # A prior window may have advanced after a retry was queued.
            # Count only the intersection, never a negative wait.
            before = progress.get((g, lid, peer, req["lo"]-1))
            overlap = (max(0, min(req["E"], before["advance"])-f["append_us"])
                       if before else 0)
            yield dict(file=f["file"], arm=f["workers"], group=g, index=idx, leader=lid+1,
                       peer=peer+1, chosen=int(chosen), unique_reply=int(rep["unique"]),
                       append_peer=total, append_quorum=f["append_quorum"], **parts,
                       before_decode=req["G"]-req["R"], same_group=same, other_group=other,
                       leader_same=same2, leader_other=other2, sync_slot=slot,
                       prior_sync=disks[peer].overlap(write, begin, g)[1],
                       prior_window=overlap,
                       transport_round=req["O"]-req["W"], reply_round=rep["O"]-rep["W"])


def preceding_windows(events, frames):
    # One row per original window, including those refreshed on timeout.
    # Match by the old outstanding range, not by a clock on another VM.
    pumps = [Intervals(ev) for ev in events]
    previous = {}
    for r in frames:
        key = r["group"], r["leader"], r["peer"]
        r["expired"] = 0
        r["inbox_us"] = r["J"]-r["R"]
        r["other_us"] = pumps[r["peer"]-1].overlap(r["R"], r["J"], r["group"])[1]
        if r["timeout"]:
            previous[key]["expired"] = 1
        previous[key] = r


def summarize(frames, rows):
    report = {}
    for _, _, arm in FOLLOWER:
        f = [r for r in frames if r["arm"] == arm]
        data = [r for r in rows if r["arm"] == arm and r["chosen"]]
        require(len(data)*2 == sum(r["files"]-r["extra"] for r in f), "create total")
        cols = [k for k in data[0] if k not in ("file", "arm", "group", "index", "leader",
                                               "peer", "chosen", "unique_reply", "sync_slot")]
        timing = {k: stats(r[k] for r in data) for k in cols}
        counts = {}
        for kind in ("new", "timer", "partial", "other"):
            selected = [r for r in f if r["reason"] == kind]
            counts[kind] = dict(frames=len(selected),
                                only_repeated=sum(not r["adds_suffix"] for r in selected),
                                only_repeated_files=sum(r["extra"] for r in selected if not r["adds_suffix"]),
                                age_us=stats(r["age"] for r in selected if r["timeout"]),
                                partial_us=stats(r["partial_us"] for r in selected if kind == "partial"),
                                **{
                k: sum(r[k] for r in selected) for k in
                ("files", "extra", "adds_suffix", "ack_at_leader", "processed_before_retry",
                 "before_sync", "in_sync", "covered", "reply_started", "written_by_dispatch", "durable_by_dispatch",
                 "prior_transport_done")})
        by_expiry = {}
        for expired in (0, 1):
            sample = [r for r in f if r["expired"] == expired]
            by_expiry[expired] = {k: stats(r[k] for r in sample) for k in ("inbox_us", "other_us")}
        report[arm] = dict(first_peer_us=timing, counts=counts, by_expiry=by_expiry)
        print(arm, "frames", len(f), "retry reasons", {k:v["frames"] for k,v in counts.items()},
              "append to peer mean us", timing["append_peer"]["mean"])
    return report


def main(directory):
    events, ledgers, files = analyze(directory, FOLLOWER)
    # Exclude only indices at or below the fully formed pre-load baseline.
    # A first file frame can include earlier directory entries.
    import re
    baseline = directory/"ready.txt"
    if not baseline.exists():
        baseline = directory/"formed.txt"
    initial = re.findall(r"group (\d+) role=\w+ commit=(\d+) applied=(\d+) voters=0x7",
                         baseline.read_text())
    require(len(initial) == 6 and len(set(initial)) == 2 and
            all(initial.count(row) == 3 for row in initial), "unstable baseline")
    require(all(len({f["term"] for f in files if f["group"] == g}) == 1 for g in (0, 2)),
            "change of term during workload")
    floors = {int(g): int(i)+1 for g, i, a in initial if i == a}
    require(set(floors) == {0, 2} and all(f["index"] >= floors[f["group"]] for f in files),
            "bad workload bounds")
    frames, progress = join_frames(events, floors)
    first = classify(frames, progress, files, ledgers)
    preceding_windows(events, frames)
    rows = list(timings(events, ledgers, files, first, progress))
    require(sum(r["extra"] for r in frames) == sum(f["extra_copies"] for f in files),
            "queued copies do not reconcile to transmissions")
    write_table(directory/"frames.tsv", frames)
    write_table(directory/"followers.tsv", rows)
    report = summarize(frames, rows)
    (directory/"follower.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    main(parser.parse_args().directory)

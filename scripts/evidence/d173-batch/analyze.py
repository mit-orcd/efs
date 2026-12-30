#!/usr/bin/env python3
"""Join observations by (group, term, index). No clocks cross hosts."""
import argparse
import csv
import json
import math
import statistics
import struct
from collections import Counter, defaultdict
from pathlib import Path

ROW = struct.Struct("<8Q")
WINDOW = [(0, 10000, 32), (10000, 20000, 16)]  # second run uses two 16-worker clients
FOLLOWER = [(0, 10000, "solo"), (10000, 20000, "pair"),
            (20000, 21000, "oneA"), (21000, 22000, "oneB")]
CASES = [(0, 10000, 4), (10000, 20000, 16), (20000, 30000, 32), (30000, 31000, 1)]


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def stats(values):
    v = sorted(values)
    if not v:
        return {}
    return dict(n=len(v), mean=round(statistics.mean(v), 3),
                p50=statistics.median(v), p95=v[math.ceil(.95 * len(v))-1],
                p99=v[math.ceil(.99 * len(v))-1], maximum=v[-1])


def read_member(path, extra=""):
    data = path.read_bytes()
    require(data and len(data) % ROW.size == 0, (path, "partial trace"))
    events = defaultdict(list)
    for pos, (kind, *row) in enumerate(ROW.iter_unpack(data)):
        require(chr(kind) in "LSKADCFBIT" + extra, (path, pos, "failure/rotation/unknown", kind, row))
        events[chr(kind)].append(tuple(row))
    return events


def ledger(ev):
    # Entry ordinal is node-wide across both groups. The byte prefix must
    # include every such entry and exclude the first following one.
    logs = ev["L"]
    covered = {}
    batches = []
    prev = 0
    last_end = None
    for slot, (published, before, after, end, begin, returned, old_end) in enumerate(ev["S"]):
        require(prev == before <= after <= len(logs), ("prefix", slot, before, after))
        require(begin <= returned <= published and old_end < end, ("time or offset", slot))
        require(last_end is None or last_end == old_end, ("byte discontinuity", slot))
        last_end = end
        keys = []
        for serial in range(before+1, after+1):
            t, group, term, idx, ordinal, byte_end, opcode = logs[serial-1]
            key = group, term, idx
            require(ordinal == serial and old_end < byte_end <= end and t <= begin,
                    ("entry outside guaranteed prefix", slot, key))
            require(key not in covered, ("entry reused", key))
            covered[key] = (t, begin, returned, published, slot, opcode)
            keys.append(key)
        if after < len(logs):
            require(logs[after][5] > end, ("omitted covered entry", slot))
        batches.append((slot, before, after, old_end, end, begin, returned, published, keys))
        prev = after
    require(prev == len(logs), ("uncovered log tail", prev, len(logs)))
    return covered, batches


def expand(events):
    by_key = {}
    for t, g, term, old, new, v, member in events:
        require(new >= old, ("regressing index", old, new))
        for idx in range(old+1, new+1):
            key = g, term, idx
            require(key not in by_key, ("duplicate advancement", key))
            by_key[key] = t, v, member
    return by_key


def leaders(events, ledgers):
    # A CREATE may have been issued on a follower. Find the leader by the
    # actual commitment of the same entry, never by the RPC destination.
    proofs = {}
    for lid, (ev, (covered, _)) in enumerate(zip(events, ledgers)):
        own = expand(ev["D"])
        peer = [expand([r for r in ev["A"] if r[5] == p]) for p in range(3)]
        applied = {(g, term, idx): t for t, g, term, idx, *_ in ev["I"]}
        for key, (ct, mask, who) in expand(ev["C"]).items():
            require(key not in proofs and lid == who, ("ambiguous commit", key))
            proofs[key] = lid, ct, mask, own, peer, covered, applied
    return proofs


def creates(origin, ev, proofs):
    enter = {(g, term, idx): (t0, parent, fid) for _, g, term, idx, t0, parent, fid in ev["B"]}
    applied = {(g, term, idx): t for t, g, term, idx, *_ in ev["I"]}
    # A forwarded verdict can carry term zero. Resolve only an unambiguous
    # group/index on these fresh, single-term logs. Check every replica below.
    terms = {}
    for g, term, idx in proofs:
        require((g, idx) not in terms, ("ambiguous entry", g, idx))
        terms[g, idx] = term
    for verdict, g, reported, idx, proposal, submit, fid in ev["F"]:
        t0, parent, other = enter[g, reported, idx]
        term = reported or terms[g, idx]
        key = g, term, idx
        require(fid == other, ("bad ID", key))
        lid, ct, mask, own, peer, covered, leader_apply = proofs[key]
        node = lid+1
        direct = origin == node
        require(reported or not direct, ("missing leader term", key))
        append, begin, sync, published, slot, opcode = covered[key]
        votes = []
        for p in range(3):
            vote = (own if p == lid else peer[p]).get(key)
            if vote is not None:
                votes.append((vote[0], p))
            if mask & (1 << p):
                require(vote and vote[0] <= ct, ("vote unproven", key, p))
        require(mask in (3, 5, 6, 7) and len(votes) >= 2, ("no majority", key, mask))
        votes.sort()
        quorum = votes[1][0]
        first_peer, peer_id = min((t, p) for t, p in votes if p != lid)
        local = own[key][0]
        require(opcode == 1, ("not CREATE", opcode, key))
        require(append <= begin <= sync <= published <= local,
                ("invalid local timing", key))
        require(append <= quorum <= ct <= leader_apply[key], ("invalid commit timing", key))
        require(t0 <= proposal <= submit <= verdict and applied[key] <= verdict,
                ("invalid verdict timing", key))
        require(not direct or (proposal <= append and ct <= verdict), ("causality", key))
        yield dict(file=fid, origin=origin, leader=node, group=g, term=term, reported_term=reported, index=idx, parent=parent,
                   opcode=opcode, voters=mask, first_peer=peer_id+1, sync_slot=slot, second_vote=votes[1][1]+1,
                   enter_us=t0, proposal_us=proposal, append_us=append, sync_start_us=begin,
                   sync_return_us=sync, local_vote_us=local, first_peer_us=first_peer,
                   quorum_us=quorum, commit_us=ct, proposal_return_us=submit,
                   applied_us=leader_apply[key], verdict_us=verdict,
                   pre=proposal-t0, proposal_append=append-proposal if direct else None,
                   sync_queue=begin-append, sync_syscall=sync-begin,
                   sync_publish=local-sync, append_local=local-append, append_peer=first_peer-append,
                   append_quorum=quorum-append, quorum=quorum-proposal if direct else None,
                   after_local=max(0, quorum-local), wait_for_own=max(0, quorum-first_peer),
                   own_after_quorum=max(0, local-quorum),
                   overlap_lead=max(0, local-first_peer), decision=ct-quorum,
                   proposal_commit=ct-proposal if direct else None, append_commit=ct-append,
                   after_submit=max(0, ct-submit) if direct else None,
                   commit_apply=leader_apply[key]-ct, post=verdict-ct if direct else None,
                   proposal_verdict=verdict-proposal, through_verdict=verdict-t0)


def write_table(path, rows):
    with path.open("w", newline="") as f:
        fields = list(rows[0])
        w = csv.DictWriter(f, fieldnames=fields, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def occupancy(part):
    # Only one RPC ingress here. This interval excludes time waiting in
    # the client, in front of host_create_ex and after the verdict.
    require(len({r["origin"] for r in part}) == 1, "multiple ingress clocks")
    points = sorted((r[k], delta) for r in part
                    for k, delta in (("enter_us", 1), ("verdict_us", -1)))
    prev, count = points[0][0], 0
    durations = Counter()
    for t, delta in points:
        if t > prev:
            durations[count] += t-prev
        count += delta
        prev = t
    total = sum(durations.values())
    return dict(mean=round(sum(n*us for n, us in durations.items())/total, 3),
                peak=max(durations), time_us=dict(sorted(durations.items())))


def previous_matches(events):
    # Most recent distinct match advance before the one covering this
    # entry on the same leader, peer and group.
    previous, out = {}, {}
    for ev in events:
        for t, g, term, old, new, peer, lid in ev["A"]:
            k = lid, g, term, peer
            for idx in range(old+1, new+1):
                out[g, term, idx, peer+1] = previous.get(k, 0)
            previous[k] = t
    return out


def sends(events):
    queued = defaultdict(list)
    for i, ev in enumerate(events):
        for t, g, term, start, end, peer, lid in ev["T"]:
            require(i == lid and start <= end, "bad send")
            for idx in range(start, end+1):
                queued[g, term, idx, peer+1].append(t)
    return queued


def in_capture(stage, row, until, limits):
    if row[0] <= until:
        return True
    # Idle probes keep echoing the last match. Two independent five-second
    # cuts can separate send from arrival. Join all reply transport stages
    # through that index, including the idle tail, without extending the
    # deadline for any data, match advance, sync or new-term log entry.
    return stage in "EWYORGJ" and row[4] == 0 and row[5] <= limits[row[1]]


def digest_positions(path):
    """Require the same applied, committed index at all three voters."""
    import re
    heads = re.findall(r"kvdigest group=(\d+) applied=(\d+) commit=(\d+)", path.read_text())
    positions = {int(g): int(a) for g, a, c in heads if a == c}
    require(set(positions) == {0, 2} and len(heads) == 6 and
            all(heads.count((str(g), str(v), str(v))) == 3 for g, v in positions.items()),
            ("unmatched digest indices", path))
    return positions


def startup_index(path, group):
    """Last local log index before accepting new work, from election logs."""
    import re
    pattern = re.compile(rf"raft: group={group} (?:(?:pre)?vote granted .*?my_last=(\d+)/"
                         r"|became leader term=\d+ noop=(\d+) )")
    with path.open() as log:
        for line in log:
            m = pattern.search(line)
            if m:
                return int(m[1]) if m[1] else int(m[2]) - 1
    raise ValueError(("no startup index", path, group))


def check_prefix(directory, events, limits, member=None):
    # A restarted cluster may start after a saved cut. Never infer the
    # start from the first observed append, which could hide missing data.
    origin = directory / "origin.txt"
    start = {0: 0, 2: 0}
    if origin.exists():
        start = digest_positions(origin)
        ready = digest_positions(directory / "pre.txt")
        for g in start:
            require(0 < start[g] <= ready[g] < limits[g], ("bad saved cut", g))
            if member is not None:
                # A normal stop can elect a new leader between the prior
                # digest and restart. The third voter can miss that no-op.
                local = startup_index(directory / f"n{member}.log", g)
                require(start[g] <= local <= ready[g], ("unexpected restart index", member, g, local))
                start[g] = local
    for g, end in limits.items():
        indices = [row[3] for row in events["L"] if row[1] == g]
        require(len(indices) == end - start[g] and
                all(idx == want for want, idx in enumerate(indices, start[g] + 1)),
                ("incomplete digest prefix", g, start[g], end, indices[:2], indices[-2:]))


def bound_progress(events, floors):
    # At restart a follower can first acknowledge the complete saved
    # prefix. Preserve the event (including its time for previous_matches)
    # without expanding millions of pre-existing indices into Python keys.
    for stage in ("A", "D", "C"):
        rows = []
        for t, g, term, old, new, value, member in events[stage]:
            require(old <= new, ("regressing index", old, new))
            first = max(old, min(new, floors[g]))
            rows.append((t, g, term, first, new, value, member))
        events[stage] = rows


def through_digest(directory, events):
    """Keep through five idle seconds after each member's last applied
    digest index. A graceful shutdown may elect another leader afterwards.
    Require every replica's full measured prefix, including the idle tail.
    """
    limits = digest_positions(directory / "digest.txt")
    for member, ev in enumerate(events, 1):
        ledger(ev)  # also verify barrier coverage for shutdown activity
        marks = [t for t, g, _, idx, *_ in ev["I"] if idx == limits[g]]
        require(len(marks) == 2, "missing digest index")
        until = max(marks) + 5_000_000
        require(all(t <= until for t, *_ in ev["F"]), "late create")
        for k in ev:
            ev[k] = [row for row in ev[k] if in_capture(k, row, until, limits)]
        check_prefix(directory, ev, limits, member)
        if (directory / "origin.txt").exists():
            bound_progress(ev, digest_positions(directory / "origin.txt"))


def analyze(directory, cases):
    extra = "EWYORGJPUZX" if cases == FOLLOWER else ""
    events = [read_member(directory / f"n{i}.bin", extra) for i in range(1, 4)]
    if cases == FOLLOWER:
        through_digest(directory, events)
    ledgers = [ledger(e) for e in events]
    # Each local ledger is checked in full above. Compare the suffix after
    # the common pre-load cut. Keep every workload entry and its sync proof.
    cut = (digest_positions(directory / "pre.txt")
           if cases == FOLLOWER and (directory / "origin.txt").exists() else {})
    def suffix(cov):
        return {key for key in cov if key[2] > cut.get(key[0], 0)}
    first = suffix(ledgers[0][0])
    for cov, _ in ledgers:
        require(suffix(cov) == first, "replica log mismatch")
        require(len({(g, idx) for g, _, idx in cov}) == len(cov), "multiple terms at index")
    proofs = leaders(events, ledgers)
    files = [r for i, ev in enumerate(events) for r in creates(i+1, ev, proofs)]
    expected = {fid: w for first, end, w in cases for fid in range(first, end)}
    require(Counter(r["file"] for r in files) == Counter(expected.keys()),
            ("missing or duplicate successful creates", len(files), len(expected)))
    queued = sends(events)
    prior_match = previous_matches(events)
    require(bool(queued) == (cases in (WINDOW, FOLLOWER)), "wrong workload for trace")
    by_entry = {}
    for row in files:
        row["workers"] = expected[row["file"]]
        key = row["group"], row["term"], row["index"]
        require(key not in by_entry, ("duplicate file entry", key))
        by_entry[key] = row
        for cov, _ in ledgers:
            require(cov[key][-1] == row["opcode"], ("opcode mismatch", key))
        # Compare durations for the first peer proof. Never use a remote
        # timestamp as an endpoint of a leader interval.
        cov = ledgers[row["first_peer"]-1][0]
        written, start, end, _, _, _ = cov[key]
        row["peer_queue"] = start-written
        row["peer_sync"] = end-start
        row["peer_other"] = row["append_peer"]-(end-written)
        row["previous_match_overlap"] = max(0, prior_match[key+(row["first_peer"],)] - row["append_us"])
        if queued:
            copies = [len(queued[key+(peer,)]) for peer in (1, 2, 3) if peer != row["leader"]]
            require(min(copies) > 0, ("missing peer window", key))
            row["extra_copies"] = sum(copies)-2
            attempts = [t for t in queued[key+(row["first_peer"],)] if t <= row["first_peer_us"]]
            require(attempts and row["append_us"] <= min(attempts), ("no send", key))
            row["attempts"] = len(attempts)
            row["append_send"] = min(attempts)-row["append_us"]
            row["queue_after_previous"] = row["append_send"]-row["previous_match_overlap"]
            row["send_match"] = row["append_peer"]-row["append_send"]
            row["send_remaining"] = row["peer_other"]-row["append_send"]
    write_table(directory/"creates.tsv", sorted(files, key=lambda r: r["file"]))
    result = {}
    all_syncs, all_kv = [], []
    for first, end, w in cases:
        part = [r for r in files if r["workers"] == w]
        keys = list(part[0])
        counts = {"attempts", "extra_copies", "workers"}
        timing = {k: stats(r[k] for r in part if r[k] is not None)
                  for k in keys[keys.index("pre"):] if k not in counts}
        if queued:
            timing["outbox"] = dict(extra_copies=sum(r["extra_copies"] for r in part),
                                    attempts_to_first_peer=dict(Counter(r["attempts"] for r in part)),
                                    behind_prior=sum(r["previous_match_overlap"] > 0 and
                                                     0 <= r["queue_after_previous"] <= 250
                                                     for r in part))
        origins = {r["origin"] for r in part}
        if len(origins) == 1:
            timing["active"] = occupancy(part)
        else:
            timing["by_origin"] = {o: occupancy([r for r in part if r["origin"] == o])
                                   for o in origins}
        timing["local_first"] = sum(r["local_vote_us"] < r["first_peer_us"] for r in part)
        timing["by_leader"] = {node: stats(r["append_quorum"] for r in part if r["leader"] == node)
                               for node in (1, 2, 3)}
        timing["peer_first"] = sum(r["first_peer_us"] < r["local_vote_us"] for r in part)
        timing["two_peers_first"] = sum(r["own_after_quorum"] > 0 for r in part)
        timing["two_peers"] = sum(not (r["voters"] & (1 << (r["leader"]-1))) for r in part)
        timing["commit_before_submit"] = sum(r["commit_us"] <= r["proposal_return_us"]
                                             for r in part if r["leader"] == r["origin"])
        timing["parents"] = len(set(r["parent"] for r in part))
        paired = (cases == WINDOW and w == 16) or w == "pair"
        workers = w if cases != FOLLOWER else 16 if paired else 32
        result[w] = dict(clients=2 if paired else 1,
                         workers_per_client=workers, timing_us=timing, members={})
    for node, (ev, (cov, batches)) in enumerate(zip(events, ledgers), 1):
        windows = {}
        for _, _, w in cases:
            entries = [cov[key] for key, r in by_entry.items() if r["workers"] == w]
            windows[w] = min(x[0] for x in entries), max(x[2] for x in entries)
        for slot, prior, after, old_end, end, begin, returned, pub, keys in batches:
            tagged = [by_entry[key] for key in keys if key in by_entry]
            jobs = set(r["workers"] for r in tagged)
            require(len(jobs) <= 1, ("mixed cases", node, slot))
            w = next(iter(jobs), 0)
            all_syncs.append(dict(node=node, slot=slot, workers=w, before=prior, after=after,
                                  old_byte=old_end, covered_byte=end, start_us=begin,
                                  return_us=returned, published_us=pub, entries=after-prior,
                                  creates=len(tagged), local_leader=sum(r["leader"] == node for r in tagged),
                                  entry_keys=",".join("%d:%d:%d" % k for k in keys)))
        for ret, prior, after, two, split, begin, _ in ev["K"]:
            require(after > prior and (not two or prior < split <= after), ("invalid KV barrier", node))
            w = next((w for w, (lo, hi) in windows.items() if lo <= begin and ret <= hi), 0)
            all_kv.append(dict(node=node, workers=w, start_us=begin, end_us=ret,
                               before=prior, target=after, records=after-prior,
                               old_records=split-prior if two else 0, calls=1+two))
        for _, _, w in cases:
            rows = [s for s in all_syncs if s["node"] == node and s["workers"] == w]
            kv = [s for s in all_kv if s["node"] == node and s["workers"] == w]
            main = [r["entries"] for r in rows]
            require(sum(r["creates"] for r in rows) == result[w]["timing_us"]["append_quorum"]["n"],
                    ("unmatched creates", node, w))
            result[w]["members"][node] = dict(
                entries=stats(main), histogram=dict(sorted(Counter(main).items())),
                regular=sum(r["creates"] for r in rows), total=sum(main),
                sync_us=stats(s["return_us"]-s["start_us"] for s in rows),
                kv_records=stats(s["records"] for s in kv),
                kv_dual=sum(s["calls"]==2 for s in kv))
    for w, row in result.items():
        cluster = [s["entries"] for s in all_syncs if s["workers"] == w]
        row["pooled"] = dict(stats(cluster), total=sum(cluster), single=cluster.count(1))
    write_table(directory/"syncs.tsv", all_syncs)
    write_table(directory/"kv.tsv", all_kv)
    (directory/"results.json").write_text(json.dumps(result, indent=2)+"\n")
    for w, row in result.items():
        t = row["timing_us"]
        print(row["clients"], "x", row["workers_per_client"], "append to quorum us", t["append_quorum"], "entries/sync",
              [v["entries"]["mean"] for v in row["members"].values()])
    return events, ledgers, files


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--window", action="store_true", help="one x 32, then two x 16")
    args = p.parse_args()
    analyze(args.directory, WINDOW if args.window else CASES)

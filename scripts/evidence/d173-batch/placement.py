"""Reduce D173 captures with member 1 on one server and 2 and 3 on a second."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path


def table(directory, name):
    with (directory / (name + ".tsv")).open() as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            yield {k: int(v) if v.lstrip("-").isdigit() else v for k, v in row.items()}


def host(member):
    return 1 if member == 1 else 2


def add(groups, key, **values):
    group = groups[key]
    group["n"] += 1
    group.update(values)


def reduce_run(directory, host_of=host):
    # Every vote duration below is measured entirely on the leader clock.
    by_file = defaultdict(list)
    for p in table(directory, "followers"):
        by_file[p["file"]].append(p)
    groups = defaultdict(Counter)
    for c in table(directory, "creates"):
        peers = by_file.pop(c["file"])
        leader, origin = c["leader"], c["origin"]
        arm, group = c["workers"], c["group"]
        if len(peers) != 2 or {leader, *(p["peer"] for p in peers)} != {1, 2, 3}:
            raise ValueError("missing peer")
        votes = [(c["append_local"], leader)]
        for p in peers:
            if any(c[k] != p[k] for k in ("group", "index", "leader", "append_quorum")):
                raise ValueError("misjoined peer")
            votes.append((p["append_peer"], p["peer"]))
            add(groups, f"{arm} g{group} leader{leader} peer{p['peer']}",
                **{k: p[k] for k in ("chosen", "append_peer", "to_outbox", "prior_window",
                   "transport", "follower_wait", "sync_queue", "sync", "leader_wait",
                   "other_group", "leader_other")})
        votes.sort()
        if votes[1][0] != c["append_quorum"]:
            raise ValueError("vote order disagrees with measured quorum")
        tied = votes[1][0] == votes[2][0]
        cross = int(not tied and host_of(votes[0][1]) != host_of(votes[1][1]))
        remote = int(not tied and any(host_of(v[1]) != host_of(leader) for v in votes[:2]))
        propose = c["proposal_return_us"] - c["proposal_us"]
        verdict = c["verdict_us"] - c["proposal_return_us"]
        if c["pre"] + propose + verdict != c["through_verdict"]:
            raise ValueError("origin intervals do not reconcile")
        for key in (arm, f"{arm} g{group} leader{leader}",
                    f"{arm} g{group} leader{leader} via{origin}"):
            add(groups, key, cross=cross, remote=remote, tie=int(tied), forwarded=int(origin != leader),
                propose=propose, verdict=verdict, **{k: c[k] for k in (
                    "pre", "through_verdict", "append_local", "append_quorum",
                    "decision", "commit_apply", "append_peer")})
    if by_file or sum(groups[a]["n"] for a in ("solo", "pair", "oneA", "oneB")) != 22000:
        raise ValueError("unexpected workload")
    # Look only at adjacent data batches in dispatch order. The time at
    # receipt precedes admission. This is an opportunity count, not proof
    # the next request was ready or legal to combine in the current batch.
    frames = defaultdict(list)
    for f in table(directory, "frames"):
        frames[f["peer"]].append(f)
    syncs = {}
    for s in table(directory, "syncs"):
        for triple in s["entry_keys"].split(","):
            if triple:
                g, term, i = map(int, triple.split(":"))
                syncs[s["node"], g, i] = (s["start_us"], s["return_us"])
    for peer, rows in frames.items():
        rows.sort(key=lambda f: (f["J"], f["G"]))
        for f, following in zip(rows, rows[1:]):
            if f["arm"] not in ("solo", "pair") or f["arm"] != following["arm"]:
                continue
            if f["repeated"] or following["repeated"]:
                continue
            start, end = syncs[peer, f["group"], f["hi"]]
            if start > following["J"]:
                continue
            changed = f["group"] != following["group"]
            add(groups, f"{f['arm']} peer{peer} adjacent",
                different=int(changed), decoding=int(changed and following["G"] <= start),
                before_sync=int(changed and following["R"] <= start),
                during_sync=int(changed and start < following["R"] <= end))
    raw = {"n", "forwarded", "tie", "remote", "cross", "chosen", "different", "decoding", "before_sync", "during_sync"}
    return {name: {k: v if k in raw else round(v/total["n"], 2) for k, v in total.items()}
            for name, total in sorted(groups.items())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(reduce_run(parser.parse_args().directory), indent=2))

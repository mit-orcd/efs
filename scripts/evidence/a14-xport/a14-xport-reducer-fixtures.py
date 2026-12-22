#!/usr/bin/env python3
# Run: python3.9 scripts/evidence/a14-xport/a14-xport-reducer-fixtures.py NEW_FIXTURE_DIRECTORY. Page: docs/status/2026-12/a14-xport-physical-echo-floor.md.
"""Write and check synthetic inputs only. No test artifacts are removed."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys

REDUCER = Path(__file__).with_name("a14-xport-reducer.py")


def sample(condition, sequence):
    ctx = dict(commit="synthetic", build="synthetic-build", hosts=["fixture"],
               devices={"fixture":"synthetic"}, transport="rdma", leaders={"0":"1","2":"2"},
               mount_member="1", members=["1","2","3"], workload="fixture", depth=8,
               tool="fixture-echo")
    frames = {
        "ae_empty":[dict(payload_bytes=80, count=8, entries_per_frame=0)],
        "ae_entries":[dict(payload_bytes=160, count=4, entries_per_frame=2),
                      dict(payload_bytes=1025, count=1, entries_per_frame=4),
                      dict(payload_bytes=1048577,count=1,entries_per_frame=1)],
        "ae_rep":[dict(payload_bytes=80, count=10, entries_per_frame=0)],
        "transport_receipt":[dict(payload_bytes=0, count=14, entries_per_frame=0)],
    }
    echo = [dict(payload_bytes=size, transport="rdma", status="measured",
                 evidence="timed_echo_request_reply", rtt_us=[5,7,9]) for size in (0,80,160)]
    echo.extend(dict(payload_bytes=size,transport="rdma",status="excluded",rtt_us=[])
                for size in (1025,1048577))
    loaded = condition == "loaded"
    return dict(pair_id="fixture-pair", condition=condition, sequence=sequence,
                provenance="synthetic", context=ctx, observed_before=copy.deepcopy(ctx),
                observed_after=copy.deepcopy(ctx), counter_coverage="complete_window",
                seconds=2, rdma_cap_bytes=1024, frames=frames, echo=echo,
                data_load={"fixture":"synthetic background"} if loaded else None,
                batches=[dict(acknowledged_frames=8, elapsed_us=80),
                         dict(acknowledged_frames=2, elapsed_us=40)],
                individual_frame_timing=[dict(kind="ae_rep",evidence="timed_frame_request_reply",rtt_us=17)],
                committed_entries=2 if loaded else 0,
                commit_samples=[dict(id="fixture-id",wall_us=100)] if loaded else [],
                counters=dict(send_posts=24, receive_reposts=12, completion_polls=6,
                              completions=12, posting_us=20, polling_us=40))


def check(root, name, records, expected_error=None, real=False):
    path = root / f"{name}.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(records, stream, indent=2)
    args = [sys.executable, str(REDUCER), str(path)]
    if not real:
        args.append("--synthetic")
    proc = subprocess.run(args, capture_output=True, text=True, check=False)
    if expected_error:
        assert proc.returncode == 2 and expected_error in proc.stderr, proc.stderr
        print(f"PASS {name}")
        return None
    assert proc.returncode == 0, proc.stderr
    print(f"PASS {name}")
    return json.loads(proc.stdout)["paired_cells"][0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_fixture_directory", type=Path)
    root = parser.parse_args().new_fixture_directory
    root.mkdir()
    arms = [sample("idle",1),sample("loaded",2)]
    result = check(root,"valid-pair",arms)["loaded"]
    assert result["elapsed_batch_us"]["p50"] == 60
    assert result["acknowledged_frames_per_batch"]["p50"] == 5
    assert result["amortized_batch_us_per_ack"] == 12
    assert result["individually_timed_rtt_us"]["ae_rep"]["p50"] == 17
    assert result["frames"]["transport_receipt"]["frames"] == 14
    assert result["frames"]["ae_entries"]["entries"] == 13
    assert result["echo"]["1025"]["reason"] == "negotiated RDMA cap"
    assert result["echo"]["1048577"]["reason"] == "CLI ceiling"
    assert result["commit_transport_share"]["status"] == "share unknown"
    assert result["posting_and_polling_us_per_commit"] == 30
    matched = copy.deepcopy(arms)
    key = dict(group=0,term=2,index=42)
    matched[1]["commit_samples"][0].update(matched_durable_boundaries=True,
        proposal_boundary=key,durable_quorum_boundary=dict(key),
        critical_transport_intervals_us=[[1,5],[4,8]])
    assert check(root,"matched-commit",matched)["loaded"]["commit_transport_share"]["percentage"]["p50"] == 7
    unmatched = copy.deepcopy(matched)
    unmatched[1]["commit_samples"][0]["durable_quorum_boundary"]["index"] = 43
    assert check(root,"unmatched-commit",unmatched)["loaded"]["commit_transport_share"]["status"] == "share unknown"
    check(root,"missing-arm",arms[:1],"missing idle or loaded")
    check(root,"synthetic-in-real",arms,"provenance mismatch",real=True)
    failures = [
        ("mixed-leader", lambda r:r[1]["observed_after"]["leaders"].update({"2":"3"}),"mixed leader"),
        ("mixed-transport", lambda r:r[1]["context"].update(transport="tcp"),"mixed leader, transport"),
        ("missing-echo", lambda r:r[1]["echo"].pop(),"missing echo sizes"),
        ("cap-exclusion", lambda r:r[1]["echo"][3].update(status="measured",rtt_us=[1]),"explicitly excluded"),
        ("missing-receipt", lambda r:r[1]["frames"].pop("transport_receipt"),"required separately"),
        ("missing-batch", lambda r:r[1].update(batches=[]),"missing timed sender batches"),
        ("false-rtt", lambda r:r[1]["echo"][0].update(evidence="amortized_batch"),"not actual RTT"),
        ("wrong-echo-transport", lambda r:r[1]["echo"][0].update(transport="tcp"),"echo transport mismatch"),
        ("missing-commit", lambda r:r[1].update(commit_samples=[]),"missing commit wall samples"),
    ]
    for name, mutate, error in failures:
        altered = copy.deepcopy(arms)
        mutate(altered)
        check(root,name,altered,error)


if __name__ == "__main__":
    main()

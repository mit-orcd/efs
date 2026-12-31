# P3-J admission audit — 2026-11-22

Scope: [alpha 1.0 section P](../archive/alpha-1.0-checklist-history.md#p-stage-3-performance), P3-J.
Verdict: audit complete; optimization and Stage 3 acceptance NOTRUN. Keep/revert:
retain unchanged product pending measured same-session opportunity. No product
commit, merge, push, remote operation, soak operation or runtime configuration change.

Exact inspected base: 620c46c37f0cb21aaaa39c6f842ff569ec81ca70 (local devel).
Environment: Darwin arm64; no daemon or FUSE
fixture, no product binary built. Graph query `ADMIT ADMIT_BATCH ticket admission`
then `graphify explain server/raft_host` preceded source inspection, against the
canonical existing graph. Graph links are navigation, not runtime coverage.

## Findings

Task U (docs/status/2026-10/k32-write-cost-profile-20261028.md) used traced
1 GiB workloads, one or eight writers, requested 1/4/16 MiB writes. Its
48–73% singleton share is historical, not a current untraced baseline.
It explicitly records IOR NOTRUN, scheduling distortion, changing leaders,
and same-mount readback limitations. Do not infer simultaneous arrivals from
its WAL entry adjacency or aggregate singleton percentage.

Current src/meta/put_ticket.c::efs_put_ticket_batch_decode requires 2–32
members, equal UUID and session epoch, and distinct sequences. Thus arbitrary
cross-session leader batching cannot use this encoding. Partition by group,
UUID and epoch; never put retry duplicates in the same batch.

src/server/raft_host.c::apply_put_ticket_batch_cmd checks every ticket's group
before applying. It applies individual admissions and propagates IO/NOMEM.
host_put_ticket_batch_submit establishes the session in each distinct shard,
waits for apply, then builds the per-ticket mask from state; uncertain outcomes
need ReadIndex. An aggregate successful proposal is not permission to accept
all fragments. K13 and independent caller deadlines remain mandatory.

Existing tests/test_put_ticket_batch.py has mixed settlement masks, lost-reply
ReadIndex, failed proof, malformed/mixed-session/group refusals, and maximum
batch controls. tests/test_put_ticket_rpc.py covers retry/redirect/masks.
These tests were inspected, NOTRUN here (libefs.a absent). They do not prove a
future queue's concurrency, leadership or waiter-lifetime safety.

## Local reproduction

Run `python3 scripts/evidence/p3j/p3j_windows.py --self-test` from the repository root.
PASS: seven synthetic cases (empty, 65 tickets, duplicate identity, different
session, different group, compatible pair, separate windows). No payloads,
processes or persistent test fixtures; no cleanup required. No throughput or
latency measured. The tool models only singleton entry reduction, not all
Raft entries/MiB; existing batch/settlement/background entries must be counted
separately. It does not model deadlines or queue implementation and is not
an implementation recommendation.

For collected aggregate metadata, pipe JSON to the script; its docstring
defines the schema. Use observed proposal windows and opaque session labels;
never raw tickets/payloads. Preserve original per-run summaries separately.
Input producer: none in the repository; nothing in `src`, `scripts` or `tests`
emits proposal windows yet, so the only reproducible check is `--self-test`.

## Coordinator dependencies and next work

Baseline coordinator must freeze revision/build/profile and supply three
comparable untraced runs: singleton count and total ticket count, total Raft
entries/MiB, same-group/session/epoch concurrent queue occupancy, observed
proposal windows, admission wait p50/p95/p99, and IOR easy throughput.
Record all-user activity and observation overhead.

If opportunity survives, coordinate exact raft_host base and separate commits
with E/F and G/H owners before implementing bounded no-format-change coalescing.
Do not add an arbitrary timer that consumes caller deadlines. Review admission
establishment ordering, leader term changes, timed-out waiter ownership,
shutdown, queue capacity and per-ticket verdict recovery. Run mixed verdicts,
lost replies, leader changes, concurrency/TSan and affected Stage 2 gates,
then three baseline/candidate IOR runs and explicit keep/revert. All remain
NOTRUN; P3-J and K32 are not closed. No reproducible new correctness issue
was established by this source audit.

## Disposition

Evidence only: audit commit 88dd614333fe56c720850af95015a14eae51043c. No product
change. P3-J stays open at the baseline dependency.

## Review note (November 23, 2026)

Taken into the repository by the Stage 3 experiment review
([verdict table](stage3-experiment-review-20261123.md)) from private commits
`88dd61433` and `bf995411d`; the page moved here from the repository root and
the tool from `scripts/analysis/`. Re-read on the wave 117 tree, the findings
hold: the batch encoding in `src/meta/put_ticket.c` is unchanged since the base,
the per-ticket group check and the per-shard session establishment are in
place in `src/server/raft_host.c`, and the wave's SETTLE refactor does not touch
ADMIT_BATCH. The 48 to 73 percent singleton share is quoted from the checklist;
the reviewer did not find it in those words on the Task U page.

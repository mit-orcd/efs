# P3-J audit handoff — 2026-11-22

Verdict: audit complete; optimization and Stage 3 acceptance NOTRUN. Keep/revert:
retain unchanged product pending measured same-session opportunity. No product
commit, merge, push, remote operation, soak operation or runtime configuration change.

Exact inspected base: 620c46c37f0cb21aaaa39c6f842ff569ec81ca70 (local devel).
Private clone: this directory. Environment: Darwin arm64; no daemon or FUSE
fixture, no product binary built. Graph query `ADMIT ADMIT_BATCH ticket admission`
then `graphify explain server/raft_host` preceded source inspection, against the
canonical existing graph. Graph links are navigation, not runtime coverage.
Ledger selected fields: phase investigate_and_fix, active_run
/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01,
updated_at 2026-11-22T19:39:38.489880+00:00. No ledger changes.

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

Run `python3 scripts/analysis/p3j_windows.py --self-test` from this clone.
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

## Coordinator dependencies and next work

Baseline coordinator must freeze revision/build/profile and supply three
comparable untraced runs: singleton count and total ticket count, total Raft
entries/MiB, same-group/session/epoch concurrent queue occupancy, observed
proposal windows, admission wait p50/p95/p99, and IOR easy throughput.
Record all-user activity and observation overhead. No remote work is started
while fcstor013 catalogue/cgroup/timeout qualification occupies its resources.

If opportunity survives, coordinate exact raft_host base and separate commits
with E/F and G/H owners before implementing bounded no-format-change coalescing.
Do not add an arbitrary timer that consumes caller deadlines. Review admission
establishment ordering, leader term changes, timed-out waiter ownership,
shutdown, queue capacity and per-ticket verdict recovery. Run mixed verdicts,
lost replies, leader changes, concurrency/TSan and affected Stage 2 gates,
then three baseline/candidate IOR runs and explicit keep/revert. All remain
NOTRUN; P3-J and K32 are not closed. No reproducible new correctness issue
was established by this source audit.

## Disposition update — 2026-11-22

Evidence-only commit: 88dd614333fe56c720850af95015a14eae51043c.
Working tree verified clean before this update; completed synthetic checks were
not rerun. Audit/tooling is available for review, not a qualified product
optimization ready to merge. P3-J remains unfinished at the baseline dependency.
This audit chat can be archived with this clone and handoff preserved, provided
the coordinator retains ownership of that pending measurement and qualification.
No owned runtime resources require cleanup; retain the private commits and tool.

User/coordinator update: ssh orcd-login works again. No connectivity probe or
remote workload was launched here. Host reservation/ownership checks still apply.
The earlier ledger observation above is historical: the Mac soak is now reported
INTERRUPTED, with efs1/2/3 VMs and monitor stopped at 21:49 UTC (16:49 Bogota).
No restart or deployment is authorized by the connectivity update.

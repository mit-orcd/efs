# Stage 3 G/H/J measurement preparation — November 25, 2026

Verdict: local accounting fixture PASS; Stage 3 acceptance and all live gates
NOTRUN. No normal product source or behavior changed. Soak remains stopped.
Purpose: address the tooling gaps in the [November 23 review](stage3-experiment-review-20261123.md)
without promoting local fixtures to frozen-P1 or private-A/B evidence.

Base: `ec999268e8004ab0230fc7b57c58aa6909fd6507`. The source commit containing
`scripts/evidence/stage3/measurement.py` and its per-file SHA-256 manifest identify
the tested implementation; final exact run identity is in the retained
`result.json` described below. Existing P1 branch inspected at
`74fe977b7` (`claude/p1-ior-scaling-b4adec`): its IOR runner is not duplicated,
changed, or run. It supplies no G/H/J producer. The canonical graph query then
`graphify explain stage3_round_phases.py` and `graphify explain server/raft_host`
preceded implementation inspection; graph edges remain navigation only.

## Implemented and measured locally

[Producer and reproduction](../../../scripts/evidence/stage3/README.md),
[negative controls](../../../tests/test_stage3_measurement.py),
[C fixture](../../../scripts/evidence/stage3/probe.c) and
[fixture telemetry sink](../../../scripts/evidence/stage3/telemetry_stub.c).
Three synchronous in-memory Raft peers, one process/thread, five proposal calls,
two explicit fixture arrivals; no network, daemon, real filesystem workload,
transport or buffered/direct I/O. No resource grant or remote work.

- H: real Raft core gives 5 calls, 4 accepted proposals, 3 unique committed
  entries (2 tag 39 ADMIT, 1 tag 91 SETTLE_BATCH). Nine replica callbacks count
  as three entries. One follower refusal and one accepted/no-quorum proposal
  distinguish calls, accepted proposals and commits. Commands are opaque fixture
  tags, not valid ticket encodings; there is no host apply or per-file proof.
- G: real production phase formatter emits two virtual snapshots. Interval
  persist/commit_apply/wake means are 20/50/11 virtual microseconds. They are
  separate, not additive; handoff latency and interval percentiles remain null.
- J: a new fixture producer emits the existing analyzer's input. Two explicit
  arrivals in one harness queue window model two singleton entries as one;
  1 MiB is a synthetic denominator. This is not a production queue measurement.
- Loss controls: every record removal, duplicate/reordering, missing terminal
  marker, nonzero dropped count, overflow, conflicting commit/proposal identity,
  window mismatch and phase reset are refused. Session, epoch, group, duplicate
  identity, separate-window and 32-ticket boundaries remain distinguished.

PASS applies to local fixture accounting only. H's full-file entry-tag histogram
and writer-blocked rounds remain null. J's production leader-window producer is
still missing; the earlier statement “no producer” now means no **live** producer.
No inference from WAL adjacency or client RPC counts fills either gap.

## Remaining measurement map

| Item | Existing tool / useful input | Still needed before a candidate |
| --- | --- | --- |
| G | write-phase snapshots and new formatter fixture | Frozen-source per-daemon complete/loss-accounted live phases, scheduler wake traces and observation overhead; never subtract aggregate phases for handoff |
| H | ticket-owner call fixture and new real-core entry fixture | Full-client per-file correlation through create/admit/PUT/publish/settle/close; committed group/index/term/tag deduplication and actual writer waits, including asynchronous settlement and background entries |
| J | explicit fixture windows feed `p3j_windows.py` | Bounded instrumentation-only private host producer at actual admission arrival/proposal boundaries, same group/session/epoch occupancy, retry/deadline/leader-change handling, dropped counts, admitted bytes and all entry kinds |
| A/B | `scripts/evidence/p3-ab/startup_phases.py` virtual startup fixture | Actual fragment request launch/completion overlap, per-object identity, limiter and end-to-end unchanged-workload distributions |
| D | `scripts/evidence/p3d/run.py` component COMMIT census | Covered work and worker lifetime/reuse under live fsync, per-operation latency and the barrier-history durability gates |
| I | lease source audit | HOLD/return applied entries as share of all group-0 commits on read-mostly workload; reopen rate and unlink-open/session-expiry/clean-unmount gates |
| K | `scripts/evidence/p3k/preflight.py` | Private fixed 50/200/1000 ms builds, actual barrier timestamps/durations and acknowledged-fragment coverage, dirty-writeback/compaction interference and per-op p99; preflight exit 2 is not a measurement |

Frozen P1 (same candidate, same workloads, three runs per topology including
3/6/9 members), measured private A/B and affected Stage 2 gates are prerequisites
for P4 keep/revert. This work does not authorize or perform those runs. Linux,
real TCP/RDMA, sanitizer lanes on gate hosts, leader-change/slow-follower,
K1 stop gates, K13/K14 and performance qualification remain NOTRUN.

## Evidence and reproduction record

Local environment: macOS arm64, Apple clang; exact OS/compiler, commands, source
and binary hashes are recorded in each `result.json`. Reproduce using the linked
README; no private capture is required. The native fixture takes under one
second here; the catalogue has a 30 s ceiling, Linux budget calibration NOTRUN.
Initial compile FAIL retained: Linux `log_ts.c` needs `fopencookie`; the final
fixture uses a separate telemetry sink and leaves product logging unchanged.

Raw evidence is retained outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-measurement-20261125/work/`:
`first/failure.txt` (initial compile failure), `second/` (early successful probe),
and `final/` (final source-bound capture). No evidence was pruned.

Validation on the implementation tree: nine fixture/negative-control tests PASS
under Python 3.15 and Python 3.9.6, and nine PASS with ASan+UBSan. Existing
G reducer (four cases), H ticket-owner fixture, test wiring, catalogue selection,
temporary-directory hygiene and document links PASS. No TSan or Linux execution.
Initial canonical graph tests FAIL (new route lacked a paraphrase and exceeded
the four-route harness limit); the final route uses the dedicated catalogue
tag `harness/stage3` and has a paraphrase. Canonical graph extraction retains
coverage gaps: protocol header parser warning, 90 symbol-free files and 3,153
unresolved calls; none is runtime proof.

The first tracked-file document-link check FAIL identified two unnamed C fixture
files; direct links above resolve both orphans. Earlier untracked-file link
checks did not include them.

Final clean-tree fixture capture: tested source `14aa7be3d1952a2ec7e1f5b9d78f3ca1ab1b65f8`
(`source_dirty=false`), Apple clang version 21.0.0 (clang-2100.3.34.2),
`macOS-27.2.1-arm64-arm-64bit-Mach-O`. Binary SHA-256
`88f7fbf8babb8730a44f2ddcfafb59e8cf0e193c67fb35d6e70126b2c13af737`; exact event stream SHA-256
`03572d3027e9d02f52f11d991521757a3bc7bf14e682f2267960f0429ab9e3bb`.
`work/final/result.json` contains the complete per-file source manifest and
compiler command; its SHA-256 is
`8ffabc50231f24caafd16533f4fc85e3a04c85f1a352cadd147261045328432e`.
Final native/Python 3.9/ASan+UBSan nine-test runs PASS in 0.892/0.942/2.194 s
respectively (timings are fixture test duration, not performance results).

Final canonical rebuild PASS (24,027 nodes, 99,125 edges, eight known-bug
navigation checks); post-rebuild graph tests 13 PASS and community-label tests
four PASS. Exact logs are retained in `work/graph-build-retention.log` and
`work/graph-tests-retention.log`. These checks do not close any runtime gate.

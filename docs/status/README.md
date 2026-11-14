# Project status — work queue and evidence

Layout: dated pages (`*-YYYYMMDD[-suffix].md`) live in `YYYY-MM/` directories
(`scripts/status_layout.py` files a new top-level one); undated pages and the
living documents stay here, including the dated
[stage1-acceptance-matrix-20261030.md](stage1-acceptance-matrix-20261030.md).

## Start here

| Need | Read |
| --- | --- |
| Ordered work and unresolved source findings | [Work queue](work-queue.md), preserving existing order and recorded verdicts |
| Execution handoff and scope caveats | [Handoff](in-flight.md) |
| Accepted architecture and pending decisions | [Decision register](decisions.md), [specification/public-path review](spec-implementation.md) |
| Find a feature, platform or dated test report | [Complete topic catalog](catalog.md) |
| Earlier assignments, chronology and superseded captures | [Status archive](archive/README.md), [project archive](../archive/README.md) |
| Dated wave and task entries, newest first | [November ledger](2026-11/ledger.md), [October ledger](2026-10/ledger.md) |

## Current

`devel-metrics`: bounded thread-local phase metrics and batched I/O statistics;
[implementation and validation](2026-11/metrics-20261113.md),
[operator guide](../how-it-works/metrics.md),
[end-to-end overhead comparison](2026-11/metrics-e2e-20261113.md): 32 controlled
  [Longer sustained-write follow-up](2026-11/metrics-write-20261113.md): 2 GiB campaign PASS but elapsed-cost uncertainty remains; 8 GiB follow-up interrupted by host disk exhaustion; retired VM/raw storage removed with explicit approval, compact receipts retained. A future comparison needs a fresh bounded fixture.
  [Bounded fresh comparison](2026-11/metrics-bounded-20261113.md): 32/32 PASS; no repeatable >5% metrics overhead observed; compact results retained, raw fixtures and temporary VM removed.
runs PASS; no repeatable aggregate regression established, strict per-phase
overhead bound remains unproven.
No distributed-trace or whole-release throughput acceptance claim.

One row per active effort; the linked page states the exact source, verdict, remaining failures, active run and next action.

| Effort | Verdict | State page |
| --- | --- | --- |
| Alpha 1.0 Stage 1 acceptance | OPEN. Prior candidate `9bb50fe79` is superseded; its scoped passes and failures remain evidence for that build. Batch R on `60c9fcdad` failed the halted-member gate (K106); its K110 failure was a missing settle flag in the run, and the settled rerun is owed. No new candidate is qualified. | [Acceptance matrix](stage1-acceptance-matrix-20261030.md), [batch R](2026-11/batch-r-rdma-reruns-20261111.md), [K110 diagnosis](2026-11/k110-rdma-kill-20261112.md) |
| Alpha 1.0 known defects | OPEN. Current counts, blocking flags and owed gates live in the generated register; do not duplicate them here. | [K register](alpha-1.0-2plus1-checklist.md#k-stage-1-known-defects-in-the-alpha-scope), [row format](k/README.md) |
| W123 crash recovery | Not accepted. The last recorded runtime and performance evidence is dated; it is not a live process inventory. Standalone ports do not qualify or merge the whole feature. | [W123 state and dated checkpoint](w123-current.md) |
| W172 apply-abort counter ownership | Abort fix and clean-source Linux `test-all` PASS on `babf0ec0f` (48m51s); distinct-host/RDMA NOTRUN. | [Trial and failure evidence](2026-11/apply-abort-ownership-20261112.md) |
| W171 less context per change | In progress. Latest full-source `b3dadd800` failed a stale settings-header gate, fixed in `31d9f8201`; the long branch was then stopped for the new host limit, so full requalification remains owed. Real read-proof daemon shutdown schedules pass on Linux with ASan/UBSan and TSan ([evidence](2026-11/read-proof-live-shutdown-20261113.md)); clean-source Linux `test-all` PASS on `000aa73c6` with explicit RDMA/script skips; PUT settlement race tests now link the real owner ([transfer evidence](2026-11/put-report-transfer-20261113.md)). PUT-window, group-view and read-proof owners are extracted; all three focused tasks and clean-source Linux `test-all` pass within recorded host limits. PUT completion is simplified; reader trials remain mixed. | [Structure plan](2026-11/structure-plan-20261102.md), [reader trials](2026-11/reader-trials-20261111.md), [read-proof owner](2026-11/read-proof-ownership-20261111.md), [three-task validation](2026-11/structure-validation-20261112.md) |

## Maintaining this index

Keep this page short. Wave and task entries go to the current month's ledger ([2026-11](2026-11/ledger.md)), one file per entry under `2026-11/ledger/` as its [README](2026-11/ledger/README.md) says (`ledger.md` is the generated index; K rows are one file each under [k/](k/README.md)). Never add them here. The Current table changes only when an effort starts, changes verdict or closes; the linked page carries the detail.

Put exact source/build, feature flags, environment, commands,
PASS/FAIL/NOTRUN, limitations and remaining gates in the evidence page, following
[the project evidence rule](../../AGENTS.md#evidence-and-reproducibility).
Raw captures stay outside Git; existing evidence is not deleted before an
adequate summary and reproduction instructions exist.

Add each new finding under an unused W identity in the [queue](work-queue.md),
with class, state, evidence, next action and acceptance gate. Check the queue,
[work-item details](../backlog/work-items.md) and decision register for collisions.
Keep supporting pages discoverable in the [catalog](catalog.md). Accepted design
is not completed implementation; close only against the named acceptance gates.

Archive only superseded records, preserve their findings and source-specific
verdicts, and update incoming links. Archiving does not close an item, cancel a
gate or authorize deployment. Keep unresolved work linked from its queue/ledger.

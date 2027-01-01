# P3-K barrier window preparation — 2026-11-22

Purpose: [alpha 1.0 checklist P3-K](../archive/alpha-1.0-checklist-history.md#p-stage-3-performance) and buffered KV maintenance interference.
Source reviewed: devel 620c46c37f0cb21aaaa39c6f842ff569ec81ca70.
Verdict: environment-only preflight PASS (correctly refuses removed setting); performance,
barrier correlation, correctness execution and end-to-end benefit NOTRUN.
Constant-only source variants are described below; binaries/builds NOTRUN.
Keep/revert: retain current product unchanged pending measured acceptance.

## Finding and reproduction

Run `python3 scripts/evidence/p3k/preflight.py` from the repository root (a git checkout). Expected exit 2,
setting_rejected=true, fixed_200ms=true, matrix=NOTRUN. Executed locally with that
result. This is a bounded static check, not a timing measurement or runtime test.
No payloads, daemon startup, network calls, mounts or shared-host work involved.

The checklist's P3-K item and the November 9 theory page already call for
private builds. `EFS_PUT_SYNC_MS` is removed: src/common/common.c lists it as
removed by A8 and startup refuses it when it is set, and src/server/store.c
fixes the window at 200 ms and 256 MiB. So a 50/200/1000 ms comparison cannot
be an environment-only matrix on this revision; it needs constant-only private
builds. Do not restore the switch, and do not label three identical
configurations a comparison. This is the experiment's premise, not a product
correctness issue.

Graph navigation: `graphify explain server/store` and `graphify explain kv/kv_seg`
preceded source inspection. The former routes to store durability, recovery and
GC tests; the latter only routes to implementation/guide, so absence of test edges
is a coverage gap, not evidence of correctness. Graph inspected from canonical
checkout; source facts were rechecked in the isolated clone.

Current barrier snapshots the epoch, advances seq, releases the mutex, performs
syncfs then the durable epoch record write. last_barrier_us includes both parts,
not pure syncfs cost. Failure taint prevents later advancement of durable_seq.
The trigger is age of first pending fragment, byte bound or explicit COMMIT, not
a periodic timer independent of work. KV segment output already uses a 1 MiB
stdio buffer and fsync at finalization; syscall buffering is not writeback pacing.
No measurement justifies adding sync_file_range now.

## Measurement method (NOTRUN)

Dependency: a frozen source and profile (P1) and a host slot on the allowed
test hosts; use constant-only 50/200/1000ms private trees, never the removed
runtime setting. Record compiler, flags, dependencies and binary hashes for each
build. The selected base is recorded below, but is not a P1 frozen candidate.
Never run this against a soak or any shared cluster.

Use identical tiny-file workload, clients, concurrency, deadlines, topology,
transport, buffered KV/direct fragment profile, fixture quota and warmup; freeze
those numeric parameters with P1 rather than inventing incomparable ones here.
Three comparable runs per configuration, interleaved order; separate profiled
attribution from unprofiled timing. Retain compact summaries only.

Collect per-node barrier count deltas, last_barrier_us and last_barrier_ms_ago
with monotonic sample timestamps, operation latency/time histograms, compaction
activity, disk queue/latency/dirty pages, Raft persist and commit_apply timing,
and scheduler wake latency. A count jump greater than one means missing barrier
samples: report coverage and do not invent phases. Clock alignment and sampling
uncertainty must be recorded. Infer completion from sample time minus age; infer
start using duration, accounting for millisecond age quantization. Do not use
wall-clock modulo window as barrier phase. Explicit COMMIT and byte-triggered
barriers can erase expected periodicity.

Compare latency overlapping measured barrier intervals against outside intervals,
separately for compaction-active/inactive periods and each node/window. Report
p50/p95/p99, throughput, sample counts, overlap enrichment and missed events.
Persist/device queue growth aligned with barrier duration supports disk contention;
commit_apply growth with stable persist plus measured wake delay supports G.
Neither residual commit_apply-minus-persist nor correlation alone proves a handoff
cause. A null correlation is inconclusive if sampling missed barriers or the
workload generated insufficient compaction. Avoid attributing record fsync time
to syncfs without a separate reserved profiling pass.

Only evaluate pacing if repeated evidence supports buffered-output interference.
Affected gates include acknowledged fragment coverage, concurrent PUT/COMMIT,
sticky barrier errors, clean/unclean restart, K36 recovery and data verification,
plus relevant concurrency/sanitizer lanes and frozen Stage 2 acceptance. Preserve
256 MiB admission/backpressure, deadlines, all epoch coverage and final fsync.
No end-to-end improvement or Stage 3 completion is claimed.

## Environment

Local macOS workspace; no cluster, topology or transport exercised, fixture
size zero, no generated payloads. No remote host was used.

## Constant-only variants

Experiment only: prepare the variants in a private clone, never in the shared
checkout, and never merge or deploy them; the 1000 ms variant raises a fixed
bound. 200 ms is the unchanged control. The 50 ms and 1000 ms variants replace
only the initial value of `put_sync_window_ms` in `src/server/store.c`
(`static uint64_t put_sync_window_ms = 200, put_sync_window_bytes = 256ull << 20;`);
no environment parsing and no new switch. The table below gives the SHA256 of
the resulting `store.c` at the reviewed base, so a hand-made variant can be
checked. The chat's generator script (private commit `5de6b6225`,
`scripts/evidence/p3k/prepare_variants.py`) was not taken into the repository:
it adds git worktrees to whatever repository holds it and its base is pinned to
the reviewed commit.

Exact inverse equality preserves barrier code, epoch capture/advance, error taint,
record sync, 256MiB byte threshold and backpressure code. This static invariant
is not a proof of runtime durability or unchanged latency: window changes alter
when age-triggered barriers fire. Explicit COMMIT and byte triggers remain intact.

Build and timing measurements remain NOTRUN until the coordinator reserves
resources. All three trees need identical build commands and dependencies;
verify effective sync_window_ms in runtime status equals the selected value before
collecting results. No baseline, correctness gate or acceptance is implied by
source preparation. Do not deploy these variants into the active soak.

Local preparation result in the chat's private clone: PASS for all three variants (the review reproduced all six hashes in a scratch clone). Generated identities:

| Window | Patch SHA256 | store.c SHA256 |
| --- | --- | --- |
| 50 ms | `64dfeeebfe300bec336aea5a20705acd4e5bb6ec8defd0a72dc622f08b567b2e` | `633d9da8e6b444a91c046ec437f3aff0a05c633283264e4163a2c377d64a447b` |
| 200 ms | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `0ae631b5a6a463cf98dc8cdb6624fd50c33b7be2ebdaf094fed2974ec462ba1d` |
| 1000 ms | `2e98d5ac0017b32c9763b46d624d76c5576bc041697c52bcc68a85d5fc86a7df` | `75f414950e43011865523d93317b7d9b2383e2d0947aabf3aad13993d81bc025` |

## Disposition

Preparation and tooling only; no product change. Builds, three comparable
timing runs per configuration, barrier, persist and handoff attribution, the
affected Stage 2 gates and the keep or revert decision remain NOTRUN. P3-K
stays open.

## Review note (November 23, 2026)

Taken into the repository by the Stage 3 experiment review
([verdict table](stage3-experiment-review-20261123.md)) from private commits
`baf5d2da6`, `5de6b6225` and `957ed8a1c`; the page moved here from
`results/stage3/`. The first version of this page said the theory and the
checklist claim the setting is usable; both already asked for private builds
(checklist P3-K and the theory page since November 9), so that paragraph was
corrected. Re-read on the wave 117 tree, the barrier description holds
(snapshot, sequence advance, unlock, `syncfs`, then the record `fdatasync` in
`src/server/store.c`; the trigger is age, bytes or COMMIT; the 1 MiB stdio
buffer and final fsync are in `src/kv/kv_seg.c`), and `store.c` is byte-identical
to the base there.

# U1: ordered writeback ownership — candidate implemented, live NOTRUN

**Candidate implemented and committed; Linux/live qualification remains NOTRUN.**
This task-specific [K122](../k/K122.md) page does not change its coordinator-owned
row, status index or ledger. No merge or push. The initial no-fix checkpoint is
retained below as historical evidence, not relabeled as current testing.

## Source identity and chosen repair

Branch `u1-report-publication-order`, original base
`00d306feaf35400913ce9c24749470b11b858164`.
Fault-gate/mounted-driver checkpoint:
`46baed5d6849e0063c7b8c182bc5598c33f15519`.
Product/test checkpoint: `17aeed8051f8ba518cd218b2abb591399d463722`.
Exact `src/client/write.c` SHA256:
`6b80fd9591613d0cea77a9894e2d7d539fd502af41548a2d2340579f63666ab1`.
Later evidence/graph commits leave this product source unchanged.
Isolated checkout:
`/Users/mike/Documents/Codex/2026-11-18/efs-u1-20261118/repo`.

The fix removes the unordered direct fragment bypass rather than inventing a
second byte-order/ownership protocol:

- Both write APIs use the bounded chunk pool. A non-flush `chunk_put_worker`
  accepts its range into the normal retained cache body, detaches a real
  snapshot, and calls the ordinary `dcache_put_now`/`dcache_flush_complete` path.
  Zero-filled and partial chunks use that same path. The cache owner records
  export state, ticket and putid with the snapshot order; the caller no longer
  records a second zero-order identity or frees its only retry body after PUT.
- A competing flusher may already own the newly accepted bytes. The worker
  leaves them with that owner; fsync still waits for its PUT window. A cache
  refusal returns an error through the existing writeback-error path. A failed
  PUT re-dirties the retained body; a refused REPORT can rebuild that body
  through the existing full-image/range replay code.
- Each detached copy retains a bounded `snapshots` reference in its cache entry.
  A newer REPORT ACK cannot release its metadata pin while an older copy can
  still finish. Normal drop/reuse respects that reference, including when the
  body has already been freed after ACK. Every normal, error and fault-gate
  completion releases the corresponding reference and window. A confirmed
  removed inode can discard the entry and its references; no new fencing policy.
- Before changing the export mapping, `dcache_put_now_budgeted` rechecks byte
  supersession under the existing export serialization and cache mutex order.
  An old copy releases its unpublished ticket without replacing mapping,
  putid, dirty marks or newer retained bytes. The final old completion releases
  the watermark pin once its newer object has already been acknowledged.

No wire, Raft, store or metadata-apply format changed. No REPORT reply-cut,
K129 policy, K131 design or K138 namespace repair. Server stage/receipt/durability
guards remain unchanged; runtime qualification of those boundaries is still
owed, not inferred from that source fact. The old mixed-order `late_image`
function probe intentionally remains a red diagnostic: the candidate fixes
normal client reachability/ownership, not arbitrary handcrafted order-zero
records or a server-only guard design.

The resource tradeoff is explicit: formerly direct writes now reserve an owned
cache body and snapshot. No allocator budget or timeout is increased, and the
entry-budget static assertion passes. Hard cache refusal is visible as a
writeback error, not an unowned PUT. Local memory-pressure tests pass; sustained
throughput, latency, large requests and allocation-pressure behavior on Linux
remain unqualified. There is no automatic-progress claim under permanent
allocation failure. Normal PUT/STALE retry retains accepted cache bytes.

## Local production regression and mutations

[Local reproduction driver](../../../scripts/evidence/u1/qualify_local.py):

```
python3 scripts/evidence/u1/qualify_local.py --out ../work/U1-local-replay --sanitizers
```

Use a fresh external directory. The script retains generated source, complete
binaries, exact commands/environments, exit records and full SHA256 manifests.
No external private capture is needed. It compiles the production worker,
snapshot, completion, pin and supersession functions with explicit cache/network/
REPORT boundary fixtures. The fixture uses condition-variable hold/release:
old A is detached, newer B (or all-zero bytes) lands and is acknowledged at the
fixture boundary, then old A completes. Every byte is checked after join.
It also exercises real FIFO/poll fault hooks and timeout cleanup, allocation
refusal, PUT failure followed by retry, and another flusher taking ownership.
This is source-splice evidence, not a daemon, mounted-file or durable receipt.

The baseline substitutes only the pinned production worker and its job layout
into the same fixture. Remaining ownership support is current test support;
this is a **baseline-worker regression**, not a full baseline binary. Its worker
bytes are verified identical at original base and the hook-only checkpoint.
Original full-source SHA256:
`ce177ad3591c1374fd20bff397bcbfc96183315ffeae617b963fabba56c1c5c9`.

| Case | Compile / binary run | Result |
| --- | --- | --- |
| Candidate owned worker | 0 / 0 | PASS, real byte order, zero/nonzero bytes, retained ownership and retry |
| Pinned baseline worker | 0 / SIGABRT | Expected failure at the byte-order/ownership assertion |
| Mutant sends snapshot order zero | 0 / SIGABRT | Killed at byte-order assertion |
| Mutant releases the pin with an old copy outstanding | 0 / SIGABRT | Killed at pin-retention assertion |
| Mutant fails to re-dirty a failed PUT | 0 / SIGABRT | Killed at failed-body/retry assertion |
| Mutant lets an old PUT replace the export mapping | 0 / SIGABRT | Killed at mapping/putid/dirty-mark preservation assertion |
| Candidate local ASan/UBSan fixture | 0 / 0 | PASS; not a product sanitizer lane or Linux leak qualification |
| Candidate local TSan fixture | 0 / 0 | PASS; not a product sanitizer lane |

The mutation runner requires compilation success and SIGABRT at the intended
assertion. Hangs, unrelated crashes, setup and compile failures cannot be kills.
An earlier late-export mutant hit a fixture epoch assertion first; that run is
retained and **not counted**. The epoch fixture was corrected; the retained final
run fails at the mapping-preservation assertion. Initial mock declaration,
missing-forward-declaration and missing memory-harness adapter failures are
also retained separately. The first product-source state was reconstructed and
its full hash verified against the contemporaneous `owned-first/identity.json`;
it is retained as `reconstructed-first-build-source.c`, not guessed source.

Raw reproducible run:
`work/17aeed-reproducible-local/`, eight checks PASS.
Its SHA256SUMS SHA256:
`c91e3ad9c9eba121ae4b57ed8cd71cdce0baed26bb040eb7c090d37b1e3c41f3`.
`17aeed-source-witness.json` verifies earlier final fixture source/driver bytes
match the committed checkpoint; their recorded pre-commit HEAD is preserved.

Other relevant local checks: fold/replay observation, all PUT-window caller
scenarios (including zero outstanding references), writeback runtime, client
memory/pressure, write acceptance, load/merge race, partial-UNCOND handling,
PUT-pool budget, recipe, settings and documentation checks PASS. The sanitizer
runner self-test passes with its stated macOS leak-fixture NOTRUN limitation.
The owned regression is in `make test` and both default product sanitizer lists.

## Deterministic mounted driver — prepared, NOTRUN

[Mounted driver](../../../tests/test_u1_flush_direct_mounted.py) requires a fresh
fault-enabled build, normal assigned-host approval/preflight/gate controls,
Linux FUSE, a fresh owned `/tmp/efs-U1-*` fixture and separate external evidence:

```
make -j8 EFS_FAULTS=1 all efsd efs-fuse tests/faults/efsd
python3 tests/test_u1_flush_direct_mounted.py --work /tmp/efs-U1-order-17aeed --out "$HOME/efs-artifacts/U1-20261118/mounted-order"
python3 tests/test_u1_flush_direct_mounted.py --zero --restart --work /tmp/efs-U1-zero-17aeed --out "$HOME/efs-artifacts/U1-20261118/mounted-zero-replay"
```

Build/run only in the approved fresh owned tree after all-user workloads,
mounts, ports, resources and every existing gate are inspected; acquire the own
five-task gate atomically and recheck. A cooperative gate is not a reservation.
Use the brief's detached controller/exit-receipt and overlap-monitoring controls
for long runs. Do not run these commands in the shared checkout.

The client hook holds a real detached old flush outside cache/table locks,
before PUT admission. A one-shot refusal on chunk 1 lets chunk 0 accept new
bytes before FUSE sends the original two-chunk range through writeback. The
controller waits for the newer REPORT acknowledgment and exact newer bytes from
a separate mount, releases the old flush, requires successful fsync completion,
and checks exact bytes from another mount and replica identity. `--restart`
also checks bytes after a full owned-cluster restart/replay. FIFO/poll and
inotify events order the schedule; no new sleeps. The test-only gate is bounded
by 8 s and the existing caller deadline; timeout restores dirty ownership.

This mounted experiment has **not run**. On this Mac it prints NOTRUN and exits
77 before creating a fixture. It is manual, not silently counted in test-all.
Its baseline source is the hook-only checkpoint; candidate is the runtime
checkpoint above. Whether that exact mounted schedule publishes old bytes on
baseline is still NOTRUN. Actual late first REPORT-copy cases remain the
existing `test_k122_late_report.py` modes; these and same-chunk contention,
stage no-mutation tests, restart/replay, durability and product sanitizer lanes
must run before qualification. A source-splice pass is not substituted for them.

## Environment, limits, evidence and cleanup

Local environment: macOS Darwin 25.6.0 arm64, Apple clang and pthreads. No Linux
cluster/hardware, real TCP/RDMA, direct-disk I/O or quota fixture was exercised.
`source-17aeed-checks/commands-exits.json` records exact commands and statuses:
recipe/settings/docs rc 0; full `make -j8 all`, `make -j8 efsd`, `make test` rc 2
on unavailable Linux/glibc interfaces. Full Linux build/test is **NOTRUN**.
Plain `make src/client/write.o` also fails on macOS's unavailable
`pthread_condattr_setclock`. A separate declaration-only syntax inspection of
normal/fault source is recorded as syntax inspection, not a link/build pass.

AMD read-only attempts continue to return exit 255, `Network is unreachable`,
including after the product commit. No remote command ran, no quiet window or
host gate was established, and no transfer, process, mount, cluster, fixture or
remote evidence directory was created. U5 need not wait on a U1 gate. ORCD
wave101 exclusions remain in force; no ORCD access or alternative-host workload.

Raw root:
`/Users/mike/Documents/Codex/2026-11-18/efs-u1-20261118/work/`.
Retain original failure logs/manifests, `owned-*`, `17aeed-*`, source snapshots,
all mutant copies, generated TUs/binaries, build/syntax logs, and the final
`U1-final-SHA256SUMS`. Original manifests are not rewritten. Final canonical
rebuild rc 0: 21,019 nodes, 88,858 edges, eight known-bug navigation checks.
Thirteen graph tests and four community-label tests pass. Known gaps remain:
protocol.h partial extraction, 83 files without modeled symbols and 2,330
unresolved calls. The large graph is exported as a community overview; these
navigation results do not qualify concurrency. No raw artifacts are committed.

No remote cleanup is required. Local clone, ignored failed-build objects and
all evidence are retained. The mounted driver stops only its own children and
mounts, retains fixture bulk for an open investigation, and records cleanup
notes; after checking exact process/mount identities and saving evidence, use
`edelete` only on that exact owned tree. No recursive/wildcard deletion, reset,
merge or push. The shared checkout and sibling repositories remain untouched.

Symbols changed: `chunk_put_worker`, `client_write_run`,
`write_chunks_no_replicate`, `dcache_put_now_budgeted`, cache pin/drop/reuse and
both detachment/completion paths; new snapshot lifetime/supersession helpers and
fault hooks. Removed duplicate direct-assembly/recording helpers. Future conflict
surface is `src/client/write.c` and related cache/REPORT tests; no sibling branch
was imported. Tech lead still owns independent review and K-row disposition.

---

## Historical initial checkpoint (46db48f38; no product fix then)


Verdict: **OPEN / NOTRUN for the assigned mounted replacement and repair gate**.
This is a new task-specific page for [K122](../k/K122.md), not an update to its
coordinator-owned disposition. No product fix is claimed.

## Exact source and isolated work

Branch `u1-report-publication-order`, base
`00d306feaf35400913ce9c24749470b11b858164`; isolated checkout
`/Users/mike/Documents/Codex/2026-11-18/efs-u1-20261118/repo`.
The product source remains byte-identical to that base. The new diagnostic is
`scripts/evidence/u1/probe_incomparable_order.py`; its generated source, binary,
commands, source/driver identities and complete hashes are retained outside Git.
The evidence manifest identifies the exact driver version for each run. The
final commit changes this diagnostic, this page and canonical graph outputs;
no K row, status index, ledger, shared checkout or sibling repository is changed.

Read current K122 and prior T2 evidence/source at
`/Users/mike/Documents/Codex/2026-11-14/t2`, commit
`7b0ed71f8f74165b57131e04f3c1651c368c56c9`, read-only. T2's worker adapter proved
reachability, not replacement of an acknowledged live publication. The base
already contains the REPORT-loop work (`424dd4a33`); it was not ported again.
Graph navigation preceded implementation source searches:
`graphify explain meta_apply`, `graphify explain client/write`,
`graphify explain meta/meta_apply`.

## Deterministic local experiment

The diagnostic compiles the **complete production `late_image` function** with
real interface types and boundary adapters for ticket lookup. One pthread holds
an old snapshot before admission; a condition variable lets the main thread
install the newer publication at the caller-model boundary, then releases the
late copy. Admission stamp equals the image stamp: the old snapshot admitted
*after* the newer commit. No sleeps, changed budgets or fabricated Raft receipt.
Both zero-versus-real directions are checked. Successful compilation is recorded
separately from runtime exit. The oracle verifies every byte of its 64-byte
caller-model buffer after join; that buffer is not a mounted file.

This establishes a production-function guard gap, **not full metadata apply,
stage, daemon, mounted file, receipt, replay, durability or retry behavior**.
The probe is an explicitly invoked red regression, not added to `make test` as a
passing gate. Default mode requires safety and fails on the base. `--observe`
requires the vulnerable result and existing ordered/cross-session/error controls.

Reproduction from repository root (use fresh output directory names):

```
python3 scripts/evidence/u1/probe_incomparable_order.py --out ../work/baseline-probe
python3 scripts/evidence/u1/probe_incomparable_order.py --observe --out ../work/baseline-observe
EFS_TEST_SANITIZE=1 python3 scripts/evidence/u1/probe_incomparable_order.py --observe --out ../work/asan-baseline-observe
```

Environment: local macOS Darwin 25.6.0 arm64, Apple clang, pthreads; no cluster,
TCP/RDMA transport, buffered/direct disk I/O, fixture quota or daemon binary.
Compiler version, source SHA256, extracted function SHA256, driver SHA256,
commands and generated binary SHA256 are retained per run. Initial runs predate
additional identity/timeout recording in the driver; they are preserved, not
replaced or relabeled as final-driver runs.

| Experiment | Compile | Runtime | Meaning |
| --- | --- | --- | --- |
| Base default oracle (`final-baseline-red`) | 0 | 1 | Both mixed-order late copies permitted; every modeled byte becomes old |
| Base observation (`final-baseline-observe`) | 0 | 0 | Reproduces both guard gaps and passes real-order, cross-session and error controls |
| Base observation with ASan/UBSan (`asan-baseline-observe`) | 0 | 0 | Portable probe only; not the product sanitizer lane |
| Guard-only shadow (`shadow-guard`) | 0 | 0 | Refusing same-session incomparable order protects the adapter bytes |
| Shadow removes both-real comparison (`mutant-no-real-compare`) | 0 | 1 | Runtime failure: older real order allowed |
| Shadow refuses all both-real order (`mutant-block-progress`) | 0 | 1 | Runtime failure: valid later real order blocked |
| Guard-only shadow with ASan/UBSan (`asan-shadow-guard`) | 0 | 0 | Portable probe only |

The shadow is an external copy of `publish.c`, adding a refusal when either
same-session order is zero. It is **not an accepted production candidate** and
the two runtime mutation failures qualify only this function-level design
experiment. They do not qualify a completed U1 repair. No hang or compilation
failure is counted as a mutation kill.

## Ownership constraints on a repair

`late_image` compares byte order only when both orders are nonzero, otherwise
same-session ticket sequence. `dcache_put_now_budgeted` supplies snapshot order;
full and partial direct `chunk_put_worker` PUTs do not. `putid_note` for direct
jobs likewise receives zero. Therefore assigning only a nonzero ticket order
would leave local export/putid supersession unordered.

A tempting guard-only repair is insufficiently justified:

- `chunk_put_worker` drops the cached body after a successful direct PUT.
- `efs_dcache_replay_chunk_mode` delegates missing bodies to
  `replay_span_without_body`; that function returns unchanged for a full image
  (`!p.delta_len`). A newly refused full direct image need not gain a fresh
  publication identity. The no-progress REPORT machinery can then return EIO.
- Refusing an old detached flush is not permission to replay it under a new
  order after a newer same-session direct commit. Its supersession must be
  retained even after the newer REPORT drops its `putid` entry.
- Merely switching to admission stamps also fails: the probe's late old ticket
  is admitted after the newer commit, so its stamp equals the newer image's.
- Minting a token in the pool worker or at job enqueue without synchronizing
  cache-body invalidation permits a later cache snapshot of older bytes to
  receive a higher order. A token must describe the bytes, not scheduling time.

An ownership-preserving implementation must couple direct completion with cache
body invalidation under the same cache mutex, retain a bounded per-chunk order
watermark through outstanding detached copies and REPORT acknowledgment, carry
that order through ticket, putid and export recording, and recover a refused
full image from its own immutable fragments when it has not been superseded.
Allocation refusal must occur before consuming the previous accepted body's
ownership; no new timeout, unbounded watermark table or silent data discard.
Any new metadata lifetime must respect the entry budget, pins, typed writer
ownership, reclaim/truncate and in-flight completion paths. This is a proposed
implementation direction, not an implemented or experimentally established fix.

The mounted schedule must distinguish pressure REPORT (no complete PUT-window
wait) from fsync's `efs_dcache_flush_ino` PUT-window wait and inode REPORT slots.
That is why worker overlap alone cannot select or qualify the final repair.
The next live test needs deterministic gates at detach/before admission and
partial cache allocation refusal, exact newer acknowledgment, a late first
REPORT copy, fresh-mount exact final bytes after quiescence, both zero/real
orders, active stage no-mutation assertions, and meaningful restart/replay.
No REPORT reply-cut or K129 fencing change is authorized.

Symbols inspected, none changed: `late_image`, `chunk_put_worker`,
`dcache_put_now_budgeted`, `dcache_flush_ino_pass`, `efs_dcache_flush_ino`,
`efs_dcache_flush_pressure_ino`, `write_accept_begin`, `putid_note`,
`replay_span_without_body`, `efs_dcache_replay_chunk_mode`.
Future conflict surface: write.c cache/REPORT ownership and publication/ticket
order plumbing. No sibling branch imported; K131/K138 and K137 review remain
with their assigned owners.

## Checks, failures and host blocker

Local recipe test, settings generation check and `make docs-check`: rc 0.
Local `make -j8 all`, `make -j8 efsd`, `make test`: rc 2, preserved build setup
failures on macOS (Linux/glibc interfaces including `fopencookie` and
`pthread_condattr_setclock`). They are not regression failures or successful
Linux qualification. No portability workaround was added to product source.

Four AMD read-only attempts are retained, including the initial
restricted-network setup failure. Authorized attempts failed exit 255,
`Network is unreachable`. No remote command ran, no all-user quiet window was
established and no host gate, tree, transfer, workload, process or mount was
created. U5 need not wait on a U1-owned gate: none exists.

Required mounted baseline/candidate/mutation tests, K122 live modes, full Linux
build/test and product TSan/ASan lanes remain **NOTRUN**. Restart/replay, real
stage mutation refusal, receipts and durability remain **NOTRUN**. No timing
claim or host reservation. ORCD fstor007/node9900 remain excluded by wave101;
the corrected shared-socket rules were read but no ORCD connection attempted.

## Raw evidence and cleanup

Root: `/Users/mike/Documents/Codex/2026-11-18/efs-u1-20261118/work/`.
Preserve `baseline-*`, `final-baseline-*`, `shadow-design`, `shadow-guard`,
`mutant-*`, `asan-*`, `local-gates`, `amd-inspection*.txt`,
`amd-resume-preflight.txt`, `amd-final-preflight.txt`, source identities and final `U1-SHA256SUMS`.
The external manifest contains exact source/binary/command/log hashes.
The final-driver runs `commit-driver-observe`, `commit-driver-red` and
`commit-driver-asan` respectively compiled with rc 0 and exited 0, 1 and 0.
Their full driver SHA256 is recorded in each `identity.json`.
Canonical rebuild rc 0: 20,996 nodes, 88,815 edges, eight known-bug navigation
checks. Reported gaps: protocol.h partial extraction and 2,313 unresolved calls;
the graph does not prove ordering or lock ownership. Final graph tests and
post-documentation docs-check results are retained under `final-checks/`.
No raw generated C, binaries or build logs are committed.
No remote cleanup needed; no remote resources exist. Local source, failed
build output and all failed/passing diagnostic evidence are retained for
continuation. No deletion, reset, merge or push performed.

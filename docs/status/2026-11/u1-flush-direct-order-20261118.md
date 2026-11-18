# U1: flush/direct byte order — local probe, live qualification blocked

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

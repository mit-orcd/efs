# U2 K136 own-group reads and directory lifetime — November 18, 2026

Verdict: **candidate; Linux build PASS, further qualification in progress**.
Branch `u2-group-local-20261118`, pinned base
`00d306feaf35400913ce9c24749470b11b858164`. No K-row closure, merge or push.
This page supersedes U2's initial partial-checkpoint scope; old checkpoint
source/evidence is retained separately and is not relabeled as final testing.
[Historical K136 evidence](k136-apply-cross-group-read-20261113.md) is unchanged.
The exact final source/graph objects and raw manifests are recorded in the
external handoff; final-source verification is appended after the frozen run.

## Invariants, capture and apply ownership

### Missing parent and RMDIR victim

`lookup_at` returns a parent miss without guessing HASHED/LOCAL placement.
Independently established parent authority is supplied explicitly through
`efs_meta_apply_lookup_row_tx`. Ordinary/log CREATE and MKDIR refuse missing
parents; they no longer fabricate generation/layout or mint children from a
missing row. Site4's explicit foreign-parent CREATE capture remains in place.

`efs_meta_apply_rmdir_group`, called by `apply_rmdir_cmd`, validates parent
and current name affinity, then the current victim inode's group BEFORE
reading the victim. It validates every used HASHED victim lane before
emptiness/intent probes. SPLITTING returns BUSY; unknown layout returns PROTO.
Receipt replay precedes victim lookup. The validator and batch run in one
serialized apply, so placement cannot move between them. A cross-group
placement is a transaction retry, never an apply-time foreign read.

### Delayed captured CREATE versus RMDIR

A directory lane with `fenced_epoch == UINT64_MAX` is a retained removal
marker for that directory generation. It is a directory-lifetime state, not
a file content fence. Directory stamping refuses the marker; timestamp
reductions preserve the lane's tail and cannot revive it. No missing parent
is inferred or synthesized. The marker survives copying only own-group lane
state and a replay/continuation of the same captured CREATE.

For a same-group RMDIR the existing batch atomically removes the inode/name
and marks its used lanes. The group validator proves all these keys are local.
For a cross-group RMDIR, the leader captures each used lane's exact image
through `efs_meta_capture_dir_retire_lane`, after the existing ReadIndex
coverage. Its participant prepares an exact-image replacement under the same
transaction as that lane's dseq emptiness witness and victim inode deletion.
The inode delete compares the captured FULL row, including generation and
used_shards, rather than a sidecar version: a newly introduced lane invalidates
the deletion attempt. The extra reference slots hold the additional per-lane
PREPARE; participant/lane/workload bounds and all deadlines stay unchanged.

An established-lane CREATE applying before the witness changes it, refusing
the removal; while the removal is prepared, ordinary write checks refuse the
CREATE's lane/dseq mutations; after resolution, the retained marker refuses
a delayed captured CREATE. Every receiving apply uses its own earlier rows
or checked exact bytes in its log. No apply re-reads a foreign parent.

First-use transactions must prepare an inode reduction while the parent
exists. That prepared reduction blocks an exclusive deletion; if deletion
wins first, a late reduction returns NOT_FOUND. A committed inode fold that
finds its inode missing/malformed is a typed stored-image failure, not a
silently dropped fold; `efs_kv_decode_result` preserves the owning replica's
fail-closed callback. The new raw lane capture uses the same callback for a
malformed stored lane.

These changes address RMDIR removal. They do not exhaustively audit directory
replacement by RENAME or every namespace algorithm; no RENAME algorithm is
changed, and K138's double-removal fix is not duplicated.

### Close-drain

Legacy HOLD close checks the CLOSE_STEP transaction owner BEFORE changing
its lease, then queues a durable obligation on the inode anchor. Its identity
is `(generation, uuid=0, epoch=0, sequence=committed inode-group Raft index)`.
The internal epoch-zero domain cannot alias a nonzero client/revocation epoch;
a subsequent close has a subsequent log index, and snapshot/replay preserves
that position. A stale cleanup cannot retire a later marker. The metadata and
GC scanner both validate this identity domain. Client deferred edges retain
their actual UUID/epoch/sequence; no sibling HOLD implementation is merged.

The apply does not drain or mask lanes. Existing CLOSE_STEP cleanup captures
exact images off apply (`efs_meta_finish_append_close`, pruning and barrier
retirement); each participant's PREPARE/RESOLVE is ordered in its own group.
Reclaim remains an own-group inode/lease/xattr/reap operation; lane cleanup is
independently ordered through the existing replicated reap obligation.
Unsafe direct cleanup tag 32, server LEASE_DROP, and nondeferred EDGE/PROBE
are refused before logging and at apply. The current client already uses
deferred edges; the legacy HOLD producer is retained with safe deferred debt.
There is no old-log/store compatibility replay or automatic session fencing.

### Truncate audit

Current production lazy TRUNCATE uses `truncate_lazy_inner` and K121's captured
pins. It does not call `fence_lane_bits`. Its dispatcher validates inode group;
own-lane comparisons are validated by the pin guard, foreign facts are captured
and prepared in their participant's log. The eager epoch-fence helper still
fences all lanes and its observed callers are simulator/tests, not the daemon
TRUNCATE path. No eager-helper change or exhaustive unrelated apply audit is
claimed. Existing truncate admission/read-reuse/recapture controls pass locally;
live truncate/pin-recovery and replica equality remain required.

## Reproduction and local evidence

Committed runners (fresh output OUTSIDE Git, compiler/Python prerequisites):

- [run_guards.py](../../../scripts/evidence/u2/run_guards.py): original lookup
  and host-RMDIR decoder controls plus five compiled semantic mutants.
- [run_close.py](../../../scripts/evidence/u2/run_close.py): original direct
  close-drain assertion, candidate and six compiled semantic mutants.
- [run_parent.py](../../../scripts/evidence/u2/run_parent.py): baseline inode
  reduction, captured CREATE/lifetime controls and five compiled mutants,
  including the host victim-image encoder with controlled transport.
- [portable_units.py](../../../scripts/evidence/u2/portable_units.py): actual
  metadata, KV, session, transaction and Raft sources, no stand-ins, linked
  for local macOS units. Daemon-only log_ts/RDMA/client source is excluded;
  this is NOT make all/test or Linux daemon qualification. All unit bounds
  stay at the catalogue values (metadata 5 s, session/txn 30 s).
- [real_mutants.py](../../../scripts/evidence/u2/real_mutants.py): restored
  directory stamp, absent-parent reduction and silent inode fold compiled
  into the real full metadata unit. A compiler failure, timeout or absence
  of the named semantic assertion is never a kill.

The portable source-body harnesses have controlled row/session/receipt or
transaction-publication/transport collaborators, with actual codecs, key
routing and memory KV where stated. They are not transaction, daemon or
snapshot-transport proof. The real metadata/session/txn units use production
implementations, including the new prepared-removal, own-state continuation,
internal-close identity/reopen and fail-closed fold cases.

A live FIFO-held CREATE test is wired with a new budget row:
`python3 tests/test_k136_removed_parent.py`. It uses separate FUSE mounts to
avoid one kernel directory mutex hiding the race, waits on inotify/FIFO
readiness, removes the empty HASHED parent before releasing the fully captured
entry, requires refusal and equal-index replica digest, and retains its owned
fixture for checked cleanup. Fault hook:
`EFS_FAULT_CREATE_HOLD_PROPOSE_FILE` (EFS_FAULTS only). No new timer sleep,
timeout/budget increase or global host lock was added. This live test has NOTRUN
on Linux; local FUSE-unavailable output is NOT a pass. A baseline live comparison
needs the same read-only hold instrumentation on its pinned source, not an
unreached hook counted as a regression failure.

Raw root: `/Users/mike/Documents/Codex/2026-11-18/U2/evidence/`.
Initial immutable checkpoint: `resume-final-528b5d6fd/` (old exact product
`528b5d6fd6d0f5357cad58ac48aff8e09ad45162`, not final continuation source).
Continuation controls: `close-drain-controls-2/`, `parent-controls-2/`,
`continuation-checks-1/`; real units: `real-unit-build-1/`,
`real-session-txn-1/`; real mutants: `real-lifetime-mutants-1/`;
preliminary local metadata ASan/UBSan: `real-asan-meta-1/`. All original,
candidate, mutant, compiler and setup failures remain outside Git with full
commands/source hashes/binary hashes. Final frozen-source runs and full
manifest hashes are in the handoff; earlier dirty-source results are preliminary.

Preliminary real local results: full metadata PASS (3.24 s of 5), session PASS,
transaction PASS; three real metadata mutants compiled and failed the intended
assertions; the K136 real metadata cases pass local ASan/UBSan. This selected
portable-link sanitizer result does NOT satisfy the required Linux product
ASan/TSan gates. The portable link emits pre-existing macOS/GNU qsort_r ABI
warnings in kv_snap.c; the exercised tests passed, but no snapshot-transport
portability claim is made. Do not suppress those warnings.

Failed setups retained: initial missing raft header, stale unused harness
helper, baseline unused index argument, and unknown csrc txn module. None was
counted as a kill. `test_submit_unknown_tag.py`'s predicate passed locally;
its actual single-voter log link failed because normal libefs.a is unavailable.
The full local Make build was already blocked by Linux fopencookie; that failure
is preserved, not repeated unchanged or reclassified as final qualification.

## Remaining required qualification and shared-host controls

Linux normal/fault builds, full make test, relevant live K136/namespace/close/
truncate tests, equal-index replica digest, WAL replay/live snapshot transport,
product ASan/TSan and any timing claims: NOTRUN. Local real memory/WAL unit
coverage does not replace those gates. Baseline deterministic source-body
assertions are not a live divergence baseline. No final gate is claimed while
intel2 cannot be reached.

Bounded read-only intel2 inventories were retried between useful local steps;
permitted SSH execution repeatedly returned Network is unreachable to
10.0.0.210:22. Initial default execution also recorded local permission denial.
No remote command, source transfer, gate, process, mount or store was created;
quietness and all-user availability are UNKNOWN. ORCD corrected guidance was
read; no socket was used or alternative wave101 host workload started.

On resume, inspect all-user processes/mounts/ports/resources and all existing
five/six-task/investigation gates; acquire the exact own identity gate atomically
and recheck. It is not a host reservation. Only assigned own source/artifact
paths and TMPDIR outside Git; long work detached/bounded with durable exit
records. Preserve evidence before checked exact-PID/tree cleanup. Local sources,
binaries and mutant artifacts are kept for this open qualification/review;
no foreign cleanup, merge, push, K-row/status README/ledger update occurred.

Overlap: U3 namespace/rmdir and parent lifetime; U4 HOLD/session and host
command dispatch, plus append_plan/mtime/receipt work. U2 adds the internal
close domain without replacing U4's identified deferred edge. Integrate exact
symbols and regenerate the settings inventory after conflict resolution;
never merge a sibling branch to qualify this task. K131/K138/K129 policy,
K106 REPORT cut and K137 independent review remain outside scope.

## Frozen-source final local verification

Exact tested implementation/C-unit source:
`0e36dfa546cab593643bea6b6db6daf90de47b8c`. The subsequent live-oracle-only
commit `fc4c0ff03d5c0c9a2c77d885977856820b1c1e1b` changes five Python test
lines: ENOENT alone cannot pass if the server logged a committed-but-missing
create for the exact parent/name. There is no src/include/C-unit/Makefile diff
between those objects. The refined live test remains NOTRUN (no FUSE/Linux).
It passed Python syntax checks, and its recipe/docs/canonical graph were
rebuilt and checked after the refinement. A later narrow server notification refinement is qualified separately below;
the metadata/session/transaction C-unit inputs are unchanged.

On the frozen implementation source, full real metadata (3.55 s of 5), full
session and full transaction units pass using the committed portable linker
with no stand-ins and no source change during compilation. The initial 15 source-body
mutants compile and fail intended assertions. Three real metadata mutant runs
also compile and return explicit assertion failures (two overlap the source-body
mutation policies, one adds the silent-fold policy; 16 unique mutation policies
across 18 kills). No setup error or timeout is included in those kills.

Local ASan+UBSan passes the real K136 metadata cases plus full real session and
transaction units, on that same frozen source. Bounds were not increased.
These are selected macOS units, not the Linux product sanitizer scripts.
Truncate admission/read-reuse/K121 capture, close GC, command namespace, GC
verdicts, retained CREATE authority, recipe, settings generation, environment
inventory, docs, canonical graph and graph-label checks pass. The runtime
settings listing is SETUP FAIL/NOTRUN: efsd is absent on this Mac; it is not
counted as a functional pass. Full Make build/test and the Linux/live gates
listed above remain unqualified, as do timing/throughput and live snapshot
transport. Removal markers are intentionally retained; no lifetime-marker GC
or metadata-retention performance bound is claimed.

Raw final implementation run:
`/Users/mike/Documents/Codex/2026-11-18/U2/evidence/final-0e36dfa54/`.
SHA256 of its verified `SHA256SUMS`:
`e9c4b2607e00dc98059856501e723c58e5e2f1530db0f09dfe9ab58c9d22222f`.
Refined oracle/graph run:
`/Users/mike/Documents/Codex/2026-11-18/U2/evidence/final-live-oracle-fc4c0ff03/`.
SHA256 of its verified `SHA256SUMS`:
`94d941210ccace94a4ffaff93d98e2bba798def6ce711c3ca9f0bf19739b2271`.
Every command, compile/run result, source/header hash and full harness/real-unit
binary hash is retained there. Real normal metadata binary SHA256:
`aa61feaf8b87e83770dc14fe0cdbce71da7faadd1b5985806ee3453ced93e9dd`.
The final source is not a tested efsd binary: none was built in this task.

Final graph checks pass (13 graph tests, four label tests), with 21,041 nodes,
89,071 edges, partial protocol.h parsing, 82 symbol-less files and 2,320
unresolved calls. Those are navigation coverage gaps, not runtime proof.
Bounded intel2 inspection again returned Network is unreachable during final
local validation. No host gate/transfer/process/mount/store ever resulted.
Checked local source cleanup and final branch/head are in the handoff; all
raw failures and review artifacts remain outside Git.


### Deferred lock notification refinement

The final narrow server refinement routes CLOSE_STEP through
`apply_close_step_cmd`: validate length/group before metadata access, preserve
BUSY/error/RETIRE behavior, and call the existing `lock_wait_signal_locked`
under wait_mu only after a successful LOCKS apply. This mirrors the existing
apply-side lock notification contract; it makes no WAIT cancellation or
ownership policy choice and does not free U4's retained waiter objects.
Queuing a close obligation alone is not sufficient notification of a later
lock release. Its source-body tests include BUSY/no wake, LOCKS success/wake,
RETIRE/no extra wake and wrong-group/no metadata call. The new no-wakeup mutant
compiles and fails its intended assertion; close controls now contain six
mutants. The underlying metadata/session/txn implementation and real-unit
source bytes remain those tested at 0e36dfa54; the final source/body/graph
objects and exact checks for this wrapper are in the handoff.


Final server-wrapper source `5f24243288964771180a88b45a7910e527fba60f`
passes the close controller (six semantic mutants), source-body ASan/UBSan,
parent control, environment inventory, recipe/settings, docs, graph tests and
label tests. Final raw directory:
`/Users/mike/Documents/Codex/2026-11-18/U2/evidence/final-wakeup-5f2424328/`;
verified SHA256SUMS SHA256:
`6fbf7247d153c24be9e3fc7044a27b6672d904687e0e13a0b1adbbe9a70b0b28`.
Its C-unit-source-equivalence record proves all inputs of the actual metadata,
session and transaction units remain byte-identical to tested 0e36dfa54;
only the separately tested private server wrapper/dispatch and Python helpers
changed. Final total: 16 source-body mutant kills plus three real metadata
mutant runs, 17 unique mutation policies across 19 kills. The final graph is
21,042 nodes/89,079 edges; earlier coverage warnings remain. Final evidence
and graph commits change no tested source bytes. No Linux/full Make/live/
product sanitizer qualification is added by these local results.

### November 19 real close regression

[real_close.py](../../../scripts/evidence/u2/real_close.py) now links the exact
original host close case/helper and the candidate case/helper to the actual
current metadata, KV, session, lock, transaction and append implementations.
Only the host container and waiter notification are fixtures. This restores
the original host body against current libraries; it is not a full baseline
daemon build. The original body fails the audited KV assertion at foreign
shard 868, kind 5, while draining a real OPEN append reservation. Compilation
succeeded and the process aborted at that intended assertion.

The candidate passes with 20 audited own-group accesses and identical
own-group key/value bytes in two stores: 2,049 foreign rows present versus
absent. Real lease close succeeds; the reserved epoch-zero/index-41 CLOSE_STEP
identity is retained and the OPEN reservation remains for deferred cleanup.
No lease, append drain, lock, transaction, reclaim or metadata function is
stubbed. This adds a real implementation regression for an existing mutation
policy, not another unique mutant policy or proof of asynchronous execution.

Raw evidence is retained in external `evidence/real-close-20261119-attempt1`.
Candidate fixture binary SHA256:
`345625143e149347bfe2d2d33d319372f7d206defcc14c684dda9d38198418f4`.
The portable linker now accepts an external `--program` with exactly one
existing test budget; it hashes that fixture and keeps unchanged defaults.
Two fresh bounded intel2 inventories on November 19 again failed before
remote execution with `Network is unreachable`. Linux/full Make/live/product
sanitizer checks remain NOTRUN. No source transfer or host gate was created.

### ORCD qualification continuation

The later host instruction supersedes Intel assignments. U2 now uses only
its reserved fresh scratch on fcstor009, after all-user process, mount,
listener, resource and gate inventories. The shared master PID and its single
ESTABLISHED endpoint at 18.13.54.160:22 were positively validated. An absent
socket fallback test executed `/usr/bin/false` without dialing. Transfers use
normal Git archives and checked SCP; job scripts are retained plain text.
No other agent's cluster, master lifecycle or system configuration changed.

The exact `5f3e106c860ecc32bd154916283ff0e7ae996fdb` archive passed the full
Linux `test-bins` build using a U2-private libfuse 3.16.2 prefix. The initial
system-libfuse 3.10.2 build failure remains intact; the documented >=3.12
preflight was missed on that initial attempt. The private dependency uses
official release source and pinned offline Meson/Ninja tools, installs only
under U2 scratch, and disables utilities/system integration.

The fast gate ran 571 commands: two failures and five NOTRUN marks. One failure
was this branch's stale RMDIR harness assertion, now updated to exercise the
metadata group entry point through the real library; its corrected Linux run
passes. The other is a fatal LeakSanitizer attachment error after native KV
prefix checks passed. Three NOTRUN marks are established host limits; two
independent sanitizer probes also refuse thread attachment. No sanitizer
failure is relabeled as a pass or hidden by disabling leak detection.
All archived source hashes stayed unchanged during that run.

Preflight also corrected the held-CREATE driver's retired environment name
to `EFS_FAULT_DIR_SPREAD_MIN`, before live execution. These are test-only
corrections; production source and all test bounds remain unchanged. A fresh
exact-source qualification run and live/replay/snapshot/product sanitizer
results will be recorded in the external handoff. No K136 closure is claimed.

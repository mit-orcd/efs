# U2 K136 group guards — November 18, 2026

Verdict: **incremental local PASS; overall U2 incomplete, Linux qualification
BLOCKED/NOTRUN**. No K row is closed. Pinned base:
`00d306feaf35400913ce9c24749470b11b858164`; branch
`u2-group-local-20261118`. This is a new task-specific page, not a replacement
for [historical K136 evidence](k136-apply-cross-group-read-20261113.md).

## Change and ownership

`lookup_at` no longer guesses HASHED/LOCAL placement from a missing parent.
Its caller must supply independently established parent authority through
`efs_meta_apply_lookup_row_tx` when that is the intended operation. The
parent miss returns unchanged and no dentry is probed. Inherited metadata
fixtures now expect ordinary/log CREATE and MKDIR to refuse a missing parent
and write no child; explicit captured CREATE is tested separately.

`efs_meta_apply_rmdir_group` is the single-entry log path. Before its first
parent read it checks parent affinity; before the dentry read it checks the
name's group; before the victim read it checks the current dentry's victim
inode affinity; before emptiness/intents it checks every used HASHED victim
lane. SPLITTING refuses BUSY. Receipt replay precedes victim lookup. These
checks and the underlying `rmdir_op` execute in one serialized apply; there
is no intervening state change between validation and the existing batch.
A placement mismatch returns BUSY for the existing transaction retry path.
The old helper remains a metadata/simulator test operation; the host's
`apply_rmdir_cmd` now calls the group-checked entry point. No encoding change,
global lock, backward compatibility path or automatic session fence was added.

This closes neither the delayed captured CREATE/removed-parent race nor
close-drain. A captured parent generation/mtime is insufficient to prove the
parent still exists when another group's delayed CREATE applies. A complete
solution needs ordered per-lane lifetime authority or transaction participation
in the parent's lifetime; it cannot re-read the foreign parent in apply.
`create_file_batch` and `mkdir_batch` now refuse absent parents rather than
fabricating generation/layout state. Explicit captured-parent CREATE retains
its merged site4 behavior; its removed-parent lifetime race is still open.
Close-drain still reaches all active lane reads through append resolution;
masking foreign lanes without an independently ordered retirement would strand
barriers. These are outstanding design/implementation work, not passing gates.

Current production lazy TRUNCATE uses `truncate_lazy_inner` and K121 pins;
it does not call `fence_lane_bits`. The eager epoch-fence helper still does
and source callers found are simulator/tests. No claim exhaustively qualifies
the production pin/capture path. Site4's merged capture code is not redone.

Shared symbol overlap: U3 namespace/parent lifetime and `apply_rmdir_cmd`;
U4 command/opid dispatch (U4 reports its current READDIR candidate does not
change host/apply symbols). No sibling branch was merged. K131/K138/K129,
K106 REPORT cut and K137 review remain outside U2 ownership.

## Reproduce and interpret the local controls

Run on a POSIX host with Python 3 and a C99 compiler:

```
python3 tests/test_k136_own_group.py
python3 scripts/evidence/u2/run_guards.py /absolute/path/outside-git/new-evidence
```

The runner refuses existing output, extracts the pinned baseline lookup,
retains baseline/candidate/mutant sources, generated C, binaries, exact compile
and execution commands, stdout/stderr/exits and SHA256SUMS. The compiler must
succeed: setup exit 2 is never a kill. No hangs/timeouts count as kills.
The baseline lookup and restored-old-lookup mutant fail the explicit absent
parent assertion. The candidate passes; victim-read-before-check and
foreign-lane-check-removed mutants fail explicit foreign-read assertions.
The original baseline host RMDIR decoder also fails the foreign-victim
assertion with controlled collaborators; its current decoder passes. Baseline
CREATE/MKDIR fabrication fails the foreign-lookup assertion. Five mutants
compiled and were semantically killed, including restored CREATE and MKDIR
fabrication. No rmdir baseline live failure is claimed. A new real `test_meta_apply` case seeds two memory KVs
with equal own-group state and present/absent foreign victim state, demands
equal BUSY and preserved names, then exercises a same-group success. That
real case has not executed on Linux yet.

The portable test compiles the actual production guard/lookup bodies and real
key routing; row, receipt and final rmdir collaborators are controlled stand-ins.
It tests validation order, not their implementations. It is not replica digest,
WAL replay, snapshot transport or transaction execution proof. The explicit
row lookup control also verifies legitimate captured-parent lookup remains
available despite a missing local parent row.

Environment: local macOS arm64, Apple clang, no cluster, no network transport,
no mount/storage workload, controlled fixture rows, no concurrency or timing
measurement. No fixture quota applies. Target Linux topology, transport,
quota and binary identity remain NOTRUN and must be recorded when tested.

## Retained results and limitations

External raw root: `/Users/mike/Documents/Codex/2026-11-18/U2/evidence/`.
`resume-controls-3/` retains the baseline, candidate and five semantic mutants,
commands, source hashes, binaries and full SHA256SUMS. Product bytes tested
are identified by `source-hashes.json` plus the retained complete source diff;
there is no tested daemon binary. `resume-candidate-guards/` retains the first
passing generated harness/binary. `resume-checks-1/` records every attempted
local check, including failures. `resume-checks-2/` records product-only syntax
and guide checks and the baseline syntax control. None of these raw files is
committed.

- Portable guard regression, captured CREATE unit, retained CREATE authority,
  recipe and generated-settings checks: PASS.
- Changed metadata product files, strict local syntax: PASS.
- Strict syntax of the full real metadata test: FAIL on inherited clang
  warnings at an uninitialized fixture variable and incomplete fence entry
  initializer; pinned baseline fails with the same two diagnostics. Not fixed
  by warning suppression and not counted as a test/mutant kill.
- Local `make -j8 all`: FAIL building Linux-specific `fopencookie` code on
  macOS. Failure retained; no repeat of unchanged build.
- Linux full build/test, real metadata unit, live equal-index digest, replay,
  snapshot, product ASan/TSan and timing: NOTRUN. No qualification claimed.

intel2 SSH read-only preflight failed before any remote command: first local
permission denial, then approved execution returned Network is unreachable.
After local implementation/control progress a bounded ConnectTimeout=10 retry
also returned Network is unreachable. No source transfer, remote lock,
process, mount or store was created. No ORCD fallback workload: wave101 hosts
remain unallocated. ORCD corrected access documents were read; no socket was
used, created, replaced or closed.

Resume with fresh all-user workload/mount/port/resource and existing-gate
inspection; atomically acquire the assigned task gate and recheck. Only own
approved source/artifact/TMPDIR paths, detached bounded work and retained exit
records; no foreign cleanup. Local clone/evidence remain for continuation.
Canonical graph/docs results and final source/graph heads are in the external
handoff; graph edges are navigation, not runtime proof.

## Final local verification of incremental candidate

Product/test source `528b5d6fd` (full object in the external handoff) passed
all local regression controls, changed-product strict syntax, retained CREATE
authority, recipe, settings, canonical graph rebuild, graph tests (13/13),
community-label tests (4/4) and `make docs-check`. Exact source per-file hashes,
complete commands and outputs are under
`/Users/mike/Documents/Codex/2026-11-18/U2/evidence/resume-final-528b5d6fd/`.
Its `SHA256SUMS` SHA256 is
`67ea1b602edac9a9ed9c90f0e2a1d933e41436912408e1c32cbc266becbd8e29`;
controls manifest SHA256 is
`fcb4e4158ea9de51f3583683f7670397d6df9873263dd6a5a845a6cbb5bf60e6`.
Generated harness and binary full hashes are in each retained build's manifest.
The graph has 21,005 nodes/88,886 edges, reports a partial protocol-header
parse and 2,314 unresolved calls; these are navigation coverage limits.
Subsequent edits are this dated evidence and generated graph outputs only;
no product/test change is qualified by a prose-only commit.

A third bounded intel2 preflight after committed local progress again failed
Network is unreachable, exit 255. No remote gate/transfer/fixture was created.
The new local navigation-cache stamp was preserved outside Git and restored
to the clone's committed value; only named source/evidence/graph files are
committed. Shared repository status remained untouched; an additional untracked
ORCD brief appeared there from outside this task and was not modified.

Further close-drain trace: existing `efs_meta_finish_append_close`,
`efs_meta_prune_append_close`, `host_close_append_step` and CLOSE_STEP GC already
provide a transaction-based deferred path. The remaining direct calls come
from legacy LEASE_CLOSE, nondeferred LEASE_EDGE, LEASE_DROP/session drain, and
CLOSE_CLEANUP through `host_lease_close_effects` / append-drop-session. The old
`server_raft_host_hold` still packs LEASE_CLOSE, so simply refusing those tags
would break a current producer. U4 is assigned HOLD identity/dispatch work;
coordinate producer retirement or exact close-obligation identity rather than
inventing an identity from inode/generation or applying a foreign read.
This audit is a remaining integration/design dependency, not a closed site.

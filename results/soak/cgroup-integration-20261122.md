# Reviewed cgroup fix integration — 2026-11-22

Status: scoped Linux memory/live regression and all8 targeted sanitizer
follow-ups PASS. Original exact batched catalogue remains806 PASS/9 NOTRUN/2 FAIL;
with the later same-source sanitizer evidence,814 command IDs have passing
evidence and3 external/RDMA gates remain NOTRUN. This is not an uninterrupted
full-suite PASS. Four original timing overruns remain. All owned batches and
follow-up units have verified closure; original failures remain preserved.
No shared merge, push or active-soak deployment performed.
Initial combined source: `aa0644dcb936b48e1c3cf0ffd0d73aa5a78fd46e`.
Parents: devel `f82e40dde0c5bc92ab34395a724366d58525ff12` and reviewed branch
`ba7502d2b9a3f764a46e76ca1b9476fc4be51244` (product a4a43451b).
The [original qualification](cgroup-buffer-budget-20261122.md) remains scoped:
OOM regression PASS, original timeout causes OPEN, full suite incomplete on
an inherited K136 harness compile error. No active soak deployment changed.

Product merge was clean. Status README and test-budget conflicts were additive;
both sides were retained. Generated architecture and canonical graph are
rebuilt, never selected wholesale from the older branch. Integration also
executes `test_buf_memory_limit` in `make test` and `test-client-memory`;
the older branch only built it through TEST_BINS.

Local commands: `make tests/test_buf_memory_limit tests/test_bufpool`, both
binaries, `python3 tests/test_pressure_notifications.py`, and
`python3 tests/test_k136_create_capture.py`: PASS. Linux tests must run from a
fresh immutable export and retain failures under
`/home/erbmi1/efs-artifacts/four-timeouts-20261122/` on the owned fcstor013
fixture. Use the prior source-bound controls with fresh output names, the same
250MiB client/512MiB daemon limits,2GiB/member, TCP/direct I/O, guards and
original deadlines. The complete `make test-all` command catalogue is required before integration
is described as fully qualified. No push or active-soak restart is authorized.

## Combined-candidate qualification

Host fcstor013 (EPYC 7402P, Linux x86_64, XFS), three private loopback
TCP/direct-I/O daemons, four mounts and eight background workers. All-user
process inspection found no other EFS/test workload before admission. This
is a functional gate, not a performance comparison or distinct-host proof.
No active VM soak service was accessed or redeployed.

The fresh Git export was built with `EFS_GIT_ID=aa0644dcb`,
`EFS_FUSE_PREFIX=/tmp/efs-four-timeouts-20261122/fuse-prefix` (FUSE 3.16.2),
`make -j2 efsd efs-fuse efs-mgmt tests/test_buf_memory_limit tests/test_bufpool tests/test_bufpool_cgroup`.
Native parser, allocator, pressure notifications and repaired K136 capture PASS.
The original 300MiB truncate PASS (1.9s); creates, many-files, mtime and names
PASS at unchanged 15/75/15/15s deadlines. Runner elapsed times were
0.501/1.104/0.740/0.454s. Background transactions:72/72 PASS, no guard failures,
client exit0, no remaining owned mounts.

Real cgroup controls PASS:250MiB cap gives125MiB body budget;64MiB gives32MiB;
three32MiB overrides stay96MiB;32MiB/1GiB/32MiB overrides are capped to125MiB.
Valgrind parser and allocator PASS with zero errors; scoped Memcheck is not
whole-product leak qualification. The previously retained LeakSanitizer fatal
and full-suite K136 failure remain unchanged.

Exact executed controllers are in `scripts/evidence/cgroup-budget/integration-history.py`,
`integration-memory.py` and `integration-full.py`. They require the source export
at `/tmp/efs-four-timeouts-20261122/qualification-aa0644dcb`, the existing owned
fixture marker, and a lease refreshed every20s with expiry90s. The history and
full-suite guards require at least5GiB data/1GiB OS free,200MiB MemAvailable and
less than6GiB fixture usage; loss of the lease stops only owned units. History
uses512MiB daemon/250MiB client caps and2GiB/member; full suite uses2GiB RAM,
CPU200%,1200s unit bound and serial `make test-all`. Run only in a new output
namespace and do not overwrite existing evidence or concurrently run controllers.

Raw logs and results stay on fcstor013 under
`/home/erbmi1/efs-artifacts/four-timeouts-20261122/`, specifically
`integration-history/`, `integration-memory-gates/`, and `full-aa0644dcb/`.
SHA256 of history result: `3cd5525a26095b9c7a1757d868c1cc9e8cb8c12e019a822a86efd32d3f9ef903`;
memory result: `794654f3bf4a810ad8e8ef1d4ef65c39b79e9d57b665410f8eefaf93eb8fbb06`.
Built binary hashes (efsd, efs-fuse, efs-mgmt):

```
c7034f759d5347e9dc214f64fef9e69978c49322e5410d739b8df0ad7e4cc59c
dc772b483fbd27aa4eeaf5e401601347a19505fe178d542f9fc9f49b8b993f7b
32ba091689753ddaa4f5aefe57c964f8fe68810214c5e820c0baedea64e8bff5
```

The four original distributed-soak timeout causes remain OPEN. This integration
preserves barriers, ReadIndex and deadlines. Cgroup v1 limits, hidden ancestors,
sibling usage and runtime cgroup changes remain outside the scoped fix.

## Preserved full-suite failure and correction

The first combined-source run (`aa0644dcb`) stopped after287.244s at
`tests/test_tmpdir_hygiene.py`: the new parser test used bare `mkdtemp()` and
hard-coded `/tmp/efs-buf-limit-XXXXXX`. No guard failed and no mounts remained.
The remainder was NOTRUN, not PASS. Its original log and result remain under
`full-aa0644dcb/`. Correction `5e6b7f0b1` uses `efs_test_path` and
`efs_test_mkdtemp`; parser and hygiene checks PASS locally. No product code,
assertions, memory limits or test deadlines changed. A fresh source export and
separate output `full-5e6b7f0b1/` are used for the rerun.

Linux build and six memory controls also PASS on `5e6b7f0b1`; the live history
result above remains explicitly attributed to `aa0644dcb`, whose product code
is identical. Rerun controllers: `integration-hygiene-full.py` and
`integration-hygiene-memory.py` in the same committed script directory, with
fresh output names and the same guards. That rerun was interrupted as recorded below.

## Inspection race, retained interruption

`full-5e6b7f0b1/` was interrupted after418.148s by the external resource guard,
not a test verdict: `du` saw an owned temporary `.stop` file disappear during
its scan and returned1. The exact receipt records70385664bytes and ENOENT;
no storage threshold was exceeded. Cleanup left no owned processes or mounts.
This result remains INCOMPLETE and is not overwritten.

Guard correction `c339061e8` (`scripts/evidence/cgroup-budget/store_inspection.py`) permits at most three
complete rescans within the original four-second total inspection deadline,
only for ENOENT of paths under the exact owned fixture. A successful rescan is
required; repeated disappearance, foreign paths, permission failures, malformed
output or any other error still refuse. The6GiB limit is unchanged. Six injected
regressions PASS locally and on Linux. The corrected controller `scripts/evidence/cgroup-budget/integration-scanfix-full.py`
runs the unchanged `5e6b7f0b1` source serially with a fresh TMPDIR and
`full-5e6b7f0b1-scanfix/` output. Existing compiled objects are reused; neither
source nor binaries are changed. This is a justified harness correction, not an
unchanged repeat-until-green. The closed result is below.

## Final gate blocker

The corrected-inspection run on source `5e6b7f0b1` ended after280.746s with
exit2 at `tests/test_txn_stack_frames.py` (`Makefile:975`):
`host_apply_dispatch` in `src/server/raft_host.c` has an8536-byte frame,
exceeding that file's default8192-byte limit. GCC is11.5.0
(Red Hat11.5.0-14), with the project's normal optimization flags. The run passed
the earlier hygiene failure and stop-control stages. No resource guard failed;
no owned process or mount remained after the controller completed.
The remaining suite, including `test-long`, is NOTRUN. This is a failing frame
regression gate, not evidence of a stack overflow or a cgroup regression.

`git diff f82e40dde 5e6b7f0b1 -- src/server include src/meta tests/test_txn_stack_frames.py`
is empty: the server implementation, its included interfaces and frame gate
are inherited byte-for-byte from the devel parent. No independent full run of
that parent is claimed. The dispatcher's SETTLE arm includes a32-ticket array;
its contribution versus compiler inlining still needs diagnosis before changing
code or any frame budget. The integration does not change this code or relax
the limit. A qualified resolution of this inherited gate is required before
merging; devel and the repair branch remain at their prior tips.

SHA256 of retained logs, in run order:

```
full-aa0644dcb/test-all.log       afa84558d9056442518d045bf660a889f40bda3e7ac40cee73acf68a3b230ebb
full-5e6b7f0b1/test-all.log        1453f7abe3709bb8d752e4c349ecfdf1b6ae771003212b73aa1329969c9c4eea
full-5e6b7f0b1-scanfix/test-all.log a4e29fed6104c4dd618c92c98d3a80adc0b8f45b0b47fb9aa1c9e75e1a7572be
full-5e6b7f0b1-scanfix/result.json 863e1db95e39e13fc54a875def1ef85bc4282bd2546945d54f6fabda26f3144c
```

Corrected source binaries (efsd, efs-fuse, efs-mgmt):

```
61b796e9ae8038ca61e7dc27abee7c7a7a2b778f881ad71de48392b956f8f0f3
d68d9a362b1e22757a8a2bf457c05e39c9510832fad2b1dc33b995819740f9e2
379653f7065242fcc1505166482f0be3a23541fbd8ffe57191e8a70ba6aa01d1
```

Raw failed logs, partial fixture data and all earlier open-investigation stores
remain on fcstor013. Main and repair uncommitted files were saved outside Git
and verified unchanged; none was stashed, discarded or merged over.

Closed cleanup receipt: `integration-closure.json` in the same remote evidence
root confirms no owned processes/mounts and the write lease withdrawn.

## Reviewed stack repair integrated privately

The separate [dispatch-frame repair](dispatch-stack-frame-20261122.md),
fix `80afdd65f1a93ceefe56d5c59e4a715082e31a10` and evidence
`f343daf3303570a5171089731e22fda411bffe74`, was reviewed and merged into this
isolated candidate. The SETTLE body is unchanged in a noinline helper; no
frame threshold, wire encoding, mutation ordering or error behavior changes.
Its targeted Linux measurements and negative controls are recorded on that
page. Local helper semantics PASS; the real-KV batch check requires a built
libefs.a and is left to Linux qualification here, not claimed as a local pass.
The status-index conflict retains both the newer integration evidence and the
repair entry. Canonical docs/graph are regenerated. Repository connectivity
check PASS after transient fetch pack-index warnings. A new immutable export
must pass the complete Linux suite and the combined memory/live controls
before the shared branches move. Earlier failed and interrupted runs remain.

## Combined gate and inspection interruption

Frozen `5c77040556608a9dea1ab446d1ef83ae9fe98d1d` passes the combined
300MiB truncate (1.8s), four original-deadline cases
(0.488/1.039/0.706/0.487s),72 background transactions, four real cgroup
budget controls, two scoped Memcheck controls, and the repaired stack gate.
The full serial suite reached `test-long` and then stopped in the K35
member-down test after713.345s: the four-second `du -sx` resource inspection
timed out. The last complete inventory was174166016 bytes, below6GiB;
this is not a demonstrated quota violation. systemd returned0 after the
requested stop, but the retained controller correctly reports
FAIL_OR_INCOMPLETE. Neither that exit nor passing earlier cases closes the
full gate. Raw output is `full-5c7704055/` under the remote evidence root.
Its remaining mount was positively matched by path, FUSE type, UID246111
and inactive owning unit, then unmounted normally; the retained
`checked-mount-cleanup.json` records exit0 and no remaining mount.

A separate local catalogue check found our six-test inspection regression
missing from the recipe. Commit `d15386894` adds it and its budget; the local
negative output is retained as `5c7704055-missing-guard-recipe.log` under
`/Users/mike/Documents/Codex/artifacts/four-timeouts-20261122/`.

Inspection now explicitly excludes child mount roots from proc mountinfo
before GNU du can stat them; `-x` alone still needs a device check. The
physical backing stores remain counted. Mount changes require a fresh scan,
malformed inventories refuse, and the same four-second deadline, three-attempt
bound and6GiB threshold remain. Ten deterministic regression tests PASS;
live verification of this inspection change is pending. The interrupted
run had no syscall trace, so this is a suspected blocking mechanism, not
proven attribution of that particular timeout.

Two new coordinator-reported soak errors remain OPEN: efs2 sparse seed72594
slot73 at1795369097.8434987 and efs1 namespace seed68769 slot42 at
1795369167.5631733. Both report errno5 after262144 written bytes at
`scripts/soak/workload.py:30`, the initial common fsync, before the profile
specific operations. Different profile signatures do not establish different
causes, and the common statement does not prove a shared cause. Exact source
is5a0ecccca; an isolated reproduction is NOTRUN. No active-soak service was
accessed or changed.

The next private integration also incorporates devel wave115
`620c46c37f0cb21aaaa39c6f842ff569ec81ca70`; its client reply-wait changes
require a new combined gate. The only textual merge conflict is additive
budget rows, all retained. The complete code gate uses the repository's
`scripts/make_test_summary.sh` with `EFS_TEST_TARGET=test-all`, eight test
slots and two build jobs, rather than a serial Make invocation. This is the
canonical catalogue runner: it records every command, continues past failures
and distinguishes NOTRUN. Its command set includes test and test-long; no
case or timeout is removed. The private unit remains limited to2GiB,200%CPU
and1200s, with the same guards. Exact entry point is
`scripts/evidence/cgroup-budget/combined-full.py SOURCE_PREFIX`. Any timeout,
missing command or unexpected skip keeps qualification incomplete.

The first mount-exclusion experiment onfd7589a0d FAILED: pausing the
positively identified private FUSE client made both plain du and the
background excluded-du inspection time out at4s. The guard stopped that
fixture; four background operations then reported ENOENT and no qualification
case ran. The foreground excluded-du receipt appeared after that stop and is
not an independent success. All data is retained in
`mountguard-integration-history/`; its final record reports no owned mounts.
This falsifies the proposed excluded-du mechanism. The replacement worker
walks directory FDs with no-follow opens, filters mount paths before stat,
counts allocated blocks and deduplicates hard links. The bounded parent still
requires a stable mount inventory, retries disappearance at most three times
and refuses any unknown error. Ten tests PASS, including a real file/hard-link/
symlink inventory whose mount-root stat is made to fail if attempted. Live
confirmation and the final full gate remain pending.

## Wave115 combined candidate

Exact immutable source `19d69036b` includes wave115, the reviewed cgroup
fix, SETTLE helper and corrected inspection worker. Build and native parser,
allocator, pressure notification, K136 capture, SETTLE semantics, frame and
catalogue checks PASS on fcstor013 (59.757s build/controller run).
The private mount test now demonstrates the intended distinction: a positively
identified paused client makes original du time out at4s, while the FD walker
returns10256384 bytes without accessing its mount. The background guard also
remains healthy; the client is resumed in finally and no unit is killed by the
guard. This verifies the harness mechanism, not attribution of the earlier
untraced K35 interruption.

Combined live controls PASS:300MiB truncate1.9s; original four cases
0.439/1.139/0.701/0.401s under their unchanged15/75/15/15s deadlines;
72/72 background transactions; client exit0 and no remaining mounts.
All four real cgroup budget controls and both scoped Memcheck controls PASS.
The canonical full catalogue is running separately; these controls do not
stand in for it. Raw files are `mountguard-19d69036b/`,
`wave115-memory-gates/`, `build-wave115-integration.log`, and
`full-19d69036b/` in the retained remote evidence root. Run
`python3 scripts/evidence/cgroup-budget/mountguard-live.py 19d69036b`
from the matching export with the documented lease; the memory control uses
`scripts/evidence/cgroup-budget/integration-memory.py` with the source/label
changed to19d69036b/wave115 and TMPDIR set to the owned root's tmp directory.
The exact executed control is also retained at
`/tmp/efs-four-timeouts-20261122/wave115-memory-gates.py`.

The first canonical-catalogue run on19d69036b FAILED before test execution:
90.768s, TOTAL0 FAIL1, no guard failure or residual mount. Its retained
`full-19d69036b/build.log` shows private FUSE3.16 headers but the system
FUSE3.10 library at the symlink-replay-client link, leaving
`fuse_loop_cfg_create` and companion symbols unresolved. The runner only
recognized `$EFS_FUSE_PREFIX/lib64/pkgconfig`; this fixture installs in lib.
The correction selects either private lib64 or lib and passes the matching
pkg-config, library search and rpath to both build and enumeration. Product
code is unchanged. An actual shell-entry-point regression with observable
make/pkg-config tools passes both layouts after the fix; against the pinned
old runner it fails on lib, showing `FUSE_LIBS=-L/system -lfuse3` and no
private pkg-config/library environment. The local negative and full corrected
runner outputs are retained as `fuse-layout-before-failure.log` and
`fuse-layout-runner-test.log` under the local artifact root. A fresh full
catalogue is still required, not an unchanged retry.

The first original-source initial-fsync replay returned successful payload and
sparse checks for seed72594/slot73 (0.092s), but the namespace child exited
before the transient-unit admission poll, so that controller ended incomplete.
56 background transactions passed, no guard failed and all mounts retired.
The first run remains `baseline-initial-fsync-repro/`. The diagnostic now
executes these short operations inside the already bounded controller cgroup,
checks its actual250MiB limit and retains the original45s subprocess timeout;
it does not infer failure from a successfully finished transient unit. A new
v2 output is required. Neither result establishes the original soak cause.

The cb1760465 run passed the previously failing private-FUSE link, then was
interrupted by inspection after146.833s. Three whole-walk retries each met a
different entry removed by concurrent reclaim; the retained receipt names
the ENOENT leaves. That worker formatted relative directory-FD leaf names
against the root, so its displayed paths do not establish the exact nested
ancestry. The corrected worker records the full lexical path. This is
INCOMPLETE, not a product-test failure or a quota
breach. No mount remained. All partial output stays in `full-cb1760465/` and
its source/TMPDIR; it will not be rerun in place.

The FD walker now records a readdir entry that is absent at its stat/open as
removed and continues visiting the remaining entries. It does not turn an
I/O, permission, missing-root or malformed-mount error into a count. The
receipt retains a removal count and up to32 exact path examples. This fixes
continuous-deletion starvation of whole-tree rescans; twelve deterministic
controls PASS, including forced deletion while all remaining blocks are
counted and refusal of inaccessible entries or missing roots. Mount changes
still require rescanning, within the unchanged4s/three-attempt bounds; the
6GiB threshold stays. Like du on a running workload, this is a live allocation
sample, not an atomic filesystem quota. Per-daemon quotas and filesystem
free-space floors remain separate guards. Fresh full qualification is owed.

The corrected initial-fsync diagnostic v2 on exact5a0ecccca completes both
reported seed/slot profiles in0.065s each, with56/56 background transactions,
no guard failure, client exit0 and no mounts. Its parent cgroup is verified
at250MiB and each operation keeps the original45s timeout. Verdict:
NOT REPRODUCED in this fresh loopback fixture; the long-running soak's errors
remain OPEN. The complete records are `baseline-initial-fsync-repro-v2/` in
the remote evidence root; reproduction uses the committed `initial-fsync.py`
with that label and the retained original-source binaries. No active-soak
service or store was inspected or changed.


The dc3d47c6e catalogue was interrupted at313.390s by mount-inventory churn,
not a size breach: three successful walks counted1,520,242,688,
1,533,296,640 and1,550,016,512 bytes, but private tests mounted or unmounted
between every before/after inventory. Seven commands had completed without
reported failures before the guard stopped the unit; no full summary exists
and no mount remained. The original receipt and partial logs remain in
`full-dc3d47c6e/`. This is INCOMPLETE; the catalogue is not qualified.

The collector now uses Linux openat2 RESOLVE_NO_XDEV|RESOLVE_BENEATH with
O_PATH|O_NOFOLLOW to pin each entry before fstat. It never traverses a child
mount, including a same-device bind mount, even when the mount list changes.
Directories are read relative to their pinned local inode; stale exclusion
names cannot hide newly unmounted backing data. Mount inventories are retained
as diagnostic context rather than requiring the entire namespace to be quiet.
Unsupported kernels, permission/I/O errors and missing roots still refuse;
the4s deadline, three retry ceiling and6GiB limit are unchanged. The sample
remains non-atomic, as before. This is Linux-only evidence tooling, not a
product I/O change. Fourteen controls PASS on fcstor013 kernel
5.14.0-687.39.1.el9_8.x86_64, including a real kernel crossing refusal at/proc,
stale-exclusion accounting and removed-entry/permission tests. On Mac, nine
portable controls pass and five Linux controls are explicitly skipped. Live
paused-FUSE proof and a fresh full catalogue remain required.


On b54446d55 the fresh Linux build and targeted gates PASS in57.649s. The
paused-FUSE control PASS: the positively identified owned client PID1496984
was stopped briefly; plain du timed out at4s, while the new collector returned
10,256,384 bytes without entering its mount. The client was resumed in the
finally path before workload admission. Combined live controls then PASS:
300MiB truncate1.8s; four original cases0.500/1.139/0.689/0.501s at unchanged
15/75/15/15s deadlines;72/72 background transactions; no guard errors, client
exit0 and no remaining mount. Retained raw evidence is
`mountguard-b54446d55/`, especially `mount-inspection-proof.json` and
`result.json`; build identity is in `mountsafe-integration-binaries.sha256`.
The canonical complete catalogue ran in fresh `full-b54446d55/`; its
subsequent guard stop is recorded below.
Canonical graph rebuild and13 navigation tests PASS; parser coverage gaps
remain. No shared merge or deployment has occurred.

Separately, the coordinator closed the original5a0ecccca first24h window at
2026-11-22T18:48:33.712553Z as COMPLETED_WITH_FAILURES_NOT_PASS:16 workload
failures (14flock EAGAIN and2initial-fsync EIO),18 completed coverage rounds
with3880PASS/84FAIL/50SKIP. All288 retained sampled guard observations were
within bounds; this does not prove unsampled intervals. Endpoint transaction
counts are bracketed between samples, not asserted exact; the later coverage
round is excluded. The raw boundary record is
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01/first-24h-outcome.json`,
SHA256 `708415a1ab46fabb964b01bb0dd8199cb1fd0b9d33b4d76b7b23360b0ea31ad8`.
That campaign keeps running unchanged. These private fixes/controls neither
qualify its revision nor close its timeout/fsync causes.


Closed receipt SHA256s: `full-dc3d47c6e/result.json`
`e38d60e5fe503a2e57814fc963fc297cb0357a6fffe145bbb4e2ef71545c5da6`;
`mountguard-b54446d55/result.json`
`6f57a491b59fcb4e088b94366960f7a8d00b11b52736e404a06c6ed4ea9a66c7`;
`mountguard-b54446d55/mount-inspection-proof.json`
`5f6988917ff003a52b53920f0446c0ce37e588dcd09c20d70b60ffaf1590474f`.


A later coordinator observation remains outside that closed window: efs1,
unlink_open seed72790/slot72, epoch1795373929.2049994,
signature0eb704ae88077881, errno5 at the same initial256KiB fsync on line30.
Reported guards remain PASS; the ongoing workload total is17 failures while
the first24h count stays16. The compact observation was added to
`sparse-fsync-observation-1795369097.json` in the local artifact root. Profile
names do not establish distinct causes here: none has reached its
profile-specific operations at the failing statement. The first two fresh
replays did not reproduce; no third replay or common-cause attribution is
claimed. The active soak is unchanged.


The b54446d55 full catalogue ended INCOMPLETE at684.396s when the collector
successfully measured6,463,565,824 allocated bytes, above the unchanged6GiB
limit.38 of817 commands had completed, with0 reported failures and0NOTRUN,
but there is no full summary: interrupted commands and the remainder are not
passing evidence. The guard stopped only its owned unit; the final receipt
reports no remaining mounts. No failed output or store was removed.

A post-stop, mount-free allocation census found case742 (E3 catch-up4)
3,886,157,824 bytes, case741 (E3 catch-up3)1,486,614,528 and case739
(K136 utimens lanes)820,580,352. These were concurrent active fixtures, not
an established leak in a completed test. The E3 source keeps acknowledged
payloads through all stop/restart rounds and final full verification, then
removes its fixture only on success. Deleting them mid-test would weaken the
oracle. The collector is now operating correctly; this failure is a capacity
limit, not another reason to suppress its result.

Pending qualification-plan choice: run the exact complete catalogue in
separately bounded batches with an explicit union/coverage manifest and
unchanged workloads/per-test deadlines, or reserve enough scratch for one
complete run. A partitioned result must be labelled as such and cannot claim
the original one-run wall time. No choice has been implemented, no limit has
been raised, and no shared branch has been merged. The original four timeout
causes and initial-fsync EIO causes remain OPEN.

Capacity-stop receipt SHA256: `full-b54446d55/result.json`
`849949ee3259ea6146922c468327f313ae009fb51b3485a32ab14e401124bc68`;
`full-b54446d55/last-store-inspection.json`
`baff9517fbd85d22ffeaee62127585530c65ba9b38208bf80d86e95b775b56f6`.
Checked retirement: unit inactive/MainPID0, no matching EFS/runner processes
in all-user process metadata and no owned mounts. The active Mac soak and
other agents' clusters were not touched.


The coordinator and user selected separately bounded batches. The committed
controller is [catalogue_batches.py](../../scripts/evidence/cgroup-budget/catalogue_batches.py);
its controls are [test_catalogue_batches.py](../../scripts/evidence/cgroup-budget/test_catalogue_batches.py).
It pins the existing b54446d55 Linux enumeration, all817 original zero-based
command IDs and their text hashes. It executes the unchanged canonical Python
scheduler from make_test_summary.sh in independent views/TMPDIRs, retaining
full output and return codes per ID. Batch planning follows recipe order,
limits a batch to96 commands/400 planning seconds and isolates each E3
catch-up case. Fast commands cost1 only for partitioning; scheduler budgets,
per-command timeouts and8 slots stay unchanged. Each batch keeps the1200s,
2GiB memory, two-CPU and6GiB scratch guards and1320s controller lifetime.

Dependency audit: test-bins already built shared prerequisites on the exact
candidate; five shell compile/run wrappers retain their temporary binaries
inside their own continued command. No command text is split. The original
runner itself isolates pooled commands in separate TMPDIRs and explicitly
supports serial recipe order as well as its reordered pool. The batch views
share the pinned build prerequisites, not runtime cluster fixtures. Exact
tracked-file Git blob hashes are checked before/after batches; successful
scratch can be pruned only after the unit is inactive, no owned mount remains
and same-user process/fd/cwd inspection finds no reference. Failed or uncertain
scratch stays. This does not prove the absence of hidden cross-command/order
dependencies: the interrupted one-run evidence remains, and batched coverage
will not count as uninterrupted gate-time or coexistence qualification.

The controller's aggregate requires every ID exactly once and complete batch
receipts; missing, duplicate, failed or limited commands cannot disappear into
a success count. SKIP/NOTRUN markers remain explicit. Five local controls PASS,
including the real canonical scheduler with duplicate command text, a failure,
a SKIP, missing/duplicate aggregate receipts and source mutation refusal.
Live batched qualification is NOTRUN until its retained plan is admitted.


The first Linux tooling control on fb493948b exposed a fixture assumption:
the remote account's shell startup adds missing-cargo-environment warnings to
captured output, so exact equality to just `failed\n` was wrong. The original
failed control remains in the local transfer transcript and staged tooling.
The control now checks the requested final line and the digest of the entire
retained output; it neither filters startup output nor changes command exit
handling. No catalogue batch ran before this control was corrected.


Batch0 executes IDs0–95:96PASS,0FAIL,0NOTRUN in19s. Its original receipt
refuses closure because two same-user processes could not be inspected, so
scratch was retained and no next batch started. Both recorded PIDs had exited
by the follow-up. A same-observation diagnostic showed protected sd-pam and
sshd-session helpers outside the test unit produce this refusal too. The
checker now records only these exact command/comm plus kernel-cgroup
combinations as external connection helpers; unknown processes, matching
fixture paths and test-unit processes still block cleanup. An audit found no
catalogued test moving tasks into another cgroup (the matching tests contain
negative mocked assertions, not launches). Nothing signals those helpers.

Closure is rechecked separately and appended with the hash of the original
receipt. It can complete ownership verification only if every original
command already succeeded and no resource guard failed; it never replaces
an execution failure or reruns a command. Original refused receipts and their
scratch remain. Seven controls cover the helper classification and ensure a
closure follow-up cannot override a test failure or guard failure.


Batch1 executes IDs96–191:96 commands,0FAIL and1NOTRUN (readindex-pair's
independent ASan/LSan probe reports the host refuses LeakSanitizer thread
attachment). Its functional controls still run, but that is not a passing
leak gate. The canonical runner exits3/INCOMPLETE. The ownership checker
initially mistook systemd's failed state for a live unit despite MainPID0,
no mounts and no fixture-referencing processes. It now accepts inactive or
failed only with MainPID0 and an empty/removed owned cgroup; active,
deactivating, populated or unknown states refuse. This permits continuing
the remaining catalogue after a closed failure; it does not change the
NOTRUN verdict or prune unsuccessful scratch. Eight tooling controls cover
this distinction. Original receipts remain unchanged.


Batch6 completes IDs576–657 with82PASS and no guard failure, but its first
closure scan sees a protected SSH helper during its title transition:
`sshd-session: erbmi1` before the `@notty` suffix. The helper classifier now
accepts either exact title for the UID's actual account only, still requiring
the external session cgroup and no fixture reference. Unknown users, extra
arguments and owned test cgroups are refused by controls. This is a login
helper lifecycle correction, not a test-result change; the original closure
refusal and scratch stay, and closure is appended separately before resume.


The retained plan has28 batches covering IDs0–816 exactly once; catalogue
SHA256 is `7fad2da693f6990eaa075786272ddb1f1c940ef6ce20f65045ba4b953fae4384`.
Tracked source verification covers3913 Git blobs against full commit
`b54446d5555702aa8880ca999c0ac0582b4206bc`. At the first long-batch admission, IDs0–657 have completed with
no test failure. Six commands retain limits: ID120 readindex-pair,466
host-outbox and484 KV-key-prefix report the independent LSan attachment
refusal;232 external cluster-stop scripts,233 RDMA Memcheck headers and237
the hardware-specific RDMA lane are canonical host limits. Functional controls
inside those commands are not substitutes for the omitted instrumentation or
hardware gate. Batches0,1,6 retain original closure refusals and hashed
follow-up receipts; completed commands were not rerun. Successful closed
batches2–3 have PRUNED.txt receipts; batches4–5 retain their instrumentation-limited scratch, as do unsuccessful/uncertain batches.
Eight local and Linux tooling controls PASS. Remaining live batches are RUNNING.

The repair branch `6ca43e2bc` is not an ancestor of this integration tree: it
contains additional pressure-admission and diagnostic work. Its eventual merge
is a separate combined-tree validation step; this pinned catalogue does not
qualify that combination. Devel `620c46c37` is an ancestor. No shared branch
has moved during this qualification.

## Closed batched catalogue — 2026-11-22

Pinned product/test source `b54446d5555702aa8880ca999c0ac0582b4206bc`,
unchanged across all28 batches. The canonical817-command catalogue ran exactly
once with no omitted or duplicated IDs. Verdict **FAIL/INCOMPLETE**:806 PASS,
9 NOTRUN,2 FAIL. This is separately bounded functional evidence, not an
uninterrupted `make test-all` PASS or timing qualification. Native scheduler
assertions, command deadlines,2CPU/2GiB/6GiB limits and fixture sizes stayed
unchanged. Controllers used the tooling revisions recorded per batch; the final
one is `cae319f64`. The8 tooling controls passed locally and on Linux.

The failures are ID805 `tests/test_session_latch_tsan.py` and ID815
`tests/test_apply_ring.py`: the linker cannot find
`/usr/lib64/libtsan.so.0.0.0`. Their native checks passed (session latch:
156692222 checks,200 rounds,zero regressions/unfenced; apply ring:46333287
concurrent copies,zero torn copies). Neither native result substitutes for
TSan. Read-only host inspection confirms `libtsan` is not installed, GCC11.5's
linker script refers to the absent runtime, and clang is absent. No test was
changed to skip or pass this failure.

NOTRUN: IDs120 readindex-pair,466 host-outbox,484 KV-key-prefix,773 Raft-ACK-window
and813 stage-evict-LRU independently report LSan thread-attachment refusal;
798 sanitizer-gate cannot run its real TSan/ASan fixtures;232 needs the external
cluster stop/remount scripts,233 lacks `valgrind/memcheck.h`, and237 leaves the
RDMA hardware lane unrun. The host retains `ptrace_scope=2`; no security setting
was changed. Functional subchecks are not instrumentation acceptance.

Four passing commands exceeded catalogue timing budgets: txn-retire10.2s/10s,
D39 model shards0,1,2 respectively56.3s/45s,32.0s/25s,10.8s/10s. They did not
hit the scheduler's failure deadlines. These overruns remain open timing evidence;
no unchanged repeat or budget increase was used to hide them.

The previously space-conflicting E3 catch-up tests pass separately:3 nodes159s,
4 nodes186s,5 nodes212s. All28 unit/process/mount closures are proven, including
the immutable follow-ups for original closure refusals. Every command-log hash
was independently checked after completion. Successful scratch has PRUNED.txt
receipts; batches0,1,4,5,6,25,27 retain scratch with refusal/incomplete/failure
evidence. The earlier uninterrupted38-command capacity stop remains unchanged.

Raw evidence on fcstor013:
`/home/erbmi1/efs-artifacts/four-timeouts-20261122/batches-b54446d55-9d92be18e/`.
`aggregate.json` SHA256
`ee8616d5e22a783fdfec184b64069a1b1230d55dc5862eeae360bc5f1014e338`;
`plan.json` SHA256
`bb2679f5e75f5d3f3146b3f131de847bc09e0ce4c9d8a8341aa8f162e933ccaf`.
The committed batch controller's `prepare`, `batch` and `summarize` commands
above reproduce the partition and checks. Host prerequisites must be supplied
for the outstanding gates; no full-suite or release acceptance is claimed.
Integration remains held pending that disposition. The repair merge also has
real code/test conflicts and requires separate combined-tree validation.

## Sanitizer follow-up and remaining-gate handoff

**Targeted TSan PASS; overall qualification still INCOMPLETE.** After the user
reported runtime installation, read-only inventory found `libtsan-11.5.0-17.el9_9`
on fcstor003–013, node9900, node9901 and fstor007. fcstor014 refused SSH host-key
verification; no bypass was attempted. The fcstor hosts retain `ptrace_scope=2`.
Node9900,node9901,fstor007 have0 but active EFS/test workloads. They were not
used for tests. Automated approval rejected a small node9901 probe because of
possible impact on the existing workload; it never ran. No security settings,
foreign processes, mounts, cluster stores or active soak were changed.

A clean threaded runtime probe on fcstor004 passed TSan; the ASan/LSan probe
compiled but exited1 with a LeakSanitizer fatal startup error. This probe is a
prerequisite check, not an EFS gate. Raw probe logs remain in
`/tmp/efs-sanitizer-preflight-20261122-b544/` on fcstor004. No identical failed
LSan gates were rerun merely to seek a pass.

The two original FAIL commands were rerun once on the unchanged
`b54446d5555702aa8880ca999c0ac0582b4206bc` export on fcstor004, after the
runtime prerequisite changed. No EFS/test workload was observed at admission.
The user unit retained2GiB/2CPU,1200s outer lifetime; commands retained900s
scheduler deadline and their own internal bounds. Export plus scratch was
19,619,584 bytes, below6GiB. These tests start no daemon, mount or network
listener. Exact commands, in the pinned export, with an owned `TMPDIR` and
`PYTHONDONTWRITEBYTECODE=1`:

```sh
python3 tests/test_session_latch_tsan.py
python3 tests/test_apply_ring.py
```

Session latch PASS in0.817s:200 native rounds with146267748 checks and60 TSan
rounds with214052 checks,zero regressions or unfenced results; deliberate
plain-store race detected. Apply ring PASS in1.317s:33784882 native concurrent
copies,zero torn copies; reader/term/wraparound/lock-fallback assertions pass;
TSan finds no atomic-payload race and detects the deliberate plain-field race.
TSan does not model the ring fences, so the native torn-record stress remains
the ordering check. Both commands are below their5s catalogue budgets on this
run; this does not erase the unrelated four prior overruns.

Exact archive SHA256
`ffad59c0df40de43de34dc4f38c1f9c6b34cde447effb3cc57d3fed3395fde36`.
Every exported src/include/tests/scripts file was compared by SHA256 with the
local pinned Git archive; the source manifest was unchanged after tests.
Manifest SHA256
`3f8114deb2bafb61da68ac0d84f6d0a9f58636ca64945955230dfa599dd264ab`.
Raw logs,source manifest,result and closure receipt:
`fcstor004:/home/erbmi1/efs-artifacts/four-timeouts-20261122/tsan-fcstor004-b54446d55/`.
`result.json` SHA256
`5c96e2ccc4483ae104b4fbcf31fb75f6926a721eeb8cea9d636d344321905ed9`.
The owned test unit is inactive/MainPID0 with no fixture mounts or observed
path-referencing workload. Original fcstor013 failures and aggregate are untouched.
The small pinned fcstor004 export remains staged for the pending follow-up.

Remaining actions (no merge/deployment acceptance):

| Gate | Required next action |
|---|---|
| IDs120,466,484,773,813 | On an administrator-prepared attachment-capable isolated host, run `tests/test_readindex_pair.py`, `test_host_outbox.py`, `test_kv_key_prefix.py`, `test_raft_ack_window.py`, `test_stage_evict_lru.py`, each with `python3`, from the same pinned source. Require real sanitizer checks and negative controls, not exit0 containing NOTRUN. |
| ID798 | Run `python3 tests/test_sanitizer_gate.py` on that host; require both real TSan and ASan/UBSan/leak fixtures. Its classification self-test alone does not close the gate. |
| ID232 | Supply the approved external cluster stop/remount scripts and isolated host plan before `python3 tests/test_cluster_stop.py`. |
| ID233 | Supply `valgrind/memcheck.h` and prerequisites before `python3 tests/test_rdma_memcheck.py`. |
| ID237 | Plan the actual RDMA hardware lane; `test_qualify_rdma_live.py` self-tests are not the hardware result. |
| Timing | Preserve txn-retire and three D39 model shard overruns as separate timing evidence; no functional failure was established by those overruns. |
| Integration | Hold shared merges. Repair `6ca43e2bc` has real code/test conflicts with this integration, including client write paths; resolve and validate a separate combined tree before any claim about that combination. |

The exact817-command baseline remains806 PASS/9 NOTRUN/2 FAIL. The later two
TSan passes close those specific missing-runtime follow-ups; they do not rewrite
the baseline or turn the nine remaining limitations into a full-suite PASS.
The original four timeout causes and initial-fsync EIO attribution remain OPEN.

## Prepared-host LSan qualification — 2026-11-22

**All six remaining sanitizer commands PASS on fcstor004.** Administrator
preparation changed its observed `ptrace_scope` from2 to0; this session made
no host-security change. The first recheck's process filter had a shell quoting
error (retained); a corrected all-user process inventory then showed no EFS/test
workload before admission. A fresh clean ASan/LSan probe compiled and exited0,
unlike the preserved earlier startup failure.

The same pinned source/archive/manifest described above was reused, without
product or test edits. New output directory, new owned TMPDIR and user unit:
`efs-lsan-targeted-b54446d55-20261122`,2CPU/2GiB,1200s unit lifetime,900s command
bounds plus unchanged test-internal deadlines. The source manifest again matched
the pinned Git archive and was unchanged after testing. Six exact commands:

```sh
python3 tests/test_readindex_pair.py
python3 tests/test_host_outbox.py
python3 tests/test_kv_key_prefix.py
python3 tests/test_raft_ack_window.py
python3 tests/test_stage_evict_lru.py
python3 tests/test_sanitizer_gate.py
```

All exited0 with real sanitizer execution and no NOTRUN marker. Durations:
0.516,0.617,0.266,13.281,1.718,1.718s respectively; unit18.321s.
ReadIndex/outbox ASan/UBSan paths pass; prefix and stage-LRU native and sanitized
executions pass; Raft ACK-window real invariants and sanitizer execution pass.
The sanitizer-gate self-test ran actual clean TSan and ASan fixtures, detected
the deliberate data race, heap overflow, signed overflow and memory leak,
and retained its failing-test/empty-selection/refusal controls. An expected
negative-fixture FAIL is a successful oracle check, not a product failure.

Raw logs/source manifest/result/closure:
`fcstor004:/home/erbmi1/efs-artifacts/four-timeouts-20261122/lsan-fcstor004-b54446d55/`.
`result.json` SHA256
`2003bf6a850d8d5e7b3e1e5f72009708ca70acb566448c1165135bc20c2edc38`.
All six output hashes were checked. The unit is inactive/MainPID0, with no
fixture mounts or observed path-referencing workload. No daemon, port or mount
was started by these microtests. The earlier probe and catalogue failures stay.

This supersedes the pending sanitizer actions in the preceding handoff, not
the historical verdicts. Combining distinct same-source observations gives
814 command IDs with passing evidence and3 external/hardware NOTRUN IDs232,
233,237. It is not a new817-command single-run PASS. Remaining gates are the
external cluster-stop scripts, RDMA Memcheck headers/prerequisites and actual
RDMA hardware lane; four original timing overruns remain separate. Shared
merges/deployment stay held, the repair-tree conflicts still need validation,
and the original timeout/fsync investigations remain OPEN.


## Latest devel reconciliation and VM build — 2026-11-22

**PASS, affected gates only; not a new full-suite or soak acceptance.** Source
`08f70f62955a95ab5f14741da3462d860d71c45a` merges reviewed integration
`ab8652d52` into wave116 devel `d5dc27c0f`. No Stage3 or full-client diagnostic
changes are included. Cgroup budget and SETTLE helper bodies match the reviewed
integration; APPEND_HOLDERS remains from wave116.

On isolated Linux VM **efs3 (192.168.2.13)**, GCC15.0.1, normal optimized
binaries built with `make -j1 efsd efs-fuse efs-mgmt tests/test_buf_memory_limit
 tests/test_bufpool` in44.37s (600s bound). Each binary reports the full source
identity above. The unit enforced2CPU,512MiB RAM,zero swap,1200s lifetime,
6GiB scratch inspection. No cluster, FUSE fixture, transport or I/O workload ran.
Memory hit the limit but retained samples report zero OOM/OOM-kill events.

The first launcher failed before building because it parsed the TSV header as
an integer. Its log is retained. Corrected attempt2 completed: build and three
version checks PASS, ten affected tests PASS, stack-frame test FAIL in24.02s.
The failure was an existing compiler-name mismatch: GCC15 emits
`host_gc_expiry_pass` (20800bytes), whereas the table named its GCC11
`.part.0` clone (21008measured,22528limit). The product function is identical
to devel. The correction maps only terminal numeric `.part.N` clones to their
base owner with exact-name precedence; all numeric limits stay unchanged.
Boundary controls reject22529bytes, unknown owners and lookalike names.

A separate fresh-source follow-up passed in22.946s under the original30s test
budget and same resource bounds: all six translation units satisfy their
limits and both oversized-stack mutants are rejected. The other ten tests
were `test_put_ticket_settle_apply.py`, `test_put_ticket_batch.py`,
`test_put_ticket_rpc.py`, `test_apply_unsupported.py`, `test_submit_unknown_tag.py`,
`test_session_combined_group.py`, `test_append_reserve_budget.py`,
`test_cgroup_store_inspection.py`, `test_buf_memory_limit`, `test_bufpool`.
The first aggregate remains FAIL; the corrected follow-up supplies scoped
passing evidence, not a rewritten aggregate.

Reproduction controller: [latest-devel-build.py](../../scripts/evidence/cgroup-budget/latest-devel-build.py).
Export its pinned commit with `git archive` over AGENTS.md,Makefile,src,include,
tests,scripts,deps to `source.tar` under its named evidence root. The controller
checks the recorded archive SHA and resource limits and refuses existing
attempt2 output. Run it as an isolated systemd unit with `MemoryMax=512M`,
`MemorySwapMax=0`, `CPUQuota=200%`, `RuntimeMaxSec=1200`, user admin.
For the corrected gate, extract the same archive into a fresh `stack-followup`
directory, replace only `tests/test_txn_stack_frames.py` with this committed
version, then run `timeout -k 2s 30s python3 tests/test_txn_stack_frames.py` there,
with `CC` set to attempt2's serial compiler wrapper. This serializes compiler
children without changing compiler flags or the test deadline.

Raw evidence stays at
`efs3:/data1/efs/evidence/devel-soak-build-20261122/`, including both controllers,
attempt2 logs/results/manifest/guard, original source archive and the corrected
follow-up. Build trees are temporarily retained for the coordinator's soak
handoff; no live stores were created. Normal binaries are staged separately
in `verified-binaries/` with SHA256SUMS. After handoff, remove only these owned
build trees and record pruning; preserve failure logs and manifests.

Useful SHA256s:
- attempt2/results.json: `eb256b05c0e3268cdf8775f296b928bfd53e5a4fd0ffcfdb607fb926f343a7cd`
- attempt2/manifest.json: `9ea5d8cdd115726a1ff2d70c6aa0aa04da65dab471aba942822cde67cef09c58`
- stack-followup.log: `cd99b62538d92ccff57e0b40571cf54ba96de2ac271cebda48de1bfb8832b3f7`
- efsd: `73819a0a620ceb148f246aa220f76242a84a20aa55beffb3ab3ffd9b96e40b8a`
- efs-fuse: `ded4b35f8e356a60bc7c3085ecc26f5f3bd3674a5268b47792f979f661a23824`
- efs-mgmt: `14b22af11c446a4a68069158cd550cbcb10357250a044b7fc9d9d6577c8f6aa7`

Local docs checks and canonical graph validation also PASS. Earlier814-ID
same-source evidence and its3NOTRUN/four timing-overrun limits remain as
recorded above; they are not a latest-develop full-suite result. Original soak
timeouts, attributes EAGAIN and initial fsync EIO remain unresolved. The
coordinator owns deployment and the new24h soak, neither claimed here.

Deployment handoff cleanup: efs3 latest-devel build bulk was subsequently pruned after verified owned-unit, all-user process/file-descriptor and mount-namespace closure checks. Compact failed/successful logs, manifests, guards and PRUNED receipts remain; see [fresh VM deployment](devel-24h-redeployment-20261122.md). The active soak was untouched.

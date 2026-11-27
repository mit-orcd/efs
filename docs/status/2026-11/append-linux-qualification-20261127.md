# Append prepared admission — Linux qualification

Verdict: **PASS for the scoped append qualification; declared host limits remain NOTRUN.**

Current runtime source is `65615f71e15302ee28f44701b42d3c567b09df3e`;
archive SHA-256 `d9c088b0f7c1f1bd57ffdaaf47d728a002f2da3998d6df47c3b8dd6834b5bcee`.
Integration `300dca8c5` additionally merges devel `e712d5127` documentation;
`src`, `include`, `tests`, `Makefile` and `scripts` are byte-identical to the
qualified source. This does not relabel historical runs as testing that merge.
The subsequent G/H merge adds two independent test commands and private capture
tooling; its delta is validated separately and is not included in the historical
885-command run. Product source and public headers remain unchanged.
Latest devel `c7c9c25e2c8d2d99d8d9b20d8dee025afbe2f112` contributes
release-gate documentation and the standalone S6 port reproduction wrapper.
It changes no product code, public headers, Makefile or tests; no native
result is relabeled as having tested that later documentation integration.

| Gate on current runtime source | Verdict and evidence |
| --- | --- |
| fstor007 normal/fault builds and fault fixture | PASS; g7-build and g7-fixture-build |
| Post-build append controls | PASS, 35 commands, zero skips; g7-postbuild |
| Full native, fstor007 | COMPLETE, 885 commands, FAIL 0, OVERBUDGET 0, NOTRUN 3 declared host limits; review-two-job-full |
| Isolated CRC32 and rename-open diagnostics | PASS, three repetitions each; original g7 attempt remains INCOMPLETE |
| Mounted prefix/EOF, remount, concurrency and peer truncate | PASS; g7-append-mounted |
| Short-copy and pre-reservation copy refusal | PASS; g7-append-copy |
| Pressure release and expiry | PASS; g7-append-release and g7-append-deadline |
| Four-writer, step-down and lost-reservation failover | PASS, all three; g7-failover |
| Declared Stage 2 loopback-3 | PASS, all eight requested gates; g7-stage2; three members on one host, not distributed topology |
| Second native host, node9901 | COMPLETE, 885 commands, FAIL 0, OVERBUDGET 0, NOTRUN 3 declared host limits; g7-full |
| Additive G/H integration controls on 5a21dcca9 | PASS, two commands / 25 tests, under unchanged 30-second budgets |
| Third-host broad and focused sanitizers | PASS on intel1: 86 ASan/UBSan, 72 TSan, 14 focused checks; prior-source results below remain historical |
| Final merge and bulk cleanup | COMPLETE; qualified integration 085160d35 merged into devel; cleanup receipts below |

Current receipts are under
`fstor007:~/efs-artifacts/append-final-20261127-fstor007/g7-*`.
Every passing stage above closed with no remaining processes or mounts and
no accounting failures. The original g7 native attempt also closed empty with no accounting failures,
but remains INCOMPLETE. The later two-job attempt completes the fstor007 gate.

### Separate Stage 3 release gates

Append qualification does not complete all of Stage 3. The original physical
32-writer ENOMEM/EIO cause and crash-safe unused-tail reclamation remain open.
[J K13 Linux correctness](p3j-linux-live-20261127.md) and
[J K14 correctness](p3j-k14-live-20261127.md) are scoped passes on their own
bc6c8c0bc and 71649d624 sources. K13 crash capture remains incomplete; all
three K14 workload captures overflowed and were correctly refused. Frozen P1,
private optimization A/B, full affected Stage 2/Stage 3 and performance
acceptance remain NOTRUN. [G/H integration](stage3-gh-devel-integration-20261127.md)
passes its bounded capture validation on its recorded source; its remaining
performance, topology and failure-path gates are not promoted by this merge.
No soak restart or push is part of this qualification.

### Historical qualification and original failures

The sections below retain their original source identities and verdicts.
References to a final source within a historical attempt mean that attempt's
source, not the current integration. Corrected reruns do not erase failures.

The private integration starts at devel `19bdc27db5ad9fa86ecfce9b14e4d32cb517590d`.
It preserves K170 nonappend refusal and the devel latch/reclaim corrections.
The prepared-admission product change is selected from `8c4b69553a6bec8365e1e943553a1a9f2bee2a3d`;
the earlier provisional prefix protocol is excluded. Only its independent
ordering counterexample script was retained. The baseline reproducer remains
for `6c96f5458edc76b091ee23ce626094c4b10588c2`.

The original node9901 qualification source was `258efeeb477f128a374146af14805d335b4fb23a`.
Focused results below passed again on that source in `round4` and `round4-final`.
Coordinator-only commits `57cd24eaa` and `7c4a12fac` isolate and shorten scratch paths;
product, include, tests and Makefile bytes remain those of the tested source.
The original physical EIO investigation and crash-safe unused-tail reclamation
are not closed by this work. Final integration is authorized but not yet complete; no push or soak restart.

## Defects found and corrected

1. The integrated prepared fixture expected `write_accept_begin` to return -1.
   Current K170 deliberately returns -EAGAIN. Corrected the fixture expectation;
   preserved the initial assertion failure.
2. `host_append_extent` rejected a cold metadata owner without a local data-export
   object, returning EFS_ERR_INVAL and causing mounted K129 initial writes to
   return EIO. The retained reproduction logged `append_rsv ... rc=-5`.
   Commit `4a39414ef` uses the same default geometry as GETCHUNKS and lane
   bootstrap for the single formatted default export. Its source-bound control
   covers a cold owner and still rejects an unrepresentable extent.
3. Prepared admission mislabeled a final foreign-OPEN refusal as local EAGAIN
   after fencing/releasing its probe identity. The mounted dead-appender gate
   requires the existing EIO behavior. Commit `1006d3f30` excludes a foreign
   refusal from the no-reservation/local-admission EAGAIN path. A new extracted
   reserve-loop regression fails before the fix and passes afterward.

4. Prepared admission retained an empty publication-unit row and span after a
   small append or pre-reservation allocation failure. Commit `258efeeb4`
   counts prepared-stage references under the unit mutex and removes an empty
   row only after the final stage releases it. A regression fails before the
   fix and verifies both allocation refusal and two stages sharing one row.
   Pending publication spans remain owned by the existing publication path.

The original 35-command runner hid successful stdout, including mounted SKIPs
before binaries existed. Its pre-build zero exit codes are not mounted proof.
The runner now exposes stdout and makes SKIP/NOTRUN produce INCOMPLETE. The final
post-build run executed all 35 with zero skips. Two infrastructure failures are
also retained: a missing tests/faults/efsd prerequisite and reuse of an earlier
failed systemd unit name. Neither was a product PASS; both had empty closure.

## Environment and containment

node9901, Linux x86-64 5.14.0-503.38.1.el9_5, GCC 11.5.0 (Red Hat 11.5.0-14),
two AMD EPYC 9474F 48-core sockets / 192 logical CPUs; private libfuse under
/data1/efs/deps/libfuse. fstor007 had a foreign six-member IOR run and node9900
had a foreign S6 workload; neither was touched. node9901 was admitted last,
with three quiet observations and load around 2. Its protected live orcd-mini
cluster remained unchanged. All qualification processes ran as erbmi1.

Private native scratch: /tmp/efs-append-q26. Evidence:
~/efs-artifacts/append-q26-node9901. CPU affinity 0–3 verified inside workers;
cpu.max unavailable. Actual memory.max=8589934592; pids.max=256 for builds and
fixtures, 2048 for runtime lanes. MemorySwapMax=0. Every service has finite
RuntimeMaxSec and KillMode=control-group. No test deadline was widened.

The unchanged qualified disk_measure.py scans all owned scratch plus the
entire retained evidence root every three seconds, with a 15-second scan
ceiling and at most three whole-scan attempts only for RETRY_MISSING.
Aggregate allocated-block cap 20 GiB; free floor 5 GiB, admission 10 GiB.
Both native and evidence backing filesystems had more than 10 GiB free.
Mount views are excluded using the scanner's kernel-enforced checks. Across
retained successful samples, peak owned allocation was 15,052,537,856 bytes
and the slowest scan was 3.825s; the three missing-file scans are separately
recorded as a failed accounting gate, not successful samples.

## Passing focused results on the tested source

- Separate full normal and EFS_FAULTS=1 builds; fault test-daemon prerequisite.
- All 35 candidate commands, zero skipped. Includes real K129 idle/dead,
  K137 shared/foreign and K142 ordering checks after binaries exist.
- Prepared cache/admission, reserve ordering, owner extent and acceptance gate
  under GCC ASan+UBSan and TSan.
- Two real mounts, three TCP members, 4 GiB quotas: preserved 131069-byte prefix
  with cross-chunk appends (EOF 262160), peer truncate followed by append
  (EOF 114), 8 writers across two mounts, all 256 unique 4096-byte records
  exactly once; warm and fresh-client remount readbacks.
- Qualification-only LD_PRELOAD shim at real fuse_buf_copy: 32-byte request
  copies/accepts 16 bytes; a separate copy returns ENOMEM before reservation.
  Subsequent appends leave exactly 120 bytes, no unused tail, on both mounts
  and after remount. Product binaries unchanged; shim hash is recorded.
- Charged-drain O_APPEND cases reuse the qualified K170 lifecycle and assertions:
  16 writers ×16×2 MiB, hard/drain/slab=256/64/32 MiB. Release observed about
  0.813 s after writer launch, 1848 bodies held/released, complete payloads
  verified after remount. Deadline case: 2480 bodies held/released, all 16 writers EAGAIN, same-inode
  product-expiry logs, a nonempty acknowledged prefix (1048528 bytes), recovery
  fsync/close and exact prefixes/EOF after remount. No natural-cause or malloc
  failure inference is made from the charged-drain hook.

Focused stages and Stage2 closed with empty cgroups/mounts and no guard failure.
The broad native guard stop and manual mount cleanup are recorded separately
below. Broad sanitizer verdicts and final bulk pruning are recorded below.

## Superseded run closure

Round3 broader native suite was intentionally stopped after the lifetime defect
was found. It is INCOMPLETE, not PASS; its broad sanitizer stages were not run.
The owned service was stopped, two disconnected case-795 FUSE mounts explicitly
unmounted, and empty process/mount closure checked. Text receipts were preserved
under `~/efs-artifacts/append-q26-node9901/retained-superseded`; six completed
superseded source/build trees were pruned with `~/bin/edelete --force --delete`.
See `PRUNED.txt` there. The corrected round4 starts afresh.

Final-source failover: W52 20000 records / four writers PASS (189.14s),
step-down 8000 records / four writers PASS (129.62s), injected lost reservations
2000 records / four writers plus peer writer PASS (33.98s), exactly four
expected holes and no extra holes. Native/fresh-client remount checks included.

Final-source setup failures retained: `round4/append-release` refused an old
scratch path before launch; `round4-rest` could not create the safe-stop control
socket with a long fixture path; `round4-tail` refused a port still unavailable
from the preceding attempt. All closed empty; `round4-final` with short unique
paths passed both pressure cases (15.16s, 35.28s). No product bytes changed for
these retries and no deadline was increased.

Stage2: identity PASS; topology NOTRUN because three members on one loopback
host are outside the declared matrix shapes (regression evidence only).
Stage2 finished with eight PASS, zero FAIL, one NOTRUN in 107.07s.
Its cgroup and mounts closed empty; broad suites run separately because the
nonpassing topology verdict stops the sequential coordinator.

## Build identities (SHA-256)


round4/normal-binaries.json

| Binary | SHA-256 |
| --- | --- |
| efsd | `4b24d83ce4f0524416bbe1096fc09f1223fcd708e4ca394c2eb330e46f889e8c` |
| efs-fuse | `d8d16f87bac1a40966dedc83292741cf5de5757bd90ed410e5d5bd3caa2041c7` |
| efs-mgmt | `2d2beda90d9b24f1cd5fadf910c33178b7bfc8e40269266f01f436235ad4a228` |

round4/fault-binaries.json

| Binary | SHA-256 |
| --- | --- |
| efsd | `15208f0a1c4c6a2c0a4c8a8d64dd910aeecbddc8b066511284f2717dff35a561` |
| efs-fuse | `650e78607f69f12609b17a4966fbff1c2dcd5a0fb02503029ff634b1f08ae864` |
| efs-mgmt | `244fce9e90d5c86cbe605d61a6a4232deaf3448ed8793386ad0222d6fc12727a` |

## Reproduction

Start from source `258efeeb477f128a374146af14805d335b4fb23a`; use the coordinator
from `7c4a12fac` for short isolated scratch names. Prepare fresh `normal` and
`fault` archives under an admitted private native root. Set `OWNER` to
`efs-append-linux-qualification-20261126` and `SOURCE` to the full source ID.
The coordinator records exact commands, build hashes, containment, disk scans,
and closure. Its external output root is intentionally restricted to the
owned `~/efs-artifacts/append-q26-node9901` tree. Run one stage at a time:

```sh
python3 /tmp/efs-append-q26/retry-controller.py supervise \
  --root /tmp/efs-append-q26 \
  --out "$HOME/efs-artifacts/append-q26-node9901/NEW-ATTEMPT" \
  --source 258efeeb477f128a374146af14805d335b4fb23a --stage STAGE
```

Stages: `build fixture-build postbuild-retry append-mounted append-copy
focused-san extra-san append-release append-deadline failover stage2 full
asan tsan`. Stop on a nonzero stage, retain its verdict, inspect closure and
its cause before resuming independent gates with a fresh output directory.
Never reuse a raw output directory. Source/build trees, stores and payloads
are disposable only after owned cgroups and mounts are empty. Preserve text
logs/results outside Git and record bulk deletion in `PRUNED.txt`.

Local baseline comparison: `scripts/evidence/append-tail/repro.py` against the
frozen baseline (see [baseline evidence](append-reservation-tail-20261125.md));
`check_baseline.py FROZEN_BASELINE_CHECKOUT` verified six failing cases and
two successful controls locally. The source-bound ordering probe and four deliberate
mutations run in `check_candidate.py`. Graph rebuild and all 13 graph tests
passed after the product fix; graph coverage warnings are not runtime proof.

## Original broad native blocker

`round4-broad` is **INCOMPLETE**. Its last progress marker was 8/873 commands,
zero failures and zero NOTRUN at that point; this is not a suite verdict.
The unchanged disk scanner returned `RETRY_MISSING` on three whole scans while
case-798's native store files disappeared during cleanup. The guard exhausted
its three-attempt limit and stopped the owned service. No cap, scanner timeout,
retry count or test budget was relaxed. Raw `guard-retries.jsonl` and
`full-closure.json` retain the exact missing paths and timestamps.
Two disconnected case-795 FUSE mounts were then explicitly unmounted; empty
cgroup/mount closure is recorded in `manual-closure.txt`. Text logs and progress
were copied to `round4-broad/retained` before disposable scratch was pruned.
The independent broad ASan/UBSan and TSan lanes passed under `round4-san`.

The required wave gates on both fstor007 and node9900 have not passed on this
source. node9900 still had a foreign S6 decoder workload on the last check;
fstor007 became idle later, but no second workload was launched against the
shared four-CPU allocation. This node9901 loopback regression qualification
cannot substitute for those merge gates or the declared topology gate (the supported loopback shape is clarified below).

## Broad sanitizers and final disposition

- ASan+UBSan: **PASS, 86 run, zero failed**, 512s test sequence; complete command
  including build 674.88s. Log SHA-256
  `e81e4882fae4d8ba5ebdd1a94d25f106e5ef3ed4c0eb37b9916c812829655d7e`.
- TSan: **PASS, 72 run, zero failed**, 801s test sequence; complete command
  including build 857.05s. Log SHA-256
  `ceac3efc43ba87d4668428e3e2d1afe0bb97355f17c2d52b7a65f7a86a0a4795`.
- Both sanitizer closures have no remaining processes, mounts or guard failures.
  Sanitized binary hashes are in `round4-san/{asan,tsan}-binaries.json`; complete
  compiler/build logs and per-entry sanitizer reports remain external.
- All 14 focused ASan/UBSan/TSan logs were also scanned for nonfatal sanitizer
  diagnostics: zero matches (`round4/focused-sanitizer-log-audit.json`).

**Not merge-ready.** The broad native gate is INCOMPLETE due to the accounting
blocker above. The required two-host wave gates and declared topology have not
passed. The original physical-EIO investigation, crash-safe unused-tail
reclamation, frozen P1/private A/B and Stage3 performance acceptance remain open.
This work makes no performance or full-release acceptance claim.

Final cleanup: after verifying all owned services stopped and no owned mounts
remained, text logs/reports were retained under
`~/efs-artifacts/append-q26-node9901`, including `final-native/` and `driver/`.
Both sanitizer build trees and `/tmp/efs-append-q26` were removed with
`~/bin/edelete --force --delete`. See external `final-closure.json` and
`PRUNED.txt`; earlier setup failures, guard stop and manual mount closures remain
available. No shared devel, live cluster, other owner workload, push or soak
restart was performed. Parent owns integration after the open gates are resolved.

## Accounting repair and integrated rerun (in progress)

The final rerun integrates devel `0b2c6c583828c9839e2b0bfe58a18a729d9f3de4`.
Earlier results above remain bound to their original source, not this merge.
The merge gates remain open until the new native, sanitizer and scoped matrix
runs finish. No release-performance or endurance acceptance is implied.

Reproduction sources:

- `scripts/evidence/append-tail/linux_controller.py`: resource admission,
  builds, focused controls, native/sanitizer gates and scoped matrix invocation.
- `scripts/evidence/append-tail/check_candidate.py` and
  `scripts/evidence/append-tail/order_probe.py`: source-bound append controls.
- `scripts/evidence/append-tail/mounted_prefix.py` and
  `scripts/evidence/append-tail/copy_fault.c`: actual mounted append prefix,
  peer truncate, concurrent records and allocation refusal before reserve.
- `scripts/evidence/append-tail/append_pressure.py`: mounted release/deadline
  pressure runs; `scripts/evidence/append-tail/retain_k129.py` retains the
  original idle-appender diagnostic.
- `scripts/evidence/disk-churn/check.py`: missing-directory and rename controls.
- `scripts/evidence/append-tail/namespace_guard.c`: qualification-only preload
  observer; removal and rename hold shared locks on a pinned run lock.
- `scripts/evidence/append-tail/locked_scan.py`: exclusive admission followed by
  exec of the unchanged scanner under the same 15-second outer timeout.
- `scripts/evidence/append-tail/check_namespace_guard.py`: Linux exclusion,
  identity, timeout, process termination, fork and actual openat2 controls.
  `QUAL_GUARD_MUTANT=no-lock python3 scripts/evidence/append-tail/check_namespace_guard.py Controls.test_all_operations_wait_for_scan`
  must fail; the ordinary invocation must pass all nine controls.

The canonical scanner remains SHA-256
`0b2b63b316af38c087731c17b4c5d80608d0d628b70f83d4fea21f76f35d90a1`.
No ENOENT is ignored, no prior total is reused, and no cap, retry count, scanner
or test deadline is raised. Lock admission consumes the existing scan deadline.
The supervisor records the observer hash and lock identity. The observer covers
libc unlink/rmdir/remove/unlinkat/rename/renameat/renameat2 in inheriting workers;
it does not claim interception of direct syscalls or processes replacing their
preload environment. Such uncoordinated changes still face the unchanged
fail-closed scanner. Allocation continues during scans, as in the original
periodic accounting contract. These instrumented runs are correctness evidence,
not performance measurements.

The earlier topology NOTRUN came from an undeclared invocation. The matrix
already declares `loopback-3` as three members on one host with private ports;
the corrected controller uses that declaration. Distinct-host coverage is not
claimed or required by that shape.


### Corrected observer and retained integration attempts

The historical g3 runtime candidate was `e145e86591b71cbfb7db15595229668cc0320b35`.
Its product and product-test files equal `eb6973e82986c181e9cb7791dd2fbaae5bfb785b`;
only the qualification observer, controller and observer controls differ.
External receipts are under
`fstor007:~/efs-artifacts/append-final-20261127-fstor007`.

- `g1-fixtures`: FAIL, the mounted runtime controls were invoked with the
  256-task build stage. K137 could not create threads. Empty cgroup/mount
  closure; no accounting failure. `g1-postbuild` corrects the invocation to the
  already existing 2,048-task runtime stage: 35 PASS, zero skips, empty closure.
  The CPU, memory, disk and time bounds did not change.
- `g1-full` and `g2-full-diagnostic`: INCOMPLETE, exclusive lock admission
  exceeded the same 15-second scanner deadline. The preserved
  `lock-owner-diagnostic.jsonl` identifies `test_k121_late_entry.py` holding a
  shared lock while a thread waits in `request_wait_answer` for a FUSE request.
  Each stopped service left one disconnected owned mount, subsequently
  explicitly unmounted; neither interrupted run is a native-suite PASS.
- The corrected observer probes paths beneath the native run root using
  `openat2(RESOLVE_NO_XDEV)` before taking the lock. Only a kernel-reported EXDEV
  skips coordination, matching the scanner's existing exclusion of mounted
  views. A rename skips only when both paths are excluded. Other errors and
  paths containing parent traversal keep coordination. No stat/statfs RPC is
  sent into FUSE to classify it. Native removal remains excluded during scans.
- `controls-v4.log`: failed fixture, the descriptor-based `/proc` paths resolved
  outside the configured native root and correctly retained conservative
  locking. `controls-v5.log` uses absolute syscall paths through the native
  root: nine controls PASS; disabling shared locking fails all seven native
  operation subcases as expected. This is not a claim that every possible
  out-of-root alias receives the optimized exclusion.
- `g3-*` records the corrected-source rerun. Until it and the other required
  host lanes finish, the merge disposition remains INCOMPLETE.


### Cleanup-only correction (merge gates still INCOMPLETE)

The g3 full native run on `e145e86591b71cbfb7db15595229668cc0320b35`
completed 883 cases: 15 FAIL, 4 NOTRUN, 4 OVERBUDGET. Its 498 disk samples
had no retries or guard failures (peak allocated 4,156,801,024 bytes), but
this is **not** acceptance: the global preload observer interfered with
sanitizer startup and environment-replacement fixtures. D4 also reported
2 packer put errors despite passing foreground checks. Raw summaries,
fail logs and D4 receipts remain in `g3-full/retained` and `d4-retained`;
`d4-open-investigation.tar.gz` originally retained bulk pending corrected D4 reruns; after those gates and the final merge, it was pruned as recorded below.
The four timing overruns remain failures of their existing budgets; no budget
was widened. Final g3 cgroup and mount closure was empty; `PRUNED.txt`
records removal of scratch stores. Original failures are not superseded away.

`060238bed1e837099876457cdb60954a15e6f003` withdraws LD_PRELOAD from
qualification. The historical namespace observer and its controls remain as
reproducers only. `scripts/evidence/append-tail/cleanup/sitecustomize.py`
coordinates Python directory removal; the optional hook in
`tests/test_tmpdir.h` coordinates native fixture directory cleanup. Ordinary
file operations and product binaries are not interposed. Pinned lock identity,
kernel-proven mount exclusion and fail-closed refusal remain. The unchanged
scanner still rejects any uncoordinated directory churn.
`scripts/evidence/append-tail/check_cleanup_guard.py` passed 11 Linux controls, including native/ASan
cleanup, environment replacement, mount exclusion, fork, lock replacement,
timeout and actual scanner traversal (`cleanup-controls-v6.log`); disabling
locking fails the expected mutation control. These are correctness runs,
not performance evidence.

`1ff45d0161c2717827c60405da0d0fcbb3c2abb8` also corrects a read-admission
fixture scheduling gap: the pump drains after readers finish, with a forced
late-pump schedule and a mutant that removes the drain. Production code and
assertions are unchanged. This proves the scheduling gap, not which predicate
caused the original aggregate assertion. Builds and fixture build PASS.
`g4-rerun-failures` failed before tests because the budget TSV header was
parsed as a number. Corrected driver `40cc3a31b79b389cfabbd88e351f1563d476fed5`
records its own hash and skips the header. `g4b-rerun-failures` tests the exact
unchanged `1ff45d0161c2717827c60405da0d0fcbb3c2abb8` source/binaries, three
repetitions of each previously failed case and sanitizer startup control.
The complete full host lanes and final-source mounted/Stage 2 gates remain
open until their receipts are recorded.

The integration candidate additionally includes J tooling from `cf284e5d`
and evidence from `6e09dde8`. Review corrects archive source identity (never
borrow an enclosing Git repository), rejects absent/malformed source tokens,
and accurately documents shutdown dump locking. All 18 local J tests PASS;
this does not close J private Linux daemon, frozen P1, private A/B, affected
Stage 2 or performance gates. Generated instrumentation stays outside normal
product source.

Corrected repetition receipt: `g4b-rerun-failures` PASS, all 48 repetitions
including all three D4 runs (87.635, 87.946, 85.698 seconds). Closure records
exit 0, no remaining PIDs, mounts or guard failures. This closes those
isolated repetition checks on 1ff45d0, not the final integrated full-suite gate.


### Historical g5 integrated source and gates

Candidate `f0b4a04ced48b9a3c6376d31ca425acab66c4fb7` merges devel wave 131
`04793a68d605b06ee77fd02554fd928f1625e541` before final runtime checks.
Its git archive SHA-256 is
`2f755ef59bef7dc8ae451026478023e9b0b41288c467f45807bfea09e59c0066`.
Fresh normal/fault trees are under `fstor007:/tmp/efs-af28`; receipts use
`~/efs-artifacts/append-final-20261127-fstor007/g5-*`. The scanner also counts
the retained `/tmp/efs-af27` and original node9901 evidence root. Limits and
per-test budgets are unchanged. Normal/fault builds PASS (45.358/45.538s),
fault fixture build PASS, and post-build controls PASS all 35 with zero skips.
Each completed stage has empty process/mount closure and no guard failures.

Local documentation checks, all 18 J tests, and all 13 graph tests PASS on
this integration. Graph coverage remains partial: protocol.h parse warning,
95 code files without symbols, 3,392 unresolved calls; 4/26 paraphrases reach
the owner (reported, not asserted). The first graph-test attempt v6 was
invalidated by the coordinator merging while it read generated graph JSON;
the original JSON parse failure is retained, and v7 reruns all 13 after the
rebuild, PASS in 92.080s.

The sanitizer tree on intel1 is prepared from the identical archive but has
not yet run. Evidence there uses `~/efs-artifacts/append-final-20261127-intel1`
because the account cannot write the canonical /data1 evidence directory.
Node9900 has another owner's IOR campaign; admission must be repeated when
it finishes. No other owner's process or protected live mount is stopped.


The g5 full attempt is **FAIL/INCOMPLETE**, manually stopped after its first
completed case (1/885): case 832 `posix_expiry.py --private` failed because
Python 3.9 pathlib stores `os.rmdir` on an accessor class, binding an extra
argument to the plain-function observer. `g5-full/retained/fail-832.log`
preserves the TypeError. Accounting had no guard failure; this was observer
compatibility. The stopped cgroup was empty but two K133 mounts remained;
both exact owned mounts were unmounted and `manual-closure.json` verifies
empty mounts. Other tests killed by that stop have no passing verdict.
The callable-instance correction preserves builtin non-descriptor behavior.
The new pathlib/legacy-accessor control fails on the original wrapper
(`cleanup-signature-red.log`) and all 12 controls PASS on the corrected wrapper
(`cleanup-signature-green.log`, 1.431s). The `cleanup-check` stage repeats the
actual expiry test three times under its existing 145-second budget, alongside
the complete controls and expected no-lock mutant refusal, before a new full run.


Cleanup-owner audit limitation: the separate audit at
`862424b210b268652786a0095fc2b5f500b903f8` (tools `d62bd18ca`) documents
nonparticipating native fixture cleanup, external removal tools, and live
server GC directory removal. The selected observer therefore makes **no
complete cleanup-coverage claim**. Its narrow Python/shared native-helper
coordination addresses the witnessed fixture race; all other churn still
faces the unchanged scanner and can fail a run. A passing bounded runtime
lane establishes only that lane's accounting succeeded, not universal
exclusion or a proof that future churn cannot stop qualification. The audit
chat is archived as completed; its clean private branch and unmerged design
and audit tools are preserved in the disk-churn workspace.


Corrected runtime source: `cce29b1e29c25cdf1f637d160faea160c0ab6a3e`,
archive SHA-256 `50223de8b341a3e0f607cf25c550c495a99f33c63662c2c2f09b9c19c8997ad7`.
Fresh scratch is `fstor007:/tmp/efs-af29`; earlier af27/af28 scratch remains
included in aggregate accounting while retained. The `g6-cleanup-check`
receipt passes all 12 controls, rejects the no-lock mutant as expected, and
passes expiry three times in 111.759, 111.733 and 112.349 seconds against the
unchanged 145-second per-run budget. Exit zero and empty process/mount closure,
no guard failures. Normal/fault builds PASS in 44.869/45.674 seconds.
Graph v8 rerun PASS all 13 in 95.958 seconds; docs checks PASS. The same source
is prepared on intel1 under `/tmp/efs-af29`; obsolete unused af28 preparation
was removed and recorded in its `PRUNED.txt`. No sanitizer result is yet claimed.


Original g3 failures and their corrected repetition coverage:

| Original g3 cases | Original outcome | g4b repetition disposition |
| --- | --- | --- |
| resync_admission; soak_deep_phase; soak_deep_phase_only; soak_names_phase_only; soak_mtime_phase_only; soak_listing_phase_only; soak_roundtrip_phase_only; soak_names_launch | 8 FAIL with global observer/environment replacement | 3 PASS each, cleanup-only observer |
| readindex_pair; host_outbox; kv_key_prefix; raft_ack_window; stage_evict_lru | 5 FAIL with sanitizer startup diagnostics | 3 PASS each, no global preload |
| raft_read_admission | FAIL aggregate assertion; original failing predicate not established | 3 PASS after controlled scheduling/drain correction; mutant preserves coverage assertion |
| d4_progress | FAIL, 2 packer put errors; foreground checks alone passed | 3 PASS at 87.635/87.946/85.698s |
| sanitizer_gate | NOTRUN from preload/startup interference, not a host limit | 3 PASS |

The other three g3 NOTRUN cases were the declared missing cluster scripts,
valgrind headers, and the fixture's explicit live-RDMA NOTRUN marker. Four g3 timing overruns remain
recorded: k131_rename_open 36.3/30s; k38_shared_pressure 21.2/20s;
member_limit 17.3/15s; query_subtree_negative 5.2/5s. Their budgets remain
unchanged, and these isolated g4b results do not turn g3 into a passing suite.


### Full g6 result: correctness complete, timing gate INCOMPLETE

On `cce29b1e29c25cdf1f637d160faea160c0ab6a3e`, g6 completed **885/885,
FAIL 0, NOTRUN 3, STATUS INCOMPLETE**, 1,839 seconds plus 14 seconds build.
All three NOTRUN results are the existing host limits: cluster stop/remount
scripts absent; valgrind/memcheck.h absent; live RDMA hardware runs NOTRUN
in the fixture. This marker does not establish device absence.
Two unchanged budgets were exceeded: K38 shared-chunk pressure 20.2/20s and
stop-progress 22.6/20s. This is not a passing full gate. There were 455
successful accounting samples, peak allocated 7,122,980,864 bytes, slowest
scan 3.181596s, no guard failure and empty process/mount closure. Original
summary, timings, command list and build/enum logs are in `g6-full/retained`.

`g6-timing-check` uses an externally hashed coordinator (`driver-v10.py`)
against unchanged cce29 source/binaries. K38 repeated PASS in 18.642 and
17.988 seconds; repetition 3 reached the unchanged 20-second timeout
(exit 124 at 20.009s, no captured stdout). Stop-progress repetitions were
NOTRUN because the sequence stopped on that failure. Empty cgroup/mount
closure and no guard failures. The failed timing repetition remains FAIL;
it is not dropped from acceptance evidence.


After retaining failed K38 text logs and verifying no owned processes/mounts,
obsolete af27/af28 source/build/scratch trees and af29 transient scratch were
pruned (`pre-prune-closure.json`, top-level `PRUNED.txt`). They are no longer
accounting roots because they no longer exist; all retained evidence remains
counted. No workload, test assertion, scanner rule or budget changed.
`g6b-timing-check` then PASSes all six repetitions on the same cce29 source:
K38 17.482/18.310/17.578s; stop-progress 16.060/15.883/16.292s, each below 20s.
Empty process/mount closure, no guard failure. Driver-v10 is reproducible from
`2a1161be8`'s linux_controller.py and records its own SHA separately. This
comparison does not establish pruning as the sole cause of the timing change;
the complete full gate must still be rerun and g6 remains INCOMPLETE.

The final J handoff follow-ups bc6c8c0bc and 71649d624 are integrated as tooling,
tests and documentation only. The [scoped Linux receipt](p3j-linux-live-20261127.md)
remains bound to its exact bc6c8c0bc source: controls, mounted capture and ordinary/
private K13 correctness PASS; K13 crash measurement incomplete; P1, optimization
A/B, full affected Stage2/K14 and performance acceptance NOTRUN. Review adds
manifest path/identity refusal and retains unknown archive Git cleanliness,
passing 20 local tests. These review edits are not relabeled as the historical
17-test Linux source. Product src/public-header bytes are unchanged from cce29.
Devel's subsequent 1568fe404 update is documentation only and is integrated.


The runner's isolation policy also omitted stop-progress despite its 5-second
small-client stop assertion and 3-second stalled-revoke observation. It now
runs in the existing exclusive group after pooled I/O. The scheduler control
fails before the change (stop-progress starts before pooled.done, exit 9) and
passes after it. This verifies ordering, not that contention alone caused the
original 22.6-second result. Test workload, internal assertions, outer resource
limits and 20-second budget are unchanged. K38 remains in its original pool.
The original failed control and corrected full runner-control logs are retained
as stop-scheduler-red/green; both runtime timing failures stay in this summary.


### Original g7 full attempt and passing mounted receipts

fstor007 (`fstor007-mgmt`), erbmi1 account: AMD EPYC 9274F, 96 logical CPUs,
Linux 5.14.0-687.66.1.el9_8.x86_64, GCC 11.5.0 (Red Hat 11.5.0-14),
Python 3.9.25. Private FUSE prefix
`$HOME/orcd/scratch/efs/orcd-test/deps/libfuse`. Verified worker CPU affinity
0–3, memory.max=8589934592; cpu.max unavailable. Build task cap 256,
runtime cap 2048, no swap; unchanged 20 GiB aggregate disk cap, 5 GiB free
floor and 10 GiB admission. Mounted/Stage 2 fixtures use private ports and
three local TCP members; no distributed or RDMA-host verdict is implied.

On source `65615f71e15302ee28f44701b42d3c567b09df3e`, the fstor007 full run
completed 885/885 in 1,847 seconds plus 14 seconds build: FAIL 0, NOTRUN 3,
STATUS INCOMPLETE, OVERBUDGET 2. The unchanged host limits are absent cluster
scripts, absent valgrind headers, and live RDMA hardware runs NOTRUN in
the fixture (not a claim that the host lacks RDMA devices).
CRC32 exceeded its 1-second budget (rounded display 1.0s); K131 rename-open
took 30.7s against 30s. Original summary/timings/commands/build and enumeration
logs remain in `g7-full/retained`. Accounting: 474 successful samples,
peak 5,810,409,472 bytes, maximum scan 4.529738 seconds; no guard failures.

The separately hashed `review-timing-controller.py` runs the same binaries
and unchanged test budgets, three times each. CRC32 PASS in
0.612521/0.612344/0.612179s; rename-open PASS in
25.340994/26.629679/25.569039s. Empty closure and no guard failures.
These diagnostic passes do not convert the full attempt to PASS or establish
contention as the sole cause. At that point the complete native timing gate was still open; the later
two-job result below closes the fstor007 lane.

Current-source failover PASS: W52 20,000 records/four writers 258.252s;
step-down 8,000 records/four writers 217.456s; lost reservations 2,000 records
with a peer writer 44.577s. Stage 2 PASS in 124.854s: identity, topology,
b-checks, posix-core, posix-2client, posix-durability, e1-manifest and
e2-client-stop, selected through `scripts/qualify_matrix.json` / `loopback-3`.
All used the committed controller commands recorded in each rows.jsonl.

Current normal binary SHA-256: efsd
`0392925415ed8edfa2faefecd913e39ab9ad8b35be59cbc096714755744fe4d5`;
efs-fuse `1aa8558c8d79e930de3cb829029ef60bb32c044bd92f98816d4e2c6ea7c401b0`.
Fault binaries: efsd
`c88ea5a686d65f8da165f9930aa95a6135dbece95d19c0b0e16b41d742dac811`;
efs-fuse `7151f7a90106e1040da2ed35664fdfce4a7afc96eaa6f40df8be67b49de72068`.
Complete binary manifests remain in `g7-build`.


### Current-source intel1 sanitizer closure

Source `65615f71e15302ee28f44701b42d3c567b09df3e`, identical archive SHA above.
intel1 is bare metal: Intel Core Ultra 7 256V, eight logical CPUs, Linux
6.12.0-211.67.1.el10_2.x86_64, GCC 14.3.1, Python 3.12.15, system FUSE prefix
`/usr`. Three admission observations found no matching same-user qualification
jobs; one-minute load was 12.062/12.133/11.052, below the controller's 20 limit.
This is the recorded admission policy, not proof the entire host was idle.
Four-CPU affinity, 8 GiB memory, no swap and the unchanged task/disk bounds were
verified. Evidence uses the account's writable home directory because /data1
was unavailable to this account:
`intel1:~/efs-artifacts/append-final-20261127-intel1/g7-*`.

Normal and fault builds PASS in 41.963/42.100s, fixture build PASS. Broad
ASan/UBSan PASS 86 checks, zero failures (gate reports 526s; complete invocation
including preparation 688.717s). TSan PASS 72 checks, zero failures (gate 691s;
complete invocation 752.061s). The eight focused and six additional sanitizer
commands all PASS. Every stage closed with no PIDs, mounts or guard failures.
ASan accounting: 215 samples, max scan 1.121972s, peak 4,104,347,648 bytes.
TSan: 235 samples, max scan 0.339884s, peak 4,218,400,768 bytes.

The committed controller reproduces these via stages `build`, `fixture-build`,
`asan`, `tsan`, `focused-san`, `extra-san`, with the exact source archive and
`EFS_FUSE_PREFIX=/usr`, `QUAL_EXTRA_EVIDENCE_ROOTS=/tmp/efs-af29`.
Broad binary manifests were retained before cleanup as
`g7-{asan,tsan}/retained-binary-identities.json`. ASan efsd SHA-256
`4eb11c37588a0da4c6827c1bcb5c072a8fa3ad0f2aef2cdb59605ac63b757408`;
TSan efsd `be403f68bfa08b6e3e4f7c16dc3f1bbc9ca78407174f515928678ec1b60557cc`.
These are distinct from ordinary/fault build hashes and from historical
node9901 sanitizer builds. Broad and focused sanitizer gates are closed;
the second native-host gate was still open at this receipt; its later completion is recorded below.


Driver reproduction from qualification follow-up
`f878d7bfe76b860e76b0451b2cf568ff15e8076b` is selected into this integration:
[scripts/evidence/append-tail/review_driver.py](../../../scripts/evidence/append-tail/review_driver.py)
and [the frozen-driver method](../../../scripts/evidence/append-tail/review-driver.md).
Independent regeneration matches both remote driver hashes exactly: timing
`abad3aa2e1c30df5b3bc326c604500064ada3fdf4fcb18d2d7cdcc3506abedca`;
two-job native `e525422f2c95217fa0e5fc5a4fcdc704700d7f034c7ff854ec972d5dc10e3bce`.
The latter changes only test concurrency from four to two, within the same
four-CPU affinity and every unchanged budget/resource limit. Its complete
native verdict must be accepted separately from isolated timing diagnostics.


Post-run intel1 source audit PASS: all 4,328 archived tracked files match in
each normal/fault tree, and all 2,368 runtime build inputs (`Makefile`, src,
include, tests, scripts and deps) match in each ASan/TSan build tree. Expected
bytes are read directly from the independently SHA-256-verified frozen source
archive; compare regular-file bytes and symlink targets with the corresponding
extracted paths. Receipt: `intel1:~/efs-artifacts/append-final-20261127-intel1/review-source-audit.json`.
An initial SSH timeout/reset prevented the audit (NOTRUN, no test verdict);
the successful reconnect produced the complete zero-mismatch receipt.


### Completed fstor007 native gate and additive integration controls

The separate `review-two-job-full` attempt on unchanged source
`65615f71e15302ee28f44701b42d3c567b09df3e` is **COMPLETE**: 885 commands,
FAIL 0, OVERBUDGET 0, NOTRUN 3 (all the declared host limits), 3,336 seconds.
The entire workload is retained, with two concurrent test jobs under the same
four-CPU/8 GiB envelope. This is not a waiver or relabeling of either g6 or g7.
The pinned reproducer and driver hash are recorded above. Closure: exit 0,
no remaining PIDs or mounts, no guard failures. Accounting: 774 successful
samples, peak 12,848,672,768 bytes, max scan 4.511857s, minimum free
403,459,870,720 bytes. Raw summary/timings/commands/progress/build/enum files
are retained under
`fstor007:~/efs-artifacts/append-final-20261127-fstor007/review-two-job-full/retained`.
Summary SHA-256 `9f3a23c2f6ea1448541b481d24b0e97fae09b1a20ed81ec02c3c99f8b19d7de8`;
timings `00044a5ce4849a8768ada8fc2bfeba71db6078127e0b86f6276f7a5a4746b24a`.

Devel's G/H merge adds two independent test commands. They were qualified
separately on integrated source `5a21dcca93d860764cd511309c43de0d96aaefda`,
archive SHA-256 `f0560d60ae12db93da095da86677a59708be81f8b66924d20d58b818071ca676`.
The committed controller's `integration-controls` stage runs
`python3 tests/test_stage3_gh_capture.py` and
`python3 tests/test_stage3_h_correlation.py`, each with its unchanged 30-second
budget. PASS: 9 capture tests (0.305s complete invocation), 16 correlation
tests (3.911s). No skips, empty process/mount closure, no guard failures.
The same four-CPU/8 GiB bounds apply, 256-task cap for this small control stage.
It ran after the full native lane completed, with no overlapping task workload.
Receipts: `g8-integration-controls` in the same fstor007 evidence root.
Scratch `/tmp/efs-af31`; accounting includes `/tmp/efs-af29`, `/tmp/efs-af30`
and the original retained node9901 evidence in addition to its own tree/root.
This is 885-command qualification plus an explicit two-command delta, not a
claim that a single 887-command run occurred.

Post-run source audit: all 4,328 archived tracked files match in each af30
normal/fault tree; all 4,352 match in the af31 integration tree. All five
normal and all five fault binary hashes still match `g7-build`'s manifests.
Receipt: `fstor007:~/efs-artifacts/append-final-20261127-fstor007/review-source-audit.json`.
Product src/include bytes remain identical between the frozen full-suite
source and the later integration; added private tools and evidence are scoped
separately. The user selected node9901 as the available second native host;
node9900 remains NOTRUN because another campaign owns it. The host guide names
node9900 by operational convention, not an append correctness requirement.
node9901 passed admission and normal/fault builds using the same source archive
and two-job driver. Its live daemons and mounts are protected. The independent
native lane completed under `/tmp/efs-aq28`, with receipts at
`node9901:~/efs-artifacts/append-final-20261127-node9901`. This substitution
does not claim RDMA qualification or change the general host guide.
At that point merge and bulk cleanup were pending; both are complete as recorded below.


RDMA interpretation: `tests/test_qualify_rdma_live.py` passes its mocked
qualification-logic controls and unconditionally labels actual hardware runs
NOTRUN. The full runner counts that marker as a declared host-limit row;
this is not a hardware inventory or evidence of missing cards. No live RDMA
qualification is claimed from either native command-suite result.


### Completed second native host and final review

User-selected node9901 closes the independent second native lane on exact
`65615f71e15302ee28f44701b42d3c567b09df3e`, using the same archive and two-job
driver hashes above. Normal/fault builds PASS (34.826/35.289s), fault fixture
PASS, all 35 post-build controls PASS without skips. Full native **COMPLETE**:
885 commands, zero failures, zero budget overruns, three declared NOTRUN rows.
Suite time 3,212s plus 12s build; complete invocation 3,224.728s. The NOTRUN
rows are absent external cluster scripts, absent valgrind headers, and the
live-RDMA fixture marker described above. node9900 itself remains NOTRUN.

Environment: bare-metal AMD EPYC 9474F (two 48-core sockets, 192 logical CPUs),
Linux 5.14.0-503.38.1.el9_5.x86_64, GCC 11.5.0 (Red Hat 11.5.0-14), Python
3.9.25, FUSE `/data1/efs/deps/libfuse`; local TCP fixtures, not a distributed
or live RDMA qualification. Four-CPU affinity 0–3, 8 GiB memory, zero swap,
2048 runtime tasks; cpu.max unavailable. All original budgets and accounting
limits apply. Closure exit 0, no owned processes/mounts and no guard failures.
858 accounting samples; max scan 5.266221s, peak 7,490,850,816 bytes,
minimum free 1,852,508,278,784 bytes.

Retained summary/timings/commands/progress/build/enumeration:
`node9901:~/efs-artifacts/append-final-20261127-node9901/g7-full/retained`.
Summary SHA-256 `ef623cfed6be8caff49ef94c6d2f3be67113f0a43e9319870bc52aa4a25b4036`;
timings `8f2c37181335433382e2b707869f04da96f03f37d53b88542deb0f97a29049ef`.
The same evidence root holds `g7-build/{normal,fault}-binaries.json` and
`review-source-audit.json`: all 4,328 tracked files in each normal/fault tree
match the verified archive; all five binaries in each tree match their initial
build manifests. Normal efsd SHA-256
`51a30f7a4a6609ab219c6ea4e34ef6bdc9d65b58df4997b1f066123c49f840df`;
fault efsd `384010fd18c258a4373197527e797207f2239d3e7e583d3c4f24111a0aa9be8e`.

Final read-only review verified the source identities, original failures,
corrected reruns and explicit open gates. The final integration retains the
qualified product bytes; later tooling deltas and their checks are separately
identified above. Canonical navigation rebuilt after the latest devel merge:
13 tests PASS (91.296s), eight known-bug routes checked; 3,447 unresolved calls
remain navigation coverage gaps. Documentation checks PASS. These checks do
not promote the separate Stage 3 release gates or the declared NOTRUN rows.


### Devel merge and cleanup

Qualified integration `085160d355606506cf205fb8094d344398b86eef` was
fast-forwarded into canonical devel on 2026-11-27. Original J tested history
is retained at `archive/p3j-qualified-20261127` (target b512d1f5069e9f59b5d27c40a4b51705e5f41a95).
No push or soak restart. Existing canonical local changes were preserved.

After verifying each owned tree's OWNER marker, successful closure receipts,
no processes using the paths and no mounts beneath them, cleanup removed:

- fstor007 `/tmp/efs-af29`, `/tmp/efs-af30`, `/tmp/efs-af31` and the closed
  `g3-full/d4-open-investigation.tar.gz` bulk capture.
- intel1 `/tmp/efs-af29`, `/tmp/efs-af30` and `g7-asan/asan/build`,
  `g7-tsan/tsan/build` under its final evidence root.
- node9901 `/tmp/efs-aq28`; protected live infrastructure was not changed.
- 112 enumerated local temporary files and failed scheduler fixture directories;
  their failure logs and check outputs were retained in the review workspace.

Each host's `~/efs-artifacts/append-final-20261127-HOST/PRUNED.txt` and
`PRUNED-final.json` records exact removals. Text logs, original failures,
results, source audits, binary manifests and final timings remain retained.
The first Intel cleanup SSH connection stalled without a remote cleanup process;
a fresh connection completed cleanup and the stalled local transport was closed.
Completed qualification, G/H and J chats are archived. Unmerged independent
work and its source histories remain preserved. The parent integration clone
can be discarded because the qualified commits and preservation tag are now
reachable in canonical Git; compact local receipts remain under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/append-final-20261127`.

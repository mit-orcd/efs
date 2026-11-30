# Third efficiency fixes — integration qualification

Follow-up routing: [W173 fourth review](2026-11-29-efficiency-review4.md)
tracks E7/D5 fixes now in progress; its N1 finding follows existing W171
([status-index correction](2026-11-29-efficiency-n1.md)). This page remains
the latest completed efficiency qualification until the follow-up qualification
is recorded. Earlier [second fixes](2026-11-29-efficiency-fixes2.md) and
[first fixes](2026-11-28-efficiency-review.md) retain their original results.

Purpose: qualify E5, E6 and D4 from the
[third efficiency review](2026-11-29-efficiency-review3.md).
Current verdict: E5/E6/D4 are qualified for their scoped devel merge by source
review, focused regressions, Linux sanitizers and a fresh full native gate
with **940 completed, zero failures, zero overbudget and one host-limit NOTRUN**.
The original native attempt remains **FAIL** (K190), and the second host's
attempt remains **INCOMPLETE** (four timing overruns, zero functional failures).
The original K190 failure has no established cause; K190 remains OPEN and
blocks alpha. This is a narrow merge decision, not an aggregate PASS across
all attempts or a release qualification.
No live latency, throughput, hardware-RDMA or broader Stage 3 acceptance is claimed.

Three Sol light agents worked in isolated branches from
`5ec3693989295a24b49e492b0bf647ba2171d67d`. Parent source review and independent
cross-review found no blockers. Reviewed handbacks:

| Item | Handback | Change and focused evidence |
| --- | --- | --- |
| E5 | `22648521bd09a7dfe800c59e0f18cf9b36002731` | Ordered captured-slot cursor preserves exact frame checks and one compaction; [ReadIndex evidence](2026-11-29-efficiency-e5.md) |
| E6 | `1dcfeba9cd260c8e446c7677e97fa9f3fdd01860` | Build the path backwards within caller storage and move once, including partial error strings; [path evidence](2026-11-29-efficiency-e6.md) |
| D4 | `83e1822d0203a75b249c213334d23230380c7666` | Replace 77 simulator codec calls with established shared BE64 helpers; [codec evidence](2026-11-29-efficiency-d4.md) |

E5 extends its existing registered regression. The parent adds E6 and D4
regressions to `make test`, each with a new 10-second budget row. Existing
timeouts, budgets, attempt counts, bounds and sanitizer selectors are unchanged.
The parent also updates the source-extracted review diagnostic for the fixed
algorithms and actual simulator call sites.

Combined local checks pass: all three focused regressions, the diagnostic,
recipe validation, all 13 graph tests, four community-label tests and the
complete documentation gate. The rebuilt graph has 27,383 nodes and 112,512
edges; all 2,529 input hashes match. Existing parser/unresolved-call gaps are
retained in its report. Counts are 256 ReadIndex candidate checks at full occupancy;
4,096 moved plus 2,048 copied bytes for a 4,096-byte path; and 40 unaligned
value/offset codec cases plus simulator command/envelope checks. E5/E6 baseline
operation bounds fail as expected. D4 baseline byte behavior passes, while the
structural duplicate-elimination requirement distinguishes the refactor.
Guard, separator, endian, width and call-offset mutants are killed. These are
synthetic/source-extracted checks, not measured production speedups.

Original local failures remain in the individual reports: E5's Apple clang
unused-inline refusal, D4's unsupported macOS `fopencookie` build, and corrected
fixture-development assertions. None is classified as a passing Linux gate.

Reproduce the focused checks from the repository root with Python 3 and a C
compiler; temporary C build directories are automatically removed:

```sh
python3 tests/test_raft_pending_reads.py
python3 tests/test_query_path_linear.py
python3 tests/test_sim_be64.py
python3 scripts/evidence/efficiency/review3_cost_probe.py --output /tmp/efs-efficiency3-new-output
```

The diagnostic requires a fresh output path. Raw evidence and exact source,
environment, commands, compiler/binary identities and qualification receipts
are retained outside Git under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes3-20261129/`.

## Exact Linux candidate and original outcomes

Both original lanes tested commit
`0ed0690fd80f3f7a0c3cabf4e6ee3e4e39bd51dd`, tree
`8e29f05059426b92f1a9823baae0c61366835dfc`, from a source archive with SHA256
`b2abd74aa5b36b83e25f01041dec4e777ed65a9f662b60f10e2235ea4a766624`.
Build metadata names this commit and branch `agent/efficiency3-integration`;
retained binary identity records contain each binary's SHA256, version and
linked libraries. Source guards checked the tracked blobs before and after
commands. These are the product/build/test inputs for the qualification; a
later summary-only commit is not a newly tested product build.

| Lane | Original result | Extent |
| --- | --- | --- |
| fstor007 native | **FAIL** | All 940 recipe commands completed; one failure, one hardware-RDMA NOTRUN, zero overbudget |
| fcstor003 TSan | **PASS** | Default 84/84 selected tests, zero failed; three additional focused instrumented tests |
| fcstor003 ASan/UBSan | **PASS** | Default 96/96 selected tests, zero failed; three additional focused instrumented tests |

The native failure was recipe index 339,
`python3 tests/test_k190_swept_base_live.py`: one read in round 0 returned all
655,360 bytes with chunks 0, 1 and 2 filled with zeros (one bad read of four).
Final size and bytes were correct; rounds 1 and 2 passed. It ran in 17.3 seconds
against the unchanged 25-second budget. Mount logs selected RDMA on `mlx5_0`.
This is a real failed check, not a timeout or interrupted suite. The outer
driver's exit 0 means it finished collecting evidence; the full suite exited 1.
The original sealed result remains FAIL regardless of later observations.

The symptom resembles the still-open [K190](../status/k/K190.md), which blocks
alpha, but that resemblance alone does not identify its cause or rule out an
interaction with E5. No stale-image-base refusal was found in the saved text
logs. K190's separate publication design and release gates are not addressed by
these three efficiency changes.

Original native build commands `make -j16 all` and `make -j16 efsd` passed.
The unchanged full recipe ran through `bash scripts/make_test_summary.sh`
(`EFS_TEST_JOBS=4`, `EFS_BUILD_JOBS=16`), with original per-command budgets and
deadlines (the runner's default 900 seconds or a larger declared budget).
Recipe validation, candidate-run and qualification
driver tests, generated-settings check, documentation check and Python 3.9
compilation of the three focused tests all passed afterward. The hardware-RDMA
qualification test was NOTRUN; the K190 mount's use of RDMA does not close it.
The separate Linux `test_readindex_publish.py` invocation passed (index 132,
0.3 seconds); that is distinct from the retained Apple-clang refusal.

Sanitizers used `bash tests/sanitizer_check.sh tsan` and `asan`, each with the
complete unchanged default selector list and `EFS_SAN_JOBS=16`. The three
focused commands above then ran with `EFS_TEST_TSAN=1` or
`EFS_TEST_SANITIZE=1`, respectively. This is not a separate LeakCheck result.

Both hosts used GCC 11.5.0, Python 3.9.25, glibc 2.34 and private libfuse 3.16.2
(library SHA256 `fb55609c67087ec72de3338a7bf99e2c3ef87fba85cb65b70a1d3eac59bd6f7e`).
Kernels were `5.14.0-687.66.1.el9_8.x86_64` on fstor007 and
`5.14.0-687.39.1.el9_8.x86_64` on fcstor003. Tests used their unchanged private
fixtures, topology, I/O modes and automatic transport selection. Exact
environments, logs and commands are in each retained `preflight.json` and
`results.json`; the common prerequisite directories are recorded there.
The same-user monitor observed no competing workload or observation errors.
It does not establish exclusive-host access or visibility into other users'
processes. These lanes do not claim the broader release-wave host topology.

Original evidence is retained under the output directory above in
`linux/efficiency3-20261129-0ed0690fd80f-fstor007-a1/` and
`linux/efficiency3-20261129-0ed0690fd80f-fcstor003-a1/`, with immutable
`SHA256SUMS` files and independently checked transfer inventories. The same
named directories remain under `~/efs-artifacts/` on the hosts. Original
K190 fixture bulk is archived separately under
`efficiency3-20261129-k190-original-bulk-a1/`, both in the local output directory
and host `~/efs-artifacts/`. All 128 regular files (13,277,811 bytes) and three
confined internal query-cache links were independently verified without
altering the source. The archive SHA256 is
`089c0553447484791d46516d9d2e60d716aa98c0fe82e7d26e6ecb7a347e3070`.
This unique archive is **KEEP for open K190 investigation**; text logs are also
in the sealed native evidence. Scratch cleanup must retain this archive and
all sealed outcomes; its completion is recorded separately in cleanup receipts.

## Bounded K190 comparison

The fixed comparison used candidate `0ed0690fd80f3f7a0c3cabf4e6ee3e4e39bd51dd`
and diagnostic control `0805d903b57c38f7977be772fcab3bbb56c590e0` (tree
`60a73e3f7d767c28702ea72a8c819d776b97a8ae`). The control restores only
`host_pending_reads` from base `5ec3693989295a24b49e492b0bf647ba2171d67d`;
E6, D4, tests and build rules remain the candidate's. It is not a full-base
comparison and is not intended for merge.

On fstor007 the predetermined invocation order was control, candidate,
candidate, control, control, candidate. Each invoked the unchanged
`python3 tests/test_k190_swept_base_live.py` with its default three rounds,
25-second budget and 900-second hard deadline. `K190_SWEPT_KEEP=1` was the
only test override, retaining fixtures; no transport, fault, round or timeout
override was used. Candidate binaries were copied from the original native
run and checked by hash; the control was freshly built with the same compiler
and private libfuse bytes. Separate build/layout effects remain a limitation.

All six invocations **PASS** (nine rounds per variant), in order 15.50, 16.10,
17.20, 16.10, 15.39 and 15.40 seconds; no NOTRUN or overbudget result. Every
round executed with zero bad reads and correct final contents. Both mounts in
all six invocations actually selected RDMA on `mlx5_0`. Independent audit
verified 137 sealed evidence files and six separately sealed completion files,
all source/binary identities, default rounds and transport. Twenty-four
same-user monitor samples recorded no external workload or observation error;
the launcher screen and user-session PAM process had opaque executable/cwd
fields. No universal process-visibility claim is made.

**Attribution remains inconclusive.** Neither variant reproduced the original
failure. Nine rounds per variant cannot establish equal race incidence or
absence. No test oracle was weakened, and the original native FAIL remains.
The deeper independent E5 review found no slot-movement path: the pump is the
sole consumer, core callbacks only enqueue outgoing work, producers append
fresh buffers, and shutdown joins the pump. Under these invariants the new
cursor preserves the old scan's unique possible match and its guards. A
shorter scan can still change timing; this review does not close K190.

Raw comparison evidence and its audit are retained in `k190-ab-collected/`
and `k190-ab-audit.json` under the output directory above. The original
comparison manifest SHA256 is
`e497a117dad9b00cddfeb4c33e7dc7673cbe998147f00c7701010a50aec7c994`;
driver completion was sealed separately, leaving that manifest unchanged.
`review-e5-k190.json` records the source-bound review. A verified recovery
bundle for the diagnostic control is retained under `recovery/`.

## Second-host native attempt

The separate full native attempt on fcstor003 used the exact same candidate,
source archive, runner, `EFS_TEST_JOBS=4`, budgets and default deadlines. All
940 commands completed with zero functional failures and the same hardware-RDMA
host-limit NOTRUN, but four commands exceeded their unchanged budgets. Its
original verdict is **INCOMPLETE**, wrapper exit 3, and remains so.

| Command | fcstor003 seconds / budget | Original fstor007 seconds | Isolated fcstor003 seconds |
| --- | --- | --- | --- |
| `./tests/test_txn_retire` | 10.0 / 10 (rounded display; actual exceeded) | 6.5 | 10.23 |
| `python3 tests/test_d39_model.py --shard 0/3` | 57.1 / 45 | 32.5 | 57.63 |
| `python3 tests/test_d39_model.py --shard 1/3` | 32.6 / 25 | 17.7 | 33.25 |
| `python3 tests/test_d39_model.py --shard 2/3` | 10.8 / 10 | 6.0 | 11.08 |

K190's unchanged three-round test passed in 16.1 seconds on this attempt. All
other outer build and supporting commands passed. The full wrapper took
1,895.03 seconds (reported test portion 1,876 seconds); no competing same-user
workload or observer error was recorded. This does not establish exclusive-host
access. The D39 shards execute a Python model; they do not execute the changed
simulator codecs. The transaction-retirement test has no identified direct
D4 simulator path. These source observations do not by themselves attribute
the overruns to host speed or contention.

Sealed evidence is in
`linux-native-a2/efficiency3-20261129-0ed0690fd80f-fcstor003-full-a2/` under the
output directory. Manifest SHA256:
`f9274def94ec6f9affbccfe72afe6bcb09ca0dd6653c4fa8d85d42f6f56d0015`.
All 65 retained files verified; `native-a2-audit.json` correctly blocks a clean
qualification verdict because of the original overruns. Its generic
"incomplete driver" message describes nonzero aggregate status, not an
interruption: all nine outer commands and all 940 recipe commands completed.
The four isolated checks each ran **once**, serially, with the same existing
binary/source hashes and unchanged budgets and 900-second hard deadlines.
All returned 0 but all four again exceeded their budgets: functional **PASS**,
timing **INCOMPLETE**. Removing parallel test load did not make these commands
meet budget on this host. This does not establish the slowdown's cause or
normalize the original full-run result. No test, timeout, bound or attempt
count was changed.

The serial collector restored the captured original environment keys and the
full runner's private-FUSE exports while keeping the launch shell's ordinary
environment. It changed only each test's private `TMPDIR` and disabled writing
Python bytecode. Complete actual child environments are retained; the original
preflight captured selected keys only, so complete original-environment
equivalence is not claimed. The transaction test binary was not rebuilt:
SHA256 `7e39bd338d3de16a3987a2e2d916f0174e52242576d801675d2a474cd3569882`.
No extra test invocation was used to obtain a version string.

All 29 sealed serial-diagnostic files verified in `timing-four-collected/`;
manifest SHA256
`62edfdc4d42aca2c137b5c847cf40cc6e3c74904660ef600f042097d5d93c880`.
`timing-four-audit.json` separates completed collection, functional PASS and
timing INCOMPLETE. Thirty-one monitor samples covered all four invocations,
with no observed overlap or errors and with opaque session fields retained as
a visibility limitation. The fresh full fstor007 attempt below does not rewrite
either earlier result.

## Fresh original-host native gate and merge decision

One fresh attempt on fstor007 tested the same exact `0ed0690fd80f3f7a0c3cabf4e6ee3e4e39bd51dd`
source/tree/archive and unchanged runner inputs. Only its fresh fixture/evidence
paths changed; it is not a corrected-source rerun. `EFS_TEST_JOBS=4`, compiler,
private libfuse, all test budgets, deadlines and test configurations stayed as
described above. All nine outer commands returned 0. The full native wrapper
took 1,894.02 seconds, with the original summary:

```text
TOTAL 940 FAIL 0 NOTRUN 1 STATUS COMPLETE (1881s) HOSTLIMIT 1 BUILD 11s
```

The sole NOTRUN is again hardware-RDMA qualification, recipe index 278. K190's
default three-round check passed in 17.3 seconds against its 25-second budget.
The four commands that overran on fcstor003 completed on this host in 6.5,
32.4, 18.0 and 6.2 seconds respectively, within their original 10/45/25/10-second
budgets. These observations do not establish the earlier failure or slowdown's
cause. Native build, recipe/candidate/qualification driver checks, settings,
documentation and Python 3.9 compilation all passed.

All 65 sealed files verified locally. Evidence is retained under
`linux-native-a3/efficiency3-20261129-0ed0690fd80f-fstor007-full-a3/` in the output
directory above and the same named host `~/efs-artifacts/` directory.
Manifest SHA256:
`3a5dba8676a8e3a8591d4618973f5cebbcccae17051eecfb6205ccbe9c6e3c21`.
`native-a3-audit.json` reports `AUDIT_CHECKS_PASS` with no blockers. Its 149
same-user monitor samples cover the active interval (maximum gap 15.013 seconds),
with no observed competing workload or observer error. Opaque session fields
remain explicit; neither exclusivity nor universal process visibility is claimed.

The merge judgment combines this complete native attempt, complete unchanged
sanitizer selections, focused baseline/mutant checks and independent code review.
E5's slot/ownership invariants support equivalence, E6 preserves the path/error
contract, and D4's call replacements preserve byte layout. The K190 comparison
does not prove E5 unrelated: shorter work can change race timing. Accepting these
three scoped changes therefore leaves the original failure, attribution and
K190's alpha-blocking design/gates open. Hardware-RDMA qualification, live
performance, separate LeakCheck and broader Stage 3 acceptance are also unclaimed.

The evidence/status/mirror edits do not change any tested product, build,
harness or test file. The final integration commit is distinct from the tested
build; the concurrent devel boundary below explains its additional files.
Merge receipts identify both; cleanup receipts preserve exact removed paths
and retained evidence.

Before merging, the exact-head guard stopped without changing devel because
another coordinator had advanced it to
`92a153d83b7033257bff7afa4b983c2c89ddf5fc`. That update was integrated intact.
Outside documentation and generated graph files, its only additions are six
independent scripts under `scripts/evidence/facts/`. Independent review found
no registration or reference from the tested recipe or existing harness; all
existing product, build, harness and test inputs remain byte-identical to the
qualified candidate. These added scripts were not run by this qualification.
The incoming K190 and K206–K208 dispositions remain OPEN and alpha-blocking.

Graph conflicts were resolved by the canonical rebuild over the combined tree:
27,433 nodes, 112,658 edges and 2,535 verified input hashes. Relative to the
qualified graph, this adds the six evidence scripts and updates the incoming
checklist document; the other 2,528 input hashes are unchanged. The original
graph's counts above describe the tested candidate. Graph/navigation and
documentation checks are rerun on the combined tree; no new runtime result
is inferred for the incoming evidence scripts or defect findings.


## Cleanup completed

The reviewed integration was merged into devel at
`97fdf39c0916a02602edb27c9067c71fff247093`, preserving the canonical checkout's
pre-existing uncommitted work. Cleanup then removed all five private Linux
scratch trees: original native, fresh native and comparison on fstor007;
original sanitizers and second-host native (including the serial timing
follow-up) on fcstor003. The shared reproducible source transfer was removed
last, after both hosts' sealed removal receipts verified. Shared prerequisites,
other sessions' work and the separate Windows 24-hour chat were untouched.

The five local clones and their private branch refs were removed after all
three agents finished. All implementation heads remain reachable from devel.
The unmerged diagnostic control is recoverable from its verified incremental
bundle plus the canonical candidate; private Git metadata was also archived.
Four reproducible local transfer archives were removed. Remaining orchestration
scripts, manifests and logs were moved intact into `orchestration/` under the
output directory above; the task's `work/efficiency-fixes3-20261129/` directory
is absent.

Original cleanup attempts stopped before any deletion on a new external gate
controller and a renewed login helper. Their sealed refusal receipts remain.
The corrected cleanup rechecked exact inventories and observed references before
each removal, retained raw logs byte-for-byte, and verified narrowly identified
PAM/SSH processes and the external wave159 controller. Those processes' protected
fields remained unreadable: this is explicit limited visibility, not proof of
an exclusive host. No other session was stopped or signalled.

Sealed cleanup receipts are retained locally and under host `~/efs-artifacts/`
as `efficiency3-20261129-cleanup-fstor007-scratch-a2` (491 verified files),
`efficiency3-20261129-cleanup-fcstor003-scratch-a2` (242) and
`efficiency3-20261129-cleanup-transfer-a1` (5). Their manifests and completion
records list exact removed paths; local `PRUNED.txt`, `local-transfer-prune.json`
and `local-clone-recovery-c00de540f9429de5/` record local disposition. All original
test seals, comparison results, failures and timing overruns remain unchanged.
The full K190 failure archive remains **KEEP for open investigation**.

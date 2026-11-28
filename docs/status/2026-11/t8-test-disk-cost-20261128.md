# T8: barrier-history and query-delta disk cost (2026-11-28)

Purpose: the T8 gate/candidate-group G timing gap, including [K110](../k/K110.md).
Verdict: PASS. Five full `make test` runs and all ten late loaded probes passed.
The independent raw-log audit confirms exact commands, positive completion markers,
full-suite activity, margins and stable binary identities. Cleanup is recorded below.

This is a test-fixture change, not a file system behaviour. The K110 test creates and
writes two files through FUSE, crashes two members sequentially, and requires fsync
success, exact bytes and evidence that predecessor barriers prove the fragments.
The query test compares a production disk catalog with an independent RAM oracle.
No product code, budget value, target assignment, K row or candidate-plan line changed.

## Source and environment

The isolated branch is `agent/t8-test-disk-cost`, cut from devel
`56c751ff99f91c22cd50090c214b7b12043c5d7b`. Initial fixture changes are
`68a75540e`; final fixture source is `0934a13dc07b` (full hashes in captures).
Later commits add graph and this report; tested runtime inputs stay identical.
The first archive build embedded `unknown`; its archive source and binary hashes
are recorded. Final controlled builds embed `0934a13dc07b`; each measurement records
binary hashes before and after and requires equality. Staged report/graph changes
can mark the display version dirty; the explicit runtime build ID is the tested
source ID, and product/test runtime input hashes are unchanged.

Host: exclusively locked efs3, Fedora Linux, four vCPUs, about 2 GiB RAM,
GCC 15.0.1 and Python 3.13.13. `/data1` is a 20 GiB XFS virtual disk; 18 GiB was
free and about 1.6 GiB RAM available at acquisition. `TMPDIR=/data1/tmp` throughout.
K110 uses TCP loopback, three fresh members, one FUSE client, default features
and store durability; production data roots report direct I/O. Query retains its
original `EFS_KV_LSM_NOSYNC` setup mode; production disk-catalog fsync calls remain. Python file I/O is buffered
and explicitly flushed before the smaller fixture's barrier wait. No file fsync
is issued until after the two crashes. The final fixture has two 128 KiB + 5 byte
files, rather than two 3 MiB + 5 byte files. Quota remains 1 GiB/member.
GCC 11/Python 3.9 coordinator gates remain separate; the Python source also parses
with Python 3.9 grammar. graphify is pinned to 0.9.97 as required by its README.

## Cost and assertions

The query fixture originally scattered 1,025 changed directories across many
shards. It now chooses directory names whose canonical allocation occupies two
shards, one in each metadata group. It still creates 1,025 distinct directories,
retains their common root, and checks both sides of the exact closure bound.
The ordinary file fixture shrinks from 6,000 to 4,097: 4,096 changed IDs plus an
unchanged ID. Independent inode updates in each phase are prepared in heap
arrays and applied in batches of 256, retaining every 1,023/1,024/1,025/4,096
changed-ID check, multiple journal batches and all three directory-boundary rounds. The directory population is seeded before the
shared initial disk catalog, eliminating a redundant persisted generation. The
ordinary file and directory boundary cases still share the original history,
including insertions, deletions, aliases and a removed subtree. The optional
64-parent mode chooses two distinct shards of the appropriate group: adjacent
parent aliases still cross shards, and every parent rollup remains checked.
The heap arrays are freed
before catalog construction. Optional parent/lane modes remain available.

K110 shares the two crashes between W's fully covered LLD case and X's DML case:
W is covered on all members; the first victim stops; X is written while it is
absent; that member restarts; X's second victim has crossed a barrier; the second
victim restarts; W's fsync and both X fsyncs run. Existing file descriptors are
retained across the crashes. Closing a duplicate after each Python flush invokes
FUSE FLUSH and drains queued PUTs without fsync/COMMIT, preserving the original
close-before-barrier hand-off ([libfuse flush semantics](https://libfuse.github.io/doxygen/structfuse__operations.html)). X must also log its degraded publication before
the missing member restarts. The already elected group-2 leader survives. Before creating data, group 0
is transferred there through the existing operator command and its local Raft
view is checked. This avoids a metadata election during the storage crashes.
Only documented BUSY/NOT_PRIMARY setup replies are retried under the existing
30-second deadline; unknown errors fail, and no sleep was added. Actual roles are printed.
The final phase capture used survivor 1 and restarted members 3 and 2. The fixed topology
also requests the existing `raft-mkfs` form-now action after both joiners register,
requesting formation promptly; a pre-election refusal is not treated as formation. Its pre-election NOT_PRIMARY reply is
explicitly allowed; the formed logs, recovery verification and fsync assertions
remain required. Unknown setup errors fail.
After the assertions, descriptors close and the disposable client/members are
killed and unmounted; orderly client/session and member drain are not this oracle.
The existing 300 ms barrier poll becomes 20 ms; no sleep or timeout is added.

The seven original K110 assertion expressions are retained (AST comparison):

- W's fsync must return successfully; its log must report history proofs.
- At least two W fragments are proven, zero lost, with no degraded mark.
- W reads back exactly.
- Both X fsyncs return successfully; the log proves at least one fragment and zero lost.
- X has no `need 2` refusal and reads back exactly.

The barrier predicate still requires every relevant node to acknowledge data and
have zero unsynced fragments; its MiB threshold now fits the smaller file.
Additional setup assertions validate the form-now and local-Raft replies, and
require X to publish degraded before the missing member restarts.

Query assertions retained before and after:

- Refold counts 1,023/1,024/1,025/4,096 and equality of every file's inode/stat with RAM.
- Directory/root/optional-parent rollup equality, including hard-link aliases.
- Optional lane-only updates/deletions, exact size/allocation and one refold.
- Shifted inode streams after 2,048 insertions and deletions, exact tree counts and bounded refold.
- Deleted subtree absence, root equality and no full unrelated refold.
- 1,023 changed directories plus root fit; 1,024 plus root force the documented budget fallback;
  1,025 with the existing larger caller budget remain incremental. Every directory and root matches RAM.
- Execution on the production 1 MiB worker stack. The new setup also asserts the two chosen shards.

## Profiling

`strace -c -f` totals (profiling copies, not acceptance wall times):

| Test | Before fsync | After fsync | Before fdatasync | After fdatasync |
|---|---:|---:|---:|---:|
| Query, DIRS=1 | 11,257 | 109 | 0 | 0 |
| K110 | 420 | 169 | 1,149 | 287 |

For FUSE, tracing as an ordinary user prevents setuid fusermount. That failed
attempt is retained; the valid capture uses `sudo strace -u admin -c -f`.
The unmodified baseline passed in 15.440 s (K110) and 68.107 s (query).
The query baseline overlapped the tail of the fault-daemon build, so it is not
a strictly solo comparison. These exceed their unchanged 10 s and 5 s limits on this VM.

Representative loaded, untraced K110 phase seconds:

| Phase | Before | Final |
|---|---:|---:|
| Formation/setup | 4.983 | 3.361 |
| Mount | 0.904 | 0.101 |
| W write | 2.223 | 0.426 |
| W barrier wait | 0.003 | 0.512 |
| X write with victim absent | 1.750 | 0.291 |
| Restart/recovery waits, total | 3.912 (four) | 0.464 (two) |
| X barrier wait | 0.003 | 0.504 |
| Final verification | 0.471 | 0.040 |
| Cleanup | 1.879 | 0.071 |

The smaller writes finish earlier relative to the asynchronous barrier, so their
explicit barrier waits can grow even while total work falls.
Representative query phase seconds under tracing (both copies compiled with the
same O3 diagnostic recipe; tracing overhead is excluded from acceptance):

| Phase | Before | After |
|---|---:|---:|
| Fixture setup, including directory seed | 0.521 + 18.403 | 0.575 |
| Initial catalog | 0.458 | 0.617 |
| File delta 1,023 | 1.616 | 0.781 |
| File delta 1,024 | 1.397 | 0.684 |
| File delta 1,025 | 1.372 | 0.702 |
| File delta 4,096 | 3.113 | 4.418 |
| Insert / delete | 2.906 / 0.967 | 3.499 / 1.638 |
| Subtree add / remove, combined | 0.404 | 0.453 |
| Directory delta 1,023 | 21.212 | 0.366 |
| Directory delta 1,024 | 17.174 | 0.490 |
| Directory delta 1,025 | 19.363 | 0.319 |
| Cleanup | 0.177 | 0.007 |

The initial setup now includes all directories, and every earlier RAM oracle sees
them. Some traced file-phase costs grow while repeated directory materialization
falls sharply; no assertion is omitted to obtain the reduction. Every row includes
its subsequent RAM-oracle checks. Profiles overlap the early full suite; they
finish before late probes. The untraced query cleanup was 0.0034 s.

No product defect was established. Required catalog durability calls were expensive
because this test's setup materialized many unrelated shard files; they remain in
production. K110's residual cost is principally formation/metadata/recovery waits.

## Full loaded validation

On this source both targets are in `test-long`, not `make test`. The tests stay
there. A full `make test` provides concurrent load; observers measure both targets
when the full suite reaches `test_query_catalog`, before
its disk catalog tests. The late pair addresses the end-of-loaded-run concern.
Each pair finished while the full suite remained active, preserved binary hashes,
exited zero, and took at most 7.0 s / 3.5 s. The maxima were
6.078 / 3.105 s: 39.2% / 37.9% below the unchanged 10 / 5 s budgets. Final table (seconds; all five complete):

| Run | Full make test | K110 late | Query late | Result |
|---|---:|---:|---:|---|
| 1 | 520.588 | 6.078 | 3.105 | PASS |
| 2 | 459.839 | 4.930 | 2.358 | PASS |
| 3 | 464.992 | 5.433 | 2.600 | PASS |
| 4 | 469.558 | 5.812 | 2.648 | PASS |
| 5 | 463.494 | 5.457 | 2.616 | PASS |

All five preliminary full runs on `68a75540e` passed (577.526, 629.326, 503.826,
517.862 and 495.969 seconds). Their loaded samples and all unsuccessful optimization
trials are retained, including margins missed. They are not final-source acceptance.
Candidate, recipe, settings, canonical Linux graph rebuild/check and docs checks
passed for final test source `0934a13dc07b` (all six commands exit 0). Final full-run results: all five exit 0, all ten late probes qualify. Source `664500cc47bc` query passed at 3.109 s,
but K110 took 7.038 s, so that partial campaign is superseded. Pinning both
metadata leaders to the survivor then passed five loaded trials in 4.962–6.062 s. A subsequent source `70a9f4ca7a75`
passed correctness but query run 2 took 3.779 s, missing the margin; its partial
campaign is retained as `qualified-70a-interrupted`, not accepted. Before the
final query split, the optional parent/lane mode passed but took 9.656 s;
the revised parent-affinity mode trial passed in 2.895 s. An intermediate
separate directory fixture (`6ac95d0eaba2`) missed at 4.375 s; final source instead
shares the initial catalog, with three loaded trials 2.482/2.590/2.478 s. Superseded
campaigns and unsuccessful experiments remain evidence, not acceptance.
Supplementary final default and 64-parent/four-lane modes passed in 1.509 and
2.884 s respectively (the latter remains below its unchanged 5 s budget).
The canonical graph reports existing coverage gaps: a parser error region in
`include/efs/protocol.h` (924 symbols still extracted), 100 files with no extracted
symbols and 3,653 unresolved call edges. Navigation checks and graph tests passed;
these graph results are not runtime proof.
TSan/ASan were not run: this branch changes tests and evidence tooling only.

## Reproduction and evidence

Use an exclusively locked Linux build VM with FUSE, fusermount3, strace, compiler
and dependencies. Start with a fresh checkout of the review branch. Build and run:

```sh
export TMPDIR=/data1/tmp
t8_source_id=$(git rev-parse --short=12 HEAD)
make -j8 all EFS_GIT_ID="$t8_source_id"
make -j8 efsd tests/faults/efsd tests/test_query_delta EFS_GIT_ID="$t8_source_id"
python3 scripts/evidence/t8/run_loaded.py /data1/efs/evidence/t8-reproduction
```

The [committed driver](../../../scripts/evidence/t8/run_loaded.py) starts probes
at an explicit recipe hand-off, uses no sleep to order them, and writes full logs,
source/binary identities and every verdict outside Git. It runs five full passes
and returns nonzero if any full run, assertion, identity or margin check fails.
For counts, separately run `strace -c -f -o query.strace env EFS_QUERY_DELTA_DIRS=1
./tests/test_query_delta`, and from the same source directory use
`sudo env TMPDIR=/data1/tmp strace -u admin -c -f -o k110.strace
python3 tests/test_k110_barrier_history.py`. Do not use traced times for acceptance.
Phase observers are retained as text beside the raw captures; reproduction of the
invariants and syscall totals needs only the branch and the commands above.

Raw evidence destination: `/Users/mike/efs-artifacts/agent-T8-20261128/`.
`SHA256SUMS` digest: `dd833d6673ea9683815b447357aabce7255212f123e3e66348c23b96f6bad978`. Host capture path was `/data1/efs/evidence/agent-T8-20261128/`; its verified
Mac copy is retained and the host copy was removed.
Profiling executables were pruned after recording their hashes in `PRUNED.txt`;
fixtures and binaries are regenerated from source, not committed captures.
Cleanup: all 439 inventoried T8 scratch entries and 28 task-owned build/source/helper
paths removed, with 752 fixture text logs retained. No owned EFS processes or
FUSE mounts remained. The pre-existing wrapper fixture under `~/build/tmp` was
preserved. The host evidence copy was removed after all 1,035 files passed Mac
checksum verification, and the verified T8 lock was released. The final mount
audit corrected an overly broad classifier that included the `fusectl` control
filesystem; cleanup completed using exact filesystem types.
No K row promotion or new candidate-plan line is proposed; existing G routing stays.

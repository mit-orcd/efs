# Three structure walkthroughs — November 12

W171 follow-up. Focused validation: PASS for all three tasks on Linux.
Clean-source `make -j4 test-all`: exit 0 on `bd9fb86e1` (intel1);
RDMA hardware, RDMA Memcheck and external cluster-script checks remain NOTRUN.
See the full-suite follow-up below for scope and preserved failures.
The original Mac run below remains recorded, including its NOTRUN results.
PUT pipeline completion is now isolated and regression-tested; no product
behavior change, live release qualification or reader-efficiency gain is claimed.

Original walkthrough source: devel `41177a705`; branch `devel-split`. Environment: local macOS,
Apple clang, no cluster, mounts, transport, data quota or live workload.
The walkthrough uses the [three task cards](../../how-it-works/structure-validation.md).

## Answers verified against source

| Task | Result and boundary |
| --- | --- |
| Read-proof failure | The request checks the published role before using a covered floor on each loop pass; term/context changes refuse the proof. A published view is a copy, not a lifetime lock. Wakeups depend on group-view publication; shutdown depends on handler draining before host destruction. `read_proof.h`, the request loop in `read_proof.c`, `group_view.h` and the host bridge are the necessary route. The extraction makes the request-side task local; it does not make shutdown local. |
| PUT completion/error | `dcache_flush_complete` uses `dcache_flush_keep` to restore dirty state on an ordinary failed PUT, frees and clears the copy, then closes the window. `flush_pipe_drain` retains the first ordinary batch error. A confirmed removed inode takes the separate retirement/writeback-error path. A closed window does not prove REPORT publication. The route needs `put_window.h`, the PUT lifecycle, and the keep/drain/retirement functions in `write.c`; the window owner alone is insufficient. |
| Apply visibility | `host_apply` opens the scope and passes a cursor only for success. `efs_kv_lsm_apply_end` discards staged rows on abort and releases the writer lock; a successful batch includes the cursor. That does not roll back external counter notes. Readable commit is distinct from WAL fsync under a sync hold. The route crosses host, KV and metadata counter owners as the apply-visibility contract describes. The known-count decrement/abort gap remains outside the documented guarantee; this walkthrough does not close it. |

## Reproduction and results

Runner: `scripts/evidence/structure/validate.py`. It requires built binaries;
commands and test limitations are in the task cards. Raw logs and results:
`/Users/mike/Documents/Codex/artifacts/structure-validation-20261112/`.
`results.json` contains each command, exit, elapsed seconds and full log hash.
Original results remain unchanged, including exit 127 for the two absent
apply binaries; those are NOTRUN, not product test failures.

- Default `make -j4 tests/test_read_proof tests/test_put_window_interface
  tests/test_meta_apply` failed linking `ibverbs` on macOS.
- `make -j4 LDFLAGS='-lpthread -lm' tests/test_read_proof
  tests/test_put_window_interface tests/test_meta_apply tests/test_kv_lsm`
  built the first two. The shared library for the latter two failed compiling
  Linux `cookie_io_functions_t` / `fopencookie` in `src/common/log_ts.c`.
  Both build logs remain in the raw directory's `build/` subdirectory.
- Read-proof interface suite and owner privacy check: PASS.
- PUT-window interface suite and all seven caller scenarios (`ok`, `fail`,
  `retired`, `drain`, `nomem`, `fetch`, `fetch_retired`): PASS.
- Metadata counter and KV apply-scope tests: NOTRUN; run the same runner on
  Linux after building the four binaries. No stubs were substituted to make
  those tests pass on the Mac.

The build and test commands use existing fixtures, with no deployment or
persistent user data. Each runner command has a 180-second bound. Keep the
raw directory; no failed evidence was removed.

## Changes and next decision

The server README now begins with symptom → owner → focused validation,
links the existing lock-order map rather than claiming none exists, and
moves exhaustive interface-case tables to `src/server/testing.md`.
The contracts remain authoritative; the guide does not duplicate their state
machines. A reusable task rubric includes validation reading, rereads and
review corrections, and forbids treating a suggested file list as a reading
measurement.

This is an informed code/test walkthrough, not a blind-reader trial or a
before/after timing comparison. No percentage reduction is claimed. Further
extraction should follow repeated cross-owner investigations. The follow-up
below isolates PUT job completion while preserving publication/retirement
ownership. The remaining reader evidence is an unfamiliar-reader comparison using identical questions on both revisions, including a real
fix and its review corrections. Existing reader-trial evidence is preserved.

Documentation gate: `make docs-check` PASS after regenerating architecture.
The graph is rebuilt with the canonical script; graph tests are run before
commit. Parser coverage gaps remain (including the partial protocol header);
no missing graph edge is treated as proof of missing code.

## PUT completion follow-up

Tested implementation: `18047e35b` on `devel-split` (parent `87105f6c2`).
`dcache_flush_complete` centralizes the submitted pipeline snapshot's result
handling and cleanup. It retires only confirmed removed inodes through the
existing writeback-error path, otherwise keeps/re-dirties the cache body,
then frees and clears the copy before closing the window. The batch retains
its first ordinary error. The not-submitted snapshot after a failed full-pipe
drain still only restores retry eligibility. The inline flusher retains its
separate lock and cache-lifetime handling. REPORT remains publication owner.

Nine caller scenarios now use the real retirement decision with stubbed
getattr/drop/writeback operations. They cover successful pin retention,
ordinary failure, confirmed removal, rejected full-pipe admission, allocation
and fetch failure, mixed retirement/errors, first-error retention across
batches, and retry after unconfirmed STALE/NOT_FOUND. Cleanup assertions run
at window close. This is selected-function testing, not a live publication
or concurrency proof. Three deliberate mutations (omit re-dirty, close before
free, return a retired error) were each rejected by the corresponding test.

Linux environment: `intel2_efs`, Linux 6.12.0-211.67.1.el10_2.x86_64,
GCC 14.3.1 on an Intel Core Ultra 7 256V (8 cores), default
`-O3 -march=native`, pthread and ibverbs linked. The focused commands use
local fixtures, no mounted EFS, live cluster, transport workload or deployment.
The metadata/KV commands use their existing buffered temporary fixtures;
no added data quota or fault mode. The broad suite creates only its own
local daemon fixtures. Scratch source/build tree:
`/tmp/efs-structure-20261112-ObJk7p` (initial snapshot) and the separate
`/tmp/efs-structure-20261112-ObJk7p-final` (exact commit archive).
Raw Linux logs: `/data1/efs/evidence/structure-validation-20261112-followup/`.
Raw local checks and mutation logs:
`/Users/mike/Documents/Codex/artifacts/structure-validation-20261112-followup/`.

Reproduce on Linux from the tested commit in an isolated local checkout:

```sh
make -j4 tests/test_read_proof tests/test_put_window_interface tests/test_meta_apply tests/test_kv_lsm
python3 scripts/evidence/structure/validate.py /absolute/new/evidence-directory
python3 tests/test_client_memory.py
timeout 600 make -j4 test
timeout 1200 make -j4 test-all
```

Each focused command is bounded at 180 seconds by the runner; its results
include commands, elapsed times, exits and SHA-256 log hashes. The original
Mac build failures remain at the original evidence path. An early new-test
compile failed because the fixture redeclared `g_client`; using the actual
`struct efs_client` fixed the fixture before testing. No production portability
stubs were added. Linux focused results close the earlier apply NOTRUN gate;
the known-count decrement/abort gap described above remains outside the
contract, and no full host crash claim is made.

The final archive was imported into a temporary Git repository solely for the
runner's source recording; its synthetic commit is
`eb2aebeafc1c891c09f5eda0ce5cbd2b0a3e091a`. Its source files came from the exact
`18047e35b` archive, built with `EFS_GIT_ID=18047e35b`,
`EFS_GIT_DESCRIBE=18047e35b`, `EFS_GIT_BRANCH=devel-split`.
`final-identity.txt` records compiler/kernel, source and binary SHA-256 hashes.
For example, `src/client/write.c` is
`b4c2642cd75c295c7ff9b6638f06772235b7e50a006ca0bb5fddbde13f340cfe`.
`final-focused/results.json` records all 14 commands PASS; the separate
`final-memory.log` is also PASS. Local `make docs-check` and the canonical
graph rebuild plus all 13 graph tests PASS. Graph parser gaps remain:
partial `include/efs/protocol.h`, 80 symbol-less code files and 1,922 unresolved
calls. They are not runtime proof.

The earlier broad run used snapshot `cdcfb54baf6b` (parent source plus the
initial helper/test patch). Its fast branch failed in `test_rdma_trace.py`:
macOS tar append had included the binary AppleDouble sidecar
`src/client/._write.c`, which that source scanner tried to decode as UTF-8.
`test-all.log` and `archive-sidecars.txt` retain this failure. The final clean
`git archive` has no such sidecars; the same test then passed, without a
product or test exception (`final-rdma-trace.log`).

The clean committed-source fast suite (`timeout 600 make -j4 test`) passed
with exit 0; `final-test.log` retains the full output.

The supplemental `timeout 1200 make -j4 test-all` did not pass: exit 124
at the 1,200-second cap during `EFS_B6_MODES=slow` after the earlier fast
packaging failure. Its long suffix and a full clean-source `test-all` were then
uncompleted; the separate clean-source follow-up below completes the command.
Passing focused/fast checks did not replace that gate. The
intermediate product/test patch against `87105f6c2` is retained locally as
`initial-broad.patch`; it excludes the accidental AppleDouble packaging file.

Both owned scratch builds and source archives were pruned after the tests.
One daemon left by the timeout was identified by its exact executable under
the owned build, terminated with SIGTERM, and verified exited. No foreign
process or existing cluster was stopped. `cleanup.log`, `PRUNED.txt`,
`verdicts.json` and `SHA256SUMS` remain in the Linux evidence directory; the
local evidence directory also holds a downloaded `linux/` copy. Original
Mac evidence was not changed or removed.


## Clean-source full-suite follow-up (November 12)

Verdict: `make -j4 test-all` completed, exit **0**, in **2,685 seconds**
(18:08:25–18:53:10 UTC). Build exit 0. No unexpected test failure required
code changes; this follow-up changes evidence only. The prior archive-sidecar
failure, 1,200-second timeout and original Mac failures remain preserved and
are not reclassified as passes.

Exact source: `bd9fb86e1` on `devel-split`, including implementation
`18047e35b`. Clean `git archive`, never a tar append from the working tree:
SHA-256 `bad701c79f6872bffc6b9ae184dc0bb485700078d4b781d339314997bbd25164`.
Host `intel1_efs` (`intel1`), Intel Core Ultra 7 256V (8 CPUs), Linux x86_64 kernel
`6.12.0-211.67.1.el10_2.x86_64`, GCC 14.3.1, default `-O3 -march=native`.
Build identity `EFS_GIT_ID=bd9fb86e1`, `EFS_GIT_DESCRIBE=bd9fb86e1`,
`EFS_GIT_BRANCH=devel-split`; efsd SHA-256
`9fe368d6828ceace825252077f3e3b9d900402ffadd764ee34637352d24ecd42`.
All-user process inspection found another agent's cluster on intel2, so this
run used intel1, which had no EFS test workload at preflight. No cluster was
deployed or reused. Tests used their own temporary local fixtures, loopback
TCP, and unchanged per-test quotas, buffered/direct-I/O choices, features and
fault settings; this is not a distinct-host or RDMA qualification.

Reproduction (Linux prerequisites: compiler, Python, make, FUSE headers/runtime,
ibverbs development library and permission for the suite's private mounts):

```sh
# Export on the repository host, transfer unchanged, and extract on Linux.
git archive --format=tar --output=source.tar bd9fb86e1
# On Linux, in a new private build directory:
mkdir source tmp
tar -xf source.tar -C source
export TMPDIR="$PWD/tmp"
export EFS_GIT_ID=bd9fb86e1 EFS_GIT_DESCRIBE=bd9fb86e1 EFS_GIT_BRANCH=devel-split
cd source
timeout 1800 make -j4 test-bins
timeout 14400 make -j4 test-all
```

The four-hour outer allowance lets the whole recipe finish; no test's own
deadline, workload or assertion was relaxed. In particular the previously
interrupted B6 slow-destination case passed in 213.0 seconds, with all 22
acknowledged files exact after restart. B6 full passed in 197.2 seconds,
returning ENOSPC while preserving 256 acknowledged files. The final controlled
leaf-I/O traceback is the expected negative control in
`test_posix_phase_trace.py`, whose final verdict is PASS.

**Coverage limits:** the command's exit 0 includes explicit NOTRUN for absent
`/home/efs/git/cluster` operator scripts, missing `valgrind/memcheck.h`, and
no usable IB device (declaration RDMA path, transport and segmented-RDMA
variants). Geometry subreports also list checks intentionally omitted in that
phase, including every-member spread when too few segments exist. These are
retained in the log; neither exit 0 nor the TCP cases qualify those checks.
No unfamiliar-reader comparison or live release qualification was performed.

Evidence on intel1:
`/data1/efs/evidence/devel-split-test-all-20261112/` (build and complete test
logs, environment, archive/binary hashes, verdict, before/after process
inventories, mount inventory, cleanup, fixture-log archive and `SHA256SUMS`).
The completed test log SHA-256 is
`42d190f74aeb5a7cfd72fa5b022205684983b2e9c9f6182dc94d1e1878ca1ade`.
A local text-evidence copy is under
`/Users/mike/Documents/Codex/artifacts/devel-split-test-all-20261112/`.

Cleanup: no process used the owned executable paths or working directories,
and no mount remained beneath `/tmp/efs-split-all-vQi33dii`. No signals were
needed. Fixture logs were archived and the archive listing verified; all
retained files were hashed and checked before the owned build, source tar
and synthetic fixtures were pruned. `cleanup.log` and `PRUNED.txt` record
this. Other users' processes and clusters and all prior failure evidence were
left untouched.

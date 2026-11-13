# Read-proof live shutdown and Linux qualification — Nov 13

## Latest-source full run: failed inventory gate, then host-limit stop

**Nov 13 12:33 UTC verdict: FAIL on `b3dadd80014688377e96ed95ecaa82072561de1c`
for a stale generated header; remaining long tests INCOMPLETE.** The earlier
source-specific passes below remain valid, but are not a full latest-source
qualification. Fix `31d9f8201` regenerates `include/efs/settings.h` from the
settings inventory: `EFS_SETTINGS_FAULT_HOOKS` is 70, not 69, after the read-proof
fault hook. Local baseline generator check fails identically; after regeneration,
`python3 scripts/gen_settings.py --check` and `python3 tests/test_env_inventory.py`
PASS, including negative controls. No production algorithm changed. A fresh
full clean-source run on the fixed revision is **NOTRUN** pending a permitted
host window; do not repeat the unchanged failing source.

Source was `git archive --format=tar.gz b3dadd80014688377e96ed95ecaa82072561de1c`.
The copy completed and SHA-256
`e6a1d196544689d6ec64cb922819101cf4cda494debb621fb6dd7203cf15ba56`
was checked on xorinox **before extraction**. All-user process preflight found no
active EFS workload; existing VMs were untouched. `/home` had 793 GiB free;
the root `/tmp` had only 12 GiB. Same kernel/compiler/hardware as below. Owned
root `/home/efs/latest-full-b3dadd800-20261113`, with both `TMPDIR` and
`EFS_TEST_STORAGE_TMPDIR` set to its `tmp` subdirectory. Build identity was
`b3dadd800` / `devel-split`. The exact commands were:

```sh
timeout 1800 make -j4 test-bins
timeout 14400 make -j4 test-all
```

Build PASS (43 s, exit 0), including the new live-shutdown caller. The suite's
parallel fast branch failed at Makefile line 536, `scripts/gen_settings.py --check`
(log lines 80–94). The long branch continued and passed through K41. The newly
communicated xorinox 300 s run limit arrived when this run was already seven
minutes old. Only its verified `make` PID 394224 was paused to stop further
dispatch. K37 finished just before that boundary; active K41 child 411183 was
allowed to finish normal fixture cleanup, then only the paused make was
terminated. The suite recorded exit 143 after 447 s; total build/run was
12:25:48–12:33:58 UTC (8m10s). A post-stop full-log audit discovered the earlier
fast-branch failure; the initial interruption-only interpretation was corrected
in the retained chronology. Exit 143 is not the original test failure's code.

This run did not reach the new live read-proof shutdown test or the new PUT
settlement test, and did not complete the suite's RDMA/other skip inventory.
The prior targeted sanitizer passes below are distinct evidence. No fresh long
xorinox/nuc run is permitted under the 300 s limit; fstor007/node9900 require a
coordinated gap between other gate runs. No merge, push or change to `devel`.

Raw evidence and hashes:
`/data1/efs/evidence/latest-full-b3dadd800-20261113` and
`/Users/mike/Documents/Codex/artifacts/latest-full-b3dadd800-20261113`.
`test-all.log`, `STOP-REASON.txt`, timestamps, archive/input/binary fingerprints,
and `SHA256SUMS` retain failure and interruption independently. Normal daemon
SHA-256: `8d3f0b59fbaf6f228eb581a3bc3560c3dcf163e8e7f19c4aa53f842add5caf3a`.
After checking all-user processes and mounts, the owned source/build/runtime
root was removed; `PRUNED.txt` records it. No owned daemon, client or mount
remained. Failed source is reproducible from the exact committed archive; no
runtime-store investigation is needed for this generated-header failure.

## Earlier targeted and full-source results

**PASS: real daemon read-proof shutdown schedules, including Linux ASan/UBSan
and TSan.** W171 structure task #2 follow-up to the
[local interface schedules](read-proof-lifecycle-20261112.md).
The [ownership guide](../../how-it-works/read-proof-lifetime.md) now includes
actual daemon evidence; the host teardown order is no longer supported only by
a source trace. Normal runtime behavior is unchanged. Two `EFS_FAULTS`-only
file barriers make the existing borrowing obligations observable.

## Actual shutdown boundaries

`tests/test_read_proof_shutdown.py` forms a private three-member TCP cluster for
each case, with two metadata groups, leader placement on member 1, 1 GiB quota
per member, two writers and discovery disabled. GC is disabled only in this
fixture. There are no FUSE mounts. After formation it arms one fault file and
sends exactly one declared RPC from the separately built C caller:

1. Hold an admitted proof on the leader. Signal its daemon, observe leadership
   relinquishment and the real handler-drain wait, require both request and
   daemon still live, release the proof, then require one typed response, EOF
   and orderly exit with durability barriers completed.
2. Hold the actual second helper for a follower's pair proof. Reach the same
   real handler-drain wait, release it, and require exactly one response, EOF
   and orderly exit. Teardown cannot overtake the borrowed helper task.
3. Hold that helper through a 6000 ms total shutdown deadline. Require exit 3
   from handler-drain and `not_reached` for PUT sync, reclaim journal and usage
   flush; the caller must lose its connection. Forced shutdown does not free
   shared state under the outstanding handler.

The normal runs took about 5.1 s / 5.6 s from signal to exit; forced drain took
4.8 s (its phase deadline precedes the total deadline). Barriers are explicit
ready files and daemon progress records; 10 ms polling does not infer ordering
from elapsed time. The fault hold has a 20 s failsafe. This proves selected
schedules, not every shutdown worker/phase, transport fault or distributed
ordering. Separate-host/RDMA qualification remains **NOTRUN**.

## Source, results and failures

- Ordinary live run: production/test changes committed as `61450ad81` over
  `000aa73c6`; built from that clean base with the exact changed files overlaid.
  `source-first.sha256` / `source-second.sha256` retain the precise inputs.
  First run FAIL because the caller asserted NOT_PRIMARY only. The existing
  contract allows a coherent proof acquired before demotion to succeed; the
  corrected oracle accepts OK with nonzero index or NOT_PRIMARY/BUSY with zero
  index. No production fix. A fresh second fixture passed all three cases.
- Clean-source `87ace2228`: targeted Linux ASan/UBSan PASS (2 entries: 42-case
  read-proof interface and all three live shutdown cases); targeted TSan PASS
  (same 2 entries). The client is built with the tree's sanitizer flags, fixing
  the test-build boundary rather than linking an ad hoc uninstrumented caller.
  Build times 252 s ASan / 87 s TSan; test times 30 s / 38 s. The standard
  harness disables TSan deadlock detection; this is race/memory evidence,
  not a deadlock qualification or the complete sanitizer lane.
- Clean-source Linux full `test-all`: **PASS**, exit 0 on `000aa73c6`.
  One build/run, Nov 13 05:07:41–05:57:31 UTC (49m50s including build).
  Commands: `timeout 1800 make -j4 test-bins`, then
  `timeout 14400 make -j4 test-all`, with both temporary-directory variables
  set to `/home/efs/readproof-20261113-000aa73c6/tmp` and build identity set to
  `000aa73c6`/`devel-split`. Source came from `git archive 000aa73c6`.
  This predates the additive live-shutdown hooks/test and PUT-test changes;
  those exact later commits have the targeted qualification above and in the
  [PUT transfer report](put-report-transfer-20261113.md), not a second full run.
  Explicit NOTRUN: RDMA declaration/frame, transport and segmented modes
  (no usable IB device); external stop/remount scripts (absent
  `/home/efs/git/cluster`). RDMA qualification-script checks pass only their
  harness logic. Separate-host, full sanitizer lanes and soak remain NOTRUN.
  Expected negative-control FAIL/traceback text in the log is not a suite
  failure. Existing live K43 coordinator loss during REPORT passed with exact
  16 MiB readback; this does not substitute for every PUT/REPORT interleaving.
- Local 42-case interface, privacy checker, test-recipe catalogue and budget
  checks PASS. Initial docs check found stale generated architecture after the
  new setting; regenerated from source. Intermediate checks also reported links to
  not-yet-written evidence pages and the missing fault-helper concern entry;
  completed those records and regenerated the diagnostic index. Final
  `make docs-check` and all 13 graph checks PASS; all failing logs retained.

## Binary fingerprints

SHA-256 of `tests/faults/efsd` on clean `87ace2228`:

- ASan/UBSan: `351640d9705301f71fe0a6e4284bdf5cdce6042bdb538ba59765e0e86a4a995b`
- TSan: `d2e13877352efbf1b67bd0c5d1d520fc6c8591d652118ef4e88872b43fe743ab`

The ordinary full-suite `000aa73c6` daemon SHA-256 is
`a358771f2a22d793f10c8b02f3efbb807eba45a5659092542ad0b93583583d12`.
These are separate builds; the full suite does not silently qualify later commits.

## Reproduce and clean up

Linux prerequisites are those of `make test-bins` (C compiler, pthreads, FUSE,
RDMA libraries and Python). Use a fresh archive/checkout of `87ace2228`. Inspect
all-user processes and free space first; use an owned scratch root with room
for the build and fixtures. This run used `/home/efs`, not the small root `/tmp`.

```sh
export TMPDIR=/absolute/owned/root/tmp EFS_TEST_STORAGE_TMPDIR=/absolute/owned/root/tmp
mkdir -p "$TMPDIR"
export EFS_GIT_ID=87ace2228 EFS_GIT_DESCRIBE=87ace2228 EFS_GIT_BRANCH=devel-split
make -j4 test-bins
EFS_TEST_KEEP=1 python3 tests/test_read_proof_shutdown.py
EFS_SAN_ONLY='read_proof_interface read_proof_shutdown' EFS_SAN_JOBS=2 \
  EFS_SAN_LOGDIR=/absolute/owned/root/asan bash tests/sanitizer_check.sh asan
EFS_SAN_ONLY='read_proof_interface read_proof_shutdown' EFS_SAN_JOBS=2 \
  EFS_SAN_LOGDIR=/absolute/owned/root/tsan bash tests/sanitizer_check.sh tsan
```

The test cleans only its own processes; successful fixture stores are removed
unless `EFS_TEST_KEEP=1`, and failures are retained. Save daemon/client logs,
`efsd.exit`, source/binary hashes and failing outputs before removing owned
stores/builds. Confirm no process or mount references that root before cleanup.
Never signal a host-wide daemon match. In this run no other cluster or VM was
touched; all completed live/sanitizer roots and the full-suite root were
checked and removed. No owned daemon/client process or mount remained.

Environment: xorinox Linux x86_64, kernel 6.12.0-211.67.1.el10_2, GCC 14.3.1,
16 CPUs / 60 GiB RAM. Private loopback TCP, ordinary buffered store I/O, no RDMA
or mounted client workload in these three cases. Evidence outside Git:
`/data1/efs/evidence/readproof-live-20261113` (both ordinary attempts),
`/data1/efs/evidence/readproof-san-20261113` (sanitizer builds/results),
`/data1/efs/evidence/readproof-20261113-000aa73c6` (full build/suite), and
`/Users/mike/Documents/Codex/artifacts/read-proof-live-shutdown-20261113`
(local checks/cleanup method). Remote `SHA256SUMS`,
`pruned-source-binaries.sha256`, retained text logs and exit records identify
inputs and outputs. `PRUNED.txt` records removal of completed source/build
roots, sanitizer probes and runtime stores; failures and their hashes remain.

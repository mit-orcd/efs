# U5: append-failover writer lifetime and settled final fsync

Finish and merge onto wave 105: [u5-k110-finish-20261119.md](u5-k110-finish-20261119.md).

Purpose: K110's settled combined-2k harness, tests/docs only. Initial local regression
PASS; November 19 Linux qualification is recorded below (supersedes the earlier
AMD-only NOTRUN). No K110/K129 policy,
status, ledger or product change. This page does not supersede historical runs.

## Source and operation order

Pinned base `00d306feaf35400913ce9c24749470b11b858164`, isolated branch
`u5-writer-settle`. Initial candidate bytes are retained in raw `candidate/` copies, diff and full
SHA256SUMS. The initial macOS attempt produced no product binary; the exact
November 19 Linux tested commit and successful binary identities are below.

The apparent conflict is resolved by distinguishing **close** from **final
fsync**. Close must precede the ready gate; final fsync must follow it. At the
pinned base Task GH already closes before the gate, but reopens before signaling
ready. A failed reopen raises out of `writer_main` before ready/result delivery.
This change defers reopen until the go event and includes reopen in the final
operation's error handling. A failed reopen records its errno in
`final_fsync_errno`, names the failed operation in errors, and returns the writer
result; it cannot be counted as a successful fsync.

Order with `--settle-before-fsync`:

1. Complete the original writes, injected reservation losses and configured
   intermediate fsyncs; preserve their accounting.
2. Close the append descriptor, retaining a close error as a writer error.
3. Signal ready and wait with no descriptor. Other writers can finish without
   this writer retaining append ownership. The controller stops only after all
   writers signal ready, joins the failover loop, checks recovery counts against
   kills and checks leaders. Existing failure checks/bounds remain intact.
4. After go, reopen, call the actual final fsync, record errno/duration, then
   close. A reopen failure is an explicit failed final operation.
5. Preserve both post-fsync observations and warm-primary/warm-peer/cold exact
   content/accounting checks, including SHA256 equality. Post-fsyncs remain
   observations, as in the original recipe; they do not excuse a failed final call.

Current source trace: `efs_fuse_flush_ino` in `src/client/efs_fuse/write.c`
flushes/reports and retains errors; `efs_fuse_fsync_ino` also calls
`efs_client_data_commit(file)` for per-inode durability proof. Publication is not
that proof. `append_foreign_open` in `src/meta/meta_apply/append.c` refuses foreign
OPEN reservations. `efs_fuse_release_ino` in `release.c` handles the last-open
lease edge. The historical mechanism and runs are in
[k110-rdma-kill-20261112.md](k110-rdma-kill-20261112.md), especially “Idle appender”
and step 5. No claim is made that the historical stall was reproduced on this
base or that merely opening a fresh descriptor creates an OPEN reservation.

## Deterministic checks

`python3 tests/test_append_failover_settle.py [path/to/append_failover.py]`
executes real `writer_main` with syscall/gate doubles; no cluster, sleeps or
scheduling race. Cases cover reopen failure, success, close failure, final-fsync
failure and the unsettled path. It asserts writes/acknowledgements, gate ordering,
actual final fsync invocation, descriptor cleanup and result/error delivery.
A five-second catalogue ceiling was added; no existing bound changed.

Final regression: base FAIL (unhandled injected ESTALE at pre-gate reopen),
candidate PASS. Three source mutants compile and fail behavioral assertions:
retaining the writer descriptor at ready, omitting the final fsync, and hiding
its operation errno. No hangs or compile failures count as mutant kills.
Original and final logs are retained independently after refining the regression
case order. The doubles establish harness behavior, not EFS runtime correctness.

Passed: accounting regression; settings generator check; test recipe coverage and
budget check; test selector check; `make docs-check`; canonical graph rebuild and
`python3 tests/test_code_graph.py` (13 tests). Graph regenerated again after the
last regression refinement; final graph checks are retained separately.

Initial macOS attempts, once each: `make all`, `make test`, `make asan-check`,
`make tsan-check`. All return 2 on that workstation because Linux `cookie_io_functions_t` /
`fopencookie` are unavailable in `src/common/log_ts.c`. Sanitizer build logs are
retained; no sanitizer runtime test passed. These setup failures do not qualify
the candidate. No workaround, budget increase or repeat-until-green was used.

## Initial owed live recipe and safety prerequisites (superseded below)

NOTRUN: original combined-2k settled TCP, relevant live K110 tests, Linux full
build/test and sanitizer runs. AMD inspection through approved SSH failed with
`Network is unreachable` before any remote command. No source was transferred;
no remote cooperative gate or host reservation was acquired. U1 retains first
AMD priority. RDMA and distinct-host runs are NOTRUN without an approved host plan.

Use only fresh `~/efs-U5/` and `~/efs-artifacts/U5-20261118/`, TMPDIR outside
Git. Before transfer/execution inspect all-user workloads, mounts, ports and
six-task/investigation gates; atomically acquire
`/tmp/efs-five-tasks-20261118-amd.lock` with task/PID/path identity and recheck.
This gate is not an exclusive reservation. Do not run timing with overlap;
monitor overlap throughout. Do not use /data1, /data2, ports 17432–17435 or foreign
trees/processes/stores. Build fresh ordinary and `EFS_FAULTS=1` trees from this
commit, recording complete source/binary/compiler/library hashes. Retain detached
runner exit records; preserve failures; stop only exact owned PIDs and use
`edelete` only on exact owned trees after mount/process checks and evidence save.
Do not reuse historical runners that delete taskGH paths.

Original command from `scripts/evidence/task-gh/k110-settled-tcp.cmds`, with
`F=$HOME/efs-U5/faults` and a fresh non-Git `T=$HOME/efs-U5/tmp/combined-2k-N`
for each of its three prescribed runs, `TMPDIR=$T EFS_TRANSPORT=tcp`:

```sh
python3 tests/live/append_failover.py --root "$T/run" --port 19500 --rel "$F" --records 2000 --writers 4 --peer-writers 1 --lose-reserve-every 97 --lose-reserve-max 4 --failover kill --interval 4 --first-event 3 --down 5 --settle-before-fsync --post-fsync
```

Retain the existing documented 600-second settled command cap, every exit code,
stdout, daemon/client logs, report JSON and writer progress. Do not reduce records,
faults, outage/hold duration or raise bounds. Expected: 400 records attempted per
writer (four main and one peer), injected losses accounted, every final fsync
errno 0, both post-fsync errno 0, and exact warm-primary/warm-peer/cold contents
with equal hashes, all original availability/latency/failover checks passing.
Any surviving dead-owner refusal is reported, not fixed by automatic fencing.

## Evidence, conflicts and cleanup

Raw evidence outside Git:
`/Users/mike/Documents/Codex/2026-11-18/U5/evidence/`.
`SHA256SUMS` records full hashes of logs, commands/results, baseline source archive,
exact candidate source/test, mutant sources and Python executable identity.
The reusable handoff alongside it records final branch/base/head and manifest hash.
Raw product binaries: unavailable (build setup failure), not substituted by old
binaries. The immutable base archive preserves the original source.

Symbols touched: `writer_main`, `main`'s settle option help; new regression's
`run` and syscall/gate doubles. Shared edits: one Makefile test command and one
`tests/budgets.tsv` row, plus canonical generated graph files. Siblings may touch
those catalogues/graph outputs; the lead should regenerate the graph after any
integration. No `raft_host.c`, namespace/apply, opid or K129 product change;
no sibling dependency or merge. No K-row, README or ledger edits.

Initial local-only cleanup: no remote process/mount/store was created in that
attempt. Local commands completed; no cluster was started on macOS. Shared `/Users/mike/git/efs` remained read-only, including
its pre-existing uncommitted files. Own failed-build objects remain in the
isolated ignored build tree and sanitizer-created temporary build directories
(named in the retained sanitizer logs); raw evidence is retained. No deletion, push, devel
merge or foreign-process cleanup was performed.

## Resume review: availability and combined failures

The follow-up commit extends only the deterministic regression and generated
graph. The harness implementation remains byte-identical to `ce77cae0a` (SHA256
`27604d4d6c8c6463da353683b627a7b959003bd0313e738652853116fb530e7c`).
Nine cases now feed each writer result through real `account` and `availability`:
correct contents cannot excuse a pre-gate close, final close, reopen or fsync
error. Combined pre-gate-close plus reopen/fsync failures preserve both errors;
operation-specific errno strings are checked. Additional executable mutants
that always pass availability or suppress final-close errors both fail assertions.
Base still fails with unhandled injected ESTALE; candidate passes. Raw follow-up
commands/results, test/source/interpreter hashes and logs are preserved under
`evidence/resume-1/`, separate from all initial evidence.

Two bounded approved AMD preflight retries, separated by local regression,
mutation, graph and recipe work, failed before remote execution with
`Network is unreachable`. No ORCD alternative or remote workload was used.
Known macOS product-build failures were not repeated. Live qualification and
product gates remain NOTRUN/setup-failed as above. An immutable archive/hash and
bounded Linux command plan is retained externally with the reusable handoff;
it is preparation, not evidence of Linux execution or a host allocation.

## November 19 ORCD qualification

The user's later ORCD-only host assignment supersedes the AMD lane above; no
further AMD/intel/nuc/xorinox retries. fcstor012 was reached through the existing
shared master, positively verified as SSH PID 77359 with one established TCP
connection to `18.13.54.160:22`. A missing-socket local test used an INNER
`ProxyCommand=/usr/bin/false` and proved no live-login dialing. No shared master
was created, replaced or closed. Full read-only inventories were retained before
and after atomically acquiring the U5 cooperative fcstor012 gate; no foreign
workload, EFS mount or EFS listener was observed. The gate is not an exclusive
host reservation. All-user process/gate overlap monitoring runs during stages.

Tested source is exactly `f49815c392c6b4bc8a9a08a9a30de4b91e502e54`, transferred
as an immutable Git archive, never as a macOS working-tree tar. All subsequent
repository additions in this section are reproduction scripts/evidence/graph,
not changes to the tested harness or product. Private source/fault trees and
fixtures are under `/tmp/efs-U5-20261119-f49815c39`; external raw records on
fcstor012 are `~erbmi1/efs-artifacts/U5-20261119/`. No data root, foreign tree,
protected port, other agent's cluster or ORCD host was used.

Environment: AMD EPYC 7402P, 24 CPUs, 250 GiB RAM, RHEL-family Linux, GCC 11.5.0,
Python 3.9.25; local XFS `/tmp`, loopback three-member TCP topology, direct FUSE
I/O, 8 GiB/member quota as the unchanged harness default. A clean recorded
system environment is used. System fuse3 3.10.2 is insufficient; the historically
cited 3.16.2 prefix was read-only input to a private copied prefix. Only the copy
was patched, as in the historical recipe; full dependency and binary hashes
are retained. Both ordinary `make -j8 all` and the separate fault-enabled
`efsd efs-fuse efs-mgmt` build passed. Linux candidate/accounting checks passed;
the base failed with injected ESTALE and five compiled behavioral mutants failed
behavioral checks, with exact
source/test/interpreter hashes. Setup failures and timeouts never count as kills.

Preserved setup failures: optional absent-path inventory probes returned 2;
the initial uppercase Screen `-DmS` launcher hit the 45-second local connection
limit while the remote bounded build continued and passed (not restarted);
the first clean-environment live launch omitted `/usr/sbin`, so `ss` was missing
and it failed before any daemon/writer. The standard tool path was verified,
PATH corrected in a new runner/phase with new fixture paths and receipts; source,
binaries, workload, faults and limits were unchanged. A fixture-recreation helper
first refused an ambiguous close-block mutation; the anchor was made precise,
and all six recreated fixture sources matched the actual Linux inputs byte-for-byte.

Reproduction scripts: [U5 runner instructions](../../../scripts/evidence/u5/README.md),
[qualification runner](../../../scripts/evidence/u5/linux_qualify.py),
[Linux regression runner](../../../scripts/evidence/u5/linux_regressions.py),
[fixture reconstruction](../../../scripts/evidence/u5/prepare_fixtures.py).
No reproduction depends on an unavailable private capture. The runner keeps
all stage commands/environments/PIDs/exit records, source and binary identities,
fsync/results and original exact-content/accounting checks. The first live
setup attempt and its corrected-environment attempt have separate immutable
records. RDMA and distinct-host qualification remain NOTRUN.


### Completed Linux results and remaining blockers

The three prescribed corrected-environment `combined-2k` runs finished once each:

| Run | Overall | Final fsync errno (writers 0–4) | Both post-fsyncs | Exact content/accounting | REPORT gate |
| --- | --- | --- | --- | --- | --- |
| 1 | FAIL | 0, 0, 0, 0, 0 | 0, 0 | PASS | 7,465 ms, one crossed event: over unchanged bound |
| 2 | PASS | 0, 0, 0, 0, 0 | 0, 0 | PASS | PASS |
| 3 | PASS | 0, 0, 0, 0, 0 | 0, 0 | PASS | PASS |

All 15 final calls and six post-fsync calls succeeded. Each run attempted 400
records per writer, acknowledged 1,996 records overall, and retained exactly four
injected holes in 2,000 blocks / 8,192,000 bytes. Availability, failover exercise,
no REPORT receive-timeout retries and every original exact-content check passed.
No dead-owner refusal was observed. Run 1 is still an overall FAIL: its REPORT
latency is not excused by correct contents/fsyncs or by later passing runs. No
threshold, hold, fault count, workload or product/K129 policy was changed.

Full final bytes were captured by separately logged clean read-only restarts of
only these owned stores after workload verdicts. They match their original cold,
warm-primary and warm-peer hashes exactly; each file is 8,192,000 bytes:

- Run 1: `a5aaa47c46710dfb3c8971deb6f6b91678d6412d16e69a837f009e9b8bedbd3c`
- Run 2: `34b571ffaae1fa5500b07534ddefd73e08bacd11e53e11656c8eb39d7b2d0cf5`
- Run 3: `2318d175f1486e85f158cc0c2c05582b19d75d42d38f4d703648cbb78d1e3d8e`

Ordinary and fault-enabled Linux builds PASS. The separate K110 barrier-history
live regression PASSes under its unchanged 10-second catalogue limit (7.824 s
wall, test reports 5.8 s and 50 predecessor-barrier-proven fragments, none lost,
no degraded mark). Its initial missing-`tests/faults/efsd` setup attempt is kept;
full `make test` built that prerequisite before this first actual K110 execution.

Full `make -j8 test` was attempted once and returned 2 after 178.3 s at
`tests/test_kv_key_prefix.py`: functional controls printed PASS, but the sanitized
binary died because LeakSanitizer could not attach/suspend threads (host ptrace
restriction). It did not complete; the remaining fast-suite commands were not
run. No repeated make-test attempt, weakened sanitizer or host-policy change.
Product `make asan-check` and `make tsan-check` were each attempted once: both
return make rc 2 with underlying NOTRUN rc 3. ASan's independent probe encounters
the same LeakSanitizer fatal thread-attachment error; TSan cannot link missing
`/usr/lib64/libtsan.so.0.0.0`. No product sanitizer tree/runtime suite was qualified.
Original probe source/logs and every setup/gate failure are retained externally.

Thus U5's lifetime ordering, final-fsync proof, exact contents and deterministic
regressions are supported, but **full qualification is not PASS**: the original
REPORT-latency gate fails 1/3 and full test/sanitizer gates remain blocked by host
runtime restrictions. No K row was changed. Separate `sigkill-8k`, RDMA and
multi-host qualification remain NOTRUN on this tested source. The external gate
blockers are reported rather than bypassed or repaired by out-of-scope product
changes. All monitored stages report no foreign overlap.

Exact byte retention uses [the contents capture script](../../../scripts/evidence/u5/capture_contents.py). Checked pruning and identity verification use [the exact-owned cleanup script](../../../scripts/evidence/u5/cleanup.py). The first completed-doc check reported these two new scripts as orphans; explicit links were added, with the failed check retained.


### Final identities, raw retention and checked cleanup

The final source audit compared 7,130 archived-file instances across ordinary and
fault source trees with the immutable transferred Git archive: zero mismatches.
The final local graph manifest matches all 1,819 selected inputs, including the
new reproduction helpers; the canonical graph regression suite passes 13 tests.
The tested product, harness, regression, Makefile and catalogue bytes are
unchanged from `f49815c392c6b4bc8a9a08a9a30de4b91e502e54`; the final branch adds
only reproduction helpers, this evidence and the corresponding graph snapshot.

Full binary identities (SHA256):

| Build | efsd | efs-fuse | efs-mgmt |
| --- | --- | --- | --- |
| ordinary | `2a5e670e9f653ea37da55a8849bdccac42cd8baf397802f850ae33b744e3526b` | `bd5a7b34b0a5d18ab3b14242cf4adcf3a8e09222abe682365c78a8e8bf0b9737` | `bf7a6d76a80673168fe0c602ef0d1ba9ce8895637141686c2b82df113758aacf` |
| fault-enabled combined-2k | `cd138dfea06db254d811aff0c49d3b11b284560b637e098f775aae3f6ad49990` | `96c926fe7d78f9f77164b2514507e8dda9f2c1d567965735a2ae9dadca5bfa51` | `3e10365587de8e9300352a5ce0e5b733f784a2e5e1428fe5423f3480edb0a1c5` |

The ready K110 fault daemon is
`4f892132af93b6cf744344578d341feb496bab41cbfc3f5227c5c3eb59e41c72`.
Runtime probes never produced qualified product sanitizer binaries; this is not
substituted with the ordinary/fault binary identity.

Final Linux raw evidence: `/home/erbmi1/efs-artifacts/U5-20261119/` (fcstor012),
475 files indexed by `SHA256SUMS`, whose SHA256 is
`a1a216598a250daf1ae6ac021187ce231641fe92888de86281f1dbb1a85276e2`.
A local retrieved copy is under
`/Users/mike/Documents/Codex/2026-11-18/U5/evidence/orcd-20261119/`.
All prior Mac/AMD failure evidence and original manifests remain unchanged in
the earlier paths above. Controller launch/setup failures, exact original and
corrected runner sources, baseline/five mutants, commands/environments/PIDs,
full logs, original and corrected K110 attempts, runtime probes, content bytes,
overlap records, source/dependency/binary hashes and cleanup receipts are retained.

Cleanup PASS: all detached runners exited; exact-owned process/mount inventory
was empty before deletion. Source/binary identities and text evidence were saved,
and the three requested byte snapshots rehashed. `edelete --force --delete` was
called only on `/tmp/efs-U5-20261119-f49815c39`, then only the identity-checked
U5 fcstor012 gate was removed. Post-check confirms no owned process/mount and
both paths absent. `PRUNED.txt` records removal of reproducible source/build/store
bulk. Explicitly requested final byte snapshots are kept outside Git for the
open REPORT-latency finding; no raw output is committed. No foreign process,
store, cluster, reservation or shared master was altered. No merge or push.

# D39 coverage and test efficiency qualification — 2026-11-30

The harness changes are qualified with explicit exceptions below. All existing
coverage and time limits remain. Source-bound original failures are retained;
these results do not close unrelated release gates.

The scoped timing, deferred-close and hardware exceptions recorded here are
resolved by the [follow-up qualification on f3a09e907](test-gates-20261130.md).
The original source-specific results below remain unchanged.

## Recorded qualification of the earlier candidate

Tested canonical base: f1d2ead3fa7d7cc7c5ad5716597a7536bb76caaf.
Subsequent devel 93154ed2586d586b0adc04972cc3d9b79681186a records cleanup only;
its four changed documentation files affect no graph input or runtime/test code.
It is incorporated without relabeling or restarting the frozen code run.
Frozen combined code source: d2bd3afc6d1c1202378b0203050ba60936aecf8a.
Tree: dbf52a89e78db260464d0623272e0df4f29e4a61.
Product and core model bytes are identical to this canonical base; only the
reviewed harness, tests, catalogue and documentation differ. The incoming
permission/REPORT changes are independently source-bound in the Windows
qualification report; they are now composed with these harness changes.

Native on fcstor005, exact combined source above:

```text
TOTAL 981 FAIL 0 NOTRUN 1 STATUS INCOMPLETE (1090s) OVERBUDGET 3 HOSTLIMIT 1 BUILD 0s
NOTRUN	286	python3 tests/test_qualify_rdma_live.py	PASS test_qualify_rdma_live (RDMA hardware runs NOTRUN here)	host limit
OVERBUDGET	464	33.6	30	python3 tests/test_pack_compact_progress.py
OVERBUDGET	918	46.4	35	python3 tests/test_k36_recovery.py
OVERBUDGET	945	10.1	10	./tests/test_txn_retire
```

Recipe, generated-settings and docs checks all exit 0. All six new regression commands and the five incoming Windows regression commands remain in the full catalogue.

The unchanged K36 case also ran alone on this exact source: 24.093/35s, exit 0. Its pooled46.4/35s overrun remains recorded; one idle pass does not prove the cause or erase the full-run timing failure. No schedule or deadline changed.

| Final live mode on fcstor009 | Exit | Seconds |
| --- | --- | --- |
|Ordinary GC|0|43.867|
|WAL-tail recovery|0|54.128|
|KV-WAL persistence|0|17.586|
|Applied replay, default|0|23.141|
|Expiry|0|95.527|
|Session append|0|55.931|
|Deferred close|1|192.089|
|Applied replay, cursor request|0|22.841|

Focused: all 11 commands PASS. D39 three shards took 37.506/14.631/7.974s under unchanged 45/25/10s limits; serial reference 162.795s PASS. Final coverage is independently audited in d39/final-a8-coverage-audit.json.

Normal efsd SHA256, native: `5b222717c301041b77ece1392ba5c4459604e1464490ef4d610aec94b2fd02ab`; live: `63d426721cba6a3812007111bb490021e54f8f2713ff3d591d14af9f425be75c`. Full per-binary before/after hashes, exact commands and all tracked source hashes are in phase identity/complete manifests, verified SHA256SUMS and collection manifests.

The three-shard D39/serial model, original failures and fixed source identities remain distinct. No whole-suite speedup or completed release qualification is inferred. The known deferred-close failure is retained if the final table reports exit 1.


The final publication must be a documentation-only descendant of this tested
source. Record the actual merge identity/equivalence in merge-record.json and
actual deleted paths in PRUNED.txt after cleanup.

## Scope and preserved coverage

The D39 shard dispatcher previously ran random_interleavings in only shard 0,
then partitioned its seeds again: the three-shard gate covered 30 of 90 intended
seed/topology pairs. It now runs that dispatcher on every shard and partitions
seeds exactly once. Coverage is 118 unique named tests, 117 non-random cases once,
19 negative controls once, and 90 random pairs (30 seeds ×3/4/5-node topologies).
The three shards make 120 named invocations because the random dispatcher
runs in each shard. All 117 non-random test bodies and tests/d39_model.py are unchanged. The ordinary
unsharded entry point remains serial by default.

Three bounded worker processes execute independent cases; ordered reporting
and fail-closed result collection retain duplicate/missing/crashed-case checks.
The native pool reserves three slots per shard and the worker count obeys a
smaller EFS_TEST_JOBS cap. The 30 seeds split 18/9/3 across the three shards;
the heavy exhaustive join case is assigned to shard 0. Existing 45/25/10-second
limits remain unchanged. Six new regressions are added; no old command,
workload or negative control is removed, and no existing time budget is increased.

K121's paired predicates read the three whole node logs once per observation.
All regular expressions and nine scenario assertions remain. The 100-poll
fixture performs 300 logical whole-log reads/30,013,800 ASCII bytes instead
of 600/60,027,600: a 50% reduction for those predicates. This does not measure
physical disk traffic or whole-suite speed. There is no tail cache.

Only ordinary retained-store GC restart grace can return early, after both
formation and all-root verified recovery. Both probes share the original 3 s
monotonic budget. Fresh, preferred-leader and expiry startup retain their
original waits. No product source differs from the current devel base.

Qualification exposed stale applied-replay harness assumptions. The harness
now binds to its four owned live Popen children, verifies exact argv/store/
preload/fault identity, and admits an actual caught-up dual-group follower.
If that target leads a group, checked raft-step-down uses discovered member
IDs to transfer leadership within the original 60 s admission budget. Its
environment is passed explicitly. The fault is armed only after admission.
The 8 rename/link/chmod/truncate/delete/fsync workloads, exact bytes, inode,
nlink 2, mode, stopped-follower cold-KV reads and 90/180s limits remain.

Optional applied.N hints are still validated when present and held unchanged
through the fault/crash. Missing hints alone cannot pass: a mandatory native
reader of the stopped follower must prove positive complemented atomic KV
cursors for both groups 0/2, beyond old hints and covering all applied mutation
frontiers. An actually observed marker EIO is reported separately. Cursor-only
success does not claim live execution of the marker-error fallback. Existing
native interval/cursor/error/fallback tests remain.

## Source identities and environment

Initial devel: e0d74a62a63ba113efc6f83617aabc2c477c4ecd.
The candidate incorporated wave 176 (0ab43251a4bbc20321c5cc8b22e9c49a68b3c071)
and wave 177 (19229fbd37f2b475c6e840f5b71cf64e6a3aa9a2) without a merge hold.
Wave-177 code candidate: 477557c3170621ab42fd229475045d32627ae8b2,
tree 515aa5bcb3387dc94dcf200860745862d66495ff.
The expected-head merge guard refused before any canonical mutation when
Windows corrections landed as f1d2ead3fa7d7cc7c5ad5716597a7536bb76caaf. The
combined native catalogue has 981 commands: incoming 975 plus six regressions.
No existing numeric time budget changed. Fresh combined qualification is
recorded above; older source-bound receipts are retained below.

Linux hosts fcstor005 (native) and fcstor009 (live/focused): AMD EPYC 7402P,
24 cores, Python 3.9.25, Linux 5.14.0-687.39.1.el9_8, native build jobs 16,
test slots 8. The live gate uses four loopback TCP daemons, buffered FUSE,
two private parent directories and the original default 1G quota per daemon.
The normal binaries are built in each exact reconstructed checkout. Every
phase records all tracked file hashes, HEAD/tree, environment, commands,
exit statuses, durations and before/after binary SHA256s. Binary hashes are
host/build-specific; they are not assumed identical across roots.

Evidence root outside Git:
/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/test-efficiency-fixes-20261130/

## Original failures and corrected runs

| Source | Run | Recorded result |
| --- | --- | --- |
|072eae46f12a3eb6ad5e2ebae100ba0cfa4b3b69|Restored serial D39 on fcstor005|All 90 pairs pass; shard 57.47/63.58/41.40s FAIL 45/25/10 budgets; full serial 165.17s.|
|bca098aa3ec5df705d7c86b7fcb4e687ab0d6f94|Bounded D39 on fcstor005|37.800/14.280/7.972s PASS unchanged budgets; serial 163.118s. Identical aggregate model counters.|
|e81ec91d1616a278404395107dac742d6a40525e|Original live on fcstor004|WAL-tail failed because formation did not prove K36 root recovery; applied replay failed stale hint-file oracle; deferred-close failed. Other completed modes retained.|
|91d1391f11699497018da594b4a8e9c0158c6fbb|Native 976 on fcstor005|FAIL 2: our long scratch path overflowed AF_UNIX limits in readdir/concurrent-create observers. NOTRUN 1 RDMA; OVERBUDGET 2.|
|91d1391f11699497018da594b4a8e9c0158c6fbb|Live on fcstor009|WAL-tail PASS after recovery guard. Applied default/cursor failed wrong physical follower target; session append failed preferred placement; deferred-close remained FAIL.|
|4ed73d58e295d708f7e405c64a47dfd8f3dac680|Native 976 on fcstor005, short paths|FAIL 0,NOTRUN 1,OVERBUDGET 2;STATUS INCOMPLETE,1077s. D39 38.4/14.6/7.9s PASS. K121 234.9/320s PASS (all 9 scenarios).|
|4ed73d58e295d708f7e405c64a47dfd8f3dac680|Live on fcstor009|Default,WAL,KV-WAL,default replay,expiry,session append PASS. Deferred-close FAIL. Explicit cursor replay refused target that became group2 leader; corrected by checked placement.|
|4ed73d58e295d708f7e405c64a47dfd8f3dac680|Isolated unchanged timing controls on fcstor005|pack 33.1468/30s and txn-retire 10.1243/10s;both rc 0 but budgets FAIL even alone. No unsupported scheduling or budget change made.|
|e0d74a62a63ba113efc6f83617aabc2c477c4ecd|Unmodified wave 175 control on fcstor009|Deferred-close FAIL 191.84 s: same 180 s cold OPEN frontier wait.|
|0ab43251a4bbc20321c5cc8b22e9c49a68b3c071|Unmodified wave 176 controls on fcstor009|First failed preferred-leader admission. Unchanged fresh repeat reached and failed same deferred-close 180 s oracle in 191.84 s. Both retained.|

The parallel evidence directory is named
/tmp/efs-test-eff-bca098aa3c72-fcstor005-parallel-a3; its label has a typo.
The reconstructed Git object, tree and tracked-byte manifest prove the actual
tested source is bca098aa3ec5df705d7c86b7fcb4e687ab0d6f94. Model counters
match the restored serial run: 90 schedules, 12,194 faults, 180 restarts,
900 operations, 629 handoffs, 102 stale replies and one BUSY reply.

Host attempts on fcstor003 and fcstor004 refused before building or testing
when their observer found existing external workloads. The unused fcstor004
waiter was stopped by its exact owned PID; other sessions were not interrupted.
Those attempts remain NOTRUN, not gate passes.

A review also rejected intermediate placement commit f1c3874be for an undefined
environment reference before Linux execution. Follow-up 0e584c436 passes an
explicit environment through the sole caller and adds an actual-call wiring
regression. No test result from that invalid intermediate is represented as
Linux qualification. Original failures remain sealed, never replaced by reruns.

## Wave-177 qualification before the concurrent Windows merge

All final live modes used source 477557c3170621ab42fd229475045d32627ae8b2.
Seven pass; deferred-close fails its unchanged cold-frontier oracle.
The default replay performed a real group 2 transfer to member 2 before admitting
both groups as FOLLOWER; its cold cursors were 0:26 and 2:259. Explicit cursor
request replay needed no transfer and proved 0:19 and 2:265. Both report
marker_write_EIO=false and mandatory cold atomic-KV proof. Both invocations
use the same normal binaries; the requested environment flag is recorded.

| Live mode on fcstor009 | Exit | Seconds |
| --- | --- | --- |
|Ordinary GC|0|44.417|
|WAL-tail recovery|0|56.882|
|KV-WAL persistence|0|17.586|
|Applied replay, default|0|23.142|
|Expiry|0|100.684|
|Session append|0|55.981|
|Deferred close|1|192.088|
|Applied replay, cursor request|0|22.841|

Focused qualification: all 11 commands PASS, including six regressions, all
three real D39 shards (37.206/14.280/7.973s against 45/25/10s), and the full
serial model (161.594s). Native qualification on fcstor005: 976 commands, FAIL 0, NOTRUN 1, STATUS INCOMPLETE
(1080s), OVERBUDGET 2, HOSTLIMIT 1. The RDMA hardware marker remains NOTRUN.
Unchanged pack-compaction ran 33.3/30s and transaction-retirement 10.1/10s.
All assertion failures from the earlier long-path run are resolved. Native
D39 shard times are 37.6/14.3/8.1s; all retain their original budgets.
K121 runs all nine scenarios in 234.1/320s. The
underlying summary command's incomplete exit remains recorded; the wrapper's
nonzero result is not presented as PASS. Live binary SHA256 values are in
final-a7-live-complete.json and the phase identity/complete manifests. The exact
normal efsd SHA256 for this live run is
6f2a96eb8d762d09b3582963095a4805be2ad77625f4c65a48fe9a373c457930.
Native efsd SHA256 is
8656b6eca30d931a5ae5560cb5d56d00ec004d7d9b93de806f739b9aa82bc6b1.
All final phases record tracked_unchanged=true. Phase SHA256SUMS and collection
manifests were verified locally. Same-user observers recorded no competing
EFS workload or observer error on these final runs; this is not an exclusive
host or universal file-descriptor visibility claim.


## Open gates and limits of the claim

Deferred-close must retain holes owned by a live session: 1 MiB body plus 64
unpublished 128 KiB reservations means 9 MiB after the cold OPEN. The observed 1 MiB
frontier is not accepted. The unchanged 180 s assertion stays red, consistent
with the existing K191 record and unmodified controls. This work does not
resolve the product's live-owner cold cleanup issue.

The native recipe reports the RDMA hardware integration case NOTRUN
with its standing host-limit marker; no hardware pass is claimed. The earlier pack-compaction/transaction-retirement overruns remain recorded.
The current combined native summary above is authoritative for this run’s
remaining timing gates. A zero case exit is not a timing
PASS; a wrapper exit or FAIL 0 is not a complete native gate when NOTRUN and
OVERBUDGET remain. There is no live marker-EIO fallback claim when no marker
write was observed. No overall release or endurance verdict is inferred.

Graph rebuild uses the repository's canonical builder; current graph has
29,053 nodes/118,521 edges, eight navigation checks PASS, and 15 graph tests
PASS. Known extraction gaps remain: protocol.h partial parse, 101 symbol-less
files, 4,336 unresolved call edges. The graph is navigation aid, not test proof.

## Review and cleanup

Three Sol-low agents implemented and cross-reviewed the changes; parent review
caught and fixed the environment wiring defect. All current-base 974 budget rows remain (975 recipe commands), plus six
regressions, for 981 native commands.
Final preservation audit records product/core-model byte identity and graph
input hashes. Task source bundles retain even the unused mechanical D39
experiment; it is not merged. Cleanup deleted 16 task-owned Linux scratch trees,
13 shared transfer files, 560 copied local binary Raft logs (723,517,440 bytes)
and 20 reproducible local source packages (60,214,117 bytes). Eleven evidence
archives were filtered to remove the same binary runtime stores; retained
archive member hashes were checked unchanged. Original collection manifests
describe the original captures; local-runtime-pruned.json records the omitted
files and old/new archive hashes. Text daemon logs, results, profiles, phase
hashes and source retention bundles remain. Exact deletions and final clone/
branch cleanup are recorded in PRUNED.txt in the evidence root. Shared
dependencies, other sessions and pre-existing canonical working-tree changes
remain outside cleanup. The committed method recreates the discarded stores,
payloads, build trees and source transfers.

## Reproduction

Run `scripts/evidence/test-efficiency/run_gates.py` in a fresh Linux checkout:

```sh
python3 scripts/evidence/test-efficiency/run_gates.py --phase build --jobs 8 --output /tmp/efs-evidence-build --scratch /tmp/efs-scratch-build
python3 scripts/evidence/test-efficiency/run_gates.py --phase focused --jobs 8 --output /tmp/efs-evidence-focused --scratch /tmp/efs-scratch-focused
python3 scripts/evidence/test-efficiency/run_gates.py --phase full --jobs 8 --output /tmp/efs-evidence-full --scratch /tmp/efs-scratch-full
python3 scripts/evidence/test-efficiency/run_gates.py --phase live --jobs 8 --output /tmp/efs-evidence-live --scratch /tmp/efs-scratch-live
```

Each output must be new and outside the checkout. Use a short private scratch
path, such as `/tmp/efs-te/full`, so nested Unix-domain socket names fit Linux
path limits. Build from that exact source
before the other phases; retain matching build and gate identity manifests.
Prerequisites: Python 3.9+, compiler, libfuse3, usable `/dev/fuse`, libibverbs,
valgrind headers, EFS cluster scripts, and normal native build dependencies.
Set `EFS_FUSE_PREFIX`, `PKG_CONFIG_PATH`, `LD_LIBRARY_PATH`, `CPATH` and
`EFS_CLUSTER_SCRIPTS` to verified dependency locations. Do not inherit Python,
preload, test selector, sanitizer, timeout or make overrides.

The live phase creates four loopback TCP daemons, two private parent directories
and buffered FUSE mounts per mode. It preserves each mode's default fixture
size, per-daemon quota and internal deadlines. Modes are ordinary GC, WAL-tail
recovery, KV-WAL persistence, applied-checkpoint replay, expiry, session append
and deferred close, plus an explicit cursor-mode replay. The full native recipe
includes all nine K121 scenarios.
The focused phase runs the dispatcher/worker regressions and real D39
three-shard model with three bounded workers per shard, plus the unsharded
serial model. Each native D39 shard reserves three outer-pool CPU slots; its
existing 45/25/10-second limit is unchanged. All named tests, negative controls
and 90 seed/topology pairs remain. The three-shard seed split is 18/9/3 at
the default 30 seeds, with the heaviest exhaustive case on shard 0. An outer watchdog records timeout as failure; it never converts
partial execution into PASS.

Use an otherwise idle host; retain host load and competing-work observations.
Audit `summary.txt` and `timings.tsv` separately for NOTRUN and OVERBUDGET rows;
a zero wrapper exit alone is not proof that every budget passed. Preserve all
original failures. Do not claim an end-to-end speedup from isolated fixtures.

After retaining text logs, manifests, hashes and summaries outside Git, verify
that all private mounts and processes have stopped, then delete only the named
scratch/build trees. Dependencies shared with other sessions must remain.

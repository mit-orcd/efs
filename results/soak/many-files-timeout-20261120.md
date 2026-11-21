# dir-many-files-timeout-fdafd8248

Purpose: continuous Mac qualification functional gate, original `dir_many_files`
timeout. Product verdict **FAIL, cause OPEN**. Diagnostic unit checks **PASS**;
live diagnostic and product fix **NOTRUN**. This commit is diagnostic preparation,
not a repair candidate or a performance claim.

Base: fdafd82489ba8192cc1984ac4341fbbfc3cfe2ef, normal production binaries per
coordinator receipt. No binary was built or deployed here. Supplied evidence:
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-02/repro-many-01.json`
and `analysis-0010.json`. Remote root:
`/data1/efs/evidence/mac-continuous-qual-live-20261120-02`.
Three Linux VMs, two groups, four FUSE mounts, TCP, 2 GiB/member, eight concurrent
delete/reuse workers. Buffered Python file I/O; precise mount/cache configuration
and binary hashes must be retained by the coordinator, not inferred here.
Full coverage and independent mount-b/jobs1 both FAIL at unchanged 75 s;
independent receipt is complete 1/1, exit 1, duration 75.1 s. Original case:
300 serial create/write-one-byte/close cycles, list/count, 300 unlinks, list/count.
The supplied receipt has no operation timing. Nearby write-admission errors do
not identify this case's inode or prove its cause. Prior deep-MKDIR fix is not
proof for regular create/flush/unlink. Graph navigation and source review confirm
CREATE already uses its committed inode reply; close performs durable publication.
No durability, error, count or deadline behavior was weakened.

This diagnostic adds at most 29 nonblocking, opt-in phase markers, including
completed batches of 25 files. Missing datagrams are possible; the last marker is
only a lower bound on completed progress. It cannot identify the syscall within
create/write/close. No paths, payloads or per-operation dumps are retained.

Local validation on macOS, Python 3, no cluster:

```
python3 tests/test_posix_phase_trace.py
python3 tests/test_soak_deep_phase.py
git diff --check
```

PASS: native observer test (including unchanged operation AST/budget, all 29
many-files markers, controlled write-26 failure before the next batch marker),
11 aggregation/lease/owned-process-group tests, whitespace check. Expected controlled-failure
tracebacks are test inputs. Native observer test needed sandbox permission for a
temporary local Unix datagram socket. Temporary trees/sockets cleaned by tests.

Coordinator-only reproduction, after reviewing/staging this diagnostic:
copy this revision's `tests/posix/posix_suite.py` to
`ROOT/many-observer/posix_suite.py`, preserving the normal ROOT/posix suite.
Stage `scripts/soak/many_phase_probe.py` beside `continuous_coverage.py`, then run:

```
python3 scripts/soak/many_phase_probe.py ROOT
```

ROOT must be the owner-controlled active fixture with matching run.json, a current
allow_write lease, and mount-b. Run once in a fresh bounded owned service with one
job, at most 250 MiB, and RuntimeMaxSec=110s, KillMode=control-group. The probe has a 90 s outer
safety ceiling plus two bounded 3 s cleanup waits. The service cgroup contains
POSIX runner worker groups as well as the suite leader. The original case deadline remains 75 s. The probe rejects
existing receipts, hashes the diagnostic suite, retains only bounded markers and
complete case results in diag-many.json, and removes socket/temporary TSV. SIGTERM unwinds the runner cleanup. An attempt receipt without a final result
is incomplete, never PASS; verify service cgroup emptiness after interruption. The
90 s ceiling permits runner cleanup after 75 s; it does not extend acceptance.
Coordinator must verify owned service/process absence and prune any interrupted
case payload and the separately staged suite, leaving compact receipt only. Do
not run it alongside another reproduction or change the frozen product identity.

Remaining: authorize coordinator messaging, run diagnostic, identify production
cause with finer attribution if required, add distinguishing production regression,
review candidate, then coordinator merge/deploy and unchanged-budget acceptance.
No shared checkout, remote host, service, mount or disk was modified here.


## First live attribution and native-call follow-up

Coordinator supplied `LOCAL/diag-many.json`, frozen fdafd8248 normal binaries,
same topology and workload. **Incomplete diagnostic, not another complete
case FAIL:** 90 s outer timeout, suite exit 143, complete=false. Markers show
25/50/100/150/200/225/250 created at 6.545/12.380/25.829/39.914/55.955/64.554/72.741 s
from create-write-close. No list/unlink marker. Receiver invalid/dropped counters
zero do not prove sender delivery. Coordinator verified diagnostic closure and
pruned private copies. Earlier complete original FAIL75s remains the primary
reproduction. This localizes observed elapsed time to the create/write/close
loop, but not to a syscall or server phase.

CREATE already reuses its committed inode reply; the retained CREATE/adoption
and durable close paths require separate attribution before proposing a change.
Do not drop durable publication or session checks on this evidence.

For the next coordinator-only private diagnostic, additionally stage
`scripts/soak/many_steps_sitecustomize.py` as
`ROOT/many-observer/sitecustomize.py`. The updated runner sets PYTHONPATH only
for this owned child and hashes the observer. It uses fresh `diag-many-native.*`
receipts, preserving the first diagnostic. Command and 250 MiB/110 s service
limits above are unchanged. It uses the unchanged native `wr()` operations and
sys.setprofile C-call events to time `open`, buffered `write`, and `__exit__`.
The exit duration includes buffered flush and close; it is not a pure RELEASE
measurement. It neither wraps file objects nor replaces filesystem functions.
Only cumulative count/errors/total/max are emitted every 25 completions, at most
36 aggregates plus 29 original markers. Collector retains only the latest three
operation aggregates and at most 29 markers. Missing emissions, in-progress
operations and profiler overhead limit attribution. No path, inode or payload
is recorded. A pre-existing profiler is never replaced. Stage only under the
private diagnostic directory and prune it after cgroup/process absence checks.

Local `python3 tests/test_soak_deep_phase.py`: **13 PASS**, including actual
300-file native operations with 36 summaries, unchanged function identities,
original open failure propagation, bounded/monotonic aggregation and process
group cleanup. This is a diagnostic regression, not the requested distinguishing
product regression; production cause/fix remains OPEN pending native timing.

## Candidate: reuse retained CREATE's child-group proof

Native follow-up from coordinator (`LOCAL/diag-many-native.json`): 250 opens
37.017381066 s (max 0.373272734 s), 250 buffered writes 0.001143713 s,
250 context exits 35.508197022 s (max 0.394016682 s). Created250 at 72.548 s.
Outer timeout90s, suite143, complete=false. This is not a new completed FAIL
or PASS. Owned service/group absent and private evidence pruned by coordinator.

**Confirmed redundant authority read; candidate unit PASS; live acceptance
NOTRUN.** At base fdafd82489ba8192cc1984ac4341fbbfc3cfe2ef,
`host_retained_create_proof` crosses its receipt-group ReadIndex (or receives
coverage from the exact successful local applied CREATE), then calls
`host_opid_reply_ino`. That helper discarded coverage and unconditionally read
another quorum for the child, even when the child is in the already-covered
group. Regular CREATE allocates its child on the dentry shard. This adds a
serial proof on the measured open path, and a failed redundant read can turn
an otherwise proved reply into ambiguity. The native timings do not measure
this individual read's wall time or prove that removing it closes the timeout.

The helper now accepts stack-local covered-group bits from retained proof.
Same-group child row reads still resolve committed transaction intents and
propagate row BUSY/errors. Other-group children fence freshly, unhosted groups
still forward, all other helper callers pass zero. Post-submission coverage
still comes only from the existing exact settled-entry result; ambiguous and
forwarded submissions retain their fresh receipt proof. No cross-request cache,
lease/session change, flush change, budget increase or durability relaxation.

Validation: macOS arm64-darwin25.6.0, Python3.15.2, Apple clang21.0.0
(clang-2100.3.34.2), actual production function
excerpts compiled with -Wall/-Wextra/-Werror, no daemon/mount/host action:

```
python3 tests/test_namespace_receipt_pending.py
python3 tests/test_retained_create_authority.py
python3 tests/test_host_cover_route.py
python3 tests/test_pending_create_command.py
python3 tests/test_create_request.py
EFS_TEST_DUPLICATE_RECEIPT_READ=1 python3 tests/test_namespace_receipt_pending.py
```

First five PASS. Last command is the intentional negative control: restores the
old unconditional helper ReadIndex and must FAIL the covered-child success /
zero-additional-reads assertion. It does so. Regression also verifies wrong-group
coverage and independent zero-coverage calls still fail on refused quorum,
covered row BUSY stays BUSY, authoritative deletion and remote refusal remain.
Test temporary compiled excerpts are cleaned; no full Linux binary was built.

Graph rebuilt with `sh scripts/rebuild-code-graph.sh`, then
`python3 tests/test_code_graph.py`: 13 PASS. Parser warning in protocol.h and unresolved
calls remain navigation limitations, never runtime proof. A symptom route is
added to the source configuration; generated graph snapshots are not part of
the candidate patch. Rebuild after integration for current navigation.

Review/apply only the candidate code/test/evidence commit onto the coordinator's
current repair branch (the earlier diagnostic commits are already integrated).
Required gates: Linux production build, coordinator-reviewed authority tests,
then original dir_many_files 300/75s/jobs1 with complete 1/1 denominator on a
fresh coordinated deployment. Main frozen fixture must not be altered here.
Close/publication accounts for substantial measured time and is unchanged;
additional causes may remain. Do not label the whole timeout fixed until the
unchanged live gate passes.


Coordinator independently reviewed the staged coverage change and reran
`test_retained_create_authority.py` and `test_namespace_receipt_pending.py`:
PASS, no scoped blocker reported. Run03 is normal bf5965795 under unchanged
guards; this candidate has not been built into or deployed to that fixture.

## Integrated Linux validation

Candidate 09481099070f8a37af6fcf475ea56e6b77c39873 integrated as
 dfe1dcb3f42b79bb4304d0b0ddc782aed1dbad2f. Normal Linux build PASS on efs1,
`make -j1 EFS_GIT_ID=dfe1dcb3f EFS_GIT_DESCRIBE=dfe1dcb3f EFS_GIT_BRANCH=codex/mac-soak-repair-20261120`,
in a fresh archive at `/data1/efs/evidence/mac-repair-20261120/many-candidate-src`.
Build limited to512MiB/600s; actual124.020s,512MiB peak,no swap. Five commands
listed above passed independently on the integrated Mac tree and on Linux
under512MiB/180s (Linux0.760s,26.2MiB peak). Canonical graph13/13PASS.
Normal efsd version: dfe1dcb3f, built2026-11-20T22:42:54Z on efs1.
SHA256: efsd `6eaaa5b33e6cd83ab287ce0b91a6898f6a7e496e0f08131e5b2028989cdf51d8`;
mgmt `0eb4d49e56df216c890d30fe0f5311880287e223e4e4602ff9554fefd95d3d6c`;
fuse `e8c2a6fb1675081df99aa10f4ed43be1dea022128f0cc36dac2afdc208962ff1`.
Fresh qualification04 prepared with denied leases; NOT STARTED at this report.
Live75s acceptance remains NOTRUN/OPEN. Build tree retained temporarily for
this pending deployment; no raw payload committed.

## Single-record REPORT hold candidate

Coordinator supplied normal-run04 `LOCAL/report-profile.json`, retained bounded
log window only. Efs1 single-record REPORT:31 samples,0 errors, total4,121,628us;
admission830,995; pack/push1,881; submit1,988,217; sync611,294; wait688,812;
units10; resolve419. Efs2/3 retained no single-record samples. These are
>=100ms-selected calls without case correlation; no complete-case latency
fraction, dominant full-workload stage or missing-node zero-cost claim follows.

Source inspection identified a separate avoidable persistence obstruction:
`server_raft_host_report` opens a shared Raft-log sync hold even for one record.
`host_pub_batch_propose` can then call blocking `host_propose` forwarding to the
lane leader while the outer REPORT hold remains open. The coordinator's local
replica cannot close that hold until the remote proposal returns. A remote
leader needing this replica's durable acknowledgement must wait (or rely on a
different quorum member). The single-record hold amortizes no batch. In contrast,
the ordinary proposal path owns its own nested hold and releases it before
forwarding. This is a concrete dependency in the source; these timing aggregates
do not prove which sampled proposals took the forwarding branch.

Candidate: open the outer REPORT batching hold only for count>1. A single local
proposal still uses the existing checked disk release/wait and durable-watermark
announcement. A forwarded single proposal has no REPORT-owned disk hold across
its remote wait. REPORT's existing apply/verdict checks and release bookkeeping
remain; multi-record batching is unchanged. No deadline, log sync mode, session,
PUT receipt, quorum or flush contract changed.

Validation on the same macOS/Apple clang21.0.0/Python3.15.2 environment:

```
python3 tests/test_propose_hold_ownership.py
python3 tests/test_report_log_coverage.py
python3 tests/test_host_durable_dispatch.py
python3 tests/test_report_zero_eof.py
python3 tests/test_report_inode_only.py
EFS_TEST_SINGLE_REPORT_OUTER_HOLD=1 python3 tests/test_propose_hold_ownership.py
```

First five PASS. The last is the intentional negative control: restores the
old REPORT hold condition and FAILS the forwarded single-record progress
assertion. Regression executes the actual REPORT hold block and complete
`host_propose_impl` with a controlled remote dependency on local hold release.
It also proves single local sync failure remains EFS_ERR_IO and multiple records
retain their outer/nested hold ownership. This is a deterministic mocked disk/
remote schedule, not an actual multi-VM replication or fsync measurement.
Temporary C executables removed by the tests; diff whitespace check PASS.

**Candidate unit PASS; Linux build/live acceptance NOTRUN; timeout OPEN.**
Coordinator review, Linux focused tests/full build and original loaded300/75s
complete denominator remain required. No service launched or active fixture
changed here. This candidate is separate from the previous duplicate-read fix;
cherry-pick only its code/test/evidence commit onto the current repair branch.

## Integrated single-record REPORT Linux validation

Exact normal source a6071ad352df9402a3f64c509349d0e4f122b147 builds PASS on
efs1: `make -j1 EFS_GIT_ID=a6071ad35 EFS_GIT_DESCRIBE=a6071ad35
EFS_GIT_BRANCH=codex/mac-soak-repair-20261120`, fresh owned
`/data1/efs/evidence/mac-repair-20261120/report-single-src`. Limit512MiB/600s;
actual125.401s,512MiBpeak,no swap. Version built2026-11-20T23:18:19Z.
Five regression commands above passed on integrated Mac and Linux trees;
Linux bounded512MiB/180s actual0.312s,23.1MiBpeak. Canonical graph13/13PASS.
Binary SHA256: efsd0e1ff72718e2271dd4dfd79f7d21066cc6cdaba473f9cb3b8fcc2df23a7b5723;
mgmt f137d0c4ce811ba791475606ba0ecd3332f8454b33dc0a0863b74efce89e83f2;
fuse9b6649fa648de59fce70527288872a62ffaf06160842f1010f8da87b5526932d.
Qualification06 is staged separately with denied leases; not deployed at this
report. Original75-second acceptance remains OPEN/NOTRUN on this revision.
The build is temporarily retained for deployment; no raw payload committed.

## Qualification06 acceptance recurrence

Normal a6071ad352df9402a3f64c509349d0e4f122b147 still FAILS the unchanged
300-file/75-second gate. Five-minute checkpoint partial149PASS3FAIL1SKIP/153;
other failures names_crazy_dirs15s and concurrent_creates_same_dir15s.
634/634 background transactions PASS/cleaned; guards healthy. No concurrent
build in this run. Full coverage is still incomplete at this report.

Existing bounded slow REPORT logs:135 single-record samples,zero errors;
total34,258,548us,admit69,863,pack_push3,323,submit4,207,906,sync755,
wait6,127,385,units9,resolve23,849,307. Efs2/3 no retained single samples.
These threshold-selected aggregates are not case-correlated and cannot be
compared as whole-case fractions against run04. In this sample, resolve
accounts for most accumulated time; causality needs source/phase investigation.
The source-level hold regression is a scoped improvement, not timeout closure.

Compact receipts: /Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-06/
analysis-0005.json and report-profile.json. Existing many-file fix chat resumed;
active run continues deleting/reusing under unchanged guards.

## Run06 native follow-up

Same private observer hashes as run02, exact normal producta6071ad35, after
fullcoverage with eight background workers still running and no concurrent
build. Original300/75s case,250MiB/110s service,90s outer diagnostic limit.
Observed275 opens total34.210208783s,max0.883973572s;275 buffered writes
0.001239639s;275 context exits36.658337446s,max0.891876815s. Created225 at
51.623s,250at65.726s,275at70.895s; no list/unlink markers. Nonblocking marker
loss remains possible. Outer timeouttrue,suite143,incomplete denominator;
collector0 is not a completed case PASS. Both open and close remain costly;
comparison with run02 is not a controlled same-load latency experiment.

Compact local diag-many-native.json retained in run06 directory. Owned unit
inactive/MainPID0 and private process absence verified; private observer,
diagnostic log/previous log and TSV pruned. Initial cleanup check matched its
own inspection shell and refused mutation; stdin-based inspection then proved
absence and allowed cleanup. Main fixture untouched,1680/1680 transactionsPASS
at~951s,guardshealthy. Existing fix chat continues causal investigation.

## Run06 native result and next client-stage attribution

Coordinator supplied `LOCAL06/diag-many-native.json`, frozen a6071ad352,
unchanged native observer digest.275 completed opens34.210208783s
(max0.883973572), buffered writes0.001239639s, context exits36.658337446s
(max0.891876815). Created225/250/275 at51.623/65.726/70.895s from first phase;
no list/unlink marker. Outer90s timeout, suite143, incomplete denominator;
collector0 is not a case PASS. Coordinator verified private process/service
closure and pruned private files. Main1680/1680 transactions PASS at~951s,
guards healthy, no concurrent build. **Timeout OPEN.** These completed calls
average124.4ms open and133.3ms context exit; the averages do not describe any
incomplete call after the last marker.

Further unprofiled repetitions of the same native split are unlikely to select
between safe fixes. Existing `EFS_RPC_PROF=1` at client startup enables
`CLOSE-PROF` with writeback wait, append-lock wait, PUT and REPORT components.
This requires a coordinator-controlled diagnostic client startup/remount boundary;
this child has not changed the frozen mount environment or started anything.
Prefer the next permitted fresh diagnostic revision boundary, keeping existing
four-mount topology and all guard limits. Only designated mount-b needs this
flag; do not mutate the active normal fixture. It is attribution-ON, not normal
release acceptance, even though binary bytes remain normal.

After full coverage completes, run the existing private native diagnostic on
that designated mount with original300/75s/jobs1,250MiB worker service,
110s RuntimeMaxSec and KillMode=control-group. No new native observer source or
longer budget. Keep the normal bounded client log ring. Collect only compact
native JSON plus the new streaming close-phase summary, then prune diagnostic
copies/payload after owned-process absence checks. No per-operation log copy.

`many_close_profile.py` processes existing bounded client log files in4097-byte
chunks with fixed output cardinality; it discards inode identifiers and original
lines. Choose START_MS=ceil(first create-write-close mono_ns/1e6),
END_MS=floor(last created-NNN mono_ns/1e6), both from the same host's native
receipt. End marker identifies a completed batch, not an unknown in-flight call.
Only calls whose start and end fit inside this window are counted:

```
python3 scripts/soak/many_close_profile.py --start-ms START_MS --end-ms END_MS \
  ROOT/client-b.previous.log ROOT/client-b.log
```

Supply only files that exist; run on the owner host, retain the compact JSON
locally outside Git. Do not infer zero cost from zero samples. CLOSE-PROF is
>=100ms-selected, emitted only after its successful preparation path reaches the
final timing site; earlier failures lack a timing record. It covers flush/report,
not every aspect of context exit or lease RELEASE. A mount-b with unrelated
traffic in the same time window makes this window insufficient for case-only
attribution and must be reported as such. Numeric phases must sum to total_ms;
invalid/oversize/out-of-window counts are explicit. No sampled histogram is
promoted to a complete case denominator.

Local `python3 tests/test_soak_deep_phase.py`:14PASS, including window boundaries,
phase conservation, signed errors, no inode retention, malformed and oversized
input. No new product change, Linux build or live diagnostic performed here.

## Explicit fresh diagnostic startup mode

Controller-only implementation added to prepare_continuous/start_continuous.
Normal preparation has no diagnostic metadata and emits the same service argv
as before. Explicit `--diagnostic many-close` requires a fresh identity beginning
`mac-continuous-diagnostic-` and records:

```
{"enabled": true, "mode": "many-close", "host": "efs1", "service": "client-b",
 "environment": {"EFS_RPC_PROF": "1"}, "acceptance": "attribution-only"}
```

Only that host/service receives the extra systemd-run environment argument.
Other clients, servers, workloads and coverage receive their original commands.
Product source, normal binary hashes, staged source-revision harness hashes,
guards, TCP, quota, memory caps, readiness waits and workload/case deadlines are
unchanged. This is an opt-in startup mode, not a mechanism for restarting or
modifying an active mount. The existing exclusive preparation/run/stop latches
remain. Unknown mode/scope, extra environment settings, disabled metadata,
missing diagnostic metadata for a reserved diagnostic identity and a normal
identity carrying diagnostic metadata are rejected before launch/staging.

Startup preflight now compares the complete remote preparation against the
local expected manifest, except the local-only prepared_at timestamp. This
prevents changing diagnostic scope or source/hash/guard fields between staging
and launch. The pure comparison helper is embedded verbatim into remote
preflight, so remote scripts do not need to be rebuilt or replaced. Diagnostic
metadata is also retained in preparation-attempt, startup and run receipts.
The existing normal product service wrapper inherits the scoped environment.

Coordinator commands after normal closure/prune of06, with a fresh local root
containing the verified a6071ad352 normal build.json (and the matching existing
build directory):

```
python3 scripts/soak/prepare_continuous.py LOCAL \
  mac-continuous-diagnostic-many-close-20261120-07 BUILD_DIRECTORY \
  --diagnostic many-close
python3 scripts/soak/start_continuous.py LOCAL
```

These are review/reproduction commands, NOT executed by this child. Use this
controller revision while keeping build.json.source equal to the exact intended
normal product revision; staging still reads all remote harness bytes from that
product revision and verifies their hashes. Record controller commit separately
from product identity. After full coverage completes, stage/run the previously
documented native diagnostic and windowed close collector. All resulting
measurements are attribution-ON and cannot close normal release acceptance.

Local validation on macOS/Python3.15.2, fake backends only:

```
python3 tests/test_soak_prepare_continuous.py   # 7 PASS
python3 tests/test_soak_start_continuous.py     # 11 PASS
python3 tests/test_soak_close_continuous.py     # 17 PASS
python3 tests/test_soak_monitor_shutdown.py    # 9 PASS
python3 tests/test_soak_continuous_coverage.py # 6 PASS
```

Total50PASS; diff whitespace check PASS. Tests execute scoped command generation,
staging/launch receipts, malformed scope rejection before backend calls, identical
normal argv after identity normalization, exact product/hash/guard preservation,
remote-manifest mismatch refusal and freshness latches. No remote commands,
fixtures, mounts or services launched; no Linux product rebuild needed for this
controller-only mode. Live diagnostic startup NOTRUN here. Timeout remains OPEN.


### CLOSE-PROF peer-read attribution boundary

Source inspection for the coordinator's fresh attribution fixture confirms a
conditional bypass, not traffic exclusivity. In
`src/client/efs_fuse/append.c`, `efs_append_flush_report_run` returns before the
CLOSE-PROF site when `efs_ino_has_unpublished(ino)` is false. That predicate
checks this client's queued/in-flight writeback, dirty inode set and pinned
dcache ownership (`writeback.c:efs_wb_pending` and
`src/client/write.c:efs_client_ino_has_unpublished_data`). A clean peer-read
inode therefore cannot emit this sample. The bypass does not inspect descriptor
read-only flags: a read-only descriptor on an inode with local unpublished data
can still enter the measured path.

`scripts/soak/workload.py:operation` mutates its primary mount and uses the peer
mount for reads, stat, listing and attribute checks. This supports excluding
ordinary clean peer reads from CLOSE-PROF, but does not prove runtime absence of
other dirty ownership or all other callers. The same helper is invoked by fsync,
flush, metadata preparation and append-burst publication; the label is not an
exclusive close-operation identifier. Keep the collector's shared-client,
windowed, >=100ms completed-sample caveat and do not call its counts a case-only
close denominator or all context-exit time. No runtime claim or product change
follows from this source inspection. Coordinator owns diagnostic execution;
timeout remains OPEN.


### Profiled diagnostic and confirmed OPEN FileID reuse

Gate remains OPEN. Coordinator reports fresh fixture
`mac-continuous-diagnostic-many-close-20261120-01`, exact normal product
`a6071ad352df9402a3f64c509349d0e4f122b147`, controller `429f49a30`, with only
efs1/client-b EFS_RPC_PROF=1 and no overlapping build. Same previously recorded
three-VM/two-group TCP topology, four mounts, 2 GiB/member and eight bounded
workers. Original 300-file/75-second case: 0/1 PASS, complete=true, exit=1,
outer_timeout=false, timeout at75s. Native progress: 250 opens34.713882129s,
250 writes0.001394511s, 250 exits36.163061722s, created250 at70.909927473s;
no listing/unlink marker. Window123833701..123904610ms contains165 completed
CLOSE-PROF samples >=100ms, errors0/invalid0, total30.191s = PUT17.303s +
REPORT12.888s, wb/append-lock0. Selection and shared-client caveats above apply.
Raw compact evidence is external at
`/Users/mike/Documents/Codex/efs-soak-continuous-diagnostic-many-close-20261120-01/close-window.json`,
SHA256 `6cc835e46872202ed9a75198bff1b0c06ba73fda1fe4efb40fdb870bb4922dae`.
Reproduce using the existing fresh diagnostic lifecycle, original native observer
and window collector instructions above; the coordinator owns launch and cleanup.
These samples prioritize PUT/REPORT, but do not identify a complete cause.

Source inspection finds one unnecessary first-PUT lookup: open.c has already
obtained a server-confirmed FileID (retained CREATE or GETCHUNKS plus successful
OPEN), while put_ticket_owner.c independently fetches that generation on its
first cache miss. The scoped change calls efs_client_put_fileid_note only after
OPEN resume returns OK and the request is complete. Both ordinary OPEN and the
combined CREATE-adoption edge seed the existing cache. Failed or incomplete
opens do not seed it. Existing owners already had a confirmed first OPEN; no
new RPC or ownership shortcut is introduced for subsequent descriptors.

Cache and locking review:

- Existing fixed4096-entry direct-map array, no allocation or new capacity.
  There is no cache-allocation failure path. Zero identities are ignored;
  missing/evicted entries retain GETCHUNKS fallback, including its errors.
- Exact inode tags prevent a collision from supplying another inode's identity.
  A later confirmed note replaces that slot, including a differing generation
  for the same inode; no merge or ordering is inferred from generation values.
  The cache was already lifetime-based: inode numbers are not reused. A normal
  truncate advances content_epoch (meta_apply/attr.c), not this FileID cache.
- Successful OPEN holds its inode edge mutex, then briefly takes g_gen_mu to
  copy two integers. No g_open_mu, RPC, allocation or condition wait is inside
  g_gen_mu. file_generation releases g_gen_mu before GETCHUNKS and takes no
  open edge under it, so this adds no reverse lock acquisition.
- Cached FileID is not authority to send/publish bytes. PUT session/ticket
  admission, immutable ticket transport, server STATUS and publication/epoch
  checks are unchanged. Tests preserve injected STALE admission refusal and
  exact generation transport, not a claim that admission alone checks every
  truncate condition. Live stale/truncate and release acceptance remain gates.

Local source is this change atop child74377bdade95 (normal product changes
through5ad154d are already in coordinatora6071ad35). No product binary deployed.
Validation on macOS, local C/Python harnesses only:

```
python3 tests/test_put_ticket_owner.py
python3 tests/test_open_lease.py
python3 tests/test_fuse_lease_retention.py
python3 tests/test_put_ticket_rpc.py
python3 tests/test_truncate_admission.py
python3 tests/test_truncate_read_reuse.py
cc -std=gnu11 -D_GNU_SOURCE -DO_DIRECT=0x4000 -Wall -Wextra -Werror \
  -Iinclude -Isrc/client -I/usr/local/include/fuse3 \
  tests/test_open_interface.c src/client/efs_fuse/open.c -pthread -lm \
  -o /tmp/efs-many-open-interface
/tmp/efs-many-open-interface
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

All seven behavior harnesses PASS. The direct linked OPEN harness uses a
compile-only O_DIRECT definition on macOS; it performs no filesystem direct
I/O. Plain make test_open_interface requires Linux O_DIRECT/link configuration
and was NOTRUN successfully here; coordinator should use its normal Linux build.
Tests cover ordinary/CREATE success, no seeding on failed/incomplete or STALE
OPEN, retry until confirmed, no redundant PUT lookup, mandatory ticket admission
with refusal, changed identity transport, collision fallback and zero identity.
Two distinguishing negative controls: deleting the OPEN note call fails the
linked interface assertion; running the original put_ticket_owner.c plus a
no-op note definition fails the new6001 first-PUT assertion with GETCHUNKS
forced to IO. Original normal-cache assertions still pass up to that assertion.
Both controls operate on temporary sources, not product files. No fixture actions.
Expected improvement is removal of one redundant GETCHUNKS per cache-retained
new FileID. Elapsed saving and 300-file/75s acceptance are NOTRUN, not inferred
from selected slow samples; open, PUT admission/data, and REPORT costs remain.

Canonical graph rebuilt; all13 graph tests PASS (59.160s). Known extractor gaps
remain: protocol.h partial syntax region,85 files without extracted symbols,
2459 unresolved call edges. Generated graph snapshots are not part of this fix;
route/source/test changes are committed. Whitespace checks PASS.


### Parent integration checkpoint — 2026-11-21

Child `6e09c379f9b9f10dc30139da2ea23698c8e92394` reviewed and integrated as
`b5462cf0350a4ef7bf007bba28a23620631e3d3a`. Parent reran six behavior harnesses:
PUT ticket owner, OPEN lease, FUSE lease retention, PUT ticket RPC, truncate
admission and truncate read reuse; all PASS. Review confirms only a complete
successful OPEN seeds the fixed direct-map cache; no allocation is added,
collisions fall back to lookup, and PUT ticket admission remains mandatory.
The Linux build is pending in the separately owned `open-fileid-src` under
`/data1/efs/evidence/mac-repair-20261120`, unit
`efs-repair-open-fileid-build-20261121` (512 MiB, no swap, 600 seconds, make -j1).
Active diagnostic fixture stays frozen at a6071ad35. No elapsed-time improvement
or timeout fix is claimed. A new normal deployment requires successful Linux
build/tests and explicit closure of the diagnostic revision first.


### Normal07 first checkpoint — acceptance still FAIL

Fresh diagnostics-off run `mac-continuous-qual-live-20261121-07` on exact
`b5462cf0350a4ef7bf007bba28a23620631e3d3a` uses the unchanged three-VM TCP,
two-group/four-mount/eight-worker topology and original guards. No build overlap.
At312s the background workload passed485/485 transactions. The subsequently
read first coverage segment completed146 PASS,4 FAIL,1 SKIP /151 in321.4s:
`dir_many_files` still timed out75s, `dir_deep_nesting`, `names_crazy_roundtrip`
and `names_crazy_dirs` timed out15s. Beyond64 deep case PASS. Full223-case coverage
remains RUNNING; this segment is not the final denominator.

The FileID cache regression proves removal of an unnecessary lookup, but the
normal many-file deadline gate failed again. The existing many-file and deep
fix chats resumed causal investigation; no duplicate campaign or deadline
change. Compact snapshot and segment summary are in local run07
`analysis-0005.json`. This is case recurrence under a new revision, not an exact
seed replay. Original issues remain OPEN; the workload continues deleting/reusing.


### Normal run07 failure and same-group ticket STATUS proof reuse

Coordinator reports normal candidate `b5462cf0350a4ef7bf007bba28a23620631e3d3a`
built and passed six Linux checks, then launched fresh
`mac-continuous-qual-live-20261121-07` after closing/pruning the profiled fixture.
At the first checkpoint background485/485 PASS, healthy guards, no build overlap.
Partial coverage146PASS/4FAIL/1SKIP of151: many-files timeout75s, deep15s,
names_crazy_roundtrip15s, names_crazy_dirs15s; full coverage still RUNNING at
handoff. These are coordinator-reported checkpoint results, not final coverage.
FileID reuse has not met original many-files acceptance. Timeout remains OPEN.

Next narrow source finding is in the PUT path: put_upload.c submits an exact
PUT_TICKET_STATUS before accepting a fragment. The receiving lane leader's
STATUS branch calls host_session_establish_admit (fresh session-owner
ReadIndex, ACTIVE/epoch/registration checks) and then unconditionally requested
another lane ReadIndex before reading the local rejection floor and exact ticket.
When owner and lane are the same hosted group, the first ReadIndex already
covers both reads in this request. STATUS performs no intervening proposal.

The scoped change reuses only that successful same-group read boundary for
STATUS. It still reads efs_session_accept and the exact immutable ticket from KV;
no ticket/session/result caching and no success by absence. Owner-gate errors
return before reuse. Cross-group STATUS still performs its independent lane
ReadIndex. Mutating ADMIT/SETTLE reuse only their own successful nonzero exact
apply index; ambiguous/negative or zero-index mutations still take a fresh lane
proof, even when the owner happens to share the group. Hosted-leader routing
and one-hop delegation, storage/session stream fences and REPORT are unchanged.
No lock lifetime changes. A later term/fence is subject to the same local floor
checks as other existing request-local ReadIndex reuse: no authority crosses
requests. No mutation settlement or durability proof is bypassed.

Local change is atop child `6e09c379f9b9f10dc30139da2ea23698c8e92394`;
coordinator integration/build is still owed. Local macOS C/Python checks:

```
python3 tests/test_put_submission_proof.py
EFS_TEST_DUPLICATE_STATUS_READ=1 python3 tests/test_put_submission_proof.py
python3 tests/test_session_read_proof.py
python3 tests/test_session_admission.py
python3 tests/test_forward_once.py
python3 tests/test_host_read_deadline.py
```

Five positive harnesses PASS. Negative control reinstates the duplicate read
and fails the same-group STATUS assertion when that unnecessary second round
would answer BUSY. Cross-group BUSY, local FENCED, absent ticket, mutation
ambiguity, zero index and exact settlement remain checked. The submission
harness executes the production result block after a successful owner gate;
the separate admission/reader tests execute the actual gate and read helpers,
and forwarding tests execute the production STATUS routing block. This is
controlled source-level evidence, not a live partition/performance result.
Use the coordinator's normal Linux build and these same tests, then a fresh
normal fixture with unchanged300-file/75s workload for acceptance. Expected
change: one fewer quorum-read request per matching-group ticket STATUS, not
fewer logical tickets or weaker durability. Elapsed effect and original case
acceptance are NOTRUN here. No active fixture, deadline or quota changed.

Canonical graph rebuild PASS;13 graph tests PASS in65.121s. Existing extraction
limitations remain (protocol.h partial syntax,85 symbol-empty files,2459
unresolved calls). Generated graph snapshots excluded; route changes included.
Whitespace check PASS. Normal Linux build and live elapsed validation NOTRUN.


### Parent STATUS review and completed normal07 coverage

Reviewed child91e66657e and integrated as
`52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e`. The actual admission wrapper uses
covered=0, so matching hosted owner/lane groups perform a fresh ReadIndex;
STATUS makes no intervening proposal. Local session-floor and immutable-ticket
checks still execute. Five parent behavior harnesses listed above PASS; canonical
graph13/13 PASS63.949s. No live timing acceptance is inferred.

Normal07 on b5462cf03 completed its first full round:214 PASS,7 FAIL,2 SKIP /223.
Six recurring15s/75s directory/name/concurrent-create/mtime deadlines and one
`virt_stats_readable` helper timeout failed. The stats helper's~1.54s exception
reports its remaining allowance after earlier case work, not total case duration
or a proven server cause. It has not been independently reproduced. Both
large-truncate cases PASS. At868s, background1,289/1,289 transactions PASS.
Compact receipt: local normal07 `coverage-round0-summary.json`. Workload remains
active with unchanged guards, outcomes separate from prior profiled fixture.

After this coverage round completed, started the exact52c5c54a6 normal Linux
build at `/data1/efs/evidence/mac-repair-20261120/status-proof-src`, owned unit
`efs-repair-status-proof-build-20261121`,512MiB/no swap/600s/make-j1. Build and
Linux regression results pending; candidate not deployed. The active workload
may overlap this build, but the recorded full coverage round did not.


### Normal08 initial analysis

On exact52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e, the first partial217-case
receipt contains209PASS5FAIL3SKIP: many-files75s, deep15s, namesdirs15s,
concurrent creates15s, mtime15s. Background883/883 transactions PASS around600s;
guards healthy and no build overlap. Full coverage still running. The initial
five-minute analysis was delayed during sidecar review and explicitly recorded
with its actual elapsed time near ten minutes; no historical observation was
reconstructed. Compact receipts live in normal08 analysis-0005/0010.json.
STATUS proof reuse passes its code-level regression but does not meet the
original many-file deadline. Existing fix chat resumed bounded causal work.


### Run08: attribution before further product changes

Coordinator reports normal `52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e`
(integrating91e66657e), successful build/five Linux regressions, no overlapping
build during coverage. Fresh `mac-continuous-qual-live-20261121-08` at about10min:
background883/883PASS, healthy guards; partial209PASS/5FAIL/3SKIP of217, including
many75s, deep15s, namesdirs15s, concurrentcreates15s, mtime15s. Full round remains
RUNNING in this checkpoint report. Same-group STATUS reuse has not met the
many-files deadline. No additional product fix is justified by these totals.
Timeout OPEN; this section is a bounded attribution proposal, execution NOTRUN.

Existing observations cannot provide the next causal split:

- CLOSE-PROF's PUT includes FileID/session/ticket admission and fragment work,
  not merely storage transfer. It omits completed calls under100ms and early
  failure paths. Its REPORT is client-side publication work, not just server
  Raft wait. Native context exit also includes work outside this logger.
- RPC-PROF is cumulative and emitted at most every2s, without an embedded
  monotonic sample timestamp. Its listed create bucket names INODE_CREATE,
  not retained CREATE; retained lease/session commands use another exchange
  path. Snapshot differences are shared-client observations, neither an exact
  case window nor a complete open/PUT decomposition. Do not turn omitted
  categories into zero work or divide these counts by300.
- Server report-phases selects completed calls >=100ms. Shared append traffic
  can dominate resolve_us even while nonappend many-files takes a different
  path. Without trustworthy log timestamps, do not claim exact native-window
  correlation. Do not sum concurrent servers' times as application wall time.

Preferred next measurement is one bounded client-b function-latency capture on
an unchanged product binary, attached only in the coordinator's next already
planned fresh diagnostic fixture. The existing full-suite deep phase collector
can still run there. Do not overlap the many diagnostic with full-suite coverage,
change the workload, stop background workers or start a separate campaign.
Preserve original75s case and90s native runner limits, normal resource/storage
limits, binary hashes and transport. Attribute the result as instrumentation-ON;
release acceptance still requires a normal run.

Preflight BEFORE deciding to run another many case (coordinator-owned):

1. Record build.json source, exact running client-b PID and executable SHA256 /
   build ID. Verify all three still match immediately before attach. Inspect
   local executable symbols using readelf/nm, without rebuilding or replacing
   it. Check available tracing tooling, kernel uprobe/return-probe support and
   permissions. This child has not established that any such tooling exists.
2. Resolve the exact functions below in that ELF, including any compiler clones.
   Confirm return probes can pair their actual out-of-line entries. A missing,
   inlined or multiply ambiguous symbol is unavailable coverage, not zero time.
   Do not silently probe an arbitrary clone/address. A diagnostic rebuild would
   be a different product and needs a separate explicit decision; it is not this
   same-product plan.
3. Require at least create-resume/adoption and PUT-admission/fragment-send splits
   before running many again for this purpose. If preflight cannot supply those,
   keep the planned deep phase diagnostic and report attribution blocked on
   observer capability, without launching another uninformative many run.

Trace targets, measured as inclusive entry-to-return elapsed time:

| Outer operation | Targets | Discriminating question |
|---|---|---|
| Create/open | efs_fuse_create_at, efs_client_create_resume, efs_open_acquire_created | Retained namespace CREATE versus lease adoption versus remaining handler time? |
| PUT | efs_client_put_fragments_parallel, efs_client_put_admit, put_fragments_parallel_run | Ticket/session admission versus fragment path including member-side STATUS/storage? |
| REPORT | efs_client_report_dirty_ino, efs_client_rpc_report_dirty_pub, efs_client_rpc_report_resolve | Client preparation/retry versus publication exchange versus resolution? |
| Exit residual | efs_fuse_release_ino | Is lease release substantial outside CLOSE-PROF? |

Some symbols are static/optimized, so this table is a source-derived target list,
not a promise that all are attachable. Fragment-run is deliberately a separate
required target: subtracting admission from whole PUT also includes other local
work and cannot by itself prove slow storage. REPORT dirty_pub and resolve may
be nested within outer REPORT; retain each separately and never sum nested totals.
Multiple retry invocations count separately from logical files. Return-code
counts may use scalar return values only; no argument buffers, inode IDs, paths,
file bytes, network payloads or stack traces are collected.

Observer contract for the coordinator to implement only after preflight:

- Filter the exact client-b PID in-kernel. At most10 verified function pairs.
  Bound active (thread,function) entries to256, maximum nesting4; bounded
  counters/histograms by function only, no unbounded per-call records.
- At most90s attachment, at most30000 probe callbacks, at most64KiB final output,
  at most250MiB observer service memory; no periodic per-call logging. A cap,
  pairing failure, missed return, process/PID identity change or attachment
  failure marks capture incomplete and detaches; never silently discard it as
  successful evidence. Observer exit/timeout kills its own process group only.
- Arm and record monotonic start before the native runner. After its result,
  disarm, detach and record end; retain native markers and both timing bounds.
  Active calls at cutoff are reported as incomplete, not zero-duration. This is
  a shared-client enclosing window, not exact per-file correlation. Other mount-b
  peer activity and setup/cleanup remain explicit caveats. Do not infer that
  all release calls belong to the many case.
- Emit per-function completed count, error count, total/max ns, fixed latency
  bins, unmatched/overflow counters and run/source/executable/tool identities.
  Keep the current native open/write/exit aggregates beside these values.
  Validate tracer bookkeeping on a local synthetic nested/error/timeout program
  before attachment; prove caps terminate collection and detach. This is a
  prerequisite, not a claim that a tracer has been implemented or tested here.

Decision rule after the single capture: choose a product change only if a
specific code path is both exercised and dominant enough to explain material
wall time, and a targeted regression reproduces its avoidable work/refusal.
If admission dominates, inspect session/ticket exchanges; if fragment-run
 dominates, next inspect member STATUS versus stream guard/store under a separate
reviewed plan; if CREATE/adoption dominates, inspect those exact retained steps.
If only aggregate recv time is high, it still combines queue/wire/server work and
is not a root cause. If no split is trustworthy, stop with the remaining gap,
not another speculative optimization. No new fixture or observer was launched,
no daemon changed, and no deadline widened for this proposal.


### Observer preflight: missing run symbol, narrower candidate boundaries

Coordinator's read-only preflight on efs1 reports bpftrace0.23.5, perf,
kernel6.19.14-108.fc42.aarch64 and readable uprobe_events under sudo. Exact
normal52c5c54a6 ELF contains the nine named public targets, but no
put_fragments_parallel_run or clone. No attachment/case was run. This disproves
availability of the required run-level boundary in the previous plan; it does
not prove another function was inlined or that a guessed offset is safe.

Coordinator also reports fullnormal08coverage215PASS/5FAIL/3SKIP and workload
1845PASS/1FAIL of1846: one unlink/fsync EIO at append-lock, exact retry PASS,
owned by the existing pressure investigation. That separate failure is not
attributed to many-files or used as permission for a new campaign.

Source-derived alternatives for one further read-only symbol/callsite inspection
of the SAME running executable (no tracer or case yet):

```
nm -an --defined-only EXACT_ELF | rg 'put_fragments_parallel_(once|body|run)|report_retry_pause|efs_client_stripe_note'
readelf -n EXACT_ELF
```

Record matching build ID/hash and inspect disassembly of the verified public
PUT function and any matching local functions to establish actual out-of-line
calls/return paths. A source function name alone does not establish that its
symbol covers every optimized callsite. Do not attach to an arbitrary address,
assume a clone's coverage, or treat no symbol as zero elapsed work.

- `put_fragments_parallel_once` (write.c) is a real source boundary: one
  attempt spans connection checkout, fragment sends, quorum replies and the
  remaining-peer drain, under the inherited deadline. Its return includes
  error/partial-attempt outcomes. `put_fragments_parallel_run` calls it up to128
  times and also performs retry pauses, reprobes, quota handling and degraded
  bookkeeping. An out-of-line once boundary can therefore provide trustworthy
  ATTEMPT elapsed/count/rc, not whole logical PUT or pure device time. Sum of
  sequential attempts per observed outer PUT may be reported only with explicit
  pairing; retry/backoff outside attempts remains unattributed unless separately
  measured. Never add concurrent fragment-member durations as wall time.
- `efs_client_stripe_note` (data_commit.c) is a distinct post-attempt owner.
  It can wait for commit_mu/sweep_mu and, when the table is full, execute
  stripe_prove/COMMIT before retrying. This is a concrete reason that outer PUT
  minus admission is not fragment-transfer time. Entry/return timing, if the
  ELF callsite is verified, isolates this cost without assuming it is zero.
- `put_fragments_parallel_body` would still include admission and stripe-note
  work; its presence alone does not satisfy the missing fragment boundary.
  `report_retry_pause` can separate explicit retry sleep only if its exact
  out-of-line calls survive optimization and probes are scoped to an active
  outer PUT on that same thread. It is not a substitute for attempt timing.
- Admission-return to stripe-note-entry is rejected as an exact fragment-run
  replacement: it can include re-placement/degraded bookkeeping and does not
  cover error exits uniformly. Generic send/receive functions likewise need
  connection/protocol correlation and omit caller polling/backoff; they are not
  a drop-in bounded substitute under the current no-payload observer contract.

If once AND stripe_note are verified out-of-line, revise the maximum10 target
pairs to: create_at/create_resume/acquire_created (3), outer PUT/admit/once/
stripe_note (4), report_dirty_ino/report_dirty_pub (2), release_ino (1).
Defer report_resolve in this first capture to stay within the existing cap.
This supplies an admission/fragment-attempt/bookkeeping split while explicitly
leaving retry gaps and REPORT resolution unassigned. It is a narrower honest
measurement than the unavailable complete fragment-run timing. Keep all prior
PID, map, duration, output, memory, pairing, synthetic-validation and cleanup
requirements. A trace with missing/ambiguous callsite coverage is incomplete.

At this handoff, neither once nor stripe_note has been verified in the exact
ELF by this child. No tracer implementation is prepared or claimed usable;
capability gap remains pending that specific inspection. If once is absent or
its coverage cannot be proven, keep the existing deep phase diagnostic and
report the gap. Do not run another many case merely to collect the same coarse
counters. No product edits, attachments, fixtures or deadline changes here.


### Exact ELF capability gap confirmed; phase-only diagnostic next

Coordinator's second read-only preflight of exact52c5c54a6 efs-fuse reports
SHA256 `04ea130d7490e69d831982c8c97b82548ad2f4a4fbeae798d5112576b764c57e`.
efs_client_stripe_note exists uniquely at0x46ec60, but
put_fragments_parallel_once and all searched clones are absent, as was run.
The numeric address is recorded only as preflight evidence, not a probe offset
or authorization to attach. The required fragment boundary is unavailable in
this unchanged ELF. Verdict: dynamic attribution capability BLOCKED; no tracer
attachment, incomplete capture or additional many case should follow this plan.
Timeout remains OPEN. Coordinator prioritizes its already-tested phase-only
full-suite diagnostic with exact product/harness provenance and unchanged limits.
No live actions or product changes performed by this child.

Possible future instrumentation-only build, PROPOSED / NOTIMPLEMENTED / NOTRUN:

Use source timing points, not noinline attributes, guessed assembly boundaries,
or changed retry/scheduling behavior. A dedicated default-OFF diagnostic flag
would gate monotonic clock reads and bounded aggregates. The normal product and
its acceptance run remain separate from this diagnostic binary and build ID.
Do not add the flag to the current fixture or implicitly authorize another build.

Start with PUT only, where source-level boundaries can answer the missing split:

1. In put_fragments_parallel_body, immediately bracket each
   efs_client_put_admit call: admission attempts, return-code classes and elapsed.
2. Immediately bracket each put_fragments_parallel_run call: complete fragment
   phase including retries, pressure pauses, reprobes and degraded handling.
3. In put_fragments_parallel_run, immediately bracket each
   put_fragments_parallel_once call: individual attempt duration and outcome.
   Separately bracket each explicit report_retry_pause call in that function.
   These measurements are nested inside run and must not be added to its total.
4. Immediately bracket efs_client_stripe_note in the body: post-fragment
   bookkeeping/COMMIT time. Time the outer body once for reconciliation; report
   the nonnegative residual as other body work, not network/storage latency.

A fixed phase enum and fixed return classes (OK/BUSY/QUOTA/STALE/FENCED/other)
feed count,total_ns,max_ns and fixed histogram bins. No dynamic labels, per-inode
maps, names, payloads or per-call logs. Keep counters in a fixed-size structure;
validate indexes, saturate counters with an explicit overflow flag, and cap
output to64KiB per diagnostic invocation. Capture completed calls at every phase,
not only >=100ms. Keep explicit entered/completed/in-flight counts so an expired
case does not silently exclude its longest calls. Observer errors must never
change the filesystem operation's rc, retry count or deadline. No lock or log I/O
around the measured operation; update aggregate state only after timing ends.
A short bounded publication mechanism for snapshots must be designed/reviewed
before implementation; do not insert blocking stderr writes on every PUT.

For any later open/REPORT extension, use similarly explicit boundaries around
retained CREATE resume, created-file lease adoption and REPORT exchange/resolve,
without treating nested phases as disjoint. Do not grow the initial PUT patch
into a general profiler before the missing PUT split is answered.

Meaningful implementation gates before deployment:

- Execute production instrumented control flow with a deterministic fake clock
  and controlled admission/attempt/pause/stripe-note helpers. Verify exact counts
  and attribution for success, multiple attempts, re-placement, BUSY/QUOTA,
  admission failure, stripe-note failure and early deadline exit.
- Negative controls move retry-pause time into attempt time or omit stripe-note
  accounting; expected phase totals must fail. A missing completion at cutoff
  must report in-flight rather than a zero-time completed call.
- Flag-OFF versus flag-ON runs of the same harness must produce identical ordered
  helper invocations, arguments, retries, returned errors and inherited deadline.
  OFF performs no observer clock/counter/output calls. This is control-flow
  equivalence evidence, not a claim of zero runtime overhead when enabled.
- Concurrent updates, fixed capacity, invalid phase, counter overflow, capped
  output and observer failure tests must preserve operation results. Prove
  snapshots cannot wait indefinitely or retain per-call data.
- Build diagnostic and normal binaries separately, record source/build/harness
  hashes and enabled flag. Run only a coordinator-authorized bounded diagnostic
  on the instrumented build; any timing result remains attribution-ON. The
  original normal300-file/75s acceptance remains owed regardless of that result.

This proposal introduces no new code, test result, build request or campaign.
The confirmed unchanged-binary capability gap is the current decision, and the
phase-only full-suite diagnostic is the coordinator's selected next step.

### 2026-11-20: bounded PUT observer implemented; local validation only

Implementation commit: `177454e5f6ffd7082fca582f1cc7448eb29268bc`.
The earlier proposal is now implemented behind default-OFF
`EFS_PUT_PHASE_DIAGNOSTICS=1` plus explicit `EFS_PUT_PHASE_PATH` startup opt-in.
The operational contract is `docs/how-it-works/put-phase-diagnostic.md`.
No VM/product build, deployment, fixture change, tracer attach, deadline change,
or live case run was performed. The many-files timeout remains OPEN; this is
instrumentation, not evidence of a performance fix. Coordinator review precedes
any separately authorized diagnostic build.

The observer uses a fixed 262272-byte shared mapping with 256 lifetime thread
rows, six fixed phases, entered/completed/in-flight counts, outcome classes,
latency totals/maxima and histogram bins. All concurrently accessed shared words
are atomic; compilation requires lock-free 64-bit atomics. The operation path
has no allocation, output, mutex or unbounded retry. Slot claiming is bounded;
rows are never recycled. A native atomic reader makes at most three attempts per
row and marks skipped/invalid/overflowed captures incomplete. JSON output is
capped at 64KiB. Startup publishes an initialized private file exclusively;
setup failure leaves the observer disabled without changing PUT results.

Final-source local validation on Darwin arm64, Apple clang 21.0.0
(clang-2100.3.34.2), Python 3.15.2:

- `python3 tests/test_put_phase.py`: 8 PASS (3.336s).
- Same eight tests with ASan+UBSan: PASS (4.934s); with TSan: PASS (5.355s),
  using `PUT_PHASE_TEST_CFLAGS` as documented in the test.
- `python3 tests/test_put_retry_budget.py` and
  `python3 tests/test_put_reply_deadline.py`: PASS.
- Canonical `sh scripts/rebuild-code-graph.sh`: completed, eight known-bug
  checks PASS. `python3 tests/test_code_graph.py`: 13 PASS (66.194s).
  Generated graph snapshots were restored, not included in the code commit.
- `python3 scripts/gen_settings.py --check`, concern-map validation and
  `git diff --cached --check`: PASS.
- Enabled and disabled `put_phase.c` compiled with `-O3 -std=c99
  -D_GNU_SOURCE -Wall -Wextra -Werror -Iinclude -Isrc/client`: PASS.
- Environment inventory gate: FAIL on exactly two pre-existing missing rows,
  `EFS_FAULT_SYMLINK_CREATE_FILE` and `EFS_FAULT_XATTR_REMOVE_REPLY_FILE`;
  both references were verified in the pre-change HEAD. No unrelated fix made.

The harness executes the actual PUT retry/body functions with a deterministic
clock. OFF/ON ordered helper transcripts, results, retries and inherited
deadlines match across success, BUSY retries, QUOTA re-placement, admission and
stripe failure, expiration and clipped pause. Exact phase totals are asserted.
Negative controls misattribute pause to attempt or omit stripe accounting and
fail expected attribution. Tests also cover abandoned in-flight work, concurrent
writers/readers, thread exit/churn and capacity exhaustion, nesting bounds,
clock errors, errno preservation, histogram boundaries, counter/sequence
overflow, malformed snapshots, bounded odd-sequence reads and output caps.
Disabled or failed setup adds no operation-path observer clock calls.

Limits: no full Linux/product build has run. Deterministic equivalence and local
sanitizers do not establish unchanged live scheduling or deadline outcomes.
Snapshots are coherent per row, not globally instantaneous, and aggregates are
process-lifetime rather than case-exclusive. Nested phases must not be summed;
residual body time is emitted only for complete, quiescent, nonnegative totals.
Exhausting 256 distinct producer threads marks capture incomplete. Read the live
mapping on the producer host, not a concurrently copied raw file. The private
backing file must not be truncated while mapped; external mutation/backing-store
failure can fault the mapping and lies outside observer isolation. PID/source/
binary provenance must be checked by the coordinator; supplied metadata is not
an independent executable identity proof. Original normal-build acceptance is
still owed regardless of future attribution-ON results.

### 2026-11-20: future PUT attribution lifecycle; local PASS, live NOTRUN

Purpose: prepare one bounded instrumentation-ON attribution round for the OPEN
many-files75s failure, without changing normal acceptance or launching another
campaign. Implementation: `d8b6af0ecd003c0db18f11c49db8bf2b38d011ad`, based on
parent `1120de29c869a3325fafc32bbf852f0a3bda1b1b`, isolated branch
`codex/put-attribution-lifecycle-20261120`. No product source changed in this
lifecycle commit. The coordinator's normal09 partial report (209PASS/4FAIL/3SKIP
of216 with many-files timeout recurring) is external, incomplete evidence, not a
result of this patch. The timeout remains OPEN.

`put-attribution` is a named diagnostic mode requiring an instrumentation-ON
source/build-command/compile-definition receipt, all three product SHA256s,
and independently hashed native reader with exact source, command and compiler.
The normal/many-close/deep-phase-only gates reject that build; relabeling its
manifest as ordinary coverage is also refused. There is no generic binary-guard
bypass. All staged harness bytes retain their separate exact source/hashes.
The reader is staged and verified, not compiled on the active fixture.

Only efs1/client-b receives the observer path. One ordered full coverage round
runs through mount-b so that selected client observes the exercised mount;
normal coverage continues to use mount-a. Original all-suite, jobs1, case budgets
(including many75s), outer1200s ceiling, background workload, quota2G, TCP and
client/coverage/workload250M limits remain intact. No case filter or retry round
is added. The coordinator still owns normal drain/closure after coverage ends.

Before/after-round snapshots verify Linux ELF SHA256, exact command/mount,
client-b cgroup, observer environment, PID/start ticks and reader hash. Mapping
identity and producer-start timestamp are pinned across boundaries; identity is
checked before and after native reading. Pre-round proof failure prevents the
suite; post-round capture failure is explicitly unavailable while preserving
suite verdicts. The first snapshot is saved before suite launch. Each native
read retains in-flight/incomplete metadata and scan windows; the two-boundary
receipt has a64KiB total cap. Counts remain process-lifetime and include concurrent
background work. No subtraction, per-case denominator or nested-phase sum is
reported. Mapping cleanup occurs only in the explicit existing prune path after
fresh all-owned-process/mount/unit closure verification and receipt persistence.

Local environment: Darwin arm64, Python3.15.2, Apple clang21.0.0. Synthetic local
fixtures only; no cluster, live Linux PID/cgroup, transport, mount, direct/buffered
I/O or production data was exercised. Exact commands and final results:

- `python3 tests/test_soak_put_attribution.py`: 8 PASS (0.975s). Includes mode,
  build/source/reader metadata, live-identity model, changed mapping/producer,
  output cap, one-round boundary order, timeout, normal-mode isolation and
  live-mapping prune refusal negative controls.
- `python3 tests/test_put_phase.py`: 8 PASS (5.544s).
- `python3 tests/test_soak_prepare_continuous.py`: 11 PASS;
  `python3 tests/test_soak_start_continuous.py`: 13 PASS;
  `python3 tests/test_soak_continuous_coverage.py`: 6 PASS;
  `python3 tests/test_soak_fixture_archive.py`: 7 PASS;
  `python3 tests/test_soak_close_continuous.py`: 17 PASS.
- `python3 tests/test_soak_deep_phase_only.py`: 12 PASS (1.314s), outside the
  local sandbox because it denies temporary Unix-domain socket binds. The
  sandbox run failed on that restriction; no VM/network campaign was involved.
- `python3 tests/test_make_test_recipe.py`: PASS. Wired both new lifecycle and
  previously omitted PUT observer tests into `make test-all`; budget catalogue
  passes, Linux per-host timing validation still owed.
- `sh scripts/rebuild-code-graph.sh`: PASS, eight known-bug navigation checks;
  `python3 tests/test_code_graph.py`: 13 PASS (68.692s). Known graph gaps remain:
  protocol.h partial parse,86 symbol-empty files,2462 unresolved calls. Generated
  graph snapshots were restored rather than committed. Whitespace and Python
  syntax checks PASS.

Future build, receipt schema, prerequisites, exact prepare/start commands,
interpretation and closure/prune instructions are committed in
`docs/how-it-works/put-phase-diagnostic.md` under “Future one-round lifecycle”.
No Linux product/reader build or ELF identity exists for this patch yet; no
instrumentation-ON binary is being labeled as the normal product. Live NOTRUN:
no VM build, deployment, active fixture change, tracer, deadline extension or
extra campaign was performed. Source/hash metadata is declared build provenance,
not a reproducible-build proof. Linux deployment/procfs checks, actual reader
execution there, overhead measurement and original normal acceptance remain
coordinator gates. The observer's per-row, fixed-capacity, process-lifetime and
live-map external-mutation limitations still apply.

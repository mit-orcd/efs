# Mac deleting-soak repair: harness and xattr replay

Gate: original Mac 24-hour functional/deletion soak. Overall verdict remains
FAIL (19 observed workload failures). Xattr replay repair passes targeted validation;
other product findings remain open and the replacement continuous run is NOTRUN.

Original tested source: fadaf1bc80103b4dbd2712e5a2304ba238e13cc7.
Repair base: 02c3c2f02 (devel), separate branch codex/mac-soak-repair-20261120.
Repair binaries were built only in isolated validation fixtures; no continuous
run has been deployed. Exact original
binary hashes and original start/end are in the compact local run.json and
binaries.json under /Users/mike/Documents/Codex/efs-soak-20261119.

Environment: three existing Fedora 42 ARM64 Tart VMs, about 2 GiB RAM each;
TCP, direct fragment I/O, three members, 2 GiB per-daemon quota. Two client
VMs, two FUSE mounts each, four workers each, 100 fixed reused slots per VM,
256 KiB payload, six profiles, 45 s child deadline. POSIX serial suite every
80 minutes, original per-case limits, 1200 s outer limit. Successful and failed
transactions clean their fixed names. No raw payload is retained here.

## Changes and checks

`scripts/soak/workload.py` derives from the original error-observed harness.
RetryTracker counts the exact seed/slot/profile retry once and clears it on
completion; future reuse of a failed slot no longer increments a misleading
reproduction count. An in-workload retry is explicitly not isolated reproduction.
The original harness counted later slot reuse; original results are not rewritten.

`scripts/soak/store_usage.py` retries one failed du walk, accepting only a wholly
successful walk. It never uses a failed walk's partial total. Persistent errors,
timeouts and malformed totals still deny admission. The future monitor integrates
this helper and reads its owned remote root from its manifest. Thresholds remain
Mac >100 GiB free, guests >5 GiB data, >1 GiB OS, >200 MiB available RAM,
store <6 GiB; workload's independent >4 GiB guard remains.

Reproduce locally from this checkout (Python 3; no VMs needed):

```
python3 tests/test_soak_store_usage.py
python3 tests/test_soak_retry_tracker.py
python3 tests/test_soak_workload_accounting.py
python3 tests/test_soak_lease_writer.py
```

PASS: 4 measurement tests, 4 retry identity tests, 1 real-scheduler mocked-child
integration test (>200 transactions, four injected failures, four exact retries,
subsequent slot reuse). Tests use temporary directories and delete them on exit.
One additional injected-replace-failure test passes for atomic lease publication: failed publication preserves the old lease and its original expiration, and removes its temporary file. The future monitor invokes lease_writer.py; deploy that helper alongside workload.py, retry_tracker.py and store_usage.py. No production latency/performance claim follows from these tests.

Compact original observations: du can lose `.efs-reclaim-state.tmp` during
reclamation; successful subsequent walks restore admission. One traced xattr
ENODATA is at removexattr after successful peer GET. Two attributes-profile
errors occur at initial fsync; nearby report logs show unknown-outcome deadlines.
Two publish-profile assertions occur at initial write result checks near cache
pressure. Isolated replay of those five seeds passed. Earlier namespace, sparse,
unlink-open, POSIX timeouts and hardlink count findings remain open. No cause is
inferred solely from temporal correlation. The actual xattr return path still
needs a deterministic lost-reply regression and replay-safe mutation design.

## Remaining gates

Original evidence is preserved and the original run is closed. These scripts are not yet a deployed 24/7
lifecycle: bounded continuous summary rotation, restart identity,
service lifetime handling, binary identity and real-VM integration remain gates.
Do not launch them against the original fixture. Before the replacement run,
close the original owned services/mounts, verify closure, preserve compact final
results, then remove owned raw stores/builds/temp. Never delete a mounted tree.
All product findings require individual fixes/validation or explicit unresolved
status. No disks enlarged, snapshots created, unrelated processes changed or push.

## Final original baseline (closed)

Both clients completed with issues: 155,484 transactions, 155,465 PASS and
19 FAIL (13 on efs1, 6 on efs2). All 18 serial POSIX rounds completed,
4,014 selected results: 3,892 PASS, 72 FAIL, 50 SKIP. Failed-case counts:
dir_many_files 17, names_crazy_dirs 16, concurrent_creates_same_dir 16,
mtime_monotonic_many_writes 18, dir_deep_nesting 1,
dir_deep_nesting_beyond_64 1, names_crazy_roundtrip 2, hardlink_three_names 1.

Compact final receipts and verified binary identities are local
`/Users/mike/Documents/Codex/efs-soak-20261119/final-summary.json` and
`final-efs1.json`, `final-efs2.json`, `final-efs3.json`. All four normal unmounts
succeeded; post-stop inspection found no fixture processes or mounts. Owned
stores, source/builds, binaries and raw logs were pruned, with per-host
`pruned-efsN.json` receipts. efs1 client-a recorded -15 after normal unmount and
explicit service stop; no retained unmount-data-loss/force-discard markers.
No precise cumulative drain duration is claimed from sparse retained samples.

## Xattr replay repair (implemented; validation in progress)

Current mutations send only UUID/epoch, while generic RPC retries can resend
on lost replies. The host submits each received REMOVE; metadata correctly
returns NODATA for an absent name. A successful REMOVE whose reply is lost
therefore needs replay protection. This source trace does not prove that the
natural ENODATA events followed that path.

Use the existing bounded opid request identity and contiguous acknowledgement,
not an in-memory cache or treating NODATA as success. Client admission must own
an opid slot until terminal completion. Handler and log command must require
full identity for mutations; GET/LIST stay reads. Serialized apply must probe
the durable receipt before changing the attribute, and atomically commit the
attribute/inode update with its receipt. Deterministic refusal verdicts also
need receipts. If the receipt window cannot accept an entry, refuse before
mutation, never apply unprotected. A distinct subsequent REMOVE must still
return NODATA. Validate lost-success reply, concurrent same-id requests,
restart replay, fresh-id absent REMOVE, CREATE/REPLACE refusals, full window,
fencing and malformed wire/log identities before deployment.

Live xattr validation (2026-11-20): three private loopback members, 1 GiB quota each, fault-enabled client. `python3 tests/test_xattr_replay_live.py` PASS: one successful REMOVE reply consumed by test hook; ordinary retry succeeds; fresh REMOVE returns ENODATA. Normal unmount, client exit 0, no fallback cleanup, owned processes ended and raw test stores removed. Initial one-member attempt could not form (harness setup error), also closed and removed. The frozen-baseline control below and handler/log framing regressions pass; this does not establish causality for the natural soak failures.

Frozen-original negative control: `fadaf1bc80103b4dbd2712e5a2304ba238e13cc7` plus only the test fault hook returned ENODATA (61) after losing the successful REMOVE reply. Three members, client exit 0, normal unmount, no fallback cleanup; raw fixture removed. Reproduce by archiving that revision, running `scripts/soak/prepare_xattr_baseline_control.py ARCHIVE`, building with `EFS_FAULTS=1`, and running `EFS_XATTR_BASELINE_CONTROL=1 python3 tests/test_xattr_replay_live.py`. Repaired run succeeds without the control flag. Natural-soak attribution remains unproven.

Targeted validation for this repair tree (parent `59a3606ad` plus the changes in this commit): Linux `make -j2 all`, `./tests/test_meta_apply test_xattr test_xattr_replay` PASS. Memory and synchronous LSM cover receipt persistence after reopen, successful replay, fresh absent REMOVE, CREATE/REPLACE refusal replay after external changes, full receipt-window refusal without mutation, malformed identity, and fencing. Local `test_xattr_rpc_identity.py` and `test_xattr_wire.py` PASS: extracted production functions with stubbed transport/host/metadata validate identity framing, slot release, truncated/oversized log and wire rejection, and read framing. Live repaired test uses an EFS_FAULTS client, three private TCP members on efs1, 1 GiB quota each, one empty file and one xattr; client exit 0 and no fallback unmount. No full-suite qualification or natural-soak causal attribution is claimed. Graph rebuild reports a pre-existing protocol-header parse gap and unresolved call edges; graph navigation is not runtime proof.

Validated Linux binary SHA-256: efsd `a7a1da80604f00dd6b949246c7bc6616a4c07a12b633b31922a33b6cd77913fb`; fault client `498688516f6f21f84b1a0593780bf51019b03149a50fd642a5841d6d6e3e1d02`; expanded metadata test `893db31ba3f9ba11ef7281a21049be62ef841271329e0404ee1e17c2d9d584d0`. Archive builds report unknown descriptive version; these hashes identify the tested binaries. Deployment must embed the repair commit identity.

Isolated timeout probes on the same tested repair binaries: `TMPDIR=OWNED_SCRATCH python3 scripts/soak/probe_posix.py CASE` for `mtime_monotonic_many_writes` and `names_crazy_dirs`. Original 15-second case gates PASS at 8.8 s and 5.7 s; separately labelled diagnostic 60-second minimum runs PASS at 8.9 s and 5.6 s. Three loopback members on efs1, 1 GiB quotas, one mount, no concurrent soak. Both clients exit 0 with normal unmount and no fallback, stores removed. This is neither the original distributed loaded topology nor a timeout fix claim. Original symlink EIO examples identify the syscall; zero-written blank sparse/namespace assertions occur during initial payload writes, before the named profile operations. New diagnostic messages preserve exact no-progress returns without converting failures to passes.

Loaded diagnostic probe: `probe_posix.py mtime_monotonic_many_writes --load` uses four bounded workers with fixed reused slots, two-second think time, the six original profiles, and two local mounts. Original 15-second mtime gate PASS11.0s, separate diagnostic run PASS10.6s; background32/32 transactions PASS. Both mounts normal unmount/exit0, no cleanup fallback, owned stores deleted. This small loopback test does not reproduce the distributed 24-hour failure. Error-only `symlink-fail` diagnostics now identify target-write/empty-target/publication and inode/rc, preserving the EIO verdict and omitting paths/payloads; injected write and publication refusal checks PASS. These diagnostics are not a namespace fix.

Distributed bounded validation attempt `mac-validation-20261120-02` uses exact normal revision41836ece0 on three Fedora ARM64 VMs, four FUSE mounts and eight deleting/reusing workers, 2GiB/member quota. All four original POSIX cases (mtime, names, concurrent creates,300files) exceeded their unchanged15/15/15/75s deadlines. Separate diagnostic `scripts/soak/measure_mtime.py MOUNT` bounds80appends at60s:78iterations completed before timeout; close79calls49.506s total/625.627ms median, open7.358s, stat3.334s, buffered writes0.284ms. Fixture cleaned. This localizes time to close but does not identify its internal cause or satisfy the original gate. Attempt01 was an owner-mismatched mount readiness harness failure before workloads; its closure receipt is preserved separately.

Continuous-monitor preparation (not deployed): explicit `mode: continuous` with no end uses288 five-minute observation slots and32 checkpoint slots; finite mode retains its existing filenames. `tests/test_soak_snapshot_ring.py` PASS checks320-file bound over4000simulated minutes, restart idempotence, schedule and truthful late-observation timestamps. Guard thresholds and90s lease expiry remain unchanged. The continuous workload/service lifecycle and deployment remain pending.

Profiling attempt03 completed207/207workloadtransactionsPASS; every ownedclient/node exited0, allmounts/processesverifiedgone,rawstores/logsremoved. EFS_RPC_PROF slow-path summaries: efs1client195closes79.363s (PUT29.166s,REPORT50.194s); efs2client121closes70.311s (PUT26.862s,REPORT42.054s). Server223slowREPORTs spent57.072s in finish (median251ms), pack/push below1ms. These overlapping per-operation sums are not elapsedwalltime or all-operation histograms. Compact collection is reproducible with `scripts/soak/collect_profile.py OWNED_REMOTE_ROOT efs1 efs2 efs3`; never copy rawlogs. Separate40write/fsync temporary-file controls had8.6–17.5ms median latency; not a proof of allpublication overhead. Further serverphase profiling remains necessary.

Continuous lifecycle groundwork (not deployed): `workload.py run ... START continuous` retains fixedslots,leases andfree-spaceguard, reportsendnull, and stops newadmission on `drain.request` while waitingfor admittedchildren. Three scheduler testsPASS, including finite retryaccounting and continuousdrain. `service.py ROOT NAME --continuous COMMAND` removes only the90000s finite lifetime, retaining the2GiB emergencydiskfloor,2schecks,ownedprocessgrouptermination andtwo1MiB logs; two service testsPASS. Deployment must retain systemd memorylimits and the watchdog thresholds. No remaining productfailure is labelledfixed by this groundwork.

Short-probe instrumentation: opt-in EFS_WRITE_PROF now emits cumulative snapshots at proposal1/100/1000 before the existing10000-proposal cadence. The compiled histogram regression checks the exact schedule through30001proposals and UINT64_MAX, as well as concurrent histogram updates and formatting. Profiling remains off by default. This is diagnostic instrumentation, not a fix for the four deadline failures; a new explicitly identified binary build is required before its next distributed probe.

Distributed profile reproduction: build the cited source normally on efs1 in an owned `/data1/efs/evidence/BUILD/src` tree, embedding EFS_GIT_ID/DESCRIBE/BRANCH. Create a fresh local directory with `build.json` containing the full `source` commit and `hashes` mapping for efsd, efs-fuse and efs-mgmt (SHA-256 of those exact binaries). With SSH/sudo access to efs1/2/3 and unused TCP19433, run `python3 scripts/soak/prepare_distributed_profile.py LOCAL_DIR mac-validation-UNIQUE /data1/efs/evidence/BUILD/src`, then `python3 scripts/soak/distributed_profile.py LOCAL_DIR`. The prepare command verifies hashes on every host and refuses an existing remote identity. The controller refuses an existing run, uses three2GiB stores/four mounts/eight workers for120s plus50s drain, enables RPC/write-phase profiling, collects compact summaries, normally unmounts, stops only its units, verifies no owned process/mount, and deletes raw stores/logs. Fixed Mac100GiB/guest5GiB/OS1GiB/available-memory200MiB/store6GiB guards,90s leases and systemd memory limits remain unchanged. The diagnostic80-append60s limit is explicitly not the original15s acceptance gate. Collector retains at most16 bounded phase-summary lines per service; sums overlap and snapshots are cumulative.

Attempt04 (2026-11-20) tested normal source e581f048c063d8002c06596df20733ba578edcbc, three Fedora ARM64 VMs/TCP, same2GiB/member quotas/four mounts/eight workers and fixed guards, with EFS_RPC_PROF=1/EFS_WRITE_PROF=1. Workload204/204transactionsPASS (102per host), every owned node/client/workload/coverage exit0, normal unmounts and no owned processes verified before raw stores/logs deletion. Diagnostic80appends completed34.480s (close24.281s,open9.288s); the original15s gate is still not met. The last available leader write-phase snapshot covers only about1000proposals: persist1001samples21.716s total (21.7ms mean), commit_apply780samples44.832s total (57.5ms mean); mutex acquisition1003samples2.215ms total and wake780samples61.295ms total. Histogram p50 upper bounds are32.767ms persist and65.535ms commit_apply. These overlapping cumulative early samples include startup and cannot prove the full run's bottleneck or justify weakening durability. No new product fix claimed; next trace quorum/durable publication stages with fuller interval coverage. Binaries SHA256: efsd85a95ac5d7c988616e31b4e04a234c959751aeb555b621b7b93efed3b5aacbb7; efs-fuse d7bfdf76d2993e02f612fda598f2db48f51359416e83c50ff64218844b57b637; efs-mgmt ee40697cdbcb76c640d1eacc91c8d825530cf8a850e09692df58e7105a67baa2. Compact local evidence: `/Users/mike/Documents/Codex/efs-soak-validation-20261120-04`. Generic reproduction scripts preserve the tested controller's guards and lifecycle; their CLI parameterization was compile-checked, with underlying service2tests and scheduler3testsPASS.

Attempt05 repeats the same normal e581f048c binaries/topology/guards, adding existing EFS_BATCH_OBS=1/EFS_RAFT_OBS=1. Generic prepare/controller execution PASS:174/174transactionsPASS (87perhost), all owned service exits0 and normal closure verified; raw stores/logs removed. Diagnostic80appends took52.904s, with42.536s in close; instrumentation and run variability prevent a clean performance comparison to attempt04. Compact profile-summary.json retains one cumulative batch histogram and at most16Raft-summary lines per service. Live collection validated those bounds and all three hosts. Final sync errors:0/5915,0/5860,0/5941syncs; follower errors and inbox drops zero. AppendEntries timeout counters:1/5388initial windows on efs1,1/7389 on efs2,0/0 on efs3; these are protocol counters including startup, not failed workload transactions. Mean sync times16.143/16.193/15.781ms and inbox ages11.505/9.862/34.457ms; sampled transport averages below1ms. Follower receive batches cross a synchronous durable-log barrier under the host mutex, with handoff only after each completed batch. Publication preserves PREPARE/DECIDE/RESOLVE barriers. These observations do not establish a safe fix; neither barrier may simply be removed to meet the15s gate. Four original deadline failures remain open; no continuous deployment or performance-fix claim.


### Withdrawn same-group publication experiment (2026-11-20)

Verdict: **NOT A FIX** for the distributed 80-append deadline failure. An
uncommitted overlay on `139121369` combined a same-group transaction's DECIDE
and RESOLVEs after PREPARE. Memory and synchronous-LSM rollback/replay tests
passed, as did the existing cross-group forward-abort live test (12/12 forced
refusals, maximum write+fsync 0.5 s within 3 s). These establish only the
experiment's tested behavior, not relevance to the original failure.

A new three-member TCP loopback, 1 GiB/member, buffered FUSE gate on efs1
attempted to kill the coordinator after the compound command applied and
before its reply. Its 4 KiB overwrite never reached the fault barrier; the
gate **FAILed** after 36.29 s, before any deliberate coordinator kill. No
safety intervention occurred. All owned processes/mounts closed and raw
fixture stores/logs were removed; compact receipt remains at
`/data1/efs/evidence/mac-repair-20261120/local-commit-crash/result.json`.
Binary label was `139121369-local-prototype`, not a qualified commit.

Source inspection explains the missing trigger: the REPORT unit packing
path queues a transaction only for `u->n >= 2`; one mapping is submitted
directly through `host_pub_batch_push`. The original 80 one-byte appends
stay within one chunk. Combining that unused transaction path therefore
cannot remove their measured latency. The candidate was withdrawn without
commit/deployment; its source/test patch is preserved locally as
`efs-soak-20261119/undeployed-local-commit-experiment.patch`. The owned remote
build is experimental and must be replaced from committed source before
further acceptance/deployment.

Reproduce the relevant path with `python3 scripts/soak/measure_mtime.py MOUNT`
and inspect `server_raft_host_report` unit packing and
`host_complete_single_append`. The diagnostic's 60-second bound is not the
original 15-second acceptance gate. Remaining work is the actual single-map
REPORT/append path; all original timeout verdicts remain open.


### REPORT phase coverage correction

The existing `report-split finish_ms` ends before append completion and
also excludes ReadIndex/admission. It cannot account for the complete server
REPORT latency. Added `report-phases` for calls taking at least 100 ms, with
disjoint microsecond intervals: admission, packing/activation/push, batch
submission, log release/sync, apply wait, multi-chunk units, and append
resolution. Total excludes routing before the local execution path.
The final interval includes the existing slow-log bookkeeping as well as
append resolution. No proposal, sync, wait, retry or deadline changed.

`collect_profile.py` aggregates these samples separately from legacy
millisecond fields and counts nonzero statuses, including negative values.
Synthetic collector validation **PASS**: one 200000-us sample with negative
status, phase sum exactly equal to total, and independent legacy 120-ms
finish sample. This is log parser validation, not performance evidence.
Reproduce live collection with
`python3 scripts/soak/collect_profile.py /data1/efs/evidence/RUN efs1 efs2 efs3`
after running the bounded distributed profile harness described above.
Only slow calls present in retained bounded logs contribute to these sums;
overlapping requests must not be interpreted as elapsed wall time.

Normal Linux build and fresh distributed measurement completed as attempt 06
below. The original performance verdict remains **FAIL**.


### Attempt 06: disjoint REPORT timing (a60d9df3c)

Exact normal source `a60d9df3cfb7d32a03c7784fd2b35dff07e78ed0`, all three
binary version strings matched. Three Linux VMs efs1/2/3, TCP, 2 GiB per
member, four buffered FUSE mounts, eight workers for 120 seconds plus
50-second drain allowance. Same disk/memory floors, expiring leases and
bounded service logs; RPC/write/batch/Raft profiling enabled as in attempt 05.

Reproduction: build `make -j2 all` with `EFS_GIT_ID` and `EFS_GIT_DESCRIBE`
set to the tested commit; record three binary hashes in a fresh local
`build.json`. Run `prepare_distributed_profile.py LOCAL mac-validation-UNIQUE
/data1/efs/evidence/BUILD/src`, then `distributed_profile.py LOCAL`. Both
scripts are in `scripts/soak`; never reuse an existing run identity. The
controller collects compact summaries, normally unmounts, stops only owned
services, verifies no owned process/mount, and prunes raw stores/logs.

- Functional transactions **PASS 195/195** (98 + 97), all cleaned.
- Diagnostic 80 appends: 32.232 s, close 22.703 s, open 8.602 s, stat
  0.377 s. This is still above the original 15-second gate; no performance
  repair or original-case acceptance is claimed.
- 79 slow single-record REPORT samples, zero nonzero verdicts: total
  12.601 s; admission 0.077 s, packing/push 0.002 s, submission 0.003 s,
  log sync 2.609 s, apply wait 7.232 s, multi-chunk units 0.000007 s,
  append resolution including diagnostic bookkeeping 2.678 s.
- 194 slow multi-record samples, zero nonzero verdicts: total 93.111 s,
  including packing/push 30.572 s and units 62.098 s. These background
  samples must not be conflated with the single-record path.
- All services exited 0, all three hosts verified closed; raw stores/logs
  pruned. No guard intervention. Compact build/profile/closure manifests
  remain in local `efs-soak-validation-20261120-06`.

Samples cover slow calls in retained log windows, can overlap, and do not
identify every call as belonging to the diagnostic file. They narrow the
single-record path to durable publication wait/sync and append completion;
they do not prove the cause of queueing or justify weakening sync barriers.
Next investigate interaction with background multi-record persistence and
apply scheduling. Collector now partitions single/multi record samples;
synthetic partition counts, negative statuses and aggregate conservation
checks **PASS**. Graph checks and test-catalog checks passed for a60d9df3c.


### Redundant log barrier for an already-covered waiter

Purpose: investigate attempt 06's sync/apply latency without weakening
durable acknowledgement. Baseline `4c0d8aa85` has a reproducible redundant
`fdatasync`: a batch ending while another sync is in flight allocates a
newer sync round, then performs another barrier even when the first syscall
already covers the batch's complete byte prefix.

Repair: capture that caller's logical byte boundary on entry to
`log_sync_locked`, and after every wake check the persisted boundary before
starting another syscall. Check the I/O-failed latch first. A later appended
tail is not covered by this return and retains its own sync requirement.
No batching delay, timeout, guard, persistence mode or ACK barrier is relaxed.

Regression: `python3 tests/test_raft_sync_rotation.py` on Linux efs1 with
real synchronous disk stores and linker-wrapped `fdatasync`. The first
syscall is stalled; a second batch waits for that same prefix; an unrelated
record is appended while it waits. The unchanged baseline **FAILs** the
assertion that only one syscall occurred. The repaired source **PASSes**,
including exact durable indexes excluding the newer record, its subsequent
required sync, cold reopen, rotation exclusion, and failed-sync fencing.
The test deterministically waits for the second caller to join the sync
round; it does not depend on timing a scheduler race.

The tested source is `4c0d8aa85` plus the accompanying raft_log.c patch and
extended existing test; the test compiles production sources directly,
not a separately labelled daemon. `test_raft_rotate_stall.py`,
`test_report_log_coverage.py`, `test_propose_hold_ownership.py` and the test
catalog gate also **PASS**. The failed baseline's owned temporary store was
removed after process/mount checks; successful fixtures self-cleaned.

This fixes a demonstrated extra barrier, not a proven explanation of the
original timeout. Normal committed-revision build and bounded distributed
remeasurement remain required before deployment or a performance claim.


### Attempt 07: captured-prefix repair, no deadline improvement

Normal exact source `4d4062bb922923d878c1be2495502d5208d905c8`; all three
binary versions matched and hashes are in local
`efs-soak-validation-20261120-07/build.json`. Same environment, workload,
profiling, quotas and unchanged guards as attempt 06. Reproduce with the
same prepare/controller commands above using a distinct run identity.

Functional **PASS 192/192** (98 + 94), all transactions cleaned. All owned
services exited 0; all three hosts verified no owned mount/process, then
removed raw stores/logs. No safety intervention. Compact build, final,
profile and closure receipts remain in the attempt 07 local directory.

80-append diagnostic: **32.663 s**, versus attempt 06's 32.232 s. Close
22.945 s, open 8.708 s, stat 0.517 s. This supplies no meaningful timing
improvement and remains above the original 15-second limit. Do not claim
the original timeout fixed by the independently reproduced sync repair.

66 slow single-record REPORT samples totaled 11.385 s: log sync 2.094 s,
apply wait 6.222 s, append resolution/bookkeeping 3.019 s, admission
0.045 s, packing/push + submission 0.005 s. Zero sampled nonzero verdicts.
192 slow multi-record samples totaled 90.971 s, including packing/push
29.819 s and units 60.817 s. Different sample counts and overlapping
requests prevent treating these aggregate differences as a speedup.

The redundant-barrier repair is retained because its deterministic
regression proves the defect and preserves exact durable boundaries.
Remaining timeout investigation must address the underlying publication
and completion round trips under loaded storage; continuous deployment
remains pending.


### Continuous coverage lifecycle (not deployed)

Added `scripts/soak/continuous_coverage.py ROOT` for the future explicit
continuous manifest. It runs the unchanged POSIX `--suite all --jobs 1`
every 80 minutes, with the original 1200-second outer safety ceiling and
current write-lease admission. There are 32 compact round slots, cumulative
PASS/FAIL/SKIP/NOTRUN totals, bounded failure examples/counts and explicit
safety/missed-round counters. Slot reuse never resets cumulative failures.
Per-case verdicts remain in round receipts; transient TSVs are removed.
The 1 MiB input bound halts malformed/oversized coverage rather than
allowing unbounded result storage.

A lifetime exclusive file lock prevents duplicate runners. A persisted
RUNNING receipt after interruption, incomplete TSV/denominator, revision
change without a new identity, or outer suite timeout cannot become PASS.
Interrupted/timeout/harness failures halt only coverage; the main workload
is independent. `drain.request` prevents another suite. Service termination
forwards to the suite's private process group and reaps its direct child;
remaining owned group members are killed after the grace period.

Validation: `python3 tests/test_soak_continuous_coverage.py` **PASS 6 tests**
on macOS. Tests cover more than one full ring of failures with unchanged
denominators, duplicate due checks, stale/missing lease, missed rounds,
drain, interrupted/timeout refusal, partial results, revision mismatch,
real child timeout and real SIGTERM cleanup. The initial stop test exposed
subprocess retrying an InterruptedError from a signal handler; a dedicated
CoverageStop exception fixed it and the test passes. The new test is wired
into Makefile and budgets.tsv.

No continuous fixture was launched. Deployment still needs the owned
controller, monitor stop/lease shutdown and revision-boundary integration;
this runner alone does not establish continuous-run readiness.


### Monitor stop and lease-revocation handshake (not deployed)

Refactored the future monitor into an importable `Monitor` plus the existing
script entry point. Fixed Mac/guest disk, memory and store thresholds remain
unchanged, as do 90-second leases and approximately 15-second polling.
Continuous snapshots retain the bounded ring; finite checkpoints remain.

A lifetime exclusive file lock refuses duplicate monitors. `monitor.stop`,
an existing completion receipt, or SIGTERM latches stopping. The monitor
checks that latch before each lease write, including after inspection or an
earlier SSH call. Final shutdown persists the latch, attempts deny/expiry-0
leases on both clients, and writes a source/root-labelled completion
receipt. Each host's acknowledgement is explicit; an SSH error is never
reported as successful revocation. `fixture_closed` remains false: the
controller must still drain workers, unmount and verify owned processes.

Before any potentially successful grant, `lease-deadline.json` atomically
records its maximum expiry. If revocation fails, `safe_after` conservatively
uses the greater of that persisted bound and current time +90 seconds. This
preserves unknown outcomes across restart and clock rollback. A stopped
monitor cannot resume lease grants merely by restarting the script.

Validation: `python3 tests/test_soak_monitor_shutdown.py` **PASS 8 tests**
on macOS, including every unchanged guard boundary, inspection failure,
finite end, stop during first grant, both revocations, failed revocation,
persisted unknown-grant expiry across clock rollback, and a subprocess
integration test for duplicate locking + SIGTERM. Remote SSH is replaced
by an explicit test executable; these tests contact no EFS fixture.
`test_soak_snapshot_ring.py` and test-catalog checks also **PASS**.
No production monitor or fixture was changed. Controller integration and
the unresolved product fixes remain pending.


### Continuous pre-closure gate (not deployed)

On base `bee7f1730`, added `scripts/soak/closure_gate.py`. It validates the
continuous source/root, serializes invocations, latches monitor stop and
requests client drains. READY requires a matching completion receipt, finite
expiry bound reached, successful drain requests and acquisition of the
monitor lifetime lock. Receipt creation alone cannot prove monitor exit.
READY does not mean workers drained or fixture closed; normal unmount, owned
service termination, final collection and verified pruning remain controller
work. No actual fixture was launched or changed.

`python3 tests/test_soak_closure_gate.py`: **PASS 5 tests**, macOS, temporary
local files and mocked remote actions, no EFS binaries or payloads. Covers
expiry, repeated invocation, live monitor lock, drain failure, foreign/malformed
receipts and unsafe root rejection before remote action. Temporary files are
automatically removed. Live closure integration remains **NOTRUN**.


### Continuous owned shutdown controller (not deployed)

Base `4258e80b6`; `scripts/soak/close_continuous.py` adds resumable shutdown
after the admission gate. The manifest fixes the three hosts and exact service
names; remote operations verify the source/root and each loaded unit's efs
user/group, wrapper command and cgroup before acting. Workload terminal
receipts and process exits are separate requirements. Coverage must exit and
retain a DRAINED or HALTED receipt; HALTED outcomes are preserved.

Normal owner unmount precedes natural client exit; only then are owned nodes
stopped. Busy unmount, missing terminal receipt or failed remote inspection
preserves the fixture and records a non-closed state. Final checks require
inactive units and no owned mounts/processes on every host. Compact outcomes
and service exits are retained locally. No raw stores are deleted by this
controller; collection completeness and independently reverified pruning
remain pending, as do deployment and live controller qualification.

`python3 tests/test_soak_close_continuous.py`: **PASS 10 tests**, macOS,
temporary local manifests and injected remote backend. Tests cover ordering,
repeated closure, admission barrier, separate workload/coverage receipt and
exit checks, busy unmount, client exit, foreign units and final-host failure.
Remote command execution is additionally mocked to check user, command and
cgroup refusals plus normal owner unmount arguments. The remote program
compiles; real SSH/systemd/FUSE execution is
**NOTRUN**. No fixture or product process changed. Temporary test files are
automatically removed. No product failure is marked fixed by these tests.


### Final collection and guarded raw pruning (not deployed)

Base `40cfb13ab`; `fixture_archive.py` records exact binary SHA-256s matched
to the manifest, functional and coverage summaries with denominators, service
exits, last 64 selected error lines (600 characters each), store bytes and
data/OS free space. Oversized compact files/logs and foreign binaries fail
collection. Closed-host receipts are saved in the local shutdown record.

Explicit `python3 scripts/soak/close_continuous.py LOCAL_RUN --prune` requires
that matching all-host CLOSED record. Each remote host independently repeats
unit/process/mount closure verification, saves its final receipt before
deletion, and removes only `store`, `bin`, `build`, `tmp` and the registered
services' current/previous logs. Run identity, harness/reproduction scripts,
compact summaries and coverage rings remain. Top-level raw target symlinks
are refused. Interruption can resume from the preserved receipt; a final
closure check and absence check precede PRUNED. Host-by-host progress remains
visible on failure. Never use this command on original or validation runs.

`python3 tests/test_soak_fixture_archive.py`: **PASS 6 tests**, macOS temporary
fixtures with small synthetic binaries and payloads, automatically cleaned.
Covers bounded errors and retained denominators, live closure refusal, changed
binary/foreign receipt, partial deletion recovery, symlink/oversized-log
refusal and disk-full receipt-write failure before raw deletion.
`python3 tests/test_soak_close_continuous.py`: **PASS 12 tests**, now including
missing all-host closure and partial host pruning/retry. Remote calls remain
mocked; actual fixture pruning and live closure qualification are **NOTRUN**.
No product verdict changed and no continuous run was deployed.


### Admission deadline after blocking pressure work

A separate reproduced budget defect on base `eadbfe972`: the final capacity
wait checked its deadline before sleeping, then reserved capacity without
checking whether that sleep consumed the remaining budget. A successful
pressure flush had the same gap. The repair rechecks the inherited deadline
after both blocking operations, returning EAGAIN before taking new credits.
The 30-second write budget, memory/disk floors, sixteen drain rounds, eight
capacity waits and existing error propagation are unchanged. This is not a
fix claim for original initial-write assertions or the POSIX timeout gates.

Extended `tests/test_pressure_admission.py` compiles the production admission
function with deterministic clock/capacity/drain stubs. On unchanged
`eadbfe972` it **FAILS** the first new assertion: capacity appearing exactly
at expiry is accepted. With the repair it **PASSES** both sleep-at-expiry
and successful-drain-at-expiry refusals without leaked credits; a capacity
release before expiry still succeeds. Existing pressure/error tests pass.
To reproduce the negative control, extract
`git show eadbfe972:src/client/efs_fuse/write.c` to a temporary file and run
`PRESSURE_ADMISSION_SOURCE=TEMP_FILE python3 tests/test_pressure_admission.py`;
remove that temporary source afterward. Run the script without the override
for the repaired result. No payload, mount or EFS service is needed.

macOS: `python3 tests/test_pressure_admission.py`,
`python3 tests/test_write_budget.py`, and
`python3 tests/test_client_memory.py` **PASS**, including read-pressure/pin
ownership and failed PUT retention. The pressure regression also **PASS**
on Linux efs1. Full candidate compilation uses the existing owned
`/data1/efs/evidence/mac-repair-20261120/src` investigation tree with these
two changed files overlaid, labelled `eadbfe972-pressure-candidate`; it is
not a clean-source deployment receipt. No service was launched or replaced.
Exact committed-source build/deployment and live workload validation remain
required before claiming run qualification.


### Symlink error classification; publication failure remains open

On base `027446f687f689f568d55db965ae66c6a8daa80d`, symlink target-write,
empty-target truncate and final publication failures all returned EIO. This
masked known QUOTA/NOMEM/BUSY as storage I/O failure. These three paths now
use the existing shared EFS-to-errno mapping: ENOSPC, ENOMEM and EBUSY remain
distinct; NET and IO still return EIO. Error-stage diagnostics remain, and
failed calls still leave the output inode untouched. No retry, success or
cleanup is invented after an unknown outcome.

`python3 tests/test_create_credentials.py` with its expanded matrix **FAILS**
on unchanged `027446f68` at the BUSY target-write assertion and **PASSES**
with this repair. It compiles actual namespace functions with controlled
backend returns; all three stages exercise QUOTA, NOMEM, BUSY, NET and IO.
Existing creation credentials, mkdir and protected existing-file OPEN checks
remain. `test_create_admission_wait.py`, `test_attribute_authority_errno.py`
and `test_unlink_authority_errno.py` also **PASS** on macOS. Temporary compiled
fixtures auto-clean; no mount or service is involved.

This fixes error classification, not the cause of the four original symlink
failures. Source trace also shows the directory entry is created before
target write/publication, so failure can follow successful CREATE. Atomic
symlink publication and recovery need separate design and live fault
validation; blindly unlinking on error could erase an unknown successful
outcome or race another namespace mutation. That issue remains OPEN.

The preceding exact `027446f68` normal build completed on Linux efs1, all three
version strings matching, built 2026-11-20T18:24:36Z. SHA-256: efsd
`58021ec59790577ffb6cb9ef134757e46a417c6b28af9dc08ea1001d34caa9cc`,
efs-fuse `8cebe928a78127a5a0e22c93da8e00065ec1a5afc28085824b3014f3cff5416c`,
efs-mgmt `65040d7ed3d60b1f996b6462beffe6e7d49ba231ef8dffc80e4c84c79bb40a44`.
Method: `git archive 027446f68` into the existing owned investigation source
tree, `make -j2 all` with EFS_GIT_ID/EFS_GIT_DESCRIBE=027446f68 and the repair
branch label. This build predates the errno change and is not its binary
validation. Nothing has been deployed.


### Prepared symlink partial-create reproduction (live NOTRUN)

Base `809cac8dc`. Added a narrow `EFS_FAULTS`-only namespace hook: when name
is exactly `soak-symlink-fault`, consume the configured
`EFS_FAULT_SYMLINK_TARGET_FILE` marker after successful CREATE, then return
EBUSY before target storage. Normal builds compile the hook out. The new
`tests/faults/symlink-client` target replaces only the namespace object with
a fault-enabled object; it does not replace the normal `efs-fuse` binary.

Manual probe: build `make -j2 all tests/faults/symlink-client`, then run
`python3 scripts/soak/reproduce_symlink_failure.py` on a qualified Linux FUSE
fixture host as efs, with the owned fixture memory/runtime supervision in
place. Three private loopback members use TCP and 1 GiB quota each, two
mounts and one test symlink. Initial data/OS/memory floors are checked; this
script alone is not a continuous safety monitor or memory limiter. It must
not be used to bypass the fixed fixture guards.

The probe checks that the failed call returned EBUSY and consumed one marker,
then records whether a peer sees an empty symlink. Its expected diagnostic
verdict is `KNOWN_PARTIAL_CREATE_REPRODUCED`, explicitly not a fixed/PASS
product verdict. It removes only its private name, verifies a later ordinary
symlink, normally unmounts, waits for client exit, stops owned nodes and
prunes raw test stores after closure. Cleanup failure retains the fixture
path in the compact receipt; it never forces/lazily unmounts.

Existing `test_create_credentials.py` and test-catalog checks **PASS** on
macOS. The exact `809cac8dc` normal Linux build **PASS** before the probe
overlay. The isolated fault-client build also **PASS** on Linux, labelled
`809cac8dc-symlink-probe` (base plus this test-only overlay); live probe
execution is **NOTRUN**, pending guarded fixture launch. Source order
suggests partial namespace publication, but no live reproduction or original
soak attribution is claimed here. Atomic symlink publication remains OPEN.


### Guarded live attempt 08: partial symlink creation reproduced

**KNOWN FAILURE REPRODUCED: 1/1 injected post-CREATE refusal.** Exact source
`568f95efb451d96463404e3c739e1ece64dc9717`, normal daemons and isolated
namespace-fault client; all binary version strings match 568f95efb, built on
efs1 at 2026-11-20T18:35:20Z. The caller received EBUSY(16); an independent
client observed the directory entry as a symlink of size zero. Removing that
private name and performing a fresh ordinary create succeeded (1/1). The
original receipt calls that `ordinary_retry_verified`; it was explicitly
after deletion, not transparent retry/recovery. Future receipts use
`fresh_create_after_cleanup_verified` to make that distinction explicit.
No attribution to the four natural original-soak EIOs is established.

Environment: efs1/2/3, TCP, three 2 GiB-quota members, four mounts, no
background workload. Existing controller limits preserved: nodes 512 MiB,
clients/probe 250 MiB, service lifetime 780s, 90s safety leases, unchanged
Mac/guest disk/memory/store thresholds. The probe has a 120s bound and checks
its lease before mutations. Admission was granted before launching it. The
controller exited early only after receiving its compact result.

Method: build `make -j2 all tests/faults/symlink-client` from 568f95efb with
matching EFS_GIT_ID/EFS_GIT_DESCRIBE/branch metadata; stage normal efsd and
efs-mgmt plus the isolated fault client under the name efs-fuse. A fresh
LOCAL/build.json records full source, hashes and `probe: symlink-postcreate`.
Run `python3 scripts/soak/prepare_distributed_profile.py LOCAL IDENTITY BINROOT`,
then `python3 scripts/soak/distributed_profile.py LOCAL`. IDENTITY must be new
and start with mac-validation-. The explicit probe mode selects
`symlink_failure_on_mount.py` instead of the timing workload; ordinary
profiling behavior is unchanged. A current lease is required; missing hook
or unexpected result is PROBE_ERROR, never product success.

SHA-256: efsd `307e9cc11a951f99afdbe87e41fb75c60bffa19e34276dad6b040903af0ca53b`;
fault client `3e86d723e6e41d1f756816eec43ad61d62072e4735a88255ecd8e1ba84661c09`;
efs-mgmt `18df0649a9467b6ff5fccc498b35f9b1911120cbe2002fb83d77b7adc34071c7`.
Compact local evidence: `/Users/mike/Documents/Codex/efs-soak-validation-20261120-08/`
(build, prepared/run, final, profile-summary and closure JSON). Remote compact
receipts: `/data1/efs/evidence/mac-validation-20261120-08` on each host.
All nodes, four clients and probe exited 0; normal unmount, no owned processes
or mounts remained, raw stores/logs pruned. Copied binaries and the temporary
staging bin directory were separately removed after fresh closure checks;
PRUNED.txt records this. The shared investigation source build remains for
the open repair. No continuous campaign was started.

Harness regression `python3 tests/test_soak_symlink_probe.py`: **PASS 3 tests**
(expired lease, missing hook, known-failure classification/cleanup); test
catalog **PASS**. This finding requires an atomic publication/recovery design,
not merely errno changes or blind unlink on failure.


### Atomic symlink metadata foundation (staged, not production-wired)

Base `d73180d8c`; added an unused-by-production metadata API which puts
immutable symlink target bytes and inode target length into the existing
CREATE atomic batch, alongside dentry, allocation, parent/lane updates and
operation replay receipt. A FileID-keyed target uses new kind 58, key
`shard:2/kind:1/ino:8/generation:8`, value the 1–4095 non-NUL target bytes.
The new read helper validates inode type/length, FileID and target size,
fails closed on absent/corrupt target, and reports required buffer size.
Existing CREATE entry points pass no target and retain their behavior.

`make -j2 tests/test_meta_apply` followed by
`./tests/test_meta_apply test_atomic_symlink test_create_lookup_unlink test_create_negative_replay test_create_log_at_matches`
**PASS** on Linux efs1. The new test runs memory and synchronous-LSM backends,
injects whole-batch failure (asserting the target is in that same batch),
checks no visible name or success receipt after failure, closes/reopens LSM
after successful create, and checks target length/content, undersized read,
corruption refusal, successful replay without target mutation, stable EEXIST
replay after external unlink, and empty/NUL/oversized target rejection.
Temporary stores use test_tmpdir cleanup and were removed on successful exit.
Local syntax compilation also **PASS**. The Linux investigation tree is a
candidate overlay labelled `d73180d8c-symlink-storage`, not a deployment build.

**OPEN / NOT DEPLOYABLE:** production RPC and log framing, server proposal
validation, FUSE symlink/readlink integration, target reclamation, snapshot
validation and format gates, plus crash/replay/negative live controls remain.
The prior chunk-based symlink path is still active; no live defect is marked
fixed. Format changes will require a fresh matching cluster, with no migration
or mixed-version fallback. Preserve attempt 08 as the failure acceptance test.


### Atomic symlink target reclamation (staged)

Base `edf378f3e`; REAP_DONE now deletes the exact inode/generation target
in the same final batch as the reap marker. Live rows retain their target;
failed batches retain the target and marker for retry. This common completion
path covers namespace deletion and orphan reclamation without changing their
admission behavior. Zero-generation reap requests are rejected before mutation.

Linux investigation overlay `edf378f3e-target-reap`:
`./tests/test_meta_apply test_atomic_symlink test_create_lookup_unlink test_create_negative_replay test_create_log_at_matches`
and
`./tests/test_meta_apply test_gc_reap test_reap_bounded_exact_keys test_reap_cleanup_deferred test_reaped_sweep_no_gc test_orphan_unlink`
**PASS**. The atomic symlink test covers memory and synchronous LSM, live-row
preservation, failure retention, retry, durable deletion after reopen, and
idempotent completion. Successful test temporary stores were cleaned by the
test harness. No services or continuous workload were started.

Production symlink publication remains **OPEN**. Snapshot validation and reader
format gates, RPC/log/server/FUSE integration, and live crash/replay controls
remain required before deployment. This is lifecycle support for the staged
metadata API, not evidence that the live partial-creation defect is fixed.


### Snapshot target shape validation (staged)

Base `14694def7`; both snapshot import entry points now reject kind-58 keys
unless they have the exact 19-byte FileID layout, nonzero inode/generation,
and a shard matching the inode. Values must contain 1–4095 non-NUL bytes.
Validation scans the incoming image before mutation, including rows the
streaming diff would omit as unchanged.

Linux overlay `14694def7-snapshot`: `make -j2 tests/test_kv_snap_import`
and `./tests/test_kv_snap_import` **PASS**, including 27 target-shape cases:
one valid and eight malformed shapes through blob import and streaming import
with empty or identical local images. Rejection preserves existing sentinel
data and writes no target. Existing bounded-memory, interrupted import,
failed-batch retry, ordering and group-isolation tests also pass; the large
image test reports a 1,618,216-byte peak heap against its 2 MiB limit.
Successful fixtures were removed by test_tmpdir cleanup.

This validates individual records only. Cross-row inode/target consistency,
reader format gates and production RPC/log/FUSE wiring remain pending; no
continuous deployment or live defect closure is claimed.


### Atomic symlink minimum-reader requirement (staged)

Base `b6ec3f3b6`; added capability bit 4 for immutable symlink targets.
KVLSM2 accepts nonzero subsets of bits 2 (PACK_V2) and 4, refusing archived
bit 1 and unknown bits. Requirements accumulate durably and never decrease.
Atomic target CREATE takes the barrier before its final metadata batch;
both snapshot import paths accumulate incoming row requirements and persist
them before applying rows, including unchanged incoming target records.
The previous reader accepted only requirement 2, so the new 4/6 headers
are outside its accepted format. No downgrade, migration or mixed-version
fallback is provided; deployment still requires a fresh matching cluster.

Linux overlay `b6ec3f3b6-reader`: `test_kv_reader_gate`, full
`test_kv_snap_import`, and `test_meta_apply test_atomic_symlink` **PASS**.
Reader tests cover unsupported/archived/malformed headers, plain KVLSM1,
packing-only, symlink-only and combined durable requirements, reopen,
idempotence and preservation of existing data. CREATE and all three valid
snapshot cases assert the actual manifest requirement; import destinations
reopen successfully. The snapshot suite retains its 1,618,216-byte measured
heap peak. Test catalog also **PASS**. Successful temporary stores were
removed by the test harness; no fixture services or continuous run started.

Production RPC/log/server/FUSE integration and live crash/replay/negative
controls remain **OPEN**. Snapshot shape checks do not establish cross-row
inode/target consistency. These staged storage changes do not close the
observed partial-creation defect.


### Atomic symlink log apply framing (staged)

Base `66445e7e0`; CREATE log flag 0x10 carries a big-endian u32 target
length and target bytes after the child inode/layout and optional captured
parent generations, before the existing operation-id trailer. Apply requires
an explicit child inode, valid replay identity, symlink mode 0777, no open
lease, no pending/fence flag, exact bounded target length and non-NUL bytes.
Captured-parent and local paths dispatch to the atomic metadata API. No
production proposer emits this flag yet, so existing symlink behavior remains.

`python3 tests/test_pending_create_command.py` **PASS** on Mac and Linux.
The regression extracts the actual pack/apply functions, checks local and
captured target dispatch, every truncated length and nine malformed variants
per layout without metadata calls. Existing pending-create identity, captured
parent, lease and expiry-fence checks remain passing. The initial test caught
an incorrect layout bound excluding HASHED; the bound was corrected before
these passing runs. Metadata persistence is covered separately by the atomic
symlink memory/LSM tests; this decoder test uses a recording metadata stub.

Production proposal buffers, RPC framing, cross-group first-use transactions,
FUSE symlink/readlink integration and live fault/replay validation remain
**OPEN**. The 512-byte small-command stack buffer cannot hold maximum-length
targets; future proposal wiring must allocate a bounded larger command.
No live partial-creation fix or continuous deployment is claimed.


### Transaction-aware atomic target reads (staged)

Base `6510712a0`; added `efs_meta_apply_readlink_tx`, which uses the existing
coordinator-authorized inode and target reads. A committed but unresolved
CREATE can expose both images; authority failures remain errors. The plain
read helper delegates with no coordinator and retains its prior behavior.
No network/FUSE caller uses the new helper yet.

Linux overlay `6510712a0-readlink`: `make -j2 tests/test_meta_apply` and
`./tests/test_meta_apply test_atomic_symlink test_readlink_committed_unresolved`
**PASS**. The new regression uses the real in-memory transaction state
machine: undecided creation is absent, unreachable authority returns IO,
COMMIT exposes unresolved inode/target, target authority is still checked
when the inode has already materialized, short buffers return required size,
and resolved rows work through plain reads. Existing atomic CREATE/reap
memory and synchronous-LSM tests also pass. Test catalog **PASS**.

Cross-group investigation found `EFS_TXN_VALUE_MAX` is currently 784 bytes,
so the 4095-byte target limit is not yet representable by that transaction
path. Bounded intent capacity, durable reader gating before intent persistence,
proposal/RPC/FUSE integration and live acceptance remain **OPEN**. No service
or continuous workload was launched; no live defect closure is claimed.


### Durable target-intent preparation gate (staged)

Base `001695c3a`; transaction PREPARE now validates symlink FileID keys and
nonempty bounded non-NUL target values, then establishes the symlink reader
requirement before persisting an intent. The exact-value batch path repeats
the gate against the underlying KV before its final batch: its staging KV
wrapper is not an LSM and cannot persist the requirement itself.

Linux overlay `001695c3a-intent-gate`: `test_kv_reader_gate` and the full
`test_txn` suite **PASS**. New direct and staged-batch cases reject a NUL
target without an intent, assert the actual durable manifest requirement,
close/reopen with the unresolved intent, then COMMIT/RESOLVE and verify the
target. Existing transaction replay, conflict, atomic batch and bounded
encoding regressions pass. Successful test stores were cleaned.

The transaction value bound remains 784 bytes; full-length targets, incoming
snapshot intent validation/gating, production proposal/RPC/FUSE wiring and
live controls are still **OPEN**. No continuous run or service was started.


### Full-length transaction targets and snapshot intents (staged)

Base `d70709fbc`; the fixed transaction value limit is now 4095 bytes.
The previous 784-byte fence-history size remains a separate constant. Any
larger EXCL value requires the same new reader capability as symlink targets,
including the real-KV gate after staged preparation. Intent envelopes and
PREPARE buffers derive from the bounded value limit. The 48-item resolve
value array grows from 66,768 to 225,696 bytes; daemon worker stacks remain
1 MiB and service memory limits are unchanged. This is a bound calculation,
not a claim of measured whole-process memory acceptance.

Snapshot imports validate EXCL envelope framing, operation, participant
membership/uniqueness and value bounds. Embedded symlink FileIDs/targets are
validated, and symlink or large-value intents establish the reader requirement
before any imported row becomes visible. This covers unresolved intents as
well as materialized target rows.

Linux overlay `d70709fbc-large-target`: full `test_txn`, `test_kv_snap_import`
and `test_kv_reader_gate` **PASS**. Direct and staged preparation now exercise
4095-byte targets through durable reopen, COMMIT and RESOLVE. Both blob and
streaming snapshot transfer into fresh LSM stores preserve the reader gate,
reopen and resolve to the exact full-length target. Corrupted embedded NUL
is refused. Existing oversize PREPARE checks, full fence histories, replay,
atomic batches and import memory-bound tests remain passing.
`test_kv_lsm test_kv_group_snap test_full_snapshot test_snapshot_batch_cut`
also **PASS**. Catalog **PASS**.

Production proposal/RPC/FUSE and cross-group CREATE wiring, exact candidate
build and live crash/replay/negative controls remain **OPEN**. No continuous
run or fixture service was launched. All staged format revisions require fresh
matching builds; none is a migration or mixed-version protocol.


### Cross-group CREATE target participant (staged)

Base `6314a8cfe`; `host_hashed_create_txn` accepts an optional bounded target,
sets the child inode length, and prepares the target as an absent-value CAS
under the same transaction/participant set as the dentry, inode, allocator,
parent/lane updates and replay receipt. Invalid target/mode/lease/pending/
expiry combinations are refused before preparation. Target-prepare failure
uses the existing abort path; COMMIT follows all successful prepares.
Existing production callers pass no target pending RPC/proposal integration.

Linux overlay `6314a8cfe-cross-create`: `make -j2 tests/test_txn efsd` and
full `./tests/test_txn` **PASS**. New real-state-machine cases stage dentry,
inode length and a 4095-byte target with a two-shard participant set: all are
invisible while undecided, all follow COMMIT or ABORT before materialization,
and transaction-aware/plain readlink agree before/after resolution. These
exercise transaction semantics; the host orchestration change is compiled
but has not yet been exercised through a live cross-group RPC. Catalog **PASS**.

Proposal/RPC/FUSE wiring and live crash/replay/negative controls remain
**OPEN**. No fixture service or continuous workload was started.

The host exact-value preparation helper also needed its expiry-sized payload
buffer replaced by `9 + 2 * EFS_TXN_VALUE_MAX`. The extracted real encoder and
host helper now have a maximum-target and one-byte-oversize regression in
`test_pending_create_command.py`; the recording transport checks all bytes.
A Linux test-only indentation warning was corrected before final validation.


### Versioned target-bearing CREATE server path (staged)

Base `b03c4a399`; protocol version 6 extends CREATE with a bounded target
length/byte field and explicit symlink flag. The existing exact-version
connection declaration rejects older layouts; no mixed-version fallback is
provided. Server handling validates target/mode/identity/lease combinations,
forwards target bytes alongside the same op-id suffix, and inserts the target
before the log trailer after any captured-parent fields. The bounded command
buffer accommodates the maximum target. First-use cross-group lanes pass the
target to the transaction helper; regular/retained CREATE and MKDIR pass none.
Nineteen hand-built declaration/reply sites now name version 6.

Candidate `b03c4a399-target-rpc`: Linux daemon and FUSE client builds **PASS**.
Extracted production forwarding checks retain all 4095 target bytes and the
operation suffix and reject oversize before transport. Existing CREATE retry
identity/ACK and retained-authority tests **PASS** on Linux. Mac forwarding/
log/helper, retained request/authority, route coverage, client-memory/read-
pressure and protocol-version checks **PASS**; catalog **PASS**. The initial
Mac retry-identity invocation lacked libefs.a and was rerun successfully on
Linux; a fixed-size test capture buffer and an outdated wrapper-source
assertion were updated for the new request layout.

The server path has not yet been exercised through a live target-bearing RPC.
The client still sends ordinary CREATE for symlinks: target-aware client RPC,
readlink RPC/FUSE wiring and live fault/replay acceptance remain **OPEN**.
No original evidence was changed and no fixture/continuous run was launched.


## Atomic symlink client request and admission (2026-11-20)

Base `b99830bda`; candidate build `b99830bda-client-target`. The shared CREATE
RPC helper now accepts a bounded target. The symlink entry point validates
1–4095 non-NUL bytes before session or identity admission, sets no lease owner,
and packs the target once alongside the operation identity. The client operation
wrapper uses the inherited deadline (or one normal I/O deadline), stages the
committed inode cleanly, and requires no data REPORT reservation.

Linux `efs-fuse` build **PASS** in the existing efs1 investigation tree (no
mounted fixture or workload). Reproduce with `make -j2 efs-fuse`, then
`python3 tests/test_create_retry_identity.py`,
`python3 tests/test_create_retry_ack.py`, and
`python3 tests/test_opid_admission.py`. These bounded compiler fixtures mock
transport while extracting the production packing, retry and admission code;
temporary files are removed automatically. Maximum-length target and identity
remain identical across send/receive loss, BUSY and redirect; actual EEXIST and
retry exhaustion remain errors. Empty, missing, oversized and embedded-NUL
targets emit no RPC or operation identity. Admission checks **PASS** on Mac and
Linux, including clean staging despite unavailable REPORT credit and inherited
deadline restoration on failure. Existing retained CREATE and test catalog
checks **PASS** on Mac.

FUSE activation and metadata READLINK transport remain **OPEN**, as does live
atomic create/replay acceptance. No fixture or continuous run was launched;
this staged client path does not yet fix the active FUSE partial-create path.


## Metadata READLINK transport (2026-11-20)

Base `27c5daa44`; investigation build `27c5daa44-readlink-rpc`. New read-only
opcodes 179/180 use an inode request and separate bounded target reply with the
normal inode status/routing prefix. The server follows GETATTR's fresh inode/
lane authority path and uses the transaction-aware target reader. A missing
coordinator placement forwards to a host covering both groups; failed authority
never falls back to an unfenced target read. Client decoding checks nonempty,
non-NUL, maximum 4095-byte targets and reports required capacity on overflow.
No chunk read or mutation identity is involved. FUSE is not activated yet.

**PASS**: Linux daemon and FUSE builds in the existing efs1 investigation tree,
and `python3 tests/test_symlink_read_rpc.py` on Mac and Linux. This deterministic
compiler harness extracts production server forwarding/read and client decode
functions; network and proof dependencies are stubs. It checks early leader
redirect, unhosted inode forwarding, two-group forwarding, failed authority,
unhosted transaction coordinator, cleared bytes on read/forward failure,
maximum target delivery, malformed lengths/NUL, overflow without output writes,
transport errors and invalid inode refusal. Temporary fixtures self-delete.
Reproduce the build with `make -j2 efsd efs-fuse`; no running cluster is needed.
Initial test compilation exposed an incorrect callback signature in the test
stub; correcting it to the declared coordinator API made both compilers pass.
Retired opcode and protocol declaration checks and the test catalog **PASS**.

Live read authority/forwarding with target-bearing CREATE is **NOTRUN**.
These stubs do not prove distributed linearizability. FUSE activation, guarded
fault/replay acceptance and continuous lifecycle qualification remain **OPEN**;
no fixture or continuous run was launched and original evidence is unchanged.


## FUSE atomic symlinks and guarded acceptance probe (2026-11-20)

Base `c6eeff965`; candidate `c6eeff965-atomic-fuse`. FUSE now invokes the
single target-bearing metadata CREATE and reads targets through READLINK,
without a data write, truncate or REPORT. It rejects empty and oversized
targets before mutation; readlink copies at most buffer-size minus one and
terminates with NUL. Credentials retain parent-setgid group inheritance.
The fault-only hook is now `EFS_FAULT_SYMLINK_CREATE_FILE`, consumed before
mutation, returning EBUSY. The old post-CREATE hook is removed from this source;
original attempt 08 and its historical reproduction scripts remain evidence
of the old behavior, not acceptance tests for this candidate.

**PASS**: Linux `make -j2 efs-fuse`; on Mac and Linux,
`python3 tests/test_create_credentials.py` (normal and EFS_FAULTS builds) and
`python3 tests/test_create_admission_wait.py`. Extracted production FUSE code
checks credentials, quota/memory/BUSY/network/I/O error propagation, no inode
output on failure, maximum target, empty/oversize refusal, readlink truncation,
NUL termination, untouched output on read errors, and one-shot refusal before
the create stub is called. Test fixtures are automatically deleted.

`scripts/soak/symlink_atomic_on_mount.py` is a separate 120-second leased probe
selected by build manifest `probe: symlink-atomic`. The existing finite controller
retains all guards and service caps and supplies the new marker environment.
It verifies EBUSY with absence on both mounts, fresh creation without cleanup,
then four target lengths/encodings including 4095 bytes, peer lstat/readlink,
rename and delete. It retains counters and errno only, not payloads. Its
orchestration tests (`python3 tests/test_soak_symlink_probe.py`) **PASS 9/9 on
Linux**. Mac **8 PASS/1 SKIP**: initial execution showed APFS refuses the maximum
host-filesystem target; that test now explicitly requires Linux. This is a
host-filesystem test of the probe, not a mounted EFS result. Catalog **PASS**.

**NOTRUN**: live atomic FUSE acceptance and lost-successful-reply replay on a
fresh matching cluster. The repair remains open until those gates pass; this
commit launches no services and does not declare the original four natural
symlink EIOs reproduced or fixed. Continuous deployment remains pending.

## Guarded atomic symlink live acceptance — attempt 09 (2026-11-20)

**PASS within the scope below**, exact source
`d0cc2341254757e9b5cc8dadeb73d64cbdae8bcc`, build time
`2026-11-20T19:58:06Z` on efs1. `make -j2 all tests/faults/symlink-client`
with `EFS_GIT_ID=d0cc23412 EFS_GIT_DESCRIBE=d0cc23412
EFS_GIT_BRANCH=codex/mac-soak-repair-20261120` succeeded after exporting this
commit with `git archive`. Only the namespace object in the fault client has
EFS_FAULTS enabled. SHA256:

| Binary | SHA256 |
| --- | --- |
| efsd | `1f75e3ca4cac2583134a907eda31b4a1979a18b4fef46a0cba84b5b1562c0aa9` |
| fault efs-fuse | `02499f33a5fbe56ccb08cfd15add2d0e8e1b0b98a8719d67ef3a9330103d510e` |
| efs-mgmt | `35f4a60b76576422286d134d5a0a08ebdd8c557a8a6c538baa21efbd214cef11` |

Fresh identity `mac-validation-20261120-09` used efs1/2/3, TCP, two Raft groups
with voters 0x7, private 2GiB/member stores, buffered I/O and four FUSE mounts.
No background workload. The existing controller retained Mac free-space100GiB,
guest data5GiB/OS1GiB, available-memory200MiB, store6GiB guards and 90-second
leases; nodes512MiB/client and probe250MiB service caps and780-second lifetime.
The probe has a120-second alarm. Sampled guards remained admitted.

Results: **1/1 pre-create EBUSY refusal left no entry on either mount**.
Fresh creation then succeeded without cleanup. **4/4 targets passed** peer
lstat size and readlink, then rename/peer readlink/delete: one byte, relative
path, UTF-8 and4095 bytes. This replaces the old mandatory second target-write
step; attempt08's1/1 empty-visible-symlink failure remains preserved separately.
The current negative control is before mutation, so this comparison does not
prove that every ambiguous failed CREATE leaves no entry. No REPORT calls were
observed in the compact RPC totals for the probe.

Reproduce on a new identity only: stage normal efsd/efs-mgmt and the fault client
(as `efs-fuse`) in an owned build directory; write local `build.json` with source,
SHA256 hashes and `probe: symlink-atomic`; run
`python3 scripts/soak/prepare_distributed_profile.py LOCAL NEW_ID BUILD_DIR`,
then `python3 scripts/soak/distributed_profile.py LOCAL`. Inspect compact
`closure.json` and require PASS rather than inferring it from controller exit.
The controller revokes leases, stops only owned services, normally unmounts,
verifies process/mount absence, collects compact results and prunes stores/logs.

All three nodes, four clients and the probe exited0. Closure was independently
rechecked as root on all three VMs, then copied fixture/staging binaries were
removed. Final data free space was13.61/16.87/20.29GB. Compact receipts are in
`/Users/mike/Documents/Codex/efs-soak-validation-20261120-09`; remote receipt and
harness roots `/data1/efs/evidence/mac-validation-20261120-09` contain no stores,
logs or copied binaries. The common investigation build remains while repair
is open. No original evidence changed and no continuous run was launched.

Remaining **OPEN**: live lost-successful-reply replay, forced cross-group
orchestration and broader workload/continuous lifecycle qualification. The
four original natural symlink EIOs still have no exact causal reproduction.

## Atomic symlink committed-reply replay probe (2026-11-20)

Base `6d929626e`, build candidate `6d929626e-replay-probe`. The separate
`tests/faults/symlink-replay-client` enables faults only in inode_rpc.c. It
uses the existing `EFS_FAULT_CREATE_RETRY_FILE` hook on `w58-live-retry`: drop
a received successful CREATE reply, replace the next successful replay with
BUSY, then accept the third. The hook asserts the whole CREATE request,
operation identity and returned inode remain identical; no production mutation
code changed. The normal and namespace-only fault clients remain separate.

New leased `scripts/soak/symlink_replay_on_mount.py`, selected by
`probe: symlink-replay`, requires all three distinct hook stages with one
sequence/inode, peer target visibility, EEXIST on a fresh create, and target
survival through hardlink/unlink. It reads only the final64KiB of the bounded
client log, allows2seconds for log delivery, keeps compact stage proofs, and
uses the existing120-second alarm and private-name cleanup. Controller guards,
service caps and normal closure remain unchanged; compact collection now
includes the hook's stage lines. Missing/duplicate stages or mismatched
identities are failures, not a successful replay claim.

**PASS**: Linux `make -j2 tests/faults/symlink-replay-client`;
`python3 tests/test_soak_symlink_probe.py`13/13 on Linux,12PASS/1APFS-limit
SKIP on Mac (the existing maximum-target filesystem case). Tests cover proof
rejection, missing-hook cleanup, denied lease, peer target and hardlink checks;
synthetic stage lines in these tests are orchestration evidence only. Catalog
PASS. Temporary filesystem fixtures are deleted automatically. Live replay
acceptance remains NOTRUN at this implementation checkpoint.

## Guarded atomic symlink committed-reply replay — attempt 10 (2026-11-20)

**PASS**, exact source `b30de972ec409ab35bb7403673654af8a011d3a9`, built on efs1
at `2026-11-20T20:07:16Z`. Exact archive build command:
`make -j2 efsd efs-mgmt tests/faults/symlink-replay-client
EFS_GIT_ID=b30de972e EFS_GIT_DESCRIBE=b30de972e
EFS_GIT_BRANCH=codex/mac-soak-repair-20261120`. Only inode_rpc.c in the fault
client enables EFS_FAULTS. Hashes:

| Binary | SHA256 |
| --- | --- |
| efsd | `5298d45b0d32eae646e0c7620f0b7c07f1ac5e38c17d46e4b58475443dfda6f8` |
| replay fault efs-fuse | `d82ae200cd004cb53976f19df7e0bc02e96ae1bd25126e4aadc6ba4ccc629dcf` |
| efs-mgmt | `6b9024d9dee215b25b2f9427290a04d3a5be181c8dd4b2023edf215ec7ecf45b` |

Fresh `mac-validation-20261120-10`: same three VMs, TCP, two Raft groups with
voters0x7, private2GiB/member stores, buffered I/O, four mounts, no background
workload. All fixed guards, leases, memory caps and finite lifetimes from
attempt09 remained unchanged. Reproduce using its preparation/controller
commands with a new identity, `probe: symlink-replay`, and the replay fault
binary staged as efs-fuse. Require the probe verdict and hook stages, not just
controller exit0.

**1/1 committed symlink recovered** from a lost successful reply followed by
an injected BUSY replay response. Hook stages0/1/2 all asserted the same full
CREATE body (including target), operation sequence1 and inode4097. Peer
readlink returned the complete target. **1/1 fresh-identity create returned
EEXIST17**, retaining the same inode and target. **1/1 hardlink remained readable
after unlinking the original name**. The probe then deleted its private alias.
These are exact injected fault controls, not reproduction of the original
four natural EIO events. No forced cross-group placement was recorded.

All3nodes,4clients and probe exited0. Normal unmount and root-level process/
mount absence were verified on all VMs. Stores/logs, copied fixture binaries
and staging binary copies were pruned. Final data free space13.60/16.87/20.29GB.
Compact receipts and the three bounded hook lines are preserved at
`/Users/mike/Documents/Codex/efs-soak-validation-20261120-10`; remote receipt/
harness roots `/data1/efs/evidence/mac-validation-20261120-10` contain no stores,
logs or copied binaries. Common investigation builds remain only while repair
is open. No original results were changed; no continuous run was launched.

Remaining gates: forced cross-group orchestration, broader functional/workload
coverage and live continuous lifecycle qualification. Original unreproduced
failures and timeout causes remain OPEN; this scoped pass does not label them
fixed.

## Forced cross-group symlink probe (2026-11-20)

Base `78562e91f`. New `scripts/soak/symlink_crossgroup_on_mount.py` uses a
private empty directory, successful `raft-dir begin/finish`, and two names on
the same odd lane. Because the lane stride is odd, that lane maps to the group
opposite the parent's inode shard. It requires opposite child-inode parity,
peer readlink and exact size for a4095-byte first target and a second relative
target while the first remains present. This exercises first-use transaction
creation then established remote-lane creation. It uses normal binaries,
no fault environment, the existing120-second alarm/lease and fixed controller
guards. Ambiguous administrative replies stop without retry; only explicit
NOT_PRIMARY permits trying another member. Cleanup deletes only the private
children/directory. `probe: symlink-crossgroup` selects this bounded mode.

Tests compare Python witness selection with compiled production
`efs_kv_dir_lane`, refuse expired leases and ambiguous administrative replies,
and check both expected path outcomes and cleanup with mocked placement.
`python3 tests/test_soak_symlink_probe.py`: Mac16PASS/1existingAPFS-limitSKIP;
Linux17/17PASS. Catalog PASS. These unit tests are not live transaction proof;
live validation is NOTRUN at this implementation checkpoint. No product
mutation code or existing run result changed.

## Forced cross-group live validation — attempt 11 (2026-11-20)

**PASS2/2**, normal binaries from exact
`c3d77880a9e4bdcdde2d67f3b7d3d0f3bda4be9f`, built on efs1 at
`2026-11-20T20:19:37Z` with `make -j2 efsd efs-mgmt efs-fuse
EFS_GIT_ID=c3d77880a EFS_GIT_DESCRIBE=c3d77880a
EFS_GIT_BRANCH=codex/mac-soak-repair-20261120`. No fault objects or environment.
SHA256 efsd/server `04dbf1b47f497d6605ba734fc3865de9cc737efbc856c1f1adf3411c99d7481c`,
client `14d4c19a1a500af7b9e0662f04437ad8f38a90bf2001a196edd09a1a0993fc91`,
management `42434dceca77cd0cda328aa061c5530c6af101f79cf0dd765b9cef9e1f8cfc09`.

Fresh `mac-validation-20261120-11`, same three VMs/TCP/two groups0x7,
2GiB/member stores, buffered I/O, four mounts, fixed guards/caps/leases and
120-second probe deadline. No background workload. `probe: symlink-crossgroup`
uses the existing prepare/controller commands. Successful begin/finish switched
the private empty directory to HASHED; its parent group was0, chosen lane31.
Both created child inodes landed in opposite group2. The first4095-byte target
exercised first-use transaction creation; the relative second target on the
same lane exercised established remote-lane creation. Peer size and readlink
passed for both. Private children and directory were deleted.

All3nodes,4clients and probe exited0, normal unmount completed, and independent
root process/mount absence checks passed. Stores/logs and copied binaries were
pruned; compact receipts reside at
`/Users/mike/Documents/Codex/efs-soak-validation-20261120-11` and remote harness/
receipt roots `/data1/efs/evidence/mac-validation-20261120-11`. No raw payloads
remain. Together with attempts09/10, this validates the scoped partial-symlink
repair for bounded targets, negative refusal, committed replay, hardlinks and
both remote creation paths. Original natural EIO causality remains unproven.


## Mixed validation — attempt 12 (2026-11-20)

**Functional PASS183/183; original latency gate remains FAIL.** Exact source,
normal binary hashes and build identity are identical to attempt11 above.
Fresh identity `mac-validation-20261120-12` used three VMs, TCP, two Raft groups
with voters0x7, 2GiB/member quota, four buffered FUSE mounts, eight workload
workers across two hosts for120seconds, and unchanged resource guards/90s leases.
Reproduce with `prepare_distributed_profile.py LOCAL mac-validation-20261120-12
/data1/efs/evidence/mac-repair-20261120/src` then `distributed_profile.py LOCAL`,
using a fresh unused identity and `build.json` with the source/hashes above and
`probe:null`. Never rerun an existing identity.

Host1 completed92/92 and host2 completed91/91 transactions; all183 were cleaned,
with zero recorded failures or retries. The separate80-append/close/stat diagnostic
completed in28.8783896seconds, monotonic mtime and cleanup successful. This exceeds
the original15-second acceptance gate; the diagnostic60-second deadline does not
replace that gate. Close consumed19.743246seconds total (median189.25ms), open
5.719896seconds and stat2.608434seconds. No full POSIX suite or sustained stability
claim follows from this bounded run; original unreproduced issues remain OPEN.

All3nodes,4clients,2workloads and coverage exited0. Normal unmount and independent
root process/mount absence checks passed. Stores/logs/copied binaries pruned;
compact local receipts at `/Users/mike/Documents/Codex/efs-soak-validation-20261120-12`
and remote harness/receipts at `/data1/efs/evidence/mac-validation-20261120-12`.
Post-prune free bytes: efs1=13601300480, efs2=16872050688, efs3=20294647808.

## Continuous preparation guard (2026-11-20)

**Unit PASS5/5; live staging/startup NOTRUN.** `scripts/soak/prepare_continuous.py`
adds staging only, on parent source c3d77880a plus this commit. It reads committed
harness/suite files from the exact binary source revision, verifies all binary
hashes before remote mutation, exclusively claims a fresh identity, verifies
staged hashes, installs denied leases and records partial attempts without
restarting or deleting them. It preserves the existing fixed guards, memory caps
and 2GiB/member quota; it starts no service. Normal-build metadata is required.
Run `python3 tests/test_soak_prepare_continuous.py` on Mac/Linux; injected hash,
foreign-root and transport refusals verify no launch/grant/retry through partial
staging. `python3 tests/test_make_test_recipe.py` PASS. These mocked tests do not
prove host deployment. Startup orchestration and live continuous lifecycle
qualification remain pending; no continuous run has been started.


## Continuous startup controller (2026-11-20)

**Unit PASS7/7; live startup NOTRUN.** Parent source68d89b30b plus this commit
adds `scripts/soak/start_continuous.py LOCAL`. It consumes the prepared identity,
verifies local/remote harness and binary hashes, empty stores, denied leases,
unused units/port and fixed free-space/memory guards, then exclusively records
local/remote run manifests. Three nodes must form two groups with voters0x7
before four FUSE clients start; mount readiness precedes monitor creation;
fresh successful guard leases precede workload/coverage launch. Every service
attempt is recorded before SSH, and all owned units plus monitor must be live
before RUNNING is recorded. The default start epoch is120seconds after preflight;
workload and coverage honor that epoch. Node512MiB and other250MiB caps, 2GiB
quotas, TCP, 90s leases, no automatic restarts, bounded logs and delete/reuse
behavior remain unchanged. No fault environment or finite runtime is added.

`python3 tests/test_soak_start_continuous.py` PASS7/7 on Mac with mocked transport:
readiness/admission order, duplicate launch refusal, preflight failure, ambiguous
client launch recording/revocation, denied guards, readiness timeout, dead-service
failure and command bounds. Existing preparation5/5 and monitor shutdown8/8 PASS;
catalog PASS. A startup failure sets FAILED_DRAIN_REQUIRED, stops future monitor
grants, revokes leases and requests worker drain. It never labels this closure,
restarts an identity or deletes evidence. Partial manifest publication or a
failure before worker startup needs explicit ownership inspection before cleanup;
the existing normal shutdown controller requires terminal worker/coverage receipts.
Live qualification, including failed-start cleanup, remains a deployment gate.
No permanent continuous run is active, and original product failures remain OPEN.


## Failed-start closure boundary (2026-11-20)

**Unit PASS17/17; live qualification NOTRUN.** Parent948b03c8c plus this commit
extends close_continuous.py for a matching FAILED_DRAIN_REQUIRED receipt. Only
workers/coverage absent from the attempted-service inventory, remotely absent,
and without result receipts may be classified not_started. Their missing outcomes
remain NOTRUN, never PASS. An attempted worker with an ambiguous launch and no
terminal receipt still blocks cleanup. Foreign or malformed startup inventories
are rejected before remote actions. Existing drain/exit/unmount checks remain.

When no service command was attempted, incomplete remote manifest publication can
be repaired solely for shutdown: matching prepared identity/source/hashes/units,
no owned process/mount and all units not-found are required. Missing run.json is
created exclusively; an existing conflicting manifest is never overwritten.
Normal final collection, binary verification and fresh closure checks still gate
allowlisted pruning. `python3 tests/test_soak_close_continuous.py` PASS17/17,
including execution of the actual remote recovery code against mocked host state;
`test_soak_fixture_archive.py` PASS6/6 and `test_soak_start_continuous.py` PASS7/7.
No fixture launched by these tests; exact-build live failed-start qualification
is the next gate. Original findings and continuous deployment verdict unchanged.


## Live failed-start qualification (2026-11-20)

**PASS1/1 closure qualification; workload/coverage NOTRUN.** Exact source
4b80e36f27d5a70526f3bc24592e07cd9cf8ef30, normal binaries built efs1 at
2026-11-20T20:41:17Z using the recorded make command with EFS_GIT_ID and
EFS_GIT_DESCRIBE=4b80e36f2. SHA256: efsd
9103dcf43b51d0a5eecd06d6ff1e11ae236256675fb627e28f7083cbdfa00967;
efs-mgmt 858f2c458c0042168e982778c95fb2d440f93aca23b2bb16dcb4c9624ef3e988;
efs-fuse d671d7bd62dc3d2f3c2aca7f201c87eca5d5a5774a2e18b929e1abc655e04a89.
Fresh mac-continuous-qual-failed-20261120-01, three VMs/TCP/two groups voters0x7,
2GiB/member quotas, four buffered mounts; unchanged memory/disk guards. No faults
in product binaries. prepare_continuous verified staging and denied leases.

Reproduction: prepare a new unused identity with prepare_continuous.py and the
normal build receipt; subclass start_continuous.Backend.ready, call super.ready,
and raise a dedicated ExpectedStop only when phase=='mounts' and ready is true.
Call start_continuous.start(LOCAL, subclass), catch only ExpectedStop, then call
close_continuous.step(LOCAL) until CLOSED and prune_closed(LOCAL). Never bypass
or fabricate readiness, manifests or terminal receipts. This interrupted startup
after actual cluster/mount readiness and before monitor or workload admission.

Startup recorded FAILED_DRAIN_REQUIRED and denied leases/drain requests. Shutdown
first returned WAIT_CLIENT_EXIT after normal unmount, then CLOSED. All3nodes and
4clients exited0. All owned units were absent; root-level process and mount
inventories empty on all hosts. Both workload services and coverage recorded
not_started, without fabricated PASS results. Archive binary hashes matched;
pruning returned PRUNED on all hosts. Data free bytes afterward:
13616898048 /16888008704 /20310614016. Compact receipts/harness remain under
/Users/mike/Documents/Codex/efs-soak-continuous-qual-failed-20261120-01 and
/data1/efs/evidence/mac-continuous-qual-failed-20261120-01; owned stores/binaries
and bounded raw logs removed. Normal continuous workload/coverage drain and
monitor lifecycle still need live qualification. No permanent run deployed.


## Continuous qualification started; coverage visibility (2026-11-20)

Fresh identity mac-continuous-qual-live-20261120-01 is running exact4b80e36f2
normal binaries (same hashes/build as failed-start qualification). Stage hashes,
fixed guards, two-group0x7 readiness, four mounts, live owned monitor and successful
leases were verified before startup returned RUNNING. The full POSIX suite and
eight delete/reuse workers retain their original deadlines and resource caps.
This is lifecycle qualification, not a permanent deployment or a passing functional
gate. Completion, coverage and normal drain results remain PENDING; compact live
receipts reside in /Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-01.

Source inspection found monitor snapshots omitted coverage-state.json. This commit
adds that compact state (cumulative denominators, grouped failures and last-round
receipt) to future monitor snapshots. `python3 tests/test_soak_monitor_shutdown.py`
PASS9/9, including actual remote inspection code preserving failure counts and
round denominators. Admission and fixed guards are unchanged. The active4b80e36f2
qualification remains frozen; its coverage state is inspected directly. The change
is not deployed in place and is not a product failure fix.


## Deep-directory reproduction in continuous qualification (2026-11-20)

**FAIL reproducible under current distributed load; root cause OPEN.** Frozen
4b80e36f27d5a70526f3bc24592e07cd9cf8ef30, normal binary hashes/environment as above.
Qualification coverage round0 reported dir_deep_nesting timeout15s and
 dir_many_files timeout75s among64 completed case rows; the full denominator was
not yet complete. Main eight-worker workload continued with zero failures at that
observation. These are new-run findings kept separate from original outcomes.

A bounded rerun on efs1 mount-b at2026-11-20T20:52:17Z used the same committed
posix/posix_suite.py with `--filter dir_deep_nesting --jobs 1 --results
ROOT/repro-deep.tsv`. This substring selects two deterministic cases:
dir_deep_nesting and dir_deep_nesting_beyond_64. Both timed out at their unchanged
15-second budgets: PASS0/FAIL2/SKIP0/NOTRUN0 of2, complete receipt. The owned
repro-deep service used250MiB MemoryMax and90s RuntimeMaxSec; total service
runtime42.035s, peak50.8MiB, exit1. Admission lease checked before start; no other
services stopped or changed. This confirms repeatability in this loaded topology,
not an exact recreation of original scheduling or a proven common root cause.

The reproduction unit and processes were verified absent. Its bounded logs were
removed; compact reproduction receipt is LOCAL/repro-deep.json and remote compact
TSV/attempt/exit receipts remain under the qualification root. No payload retained.
The explicitly authorized separate fix chat01a1fabc-1a72-7fe3-a905-e5852207bcea is
investigating in isolation, tracked under deep-directory-timeout-4b80e36f2 in the
local repair ledger to avoid duplicates. No fix, merge or redeployment claimed.
The original frozen qualification continues unaffected while the full coverage
round completes. dir_many_files has not yet had this separate rerun.


## Bounded phase diagnostic preparation (2026-11-20)

**Diagnostic tests PASS; product cause/fix OPEN.** Reviewed fix-chat commit
525bfe96ba6d2a40ebe9a22124a13321127fdd27 and integrated as8a6fe5b38: transparent
observer recognizes both exact deep-directory case names and preserves native
arguments, exceptions, iterator/capability semantics and nonblocking emission.
`test_deepsteps_transparent.py` independently PASS in the repair checkout.
This corrects diagnostic coverage, not filesystem performance.

Added scripts/soak/deep_phase_probe.py for a future coordinated diagnostic. It
requires a current write lease and fresh diagnostic identity, hashes the separately
staged observer, runs the unchanged case filter/jobs/deadlines, enforces75s outer
safety termination, and aggregates nonblocking datagrams into at most64 operation/
depth buckets and32 phase markers. No paths or per-operation dumps are retained.
Datagram loss is explicitly reported as a limitation; mismatched enter/completion
counts are not proof of stuck syscalls. Compact verdicts retain complete-case
validation; interrupted/malformed output is recorded incomplete. Tests4/4 PASS
for aggregation, bounds, malformed input and denied admission; catalog PASS.
Live diagnostic NOTRUN at this checkpoint; qualification remains frozen4b80e36f2.


## Normal lifecycle qualification closed (2026-11-20)

**Lifecycle PASS; functional/coverage FAIL.** Frozen4b80e36f27d5a70526f3bc24592e07cd9cf8ef30,
normal hashes/build/topology/guards recorded above. Final workload:1409PASS2FAIL
of1411 transactions, all1409 successful transactions cleaned. Efs1:702PASS2FAIL/704;
efs2:707PASS/707. Two initial262144-byte writes returned None (unlink_open seed404
slot1, attributes seed421 slot30). Both immediate exact-seed retries passed;
no repeated same-slot failure. These are intermittent failures, not established
isolated reproductions. Complete coverage:216PASS5FAIL2SKIP/223, one round. Failures:
dir_deep_nesting15s, dir_many_files75s, concurrent_creates_same_dir15s,
mtime_monotonic_many_writes15s, names_crazy_dirs15s. Original budgets unchanged.

After coverage completed, the phase diagnostic used observer8a6fe5b38 and
collectorf105de549, leaving production4b80e36f2 binaries and suite unchanged.
Both selected cases again failed15s (0/2PASS), no outer timeout, zero invalid
datagrams. Service runtime38.047s, peak61.3MiB, diagnostic wrapper exit0 (not a
case PASS). Base-case completed mkdir durations totaled14.467033349s over58
observed completions, max0.730643097s; it emitted create but no leaf-write phase.
Beyond64 completed mkdir durations totaled13.956547648s over50 observations,
max1.175936402s. This localizes observed time to creation but does not prove
server/client cause; dropped nonblocking datagrams and observer overhead remain
limitations. The second case's descriptor-relative setup prevents attributing
both failures solely to repeated ancestor walks. Compact diag-deep.json preserves
all bounded aggregates; no per-operation dump retained. Observer temporary files
and diagnostic logs removed after service/process absence.

Planned normal shutdown revoked leases and waited for monitor exit, workload
drain, coverage exit, normal unmount and client exit before stopping only owned
nodes. All3nodes,4clients,2workloads and coverage exited0. All owned units absent,
root process/mount inventories empty on3hosts. Final binary/manifest checks passed;
allowlisted stores/binaries/logs pruned. Post-prune free bytes:
13616381952 /16887730176 /20310355968. Compact shutdown/prune/coverage/reproduction/
phase receipts remain at the qualification local/remote roots. No permanent run is
active. Scoped diagnostics were sent to the tracked fix chat; product cause/fix
remains OPEN. Next attribution requires a fresh identity and bounded namespace/
client timing, never restarting or reusing this closed fixture.


## Loaded namespace/callback diagnostic harness (2026-11-20)

**Unit PASS8/8; live run NOTRUN.** Parent0be0d04da plus this commit extends the
existing finite prepare/controller with `probe:deep-phase`, optional checked
port19434, and separately recorded harness source. Production source/binary hashes
remain those in build.json; the POSIX suite is read from that exact git revision.
This mode retains eight workers for the complete120-second window, three nodes,
four mounts, 2GiB quotas and existing guards/memory limits. The original deep-case
filter starts20seconds into load, still with15s case deadlines and75s outer
observer protection. No optional second rerun is implemented. Existing symlink
probe behavior and default19433 are retained.

Nodes enable EFS_READ_PROF; clients enable EFS_RPC_PROF/EFS_DEEP_PATH_PROF.
The collector aggregates sampled namespace total/session/prep/wait/commit by
explicit shard tuple, and callback elapsed/reply by operation only for phase
worker-entry PIDs. It does not infer group placement, assign all namespace samples
to the test, or identify allocator latency from residual time. At most64 groups
are retained with overflow counts; no individual callback/namespace lines copied.
The existing bounded raw logs are removed on verified closure. Private observer
copies and staged binaries must also be removed after independent closure checks.

`python3 tests/test_soak_deep_phase.py` PASS8/8 covers actual collector execution,
selected-caller filtering, cardinality, malformed events, denied leases, diagnostic
flags/memory limit and invalid port refusal. Existing symlink probe tests:
Mac16PASS/1APFS-limitSKIP. Catalog PASS. Reproduce using a fresh unused validation
identity and exact normal build receipt with probe deep-phase/port19434, then
prepare_distributed_profile.py and distributed_profile.py as recorded above.
No live fixture or product change is included in this harness checkpoint.

### Loaded deep-directory attribution — closed diagnostic 01

Functional gate FAIL: both `dir_deep_nesting` and `dir_deep_nesting_beyond_64` timed out at their original 15-second budgets; background transactions PASS 198/198, all cleaned. This is attribution, not a product fix. Product source `4b80e36f27d5a70526f3bc24592e07cd9cf8ef30`, normal binaries verified against the prior normal qualification build receipt; harness `eb1ae7932023ed179beffab18c9992ac986d3322`. Identity `mac-validation-deep-profile-20261120-01`: three Linux VMs, two replicated groups, four FUSE mounts, TCP, 2GiB quota/member, eight workers for120s, unchanged disk/memory/lease guards. Nodes enabled EFS_READ_PROF and clients EFS_DEEP_PATH_PROF alongside existing RPC/write profiling.

Reproduce using committed `prepare_distributed_profile.py LOCAL ID BUILD` then `distributed_profile.py LOCAL`, with a fresh `mac-validation-*` identity and exact normal binary receipt specifying `probe=deep-phase, port=19434`. The collector starts unchanged deep cases at load second20, retains15s per-case budgets and75s outer protection. Selected base-worker callback totals:60 mkdir7.703153253s,2390 lookup6.169745762s,184 getattr0.096616648s. Base reached leaf-read and recursive-cleanup this time, unlike the preceding create-phase timeout. Observed completed mkdir syscall totals were13.335087577s/60 base and14.299602635s/88 beyond64. Namespace samples span the workload and are not correlated one-to-one with these callbacks; no allocator or product-cause claim follows. Nonblocking observer loss and profiling overhead remain limitations.

All three nodes, four clients, two workloads and collector exited0; collector0 means diagnostic completion, not case success. Normal unmount and root process/mount absence verified, then owned stores/logs/copied binaries/private observer pruned. Compact receipts: `/Users/mike/Documents/Codex/efs-soak-validation-deep-profile-20261120-01/{build,prepared,run,closure,profile-summary,diag-deep,pruned}.json`. No payload retention. Existing dedicated deep-directory fix chat received final attribution; causal regression/fix and diagnostic-OFF acceptance remain open. Permanent continuous deployment remains pending.

### Initial-write refusal attribution — not yet deployed

The normal qualification's two `None` first-write returns remain OPEN: both immediate exact-seed retries passed. Added failure-only `write-admission-fail` records for entry-deadline, report admission and buffer admission in both production write entry points. Records contain inode, byte count, offset, flags, returned errno and deadline timestamps; no paths or payload. Return values, resource release, deadline and admission rules remain unchanged. Bounded finite/continuous closure collectors retain these records before pruning logs. This is diagnostic readiness, not reproduction or a product fix. Local extracted production budget and pressure-admission regressions pass; exact Linux build/live recurrence validation pending.

Admission diagnostic validation also executes both actual production admission wrappers with controlled report/buffer refusals: unchanged errno, zero accepted stores on refusal, report-credit release after buffer refusal, and both credits released after success. Four failure records and no success records are asserted. This validates diagnostic behavior, not the natural-soak failure cause.

### Integrated mkdir candidate and diagnostic-OFF acceptance preparation

Reviewed child81de8b68d integrated as fdafd8248; exact normal Linux build02 PASS (42.491s,332.7MiB peak,no swap,512MiB/600s bound). Earlier build01 lacked compiled metadata, was never deployed and its outputs were cleaned. Build02 identifies fdafd8248/repair branch, built2026-11-20T21:40:19Z. Binary SHA256: efsd43c82f4876667fb8be7b4279218739543041f6854bad824dce15961b54b2cb3e; mgmtd275e9e6864bc98baf90d3b862e026782c38b2891c9cac1e18be37b23bc888a6; fuse06551cc18471aaa12eb301cbdaf1ef15d774d939f73a821cb85d47ca5d21cb15. Integrated real-KV/LSM submission, fencing, replay and infrastructure-failure rollback regression PASS on efs1 (512MiB/120s bound,37.2MiB peak); no daemon/mount started.

Deep acceptance harness now accepts explicit diagnostic=false in the build receipt: all service profiling/observation flags omitted, no sitecustomize observer or phase socket, original suite filter/jobs1/15s case budgets preserved,75s outer safety limit. Cases and their failure verdicts retained; wrong or incomplete denominator remains incomplete. Nine harness tests PASS, including execution of the plain branch, no-observer requirement, profiling-OFF unit command generation, and unchanged failure verdict. Live acceptance NOTRUN; no timeout fix claimed.

### Deep acceptance01 — scoped loaded PASS

Exact product fdafd82489ba8192cc1984ac4341fbbfc3cfe2ef, normal build02 hashes above; harness781c92de4. Fresh `mac-validation-deep-acceptance-20261120-01` used diagnostic=false, port19434, three VMs/two replicated groups/four mounts, eight workload workers120s, unchanged2GiB quotas and all fixed guards. Both original deep cases PASS2/2 within original15s budgets; outer timeout false, suite exit0. Background191/191PASS and cleaned (99+92). This is one scoped loaded pass, not full-soak acceptance or proof every original timeout is fixed. Prior4b failure evidence remains separate.

All3nodes4clients2workloadscollector exit0; normal unmount/root process+mount absence verified. Stores/logs/bin/observer pruned. Compact build/prepared/run/closure/diag-deep/pruned receipts retained under `/Users/mike/Documents/Codex/efs-soak-validation-deep-acceptance-20261120-01`. Reproduce via committed prepare_distributed_profile.py/distributed_profile.py using fresh identity and diagnostic=false receipt; no per-case budget changes. Dedicated fix chat received verdict. Broader continuous qualification remains necessary for other failures.

### Continuous qualification02 — first completed coverage round

Active distinct identity `mac-continuous-qual-live-20261120-02` runs exact normal source fdafd82489ba8192cc1984ac4341fbbfc3cfe2ef and the same committed harness, original guards/quotas,3VM2groups4FUSEmounts/TCP/eight deleting-reusing workers. Startup validated all owned units, readiness, and monitor leases; monitor PID22994 is recorded locally. Reproduce with prepare_continuous.py/start_continuous.py using a fresh identity and recorded normal build hashes. Continuous source never changes in place; closure uses closure_gate.py/close_continuous.py before prune. This run is still ACTIVE, not closed or fully accepted.

At the10-minute checkpoint:956PASS5FAIL/961 transactions, efs1 432PASS5FAIL/437 and efs2 524/524PASS; all successful transactions cleaned. Failure groups: attributes firstwriteNone262144 count3, including one failed immediate exact-seed retry; unlink_open initialNone262144 count1 and laterNone4 count1. Four exact retries were attempted. This is a workload-context retry reproduction, not an isolated no-load seed replay. All five failures occurred on efs1 during the coverage/extra-probe interval. Failure-only logs identify write_buf buffer admission rc=-11 at/after inherited deadline (262144-byte initial writes,4-byte followup and~1MiB writes around242–246MiB offsets). No data-loss or causal root-fix claim follows.

Full coverage round0:214PASS6FAIL3SKIP/223. Failures:dir_many_files75s,names_crazy_dirs15s,concurrent_creates_same_dir15s,mtime_monotonic_many_writes15s,truncate_big_ftruncate_honest andtruncate_big_o_trunc_honest BlockingIOError11. Both repaired original deep-directory cases PASS again. A separate original dir_many_files rerun (`posix_suite.py ROOT/mount-b --filter dir_many_files --jobs1 --results ROOT/repro-many-01.tsv`) reproduced0PASS1FAIL/1 at75s withcomplete denominator, exit1. Ownedservice250MiB/120s was checked terminal/MainPID0/no matching process, its failed transient unit reset and its TSV/logs pruned after compact receipt collection. Main workload continued. Two prelaunch permission errors started no service and are harness issues, not product failures.

Compact local evidence: `/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-02/analysis-0005.json`, `analysis-0010.json`, `repro-many-01.json`, normal build/prepared/run/startup receipts. Dedicated fix chats track many-file timeout and write-buffer deadline separately, with isolated branches and coordinator review/redeploy required. Other timeout causes remain OPEN; unchanged memory/disk guards continue to pass.


### Sparse/overwrite short-write attribution — 2026-11-21

Original sparse assertions remain OPEN (2 failures /25,912 sparse attempts
across both hosts; efs1 seed449 is a retained example, not two proven identical
seed failures). Original summaries lacked assertion statements/return values;
`written=0` does not identify a sparse-tail failure. Current failure-detail
records retain the failing statement, but sparse and overwrite pwrite assertions
still omitted the returned byte count. A diagnostic-only harness update now
reports that count, expected length and offset. It makes exactly the same single
pwrite, preserves short-write failure and cleanup, and adds no retry or payload
retention. Original source was fadaf1bc80103b4d; this change is based on repair
3817af919. It is not deployed to the frozen normal07 workload.

Validation: `python3 tests/test_soak_write_diagnostics.py` PASS (2 tests, including
four injected pwrite short-return cases), and `python3 tests/test_soak_workload_accounting.py`
PASS (3 tests). The former performs real temporary local-file initial writes and
peer reads, injects zero/short pwrite returns only, checks failure messages,
retained statement/profile and transaction directory cleanup. These are macOS
harness checks, not EFS reproduction or a product fix. Future normal revision may
carry the diagnostic after canonical graph validation; original sparse cause
remains unreproduced and OPEN.

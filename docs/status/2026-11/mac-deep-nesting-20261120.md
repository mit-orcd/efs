# Mac continuous soak: deep-directory timeout investigation

Verdict: **OPEN / variable deep-directory timeout persists through qualification07**. Gate: both original POSIX deep-directory
cases must finish within their unchanged 15-second deadlines under the guarded,
loaded distributed topology. The earlier scoped 2/2 PASS remains valid, but run04 timed out the 60-level case; cause of recurrence is unproven.

## Reproduction evidence

Coordinator-frozen source `4b80e36f27d5a70526f3bc24592e07cd9cf8ef30`, normal
binaries, no product fault injection. Identity
`mac-continuous-qual-live-20261120-01`: three VMs (`efs1`/`efs2`/`efs3`), TCP,
two Raft groups with voters `0x7`, 2 GiB quota/member, four buffered mounts,
eight deleting/reusing workload workers. The bounded rerun on `efs1` mount-b
at 2026-11-20 20:52:17 UTC used the committed `posix/posix_suite.py` with
`--filter dir_deep_nesting --jobs 1`: both selected cases failed at 15 seconds,
complete denominator 2, service exit 1. This establishes repeatability, not cause.
Compact coordinator receipts: local
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-01/repro-deep.json`
and remote `/data1/efs/evidence/mac-continuous-qual-live-20261120-01/`
(`repro-deep.tsv`, `repro-deep-attempt.json`, `repro-deep.exit`). No payload/store
copy is needed. The historical batching change is not causal evidence here.

## Diagnostic coverage correction

Based on repair commit `42676f5875ad9410daa857faf3a03b9c462c2a86`, the observer previously matched only `dir_deep_nesting/dNN`.
It silently omitted `dir_deep_nesting_beyond_64/d`, including descriptor-relative
setup. It now matches both exact case names, counts only components below the
case root, and emits the case name with each datagram. It preserves native
arguments, return/exception identity, OS capability sets, nonblocking socket
behavior and the original suite/deadlines. Diagnostics remain opt-in.

Validation on macOS, Python 3, no cluster or mount access:

```sh
python3 tests/test_deepsteps_transparent.py
python3 tests/test_mkdir_committed_reply.py
python3 tests/test_committed_directory_stage.py
```

All three PASS. The expanded observer regression fails against the base observer
(set `EFS_DEEPSTEPS_SOURCE` to a file from `git show 42676f587:scripts/evidence/intel/deepsteps_sitecustomize.py`).
The MKDIR regressions confirm existing committed-reply/staging behavior; they
are not timeout acceptance. A local `make -j4 libefs.a` attempt fails at the
Linux-specific `fopencookie` API in `src/common/log_ts.c`; no product binary was
built or deployed by this investigation.

For an explicitly coordinated diagnostic window, copy the committed observer
as `sitecustomize.py` into a private local-filesystem directory on the Linux
client and invoke `scripts/evidence/intel/posix_phase_runner.py OUTPUT OBSERVER_DIR
POSIX_SUITE` followed by the original mount/output/filter/jobs arguments. The
runner preserves worker arguments/deadlines and removes its socket on exit.
Keep the runner under the coordinator's bounded service and existing resource
guards. Summarize enter/exit/error durations by case, operation and depth; prune
raw output and the temporary observer directory after summarizing. Never count
an observer run as normal-binary performance acceptance.

## Coordinated syscall phase result

The coordinator ran the unchanged suite and 15-second deadlines against the
same frozen source with observer SHA256
`c584a170677638768d80dc7e38834198e27ecc7e1758f5025f913f574b0a3c14`
(the observer-only correction `525bfe96ba6d2a40ebe9a22124a13321127fdd27`).
Compact receipt: the local evidence root above, `diag-deep.json`.
Both cases again FAIL timeout; service exit 1, no outer timeout. The observer
reported no invalid datagrams; nonblocking datagrams can still be lost.

- 60-level case: 58 completed MKDIR calls total 14.467033349 seconds,
  maximum 0.730643097 seconds. The last case phase was `create`; no leaf-write
  phase was received. Failed setup STAT calls totaled 0.224907358 seconds.
- 100-level case: 50 completed MKDIR calls total 13.956547648 seconds,
  maximum 1.175936402 seconds. Its first 99 levels use descriptor-relative
  creation, so repeated full-path traversal alone does not explain its timeout.

These observations locate the delay in creation for this diagnostic run, not
in leaf data publication. They do not distinguish client callback admission,
parent authorization, allocator reservation, distributed preparation, commit,
or reply latency. Cleanup calls in the aggregated observer receipt can occur
after the case timeout; their totals are not part of the timed case by inference.
No absent completion datagram proves a stuck syscall.

Canonical graph rebuilt into an external review directory: eight known-bug
navigation checks PASS; `python3 tests/test_code_graph.py`: 13 tests PASS.
The builder reports one partially parsed header (`include/efs/protocol.h`),
85 symbol-free inputs and 2441 unresolved calls; graph edges are navigation,
not runtime attribution. The generated graph is not part of this targeted fix.
A local-filesystem observer smoke run with absolute worker paths passed 2/2,
but produced no datagrams on macOS; it is not Linux observer validation or EFS
acceptance. An initial relative-path smoke attempt failed worker startup and
was corrected to absolute paths. Portable wrapper regressions remain PASS.

Remaining: coordinated server/client phase attribution, targeted product change if justified,
regression proof, and normal diagnostic-off loaded validation. The coordinating
chat owns fixture closure, repair-branch integration and redeployment. No live
services, guards, binaries, leases or coordinator ledger were changed here.


## Proposed next validation window (not launched)

One fresh bounded diagnostic identity, proposed
`mac-validation-deep-profile-20261120-01`; never reuse the closed continuous
identity. The coordinator must review/admit this window before staging or
starting it. Purpose: distinguish client queue/permission overhead from MKDIR
allocator, preparation and commit costs. No speculative product patch.

- Use the existing exact normal binaries from source
  `4b80e36f27d5a70526f3bc24592e07cd9cf8ef30`, verify all three hashes against
  the coordinator build receipt before staging. Use the committed POSIX suite
  from that same source. Diagnostic wrapper/observer source is recorded
  separately; no fault injection and no deadline override.
- Three VM nodes, two groups/voters `0x7`, TCP, 2 GiB/member, four buffered
  mounts, eight deleting/reusing workers. One 120-second loaded window after
  readiness, not full coverage or a replacement continuous campaign. Use a
  reviewed variant of `distributed_profile.py` with private port 19434 checked
  free on all three hosts; do not run its hardcoded port-19433 version unchanged.
- Keep Mac free >100 GiB, data free >5 GiB, OS free >1 GiB,
  MemAvailable >200 MiB, total store <6 GiB, 90-second leases, node 512 MiB,
  client/workload/observer 250 MiB and two 1 MiB log segments per process.
  Any failed guard denies admissions and proceeds to owned closure.
- Enable existing `EFS_READ_PROF=1` on nodes and `EFS_RPC_PROF=1`,
  `EFS_DEEP_PATH_PROF=1` on clients. Existing namespace logs sample at most
  once per second and include parent/shards plus total/session/prep/wait/commit.
  The existing callback name filter selects `dNN`, so callback timing applies
  to the 60-level case only; the extended syscall observer covers both cases.
  The unaccounted namespace total includes allocator reservation and other
  setup, so a residual alone does not prove allocator cost.
- At approximately load second 20, run the original suite through the bounded
  observer with `--filter dir_deep_nesting --jobs 1 --results <owned TSV>`.
  Each case retains its 15-second deadline; a 60-second outer service bound
  is cleanup protection, not an increased per-case budget. One repeat may run
  after the first worker group is verified absent, only if enough of the
  120-second lease-controlled window remains. Otherwise record NOTRUN.
- Collect compact per-case/syscall counts and durations, callback elapsed vs
  reply time for the selected worker PID, namespace timing split by same- vs
  cross-group placement, read-proof/RPC aggregate counters, guard snapshots,
  exact sources/hashes and selected denominator. Missing/truncated samples
  remain explicit. This is diagnostic attribution, never performance acceptance.
- Deny leases, drain workers, normal unmount, stop only owned services, verify
  process/mount/unit absence and exit records. Preserve failed closure for
  intervention. Only after verified closure and compact summary, remove stores,
  generated payloads, binaries and raw logs; keep bounded text receipts.

Decision rule: choose a product change only after the measured expensive stage
is identified and its safety invariant has a discriminating regression. After
review/merge, a separate diagnostic-OFF loaded rerun with both original 15-second
cases is required before claiming the timeout fixed. This proposal does not
authorize deployment or close the other timeout/write failures.


## Fresh loaded profile and targeted candidate

The coordinator subsequently admitted and closed diagnostic identity
`mac-validation-deep-profile-20261120-01`, frozen normal product
`4b80e36f27d5a70526f3bc24592e07cd9cf8ef30`, harness `eb1ae7932`, private TCP
port 19434, unchanged topology/guards and 120-second eight-worker load.
Local compact evidence:
`/Users/mike/Documents/Codex/efs-soak-validation-deep-profile-20261120-01/`
(`profile-summary.json`, `diag-deep.json`, `closure.json`, `pruned.json`).
Both deep cases FAIL at 15 seconds; 198/198 background transactions PASS and
cleaned. All owned service exits are zero, normal unmount and absence verified;
stores, logs, binaries and observer were removed. Diagnostic collector success
means collection completed, not that either POSIX case passed.

The base case now reached leaf-read and recursive-cleanup. Its 60 observed
MKDIR syscalls totaled 13.335 seconds; selected-PID callbacks totaled 7.703
seconds for 60 MKDIRs and 6.170 seconds for 2390 LOOKUPs, plus 0.097 seconds
for 184 GETATTRs. Syscall MKDIR includes ancestor traversal; do not add the
syscall and callback totals. Beyond-64 observed 88 MKDIR completions totaling
14.300 seconds. This is a different run from the first creation-only failure.

Using the actual `efs_raft_shard_group` mapping in `include/efs/raft.h`
(odd shard -> group 0, even -> group 2), the final node samples classify as:

| Placement of parent, child, dentry | Samples | Total s | Session s | Commit s | Prep s | Wait s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Same group | 63 | 5.747383 | 3.239830 | 2.325699 | 0 | 0 |
| Cross group | 1 | 0.157685 | 0.020260 | 0.073161 | 0.039915 | 0.000409 |

These are sampled operations across the workload, not same-call correlation
with the selected PID. `efs_kv_mkdir_shard` in `src/kv/kv_key.c` explicitly
preserves a nested directory's parent group while spreading shards. Thus
cross-group allocator reservation is not supported as the primary target by
this sample. Session admission and the subsequent CREATE commit are separate
ordered operations in `server_raft_host_mkdir`.

Candidate (not implemented or qualified): for a single-group MKDIR whose
session floor is absent, commit participant establishment with the existing
MKDIR entry. Keep ordinary established-session calls at one CREATE entry.
When the session owner is in that same group, the combined apply can check
ACTIVE/epoch and register/establish before the mkdir. When the owner is foreign,
its REGISTER must remain a preceding durable operation, with ACTIVE/current-
epoch admission checked before proposing the combined participant entry.
Forwarded commands must perform their own validated admission; a request flag
is not proof. The participant apply still checks its durable rejection floor
before namespace/receipt effects. Cross-group namespace transactions retain
their existing protocol. No placement change, TTL, owner cache or deadline change.

The discriminating regression should execute the actual host/apply paths and
assert these ordered-submission counts, excluding ReadIndex:

| First-touch state | Current | Candidate |
| --- | ---: | ---: |
| Same-group owner, floor absent | REGISTER_ESTABLISH + CREATE (2) | combined (1) |
| Foreign owner, not registered, floor absent | REGISTER + ESTABLISH + CREATE (3) | REGISTER + combined (2) |
| Foreign owner, already registered, floor absent | ESTABLISH + CREATE (2) | combined (1) |
| Established valid participant | CREATE (1) | CREATE (1) |

Before performance validation, the regression must also distinguish: unknown
owner, mismatched epoch, owner fencing before admission, fencing after durable
registration with a delayed participant command, higher local rejection floor,
malformed/truncated/foreign-group command, missing/mismatched operation identity,
duplicate receipt replay, name conflict and storage failure/replay. Every
refusal must preserve namespace and receipt ownership. A successful admission
followed by a refused mkdir may retain session registration, as the current
separate protocol does; it must not imply successful creation. Cold replay must
prove the combined entry cannot expose an unfenced namespace effect.

Current baseline executable checks:
`python3 tests/test_namespace_admission_rounds.py` and
`python3 tests/test_namespace_authority.py`: PASS on the isolated Mac checkout.
These validate existing fresh-authority/refusal behavior, not the proposed
combined encoding. A fresh Linux build, causal regression, review and normal
profiling-OFF loaded rerun of both unchanged 15-second cases remain required.
No product fix has been committed or accepted by this investigation.


## Single-group admission co-commit candidate

Candidate source `81de8b68df2f6d561eba194c166c149b7f2cc04e`, based on
`42676f5875ad9410daa857faf3a03b9c462c2a86` plus the diagnostic/evidence commits
above. Verdict: focused regressions **PASS**, original loaded 15-second gate
**NOTRUN**. This targets the observed session-admission cost; it does not prove
that admission alone explains the timeouts.

For a first-touch MKDIR whose parent, child and dentry share a Raft group,
the CREATE log entry now also establishes participant admission. A same-group
owner is checked and REGISTER_ESTABLISH applied in that entry's atomic KV
scope. A foreign owner still durably registers the participant before proposal;
fresh ACTIVE/epoch/registration authority is checked on forwarding, and ordered
apply checks the participant rejection floor. Already-established admission and
cross-group namespace transactions retain their existing paths. This removes
one participant admission entry from the first-touch same-group path, without
removing the foreign owner REGISTER. Deferred duplicates reach ordered receipt
replay before name-conflict handling. The new internal CREATE flag has strict
framing/group checks; no retained-store or mixed-build compatibility is intended.

Validation environment: `efs1`, Linux `6.19.14-108.fc42.aarch64`, aarch64,
GCC `15.2.1 20260123 (Red Hat 15.2.1-7)`. Source-only scratch build, default
Makefile flags, fault-enabled build unset, build ID `unknown` because the staged
source has no `.git`; no deployable daemon was produced. No cluster, transport,
mount, I/O mode, payload quota or live fixture applies to these unit tests.
Final build/test unit used `MemoryMax=512M`, `RuntimeMaxSec=600`, one make job:
10.632 seconds, peak 332 MiB, no swap, exit 0. Initial full library/object build
also passed (34.465 seconds, peak 355.7 MiB). Final identities:

- `src/server/raft_host.c` SHA256: `a11e10d7e1b9c026c6def84054b30b3416413855f0af57c137886e36f1b679e5`.
- `src/server/raft_host.o` SHA256: `5304bac8a4c2d1c1e4725d0ad856a32d277c04d5b325da3965558879c4582f5d`.
- `libefs.a` SHA256: `85d90872ca7371c60ac3c95983b81bcd093a2e44872ff4b4bf8dad5700580a08`.

Reproduce from the candidate commit on Linux with the repository's C build
prerequisites, in a disposable checkout, under the resource bounds above:

```sh
make -j1 libefs.a src/server/raft_host.o
for t in test_mkdir_admission_apply test_namespace_admission_rounds \
  test_namespace_owner_once test_namespace_leader_route \
  test_namespace_authority test_pending_create_command \
  test_mkdir_committed_reply test_committed_directory_stage; do
  python3 tests/$t.py || exit 1
done
python3 tests/test_refit_test_budgets.py
sh scripts/rebuild-code-graph.sh --out ../graph-review
python3 tests/test_code_graph.py
```

All eight focused tests PASS on Linux. Budget regression PASS locally; graph
rebuild: 21,585 nodes, 90,917 edges, eight known-bug checks PASS; all 13 graph
tests PASS. Existing coverage warnings remain one partially parsed header,
85 symbol-free inputs and 2,441 unresolved calls. The new regression is included
in Makefile and the test-budget catalogue (60 seconds).

The executable regression uses production decode/apply functions with real
session, namespace, receipt and LSM implementations. It executes the unchanged
final submit branch through ordered submission/reply, with the proposal primitive
counted and unrelated routes stubbed to abort. Foreign missing owner/registration,
FENCING/stale epoch and authority-read IO produce zero submissions and no namespace
or receipt effects. Same-group unknown/fenced owners refuse in ordered apply.
Successful submit, competing identity EXIST, replay identity, parent link count,
participant rejection/newer-epoch floors, truncation, extra bytes, invalid flags,
identity/mode, parent/child/dentry wrong-group, zero child and invalid layout pass.

Storage failures are injected at MKDIR apply after admission. The first version
manually selected `efs_kv_lsm_apply_end(kv,NULL)`; the final test instead executes
the production `host_apply` verdict-classification and scope-finish block. IO,
NOMEM and UNSUPPORTED each select the real LSM abort, and cold reopen confirms
no namespace, receipt or participant admission persisted. Successful atomic
commit survives cold reopen and replays once. This is a source-spliced unit
harness, not a full Raft/network/crash-interleaving or live performance test.

The unchanged-source negative control is reproducible without private captures:

```sh
git show 42676f5875ad9410daa857faf3a03b9c462c2a86:src/server/raft_host.c > /tmp/efs-mkdir-baseline.c
EFS_RAFT_HOST_SOURCE=/tmp/efs-mkdir-baseline.c python3 tests/test_namespace_admission_rounds.py
```

Expected result: compilation succeeds, then the first deferred-admission/count
assertion fails. Observed exactly that; candidate passes. The old implementation
submits REGISTER_ESTABLISH where the candidate defers admission to CREATE.
The count harness measures production admission helper calls, not end-to-end
Raft round trips or latency.

Cleanup complete: the isolated 49 MiB source/build tree
`/tmp/efs-deep-mkdir-unit-20261120-01` was deleted and absence checked; transient
systemd units used `--collect`, and test-owned temporary LSM directories clean up
on exit. Remove the negative-control file and disposable checkout after reproducing.
No raw artifacts are committed or required. No fixture, mount, daemon, deployment,
push or shared repair checkout modification was performed by this candidate work.
Coordinator review/integration and fresh normal-binary loaded validation of both
original cases at 15 seconds remain required before closing this gate.


## Coordinator loaded acceptance: scoped PASS

The coordinator reviewed candidate `81de8b68df2f6d561eba194c166c149b7f2cc04e`
and integrated it as `fdafd82489ba8192cc1984ac4341fbbfc3cfe2ef`. Normal exact
Linux build and the integrated real-KV/LSM regression passed. Fresh fixture
`mac-validation-deep-acceptance-20261120-01`, using harness
`781c92de4f4b50138b820946bcbdf224bfbc49b7`, completed with diagnostics OFF:

- Original `dir_deep_nesting` and `dir_deep_nesting_beyond_64`: **PASS 2/2**
  at their unchanged 15-second deadlines, process exit 0, outer timeout false.
- Concurrent eight-worker, 120-second deleting/reusing workload: **191/191 PASS**,
  all 191 transactions cleaned (99 on efs1, 92 on efs2), no reported issues.
- Same three VMs, two Raft groups, four buffered mounts, TCP, 2 GiB/member quota,
  private port 19434 and fixed resource/lease guards described above.
- **CLOSED/PRUNED**: every captured service exit 0, normal unmount and process/
  mount absence verified by the coordinator; stores, logs, binaries and observer
  removed. No fixture was launched by this follow-up.

The directly inspected `build.json` and `prepared.json` agree on source and
binary SHA256 identities:

- `efsd`: `43c82f4876667fb8be7b4279218739543041f6854bad824dce15961b54b2cb3e`.
- `efs-mgmt`: `d275e9e6864bc98baf90d3b862e026782c38b2891c9cac1e18be37b23bc888a6`.
- `efs-fuse`: `06551cc18471aaa12eb301cbdaf1ef15d774d939f73a821cb85d47ca5d21cb15`.

Reproduction uses the committed `scripts/soak/prepare_distributed_profile.py`,
`scripts/soak/distributed_profile.py` and `scripts/soak/deep_phase_probe.py` at
the harness commit above, normal binaries from the integrated source, probe
`deep-phase`, diagnostics false, and a fresh identity. Preserve the original
suite/deadlines, topology, workload and guards; follow the harness's owned
closure and prune steps. Never reuse the closed acceptance identity.

Compact receipts inspected locally:
`/Users/mike/Documents/Codex/efs-soak-validation-deep-acceptance-20261120-01/`
(`diag-deep.json`, `closure.json`, `pruned.json`, `build.json`, `prepared.json`,
`run.json`). Remote evidence root:
`/data1/efs/evidence/mac-validation-deep-acceptance-20261120-01`.
This is one scoped normal-binary loaded pass following the baseline failures,
not repeated reliability evidence or whole-soak acceptance. The coordinator
continues broader coverage and other unresolved issues.


## Continuous run04 recurrence: OPEN

Normal source `dfe1dcb3f42b79bb4304d0b0ddc782aed1dbad2f` includes the
admission co-commit repair plus retained-CREATE duplicate-read removal and
write-pressure contention skip. At elapsed 392.488 seconds, run
`mac-continuous-qual-live-20261120-04` reported `dir_deep_nesting` FAIL,
`timeout after 15s`. This reopens the recurring timeout investigation; the
prior scoped normal 2/2 pass and coordinator-reported run02/run03 deep passes
are not invalidated or generalized to all load histories.

Directly inspected receipt:
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-04/analysis-0005.json`,
SHA256 `47611f845f039e0104496bf931303652bae83c4e71a321339aa9af9503a970c2`.
This is a partial snapshot, not a completed coverage denominator: 147 PASS,
four FAIL, one SKIP; the other failures are `dir_many_files` (75 seconds),
`names_crazy_dirs` and `concurrent_creates_same_dir` (15 seconds each).
Background workload at that snapshot is 624/624 PASS/cleaned, guards allow
writes. It does not supply a beyond-64 verdict or identify the failed phase.
Coordinator subsequently reported 870/870 workload PASS and healthy guards
at elapsed 551 seconds, with coverage still running.

Build receipt identifies normal binaries, no product fault scope:

- `efsd`: `6eaaa5b33e6cd83ab287ce0b91a6898f6a7e496e0f08131e5b2028989cdf51d8`.
- `efs-mgmt`: `0eb4d49e56df216c890d30fe0f5311880287e223e4e4602ff9554fefd95d3d6c`.
- `efs-fuse`: `e8c2a6fb1675081df99aa10f4ed43be1dea022128f0cc36dac2afdc208962ff1`.

The prepared receipt retains three VMs, two groups, four buffered mounts,
2 GiB/member quota, eight workload workers and the fixed guards above.
Full coverage uses the committed `scripts/soak/continuous_coverage.py` with
`--suite all --jobs 1`; scoped acceptance used the deep filter with `--jobs 1`.
The full suite therefore has a different operation history, not more parallel
coverage workers. The coordinator reports a concurrent bounded 512 MiB build
on efs1. Neither its overlap with this case nor its causal contribution is
established. Normal coverage has verdicts and aggregate summary only, without
per-case timestamps or phase observer. A mutable TSV header timestamp must
not be used to infer the case interval.

Source comparison and targeted checks:

- `git diff fdafd8248 dfe1dcb3f -- src/server/raft_host.c` leaves normal
  first-touch MKDIR admission/co-commit unchanged. Its only MKDIR call-site
  change passes explicit zero coverage to the receipt-reply helper, preserving
  the former fresh-read behavior for replay. FUSE namespace/lookup code and
  continuous coverage harness are unchanged between those sources.
- MKDIR does not issue another ReadIndex after its commit. Same-group RMDIR
  already uses one ordered RMDIR entry, so replacing an assumed generic 2PC
  cleanup path is not a justified next fix.
- The 60-level case includes creation, leaf write/read and recursive cleanup
  inside its 15-second deadline. The older pre-repair profile's lookup and
  MKDIR timing cannot identify run04's delayed phase. No cache lifetime,
  permission freshness, identity checks or deadline was changed speculatively.

Portable checks on macOS, no cluster activity:

```sh
git show dfe1dcb3f42b79bb4304d0b0ddc782aed1dbad2f:src/server/raft_host.c > /tmp/efs-run04-raft-host.c
EFS_RAFT_HOST_SOURCE=/tmp/efs-run04-raft-host.c python3 tests/test_namespace_admission_rounds.py
EFS_RAFT_HOST_SOURCE=/tmp/efs-run04-raft-host.c python3 tests/test_namespace_authority.py
EFS_RAFT_HOST_SOURCE=/tmp/efs-run04-raft-host.c python3 tests/test_namespace_leader_route.py
python3 tests/test_mkdir_committed_reply.py
python3 tests/test_deepsteps_transparent.py
rm /tmp/efs-run04-raft-host.c
```

All five PASS. The committed-reply test's FUSE namespace source was byte-checked
against run04. These are admission/authority/observer regressions, not latency
acceptance or a new Linux build. Existing apply/LSM validation remains as above.
No new product change or fixture is justified by the available attribution.
The coordinator owns the running fixture, completed receipt, and any later
phase attribution; this investigation did not launch a fixture, run a remote
build, alter the live process, or claim its closure. Preserve the original
15-second gate and obtain case phase plus host-load timing before selecting
another performance change.


## Qualification07 and bounded attribution plan (not launched)

Normal source `b5462cf0350a4ef7bf007bba28a23620631e3d3a` again times out
`dir_deep_nesting` at 15 seconds. The coordinator reports beyond-64 PASS,
485/485 background transactions PASS at five minutes, healthy fixed guards,
no concurrent build, and full coverage still running. Qualification06 on
`a607` passed both deep cases; an intermediate profiling window failed the
base case. These varying outcomes do not establish a FileID-cache regression.
The qualification07 identity contains `20261121`; retain its literal identifier
rather than interpreting its name as the user's local date.

Directly inspected local evidence root:
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261121-07/`.
`analysis-0005.json` is a partial snapshot at elapsed 312.250 seconds; its later
TSV read has 146 PASS, four FAIL, one SKIP / 151, not a final denominator.
Receipt SHA256: `2d1c4e84e32a8cf497cb3e4ced8bb5bc5832e3f669e5acc503cd9296dfaf7035`.
`build.json` records normal source above and these SHA256 identities:

- `efsd`: `549567d90ab57fd18675b35ba642ade40428b019467652f10d2c79ede2cb5c39`.
- `efs-mgmt`: `c01566c0ba82157e0336ca0ef967ec88104a238dbe92069f4e5fef7499f6a216`.
- `efs-fuse`: `c3e089c5859ac4a5217da3abb1d4ea6c94147b8d9275894c68069f3275b6fe71`.

Causal source narrowing:

1. The two deep test bodies are unchanged from `fdafd8248` through `b5462cf`.
   The base case uses `os.makedirs` on a growing 60-component full path and
   explicitly runs recursive deletion before returning. The beyond-64 case
   builds 99 ancestors using directory descriptors, then does final full-path
   operations; it contains no explicit recursive deletion in its timed body.
   Thus its PASS does not measure the base case's path-walk or cleanup costs.
2. FUSE namespace/lookup source is byte-identical to the earlier tested source.
   Ordinary LOOKUP still refreshes parent search authority then resolves the
   name authoritatively; kernel entry/attribute TTLs are zero. Repeated traversal
   is a plausible cost, not permission to introduce stale namespace caching.
   The old profile measured substantial lookup time, but cannot time run07.
3. Server MKDIR/RMDIR code has not changed since run04. The server delta is
   single-record REPORT durability-hold handling. FileID reuse is on successful
   regular-file OPEN before PUT, outside the directory CREATE path; both deep
   bodies perform leaf file I/O. It might affect a leaf phase, but these variable
   windows alone neither implicate nor exonerate it.
4. No concurrent build in run07 means build contention is not necessary for
   recurrence. It still does not isolate filesystem phase, scheduling pressure,
   or a particular product change.

The same five portable checks listed for run04 passed with
`EFS_RAFT_HOST_SOURCE` pointing to `git show b5462cf:src/server/raft_host.c`:
admission counts, fresh authority, leader route, committed MKDIR reply and
transparent observer. FUSE namespace/lookup byte comparisons also passed.
No Linux build, active-fixture read/write, new campaign or product change was
performed for this follow-up. Verdict: source/regression checks PASS; new
attribution and latency fix NOTRUN. Existing fixture remains coordinator-owned.

### Stage 1: phase-only, preserving full-suite history

This is a prepared plan for the coordinator's next explicitly selected diagnostic
window, not a request to modify qualification07 or start another campaign.
Keep its frozen normal product/source, three VMs/two groups/four buffered mounts,
eight workers, quotas, guards, leases and original deadlines. Admit no concurrent
build. Record exact binaries and harness hashes. Reuse the normal full-suite
`--suite all --jobs 1` order: a deep-only filter cannot reproduce its preceding
operation history. Bound collection to one existing full-coverage round and its
existing 1200-second outer limit; do not add rounds or retry until a preferred
verdict appears. Preserve the 15-second per-case timeout, cancellation/reaping,
normal closure and bulk-pruning procedures.

Enable only the existing `EFS_POSIX_PHASE_SOCKET` case-phase datagrams, with a
receiver on local OS storage. Leave `PYTHONPATH` observer injection and every
server/client profiler OFF. The base case already emits spawn, worker entry,
setup, setup-complete, create, leaf-write, leaf-read, recursive-cleanup,
absence-check and case-complete. This distinguishes startup/setup, creation,
leaf I/O and cleanup with roughly ten datagrams, without wrapping each syscall.
Even this is diagnostic-ON evidence, not normal acceptance.

Before use, review a bounded sidecar integration with the existing coverage
controller: preserve its command, return code, complete TSV denominator and
process-group ownership. The current `deep_phase_probe.py` cannot be used
unchanged for this stage: it injects per-syscall observers, filters the cases
and has a 75-second outer timeout. Reuse its parser concepts, not that runner.
The collector must retain at most 32 phase records of at most 512 bytes each,
count malformed/overflow records, use nonblocking senders, and stop with the
owned coverage process. Preserve both `pid` and `worker`: the spawn event is
sent by the suite parent and names the child in `worker`; the current Summary
parser drops that field, so it cannot reliably join spawn to the worker alone.

Store monotonic timestamps and one wall/monotonic anchor on the client host.
Join child phases to the exact case verdict using worker identity. Report only
intervals with both endpoints from that same worker and valid phase order.
If events are missing or out of order, label the interval unknown; the last
received phase is not proof of a stuck syscall. A timeout after entering cleanup
establishes only that creation/leaf phases completed, not that cleanup alone
consumed 15 seconds. Report each measured interval and unaccounted budget.
Keep the coordinator's existing resource snapshots; avoid adding high-frequency
host polling. Do not correlate clocks across VMs without measured offsets.

Required sidecar regression checks before deployment: unchanged suite argv,
deadlines and verdict propagation; zero diagnostic environment in normal mode;
spawn-parent/worker join; missing, duplicate and out-of-order phase handling;
32-record/512-byte bounds; full/missing socket cannot block a case; cancellation
reaps only owned processes and removes its socket. These integration checks are
plan requirements, not a claim that a new sidecar has already been implemented.

### Stage 2: only if stage 1 leaves a specific phase unresolved

Within a later coordinator-authorized diagnostic slot, retain the same source,
load and relevant operation history. Use the existing transparent observer for
one bounded deep-case attempt to separate creation MKDIR from preceding path
STAT/LOOKUP work, or cleanup RMDIR/UNLINK from directory traversal. Retain only
fixed operation/depth aggregates, phase events, exact verdicts and resource
snapshots; no unbounded syscall log. `scandir_open` measures iterator creation,
not iteration, so do not treat it as total READDIR cost. Nonblocking datagram
loss prevents enters-minus-exits from proving outstanding calls.

Only enable existing client/server sampled profiling if the selected syscall
phase still needs RPC attribution. Keep diagnostic-off acceptance separate.
Choose a change only after repeated same-phase evidence and a negative-control
regression distinguish its mechanism: traversal needs fresh-authority-preserving
RPC consolidation; creation needs measured admission/commit attribution; leaf
I/O needs OPEN/PUT/close attribution; cleanup needs emptiness/lease/read versus
ordered RMDIR attribution. No TTL extension, deadline increase, test rewrite or
speculative rollback is justified by the evidence currently available.

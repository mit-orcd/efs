# Four efficiency and duplication findings

The four fixes and local tests were integrated at
`e877ebf5cbc9aa175b4d29d80f6cd977bb36c08b`, from devel wave 155
`199f48cd0b28ff02355fcb9e4519aca3c6ee5676`. The combined Linux candidate is
`f01db61654a60542b88ac21a830b2907fb656647` (tree
`2639f303df85658b38ae37244b94298eeb845747`), which also includes the incoming
wave-156 runtime at `897ee745a16bd6c67fd66b7ca12c49d3f7968c25`.
Graph follow-up `d6e8e303db73473c2568fda6da149f9174c8726c` changes only four
`graphify-out/` files; it does not change the tested runtime or tests.
The four-finding integration qualifies on the primary full Linux suite,
default and focused sanitizer gates, native focused checks and support checks.
The secondary node9900 full attempt remains INCOMPLETE with one timing overrun;
its three isolated corrected case runs pass. No original verdict is replaced.
Accepted wave-156 devel `9265e51166bcd67aa04bcf7bab6a9a90f25641fa` was
reconciled at `1be08e92ed295da0738d910ce5bfeaa5dc5b047b`. Compared with the
tested candidate, only documentation, generated graph files and four
`candidate_plan.tsv` rows changed; product sources, tests and build inputs are
byte-identical. The plan driver's 54 checks passed on that metadata.
Graph refresh `ef3e35ea0d1381d36b87ca7a2f994ed4cad2df1f` passes all 13 graph
and four community-label checks. The graph records 27,464 nodes, 111,993
edges and its existing parser/coverage limitations.
No live throughput improvement or broader Stage 3 acceptance is claimed.

- E1: REPORT written ends are aggregated once per claim, rebuilding on retry.
  2,048 files and 4,096 interleaved records require 4,096 record inspections
  instead of 8,388,608, including a second claim with changed ends. This is an
  extracted-code operation count, not a measured cluster speedup. The index
  preserves caps, owed epochs, zero/duplicate keys and held-file removal.
  Allocation failure retains the prior allocation-free scan.
- E2: [locked no-unit fast path](../../results/e2-report-units-fast-20261128.md)
  eliminates four allocations, one sort and two explicit copies for reports
  without applicable units. The decision and gate release share the unit mutex;
  applicable spans retain the existing full path.
- D1: [ACK refresh](../../results/efficiency/d1-ack-refresh-20261128.md) shares
  implementation while preserving normal and WAIT sequence spaces.
- D2: [store directory creation](2026-11-28-d2-store-mkdir.md) shares a bounded
  helper, retaining caller scratch limits, mode and error behavior.

Reproduce the local checks with Python 3, a C compiler and Git. The repository
must contain base object `199f48cd0b28ff02355fcb9e4519aca3c6ee5676`: the
E2 negative-control script extracts the baseline with `git show`. D1's linked
baseline comparison also requires that object.

```sh
python3 tests/test_k188_written_end.py
python3 tests/test_report_units_fast.py
python3 scripts/evidence/e2/report_units_mutants.py
python3 tests/test_opid_refresh_ack.py --mutants
python3 tests/test_store_mkdir.py
python3 tests/test_pub_units.py
python3 tests/test_k171_unit_gate.py
python3 tests/test_report_retry_eof.py
python3 tests/test_k122_report_loop.py
python3 tests/test_w155_report_resolve.py
python3 tests/test_client_memory.py
python3 tests/test_make_test_recipe.py
make docs-check
```

The [E2 negative controls](../../scripts/evidence/e2/report_units_mutants.py)
require the specific runtime assertion, not merely a failing process. The
baseline rejects the allocation count; a read-before-lock mutant misses a
writer registered by another thread immediately before the lock. D1 and D2
mutants also require their semantic assertions. No sleeps or production fault
switches were added.

Local environment: macOS arm64, Python 3.15, Apple clang. Tests compile
production source into temporary harnesses, use in-memory stand-ins and small
temporary filesystem fixtures, and remove them on exit. No cluster, transport,
quota, direct I/O or sustained workload is involved. Existing budgets remain
unchanged. Source ownership, timing and allocation assertions are scoped to
these tests. Raw parent results are under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-local-tests/`.

The first combined documentation check rejected the E2 reproducer as an orphan
script; this page records its method and link. The original failure remains a
documentation failure, not a product-test failure. A subsequent check identified
a missing concern-map entry for `report_size_hash`; the map was corrected.
Those failures are retained separately from the accepted product gates below.

Historical sanitizer qualification on the earlier candidate
`c59ec0be77ed80de8d3bd504f16f648b6cf83e6d` passed 83/83 default TSan and
96/96 default ASan/UBSan selectors, plus each of the four focused harnesses
under both modes. The parent independently verified all 227 sealed files,
exact selector lists, command return codes and process-monitor coverage.
This is evidence for that earlier runtime; it does not qualify the later
wave-156 combination. Its local evidence directory is
`/Users/mike/efs-artifacts/efficiency-20261128/efficiency-20261128-c59ec0be77ed-fcstor003-attempt1`,
with `SHA256SUMS` SHA-256
`08678314b7310c39da381e5dd591a3925b0e3d3318ac4a0d0435d38d56a853d5`.

The first fstor007 attempt on `f01db616` built successfully, then its wrapper
rejected 33 expected untracked generated test executables. The full suite was
NOTRUN in that attempt. This was a source-cleanliness wrapper failure, not a
failed product test. The original attempt is retained separately at
`/Users/mike/efs-artifacts/efficiency-20261128/efficiency-20261128-f01db61654a6-fstor007-attempt1`,
with `SHA256SUMS` SHA-256
`403dd7d6279cb047b3667f33de3104adadb061c9ca48d716a859a76bd7029307`.

## Linux reproduction method

Use a fresh private checkout of the exact candidate above on Linux x86-64,
with GCC 11.5.0, glibc 2.34, Python 3.9, GNU Make, pkg-config, rdma-core build
dependencies, and FUSE 3.16.2. The qualification hosts use private scratch
roots under `/tmp/efs-eff-*`. Set `EFF_QUAL_ROOT` to such a new root and
provide `src`, `tmp` and a private FUSE prefix with `include` and `lib64`.
Run the commands from `src`; place all evidence outside the source checkout.
No system installation or standing cluster is changed by this method.

Provide Valgrind 3.26.0 runtime and headers. On node9900 the runtime was
unpacked privately from the signed RPM with SHA-256
`30cfbc6af974f8d2c816184fad6445595912065aaab382d7c10ca4c6a51442cb`;
use task-local `PATH`, `VALGRIND_LIB` and `CPATH` when it is not installed.
The tested FUSE library SHA-256 was
`fb55609c67087ec72de3338a7bf99e2c3ef87fba85cb65b70a1d3eac59bd6f7e`.
For the cluster-stop fixture, set `EFS_CLUSTER_SCRIPTS` to a private copy of
`cluster.sh`, `ct-up.sh`, `gw-up.sh`, `lib/client-stop.sh`,
`lib/client-user.sh` and `lib/transfer.sh` from cluster repository commit
`301e21671afec9025e8a1f08735e49bf6cac2a0c`. That test uses fake transports.

Set these identities and concurrency values, with `EFS_FUSE_PREFIX`,
`EFS_CLUSTER_SCRIPTS` and dependency search paths as described above:

```sh
export TMPDIR="$EFF_QUAL_ROOT/tmp"
export EFS_GIT_ID=f01db61654a60542b88ac21a830b2907fb656647
export EFS_GIT_DESCRIBE="$EFS_GIT_ID"
export EFS_GIT_BRANCH=agent/efficiency-final-integration
export EFS_BUILD_JOBS=16 EFS_SAN_JOBS=16 EFS_TEST_JOBS=4
make -j16 all
make -j16 efsd
bash scripts/make_test_summary.sh
python3 tests/test_make_test_recipe.py
python3 tests/test_candidate_run.py
python3 tests/test_qualify_driver.py
python3 scripts/gen_settings.py --check
make docs-check
```

The default summary enumerates `test-all` from this source's Makefile.
Four worker slots and the driver's existing exclusive-test list govern the
run. Every command must have one timing row, return zero and meet its existing
budget; only the declared RDMA hardware-limit NOTRUN is allowed here.
Fixtures, per-member quotas, private ports, TCP/mount topology and buffered or
direct I/O choices are specified by the pinned individual tests. There is no
single persistent cluster or global I/O-mode override for the full suite.
Admission records load and processes; concurrent work and gaps in monitoring
must remain visible alongside the test results.

Run the complete sanitizer lists sequentially on an admitted host. Leave
selector, timeout, retry and sanitizer-option overrides unset. The focused
harnesses supplement the default lists:

```sh
EFS_SAN_LOGDIR="$EFF_QUAL_ROOT/san-tsan" bash tests/sanitizer_check.sh tsan
for test in tests/test_k188_written_end.py tests/test_report_units_fast.py \
            tests/test_opid_refresh_ack.py tests/test_store_mkdir.py; do
    EFS_TEST_TSAN=1 python3 "$test"
done
EFS_SAN_LOGDIR="$EFF_QUAL_ROOT/san-asan" bash tests/sanitizer_check.sh asan
for test in tests/test_k188_written_end.py tests/test_report_units_fast.py \
            tests/test_opid_refresh_ack.py tests/test_store_mkdir.py; do
    EFS_TEST_SANITIZE=1 python3 "$test"
done
```

Record the exact Git commit/tree, tracked-file hashes and types before and
after each phase, plus binary hashes, `--version` output and linked libraries.
Generated test executables and summary text are inventoried separately; they
are not tracked-source changes. Retain original wrapper exits, failed attempts,
per-command results and monitor streams. Hash and transfer the evidence before
removing only the identified private build, fixture and scratch roots, after
checking for remaining task-owned process or mount references. Keep the text
receipts and a `PRUNED.txt` record of removed reproducible bulk.

These gates do not measure live throughput, qualify hardware RDMA, complete
frozen P1/A-B experiments, or restart/accept a soak. Those broader Stage 3 gates
remain outside the four source fixes. E1 still uses its original scan if the
index allocation fails; held-file compaction and adversarial hash-collision
cost are not claimed to have improved. E2 adds a locked lookup pass when
units are present; its end-to-end benefit and cost have not been benchmarked.

## Accepted primary Linux and sanitizer evidence

On `f01db61654a60542b88ac21a830b2907fb656647`, fstor007's complete default
suite returned zero for all 932 commands, with zero budget overruns and one
declared RDMA hardware-limit NOTRUN. The driver reports 1,871 seconds for
commands and 11 seconds of build time; the enclosing summary command took
1,883.507 seconds. The parent independently checked all 932 unique indices,
their statuses/budgets, 4,630 tracked Git blobs/types, exact tree identity and
all 62 sealed evidence files.

The original wrapper then exited 1 on `cmds.raw`: its cleanliness rule did not
allow the summary's own output. Its completed full suite remains a separate
result from that interrupted eight-command wrapper. Post-exit attestation
confirmed unchanged HEAD, index, tracked bytes and types. The 50 untracked
files were exactly 44 source-declared generated ELF test targets and six
nonexecutable summary files, byte-identical to copies made before the failure.
Nothing was deleted or edited to make the check pass.

The conservative process monitor also flagged a foreign coordinator shell and
its `sleep 20` children. Independent inspection of both streams, the pinned
foreign admission script and its wait log found no competing build/test during
our active interval. The other gate's log was created 63.597 seconds after our
last command ended. Maximum sampling gap was 15.016 seconds. The flag remains
in the original evidence; this disposition accepts the full test results,
without claiming an exclusive-host timing experiment.

The clean fcstor003 sanitizer attempt passed all 83 default TSan selectors
(942 seconds) and all 96 default ASan/UBSan selectors (595 seconds), plus the
four focused tests under each mode. All ten driver commands returned zero.
The parent checked the exact default selector lists, 250 sealed files, the
same 4,630 tracked blobs/types and continuous process monitoring (15.007-second
maximum active gap, no foreign workload observed).

All three builds identify the full tested commit in `--version`; their linked
libraries and additional binaries are retained in the identity records:

| Build | `efsd` SHA-256 | `efs-fuse` SHA-256 |
| --- | --- | --- |
| fstor007 normal | `e9671a8633651cfb89928ab82efe933a4c42b3459d36440407b1f772f3f096a9` | `1008d7f8a5166bec27ee7ba6efb8db82e769166c9695364b47b43db2b435f104` |
| fcstor003 TSan | `d2823d6c563179dd040c72fe75a240f712d4c43f6b631979b330a50b91999247` | `951961abe6a70d4a43c197cc679752aaf54af546e8a8f36512bf94de511ff332` |
| fcstor003 ASan/UBSan | `ab060056e872134a70949033a6c5855bf0938bcbacc45003b54edb539f58a5ed` | `59e71c1732d82361fd7c184a22277d02b382c4ea8f44e9f022a9c2b19b8a442d` |

Hosts are Linux x86-64, glibc 2.34, GCC 11.5.0 and Python 3.9.25.
The recorded kernels are `5.14.0-687.66.1.el9_8` on fstor007 and
`5.14.0-687.39.1.el9_8` on fcstor003. Build flags and runtime settings are
preserved in each attempt. No global feature or test-limit override was used.

Retained external evidence root:
`/Users/mike/efs-artifacts/efficiency-20261128/`.

| Attempt directory | `SHA256SUMS` SHA-256 | Disposition |
| --- | --- | --- |
| `efficiency-20261128-f01db61654a6-fstor007-attempt2` | `3c29d08200b3c168df70efc3cd9a6c62f005b5b9ea2da826ff3064c1afbeea56` | Full suite accepted; original wrapper interruption and process flags retained |
| `efficiency-20261128-f01db61654a6-fcstor003-attempt1` | `ed2f2359acc8f5775cab0ea2030ae8fd7e953c41c499663d17271f8182554be1` | Full default and focused sanitizer qualification PASS |
| `efficiency-20261128-f01db61654a6-fcstor003-support1` | `8ec1845a156aec06985e58765645ac40c751f7c0c241517738aab12a3e43f709` | Eleven separate build/support/native-focused commands PASS; 59 files independently verified |
| `efficiency-20261128-f01db61654a6-node9900-k36-isolated1` | `a5f36a76b98631d28342f8889ec7701d5288b715feb0d761fe220191431b3306` | Three isolated K36 cases PASS; 39 files independently verified; original full verdict unchanged |

Earlier attempts remain in the separately identified directories above.
Separate Linux support and secondary node9900 results follow. No completed
original wrapper or uncontended node9900 full run is implied here.

## Secondary node9900 attempt

The exact same `f01db616` full suite on node9900 ran all 932 commands with
return code zero and the same RDMA host limit, but is **INCOMPLETE**:
`test_k36_recovery.py` (index 874) took 49.3 seconds against its unchanged
35-second budget. The fstor primary run took 22.1 seconds for that same case.
The node9900 summary returned 3, then the original wrapper returned 1 for its
own generated `cmds.raw` file. Both outcomes remain in the original record.

Other wave-157 tests actually overlapped this secondary attempt. The original
strict monitor also refused snapshots when it found extra backends, leaving
a 177.835-second gap even after combining its stream with the supplemental
observer. The protected-process error records say `unexpectedbackend`; no
protected identity mutation is inferred from that label. This is additional
functional coverage, not an uncontended timing qualification. The cause of
the K36 overrun is unproven; passing isolated reruns would not establish it.

The parent independently checked all 65 sealed files, the exact source tree
and all 4,630 tracked blobs/types, all 932 timing rows and the single overrun.
Directory `efficiency-20261128-f01db61654a6-node9900-attempt1` has
`SHA256SUMS` SHA-256
`022f4fbb7e2a91a634e83fcd375dce67367f17e781ab99c0ea4a3504b58b663f`.
The original full attempt stays INCOMPLETE regardless of a corrected case run.

## Support checks and corrected isolated case

A fresh fcstor003 attempt on `f01db616` passed all eleven commands: normal
`make -j16 all` and `make -j16 efsd`, the five recipe/candidate/qualification/
settings/documentation checks listed above, and the four focused harnesses in
native mode. The normal build took 30.15 seconds. No foreign workload was
observed; the maximum monitor gap was 15.005 seconds. This supplies the support
checks that the interrupted wrappers did not reach, as a separate attempt.
It does not replace either original full-suite record.

Three sequential isolated repetitions of `python3 tests/test_k36_recovery.py`
on node9900 passed in **20.314, 22.681 and 23.271 seconds**, all below the
original 35-second budget, each returning zero. The runner retained the default
900-second command timeout, used a fresh private TMPDIR per trial, timed from
before that directory's creation, and recorded all three outcomes. No median,
limit change or successful-only selection was used. The five original normal
binary hashes and exact source/index/HEAD were checked before and after every
trial. All 65 original sealed files were independently verified before and
after the repetitions and remained unchanged. No foreign workload or protected
identity failure was observed during these isolated trials.

Reproduce the isolated case on the exact normal build above, after admitting
the host and checking protected services, using three new private TMPDIRs.
Run `python3 tests/test_k36_recovery.py` sequentially once per directory, with
wall-clock timing that includes directory creation and a 900-second runner
timeout. Record every return code and elapsed time, requiring each to return
zero within 35 seconds; retain failures as well as passes. Verify source and
binary identities again afterward and remove only the trial directories.
The original 49.3-second full-run overrun and its unproven cause remain recorded.

The local metadata follow-up initially encountered sandbox refusals for `ps`
and loopback sockets. With those prerequisites available, the candidate-plan
54-test suite passed; the qualification driver then required Linux `/proc`,
which this macOS host lacks. Its temporary fake daemon was identified by exact
PID, start time and fixture path and stopped. The Linux qualification-driver
check passed in the separate support attempt. Local refusal/platform logs remain
under the parent `outputs/efficiency-wave156-followup*` directories.

## Review and integration disposition

Parent source review and an independent peer review found no remaining source
blocker. Review corrections added zero/duplicate/held-row and allocation-fallback
coverage for E1, exact assertion-oracle checks for E2's mutants, and sanitizer
flag/wrapper/timeout handling for the D1/D2 extracted-source harnesses. The
four source fixes, their regression and mutation controls, primary Linux full
suite, default/focused sanitizers, native focused/support checks and graph
validation are accepted for integration. No existing budget was raised.

The source-bound secondary full attempt remains INCOMPLETE, all wrapper
failures remain failures, and the earlier c59 sanitizer result remains tied to
its own runtime. The broader limits listed above stay open. Parent audits,
waiter classification and exact executed orchestration records are retained
outside Git; recovery bundles preserve the original four agent heads and their
baseline prerequisite `199f48cd0b28ff02355fcb9e4519aca3c6ee5676`.
The final documentation check first found the generated architecture snapshots
stale after the README status entry. `python3 docs/gen-architecture-full.py`
regenerated them; the corrected documentation gate passed. This was a
documentation-only correction.

The guarded fast-forward merged the reviewed changes into `devel` at
`a1898c463e0bc729b6b73d9fc81fd7a215b32388`, from accepted
`9265e51166bcd67aa04bcf7bab6a9a90f25641fa`. The merge receipt independently
fingerprints and confirms preservation of the canonical checkout's pre-existing
modified, deleted and untracked work. Runtime qualification remains bound to
`f01db61654a60542b88ac21a830b2907fb656647`; subsequent commits through this merge
changed only documentation, generated graphs and four candidate-plan rows.

## Cleanup disposition

All four finished agent clones were clean when removed; their original heads
remain in verified recovery bundles. Six local compressed-source/RPM transfer
copies were also removed after confirming both source commits exist in the
canonical repository. The three completed fcstor003 scratch trees were deleted
with `~/bin/edelete --force --delete` after source, manifest, process and mount
checks. No sealed run evidence was changed: all 723 files across the seven
accepted evidence directories still match their recorded SHA-256 manifests.

The separate receipt directory
`~/efs-artifacts/efficiency-20261128-PRUNED-fcstor003-1795933304953301110`
contains `PRUNED.json`; its `SHA256SUMS` has SHA-256
`faa990e36029891347de1f31f22aee715700c498b31530676dc5126cb0c0eb73`.
A verified local copy is under the external evidence root above. The parent
workspace retains `outputs/efficiency-coordination/PRUNED.txt` (SHA-256
`54b550503d46d390480beae764c1eef7daadebc806a84c6fb7b119cd412cfcd9`),
the exact cleanup plan/scripts, process observations and review receipts.

Remote cleanup completed on 2026-11-29 after the user explicitly approved the
listed paths. The original automatic-review rejection remains recorded; that
rejected command never ran. Fresh checks then admitted deletion of the two
fstor007 roots, the two node9900 roots and all six reproducible transfer files
listed in the original plan. Final checks independently confirm all seven
scratch roots and all six transfer files are absent. All 723 original evidence
files were verified again both remotely and in the retained local copies.

The new sealed receipts are under `~/efs-artifacts/`:

| Receipt directory | Deleted | SHA-256 of `SHA256SUMS` |
| --- | --- | --- |
| `efficiency-20261128-PRUNED-fstor007-1795940045036465821` | 2 scratch roots | `3dba32b661c2dcd9fc5264d770d3fc3a0273483ef48ac3681dc4321843500b84` |
| `efficiency-20261128-PRUNED-node9900-1795940119477934599` | 2 scratch roots | `d50860875bf9017d6d95ed4da462bfda57a1c12ce5887734ffd9293f6e999500` |
| `efficiency-20261128-PRUNED-bulk-1795940161907340204` | 6 transfer files | `86586633b5aea66c5c46b577177169b057bfceecc7f1dda784971085ab4ddb54` |

Local copies, the user approval, fresh audits and the final `PRUNED.txt` are in
`outputs/efficiency-cleanup-approved-20261129/` in the parent workspace.
The final `PRUNED.txt` SHA-256 is
`c761788dcd6ee2f4548d7a458c838176497e9a26b473b069a8a0b3151d3085fd`.

Cleanup scans found zero observed readable references to the owned roots.
The earlier unclassified fstor007 SSH controller was gone on the fresh check.
A new node9900 wave-158 SCREEN controller was identified by its exact PID,
start time, command, script hash and sole direct shell child, whose working
directory and script descriptor pointed to the separate wave-158 run. That
controller joined the narrow reviewed exceptions for the cleanup SSH ancestor,
verified systemd PAM helpers and pinned protected/separate-run SCREEN identities.
Some controller descriptors remained unreadable; this is an explicit visibility
limitation, not a claim of universal descriptor access. Unknown opacity and
positive references still blocked deletion. Node9900's protected processes and
mount matched their pinned baseline after deletion. No process was stopped.
Foreign work, shared dependencies, text evidence and its archives remain
untouched. Broader qualification limits and all original run verdicts remain
unchanged; this follow-up records disposal only.

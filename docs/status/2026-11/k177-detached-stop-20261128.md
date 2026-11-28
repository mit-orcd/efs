# K177: detached client discovery and teardown control (T6, 2026-11-28)

## Purpose and verdict

K177 concerns stop-tool/process behaviour, not a POSIX syscall change. A successful `write()` does not establish durability; the reproduction's `close()` reports `ENOSPC`. A lazy unmount detaches the pathname but does not imply that its daemon has exited. The defect is `client.sh stop` reporting success while that daemon remains alive.

Validation verdict: full TSan PASS on final source `408062027bf7a40923c188979877e21e8e6dbf6d`, using the validated private runtime correction; 76 entries, zero failures, 1377.177 s including build (1307 s test phase). Final-source full ASan/UBSan/LSan FAIL: one functional K109 assertion among 90 entries; no sanitizer report shown. Baseline K96 passes once and OOM-fails twice. Original full failures are preserved below; coordinator review/gates remain owed.

## Source and environment

Baseline: `56c751ff99f91c22cd50090c214b7b12043c5d7b`. Final review/tool/fixture source: `408062027bf7a40923c188979877e21e8e6dbf6d`; graph `3e6590a18c08c091d3a470b26048b685ac3f3353`. Initial product/tool source: `70b5dcfaaa8f2dc3d34b9f842a53e1a335f1e53b`; C teardown fix: `a7bc2aa7f8da5db4839e6969e2b783ade937913a` (earlier implementation commits `af6382e7d067c496c25515a7a2e978acc9a1a6d5` and `a8843d4a990ce89156027181f976a15997cbfefb`). Later commits contain evidence, graph and reproducer cleanup only.

Host efs3, Fedora Linux 6.14.0-63.fc42.aarch64, gcc 15.0.1, Python 3.13, 2 GiB RAM. Initial `/data1` available 18 GiB. Three private loopback TCP members, one foreground FUSE mount, buffered writes, member 3 quota 4 MiB. `TMPDIR=/data1/tmp`. The fixture disables packer reclamation with the existing `EFS_FAULT_PACK_MIN_AGE_MS=600000` fixture setting. Build IDs: baseline archive build reported `unknown`; its exact executable SHA256s are retained. The first branch build embeds `a8843d4a990c`; the final client/control build embeds `a7bc2aa7f8da` (unchanged server objects retain the first branch identity); the uninterrupted final suite used `EFS_GIT_ID=70b5dcfaaa8f`. Full binary hashes and build logs accompany the evidence. This is not the gcc 11/Python 3.9 coordinator gate.

## Reproduction and baseline

Build prerequisites: Linux FUSE, gcc, gdb, Python, `make -j8 all`, `make -j8 tests/faults/efsd`. Run:

```
TMPDIR=/data1/tmp python3 scripts/evidence/k177/detached.py /absolute/evidence/path
```

The script allocates unused loopback ports, creates three private stores, fills member 3 with fsynced 1 MiB files, then writes a 300000-byte unit whose close returns ENOSPC. It lazily unmounts, terminates exactly its three member PIDs, captures every client thread's stack, invokes normal and forced stop, observes natural exit for 90 seconds, and retires its own client with SIGTERM if necessary. It preserves text logs and removes its stores and owned endpoint/stop record. No sleep orders these events.

Baseline normal stop: rc 0 with client alive at 2.243 seconds after lazy detach. Forced stop: rc 0 with client alive at 2.425 seconds. Both printed `Not mounted`. The client still lived at 92.427 seconds and SIGTERM ended it with rc -15 in 0.014 seconds. This is an observation window, not proof that it can never exit naturally.

The main-thread stack was `efs_fuse_destroy -> efs_dcache_drain_pending -> dcache_flush_ino_pass -> dcache_fetch_merge_base -> efs_client_pull_chunks_range_absent -> efs_client_rpc_getchunks_fileid -> rpc_writer_retry_pause`. A background settle thread was retrying PUT-ticket settlement. These held code paths were not changed. The 60-second outer drain check cannot interrupt the in-flight RPC chain at the captured point.

SIGTERM at this stage has its default action: libfuse's signal handlers have already been removed. It terminates the process without completing flush/report/settle/revoke or writing a final verdict. Dirty data and unresolved publication state held only by that process are lost. The capture does not establish the exact final persisted contents of the refused unit; it does not demonstrate loss of a successfully fsynced file. The operator had already received ENOSPC.

## Change

The control server remains present through destroy. A synchronized detach transition waits for any outstanding control worker, while subsequent control requests receive BUSY without entering drain/resume/settings callbacks against freed state. Final socket removal occurs after session destroy. Once `/dev/fuse` closes, the retained endpoint is recognized only with a matching non-serving stop record and matching live process argv/starttime. The tool explicitly labels the process mounted or detached. No timeout, retry bound or sleep is added or increased.

Discovery falls back to inspectable live `efs-fuse` processes whose argv names the requested mount, with lexical canonicalization and PID starttime. This is a conservative refusal proof, never authority to signal. A matching owned stop record also identifies a zombie main thread with live sibling threads, when cwd/cmdline has disappeared. Foreign processes are filtered by uid; ambiguity or inspection errors fail closed. The stop script prints the retained PID and stop phase, refuses forced discard when the controller is unavailable but a process remains, and checks again before reporting success.

The deterministic Linux shell regression uses a pipe-held process with no endpoint: baseline exits 0 and fails the assertion; the branch must refuse both modes while that process remains. Existing ownership, zombie-thread, stop-record and shell-mock tests remain in the ordinary gate. The control C test checks socket retention and callback exclusion after detach, including FORCE and RESUME.

The first branch live run refused both modes (normal stop at 60.357 seconds, forced stop at 60.451 seconds), but then rejected its retained controller because `/dev/fuse` had already closed. That failure is preserved and motivated the final matching-teardown-record check. This client remained alive at 150.457 seconds and SIGTERM took 0.006 seconds.

Final live run on `a7bc2aa7f`: normal stop rc 1 with live PID at 60.361 seconds; forced stop rc 1 at 60.482 seconds. Both identify the client as detached in draining phase, step 1. It remained live at 150.486 seconds; SIGTERM rc -15 in 0.011 seconds. Whole reproduction: 166.51 seconds. Retaining the control endpoint fixes visibility and truthful refusal; it does not impose a new bound on held RPC/drain work.

## Initial efs3 validation and limitations

Targeted checks PASS: full build, final Linux process/ownership regression (14.534 s), shell stop mocks, direct control C test with `-Wall -Wextra -Werror`, and that C test under TSan and ASan/UBSan. Modified Python parses with Python 3.9 grammar; the actual Python 3.9/gcc 11 coordinator gate remains owed. Final `make test` PASS (510.057 s), recipe test PASS (0.502 s), candidate-driver tests PASS (52 cases, 8.359 s), settings check PASS (0.017 s). `make docs-check` PASS in the isolated Git clone; the VM archive attempt failed because `git ls-files` had no repository. Full ASan/UBSan/LSan PASS: 90 entries, zero failures, 1281.798 s including build (1070 s test phase). The corrected-runtime full TSan run also fails: K96 has one failed copy among 24 concurrent benchmark copies, with one worker returning `rc=-13`; its entry takes 115 s. This output contains no TSan race report. Full suite: 76 entries, one failure, 1292.118 s. An isolated repeat on the same binaries passes (136.154 s); the full-suite failure remains the gate verdict.

Final graph rebuild and code-graph tests PASS. Coverage limits remain visible: parser warning in `include/efs/protocol.h`, 100 files with no extracted symbols, and 3654 unresolved calls. No inferred edge is offered as runtime proof.

The original first live attempt could not start because the fault-enabled fixture daemon had not yet been built; its log is preserved. The first branch runner used an unavailable `/usr/bin/time` and did not run the commands; the measured Python runner supersedes it without treating that attempt as a pass. A Mac sandbox run of candidate tests failed with 32 `ps` PermissionErrors. An initial graph rebuild refused publication because comments changed during extraction; graph inputs are frozen for the final rebuild. The first broad gate was retired after its current nested target completed so that the zombie-leader correction could receive an uninterrupted final gate. No PASS is claimed for the superseded gate. All original failures are retained or described explicitly.

## Initial efs3 required-check table

| Command | Host | Exit | Seconds |
| --- | --- | ---: | ---: |
| `make -j8 all` | efs3 | 0 | 42.741 |
| `make -j8 efsd` | efs3 | 0 | 0.033 |
| `make test` | efs3 | 0 | 510.057 |
| `python3 tests/test_make_test_recipe.py` | efs3 | 0 | 0.502 |
| `python3 tests/test_candidate_run.py` | efs3 | 0 | 8.359 |
| `python3 scripts/gen_settings.py --check` | efs3 | 0 | 0.017 |
| `sh scripts/rebuild-code-graph.sh` | Mac clone | 0 | not timed |
| `python3 tests/test_code_graph.py` | Mac clone | 0 | 109.313 |
| `make docs-check` | Mac clone | 0 | see final hand-back timing |
| `bash tests/sanitizer_check.sh tsan` (stock runtime) | efs3 | 1 | 697.692 |
| `bash tests/sanitizer_check.sh tsan` (private runtime; same sanitized build) | efs3 | 1 | 1292.118 |
| `bash tests/sanitizer_check.sh asan` | efs3 | 0 | 1281.798 |

## Proposed coordinator changes

Keep coordinator-owned files untouched. Proposed K177 fields and candidate plan line are in the hand-back. User review and the coordinator's gcc 11/Python 3.9 gate and merge remain outstanding.

## Sanitizer runtime investigation

The stock full TSan run failed: 76 entries, 45 failures, 697.692 s including build. A debugger captured SIGILL at libc `__sigsetjmp`'s BTI entry, reached through TSan's condition-wait interceptor. An independent, sleep-free condition-variable probe also exits 132 with stock libtsan. This matches [LLVM issue 238305](https://github.com/llvm/llvm-project/issues/238305).

A private copy changes only the register fields of the four setjmp-family tail-jump sequences from x1/x2 to x16, as described in that issue. BTI properties and race instrumentation remain enabled; the system library is untouched. The same condition-variable probe exits 0 with this copy, and an intentional race exits 66 with a TSan data-race report. Original library SHA256: `491ca1dbc7ce008e34ffd7c4b30a2d766740192dbabf629d294fcead2ca03038`; private copy: `dc27c77ae3d3c2b5d0d8a9a557daebd0609420369221a43b92735aedc8e17cc1`. The guarded patch procedure, probe sources, instruction audit and reports are retained with the external evidence. A corrected runtime can be recreated from the upstream procedure; no private captured store is needed.

The stock run's final blocked-stderr entry was interrupted with SIGINT only after the runtime defect was established; its cleanup error remains in the failed log. The complete suite is rerun using the same sanitized binaries, with `LD_LIBRARY_PATH=/data1/tmp/t6-tsan-runtime` and `EFS_SAN_BUILD=/data1/tmp/t6-tsan/build`. No test timeout is increased, no entry is filtered, and no race report is suppressed. This is a qualified runtime configuration, not a claim that stock efs3 TSan passed. The coordinator's normal gcc 11/Python 3.9 gate remains owed.

## Historical efs3 TSan failure

The corrected-runtime K96 failure is a functional assertion: copy 11 exits 1 after 104.6 s; one worker reports 1572864 bytes and rc -13. The test uses three production daemons and 24 concurrent four-worker benchmark copies, with group leaders placed on separate nodes. It does not invoke FUSE or the stop tool. This separates the observed assertion from the changed stop/teardown path, but does not establish whether the cause is host pressure or an independent product defect. Its original log and daemon diagnostics are preserved. No timeout or fixture is changed. The isolated repeat passes: 24 copies, zero failed workers, 136.154 s. This does not erase the full-suite failure.

## Cleanup

All T6 live test processes and FUSE mounts were gone before cleanup. Removed `/home/admin/build/t6`, `/data1/tmp/t6-tsan`, `/data1/tmp/t6-asan`, `/data1/tmp/t6-tsan-runtime`, the enumerated new fixture directories/payloads and the verified dead baseline PID 5457 stop record. Preserved preexisting host files and `/home/admin/build/tmp`. The exclusive efs3 lock is released. Bulk build trees, runtime stores, generated payloads and private runtime binaries were pruned; text diagnostics, probes, patch procedure, hashes and result tables remain. `PRUNED.txt` and `linux/cleanup-final.log` record this.

## External evidence

`/Users/mike/efs-artifacts/agent-T6-20261128/` contains the original and final logs, thread dumps, build/source/runtime identities, command result tables and `SHA256SUMS`. Baseline live log SHA256: `ab18dc7c307fe19a2617313b419641aeb955d1c20b793017ee0bd9b1e275c1e6`; final live log: `1630b2e02086c6199b1255864bf335ecae6919819b290edfa6754973f34ed2b3`. The final manifest hash is in the hand-back.

## Review follow-up

The normal/forced stop timestamps 60.361/60.482 s are elapsed since lazy unmount, not individual command durations. Forced stop finished approximately 0.12 s after normal stop. Concurrent efs-fuse stop/resume helpers may match argv discovery and cause a conservative ambiguous refusal; no signal is sent. During teardown settings --mount reports no mounted client answers, and remounting the same path is refused while the old client remains in destroy.

## K96 follow-up on efs1 (2026-11-28)

Review fixes address force-refusal messaging, stale/final stop records and a disappearing UID read. Detached requests no longer set the requested flag. The zombie-leader fixture now remains in revoking until its final thread publishes done. These fixes pass Linux process, shell and strict C control regressions.

The original-size K96 fixture fails in the complete efs1 TSan gate: 76 entries, one failure, 1383 s. Node 1 dies by SIGKILL; the kernel journal explicitly records global OOM killing PID 686937. A post-failure sample has 280 MiB available memory and 859 MiB swap used, with multiple benchmark clients around 100 MiB RSS each. One leaked benchmark child is identified and retired with pidfd; the exact identity and kernel log are preserved. This establishes OOM for this run. The earlier efs3 one-worker BUSY failure remains a separate preserved observation, without equivalent kernel proof.

The fixture now writes 1 MiB instead of 8 MiB per worker. It retains 24 concurrent benchmark processes, four workers per process, 64 KiB fragments, split group leaders, zero failed copies and zero BUSY workers. Each worker still sends sixteen fragments, for 1536 total fragment requests. Aggregate data is 96 MiB rather than 768 MiB. No timeout, retry bound, slot limit, concurrency or held product code is changed. Three trials on the same sanitized binaries pass in 24.477, 22.595 and 22.979 s. These are targeted results, not a passing full gate. The fresh complete TSan gate on `408062027bf7a40923c188979877e21e8e6dbf6d` passes: 76 entries, zero failures, 1377.177 s including build. K96 itself passes in 22 s (24 copies, zero failed copies, zero BUSY workers). Baseline product with the same bounded fixture follows after final ASan. The fresh ordinary gate passes in 524.347 s, as do focused regressions, recipe, candidate and settings checks. All earlier failures remain historical evidence, not the current full-gate verdict.

Baseline-product comparison uses commit `56c751ff99f91c22cd50090c214b7b12043c5d7b` plus only the bounded K96 test fixture. It passes once (130.211 s including a 105 s build), then fails twice (36.392 and 38.163 s), both with kernel-confirmed OOM kills. The smaller fixture reduces payload, but does not guarantee that a 2 GiB host can run the sanitized workload reliably. It is not claimed to eliminate all K96 intermittency. The final branch's complete TSan pass is retained as measured, alongside these baseline capacity failures. No historical failure is replaced by a targeted pass.

Final branch full ASan/UBSan/LSan: 90 entries, one functional K109 failure, 1307.081 s including build (1043 s test phase). One-stalled-member runs pass; the two-stalled-member run fails closed with rc -15 at revoke finish after 27.6 s, while the test expects storage-fence. No sanitizer report is shown. The same-binary isolated repeat passes in 441.303 s; it does not replace the failed full gate. Focused control-header tests pass under both sanitizers (1.007/0.891 s); the extended shell regression fails on the pre-review shell at the new no-resume assertion and passes on final source.

## Final efs1 check table and cleanup

| Command | Host | Exit | Seconds |
| --- | --- | ---: | ---: |
| `make -j8 all` | efs1 | 0 | 42.981 |
| `make -j8 efsd` | efs1 | 0 | 0.019 |
| `python3 tests/test_client_processes.py` | efs1 | 0 | 14.354 |
| `python3 tests/test_client_stop.py` | efs1 | 0 | 0.527 |
| `gcc -O2 -g -Wall -Wextra -Werror -D_GNU_SOURCE -Iinclude -Isrc/client -pthread tests/test_stop_control.c -o ../control-test && ../control-test` | efs1 | 0 | 0.741 |
| `make test` | efs1 | 0 | 524.347 |
| `python3 tests/test_make_test_recipe.py` | efs1 | 0 | 0.515 |
| `python3 tests/test_candidate_run.py` | efs1 | 0 | 8.586 |
| `python3 scripts/gen_settings.py --check` | efs1 | 0 | 0.014 |
| `LD_LIBRARY_PATH=/data1/tmp/t6-tsan-runtime EFS_SAN_LOGDIR=$HOME/build/t6/evidence/tsan bash tests/sanitizer_check.sh tsan` | efs1 | 0 | 1377.177 |
| `EFS_SAN_LOGDIR=$HOME/build/t6/evidence/asan bash tests/sanitizer_check.sh asan` | efs1 | 1 | 1307.081 |

The final full TSan pass uses the same guarded private runtime correction described above. No new race suppression or gate selection is used in the full run. Full ASan is FAIL despite the isolated K109 pass; coordinator review and gcc 11.5/Python 3.9 gates remain owed.

All efs1-owned directories are removed: `/home/admin/build/t6`, `/data1/tmp/t6-tsan-runtime`, and the 40 enumerated new fixture/payload entries. All 15 preexisting TMP entries are preserved. No live EFS/test/benchmark processes or FUSE mounts remained before removal. The lock is released. `efs1-review/cleanup-final.log` and `cleanup-plan.json` record the exact scope. Build trees, private runtime binaries, copied stores and generated payloads are pruned; source/runtime identities, kernel OOM records, logs, results, probes and patch procedure remain in the external evidence. The final manifest hash and branch head are in the consolidated hand-back.

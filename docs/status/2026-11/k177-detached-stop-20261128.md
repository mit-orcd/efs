# K177: detached client discovery and teardown control (T6, 2026-11-28)

## Rework after the wave 147 gate (2026-11-28)

Row K177. Verdict on nuc: the window is closed and every stop test run once PASSes on `d7b87d25a` (wave 149 merged). The loaded run, on `71d361300` and not repeated after wave 149, eight jobs with 300 s per command, FAIL (3 of 5 rounds 7 of 7; in 2 rounds K109 ran past 300 s) with no refusal in any round; the form with eight commands started all at once also FAILs under 300 s (on `4f876e11e`). The gcc 11.5 / Python 3.9 gate, TSan and ASan are NOTRUN.

### What failed

The coordinator's `make test` with `f295b423c` merged (node9900 and fstor007, gcc 11.5, Python 3.9, 8 tests at once) failed ordinary stops of healthy mounts: `ERROR: PID <n> (efs-fuse) holds the control endpoint of <mount> without a FUSE connection; refusing`, exit 1. Seven tests failed this way across the two hosts; none fail on devel. The line itself is in the logs of `test_bench_published`, `test_stop_progress` (both hosts), `test_k157_stop_lock` and `posix_expiry`. The `test_k54_member2_unmount` and `test_k109_stalled_member_unmount` logs show a stop that exits 1 while its client exits 0, and `test_pump_logging` shows only a failed stop before its 900 s limit.

### Cause

After the unmount the client publishes stop record `detached`, closes `/dev/fuse`, flushes, settles and revokes while it still holds the control socket, then closes the socket, writes the final record and exits (`efs_fuse_main_mt`, `efs_stop_exit`), so the record was never late. `retire` listed the holder's descriptors once and then walked `/proc` again to confirm it: a client that finished in between was not found again, and the old list (socket held, no `/dev/fuse`) became the refusal, which in every log with the line comes from `retire`'s first look (`Unmounting` with no `Awaiting drained` after it). The window needs the client still in teardown when the tool arrives and gone before the second look ends, so it depends on how those two durations fall against each other. Why the loaded gate hosts hit it in seven tests and the quiet VM never did was not measured; the likely reason is that member `fsync`s stretch the teardown and a busier process table stretches the walk, but on nuc the rate swung widely between runs and an added disk writer did not raise it.

### Change

`controller()` in `scripts/client_processes.py` judges a holder without `/dev/fuse` by what it reads after the descriptor list:

| Read after the list | Answer |
| --- | --- |
| process gone | no client; `retire` reads the final record |
| stop record other than `serving` | client on its way out; `retire` waits for its exit |
| endpoint closed | the closed-endpoint rule, as before |
| alive, endpoint still held, record `serving` or none, or not `efs-fuse` | refused, as before |

The second `/proc` walk is no longer part of this decision. The client is unchanged: `efs_stop_detach()` already publishes `detached` under the control lock before `fuse_session_unmount()` closes `/dev/fuse`. If the record cannot be written, it stays `serving` and the stop refuses. A detached client that is stuck is still told apart by its `BUSY` answer to the stop request: both stops exit 1 with PID and state. No sleep, retry or time limit was added or changed. A concurrent `efs-fuse --stop`/`--resume` helper can no longer make this decision ambiguous; it still can once the endpoint is closed.

### Tests

`tests/test_k177_stop_window.py` (new, `make test-long`, Linux) runs the real `client.sh` and tool against a stand-in daemon that stops between closing `/dev/fuse` and removing its socket until a FIFO cue lets it go; its exit is awaited on a pidfd. Three cases: the client leaves once the tool is waiting (exit 0, `Unmounted`); it leaves right after the tool listed its descriptors (same); it is lazily detached and never leaves (both stops exit 1 with PID and state, force says it cannot discard). On `f295b423c` the first case passes and the second fails with the gate's message. A plain hold therefore does not reproduce the defect; the second case does. `tests/test_client_processes.py` gains the case where the endpoint closes and the record goes after the list.

### Runs

Three commits were tested, each built from `git archive` on nuc: `d7b87d25a` (devel `af91becf4`, wave 149 merged; the single run only), before it `71d361300` (devel `595b1266d`, wave 148) and `4f876e11e` (devel `e05447ac8`). Across the three, `scripts/client.sh`, `scripts/client_processes.py`, `src/client/stop_control.h`, `src/client/efs_fuse/main.c` and the stop tests are identical; waves 148 and 149 changed client write, flush and wait code that also runs in teardown, hence the reruns. nuc: Rocky Linux 10, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, libfuse 3.16.2, 8 CPUs, 30 GiB, `/home` on NVMe, loopback TCP, default direct/buffered settings of each test. Binary SHA256 prefixes (full lists with the raw logs), `efs-fuse` / `efsd`: `d7b87d25a` `4bb75bb17df6` / `576611577168`; `71d361300` `c3e6cb670de1` / `3a59699670c5`; `4f876e11e` `69ba2fd417f3` / `9a2e6e66bbff`; old-tool tree `fae63d7eb5c1` / `215cfbf13ae4`.

```
bash scripts/evidence/k177/rework.sh single
BIG_WRITERS=2 bash scripts/evidence/k177/rework.sh load 5
bash scripts/evidence/k177/rework.sh load 5
SYNC_WRITERS=0 bash scripts/evidence/k177/rework.sh load 1
bash scripts/evidence/k177/rework.sh gate 5
SYNC_WRITERS=0 BIG_WRITERS=1 bash scripts/evidence/k177/rework.sh gate 5
LIMIT=900 bash scripts/evidence/k177/rework.sh gate 5
# many ordinary stops; OLD and NEW are built throwaway trees (the tool is instrumented in place)
python3 scripts/evidence/k177/stops.py OLD 100 0
bash scripts/evidence/k177/rework.sh beside python3 scripts/evidence/k177/stops.py OLD 100 0
python3 scripts/evidence/k177/stops.py NEW 100 0
bash scripts/evidence/k177/rework.sh beside python3 scripts/evidence/k177/stops.py NEW 150 0
```

Prerequisites: Linux with FUSE, gcc, Python 3, `screen` for the long modes. `rework.sh` puts logs, `TMPDIR` and load files in the parent of the tree (`WORK` overrides); remove that directory when done. The load is `dd` writers on the file system that holds the test stores: `SYNC_WRITERS` (default 1) write 4 KiB `O_DSYNC` records, `BIG_WRITERS` (default 0) write 1 GiB `O_DIRECT` files with `fdatasync`, both until the round ends. `load` adds a second `test_stop_progress` as the eighth test. The `single` run and the first two `load` variants ran earlier forms of the script with the same commands and limits.

The new test against the old tool (stop tool of `f295b423c`): first case PASS, second case FAIL with the gate's message, exit 1. With the stop tool of the head: three cases PASS.

Commit `d7b87d25a`:

| Run (nuc) | Result |
| --- | --- |
| `rework.sh single` | 14 commands, all exit 0: `make -j8` 50 s, fault server 20 s; `test_stop_progress` 52 s, `test_k54_member2_unmount` 10 s, `test_bench_published` 8 s, `test_k157_stop_lock` 14 s, `test_k109_stalled_member_unmount` 124 s, `posix_expiry --private` 124 s, `test_pump_logging` 89 s; `test_client_processes` 14 s, `test_client_stop` 1 s, `test_k177_stop_window` 1 s; `make test-stop-control` 77 s; `detached.py` 162 s |
| `detached.py` in that run | both stops exit 1 about 60 s after the lazy unmount, with PID, `detached`, phase `draining`; force says it cannot discard; client alive at 150 s, ended by its own SIGTERM (rc -15) |

Commit `71d361300`:

| Run (nuc) | Result |
| --- | --- |
| `rework.sh single` | 14 commands, all exit 0: `make -j8` 54 s, fault server 22 s; `test_stop_progress` 52 s, `test_k54_member2_unmount` 9 s, `test_bench_published` 6 s, `test_k157_stop_lock` 14 s, `test_k109_stalled_member_unmount` 124 s, `posix_expiry --private` 127 s, `test_pump_logging` 90 s; `test_client_processes` 14 s, `test_client_stop` 1 s, `test_k177_stop_window` 1 s; `make test-stop-control` (builds `tests/test_stop_control` as the Makefile does) 63 s; `detached.py` 162 s |
| `detached.py` in that run | both stops exit 1 about 60 s after the lazy unmount, with PID, `detached`, phase `draining`; force says it cannot discard; client alive at 150 s, ended by its own SIGTERM (rc -15) |
| `rework.sh gate 5`, one `O_DSYNC` writer, 300 s per command | rounds 1, 4 and 5: 7 of 7 PASS; rounds 2 and 3: K109 killed at 300 s, the other six PASS; 0 refusals; rounds took 363 to 540 s; disk 98 to 99 % busy, 4 to 7 MiB/s. K109 149 s to over 300 s, `test_stop_progress` 168 to 232 s, `posix_expiry` 141 to 217 s, `test_pump_logging` 88 to 97 s, the other three under 17 s |

The refusal count of a `gate` round reads the logs of failed commands only; the `load` logs and the `stops.py` runs below count every stop they saw.

Earlier runs:

| Run (nuc) | Result |
| --- | --- |
| `rework.sh single` on `4f876e11e` | 14 commands, all exit 0: `make -j8` 51 s, fault server 21 s; `test_stop_progress` 55 s, `test_k54_member2_unmount` 11 s, `test_bench_published` 6 s, `test_k157_stop_lock` 13 s, `test_k109_stalled_member_unmount` 125 s, `posix_expiry --private` 125 s, `test_pump_logging` 91 s; `test_client_processes` 14 s, `test_client_stop` 1 s, `test_k177_stop_window` 1 s; `make test-stop-control` (builds `tests/test_stop_control` as the Makefile does) 71 s; `detached.py` 161 s |
| `detached.py` in that run | both stops exit 1, PID and `detached`, phase `draining`; force says it cannot discard; client alive at 150 s, ended by its own SIGTERM |
| `rework.sh single` on `53be683ac` (before devel was merged) | 14 commands, all exit 0 |
| `LIMIT=900 rework.sh gate 5` on `4f876e11e`, one `O_DSYNC` writer (two K109 commands ran past the 300 s rule for nuc) | 5 of 5 rounds 7 of 7 PASS, 0 refusals; rounds took 366 to 496 s; disk 98 % busy, 4 to 7 MiB/s. K109 147 to 305 s (over 300 s in rounds 3 and 4: 303.5 and 304.5), `posix_expiry` 137 to 217 s, `test_stop_progress` 167 to 210 s, `test_pump_logging` 86 to 99 s, `test_k157_stop_lock` 14 to 16 s, `test_k54_member2_unmount` 10 to 14 s, `test_bench_published` 9 to 10 s |
| first instrumented loop, old tool, quiet, 8 mounts | 1 refusal in 572 ordinary stops (record `done` rc 0, process gone, socket closed at the moment of the refusal); with 30 extra processes of 900 descriptors each, 0 in 316 |
| `stops.py`, old tool, quiet | 40 refusals in 414 stops (the loop ends at 40) |
| `stops.py`, old tool, beside one `O_DSYNC` writer | 40 refusals in 754 stops |
| `stops.py`, `4f876e11e`, quiet, 100 s | 0 refusals in 1337 stops; 1310 found the client already without `/dev/fuse` |
| `stops.py`, `4f876e11e`, beside one `O_DSYNC` writer, 150 s | 0 refusals in 1543 stops; 1540 found it so |

The old-tool tree held binaries of `3f6fe1067` (client and server sources of the stop path identical) with the stop tool of `f295b423c`.

Loaded attempts that did not finish inside their limits, all on `4f876e11e`, **no refusal in any of them**:

| Schedule | Own load | Limit per command | Rounds | Over the limit or failed on their own checks |
| --- | --- | --- | --- | --- |
| seven plus a second `test_stop_progress`, all at once (`load`) | two direct writers and one `O_DSYNC` writer; 218 to 249 MiB/s, disk 99 % busy | 300 s | 2 and part of a third | both `test_stop_progress` and K109 over; `test_pump_logging` made fewer than its 20 required writes; `posix_expiry` failed on its timing (a file expired before the test used it) |
| same | one `O_DSYNC` writer; 99 % busy | 300 s | 1 and part of a second | `test_stop_progress` twice, K109 and `posix_expiry` over; in round 2 `test_pump_logging` failed its write count |
| same | none; the tests alone keep the disk 88 % busy | 300 s | 1 | the same four over |
| `gate` | one `O_DSYNC` writer | 300 s | 3 and part of a fourth | rounds 1 and 3 passed 7 of 7; round 2: K109 over (it took 149 s, over 300 s and 299 s in the three rounds) |
| `gate` | one direct writer; 155 MiB/s | 300 s | 1 and part of a second | `test_stop_progress` and K109 over |

So eight at once beside a disk load with every command under 300 s was not met on nuc: these tests do not share its synchronous write rate. The `gate` rounds use the gate runner's own scheduling at 8 jobs (`scripts/make_test_summary.sh`: pool slots from `tests/budgets.tsv`, `test_stop_progress` and `test_bench_published` alone). K109 under this load took about 150 s in a first round and 285 to more than 300 s in later ones; it was not timed on devel under the same load, so whether this branch slows it is not measured (alone it took 124 to 125 s).

Not run: `make test` as a whole, a gcc 11 / Python 3.9 host (changed and new Python parses with the 3.9 grammar), TSan, ASan. The full ASan K109 result below was not repeated.

Raw logs: `/Users/mike/efs-artifacts/k177-rework-20261128/` with `SHA256SUMS` (manifest SHA256 `1a682e93cf22d2548215d735525d2260196910305b0ce67e03db1f6b94627f98`).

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

The control server remains present through destroy. A synchronized detach transition waits for any outstanding control worker, while subsequent control requests receive BUSY without entering drain/resume/settings callbacks against freed state. Final socket removal occurs after session destroy. Once `/dev/fuse` closes, the retained endpoint is recognized by its holder's non-serving stop record (see the rework above; `f295b423c` also required a second process-table match). The tool explicitly labels the process mounted or detached. No timeout, retry bound or sleep is added or increased.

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

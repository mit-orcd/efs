# Metadata database • Astra • 29 December 2026

## 1. Preparation

Branch `astra/meta-102`. Fast-forwarded 95be64e1d2 to Fable’s wording at 5ce165c91c6ba81645462eaff377bf35d7b87570. Merged local devel 0f2b0e4f9e02ba577ed370d4d4b18d57ceca4553 into this branch at 6adc146a2dda5b3f1fc4d6ae1569457f3e96e752. No conflict in code or moved files. The release guide was outside the stated rule. I took the current guide from devel to match the release. At the merge the source, headers, Makefile and tests match the wording commit.

One run each on shared fstor007, no mount, no live servers. The first build finished before building any client or full server. The two checker builds ran separately. The checks below do not cover the full release suite.

| Check | Result |
|---|---|
| `make -j8 test-meta-only` | PASS, 11 units, no libefs.a or efs-fuse |
| `make -j8 efsd-meta` | PASS |
| `tests/test_d173_identity` | PASS |
| `tests/test_d173_wire` | PASS |
| `tests/test_d173_data_gate` | PASS |
| `tests/test_d173_delegation` | PASS |
| `tests/test_d173_discovery_mode` | PASS |
| `tests/test_d173_hello` | PASS |
| `tests/test_store_gc` | PASS |
| `tests/test_reclaim` | PASS |
| `tests/test_store_overwrite` | PASS |
| `tests/test_ba_delete_accounting` | PASS |
| `tests/test_heartbeat_shutdown.py` | PASS |
| `tests/test_storage_root_inventory.py` | PASS |
| `tests/live/d173_boundary.py` | PASS |
| `tests/live/d173_salt_retry.py` | PASS |
| address and undefined behaviour checker, `heartbeat_shutdown` | PASS |
| address and undefined behaviour checker, `d173_boundary` | PASS |
| address and undefined behaviour checker, `d173_store_gc` | PASS |
| address and undefined behaviour checker, `d173_data_gate` | PASS |
| address and undefined behaviour checker, `d173_status` | PASS |
| address and undefined behaviour checker, `d173_inspect` | PASS |
| address and undefined behaviour checker, `d173_salt` | PASS |
| thread checker, `heartbeat_shutdown` | PASS |
| thread checker, `d173_boundary` | PASS |
| thread checker, `d173_store_gc` | PASS |
| thread checker, `d173_data_gate` | PASS |
| thread checker, `d173_status` | PASS |
| thread checker, `d173_inspect` | PASS |
| thread checker, `d173_salt` | PASS |

### Repeat

Use the tracker reservation for the stated activity. Send the commit once with `EFS_SRC_HOST=fstor007 /Users/mike/git/efs/.claude/coord-scripts/send-src.sh <commit>`. Use a fresh dated astra102 directory on the designated local disk per run. Each directory below contains the exact `run.sh` to run from that directory in a screen as the login user, with empty src, tmp and stores subdirectories. The script checks the staged tree, extracts it into src, sets EFS_TRANSPORT=tcp, EFS_STORE_ROOT, EFS_TEST_KEEP_WORK=1 and TMPDIR and records the command result in run.log. For a new commit use its own ref and tree. Check free ports with `ss -ltn` before any live run.

For prep2 inside src, with the log paths relative to that directory

```sh
make -j8 test-meta-only >../units.log 2>&1
tail -1 ../units.log
test ! -f libefs.a && test ! -e efs-fuse
make -j8 efsd-meta >../server.log 2>&1
echo 'efsd-meta built'
make -j8 efsd efs-mgmt efs-bench efs-meta-inspect tests/test_store_gc tests/test_reclaim tests/test_store_overwrite tests/test_ba_delete_accounting >../full.log 2>&1
for check in tests/test_d173_identity tests/test_d173_wire tests/test_d173_data_gate tests/test_d173_delegation tests/test_d173_discovery_mode tests/test_d173_hello tests/test_store_gc tests/test_reclaim tests/test_store_overwrite tests/test_ba_delete_accounting tests/test_heartbeat_shutdown.py tests/test_storage_root_inventory.py tests/live/d173_boundary.py tests/live/d173_salt_retry.py; do
log="../$(basename "$check").log"
case "$check" in
*.py) python3 -B "$check" >"$log" 2>&1 ;;
*) "./$check" >"$log" 2>&1 ;;
esac
if grep -Eiq '^(SKIP|NOTRUN)' "$log"; then echo "NOTRUN $check";exit 77; fi
echo "PASS $check"
done
```

For asanprep and tsanprep respectively, use a separate build per checker. Set the lock path to the new prep2 directory when repeating.

```sh
exec 9>/data1/efs/runs/astra102-prep2-20261229/checker.lock
flock -w 1800 9
export CC=gcc EFS_SAN_JOBS=4 EFS_SAN_RUN_JOBS=1 EFS_SAN_TIMEOUT=180 EFS_SAN_ONLY='heartbeat_shutdown d173_boundary d173_store_gc d173_data_gate d173_status d173_inspect d173_salt' EFS_SAN_LOGDIR="$run/asan" EFS_SAN_BUILD="$PWD"
make -s -j8 CC=gcc EXTRA_DEFS='-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic' LDFLAGS='-lpthread -lm -ldl -libverbs -fsanitize=address,undefined' efsd efs-fuse efsd-meta tests/test_store_gc tests/test_d173_data_gate >../compile.log 2>&1
flock -u 9
bash tests/sanitizer_check.sh asan
```

```sh
exec 9>/data1/efs/runs/astra102-prep2-20261229/checker.lock
flock -w 1800 9
export CC=gcc EFS_SAN_JOBS=4 EFS_SAN_RUN_JOBS=1 EFS_SAN_TIMEOUT=180 EFS_SAN_ONLY='heartbeat_shutdown d173_boundary d173_store_gc d173_data_gate d173_status d173_inspect d173_salt' EFS_SAN_LOGDIR="$run/tsan" EFS_SAN_BUILD="$PWD"
make -s -j8 CC=gcc EXTRA_DEFS='-fsanitize=thread' LDFLAGS='-lpthread -lm -ldl -libverbs -fsanitize=thread' efsd efs-fuse efsd-meta tests/test_store_gc tests/test_d173_data_gate >../compile.log 2>&1
flock -u 9
bash tests/sanitizer_check.sh tsan
```

<details>
<summary>All 79 merge conflicts and resolutions</summary>

| Path | Resolution |
|---|---|
| `docs/status/2026-12/alpha-1.0.2-plan-20261224.md` | devel, current status |
| `docs/status/alpha-1.0-2plus1-checklist.md` | devel, current status |
| `docs/status/decisions.md` | devel, current status |
| `docs/status/k/K121.md` | devel, current status |
| `docs/status/k/K265.md` | devel, current status |
| `docs/status/k/K279.md` | devel, current status |
| `docs/status/k/K360.md` | devel, current status |
| `docs/status/k/K389.md` | devel, current status |
| `docs/status/k/K395.md` | devel, current status |
| `docs/status/k/K401.md` | devel, current status |
| `docs/status/k/K424.md` | devel, current status |
| `docs/status/k/K452.md` | devel, current status |
| `docs/status/k/K463.md` | devel, current status |
| `docs/status/k/K490.md` | devel, current status |
| `docs/status/k/K507.md` | devel, current status |
| `docs/status/k/K510.md` | devel, current status |
| `docs/status/k/K522.md` | devel, current status |
| `docs/status/k/K531.md` | devel, current status |
| `docs/status/k/K535.md` | devel, current status |
| `docs/status/k/K536.md` | devel, current status |
| `docs/status/k/K541.md` | devel, current status |
| `docs/status/k/K543.md` | devel, current status |
| `docs/status/k/K545.md` | devel, current status |
| `docs/status/k/K546.md` | devel, current status |
| `docs/status/k/K547.md` | devel, current status |
| `docs/status/k/K550.md` | devel, current status |
| `docs/status/k/K554.md` | devel, current status |
| `docs/status/k/K567.md` | devel, current status |
| `docs/status/k/K570.md` | devel, current status |
| `docs/status/k/K571.md` | devel, current status |
| `docs/status/k/K572.md` | devel, current status |
| `docs/status/k/K573.md` | devel, current status |
| `docs/status/k/K574.md` | devel, current status |
| `docs/status/k/K575.md` | devel, current status |
| `docs/status/k/K576.md` | devel, current status |
| `docs/status/k/K577.md` | devel, current status |
| `docs/status/k/K578.md` | devel, current status |
| `docs/status/k/K579.md` | devel, current status |
| `docs/status/k/K580.md` | devel, current status |
| `docs/status/k/K581.md` | devel, current status |
| `docs/status/k/K582.md` | devel, current status |
| `docs/status/k/K583.md` | devel, current status |
| `docs/status/k/K584.md` | devel, current status |
| `docs/status/k/K585.md` | devel, current status |
| `docs/status/k/K586.md` | devel, current status |
| `docs/status/k/K587.md` | devel, current status |
| `docs/status/k/K588.md` | devel, current status |
| `docs/status/k/K589.md` | devel, current status |
| `docs/status/k/K590.md` | devel, current status |
| `docs/status/k/K591.md` | devel, current status |
| `docs/status/k/K592.md` | devel, current status |
| `docs/status/k/K593.md` | devel, current status |
| `docs/status/k/K594.md` | devel, current status |
| `docs/status/k/K595.md` | devel, current status |
| `docs/status/k/K596.md` | devel, current status |
| `docs/status/k/K598.md` | devel, current status |
| `docs/status/k/K599.md` | devel, current status |
| `docs/status/k/K601.md` | devel, current status |
| `docs/status/k/K602.md` | devel, current status |
| `docs/status/k/K603.md` | devel, current status |
| `docs/status/k/K605.md` | devel, current status |
| `docs/status/k/K606.md` | devel, current status |
| `docs/status/k/K607.md` | devel, current status |
| `docs/status/k/K608.md` | devel, current status |
| `docs/status/k/K610.md` | devel, current status |
| `docs/status/k/K611.md` | devel, current status |
| `docs/status/k/K612.md` | devel, current status |
| `docs/status/k/K614.md` | devel, current status |
| `docs/status/k/K615.md` | devel, current status |
| `docs/status/k/K616.md` | devel, current status |
| `docs/status/k/K617.md` | devel, current status |
| `docs/status/k/K618.md` | devel, current status |
| `docs/status/k/K619.md` | devel, current status |
| `docs/status/k/K620.md` | devel, current status |
| `docs/status/k/K621.md` | devel, current status |
| `docs/status/k/K622.md` | devel, current status |
| `docs/status/k/K623.md` | devel, current status |
| `docs/status/release-roadmap.md` | devel, current status |
| `docs/using/alpha-1.0-guide.md` | devel, current release guide |

</details>

## 2. Live list on 6adc146a2dda

14/14 passed. Each case ran once. On shared fcstor012, the original twelve server cases used three members at a time, their local tools and TCP loopback. Mike approved the unchanged setup and both deliberate interruption cases. The remaining two cases used the original offline inspection command on shared fstor007. They checked 10,000 rows per group, matching digests and unchanged inputs. Those two labels use the same offline reader and do not start either server binary. No mounts or reruns. Elapsed seconds are measured wall time per case. There was no failed case requiring a line comparison with b7b741d491.

| Case | Binary | Result | Seconds | First differing failure line |
|---|---|---|---:|---|
| cycle | efsd | PASS | 7.575 | — |
| cycle | efsd-meta | PASS | 7.224 | — |
| kill | efsd | PASS | 27.799 | — |
| kill | efsd-meta | PASS | 27.599 | — |
| transfer | efsd | PASS | 28.000 | — |
| transfer | efsd-meta | PASS | 27.749 | — |
| image | efsd | PASS | 82.067 | — |
| image | efsd-meta | PASS | 81.816 | — |
| spread | efsd | PASS | 4.571 | — |
| spread | efsd-meta | PASS | 4.621 | — |
| membership | efsd | PASS | 6.173 | — |
| membership | efsd-meta | PASS | 6.723 | — |
| inspect | efsd | PASS | 1.669 | — |
| inspect | efsd-meta | PASS | 1.668 | — |

On fcstor012 use live2. The row commands and case logs are in `stores/meta-list-o_ya4b7q/results.tsv` and its sibling directories.

```sh
ss -ltn >../ports.log
make -j8 efsd efsd-meta tests/faults/efsd tests/faults/efsd-meta efs-mgmt efs-bench efs-meta-inspect >../compile.log 2>&1
make -j8 test-meta-live META_ARGS='--case cycle --case kill --case transfer --case image --case spread --case membership' >../matrix.log 2>&1
```

On fstor007 use inspect2. Select the two offline entries by their original plan and use its normal checks.

```sh
make -j8 efs-meta-inspect libefs.a >../compile.log 2>&1
python3 -B -u - <<'PY'
import os,sys,time
from pathlib import Path
sys.path.insert(0,'tests/live')
from d173_meta_list import BINARIES, plan, run_case
for binary in BINARIES:
    _, ports, case = plan('inspect', binary)
    output = Path(os.environ["EFS_STORE_ROOT"]) / ('inspect-' + binary)
    start = time.monotonic()
    result, reason = run_case('inspect', [sys.executable, '-E', '-B', '-u', *case], ports, output)
    print('inspect', binary, result, round(time.monotonic()-start, 3), reason)
PY
```

## 3. Stored membership

[Design before code](astra-meta-102-formation-design.md). The signal is commit 0c95a0a2b5. It names the spare 32-bit field in `include/efs/protocol.h` without growing the reply. The two-host test is 1c4a8eab59. Generated architecture files matched devel after regeneration at 96652ad089. The helper is in the Raft function map and the operator instructions at e7d8bdf7e7. The two documentation commits have no changes to source, builds or tests.

Step 3 extra fresh baseline NOTRUN. The native fstor007 binary stopped with SIGILL during seed initialization on fcstor012, before trial 1. No fresh baseline was counted or repeated. The requested earlier 20-start test remains the comparison.

The build host is an EPYC 9274F with AVX-512, the member host an EPYC 7402P with AVX2 and no AVX-512. The default Makefile uses `-march=native`. The new-signal run uses x86-64-v3 for the member and reader. There is no change to member startup or to what happens when a record is missing.

| Stop when | Member build | Starts | Starts missing a record | Members with both records | Restarts of all three |
|---|---|---:|---:|---:|---|
| Leaders agree, earlier test | d8f6399d32 | 20 | 10/20 | 30/60 | NOTRUN, original stores retained at first stop |
| Leaders agree and all three report formation_complete=1 | 1c4a8eab59 | 20 | 0/20 | 60/60 | 20/20, both records still present on 60/60 |

**Measured.** On the old run, the missing rows were all group 2, on all three voters in trials 1, 5, 6, 8, 11, 14, 15, 17, 18 and 20. I checked the earlier retained table again. The ordinary release sample of 5/20 in the design is a separate reference. The earlier test polled locally and this one polled from fstor007. Different builds and polling paths mean these counts do not measure the effect of the retry or a change in failure probability.

On shared fcstor012, each trial used a fresh metadata-only cluster with three peers and no mount. On shared fstor007, one poll had to see three distinct members with the same pair of leaders, stable three-voter groups, a root, and each member’s own positive field. The observer returned the IDs to the member fixture, which immediately requested normal stops. No fixed settling time. The test required each process to exit successfully with its own orderly exit record and completed metadata persistence. It read and decoded both records on each stopped store and compared them across members. It then started the same stores without initializing them again and did the same checks. All 40 stopped sets read `3 3 3`, both bits on all three members. The 120 process logs had one first-positive line each.

Use `efs-mgmt raft-status HOST:PORT` for each member. The spare word in the reply now carries the flag. The metadata-only cluster status also checks every listed member. The signal can be conservative while other changes are waiting for sync. It neither repairs formation nor changes the refusal at startup. NOTRUN for power loss, missing-record recovery and a release-wide gate, which are outside this step.

### Checks on the changed code

| Check | Result |
|---|---|
| Metadata-only units and member build | PASS, 11 units and efsd-meta |
| Same 14 targeted checks as step 1 | PASS, 14/14 |
| `python3 -B tests/test_d173_lifecycle.py` | PASS, 7 tests including incomplete, divergent, unreadable and unsynced records and two of three replies |
| Address and undefined behaviour checker | PASS, 55/55 selected entries |
| Thread checker | PASS, 49/49 selected entries |
| `member_view` in both checker lists | NOTRUN, tests/test_member_view.c:281–296 binds port zero and cannot guarantee ports 24200–24399 |
| `make docs-check` | PASS after regenerating the two merged architecture files and registering host_formation_complete in the function map |
| `sh scripts/rebuild-code-graph.sh` and `python3 -B tests/test_code_graph.py` | PASS, 15 tests on 1c4a8eab59. Unresolved links remain in the graph. |

I selected the entries whose test files name the changed files, plus the focused entries from step 1. These are separate builds with one entry at a time. The local test for the new field first had a name collision in its test data. I corrected that before committing. No product change was needed for that test issue.

### Repeat the comparison

Earlier control on fcstor012, TCP loopback ports 24200–24259. Use the d8f6399d32 member tree and earlier stopped-store reader. The `retry` run keeps `stores/formation-efsd-meta/members.tsv` and the per-trial logs. Exit 1 is the expected missing-key failure.

```sh
python3 -B -u tests/live/d173_formation_sample.py --server-tree "$PWD" --reader /data1/09/astra102-sample-20261229/formation-read --binary efsd-meta
```

For the positive test, stage 1c4a8eab59c9a912013cb1ea009a89f42e8dfa4f through send-src.sh. Use the step 1 unit commands and `python3 -B tests/test_d173_lifecycle.py` on fstor007 in `signal` to build and check the management tool. For the members use `stored-build` on fstor007. Use the build below when moving the binaries between CPUs. The optional native baseline failed at 0x59221c in blake3_hasher_update_base, deps/blake3/blake3.c:526, an EVEX vpbroadcastq instruction. Its logs are in before and beforeview.

```sh
make -j8 EXTRA_DEFS='-march=x86-64-v3 -mtune=generic' efsd-meta >../compile.log 2>&1
cc -O2 -march=x86-64-v3 -Wall -Werror -Iinclude tests/live/d173_formation_read.c libefs-meta.a -pthread -lm -ldl -libverbs -o formation-read
mkdir ../members
cp efsd-meta formation-read ../members/
cd ../members
strip -g efsd-meta formation-read
sha256sum efsd-meta formation-read > binaries.sha256
tar czf ../stored.tgz binaries.sha256 efsd-meta formation-read
sha256sum ../stored.tgz
```

Stage only the compiled `stored.tgz` and its checksums through the normal connection to the private formation-bin directory. The measured archive SHA-256 was `a13e811332b8c8ee25517909247673567f8553fe629a3820667f3da6f4c06780`. The test scripts come from the staged Git tree. Verify ports 24218–24279 are free with `ss -ltn`. Use fresh run directories and screens, start the member side first, wait for “waiting for observer”, then start the observer. The member and observer test directories are `stored` and `storedview`. The two scripts use TCP for status, replication and the return of the three node IDs. The stopped-store reader stays beside the member stores.

```sh
# fcstor012, stored
ss -ltn >../ports.log
tar xzf /data1/09/astra102-formation-bin-20261229/stored.tgz
sha256sum -c binaries.sha256
python3 -B -u tests/live/d173_formation_stored.py members
# fstor007, storedview
cp /data1/efs/runs/astra102-signal-20261229/src/efs-mgmt ./efs-mgmt
python3 -B -u tests/live/d173_formation_stored.py observe
```

Read `stored/stores/formation/members.tsv`, each trial’s read.log, n1.log to n3.log and restart/ files, and `storedview/stores/formation/trial-*/views.log`. The full directory names below include the astra102 prefix and date.

<details>
<summary>Checker commands for asansignal and tsansignal on fstor007</summary>

```sh
exec 9>/data1/efs/runs/astra102-prep2-20261229/checker.lock
flock -w 1800 9
export CC=gcc EFS_SAN_JOBS=4 EFS_SAN_RUN_JOBS=1 EFS_SAN_TIMEOUT=420 EFS_SAN_ONLY='k383_recovery_forward deferred_close_route heartbeat_shutdown d173_boundary d173_store_gc d173_salt d173_status d173_data_gate d173_inspect k546_hidden_row k546_row_serve k546_resolve_between k546_hidden_store k545_halted_member k545_attach_fail_reader rdma_handler_alignment address_parser k211_turn k122_flush_direct k122_report_loop identified_resolve report_resolve put_ticket_batch k595_send_poll k226_record_lock_release k171_progress stale_pull_order k171_report_wait k274_skip_flush_read k274_lazy_load k171_setattr_wait k465_read_cap readdir_large k518_lock_window k410_setattr_busy k510_truncate_caller k165_report_wait k171_fixture_barrier statfs_refresh_order k381_stage_hint_unhosted packed_reader put_ticket wire snap_import_host snap_cut_unsynced snap_import_pump raft wal_failed_halt wal_failed_three append_transaction k190_cut k387_oneshot put_retry_two_full put_retry_two_full_held put_retry_one_down_one_full' EFS_SAN_LOGDIR="$run/asan" EFS_SAN_BUILD="$PWD"
make -s -j8 CC=gcc EXTRA_DEFS='-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic' LDFLAGS='-lpthread -lm -ldl -libverbs -fsanitize=address,undefined' efsd efs-fuse efsd-meta efs-mgmt tests/test_append_transaction tests/test_d173_data_gate tests/test_packed_reader tests/test_put_ticket tests/test_raft tests/test_snap_cut_unsynced tests/test_snap_import_host tests/test_snap_import_pump tests/test_store_gc tests/test_wal_failed_halt tests/test_wal_failed_three tests/test_wire >../compile.log 2>&1
flock -u 9
bash tests/sanitizer_check.sh asan
```

```sh
exec 9>/data1/efs/runs/astra102-prep2-20261229/checker.lock
flock -w 1800 9
export CC=gcc EFS_SAN_JOBS=4 EFS_SAN_RUN_JOBS=1 EFS_SAN_TIMEOUT=420 EFS_SAN_ONLY='k383_recovery_forward deferred_close_route k471_pack_backoff wal_failed_halt wal_failed_three append_transaction k546_hidden_row k546_row_serve k546_resolve_between k546_hidden_store k545_halted_member k545_attach_fail_reader k595_send_poll statfs_refresh_order k381_stage_hint_unhosted apply_ring session_latch k226_record_lock_release k171_progress k171_report_wait k274_skip_flush_read k274_lazy_load k171_setattr_wait k465_read_cap readdir_large k518_lock_window k410_setattr_busy k510_truncate_caller k165_report_wait k171_fixture_barrier heartbeat_shutdown d173_boundary d173_store_gc d173_salt d173_status d173_data_gate d173_inspect put_ticket_batch k387_oneshot put_retry_two_full put_retry_two_full_held put_retry_one_down_one_full k122_flush_direct k122_report_loop k211_turn snap_import_host snap_cut_unsynced snap_import_pump stale_pull_order' EFS_SAN_LOGDIR="$run/tsan" EFS_SAN_BUILD="$PWD"
make -s -j8 CC=gcc EXTRA_DEFS='-fsanitize=thread' LDFLAGS='-lpthread -lm -ldl -libverbs -fsanitize=thread' efsd efs-fuse efsd-meta efs-mgmt tests/test_append_transaction tests/test_d173_data_gate tests/test_snap_cut_unsynced tests/test_snap_import_host tests/test_snap_import_pump tests/test_store_gc tests/test_wal_failed_halt tests/test_wal_failed_three >../compile.log 2>&1
flock -u 9
bash tests/sanitizer_check.sh tsan
```

</details>

## 4. First fill

**NOTRUN, zero fill runs.** The tracker refused `fill` with HTTP 409 for both fcstor012 and fstor007, then refused both again on the single later check after step 3 reporting. E0 and a separate Astra session held both hosts. No fill was started under a shared reservation. No size or timing figures from a live fill exist.

[First fill, requested rows and method](astra-meta-102-fill-1.md) covers the normal create path, why the existing tool needs a way to resume a partial directory at exact checkpoints, the two stop conditions and the limits on projecting to 2³².

## Retained paths

All earlier and current astra102 run directories still present on these hosts are listed below. Each includes its subdirectories, logs, build files and any stores. No host cleanup was performed. The two source tree refs sent for this package remain in the shared source repository at `~/orcd/scratch/efs/efs-src.git` as `src/6adc146a2dda-tree` and `src/1c4a8eab59c9-tree`.

### fstor007

```text
/data1/efs/runs/astra102-asan-20261229
/data1/efs/runs/astra102-asan7-20261229
/data1/efs/runs/astra102-asanlib-20261229
/data1/efs/runs/astra102-asanprep-20261229
/data1/efs/runs/astra102-asansignal-20261229
/data1/efs/runs/astra102-beforeview-20261229
/data1/efs/runs/astra102-fastmerge-20261229
/data1/efs/runs/astra102-fastplain-20261229
/data1/efs/runs/astra102-final-20261229
/data1/efs/runs/astra102-inspect2-20261229
/data1/efs/runs/astra102-mergechecks-20261229
/data1/efs/runs/astra102-move1-20261229
/data1/efs/runs/astra102-move10-20261229
/data1/efs/runs/astra102-move2-20261229
/data1/efs/runs/astra102-move3-20261229
/data1/efs/runs/astra102-move4-20261229
/data1/efs/runs/astra102-move5-20261229
/data1/efs/runs/astra102-move6-20261229
/data1/efs/runs/astra102-move7-20261229
/data1/efs/runs/astra102-move8-20261229
/data1/efs/runs/astra102-move9-20261229
/data1/efs/runs/astra102-offline-20261229
/data1/efs/runs/astra102-offline2-20261229
/data1/efs/runs/astra102-prep2-20261229
/data1/efs/runs/astra102-signal-20261229
/data1/efs/runs/astra102-splitA-20261229
/data1/efs/runs/astra102-splitB-20261229
/data1/efs/runs/astra102-splitC-20261229
/data1/efs/runs/astra102-splitD-20261229
/data1/efs/runs/astra102-stored-build-20261229
/data1/efs/runs/astra102-storedview-20261229
/data1/efs/runs/astra102-tsan-20261229
/data1/efs/runs/astra102-tsan7-20261229
/data1/efs/runs/astra102-tsanlib-20261229
/data1/efs/runs/astra102-tsanprep-20261229
/data1/efs/runs/astra102-tsansignal-20261229
/data1/efs/runs/astra102-units0-20261229
```

### fcstor012

```text
/data1/09/astra102-before-20261229
/data1/09/astra102-formation-bin-20261229
/data1/09/astra102-list-20261229
/data1/09/astra102-live2-20261229
/data1/09/astra102-merge-20261229
/data1/09/astra102-metatime-20261229
/data1/09/astra102-plain-20261229
/data1/09/astra102-retry-20261229
/data1/09/astra102-sample-20261229
/data1/09/astra102-stored-20261229
/data1/09/astra102-tagtime-20261229
```

The Mac work folder `/Users/mike/Documents/Codex/2026-12-18/read-the-efs-tracker-check-for/` also holds the compiled transfers `astra102-formation-binaries-20261229.tar` and `astra102-stored-20261229.tgz`, the graph log and the three docs-check logs. The four earlier untracked notes in the worktree are untouched.

**Handover.** Local branch `astra/meta-102` at `e7d8bdf7e78584cf908e1be8d15224e108013876`. The merged code passed all 14 cases. The new status check passed all 20 stop and restart trials. The optional new control stopped before formation, so the comparison uses the earlier control. One checker fixture could not stay inside the assigned port range. Fill was blocked by both hosts being shared. Both cluster holds were returned, no fill hold was granted and the tracker showed zero remaining holds for session `01a28989-45aa-7860-9442-6e8f3b7d8647`. No board messages, push to the project remote or merge into devel.

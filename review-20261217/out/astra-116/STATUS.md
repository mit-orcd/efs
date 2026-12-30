| Note | State (changed, shown by a test and stopped, taken out by its measurement, not shown on 1.0.4, NOTRUN) | What a program saw before and after | Commits | Host, transport |
|---|---|---|---|---|
| K271 | taken out by its measurement | Initial delay 10 → 0 ms. Under pressure +16.8% throughput, ordinary write p95 +37.7%. Both reverted. | 8b13fdf9c6eb, 922a1e011ffc, 7f1b11d2d6be, 874ce79fd119 | fcstor006 TCP |
| K634 | changed | Warm lookup 18 → 8 reads at 1 lane, 333 → 8 at 64. Both import cases withheld the inode. 1,000 two-mount rounds passed. | a5a93861033f, 972f18ffa8f7 | fcstor006, LSM and TCP |
| K638 | changed | 6 → 5 reads. Six BUSY retries. 37 remaining Linux units passed. Mounted create beat mkdir with EEXIST for the loser. | 4c3ab71ca1d5, dcf48874c2c0 | Mac, fcstor006, fcstor003 TCP |
| K483 | changed | Held SIGTERM reported 1 active call in 50 ms. Write returned 65,536. Close errno 103 during shutdown. | 0d0f84dae600, 8b5294768629 | Mac, fcstor006, fcstor005 TCP |
| K683 | shown by a test and stopped | Refusal still waited 60 s in the unit. Live stop had 11,360 operations without error. Two member-only requests NOTRUN. | 9691f7824f3f | Mac, fcstor003 TCP |
| K464 | changed | Two fsync successes, unmount total 0 → 1. Mounted unmount counted 27 fsync marks. | b6e0beb40af6, 8dcc79c51fcb | Mac, fcstor006, fcstor003 TCP |
| K429 | changed | 1,000 failed sweeps → one batch and a park. ENOSPC under pressure, writes succeeded after recovery. | 0aca6a9d6e8b, f847b847eae4 | Mac, fcstor006, fcstor003 TCP |
| K481 | shown by a test and stopped | Zero space. Four fsync calls returned EIO in 30 s. All four close calls returned ENOSPC in 53–55 ms. | 5d2cd217c5da, c6be8f920b4a | Mac, fcstor003 TCP |
| K439 | changed | Blocking EIO → wait and retry. Both mounted rewrites succeeded and a peer read both new chunks. | 71a14247b2bf, ec6123d62547 | Mac, fcstor006, fcstor003 TCP |

Base `v1.0.4-alpha` at `eb7441bb28df4ae4049e27031dc7791b52ce6124` on `astra/116`.

## Host paths

- fcstor006 at `8b13fdf9c6eb` · `/data1/13/a116-271-base/` (source, builds, logs, scratch and stores) · `/tmp/efs/mounts/a116-271-base/` (mount tree)
- fcstor006 at `922a1e011ffc` · `/data1/13/a116-271-after/` (source, builds, logs, scratch and stores) · `/tmp/efs/mounts/a116-271-after/` (mount tree)
- fcstor006 at `dd6e41ea5649` · `/data1/13/a116-634-base/` (source, builds, logs, scratch and stores) · `/tmp/efs/mounts/a116-634-base/` (mount tree)
- fcstor006 at `745ad6545bb2` · `/data1/13/a116-634-after/` (source, builds, logs, scratch and stores) · `/tmp/efs/mounts/a116-634-after/` (mount tree)
- fcstor006 shared source mirror used by `send-src.sh` at `$HOME/orcd/scratch/efs/efs-src.git` for the four revisions above. Run logs start at `summary` under each run root.
- fcstor006 at `ec6123d62547` · `/data1/13/a116-linux/` (source, builds, logs, scratch and stores) · `/tmp/efs/mounts/a116-linux/` (mount tree)
- fcstor003 at `ec6123d62547` · `/data1/13/a116-live/` (source, builds, logs, scratch and stores) · `/tmp/efs/mounts/a116-live/` (mount tree)
- fcstor005 at `ec6123d62547` · `/data1/13/a116-final/` (source, builds, logs, scratch and stores) · `/tmp/efs/mounts/a116-final/` (mount tree)

## Scope and outstanding checks

K483 planned scope in `src/client/efs_fuse/main.c` before the change commit is `efs_fuse_main_mt`, a new `watch_loop_exit` thread and counted callbacks in `efs_ll_ops` named `counted_lookup`, `counted_forget`, `counted_forget_multi`, `counted_getattr`, `counted_setattr`, `counted_readlink`, `counted_mknod`, `counted_mkdir`, `counted_unlink`, `counted_rmdir`, `counted_symlink`, `counted_rename`, `counted_link`, `counted_open`, `counted_read`, `counted_write`, `counted_write_buf`, `counted_flush`, `counted_release`, `counted_fsync`, `counted_fallocate`, `counted_opendir`, `counted_readdir`, `counted_releasedir`, `counted_statfs`, `counted_access`, `counted_create`, `counted_getlk`, `counted_setlk`, `counted_flock`, `counted_lseek`, `counted_setxattr`, `counted_getxattr`, `counted_listxattr`, `counted_removexattr`.

K464 planned scope before the change commit is `stripe_note_locked` and `stripe_prove` in `src/client/data_commit.c`, with a flag on their private in-memory `struct stripe`.

K429 planned scope before the change commit is `dcache_reclaim_main` in `src/client/write.c` and its private reclaim pool state under the existing mutex.

K439 planned scope before the change commit is `efs_client_unit_begin` and `efs_client_unit_gate_wait` in `src/client/write.c`. The fixtures need the PUT window calls in these slices.


## Final checks

The worktree is `/Users/mike/git/efs-wt-astra-116`. Branch `astra/116` at `ec6123d62547a4607e76a7cabbca3ce5181ca000` is clean. No push or join. The retained work consists of six changes and two test-only rows. The two K481 test commits stay together as requested. The K271 test and change each have a revert. All 19 commits belong to just one row each.

- A temporary Git index at the tag accepted all 256 selections of the eight retained rows, in branch order. The full selection exactly matched HEAD. The four K271 commits returned the index to the tag. This checks textual independence. Separate builds of each combination were outside this check.
- `git diff --check v1.0.4-alpha HEAD` passed. The final graph rebuild passed and all 15 graph tests passed.
- K271 and K634 used fcstor006. The original K634 screen ended with exit 0 at 20:55:22 UTC. The first release attempts saw a refused connection. On December 30 at 22:03 UTC I started the documented local tracker (~/efs-tracker) in screen a116-tracker with its existing database. The API listed the prior K634 performance checkout for astra-116 on fcstor006 and returned HTTP 200 for its release.

## Follow-up on the remaining checks

**The tracker lists no remaining checkout for `astra-116`.** The release of fcstor006 was confirmed. The last screen on fcstor005 ended at 22:46:44 UTC on December 30. Its release returned HTTP 200, then `/api/held` showed no entry for this session. The local tracker remains available in screen `a116-tracker`.

All previously blocked test commands have now run. Two member-only K106 scenarios were unreachable from the mount and the POSIX suite skipped the unsupported mmap case on both transports. Historical NOTRUN entries under “Initial pass” in the K files describe the earlier Mac and tracker limitations. The follow-up results at the top of each file take precedence. K481 and K683 remain test-only.

### Per-row mounted checks

The TCP cases on fcstor003 completed at 22:21:12 UTC and its hold was released with HTTP 200. The original K483 driver failed during import on fcstor003. The corrected driver reached the held write on fcstor005. It observed one active call before release, a successful write and errno 103 at close during shutdown. Individual results are in the K files.

**K481 is red on the mounted head.** The storage members logged 14,398 quota refusals and four fsync() calls took 30 seconds to fail with EIO. K683 remains red for refusal in the controlled COMMIT wait. In its live K106 run, 20 request types reached the hold and succeeded. `putsegment` and `readpack` remain NOTRUN because the fixture cannot trigger a mount wait for those member-only requests.

The retained fcstor003 fixtures are `c-q7dlyqkf`, `k-ixr_967i`, `full-grrqby09` and `c-h4nq9jjs` under `/data1/13/a116-live/`. Logs by row are under that same root, including `K683-stop/efs-k106-g52p2sn8/`, `K464/efs-k35-hpt6cysf/` and `K481/efs-k106-34azyfr7/`. The K483 store is `/data1/13/a116-final/c-h96h182v/`. All follow-up work uses head `ec6123d62547` except the comparison arm at the release tag.

### Linux units and sanitizers

The first follow-up checkout on fcstor006 ended on a connection loss. The launcher released the host before its screen finished. I reacquired it with HTTP 200 and confirmed the same screen was running. No unit or checker job was restarted. The shared source mirror also served `src/eb7441bb28df-tree` and `src/ec6123d62547-tree`.

The Linux checks used one selection per checker at the final head, including overlapping entries only once. The 45 missing or incomplete unit commands all passed on fcstor006, without a NOTRUN marker. TSan passed 84 of 84 in 662 seconds and ASan/UBSan passed 95 of 95 in 230 seconds after their builds. K170 open_flush and K171 progress passed under both. The prior Mac failures are retained in K429 and K439. The Linux screen ended at 22:19:11 UTC and the tracker confirmed release of fcstor006 with HTTP 200.

The commands and each exit code are in `/data1/13/a116-linux/unit-results`, with `unit-<number>.log` beside it. Commands 1–37 cover K638, 38–40 cover K483 and 41–45 cover K429 and K439. Logs `tsan.log` and `asan.log` give the checker verdicts. The two checker commands ran from `/data1/13/a116-linux/src`.


### Tag and branch on fcstor005

The release and branch each ran `make -i test` once on the same RHEL 9.8 host. The comparison exited 0 at 22:42:20 UTC on December 30. The two logs have the same failure and the same environmental skips. No common command changed verdict.

| Check | v1.0.4-alpha | astra/116 |
|---|---:|---:|
| Test commands in `scripts/test_compare.py` | 1,001 | 1,002 |
| Commands removed | — | 0 |
| `python3 tests/k483_exit.py` at Makefile line 1160 | absent | PASS |

The only addition is K483. The test held a read and an fsync, then delivered SIGTERM. It required exactly one message before releasing the calls and silence on idle exit. See `tests/k483_exit.py` lines 109–112 and `branch.test` starting at line 10291.

```text
10291  python3 tests/k483_exit.py
10292  two held, SIGTERM
10293  efs-fuse: unmount: waiting for 2 active FUSE calls
10294  releasing calls
10295  loop returned 17
10296  loop returned 0
10297  K483 PASS: held read and fsync counted, idle exit silent
```

The same `python3 scripts/check_k_register.py` failure appears in both logs at Makefile line 784. See `base.test` lines 193–195 and `branch.test` lines 195–197. Both make processes ignore the command’s exit 1.

```text
FAIL K register: missing K655, K657, K658, K659, K661, K665, K666, K667, K669, K670, K671, K673, K676, K677, K678, K679, K680, K683
```

The Git archive on fcstor005 has no checkout metadata or sibling cluster scripts. I ran the two missing checks once in the Mac worktree with the actual Git checkout and local cluster scripts. Both passed with stubbed remote calls. The test files and their build scripts match the tag. See `efs-build.log` and `cluster-stop.log` in the local logs directory.

```sh
env -u EFS_SESSION_ID python3 tests/test_efs_build.py
EFS_CLUSTER_SCRIPTS=/Users/mike/git/cluster python3 tests/test_cluster_stop.py
```


### Checks skipped in the make logs

Each archive run printed ten NOTRUN lines and one SKIP. The comparison tool counted twelve issues per side because it recorded both EXIT and FAIL for the same register command and omitted the SKIP. The raw logs remain as produced. These checks reached their target separately.

| Command or group | `base.test` line | `branch.test` line | Follow-up |
|---|---:|---:|---|
| `tests/test_efs_build.py` | 190 | 192 | PASS on Mac in the worktree |
| `tests/test_cluster_stop.py` | 5011 | 5007 | PASS on Mac with the sibling scripts |
| `tests/test_rdma_memcheck.py` | 5013 | 5009 | PASS on both revisions using existing Valgrind 3.28.0 |
| `tests/test_rdma_xprt` | 10139 | 10324 | PASS on both, all 68 frames over RDMA |
| `tests/test_rdma_segmented` in seven modes | 10141–10153 | 10326–10338 | All seven passed on both |

Screen `a116-device` used the two builds as they stood. All 18 commands exited 0 with explicit PASS messages. The interrupt, deadline and churn runs also printed RDMA error diagnostics during the induced failures. Their final assertions confirmed cleanup, the 50 ms deadline and zero live connections or assemblies after each reconnect. See `device.log` and `{base,branch}/device-*.log` on fcstor005. No install was required.

### Mounted POSIX results on fcstor005

The branch ran once over each transport, on three members with two mounts. Both identity checks passed before and after the suite. Each of the five startup logs records the requested transport. The RDMA check in `scripts/candidate_run.py` also confirmed `mlx5_2` for all gates. Neither run left an active mount under the run path.

| Transport | Core | Extras | Two clients | Durability | Total |
|---|---:|---:|---:|---:|---:|
| TCP, 22:42:20–22:44:18 UTC | 218 | 5 | 72 | 27 | 322 passed, 1 skipped |
| RDMA, 22:44:18–22:46:17 UTC | 218 | 5 | 72 | 27 | 322 passed, 1 skipped |

Both suites returned 0. Both excluded `mmap_write_read` because mmap() returned ENODEV (19). The results are under `q3t/o/gates/` and `q3r/o/gates/` in the three `results.tsv` files and `posix-durability/verify.tsv`. The cluster configurations and transport logs are in each output directory under `cluster.json` and `loopback/`. Saved work is in `q3t/w/` and `q3r/w/`. The four mount paths are `/tmp/efs/mounts/a116-final/{q3t,q3r}/w/loopback/{mnt-a,mnt-b}`.

### Commands on fcstor005

The checkout was for `astra-116`, activity `cluster`. The two archives came from the shared `$HOME/orcd/scratch/efs/efs-src.git` mirror at `src/eb7441bb28df-tree` and `src/ec6123d62547-tree`. Run directories, logs and saved stores are under `/data1/13/a116-final/`. Source trees are in `base/src`, `branch/src` and `src`. The main screen is `a116-final`. It writes `summary`, `base.test`, `branch.test`, `q3t.log` and `q3r.log`.

```sh
root=/data1/13/a116-final
export EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_EVIDENCE_PORTS=25900-25999 EFS_TEST_NORMAL_UNMOUNT=1
export LD_LIBRARY_PATH="$HOME/efs/libfuse/3.18.3/lib" PYTHONDONTWRITEBYTECODE=1
export EFS_TRANSPORT=tcp
for arm in base branch; do
  cd "$root/$arm/src"
  if [ "$arm" = base ]; then
    export EFS_GIT_ID=eb7441bb28df EFS_GIT_BRANCH=base
  else
    export EFS_GIT_ID=ec6123d62547 EFS_GIT_BRANCH=astra/116
  fi
  export EFS_GIT_DESCRIBE="$EFS_GIT_ID" TMPDIR="$root/$arm/tmp" EFS_STORE_ROOT="$root/$arm/stores"
  make -j8 test-bins
  timeout -k 30s 45m make -i test >"$root/$arm.test" 2>&1
done
python3 scripts/test_compare.py "$root/base.test" "$root/branch.test" --host "$(hostname -s)"
cd "$root/src"
export TMPDIR="$root" EFS_STORE_ROOT="$root" PATH="$root/tools:$PATH"
make -j8 all efsd efs-fuse efs-mgmt tests/faults/efsd
for q in q3t q3r; do
  if [ "$q" = q3t ]; then
    export EFS_TRANSPORT=tcp
    set -- --port-base 25900 --private-port-base 25910
  else
    export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
    set -- --port-base 25950 --private-port-base 25960 --rdma-dev mlx5_2 --rdma-ip 172.16.223.59
  fi
  timeout -k 30s 15m python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate ec6123d62547 --work "$root/$q/w" --out "$root/$q/o" --keep-work --allow remount --gates identity,posix-core,posix-extras,posix-2client,posix-durability "$@" >"$root/$q.log" 2>&1
done
```


The stores retained by the comparison are `base/stores/{k90-h7cvmpx2,k102-pvb68vme,room-viek27rs}` and `branch/stores/{k90-ixqy4r5d,k102-brsbmoco,room-rtwc1er4}`. The two test scratch directories are `base/tmp` and `branch/tmp`. The main run used `tools/fusermount3` to allow normal unmount only.

For the separate device checks, each command below ran only where its original log contained a NOTRUN for that command. Each had a 30 s limit. No second make or POSIX suite ran.

```sh
V="$HOME/.local/valgrind-3.28.0"
export PATH="$V/bin:$PATH" CPATH="$V/include${CPATH:+:$CPATH}"
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
for arm in base branch; do
  cd "$root/$arm/src"
  export TMPDIR="$root/$arm/tmp" EFS_STORE_ROOT="$root/$arm/stores"
  python3 tests/test_rdma_memcheck.py
  ./tests/test_rdma_xprt
  for mode in normal interrupt tcp-violation deadline burst burst-asym churn; do
    ./tests/test_rdma_segmented "$mode"
  done
done
```


### Checker commands on fcstor006

```sh
root=/data1/13/a116-linux
export EFS_STORE_ROOT="$root" TMPDIR="$root" EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_EVIDENCE_PORTS=25900-25999 EFS_TRANSPORT=tcp
make -j8 test-bins
EFS_SAN_JOBS=8 EFS_SAN_RUN_JOBS=2 EFS_SAN_ONLY="k383_recovery_forward deferred_close_route k675_poll wal_failed_halt wal_failed_three append_transaction k546_hidden_row k546_row_serve k546_resolve_between k546_hidden_store k546_segment_absent k545_halted_member k545_attach_fail_reader k379_trunc_unhosted k_trunc_pick k381_stage_hint_unhosted apply_ring k165_report_wait k171_fixture_barrier put_ticket_batch storage_fence_members k211_turn snap_import_host snap_cut_unsynced snap_import_pump k664_import_stamp pub_units k224_table_race data_commit k171_commit_wait u1_owned_write k585_replace_below k595_send_poll u1_refusal_error put_window_callers_ok put_window_callers_fail put_window_callers_retired put_window_callers_drain put_window_callers_nomem put_window_callers_fetch put_window_callers_fetch_retired put_window_callers_exits put_window_callers_recall slot_flush_node_move slot_flush_node_move_third flush_foreign_put_fail flush_foreign_put_fail_stall flush_foreign_put_fail_own k387_checkout_order k170_drain_scratch k170_replay_refusal write_gate_refusal k171_progress k473_read_path k171_report_wait k257_rolling_flush k274_skip_flush_read k274_lazy_load k474_uncond_rule k410_setattr_busy k510_truncate_caller k171_unit_gate k171_reclaim_count k171_buffer_admission replay_fan_budget put_retry_two_full put_retry_two_full_held put_retry_one_down_one_full k122_flush_direct k122_report_loop k500_base_label stale_pull_order k490_lost_copy k190_wave k190_wave_park k190_split_live k190_split_stale k170_open_flush k474_base_lost_unit k474_race_unit k474_model_unit k474_nomem_unit k208_epoch_wait k485_row_floor" EFS_SAN_LOGDIR="$root/tsan" bash tests/sanitizer_check.sh tsan
EFS_SAN_JOBS=8 EFS_SAN_RUN_JOBS=2 EFS_SAN_ONLY="k383_recovery_forward deferred_close_route readindex_pair raft_ack_window host_outbox k546_hidden_row k546_row_serve k675_poll k546_resolve_between k546_hidden_store k546_segment_absent k545_halted_member k545_attach_fail_reader append_cohort applied_interval checkpoint_worker cursor_checkpoint host_inbox k211_turn session_combined_group report_resolve put_ticket_batch storage_fence_members k165_report_wait k171_fixture_barrier k379_trunc_unhosted k_trunc_pick k381_stage_hint_unhosted snap_import_host snap_cut_unsynced snap_import_pump k664_import_stamp raft wal_failed_halt wal_failed_three append_transaction k190_cut k224_table_race pub_units k171_commit_wait data_commit client_memory k122_flush_direct k122_report_loop report_snapshot_locks u1_owned_write k585_replace_below k595_send_poll k170_drain_scratch k170_replay_refusal write_gate_refusal k171_progress k473_read_path stale_pull_order k171_report_wait k257_rolling_flush k274_skip_flush_read k274_lazy_load k474_uncond_rule k410_setattr_busy k510_truncate_caller k171_unit_gate k171_reclaim_count k171_buffer_admission replay_fan_budget u1_refusal_error put_window_callers_ok put_window_callers_fail put_window_callers_retired put_window_callers_drain put_window_callers_nomem put_window_callers_fetch put_window_callers_fetch_retired put_window_callers_exits put_window_callers_recall slot_flush_node_move slot_flush_node_move_third flush_foreign_put_fail flush_foreign_put_fail_stall flush_foreign_put_fail_own k500_base_label put_retry_two_full put_retry_two_full_held put_retry_one_down_one_full k490_lost_copy k190_wave k190_wave_park k190_split_live k190_split_stale k170_open_flush k474_base_lost_unit k474_race_unit k474_model_unit k474_nomem_unit k208_epoch_wait" EFS_SAN_LOGDIR="$root/asan" bash tests/sanitizer_check.sh asan
```


Local logs and additional controls are under `/Users/mike/Documents/Codex/2026-12-29/commits-by-row-one-commit-holds/work/astra116`. See the nine K files for individual measurements and commands.

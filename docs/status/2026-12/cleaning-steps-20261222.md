# Cleaning steps in tests/ and scripts/ that could remove what their own script did not create

- Date: 2026-12-22
- Source: devel d29374f23 (branch claude/cleaning-steps-audit)
- Scope: `rm -rf`, `rm -r`, `edelete`, `find -delete`, `shutil.rmtree`, `os.unlink`/`os.remove` loops over globs, and `pkill`/`killall`/`kill` by pattern, in `tests/` and `scripts/`.
- Method: pattern grep, then a read of each high-risk site and where its path or command comes from. Targets the same script created (`mktemp`, `mkdtemp`, `tempfile`, or a fresh name it made and checked) are left out. This is not a proof of safety: it lists what could remove another run's data, not what does.
- Not done: every one of the roughly 800 `shutil.rmtree(work|d|tmp)` calls in `tests/*.py` was judged by its pattern, not each read. `scripts/evidence/` (about 380 matching lines) was judged by pattern; the rows below cover its worst cases.

## Which rows matter first (tech lead, after reading the lines)

The table is ordered by how freely a value can be redirected. By damage on the hosts we share today, rows 5 to 9 come first, because they need no wrong setting:

1. Row 8: `tests/perf/tcp_rdma/run_fs_matrix.sh:63` runs `rm -rf /tmp/efs` on the remote hosts. `/tmp/efs` is now the shared root for every session's binaries, logs and mounts (D114), so one run removes them all.
2. Rows 5 and 7: `tests/cluster.sh`, `tests/run_tests.sh`, `tests/wipe_cluster.sh` and `tests/roll_efsd.sh` kill every `efsd` and `efs-fuse` on the listed hosts by name; by default these are fcstor003 to 006.
3. Row 6: `tests/wipe_cluster.sh:138` removes every `/data1/*/_delete/*`.

These scripts date from before hosts were shared. Do not run them on a shared host. Rows 1 and 2 let the environment choose the remove program, but only for the script's own `work` directory.

## Table, worst first

| # | file:line | what it removes | how the path or command is formed | can an env var or argument point it at another run's data? |
|---|---|---|---|---|
| 1 | `scripts/evidence/k205b/live_over.py:68` | the test's `work` tree, by running whatever program `EFS_K205B_RM` names (default `rm -rf`) | `shlex.split(os.environ['EFS_K205B_RM'])` + `[work]`, `check` not set | yes: the environment chooses the program, not only the path. An inherited value runs any command on `work`. |
| 2 | `scripts/evidence/k220/mount_check.py:242` | the test's `work` tree | `os.environ.get('EFS_RUN_RM','rm -rf').split()` + `[str(work)]`, `check=True` | yes: same pattern as row 1, and a failure here stops the run. |
| 3 | `tests/measure/w23_stalled_compactor.sh:123` and `:343` | `$STORE` and `$OUTD`; on the remote nodes `/tmp/w23 /var/tmp/w23-scratch` | `STORE=${W23_STORE:-/var/tmp/w23-scratch}`, `OUTD=$WORK/out`, `WORK=/tmp/w23` (fixed) | yes: `W23_STORE` names any directory. Line 343 removes fixed `/tmp` and `/var/tmp` names on the nodes. |
| 4 | `tests/measure/w23_stalled_compactor.sh:97-99` (`kill_ours`) | kills every `efsd` with `--port 19550..19552` and every `efs-fuse` whose command line contains `$MNT`, then unmounts `$MNT` | fixed ports; `index($0, m)` substring match on `$MNT` | no for `MNT`: it is `$WORK/mnt` with the fixed `WORK=/tmp/w23` (:86, :89; checked by the tech lead). The ports and the path are constants, so a second run of this script on the host is hit, and so is a longer path that starts with `/tmp/w23/mnt`. |
| 5 | `tests/cluster.sh:90-91`, `:142`, and `tests/run_tests.sh:175`, `tests/wipe_cluster.sh:49,62` | kills every `efs-fuse` and every `efsd` on each listed host, and `fusermount3 -uz /tmp/efs-mount` | `pkill -9 -x efs-fuse`, `pkill -9 -x efsd`, `killall -9 efs-fuse`: name match only, no run id | yes, by host list: any run's daemon on a shared host dies. This is the cluster owner's own hosts by design; on a shared host it kills other sessions' servers. |
| 6 | `tests/wipe_cluster.sh:138` | every `_delete` directory under `/data1/*` on each server (any slot, any run) | glob `/data1/*/_delete/*`, `edelete --delete --force` in a detached `setsid` | the glob is fixed, so it reaches other runs' `_delete` trees by design. Not scoped to one run. |
| 7 | `tests/roll_efsd.sh:107`, `:168` | every `efsd` on each node; `/tmp/efs-perf/efsd.data` and `efsd.strace` | `pkill -9 -x efsd`; fixed `/tmp/efs-perf` names | the names are fixed, so another run's perf output at the same path is removed. |
| 8 | `tests/perf/tcp_rdma/run_fs_matrix.sh:63`, `:82-83` | `/tmp/efs` on each remote host (`rm -rf /tmp/efs`); `$WORK`, which is `/tmp/efs-bench-priv` | fixed names, remote `rm -rf` | yes in the sense that the names are constants: any other run's `/tmp/efs` tree on those hosts goes. |
| 9 | `tests/stress/raft_host_smoke.sh:133`, `:168`; `tests/wipe_cluster.sh:113` | `/tmp/efs-raft-scratch` and `.log` on each host | fixed constant `SCRATCH=/tmp/efs-raft-scratch` | fixed name, no run id. |
| 10 | `tests/perf/perf_local_nvme.sh:47`, `:63` | `$p/$CEIL` = `/data1/01..06/fio-ceil` | `PATHS` fixed array, `CEIL=fio-ceil` | fixed name inside six shared data volumes. |
| 11 | `tests/rdma_first_inode.sh:19`, `:99` | `$WORK` = `${TMPDIR:-/tmp}/efs-rdma-first` | fixed name under `TMPDIR`; no check that it is new | yes: `TMPDIR` is an env var; an existing tree of the same name is removed without a check. |
| 12 | `tests/stress/truncate_big.sh:111` | `$DIR` = `$MNT/truncbig-$STAMP`; and `/dev/shm/truncbig` | `MNT="${MNT:-...}"` from env, `STAMP` per run | yes: `MNT` env. |
| 13 | `tests/run_tests.sh:489` | `rm -rf '$EFS_MNT/$parent'` on the remote host | `EFS_MNT` env, `$parent` from the test | yes: `EFS_MNT` env. The remote path is only checked for existence. |
| 14 | `scripts/evidence/task-ey/controller/teardown.sh:13`, `final_cleanup.sh:15` | `/tmp/efs-taskEY/cluster` and `/tmp/efs-taskEY/live/*`; `$HOME/work/efs-taskEY-fcstor012` | fixed prefix, glob | fixed name, no run id. |
| 15 | `scripts/evidence/k341/series.sh:14-15`, `fast_series.sh:18-19`, `k267/run.sh:20` | `/data1/efs/runs/$run` and `/data1/efs/mounts/$run` | `$run` from a loop or the script's own list | yes: `$run` is a plain argument or loop value on a shared root. |
| 16 | `scripts/evidence/k127/below_applied_mutants.sh:14`, `:59`; `k128/mutants.sh:12` | `$D = $BR-$m`, `$OUT/m` | derived from `$BR` argument, `EDELETE` env override in `k128` | yes: `$BR` argument, `EDELETE` env. |
| 17 | `scripts/evidence/d25/d25_step{2,3,4}_gates.sh:37-39`, `w127/w127_incompatible_entry.sh:37`, `w145/w145_deposed_leader.sh:36` | `rm -rf "$R"` (and `$D`, `$AB`) at start | `R`/`D`/`AB` are script constants or derived from one | not checked: a value from the caller's environment would be removed whole. |
| 18 | `scripts/evidence/k189/*.sh`, `scripts/evidence/k173/live_d4.sh:37` | `$root/src/mut`, `$d`, `$R` | `$root` and `$R` from arguments | yes: argument-driven. |
| 19 | `tests/test_k414_boot_bound.py:102` | `pkill -KILL -f <mnt>` | `mnt` is the test's own mount path | substring match: a longer path containing `mnt` as a prefix is also killed. Low, since `mnt` is under the test's own tree. |
| 20 | `scripts/standing_cluster.sh:396` | `edelete --force --delete "$STORE"` | `STORES` from the script's own table | guarded: `WIPE_RE`, port-busy check, open-fd check, edelete path check. Residual: `WIPE_RE='^/data1/[0-9][0-9]/m1$'` accepts any slot's `m1`, so the slot list is the real control. |
| 21 | `scripts/make_test_summary.sh:100-102` | `$EFS_TEST_HARNESS_CACHE` on exit | set by the script only when the variable is unset (`mktemp -d`); a user-set path is not registered | not reachable: the trap exists only for a directory the script created. Listed to show the check. |
| 22 | `tests/leak_check.sh:240` | `$LOGDIR` | removed only when `OWN_LOGDIR=1` (the script ran `mktemp -d`) | not reachable from `EFS_LEAK_LOGDIR`. |

## Checked and left out (created by the script)

- `tests/valgrind_leaks.sh:266,302` (`rm -rf "$STORAGE"`): `WORK` must be new and is checked by `[ ! -e ]`, so `STORAGE` lies under a fresh tree.
- `tests/*.py` `shutil.rmtree(work|d|tmp|directory|out|refused|base|c.dir / 'n5')`: `mkdtemp` or `tempfile` trees, or cluster directories from a `mkdtemp` (sampled).
- `tests/store_root.py:69`: removes only a store directory the test made with `mkdtemp`, and only if the test removed its link.
- `scripts/wave_gate.sh:12` helper: removes the arguments its callers pass; the callers pass their own run trees (not read exhaustively).

## Summary

Rows 1 to 3 remove by a value an environment variable can change, and nothing in the script checks it. Of these, `W23_STORE` can point at another run's data; `EFS_K205B_RM` and `EFS_RUN_RM` choose the program that removes the script's own `work`. Rows 5 to 9 kill or remove by fixed name on hosts that other runs share. Row 6 deletes every run's `_delete` trees by design, which is a deliberate wipe but not scoped to one run.

Not verified: the `scripts/evidence/d25/*` and `k256` `$R`/`$S`/`$W` values; most of `scripts/evidence/` beyond the rows listed.

- Stop by recorded pid is the lasting form of the kill steps above (pkill/killall by name or argv substring is the stopgap); a 1.2 tooling item.

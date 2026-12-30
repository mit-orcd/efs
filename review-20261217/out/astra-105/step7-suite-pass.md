# Step 7 · suite passes without the status sampler

**The 28 s to 57 s jump did not recur.** With the external status sampler off, the median across seven mounts was **60.1 s, 57.8 s and 56.3 s**. Every mount finished pass 2 faster than pass 1. In the [original sequence](step4-suite-pass.md) the corresponding times were 28.9 s, 57.1 s and 56.2 s. The change is in pass 1. Disabling the sampler did not restore fast passes 2 and 3.

One fresh three-pass sequence on 29 December 2026, 22:57–23:01 UTC. Physical EFS members fcstor007, fcstor008 and fcstor009, FUSE client fcstor004, hardware RDMA on `mlx5_2`. All binaries were stock `v1.0.2-alpha` (`4cdd730c418fd956f6159bcb3577854b9510a452`). Only the test runner came from `89505993326e`. Each suite used eight jobs. All 21 summaries showed 223 PASS, one SKIP, zero FAIL and zero NOTRUN. There were 4,704 paired worker and supervisor intervals for 4,683 passes and 21 skips. Seven mounts reported revocation and exit 0. The three daemons exited 0. All four exclusive holds were returned.

## Suite duration and directory entry counts

Durations in seconds from each TSV summary. The last two columns show **pass 1 / pass 2 / pass 3** at each runner’s initial count. The independent pre-launch count of the mount root was **0 / 0 / 0 on every mount** before starting any of that pass’s seven suites.

| Mount | Pass 1 s | Pass 2 s | Δ s | Pass 3 s | Root entries | Base entries |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| m0 | 60.1 | 57.8 | -2.3 | 56.6 | 0 / 1 / 1 | 0 / 0 / 0 |
| m1 | 60.1 | 58.0 | -2.1 | 56.0 | 0 / 1 / 1 | 0 / 0 / 0 |
| m2 | 59.7 | 57.3 | -2.4 | 56.3 | 0 / 2 / 1 | 0 / 0 / 0 |
| m3 | 60.1 | 57.7 | -2.4 | 55.7 | 0 / 1 / 1 | 0 / 0 / 0 |
| m4 | 60.1 | 57.8 | -2.3 | 56.2 | 0 / 0 / 1 | 0 / 0 / 0 |
| m5 | 59.0 | 57.7 | -1.3 | 56.4 | 0 / 1 / 0 | 0 / 0 / 0 |
| m6 | 60.1 | 58.0 | -2.1 | 56.3 | 0 / 1 / 1 | 0 / 0 / 0 |

All 218 cases labeled **base** had an empty, fresh suite directory as parent at the start of every pass. The six **root** cases use the mount root. Once the seven runners began concurrently, some saw one or two entries there before creating their own base. Other runners could already be creating directories on the same file system. There was no visible accumulation at the common pass boundary. Counts measure entries at pass start, without identifying concurrent creators or measuring hidden server state.

## Where the time went

The two longest tests were `virt_stats_readable` (49.195, 46.294 and 45.412 s) and `virt_find_query` (48.537, 45.828 and 45.318 s), by median worker duration. Both run their own queries and wait for the catalog to show a file they wrote. This is separate from the disabled external sampler. In `tests/posix/posix_suite.py`, both call `efs_wait_content` and have a 600 s case budget overriding the 30 s default. The catalog freshness history in `docs/status/k/K342.md` describes a similar wait. These measurements cover the entire case, including setup, and do not time the refresh itself.

Long passes occur without the sampler and without pre-existing visible entries. The original sequence has no case timings, and this one began with group leaders on fcstor007 and fcstor008, compared with fcstor007 and fcstor009 originally. The two runs cannot isolate the sampler’s cost or determine why the original first pass was fast. No second control, placement set by us, or catalog trace was run.

## Ten largest differences in either direction

Ranked by absolute change of the median worker interval across mounts. Signed differences are pass 2 minus pass 1. The largest slowdown was `dir_many_files` at +1.385 s. The two longest cases both got faster.

| Case | Pass 1 ms | Pass 2 ms | Δ ms |
| --- | ---: | ---: | ---: |
| `virt_stats_readable` | 49194.883 | 46293.663 | -2901.220 |
| `virt_find_query` | 48536.701 | 45828.320 | -2708.381 |
| `dir_many_files` | 7710.954 | 9095.834 | 1384.880 |
| `concurrent_appends_two_proc` | 4909.970 | 5856.044 | 946.074 |
| `dir_readdir_while_unlink` | 512.973 | 1180.204 | 667.231 |
| `concurrent_write_and_readdir` | 2324.576 | 1801.601 | -522.975 |
| `dir_deep_nesting` | 826.746 | 1240.879 | 414.133 |
| `root_rename_dir_old_name_gone` | 42.604 | 435.690 | 393.086 |
| `concurrent_appends` | 9504.447 | 9830.640 | 326.193 |
| `truncate_big_o_trunc_honest` | 1699.920 | 1930.507 | 230.587 |

## Ten largest increases in worker time

For each test, take the median elapsed time across the seven mounts in each pass. Rank by pass 2 median minus pass 1 median, before rounding. The worker clock spans the test invocation and its directory setup. The parallel intervals overlap and cannot be added to explain wall time. Parent refers to the shared mount directory (root) or the fresh suite directory (base).

| Case | Parent | Pass 1 ms | Pass 2 ms | Δ ms | Pass 3 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| `dir_many_files` | base | 7710.954 | 9095.834 | 1384.880 | 6534.255 |
| `concurrent_appends_two_proc` | base | 4909.970 | 5856.044 | 946.074 | 1075.766 |
| `dir_readdir_while_unlink` | base | 512.973 | 1180.204 | 667.231 | 876.535 |
| `dir_deep_nesting` | base | 826.746 | 1240.879 | 414.133 | 1105.178 |
| `root_rename_dir_old_name_gone` | root | 42.604 | 435.690 | 393.086 | 59.354 |
| `concurrent_appends` | base | 9504.447 | 9830.640 | 326.193 | 2862.543 |
| `truncate_big_o_trunc_honest` | base | 1699.920 | 1930.507 | 230.587 | 1834.383 |
| `dir_readdir_listing` | base | 739.850 | 926.186 | 186.336 | 858.064 |
| `truncate_big_ftruncate_honest` | base | 1978.839 | 2109.414 | 130.575 | 1990.861 |
| `hardlink_rename_one_name` | base | 44.004 | 169.800 | 125.796 | 81.960 |

### Supervisor timing check

Ten largest increases by median launch-to-receipt interval. This alternate view includes interpreter startup, parent scheduling and worker-group cleanup.

| Case | Pass 1 ms | Pass 2 ms | Δ ms |
| --- | ---: | ---: | ---: |
| `dir_many_files` | 7814.523 | 9199.038 | 1384.515 |
| `concurrent_appends_two_proc` | 4989.872 | 5968.696 | 978.824 |
| `dir_readdir_while_unlink` | 622.214 | 1292.099 | 669.885 |
| `root_rename_dir_old_name_gone` | 160.732 | 567.204 | 406.472 |
| `dir_deep_nesting` | 925.301 | 1329.301 | 404.000 |
| `concurrent_appends` | 9633.487 | 9935.481 | 301.994 |
| `truncate_big_o_trunc_honest` | 1805.141 | 2005.655 | 200.514 |
| `truncate_big_ftruncate_honest` | 2055.733 | 2205.656 | 149.923 |
| `hardlink_shared_data` | 181.061 | 309.646 | 128.585 |
| `dir_readdir_listing` | 897.119 | 1015.159 | 118.040 |

## Instrumentation

`89505993326e368fa8afd797a75b3a8d545ea680` changes only `tests/posix/posix_suite.py`. With `EFS_POSIX_CASE_TIMING=1`, each worker records the monotonic start and finish around `invoke`, including creation of its test directory. The parent independently records launch through receipt before writing the case verdict. The second interval includes interpreter startup and supervisor scheduling, including a 50 ms polling step. A worker that never returns cannot supply a worker finish. Do not substitute its parent interval. Receipt lines go to each suite’s output file. The TSV format, test selection and deadlines stay unchanged.

Before launching workers the runner counts entries in the mount directory and in the newly created suite directory. Ordinary tests use the new directory as parent. Tests decorated with `@root` operate directly in the mount directory. Counts exclude dot and dot-dot. Concurrent mounts can create their own suite directories between measurements. A separate pre-launch snapshot on all seven paths gives the shared pass boundary.

## Local harness check

On the development Mac, the instrumented `basic_empty_file` and `root_mkdir_rmdir_immediate` each returned PASS, with the worker interval inside its parent interval, one existing mount-directory entry and zero new base entries. With timing disabled `basic_write_read` passed and emitted no timing lines. These checks used a temporary local directory and no EFS host. They verify the receipt format only.

```sh
# M is a private temporary directory with one pre-existing entry. OUT is outside it.
EFS_POSIX_CASE_TIMING=1 python3 tests/posix/posix_suite.py "$M" --filter basic_empty_file --jobs 1 --results "$OUT/base.tsv"
EFS_POSIX_CASE_TIMING=1 python3 tests/posix/posix_suite.py "$M" --filter root_mkdir_rmdir_immediate --jobs 1 --results "$OUT/root.tsv"
EFS_POSIX_CASE_TIMING=0 python3 tests/posix/posix_suite.py "$M" --filter basic_write_read --jobs 1 --results "$OUT/off.tsv"
```

## Repeat the control

Use the [Step 0 stock binaries and private cluster commands](step0.md#how-to-repeat-the-stock-measurements) on fcstor007, fcstor008 and fcstor009 with ports 24281–24283 checked by `ss -ltn`. The client is fcstor004, all four under performance holds, in screen via ORCD, with `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2`. Keep the original v1.0.2-alpha `4cdd730c418f` binaries for this control. Run the instrumented suite from the separate `89505993326e` tree sent by `send-src.sh`. No K279 transport change enters the suite. Start seven foreground mounts 60 s after formation, rotating the three member endpoints beginning with the seed. Check all seven have reported serving. Run exactly three passes on those same mounts with no status sampler and the original cleanup policy. The runner creates each base with a unique suffix.

```sh
export EFS_POSIX_CASE_TIMING=1
suite="$HOME/efs/src/89505993326e-astra105/tests/posix/posix_suite.py"
for j in 1 2 3; do
    python3 -c 'import sys,os; print([len(os.listdir(sys.argv[1]+"/m%d"%i)) for i in range(7)])' "$M"
    ids=()
    for i in 0 1 2 3 4 5 6; do
        python3 "$suite" "$M/m$i" --suite all --jobs 8 --timeout-s 30 --tag "$RUN-$j-m$i" \
            --results "$R/t$j-$i.tsv" > "$R/t$j-$i.out" 2>&1 &
        ids+=("$!")
    done
    for i in 0 1 2 3 4 5 6; do
        wait "${ids[i]}" || echo "check verdicts for $j m$i"
        grep -q '^# complete' "$R/t$j-$i.tsv" || exit 1
    done
done
```

For every pass, match `case-worker` to `case-parent` by mount and case name, then match both to the TSV verdict. Require ordered, nested timestamps. Divide nanoseconds by 1,000,000 for milliseconds. Use the TSV `# summary` duration for comparison with [the first run](step4-suite-pass.md). The full suite wall time includes additional cleanup.

## All test cases in registration order

Medians in milliseconds. The directory count table above gives each named parent’s entries for all three passes, by mount. Durations include the attempt returning SKIP on each mount.

| Case | Parent | Pass 1 ms | Pass 2 ms | Δ ms | Pass 3 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| `basic_write_read` | base | 50.576 | 49.600 | -0.976 | 43.569 |
| `basic_empty_file` | base | 33.992 | 43.003 | 9.011 | 24.460 |
| `basic_append` | base | 117.434 | 119.420 | 1.986 | 49.660 |
| `basic_oappend_flag` | base | 117.319 | 121.142 | 3.823 | 51.923 |
| `basic_seek_read` | base | 45.343 | 51.044 | 5.701 | 36.184 |
| `basic_overwrite_middle` | base | 67.484 | 71.702 | 4.218 | 48.096 |
| `basic_read_past_eof` | base | 32.253 | 57.309 | 25.056 | 32.086 |
| `basic_terminal_cp_cat` | base | 137.627 | 214.873 | 77.246 | 114.372 |
| `basic_dd_rw` | base | 74.489 | 99.375 | 24.886 | 83.945 |
| `basic_o_trunc` | base | 50.798 | 75.824 | 25.026 | 57.645 |
| `basic_pread_pwrite` | base | 47.279 | 73.734 | 26.455 | 49.680 |
| `basic_dup_write` | base | 24.208 | 39.325 | 15.117 | 24.879 |
| `basic_chunk_boundary` | base | 49.381 | 73.274 | 23.893 | 50.273 |
| `fsync_reopen_visible` | base | 38.474 | 59.927 | 21.453 | 47.172 |
| `basic_ftruncate_vs_truncate` | base | 48.606 | 80.887 | 32.281 | 69.693 |
| `truncate_big_ftruncate_honest` | base | 1978.839 | 2109.414 | 130.575 | 1990.861 |
| `truncate_big_o_trunc_honest` | base | 1699.920 | 1930.507 | 230.587 | 1834.383 |
| `basic_seek_end_then_write` | base | 42.961 | 61.256 | 18.295 | 53.299 |
| `basic_seek_cur_past_eof_write` | base | 30.281 | 39.735 | 9.454 | 36.894 |
| `basic_rdwr_no_reopen` | base | 21.638 | 28.691 | 7.053 | 28.448 |
| `trunc_shrink` | base | 33.962 | 48.784 | 14.822 | 54.032 |
| `trunc_grow_sparse` | base | 35.507 | 48.231 | 12.724 | 51.377 |
| `sparse_write_huge_offset` | base | 35.398 | 41.521 | 6.123 | 40.869 |
| `trunc_to_zero` | base | 30.311 | 41.156 | 10.845 | 46.023 |
| `sparse_st_blocks` | base | 27.432 | 31.947 | 4.515 | 36.573 |
| `dir_mkdir_rmdir` | base | 12.596 | 19.061 | 6.465 | 18.571 |
| `dir_mkdir_p_terminal` | base | 31.045 | 36.873 | 5.828 | 42.009 |
| `dir_readdir_listing` | base | 739.850 | 926.186 | 186.336 | 858.064 |
| `dir_rename_file` | base | 40.091 | 42.412 | 2.321 | 39.488 |
| `dir_rename_over_existing` | base | 50.294 | 62.104 | 11.810 | 61.126 |
| `dir_rename_dir_with_contents` | base | 48.315 | 54.461 | 6.146 | 58.483 |
| `dir_move_into_subdir` | base | 50.590 | 54.471 | 3.881 | 65.974 |
| `dir_rename_file_over_dir` | base | 25.752 | 34.363 | 8.611 | 32.062 |
| `dir_rename_dir_over_file` | base | 32.652 | 35.504 | 2.852 | 37.669 |
| `dir_rename_dir_over_nonempty` | base | 36.028 | 39.605 | 3.577 | 43.262 |
| `dir_rename_noreplace` | base | 48.360 | 68.812 | 20.452 | 73.625 |
| `dir_rename_noreplace_free_name` | base | 33.705 | 44.627 | 10.922 | 48.315 |
| `mknod_special_files_refused` | base | 17.489 | 26.890 | 9.401 | 39.985 |
| `dir_rename_exchange_preserves_both_files` | base | 50.971 | 58.185 | 7.214 | 66.685 |
| `dir_rename_symlink` | base | 37.247 | 46.515 | 9.268 | 53.268 |
| `root_rename_dir_old_name_gone` | root | 42.604 | 435.690 | 393.086 | 59.354 |
| `root_rename_file_old_name_gone` | root | 321.259 | 429.156 | 107.897 | 333.363 |
| `root_rename_from_subdir` | root | 309.260 | 359.191 | 49.931 | 288.290 |
| `root_rename_into_subdir` | root | 324.426 | 408.769 | 84.343 | 327.503 |
| `root_create_unlink_immediate` | root | 258.606 | 319.670 | 61.064 | 272.049 |
| `root_mkdir_rmdir_immediate` | root | 226.008 | 307.612 | 81.604 | 234.874 |
| `dir_deep_nesting` | base | 826.746 | 1240.879 | 414.133 | 1105.178 |
| `dir_many_files` | base | 7710.954 | 9095.834 | 1384.880 | 6534.255 |
| `dir_times_create` | base | 1081.974 | 1110.922 | 28.948 | 1110.510 |
| `dir_times_unlink` | base | 1082.811 | 1089.573 | 6.762 | 1104.155 |
| `dir_times_mkdir_rmdir` | base | 2136.133 | 2161.307 | 25.174 | 2160.827 |
| `dir_times_rename` | base | 3471.086 | 3496.419 | 25.333 | 3535.089 |
| `dir_times_link` | base | 1094.305 | 1127.539 | 33.234 | 1143.827 |
| `dir_times_write_no_bump` | base | 91.047 | 149.697 | 58.650 | 117.419 |
| `dir_dot_entries` | base | 12.929 | 18.808 | 5.879 | 40.237 |
| `dir_hidden_files` | base | 57.471 | 149.032 | 91.561 | 129.226 |
| `dir_mkdir_umask` | base | 5.857 | 20.958 | 15.101 | 15.907 |
| `dir_chmod_and_create_denied` | base | 14.223 | 43.632 | 29.409 | 60.524 |
| `dir_nlink` | base | 15.830 | 38.577 | 22.747 | 64.221 |
| `dir_readdir_while_unlink` | base | 512.973 | 1180.204 | 667.231 | 876.535 |
| `symlink_create_readlink` | base | 26.860 | 90.181 | 63.321 | 75.948 |
| `symlink_to_dir` | base | 33.893 | 118.054 | 84.161 | 81.871 |
| `symlink_dangling` | base | 10.286 | 35.630 | 25.344 | 47.807 |
| `symlink_chain` | base | 29.961 | 91.997 | 62.036 | 72.280 |
| `symlink_absolute` | base | 29.086 | 103.112 | 74.026 | 65.042 |
| `hardlink_basic` | base | 41.841 | 121.837 | 79.996 | 91.711 |
| `hardlink_shared_data` | base | 101.293 | 219.279 | 117.986 | 88.638 |
| `hardlink_unlink_one` | base | 42.818 | 157.745 | 114.927 | 91.166 |
| `hardlink_terminal_ln` | base | 28.236 | 110.694 | 82.458 | 57.797 |
| `hardlink_rename_one_name` | base | 44.004 | 169.800 | 125.796 | 81.960 |
| `symlink_unlink_keeps_target` | base | 28.670 | 102.440 | 73.770 | 48.459 |
| `symlink_relative_after_parent_rename` | base | 50.013 | 154.151 | 104.138 | 84.104 |
| `symlink_chmod_follows` | base | 30.087 | 117.301 | 87.214 | 48.315 |
| `attr_chmod` | base | 57.027 | 143.164 | 86.137 | 91.771 |
| `attr_chown_self` | base | 32.329 | 60.446 | 28.117 | 50.800 |
| `attr_utimens` | base | 35.268 | 69.722 | 34.454 | 58.620 |
| `attr_utimens_ns` | base | 33.666 | 72.184 | 38.518 | 46.869 |
| `attr_touch_terminal` | base | 38.518 | 57.612 | 19.094 | 45.023 |
| `attr_stat_fields` | base | 27.548 | 32.488 | 4.940 | 33.687 |
| `attr_umask_respected` | base | 8.989 | 14.688 | 5.699 | 16.272 |
| `attr_access` | base | 35.607 | 47.034 | 11.427 | 50.514 |
| `attr_ctime_after_chmod` | base | 87.858 | 93.905 | 6.047 | 98.781 |
| `perm_file_000_denied` | base | 44.259 | 41.501 | -2.758 | 54.936 |
| `perm_file_write_only` | base | 56.213 | 55.763 | -0.450 | 62.304 |
| `perm_file_read_only_ops` | base | 52.130 | 56.765 | 4.635 | 64.959 |
| `perm_owner_bits_not_other` | base | 36.376 | 37.439 | 1.063 | 45.898 |
| `perm_owner_bits_not_group` | base | 33.038 | 42.033 | 8.995 | 46.406 |
| `perm_create_mode_000_reopen` | base | 29.224 | 36.067 | 6.843 | 45.323 |
| `perm_open_fd_survives_chmod` | base | 73.653 | 79.141 | 5.488 | 74.490 |
| `perm_owner_chmod_restore` | base | 46.152 | 53.357 | 7.205 | 55.039 |
| `perm_owner_utime_readonly` | base | 53.186 | 53.037 | -0.149 | 49.643 |
| `perm_fchmod` | base | 26.235 | 31.100 | 4.865 | 27.684 |
| `perm_ftruncate_after_chmod` | base | 50.225 | 55.949 | 5.724 | 52.600 |
| `perm_access_rwx` | base | 51.034 | 55.892 | 4.858 | 58.654 |
| `perm_exec_denied_no_x` | base | 32.582 | 37.245 | 4.663 | 37.647 |
| `perm_exec_allowed_with_x` | base | 103.568 | 105.969 | 2.401 | 103.262 |
| `perm_suid_sgid_sticky_stored` | base | 60.662 | 60.795 | 0.133 | 61.324 |
| `perm_setgid_directory_inheritance` | base | 50.951 | 53.261 | 2.310 | 55.186 |
| `perm_sticky_owner_can_unlink` | base | 40.666 | 38.809 | -1.857 | 41.343 |
| `perm_chown_other_uid_denied` | base | 37.314 | 32.438 | -4.876 | 31.217 |
| `perm_chown_other_gid_denied` | base | 33.227 | 30.536 | -2.691 | 32.208 |
| `perm_dir_readonly_mutate` | base | 66.924 | 64.727 | -2.197 | 65.067 |
| `perm_dir_no_x_search` | base | 23.374 | 43.197 | 19.823 | 39.681 |
| `perm_dir_no_r_list` | base | 42.355 | 41.081 | -1.274 | 47.640 |
| `perm_dir_wx_no_r` | base | 52.286 | 46.842 | -5.444 | 52.576 |
| `perm_dir_000_restore` | base | 40.316 | 41.854 | 1.538 | 40.442 |
| `perm_unlink_mode_000_file` | base | 39.316 | 40.938 | 1.622 | 36.611 |
| `perm_nested_parent_no_x` | base | 40.669 | 45.877 | 5.208 | 49.037 |
| `perm_rename_into_readonly_dir` | base | 45.300 | 38.154 | -7.146 | 42.895 |
| `perm_symlink_target_denied` | base | 34.475 | 34.638 | 0.163 | 32.956 |
| `perm_hardlink_shares_mode` | base | 48.885 | 44.586 | -4.299 | 51.320 |
| `names_crazy_roundtrip` | base | 1072.257 | 1110.808 | 38.551 | 1010.287 |
| `names_dash_prefix_terminal` | base | 45.606 | 45.604 | -0.002 | 43.742 |
| `names_too_long_component` | base | 4.624 | 6.183 | 1.559 | 5.904 |
| `names_reserved_dots` | base | 6.398 | 6.220 | -0.178 | 7.842 |
| `names_near_path_max` | base | 171.862 | 158.589 | -13.273 | 174.071 |
| `names_near_path_max_dir` | base | 137.874 | 134.638 | -3.236 | 154.462 |
| `names_path_too_long` | base | 112.666 | 105.953 | -6.713 | 130.545 |
| `names_control_and_high_bytes` | base | 348.580 | 339.009 | -9.571 | 339.759 |
| `names_unicode_nfc_nfd_coexist` | base | 58.185 | 53.008 | -5.177 | 53.257 |
| `names_crazy_dirs` | base | 2291.362 | 2190.712 | -100.650 | 1615.657 |
| `dir_deep_nesting_beyond_64` | base | 665.919 | 677.732 | 11.813 | 729.639 |
| `content_random_roundtrip` | base | 501.133 | 587.863 | 86.730 | 509.914 |
| `content_all_byte_values` | base | 64.923 | 58.587 | -6.336 | 60.879 |
| `content_whitespace_and_line_endings` | base | 117.479 | 144.573 | 27.094 | 117.964 |
| `content_nul_and_control` | base | 39.151 | 47.736 | 8.585 | 39.130 |
| `content_random_overwrite_append` | base | 140.553 | 142.470 | 1.917 | 115.194 |
| `content_random_large_multichunk` | base | 194.233 | 165.675 | -28.558 | 199.076 |
| `err_mkdir_existing` | base | 13.278 | 13.755 | 0.477 | 22.342 |
| `err_rmdir_nonempty` | base | 65.943 | 62.382 | -3.561 | 84.335 |
| `err_rmdir_a_file` | base | 33.484 | 32.040 | -1.444 | 41.281 |
| `err_open_dir_for_write` | base | 11.786 | 13.567 | 1.781 | 21.350 |
| `err_read_from_dir` | base | 15.360 | 13.751 | -1.609 | 15.126 |
| `err_create_excl_existing` | base | 33.063 | 33.175 | 0.112 | 35.219 |
| `err_rename_dir_into_itself` | base | 27.029 | 28.449 | 1.420 | 29.465 |
| `err_hardlink_to_dir` | base | 22.104 | 16.349 | -5.755 | 17.806 |
| `err_unlink_nonexistent` | base | 10.544 | 8.816 | -1.728 | 9.669 |
| `err_hardlink_nonexistent_src` | base | 14.600 | 10.057 | -4.543 | 9.688 |
| `err_write_readonly_file` | base | 46.574 | 47.339 | 0.765 | 43.274 |
| `err_symlink_loop` | base | 39.589 | 37.531 | -2.058 | 40.592 |
| `err_create_under_a_file` | base | 36.807 | 40.512 | 3.705 | 34.518 |
| `err_chdir_into_file` | base | 18.101 | 22.467 | 4.366 | 42.598 |
| `err_stat_nonexistent` | base | 8.219 | 12.322 | 4.103 | 9.234 |
| `err_unlink_a_directory` | base | 15.851 | 19.810 | 3.959 | 17.606 |
| `err_rmdir_dot_dotdot` | base | 15.932 | 17.574 | 1.642 | 16.984 |
| `fsync_write` | base | 52.706 | 49.826 | -2.880 | 39.558 |
| `fdatasync_write` | base | 43.589 | 35.123 | -8.466 | 38.078 |
| `fsync_dir` | base | 40.781 | 38.073 | -2.708 | 39.100 |
| `unlink_open_file` | base | 26.296 | 34.245 | 7.949 | 30.392 |
| `flock_basic` | base | 62.117 | 45.532 | -16.585 | 42.921 |
| `fcntl_lock_basic` | base | 69.283 | 44.763 | -24.520 | 38.899 |
| `flock_shared_then_exclusive` | base | 72.919 | 56.239 | -16.680 | 48.080 |
| `flock_two_proc_exclusive` | base | 105.918 | 95.136 | -10.782 | 93.241 |
| `fcntl_byte_range_lock` | base | 568.818 | 560.265 | -8.553 | 505.801 |
| `mmap_write_read` | base | 42.912 | 41.832 | -1.080 | 38.969 |
| `mmap_private_not_visible` | base | 60.703 | 52.928 | -7.775 | 52.999 |
| `statfs_sane` | base | 18.550 | 13.718 | -4.832 | 16.785 |
| `concurrent_creates_same_dir` | base | 2647.283 | 2503.870 | -143.413 | 952.496 |
| `concurrent_appends` | base | 9504.447 | 9830.640 | 326.193 | 2862.543 |
| `concurrent_appends_two_proc` | base | 4909.970 | 5856.044 | 946.074 | 1075.766 |
| `concurrent_writes_disjoint` | base | 108.949 | 137.732 | 28.783 | 89.793 |
| `concurrent_create_unlink_two_proc` | base | 2734.706 | 2528.646 | -206.060 | 1285.008 |
| `concurrent_write_and_readdir` | base | 2324.576 | 1801.601 | -522.975 | 906.986 |
| `virt_stats_readable` | base | 49194.883 | 46293.663 | -2901.220 | 45412.344 |
| `virt_find_query` | base | 48536.701 | 45828.320 | -2708.381 | 45318.337 |
| `virt_find_not_a_real_dir` | base | 18.312 | 8.700 | -9.612 | 14.102 |
| `opt_fallocate` | base | 93.953 | 93.343 | -0.610 | 96.430 |
| `opt_xattr` | base | 50.064 | 32.568 | -17.496 | 63.613 |
| `opt_seek_hole_data` | base | 62.018 | 66.303 | 4.285 | 62.871 |
| `opt_copy_file_range` | base | 73.939 | 66.666 | -7.273 | 72.509 |
| `opt_openat` | base | 65.901 | 47.709 | -18.192 | 51.945 |
| `flock_second_fd_exclusive` | base | 40.180 | 54.461 | 14.281 | 42.180 |
| `direct_aligned_rdwr` | base | 37.247 | 45.825 | 8.578 | 51.702 |
| `direct_unaligned_einval` | base | 32.122 | 27.470 | -4.652 | 37.269 |
| `direct_rmw_4k_in_chunk` | base | 28.355 | 31.788 | 3.433 | 28.264 |
| `small_then_grow_past_chunk` | base | 68.934 | 82.690 | 13.756 | 88.449 |
| `writev_readv_chunk_straddle` | base | 27.097 | 31.654 | 4.557 | 49.228 |
| `zero_length_write` | base | 30.514 | 57.456 | 26.942 | 41.127 |
| `fcntl_setfl_oappend` | base | 82.530 | 82.883 | 0.353 | 66.946 |
| `two_fds_size_mtime` | base | 18.106 | 25.091 | 6.985 | 24.249 |
| `trunc_open_other_fd` | base | 42.231 | 56.813 | 14.582 | 49.235 |
| `link_across_dirs` | base | 50.500 | 70.541 | 20.041 | 60.631 |
| `last_link_unlink_other_dir` | base | 57.793 | 92.299 | 34.506 | 63.721 |
| `nlink_after_unlink_open` | base | 21.252 | 28.777 | 7.525 | 23.386 |
| `o_nofollow` | base | 24.599 | 24.050 | -0.549 | 30.554 |
| `o_directory` | base | 25.510 | 25.802 | 0.292 | 32.774 |
| `ctime_on_link_rename` | base | 2232.638 | 2249.348 | 16.710 | 2248.348 |
| `st_ino_unique_hardlink_same` | base | 37.798 | 57.646 | 19.848 | 50.457 |
| `create_excl_two_proc` | base | 34.387 | 52.209 | 17.822 | 52.624 |
| `concurrent_overlap_write` | base | 50.168 | 47.264 | -2.904 | 55.532 |
| `fstat_size_after_write` | base | 13.828 | 18.839 | 5.011 | 23.403 |
| `trunc_shrink_same_fd` | base | 28.568 | 38.498 | 9.930 | 37.995 |
| `unlink_open_then_recreate` | base | 41.002 | 63.492 | 22.490 | 46.325 |
| `rename_to_self` | base | 27.813 | 30.775 | 2.962 | 38.427 |
| `rename_empty_over_empty_dir` | base | 23.503 | 23.846 | 0.343 | 28.280 |
| `lstat_symlink_size` | base | 6.250 | 14.485 | 8.235 | 9.328 |
| `chmod_preserves_mtime` | base | 32.274 | 45.417 | 13.143 | 37.536 |
| `unlink_recreate_new_ino` | base | 36.346 | 44.419 | 8.073 | 37.613 |
| `case_sensitive_names` | base | 37.211 | 46.451 | 9.240 | 42.784 |
| `o_append_pwrite_absolute` | base | 77.268 | 109.290 | 32.022 | 50.197 |
| `linux_append_pwrite_characterization` | base | 74.651 | 76.760 | 2.109 | 48.536 |
| `two_fds_independent_offset` | base | 29.681 | 31.548 | 1.867 | 39.261 |
| `dir_nlink_after_rmdir_child` | base | 11.146 | 11.181 | 0.035 | 17.538 |
| `access_f_ok_after_unlink` | base | 18.777 | 17.707 | -1.070 | 27.623 |
| `write_hole_pread_zeros` | base | 14.545 | 10.649 | -3.896 | 16.220 |
| `hardlink_three_names` | base | 56.968 | 69.225 | 12.257 | 77.617 |
| `rename_file_over_symlink` | base | 45.710 | 64.131 | 18.421 | 60.817 |
| `flock_unlock_on_close` | base | 41.822 | 37.476 | -4.346 | 39.237 |
| `mkdirat_unlinkat` | base | 83.510 | 82.390 | -1.120 | 63.673 |
| `trailing_slash_on_file` | base | 18.935 | 20.739 | 1.804 | 19.293 |
| `creat_existing_dir_eisdir` | base | 8.464 | 7.101 | -1.363 | 5.598 |
| `fsync_then_fstat_size` | base | 17.647 | 21.357 | 3.710 | 23.753 |
| `chdir_dotdot_after_mkdir` | base | 21.740 | 37.045 | 15.305 | 83.412 |
| `mtime_bumps_on_write` | base | 95.358 | 97.329 | 1.971 | 76.259 |
| `dir_times_bump_on_child_mutation` | base | 3203.950 | 3205.477 | 1.527 | 3210.404 |
| `rename_readdir_lookup_consistent` | base | 43.060 | 43.336 | 0.276 | 42.759 |
| `rename_dir_same_parent` | base | 27.907 | 32.373 | 4.466 | 26.903 |
| `link_of_symlink` | base | 35.351 | 28.601 | -6.750 | 29.892 |
| `link_of_symlink_follow` | base | 34.924 | 38.540 | 3.616 | 36.846 |
| `link_of_symlink_dangling` | base | 26.070 | 23.820 | -2.250 | 19.759 |
| `concurrent_extend_high_then_low` | base | 68.760 | 74.618 | 5.858 | 67.962 |
| `mtime_monotonic_many_writes` | base | 4491.319 | 4528.530 | 37.211 | 890.552 |
| `trunc_zero_then_high_pwrite` | base | 46.850 | 43.693 | -3.157 | 39.664 |
| `write_beyond_eof_then_seek_end` | base | 12.375 | 13.599 | 1.224 | 15.040 |

## Per-mount worker durations

Each cell is pass 1 / pass 2 in milliseconds. These are durations from the worker receipts. Monotonic start and finish values in nanoseconds remain in the 21 retained output files.

| Case | m0 | m1 | m2 | m3 | m4 | m5 | m6 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `basic_write_read` | 41.208 / 29.431 | 57.832 / 49.600 | 49.639 / 31.307 | 50.576 / 48.542 | 39.831 / 99.396 | 57.419 / 52.764 | 82.262 / 53.710 |
| `basic_empty_file` | 15.234 / 43.003 | 36.357 / 32.083 | 14.421 / 20.806 | 37.792 / 20.657 | 32.414 / 48.496 | 45.839 / 46.150 | 33.992 / 68.581 |
| `basic_append` | 73.764 / 56.523 | 135.119 / 119.420 | 55.134 / 36.495 | 58.482 / 55.625 | 122.180 / 123.000 | 117.434 / 137.254 | 131.092 / 140.614 |
| `basic_oappend_flag` | 79.365 / 51.863 | 117.319 / 130.563 | 66.875 / 42.790 | 46.260 / 47.098 | 120.270 / 137.552 | 132.557 / 177.724 | 141.317 / 121.142 |
| `basic_seek_read` | 54.662 / 38.396 | 60.716 / 51.044 | 45.343 / 25.931 | 36.393 / 42.690 | 70.049 / 53.712 | 39.808 / 55.526 | 29.202 / 95.436 |
| `basic_overwrite_middle` | 46.674 / 31.841 | 67.484 / 71.702 | 72.831 / 38.522 | 63.559 / 41.248 | 99.115 / 116.520 | 85.429 / 118.725 | 51.012 / 90.598 |
| `basic_read_past_eof` | 27.532 / 39.184 | 51.935 / 57.309 | 32.253 / 36.441 | 32.136 / 31.627 | 42.738 / 77.034 | 30.220 / 82.108 | 45.623 / 61.569 |
| `basic_terminal_cp_cat` | 117.679 / 91.855 | 202.987 / 226.048 | 108.163 / 85.850 | 90.199 / 92.512 | 218.426 / 214.873 | 200.766 / 234.283 | 137.627 / 234.944 |
| `basic_dd_rw` | 62.992 / 61.845 | 104.963 / 112.495 | 68.013 / 68.391 | 78.543 / 91.612 | 108.734 / 99.375 | 74.489 / 106.549 | 69.555 / 121.290 |
| `basic_o_trunc` | 50.798 / 51.621 | 52.310 / 102.949 | 47.257 / 44.331 | 44.259 / 65.619 | 55.656 / 88.478 | 71.538 / 90.739 | 47.483 / 75.824 |
| `basic_pread_pwrite` | 39.325 / 50.641 | 64.041 / 100.825 | 47.279 / 69.711 | 44.467 / 63.183 | 48.589 / 81.323 | 71.466 / 73.734 | 43.990 / 110.093 |
| `basic_dup_write` | 19.321 / 21.377 | 24.208 / 30.523 | 22.809 / 34.599 | 20.004 / 39.325 | 33.169 / 41.789 | 29.632 / 47.433 | 35.702 / 44.920 |
| `basic_chunk_boundary` | 32.990 / 59.603 | 50.368 / 73.274 | 49.381 / 79.208 | 33.454 / 71.847 | 53.785 / 52.777 | 41.176 / 74.770 | 66.127 / 115.309 |
| `fsync_reopen_visible` | 33.474 / 34.276 | 33.495 / 63.823 | 29.375 / 57.128 | 48.044 / 55.975 | 38.474 / 59.927 | 50.670 / 74.982 | 47.771 / 75.644 |
| `basic_ftruncate_vs_truncate` | 45.225 / 79.642 | 43.069 / 85.505 | 39.821 / 70.403 | 48.606 / 79.418 | 62.876 / 85.632 | 50.474 / 80.887 | 60.222 / 118.339 |
| `truncate_big_ftruncate_honest` | 1978.839 / 2109.414 | 1968.522 / 2129.931 | 1796.559 / 1826.807 | 2073.641 / 2020.071 | 2014.376 / 2111.797 | 1315.762 / 2007.233 | 1989.177 / 2139.514 |
| `truncate_big_o_trunc_honest` | 1699.920 / 1901.763 | 1811.798 / 1936.252 | 1504.914 / 1581.568 | 1682.225 / 1855.534 | 1760.065 / 1954.593 | 1557.423 / 1930.507 | 1789.625 / 2010.648 |
| `basic_seek_end_then_write` | 42.011 / 59.379 | 35.406 / 74.698 | 46.427 / 52.744 | 45.129 / 52.028 | 39.055 / 74.087 | 42.961 / 61.256 | 43.238 / 65.452 |
| `basic_seek_cur_past_eof_write` | 37.005 / 38.820 | 30.281 / 44.909 | 36.346 / 39.735 | 28.972 / 38.846 | 21.765 / 52.317 | 28.893 / 30.967 | 32.239 / 40.641 |
| `basic_rdwr_no_reopen` | 25.015 / 19.279 | 17.122 / 32.116 | 21.638 / 21.337 | 18.706 / 29.135 | 18.639 / 47.126 | 29.391 / 28.220 | 22.398 / 28.691 |
| `trunc_shrink` | 33.962 / 44.354 | 46.910 / 43.573 | 36.869 / 52.391 | 33.057 / 51.842 | 44.278 / 69.434 | 33.796 / 48.784 | 30.399 / 48.208 |
| `trunc_grow_sparse` | 32.912 / 49.127 | 36.240 / 48.231 | 35.507 / 49.857 | 34.142 / 41.196 | 37.432 / 54.268 | 43.234 / 42.277 | 29.141 / 43.791 |
| `sparse_write_huge_offset` | 26.503 / 46.762 | 35.315 / 38.391 | 25.790 / 41.521 | 49.337 / 33.440 | 35.398 / 59.948 | 44.160 / 47.213 | 37.487 / 33.656 |
| `trunc_to_zero` | 32.597 / 45.542 | 30.311 / 39.865 | 29.030 / 30.835 | 36.467 / 36.626 | 28.159 / 47.899 | 30.101 / 42.613 | 32.212 / 41.156 |
| `sparse_st_blocks` | 29.869 / 30.733 | 25.816 / 34.920 | 27.432 / 28.590 | 35.428 / 36.934 | 26.989 / 35.029 | 30.434 / 31.947 | 19.965 / 31.346 |
| `dir_mkdir_rmdir` | 11.790 / 27.656 | 12.596 / 19.262 | 33.456 / 13.377 | 19.812 / 14.345 | 15.131 / 12.976 | 10.607 / 19.061 | 9.469 / 21.241 |
| `dir_mkdir_p_terminal` | 27.075 / 20.920 | 30.021 / 46.885 | 27.597 / 22.340 | 50.105 / 36.873 | 31.045 / 31.139 | 57.040 / 37.451 | 47.993 / 36.984 |
| `dir_readdir_listing` | 607.631 / 719.981 | 934.445 / 963.543 | 685.704 / 692.627 | 716.597 / 754.478 | 893.342 / 927.493 | 739.850 / 1048.309 | 914.172 / 926.186 |
| `dir_rename_file` | 40.091 / 28.117 | 36.188 / 44.800 | 40.128 / 39.236 | 36.890 / 30.675 | 41.786 / 48.700 | 35.168 / 42.437 | 41.315 / 42.412 |
| `dir_rename_over_existing` | 40.815 / 52.207 | 53.399 / 73.297 | 43.279 / 42.693 | 45.439 / 52.889 | 50.294 / 65.121 | 62.381 / 69.136 | 53.112 / 62.104 |
| `dir_rename_dir_with_contents` | 36.422 / 41.167 | 53.028 / 61.249 | 43.446 / 37.348 | 39.933 / 48.644 | 54.071 / 55.635 | 53.356 / 69.413 | 48.315 / 54.461 |
| `dir_move_into_subdir` | 40.113 / 42.895 | 58.977 / 57.379 | 40.869 / 44.751 | 50.590 / 54.471 | 64.076 / 50.304 | 49.183 / 66.240 | 56.678 / 54.774 |
| `dir_rename_file_over_dir` | 23.445 / 35.490 | 28.845 / 34.609 | 25.752 / 25.086 | 24.255 / 26.980 | 30.597 / 27.903 | 34.188 / 57.348 | 23.856 / 34.363 |
| `dir_rename_dir_over_file` | 23.482 / 26.895 | 35.135 / 39.117 | 23.819 / 27.034 | 32.652 / 28.452 | 35.727 / 38.068 | 34.985 / 40.850 | 28.423 / 35.504 |
| `dir_rename_dir_over_nonempty` | 22.476 / 29.794 | 35.008 / 45.957 | 36.028 / 27.267 | 37.045 / 39.427 | 43.829 / 39.605 | 31.824 / 49.317 | 39.317 / 44.885 |
| `dir_rename_noreplace` | 48.360 / 44.125 | 53.393 / 77.028 | 40.299 / 49.204 | 50.166 / 54.743 | 42.259 / 73.399 | 44.187 / 72.234 | 48.511 / 68.812 |
| `dir_rename_noreplace_free_name` | 33.428 / 35.923 | 40.456 / 46.828 | 28.774 / 27.934 | 39.763 / 44.627 | 28.090 / 53.676 | 33.705 / 35.714 | 35.242 / 50.651 |
| `mknod_special_files_refused` | 18.687 / 22.663 | 17.289 / 32.063 | 16.135 / 26.890 | 17.334 / 26.292 | 25.115 / 39.086 | 18.582 / 25.637 | 17.489 / 43.246 |
| `dir_rename_exchange_preserves_both_files` | 41.863 / 48.975 | 46.865 / 65.308 | 53.415 / 51.337 | 50.971 / 58.185 | 51.606 / 69.360 | 50.959 / 57.650 | 52.661 / 67.274 |
| `dir_rename_symlink` | 32.491 / 37.207 | 38.054 / 52.625 | 36.282 / 39.645 | 42.917 / 46.515 | 40.299 / 61.831 | 37.247 / 41.322 | 35.273 / 54.869 |
| `root_rename_dir_old_name_gone` | 109.589 / 435.690 | 26.178 / 473.866 | 19.082 / 388.168 | 42.604 / 46.399 | 446.689 / 477.498 | 211.128 / 492.834 | 37.696 / 376.415 |
| `root_rename_file_old_name_gone` | 109.330 / 429.156 | 456.737 / 445.750 | 321.259 / 327.710 | 266.862 / 324.652 | 423.982 / 492.861 | 226.934 / 471.051 | 465.820 / 376.463 |
| `root_rename_from_subdir` | 102.254 / 359.191 | 442.701 / 391.632 | 309.260 / 333.490 | 259.135 / 296.515 | 392.372 / 397.426 | 182.237 / 420.291 | 396.074 / 335.051 |
| `root_rename_into_subdir` | 57.952 / 408.769 | 465.729 / 419.220 | 324.426 / 390.309 | 279.022 / 299.473 | 394.193 / 416.448 | 191.730 / 464.508 | 416.503 / 316.294 |
| `root_create_unlink_immediate` | 34.818 / 319.670 | 438.092 / 380.849 | 250.632 / 315.531 | 258.606 / 266.645 | 378.889 / 374.988 | 159.525 / 415.185 | 342.714 / 280.751 |
| `root_mkdir_rmdir_immediate` | 19.518 / 307.612 | 435.856 / 329.030 | 226.008 / 269.278 | 168.562 / 217.452 | 313.256 / 326.219 | 123.755 / 364.455 | 350.968 / 262.740 |
| `dir_deep_nesting` | 646.709 / 767.531 | 920.308 / 1317.481 | 705.372 / 732.627 | 851.031 / 879.593 | 826.746 / 1279.887 | 795.195 / 1520.057 | 890.464 / 1240.879 |
| `dir_many_files` | 5090.374 / 6048.112 | 8507.279 / 9648.643 | 5247.156 / 6049.668 | 5350.468 / 6285.037 | 8127.441 / 9709.079 | 7710.954 / 9816.098 | 8161.899 / 9095.834 |
| `dir_times_create` | 1083.439 / 1089.853 | 1079.768 / 1128.322 | 1077.556 / 1086.126 | 1077.558 / 1088.468 | 1082.676 / 1131.630 | 1084.756 / 1128.053 | 1081.974 / 1110.922 |
| `dir_times_unlink` | 1079.757 / 1088.962 | 1078.937 / 1088.897 | 1077.918 / 1089.573 | 1084.062 / 1092.066 | 1082.811 / 1096.489 | 1085.473 / 1103.749 | 1084.218 / 1086.166 |
| `dir_times_mkdir_rmdir` | 2133.877 / 2163.502 | 2134.965 / 2146.758 | 2134.956 / 2164.331 | 2136.133 / 2161.307 | 2137.905 / 2149.822 | 2137.742 / 2162.258 | 2138.517 / 2138.407 |
| `dir_times_rename` | 3472.062 / 3494.556 | 3511.517 / 3490.241 | 3453.583 / 3487.110 | 3471.086 / 3496.419 | 3485.078 / 3536.463 | 3469.177 / 3530.661 | 3470.319 / 3520.079 |
| `dir_times_link` | 1086.427 / 1104.767 | 1096.929 / 1127.539 | 1087.925 / 1101.108 | 1096.643 / 1109.785 | 1094.305 / 1132.452 | 1097.212 / 1183.490 | 1093.714 / 1127.780 |
| `dir_times_write_no_bump` | 84.821 / 92.983 | 99.319 / 151.117 | 86.798 / 95.585 | 91.047 / 96.466 | 90.193 / 159.733 | 96.252 / 167.674 | 92.867 / 149.697 |
| `dir_dot_entries` | 11.052 / 11.215 | 12.508 / 18.808 | 13.116 / 11.548 | 12.231 / 35.100 | 13.628 / 34.552 | 12.929 / 48.302 | 13.646 / 18.548 |
| `dir_hidden_files` | 57.579 / 95.046 | 56.017 / 150.182 | 56.530 / 100.696 | 62.140 / 101.025 | 51.299 / 189.637 | 58.826 / 203.206 | 57.471 / 149.032 |
| `dir_mkdir_umask` | 4.165 / 14.543 | 6.286 / 24.826 | 118.776 / 23.767 | 2.993 / 13.312 | 5.857 / 20.958 | 13.623 / 30.537 | 3.005 / 17.640 |
| `dir_chmod_and_create_denied` | 13.891 / 36.230 | 14.876 / 42.778 | 12.011 / 37.852 | 14.223 / 43.870 | 14.583 / 67.481 | 18.830 / 104.893 | 13.137 / 43.632 |
| `dir_nlink` | 12.006 / 36.655 | 16.043 / 33.961 | 13.003 / 38.577 | 15.834 / 48.253 | 13.497 / 59.001 | 15.830 / 70.119 | 16.616 / 32.694 |
| `dir_readdir_while_unlink` | 434.313 / 738.478 | 518.451 / 1317.813 | 446.493 / 744.645 | 459.160 / 884.297 | 515.197 / 1393.864 | 512.973 / 1180.204 | 525.191 / 1378.363 |
| `symlink_create_readlink` | 24.618 / 47.464 | 31.500 / 110.789 | 26.860 / 44.770 | 23.177 / 68.158 | 26.561 / 114.285 | 27.115 / 132.503 | 29.376 / 90.181 |
| `symlink_to_dir` | 30.662 / 52.618 | 34.845 / 121.680 | 22.400 / 48.351 | 34.241 / 54.768 | 32.062 / 124.596 | 34.871 / 151.044 | 33.893 / 118.054 |
| `symlink_dangling` | 7.533 / 35.630 | 10.037 / 25.744 | 8.571 / 32.899 | 11.289 / 24.462 | 10.286 / 42.410 | 15.331 / 87.484 | 10.369 / 48.815 |
| `symlink_chain` | 24.731 / 48.649 | 33.203 / 91.997 | 26.763 / 52.033 | 29.961 / 66.804 | 42.318 / 123.601 | 31.157 / 148.392 | 29.797 / 106.095 |
| `symlink_absolute` | 21.266 / 49.752 | 29.086 / 103.112 | 24.816 / 47.791 | 30.670 / 58.974 | 34.193 / 118.741 | 28.343 / 117.960 | 30.271 / 104.961 |
| `hardlink_basic` | 32.722 / 77.947 | 40.005 / 130.088 | 31.127 / 82.074 | 41.841 / 121.837 | 43.667 / 181.957 | 55.737 / 172.929 | 43.267 / 121.471 |
| `hardlink_shared_data` | 42.535 / 108.022 | 101.585 / 246.887 | 39.766 / 113.171 | 47.062 / 117.778 | 107.326 / 269.559 | 101.293 / 242.400 | 104.132 / 219.279 |
| `hardlink_unlink_one` | 36.291 / 111.559 | 48.302 / 183.820 | 43.073 / 113.245 | 42.818 / 109.769 | 64.883 / 197.331 | 38.940 / 183.636 | 41.525 / 157.745 |
| `hardlink_terminal_ln` | 27.678 / 89.692 | 43.769 / 110.694 | 28.044 / 84.710 | 28.236 / 96.723 | 27.617 / 139.103 | 49.969 / 117.795 | 32.942 / 126.823 |
| `hardlink_rename_one_name` | 37.925 / 121.187 | 46.063 / 169.800 | 44.004 / 116.100 | 36.918 / 110.379 | 42.516 / 189.498 | 50.522 / 215.488 | 71.123 / 176.440 |
| `symlink_unlink_keeps_target` | 26.006 / 62.251 | 27.912 / 121.516 | 39.413 / 67.657 | 34.540 / 71.535 | 34.755 / 102.440 | 27.871 / 143.505 | 28.670 / 107.285 |
| `symlink_relative_after_parent_rename` | 42.620 / 100.645 | 50.996 / 213.603 | 50.013 / 97.388 | 52.276 / 122.129 | 45.115 / 222.336 | 53.987 / 154.151 | 47.969 / 172.339 |
| `symlink_chmod_follows` | 31.503 / 61.049 | 34.024 / 131.851 | 22.949 / 69.550 | 28.225 / 83.479 | 29.971 / 132.837 | 31.265 / 117.301 | 30.087 / 119.400 |
| `attr_chmod` | 56.527 / 127.020 | 67.641 / 253.297 | 63.390 / 128.962 | 58.225 / 143.164 | 54.170 / 210.620 | 57.027 / 73.516 | 54.389 / 246.031 |
| `attr_chown_self` | 26.872 / 55.989 | 71.117 / 130.456 | 29.494 / 58.147 | 32.917 / 60.446 | 30.813 / 125.222 | 36.459 / 40.970 | 32.329 / 125.914 |
| `attr_utimens` | 32.980 / 66.879 | 69.506 / 102.215 | 31.478 / 69.722 | 31.980 / 66.283 | 35.268 / 98.292 | 40.805 / 46.553 | 41.540 / 163.960 |
| `attr_utimens_ns` | 31.926 / 61.373 | 51.540 / 72.184 | 33.124 / 73.124 | 31.584 / 73.961 | 73.461 / 45.715 | 33.666 / 40.533 | 36.063 / 162.429 |
| `attr_touch_terminal` | 32.840 / 66.487 | 49.096 / 54.137 | 38.518 / 71.691 | 37.856 / 66.152 | 57.909 / 49.094 | 42.191 / 40.050 | 34.320 / 57.612 |
| `attr_stat_fields` | 21.843 / 44.614 | 31.019 / 29.843 | 18.821 / 42.968 | 25.655 / 42.160 | 66.247 / 24.476 | 27.548 / 31.737 | 63.294 / 32.488 |
| `attr_umask_respected` | 6.629 / 20.670 | 8.989 / 7.768 | 17.471 / 7.682 | 9.034 / 30.580 | 5.804 / 11.338 | 33.255 / 22.127 | 7.917 / 14.688 |
| `attr_access` | 27.445 / 64.818 | 37.858 / 32.714 | 35.305 / 62.997 | 26.481 / 60.516 | 73.526 / 36.210 | 35.607 / 33.700 | 56.575 / 47.034 |
| `attr_ctime_after_chmod` | 78.319 / 111.553 | 87.858 / 75.490 | 81.176 / 116.272 | 87.127 / 105.350 | 91.753 / 81.845 | 93.819 / 87.161 | 107.425 / 93.905 |
| `perm_file_000_denied` | 32.491 / 75.565 | 47.495 / 37.829 | 32.609 / 84.369 | 49.191 / 77.916 | 44.205 / 41.501 | 44.259 / 33.709 | 50.959 / 34.847 |
| `perm_file_write_only` | 45.099 / 82.017 | 56.213 / 50.368 | 43.799 / 74.236 | 47.507 / 96.095 | 60.335 / 42.212 | 89.881 / 55.763 | 60.514 / 45.174 |
| `perm_file_read_only_ops` | 48.894 / 91.962 | 48.480 / 56.765 | 52.130 / 92.210 | 44.045 / 101.750 | 57.784 / 46.359 | 65.717 / 54.163 | 54.383 / 46.931 |
| `perm_owner_bits_not_other` | 36.376 / 65.597 | 31.417 / 32.335 | 27.567 / 70.200 | 34.494 / 83.531 | 42.265 / 26.879 | 46.582 / 37.439 | 40.057 / 31.311 |
| `perm_owner_bits_not_group` | 26.459 / 52.457 | 33.038 / 33.464 | 31.349 / 62.473 | 29.927 / 70.371 | 37.119 / 31.065 | 44.998 / 42.033 | 41.250 / 31.671 |
| `perm_create_mode_000_reopen` | 22.227 / 59.459 | 25.278 / 36.067 | 29.224 / 62.676 | 51.554 / 67.906 | 29.075 / 29.844 | 37.030 / 29.169 | 36.521 / 25.877 |
| `perm_open_fd_survives_chmod` | 69.810 / 96.938 | 59.823 / 68.823 | 114.491 / 97.124 | 115.234 / 101.251 | 68.158 / 70.436 | 75.481 / 71.868 | 73.653 / 79.141 |
| `perm_owner_chmod_restore` | 36.426 / 62.354 | 43.396 / 46.471 | 51.570 / 65.869 | 66.559 / 55.251 | 46.152 / 53.357 | 53.434 / 46.895 | 40.408 / 36.956 |
| `perm_owner_utime_readonly` | 34.559 / 64.717 | 34.256 / 46.619 | 64.382 / 60.371 | 64.752 / 50.791 | 53.186 / 53.037 | 54.602 / 55.615 | 32.865 / 47.235 |
| `perm_fchmod` | 20.365 / 50.732 | 24.018 / 31.100 | 31.848 / 54.118 | 43.958 / 27.183 | 22.783 / 26.899 | 35.165 / 32.854 | 26.235 / 30.029 |
| `perm_ftruncate_after_chmod` | 46.135 / 71.282 | 48.328 / 57.829 | 55.420 / 71.243 | 57.124 / 49.314 | 50.225 / 55.674 | 53.435 / 55.949 | 46.973 / 54.469 |
| `perm_access_rwx` | 45.563 / 63.697 | 51.034 / 52.950 | 58.480 / 61.440 | 64.062 / 51.051 | 59.192 / 52.344 | 50.615 / 55.892 | 46.757 / 61.959 |
| `perm_exec_denied_no_x` | 27.369 / 37.065 | 40.281 / 41.091 | 39.495 / 38.896 | 43.172 / 31.754 | 31.731 / 31.953 | 32.582 / 37.584 | 30.030 / 37.245 |
| `perm_exec_allowed_with_x` | 95.514 / 112.352 | 95.746 / 105.541 | 106.835 / 102.829 | 111.119 / 105.969 | 95.323 / 108.243 | 104.533 / 151.565 | 103.568 / 93.827 |
| `perm_suid_sgid_sticky_stored` | 47.688 / 63.053 | 59.391 / 59.871 | 60.141 / 58.889 | 73.656 / 49.236 | 60.662 / 60.795 | 68.057 / 62.625 | 64.316 / 62.324 |
| `perm_setgid_directory_inheritance` | 40.673 / 49.532 | 50.184 / 57.961 | 50.951 / 52.772 | 55.571 / 51.629 | 52.315 / 53.261 | 55.721 / 58.605 | 46.054 / 63.586 |
| `perm_sticky_owner_can_unlink` | 53.869 / 36.078 | 38.282 / 42.782 | 35.213 / 38.809 | 40.666 / 32.691 | 33.509 / 32.542 | 40.859 / 45.355 | 41.192 / 39.487 |
| `perm_chown_other_uid_denied` | 41.080 / 33.466 | 38.643 / 34.669 | 30.142 / 24.932 | 30.031 / 27.332 | 38.098 / 28.642 | 37.314 / 44.391 | 30.828 / 32.438 |
| `perm_chown_other_gid_denied` | 38.597 / 26.436 | 42.517 / 32.579 | 25.255 / 27.563 | 32.642 / 23.977 | 29.028 / 30.536 | 33.227 / 39.047 | 39.171 / 32.369 |
| `perm_dir_readonly_mutate` | 63.132 / 61.827 | 70.908 / 64.727 | 50.253 / 53.708 | 60.605 / 55.216 | 66.924 / 78.498 | 68.959 / 69.018 | 69.596 / 71.833 |
| `perm_dir_no_x_search` | 23.374 / 34.133 | 24.260 / 43.197 | 70.231 / 211.824 | 22.855 / 36.013 | 22.150 / 28.865 | 108.174 / 71.923 | 22.090 / 45.948 |
| `perm_dir_no_r_list` | 38.619 / 34.241 | 49.553 / 47.568 | 38.158 / 36.425 | 45.061 / 42.584 | 42.355 / 41.081 | 54.033 / 44.230 | 39.460 / 37.407 |
| `perm_dir_wx_no_r` | 52.286 / 45.659 | 57.365 / 53.385 | 37.049 / 42.766 | 43.023 / 43.105 | 48.141 / 46.842 | 58.763 / 62.046 | 55.831 / 50.749 |
| `perm_dir_000_restore` | 45.441 / 36.718 | 40.316 / 41.854 | 38.154 / 34.335 | 34.631 / 28.306 | 41.703 / 46.824 | 36.816 / 42.576 | 46.299 / 48.520 |
| `perm_unlink_mode_000_file` | 44.319 / 42.177 | 44.328 / 40.856 | 32.559 / 32.759 | 33.365 / 28.479 | 39.316 / 45.378 | 38.063 / 42.046 | 45.592 / 40.938 |
| `perm_nested_parent_no_x` | 39.953 / 31.408 | 48.535 / 51.980 | 33.842 / 30.207 | 40.669 / 47.179 | 54.962 / 41.207 | 40.073 / 54.965 | 46.288 / 45.877 |
| `perm_rename_into_readonly_dir` | 43.106 / 37.397 | 45.300 / 37.975 | 35.323 / 34.675 | 36.710 / 38.154 | 46.523 / 41.280 | 55.395 / 51.770 | 50.403 / 42.882 |
| `perm_symlink_target_denied` | 25.461 / 35.428 | 34.475 / 34.067 | 30.315 / 28.779 | 34.195 / 35.836 | 37.392 / 34.638 | 42.426 / 33.788 | 39.173 / 46.010 |
| `perm_hardlink_shares_mode` | 51.469 / 40.049 | 48.885 / 44.586 | 43.766 / 44.237 | 45.372 / 43.079 | 56.972 / 53.646 | 47.417 / 50.859 | 56.740 / 53.385 |
| `names_crazy_roundtrip` | 870.890 / 886.196 | 1148.074 / 1163.956 | 987.324 / 907.877 | 959.821 / 941.761 | 1095.160 / 1143.065 | 1072.257 / 1241.564 | 1089.559 / 1110.808 |
| `names_dash_prefix_terminal` | 31.652 / 49.344 | 45.606 / 41.017 | 38.072 / 45.703 | 41.458 / 37.978 | 56.725 / 43.440 | 51.196 / 52.995 | 49.444 / 45.604 |
| `names_too_long_component` | 2.341 / 4.780 | 13.941 / 10.049 | 4.455 / 13.240 | 4.624 / 3.286 | 3.889 / 6.183 | 19.666 / 6.372 | 4.761 / 6.063 |
| `names_reserved_dots` | 4.767 / 5.614 | 13.421 / 11.182 | 6.398 / 5.483 | 9.744 / 5.143 | 12.048 / 6.220 | 5.572 / 8.342 | 6.320 / 7.711 |
| `names_near_path_max` | 105.411 / 139.242 | 161.132 / 157.799 | 126.542 / 144.983 | 171.862 / 158.589 | 189.842 / 170.124 | 214.347 / 206.326 | 178.524 / 159.375 |
| `names_near_path_max_dir` | 98.320 / 105.658 | 132.973 / 152.239 | 106.954 / 108.889 | 152.886 / 134.638 | 137.874 / 145.167 | 180.830 / 184.077 | 142.130 / 126.255 |
| `names_path_too_long` | 75.118 / 94.108 | 112.666 / 119.577 | 79.390 / 96.400 | 130.003 / 102.853 | 119.011 / 121.525 | 158.622 / 146.316 | 106.370 / 105.953 |
| `names_control_and_high_bytes` | 268.810 / 293.301 | 367.837 / 370.543 | 329.232 / 307.793 | 336.716 / 300.530 | 348.580 / 368.779 | 382.914 / 437.958 | 377.287 / 339.009 |
| `names_unicode_nfc_nfd_coexist` | 46.140 / 49.331 | 58.185 / 58.826 | 54.066 / 51.376 | 53.465 / 51.243 | 69.138 / 56.666 | 64.877 / 53.008 | 58.860 / 56.925 |
| `names_crazy_dirs` | 1270.549 / 1414.014 | 2291.362 / 2190.712 | 1396.649 / 1438.215 | 1589.112 / 1538.442 | 2591.944 / 2245.523 | 2352.500 / 2576.228 | 2525.888 / 2290.181 |
| `dir_deep_nesting_beyond_64` | 359.604 / 374.573 | 665.919 / 705.852 | 366.949 / 395.545 | 683.184 / 568.918 | 666.670 / 693.072 | 844.662 / 884.166 | 620.623 / 677.732 |
| `content_random_roundtrip` | 415.377 / 440.388 | 528.443 / 635.715 | 478.269 / 432.245 | 477.819 / 458.890 | 547.242 / 614.668 | 548.159 / 633.762 | 501.133 / 587.863 |
| `content_all_byte_values` | 51.625 / 51.517 | 77.671 / 65.665 | 56.130 / 51.137 | 66.627 / 52.056 | 64.923 / 58.587 | 54.528 / 90.413 | 67.128 / 73.341 |
| `content_whitespace_and_line_endings` | 117.479 / 94.271 | 106.888 / 162.269 | 101.233 / 103.259 | 111.810 / 99.684 | 128.217 / 150.267 | 140.733 / 144.573 | 127.264 / 182.877 |
| `content_nul_and_control` | 31.284 / 36.388 | 34.518 / 55.669 | 39.064 / 34.987 | 40.120 / 36.616 | 42.759 / 47.736 | 55.360 / 51.287 | 39.151 / 67.281 |
| `content_random_overwrite_append` | 73.522 / 74.327 | 173.702 / 165.459 | 70.759 / 75.116 | 77.494 / 91.937 | 140.553 / 158.220 | 144.526 / 142.470 | 147.533 / 162.957 |
| `content_random_large_multichunk` | 175.175 / 152.010 | 212.795 / 199.608 | 194.321 / 165.675 | 189.244 / 159.445 | 224.502 / 162.636 | 182.731 / 230.551 | 194.233 / 179.153 |
| `err_mkdir_existing` | 7.965 / 8.778 | 19.385 / 14.766 | 6.372 / 10.508 | 13.278 / 7.160 | 20.546 / 13.755 | 18.354 / 53.117 | 13.198 / 18.356 |
| `err_rmdir_nonempty` | 65.943 / 58.199 | 99.010 / 70.429 | 48.614 / 62.382 | 64.465 / 57.853 | 74.324 / 55.701 | 66.339 / 83.125 | 63.187 / 73.000 |
| `err_rmdir_a_file` | 20.629 / 30.978 | 40.173 / 33.242 | 21.673 / 27.168 | 27.674 / 26.559 | 35.725 / 32.354 | 39.742 / 42.939 | 33.484 / 32.040 |
| `err_open_dir_for_write` | 7.216 / 13.567 | 16.573 / 10.864 | 7.490 / 7.322 | 11.786 / 16.147 | 9.599 / 22.842 | 17.959 / 19.343 | 18.837 / 13.353 |
| `err_read_from_dir` | 9.006 / 12.970 | 15.731 / 12.517 | 11.949 / 8.536 | 9.747 / 13.751 | 32.764 / 22.205 | 22.827 / 19.173 | 15.360 / 17.278 |
| `err_create_excl_existing` | 29.243 / 30.036 | 39.333 / 42.744 | 24.540 / 23.966 | 32.567 / 42.538 | 59.079 / 42.584 | 35.593 / 33.175 | 33.063 / 25.110 |
| `err_rename_dir_into_itself` | 24.780 / 20.676 | 27.029 / 31.322 | 17.670 / 14.977 | 23.989 / 52.740 | 47.318 / 34.764 | 48.375 / 28.449 | 37.432 / 25.643 |
| `err_hardlink_to_dir` | 11.709 / 16.349 | 26.035 / 19.316 | 12.854 / 8.177 | 22.104 / 31.516 | 20.197 / 15.527 | 55.552 / 15.966 | 31.987 / 22.205 |
| `err_unlink_nonexistent` | 7.758 / 4.841 | 24.598 / 12.865 | 6.060 / 4.423 | 7.375 / 13.483 | 10.544 / 8.816 | 32.657 / 13.064 | 28.061 / 4.946 |
| `err_hardlink_nonexistent_src` | 4.571 / 10.057 | 27.808 / 10.198 | 11.154 / 6.577 | 6.913 / 13.622 | 14.600 / 9.805 | 24.069 / 16.362 | 23.247 / 8.924 |
| `err_write_readonly_file` | 34.489 / 39.086 | 60.038 / 44.823 | 35.225 / 47.339 | 38.126 / 47.456 | 47.730 / 47.784 | 66.212 / 47.090 | 46.574 / 57.813 |
| `err_symlink_loop` | 30.373 / 43.744 | 40.585 / 44.989 | 23.272 / 25.804 | 39.005 / 33.541 | 46.663 / 33.742 | 42.163 / 37.531 | 39.589 / 50.453 |
| `err_create_under_a_file` | 26.637 / 49.126 | 40.114 / 39.620 | 26.589 / 46.089 | 33.484 / 30.355 | 42.030 / 38.687 | 39.524 / 45.214 | 36.807 / 40.512 |
| `err_chdir_into_file` | 15.304 / 18.735 | 18.101 / 21.034 | 18.467 / 35.660 | 17.362 / 16.463 | 18.739 / 25.869 | 43.237 / 22.467 | 14.843 / 25.788 |
| `err_stat_nonexistent` | 7.675 / 12.322 | 8.552 / 20.868 | 7.820 / 14.054 | 4.411 / 6.047 | 8.219 / 7.410 | 13.828 / 9.737 | 14.458 / 16.306 |
| `err_unlink_a_directory` | 15.851 / 28.788 | 27.464 / 22.314 | 9.212 / 19.810 | 17.838 / 11.127 | 14.179 / 26.842 | 22.513 / 18.062 | 13.398 / 18.596 |
| `err_rmdir_dot_dotdot` | 12.691 / 22.174 | 37.762 / 17.574 | 12.094 / 16.039 | 15.932 / 14.772 | 16.904 / 28.576 | 31.419 / 16.533 | 11.929 / 22.675 |
| `fsync_write` | 33.031 / 62.425 | 72.643 / 49.826 | 39.918 / 46.989 | 41.194 / 46.098 | 52.706 / 57.244 | 54.290 / 52.758 | 56.547 / 46.139 |
| `fdatasync_write` | 30.210 / 37.854 | 66.889 / 33.471 | 34.166 / 35.123 | 38.465 / 30.647 | 56.913 / 49.829 | 43.589 / 40.838 | 45.419 / 30.491 |
| `fsync_dir` | 31.894 / 30.693 | 43.179 / 38.073 | 25.368 / 30.141 | 41.153 / 31.590 | 39.146 / 60.824 | 52.552 / 39.709 | 40.781 / 40.053 |
| `unlink_open_file` | 26.296 / 30.037 | 24.908 / 27.818 | 22.498 / 21.994 | 25.718 / 36.684 | 44.713 / 49.448 | 42.190 / 36.777 | 34.765 / 34.245 |
| `flock_basic` | 37.902 / 40.688 | 41.341 / 50.263 | 37.692 / 45.803 | 68.416 / 43.921 | 68.886 / 45.532 | 62.117 / 46.084 | 62.676 / 41.032 |
| `fcntl_lock_basic` | 39.484 / 44.763 | 38.953 / 49.376 | 37.835 / 44.791 | 79.038 / 42.882 | 75.919 / 40.362 | 71.126 / 50.310 | 69.283 / 42.631 |
| `flock_shared_then_exclusive` | 40.494 / 56.239 | 75.979 / 56.539 | 55.617 / 54.984 | 98.145 / 52.636 | 57.112 / 61.346 | 89.680 / 50.723 | 72.919 / 58.690 |
| `flock_two_proc_exclusive` | 81.430 / 97.054 | 111.762 / 95.136 | 98.841 / 107.541 | 120.906 / 92.283 | 102.482 / 104.622 | 120.560 / 83.211 | 105.918 / 89.980 |
| `fcntl_byte_range_lock` | 487.159 / 501.446 | 569.330 / 679.817 | 532.847 / 506.855 | 538.600 / 482.605 | 753.522 / 591.496 | 568.818 / 602.067 | 644.222 / 560.265 |
| `mmap_write_read` | 33.278 / 41.615 | 42.912 / 46.610 | 32.940 / 41.832 | 40.209 / 31.214 | 44.211 / 42.650 | 74.481 / 45.050 | 62.079 / 38.135 |
| `mmap_private_not_visible` | 49.435 / 55.446 | 44.143 / 66.155 | 68.890 / 48.691 | 60.703 / 52.928 | 55.656 / 51.825 | 83.009 / 56.107 | 68.421 / 51.820 |
| `statfs_sane` | 18.550 / 13.558 | 11.797 / 33.288 | 21.460 / 11.423 | 19.161 / 12.460 | 16.005 / 19.533 | 24.636 / 13.718 | 17.062 / 24.689 |
| `concurrent_creates_same_dir` | 891.977 / 852.400 | 3079.298 / 2818.028 | 900.060 / 873.578 | 849.210 / 852.576 | 3394.834 / 3087.805 | 2647.283 / 3311.271 | 3140.345 / 2503.870 |
| `concurrent_appends` | 2730.812 / 2637.199 | 10547.526 / 11315.164 | 2651.502 / 2618.923 | 2661.584 / 2526.259 | 10194.104 / 10288.958 | 9504.447 / 10304.908 | 9771.610 / 9830.640 |
| `concurrent_appends_two_proc` | 979.844 / 967.784 | 5887.106 / 6322.595 | 940.941 / 952.593 | 925.788 / 875.962 | 6180.549 / 5856.044 | 5345.026 / 6004.590 | 4909.970 / 6242.009 |
| `concurrent_writes_disjoint` | 58.283 / 56.868 | 140.666 / 139.769 | 58.700 / 60.120 | 80.843 / 70.675 | 148.542 / 152.315 | 119.527 / 137.732 | 108.949 / 164.009 |
| `concurrent_create_unlink_two_proc` | 1151.327 / 1074.888 | 3305.660 / 2821.190 | 1064.734 / 1084.055 | 981.673 / 1048.558 | 3268.646 / 3022.240 | 2734.706 / 2996.325 | 2901.949 / 2528.646 |
| `concurrent_write_and_readdir` | 872.585 / 749.514 | 2442.313 / 2343.857 | 745.849 / 767.829 | 696.578 / 706.399 | 2385.398 / 2346.634 | 2324.576 / 2301.583 | 2502.582 / 1801.601 |
| `virt_stats_readable` | 50268.388 / 47094.504 | 49144.302 / 46103.831 | 49731.517 / 47002.455 | 49727.644 / 47015.957 | 49046.458 / 46183.667 | 48994.168 / 45859.561 | 49194.883 / 46293.663 |
| `virt_find_query` | 50308.498 / 46987.725 | 48414.645 / 45828.320 | 49694.383 / 46942.051 | 49695.261 / 46880.385 | 48475.545 / 45771.686 | 48531.657 / 45153.943 | 48536.701 / 45789.221 |
| `virt_find_not_a_real_dir` | 10.162 / 8.700 | 144.650 / 23.937 | 9.511 / 7.730 | 11.200 / 7.725 | 24.824 / 42.522 | 18.312 / 45.809 | 44.805 / 4.352 |
| `opt_fallocate` | 67.909 / 67.815 | 276.535 / 93.343 | 63.581 / 62.761 | 60.748 / 63.572 | 194.714 / 160.735 | 93.953 / 117.062 | 116.964 / 125.080 |
| `opt_xattr` | 42.593 / 31.697 | 168.834 / 50.305 | 40.966 / 32.568 | 29.237 / 30.848 | 107.944 / 26.705 | 75.193 / 68.092 | 50.064 / 105.021 |
| `opt_seek_hole_data` | 62.018 / 63.065 | 85.106 / 34.513 | 53.011 / 52.873 | 53.220 / 80.182 | 67.014 / 66.303 | 68.048 / 75.324 | 49.561 / 82.559 |
| `opt_copy_file_range` | 64.754 / 52.666 | 130.020 / 40.133 | 57.039 / 57.914 | 53.992 / 66.666 | 73.939 / 77.558 | 144.150 / 120.838 | 102.409 / 126.216 |
| `opt_openat` | 35.477 / 42.565 | 77.897 / 49.232 | 44.722 / 46.694 | 32.936 / 47.709 | 69.261 / 35.512 | 78.365 / 72.454 | 65.901 / 68.704 |
| `flock_second_fd_exclusive` | 29.540 / 56.893 | 40.180 / 51.119 | 39.270 / 38.121 | 32.358 / 54.461 | 58.123 / 32.965 | 85.467 / 74.481 | 55.222 / 68.228 |
| `direct_aligned_rdwr` | 29.892 / 56.542 | 49.009 / 46.813 | 33.596 / 45.825 | 37.247 / 33.138 | 27.848 / 33.347 | 131.816 / 37.399 | 54.792 / 58.748 |
| `direct_unaligned_einval` | 26.174 / 27.470 | 42.645 / 21.516 | 32.122 / 24.638 | 31.316 / 30.683 | 32.238 / 23.240 | 47.048 / 34.439 | 16.760 / 34.171 |
| `direct_rmw_4k_in_chunk` | 28.170 / 32.233 | 20.470 / 20.911 | 28.355 / 23.994 | 33.553 / 28.299 | 46.205 / 31.788 | 51.345 / 40.837 | 24.557 / 32.167 |
| `small_then_grow_past_chunk` | 79.232 / 90.497 | 51.012 / 55.868 | 68.934 / 82.690 | 53.848 / 132.523 | 132.066 / 110.643 | 154.842 / 61.709 | 54.784 / 69.450 |
| `writev_readv_chunk_straddle` | 35.178 / 50.682 | 27.097 / 23.469 | 40.986 / 37.824 | 26.698 / 66.187 | 49.684 / 31.654 | 25.936 / 16.183 | 20.422 / 28.693 |
| `zero_length_write` | 30.949 / 49.274 | 43.056 / 46.639 | 37.232 / 37.333 | 30.514 / 65.172 | 20.117 / 57.456 | 30.151 / 85.251 | 20.354 / 61.346 |
| `fcntl_setfl_oappend` | 39.241 / 48.633 | 83.655 / 103.884 | 45.012 / 46.799 | 52.292 / 82.883 | 137.643 / 110.451 | 85.864 / 99.300 | 82.530 / 82.551 |
| `two_fds_size_mtime` | 18.106 / 36.334 | 16.036 / 18.122 | 26.201 / 40.528 | 15.106 / 25.091 | 20.296 / 17.513 | 19.534 / 39.515 | 15.791 / 19.562 |
| `trunc_open_other_fd` | 42.231 / 56.813 | 27.692 / 33.150 | 40.070 / 71.014 | 43.979 / 56.367 | 83.611 / 32.140 | 45.114 / 89.284 | 41.122 / 63.241 |
| `link_across_dirs` | 54.460 / 69.955 | 45.020 / 56.223 | 50.500 / 87.084 | 85.303 / 71.102 | 32.416 / 70.541 | 50.789 / 102.735 | 31.613 / 67.693 |
| `last_link_unlink_other_dir` | 73.511 / 92.299 | 48.634 / 103.289 | 54.566 / 96.056 | 85.436 / 74.522 | 37.285 / 76.307 | 57.793 / 132.464 | 57.887 / 76.232 |
| `nlink_after_unlink_open` | 21.252 / 27.442 | 11.991 / 52.612 | 21.338 / 32.774 | 43.296 / 28.777 | 22.619 / 18.514 | 14.682 / 33.933 | 11.080 / 18.918 |
| `o_nofollow` | 26.977 / 37.280 | 11.955 / 15.995 | 26.294 / 26.874 | 27.689 / 22.500 | 24.599 / 24.050 | 13.073 / 48.273 | 17.299 / 20.385 |
| `o_directory` | 25.510 / 40.419 | 18.963 / 15.754 | 53.566 / 28.520 | 30.751 / 25.802 | 16.191 / 22.771 | 32.153 / 44.827 | 12.050 / 21.041 |
| `ctime_on_link_rename` | 2250.562 / 2246.008 | 2227.870 / 2256.216 | 2246.800 / 2249.348 | 2251.703 / 2253.077 | 2226.569 / 2225.029 | 2232.638 / 2260.813 | 2219.835 / 2235.245 |
| `st_ino_unique_hardlink_same` | 61.354 / 55.700 | 32.513 / 93.359 | 54.794 / 56.860 | 57.396 / 53.968 | 25.332 / 57.646 | 21.528 / 81.294 | 37.798 / 58.577 |
| `create_excl_two_proc` | 44.087 / 45.676 | 31.543 / 81.091 | 45.686 / 37.202 | 51.687 / 37.488 | 24.213 / 58.106 | 26.072 / 77.020 | 34.387 / 52.209 |
| `concurrent_overlap_write` | 50.168 / 43.819 | 37.074 / 97.628 | 60.267 / 47.264 | 65.682 / 40.829 | 35.728 / 63.131 | 53.113 / 76.416 | 30.283 / 42.687 |
| `fstat_size_after_write` | 13.828 / 15.957 | 12.537 / 41.731 | 24.648 / 19.104 | 23.415 / 18.568 | 13.139 / 18.839 | 17.852 / 36.215 | 12.443 / 11.780 |
| `trunc_shrink_same_fd` | 45.497 / 38.498 | 26.178 / 44.347 | 45.374 / 37.486 | 39.945 / 39.643 | 28.112 / 36.583 | 26.451 / 50.989 | 28.568 / 26.470 |
| `unlink_open_then_recreate` | 41.002 / 38.848 | 76.595 / 110.235 | 47.056 / 40.279 | 42.007 / 33.494 | 33.417 / 121.695 | 33.609 / 74.395 | 23.835 / 63.492 |
| `rename_to_self` | 34.404 / 27.825 | 21.612 / 30.775 | 27.813 / 27.086 | 27.921 / 28.619 | 20.819 / 33.888 | 22.898 / 74.150 | 45.774 / 38.316 |
| `rename_empty_over_empty_dir` | 24.019 / 23.846 | 21.784 / 14.034 | 23.503 / 19.265 | 24.467 / 23.059 | 17.701 / 27.789 | 18.585 / 37.900 | 42.098 / 38.786 |
| `lstat_symlink_size` | 32.087 / 11.383 | 5.864 / 4.030 | 6.250 / 11.392 | 10.564 / 15.448 | 4.892 / 14.485 | 7.166 / 24.058 | 5.168 / 27.113 |
| `chmod_preserves_mtime` | 39.766 / 35.339 | 31.936 / 57.180 | 32.274 / 36.015 | 33.648 / 45.417 | 29.652 / 66.496 | 24.566 / 32.483 | 74.839 / 82.723 |
| `unlink_recreate_new_ino` | 46.073 / 40.617 | 32.845 / 63.526 | 36.346 / 43.228 | 31.364 / 44.419 | 81.025 / 71.897 | 24.582 / 42.138 | 62.046 / 79.753 |
| `case_sensitive_names` | 53.887 / 41.385 | 37.211 / 60.580 | 33.847 / 38.747 | 30.743 / 46.451 | 18.090 / 67.700 | 41.444 / 31.630 | 73.760 / 96.008 |
| `o_append_pwrite_absolute` | 49.102 / 35.472 | 86.745 / 109.290 | 35.310 / 36.851 | 35.011 / 49.228 | 77.268 / 172.267 | 79.074 / 146.652 | 81.084 / 150.079 |
| `linux_append_pwrite_characterization` | 45.781 / 37.975 | 85.187 / 76.760 | 42.884 / 37.157 | 39.899 / 44.048 | 74.651 / 94.178 | 82.643 / 91.882 | 77.732 / 80.883 |
| `two_fds_independent_offset` | 33.106 / 40.707 | 20.785 / 29.373 | 32.833 / 36.609 | 32.240 / 39.205 | 22.166 / 19.958 | 29.681 / 24.435 | 22.147 / 31.548 |
| `dir_nlink_after_rmdir_child` | 15.074 / 19.098 | 9.587 / 9.007 | 11.146 / 23.633 | 17.691 / 15.691 | 8.425 / 9.529 | 14.610 / 11.181 | 6.260 / 9.990 |
| `access_f_ok_after_unlink` | 26.811 / 25.713 | 14.871 / 15.939 | 19.932 / 28.441 | 18.777 / 37.235 | 13.747 / 17.030 | 26.701 / 17.707 | 13.470 / 16.128 |
| `write_hole_pread_zeros` | 16.103 / 19.779 | 14.291 / 10.193 | 14.545 / 21.716 | 15.957 / 16.140 | 10.070 / 7.551 | 14.752 / 10.649 | 10.823 / 10.235 |
| `hardlink_three_names` | 60.269 / 69.225 | 46.160 / 126.551 | 56.968 / 74.783 | 89.632 / 59.038 | 66.957 / 92.305 | 43.659 / 51.750 | 40.280 / 34.195 |
| `rename_file_over_symlink` | 45.338 / 64.983 | 44.079 / 73.695 | 45.710 / 64.131 | 82.446 / 50.743 | 58.710 / 44.571 | 37.724 / 93.989 | 52.036 / 35.644 |
| `flock_unlock_on_close` | 34.541 / 42.115 | 20.870 / 22.727 | 41.822 / 37.476 | 49.263 / 33.830 | 61.011 / 60.345 | 32.615 / 55.893 | 50.331 / 23.473 |
| `mkdirat_unlinkat` | 48.286 / 70.388 | 103.161 / 113.034 | 59.418 / 62.420 | 70.715 / 56.513 | 108.794 / 82.390 | 88.993 / 111.439 | 83.510 / 84.244 |
| `trailing_slash_on_file` | 18.935 / 20.739 | 15.253 / 28.298 | 23.223 / 20.711 | 39.839 / 19.425 | 13.177 / 29.029 | 12.064 / 17.267 | 36.606 / 27.333 |
| `creat_existing_dir_eisdir` | 4.481 / 7.101 | 4.925 / 17.302 | 8.464 / 5.915 | 12.717 / 5.952 | 4.419 / 18.631 | 34.850 / 7.459 | 14.533 / 4.261 |
| `fsync_then_fstat_size` | 29.585 / 21.357 | 15.033 / 19.749 | 29.990 / 24.301 | 26.904 / 24.014 | 17.647 / 14.081 | 16.586 / 22.472 | 17.464 / 18.636 |
| `chdir_dotdot_after_mkdir` | 21.740 / 21.990 | 25.713 / 37.045 | 15.564 / 40.836 | 22.612 / 27.893 | 21.676 / 30.114 | 31.184 / 38.763 | 19.834 / 37.734 |
| `mtime_bumps_on_write` | 54.326 / 57.757 | 101.267 / 100.514 | 68.759 / 61.645 | 62.032 / 59.769 | 98.737 / 97.949 | 95.358 / 104.526 | 101.054 / 97.329 |
| `dir_times_bump_on_child_mutation` | 3207.608 / 3209.741 | 3201.964 / 3197.446 | 3211.671 / 3205.869 | 3208.341 / 3216.188 | 3201.990 / 3200.782 | 3202.803 / 3205.477 | 3203.950 / 3205.341 |
| `rename_readdir_lookup_consistent` | 43.060 / 43.336 | 38.611 / 75.989 | 39.321 / 40.847 | 52.307 / 47.122 | 55.558 / 64.832 | 26.989 / 24.512 | 45.915 / 29.473 |
| `rename_dir_same_parent` | 31.129 / 32.373 | 15.267 / 39.932 | 38.109 / 31.091 | 37.948 / 37.306 | 27.907 / 25.077 | 27.703 / 44.713 | 17.958 / 21.937 |
| `link_of_symlink` | 63.337 / 28.601 | 17.936 / 29.027 | 35.351 / 26.061 | 58.553 / 39.369 | 70.403 / 32.959 | 20.955 / 25.941 | 21.706 / 20.120 |
| `link_of_symlink_follow` | 50.773 / 41.269 | 22.948 / 38.540 | 54.672 / 40.409 | 34.924 / 52.818 | 23.874 / 32.096 | 37.975 / 24.414 | 27.767 / 25.496 |
| `link_of_symlink_dangling` | 31.326 / 24.593 | 43.305 / 16.168 | 43.958 / 23.820 | 26.070 / 35.814 | 15.083 / 26.816 | 15.109 / 13.411 | 16.655 / 16.384 |
| `concurrent_extend_high_then_low` | 73.942 / 74.618 | 61.512 / 81.143 | 70.242 / 69.286 | 77.884 / 78.565 | 66.606 / 68.574 | 65.206 / 65.280 | 68.760 / 80.938 |
| `mtime_monotonic_many_writes` | 894.295 / 861.311 | 4491.319 / 4573.515 | 855.151 / 882.472 | 869.720 / 956.117 | 4499.555 / 4528.530 | 4602.727 / 4575.867 | 4544.095 / 4603.472 |
| `trunc_zero_then_high_pwrite` | 46.850 / 44.123 | 23.714 / 24.737 | 51.493 / 43.786 | 49.954 / 43.693 | 25.053 / 21.358 | 20.935 / 54.012 | 53.212 / 30.153 |
| `write_beyond_eof_then_seek_end` | 14.394 / 24.159 | 8.894 / 8.139 | 27.072 / 19.794 | 18.946 / 13.599 | 8.035 / 12.312 | 12.375 / 6.983 | 9.844 / 20.044 |

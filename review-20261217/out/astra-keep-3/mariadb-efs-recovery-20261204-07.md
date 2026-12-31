# MariaDB on EFS, December 4–7

**Mixed results.** In the December 4 Intel rotation, both databases passed the post-workload and reopen checks after five individual member outages. A later build had an unresolved storage failure during warmup without injected faults. The separate clean repeat measured where time went inside the FUSE sync handler. It did not replay that failure.

This complements the [earlier profile and NFS comparison](../../../docs/status/archive/current-design-performance.md) and [K257](../../../docs/status/k/K257.md). Counts are from retained driver and controller reports. No workload was rerun for this page.

## Measured database work

| Run | Shared interval, s | HammerDB NOPM / TPM | Sysbench events | Verdict |
|---|---:|---:|---:|---|
| Dec 4, large-03 baseline | 900.201 | 1,065 / 2,482 | 74,768 | PASS |
| Dec 4–5, large-03 rotation | 3,600.951 | 1,003 / 2,330 | 262,999 | PASS for the five member outages |
| Dec 6, two-host source profile | 900.36 | 1,193 / 2,782 | 91,325 | Workload PASS. Independent reopen and closure PASS after controller failure |
| Dec 7, original sync breakdown | NOTRUN | — | — | FAIL during warmup |
| Dec 7, new fixture after recovery | 904.172 | 1,186 / 2,785 | 94,534 | Workload and clean reopen PASS. Fault arm NOTRUN |

Driver windows exceeded the common intervals. In the rotation, the sysbench scoring window was 3,720.123 s. For large-03 baseline and the final repeat it was about 1,020 s. Do not divide events by the shared interval. Sysbench recorded zero ignored errors and reconnects for the measured rows. No controlled performance comparison between builds follows.

Earlier December 4 runs stay separate. The 17432 run failed its original baseline verdict. Its subsequent fault-multiplex attempt independently validated the baseline but failed the fault phase. The first two large attempts both failed baseline and never entered the fault phase. Reopen failed on the first and passed on the second. A separate single-host WSL process-loss test saw acknowledgments advance from 892 at 89 s to 1,192 at 119 s. The controller aborted after management status returned 1. The failing command’s output and complete transaction reconciliation are unavailable. This is not evidence of host-loss recovery.

On December 7, both database logs reported fatal sync error 5 and signal 6 at 00:21:33 Eastern. Intel1 had previously reported a FUSE read error. The events lack a shared request ID. Baseline and closure failed. On copies, Intel2 recovered and reopened. Intel1 recovered after an operator fence of the original client session on those copies. All nine TPROC-C tables checked and four relational violation counts were zero, including on reopen. Neither the original hang nor survival of every acknowledged transaction is established.

## Measured handler time in the repeat

| Host | Seen / sampled / completed | Handler p50 / p95, ms | Flush + REPORT | DATA_COMMIT |
|---|---:|---:|---:|---:|
| intel1 | 605 / 28 / 28 | 15.77 / 46.88 | 72.07% | 27.72% |
| intel2 | 719 / 87 / 86 | 18.73 / 32.96 | 72.24% | 27.55% |

Shares divide summed matched child intervals by summed completed parent elapsed time. The remainder is inside the handler. One intel2 entry lacked a completion. No per-transaction join to the database calls exists. Linux syscall tracing separately recorded 1,311 successful fdatasync exits, including calls already in progress at trace start.

## Reproduction

Use isolated two-host Linux storage with four private members, two per host, 8 GiB quotas, two writers per member, 2+1 protection, TCP and discovery disabled. Mount on intel1 and intel2. Use fresh grants, local volumes and role-specific paths. The December 4 pin was `9ade1e880f5f31cc0a9ee6cf61b07ce044a9e03c` with recorded efsd SHA-256 `1796f4906e6da0e69b1d173ffa04d19ccf6a4e12bfecea8cf49032da71257099`. The later profile used optimized `-O3 -g` targets at `c788b978057efb7d016b896a0dbe7e092b0fa6a7`. The full build had a separate test link failure.

Run MariaDB 10.11.19 against separate EFS data directories via local Unix sockets. Keep flush-at-commit 1, doublewrite enabled, O_DIRECT, binlog off and 128 MiB buffer pools for the profile. Run HammerDB 6.1.1 TPROC-C on intel1 with four warehouses and four virtual users. Run sysbench 1.0.20 on intel2 with `oltp_read_write --tables=4 --table-size=25000 --threads=4 --report-checkpoints=300 --report-interval=10 --histogram=on`. Allow five minutes before scoring. Set sysbench duration to 1,320 or 4,020 s and HammerDB to 17 or 62 minutes after ramp-up. Observe 900 or 3,600 s in common. On the rotation arm stop only one private test member at a time in order 3, 1, 4, 2, 3. Restore each after about 300 s and verify full protection and ongoing progress before proceeding. Require independent database fingerprints, consistency checks and same-directory clean reopen. Stop only the test processes and detach the private mounts. Retain failed evidence.

For the separate profile, calibrate for five seconds and trace 15 s, taking every eighth handler entry per thread, at most 32 per thread. Match `efs_fuse_fsync_ino`, `append_flush_report` and `data_commit` by process, thread and nested monotonic timestamps. Retain censored entries separately. Historical scripts under `2026-11-29/efs-windows-24h-20261129/outputs` include `hammerdb-common-window.tcl`, `sysbench-common-window.sh` and the repeat’s `first_split_capture.sh`. Use fresh fixture paths and grants before any rerun.

| Retained record | SHA-256 |
|---|---|
| intel-mariadb-benchmark-large-03-20261204/fault-summary.json | `f129c3b59ff6f416142ae56aa996bf98049faaedfa2eaa680adf32f81a6cdfff` |
| mariadb-source-profile-c788-02/review-profile.json | `bd464583ac9770bfb5ae67367de62a3b83f318e9ed6fd75bffd2b8e197d73a96` |
| mariadb-fdatasync-first-split-repeat-20261207/first-split-final-analysis.json | `9ad52d02a72abf2de539a4488fb647cd8693e8f9c8762d201654aaa566baa5aa` |

# K279 · private RDMA wait

**Drop K279 for 1.0.5. Leave the change on astra/105 as the measurement record.** Best window open1 (+0.36%). Worst window stat1 (-5.54%). No window gained 5%. Single-thread stat exceeded the 3% loss limit.

## Test first

The committed test is `tests/test_k279_message_pause.py` at `e0d2e50fd5e04690add4a7a60fbb61523f525077`. Its parent is the counting commit `1f9ac02c9363bab62d7abd7ef88e71ec5096c0ac`, with the switch off. The test-only commit leaves `src/common/rdma.c` byte-identical. The harness slices the actual producer, arm and disarm, ring, progress, wait, TCP check and external FD routines. It links the actual credit, framing and assembly code in `src/common/rdma_message.c`. The Linux run uses a nonblocking eventfd and a socketpair. The simulated device publishes synchronously at controlled boundaries. This exercises orderings without depending on scheduler timing. It does not simulate independent CPU store buffers. K588 remains a separate check of that case.

First run on x86-64 fcstor003, normal user, one execution with no hardware needed. Use the tracker’s build activity, a private tree from `send-src.sh` and a screen via ORCD. The harness counts positive-timeout poll entries, even if a readable descriptor would make that call return immediately.

```sh
ulimit -c 0
python3 tests/test_k279_message_pause.py
```

The pre-change run on 29 December at 20:06:42 UTC reached the intended state. **RED** on `owner_writes == 0` after delivering the frame. The C assertion aborted and the Python command returned 250. The screen checked the exact failure and exited 0. There was no separate earlier failure.

## Change under test

`90ac940d08a1600eb1788ddc9b35d188ec0a7781` changes only `src/common/rdma.c`, `message_pause`. The private waiter makes the same ordered arm, fence and ring check as `efd_arm`. A pending frame lets the owner disarm and return directly. The existing nonblocking `tcp_retired` check preserves connection loss when data and TCP EOF coincide. The deadline check still comes first. An empty ring follows the original poll and drain path. The producer’s K588 fence, empty-to-ready and error notifications, credit processing, and `efs_rdma_reply_fd` are unchanged.

The counter build's A column still includes self-signals by callers that require a readable FD. The change removes only the private owner writes. An aggregate nonzero A must not be interpreted as a private self-write. B counts late producer writes and C counts repeated producer writes in an arm. These columns are unrelated to build labels A and B.

## Checks on the change

One execution per row or named mode in the indicated configuration. fcstor003, x86-64, 29 December 2026, 20:13–20:19 UTC. Counting disabled. The Linux eventfd, TCP socketpair and RDMA message unit are local. The hardware tests reported segmented RDMA up on mlx5_2. Test output calls the normal mode Soft-RoCE generically. The actual transport-up lines identify the device. All 22 functional checks and eight checker cases passed. Neither checker emitted a finding. The two checker compilations are excluded from the test count.

| Stage | Result | Evidence |
| --- | --- | --- |
| Unchanged queued frame | RED | Delivered 1, owner 1, producer 0, poll 1. Failed the owner-write assertion. |
| Changed queued frame | PASS | Delivered 1, owner 0, producer 0, poll 0. |
| Publication during arm, after ordered recheck | PASS in same test | During arm, producer 1, owner 0, poll 0. After the recheck, producer 1, owner 0, poll 1. Exactly one delivery each. |
| Credit before data, external FD, error, socket loss, deadline | PASS in same test | Credit returned once. External FD readable. Always signal producer error. EOF with or without queued data and expired budget fail. |
| `make test-rdma-message` | PASS | Actual message implementation, framing, credits, reservations. |
| `rdma_reply_budget`, `rdma_progress_ready`, `k588_pend_wakeup` | 3 PASS | Includes the K588 wait-loop model. |
| `rdma_arena`, `rdma_gid`, `rdma_setup_reentry`, `rdma_handler_alignment` | 4 PASS | Allocation, device address, setup and handler cases. |
| `rdma_handoff`, `rdma_registry_probe`, `rdma_fork_poller`, `rdma_trace`, `k594_send_copy` | 5 PASS | K594 includes ASan and TSan on its send harness. |
| `tests/test_rdma_xprt` | PASS | 68/68 RDMA frames. |
| `tests/test_rdma_segmented` | 7 PASS | normal, interrupt, tcp-violation, deadline, burst, burst-asym, churn. |
| ASan catalogue | PASS | `rdma_handler_alignment` passed, gate verdict 1/1. The harness itself selects UBSan alignment checks. |
| TSan catalogue | PASS | `waiter_cut_rdma` passed, gate verdict 1/1. The synthetic waiter models the channel. |
| ASan + UBSan direct checks | 3 PASS | K279, K588, `test_rdma_message.c` with `rdma_message.c`. |
| TSan direct checks | 3 PASS | Same three. GCC warns that TSan cannot model the atomic fence. The deterministic order tests remain necessary. |

The default catalogues in `tests/sanitizer_check.sh` have no literal `rdma.c` or `rdma_message.c` entry. I selected the only explicitly RDMA-named command in each and added the direct instrumented cases above so both files were exercised. No full unrelated checker sweep, Memcheck, or hardware performance timing during these checks.

### Repeat on the test host

Send each commit individually from the Mac with `EFS_SRC_HOST=fcstor003 /Users/mike/git/efs/.claude/coord-scripts/send-src.sh COMMIT` under a tracker build grant. Use the returned tree ref. Run in screens under the normal login, with a fresh private source directory S, an independent private log directory R and a sanitizer hold for the checker phase. Verify the exact tree hash against the commit. Set REF to `e0d2e50fd5e0` for the red test or `90ac940d08a1` for B. Use the red command above in its own tree. For B use

```sh
export TMPDIR="$R" PYTHONDONTWRITEBYTECODE=1 EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3"
git -C "$HOME/orcd/scratch/efs/efs-src.git" archive "src/$REF-tree" Makefile include src tests scripts deps | tar -x -C "$S"
cd "$S"
export EFS_GIT_ID="$REF" EFS_GIT_BRANCH=astra/105 EFS_GIT_DESCRIBE="astra105-$REF"
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
python3 tests/test_k279_message_pause.py
make -s -j8 efsd efs-mgmt efs-fuse tests/test_rdma_xprt tests/test_rdma_segmented
make test-rdma-message
for name in rdma_reply_budget rdma_progress_ready k588_pend_wakeup rdma_arena rdma_gid \
    rdma_setup_reentry rdma_handler_alignment rdma_handoff rdma_registry_probe \
    rdma_fork_poller rdma_trace k594_send_copy; do
    python3 "tests/test_$name.py"
done
./tests/test_rdma_xprt
for mode in normal interrupt tcp-violation deadline burst burst-asym churn; do
    ./tests/test_rdma_segmented "$mode"
done
export EFS_SAN_JOBS=8 EFS_SAN_RUN_JOBS=1
for kind in asan tsan; do
    if [ "$kind" = asan ]; then
        export EFS_TEST_SANITIZE=1
        opts=(-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic)
        entry=rdma_handler_alignment
    else
        unset EFS_TEST_SANITIZE
        export EFS_TEST_TSAN=1
        opts=(-fsanitize=thread)
        entry=waiter_cut_rdma
    fi
    python3 tests/test_k279_message_pause.py
    python3 tests/test_k588_pend_wakeup.py
    gcc -std=c99 -g -O1 "${opts[@]}" -pthread -Iinclude tests/test_rdma_message.c \
        src/common/rdma_message.c -o "$R/rmsg-$kind"
    "$R/rmsg-$kind"
    EFS_SAN_LOGDIR="$R/$kind" EFS_SAN_ONLY="$entry" bash tests/sanitizer_check.sh "$kind"
done
```

## Six uninstrumented rounds on 29 December 2026

The number after the operation is the number of caller threads. Each CPU value sums the three members. The two latency columns are call-weighted means in microseconds. Rates are medians of three rounds.

| Window | A calls/s | B calls/s | B / A | Change | A µs | B µs | A CPU s / 1k | B CPU s / 1k |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stat1 | 2810.256 | 2654.548 | 0.94459 | -5.54% | 346.95 | 350.38 | 0.96199 | 0.96611 |
| stat16 | 15744.94 | 15739.586 | 0.99966 | -0.03% | 1121.24 | 1122.41 | 1.12837 | 1.12590 |
| open1 | 510.256 | 512.093 | 1.00360 | +0.36% | 1939.77 | 1929.42 | 2.73852 | 2.70558 |
| open16 | 4490.966 | 4465.886 | 0.99442 | -0.56% | 3578.85 | 3599.17 | 1.57078 | 1.56175 |
| read1 | 6942.477 | 6743.963 | 0.97141 | -2.86% | 141.69 | 144.69 | 0.46493 | 0.46298 |
| read16 | 23552.64 | 23622.339 | 1.00296 | +0.30% | 676.50 | 677.71 | 0.72111 | 0.72233 |
| rename1 | 351.558 | 351.005 | 0.99843 | -0.16% | 2834.61 | 2853.70 | 5.61690 | 5.74942 |
| rename16 | 2023.055 | 1976.388 | 0.97693 | -2.31% | 7756.41 | 7798.36 | 2.31564 | 2.34362 |

### Calls/s in execution order

| Window | 1 A | 2 B | 3 B | 4 A | 5 A | 6 B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| stat1 | 2810.256 | 2630.689 | 3267.034 | 3100.705 | 2725.483 | 2654.548 |
| stat16 | 15983.933 | 15862.480 | 11112.448 | 11032.367 | 15744.940 | 15739.586 |
| open1 | 510.256 | 509.222 | 522.940 | 517.602 | 508.244 | 512.093 |
| open16 | 4541.297 | 4497.381 | 4291.438 | 4296.891 | 4490.966 | 4465.886 |
| read1 | 6747.134 | 6743.963 | 7183.510 | 7351.406 | 6942.477 | 6680.500 |
| read16 | 23552.640 | 23622.339 | 23664.991 | 23500.943 | 23626.368 | 23261.024 |
| rename1 | 351.558 | 351.005 | 351.738 | 358.890 | 347.648 | 348.255 |
| rename16 | 1977.850 | 1937.001 | 2234.257 | 2180.579 | 2023.055 | 1976.388 |

All rounds started and finished on 29 December, using the same four physical hosts and mlx5_2 over RDMA. Tests ran from 22:33 to 22:54 UTC. No recorder attached. Placement was observed at startup, never set by us. The group 0/group 2 leaders by round were 007/009, 007/009, 008/008, 007/007, 008/007, 007/008 and 007/007 respectively. The two co-located timed rounds, one on each build, both have lower stat16 rates. No cell is excluded. Three repeats do not separate all placement and run-to-run effects. The stated cutoffs settle eligibility without attributing every rate difference to the patch.

### CPU seconds per 1,000 completed calls by member

| Window | 007 A | 007 B | 008 A | 008 B | 009 A | 009 B | A calls | B calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stat1 | 0.45883 | 0.29782 | 0.24050 | 0.40622 | 0.26266 | 0.26207 | 60458 | 59869 |
| stat16 | 0.67086 | 0.35391 | 0.23178 | 0.54471 | 0.22573 | 0.22728 | 299378 | 299059 |
| open1 | 1.24140 | 1.05078 | 0.83039 | 0.97216 | 0.66673 | 0.68264 | 10754 | 10811 |
| open16 | 0.78443 | 0.62571 | 0.43975 | 0.59104 | 0.34660 | 0.34500 | 93393 | 92870 |
| read1 | 0.21502 | 0.16373 | 0.12866 | 0.17538 | 0.12126 | 0.12387 | 147291 | 144260 |
| read16 | 0.43042 | 0.40479 | 0.22823 | 0.25408 | 0.06246 | 0.06347 | 494860 | 493941 |
| rename1 | 2.82127 | 1.89700 | 1.41604 | 1.97581 | 1.37959 | 1.87661 | 7408 | 7359 |
| rename16 | 1.04615 | 0.72779 | 0.62875 | 0.95879 | 0.64075 | 0.65705 | 43340 | 43117 |

The biggest observed offset from a requested time boundary to the matched member tick reading was 4.999 ms. The clock tick rate was 100/s. Inter-host clock skew is additional and unmeasured.

## Round 7 · B with counters

One additional run, excluded from the rate comparison. A, B and C are the Step 1 write classifications. The external poll contract still needs owner signals. The private-path assertion is tested separately above.

| fcstor | Window | Total writes | A owner | B late | C repeat | Write errors |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 007 | stat1 | 681635 | 41536 | 769 | 5 | 0 |
| 007 | stat16 | 1661265 | 441222 | 2816 | 572 | 0 |
| 007 | open1 | 338497 | 54530 | 489 | 13 | 0 |
| 007 | open16 | 1636637 | 392501 | 3302 | 496 | 0 |
| 007 | read1 | 895405 | 174266 | 3375 | 92 | 0 |
| 007 | read16 | 1680247 | 445891 | 2634 | 364 | 0 |
| 007 | rename1 | 424356 | 67146 | 313 | 6 | 0 |
| 007 | rename16 | 1045316 | 244288 | 2026 | 365 | 0 |
| 008 | stat1 | 364551 | 89149 | 0 | 2 | 0 |
| 008 | stat16 | 809831 | 306866 | 61 | 20 | 0 |
| 008 | open1 | 158229 | 33712 | 0 | 1 | 0 |
| 008 | open16 | 655870 | 219484 | 40 | 25 | 0 |
| 008 | read1 | 442887 | 145798 | 2 | 4 | 0 |
| 008 | read16 | 775976 | 303526 | 49 | 20 | 0 |
| 008 | rename1 | 201770 | 50665 | 0 | 1 | 0 |
| 008 | rename16 | 402787 | 132374 | 27 | 6 | 0 |
| 009 | stat1 | 373595 | 92841 | 1 | 2 | 0 |
| 009 | stat16 | 766029 | 309109 | 136 | 4 | 0 |
| 009 | open1 | 160316 | 36173 | 0 | 1 | 0 |
| 009 | open16 | 634934 | 227071 | 62 | 7 | 0 |
| 009 | read1 | 399801 | 120542 | 2 | 0 | 0 |
| 009 | read16 | 720740 | 288459 | 110 | 10 | 0 |
| 009 | rename1 | 206038 | 48802 | 9 | 0 | 0 |
| 009 | rename16 | 390183 | 131414 | 102 | 16 | 0 |
| 004 | stat1 | 88613 | 0 | 0 | 0 | 0 |
| 004 | stat16 | 304515 | 1 | 0 | 0 | 0 |
| 004 | open1 | 50757 | 1 | 0 | 0 | 0 |
| 004 | open16 | 422052 | 5 | 1 | 0 | 0 |
| 004 | read1 | 101486 | 16 | 0 | 0 | 0 |
| 004 | read16 | 340566 | 106 | 2 | 1 | 0 |
| 004 | rename1 | 49288 | 0 | 0 | 0 | 0 |
| 004 | rename16 | 305160 | 3 | 0 | 0 | 0 |

**Why A is still nonzero.** The three members recorded 4,397,365 owner writes and the mount 132. No write failed and no bin overflowed. B has exactly one remaining `wake_write(..., 1, ...)` site in `efd_arm`, now called only by `efs_rdma_reply_fd`. The private pause no longer calls that function or writes at all. The test directly measures zero private writes. The counter totals necessarily include the external path. No split by external caller or before/after estimate of private write cost was made. The original estimate included all owner writes, while this change affects only the private wait.

## Tracker record

| Request | UTC | HTTP 007/008/009/004 | Holders and purpose |
| ---: | --- | --- | --- |
| 1 | 2026-12-29 20:33:06 | 409/409/409/409 | claude local_c60d43e8 (the one 1.0.3 vs 1.0.2 comparison, up to 2 h 45) |
| 2 | 2026-12-29 21:33:29 | 409/409/409/200 | claude local_c60d43e8 (one rename16 placement run, about 1 h 45) |
| 3 | 2026-12-29 22:33:49 | 200/200/200/200 | Granted |

The second checkout yielded only the client, which was returned unused. On the third checkout the client launch was initially blocked until all four exclusive grants were verified independently. No duplicate workload ran. Every round ended with successful revocation, mount exit 0 and three member exits 0. All four performance grants returned.

## Throughput decision and repeat commands

The release rule uses the **median of three per-round rates** for each build and each workload. Divide B by A before rounding. Keep only if at least one ratio is ≥1.05 and every ratio is ≥0.97. A missing comparison leaves the decision open. The earlier 5.88% was a CPU estimate on one member. It cannot substitute for a measured change in calls/s.

Use fresh tracker performance grants for fcstor007, fcstor008, fcstor009 and fcstor004 together. The earlier replacement fcstor011 is excluded this package. Use ORCD, private screens and new names beginning with `astra105-`. Each round uses a fresh cluster on XFS slot 09 with 16 GiB quota and two writers per member. Use the same day, hosts and RDMA device for all rounds. The order is A B B A A B and then B with counters for diagnosis only.

| Build | Commit | Switch |
| --- | --- | --- |
| A | `1c41b72e0fa56c40d2ca5d1f40730dbfc444c0cb` | absent |
| B | `90ac940d08a1600eb1788ddc9b35d188ec0a7781` | off |
| B, counters | same B commit | `EXTRA_DEFS=-DEFS_RDMA_WAKE_COUNT=1` |

Use the stock [cluster setup](step0.md#how-to-repeat-the-stock-measurements) with the corresponding trees sent individually by `send-src.sh`. In a fresh source directory per build, use `make -s -j8 efsd efs-mgmt efs-fuse`, adding the extra definition only for the separate counting tree. Use `EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3`, `EFS_TRANSPORT=rdma`, `EFS_RDMA_DEV=mlx5_2`. Set the seed to 172.16.223.61 and joiners to 172.16.223.62 and 172.16.223.63. Round r uses ports 24200 + 10r + 1, 2 and 3 respectively, checked with `ss -ltn`. Wait 60 seconds after all three members report formation. Use one mount on fcstor004 and no attached recorder.

```sh
./efs-fuse "$SEED" "$M/m0" -f -ofsname=none,subtype=efs-fuse
python3 -c 'from pathlib import Path
import sys,os
for i in range(16):
    with (Path(sys.argv[1])/("timed%d"%i)).open("xb") as f:
        assert f.write(bytes([i+1])*8388608)==8388608
        f.flush(); os.fsync(f.fileno())
    d=Path(sys.argv[1])/("d%d"%i)
    d.mkdir()
    (d/"a").write_bytes(bytes([i+1]))' "$M/m0"

```

Use the [Step 0 eight-window Python driver](step0.md#how-to-repeat-the-stock-measurements) with the following two substitutions. In each worker, choose the dedicated paths below for rename. In its post-window check restore the original name if needed, check size 1 and verify the alternate name is absent. Require each worker to complete at least one successful call and fail the round on any exception.

```python
p = str(M / ("d%d" % i) / "a") if op == "rename" else str(M / ("timed%d" % i))
q = p + "b"
```

Use seven seconds per window, covering stat, open, aligned 64 KiB direct reads spaced by 64 KiB over 8 MiB, and rename within one private parent per thread. Use 1 then 16 threads for each. Measure calls/s over issuance and drain. Time open alone for mean latency and include close in throughput. For each member read user and system ticks from fields 14 and 15 of `/proc/$PID/stat` at 10 ms intervals during the windows. Match the nearest clock samples at both ends, divide each difference by `getconf CLK_TCK` and sum the three member CPU times. Report 1,000 × aggregate member seconds / aggregate calls and the pooled mean of the measured call durations. Scheduling and cross-host clock skew limit CPU precision. For the last round only, use the [Step 1 exit-counter decoder](step1-k279.md#repeat-and-limits). No switched result enters the decision.

## Proposed row note

K279 drops from 1.0.5 on the predeclared comparison. The queued private wait passes with no owner write or blocking poll. On three physical RDMA repetitions per build the maximum median rate gain was 0.36% and the largest loss 5.54%. The change and its test remain on `astra/105` for reference. Do not take the diagnostic commit or this candidate into the release. No external wait, sender, timeout or credit policy changed.

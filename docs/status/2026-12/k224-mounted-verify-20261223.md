# K224: the owed mounted check on current devel (Dec 23)

Row: [K224](../k/K224.md). **Verdict: PASS on devel `bb5531370e26`, mounted, TCP, one host.** The mount neither died nor
drew a sanitizer report while `truncate()` ran and its inode table grew; the pre-fix commit `a502ddd8b`, built and run
the same way on the same host, died and drew reports. RDMA, a clang build and separate hosts NOTRUN.

In operator terms: two mounts of one healthy cluster; threads of mount B call `truncate()` and
`open(O_WRONLY|O_TRUNC)` on existing files while other threads of B open files that mount A creates in the same
directory. Before the fix B's client could end with `SIGSEGV`, after which every call on that mount returned
`ENOTCONN`. On devel no `truncate()` or `open()` of any series below returned an error or stayed blocked.

## Results

| Series | devel `bb5531370e26` | pre-fix `a502ddd8b` (control) |
|---|---|---|
| plain client | 400 rounds, **0 died** (2,287,750 truncates, 320,000 opens) | not run here; Dec 1: 1 of 400 |
| AddressSanitizer + UBSan client | 50 rounds, **0 died, 0 reports** | 50 rounds, **32 died**, 32 `heap-use-after-free` |
| ThreadSanitizer client | 10 rounds, **0 reports** | 10 rounds, **23 reports** (no death) |
| widened window (measurement build) | 100 rounds, **0 died** | 100 rounds, **31 died** |
| AddressSanitizer, 400 dirty files (`K224_DIRTY=400`) | 50 rounds, 0 died, 0 reports | not run |
| ThreadSanitizer, 400 dirty files | 10 rounds, 0 reports | not run |

The plain series alone proves little (the pre-fix rate was 1 in 400, D189); the weight is on the two sanitizer series
and their control.

**The table moved under running truncates.** The sanitizer and widened clients print each reallocation of a directory's
slab list. Every sanitizer round of devel and control (ASan 50 + 50, TSan 10 + 10, dirty 50 + 10) had truncates and at
least one move of the list (the control's ASan rounds that died early included). Widened window: 200 reallocations in
100 devel rounds, 177 moved, in 93 rounds; control 180, 154 moved, in 97 rounds. The 400 plain rounds are the unpatched
product and print nothing. Devel's mount B opened all 800 new files in every round of every series.

**Reports.** All 55 reports are the control's and are K224's: every one has `efs_client_truncate` on a side. ASan:
19 `idx_get` (`src/meta/metadata.c:621`, the index arrays freed by `idx_init` under `efs_client_adopt_lookup`) and 13
`inode_slab_ensure:198` against `inode_ensure_cap:154` (the slab list). TSan: 20 between `efs_client_truncate` and
`efs_client_adopt_lookup`, 3 between two truncates. First ASan frames: `idx_get:621` < `inode_ptr:1193` <
`efs_export_get_inode:2601` < `efs_client_truncate` (`src/client/ops.c:1969`) < `efs_fuse_truncate_run`. **No report
outside K224's code, on devel or control; no `runtime error:` line; the lock check (`table used without its lock`) did
not fire.** The control's plain and widened deaths were not symbolized.

**The lock hold on the store path** (the row's "by reading only": the chunk-growth check in `src/client/write.c`, taken
when the chunk being stored is not yet in the table): **run.** A measurement line after the hold
(`witness.py patch-chunkgrow`) counted 20,000 passes in the dirty ASan series (every one of 50 rounds) and 4,000 in the
dirty TSan series (10 of 10), with no report and no abort. Without dirty files it is not reached (0). The control has no
hold there and was not run with dirty files, so this shows the hold runs clean, not that the unheld read reports.

## Method

`fstor007`, shared (activity sanitizer; load average about 14 to 18 on 96 threads), EPYC 9274F, Linux
`5.14.0-687.66.1.el9_8`, gcc 11.5.0, Python 3.9.25, libfuse 3.18.3 (`/data1/efs/libfuse/3.18.3`, both arms). Three
members and two mounts on one host, loopback TCP, ports 19400-19499, stores on XFS `/data1` under
`/data1/efs/runs/k224-a5dcbd9c/`, mounts under `/data1/efs/mounts/k224-a5dcbd9c/`.

**gcc, not clang** (the row names clang; none was installed). Only `efs-fuse` is sanitized, with the flags of
`tests/sanitizer_check.sh` (ASan: `-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3
-mtune=generic`; TSan: `-fsanitize=thread`); `efsd` and `efs-mgmt` are the plain build of the same arm.
`ASAN_OPTIONS=detect_leaks=0` (leaks were not looked for), `UBSAN_OPTIONS=print_stacktrace=1`,
`TSAN_OPTIONS="halt_on_error=0 detect_deadlocks=0"`.

Both arms run devel's `witness.py` and test harness; only the three binaries differ. Sanitizer and widened clients of
both arms carry `witness.py patch` (one `fprintf` between the table's `realloc` and the pointer store); devel's two
sanitizer clients also carry `patch-chunkgrow`. The control has no lock check (the fix added it). `witness.py` here has
the added `patch-chunkgrow` mode (commit on this branch); no product source changed.

| `efs-fuse` (SHA-256, first 16) | devel | control |
|---|---|---|
| plain | `9e16e17399445c1c` | `0178791630b39c15` |
| widened | `d94f9ffcd2f06280` | `fbb7de66ff8c711f` |
| ASan | `e0b0e5579beb9bbd` | `b202aeccc4d80442` |
| TSan | `344ed458fb0cbfb3` | `16e1fbdeb8ce6d7f` |
| `efsd` / `efs-mgmt` | `ce7e5634b1d67b2e` / `d1825716475dd74c` | `197ad22e2d9cdb21` / `da6839bac7aff627` |

Reproduce: unpack `git archive` of both commits into `~/orcd/scratch/efs/bb5531370e26-a5dcbd9c-k224/src` and
`.../a502ddd8b000-a5dcbd9c-k224/src` (devel's `witness.py` from this branch), put
`scripts/evidence/k224/mounted_build.sh` as `build.sh`, `scripts/evidence/k224/mounted_run.sh` as `run.sh` in the first
directory's parent, run `bash build.sh`, then

```
bash run.sh pre asan asan 50;    bash run.sh pre tsan tsan 10
bash run.sh devel asan asan 50;  bash run.sh devel tsan tsan 10
bash run.sh devel plain plain 400
bash run.sh pre grow grow 100;   bash run.sh devel grow grow 100
bash run.sh devel asan asandirty 50 400; bash run.sh devel tsan tsandirty 10 400
python3 scripts/evidence/k224/mounted_summary.py <out>/*/
python3 scripts/evidence/k224/reports.py <out>/*-asan*/logs/*mnt*.log <out>/*-tsan*/t.*
```

`reports.py` stops at a path that does not exist, so give it only the files there are. The run deletes nothing
(`EFS_RUN_RM=:`); remove the run, mount and build directories after use.

Kept (not in Git, until approved for removal), on `fstor007`: `/data1/efs/runs/k224-a5dcbd9c` (stores, TSan logs),
`/data1/efs/mounts/k224-a5dcbd9c` (empty mount directories); ORCD home: `~/orcd/scratch/efs/bb5531370e26-a5dcbd9c-k224`
(builds, results and logs in `out/`) and `~/orcd/scratch/efs/a502ddd8b000-a5dcbd9c-k224`.

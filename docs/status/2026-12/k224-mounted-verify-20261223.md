# K224: the owed mounted check on current devel (Dec 23)

Row: [K224](../k/K224.md). **Verdict: PASS on devel `bb5531370e26`, mounted, TCP, one host per series.** The mount neither died nor
drew a sanitizer report while `truncate()` ran and its inode table grew; the pre-fix commit `a502ddd8b`, built and run
the same way on the same hosts, died and drew reports. RDMA, a clang build and separate hosts NOTRUN.

In operator terms: two mounts of one healthy cluster; threads of mount B call `truncate()` and
`open(O_WRONLY|O_TRUNC)` on existing files while other threads of B open files that mount A creates in the same
directory. Before the fix B's client could end with `SIGSEGV`, after which every call on that mount returned
`ENOTCONN`. On devel no `truncate()` or `open()` of any series below returned an error or stayed blocked.

## Results

| Series (client) | host | devel `bb5531370e26` | pre-fix `a502ddd8b` (control) |
|---|---|---|---|
| plain | fstor007 | 400 rounds, **0 died** (2,287,750 truncates, 320,000 opens) | not run here; Dec 1: 1 of 400 |
| AddressSanitizer + UBSan, unmodified source | fcstor004 | 50 rounds, **0 died, 0 reports** | 50 rounds, **3 died**, 3 `heap-use-after-free` |
| ThreadSanitizer, unmodified source | fcstor004 | 10 rounds, **0 reports** | 10 rounds, **19 reports** (no death) |

The plain series alone proves little (the pre-fix rate was 1 in 400, D189); the weight is on the two sanitizer series
and their control. Dec 1 saw 19 of 50 and 21 reports on another host; rates are not compared across hosts or commits.

Measurement builds (one `fprintf` between the table's `realloc` and the pointer store, `witness.py patch`, which widens
the window), on `fstor007`, to count the moves per round:

| Series | devel | control |
|---|---|---|
| AddressSanitizer + UBSan, 50 rounds | 0 died, 0 reports | 32 died, 32 reports |
| ThreadSanitizer, 10 rounds | 0 reports | 23 reports |
| no sanitizer, 100 rounds | 0 died | 31 died |
| AddressSanitizer, 400 dirty files (`K224_DIRTY=400`), 50 rounds | 0 died, 0 reports | not run |
| ThreadSanitizer, 400 dirty files, 10 rounds | 0 reports | not run |

**The table moved under running truncates.** The sanitizer and widened clients print each reallocation of a directory's
slab list. Every sanitizer round of the measurement builds, devel and control (ASan 50 + 50, TSan 10 + 10, dirty 50 + 10), had truncates and at
least one move of the list (the control's ASan rounds that died early included). Widened window: 200 reallocations in
100 devel rounds, 177 moved, in 93 rounds; control 180, 154 moved, in 97 rounds. The unmodified builds (the 400 plain
rounds and the four unmodified sanitizer series) print no move. Devel's mount B opened all 800 new files in every round of every series.

**Reports.** Every report is the control's and is K224's: each has `efs_client_truncate` on a side. Unmodified
sources: ASan 3, `idx_get` (`src/meta/metadata.c:618`, the index arrays freed by `idx_init` under
`efs_client_adopt_lookup`); TSan 19. Measurement builds: ASan 19 `idx_get:621` and 13 `inode_slab_ensure:198` against
`inode_ensure_cap:154` (the slab list); TSan 23, of which 20 between truncate and lookup and 3 between two truncates.
First ASan frames: `idx_get` < `inode_ptr` < `efs_export_get_inode` < `efs_client_truncate` (`src/client/ops.c:1969`) <
`efs_fuse_truncate_run`. **No report outside K224's code, on devel or control; no `runtime error:` line; the lock check
(`table used without its lock`) did not fire.** The control's widened deaths (no sanitizer) were not symbolized.

**The lock hold on the store path** (the row's "by reading only": the chunk-growth check in `src/client/write.c`, taken
when the chunk being stored is not yet in the table): **run.** A measurement line after the hold
(`witness.py patch-chunkgrow`) counted 20,000 passes in the dirty ASan series (every one of 50 rounds) and 4,000 in the
dirty TSan series (10 of 10), with no report and no abort. They ran beside the truncates: in the mount log they are
printed between the two reallocations of the main directory's list, which happen while the truncate threads run. Without dirty files it is not reached (0). The control has no
hold there and was not run with dirty files, so this shows the hold runs clean, not that the unheld read reports.

## Method

Both hosts shared (activity sanitizer): `fstor007` (EPYC 9274F, 96 threads, stores on XFS `/data1`,
`/data1/efs/runs/k224-a5dcbd9c/`, mounts `/data1/efs/mounts/k224-a5dcbd9c/`, libfuse `/data1/efs/libfuse/3.18.3`) and
`fcstor004` (24 threads, stores `/data1/02/k224-a5dcbd9c/`, mounts `/tmp/efs/mounts/k224-a5dcbd9c/`, libfuse
`~/efs/libfuse/3.18.3`; each host's builds are its own, `-march=native`). ORCD, gcc 11.5.0, Python 3.9. Three members
and two mounts on one host, loopback TCP, ports 19400-19499, quota 16G per member, default (direct) I/O. Each arm uses
the same libfuse on a host.

**gcc, not clang** (the row names clang; none was installed). Only `efs-fuse` is sanitized, with the flags of
`tests/sanitizer_check.sh` (ASan: `-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3
-mtune=generic`; TSan: `-fsanitize=thread`); `efsd` and `efs-mgmt` are the plain build of the same arm.
`ASAN_OPTIONS=detect_leaks=0` (leaks were not looked for), `UBSAN_OPTIONS=print_stacktrace=1`,
`TSAN_OPTIONS="halt_on_error=0 detect_deadlocks=0"`.

Both arms run devel's `witness.py` and test harness; only the three binaries differ. The "unmodified" sanitizer
clients (`asan0`, `tsan0`) have no source change. The measurement builds of both arms carry `witness.py patch`;
devel's measurement sanitizer clients also carry `patch-chunkgrow`. The control has no lock check (the fix added it). `witness.py` here has
the added `patch-chunkgrow` mode (commit on this branch); no product source changed.

| SHA-256, first 16 | devel | control |
|---|---|---|
| `efs-fuse` plain (`fstor007`) | `9e16e17399445c1c` | `0178791630b39c15` |
| `efs-fuse` ASan, unmodified (`fcstor004`) | `7b15caa9d904d726` | `69f25c5687a96be2` |
| `efs-fuse` TSan, unmodified (`fcstor004`) | `cf0b0dfe6e891b6b` | `3c091e3a7ac59601` |
| `efs-fuse` widened / ASan / TSan, measurement (`fstor007`) | `d94f9ffcd2f06280` / `e0b0e5579beb9bbd` / `344ed458fb0cbfb3` | `fbb7de66ff8c711f` / `b202aeccc4d80442` / `16e1fbdeb8ce6d7f` |
| `efsd` (`fstor007`; `fcstor004`) | `ce7e5634b1d67b2e`; `180b5a7d8192ce17` | `197ad22e2d9cdb21`; `a55e4a7d788f81ca` |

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
# the unmodified sanitizer series, on fcstor004 (same two scripts, as build.sh and run.sh in a second directory):
export K224_D=~/orcd/scratch/efs/bb5531370e26-a5dcbd9c-k224-fc K224_FUSE=~/efs/libfuse/3.18.3 K224_VOL=/data1/02 \
  K224_RUNS=/data1/02/k224-a5dcbd9c K224_MOUNTS=/tmp/efs/mounts/k224-a5dcbd9c K224_VARIANTS="plain asan0 tsan0"
bash $K224_D/build.sh
bash $K224_D/run.sh pre asan0 asan0 50;   bash $K224_D/run.sh pre tsan0 tsan0 10
bash $K224_D/run.sh devel asan0 asan0 50; bash $K224_D/run.sh devel tsan0 tsan0 10
python3 scripts/evidence/k224/mounted_summary.py <out>/<series> ...
python3 scripts/evidence/k224/reports.py <out>/*-asan*/logs/*mnt*.log <out>/*-tsan*/t.*
```

`reports.py` stops at a path that does not exist, so give it only the files there are. The run deletes nothing
(`EFS_RUN_RM=:`); remove the run, mount and build directories after use.

Not run: a clang build, RDMA, separate hosts, the control's plain series and dirty series, leak detection,
`make test`; the control's widened deaths were not symbolized.

Kept (not in Git, until approved for removal). `fstor007`: `/data1/efs/runs/k224-a5dcbd9c`,
`/data1/efs/mounts/k224-a5dcbd9c`. `fcstor004`: `/data1/02/k224-a5dcbd9c`, `/tmp/efs/mounts/k224-a5dcbd9c`. ORCD home
(shared): `~/orcd/scratch/efs/bb5531370e26-a5dcbd9c-k224` (builds, `out/`),
`~/orcd/scratch/efs/bb5531370e26-a5dcbd9c-k224-fc` (builds, `out/`; `run-failed.out` is a start that found no unmodified
build) and `~/orcd/scratch/efs/a502ddd8b000-a5dcbd9c-k224`.

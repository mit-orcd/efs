# K256 capacity probes on December 16–17

**FAIL during fill.** The completed probes show much slower small writes after adding many files. They do not establish a cause. The small-file fixture stopped on a storage error before the 931 GiB checkpoint. The [K256 row](../../../docs/status/k/K256.md) describes that event. These observations do not change its verdict on leader placement.

## Measured rates

Each entry is the median of five repeats. Writes are aggregate GiB/s through the last successful `fsync()` and `close()`. Creates are exclusive empty opens and closes per second. Layout gives the member leading group 0 followed by the member leading group 2. Across 300 rows the sampled leader IDs and terms matched before and after each probe. This is a boundary check. The first five large and two small rows have gaps in metadata sampling.

| Fill file | GiB filled | Layout | 4 KiB × 1 | 4 KiB × 4 | 128 KiB × 1 | 128 KiB × 4 | Creates/s |
|---|---:|---|---:|---:|---:|---:|---:|
| 1 GiB | 0 | 1/1 | 0.14955 | 0.30893 | 0.34679 | 0.61548 | 310.48 |
| 1 GiB | 0 | 1/2 | 0.14369 | 0.28481 | 0.42037 | 0.61884 | 345.51 |
| 1 GiB | 466 | 1/1 | 0.06970 | 0.07049 | 0.08528 | 0.12455 | 296.28 |
| 1 GiB | 466 | 1/2 | 0.06574 | 0.07312 | 0.07186 | 0.09075 | 363.10 |
| 1 GiB | 931 | 1/1 | 0.06294 | 0.06598 | 0.09074 | 0.06884 | 285.35 |
| 1 GiB | 931 | 1/2 | 0.06297 | 0.07186 | 0.08644 | 0.08743 | 326.79 |
| 1 GiB | 1397 | 1/1 | 0.05450 | 0.04742 | 0.05426 | 0.06326 | 346.43 |
| 1 GiB | 1397 | 1/2 | 0.05195 | 0.05110 | 0.05008 | 0.06954 | 301.26 |
| 1 MiB | 0 | 1/1 | 0.15397 | 0.29867 | 0.34451 | 0.58398 | 311.91 |
| 1 MiB | 0 | 1/2 | 0.16136 | 0.28122 | 0.39037 | 0.53554 | 316.52 |
| 1 MiB | 466 | 1/1 | 0.02997 | 0.00126 | 0.04158 | 0.05428 | 280.06 |
| 1 MiB | 466 | 1/2 | 0.02267 | 0.00092 | 0.02769 | 0.04473 | 332.99 |

At 466 GiB the two fixtures contained 466 or 477,184 files. The 4 KiB four-writer results differed sharply. The number of files, fill concurrency, run order and elapsed time changed together. There was also substantial variation between repeats. No isolated file-count effect follows.

## Reproduction

Stock `484e8f5fd359b1ed500ca6f698654c8da86572d4`, libfuse 3.18.3, daemon SHA-256 `d1b62335a7fe5e57312142dd03b1e20f2a0b91597c503d6f15eb6641d6f3b44d`. Build `efsd efs-mgmt efs-fuse` with `make EFS_GIT_ID=484e8f5fd359 EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" efsd efs-mgmt efs-fuse`. Use three private XFS stores on fcstor011–013, 1,536 GiB per member, TCP and one FUSE mount on fcstor006. Use freshly granted paths and free ports. Historical fixtures have been retired.

Fill separate fresh fixtures cumulatively to 0, 466, 931 and 1,397 GiB. Each filler uses exclusive create, repeated writes of the first MiB from SHAKE256 of ASCII `K365 sequential writes`, sync and close. For each repeat alternate layout order, split first on odd repeats. At each layout run 4 KiB then 128 KiB, each with one then four simultaneous writers. Give each writer a new file and one GiB of ordinary buffered writes. Use the first block-sized slice of the same payload. Python memoryview alignment was unspecified. Time from barrier release through all closes. Then time 200 consecutive empty exclusive creates. Remove only each probe's files inside the test mount. Record member CPU and leader terms around each probe. Use independent fresh stores for subsequent runs and retain failed fixtures for review.

The large fill used up to eight writers. After 466 GiB, eight offset-zero writes returned EIO in 30,000–30,001 ms on December 16. The operator resumed only after checking the files, completing the affected eight with append and sync, and verifying content on remount. Later fill used one writer. The small-file fixture used one writer. Its later EIO on December 17 is a separate event. Small 931 and 1,397 GiB probes are NOTRUN.

The retained driver is `2026-12-14/you-are-codex-4-task-measure/work/k256/run.py` under the Codex workspace. In its output folder `outputs/k256`, group `per-run.jsonl` by file_mib, fill_gib, split, kib and writers. Take the median of gib_s or creates_s. This review recomputed all 60 medians. The input SHA-256 is `c6d459f7e00b352cc71a8c39236f9dca119c21e894ff7d13208b1b2f8053c735`. No test was rerun.

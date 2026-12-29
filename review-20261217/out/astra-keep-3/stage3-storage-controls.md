# K350 direct-write controls and local allocation

Historical measurements, reviewed December 28, 2026. No reruns or new release verdicts.
Figures describe only the stated builds. Missing counters are unknown. All source
folders below are relative to `2026-11-25/efs-stage3-review-20261125/outputs/`
in the Codex workspace. The retained archive directory is
`2026-12-18/read-the-efs-tracker-check-for/part3/stage3/` in that workspace.
Its `archives.tsv` lists SHA-256 digests. Each full archive preserves the original
folder under `outputs/`. Restore to private scratch when needed. The historical
drivers contain site paths. For a repeat, use fresh approved local stores and mounts,
check binary hashes and leader placement, and collect receipts before stopping
only the private processes. No historical store or live service is a test fixture.

## Three blocks on node9900

These were standalone Linux probes on XFS. They did not run EFS.
Use two processes per arm, 1,024 aligned O_DIRECT writev calls each,
64 KiB pre-touched payload plus 4 KiB tail. Use a fresh private file per call
for the original arm. For extension, advance the offset on one file.
For overwrite, allocate, write and sync the full file before the test.
Linux was 5.14.0-687.39.1.el9_8.x86_64. See `direct-offset-20261212`
in `storage-controls.tar.zst`. The slow first writes on /data1 were
1,450/6,144 (23.60%). Overwrite and extension do not count as first writes
to distinct files.

| Target | Calls | writev p50 µs | p95 µs | >1 ms |
|---|---:|---:|---:|---:|
| /data1, original one new file per write | 6,144 | 76.44 | 6,396.36 | 1,450 |
| /data1, direct extend one new file | 6,144 | 36.31 | 39.73 | 0 |
| /data1, direct overwrite after fallocate, full write and fsync | 6,144 | 25.17 | 27.38 | 0 |
| /, direct extend one new file | 6,144 | 51.21 | 75.41 | 0 |
| /data1, buffered extend with one final fsync per file | 6,144 | 23.71 | 30.68 | 0 |
| /, shape-matched one new file per write (separate control) | 2,048 | 78.01 | 100.80 | 0 |

In `direct-thp-20261212`, rotate A/B/C, C/A/B, B/C/A.
A already touched and reused both buffers. B repeated that operation.
C disabled THP in the probe process only. First writes over 1 ms were
25.67%, 25.59% and 25.91%, respectively. The slow tail persisted.

| Arm | Calls | p50 µs | p95 µs | Above 1 ms |
|---|---:|---:|---:|---:|
| A, original | 6,144 | 81.32 | 6,460.47 | 1,577 |
| B, pre-touched and reused | 6,144 | 79.16 | 6,444.89 | 1,572 |
| C, process THP disabled | 6,144 | 78.78 | 6,442.68 | 1,592 |

## Extent placement

In `xfs-allocation-20261212`, vary file size on the same host. Collect first
extent starts via FIEMAP after each batch. The filesystem reported 32 allocation
groups, 24,418,936 blocks per group and 4,096-byte blocks. Divide the byte
offset by the group size and round down to obtain the group number.

| File KiB | Calls | writev p95 µs | >1 ms | 32 KiB-start aligned | 64 KiB-start aligned |
|---:|---:|---:|---:|---:|---:|
| 4 | 1,536 | 32.991 | 0 | 164 | 82 |
| 16 | 1,536 | 43.231 | 0 | 642 | 324 |
| 28 | 1,536 | 41.411 | 0 | 186 | 91 |
| 32 | 1,536 | 399.364 | 0 | 1,536 | 768 |
| 68 | 1,536 | 6,409.250 | 438 | 1,536 | 768 |
| 128 | 1,536 | 6,281.739 | 1,210 | 1,536 | 768 |
| 1,024 | 1,536 | 6,375.570 | 978 | 1,536 | 768 |

There were no first writes above 1 ms up to 32 KiB. For 68, 128 and 1,024 KiB
the corresponding shares were 28.52%, 78.78% and 63.67%.

In `xfs-peer-growth-20261212`, choose a directory via one witness file
in allocation group 8 on node9900. Grow it by 10,000 new files ten times,
verifying placement after each step. Observed 0/100,000 (0%) over 1 ms,
all in group 8. Per-step p95 ranged from 92.651 to 93.920 microseconds.
The 5% stopping threshold was never reached. The peer probe used node9901.
The first staging attempt failed before any writes. Retain that failure
separately from the completed run in `storage-controls.tar.zst`.
The controls establish a placement-dependent result on these volumes.
They do not establish an EFS write rate or a filesystem tuning rule.

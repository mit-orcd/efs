# December 20–22 controls for writes, space and metadata

These are historical measurements. The mounted space tests used a
version from before K431. The metadata matrix is partial. Neither
can establish current release readiness.

## K260 mounted writes

Build stock `65d80c3478ad853f107952f3781f1f61587225cd` and the instrumented
client `5efa5bbaa5852972ea7a599eef9d6d9a73be9539` with Linux libfuse
3.18.3. Use fcstor004 as the client and three separate XFS members
on fcstor003, fcstor006 and fcstor007. From one writer create a fresh
exclusive 10 GiB file. Repeat a deterministic pseudorandom block, fsync
and close. Time open through close. On a second mount using a different
seed member verify every byte outside that interval. Run three plain
trials per cell. The measured medians and ranges below exclude tracing.

| Transport | 1 MiB writes, MiB/s | 128 KiB writes, MiB/s |
| --- | ---: | ---: |
| TCP | 437 (426–564) | 283 (275–316) |
| RDMA | 359 (317–552) | 194 (192–203) |

Trace stock and instrumented arms separately. Across six 1 MiB
instrumented arms, all 10,240 writes per arm joined to callbacks.
Observed REPORT lifetimes overlapped 6.298–8.542 s of inode wait
on TCP and 9.359–10.265 s on RDMA. Overlap alone cannot assign cause.
The first 128 KiB TCP stock trace hit the 105 s limit. Other full
128 KiB trace arms were NOTRUN. Use the saved `efs-sol-space/work/k260-host`
build, measure and analysis scripts for #683.

## K350 near-full return values

On each of node9901 and node9900 use three private 512 MiB quota members
on that host and a separate fstor007 TCP mount, stock `65d80c3478ad`.
The historical test used an isolated fill fixture with a watchdog.
Only reproduce on dedicated capacity with independent relief available.
First check a nonjoining startup near 90% used. Then test the physical
guard, release the controlled tail, verify recovery on the same mount,
return to 90% and test logical quota. Cycle calls from 4 to 64 KiB in
4 KiB steps. Record write, fsync and close separately.

| One trial per device layout | node9901 | node9900 |
| --- | ---: | ---: |
| Nonjoining startup exit status | 1 | 1 |
| Physical free at guard observation, bytes | 158,088,364,032 | 158,108,307,456 |
| Verified recovery upper bound after relief | 15.700 s | 12.530 s |
| Writes returning ENOSPC | 0 | 0 |

At the physical guard each writer reported 8,388,608 bytes over 244
calls before fsync and close returned ENOSPC. In the quota case fsync
also failed first. Check buffered data with a separate readback.
The worker did not record the share of first writes over 1 ms in the
near-full table. The saved run sheet is
`efs-sol-space/outputs/k350-near-full-results.md`.

## Metadata-only refusal and early M2 matrix

The December 21 local Mac diagnostic for the phase 4 patch tested a
local rebuild and the RPC refusals. The first local rebuild assertion
aborted. On the revised tree the marked member stopped rebuild with
a diagnostic, the full member reached storage and the refusal check
passed. To repeat use the archived phase 4 change and its parent,
`python3 tests/test_metadata_only_refusal.py`, with the same test on
both. The saved v27 patch identifies commit `361cb0fed9b8`. The initial
red and green files do not identify the exact rebased binary. This is
a focused check, with no suite verdict.

For the separate December 21 M2 measurements on fcstor009 build
`fdc8868e2dd2` for both client and three local TCP voters. Use distinct
XFS drives for slots 12, 13 and 14. Start independent single-worker
benchmark clients in cohorts with pipe release. Take Raft status on
both groups and diskstats around each cohort. Divide operation counts
by phase envelopes. Record repetitions separately.

| Estimated operations/s | 4 clients | 16 clients |
| --- | ---: | ---: |
| Create | 2,269 | 5,481 |
| Rename | 482 | 658 |
| Unlink | 998 | 1,017 |
| Stat | 6,421 | 5,041 |

At 16 clients the combined last-index change was 44,846,380 across
6,792,720 measured operations. Setup and background work are included.
Do not treat the ratio as entries per create. The scaling limit,
repeatability and rename-only CPU share remain unmeasured. For the
actual matrix use `efs-sol-meta-bench/work/m2-live` and its
`build.sh`, `calibrate.sh`, `matrix.sh`, `cohort.py` and
`report-calculations.py`. The earlier fixed-count plan used a different
pin. Stop only private processes and release mounts after the checks.

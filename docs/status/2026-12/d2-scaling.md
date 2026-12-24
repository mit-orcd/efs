# D2 IOR throughput by member count

## Results

Across the three rounds with matching hold snapshots, median file-per-process writes rose from 605.07 to 619.62 to 687.56 MiB/s. Median shared-file writes peaked at six members. Neither read layout rose at both steps, and shared-file reads had a lower median at each step.

Throughput in MiB/s. Writes include fsync. Reads immediately followed writes with cache state uncontrolled.

| Round | Attempt | Members | File-per-process write | File-per-process read | Shared-file write | Shared-file read |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 3 | 629.69 | 1516.24 | 538.09 | 1757.29 |
| 1 | 1 | 6 | 594.59 | 1270.08 | 575.22 | 1640.14 |
| 1 | 1 | 9 | 687.56 | 1274.08 | 575.79 | 1603.40 |
| 2 | 1 | 3 | 565.19 | 1304.96 | 456.20 | 1557.13 |
| 2 | 1 | 6 | 689.35 | 1319.94 | 541.92 | 1519.56 |
| 2 | 1 | 9 | 791.25 | 1436.50 | 541.11 | 1618.12 |
| 3 | 1 | 3 | 594.00 | 1466.18 | 522.04 | 1794.56 |
| 3 | 1 | 6 | 687.25 | 1331.23 | 572.34 | 1725.63 |
| 3 | 1 | 9 | 716.83 | 1361.25 | 571.16 | 1656.24 |
| 3 | 2 | 3 | 605.07 | 1456.19 | 552.57 | 1767.43 |
| 3 | 2 | 6 | 619.62 | 1397.50 | 597.33 | 1725.18 |
| 3 | 2 | 9 | 638.13 | 1333.24 | 546.90 | 1265.96 |

### Within-round comparisons

- Round 1, attempt 1. Hold snapshots matched. Throughput failed to rise for file-per-process write at 3 to 6, file-per-process read at 3 to 6, shared-file read at 3 to 6 and 6 to 9.
- Round 2, attempt 1. Hold snapshots matched. Throughput failed to rise for shared-file write at 6 to 9, shared-file read at 3 to 6.
- Round 3, attempt 1. The fcstor006 hold for final-join tests ended between the start and first arm snapshot. This round was repeated with fresh stores. Throughput failed to rise for file-per-process read at 3 to 6, shared-file write at 6 to 9, shared-file read at 3 to 6 and 6 to 9.
- Round 3, attempt 2. Hold snapshots matched. Throughput failed to rise for file-per-process read at 3 to 6 and 6 to 9, shared-file write at 6 to 9, shared-file read at 3 to 6 and 6 to 9.

### Across rounds

Median (minimum–maximum, count) in MiB/s across complete rounds with matching hold snapshots.

| Category | 3 members | 6 members | 9 members |
| --- | ---: | ---: | ---: |
| File-per-process write | 605.07 (565.19–629.69, 3) | 619.62 (594.59–689.35, 3) | 687.56 (638.13–791.25, 3) |
| File-per-process read | 1456.19 (1304.96–1516.24, 3) | 1319.94 (1270.08–1397.50, 3) | 1333.24 (1274.08–1436.50, 3) |
| Shared-file write | 538.09 (456.20–552.57, 3) | 575.22 (541.92–597.33, 3) | 546.90 (541.11–575.79, 3) |
| Shared-file read | 1757.29 (1557.13–1767.43, 3) | 1640.14 (1519.56–1725.18, 3) | 1603.40 (1265.96–1618.12, 3) |

## Member CPU and drives

Each row covers one IOR invocation, including MPI startup, both I/O phases, and exit. The sampler recorded cumulative user and system CPU ticks for the owned efsd and counters for its NVMe device about every 200 ms. Device counters include all activity on the drive. Short invocations, shared hosts, and unverified clock alignment limit attribution to individual phases. A terminal telemetry sample was omitted where the member exited between the sampler’s process-existence check and its counter read.

| Round/attempt | Members | Layout | Member CPU ticks | Drive read MiB | Drive write MiB | Drive busy ms |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| 1/1 | 3 | fpp | 71.0 (67.0–113.0) | 141.8 (141.8–141.8) | 154.9 (154.0–159.8) | 433.0 (411.0–471.0) |
| 1/1 | 3 | shared | 69.0 (66.0–108.0) | 134.5 (131.2–134.9) | 154.3 (153.9–160.2) | 495.0 (476.0–539.0) |
| 1/1 | 6 | fpp | 50.0 (24.0–80.0) | 73.6 (73.3–74.0) | 79.0 (68.9–83.7) | 282.5 (92.0–412.0) |
| 1/1 | 6 | shared | 43.5 (23.0–81.0) | 69.7 (68.1–69.9) | 77.8 (68.7–83.9) | 243.5 (102.0–398.0) |
| 1/1 | 9 | fpp | 18.0 (14.0–67.0) | 51.9 (51.5–52.3) | 46.1 (45.7–60.9) | 83.0 (60.0–439.0) |
| 1/1 | 9 | shared | 15.0 (12.0–73.0) | 45.2 (45.1–45.4) | 45.9 (45.7–62.1) | 78.0 (55.0–441.0) |
| 2/1 | 3 | fpp | 104.0 (74.0–104.0) | 149.1 (149.0–149.4) | 157.2 (156.6–160.7) | 569.0 (506.0–579.0) |
| 2/1 | 3 | shared | 89.0 (76.0–108.0) | 141.8 (141.7–142.0) | 154.4 (154.1–155.9) | 480.0 (459.0–506.0) |
| 2/1 | 6 | fpp | 47.0 (23.0–90.0) | 75.7 (75.4–75.9) | 78.6 (69.0–83.8) | 275.0 (96.0–430.0) |
| 2/1 | 6 | shared | 47.5 (23.0–81.0) | 68.4 (68.3–68.8) | 77.6 (68.6–83.0) | 256.0 (87.0–400.0) |
| 2/1 | 9 | fpp | 17.0 (13.0–88.0) | 48.0 (45.6–48.1) | 46.2 (45.7–58.7) | 80.0 (58.0–320.0) |
| 2/1 | 9 | shared | 17.0 (14.0–89.0) | 46.6 (46.4–46.7) | 46.9 (45.7–59.7) | 84.0 (62.0–363.0) |
| 3/1 | 3 | fpp | 70.0 (67.0–111.0) | 142.5 (142.4–142.7) | 154.0 (153.8–157.0) | 392.0 (386.0–426.0) |
| 3/1 | 3 | shared | 64.0 (63.0–103.0) | 133.8 (133.7–133.9) | 153.8 (153.4–155.1) | 427.0 (417.0–451.0) |
| 3/1 | 6 | fpp | 43.0 (24.0–85.0) | 73.5 (73.2–74.1) | 79.2 (68.8–83.9) | 289.5 (91.0–418.0) |
| 3/1 | 6 | shared | 41.0 (22.0–74.0) | 69.0 (60.2–69.1) | 77.8 (68.7–83.3) | 269.5 (83.0–397.0) |
| 3/1 | 9 | fpp | 17.0 (14.0–65.0) | 48.2 (46.4–48.3) | 46.1 (45.5–59.8) | 83.0 (61.0–350.0) |
| 3/1 | 9 | shared | 16.0 (14.0–58.0) | 46.3 (39.2–46.6) | 45.9 (45.7–60.7) | 75.0 (64.0–393.0) |
| 3/2 | 3 | fpp | 73.0 (72.0–118.0) | 149.7 (149.4–150.1) | 155.6 (155.5–159.9) | 436.0 (434.0–487.0) |
| 3/2 | 3 | shared | 68.0 (64.0–103.0) | 135.6 (135.5–135.6) | 153.9 (153.5–155.8) | 456.0 (455.0–479.0) |
| 3/2 | 6 | fpp | 44.5 (23.0–91.0) | 72.6 (72.2–73.0) | 78.8 (69.1–84.0) | 283.5 (97.0–405.0) |
| 3/2 | 6 | shared | 41.5 (22.0–84.0) | 68.2 (68.1–68.3) | 77.5 (68.7–84.2) | 283.5 (86.0–419.0) |
| 3/2 | 9 | fpp | 16.0 (15.0–64.0) | 49.9 (49.7–50.1) | 46.1 (45.7–59.9) | 75.0 (58.0–375.0) |
| 3/2 | 9 | shared | 16.0 (14.0–57.0) | 60.6 (54.9–62.2) | 46.0 (45.8–59.1) | 84.0 (76.0–377.0) |

The table reports medians and minimum–maximum ranges across members. For throughput steps that failed to rise, the paired observations below give the busiest member process and busiest drive for that invocation. The two maxima can come from different hosts.

| Round/attempt | Layout | Member step | Throughput that did not rise | Peak member CPU ticks | Peak drive busy ms |
| --- | --- | --- | --- | ---: | ---: |
| 1/1 | fpp | 3 to 6 | write, read | 113 → 80 | 471 → 412 |
| 1/1 | shared | 3 to 6 | read | 108 → 81 | 539 → 398 |
| 1/1 | shared | 6 to 9 | read | 81 → 73 | 398 → 441 |
| 2/1 | shared | 3 to 6 | read | 108 → 81 | 506 → 400 |
| 2/1 | shared | 6 to 9 | write | 81 → 89 | 400 → 363 |
| 3/1 | fpp | 3 to 6 | read | 111 → 85 | 426 → 418 |
| 3/1 | shared | 3 to 6 | read | 103 → 74 | 451 → 397 |
| 3/1 | shared | 6 to 9 | write, read | 74 → 58 | 397 → 393 |
| 3/2 | fpp | 3 to 6 | read | 118 → 91 | 487 → 405 |
| 3/2 | shared | 3 to 6 | read | 103 → 84 | 479 → 419 |
| 3/2 | fpp | 6 to 9 | read | 91 → 64 | 405 → 375 |
| 3/2 | shared | 6 to 9 | write, read | 84 → 57 | 419 → 377 |

## Configuration and evidence

- D48 stock base 89c55a73d17ebae23c13c6f7a76d553185191f9f, built once on fcstor003 with private libfuse 3.18.3. TCP throughout. The fixed client and all 16 ranks ran on fcstor005.
- The three-member prefix was fcstor003, fcstor004, fcstor006. The six-member prefix added fcstor007, fcstor008, fcstor009. The nine-member prefix added fcstor010, fcstor011, fcstor012. Each member used one drive at /data1/13. The devices in member order were nvme12n1, nvme5n1, nvme13n1, nvme5n1, nvme13n1, nvme5n1, nvme12n1, nvme13n1, nvme4n1.
- IOR 4.0.0 with Open MPI 5.0.10rc2. All ranks mapped and bound to cores. POSIX buffered, 16 MiB per rank, 1 MiB transfers, one segment and 256 MiB per invocation. Flags included -w -r -e -k --warningAsErrors and -F for file per process. Each measured mount was preceded by an in-screen 16-rank placement check.
- Planned round order was 3/6/9, 9/6/3, 3/6/9. File-per-process ran first in rounds 1 and 3. Shared-file ran first in round 2. Tracker cluster holds were shared. Snapshots were captured at each round start and after each arm. Sanitizer holds on fcstor003 and fcstor007 were present at preflight. A hold starting and ending between snapshots can go unobserved.
- The initial attempt d2-809-r1-a1-n3 ran no measured I/O. The MPI loader failed with missing libpmix.so.2. The ordinary drain and unmount succeeded after using the verified mount environment with TMPDIR unset, followed by normal member stops. The fresh campaign set TMPDIR and the library path inside each measurement screen.
- Retained source tree /home/erbmi1/efs/src/89c55a73d17e-astra. Source archive, build logs, IOR logs, raw member counters and failed-arm evidence under /home/erbmi1/orcd/scratch/efs/d2-809.
- Failed-arm stores remain on fcstor003, fcstor004 and fcstor006 at /data1/13/d2-809-r1-a1-n3. Measured stores remain under the following directory names on the corresponding member prefix.

  - /data1/13/d2-809-b-r1-a1-n3
  - /data1/13/d2-809-b-r1-a1-n6
  - /data1/13/d2-809-b-r1-a1-n9
  - /data1/13/d2-809-b-r2-a1-n3
  - /data1/13/d2-809-b-r2-a1-n6
  - /data1/13/d2-809-b-r2-a1-n9
  - /data1/13/d2-809-b-r3-a1-n3
  - /data1/13/d2-809-b-r3-a1-n6
  - /data1/13/d2-809-b-r3-a1-n9
  - /data1/13/d2-809-b-r3-a2-n3
  - /data1/13/d2-809-b-r3-a2-n6
  - /data1/13/d2-809-b-r3-a2-n9

NOTRUN includes cold-cache reads, dedicated-host comparison, RDMA, and phase-isolated member CPU and drive counters. No test suite ran on the hosts.

# Alpha 1.1 reader controls, December 18

K401 round 7 Part A tracks sequential access per open description. The
benefit depended on request size. The immutable-file trials passed byte
verification. They leave the behavior of an outstanding speculative read
across truncate, overwrite, recall or reopen untested.

## Fresh mounts

Use a single FUSE client on fcstor003 and three separate 2+1 members on
fcstor007, fcstor008 and fcstor009. Use new XFS stores on the assigned
devices. Build both clients from the indicated revision, with the same
probes and libfuse. The only candidate change is the Part A diff with
SHA-256 `cc4b48118ce57ab327921568b3c88340531c3cfae9fbeb7d70f2e27cd2535cb5`.
Keep TCP and RDMA fixtures separate. For each pair, alternate build order,
remount, compare completed reads to seeded data and require timed member
GETs. Check actual RDMA frame and payload counters for RDMA results.

| Trial | Build | Measured result |
| --- | --- | --- |
| Five pairs, 8 readers × 64 KiB, TCP | eb34b7428188 | +41.87% paired gain, 2.34% plain spread |
| Five eligible pairs, same shape over RDMA | eb34b7428188 | +53.07%, 1.22% spread |
| Eight readers × 4 KiB, RDMA | eb34b7428188 | −0.01%, 1.85% spread |
| Pause and resume the same TCP member | eb34b7428188 | 442,755 verified 64 KiB reads |
| RDMA pause and graceful restart, separate tests | 61d548b674f9 | 444,636 and 561,415 verified reads |
| RDMA abrupt loss and rejoin | 726b3f233cc2 | 769,733 verified reads |

For the TCP pause allocate disjoint 256 MiB regions to eight depth-one
readers. Read 64 MiB healthy, cycle over the next 128 MiB during a
ten-second pause, then read the last 64 MiB after return. The initial
timeout without a confirmed stop is excluded. For each RDMA fault use
five fresh pairs, validate the returning member's GETs and check for
a new incarnation after restart. No short, wrong or failed application
reads were recorded in the qualifying fault arms. A separate time audit
put the start of one early “settled” window at just 22.69 seconds.

## Four-minute check

For #633 build `0e1b62904a62`. Write and sync one random 24 GiB file
through a stock mount. Verify the whole file, leave caches alone and
use a fresh mount for each timed arm. Have each of eight O_DIRECT
descriptions read and verify its own 3 GiB region at depth one. Exclude
the first 64 MiB per reader. Loop at 64 KiB for four minutes without
resetting at minute boundaries. Run plain then A, reverse, then plain
then A. Require at least 0.90 member GET bytes per verified byte,
positive GET and RDMA activity per member, no GET errors and less
than one second of boundary skew. There were 46,009,982 verified reads.

| Minute | Plain GiB/s | A GiB/s | Median paired change |
| ---: | ---: | ---: | ---: |
| 1 | 1.533 | 2.365 | +54.71% |
| 2 | 1.521 | 2.361 | +55.74% |
| 3 | 1.521 | 2.364 | +55.21% |
| 4 | 1.518 | 2.392 | +56.75% |

On `fd223ff6851e` repeat with GNU coreutils 8.32 through FUSE,
five fresh pairs each. Ordinary tool opens still used FUSE direct I/O.
With `dd bs=64K` the gain was 76.20% for one file and 16.74% for
eight. The cat, cp, 128 KiB and 1 MiB dd results were within spread.
The differing file layouts and producers prevent attributing that
difference to a single cause.

## Reproduction records

Under `2026-12-18/you-are-sol-client-assigned-a11` the saved
`work/a11-proof-read` directory contains the build, member, mount and
driver sources. For the long pairs use `work/a11-steady/build.sh`,
`member.sh`, `a11_steady_driver.c` and `collect.sh`. The exact diff is
`work/a11-buffered/part-a.diff`. Original methods, counters, excluded
arms and CSVs are in the dated outputs for #605, #609, #616, #620,
#631, #633 and #635 in the external December archive. Stop only the
private mounts and members after collecting the counters.

## Stock read-ahead control

On the same client and three separate XFS members, set the quota to
40 GiB per member. Build native -O3 members and a counting client at
`eb34b7428188` with libfuse 3.18.3. For each RDMA size and reader
count start a fresh mount, read the immutable 1 GiB file with aligned
O_DIRECT requests and check every byte. Count consecutive requests on
the same open description that reached the same worker. Compare with
the number of accepted prefetches, including the first open.

| 64 KiB readers | Same worker / adjacent requests | Prefetches accepted |
| ---: | ---: | ---: |
| 1 | 0 / 16,383 | 1 |
| 8 | 13 / 16,376 | 121 |

All 14 cells completed with GET traffic, no GET errors and no trace
overflow. The small number of same-worker successors helps explain
why a worker-local cursor missed sequential reads. The saved method
is `you-are-sol-csum-assigned-a11/outputs/a11-readahead-20261218.md`.

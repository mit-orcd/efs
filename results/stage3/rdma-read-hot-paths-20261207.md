# ORCD RDMA read hot paths on December 7, 2026

**Focused read observations completed.** The findings are open in [K263](../../docs/status/k/K263.md), [K264](../../docs/status/k/K264.md), [K265](../../docs/status/k/K265.md), [K266](../../docs/status/k/K266.md), and [K267](../../docs/status/k/K267.md). Broader release qualification remains NOTRUN for this work. The write investigation is parked in [K260](../../docs/status/k/K260.md) and [K261](../../docs/status/k/K261.md). Reproduction of these read findings uses only a previously populated fixture.

## Source and scope

The deployed cluster was `e5f7b961884d3bad983952158872803b93fae109` on fcstor007–fcstor010, with four 14-drive XFS members, 70 TB aggregate quota per member, 2+1 protection, and port 1981 over 200 Gb/s InfiniBand RDMA. The reader ran on fstor007 using `mlx5_2`. The 1 MiB comparison client was that source plus the change in `5e2d45a68563420e2819c8e862f685d042ccac23`, which landed in `03ba4065b1f04a3b3aa2acc82444514787a26019`. The tested executable SHA-256 was `111ad260fb5c98f2274c3c80f2e8a4d280150d67f51751357750f2aa06f048d7`. It used libfuse 3.18.3, FUSE direct-I/O opens, normal EFS cache settings, and an aligned application buffer without an application `O_DIRECT` flag.

The sampled phase observer added clocks around FUSE, inode view, layout refresh, cached iovec reply, and demand fetches to the same deployed base and 1 MiB configuration. Its SHA-256 was `3b4f9be7c33283ac8ee30b086301712d42a8e8834a4fe53cb4f9ffd28baeb5cc`. The private bucket-hash prototype, independently source-checked, was `c210a093196e316f21e9d8ab961bfd356da3d86ddee3dfbd85d024f449d54c25`. It changed only `rdcache_slot()` by folding the high chunk bits into the low bits before the existing multiply and mask. The file checksum matched the [10 GiB validation](fuse-read-default-1m-20261207.md). The live servers and original mount stayed running. Both diagnostic clients remained private.

## Results

| Fresh-mount operation | GiB/s |
| --- | ---: |
| One reader, 1 MiB application calls | 1.04 |
| One reader, 4 MiB application calls | 1.05 |
| Four readers, one client | 2.83 |
| Eight readers, one client | 4.05–4.36 |
| Sixteen readers, one pinned client in isolation pair | 3.85–4.04 |
| Sixteen readers split between two clients, same pinned cores | 5.16 |
| Sixteen readers split between two unpinned clients | 5.26 |
| Sixteen aligned vs rotated readers, one client | 4.24 vs 4.89 |
| Sixteen readers, stock vs private cache hash | 4.36 vs 4.77 |
| 32 readers, stock vs private cache hash | 4.27 vs 4.35 |

One-reader median samples were 939 µs for the 1 MiB FUSE callback, 756 µs for its inode-plus-layout step, 343 µs for the inode view, 399 µs for layout refresh, and 139 µs for the cached iovec reply. These are separate medians of nested spans. All 512 sampled FUSE callbacks from the 4 MiB case were 1 MiB. Across one, eight and 32 readers, cached iovec replies accounted for 502, 368 and 109 of 512 sampled callbacks. Among the fallback calls, median demand-pool spans were 0.38, 0.48, and 4.42 ms. In the separate 32-reader offset control, staggered starts reduced that span from 4.63 to 2.90 ms.

The 16-reader aligned-to-rotated run reduced measured disk-read traffic from 1.69 to 1.22 bytes per application byte. The one-to-two pinned daemon comparison dropped from 1.76–2.01 to 1.03. The counters cover each server's traffic, including possible ambient activity. These deltas support the client-side refetch diagnosis without identifying individual duplicate GETs. The single-reader CPU/strace series separately captured 163,392 direct fragment reads for 10 GiB and zero server disk-read errors. Client `memcpy_erms` under FUSE reply and `lockless_pages_from_mm` were 8.59% and 6.25% self CPU. Server BLAKE3 accounted for 8.03–21.44% self CPU under the verified fragment fetch path. CPU sampling does not apportion storage and network waiting.

Thirty-two complete comparisons are covered by the retained aggregate. One initial 32-lane timing lacked its closing profile and I/O counters after perf exited before the script's stop call. The separate-file comparison could not open the old IOR fixture and was not counted. The complete same-file series used disjoint ranges. The raw results and failures are preserved.

## Reproduce with reads only

Use a previously verified, populated file of at least 8 GiB and the source and private client above. Run each case on a fresh mount, one case at a time. Check the running library and mount cap before testing. Each lane reads one disjoint interval and waits at the start barrier. Rotation changes only the starting position within that interval. It wraps to read the same bytes. The plain reader does not check content, so compare against the fixture's known digest separately.

```sh
cc -O2 -Wall -Wextra -Werror -pthread \
  scripts/evidence/read-scaling/reader.c -o "$scratch/rdma-reader"
findmnt -n -M "$mnt" -o OPTIONS
timeout -k 10 100 "$scratch/rdma-reader" 1 1048576 "$mnt/006.dat"
timeout -k 10 100 "$scratch/rdma-reader" 1 4194304 "$mnt/006.dat"
timeout -k 10 100 "$scratch/rdma-reader" 8 1048576 "$mnt/006.dat"
timeout -k 10 100 "$scratch/rdma-reader" 16 1048576 "$mnt/006.dat"
EFS_SCALE_ROTATE=1 timeout -k 10 100 \
  "$scratch/rdma-reader" 16 1048576 "$mnt/006.dat"
timeout -k 10 100 "$scratch/rdma-reader" 32 1048576 "$mnt/006.dat"
timeout -k 10 100 bash -o pipefail -c \
  'dd if="$1" bs=1M count=10240 iflag=fullblock status=none | sha256sum' _ "$mnt/006.dat"
```

For the two-client comparison use two fresh mounts, put the first eight lanes on one and the last eight lanes on the other, and have lane `i` start at `i * (8 GiB / 16)`. The reader accepts a list of files, so for this case use the same starting-offset expression for the file-list form as for the single-path form. Take `efs-mgmt io-stats IP:1981` snapshots from all four servers before and after each case. Record `perf record -e cpu-clock -F 149 --call-graph fp -p PID` on the client and server processes, bounded around the run, and collect the self-CPU report. Use `strace -qq -T -ttt -e trace=read,write,close` on the separate 10 GiB read-to-`/dev/null` run if reproducing the application syscall timings. The `write` in that trace is to `/dev/null`. Drain and unmount only the private clients.

For a fresh phase trace, sample request-aligned callbacks at offsets divisible by 16 MiB. Measure monotonic elapsed time around `read_open_view()`, separately around `efs_client_data_view()` and `efs_client_pull_chunks_range()`, then around `fuse_reply_iov()` and the demand pool span. Keep these nested intervals and report count plus median and tail. Do not infer server sub-phases by subtracting medians.

The retained workspace evidence is under `outputs/read-scaling-rdma-20261207` and `outputs/read-default-1m-20261207/serial`. Remote scratch uses `~/orcd/scratch/efs/rdma1981-e5f7b961-20261207`. The client scaling results JSON SHA-256 is `aca0fb51d561a6fa764f694e03a312909ffb132451e443e1dbbbf5dffff5d99c`.

# FUSE 1 MiB read default on ORCD RDMA

This is an Alpha 1.0 Stage 3 sequential-read comparison. The separate write findings remain open in [K260](../../docs/status/k/K260.md) and [K261](../../docs/status/k/K261.md).

## Source and fixture

The cluster ran source `e5f7b961884d3bad983952158872803b93fae109`. The private client was built from that product source plus the change in `5e2d45a68563420e2819c8e862f685d042ccac23`. The stock source and the parent `2e2b211866aa0d3da87573ff58899d766b62be6e` have identical `src`, `include`, and `Makefile` trees. The two changes set both the mount option and the libfuse initialization limit to 1 MiB.

The rebuilt client SHA-256 was `111ad260fb5c98f2274c3c80f2e8a4d280150d67f51751357750f2aa06f048d7`. Each profiled client mapped libfuse 3.18.3. The benchmark used one synchronous `dd` on fstor007 against four EFS servers on fcstor007 through fcstor010, RDMA on `mlx5_2`, port 1981, 14 local XFS drives and a 70 TB per-member data limit. The read fixture was a previously written 10 GiB file. The write source was the matching 10 GiB file in tmpfs.

## Reproduction

Build the stock client and the private default with the same compiler and libfuse 3.18.3 prefix. Mount each into a fresh, empty local directory with `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2`. Inspect the effective mount option with `findmnt` and verify libfuse version in the corresponding client's `/proc/PID/maps`. Run one phase at a time. Use an exclusive path for the write fixture.

```sh
timeout -k 10 100 strace -qq -T -ttt -e trace=read,write,close,fsync \
  -o dd-read.strace dd if="$mnt/006.dat" of=/dev/null bs=1M count=10240 \
  iflag=fullblock status=progress

timeout -k 10 100 strace -qq -T -ttt -e trace=read,write,close,fsync \
  -o dd-write.strace dd if=/dev/shm/001.dat of="$mnt/$testfile" bs=1M count=10240 \
  iflag=fullblock conv=excl,fsync status=progress

perf record -o client.perf -e cpu-clock -F 149 --call-graph fp -p "$client_pid"
perf report --stdio -i client.perf --no-children --percent-limit 0.75
```

Run an equivalent bounded CPU recording for each of the four running server processes while each profiled `dd` runs. Take `efs-mgmt io-stats IP:1981` snapshots before and after. Report byte and operation deltas and use `strace` durations for application latency. Repeat the read commands on fresh mounts with `strace` and `perf` removed for uninstrumented throughput. Verify byte-for-byte `preadv` at page, chunk, half-MiB, MiB and EOF boundaries. Use MiB-buffered reads piped to `sha256sum` to check all 10 GiB of the original and newly written fixture. Remove the private write fixture and drain and unmount only the private clients.

## Result

PASS for the focused sequential-read and byte-integrity checks.

| 10 GiB fresh-mount read | Stock 512 KiB | Private 1 MiB |
| --- | ---: | ---: |
| Plain throughput | 586 MiB/s | 913 MiB/s |
| Profiled and traced throughput | 536 MiB/s | 917 MiB/s |
| Traced median 1 MiB read | 1.755 ms | 0.978 ms |
| Traced p95 1 MiB read | 1.974 ms | 1.126 ms |
| Server disk-read operations | 163,616 | 163,392 |

Uninstrumented reads were 56% faster. Both traced reads returned all 10,240 requested MiB. All four servers contributed approximately 2.49 GiB of direct fragment reads apiece to the candidate read. Their disk counters showed zero read errors. The candidate still spent CPU in BLAKE3 fragment verification on each server, ranging from 8.03% to 21.44% self samples, and in client FUSE reply copying and page acquisition, with 8.59% and 6.25% respectively in the corresponding symbols. CPU self samples do not measure wall-clock waits. The largely unchanged fragment count is consistent with the earlier request-size sampling, which showed fewer FUSE callbacks and less repetition of inode-view and layout work.

The traced candidate write with a final `fsync()` delivered 569 MiB/s over 17.985 s. The 10,240 individual writes consumed 15.156 s in aggregate, with 9.625 ms p95. Final `fsync()` took 39.644 ms. All four servers reported 3.75 GiB of fragment writes apiece. This is an observation of the write path, with no matched stock write in this rerun.

The running candidate loaded libfuse 3.18.3 and passed 320 aligned and unaligned `preadv()` comparisons, including short reads and EOF. The complete RAM input, original EFS file and both private write fixtures matched SHA-256 `d2da58aa77f78303b355494156a90d6a4393351f79c26dd35eda7be9210beb73`. Five local read and permissions checks passed. Two initial measurement windows overlapped, and the first small-buffer whole-file check hit its 120 s timeout after the range comparisons passed. Those attempts were retained and are excluded from the table. The serial replacement used 1 MiB hash buffers and completed. Private mounts were drained and unmounted and both private files were deleted. The live mount remained on 512 KiB.

This is one serial pair per observation mode and a focused check on one host and workload. Full POSIX and broader Alpha 1.0 Stage 3 qualification were not run. The measured rate for a single sequential stream remains below 1.5–2 GiB/s.

Raw traces, client perf data, four server stack reports per phase, build output and counters are retained in the review workspace under `outputs/read-default-1m-20261207/serial` and on fstor007 in `~/orcd/scratch/efs/rdma1981-e5f7b961-20261207/read-default-1m-20261207-01/serial`. The derived traced results JSON SHA-256 is `0b664cbc32ba95936c48d4b012e2023c3e98e417ec9b13928a5912e7473a8b3f`.

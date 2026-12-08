# What one reader and one writer waited for on ORCD RDMA

**Verdict.** PASS for collection and review of the specified profiles. Qualification of an optimization is NOTRUN. These are separate captures on the four-member cluster on port 1981. They support [K263](../../docs/status/k/K263.md) and the Alpha 1.1 investigations [K269](../../docs/status/k/K269.md), [K270](../../docs/status/k/K270.md) and [K271](../../docs/status/k/K271.md).

**Fixture.** Client fstor007, members fcstor007–010, InfiniBand RDMA, 2+1, 14 XFS roots per member, 70 TB aggregate quota. The live mount allowed 1 MiB FUSE requests, with libfuse 3.18.3 and stock caching. Single-process GNU dd used buffered application I/O. The stock client and four stock servers used portable znver2 builds from source `8e46b1c54a2c2e32ad8240ccc548c70d95e7f9da`. SHA-256 of the client was `441ca3917335594f6ac94628cfa659abc2629f004075035e66be64b097d97cdf` and the server was `f20a6d0c9fbea258d28951c314da4b2c862a31817e53e5c03eccac77b1ed44cc`. The read timing observer used the same base with phase instrumentation. The older deployment directory name refers to an earlier revision.

## Reads

- In the 10 GiB live CPU capture (1796698384), elapsed was 10.9724 s, or 0.911 GiB/s. The client spent 16.33% of CPU samples in userspace memmove and 15.15% in BLAKE3. Stacks locate copies in RDMA reception and placed-chunk decode. FUSE reply page copying and page acquisition accounted for 7.71% and 5.54% respectively. Server verification shares are in the table below.
- In the separate timed client capture, 618 of 640 offsets had a unique dense, first-attempt cached callback with matched RPCs. Medians in µs were 911 for the full callback, 734 for the open view, 320 for the GETATTR reply wait, 372 for the GETCHUNKS reply wait, 692 for their within-call sum, 4.6 for mapping validation/application and 133 for the FUSE reply. A serial 1 MiB reader has 488 µs per request at 2 GiB/s and 326 µs at 3 GiB/s. This explains the single-stream constraint. [Earlier parallel-reader controls](rdma-read-hot-paths-20261207.md) cover other limits.
- In the 512 MiB slice (1796696767), 512 application reads had p50/p95 of 1.089/1.267 ms. On fcstor008 the 518 GETATTR and 585 GETCHUNKS handlers were target-inode observations. Of the latter, 512 had eight records and in-range start positions, covering 510 distinct expected offsets. In that subset GETCHUNKS p50 was 293 µs. The initial proof took 76 µs, the first collect 60 µs, and the two subsequent proofs 72 and 45 µs. Their within-call sum had p50 117 µs. Ideal overlap can remove only the shorter wait, p50 45 µs and p95 51 µs, before dispatch overhead. The second collect and final authorization took 9.6 and 3.7 µs at p50. In the separate two-plain-runs-per-variant comparison, P3-E averaged 2.7% higher throughput. This small sample establishes neither a guaranteed gain nor a change to data integrity.
- On fcstor007 the 586 GETCHUNKS handlers had p50 395 µs and no local post-collect proof pair. The probes leave the residual unattributed. No target metadata spans appeared on fcstor009/010, although both served verified fragment reads. Counts from the application, server and earlier observer cannot be joined by row number.

## Writes

The 10 GiB stream (1796697792) took 21.2185 s. Its 10,240 writes totaled 17.024 s, p50/p95/p99 0.346/12.391/24.292 ms. Of those, 990 lasted at least 5 ms and consumed 13.834 s. Reading the input from RAM took 3.747 s. The single final fsync took 51.534 ms. Client CPU samples show memmove 23.77% in paths including fragment send and cache flush, BLAKE3 8.03% and parity XOR 3.64%.

| Member | Read CPU in BLAKE3 | Write fragment PUT count | PUT p50 (µs) | fdatasync calls | fdatasync p50 (µs) | fsync calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fcstor007 | 11.27% | 61,440 | 128–256 | 27,481 | 128–256 | 403 |
| fcstor008 | 7.06% | 61,440 | 128–256 | 45,196 | 256–512 | 1,008 |
| fcstor009 | 16.72% | 61,440 | 64–128 | 42,471 | 256–512 | 1,008 |
| fcstor010 | 22.51% | 61,440 | 64–128 | 24,590 | 128–256 | 502 |

During the write, server BLAKE3 self CPU ranged from 2.88% to 6.39%, memory copying from 3.17% to 6.25% and KV table lookup from 1.75% to 3.43%. These shares use each member’s own sampled CPU. On fcstor008, the 1,105 REPORTs had p95 in the 16–32 ms bucket. PUT p95 was 128–256 µs on every member. All observed sync returns succeeded. Sync counts are process-wide over the observation window. Calls can overlap, serve other work or cover multiple operations. Neither their sum nor a matching percentile explains an individual stalled write. The final fsync measures the outstanding work at the end of this workload.

## Reproduce and interpret

Use a healthy four-member 2+1 mount with the same request cap, verified binaries and enough free quota. Set MOUNT to the tested mount, RAM_SOURCE to a prepared 10 GiB random file in RAM, RUN_ID to a fresh name, and OUT to an existing directory outside the mount. Verify the read fixture's length and digest before and after. Record guards, PIDs, executable hashes, group leaders and fixture identities. Run the workloads separately.

```sh
timeout -k 3 32 dd if="$MOUNT/006.dat" of=/dev/null bs=1M count=10240 iflag=fullblock
timeout -k 2 8 strace -qq -s 0 -ttt -T -e trace=read,close -o "$OUT/read.trace" dd if="$MOUNT/006.dat" of=/dev/null bs=1M skip=1024 count=512 iflag=fullblock
timeout -k 5 100 strace -qq -s 0 -ttt -T -e trace=read,write,fsync,close -o "$OUT/write.trace" dd if="$RAM_SOURCE" of="$MOUNT/$RUN_ID.dat" bs=1M count=10240 iflag=fullblock conv=excl,fsync
```

For an elapsed baseline, repeat the same dd without strace or perf. For CPU, collect process-scoped `perf record -e cpu-clock --call-graph fp -F 149 -p "$PID" -o "$OUT/read.perf" -- sleep 40` around the read on each host. Use 99 Hz for the client write profile. Decode with `perf report --stdio --no-children` against the matching binary. For syscall quantiles filter by actual FD, successful length and operation. For GETATTR/GETCHUNKS timing pair monotonic entries and returns by target inode, TID and invocation, keeping local and forwarded spans distinct. Report eligible, missing and ambiguous calls. The comparable reproduction gates are in the linked K rows. Verify new output against RAM_SOURCE after reopening it, then remove only the run-owned output when retention allows and stop any private observers. Leave the existing cluster and mount in service.

Archived captures are identified by run above in the ORCD profiling workspace, including the four member archives under `~/orcd/scratch/efs/k263-read-write-analysis-1796698384/` on fstor007. Only the summary and reproduction method are committed.

## Second review (December 8)

An independent recount from the retained captures, formed before reading the text above. No workload was run. Client elapsed time, CPU sample shares and server totals are kept apart; comparisons that cross runs are marked.

| Finding | Status |
| --- | --- |
| Two metadata calls inside every 1 MiB read callback set the single-reader rate | Strong |
| 984 slow `write()` calls take 65% of the write run, steadily over the file | Strong |
| Slow `nvme_put` execution, or one slow disk sync, as the cause of the write tail | Excluded |
| Gain from overlapping read proofs | Needs measurement |
| Whether slow writes wait for publication or for storage | Needs measurement |

**Reads.** Observer run, 628 of 10,240 callbacks (the 12 copy-path callbacks left out), mean µs: callback 941 = inode view (GETATTR) 341 + layout refresh (GETCHUNKS) 393 + FUSE reply 134 + rest 74; the 9 µs of mapping work lie inside the layout refresh. Offsets were picked by a hash, mostly 17 MiB apart. The run took 9.98 s (975 µs per MiB); plain stock runs took 9.56 and 9.65 s. In the 512 MiB traced run (uprobes add time), fcstor008 GETATTR averaged 316 µs with 223 µs in the KV span, and 511 of 518 calls used one paired proof (76 µs). GETCHUNKS on fcstor008 averaged 338 µs over 585 calls with four serial proofs summing to 242 µs; P3-E overlaps the pair after the collect (ideal 45 µs median, 47 µs mean); overlapping the first pair as well (88 µs together) would be a different design and is a hypothesis only. fcstor007 saw 586 GETCHUNKS with the same request sizes as fcstor008, which fits forwarding, without a request id. Crossing runs: P3-E untraced gained 25 µs per MiB (1034 to 1062 MiB/s, two runs each).

**Read CPU** (run 1796698384, shares of on-CPU samples). Client 7.4 s: user copies 16.33% and BLAKE3 15.15% in the fetch threads; kernel reply copy 7.71% and page pinning 5.54% inside the callback's reply. Members 8.6 / 12.8 / 6.4 / 4.6 s in a 41 s window around the 11 s read; BLAKE3 verify is about 1 s on each. The member reports list only 57 to 64% of samples.

**Writes** (run 1796697792, 21.218 s from the first `read()` to the end of `fsync()`): input `read()` 3.747 s (17.7%), `write()` 17.024 s (80.2%), `fsync()` 0.052 s (0.2%), between calls 0.395 s. Calls of 6 ms or more: 984, 13.80 s, 81% of write time; 993 at 3 ms and 902 at 8 ms, so the threshold hardly matters; per GiB at 6 ms the counts are 119, 132, 93, 98, 92, 108, 94, 82, 84, 82. Member totals over 115 s windows: 3 of 245,760 `nvme_put` calls took 1 ms or more; 4 `fdatasync()` and 2 `fsync()` calls took 4 ms or more; 1,096 REPORTs on fcstor008 took 4 to 64 ms and sum to 8.7 to 17.5 s. "Consistent with PUT backpressure" in the first analysis is not supported: the PUT histograms speak against slow `nvme_put`, and a CPU profile cannot show a wait. No slow `write()` is linked to a PUT, a REPORT or a sync.

**Next.** Reads: take GETATTR and GETCHUNKS out of the per-MiB callback for a sequential reader ([K263](../../docs/status/k/K263.md)); it is 78% of the callback. Writes: a bounded 1 GiB run that starts at the blocked client and joins by id, in [K271](../../docs/status/k/K271.md).

**Not checked.** Clocks between hosts; member CPU shares below about 1%; the forwarding from fcstor007 to fcstor008 is inferred from equal counts.

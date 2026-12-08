# Alpha 1.1 hot-path register — ORCD, December 8

**Verdict.** The bounded rename, clean attribute, two-file peer visibility and
checksum-after-reopen controls passed. Attribution is partial. The short
read/write server sampler exited 1 and supplied only one of four streams.
Product changes and release qualification against these findings are NOTRUN.
The initial peer parsers failed before reading the timestamps. The corrected
two-file observation is the basis for the visibility result.

## What the measurements support

| Application operation | Tracking | Measured boundary and next discriminating observation |
| --- | --- | --- |
| Same-parent rename | [K275](../../docs/status/k/K275.md) | 4,000 first-attempt successes, 2,000 per concurrency. Reply wait p50/p95 grew from 1.909/2.298 ms to 4.810/8.447 ms. Client checkout, send and extract were each ≤2 µs p95. Join slow requests through server prepare, quorum, apply and reply. The older lookup/rename/parent-refresh split used 20,000 operations in a different capture. |
| Transaction resolution during metadata apply | [K276](../../docs/status/k/K276.md) | The main scan stack crossed apply and resolve. A controlled XFS NOSYNC scan of four shard prefixes took 12.214 µs p50 with no extra rows, 30.681 µs with 1,024 extra guards on the shard, and 12.404 µs with them elsewhere. Obtain live rows examined/matched and calls per transaction. K244's drift on one repeatedly renamed name is a separate workload. |
| Clean chmod and explicit timestamps | [K277](../../docs/status/k/K277.md) | Clean stock elapsed p50/p95 was 3.678/4.285 ms for chmod and 6.431/7.226 ms for timestamps. The observed clean timestamp drain p95 was 8 µs. Twelve write-then-timestamp cases observed no unpublished predicate. Two clean files, one pinned and one past the 256-pin limit, retained exact backdated nanoseconds on a fresh peer mount. Obtain a confirmed pending REPORT and measure the barrier and RPC. |
| Sequential read metadata | [K263 pairing](../../docs/status/k/K263.md), [K269 inode service](../../docs/status/k/K269.md), [K278 map service](../../docs/status/k/K278.md) | 10,238 of 10,239 pairing decisions issued GETATTR before map work and consumed it afterward. Callback p50/p95 was 0.652/0.715 ms, map 0.480/0.507 ms, remaining GETATTR receive 0.004/0.011 ms. All 11,667 map replies were first-attempt successes. Attribute extra windows and measure read proofs, lookup and delivery under one ID. |
| Read data and FUSE delivery | [K265 demand fallback](../../docs/status/k/K265.md), [K266 FUSE reply](../../docs/status/k/K266.md), [K270 client fragments](../../docs/status/k/K270.md), [K267 verification](../../docs/status/k/K267.md) | In a separate 1 GiB sample, 1,001 vector replies spent 0.534 ms median taking references and 0.161 ms handing off to FUSE. For 23 buffer replies the fallback body p95 was 5.246 ms. Reference acquisition can contain map validation. Only fcstor010 yielded short server samples (28/119 read samples included BLAKE3). Recovery of all four streams and matched fragment timings is owed. |
| Foreground write stalls | [K260](../../docs/status/k/K260.md) | 773 of 10,240 write syscalls took ≥5 ms and consumed 17.732 of 21.060 cumulative syscall seconds. Short 1 GiB controls put the slow span inside the admitted store (11.776 ms p95); reservation and direct reclaim were each ≤1 µs p95. Match a blocked writer to the queue/lock or worker event that releases it. |
| Background tickets and fragment fanout | [K261](../../docs/status/k/K261.md), [K271](../../docs/status/k/K271.md) | In a distinct 1 GiB trace, 5,676 ticket exchanges, 8,192 fragment fanouts and 210 REPORTs started outside the matching foreground write thread/interval. Batch admission occupancy had median 4, settlement 16. Fanout p50/p95 was 0.962/2.109 ms. Background work may release capacity a writer needs. |
| Final fsync and publication | [K271](../../docs/status/k/K271.md), related [K238](../../docs/status/k/K238.md) | The 10 GiB fsync took 336.663 ms, including 317.294 ms in flush/REPORT and 19.265 ms in DATA_COMMIT. Reopen checksum passed. Time publication and each holder's durability waits on joined IDs. Earlier subtype-v3 counted 793 REPORT attempts and an earlier arm counted 799; neither is a count for this fsync. |
| Shared RDMA delivery | [K279](../../docs/status/k/K279.md) | Sender/poller CPU and blocked client polls occur across paths. Their share of rename or read elapsed latency is unknown. Time completion, notification and worker resumption on the same host. |

## Fixture and reproduction

Measured server source `1f28b0e28c149fcf8c2d80ca672ef11fa97e82ed`,
ELF build ID `96fa654f1b152dbfb89690fd70186c3115c1a00c` on fcstor007–010.
Group 0 led on fcstor007, group 2 on fcstor008. Four healthy RDMA members,
2+1 protection, 70,000,000,000,000-byte quota per member. Client fstor007,
`mlx5_2`, default export, 1 MiB FUSE mount, ordinary buffered dd. Rename
used the direct client. Diagnostic binaries ran only on private clients.
SHA-256 prefixes for stock/diagnostic efs-bench were dd111f273e32/1d15d6d95857,
and for stock/main diagnostic efs-fuse were 1f05904e5521/2f60d6688cbe.

For stock controls on an equivalent healthy cluster, use a fresh numeric
benchmark ID per arm, a private empty output directory on the mount and a
known 10 GiB input in RAM. Set EFS_TRANSPORT=rdma and EFS_RDMA_DEV to the
actual RDMA device. The original endpoint was 172.16.223.61:1981. Use the
same candidate and compare one untraced arm to each observed arm.

```sh
timeout -k 10 250 efs-bench "$endpoint" --meta --phases rename --files 1000 --dirs 64 --workers 1 --id "$id1"
timeout -k 10 250 efs-bench "$endpoint" --meta --phases rename --files 1000 --dirs 64 --workers 8 --id "$id8"
timeout -k 10 100 dd if="$mount/006.dat" of=/dev/null bs=1M count=10240 iflag=fullblock
timeout -k 10 100 strace -qq -ttt -T -y -e trace=read,write,fsync -o "$out/write.strace" dd if="$ram_input" of="$fresh/dd.dat" bs=1M count=10240 iflag=fullblock conv=excl,fsync
sha256sum "$ram_input" "$fresh/dd.dat"
```

The last command reopens the destination; use the existing primary mount's
view of that path after stopping the private writer mount to reproduce the
peer check. Require both full byte counts and equal digests. For attribute
controls create 384 distinct empty files per arm. With eight workers time
`chmod(path, 0600)` or set both timestamps with
`os.utime(path, ns=(t,t))`, where `t=1500000000123456789+1001*i` and
`i` is the file index. Record errno and compare nanoseconds from an
independent mount. For the dirty arm write 4 KiB, keep the fd open, time
the timestamp change and record the actual dirty predicate before fsync.
Stop only private observers/mounts, clean only the owned namespace after
retention, and verify the primary mount, member identities and protection.

For stage timings instrument the boundaries named in each row on a private
diagnostic build. Match by operation ID or thread/offset; record retries,
coverage and dropped events. Measure same-host monotonic intervals. Keep
overlapping spans and CPU samples separate from elapsed application time.
The outstanding rename capture requires a bounded 20-second PID-scoped admin
trace across four members; recheck build ID and current PIDs. Preserve an
untraced control and detach all probes. No live server timing of those
individual intervals was available. Stock/observed short read times were
0.763/0.832 s; stock/observed short writes were 2.248/2.384 s, one arm each.

Retained evidence identifiers: ORCD scratch under
`~/orcd/scratch/efs/alpha11-latency-followup-1f28-20261208/` and
`alpha11-meta-deep-1f28-20261208/`. The follow-up report SHA-256 is
`ef05fc0a487ecfbd868865949656348d23c13c9a4ac8e41d38bc9ac182a74618`.
The scoped results above use analysis.txt, early-rename.txt, map-shapes.txt,
deep-write-analysis.txt, short-analysis-v2.txt, coverage.txt and
mtime-verified.json. The latter records the successful peer recheck.

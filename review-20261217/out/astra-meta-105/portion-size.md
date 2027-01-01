# Metadata cleanup on the retained 250M store

**Keep 256 as the next candidate to test. Hold the 64-item change for review.** With split leaders, median lookup p99 moved from 0.330 ms on A to 0.890 ms at 64, 0.483 ms at 16 and 0.310 ms at 256. At 256, the worst split mkdir sample p99 fell from 23.858 to 11.645 ms with similar median throughput (13,719 vs 13,615 ops/s), but no size established a repeatable gain in split mkdir throughput.

## Portion size in isolation

| Build | Leaders | Lookup ops/s | Lookup p50 ms | Lookup p99 ms | Mkdir ops/s | Mkdir p99 ms | Unlink p99 ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | together | 128,380 | 0.220 | 0.394 | 13,891 | 3.677 | 9.663 |
| A | split | 151,423 | 0.173 | 0.330 | 13,615 | 3.956 | 12.692 |
| B | together | 127,809 | 0.230 | 0.607 | 14,250 | 3.444 | 9.553 |
| B | split | 166,952 | 0.168 | 0.890 | 12,561 | 4.568 | 9.011 |
| 16 | together | 111,840 | 0.264 | 0.612 | 13,496 | 3.579 | 8.986 |
| 16 | split | 161,699 | 0.175 | 0.483 | 13,590 | 4.106 | 8.598 |
| 256 | together | 124,251 | 0.226 | 0.412 | 14,082 | 3.598 | 9.820 |
| 256 | split | 173,373 | 0.169 | 0.310 | 13,719 | 3.949 | 12.001 |

A is `7a1711b8fcea`, up to 512 completions. B is `24b3035ee4b6`, the requested cherry-pick of `04f7f98a149c`, up to 64. For 16 and 256, only `REAP_META_COMPLETIONS` in private measurement builds of B changed. The scan budget and byte bound stayed fixed. Neither experimental value was committed. The table uses the original A–B–B–A comparison followed by 16–256–256–16. Each cell is the median of ten measured values, including both placement orders. Each p99 is a median of per-sample p99s.

The close medians hide different costs. With all leaders together, 64 raised median mkdir rate 2.6% and lowered mkdir p99, while lookup p99 rose from 0.394 to 0.607 ms. With split leaders, 64 increased lookup throughput 10.3% but cut mkdir throughput 7.7%. It also improved unlink p99 relative to 256. The preferred size depends on which delay matters most.

## Changes tested one at a time

The follow-ups all keep the 64-item cap. On the final build, split lookup throughput was 12.2% above A, but lookup p99 remained higher in both layouts. The combination of 256 with C, D or E is **NOTRUN**, since the size comparison used B alone. C includes both its clean-only pair and all three runs so the interrupted shutdown is visible.

| Build | Leaders | Lookup ops/s | Lookup p50 ms | Lookup p99 ms | Mkdir ops/s | Mkdir p99 ms | Unlink p99 ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C 9,11 | together | 119,430 | 0.245 | 0.786 | 13,189 | 3.878 | 9.314 |
| C 9,11 | split | 163,073 | 0.172 | 0.661 | 13,397 | 4.167 | 8.658 |
| C 9–11 | together | 124,949 | 0.236 | 0.639 | 13,184 | 4.082 | 9.318 |
| C 9–11 | split | 164,016 | 0.172 | 0.634 | 13,532 | 4.166 | 8.640 |
| D | together | 133,309 | 0.219 | 0.697 | 14,110 | 3.384 | 9.055 |
| D | split | 168,502 | 0.172 | 0.597 | 13,212 | 3.787 | 8.534 |
| E | together | 132,860 | 0.222 | 0.703 | 13,561 | 3.738 | 9.487 |
| E | split | 169,926 | 0.165 | 0.647 | 13,908 | 3.857 | 9.027 |

- **C, `67ecb2dddf01`.** Each voter checked two append prefixes, then immediately scanned both again inside the same serialized apply. [The fix](../../../src/meta/meta_apply/sweep.c#L435) retains the local check after the exact deletes. Only a proven empty result can skip the second scan. It preserves the stale-marker, lease, generation and public finalizer checks. The new scan-count test failed against B and passed against C. Proposals with empty lists left the marker intact while reservations or receipts remained. In complete traces, cumulative application time fell from 310.6 to 217.6 ms per voter per run. The lower apply time did not consistently reduce lookup p99 in both layouts.
- **D, `194c56cb770c`.** In round 1, 770 of 6,367 timed lookup CPU samples landed on the six [Bloom filter loads](../../../src/kv/kv_seg.c#L968), resolved with `addr2line`. D groups the probes into one aligned cache line. The filter is built in memory with the same bit budget and 56 extra bytes of alignment padding per segment on this build. The segment probe's share of lookup CPU samples fell from 17.7% to 16.1% between the two complete C and D runs. On the deterministic cold-gap test, false positives increased from 27 to 34 of 5,999. All 6,000 existing keys, including tombstones, still read correctly. Verify performance on a larger mix of absent keys before generalizing.
- **E, `0db5c5e2fa99`.** Adds cooperative cancellation during outgoing snapshot export. It addresses the stop failure described below. Normal operation timings are a regression check.

## What held up the leaders

| Build | Rounds | Entries/voter/run | Apply p99 ms | Apply total ms/voter/run | Scan in cleanup stacks | Probe leaves in lookup | Worst split mkdir p99 ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | 1,4 | 51.0 | 12.058 | 413.2 | 130/247 | 2309/11862 | 23.858 |
| B | 2,3 | 330.0 | 1.557 | 310.6 | 123/200 | 2250/12023 | 7.516 |
| 16 | 5,8 | 1303.0 | 0.658 | 324.0 | 160/232 | 2257/11638 | 6.374 |
| 256 | 6,7 | 93.5 | 5.391 | 348.7 | 129/216 | 2278/11931 | 11.645 |
| C | 9,11 | 332.5 | 1.418 | 217.6 | 60/118 | 2280/12887 | 9.813 |
| D | 12,13 | 332.5 | 1.291 | 210.5 | 63/121 | 1994/12421 | 9.228 |
| E | 14,15 | 333.0 | 1.271 | 211.9 | 77/130 | 1994/12655 | 5.330 |

Each timed round created 20,736 cleanup items including warm-ups. Entries and total milliseconds are means per voter per full round. Apply p99 uses all successful per-entry durations on all voters, measured in the state machine. The last column is the largest *sample p99*. The profile columns count user CPU samples with `merge_scan` inside cleanup, and samples ending in `kv_seg_probe` during lookup. The application totals measure elapsed time and can include waiting.

| Build | Split lookup samples overlapping cleanup | p99 with / without, ms | Split mkdir samples overlapping cleanup | p99 with / without, ms |
| --- | --- | --- | --- | --- |
| A | 7/10 | 0.347 / 0.298 | 3/10 | 22.778 / 3.749 |
| B | 9/10 | 0.909 / 0.301 | 6/10 | 6.123 / 3.783 |
| 16 | 8/10 | 0.551 / 0.314 | 6/10 | 4.510 / 3.660 |
| 256 | 5/10 | 0.391 / 0.300 | 3/10 | 10.572 / 3.760 |
| C | 7/10 | 0.679 / 0.294 | 5/10 | 4.281 / 3.658 |
| D | 6/10 | 0.665 / 0.294 | 4/10 | 5.817 / 3.651 |
| E | 9/10 | 0.653 / 0.393 | 3/10 | 4.511 / 3.771 |

Overlap means an active leader applied at least one `REAP_MULTI` entry during the operation's timed window. A smaller portion shortens individual pauses but multiplies the number of passes through Raft. With 64, nine of ten split lookup samples spanned cleanup, compared with five of ten at 256. The [read-proof sleep counters](../../../src/server/read_proof.c#L478) reported 8,969,485 sleeps classified as waiting for quorum and zero classified as waiting for apply between the first and last profiler samples inside each lookup window. A busy leader can delay a quorum round itself. Those counts cannot allocate an individual lookup's p99 to network or disk.

All profile tables above use complete traces. Round 10 completed its timings and full digest, but voters 1 and 2 exited before emitting their interval files. It appears separately in the run ledger.

## Shutdown during round 10

**The sender could spend the whole shutdown budget finishing an unpublished image.** All six live digests had already matched. Shutdown sent TERM to one owned process at a time, starting with voter 3. The daemon's hard deadline is 50,000 ms ([efsd.c](../../../src/server/efsd.c#L369)).

| Voter | Group 0 export, ms | Group 2 temporary bytes at exit | Shutdown, ms | Exit |
| --- | ---: | ---: | ---: | --- |
| 3 | 145,137 | 0 (no start) | 26,502 | Orderly, 0 |
| 2 | 143,900 | 8,213,518,522 | 50,000 | Forced, 3 |
| 1 | 144,669 | 16,229,070,626 | 50,000 | Forced, 3 |

The first image on each voter was about 25.25 GB. Voter 3 saw stop between groups. Voters 2 and 1 started group 2 at 08:15:01.607 and 08:15:02.679 UTC. Neither logged an end. The GC thread called [the exporter](../../../src/server/raft_host.c#L14117) synchronously and only checked for stop between groups. [Shutdown joins that thread](../../../src/server/raft_host.c#L17558). The timestamps, unfinished files and source point to the export. No shutdown backtrace was captured. The watchdog's `metadata_persist=stuck` covers the whole phase.

### Recovery before resuming

1. Saved the complete exit records and logs. The same-build read-only `stopped-digest` inspected each closed KV including its numbered WAL. All three outputs were byte-identical. After sorting the live rows within group, all per-kind counts and sums matched the stopped inspection. Groups 0 and 2 held 252,128,108 and 252,138,285 replicated keys. No manual file removal, repair, reformat or rejoin.
2. Started the same C binaries in place and repeated the full comparison before any workload. The three voters agreed. Only kind 22 ([pending cleanup markers](../../../include/efs/kv_key.h#L72)) changed. Voter 3's trace ended at 16,640 of 20,736 items, leaving 2,048 markers in each group. All three restart traces show the same 64 successful entries of 64 items. That accounts for all 4,096 markers. Every other count and sum was unchanged. Commit and applied positions matched at 127,865,822 and 127,842,172.
3. Stopped all three cleanly before continuing. The controller now waits for active snapshot exports to finish before planned stops. This avoids using the sole retained store for deliberate interruption tests.

### What E changes

The sender checks for stop every 1,024 input keys, including tombstones and the other group's keys, and again before file sync. It discards only its unfinished temporary output and clears readiness. Once publication begins it completes file sync, close, rename and directory sync. The [generation wait](../../../src/kv/kv_lsm.c#L3127), [durable cursor and WAL barrier](../../../src/server/raft_host.c#L5512), [log cut](../../../src/raft/raft.c#L3599) and incoming snapshot path are unchanged. A missing image can be [rebuilt at the applied index](../../../src/raft/raft.c#L885).

A blocked I/O operation or a pending generation barrier can still consume the deadline. A second forced stop during a 25 GB export on the retained store was **NOTRUN**. The interruption checks used test fixtures.

## Method and commands

Mike requested the existing 250M-file store in place of the brief's fresh 14.328M fixture. Three physical members, metadata-only format 18, protocol 33, TCP, one direct client on voter 1. No FUSE, seed load, new cluster or mixed server builds. Group 0 was on voter 1. Group 2 was on voter 1 together or voter 3 split. Checked terms, roles and voter masks before and after each workload and after settling. Odd rounds started together and even rounds split.

Each of the 15 rounds ran both layouts, each with a warm-up and five measured samples in the [six-operation driver](../../../scripts/evidence/d173-batch/six.c#L218). Each sample used 32 threads, 65,536 lookups, 65,536 getattr calls, 128 directory listings and 2,048 each of rename, unlink and mkdir. Lookup used the fixed permutation across the original ten-million-file region of the large store. It does not sample the whole keyspace. The driver checked source and destination names before unlinking only its own test files, then checked absence and each new directory. Directories remain. Each full round added 21,120 inode rows.

Run in the [specified environments](paths.md) on the archived source. The client and tests were built before the same observation hooks were applied to each server archive.

```sh
make -j4 -f Makefile -f scripts/evidence/d173-batch/six.mk EXTRA_DEFS=-march=x86-64-v3 six
python3 -B scripts/evidence/d173-batch/instrument.py --reap
make -j4 EXTRA_DEFS=-march=x86-64-v3 efsd efs-mgmt efs-bench
EFS_TRANSPORT=tcp EFS_READ_PROF=1 EFS_BATCH_OBS=1 D173_EVENTS="$trace" \
  ./efsd "$endpoint" "$store" --metadata-only --discovery-port 0
```

After formation, use the current leader to request the appropriate target. Confirm on all three. Run the fixed A client with a new prefix per layout. For each group compare all three full digest outputs, including positions.

```sh
./efs-mgmt raft-step-down "$leader" "$group" "$target"
./efs-mgmt raft-status "$endpoint"
EFS_TRANSPORT=tcp "$client" 10.1.223.58:24481 "$prefix" baseline "$times"
./efs-mgmt kvdigest "$endpoint" "$group"
```

Sampled each server with `perf record -B -F 199 -e cpu-clock:u --call-graph fp --clockid mono -p "$pid" -- sleep 100`. Used the driver's timed windows and per-host monotonic-to-wall offsets to attribute stacks. CPU samples exclude time asleep. Timing overlap alone cannot establish causation. After two profiler startup failures, rounds 11–15 attached after formation. Cache warmth, concurrent compaction, snapshot work, placement changes and the evolving store limit causal claims. No production speed or durability guarantee follows from these runs.

## Run ledger

T means together and S means split. Lookup p99 and cleanup apply p99 are milliseconds. Mkdir is operations per second. Each layout finished five measured samples after warm-up. Total across six operations and 30 layout runs was 20,601,600 timed operations. Digest prefixes identify the raw files. Checks compare replicas at one point in time. The workload changes the store between rounds.

| Run | Build | First | Lookup p99 T | Lookup p99 S | Mkdir T | Mkdir S | Entries/voter | Apply p99 | Digest SHA-256 prefix |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 01 | A | together | 0.369 | 0.321 | 12,115 | 13,820 | 53 | 13.713 | `ff43b176d01f2590` |
| 02 | B | split | 0.366 | 0.833 | 14,216 | 12,030 | 332 | 1.509 | `3e344de97084d968` |
| 03 | B | together | 1.186 | 0.932 | 14,379 | 13,234 | 328 | 1.624 | `d7b41fcf7fae9a34` |
| 04 | A | split | 0.404 | 0.347 | 14,059 | 13,410 | 49 | 11.560 | `ee6e41f37b628cd0` |
| 05 | 16 | together | 0.578 | 0.566 | 12,951 | 12,087 | 1300 | 0.637 | `c354f20323bdfea2` |
| 06 | 256 | split | 0.424 | 0.307 | 14,246 | 13,603 | 92 | 5.349 | `6308046c3702f7e1` |
| 07 | 256 | together | 0.386 | 0.313 | 13,625 | 13,835 | 95 | 5.552 | `d72681616768b993` |
| 08 | 16 | split | 0.664 | 0.419 | 13,840 | 13,992 | 1306 | 0.673 | `ffb267eb4a154102` |
| 09 | C | together | 0.444 | 0.318 | 13,230 | 13,947 | 336 | 1.519 | `47fbf07327dcad4b` |
| 10 | C | split | 0.379 | 0.600 | 13,184 | 14,161 | 267† | NOTRUN† | `ef0c50bf7a7f916e` |
| 11 | C | together | 0.916 | 0.681 | 12,418 | 12,333 | 329 | 1.314 | `92d67743e1d6a03e` |
| 12 | D | split | 0.585 | 0.581 | 14,715 | 12,677 | 332 | 1.193 | `056f15d912b14d49` |
| 13 | D | together | 0.713 | 0.613 | 13,952 | 14,283 | 333 | 1.415 | `b8aef1ab15d521c6` |
| 14 | E | split | 0.707 | 0.622 | 14,290 | 13,858 | 332 | 1.208 | `b2ef221f9a689430` |
| 15 | E | together | 0.700 | 0.660 | 13,187 | 14,056 | 334 | 1.299 | `9e6bf6cefa21e173` |

† Round 10 recorded 267 entries on voter 3. The two forced exits left no complete three-voter apply distribution. All operation timings and the pre-stop digest were available. [Raw evidence and exceptions](paths.md) include the separate recovery check, two failed profiler launches and the final positions.

## Verification

Linux builds on fcstor011 used at most four jobs. The [K691 diagnosis](k691.md) is the one expected red case. On the final build the following tests passed.

| Check | Result |
| --- | --- |
| `test_meta_apply`, `test_append_cleanup`, `test_txn` | Passed, including replay and empty-proposal checks |
| `test_kv_lsm`, `test_kv_lsm_concurrent`, `test_kv_seg_index`, `test_kv_seg_bloom`, `test_kv_block_hash`, `test_kv_l1_ranges.py` | Passed, including cancellation while filtering the other group and immediately before file sync |
| `test_raft`, `test_raft_store`, `test_snap_cut_unsynced`, `test_snap_offered_unsynced`, `test_snap_import_pump` | Passed. After cancellation, the [new restart case](../../../tests/test_snap_cut_unsynced.c#L417) recovered 100 of 100 rows at cut 101 and rebuilt the image |
| `test_wal_failed_three`, `test_wal_failed_halt`, `test_k503_export_memory`, `test_kv_flush_thread.py`, `test_k507_apply_read`, `test_k507_apply_compact` | Passed |
| `test_gc_reap_shutdown.py`, `test_reap_fairness.py`, `test_trunc_gc_fairness.py`, `test_orphan_discovery_slices.py`, `test_k136_digest_live.py`, `test_gc_verdict.py`, `test_bench_cli.py` and `efs-bench --meta-fill check` | Passed |

The shutdown test hard-codes the 64-item cap. It was omitted for 16 and 256. The unmodified base ran its own version. The complete release suite, mounted POSIX tests, RDMA and checker builds were **NOTRUN** in this direct TCP metadata study.

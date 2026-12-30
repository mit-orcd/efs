# K627, K275 and write rates · What the leader writes

**All six workloads used fewer sync calls per operation at eight threads.** Append saw the largest proportional drop, from 18.1800 to 3.5100. Create fell from 10.8930 to 2.4575. Member 3 led both metadata groups at the start and end of all 24 passes.

EFS `v1.0.2-alpha` at `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012, one `efs-fuse` mount at a time on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One fresh 16 GiB-per-member cluster on 24220–24222 and one mount throughout. The two metadata group leaders were sampled separately.

## Sync calls per application operation

The count is `fdatasync + fsync` on the measured member per operation. Only flush calls enter this total. Each column comes from one traced pass of 2,000 operations.

| Operation | 1 thread | 8 threads | Change | Syncs per call |
| --- | ---: | ---: | ---: | ---: |
| Create | 10.8930 | 2.4575 | -77.44% | fewer |
| 4 KiB O_APPEND | 18.1800 | 3.5100 | -80.69% | fewer |
| Rename | 8.4950 | 3.2150 | -62.15% | fewer |
| Unlink | 2.0120 | 1.0955 | -45.55% | fewer |
| Mkdir | 2.4270 | 1.1290 | -53.48% | fewer |
| 4 KiB pwrite + fsync | 7.2545 | 2.7335 | -62.32% | fewer |

**The member already groups writes.** For create, the Raft and KV logs together received 32,047 pwrite64 calls at one thread and 31,992 at eight, for the same 2,000 creates. Yet their combined fdatasync count fell from 21,786 to 3,725. For unlink it fell from 4,008 to 2,094 while log writes stayed near 4,000. The Raft log lets a sync round cover earlier appends (`src/raft/raft_log.c:175–208`), and multiple KV batches can share a sync (`src/kv/kv_lsm.c:1440`).

The percentages include any concurrent fsync activity, including cache and maintenance files. In particular, eight-thread create includes 0.5950 fsync per operation in addition to its 1.8625 fdatasync. For append even the log write count changed. The reductions alone do not establish a fixed batch size or isolate grouping as the sole cause of a rate change.

## Throughput and overlap

| Operation | Threads | Untraced calls/s | pwrite64/call | fdatasync/call | fsync/call | Mean in fdatasync | Peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Create | 1 | 142.57 | 16.0235 | 10.8930 | 0.0000 | 1.7501 | 2 |
| Create | 8 | 918.98 | 16.6145 | 1.8625 | 0.5950 | 1.0205 | 2 |
| 4 KiB O_APPEND | 1 | 73.44 | 21.1100 | 18.1260 | 0.0540 | 1.2590 | 3 |
| 4 KiB O_APPEND | 8 | 176.82 | 13.7530 | 3.5100 | 0.0000 | 1.5698 | 3 |
| Rename | 1 | 190.66 | 18.0000 | 8.4950 | 0.0000 | 0.7803 | 2 |
| Rename | 8 | 653.61 | 17.3700 | 3.1865 | 0.0285 | 1.2635 | 2 |
| Unlink | 1 | 628.12 | 2.0050 | 2.0040 | 0.0080 | 0.4070 | 2 |
| Unlink | 8 | 1838.77 | 2.0065 | 1.0470 | 0.0485 | 1.6319 | 2 |
| Mkdir | 1 | 649.13 | 2.0015 | 2.0015 | 0.4255 | 0.4763 | 2 |
| Mkdir | 8 | 1905.44 | 2.0040 | 1.1290 | 0.0000 | 1.6795 | 2 |
| 4 KiB pwrite + fsync | 1 | 130.54 | 7.2180 | 7.2165 | 0.0380 | 0.5679 | 3 |
| 4 KiB pwrite + fsync | 8 | 475.80 | 5.4150 | 2.7045 | 0.0290 | 1.8384 | 3 |

Rates are from shared hosts. Each throughput cell uses its own pass with no tracer. Each remaining column uses the matching count pass. For each member trace I swept intervals from syscall entry to entry plus `-T`, clipping to the server measurement window and ending calls before starting others on a tie. Mean concurrent `fdatasync` calls equals the integral of the number in flight divided by the window duration, including time with none in flight. Peak is the largest simultaneous count at trace resolution. The window includes the interval control round trip. Overlap is distinct from sharing one sync between operations.

Each workload ran 2,000 operations on one thread and 250 per thread on eight concurrently released threads, **2,000 total per pass**. In each configuration, the untraced pass preceded the traced pass, with 24 passes overall. Each worker had a private directory and, for writes, a private file. Timing spans first worker start to last worker finish. A barrier starts the workers. The driver checks distinct overlapping threads, the expected set of names or the resulting file sizes after the window.

* Create uses exclusive open and close of an empty file. Rename uses distinct old files and absent same-directory targets via directory descriptors. Unlink removes existing names. Mkdir creates separate directories. Preparation is outside each window.
* Append issues 4 KiB `write` calls on an open `O_APPEND` descriptor. Its final fsync and close are outside the measured pass.
* The fsync workload is **one 4 KiB pwrite followed by one fsync per operation**. Rates and syscall costs cover the pair. Separately, mean time inside the untraced application fsync alone was 7.598449 ms at one thread and 16.602680 ms at eight. Those worker durations can overlap. No subtraction of unrelated write tests was used to estimate isolated server work for fsync.

## Leadership at both ends of every pass

Entries read as member for group 0 / member for group 2. Here 3/3 means member 3 led both groups. Applied index changes are for the member leading group 0 at the start of each pass. The snapshots bracket the interval and include setup for attaching or removing a tracer where applicable.

| Pass | Group 0/2 leaders, start → end | Traced member (PID) | Applied Δ0 | Applied Δ2 |
| --- | --- | --- | ---: | ---: |
| `create-1-plain` | 3/3 → 3/3 | untraced | 12013 | 4014 |
| `create-1-files` | 3/3 → 3/3 | 3 (3362908) | 4018 | 12018 |
| `create-8-plain` | 3/3 → 3/3 | untraced | 8001 | 8007 |
| `create-8-files` | 3/3 → 3/3 | 3 (3362908) | 8012 | 8016 |
| `append-1-plain` | 3/3 → 3/3 | untraced | 13525 | 5252 |
| `append-1-files` | 3/3 → 3/3 | 3 (3362908) | 6495 | 14638 |
| `append-8-plain` | 3/3 → 3/3 | untraced | 6649 | 6686 |
| `append-8-files` | 3/3 → 3/3 | 3 (3362908) | 6901 | 6890 |
| `rename-1-plain` | 3/3 → 3/3 | untraced | 18000 | 0 |
| `rename-1-files` | 3/3 → 3/3 | 3 (3362908) | 19 | 18020 |
| `rename-8-plain` | 3/3 → 3/3 | untraced | 8425 | 8416 |
| `rename-8-files` | 3/3 → 3/3 | 3 (3362908) | 8697 | 8711 |
| `unlink-1-plain` | 3/3 → 3/3 | untraced | 0 | 2006 |
| `unlink-1-files` | 3/3 → 3/3 | 3 (3362908) | 2024 | 20 |
| `unlink-8-plain` | 3/3 → 3/3 | untraced | 1002 | 1002 |
| `unlink-8-files` | 3/3 → 3/3 | 3 (3362908) | 1022 | 1022 |
| `mkdir-1-plain` | 3/3 → 3/3 | untraced | 0 | 2000 |
| `mkdir-1-files` | 3/3 → 3/3 | 3 (3362908) | 2019 | 20 |
| `mkdir-8-plain` | 3/3 → 3/3 | untraced | 1001 | 1005 |
| `mkdir-8-files` | 3/3 → 3/3 | 3 (3362908) | 1019 | 1023 |
| `fsync-1-plain` | 3/3 → 3/3 | untraced | 3067 | 3147 |
| `fsync-1-files` | 3/3 → 3/3 | 3 (3362908) | 3122 | 3101 |
| `fsync-8-plain` | 3/3 → 3/3 | untraced | 2522 | 2553 |
| `fsync-8-files` | 3/3 → 3/3 | 3 (3362908) | 2503 | 2523 |

## Destination files per operation

Each trace covers one private member, selected as the group 0 leader immediately before the operation loop. Group 0 covers odd shards including the top directory's and group 2 covers even shards (`include/efs/raft.h:82–87`). The member column identifies the process sampled. A member can also perform follower work. No extrapolation to three replicas. Boundary checks use `efs-mgmt raft-status` on all three members and require agreement on the identity of each leader. They do not rule out a change and reversal within a pass.

```sh
strace -f -y -ttt -T -s 0 -e trace=pwrite64,fdatasync,fsync -o "$label.strace" -p "$member_pid"
```

Every file table divides by 2,000 completed application calls. Syscall columns without units count calls. Bytes are successful `pwrite64` returns. Syncs transfer no user data. Seconds sum the elapsed `-T` durations by syscall across all threads, including concurrent work and any maintenance in the selected process. These sums can exceed wall time. A zero is an observed absence in that category. This selection does not count other I/O interfaces or establish physical device writes.

The client waits for trace attachment to all existing threads. The member records time immediately before releasing the client and after receiving its completion. The reducer joins unfinished and resumed calls by thread, selects entries in that half-open interval, and allows 150 ms for returns. Rates use separate untraced client intervals on a monotonic clock. The trace files do not supply rates. See `member.jsonl`, `<label>.strace`, `<label>.by-file.json`, `<label>.summary.json`, `<label>-{start,end}-{1,2,3}.raft` on the server and `results.jsonl` on the client.

Paths are relative to the measured member’s `nN/` directory. Where present, `mdraft/log/raft.log` is **one log shared by both groups**. The record contains the group number. Each group does not have its own pathname. The file trace suppressed the written bytes and cannot split that file’s calls or shared flushes by logical group. For context the separate group columns show changes in the member’s applied Raft indexes across the trace boundaries. They are not syscall counts.

`mdraft/kv/wal.N` groups the metadata store’s own write-ahead log files by replacing the log ordinal with N. `seg-L-N.sst` denotes a sorted table at level L with its sequence folded into N. Bare directories are the directory descriptors used for metadata durability. Literal paths and counts are in the by-file JSON files. See `src/server/raft_host.c:16775–16800`, `src/raft/raft_disk.c:723–724`, `src/raft/raft_log.c:58–65,268–302`, `src/kv/kv_wal.c:16,120` and `src/kv/kv_lsm.c:102`.

The query cache is a local, rebuildable derivative of metadata. In `mdraft/query-cache/view-V/S.*`, V stands for the generation directory, S for the four-hex-digit shard and P/R for sort pass/run. Suffixes identify raw key/value bytes (`.r`), raw record indexes (`.i`), temporary sort runs (`.tmpP-R`), name order (`.n`), derived inode nodes (`.d`), aliases (`.a`) and the incremental change list (`.c`). See `src/meta/query_disk.c:4–9,198–210,532–533,642–645,769–785` and `src/meta/query_disk_incremental.h:41`. `MANIFEST.tmp` and `QUERY-REVISIONS.new` are metadata files in the KV directory. Absence of a pwrite64 on a file that was synced does not exclude a different write syscall on it.

Where present, `meta/gc-journal/N.seg` groups numbered garbage-collection journal segments. `.efs-reclaim-state.tmp` is the temporary reclaim state file, and `.` means the member store directory itself.

For the write workloads, `.efs-durable-epoch` is the store’s local durability record for PUTs (`src/server/store.c:1689–1700`).

### Create · 1 thread

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mdraft/kv/wal.N` | 8.0115 | 2006.4980 | 0.000126705 | 4.7330 | 0.007178126 | 0.0000 | 0.000000000 | 0.007304831 |
| `mdraft/log/raft.log` | 8.0120 | 795.2845 | 0.000119545 | 6.1600 | 0.006706452 | 0.0000 | 0.000000000 | 0.006825998 |
| **All** | 16.0235 | 2801.7825 | 0.000246250 | 10.8930 | 0.013884578 | 0.0000 | 0.000000000 | 0.014130828 |

### Create · 8 threads

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mdraft/kv/wal.N` | 7.9970 | 2031.8110 | 0.000129871 | 0.7815 | 0.001524847 | 0.0000 | 0.000000000 | 0.001654717 |
| `mdraft/log/raft.log` | 7.9990 | 794.6960 | 0.000146373 | 1.0810 | 0.001400271 | 0.0000 | 0.000000000 | 0.001546644 |
| `mdraft/query-cache/view-V/S.i` | 0.3010 | 63.0080 | 0.000007062 | 0.0000 | 0.000000000 | 0.2975 | 0.000452744 | 0.000459807 |
| `mdraft/query-cache/view-V/S.n` | 0.0055 | 21.8080 | 0.000000153 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000000153 |
| `mdraft/query-cache/view-V/S.r` | 0.3010 | 273.5890 | 0.000008313 | 0.0000 | 0.000000000 | 0.2975 | 0.000479184 | 0.000487497 |
| `mdraft/query-cache/view-V/S.tmpP-R` | 0.0110 | 872.3200 | 0.000000701 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.000000701 |
| **All** | 16.6145 | 4057.2320 | 0.000292474 | 1.8625 | 0.002925119 | 0.5950 | 0.000931928 | 0.004149521 |

### 4 KiB O_APPEND · 1 thread

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `.efs-durable-epoch` | 0.0170 | 3.5360 | 0.000000290 | 0.0170 | 0.000021040 | 0.0000 | 0.000000000 | 0.000021329 |
| `mdraft/kv` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0115 | 0.000017225 | 0.000017225 |
| `mdraft/kv/MANIFEST.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0105 | 0.000019003 | 0.000019003 |
| `mdraft/kv/QUERY-REVISIONS.new` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0105 | 0.000017028 | 0.000017028 |
| `mdraft/kv/seg-0-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0115 | 0.000046134 | 0.000046134 |
| `mdraft/kv/seg-1-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0100 | 0.000018344 | 0.000018344 |
| `mdraft/kv/wal.N` | 10.5465 | 19274.7310 | 0.000150421 | 8.6655 | 0.011094893 | 0.0000 | 0.000000000 | 0.011245313 |
| `mdraft/log/raft.log` | 10.5465 | 15836.6555 | 0.000156347 | 9.4435 | 0.009463495 | 0.0000 | 0.000000000 | 0.009619842 |
| **All** | 21.1100 | 35114.9225 | 0.000307058 | 18.1260 | 0.020579427 | 0.0540 | 0.000117735 | 0.021004220 |

### 4 KiB O_APPEND · 8 threads

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `.efs-durable-epoch` | 0.0025 | 0.5200 | 0.000000068 | 0.0025 | 0.000004302 | 0.0000 | 0.000000000 | 0.000004370 |
| `mdraft/kv/wal.N` | 6.8750 | 3180.0850 | 0.000104514 | 1.6035 | 0.002355188 | 0.0000 | 0.000000000 | 0.002459702 |
| `mdraft/log/raft.log` | 6.8755 | 2180.2410 | 0.000116107 | 1.9040 | 0.002219257 | 0.0000 | 0.000000000 | 0.002335365 |
| **All** | 13.7530 | 5360.8460 | 0.000220689 | 3.5100 | 0.004578747 | 0.0000 | 0.000000000 | 0.004799437 |

### Rename · 1 thread

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mdraft/kv/wal.N` | 9.0000 | 2130.5140 | 0.000108040 | 4.4950 | 0.003947816 | 0.0000 | 0.000000000 | 0.004055856 |
| `mdraft/log/raft.log` | 9.0000 | 818.0000 | 0.000114054 | 4.0000 | 0.002989684 | 0.0000 | 0.000000000 | 0.003103739 |
| **All** | 18.0000 | 2948.5140 | 0.000222094 | 8.4950 | 0.006937500 | 0.0000 | 0.000000000 | 0.007159594 |

### Rename · 8 threads

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mdraft/kv` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0065 | 0.000008701 | 0.000008701 |
| `mdraft/kv/MANIFEST.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0055 | 0.000010484 | 0.000010484 |
| `mdraft/kv/QUERY-REVISIONS.new` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0055 | 0.000011165 | 0.000011165 |
| `mdraft/kv/seg-0-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0060 | 0.000046645 | 0.000046645 |
| `mdraft/kv/seg-1-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0050 | 0.000011400 | 0.000011400 |
| `mdraft/kv/wal.N` | 8.6850 | 2110.1055 | 0.000143482 | 1.6160 | 0.002117264 | 0.0000 | 0.000000000 | 0.002260746 |
| `mdraft/log/raft.log` | 8.6850 | 809.6810 | 0.000146493 | 1.5705 | 0.001635187 | 0.0000 | 0.000000000 | 0.001781681 |
| **All** | 17.3700 | 2919.7865 | 0.000289975 | 3.1865 | 0.003752452 | 0.0285 | 0.000088396 | 0.004130822 |

### Unlink · 1 thread

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `.` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0015 | 0.000002036 | 0.000002036 |
| `.efs-reclaim-state.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0015 | 0.000001115 | 0.000001115 |
| `mdraft/kv/wal.N` | 1.0025 | 500.2040 | 0.000013040 | 1.0015 | 0.000268477 | 0.0000 | 0.000000000 | 0.000281518 |
| `mdraft/log/raft.log` | 1.0025 | 165.6505 | 0.000014790 | 1.0025 | 0.000723695 | 0.0000 | 0.000000000 | 0.000738485 |
| `meta/gc-journal` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0015 | 0.000000284 | 0.000000284 |
| `meta/gc-journal/N.seg` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0035 | 0.000004370 | 0.000004370 |
| **All** | 2.0050 | 665.8545 | 0.000027831 | 2.0040 | 0.000992172 | 0.0080 | 0.000007806 | 0.001027808 |

### Unlink · 8 threads

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `.` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0005 | 0.000000710 | 0.000000710 |
| `.efs-reclaim-state.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0005 | 0.000001914 | 0.000001914 |
| `mdraft/kv` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0095 | 0.000015632 | 0.000015632 |
| `mdraft/kv/MANIFEST.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0085 | 0.000019367 | 0.000019367 |
| `mdraft/kv/QUERY-REVISIONS.new` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0085 | 0.000020698 | 0.000020698 |
| `mdraft/kv/seg-0-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0095 | 0.000021479 | 0.000021479 |
| `mdraft/kv/seg-1-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0075 | 0.000018290 | 0.000018290 |
| `mdraft/kv/wal.N` | 1.0035 | 504.8320 | 0.000021236 | 0.4365 | 0.000734881 | 0.0000 | 0.000000000 | 0.000756117 |
| `mdraft/log/raft.log` | 1.0030 | 166.6715 | 0.000017251 | 0.6105 | 0.000681918 | 0.0000 | 0.000000000 | 0.000699169 |
| `meta/gc-journal` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0005 | 0.000000007 | 0.000000007 |
| `meta/gc-journal/N.seg` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0035 | 0.000006461 | 0.000006461 |
| **All** | 2.0065 | 671.5035 | 0.000038488 | 1.0470 | 0.001416799 | 0.0485 | 0.000104557 | 0.001559843 |

### Mkdir · 1 thread

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mdraft/kv` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0860 | 0.000077062 | 0.000077062 |
| `mdraft/kv/MANIFEST.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0850 | 0.000116010 | 0.000116010 |
| `mdraft/kv/QUERY-REVISIONS.new` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0850 | 0.000120592 | 0.000120592 |
| `mdraft/kv/seg-0-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0860 | 0.000646796 | 0.000646796 |
| `mdraft/kv/seg-1-N.sst.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0835 | 0.000116006 | 0.000116006 |
| `mdraft/kv/wal.N` | 1.0010 | 559.5900 | 0.000013576 | 1.0010 | 0.000382792 | 0.0000 | 0.000000000 | 0.000396368 |
| `mdraft/log/raft.log` | 1.0005 | 137.0295 | 0.000015947 | 1.0005 | 0.000854347 | 0.0000 | 0.000000000 | 0.000870294 |
| **All** | 2.0015 | 696.6195 | 0.000029523 | 2.0015 | 0.001237138 | 0.4255 | 0.001076467 | 0.002343128 |

### Mkdir · 8 threads

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mdraft/kv/wal.N` | 1.0020 | 563.8600 | 0.000019648 | 0.5520 | 0.000679379 | 0.0000 | 0.000000000 | 0.000699028 |
| `mdraft/log/raft.log` | 1.0020 | 137.1180 | 0.000017223 | 0.5770 | 0.000670851 | 0.0000 | 0.000000000 | 0.000688074 |
| **All** | 2.0040 | 700.9780 | 0.000036872 | 1.1290 | 0.001350230 | 0.0000 | 0.000000000 | 0.001387102 |

### 4 KiB pwrite + fsync · 1 thread

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `.` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0010 | 0.000000312 | 0.000000312 |
| `.efs-durable-epoch` | 1.0000 | 208.0000 | 0.000012817 | 1.0000 | 0.001587722 | 0.0000 | 0.000000000 | 0.001600539 |
| `.efs-reclaim-state.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0010 | 0.000000305 | 0.000000305 |
| `mdraft/kv/wal.N` | 3.1090 | 2067.2115 | 0.000042519 | 3.1075 | 0.001776028 | 0.0000 | 0.000000000 | 0.001818547 |
| `mdraft/log/raft.log` | 3.1090 | 647.7050 | 0.000047619 | 3.1090 | 0.002003914 | 0.0000 | 0.000000000 | 0.002051533 |
| `meta/gc-journal` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0010 | 0.000000123 | 0.000000123 |
| `meta/gc-journal/N.seg` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0350 | 0.000051932 | 0.000051932 |
| **All** | 7.2180 | 2922.9165 | 0.000102955 | 7.2165 | 0.005367663 | 0.0380 | 0.000052671 | 0.005523290 |

### 4 KiB pwrite + fsync · 8 threads

| Member file or directory | pwrite64 | B written | pwrite64 s | fdatasync | fdatasync s | fsync | fsync s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `.` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0010 | 0.000005950 | 0.000005950 |
| `.efs-durable-epoch` | 0.3890 | 80.9120 | 0.000010161 | 0.3890 | 0.000753267 | 0.0000 | 0.000000000 | 0.000763427 |
| `.efs-reclaim-state.tmp` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0010 | 0.000001163 | 0.000001163 |
| `mdraft/kv/wal.N` | 2.5130 | 2002.2740 | 0.000050301 | 1.0510 | 0.002242690 | 0.0000 | 0.000000000 | 0.002292991 |
| `mdraft/log/raft.log` | 2.5130 | 622.1260 | 0.000045883 | 1.2645 | 0.001969268 | 0.0000 | 0.000000000 | 0.002015151 |
| `meta/gc-journal` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0010 | 0.000001255 | 0.000001255 |
| `meta/gc-journal/N.seg` | 0.0000 | 0.0000 | 0.000000000 | 0.0000 | 0.000000000 | 0.0260 | 0.000102915 | 0.000102915 |
| **All** | 5.4150 | 2705.3120 | 0.000106345 | 2.7045 | 0.004965225 | 0.0290 | 0.000111283 | 0.005182853 |

## Reproduce

Use the [run instructions and path list](paths.md) for checkout, new dated run names, binary hashes and release. The commands below identify the original cases. Wait for both exit markers, detached mounts and free ports before starting the next one.

```sh
python3 -B nextc/launch.py meta start
python3 -B nextc/launch.py meta status
```

Server evidence under `fcstor012:/data1/08/astra-meta-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-meta-20261229c/`.

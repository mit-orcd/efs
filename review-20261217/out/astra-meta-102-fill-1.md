# First metadata fill • 29 December 2026

**NOTRUN.** The tracker declined `fill` on fcstor012 and fstor007 with HTTP 409 on the first request and on the single later check. E0 and a separate Astra measurement session had shared reservations on both. The tracker requires exclusive use for this activity. No fill cluster, stores or load were started. Zero measured rows. No rate or capacity claim follows from the formation tests.

## Requested measurements

Each entry is an empty regular file. Directories, internal rows, logs and snapshots consume space but are excluded from the file count. A dash means no observation for the reason above. The requested counts and layouts are targets.

| Cluster | Files per full directory | File target | Full directories + remaining files | Files/s over last 2²⁰ | Disk B/file per member | RSS per member | Restart to reply, s | Status, s | Store files per member |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 50,000 | 1,048,576 | 20 + 48,576 | — | — | — | — | — | — |
| A | 50,000 | 4,194,304 | 83 + 44,304 | — | — | — | — | — | — |
| A | 50,000 | 16,777,216 | 335 + 27,216 | — | — | — | — | — | — |
| A, conditional | 50,000 | 67,108,864 | 1,342 + 8,864 | — | — | — | — | — | — |
| B | 200,000 | 4,194,304 | 20 + 194,304 | — | — | — | — | — | — |

## How to run it when both hosts are available

Use the source at 1c4a8eab59, unchanged in e7d8bdf7e7. Book both hosts for `fill`. Use send-src.sh, the x86-64-v3 build and three-member setup in [the formation report](astra-meta-102-status-2.md). Run three `efsd-meta --metadata-only` members on fcstor012 and the client on fstor007 over TCP. Use new dated astra102 run directories and checked ports in 24200–24399. Use a new cluster for B. Wait for both leaders and all three formation reports. No mount, file data, offline import or direct KV insertion.

The path I would test first is concurrent creates across independent top-level directories. The loader note’s prebuilt files do not go through the request path. In `src/client/efs_bench.c:861–890`, directory and empty-file creates use `efs_client_create`. That calls `efs_client_create_result` through `efs_client_create_ex` in `src/client/ops.c:1882–1894`. Supplying no write size keeps the file-data path idle. Keep only acknowledged, nonzero returned inode numbers. Stop on any error or count discrepancy. Throughput and the optimal worker count are unmeasured.

A full batch of twenty 50,000-file directories can use the following command, with SEED set to the first member’s address and port.

```sh
./efs-bench --meta --files 1000000 --dirs 20 --workers 32 --phases create --keep --id 1 "$SEED"
```

This command alone cannot produce the cumulative table. The benchmark distributes file numbers round-robin, allocates per-file state and creates new directory names for each process (`src/client/efs_bench.c:1131–1152,1249–1275,1308–1314`). To reach exact checkpoints, keep the parent inode and next file number for the last partial directory between batches. Use a bounded stream of the same create calls and unique names, completing the partial directory at the next stage. Keep each directory at its assigned limit. The stock CLI has no resume option for that parent. No new fill driver was implemented or tested in this step.

Record monotonic times at each 2²⁰ completed creates and pause writes at each requested size. Compare confirmed counts with directory listings. Measure allocated bytes under each member's store directory divided by files, regular-file count, process RSS and elapsed `efs-mgmt raft-status` time. Stop one follower normally and measure from its new process start to the first successful status response. Check that it catches up before continuing. Preserve the three individual values for each per-member column.

## When to stop

Before going beyond 2²⁴, project each store from its observed byte growth and use the slowest recent throughput for the next 50,331,648 creates. Stop if any store would exceed 100 GiB or if the additional work would take over six hours. The latter requires at least 2,331 successful creates/s at a constant integer rate, before other costs. At 2²⁶ the space allowance averages 1,600 bytes per file including overhead. These are derived boundaries. **No measured projection cleared either condition.**

At 2³² the earlier loader note’s assumed 220 bytes per file gives 880 GiB per member for the KV contents alone. This is an illustration based on the earlier model, excluding logs, snapshots and transient space. At that density, keeping the 100 GiB limit would stop the fill near 488 million files even with no other costs. Time, resident memory, restart time and the first actual limiting resource cannot be determined without measurements. K352 is marked fixed in the source tree, with a real export and import above 2³² rows still owed. It is not a demonstrated first limit.

# Second metadata fill and reads

Exclusive tracker `fill` on fcstor011. TCP loopback, three metadata-only members, one client, no mount. One empty regular file per create. Directories are excluded. The joined server code passed on `b02c128d825706c97bbd117d18930684f7e4608f`. The exact build for these runs is `fc0d21c1cb7a3b22af024b3b432b2aaf24cea161`, adding only benchmark changes in src/client/efs_bench.c to that revision. The first change `a781aa891e2e7ad015021b857a3f3fa9cbf520e2` verifies distinct planned names and permits the endpoint 2²⁷. The second adds timed reads. The server, KV, metadata and Raft sources are identical to the checked tree. Shared source repository `~/orcd/scratch/efs/efs-src.git`, `src/fc0d21c1cb7a-tree`.

Cluster A resumes at 67,108,864 verified files, 50,000 per full parent. Store paths `/data1/07/astra102-measure3-20261229/A/n1`, `/data1/08/astra102-measure3-20261229/A/n2`, `/data1/09/astra102-measure3-20261229/A/n3`. Controller and outputs `/data1/09/astra102-fill4-20261230`. The retained entry point is run.sh, with retained.py and src/tests/live/d173_fill_run.py. Events are in the top-level events.jsonl. A/create-65.log onward record each verified batch. Each uses `./efs-bench --meta-fill 127.0.0.1:24200 50000 START 1048576 32`. Increment START only after verification. Measure last-batch creates divided by create seconds. Read disk allocation with du -s -B1, count regular files, and read resident pages and each status latency before the follower restart. Per-batch projections keep a margin inside the six-hour and 100 GiB/member limits. No target above 134,217,728.

[Previous fill](astra-meta-102-fill-2.md) · [B verification](astra-meta-102-count-b.md).


## 7. Checkpoints

All figures below are measured. Values separated by slashes are n1, n2 and n3 in that order. The restart column ends at the first successful local raft-status reply. This is a single host, without FUSE, data fragments or network hops.

| Cluster | Files per full directory | Empty files | Creates/s, last 2²⁰ | Disk B/file | RSS MiB | Restart to reply, s | Status, s | Store files |
|---|---:|---:|---:|---|---|---|---|---|
| A | 50,000 | 134,217,728 | 6758.4 | 411.9 / 412.4 / 411.9 | 657.2 / 873.4 / 659.7 | n1 · 27.337 | 0.001888 / 0.002265 / 0.002472 | 693 / 692 / 687 |
| B | 200,000 | 4,194,304 | 988.3 | 885.2 / 882.7 / 882.8 | 130.7 / 89.9 / 86.0 | n2 · 14.934 | 0.001788 / 0.001864 / 0.002742 | 181 / 182 / 183 |

| Cluster A, 32 workers, TCP on fcstor011 | Last old 1,048,576 | First new 1,048,576 |
|---|---:|---:|
| Build | 50c3616d14d7 | fc0d21c1cb7a |
| Creates/s | 8,347.2 | 8,190.8 |

The first batch on the new build was 1.9% lower. The observations cover different files on successively larger stores, so they do not establish a regression. A added 67,108,864 files in 9,599.99 s including batch checks, with 64 consecutive successful batches. All 1,470 directory checks matched, including partial-directory checks before resuming a batch. No duplicate entries in those checks. The largest member used 51.55 GiB. Saved the live readings before restarting n1. Reached the requested endpoint and stopped adding files.


B used the same build and 32 workers, 200,000 files per full directory, endpoint 127.0.0.1:24220. It resumed after the [first batch was verified](astra-meta-102-count-b.md). Added 3,145,728 files in 2,948.22 seconds including checks. All three batches passed. Five out of 21 directory checks saw one extra page entry with an exact distinct name set. See B/create-02.log through B/create-04.log in `/data1/09/astra102-bfill4-20261230`. Its stores are `/data1/07/astra102-measure3-20261229/B/n1`, `/data1/08/astra102-measure3-20261229/B/n2`, `/data1/09/astra102-measure3-20261229/B/n3`. Restarted n2 after saving the live readings. All members of A and B stopped normally and the exclusive hold was released.


## 10. Reads on the saved plans

A, 134,217,728 files. Same exclusive fcstor011 hold, TCP loopback, `fc0d21c1cb7a`, no mount. Each row is one 60 s interval plus outstanding calls. The timer covers the synchronous RPC including client work. Rates include the cost of tracing all three members. The pread64 column counts calls on the answering member(s) in the observer window, including any concurrent work there. It measures system calls, not cache misses or bytes fetched from a device.

| Call | Workers | Calls | Calls/s | Median ms | p99 ms | pread64 | pread64 per call | Member answering |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Existing name | 1 | 115,058 | 1917.6 | 0.5197 | 0.5990 | 209900 | 1.8243 | n2 leader |
| Existing name | 32 | 593,649 | 9893.8 | 3.1571 | 4.8350 | 835591 | 1.4076 | n2 leader |
| Get attributes | 1 | 123,119 | 2052.0 | 0.4773 | 0.5553 | 62158 | 0.5049 | n2 leader |
| Get attributes | 32 | 666,103 | 11101.3 | 2.8061 | 4.3480 | 291074 | 0.4370 | n2 leader |
| Absent name | 1 | 123,433 | 2057.2 | 0.4866 | 0.5550 | 6750 | 0.0547 | n2 leader |
| Absent name | 32 | 692,652 | 11543.7 | 2.7305 | 4.2529 | 7554 | 0.0109 | n2 leader |
| List 1,000 names, all pages | 1 | NOTRUN | — | — | — | — | — | — |
| List 1,000 names, all pages | 32 | NOTRUN | — | — | — | — | — | — |

Used `./efs-bench --meta-fill-read SEED CAP FILES WORKERS lookup|getattr|missing`, with a newline on stdin after ready. src/client/efs_bench.c, read_id, read_filled and run_fill_read:1630–1761 use 65,536 evenly spaced file numbers from the plan and visit them in a permutation. Attributes resolve those inode numbers outside the timed window. A missing name uses the same number with an x prefix. There is no directory listing to choose the names. The attribution uses the per-thread successful send mask (src/client/inode_rpc.c, rpc_send_recv_shard_once:1340–1342,1464–1465 and efs_client_rpc_last_sent:4823–4826), mapped to the owner's group by inode shard (include/efs/kv_key.h:86–100). It shows the responding endpoint for single-destination calls, not internal forwarding. Leader readings bracket each phase. The retained files under A include each phase's client output and per-member trace.

**Listing limitation.** The loader's plan has 50,000 entries per full directory on A and 200,000 on B. The partial directories are also larger than 1,000. The existing phase counts entries (src/client/efs_bench.c, meta_worker:942–963). There is no planned 1,000-name directory for a first-to-last measurement. Creating another would change the retained fixture and go past A's endpoint. Both worker counts are NOTRUN for that call on both stores.

**Cluster B comparison, counts only.** Shared fcstor011, TCP loopback, `fc0d21c1cb7a`, same read plan at 4,194,304 files. Logs, per-member traces and controller `/data1/09/astra102-bread4-20261230`. The leaders before and after each phase were n2 for group 0 and n1 for group 2. On A, n2 led both groups. There were no ambiguous send masks. All members stopped normally and the shared hold was released.

| Call | Workers | Calls | pread64 | pread64 per call | Member answering |
|---|---:|---:|---:|---:|---|
| Existing name | 1 | 76,641 | 160096 | 2.0889 | n1, n2 leader |
| Existing name | 32 | 510,814 | 902520 | 1.7668 | n1, n2 leader |
| Get attributes | 1 | 118,790 | 125161 | 1.0536 | n1, n2 leader |
| Get attributes | 32 | 955,015 | 853143 | 0.8933 | n1, n2 leader |
| Absent name | 1 | 82,054 | 19718 | 0.2403 | n1, n2 leader |
| Absent name | 32 | 578,363 | 19898 | 0.0344 | n1, n2 leader |
| List 1,000 names | 1 | NOTRUN | — | — | No such fixture |
| List 1,000 names | 32 | NOTRUN | — | — | No such fixture |

**No measured call required more pread64 calls per operation on the larger store.** Existing-name lookup had the highest count on both clusters. At 32 workers it averaged 1.408 on A and 1.767 on B. A has 32 times as many files but one quarter the names per full directory, a different leader distribution and a different cache history. These observations cannot isolate the effect of file count. For listing there is no comparison.


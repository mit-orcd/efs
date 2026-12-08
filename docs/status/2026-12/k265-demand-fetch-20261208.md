# K265: where a demand fetch waits at 32 readers (December 8)

**Investigation, no product change. [K265](../k/K265.md) stays OPEN.** With 32 threads calling `pread()` on one mount, every byte is returned correctly; the calls are slow because they wait in the client, and the client reads a third of the file from the members twice.

## Setup

The [K264](../k/K264.md#read-rates) cluster, client and 10 GiB file, source `173a01cea` (K264 built). The probe build adds timers to a scratch copy ([`probe.py`](../../../scripts/evidence/k265/probe.py)), read by [`reduce.py`](../../../scripts/evidence/k265/reduce.py). 1 MiB `pread()`, fresh mount per case, three runs, [`run.sh probe` and `run.sh whatif`](../../../scripts/evidence/k264/run.sh). Probed rates match unprobed ones within 3 percent. The patch applies to `173a01cea`; [K270](../k/K270.md) option 1, merged into `alpha-1.1` afterwards, changed the receive path, so the receive times below are from before it. Raw records were not kept.

## The split

Medians of three runs. The callback rows (start to batch entry, last wake to reply) and the whole-callback row come from a second probe build that added those two timers (`efs-fuse` SHA-256 `bfd21a755b3a…`); every other row, the fetch details and the repeat counts come from the first (`d85a0f172d53…`). A demand batch is the (up to 8) chunks one `read()` has to fetch; the rows under it describe the job the batch finished last, which is the one the caller waited for.

| Microseconds | 1 reader | 8 readers | 32 readers |
| --- | ---: | ---: | ---: |
| GiB/s | 1.23 | 5.4 | 5.5 |
| `read()` callbacks that took the pool path | 2% | 20% | 86% |
| Such a callback, start to reply | 1,130 | 1,600 | 5,550 |
| Start to batch entry (view, layout, read-ahead submit; not split further) | 540 | 780 | 2,120 |
| Batch entry to caller awake | 385 | 500 | 2,790 |
| Last wake to reply (copy-out and reply) | 200 | 285 | 410 |
| Last job: enqueue to run | 5 | 8 (p90 380) | 2,100 (p90 5,100) |
| Last job: wait on a pending fetch of the chunk | 0 | 0 | 0 |
| Last job: fragment fetch and verify | 325 | 345 | 340 (p90 780) |
| Last job: rest of its run (cache copies, preemption) | 42 | 55 | 280 |
| Last job done to caller awake | 5 | 5 | 8 |

Inside a fetch, all jobs, 1 and 32 readers: connection checkout 1 and 1; send 4 and 5; poll for the two replies 150 and 190; receive 75 and 75, of which verify 52 and 52. Waiting on a pending read-ahead is rare (about 130 of 56,000 demand jobs). The rotated control gives the same numbers as aligned, so placement is no longer involved.

## What limits it

1. **Queue wait is what grows.** Its share of the batch span is 2% at 1 reader, 13% at 8 and 66% at 32. At enqueue the median is 45 of 64 workers busy, and about 60% of jobs are placed behind a job on their own worker while another worker is idle (round-robin onto per-worker queues). A batch waits for its slowest of 8.
2. **A third of the pool's work is repeated.** 65,545 chunks cost about 87,000 fetches. Nearly all repeats start after the first fetch had finished: read-ahead stored the chunk and it was gone before `read()` reached it. The decoded cache's bodies come from half of `EFS_DCACHE_HARD_BYTES`, 128 MiB by default, about 1,000 chunks, not the 1 GiB its bucket array suggests; 32 readers with 16 chunks of read-ahead each keep about 770 live. With a 1 GiB budget the repeats vanish.
3. **Client CPU is contended.** At 32 readers `efs-fuse` threads used 19 s of CPU and waited another 19 s runnable for a CPU in a 1.45 s read on 24 cores (1 reader: 11 s and 0.05 s). Connections do not limit it (checkout 1 us), and the fragment replies take only 40 us longer.

## What-if builds (scratch only)

[`variants.py`](../../../scripts/evidence/k265/variants.py) (`efs-fuse` SHA-256, shared queue `fb9b27121d81…`, demand first `257a66294398…`; control is the first probe build), 32 readers, median of three, probe build as control. At 1 and 8 readers no variant gained; the shared queue was 1-3% slower at 8.

| Variant | Buffer budget | GiB/s | disk/app | Batch p50 us |
| --- | --- | ---: | ---: | ---: |
| As built | 256 MiB (default) | 5.42 | 1.29 | 2,890 |
| As built | 1 GiB | 6.73 | 0.99 | 3,420 |
| One shared queue | 256 MiB | 5.50 | 1.28 | 2,230 |
| One shared queue | 1 GiB | 6.87 | 0.99 | 2,070 |
| Shared queue, demand first | 256 MiB | 4.93 | 1.45 | 2,410 |
| Shared queue, demand first | 1 GiB | 5.00 | 0.99 | 2,190 |

A larger budget removes the repeated fetches and raises the rate, but the demand batch does not get shorter (p50 2,890 to 3,420 us): queue wait is untouched.

## Options, in order

| # | Change | Size and files | Risk | Failing-first test | Verdict |
| --- | --- | --- | --- | --- | --- |
| 1 | Give clean cached chunks room for the readers: a larger bound for speculative bodies than `g_hard / 2`, still given back under write or cgroup pressure | About 20 lines, `src/client/bufpool.c` (`buf_alloc()`), perhaps its own setting; `efs_rdcache_trim()` already frees clean bodies | Client memory grows by up to the new bound; writers and K170/K171 pressure paths share the pool and must keep their reserves | In `tests/test_rdcache_steal.py` or a bufpool unit: 32 streams store 16 chunks ahead each, then read them in order; every chunk must still be cached (fails with 1,024 bodies if reuse is sampled) | **GO** for design: +24% at 32 readers, measured with `EFS_DCACHE_HARD_BYTES=1G` |
| 2 | Body reuse prefers images a reader has already consumed over read-ahead not yet read | About 30 lines, `src/client/read.c` (`rdcache_steal_body()`, a used mark set by copy and pin) | A stream that stops leaves unconsumed images that must still age out | Same test, at the 1,024-body bound: unread read-ahead survives while consumed images exist | **NO-GO** until 1 is measured; not prototyped |
| 3 | One queue for the 64 workers instead of one each | About 40 lines, `src/client/read.c` (`get_pool_thread()`, `get_pool_run_budgeted()`, `get_pool_try_submit()`) | One mutex for every hand-off; shutdown and full-queue waits change; `tests/test_get_pool_budget.py` slices them | A slow job on one worker must not delay a job queued after it while other workers are idle | **NO-GO** now: shorter batches, no rate gain beyond 2% |
| 4 | Demand ahead of queued read-ahead | A few lines in the same functions | Starves read-ahead | None | **NO-GO**: 8-9% slower, more repeats |
| 5 | More than 64 workers | `GET_POOL_N` | Adds to a CPU already contended | None | **NO-GO**: not measured; 45 of 64 busy at the median |

## Not checked

The largest gap: the time before batch entry, 2.1 ms of a 5.5 ms callback at 32 readers (38%), is not split between the inode view, the layout refresh and `maybe_prefetch()`, and no option above addresses it. Options 1 to 3 are not built. A budget between 256 MiB and 1 GiB, 64 or more readers, reads of several files at 32 lanes, and a client under a cgroup memory limit were not run.

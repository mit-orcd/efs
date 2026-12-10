# rename() tail latency with K290 step 1, on amd

Dec 10 2026. Rerun asked for before [K290](../k/K290.md) step 1 lands: an earlier ORCD comparison (another agent's,
not reproduced here) failed its tail guard where one member leads both metadata groups and eight workers rename
through one mount. **Verdict: PASS** under the rule below. The long gaps seen here happen on both builds and are time
spent in disk flushes.

## What was run

- Stock: devel `9b1e8ec2f` (`efsd` sha256 `91b99079d272…`). Fix: `e1bd5481f`, the same devel with K290 step 1
  merged (`52de20b5917a…`). Both `make EFS_FUSE_PREFIX= efsd efs-fuse efs-bench efs-mgmt`.
- amd (32 CPUs, shared with other sessions), four members on loopback TCP, 2+1, stores on `/data1/efs/runs/`
  (Samsung 980 PRO), buffered I/O, one `efs-fuse` mount. One fresh cluster per arm. Member 2 led both groups; leaders
  and terms were read before and after each arm.
- Eight threads, one mount: `rename()` of a regular file from a directory of group 0 to an absent name in a directory
  of group 2. 100 warm-up completions, then 1000 gaps between consecutive completions. The kernel runs
  cross-directory renames of one mount one at a time, so a gap is one rename's service time.
- Six pairs, order alternated. All 12 arms counted: no `rename()` failed, no leader or term moved.

Pass rule, committed before the first run (`584652ffb`): median over pairs of the median-gap ratio fix/stock at most
1.10; of the p95-gap ratio at most 1.15; gaps over 40 ms, summed, fix at most stock + 2·sqrt(stock + fix) + 2.

## Results

| arm, in run order | load | median gap ms | p95 ms | max ms | gaps > 40 ms | their sum ms | gaps > median + 40 ms | call latency p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|
| stock-1 | 15 to 18 | 58.9 | 103.6 | 150 | 867 | 58336 | 71 | 543 / 648 |
| fix-1 | 60 to 35 | 45.0 | 75.5 | 107 | 672 | 36854 | 14 | 356 / 531 |
| fix-2 | 20 to 16 | 39.1 | 50.6 | 121 | 455 | 20675 | 2 | 314 / 376 |
| stock-2 | 12 to 13 | 39.5 | 51.2 | 102 | 475 | 21520 | 1 | 320 / 361 |
| stock-3 | 11 to 13 | 40.5 | 54.2 | 115 | 526 | 24598 | 2 | 327 / 384 |
| fix-3 | 12 to 13 | 38.9 | 50.0 | 118 | 443 | 19980 | 1 | 313 / 350 |
| fix-4 | 12 to 14 | 40.9 | 65.9 | 167 | 544 | 27194 | 8 | 329 / 485 |
| stock-4 | 14 to 13 | 39.2 | 50.9 | 102 | 448 | 20443 | 2 | 316 / 355 |
| stock-5 | 11 to 13 | 39.3 | 50.8 | 73 | 454 | 20559 | 0 | 321 / 355 |
| fix-5 | 12 to 13 | 39.3 | 50.3 | 61 | 426 | 19185 | 0 | 315 / 353 |
| fix-6 | 11 to 12 | 39.2 | 50.1 | 113 | 449 | 20292 | 1 | 316 / 355 |
| stock-6 | 13 to 17 | 59.8 | 84.3 | 167 | 907 | 56713 | 8 | 498 / 585 |

The latency p50 is eight times the median gap: the renames run one at a time, and one stall lands in the latency of
eight waiting callers.

| Rule | Measured | Limit |
|---|---|---|
| median-gap ratio (pairs: 0.66 0.76 0.96 0.99 1.00 1.04) | 0.975 | 1.10 |
| p95-gap ratio (pairs: 0.59 0.73 0.92 0.99 0.99 1.30) | 0.956 | 1.15 |
| gaps > 40 ms: fix 2989, stock 3677, of 6000 each | 498 per 1000 against 613 | fix at most 3842 |

**The 40 ms count says little on this host**: an ordinary rename takes 39 ms here, so it splits normal renames in
half. The last column (added after one stock smoke arm, before any comparison, not part of the rule) counts real
stalls: stock 84 in 6000 (14 per 1000), fix 26 (4.3 per 1000). 71 of stock's are in one slow arm, so this does not
show that the fix has fewer.

Like for like (a cut chosen after seeing the results): in pairs 2 to 5 all eight arms ran at 39 to 41 ms, and the
stalls are **stock 5, fix 11**, of 4000 each. Eight of the 11 are in fix-4 (p95 65.9 against 50.9 ms in stock-4, max
167 ms). **fix-4 is not explained.** The rule still passes on those four pairs alone (median-gap ratio 1.00, p95-gap
ratio 0.99, gaps over 40 ms 1868 against 1903).

## Two service-time states

Nine arms ran at a median of 39 to 41 ms, stock-1 and stock-6 at about 60, fix-1 at 45 (load 60). **The fix was
never measured in the 60 ms state.** It is not the leaders or terms (stock-4 fast and stock-6 slow had the same). The
slow arms sit together in time: stock-1 then fix-1 at the start, stock-6 then the first traced arm at the end, which
decayed back by the third. In the traced stock arms the median followed the store device's own flush time
(`/proc/diskstats`), and the slowest arm saw over twice the bytes written at two thirds of the rename rate. That
points to another writer on the device; whose was not checked.

| Traced arm | median gap ms | 8-entry `fsync()` p50 / p95 / p99 / max, ms | device ms per flush | device MB/s written |
|---|---|---|---|---|
| 1 | 60.6 | 24.2 / 41.0 / 53.0 / 67.7 | 8.93 | 8.6 |
| 2 | 45.7 | 18.4 / 36.9 / 45.7 / 74.3 | 7.77 | 6.1 |
| 3 | 40.8 | 15.9 / 30.4 / 42.6 / 53.6 | 6.71 | 3.8 |

## Where a stall spends its time

Stock with the probes of `scripts/evidence/meta-rounds/probe.py`, 47 gaps more than 40 ms above their arm's median
(mean 96.7 ms) against 1096 within 5 ms of it (mean 47.0 ms). Mean ms per rename on the member that runs it
(`src/server/raft_host.c` at `9b1e8ec2f`):

| Step before `rename()` returns | ordinary | stalled |
|---|---|---|
| the two cohort log flushes, PREPAREs and RESOLVEs (`host_command_cohort_flush`, `host_report_release`, line 21703) | 28.7 | 55.0 |
| waits for commit and apply, both groups (`host_wait_refs`, called at 22358 for the RESOLVEs) | 8.5 | 27.1 |
| the DECIDE append with its own flush (`host_txn_commit_ex`, line 22280) | 9.6 | 16.8 |

The finisher's `TXN_RETIRE` appends are left out: they are not on the reply path.

**No timed wait, poll interval or retry pause accounts for it.** Taking the longest single step of each of the 47
stalled gaps: a log flush in 33 (21 to 74 ms), a commit wait in 12 (24 to 74 ms), the DECIDE in 2 (36 and 50 ms).
The durations are spread, with no pile at one value. The client logged at most one retry pause per arm, and non-OK
replies were the same in both classes (two ENOENT per rename). That the commit waits are the followers' flushes is
inferred: followers were not probed. Nothing was fixed. The trace was of stock only.

By source the measured shape takes no new branch: the changed flush function runs, but the merge applies only to a
group the member does not lead.

## Reproduce

On a host with a data volume, with `S` the stock tree, `F` the fix tree and `P` a copy of stock after
`python3 scripts/evidence/meta-rounds/probe.py P`, all built, and `EFS_STORE_ROOT=/data1/efs/runs/<run>`:

```
python3 scripts/evidence/meta-rounds/tail.py arm S P out/stock-1 stock-1   # then fix-1 with F; alternate the order
python3 scripts/evidence/meta-rounds/tail.py table out/arms.jsonl
EFS_MR_DIR=$PWD/trace/mr1 python3 scripts/evidence/meta-rounds/tail.py arm P P trace/arm1 trace-1
python3 scripts/evidence/meta-rounds/tailtrace.py trace 1 2 3
```

`tailtrace.py` needs `trace/diskN.txt`, written by this sampler while arm N runs (name the store's device):

```
while :; do echo "$(python3 -c 'import time;print(time.monotonic_ns())') $(grep ' nvme1n1 ' /proc/diskstats)"; sleep 0.5; done > trace/disk1.txt
```

Each arm takes one to four minutes. Remove the run directory afterwards. Raw
logs were not kept.

## Not checked

The ORCD hosts and their storage, where a rename takes about 3 ms and a 50 ms stall is far more visible; RDMA; the
placements where the new code runs, under this eight-worker load; what slows the device flush (periodic commit,
compaction and other users of the disk were not separated); the followers' side of a stalled commit; the fix in the
60 ms state; why fix-4 had more stalls than its pair.

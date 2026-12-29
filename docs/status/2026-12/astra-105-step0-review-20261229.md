# 1.0.5 step 0 by Astra: review (fable, Dec 29, 2026)

Astra measured the five rows of D244 on unchanged `v1.0.2-alpha` (`4cdd730c418f`) over RDMA with real hardware:
members on fcstor007, 008, 009, the mount on fcstor004, all four held alone, cluster 60 s old before the first timed call.
Its reports are kept as written: [STATUS.md](../../../review-20261217/out/astra-105/STATUS.md) and
[step0.md](../../../review-20261217/out/astra-105/step0.md) (figures per process, commands to repeat).
**No row qualified for a change. 1.0.5 has no content yet.**

## Outcome per row

| Row | Astra's result | Review |
|---|---|---|
| K646 | dropped by the 5 % rule: at most 1 of 1,208 CPU samples (0.083 %) on the copy and allocation sites, any process, any of 8 windows | accepted. The row described an older source; at the tag the read reply is already filled in place |
| K279 | stopped: cost seen, removable part not isolated | not a drop. The receive thread takes 22 to 60 % of the mount's CPU samples and 4.6 to 37 % of a member's; stacks that deliver a wake-up are up to 13.9 % of a member's samples (fcstor007, `stat()`, 1 thread), the empty poll loop at most 4.0 %. Open: how many of the wake-ups reach a thread that was not waiting |
| K321 | NOTRUN: `efs-bench` did not set up its RDMA connections at 1, 8 or 32 workers | NOTRUN stands, with its reason. Side observation: 27 to 30 samples on the counter's lines per member over all mounted windows, so nothing points at a cost |
| K300 | not reproduced: 42 of 42 target cases passed on seven RDMA mounts, three passes | accepted as "not reproduced on 1.0.2, three members, split leaders" |
| K424 | NOTRUN: no tag `v1.0.3-alpha` | waits for the tag |

## Checked in git and on the tracker

- `astra/105` = `1c41b72e0f`: `v1.0.2-alpha` plus the two K588 commits. Product diff against the tag: one line moved in
  `pend_push` (`src/common/rdma.c`), identical to the original change; `tests/test_k588_pend_wakeup.py` is byte for byte
  the file of `300a1b15e3`. Nothing else under `src/` or `include/`.
- No hold of session `astra-105` is left on the tracker.
- Not checked: the hosts, the recordings, the sample counts. The figures are Astra's.

## Findings beside the rows (for the tech lead; no row opened here)

1. **`rename()` in one directory does not scale: 288 calls/s from 1 thread, 240 calls/s from 16** (3.5 ms against 66 ms a
   call; each thread renames its own file, all in one directory). `stat()` scales 6.2 times and `open()` 8.5 times in the
   same run. A cost that grows with the number of callers; search the register (K633, K300's rename note) before a row.
2. **`efs-bench` over RDMA on 1.0.2 sets up no connection** ("segmented setup failures"), counts 17 to 40 million failed
   chunks, moves 0 bytes, and still prints a `BENCH_OK` line. Two things: the tool cannot drive RDMA members at the tag, and
   its last line says OK for a run without one successful chunk.
3. **The POSIX suite takes twice as long on its second and third pass on the same mounts** (27.6 to 29.1 s, then 55.6 to
   57.4 s; 223 passes each time). Either something left by the first pass is paid for later, or the load of the status
   queries doubled (161 against 322 and 315 queries). Not known which.
4. **The profile misses two thirds of the mount's CPU** in the busiest window (4.18 s sampled against 13.18 s by the
   process's own tick count, `open()` at 16 threads). Every share above is a share of what was sampled.
5. Single calls over RDMA on real hardware at the tag: `stat()` 403 µs, `open()` 1.9 ms, `rename()` 3.5 ms, one 64 KiB
   direct read 172 µs; the mount spends 58 to 420 µs of CPU per call.

## Limits of this step 0

One 7 s window per cell, one run, no repeat. Reads were `O_DIRECT`; buffered `read()` was not measured. Astra's request
to look at its own recordings again was refused by the tracker (hosts held by others) and it did not retry, as told.

## Left on the hosts (Astra's, not removed)

fcstor005 `/home/erbmi1/efs/src/4cdd730c418f-astra105`, `/tmp/efs/logs/4cdd730c418f/astra105-stock-build`;
fcstor007, 008, 009 `/data1/09/astra105-step0` and `/tmp/efs/logs/4cdd730c418f/astra105-step0`;
fcstor004 `/tmp/efs/mounts/astra105-step0` (m0 to m6, unmounted) and `/tmp/efs/logs/4cdd730c418f/astra105-step0`.
The perf recordings K279 still needs are in the log directories: keep them until K279 is decided.

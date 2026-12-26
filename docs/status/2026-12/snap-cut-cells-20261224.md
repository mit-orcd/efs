# Member-fault cells with the Raft log cut all the time (Dec 24)

**Verdict: not red.** The [log cut repair](snap-cut-before-wal-barrier-20261224.md) (head `a91858deaf7f`) against its base (`d051859e2379`), cells of K106 (`tests/test_k106_halt_fsync_live.py`). Every run below: rc 0, 0 operation errors, 0 `kv wal sync failed`, 0 `raft-snap: advance` lines (none is printed under 20 ms).

**Setup.** fcstor004 (24 CPUs, XFS on NVMe `/data1/10`, kernel 5.14), three members and one mount on that host, loopback TCP, libfuse 3.18.3, `EFS_FAULTS=1` builds, quota 16G. The cells set `EFS_FAULT_SNAP_BYTES=65536`: the log is cut every 64 KiB of commands against 512 MiB shipped, **8,192 times smaller**. A run counts for the cut with 20 cuts or more on each living member; the living members had 54 to 396, except stalled head pair 4 with 16 on member 1 (counted here, longest call 5.66 s).

**Cells.** Four threads create, write 256 KiB, fsync and close. Stalled: member 3 SIGSTOPped 20 s, with the metadata calls. Frozen: 60 s, once with truncate/fallocate (TRUNC), once with the metadata calls (META). Killed: member 3 SIGKILLed, metadata calls. Member 3 leads groups 0 and 2 in every cell: the test places both there and asserts it before the load. The members' logs show `became leader` for the elections at boot only, so that line does not give the leader at the fault.

## Longest call per run, seconds (head | base)

Stalled, 7 runs each (11,580 to 12,940 operations, 1 to 5 image installs per run):

| Run | 1 | 2 | 3 | 4 | 5 | 6 | 7 | Runs above 6 s |
|---|---|---|---|---|---|---|---|---|
| head | 7.07 | 5.65 | 7.10 | 5.67 | 6.30 | 5.66 | 5.65 | 3 |
| base | 5.66 | 7.08 | 5.59 | 7.07 | 5.66 | 7.11 | 5.60 | 3 |

Rule set beforehand: red with calls above 6 s only on the head, in two or more of seven runs. Both have three.

Frozen, 2 runs each (18,606 to 35,110 operations, 2 to 6 installs): TRUNC 5.60, 5.60 | 5.69, 5.68; META 5.63, 6.99 | 5.66, 5.65.

Killed, 10 runs each (no installs):

| Run | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | Runs above 6 s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| head | 1.35 | 1.34 | 1.26 | 7.51 | 1.35 | 1.34 | 1.34 | 1.36 | 5.65 | 6.71 | 2 |
| base | 6.71 | 1.35 | 1.34 | 6.66 | 1.34 | 5.81 | 1.66 | 1.06 | 1.66 | 6.98 | 3 |

The first four killed cells, run before this series, not mixed into it: head 7.52, 6.70; base 1.35, 1.35. All kills pooled, runs above 6 s: head 4 of 12, base 3 of 12. No kill fell into a cut: in the 20 runs of `fair.sh` the killed member's last cut had ended 0.07 to 0.26 s before the kill (not read for the other runs).

Rule set beforehand (killed): red at five more runs above 6 s on the head, or a head call above 6 s not ended by a `txn-recover` while the base has none. **The 0.8 s limit for "ended by" was fixed after the first data**: the first report script looked back 0.5 s and printed "none" for head run 4, but a client that got BUSY pauses up to 0.8 s before it asks again (`EFS_BUSY_PACE_MS`, `include/efs/busy_pace.h`). The same limit for both: head 0.62, 0.52 s; base 0.02, 0.30, 0.04 s. Run 4: `txn-recover ... age=6.9s -> ABORT` at 01:53:47.136; `slow-ok type=51 attempts=14 saw_busy=1` at 01:53:47.759.

**One stalled call above 6 s had no recovery before its end:** head run 1, `fsync()` 6.48 s, ending after the mount's `node-waiter-cut` of member 3. K106 allows a call 26 s there (20 s stall plus its 6 s verdict).

## Not counted, not covered

- A first series at 1 MiB (5 runs, 1 to 10 cuts per member) is **NOTRUN for the cut**; it had 0 errors.
- Killed runs that hit a follower (a script chose the victim from the boot lines; 8 runs, longest 0.07 s) are NOTRUN.
- Not covered: the 512 MiB window, members on separate hosts, RDMA, power loss (see the repair page).

## Reproduce

On fcstor004, alone; trees from the shared bare repository; every store is new. `scripts/evidence/snapcut/make_cells.py` makes the cell copies.

1. `scripts/evidence/snapcut/cells.sh 65536`: builds both trees, 16 runs (stalled runs 1 and 2, frozen, the first four killed).
2. `scripts/evidence/snapcut/extra.sh 65536`: stalled runs 3 to 7.
3. `scripts/evidence/snapcut/fair.sh 65536`: its victim-3 runs are killed runs 1 to 7 (head) and 1 to 5 (base).
4. `scripts/evidence/snapcut/more.sh 65536`: the other killed runs.

`scripts/evidence/snapcut/slow.py` lists the calls above 6 s of run directories; `scripts/evidence/snapcut/gaps.py` and `scripts/evidence/snapcut/cols.py` give the recovery times and the cut state at the kill. Stores are kept in `/data1/10/cut65536-2134454c` and `/data1/10/cutc-2134454c`.

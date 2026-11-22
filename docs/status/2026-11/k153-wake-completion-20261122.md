# K153: the pressure wait wakes on every event that can end it, and costs less

Verdict: **PASS for the wake gaps (fence, commit, read unpin, dcache pin release, spin) with
tests and mutants; PARTIAL on cost: client CPU per MiB under pressure is 12 percent above the
poll (landed fix: 20 percent).** Row: [K153](../k/K153.md). Follows
[the landed-fix review](k153-landed-fix-review-20261122.md).

## Source and environment

- Branch `z6-k153-wake`, cut from `db57f04e5` (devel at wave 114 gating); the client code
  it builds on is the landed `14f98d351`. Trees measured: poll `8f2ac6540` (wave 111),
  landed `db57f04e5`, this branch at `47dc0bb51` (the later commits change tests, Makefile and
  budgets only).
- Measurements: node9900 (Linux, 192 CPUs), 3-member loopback cluster over TCP, buffered I/O,
  private ports 17800 to 17802, `EFS_DCACHE_HARD_BYTES` and `EFS_DCACHE_DRAIN_BYTES` 32 MiB for
  the pressure load. The host is shared: `uptime` load 13 to 28 during the runs (kept per run).
- Sanitizers and gate: fstor007, `tests/sanitizer_check.sh` and `scripts/make_test_summary.sh`.
- Raw logs, not in Git: `~/efs-artifacts/z6-k153-20261122/` (shared home of node9900 and fstor007).

## What changed

| Gap | Change |
| --- | --- |
| Fence: a writer whose stripes were all held slept to its deadline (30 s) and got EAGAIN | both fence latches (`inode_rpc.c`) signal pressure waiters; the admission loop returns EIO when fenced |
| Commit: `dcache_note_committed` made a bodyless entry metadata-idle without a signal | it signals when its object is the committed one (`write.c`) |
| Spin and missing tests | `tests/test_pressure_signals.py`: no spin without a new event, fence wakes, read unpin and dcache pin release wake, wake by room, credit release judged after the decrement |
| Wake for any change | a capacity release wakes only a waiter whose request the freed room satisfies (`efs_buf_pressure_need`); unreserve now notifies after its decrement (it notified before) |
| Cost with no waiter | registration is lazy (only a write that must wait registers; before, every write took the pool mutex twice); a lock-free waiter count lets progress and stripe unlock skip the mutex when nobody waits |
| Pass cost | a pass stops when selection comes back to its first held stripe (before: up to 16 scans of all dcache shards for one held inode) |

Lock-free count, why no wake is lost: a waiter raises the count, then a full fence, then arms
(reset, reserve recheck, stripe trylock). A signaler changes its state, then a full fence, then
loads the count. Either the signaler sees the waiter and takes the pool mutex, or the waiter's
recheck sees the signaler's change (store-buffer pattern, fenced on both sides, so it holds on
arm64 as well as x86). Capacity events already run under `g_bp_mu` and are unchanged. TSan does
not report a missed wake; the argument and the `count not raised before arming` mutant stand in.

Unmount: a blocked writer is joined by the FUSE loop before `efs_fuse_destroy` runs, and the fence
latch is set only by the shutdown's `efs_client_session_end`, after the loop. No signal reaches an
in-flight writer on unmount in any version; the bound is its own deadline, as with the poll. Not
timed live and not changed. "Sticky PUT error" matched no client symbol; the writeback runtime has
sticky error descriptions (`tests/test_wb_runtime.py`), but admission does not read them.

## Mutants (`scripts/evidence/k153/pressure_mutants.py`, all killed by an aborted test binary or a source assertion)

drop the per-pass reset (spin), drop the fence check, drop the read unpin signal, drop the dcache
pin release signal, drop the commit signal, drop the fence signal, wake without the room filter,
do not raise the count before arming, drop the broadcast, notify before the decrement: 10 of 10
killed. Before this branch three of these (reset, read, dcache pin) survived the landed tests.

## Cost under pressure: 8 rounds, three trees per round, order rotated

Load: `scripts/evidence/k153/pressure_load.py` (4 writers, 1 MiB pwrite, 20 s) through
`scripts/evidence/k153/run_rounds.sh OUT 8 20 pressure TREE...`. Median [min..max]:

| Tree | p50 ms | p99 ms | max ms | CPU ms per MiB | MiB/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| poll | 1.4 [1.3..1.4] | 202 [141..211] | 556 [403..1129] | 3.8 [3.7..4.0] | 268 [208..333] |
| landed | 3.0 [2.8..4.1] | 102 [90..175] | 346 [231..560] | 4.6 [4.3..5.1] | 322 [193..371] |
| this branch | 3.1 [2.8..4.4] | 109 [88..152] | 307 [201..426] | 4.2 [3.9..4.3] | 333 [221..383] |

CPU per MiB against the poll, same round: landed median 1.20 (1.15 to 1.30), this branch 1.12
(1.00 to 1.14). CPU per MiB is stable (spread 2 to 5 percent), so that 8-point gap between landed
and this branch is real; p50 and throughput spreads are 15 to 19 percent, so p50 3.0 against 3.1 and
the throughput ordering are not claims. p50 is about twice the poll's for both wake versions, and
p99 is half the poll's. Every write under the wake waits for room; under the poll most pass at once
and a few sleep 100 ms. No write errors in any run.

Where the CPU goes (`perf record -g` on `efs-fuse`, 20 s, landed against the poll): `efs_dcache_pressure_ino`
14 percent of samples (the shard scan, 16 selections per pass) and `efs_rdcache_trim` 5 percent
(full scan per pressure entry), both near zero under the poll. Pressure entries per run: poll 1337,
landed 5278. This branch removes the 14 percent (pass stops at the first held stripe), keeps
`efs_rdcache_trim` at 5 percent, and still enters the slow path 3.5 times as often as the poll
(4685 entries): the pool stays full because room is taken the moment it appears.

## Without pressure: 5 rounds, same trees (`scripts/evidence/k153/plain_load.py`: 4 O_APPEND writers of 128 KiB, then 4 readers)

| Tree | append MiB/s | append CPU ms per MiB | read MiB/s | read CPU ms per MiB |
| --- | ---: | ---: | ---: | ---: |
| poll | 15.1 [11.6..15.8] | 4.5 | 2150 [1778..2636] | 2.1 |
| landed | 13.2 [11.5..14.7] | 4.6 | 2131 [1630..2772] | 2.1 |
| this branch | 14.5 [12.9..15.1] | 4.5 | 2528 [2072..3171] | 2.1 |

Spread of throughput is 6 to 18 percent, so no difference in throughput can be claimed in either
direction; CPU per MiB is the same to the first decimal. The lock cost of the landed unlock path is
below what this load can see. Append reaches only 15 MiB/s on this cluster for every tree.

## Checks

| Check | Result |
| --- | --- |
| `tests/sanitizer_check.sh tsan` (fstor007) | PASS, 70 run, 0 failed |
| `tests/sanitizer_check.sh asan` | PASS, 84 run, 0 failed |
| `make_test_summary.sh` (first run, before two stubs and the Makefile row) | 796 commands, 7 FAIL: five were missing stubs or the Makefile row (fixed), `test_concurrent_create_observer` is the known hash pin, `test_w159_apply_wait` passed alone on rerun (server timing under load) |
| the nine reran tests | all PASS except the known pin |
| `tests/test_pressure_*.py` on the Mac | PASS |

Not run: a full `make test-all` on the final head; RDMA; the live `gc_reclamation.py --drain-pressure`
gate; an unmount with a blocked writer; read-path cost with waiters present.

## Text the K153 row should carry when this lands

State: VERIFY. Cause: the admission pressure wait was a 100 ms sleep-poll (since `c327e6fc5`); the
landed fix (`14f98d351`) replaced it with a deadline-bounded wake but missed fence, commit, read
unpin and dcache pin release, spun without a per-pass reset test, woke every waiter on every
release, and registered every write. Fixed in `z6-k153-wake`: all of those, with `tests/test_pressure_signals.py`
and ten mutants. Cost: under sustained pressure p99 halves against the poll and throughput is not
lower; client CPU per MiB is 12 percent higher (median of 8 rounds, per-round ratio 1.00 to 1.14),
p50 about 3 ms against 1.4 ms. Open: `efs_rdcache_trim` scans every slot per pressure entry (5 percent
of samples), and the pool stays full under the wake, so most writes enter the slow path; unmount with
a blocked writer waits for its deadline as before; two appends sleeps remain in `append_retry_wait`
and `append_identity_begin`. Blocks alpha: no.

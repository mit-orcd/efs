# K153: the pressure wait wakes on every event that can end it, and costs less

Verdict: **PASS for the wake gaps (fence, commit, read unpin, dcache pin release, spin, missed reclaim after a pin release) with
tests and mutants; PARTIAL on cost: client CPU per MiB under pressure is 8 percent above the
poll (devel with the landed fix: 19 percent).** Row: [K153](../k/K153.md). Follows
[the landed-fix review](k153-landed-fix-review-20261122.md).

## Source and environment

- Branch `z7-k153-wake`, cut from devel `620c46c37`; the client code it builds on is the landed
  `14f98d351`. It carries the commits of the earlier review round (`z6b-k153-wake`, head
  `158dd3e3c`, cut from `f82e40dde`, not merged) plus the round-two commit named in the closing report.
  Trees measured: poll `8f2ac6540` (wave 111), landed `db57f04e5`, this branch at the head
  named in the tables below.
- Measurements: node9900 (Linux, 192 CPUs), 3-member loopback cluster over TCP, buffered I/O,
  private ports 17800 to 17802, `EFS_DCACHE_HARD_BYTES` and `EFS_DCACHE_DRAIN_BYTES` 32 MiB for
  the pressure load. The host is shared: `uptime` load 13 to 28 during the runs (kept per run).
- Sanitizers and gate: fstor007, `tests/sanitizer_check.sh` and `scripts/make_test_summary.sh`.
- Raw logs, not in Git: `~/efs-artifacts/z7-k153-20261122/` (shared home of node9900 and fstor007). Round 5 (re-measurement, zero budget, mutant repeats) on the merged
  head `89dde88a6`: `~/efs-artifacts/z5-k153-20261123/` (243 files, `SHA256SUMS`), run on node9900 alone
  after the coordinator's gate had ended.

## What changed

| Gap | Change |
| --- | --- |
| Fence: a writer whose stripes were all held slept to its deadline (30 s) and got EAGAIN | both fence latches (`inode_rpc.c`) signal pressure waiters; the admission loop returns EIO when fenced |
| Commit: `dcache_note_committed` made a bodyless entry metadata-idle without a signal | it signals every waiter (`efs_buf_pressure_progress`, `write.c`). A filter that woke only metadata-blocked waiters was tried and removed: a waiter judged "metadata fits" at the commit could lose that room to another thread afterwards, and no later event would be judged in its favour. Case (5c) reproduces it and failed on `9fac7e335` |
| Missed reclaim event (review round two): a body still pinned during the waiter's trim, unpinned between the trim and the wait, was never trimmed; the waiter slept to its deadline (`result=-35 elapsed_ms=2009` at a 2000 ms deadline) | `efs_rdcache_trim` and `efs_dcache_trim_metadata` run at the top of every pass, right after `efs_buf_pressure_reset()`; the trims after the wake are gone. A progress event after the reset is now either seen by that trim or latched. Test case (2b) failed on `158dd3e3c` and passes; mutant `drop loop-top trims` |
| Early-drain pass slept with room available (older than this branch): a candidate exists at the entry check, another thread drains it, the pass finds none, the first pass skipped its reserve and the reset cleared what the drain latched | the skipped reserve is made, armed, before the wait (`reserve_skipped`); case in `test_pressure_contention.py` and a mutant |
| Fence with room arriving together | the fence check runs first in the pass, before the trims and the reserve: fail closed (`-EIO`), case (2c) |
| Stall after a drain | `first_held` is cleared after a successful drain, so the cycle break cannot end a pass that made progress |
| Duplicate predicate | `efs_buf_reserve_request` calls `room_for_locked` |
| Spin and missing tests | `tests/test_pressure_signals.py`: no spin without a new event, fence wakes, read unpin and dcache pin release wake, wake by room, credit release judged after the decrement |
| Wake for any change | a capacity release wakes only a waiter whose request the freed room satisfies (`efs_buf_pressure_need`); unreserve now notifies after its decrement (it notified before) |
| Cost with no waiter | registration is lazy (only a write that must wait registers; before, every write took the pool mutex twice); a lock-free waiter count lets progress and stripe unlock skip the mutex when nobody waits |
| Pass cost | a pass stops when selection comes back to its first held stripe (before: up to 16 scans of all dcache shards for one held inode) |

Lock-free count, why no wake is lost: a waiter raises the count, then a full fence, then arms
(reset, reserve recheck, stripe trylock). A signaler changes its state, then a full fence, then
loads the count. Either the signaler sees the waiter and takes the pool mutex, or the waiter's
recheck sees the signaler's change (store-buffer pattern, fenced on both sides, so it holds on
arm64 as well as x86). Capacity events already run under `g_bp_mu` and are unchanged. TSan does
not report a missed wake. Evidence: the argument; the mutant `count not raised before arming`; and a
race test (`tests/test_pressure_signals.py` case 6b, 4M rounds after a rendezvous: the signaler does a
RELEASE store of a flag, as `efs_client_session_end` does, and signals; the waiter registers, re-arms,
checks the flag, else sleeps; a miss is a 50 ms stall, counted). On x86-64 (node9900) removing the
**signaler's** fence (`pressure_waiters`) is killed by that race in 5 of 6 runs (it is probabilistic) and
by the mutant run; the unmutated test passes every run. The **waiter's** fence (`begin`) cannot be killed on
x86-64: its `lock xadd` already orders it (mutant `drop waiter fence` survives there, as expected); it is
needed on ARM64 and POWER, where no test here runs it (the Mac is ARM64: the race test passes there, and the fence mutants were not run against it).
The waiter fence therefore rests on the argument. The trim and `efs_dcache_pressure_ino` lock `dcache_mu(s)`,
which is `&g_dcache.shard[...]`, the same mutex `efs_dcache_trim_metadata` takes.

The fence signals are exercised through the production functions: `tests/test_session_latch_tsan.py`
counts the signal from the spliced `efs_client_session_fence` (one per fencer) and `efs_client_session_end`.

Unmount: a blocked writer is joined by the FUSE loop before `efs_fuse_destroy` runs, and the fence
latch is set only by the shutdown's `efs_client_session_end`, after the loop. No signal reaches an
in-flight writer on unmount in any version; the bound is its own deadline, as with the poll. Not
timed live and not changed. "Sticky PUT error" matched no client symbol; the writeback runtime has
sticky error descriptions (`tests/test_wb_runtime.py`), but admission does not read them.

## Mutants (`scripts/evidence/k153/pressure_mutants.py`)

15 mutants: drop the per-pass reset (spin), the fence check, the read unpin signal, the dcache pin
release signal, the commit signal, the fence signal, the room filter, the count raise before arming, the
broadcast, notify before the decrement, the loop-top trims, the `first_held` clear after a drain
(`test_pressure_contention.py`), the pre-wait reserve of an early-drain pass (same test), the signaler fence, the waiter fence. On node9900 (x86-64, 13 runs of the script on `89dde88a6`, 4M race rounds) 13 of 15 are
killed in every run by an aborted test binary or a source assertion. The waiter fence survives in every run
(expected, above). **The signaler fence is killed in only 5 of the 13 runs** (it was 5 of 6 on the earlier
head on a loaded host): the 4M-round race is a probabilistic kill, not a reliable one, and the gate's 20000
rounds are weaker still. The fence rests on the written argument plus this partial evidence.
Before this branch three of these (reset, read, dcache pin) survived the landed tests. The commit and fence
signals are also held by source-text assertions; the fence latches are driven through the real functions
(above); `dcache_note_committed` itself is still covered only by the source assertion and case (5c) with the
pool function, not by a run of the function.

## Cost of the wake design (stated, not removed)

With K blocked writers, each commit of a cached entry wakes all K; each re-runs one pass: the two trims,
one reserve under `g_bp_mu`, and up to 16 stripe trylocks.

Every full progress event (`efs_buf_pressure_progress`: PUT window close, read-cache fill at `read.c`,
last read unpin, dcache pin release, commit, fence) marks every waiter changed. Each woken waiter then
runs the loop top: `efs_rdcache_trim` (a scan of all read-cache stripes), `efs_dcache_trim_metadata` (all
dcache shards), the reserve, and a drain pass. Each `efs_buf_free` inside a stripe lock walks the waiter
list under `g_bp_mu`: O(waiters) per freed body. A waiter blocked only on metadata could skip the
read-cache trim; that is not done, because it needs a test showing no lost wake (the filter above is the
cautionary case). This is the likeliest remaining source of the 8 percent CPU and of 4 times the poll's
slow-path entries; not isolated by a run.

## Known limits (no code change)

- A FUSE interrupt does not end the wait: a blocked writer leaves at its deadline (at most 800 ms without an
  RPC deadline), as with the poll.
- Case 6b in the gate is a smoke check (20000 rounds): it is unlikely to kill the dropped signaler-fence
  mutant. Only `pressure_mutants.py` (4M rounds, x86-64) can show that kill, and only in some runs (5 of 13); the gate row is 10 s (solo 0.25 s;
  0.7 to 1.5 s in 20 runs with 24 spinners on 8 cores of node9900, all 20 passing).
- Zero or tiny budget (devel `c60946b3f`, `buf_init` fits `g_hard`, `g_drain`, `g_read` to the cgroup limit and
  can set them to 0): `room_for_locked` is false for any request larger than `g_hard`, so
  `efs_buf_reserve_request` returns BUSY, never NOMEM. A writer then waits in the admission loop with no
  candidate; capacity releases never wake it (the room filter cannot be met) but progress events do, and the
  absolute deadline bounds it: it ends with `-EAGAIN` at the RPC deadline or after 800 ms, not a wait without
  an end. **Run on node9900** (`scripts/evidence/k153/cgroup_zero_shim.c`, `scripts/evidence/k153/zero_load.py`): a kernel limit that
  small (below 768 KiB at 128 KiB chunks) would OOM-kill efs-fuse, so an `LD_PRELOAD` shim answers the two
  opens of `buf_init` (`/proc/self/cgroup`, `/proc/self/mountinfo`) with ordinary files describing a cgroup-v2
  tree with `memory.max=500000`; the real fit code runs and printed "body allocations refused". One 1 MiB
  pwrite on this branch and on devel `c60946b3f` each ended with `EAGAIN` at 30.00 s, and efs-fuse used 0.0 CPU
  seconds (tick resolution), so it does not spin. The cgroup input is simulated, not a kernel limit. It does cost the whole deadline for a request that can never fit; failing
  fast with `-ENOMEM` when `bytes > g_hard` would be a follow-up, not done here.

## Cost under pressure: 8 rounds, three trees per round, order rotated (round 5, merged head)

Load: `scripts/evidence/k153/pressure_load.py` (4 writers, 1 MiB pwrite, 20 s) through
`scripts/evidence/k153/run_rounds.sh OUT 8 20 pressure TREE...` on node9900, started with the host idle
(no `make_test_summary` or `sanitizer_check` process; X5 was running a bisect on the hosts). Trees: poll
`8f2ac6540`, devel `c60946b3f` (carries the landed fix), this branch `89dde88a6` (devel merged). Median
[min..max] of 8 rounds:

| Tree | p50 ms | p99 ms | max ms | CPU ms per MiB | MiB/s | slow-path entries per run |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| poll | 1.3 [1.2..1.3] | 147 [133..201] | 432 [403..602] | 3.8 [3.6..3.9] | 333 [318..351] | 1273 [1204..1305] |
| devel (landed) | 2.9 [2.7..3.0] | 92 [83..101] | 242 [186..284] | 4.4 [4.3..4.6] | 359 [338..391] | 4938 [4458..5127] |
| this branch | 3.0 [2.9..3.1] | 98 [87..109] | 292 [239..360] | 4.1 [3.9..4.3] | 350 [343..375] | 5001 [4792..5296] |

CPU per MiB against the poll, same round: devel 1.19 (1.13 to 1.21), this branch 1.08 (1.02 to 1.12). The
earlier 9 percent (`5e56dbbcc`) and 12 percent (`158dd3e3c`) are inside the same band. This branch is about
0.3 ms per MiB cheaper than devel and its p99 is 35 percent below the poll's; devel's p99 is a little
lower than this branch's (92 against 98 ms), inside the round spread. **Load:** the one-minute load average
recorded at the start of each run was 3.0 to 7.4 (above 4 in 13 of the 24 runs: 4.3 to 7.4). Part of that is
the previous run's own 4 writers and 3 daemons; the rest, including X5's bisect, is not separable. On 192 CPUs
it is far from saturated, the per-round ratios stay in a narrow band, and the order was rotated, but
the rounds above 4 were not repeated. Slow-path entries (pressure log lines) are 4 times the poll's:
under the wake the pool is full whenever a writer looks, so almost every write takes the slow path, and each
pass runs the two trees at its top. Throughput spread is too wide for any throughput claim. No write errors.

## Without pressure: 5 rounds, same trees (`scripts/evidence/k153/plain_load.py`: 4 O_APPEND writers of 128 KiB, then 4 readers)

Round 5, 5 rounds, median [min..max] (maximum load at a run start 4.6 to 10.0, the previous
run's writers included):

| Tree | append MiB/s | append CPU ms per MiB | read CPU ms per MiB |
| --- | ---: | ---: | ---: |
| poll | 14.9 [14.5..15.8] | 4.49 [4.42..4.55] | 2.23 [2.14..2.29] |
| devel | 15.6 [15.4..15.9] | 4.55 [4.46..4.56] | 2.27 [2.23..2.29] |
| this branch | 15.7 [15.6..16.0] | 4.48 [4.34..4.61] | 2.21 [2.19..2.22] |

No throughput difference is claimed; CPU per MiB is the same across trees.

## Checks on the final head (fstor007, full tree incl. docs; raw logs `~/efs-artifacts/z7-k153-20261122/r3/`)

| Check | Result |
| --- | --- |
| `scripts/make_test_summary.sh`, 8 jobs | 815 commands, **1 FAIL**, 3 NOTRUN (host limits), 1039 s. The FAIL is `tests/test_u4_wait_queue.py`: "new raw directory outside repository required". The gate's TMPDIR is under the repo root (`/tmp/efs-z7-gate/tmp/case-N`), which the u4 witness refuses. It failed the same way in the previous round's gate on this host; with `TMPDIR=/tmp/z7flake` it passes 10 of 10. A harness/placement issue of that test (the u4 owner's), not a timing flake and not K153 |
| 10 runs each, started 4 min into the gate, alone in their own TMPDIR | `test_u4_wait_queue` 0 failures of 10; `test_k122_same_chunk` 0 of 10; `test_k122_same_chunk 4k-disjoint` 0 of 10. The previous round's K122 failures (one call 1.33 s against a 1.00 s bound) did not recur in the gate or in these 30 runs |
| `tests/sanitizer_check.sh tsan` | PASS, 70 run, 0 failed |
| `tests/sanitizer_check.sh asan` | PASS, 84 run, 0 failed |
| mutants on node9900 (x86-64) | 13 of 15 killed in 13 of 13 runs on `89dde88a6`; signaler fence killed in 5 of 13 (probabilistic); waiter fence survives (expected) |
| `tests/test_pressure_*.py`, `test_session_latch_tsan.py` on the Mac | PASS |

Pre-merge head `7aaffe20b` (round 4, fstor007 and node9900): gate 815 commands, 0 FAIL, 3 NOTRUN (host
limits), 956 s; ASan 84 run, 0 failed; TSan 70 run, **1 failed: `pump_logging`** (an assertion on server log
text at `test_pump_logging.py:45`, outside the pressure code; not rerun and not compared with devel, so
"unrelated" is a reading, not a result). The table above is the earlier round's. The merged head
`89dde88a6` was gated by the coordinator (wave 117, 834 commands): per the coordinator nothing of K153
failed, the failures are K156 and K161 tests; I did not read that log. TSan and ASan on `89dde88a6` are the
coordinator's and were not run here.

Not run: a full `make test-all` on the final head; RDMA; the live `gc_reclamation.py --drain-pressure`
gate; an unmount with a blocked writer; read-path cost with waiters present.

## Text the K153 row should carry when this lands

State: VERIFY. Cause: the admission pressure wait was a 100 ms sleep-poll (since `c327e6fc5`); the
landed fix (`14f98d351`) replaced it with a deadline-bounded wake but missed fence, commit, read
unpin and dcache pin release, spun without a per-pass reset test, woke every waiter on every
release, and registered every write. Fixed in `z7-k153-wake`: all of those, with `tests/test_pressure_signals.py`
and 15 mutants (13 always killed on x86-64, signaler fence 5 of 13 runs, waiter fence expected to survive). Cost: under sustained pressure p99 is a third lower than the poll and throughput cannot be told apart;
client CPU per MiB is 8 percent higher (median of 8 rounds on `89dde88a6`, per-round ratio 1.02 to 1.12; devel 19 percent),
p50 about 3 ms against 1.3 ms. Zero budget: the writer ends at its deadline with EAGAIN and uses no CPU (simulated cgroup input). Open: `efs_rdcache_trim` scans every slot per pressure entry (5 percent
of samples), and the pool stays full under the wake, so most writes enter the slow path; unmount with
a blocked writer waits for its deadline as before; two appends sleeps remain in `append_retry_wait`
and `append_identity_begin`. Blocks alpha: no.

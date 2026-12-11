# K333: a write() that fits no longer queues behind the admission head

**Verdict: VERIFY** (not merged). One of the asked checks holds only in a narrower form: [sleeps with room free](#mounted-before-and-after) are 0 counted with the head's room set aside, not counted by the request alone. Item: [K333](../k/K333.md). Found by [K261's step 1](k261-ticket-check-design-20261211.md#step-1-what-16-writers-on-one-mount-wait-for). Base: devel `9528c087e`; fix: `20bb9caa5`.

**In POSIX terms:** 16 threads each `write()` 1 GiB into their own file on one mount. Before: almost every `write()` waited for its turn in the client's buffer-pool queue while the pool was nearly empty. No call failed and no byte was wrong; it was only slow.

## Why the first writer sleeps (trace, devel)

One `w16big` run with `scripts/evidence/k333/trace_probe.py` (`bufpool.c` line numbers are devel's):

1. **The queue forms once, from a real shortage.** At the start the writers fill the pool: 231.6 MiB live and 22.3 MiB reserved of 256 MiB, so a 5 MiB request does not fit (`room_for_locked()`, lines 51-56). `write()` is refused (`src/client/efs_fuse/write.c:73`, again at `:108`) and queues (`:131`). The first sleeps are all for lack of room.
2. **It never empties again.** Formed 1 time, emptied 0 times, non-empty for 69.9 s of the 70.3 s run.
3. **What keeps it is the head rule** (`efs_buf_reserve_request()`, lines 445-447: `(!head || head == t_pressure_waiter) && room_for_locked(...)`). Of 32,278 first refusals of a `write()`, 32,267 came only from someone else being the head, with room for the request *beside* the head's. 2 fitted alone only, 7 and 2 had no room.
4. **Sleeps:** 1,458,756 while the request fitted beside the head's, 2 while it fitted alone only, 147 with no room.

So it is a convoy: a `write()` that returns joins the back of a queue that is never empty, and gets in only when it is the head and the head gets round to asking.

## The fix

`admissible_locked()` in `src/client/bufpool.c`, used by the reservation and by both wake paths:

- The **head** reserves when its request fits, as before.
- **Anyone else** (queued or not) reserves when its request **and the head's together** fit, in both budgets (bytes of `g_hard`, and the 8 MiB metadata budget). So passing the head never makes it short: its shortfall is 0 before and after. The code asserts this.
- A **short head** therefore keeps everyone out, exactly as before: under a truly full pool the order is unchanged.
- **Wake:** freed room wakes every waiter that may now reserve; a head that leaves wakes the next head and everyone who fits beside it in the same step.
- A reservation that passed the head renews nobody's wait (only the head's own reservation does, as before).

Unchanged: `scratch_room_locked()` and `BUF_PARITY_RESERVE`; a request larger than the budget; both ends of a wait (`efs_buf_pressure_wait()`, `efs_buf_pressure_overdue()`) and so every errno of K170 and K172; no prefetch while someone is queued.

**Why K171's renewals still end.** Waits are renewed by a body's first acknowledged upload and by its return. That ended because a queued head let nothing new in. Now new bodies get in only while the head fits, and only into room beside the head's: if the store gives no room back, they stop when the pool is full less the head's request. If it does give room back, that is the progress D64 renews on.

## Cells

In `tests/test_k171_buffer_admission.py` (the real pool, a stopped clock). The older cells, all of a truly full pool, pass unchanged.

| Cell | Asserts | On devel's `bufpool.c` |
|---|---|---|
| `beside_a_head_that_fits_nobody_sleeps` | 16 writers behind a head that is busy elsewhere: 0 sleeps; one that fits alone but not beside the head waits | fails (a writer sleeps) |
| `small_ones_never_take_the_heads_room` | small writes get exactly the 8 MiB beside a 24 MiB head, renew nobody, and the head then reserves; a short head reserves after exactly 22 frees with every small request refused meanwhile | fails (0 pass) |
| `freed_room_wakes_every_waiter_that_fits` | one release admits two waiters while the head has not run | hangs |
| `a_head_that_leaves_wakes_every_waiter_that_fits` | a head that gives up frees no byte; the two behind the next head are admitted | hangs |
| `the_heads_metadata_is_kept_too` | the head's metadata claim is kept; a full metadata budget refuses with the data pool empty | fails (nobody passes) |

Mutations of the fix, each caught: no "beside" test and no metadata term (the new assert), no wake of followers when a head leaves and head-only capacity wake (hang), a bypass that renews (`moved_ms` assert). TSan and ASan clean on the unit.

## Mounted: before and after

`fcstor004`, four members on one host, RDMA, `--writers 8`, one mount, 1 MiB `write()` calls, `fsync()`, every file compared through a fresh mount (0 wrong files in all eight runs, 0 member refusals). Both builds carry the same probes (K261's and the trace), so compare within this table only. Alternating devel and fix, two rounds; shared host, load 1 to 11.

| | 16 writers x 1 GiB, devel | fix | 4 writers x 1 GiB, devel | fix |
|---|---|---|---|---|
| MB/s, round 1 | 237 | **394** | 442 | **522** |
| MB/s, round 2 | 200 | **505** | 409 | **536** |
| Sleeps while the request fitted beside the head's | 1,463,137 / 1,613,546 | **0 / 0** | 4,728 / 6,762 | **0 / 0** |
| Sleeps while it fitted alone only (it must wait: the head's room) | 0 / 4 | 28,280 / 5,992 | 67 / 64 | 1,540 / 1,847 |
| Sleeps with no room | 174 / 489 | 3,247 / 849 | 801 / 1,111 | 2,378 / 1,431 |
| Chunk uploads in flight, mean | 9.7 / 8.9 | 61 / 62 | 42 / 39 | 54 / 53 |
| Pool held, MiB of 256 (sampled at sleeps) | 7.1 / 7.2 | 248 / 248 | 143 / 116 | 256 / 253 |
| Group 2's leader (node); load | 2; 1.3 / 3; 11.4 | 3; 6.1 / 4; 6.0 | 3; 7.8 / 3; 8.1 | 4; 11.1 / 4; 10.4 |

Node 1, the mount's member, led group 0 in all eight runs and never group 2.

16 writers are 1.7 to 2.5 times as fast, and 6% to 25% behind 4 writers instead of half their speed. 4 writers gain 18% to 31%. The two rounds of the fix differ widely at 16 writers (394, 505) on a shared host.

K261's count, "slept although the request alone had room" (99.7%), is the "beside" and "alone only" rows together: with the fix what remains of it is waiting for room that is kept for the head, by design. **So by K261's count the fix still sleeps with room free** (28,280 and 5,992 times at 16 writers, most of its remaining sleeps); the count is 0 only with the head's request set aside, which "never raise the head's shortfall" requires.

**What limits now:** the pool is full, and 61 to 62 uploads are in flight from a pool of 64 upload threads. A chunk's ticket admission takes 16 and 9 ms (devel 2.8 and 3.5 ms).

## Extra fragment PUTs ([K332](../k/K332.md)) counted again

Chunks uploaded twice because a pressure drain sent them half-written, same runs:

| Run | devel, second uploads | fix | chunks uploaded, devel | fix (the data has 131,072 / 32,768) |
|---|---|---|---|---|
| 16 writers | 16,163 / 16,172 | **165 / 90** | 147,235 / 147,244 | 131,237 / 131,162 |
| 4 writers | 257 / 401 | **2 / 3** | 33,025 / 33,169 | 32,770 / 32,771 |

So the convoy caused nearly all of them. What is left is 0.1% or less. Nothing was designed for K332.

## Gates

amd, `make -i test`, head `20bb9caa5` against devel `9528c087e` one after the other (load 1 to 5; K208's gates share the host). Three ignored errors on both, and two more on the head, each then repeated:

| Test | In the full run | Repeated 10 times each, alternating (load 2 to 6) |
|---|---|---|
| `test_k102_removed_inode_flush.py` | line 111 (`report-sync-fail` in the log) | head 3 failed, devel 2 failed, all at line 111: with the full run 4 of 11 against 2 of 11, too few to tell apart (it writes through this admission path). Already recorded as intermittent on devel ([K102](../k/K102.md), wave 358) |
| `test_write_privileges.py` | one of its mutants ran past its 10 s | head 0 failed, devel 0 failed |

TSan and ASan of the admission unit pass on amd (gcc) and the Mac (clang). The Python tests that compile slices of `bufpool.c` pass on the Mac. `tests/test_k171_cap_removed.py slow` (K172's mounted gate) passes on head and devel. `make docs-check` passes.

The gates ran against devel `9528c087e`. Devel has since moved to wave 412, with source changes in `delegation.c`, `efsd.c` and `raft_host.c`; a trial merge is clean, and the merged tree has not been tested.

## Limits

- A waiter that fits beside the head but reaches its expiry is still refused, as on devel: `efs_buf_pressure_wait()` checks the expiry before the wake. No cell covers it.
- Not run: the rest of `make test-long`, RDMA across hosts, a TCP mounted run, `ior`.

## Reproduce

- Unit: `python3 tests/test_k171_buffer_admission.py`; red on devel with `EFS_BUFPOOL_SOURCE=<devel's src/client/bufpool.c>` (put `buf_memory_limit.h` beside it). `EFS_TEST_TSAN=1`, `EFS_TEST_SANITIZE=1` for the sanitizers.
- Mounted: two `git archive` exports (devel, head), each patched with `scripts/evidence/k261/status_probe.py TREE` and then `scripts/evidence/k333/trace_probe.py TREE`, built with `make efsd efs-fuse efs-mgmt`. Then, alternating, `K261_WRITERS=8 EFS_STORE_ROOT=<dir> TMPDIR=<dir> K261_ROOTS=<4 dirs on 4 disks> EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 K261_HOST=<ip> python3 scripts/evidence/k261/status_run.py TREE base w16big` (and `w4big`). The `K333 sum` and `K332` lines carry the counts.
- Binaries: devel `efsd` `e056f5ff3ea4`, `efs-fuse` `d61fcc8ecdd1`; head `efsd` `f50fbbdd9de5`, `efs-fuse` `cc905caac90d`. Run directories on `fcstor004` (stores on `/data1/05..08`) and `amd`, removed after the runs.

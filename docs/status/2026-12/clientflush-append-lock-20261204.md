# clientflush piece 3: the append lock is shared by unrelated files: measured gap and red test (Dec 4)

**Purpose.** This page covers clientflush piece 3. The question is whether `fsync()` of a file waits for an unrelated file's flush only because the two inodes share one of the 64 append-lock slots. The coordinator ruled: no fix yet; measure first, then write a red counting test.

**Verdict.**
- Measurement: the gap is not small. It is **76 ms** at the median over all pick sets, on fsync(B) of 101 ms in another slot. It holds in each of 3 pick sets (69, 79, 81 ms).
- Test: **red on devel**, 8 of 8 waits. It is green on a sketch of the per-inode design, and tsan and asan are clean.
- No fix is written. The coordinator rules on a go.

## The wait, in POSIX terms
`fsync(fd_B)` and `close(fd_B)` hold `append_mu(B)` across B's PUTs and its REPORT. That is one of 64 `efs_qlock`s picked by `efs_ino_lock_slot(ino, 64)`.

When an unrelated file A's inode falls in the same slot, `fsync(B)` blocks while another thread's `fsync(A)` flushes and reports A. It then returns 0, later. It returns -1 EIO only if the lock wait gives up (K171).

No byte of A is shared with B. Two given files collide with chance 1/64. Among k files flushed at once, at least two collide with chance 9 % (k=4), 37 % (k=8) and 87 % (k=16).

`fuse_fsync_run` holds the lock for the flush and the REPORT only. The COMMIT (`efs_client_data_commit`) runs after the release, so `fsync(A)` can return after `fsync(B)`.

Two other client tables use the same hash with 64 slots, so the same pair collides there too:
- `g_wb_ino_mu` (writeback) is taken only for unaligned writes. The driver writes whole chunks.
- `g_open_edge_mu` is taken by open, release and flock, not by fsync.

A fourth user of the same hash is on the members: `inode_gc_locks` in `src/server/store.c`.
- It is a `pthread_rwlock_t` of 4096 slots, keyed with the export id (1) mixed in.
- A fragment PUT takes it shared (`rdlock`); only GC takes it exclusively. So two files' PUTs never queue on it.

So on this path the gap is the append lock's.

## Measurement
**Source.** devel `87874f290`. There is no `src/` or `include/` change from it to `dd81b1bff`.
- Tree: `git archive 87874f290`, built on nuc (efsd and efs-fuse "built 2026-12-04T14:11:00Z on nuc").
- Driver: `scripts/evidence/clientflush/fsync_slot_pair.py`, commits `8bf469dbd` (first form) and `294f9fed2` (B-alone floor, `--sets`, `--a-chunks`).

**Environment.**
- Host: nuc (8 CPUs, 30 GiB).
- Cluster: three members of this tree over TCP, both Raft groups led by node 1, quota 4G per member, one mount on node 1.
- Settings: no `EFS_*` variables except `EFS_TRANSPORT=tcp`, so the client cache has its defaults (`EFS_DCACHE_HARD_BYTES` 256 MiB, `EFS_DCACHE_DRAIN_BYTES` and `EFS_DCACHE_READ_BYTES` 64 MiB, fitted to memory). Buffered I/O, chunk size 128 KiB.
- `uptime` before the runs: load 0.06 (r13) and 0.03 (r14). No `make`, `efsd` or `efs-fuse` of this user was running.

**Workload.**
- 400 files are created, and `st_ino` (the EFS inode) gives each file's slot. The script's slot function is asserted equal to the C one.
- Per pick set: A, B_same (A's slot) and B_diff (another slot), all in one metadata shard.
- Per round and set:
  - B is rewritten with 3 whole chunks and A with 64 (8 MiB).
  - A thread calls `fsync(A)`. 20 ms after that thread's start stamp, the main thread calls `fsync(B)`.
  - In `alone_*` rounds, B is rewritten and fsync()ed with no A.
- 20 rounds, and the case order alternates per round.

**Commands** (run directory under `$HOME/efs-clientflush`, in `screen`):
```
TMPDIR=<run dir> python3 scripts/evidence/clientflush/fsync_slot_pair.py 20
TMPDIR=<run dir> python3 scripts/evidence/clientflush/fsync_slot_pair.py 20 --sets=3
TMPDIR=<run dir> python3 scripts/evidence/clientflush/fsync_slot_pair.py 5 --a-chunks=512 --keep
```

**Results**, `fsync(B)` median in ms over 20 rounds:

| run | same slot | other slot | gap | B alone (same / other file) | A's fsync median |
|---|---|---|---|---|---|
| r13, 1 set | 191.1 | 99.9 | 91.2 | not run | 211 |
| r14 set 0 | 181.8 | 102.9 | 78.9 | 50.6 / 36.8 | |
| r14 set 1 | 175.0 | 94.0 | 81.1 | 46.8 / 43.7 | |
| r14 set 2 | 175.5 | 106.1 | 69.5 | 52.3 / 51.1 | |
| r14, all 60 | 177.3 | 101.0 | 76.3 | 49.9 / 43.7 | |

- **r13:** the same-slot and other-slot distributions barely overlap. Same slot ranged 144.9–498.1 ms, other slot 83.5–148.5 ms.
- **The other-slot case includes the shared rest:** with A running, B's fsync takes about 101 ms against about 45 ms alone. Only the 76 ms above that is the slot.
- **Large A (r14, 512 chunks, 5 rounds) does not hold the lock longer.** Most of A's 64 MiB is drained by pressure during the `pwrite()`, so its `fsync()` flush stays at about 180 ms.
  - No `append-wait` line (printed after 1 s) appears.
  - In 2 same-slot rounds, the mount's `fsync-split` line for B has the same millisecond as A's. B's flush ended when A's released: the queue order.
  - The gap was 139 ms in that run (159 vs 20 ms).

**Raw logs:**

| run | files | SHA256SUMS hash |
|---|---|---|
| `nuc:$HOME/efs-artifacts/clientflush-20261204-r13` | `pre.txt`, `out.log`, `r13.sh` | `95c6629d80eb0ae70f7d38f552e9cf9155d449429d011300548f16bbcc90817c` |
| `-r14` | `sets3.log`, `big.log`, `big-mount.log`, `big-result.json` | `1aaee2cae780bda9a3e1874bb5387ddb9a7d059a87dea5a4a45faad13a019d40` |

The kept work tree of the large-A run was removed with `edelete` after the copy.

## Red counting test
`tests/test_append_lock_per_inode.py` is a sliced harness.
- **What is compiled:** the real `progress.c` (`efs_qlock`) and append.c's lock section, from `#define APPEND_MU_N` to `/* Close:`.
- **Stubs:** only the clock, a per-thread deadline (atomics) and `efs_buf_pressure_unlock` → `efs_qlock_unlock`.
- **Surface used:** only what both designs keep, `append_lock(ino, op)` and `efs_buf_pressure_unlock(append_mu(ino))`.

**Case 1, another inode.** A thread holds `append_lock(a)`, and the main thread calls `append_lock(b)` under a 30 ms deadline.
- b ≠ a, and `efs_ino_lock_slot` is equal modulo 65536, so b shares a's slot in any power-of-two table up to 65536.
- It runs over 8 pairs from 8 slots.
- devel: **8/8 wait** (BUSY at the deadline). Required: 0/8.

**Case 2, the same inode.** The same with b = a. Required and devel: 8/8 BUSY.

**Not wired.** The test is listed in `tests/test_make_test_recipe.py` `NOT_WIRED` until the fix, with no `budgets.tsv` row: it is red on devel.

**Design check.** `scripts/evidence/clientflush/append_lock_designs.py` hands the test a temporary module copy through `EFS_FUSE_SOURCE`.

| module | result | why |
|---|---|---|
| devel | FAIL, 8/8 | |
| per-inode table sketch | PASS, 0/8 and 8/8 | entries keyed by inode in 64 buckets, `takers` count, no sweep |
| `APPEND_MU_N 4096` | FAIL, 8/8 | a larger table is not a fix |
| no exclusion | FAIL | killed by the qlock's ownership `require` (abort), not by the case 2 count |

Results on nuc, from the plain, `EFS_TEST_TSAN=1` and `EFS_TEST_SANITIZE=1` runs: 4 of 4 as expected each time, `tsan_warnings=0`. Archive: `nuc:$HOME/efs-artifacts/clientflush-20261204-r15/out.log` (SHA256SUMS `579e3d6414de127e044eb50e1167a0a9130dc285da2b39b0a0e94fa851b1ee58`).

**Reproduce:**
```
python3 tests/test_append_lock_per_inode.py
EFS_TEST_TSAN=1 python3 scripts/evidence/clientflush/append_lock_designs.py
```

## Limits
- **A fix's release could need another stub.** If the release path gains a taker share in `bufpool.c`'s `efs_buf_pressure_unlock`, the test's stub of it must follow.
- **`tests/test_append_lock_attribution.py` case `collision` asserts the devel behaviour:** BUSY for another inode in the slot. That case must change with the fix.
- **The gain applies only to colliding pairs.** About 76 ms per colliding `fsync()` at 8 MiB per A; it grows with the time A holds the lock.
- **No direct `append-wait` proof.** A's hold stayed under 1 s in every run.

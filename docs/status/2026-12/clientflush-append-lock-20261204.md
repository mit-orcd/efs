# clientflush piece 3: the append lock is per inode (Dec 4)

**Purpose.** This page covers clientflush piece 3: `fsync()` of a file waited for an unrelated file's flush only because the two inodes shared one of the 64 append-lock slots. The coordinator ruled: measure, write a red test, then GO for the fix with one design condition (no sweep: a share per taker, the entry freed at the last share).

**Verdict: PASS (fix on `claude/client-flush-p3`).**
- Measurement on devel: a gap of **76 ms** at the median over all pick sets, on fsync(B) of 101 ms in another slot.
- Fix: one lock per inode. With it, on a quiet nuc, the same-slot median is **101.7 ms** against **108.1 ms** in another slot (other-slot range 57–162 ms): the slot no longer costs anything measurable.
- Test: `tests/test_append_lock_per_inode.py`, red on devel (8 of 8 waits, the first form at `02d70cad0`), green on the fix and wired into `make test`; tsan and asan entries pass.

## The wait, in POSIX terms (before the fix, devel)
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

## The fix
**Source:** `src/client/efs_fuse/append.c`, `append.h`, and line 367 of `src/client/efs_fuse/write.c` (`fuse_append_prepared`), commit `e6575f278`. `src/client/README.md` changed one phrase ("append stripe" → "append lock").

**The entry.** `struct append_ent { ino, shares, struct efs_qlock q, next }`, in 64 buckets by `efs_ino_lock_slot(ino, 64)`, each with a mutex (a leaf lock) and a list head. `append_lock_entries()` counts live entries.
- `append_lock(ino, op)`, `append_lock_flush(ino)` and `append_lock_try(ino, op, watch)` find or create the entry and raise `shares` under the bucket mutex, then take `q`.
- A take that gives up (BUSY at the deadline, or a refused trylock) drops its share in the same call.
- `append_unlock(ino)` releases `q` through `efs_buf_pressure_unlock` and then drops the share. At zero the entry is unlinked, its mutex destroyed and freed, under the bucket mutex.
- No sweep: an entry lives exactly while a taker holds or waits for it.
- The 11 release lines became `append_unlock(ino)`: 10 in `append.c`, one in `write.c`.
- No memory: `EFS_ERR_NOMEM` from the take. Every caller already treats a non-OK take as "not held" (checked by reading each of the 10 take sites).

**`append_lock_try` has a third argument, `watch`.** The pressure flush registers its watch on the entry's qlock before the trylock; only `append.c` can name that address now. The coordinator's form `(ino, op)` had no way to pass it; idle publication passes 0.

**`append_mu(ino)` is kept.** It returns the held entry's qlock and aborts when there is none. No production caller uses it; `tests/test_append_lock_attribution.py` reads the holder's attribution through it.

**Two at once** (`append.h`): a thread that holds one inode's lock takes another only with `append_lock_try` (pressure, idle), never by waiting. Case 3 of the test takes a bucket neighbour by trylock while holding and checks another thread is refused both.

## The pressure watch (`stripes[16]` in bufpool.c), by reading
The watch list stores qlock addresses. With entries freed, an address can be reused by a later inode's entry.
- `fuse_pressure_flush` raises its share, then registers the watch on `&e->q`, then trylocks. While it registers, its own share keeps `e` alive.
- `efs_qlock_trylock` refuses when `q` is held or a waiter is queued on it (`l->held || l->head`).
- **Held:** the holder's share keeps `e` alive until its `append_unlock`. That runs `efs_buf_pressure_unlock(&e->q)` first, which clears every watch slot equal to `&e->q` and wakes the watchers under `g_bp_mu`; only then does it drop the share and possibly free `e`. The wake comes before the address can be reused.
- **Queued, not held** (between a release and the waiter's take): if that waiter takes `q`, its own release wakes the watcher as above. If it gives up instead (BUSY at its deadline), no release of `q` follows, so the watcher gets no wake from this lock. On devel that case gave no wake either (nobody released the static stripe). The waiter drops its share, so `e` can be freed and the watch slot keeps a dead address. If a later entry reuses that address, its release wakes the watcher: a spurious wake and one more pass, never a lost one.
- If the trylock succeeds, `append_take` clears its own watch.
- So no lost-wake order is added; a reused address costs at most a spurious pass.
- There is no harness case for this against the real bufpool: the per-inode test stubs `efs_buf_pressure_watch` as a no-op. Shown by reading only.

## Tests
`tests/test_append_lock_per_inode.py` (sliced: real `progress.c` and append.c's lock section, from `#define APPEND_MU_N` to `/* Close:`; stubs for the clock, a per-thread deadline and `efs_buf_pressure_unlock`/`_watch`).
- Case 1, another inode of the same bucket (equal `efs_ino_lock_slot` modulo 65536): 0 of 8 wait. devel: 8 of 8.
- Case 2, the same inode: 8 of 8 BUSY.
- Case 3, two at once by trylock.
- Case 4, 4 threads × 400 takes of 3 inodes of one bucket (bounded, unbounded and trylock with and without a watch), each checking it is alone in its inode's section.
- After every case `append_lock_entries() == 0`.
- Wired: Makefile line after `test_append_lock_attribution`; removed from `NOT_WIRED`; `budgets.tsv` row 0.45 s (provisional: 8 copies at once × 3 on nuc at load 0.76, slowest copy 0.335 s, × 1.25; a first series at load 10.4 gave 0.535 s and is not used).
- Sanitizer entries: tsan and asan `append_lock_per_inode`. `tests/sanitizer_run.py` EXPECTED: asan 126, tsan 111 (devel 125/110).

Other test changes:
- `tests/test_append_lock_attribution.py`: the `collision` case (BUSY for another inode in the slot) is replaced by `same-inode` (BUSY, `append-wait-timeout ... holder_op=holder`) and `bucket-neighbour` (rc 0, no wait).
- `tests/test_inode_lock_stripes.py`: 256 same-shard inodes are all held at once, the same inode is refused, entries return to 0.
- 15 sliced harnesses that stub `append_mu` got macros for the new calls (`append_take`, `append_lock_flush`, `append_lock_try`, `append_unlock`).
- Evidence scripts with append.c texts: `scripts/evidence/k171/pool_mutants.py` (9 texts), `scripts/evidence/k129/mutants.py` (1), `scripts/evidence/enomem-branches/run.py` (macros; already broken on devel, unchanged in that).
- `scripts/evidence/clientflush/append_lock_designs.py` was removed: it compared design sketches against the red test and is obsolete with the fix (its nuc run stays recorded below).

**Piece 2 review follow-up (tests only, `e9da9a60e`).** `tests/test_put_window_interface.c` case `test_reader_range` calls the reader with a chunk size and a byte range, as `read.c` does. A window of a chunk in the range opened after the reader began keeps it waiting to its own bound (BUSY at its 80 ms deadline, after the entry window closed). Windows of chunks outside the range neither hold it (0 at once) nor keep it after the in-range window closes. PASS on the Mac and on nuc plain, tsan and asan (`r26-pwi`). Two mutants of `put_window.c` (the range ignored; later windows not counted as open) abort it. The "does not renew its bound" half is not pinned: a reader has no wait scope, so its bound is fixed, and neither mutant renews it.

**Mutants**, `scripts/evidence/clientflush/append_lock_mutants.py` (each applied to a copy of the module through `EFS_FUSE_SOURCE`, then the per-inode test):

| mutant | result |
|---|---|
| key back to the bucket (the lookup ignores the inode) | killed: case 1, 8 of 8 waits |
| share not raised on a find | killed: the program aborts (rc -6) after an `append-wait-timeout ... holder_ino=<same> holder_op=holder` line in case 2 (same inode) |
| share kept on the refused / BUSY exit | killed: `append_lock_entries() == 0` after case 2 (same inode) |
| share kept on release | killed: `append_lock_entries() == 0` after case 1 |

4 of 4 killed on nuc, plain and under asan (`EFS_TEST_SANITIZE=1`).

## Results
**Tree.** `claude/client-flush-p3` at `04b417b20` (piece 3 `e6575f278` merged with devel `29ee9ea0d`), built on nuc. No `.c` or `.h` differs at the final head (`git diff --stat 04b417b20 HEAD -- src include`: only `src/client/README.md` and `src/client/efs_fuse/README.md`, catalogue counts); later commits change tests, evidence scripts, `budgets.tsv` and documents (and merge devel `548a6eaaa`, documents only).

**Acceptance: PASS.** `fsync_slot_pair.py 20 --sets=3`, same workload and environment as the measurement above. `fsync(B)` median in ms over 20 rounds:

| run | set | same slot (min–max) | other slot (min–max) | gap | B alone (same / other file) |
|---|---|---|---|---|---|
| r27, quiet | 0 | 110.7 (86–222) | 101.3 (57–162) | +9.4 | 52.8 / 41.1 |
| | 1 | 101.4 (81–135) | 108.1 (68–144) | -6.8 | 48.9 / 43.6 |
| | 2 | 96.5 (81–127) | 109.9 (80–138) | -13.4 | 50.9 / 54.7 |
| | all 60 | **101.7** (81–222) | **108.1** (57–162) | **-6.5** | 51.2 / 46.8 |
| r23, **disturbed** (load 10.4 at start, after the budget run) | all 60 | 119.9 (72–456) | 133.7 (70–365) | -13.8 | 58.8 / 55.6 |

- r27: before it, `uptime` load 0.92 (1 min), 5.13 (5 min, the runs before it); `pgrep -u $USER -af 'make|efsd|efs-fuse|python3'` empty. A's fsync median 206 ms.
- r23's per-set gaps (-1.3, -0.6, -43.3 ms) are noise of a loaded host; r27 reads them: the gap scatters around zero in both directions.
- Before the fix (r14): 177.3 against 101.0, gap +76.3.

**Units on nuc** (`r21-p3m`): `make all`, `efsd`, `test-bins` rc 0.
- `make -i test`: 5 failures, all also failing on a devel `29ee9ea0d` tree on nuc (server and meta harness texts, none in the client): `test_k161_retained_create_parent`, `test_append_cohort`, `test_forward_once`, `test_append_prepare_batch`, `test_publication_persistence`.
- `test_append_*`, `test_k171_*`, `test_pressure_*`, `test_write_budget`, `test_k170_open_flush`, `test_k170_drain_scratch`, `test_k191_one_file`, `test_inode_lock_stripes`, `test_sanitizer_run`, `test_put_window_chunk`: all rc 0 except the devel failures above, `test_append_extent` (fails on devel too) and `test_k171_cap_removed` (run without its required argument).
- `gen_settings --check` rc 0; `test_make_test_recipe` rc 0 on the Mac after the budget row.
- tsan (`append_lock_per_inode k170_drain_scratch k170_open_flush k171_append_handoff k171_append_identity k191_one_file k171_reclaim_count k171_report_wait`): all PASS, EXPECTED 111 checked. asan (the same plus `inode_lock_stripes append_cohort`): all PASS but `append_cohort`, which fails on devel (it does not compile: a server symbol).
- `scripts/evidence/k171/pool_mutants.py`: its full run stops on devel already ('PUT: a BUSY third member never ends it': the pattern is found twice in devel's `write.c`; 'append: a running publication is not waited for' matches nothing on devel). Its 35 mutants on `append.c` and `efs_fuse/write.c` (all but the stale one) run alone on the Mac: 35 of 35 killed, after one text followed `append_lock`'s new form (`190a53fa1`).
- `scripts/evidence/k129/mutants.py` rebuilds a mounted tree per mutant; only its changed text (`holder-query-under-lock`) was applied alone on the Mac: `test_append_reserve_budget` fails with an assertion (killed), and passes restored.

**The head** (`r28-head`, `git archive` of the head before this page's last edit, same `src/`): `make all`, `make tests/test_put_window_interface` (the Makefile rule) and the binary rc 0; `test_make_test_recipe` PASS; `test_k171_cap_removed.py slow` PASS (after `make tests/faults/efsd`). The changed Python files parse under Python 3.9.6 (the Mac's `/usr/bin/python3`).

**Mounted** (`r24-mounted`, the 13 K190/K171 tests of piece 2): 13 of 13 rc 0 (2–34 s each).

**Raw logs:** `nuc:$HOME/efs-artifacts/clientflush-20261204-r19-p3` (136 files: the run scripts, `r20-budget`, `r21-p3m`, `r22-shape1`, `r23-measure`, `r24-mounted`, `r26-pwi`, `r27-measure-quiet`), SHA256SUMS `0ca593ae5768a2c0831fcba816a9d62460020b03996eb13a32610c15e25ac4a7`.
Head checks and the quiet budget series: `nuc:$HOME/efs-artifacts/clientflush-20261204-r28-head` (37 files), SHA256SUMS `b87c62551965c194b3f43c7f954ab0081f41213fa665ac4989c49d6249acf181`.

**Reproduce:**
```
python3 tests/test_append_lock_per_inode.py
EFS_TEST_TSAN=1 python3 tests/test_append_lock_per_inode.py
python3 scripts/evidence/clientflush/append_lock_mutants.py
TMPDIR=<run dir> python3 scripts/evidence/clientflush/fsync_slot_pair.py 20 --sets=3
```

## Earlier: red test and design check (before the fix)
`scripts/evidence/clientflush/append_lock_designs.py` (removed with the fix) handed the red test temporary module copies:

| module | result |
|---|---|
| devel | FAIL, 8/8 |
| per-inode table sketch | PASS, 0/8 and 8/8 |
| `APPEND_MU_N 4096` | FAIL, 8/8 (a larger table is not a fix) |
| no exclusion | FAIL (the qlock's ownership `require`) |

Plain, `EFS_TEST_TSAN=1` and `EFS_TEST_SANITIZE=1` on nuc: 4 of 4 as expected each time. Archive: `nuc:$HOME/efs-artifacts/clientflush-20261204-r15/out.log` (SHA256SUMS `579e3d6414de127e044eb50e1167a0a9130dc285da2b39b0a0e94fa851b1ee58`). The script is read with `git show 02d70cad0:scripts/evidence/clientflush/append_lock_designs.py`.

## Limits
- **The gain applies only to colliding pairs.** Before, about 76 ms per colliding `fsync()` at 8 MiB per A; it grows with the time A holds the lock.
- **The watch address is shown by reading only** (above).
- **An entry is allocated per take of a fresh inode.** One `malloc` and `free` per uncontended take; the bucket mutex is held only for the list walk.
- **Not changed:** `g_wb_ino_mu` and `g_open_edge_mu` keep their 64 slots (not on the fsync path). `docs/how-it-works/write-path-map.md` items 13 and 14 still say "append stripe".

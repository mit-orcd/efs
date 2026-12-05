# raftpump piece 1: one pump pass syncs the raft log once per group run, not once per pass (Dec 4)

Coordinator's serial-wait review (Dec 3), item `raftpump`. This is performance work, not an alpha gate.

**Verdict: the wait exists on devel and it costs a lot (PASS for piece 1; the piece lives).**

- On a member that follows both groups, a pump pass with entries for both groups calls `fdatasync()` on the one
  raft log once per contiguous group run. The red count test measures 2 syncs for an inbox of g0, g2 and 4 for
  g0, g2, g0, g2. The target is 1 in both cases.
- Under a mixed metadata load on intel1, 76% of follower n2's passes with entries carried both groups. The log
  barriers after the first took 67% of those passes' time.
- No source change in `src/`. The fix waits for the coordinator's go.

Tested source: branch `claude/raft-pump-sync-b3112d`, devel `c79a587b9` plus test commit `b404bd3f8`. The
measurement build adds the uncommitted counting patch `scripts/evidence/raftpump/obs.patch` (sha256 `3afdf009…`,
full hash below). Host: intel1 (Intel Core Ultra 7 256V, 8 cores, 15 GiB, gcc 14.4.1, kernel 6.12, Python 3.12).
The raft log is on XFS on NVMe (`$HOME`). The build is `-O3`, TCP transport and buffered I/O.

## 1. One file, one sync per run (read on `c79a587b9`)

**One log file for both groups.**
- `raft_host.c:15331` opens one `efs_raft_disk` per member: `<store>/log`.
- `raft_disk.c:723-724` opens one file, `raft.log`, with one fd. Records carry their group (`log_write_locked`,
  `raft_log.c:267`). The comment at `raft_disk.c:579` reads: "The disk owns every group".
- The sync is per file. `log_sync_prefix_locked` (`raft_log.c:145`) takes `cover = d->bytes` (196) and calls
  `fdatasync(d->fd)` (208). One `fdatasync()` therefore covers every record of either group written before it
  starts.

**The order in one pass, per contiguous group run.**
- `drain_inbox` (`raft_host.c:8739`, called from `host_pump`, 9888) calls `efs_raft_recv_batch` (`raft.c:2888`)
  once per run.
- `efs_raft_recv_batch` opens the run with `batch_begin`, which is `raft_log_defer_begin`, at `raft.c:2930`.
  The appends `write()` records without syncing (`raft_log.c:314`).
- `recv_batch_finish` (`raft.c:2835`) then does three things in order:
  1. It ends the bracket through `receive_persist` (2848). This is `disk_batch_end`, then `raft_log_defer_end`, then
     one `fdatasync()`. The pump drops `h->mu` around it (`host_receive_persist`, `raft_host.c:8687`, 8712).
  2. It sends that run's AppendEntries replies (2864-2882).
  3. It applies the committed entries (`apply_committed`, 2884).
- `host_inbox_batch_handoff` (`raft_host.c:8784`) runs next. Only then does the next run start its own
  `write()` and `fdatasync()`.
- The second run's records are written after the first sync started. `cover` does not include them, so they need
  a second `fdatasync()`.

**Correction to the brief.** The brief says both syncs come "before either group's reply goes out". On devel the
first run's reply goes out after one sync. Only the later runs' replies wait for every earlier run's sync, apply and
handoff. So the test counts the syncs in the pass, and the syncs before the last group's first reply. Both are 2 on
devel for g0, g2, where the target is 1. "Syncs before the first reply" would be 1 on devel and could not fail.

**In POSIX terms.** Take a metadata call, for example `open(O_CREAT)`, `rename()`, `unlink()`, or the size report
behind `fsync()`.
- Its entries reach this follower in a pass that also carries the other group's entries.
- Its reply to the leader waits for one `fdatasync()` of `raft.log` per earlier run in the pass, plus those runs'
  KV applies.
- The leader commits on a quorum. In a three-member cluster that means the faster follower. Then the leader
  answers the client.
- So the client's syscall returns that much later. Nothing different is on disk: the same records reach
  `raft.log` either way.

## 2. What merge `457d35b51` (durable-close) requires of the sync order

The merge did not touch `drain_inbox`, `host_pump`, `efs_raft_recv_batch` or `recv_batch_finish`. Nothing touched
`raft.c`, `raft_log.c` or `raft_disk.c` after it up to `c79a587b9`. In `raft_log.c` it made two changes:

- `log_sync_locked` became `log_sync_prefix_locked(d, honor_hold, target)`. The skip is now
  `base + synced_bytes >= target`.
- `efs_raft_disk_sync_release_wait` syncs only its caller's own prefix (`mine`). It no longer syncs the moving
  tail.

Its test (`tests/test_raft_sync_rotation.py`, the release-prefix case) states the rule: "B still cannot be
advertised durable until batch_end". So the rule for this piece is:

- A sync proves only the bytes written before it started. A reply or an apply may rely only on such a sync.
- A follower batch's records keep their own durability duty until a sync whose `cover` includes them returns 0.
- The fix edits nothing in `raft_log.c`, but it depends on lines that merge added. The one sync per pass runs
  `raft_log_defer_end` (339), then the `log_sync_locked` wrapper (230-232, added by the merge), which passes
  `target = base + bytes` after both groups' appends. Then comes the prefix skip `base + synced_bytes >= target`
  (161, added by the merge). It also depends on `cover = d->bytes` (196) being taken when the sync starts.

## 3. The red count test (`tests/test_raftpump_one_sync.py`, not wired)

**What it runs.**
- From `raft_host.c`, unchanged: `drain_inbox`, `host_inbox_batch_handoff`, `host_receive_persist` (with
  `EFS_FAULTS` 0) and `host_publish_hosted_and_wake`, sliced.
- The real Raft core (`raft.c`).
- The real disk log (`raft_disk.c`, `raft_log.c`): one `raft.log` in a temporary directory, both groups.
- `fdatasync` wrapped by the linker (`--wrap=fdatasync`) and counted.
- Stubs only for the inbox (prebuilt frames instead of wire decode), the views and the read-vote service.
- Single-threaded. No wall clock.

**What it checks.**
- Every successful AppendEntries reply and every apply must be covered by a completed sync. The check is
  `efs_raft_disk_covered_index(synced_bytes) >= match_index`.
- That check holds on devel and must hold after the fix.

**Result on intel1, devel (rc 1 in each of three runs, same counts; the output is in `redtest-{1,2,3}.txt` with
the raw evidence):**

| inbox in one pass | log `fdatasync()` in the pass | syncs before the last group's first reply | target |
|---|---|---|---|
| g0, g0 (control) | 1 | 1 | 1 |
| g0, g2 | **2** | 2 | 1 |
| g0, g2, g0, g2 | **4** | 2 | 1 |

All replies and applies were covered. The Mac prints NOTRUN: the linker wrap needs Linux. The test is listed in
`NOT_WIRED` in `tests/test_make_test_recipe.py` until the fix lands.

## 4. Measurement: does the wait cost anything?

**Setup.**
- Three loopback members (ports 20100 to 20199). Node 1 leads both groups, so nodes 2 and 3 follow both, and
  every pass on them was logged with role follower for both groups.
- One mount, on node 1. Four threads, each in its own directory, loop for 70 s over: `open(O_CREAT|O_EXCL)`, a
  1-byte `write()`, `close()`, `rename()` in the same directory, then `unlink()`.
- The counting patch writes one line per pump pass. It records:
  - which groups had AppendEntries entries;
  - the runs (`efs_raft_recv_batch` calls);
  - the log barriers (`host_receive_persist` calls) and the wall time of the first barrier and of all later ones;
  - the time of the whole pass.
- Two rounds back to back. The host was otherwise idle (no other process of this user).
- `uptime` before round 1 was 3.55, the decay of the devel `make test` that had just ended. After round 2 it was
  7.56, from the cluster and the load itself.

**Round 1 / round 2:**

| | n2 | n3 |
|---|---|---|
| pump passes | 19,303 / 19,854 | 5,720 / 6,073 |
| passes with entries | 18,601 / 19,004 | 5,719 / 6,072 |
| ... of them with entries for both groups | **14,237 (76.5%) / 14,470 (76.1%)** | 5,711 (99.9%) / 6,068 (99.9%) |
| both-group pass, median time | 4,028 / 3,974 us | 11,759 / 11,143 us |
| one-group pass, median time | 1,519 / 1,463 us | (8 and 4 passes) |
| runs per both-group pass, median (max) | 3 (9) / 3 (10) | 11 (24) / 11 (21) |
| log barriers per both-group pass, median | 3 / 3 | 12 / 13 |
| first barrier, median | 920 / 915 us | 589 / 1 us |
| later barriers, share of both-group pass time | **67.5% / 66.9%** | 76.5% / 79.4% |

The client did 4,964 and 4,990 loops (three metadata calls and a `close()` each) in 70 s. That is about 71 loops a
second per thread.

**Drop rule.** The brief drops the piece if under 1 pass in 20 carries both groups, or if the second sync is under
5% of those passes. Here it is 1 pass in 1.3 and 67%. The piece lives.

**Limits of these numbers.**
- A "barrier" is one `host_receive_persist` call. Its time includes waiting for an `fdatasync()` already in flight
  on another thread. A barrier with nothing new to sync also counts, at about 0 us (this is n3's first-barrier
  median of 1 us in round 2).
- So "later barriers" is an upper bound on what one sync per pass saves: one sync per pass still costs one
  `fdatasync()`, of more bytes.
- n3 is behind n2 (fewer, larger passes). With 11 runs per pass, its inbox alternates between the groups. Merging
  runs of the same group is part of the design below.
- No client-visible latency was measured. That is the fix's before-and-after (rule 4).
- `place_leaders` put both leaders on node 1, so both followers follow both groups. With the leaders split, a
  group's quorum ack can come from a member that follows only that group, and the gain at the client is smaller.
  The drop rule is met; the client gain is not established.

## 5. Design note (for the go; no code yet)

**New order in one pass.** In `drain_inbox`, `efs_raft_recv_batch` and `recv_batch_finish`:

1. **Append.** Walk the inbox in its order, as today: no message is reordered. Each group keeps one receive
   cohort (`batch_begin`, `recv_replies`) open for the whole pass. A frame of group 0 after a frame of group 2
   joins group 0's open cohort instead of closing group 2's. So g0, g2, g0, g2 is two cohorts, not four runs.
   Each append `write()`s its records and defers the sync. The existing limits still close a cohort early, as
   today: `EFS_RAFT_RECV_MAX`, `EFS_RAFT_AE_BYTES`, an ineligible message, a term change. Such a close costs its
   own sync.
2. **Sync once.** One barrier for the whole pass: one `host_receive_persist` around one `raft_log_defer_end`
   whose `cover` includes both groups' records. While it runs, both groups are fenced (`recv_persisting`), as
   one group is today.
3. **Release.** Check each group's term and boot against its cohort, as `recv_batch_finish` does today. Then send
   the replies of group 0, then of group 2. Then apply group 0, then group 2. Then do the handoff.

**What the fix touches, and what is outside the brief's list.**
- `src/server/raft_host.c`: `drain_inbox` (edited); `host_receive_persist` (outside the list, see below).
- `src/raft/raft.c`: `efs_raft_recv_batch` and `recv_batch_finish` (edited). `recv_batch_finish` splits into a
  persist half and a release half, and the release half becomes a new function. `efs_raft_recv_batch` keeps its
  current single-group behaviour for its other callers and tests. A new entry point opens a cohort, adds frames
  and closes it with the shared barrier. The cohort (`struct recv_replies`) moves from
  `efs_raft_recv_batch`'s stack to the caller's (`drain_inbox`), because it must outlive one call.
- `src/raft/raft_log.c`, `raft_disk.c`: no edit.
- **Outside the list:** the joint fence. Today `receive_persist` (`raft.c:274`) fences one group
  (`recv_persisting`) and calls the hook `host_receive_persist` (`raft_host.c:8676`), which drops `h->mu`.
  Group 0's open cohort must also be fenced while the shared sync runs. Otherwise a handler thread that takes
  `h->mu` in that window could drive group 0 in the middle of its cohort. That needs `receive_persist` (or a
  sibling of it) to fence both groups. **The lead decides whether `receive_persist` may be changed.** Without it
  the piece cannot be done safely. `raftlog-rotate` works in `rotate_run` in `raft_log.c` and `readdir-reads` in
  `server_raft_host_readdir`; neither is touched here.

**No reply promises durability before its sync.**
- Every reply and every apply is issued in step 3. Step 3 runs only after the barrier of step 2 returned
  `EFS_OK`, and that barrier's `cover` was taken after the last append of step 1.
- `raft_log_defer_end` returns `EFS_OK` without syncing while the thread-local depth is above zero
  (`raft_log.c:332`). So no group's release may run at its own bracket end, only after the pass's last one. This
  is mutant 1.

**When the sync fails.**
- `fdatasync()` returns -1. The log sets `io_failed` (`raft_log.c:210`) and every later append and sync returns
  `EFS_ERR_IO`.
- Both cohorts take the failure path that `recv_batch_finish` takes today: `fence_storage`, no reply, no apply.
  `efs_raft_recv` on either group then returns `EFS_ERR_IO`.
- Fail closed for both groups, not only the group whose bracket ended last.

**A crash between the two appends.**
- `raft.log` holds group 0's records, written but perhaps not on disk. Group 2's records are not written.
- No reply went out for either group. After restart, replay keeps a complete record and drops a torn tail, as it
  does today.
- The leader still holds those entries and resends them. Nothing was promised, so nothing is lost that was
  acknowledged.
- Today the same crash between run A's `write()` and run A's `fdatasync()` leaves the same state.

**Costs to accept.**
- Group 0's apply now waits for group 2's appends and the one sync. That is bounded by the time saved.
- During the one sync, group 2 is fenced too. A read-index vote or a probe for group 2 that arrives in that window
  is refused with BUSY and served at the handoff (`host_pending_reads`), as group 0's are today. Today group 2 is
  free during group 0's sync.
- `test_receive_persist.py` drives the core API with one group in a cohort while the other group progresses. That
  is unchanged; the joint fence applies only to the pump's joint pass.

**Existing tests that cover the order:**
- `tests/test_receive_persist.py`: fenced core during the barrier, ACK only after the durable point, failed-sync
  fencing.
- `tests/test_host_batch_handoff.py`: handoff only after a complete batch, KV hold kept.
- `tests/test_raft_sync_rotation.py`: prefix coverage, coalesced syncs, failed sync.
- `tests/test_raft_store.c` `test_recv_batch_crash`: ACKed bytes survive a cold crash, with the other group's
  deferred append.
- `tests/test_raft.c` `test_recv_batch`, `test_recv_batch_overlap`, `test_follower_apply_retry`.

**Mutants the fix's test will kill:**
1. An outer defer bracket in `drain_inbox` that releases each group at its own bracket end. This gives 1 sync,
   but group 0's reply goes out before any sync. The coverage check kills it.
2. Release a group after its own `batch_end` but before the pass's last append. The coverage check kills it.
3. On a failed sync, fence only the last group. A new failing-sync case (wrapped `fdatasync` returns `EIO`) asserts
   no reply, no apply and `EFS_ERR_IO` on both groups.
4. Close a group's cohort when the other group's frame arrives (devel's contiguous runs). The interleaved case
   counts 2 syncs instead of 1.
5. Keep one barrier per run (devel). Both counts fail.
6. Leave group 0 unfenced during the shared sync. A threaded case, like `test_receive_persist.py`'s, takes
   `h->mu` during the stalled sync and asserts that group 0 answers BUSY. That case runs under tsan.

## Raw evidence (outside Git)

- Location: `intel1:$HOME/efs-artifacts/raftpump-20261204/`. It holds `obs.patch`, `run1/` and `run2/` (per pass
  lines `obs-n{1,2,3}.txt`, `load.txt`, `summary.txt`, `before.txt`, `after.txt`), `base-rc.txt` and
  `redtest-{1,2,3}.txt`.
- `SHA256SUMS` sha256 `e931015bad43e85ad52c4de2f5a1e6d30f0b1db1676d460e2038d25a57d6eb27`.
- `obs.patch` sha256 `3afdf0099d3f4e3e73d64903d1bc0c8227ca34d6c493ba6c6d5a1b5c8246affc`.
- Node 1's lines are the leader's passes and carry no entries.

## Baseline (devel on intel1)

- `make -j8 all`, `make -j8 efsd`, `make test-bins`: 0.
- `make test`: 2. It stops at `test_k161_retained_create_parent` (host_append_transaction /
  host_report_append_pack plain reads), one of devel's eight known failures.
- `gen_settings.py --check`: 0. `test_env_inventory.py`: 0.
- `test_make_test_recipe.py`: 0, with the new test in `NOT_WIRED`.

## Not verified

- No client latency before and after. That belongs to the fix.
- Real `fdatasync()` syscalls per pass under load. The patch counts barriers, not syscalls; the red test counts
  syscalls.
- Python 3.9: intel1 has 3.12 only, and the Mac has no 3.9. The scripts use no f-strings or `match`.
- Leaders on different members, RDMA, and direct I/O.
- No mutant was run: there is no fix yet. The harness is single-threaded, so it had no tsan run.

## Reproduce

```bash
python3 tests/test_raftpump_one_sync.py   # Linux; rc 1 on devel (2 and 4 syncs, target 1)
```

```bash
git apply scripts/evidence/raftpump/obs.patch   # in a copy of the tree, then: make -j8 all tests/faults/efsd
```

```bash
EFS_EVIDENCE_PORTS=20100-20199 EFS_RAFTPUMP_OBS_DIR=<dir> python3 scripts/evidence/raftpump/load.py <patched tree>
```

```bash
python3 scripts/evidence/raftpump/summarize.py <dir>/obs-n2.txt <load start> <load end>
```

The scripts:
- `scripts/evidence/raftpump/load.py`: the three-member cluster, the mount and the 70 s load (RUN_SECONDS,
  THREADS).
- `scripts/evidence/raftpump/summarize.py`: per-member counts within the load window.
- `scripts/evidence/raftpump/obs.patch`: the counting patch. It is a file in the repository and is never applied
  to `src/`.

Cleanup: `~/bin/edelete --force --delete <dir>` for the obs directory and the patched tree. `load.py` stops its
members itself.

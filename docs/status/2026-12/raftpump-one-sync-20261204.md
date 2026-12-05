# raftpump piece 1: one pump pass syncs the raft log once per group run, not once per pass (Dec 4)

Coordinator's serial-wait review (Dec 3), item `raftpump`. This is performance work, not an alpha gate.

**Verdict: measured and dropped (Dec 4 night, lead's ruling on step 0b). No source change was made.**
- **The wait is real** (sections 1 to 4b): on a member that follows both groups, a pump pass syncs `raft.log`
  once per contiguous group run. With both leaders on one member, a prototype with one sync per pass gave +47%
  files/s on nuc.
- **The reviewed design (section 5, variant A) keeps too little of it** (step 0, section 4c): on the follower that
  completes the quorum it makes a median of 3 `fdatasync()` per both-new pass where devel makes 3. Dropped by the
  drop rule.
- **Variant B (a noop frame may open its group's cohort) fails both fixed checks** (step 0b, section 4d):
  - (a) With the leaders on different members, which is what elections alone give (D42 A9), the prototype gained
    3.8% (36.20 against 34.86 files/s) and the ranges overlap. PASS needed at least 10% and no overlap.
  - (b) Under a load with readers, B's mean on the quorum follower is 1.54 and 1.68 `fdatasync()` per both-new
    pass where devel's is 2.93 and 3.08. PASS needed at most 1.5.
- **What would revive it:** leader placement that puts both groups' leaders on one member (a co-location policy,
  which D42 A9 removed for alpha); or a design whose replay stays near 1 sync per pass under reads, for example one
  where heartbeats with read probes and full cohorts do not force a sync; and a split-leader end-to-end gain of at
  least 10%. More groups per member would also raise the share of passes with several groups.

- **The wait is real.** On a member that follows both groups, a pump pass with entries for both groups calls
  `fdatasync()` on the one raft log once per contiguous group run. The red count test measures 2 syncs for g0, g2
  and 4 for g0, g2, g0, g2, where 1 is the target.
- **It takes most of a follower's pass** (corrected count on nuc, section 4b).
  - Only passes where both groups' last log index grew count, and only time inside `fdatasync()`.
  - Those passes were 99% of n2's passes with new entries, and 61 to 69% of n3's.
  - The second and later `fdatasync()` calls took 80% (n2) and 64 to 65% (n3) of those passes.
- **End to end on nuc**, six interleaved pairs of 60 s each:

  | | plain devel | prototype |
  |---|---|---|
  | files/s | 39.08 to 42.10, mean 41.15 | 60.15 to 60.75, mean 60.47 |
  | `create` (open+write+close) median | 46.9 to 50.5 ms | 33.1 to 33.8 ms |
  | `rename()` median | 35.3 to 38.6 ms | 23.2 to 23.8 ms |
  | `unlink()` median | 11.3 to 12.7 ms | 7.4 to 7.5 ms |

- **The prototype is evidence only** (`scripts/evidence/raftpump/proto.patch`). It runs on a member that follows
  both groups. It holds every reply of a pass until one `fdatasync()` at the end of the pass. Its applies run
  before that sync, so it is not crash-safe and it is not the design; section 4b says why the design should do no
  worse.
- **A first, ungated prototype showed no gain (+1.3%).** It also bracketed the leader's pump, which then made 695
  `fdatasync()` calls a minute against 0 on devel. That confound is recorded in section 4b.
- nuc's `fdatasync()` (median about 3.6 ms) is slower than intel1's (barrier median 0.92 ms), so the nuc gain is
  an upper bound for intel1.
- No source change in `src/`.

Tested source: devel `c79a587b9` plus test commit `b404bd3f8`. The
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
- So the client's syscall returns that much later. Measured on nuc: `rename()` 36 ms on devel against 23 ms with one
  sync per pass (section 4b). Nothing different is on disk: the same records reach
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

## 3. The red count test (`scripts/evidence/raftpump/red_count.py`, evidence only)

It was `tests/test_raftpump_one_sync.py` until the drop; it moved unchanged except for its path setup. Not wired,
no budget row.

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
5% of those passes. Here it is 1 pass in 1.3 and 67%. These counts overstated the wait; section 4b corrects them and adds the
end-to-end rounds.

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

## 4b. Review round (Dec 4 evening): corrected count and end to end on nuc

The lead's review found that section 4 overstates the wait:
- retransmits counted as "both groups";
- every `host_receive_persist` call counted as a barrier;
- on n3 most barriers were not syncs.

intel1 was then busy with another agent's bench, so these rounds ran on nuc. The intel1 data of section 4
could not be re-cut: its lines have no new-entry or `fdatasync()` fields. So the corrected count is from nuc.

**Setup on nuc.**
- Hardware: Intel i5-1135G7, 8 threads, 30 GiB; kernel 6.12; `$HOME` on XFS on LVM.
- Same loopback cluster and load as section 4, 60 s per round. Each round has `uptime` before and after.
- Tested source: head `16a0be025`, devel `c79a587b9` with wave 277 merged; the client code differs from section 4.

**The new counter** (`scripts/evidence/raftpump/obs.patch`, replacing the first one):
- A group "appended new entries" in a pass only when its last log index (`last()` on the disk store) grew.
- The time is the pump thread's own `fdatasync()` time, around the syscall in `log_sync_prefix_locked`.
- `f1` is the first call of the pass; `frest` is every later call.

**The prototype** (`scripts/evidence/raftpump/proto.patch`, evidence only, never for `src/`):
- `drain_inbox` opens one log defer bracket for the whole pass.
- `host_send` holds every AppendEntries and vote reply the pump produces.
- At the end of the pass, the pump drops `h->mu`, runs the one `raft_log_defer_end`, and then sends the held
  replies.
- No reply leaves before that `fdatasync()`. If it fails, they are dropped.
- Applies still run before the sync, so it is not crash-safe for the applied cursor, and it is not the section 5
  design.
- Its replies wait for both groups' applies as well, so if anything it understates the real design's gain.
- `scripts/evidence/raftpump/proto-count.patch` is the prototype plus the counter, used to check that it works.

**Corrected count, devel (counting round 1 / round 2, before and after the pairs):**

| | n2 | n3 |
|---|---|---|
| passes with new entries | 3,073 / 3,036 | 7,381 / 7,947 |
| ... with new entries for both groups | **3,051 (99.3%) / 3,025 (99.6%)** | 5,071 (68.7%) / 4,826 (60.7%) |
| both-new pass, median time | 19.3 / 19.3 ms | 9.5 / 9.3 ms |
| `fdatasync()` per both-new pass, median (max) | 6 (10) / 6 (10) | 3 (7) / 3 (6) |
| first `fdatasync()` of the pass, median | 2.94 / 3.04 ms | 2.91 / 2.96 ms |
| later `fdatasync()` calls, share of both-new pass time | **80.1% / 79.6%** | 65.4% / 64.4% |
| later `fdatasync()` per second of load | 800 / 794 ms/s | 546 / 499 ms/s |

**For scaling to intel1.**
- Median `fdatasync()` on nuc is 2.9 to 3.7 ms (first call of a pass, one-group and both-group passes).
- intel1 has no pure `fdatasync()` figure: its counter (section 4) timed barriers, waits included, at a median of
  0.92 ms on n2.
- So a gain on nuc is an upper bound for intel1.

**The prototype works** (`proto-count1`, one round):
- n2 and n3 each did at most 1 `fdatasync()` per pass (median 1, max 1). Later-sync time was 0.
- n2's median pass fell to 3.3 ms, and its passes rose from about 3,000 to 20,609 in the minute. Fewer frames now
  arrive in each pass, so only 26% of passes carry new entries for both groups.
- Files/s in that round was 42.77.

**First end-to-end series, with the ungated prototype** (plain1, proto1, plain2, proto2, plain3, proto3). Confounded;
see below.

| round | load avg before | files/s | create median / p90 | rename median | unlink median |
|---|---|---|---|---|---|
| plain 1 | 4.80 | 40.28 | 49.6 / 61.2 ms | 37.5 ms | 12.0 ms |
| proto 1 | 5.71 | 42.17 | 44.7 / 55.7 ms | 36.3 ms | 12.5 ms |
| plain 2 | 6.43 | 43.18 | 45.3 / 59.7 ms | 34.1 ms | 11.5 ms |
| proto 2 | 5.44 | 42.35 | 44.6 / 55.2 ms | 36.2 ms | 12.1 ms |
| plain 3 | 4.80 | 41.92 | 47.2 / 60.7 ms | 36.0 ms | 11.5 ms |
| proto 3 | 5.66 | 42.47 | 44.1 / 54.4 ms | 35.8 ms | 12.4 ms |

Load averages of 4.8 to 6.4 come from the cluster and the load itself; no other process of this user ran. The
counting rounds gave 40.42 and 41.78 files/s.

**Why that first series showed nothing: the prototype also changed the leader.**
- The ungated prototype opened its defer bracket on every member's pump, the leader's too.
- `raft_log_defer_end` syncs whenever `synced_bytes < bytes`, ignoring the shared hold (`raft_log.c:336-339`).
  So the leader's pump called `fdatasync()` itself for bytes its proposers had appended under their hold.
  It made 695 calls in 2.2 s per minute (`leader_syncs.py` on `proto-count1/obs-n1.txt`); devel's leader pump
  made 0 (`count1`, `count2`).
- Those calls blocked ACK processing on the leader and split its proposers' group commits. That cost ate the
  followers' gain.
- The prototype was then gated to a member whose two groups are both followers (`proto.patch` at `9ace8a2ee`).

**Gated prototype** (`gated/proto-count`, one round with the counter):
- The leader's pump made 0 `fdatasync()` calls.
- n2 and n3 made at most 1 `fdatasync()` per pass; the median pass with both groups new was 3.9 ms.
- Files/s in that round was 62.22.

**End to end, gated prototype, six interleaved pairs** (plain1, proto1, ..., plain6, proto6; `gated/`):

| round | load avg before | files/s | create median / p90 | rename median | unlink median |
|---|---|---|---|---|---|
| plain 1 | 6.45 | 41.43 | 47.4 / 60.4 ms | 36.5 ms | 11.6 ms |
| proto 1 | 6.02 | 60.47 | 33.8 / 41.5 ms | 23.2 ms | 7.4 ms |
| plain 2 | 6.10 | 42.10 | 46.9 / 60.2 ms | 35.3 ms | 11.4 ms |
| proto 2 | 6.77 | 60.50 | 33.5 / 41.3 ms | 23.4 ms | 7.5 ms |
| plain 3 | 6.76 | 41.20 | 49.0 / 60.5 ms | 36.4 ms | 12.1 ms |
| proto 3 | 5.43 | 60.43 | 33.4 / 41.4 ms | 23.3 ms | 7.5 ms |
| plain 4 | 5.81 | 41.05 | 48.5 / 61.8 ms | 36.9 ms | 12.0 ms |
| proto 4 | 6.02 | 60.53 | 33.2 / 40.9 ms | 23.8 ms | 7.4 ms |
| plain 5 | 6.30 | 42.05 | 47.0 / 60.5 ms | 35.5 ms | 11.3 ms |
| proto 5 | 6.06 | 60.15 | 33.7 / 41.6 ms | 23.7 ms | 7.5 ms |
| plain 6 | 6.28 | 39.08 | 50.5 / 63.4 ms | 38.6 ms | 12.7 ms |
| proto 6 | 6.56 | 60.75 | 33.1 / 40.7 ms | 23.4 ms | 7.5 ms |

- Plain ranges from 39.08 to 42.10 files/s; the prototype from 60.15 to 60.75. The ranges do not overlap.
- Load averages of 5.4 to 6.8 come from the cluster and the load itself; no other process of this user ran.

**Why the design should do no worse than the prototype.**
- In the prototype, a reply waits for both groups' appends, both groups' applies and the one sync.
- In the design (section 5), a reply waits for both groups' appends and the one sync. Applies come after the
  replies.
- The design adds a joint release at every non-cohort frame (C1). Vote requests and conflicts are rare under
  steady load; the counts above (median 5 runs in a both-new pass) say nothing about how rare. The fix's
  before-and-after measurement must show it.

**In POSIX terms, on nuc.**
- `open(O_CREAT)`, the 1-byte `write()` and `close()` took a median of 48 ms on devel and 33 ms with one sync per
  pass. `rename()` took 36 ms against 23 ms, and `unlink()` 12 ms against 7.5 ms.
- The same records reach `raft.log` either way, and every reply still follows an `fdatasync()` that covers it. A
  follower's pass takes one `fdatasync()` of more bytes instead of up to ten in series.

**Estimate, not measured: what remains of the +47% on an intel1-class disk.**
- Model. Four threads in a closed loop, so files/s is about 4 divided by one file's latency. On nuc this holds:
  4 / 41.15 = 97 ms against the summed medians create + rename + unlink of 96 ms; 4 / 60.47 = 66 ms against 64.5 ms.
  One sync per pass saved 31 ms per file on nuc.
- Assume the saved time scales with what one sync per pass removes from the faster follower's pass (n2, whose
  acknowledgement completes the quorum). On nuc that is the later `fdatasync()` calls: 80% of a 19.3 ms both-new
  pass, 15.5 ms.
- On intel1 (section 4, n2) the later barriers took 67% of a 4.0 ms both-group pass, 2.7 ms, at 3 barriers per
  pass instead of 6 syncs. That is 0.17 of nuc's 15.5 ms. It is an upper bound for intel1's removable time, because
  a barrier includes waits and empty barriers. The ratio of the first-sync medians, 0.92 / 2.95 ms = 0.31, is a
  looser upper bound that ignores the fewer syncs per pass.
- So one sync per pass would save about 5 to 10 ms per file on intel1. Its plain rate was about 71 files/s
  (4,964 loops in 70 s, section 4), 56 ms per file. 46 to 51 ms per file gives about 78 to 86 files/s:
  **roughly +10 to +20%, likely nearer the lower end**.
- Weak points: the proportional model; section 4 ran older client code (`c79a587b9`, before wave 277); both leaders
  sat on node 1; and a faster disk also means fewer frames per pass, which this does not model. The fix's
  before-and-after on intel1 replaces this estimate.

## 4c. Step 0 (second review, Dec 4 night): the design's own syncs per pass

**Purpose.** The +47% is the prototype's, which folds every write of a pass into one sync. The section 5 design
gives each non-cohort frame its own sync after a joint release. Step 0 counts the design's `fdatasync()` calls
before any source change.

**Method** (no `src/` change; tested head `0eb3afa39`, nuc, same setup as section 4b).
- `scripts/evidence/raftpump/dc.patch` (`obs.patch` plus records) logs, for every frame a pump pass hands to
  `efs_raft_recv_batch`: the group, the message type, whether devel put it in a cohort, whether it is eligible under
  the design rule (`recv_can_batch`, the overlap suffix, or `recv_batch_noop` as if its cohort were open), its bytes
  and its own `fdatasync()` calls. It also logs each devel cohort close with its `fdatasync()` calls.
- `scripts/evidence/raftpump/design_count.py` replays each pass. Under the design, one cohort per group is open
  for the pass. The joint barrier runs at a non-cohort frame (which then makes its own devel syncs at depth 0), at
  an error (B1), at a read boundary or a full cohort (`EFS_RAFT_RECV_MAX` frames or `EFS_RAFT_AE_BYTES`) of the
  frame's group, and at the end of the pass. It syncs only if a cohort frame wrote, taken from devel's own syncs.
- Self-check: the replay of devel's own order gives devel's measured `fdatasync()` count in every pass of every
  round (0 mismatches).
- Only passes with new entries and inside the load window count. 60 s rounds; `uptime` before and after.

**Variant A** is section 5 as written: a noop frame joins only its group's open cohort, as `recv_batch_noop` does
on devel. **Variant B**: a noop frame may also open its group's cohort. `recv_batch_noop` already proves every entry
of such a frame is in the log with its term, at the current term from the leader, so the frame writes nothing; only
its reply and apply move to the joint release.

**Both leaders on node 1** (`dc-one1`, load 1.79 before, 4.43 after; 42.50 files/s). `fdatasync()` per pass with
new entries for both groups:

| member | passes | devel median (mean) | A median (mean) | B median (mean) |
|---|---|---|---|---|
| n2 (the faster follower, 9.2 ms median pass) | 4,989 | 3 (2.97) | 3 (2.38) | 1 (1.00) |
| n3 (18.6 ms median pass) | 3,149 | 6 (5.56) | 4 (4.11) | 2 (1.64) |

- Causes of A's syncs: on n2, 50% end of pass, 47% a noop AppendEntries with entries for a group with no open
  cohort, 3% an empty heartbeat in the same position; on n3, 82% empty heartbeats, 16% end of pass, 2% full cohorts.
- No frame outside a devel cohort made its own `fdatasync()` in this round: all of A's extra syncs are joint
  releases forced by noop frames, which write nothing.
- B: n2 99.6% end of pass; n3 50% full cohorts (noops now fill cohorts) and 48% end of pass.

**Split leaders** (`dc-split1`, `LEADERS=split`: group 0 led by node 1, group 2 by node 2; load 4.15 before, 5.59
after; 37.63 files/s). Only n3 follows both groups.
- n3, both-new passes (3,881): devel median 2 (mean 2.58), A 2 (1.83), B 1 (1.35).
- n1 and n2 each follow one group: devel, A and B all make a mean of 0.94 to 0.96 per pass. A group's quorum can
  complete at the member that follows only that group, so with split leaders the joint barrier is off the quorum
  path for most commits.

**A repeat under foreign load** (`dc-one2`, load 18.6 before; the client-flush session's cluster was running):
n2 devel 5 (5.35), A 3 (3.42), B 2 (1.62); n3 devel 3 (3.03), A 2 (2.15), B 1 (1.03). Same shape; not a clean round.

**Leaders in the six pairs of section 4b.** Node 1 led both groups in every round (`load.py` `place_leaders(c, 1,
groups=(0, 2))`, `leaders {0: 1, 2: 1}` in each `load.txt`). So both followers followed both groups.

**Split-leader pairs (plain against the gated prototype): not clean in this series.** `split-plain1` gave 36.03
files/s (load 5.59 before). `split-proto1` (32.27) ran beside the client-flush session's `make -j8`, and rounds 2
and 3 of both (5.5 to 6.4 files/s, load 12 to 19) ran beside its cluster. Not used; the clean pairs are in
section 4d. A queued rerun (`stage0b`) was stopped before it ran and is empty.

**Estimate, not measured, for 0.9 ms syncs (intel1 class).** Section 4b's estimate is the prototype's: roughly
+10 to +20%. The design keeps only the share of the prototype's saving that it actually removes on the follower
that completes the quorum: (2.97 - 2.38) / (2.97 - 1) = 30% for A, about 100% for B. So about +3 to +6% for A and
+10 to +20% for B, if the gain scales with the removed syncs. On nuc the same scaling gives A about +14%.

**Limits.**
- The replay keeps devel's passes. With fewer syncs, passes get shorter and carry fewer frames (the prototype's
  n2 went from about 3,000 to 20,609 passes a minute), so the mix of noop frames per pass would change.
- The dirty bit of a joint release is taken from devel's own closes; a write that devel's close found already
  covered by another thread's `fdatasync()` counts as clean.
- B's safety is argued here, not reviewed: its reply covers only entries already in the log, and a noop cohort
  that writes nothing adds no sync.
- This load issues no reads. A heartbeat that carries a read probe (`last_log_index` set) is never noop-eligible,
  so it forces a release under B as well (115 of n3's B syncs in `dc-one1`). A read load, or K236's ReadIndex
  requests, would raise B's count.
- Which node is the quorum follower flips between rounds (n3 in section 4b's counts, n2 in `dc-one1`); the tables
  name the node and its role.

## 4d. Step 0b (lead's checks for variant B, numbers fixed before the runs): both fail

**Rules fixed by the lead before the runs.** (a) Three clean split-leader pairs, plain against the gated
prototype: no client-flush process and 1-minute load under 2 before each round. PASS: the prototype's mean at least
10% above plain's and the ranges do not overlap. (b) B's replay under a load with readers, both leaders on node 1,
two rounds. PASS: on the quorum-completing follower, B's mean at most 1.5 `fdatasync()` per both-new pass in rounds
where devel's mean is at least 2.5. DROP if (a) fails with election-only placement, or (b) fails.

Tested head `6b4ceeb08` (`dc.patch` with a read-probe field, `load.py` `READERS`), nuc, 60 s rounds. Each round
waited for the gate in `stage1.sh` (no client-flush process, load under 2).

**How a real cluster places the two leaders: elections only.**
- `docs/status/decisions.md` 243 (D42, A9): "Elections only for alpha"; the co-location pump and
  `EFS_METADATA_BALANCE` were removed. `src/common/common.c` 145-146 keeps the variable only as a refusal: elections
  alone place metadata leaders.
- `src/server/raft_host.c` moves leadership only on faults or by the operator: an accept-starved leader hands over
  (K106, 9712-9776), a stopping member steps down (9778-9783), an incompatible entry (4104-4105), a retired replica
  (10360-10361), and `raft-step-down` (18382). Nothing co-locates or spreads leaders.
- So each group elects its own leader, and two leaders on different members is the common placement. Check (a)
  decides.

**(a) Split-leader pairs** (group 0 led by node 1, group 2 by node 2; only node 3 follows both):

| round | load before / after | files/s | create median | rename median | unlink median |
|---|---|---|---|---|---|
| plain 1 | 1.49 / 3.94 | 34.62 | 54.8 ms | 43.0 ms | 15.1 ms |
| proto 1 | 1.44 / 6.10 | 34.82 | 55.1 ms | 40.9 ms | 15.5 ms |
| plain 2 | 1.82 / 3.64 | 34.82 | 54.5 ms | 42.6 ms | 15.3 ms |
| proto 2 | 1.33 / 4.50 | 36.87 | 51.3 ms | 39.3 ms | 15.1 ms |
| plain 3 | 1.65 / 4.28 | 35.15 | 54.6 ms | 42.2 ms | 14.9 ms |
| proto 3 | 1.57 / 4.76 | 36.90 | 51.7 ms | 38.4 ms | 14.9 ms |

- Plain 34.62 to 35.15 (mean 34.86); prototype 34.82 to 36.90 (mean 36.20): +3.8%, and the ranges meet at 34.82.
  **FAIL.**
- The client-flush session started a new run (`run3.sh`) by the end of proto 1 (`after.txt`); without that round
  the prototype's mean is 36.89, +5.8%, still under 10%.
- Why: a group's quorum completes at the member that follows only that group (one sync per pass there), so the
  member that follows both is off the quorum path for most commits (section 4c, `dc-split1`).

**(b) B under reads** (`READERS=4`: each loops `readdir()` of a directory of 32 existing files, `stat()` of each,
and `readdir()` of one writer's directory; both leaders on node 1):

| round | load before | files/s | reads/s at the mount (stat median) | read-probe frames/s at n2 / n3 | quorum follower | devel mean | A mean | B mean |
|---|---|---|---|---|---|---|---|---|
| read1 | 1.75 | 38.50 | 3,598 (467 us) | 136 / 233 | n2 | 2.93 | 2.45 | **1.54** |
| read2 | 1.60 | 36.22 | 3,564 (499 us) | 237 / 148 | n3 | 3.08 | 2.48 | **1.68** |

- Means are `fdatasync()` per pass with new entries for both groups. The lagging follower: read1 n3 devel 6.23, B
  3.36; read2 n2 devel 5.87, B 3.25.
- The replay's self-check held in both rounds (0 mismatches).
- **FAIL** in both rounds: B is above 1.5 where devel is above 2.5. Read-probe heartbeats are not noop-eligible and
  force joint releases, as section 4c expected.

**Result: drop.** (a) fails with election-only placement and (b) fails.

## 5. Design note, revised after the Dec 4 review (C1 to C4); not built (dropped)

**New order in one pass** (`drain_inbox`, `efs_raft_recv_batch`, `recv_batch_finish`):

1. **Append.** Walk the inbox in its order; no message is reordered. Each group keeps one receive cohort
   (`batch_begin`, `recv_replies`) open for the pass. An eligible AppendEntries frame joins its group's open
   cohort. Its records are `write()`n, and the sync is deferred.
2. **Sync once.** A new sibling of `receive_persist` in `raft.c` runs one barrier for every open cohort:
   - It sets `recv_persisting` and `recv_vote_safe` on each group, computing `recv_vote_safe` per group from that
     cohort's term and boot, as `raft.c:2847` does (C4).
   - It calls the persist hook once. The persist function ends every group's bracket; the last
     `raft_log_defer_end` runs the one `fdatasync()`.
   - It clears the fences, then runs `receive_persist`'s per-group checks (owner, term, boot) for each group.
   - `receive_persist` itself and `host_receive_persist` stay unchanged.
3. **Release.** For each group, run `recv_batch_finish`'s release half: replies first, then `apply_committed`.
   Then the handoff.

**C1: a frame that does not join a cohort closes both cohorts first.** A vote request, an AE that conflicts and
truncates, an AE that falls back to a single append, and anything that saves hard state all count.
- Before `efs_raft_recv` handles such a frame, the pass runs steps 2 and 3 for every open cohort.
- The thread-local defer depth is then 0. That frame's own store call (`receive_store`, `raft.c:331`) syncs
  before its reply leaves, as on devel.
- Reason: while the other group's bracket is open, `raft_log_defer_end` returns 0 without a sync (`raft_log.c:296`,
  `331-334`). A vote reply (`VOTE_REP` granted) or an AE success could then leave with no `fdatasync()` behind it.
  If a crash then loses the saved vote, the member can vote again in the same term, and two leaders in one term
  become possible.
- The same applies when a cohort is full: `EFS_RAFT_RECV_MAX` frames or `EFS_RAFT_AE_BYTES`. A full cohort closes
  every open cohort with the joint barrier, not only its own.

**No reply promises durability before its sync.**
- Every reply of a cohort is issued in step 3. Step 3 runs only after the joint barrier returned `EFS_OK`, and that
  barrier's `cover` was taken after the last append of step 1.
- Every non-cohort frame runs with depth 0, after the joint release.

**When the sync fails.** `fdatasync()` returns -1, and the log sets `io_failed` (`raft_log.c:210`). The joint
barrier returns `EFS_ERR_IO` to every group. Each group takes `recv_batch_finish`'s failure path: `fence_storage`,
no reply, no apply. `efs_raft_recv` on either group then returns `EFS_ERR_IO`. All groups fail closed, not only
the last one.

**A crash between the two appends.**
- `raft.log` holds group 0's records, written but perhaps not on disk. Group 2's are not written.
- No reply has gone out for either group. Replay keeps complete records and drops a torn tail. The leader resends.
- Nothing that was acknowledged is lost.

**C3: the handoff contract changes, and `tests/test_host_batch_handoff.py` changes with it.**
- Today, per commit `382d537d6`, an inbox of five alternating frames makes 5 batches and 4 handoffs, one handoff
  between two complete batches.
- New contract: a handoff follows every joint release that is not the end of the pass. A joint release happens at
  a non-cohort frame, at a full cohort, and at the end of the pass.
- For the same five eligible alternating frames: 2 cohorts (one per group), 1 joint barrier, 1 release, 0 handoffs
  inside the pass. `host_pump` already runs `host_pending_reads` after `drain_inbox`.
- With a vote request as the third frame: one release before it, one handoff, then the vote. Then 2 new cohorts
  and the release at the end.
- The test's stubs then count cohorts, joint barriers and handoffs, and keep the existing check that a handoff
  sees only completed batches.

**Costs to accept.**
- Group 0's apply waits for group 2's appends and the one sync.
- During the joint sync both groups are fenced. A read-index vote for either group in that window is answered
  only if `recv_vote_safe` allows it, as one group's is today.

**C2: tests the fix must add** (all in the red count test; the threaded case also under tsan):
1. The counts: 1 sync for g0, g2 and for g0, g2, g0, g2. The test asserts "syncs before the last group's first
   reply" as well as printing it.
2. An inbox of g2 AE, then g0 VOTE_REQ at a higher term, then g0 conflicting AE (truncates). The vote reply and
   every AE success must be covered by a completed sync (`covered_index >= match_index`; for the vote, the hard
   state's record end at or below `synced_bytes`).
3. Failing sync (the wrapped `fdatasync` returns `EIO`) with both cohorts open: no reply, no apply, `EFS_ERR_IO` on
   both groups.
4. Threaded: the joint sync stalls in the wrapped `fdatasync` while a second thread takes `h->mu`. Both groups
   answer BUSY, and neither group's cohort changes.

**Mutants, each killed by a case above:**
1. An outer defer bracket in `drain_inbox` that releases each group at its own bracket end. Case 1's coverage
   check kills it.
2. A non-cohort frame handled without closing the other group's cohort first. Case 2 kills it.
3. A failed sync that fences only the last group. Case 3 kills it.
4. Group 0 left unfenced during the joint sync. Case 4 kills it.
5. Cohorts closed at every group change (devel's runs). Case 1 counts 4 syncs for the interleaved inbox.
6. A full cohort that closes only itself. A variant of case 1 at `EFS_RAFT_RECV_MAX` kills it.

**Files the fix touches.**
- `src/raft/raft.c`: `efs_raft_recv_batch`, `recv_batch_finish` (split into a persist half and a release half), and
  a new joint-barrier sibling of `receive_persist`. `receive_persist` itself is unchanged.
- `src/server/raft_host.c`: `drain_inbox`. `host_receive_persist` is unchanged.
- `tests/test_host_batch_handoff.py` changes (C3).
- `raft_log.c` and `raft_disk.c`: no edit.
- Per the lead, `readdir-reads` goes first in `raft_host.c`.

## 6. Prior art: W93 and the Oct 9 group scheduling

**What was tried.**
- `docs/backlog/work-items.md` 4411 (W93, Oct 8 review): deferring the sync around `drain_inbox` alone is unsafe.
  Each receive can apply state and send messages before it returns. Replies, visibility and hard-state saves need
  the same gate as data ACKs.
- 4341 and 4406: `EFS_RAFT_GROUP_DRAIN`, the Oct 9 "bounded noncommitting-prefix group scheduling". It regrouped a
  pass's frames by group, so fewer runs. Each group still ended in its own barrier.
- `docs/status/2026-10/w93-persistence-efficiency-20261009.md` 102-103 and 115: four four-minute cases on NUC, one
  per mode, each reported as three 80 s rates. Group scheduling's mean was 75.50 files/s against the baseline's
  73.69, about 2%.
- The baseline's own three 80 s rates ranged from 48.82 to 121.94 files/s, so 2% was well inside the spread.
  D42 (`docs/status/decisions.md` 257-258) lists only `EFS_RAFT_BATCH_NOOP` and `EFS_RAFT_BATCH_OVERLAP` (both
  always on). The non-adoption of group scheduling is in `docs/backlog/work-items.md` 4406.
- `docs/status/2026-10/w97-solution-investigation-20261009.md` 315: any per-group scheduling must prove term,
  configuration, read and ACK order with the real async host before a live trial.

**Why this attempt might gain more.**
- Group scheduling removed runs, not syncs: one barrier per group per pass stayed. This piece removes the second
  group's `fdatasync()` itself.
- The answer to the W93 objection is section 5. No reply, vote or apply goes out before the one sync. A non-cohort
  frame closes both cohorts first (C1).
- Measured, not argued (section 4b): the gated prototype gave +47% files/s on nuc, against about 2% for group
  scheduling, which also stayed inside its spread. The NUC disk then was slower again (W93 round 7: mean
  `fdatasync()` 7.2 ms). So the size of the gain depends on the disk, and intel1 will gain less.

**The raft log rotation session (xorinox, `docs/status/2026-12/raftlogrotate-lock-20261204.md` on devel
`3f1b7fbae`).**
- The follower's batch sync is what waits behind a rotation. A rotation's final step holds `d->mu` across
  `fdatasync()` of the new file, `rename()` and `fsync()` of the directory: a median of 6.1 to 11.4 ms by member,
  longest 15.2 ms. The pump waited behind it 10 times in 300 s, 8 of them over 1 ms. In run 2 its next log call
  after such a wait was `raft_log_defer_end`, 0.1 ms later, with no append between.
- Their `fdatasync(new)` under the lock took 1,394 to 6,687 µs by member (longest 11,695 µs). Beside it: nuc's
  first `fdatasync()` of a pass, median 2.9 to 3.8 ms (section 4b), and intel1's barrier median 0.92 ms (section 4).
  The three hosts differ by up to a factor of 7; the gain of one sync per pass scales with that time.
- Link to this piece: with one `fdatasync()` per pass instead of up to six, a follower's pass enters
  `raft_log_defer_end` once, so it has one chance per pass, not several, to queue behind a rotation's final step.
  Not measured here: the nuc rounds did not count rotations.

## Raw evidence (outside Git)

Review round (nuc):
- Location: `nuc:$HOME/efs-artifacts/raftpump-20261204/` (copied with `cp -a` from `$HOME/efs-raftpump/artifacts/` on Dec 4; `sha256sum -c` 98 of 98 OK). It holds `count1`, `count2`, `e2e-plain{1,2,3}`,
  `e2e-proto{1,2,3}` and `proto-count1` (per-pass lines, `load.txt`, `summary.txt`, `before.txt`, `after.txt`),
  plus the build logs.
- `SHA256SUMS` (whole `artifacts/` tree, including `gated/`) sha256 `7690b55f0c3b9c7b41e03445d9214dd77cb2098984027dab93d5c4d3740609e3`.
- Patch sha256 at `9ace8a2ee`: `obs.patch` `eb7489f02ac4792b5213dec2e3583660d772293df11c356e258b74ff0e929dc3`, `proto.patch` `a99d79cb5120cb786e8639af8e2bd16e04f1a8c693db793bf788f7e5725b059e`, `proto-count.patch` `fa9caaa8475a464acc3ee59377845f78281ae12bada475e10983264a1154499a`. The ungated versions are in commit `1069a334a`.
- The first series is at head `16a0be025`. The gated series is at `9ace8a2ee` (`gated/`), with the patch hashes
  at that head.
- Step 0 and 0b (sections 4c, 4d) were added on Dec 4 at 22:40: `stage0/` (`dc-one1`, `dc-one2`, `dc-split1`,
  `dc-split2` and the unclean split pairs) and `stage1/` (the clean split pairs and `read1`, `read2`), each round
  with per-pass lines, `load.txt`, `before.txt`, `after.txt` and, for `dc` rounds, `summary.txt`. The whole
  directory's `SHA256SUMS` is now sha256 `182b81e21032092a96cc9963248f65f1844cbaa4478f01e37b920fc9ce809eb0`
  (185 files, `sha256sum -c` all OK); the 98 entries of the earlier `7690b55f…` file are unchanged in it.
- `dc.patch` sha256: step 0 (`0eb3afa39`) `15ddfee6c52ae1dbc30a4b361f5f98e323b20fe074c22f41b73e59b237431696`; step 0b
  (`6b4ceeb08`, adds the read-probe field) `f6eedc8dc6a9cb3c843f64c586e85b73ac11ef33d090f53af8e8986137bb3ea7`.
- The working tree `nuc:$HOME/efs-raftpump` (builds and scratch) was removed after the drop. Builds are recreated
  from the commits and the method under Reproduce.

intel1, first round (section 4):

- Location: `intel1:$HOME/efs-artifacts/raftpump-20261204/`. It holds `obs.patch`, `run1/` and `run2/` (per pass
  lines `obs-n{1,2,3}.txt`, `load.txt`, `summary.txt`, `before.txt`, `after.txt`), `base-rc.txt` and
  `redtest-{1,2,3}.txt`.
- `SHA256SUMS` sha256 `e931015bad43e85ad52c4de2f5a1e6d30f0b1db1676d460e2038d25a57d6eb27`.
- That round's first counting patch, sha256 `3afdf0099d3f4e3e73d64903d1bc0c8227ca34d6c493ba6c6d5a1b5c8246affc`,
  is kept there and in commit `9e4cefd50` (`git show 9e4cefd50:scripts/evidence/raftpump/obs.patch`). The
  summarize script of that round is in the same commit.
- intel1 also holds `r2/`: builds of the review round's trees, and the counting round that was stopped when the
  other agent's bench started. Those numbers are not used.
- Node 1's lines are the leader's passes and carry no entries.
- `intel1:$HOME/efs-raftpump` (working trees `src`, `plain`, `proto`, `obs`, `smoke`, `tmp`, `screen` and five
  scripts, about 2.2 GiB) is left in place while another agent's bench runs there; the lead removes it later.

## Baseline (devel on intel1)

- `make -j8 all`, `make -j8 efsd`, `make test-bins`: 0.
- `make test`: 2. It stops at `test_k161_retained_create_parent` (host_append_transaction /
  host_report_append_pack plain reads), one of devel's eight known failures.
- `gen_settings.py --check`: 0. `test_env_inventory.py`: 0.
- `test_make_test_recipe.py`: 0, then with the red count test in `NOT_WIRED`; after the drop the test moved to
  `scripts/evidence/raftpump/red_count.py` and its `NOT_WIRED` line was removed (rc 0 on the Mac). The moved script
  gives the same red result on nuc (rc 1; 1, 2 and 4 syncs).

## Not verified

- No end-to-end round on intel1, because the other agent's bench was running there.
- No `src/` implementation of section 5 or of variant B. The prototype stands in for them and is not crash-safe.
- Python 3.9: intel1 has 3.12 only, and the Mac has no 3.9. The scripts use no f-strings or `match`.
- RDMA and direct I/O. Leaders on different members are measured only on nuc (section 4d).
- No mutant was run: there is no fix yet. The harness is single-threaded, so it had no tsan run.

## Reproduce

```bash
python3 scripts/evidence/raftpump/red_count.py   # Linux; rc 1 on devel (2 and 4 syncs, target 1)
```

```bash
git apply scripts/evidence/raftpump/obs.patch   # counts; or proto.patch (prototype) or proto-count.patch (both)
```

Apply in a copy of the tree, then run `make -j8 all tests/faults/efsd`. Run plain and prototype trees
alternately with `RUN_SECONDS=60`.

```bash
EFS_EVIDENCE_PORTS=20100-20199 EFS_RAFTPUMP_OBS_DIR=<dir> python3 scripts/evidence/raftpump/load.py <patched tree>
```

```bash
python3 scripts/evidence/raftpump/summarize.py <dir>/obs-n2.txt <load start> <load end>
```

The scripts:
- `scripts/evidence/raftpump/load.py`: the three-member cluster, the mount and the load (RUN_SECONDS, default 70,
  THREADS).
- `scripts/evidence/raftpump/summarize.py`: per-member counts within the load window.
- `scripts/evidence/raftpump/obs.patch`: the counting patch.
- `scripts/evidence/raftpump/proto.patch`: the one-sync prototype.
- `scripts/evidence/raftpump/proto-count.patch`: the prototype with the counter.
- `scripts/evidence/raftpump/leader_syncs.py`: the pump's own `fdatasync()` calls on one member, used to check the
  leader.
- `scripts/evidence/raftpump/dc.patch` (step 0): `obs.patch` plus one record per frame of a pump pass (group, type,
  devel cohort, design eligibility, bytes, own `fdatasync()` calls) and per devel cohort close.
- `scripts/evidence/raftpump/design_count.py` (step 0): replays each pass under the section 5 design and counts its
  `fdatasync()` calls; its devel replay must equal the measured count.
- `load.py` takes `LEADERS=split` (group 0 led by node 1, group 2 by node 2) and `READERS=<n>` (reader threads,
  step 0b). Step 0b's rounds: `LEADERS=split` plain and gated-prototype trees alternately, three each; then
  `READERS=4` on the `dc.patch` tree twice, each followed by `design_count.py` on `obs-n{1,2,3}.txt`. Start each
  round only with no other cluster on the host and a 1-minute load under 2.
- All four patches are files in the repository and are never applied to `src/`.

Cleanup: `~/bin/edelete --force --delete <dir>` for the obs directory and the patched tree. `load.py` stops its
members itself.

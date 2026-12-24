# K387 with K484 and K502's first half: landing runs (Dec 23)

Items: [K387](../k/K387.md), [K484](../k/K484.md), [K502](../k/K502.md); 1.0.1 freeze row 7. Session hunt-k427.

**Verdict: lands with one named limit of K387's own, K524** (fable and the tech lead, Dec 23):
`k36_recovery` under ThreadSanitizer was red 4 of 19 times on head, 0 of 19 on base. Everything else run here passed or is
named below.

## What ran

- Head `434bd8121c8b` (`claude/trial-k387-k484-k500`), base `9f247620a` (the joined K500 tree). `devel`'s `src` and
  `include` equalled the base's when checked. Trees of head: `src` `38a51b5c4b5a`, `include` `06cfa6ad1a26`; the figures
  count for a landing only while these are what lands.
- Head differs from base in `src/client` and `include/efs/network.h` only: both arms run the same daemon source.
- ORCD, private clusters of three members on one host, loopback TCP, private libfuse 3.18.3, stores under
  `/data1/efs/runs/k387land`, gcc build. fstor007: `make -i test`, sanitizer lists. node9901: cells and measures. Both hosts
  were shared with other sessions.

## make -i test (fstor007, head then base)

888 commands on base, 904 on head, no count unexplained. Not passed on both: `test_cluster_stop.py`,
`test_rdma_memcheck.py` (NOTRUN: no cluster scripts, no valgrind header); base also `test_sparse_metadata.py` (NOTRUN, no
huge page). One red on head only: `test_node_probe_exchange.py short_read`, once.

That red is the product's race, not the harness's, and base has it too: the background probe can answer between `efs_client_node_reprobe()` returning and
`efs_client_nodes_wait_answer()` looking, and the read then gives up on a member that has just answered. With a 100 ms delay
at the top of `efs_client_nodes_wait_answer` the case fails 5 of 5 on head and on base; without it 0 of 340 on each. Both
functions and both callers (`src/client/read.c`) are production code; the harness only slices them. In POSIX terms
(K525): `read()` of a range that has one fragment left among the members held as up, while a second is on a member marked silent
that has just answered again, can return `EIO` although two good fragments are reachable; POSIX expects the bytes. Nothing
changes on disk and the next `read()` succeeds. The window is between two lock holds, microseconds. Not caused here. Seen in
`make -i test` on a plain build, not under ThreadSanitizer.

## Sanitizer lists (fstor007, head)

- AddressSanitizer: 174 run, 0 failed.
- ThreadSanitizer: 166 run, 2 failed: `tsan_tsd_destructor` (NOTRUN, the toolchain cannot show its case) and
  `k36_recovery` (K524, K387's own: head 4 of 19, base 0 of 19), below.
- 16 entries are new on each list against base, all from K387: eleven `waiter_cut_dial_closed*`, `waiter_cut_full_flush`,
  `k387_oneshot`, `put_retry_two_full`, `put_retry_two_full_held`, `put_retry_one_down_one_full`.
- `k106_accept_starved` under ThreadSanitizer (freeze page: ten of ten once K387 is in): 10 of 10 on head.

## The red: k36_recovery

red 4 of 19 times on head, 0 of 19 on base. It fails at `node 3 did not refuse one` (`tests/test_k36_recovery.py`).

In both failing mount logs read: node 3 restarts, a dial of mount A is reset, the mount records `node-full: node=3`, and
`node-full-ended: node=3` comes about 2 s later, after the `fsync()` under test. By source (`src/client/node_cache.c`,
checkout): a call to a member recorded full with no connection held gets no connection at once; the same call starts the
probe that ends the state. So the first call after an idle spell is refused although the member is up.

In POSIX terms: `fsync()` returns 0 with the stripe durable on two of three members and marked for rebuild. The third
copy is not counted, so nothing is lost; one proof is skipped, the rebuild rewrites a fragment, and the test's refusal of
a damaged copy is not exercised. No product code was changed for it.

After the ruling, tests only:

- `test_k36_recovery.py` writes through mount A until a write is durable on all three, then runs the damaged-fragment case:
  under ThreadSanitizer 20 of 20 pass on head and 5 of 5 on base;
  with the refusal of a damaged fragment taken out of the server, 3 of 3 plain runs fail with "node 3 did not refuse one".
- `test_node_waiter_cut.py dial_closed_reset` pins today's limit: after a reset dial with no connection held, the next
  call to a member that is up again gets no connection. `test_data_commit.c` asserts the other half: with no connection to
  one member `fsync()` commits on the other two, marks the stripe and returns 0. Both pass (fstor007, plain build).

## Member cells (node9901, three rounds, arms alternating): 18 of 18 rc 0

Frozen = `K106_HOLD=60 K106_META=1 K106_TRUNC=1`; killed = the same load, member killed instead of stopped, hold 20 s;
stalled = `test_k109_stalled_member_unmount.py`. No operation failed, no down mark, no away line in any frozen or killed run.
`truncate()` and `fallocate()` ran in every frozen run (7,500 to 9,000 of each). Each frozen run cut waiters once
(`node-waiter-cut: node=3`).

Degraded acknowledgements at unmount (`no-spare`; every other reason 0), longest operation:

| Round | frozen head | frozen base | killed head | killed base |
|---|---|---|---|---|
| 1 | 13,178; 5.6 s | 15,384; 5.6 s | 11,092; 1.3 s | 8,674; 6.7 s |
| 2 | 14,962; 7.1 s | 12,642; 7.1 s | 11,231; 1.3 s | 7,809; 7.5 s |
| 3 | 12,552; 5.6 s | 14,557; 5.6 s | 10,679; 1.3 s | 10,286; 1.3 s |

K510's `K106_TRUNC` (`ae5a02d6d1`) together with `K106_META` gets `ENOENT` from every `truncate()` and `fallocate()`: the
metadata calls rename and unlink the file first. These runs used a copy with the two calls swapped.

## 12 mounts at one connection (node9901)

`scripts/evidence/k387/twelve_conn_cell.py`: each mount reaches each member through its own proxy, which after 40 s idle
allows one connection; all 12 `write()` 4 MiB and `fsync()` at once, then keep the file open 10 s.

| Arm | `write()`+`fsync()` | Delegation asks/s, all mounts | Member CPU, % of one core | Degraded, down marks |
|---|---|---|---|---|
| head, 1 connection, 3 runs | 0.23 to 0.96 s, no error | 239 to 240, none parked | 3.3 to 3.7 / 1.0 / 1.0 | 0, 0 |
| head, no limit, 1 run | 0.42 to 0.45 s, no error | 26, parked | 0.8 / 0.9 / 0.7 | 0, 0 |
| base, 1 connection, 1 run | `EIO` on 12 of 12 after 61 to 121 s | 2.5 | 0.6 / 0.5 / 0.5 | no totals printed, 0 |

The member at 3.3 to 3.7 % led both metadata groups; in the no-limit run the two leaders were on two members.

## Restart measure (node9901, 12 mounts, connection limit 128, member 3 restarted under load)

Both arms built with `EFS_SERVER_MAX_CONNS` 128 and one private client line per successful background probe. 4 writers a
mount, 90 s after the member is back. Order: base, head, head, base, base, head.

| Run | Writer calls | Failed | Stores on two for member 3 after it listens: before / after that mount's first probe |
|---|---|---|---|
| head 1 | 86,440 | 0 | 0 / 0 |
| head 2 | 90,630 | 0 | 0 / 0 |
| head 3 | 79,290 | 0 | 1,123 / 0 (last at 3.5 s) |
| base 1 | 10,231 | 188 `EIO` | 123 / 1,316 (last at 91 s) |
| base 2 | 7,495 | 208 `EIO` | 159 / 1,526 (last at 94 s) |
| base 3 | 8,065 | 200 `EIO` | 197 / 923 (last at 94 s) |

Base's failed calls: `fsync()` 546, `close()` 46, `write()` 3, `open()` 1. No down mark in any run. Longest call: head 3.7
to 15.6 s, base 14.3 to 31.6 s. head 1's cell counted 4 stores on two after the restart, where the per-mount log read finds 0:
the two count from different instants (member started, member listening).

## Degraded acknowledgements at unmount

The mounts' own `efs: degraded acknowledgements at unmount` lines, summed over the 12 mounts of a run. `unreachable`,
`none`, `hard` and `budget` were 0 in every run that printed the line.

| Run | `no-spare` | `busy` |
|---|---|---|
| restart, head 1 / 2 / 3 | 15 / 77 / 1,719 | 0 / 0 / 0 |
| restart, base 1 / 2 / 3 | 5,984 / 5,499 / 5,790 | 516 / 468 / 648 |
| one connection, head, 3 runs | 0 | 0 |
| no limit, head, 1 run | 0 | 0 |
| one connection, base, 1 run | no line in any of the 12 logs | |

Per GiB the writers wrote (successful 1 MiB `write()` calls), two-copy acknowledgements: head 0.89 / 4.35 / 111
(1,811 in 50.1 GiB, 36 per GiB), base 3,256 / 4,079 / 4,087 (18,905 in 5.0 GiB, 3,755 per GiB). Without a restart, on a
healthy cluster, head had none: all reasons 0 in the no-limit run above (12 mounts).

Base wrote far less in the restart runs (about a tenth of head's calls), so its totals are of a much smaller load.

## Reproduce

Scripts: `scripts/evidence/k387/twelve_conn_cell.py`, `scripts/evidence/k387/limit_restart_cell.py`, `scripts/evidence/k387/landing/env.sh`, `scripts/evidence/k387/landing/cells.sh`, `scripts/evidence/k387/landing/conn12.sh`, `scripts/evidence/k387/landing/k106.sh`, `scripts/evidence/k387/landing/k36.sh`, `scripts/evidence/k387/landing/make_cells.py`, `scripts/evidence/k387/landing/rt.sh`, `scripts/evidence/k387/landing/rtpatch.sh`, `scripts/evidence/k387/landing/rtsum.py`.

Build both commits in their own trees with `make all tests/faults/efsd` (and `tests/faults/fullwait-client`,
`tests/live/k201_committed_read` for the lists). The drivers are in `scripts/evidence/k387/landing/`; `env.sh` names the
tree and store paths, change them there and at the top of each script. All run from a screen under a tracker hold.

- Lists: `. env.sh; arm head; make -i test`, then `scripts/test_compare.py BASE.log HEAD.log`;
  `tests/sanitizer_check.sh asan|tsan`; `k36.sh`; `k106.sh`; the changed test and its control, `scripts/evidence/k387/landing/k36new.sh`.
- Cells: `python3 scripts/evidence/k387/landing/make_cells.py` in each tree, then `bash cells.sh`.
- One connection: `bash conn12.sh` (base needs `tests/k387_conn_cell.py` and `tests/test_k484_mount_full.py` copied in).
- Restart: `bash rtpatch.sh TREE` on a copy of each tree, rebuild, `bash rt.sh`, then `python3 rtsum.py`.

Kept: `/data1/efs/runs/k387land` on fstor007 (`head`, `base`, `tmp`) and on node9901 (`cells*`, `conn12`, `rt*`). Source
trees under `~/orcd/scratch/efs/`: `434bd8121c-k387`, `9f247620a-k387base`, `434bd8121c-rt2`, `9f247620a-rt2`, and the two
partial uploads `*-k387rt`.

Not run: RDMA, POSIX suites (the 1.0.1 gate's), a `make -i test` on a later `devel`.

## On the merged head (`claude/k387-landing`, on the K508 landing and the pair; fstor007)

- **K387 and K465 together (fable, Dec 23: accepted).** `stat()` (a metadata read with no deadline of its own) while every voter refuses
  new connections for ever: on K387's base the call ended after 15 pauses, under 12 s. With K465 on `devel` it gets one
  30 s end, and it now returns the error after 41 pauses, 30.0 s. `test_metadata_retry_budget.py` pins that figure. The
  case where the voters are full for 3 s is unchanged (success after 3.15 s).
  The program gets `EIO`, never `EBUSY`. Pauses: 50, 100, 200, 400, then 800 ms 36 times and 450 ms, 30.0 s in all. Before fable's
  second ruling the last pause ran past the end (30.35 s): `rpc_writer_retry_pause` now clips a pause to the wait scope's
  absolute end, for K465's calls too. A voter with room again after 20 s: the same call succeeds at
  20.75 s. The `node-full:` line now says "at its connection limit or restarting" (message text only);
  `test_node_waiter_cut.py` asserts it.
- Harnesses adapted: that test, `test_node_waiter_cut.py` (one `efs_wait_cancelled`), `test_k465_long_listing.py` (a stub for
  the paced checkout).
- Units that read the four changed client files, at `248eede334`: 213 of 214; `test_k508_cut_unconditional.py` is red on
  `claude/k508-landing` `1ade1d678` alone (`-Werror=misleading-indentation` in its harness). At `41e2c481c`: the other 170
  C binaries and long slicers all pass, and `waiter_cut_dial_closed_reset` under ASan and TSan. No full list.
- Release gate, both measures in one command: `scripts/evidence/k387/gate.sh` (group `K387C`). One pass at `248eede334`
  with the script as committed, 191 s: 12 mounts no failed mount, restart 0 of 86,265 writer calls, the limit reached by
  12 of 12 mounts.
- Two-copy acknowledgements in the restart round, all `no-spare`: 4,645 in 14.5 GiB (321 per GiB) and 1,994 in 16.8 GiB
  (118 per GiB), one run each. Higher than the trial's 36 and far below base's 3,755; different tree and runs.

## K502's first half (fable, Dec 23: may land with K387 with the two items below)

- Red run (fstor007, `f5ef241429`): `test_node_waiter_cut.py full_flush` passes; with the early reap taken out of
  `conn_reap_idle_locked` (a full member's idle limit set back to `EFS_CLIENT_CONN_IDLE_MS`) it fails:
  ``main: Assertion `destroyed==2&&HELD()==1&&g_client.conn[0][2]==c[2]' failed``.
- Mounted figure, **not run yet** (goes with the member cells, same hold): row K502's procedure once on the base and once on
  this head, one host: time until the second mount's first call at the full member succeeds, and the connections the first
  mount holds before and after. Three alternating rounds if the first pair is close. No bound asserted.
- **Limit of this half.** `conn_reap_idle_locked` runs only from `efs_client_conn_get` and `efs_client_conn_release`, so a
  mount that makes no call to that member gives nothing back. By source, what a second mount gets then: a new `mount` fails
  at its start bound naming the connection limit (K484); a mounted one goes to another voter, `fsync()` stores on two when
  one member is full, and a metadata call with every voter full ends at 30 s with `EIO`. Closed by K502's second half
  (the member asks for connections back).

## What the clipped pause reaches (`rpc_writer_retry_pause`, every retry pause of the client)

A pause is clipped to what is left of the thread's wait-scope end, when that end is absolute and not yet passed. Scopes
entered with the thread deadline behave as before. Newly clipped: metadata reads with K465's own end (`stat()`, lookup,
`readlink()`, `getxattr()`, `listxattr()`) and `getchunks` by file id; the resends of `chmod()`, `chown()`, `utimensat()`;
append reserve and idle publish; delegation attribute steps and open attach with their own end; write-back, replay and
PUT-pool jobs that carry one. No fast loop at the end: `test_metadata_retry_budget.py` sweeps the cost of a try from 0 to
40 ms and counts the tries in the last second.

**The bound is 30 s plus at most the try that was running** (fable, Dec 23): a try is not cut short by this, and once the
end is reached no pause follows it (`rpc_writer_retry_pause` returns at once with the same value as before, so the
caller's own check ends the call; `getchunks` on a silent cluster stays `EIO`).

Sanitizer entry for `progress.c`: `k171_progress`.

Inside the pair's `follow_only` request scope (`LL_REQUEST`, around every handler) `efs_wait_scope_end_ms()` returns 0,
none: it is entered with no end and has no parent, so neither the clip nor the zero pause acts on it. A metadata read in
a request opens its own inner scope with the request's end (K465, K518), and there the end is that one.

## Two-copy chunks in the restart round, head against trial (Dec 23, fstor007, alternating, three rounds each)

Cell `limit_restart_cell.py`, 12 mounts, limit 128, both trees with `rtpatch.sh`, driver `scripts/evidence/k387/landing/rt6.sh`, counts by `scripts/evidence/k387/landing/rt2rt.py`; driver run order head, trial, trial,
head, head, trial; the mounts chose their transport (their logs show RDMA counters). 0 failed writer calls in all six.

| round | head `7bc9137aae`: chunks, per GiB | trial `25ae5e1746`: chunks, per GiB |
|---|---|---|
| 1 | 1,095, 72 | 2,187, 128 |
| 2 | 3,444, 193 | 603, 34 |
| 3 | 4,302, 227 | 6,429, 349 |

The spreads overlap: **no difference between head and trial is shown.** The earlier 321 against 36 was one run each.

**What `no-spare` is** (all chunks but one, which is `busy`): the named member did not acknowledge its fragment and there is
no fourth member to take it, so the chunk is published on two and marked for rebuild. The missing member is member 3, the
restarted one, with the mount's marks `D` (a dial refused while it was not listening) and `A` (an upload to it failed),
from before it listens again to 30 s after; no line carries `F` (at its limit) among the ten largest groups of any round.
**The exception, a member that was not restarted** (head round 3, one mount, kept in `/data1/efs/runs/k387land/rt3/head-3` on
fstor007; times UTC, Dec 23):
- 400 lines name member 1 (383 marked `A`, 17 `DA`; 400 is the mount's line cap, 92 more lines are suppressed and name no
  member), from 22:42:28.010 to 22:42:34.074. Just before: `put-early-exit` with no acknowledgement and
  `retry type=43 why=send` at 22:42:27.6.
- Member 1 was at its connection limit then (`accept-starved: set ... live_conns=128`, on and off from 22:42:02 to past
  22:42:35, leadership handed away each time). No line says why that one `PUT` failed or why the mount marked the member `A`
  and not `F`: **not traced**. Excluded: a restart of member 1.
- Repair: the members logged `rebuilt` on member 1 for 131 of the 400 chunk versions, 22:42:28.665 to 22:42:34.057. The
  other 269 have no line because they were replaced: the writers rewrite the same files, the 400 versions sit at 32 chunk
  positions of 4 files, and publishing a new version deletes the old one's mark with no log line (`degraded_retire` in
  `meta_apply/publish.c`). The repair line itself is not capped or sampled (only a full log queue drops it: 5 lines
  counted on member 1, none on the others).
- **No chunk was left marked.** On a copy of the three stores (`/data1/efs/runs/k387land/recount`), members of the head's
  fault build at the stock limit, no mount: `efs-mgmt status 127.0.0.1:37949` gave `Degraded chunks: 0` with repair held
  (`EFS_FAULT_REBUILD_SAMPLE_HOLD`, at 30 and 45 s) and for 180 s after release, `rebuilt=0 retired=0 failures=0`,
  48 MiB of files still stored. This counts metadata marks; fragments were not read back.
- Like it elsewhere: lines for a member nobody restarted also appear in `g2` (merged head `248eede334`, one mount, 382 lines,
  same `put-early-exit` then `A`), and in the earlier 12-mount rounds at limit 128 with no restart, on devel
  (`k387load/devel-c128-*`, up to 257 lines a round) and on the trial (`trial-c128-*`, up to 245); none at the stock limit. None in
  trial rounds 1 to 3 or head rounds 1 and 2 of the restart cell. So it is not new in the merged head; the member cells of the
  gate look for it.

Line counts are capped; the totals are the unmount totals. Two short unit builds of mine ran on the host during the rounds.

## `devel` `89c55a73d` (K508) merged: `562a88960b` (Dec 23, fstor007)

One conflict, the sanitizer list counts: asan 176, tsan 168. `make -j8 -i -Otarget test`: rc 0, no `(ignored)` line.
`k171_progress` tsan and asan rc 0; `test_make_test_recipe.py` PASS; `make docs-check` rc 0. Not run on this head: the rest
of both sanitizer lists, `test-long`, member cells, the two-copy rounds. K497 is still to come on top.

## Joined with the pair and K497: `56113a5b2c` (Dec 23)

`db8b21a518` (= pair `469b57ff91`; hand edit only in `efs_fuse/main.c`, the generated `diagnostics.md` rebuilt) then
`c3bfd47ee0` (`claude/k497-landing`, merged without conflict). On fstor007:
- `db8b21a518`, `make -j8 -i -Otarget test`: rc 0, two `(ignored)` lines, `test_k410_setattr_busy.py` and
  `test_k518_lock_window.py`.
- `56113a5b2c`: Linux build rc 0; 200 sliced units, 2 failed, the same two. `make test` not run on it (no long run yet).
- Both fail alone on `469b57ff91` and on `c3bfd47ee0`: the harness does not compile, `implicit declaration of function
  'LL_REPLACED'`. **The pair's own red, not this join's.**

## Final head: `932b1a2465` (`claude/final-join-pair` `cfae126f87` merged, Dec 23)

`src` and `include` are those of `56113a5b2c`: patch-id `03835d211f` over `devel` `fc7ac42ce`, both heads. One conflict,
`sanitizer_run.py`: the lists hold 176 (asan) and 168 (tsan), 16 over the pair's 160 and 152. On the Mac, the tests that
slice `ll_run.c`: `k226_record_lock_release`, `k398_fsync_fence`, `k410_setattr_busy`, `k518_lock_window`,
`posix_sparse_seek_boundary`, `read_refs_window`, `k171_progress` PASS; `k398_reformat` (needs a store) and
`k414_boot_bound` (needs FUSE) on Linux. Restart-cell driver: `scripts/evidence/k387/landing/rt3arm.sh`.

Member cells on fstor007, source of `56113a5b2c` (tree `96e31b7518`): `cell_frozen.py` rc 0 (106,428 ops, 0 errors, longest
`fsync()` 5.6 s), `cell_killed.py` rc 0 (60,160 ops, 0 errors), `test_k109_stalled_member_unmount.py` rc 0; no member
marked down.

## Restart cell on the final source: two-copy and K502's figure (node9900 held alone, Dec 23)

`rt3arm.sh 96e31b7518`, 12 mounts, limit 128, member 3 restarted; three arms alternating, three rounds each: **head**
(source of `56113a5b2c`), **base** `c3bfd47ee0` (the same without K387, K484, K502), **trial** `25ae5e1746` (K387 without
K502's half, older `devel`). `k398_reformat` and `k414_boot_bound` PASS on fstor007 at `7b9faabe04`.

| rounds 1, 2, 3 | head | base | trial |
|---|---|---|---|
| failed writer calls | 0, 0, 0 | 249, 271, 250 | 0, 0, 0 |
| writer calls | 94,295, 73,955, 98,300 | 9,422, 9,480, 8,256 | 89,230, 91,480, 95,230 |
| two-copy chunks per GiB | 85, 373, 167 | 3,412, 4,532, 3,906 | 223, 191, 142 |
| longest wait of a mount for a first connection to the returned member, s | 4.7, 16.1, 3.6 | 4.2, 3.0, 0.6 | 15.5, 12.0, 9.0 |
| longest time without one, of 90 s | 4.7, 16.1, 3.6 | 5.4, 4.8, 9.5 | 15.5, 11.9, 8.9 |
| connections to it per mount, median, before the restart / at 90 s | 8.5/7.5, 8.5/7.5, 8/7.5 | 4/7, 9/7, 9/7 | 8/8.5, 6/7, 7.5/7 |

- Base's failed calls: `fsync()` `EIO` 719, `close()` `EIO` 44, `write()` `EIO` 4, `open()` `EIO` 2 and `EBUSY` 1.
- Two-copy: head and trial overlap; base is ten or more times higher (and writes a tenth as much).
- **K502's measure** ("every mount has a connection to the returned member as soon as without the fix", the row's cell): every
  mount got one in all nine rounds. **Not shown equal to base**: head's longest wait is above base's in all three rounds,
  by first connection (one round 16.1 s). By time without a connection the ranges overlap. Against the trial's three it is
  lower in two rounds, higher in one. The row's earlier figure without the half was 31 to 71 s. No bound asserted.

## Full gate on the final head (fstor007, `7b9faabe04` = `932b1a2465` plus page lines, Dec 23, gcc 11.5.0)

- `make -j8 -i -Otarget test`: rc 0, no `(ignored)` line.
- `sanitizer_check.sh asan`: PASS, 176 run, 0 failed.
- `sanitizer_check.sh tsan`: 168 run, 167 passed, `tsan_tsd_destructor` **NOTRUN** ("this toolchain does not show the
  case"), which the runner counts as failed. The same on `cfae126f87` without this branch.
- Among the tsan entries: `k171_progress`, `k387_checkout_order`, `k387_oneshot`, `k465_read_cap`, `waiter_cut_*` (the
  `node_cache.c` cases, `full_flush` and `dial_closed*` with them).

**fable (Dec 23): the half lands.** K502's mounted measure is **not shown either way at 8 connections per mount; no bound asserted; one round 16.1 s, under the
30 s budget and without a failed call** (fable: the base's mounts made a tenth of the calls, so the fair
arm is the trial). The row stays open for its second half (1.2), whose cell needs mounts holding many idle connections to
the full member, or the measure says nothing again.

## Joined onto `coord/land-join` `bddc186cca`: `17d871b6db` (`claude/k387-on-join`, fstor007, Dec 23)

No conflict. Against `9950636de9`, `src`, `include` and `tests` differ by K508's line in `write.c` and its 11 test lines.
- `make -j8 -i -Otarget test`: rc 0, no `(ignored)` line. `test_k38_stale_span_replay.py` alone: rc 0.
- Every sanitizer entry that slices `src/client/write.c`, by name: TSan 14 + 24 run, ASan 14 + 26 run, 0 failed.
- `k106_accept_starved` under TSan: 10 of 10.
- On the Mac: `test_sanitizer_run.py`, `test_make_test_recipe.py`, `test_env_inventory.py`, `gen_settings.py --check`,
  `docs-check` rc 0; the lists hold 176 (ASan) and 168 (TSan).

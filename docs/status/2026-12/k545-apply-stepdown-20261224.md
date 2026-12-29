# K545: a leader that cannot apply gives the group up (design and red unit, Dec 24 2026)

For 1.0.2. Nothing here lands before the 1.0.1 cut. fable accepted the direction; the change is on `claude/k545-apply-stepdown`, not merged. Source: devel `03dab82519`. Row: [K545](../k/K545.md).

## Where it stops (by source)

1. A failed flush or compaction sets `io_failed` in the metadata store (`src/kv/kv_compact.c`); only a restart clears it. Every later `lsm_batch` returns `EFS_ERR_IO` (`src/kv/kv_lsm.c`).
2. `host_apply` (`src/server/raft_host.c`) ends each entry with a batch that writes the apply cursor, so every entry now returns `EFS_ERR_IO`. An unreadable block met while applying returns the same.
3. `apply_committed` (`src/raft/raft.c`) returns without moving `last_applied` and retries the same entry on later messages.
4. The leader keeps leading: heartbeats and check-quorum need no apply, and the backlog exit (`low_capacity`: committed minus applied at 3/4 of `max_unapplied`) is not reached, because clients wait 30 s per call and add little. So no other member is elected.

Only an entry that cannot be decoded (`host_mark_incompatible`) makes a leader step down today.

## Red unit

`test_k545_apply_eio_leader_gives_up` in `tests/test_raft.c`, commit `ee2c19cd07`: three members, the leader's apply returns `EFS_ERR_IO`. On devel it keeps the group. On the Mac, without the Linux-only logger:

```bash
S=$(mktemp -d); printf '#include <stdarg.h>\n#include <stdio.h>\nvoid efs_telemetry_log(int l,const char*f,...){va_list a;va_start(a,f);(void)l;vfprintf(stderr,f,a);va_end(a);}\n' > $S/stub.c
for f in blake3 blake3_dispatch blake3_portable blake3_neon; do cc -c -Ideps/blake3 deps/blake3/$f.c -o $S/$f.o; done
cc -D_GNU_SOURCE -Iinclude -Isrc/common -Isrc/raft -Ideps/blake3 -o $S/t tests/test_raft.c src/raft/{raft,raft_mem,raft_log,raft_disk}.c src/common/{batch_obs,metrics,common,checksum}.c $S/stub.c $S/blake3*.o && $S/t test_k545_apply_eio_leader_gives_up
```

Devel: 4 failures (two checks in two fixture modes). With the change: the case passes and the whole `test_raft` is OK (Mac, no sanitizer).

## The change

- `apply_committed` (`src/raft/raft.c`) remembers whether the last apply returned `EFS_ERR_IO` and prints one line when that changes.
- On a leader the first failed apply read ends the lead in the same call (`leader steps down: apply-failed at index=N`). The member holds its own campaigns and retries the entry; tries two and three are made as a follower.
- A leader whose log append fails with `EFS_ERR_IO` leaves in the same call and is fenced by the follower's path (`append-failed`): no campaign, and no further proposal until a restart. Every sticky failure of the disk log is `EFS_ERR_IO` (`log_write_locked`, `raft_log.c`). A single-member group is left as it is.
- The dwell of four election timeouts remains only for causes that are neither a failed read nor a failed append (`ENOMEM`, KV pressure).
- "Works again" after a read that failed once: the same entry applies at a later try. The member may then lead again, without a restart.
- `host_read_index` and `host_read_index_pair` (`src/server/raft_host.c`) refuse with `EFS_ERR_NOT_PRIMARY` while any group's apply has failed.
- The member still votes and still stores log entries, so the other two commit and apply.

## 1. What the member answers as a follower

Rule: a member with a failed apply answers no linearizable read, in any group (the two groups share one store). A group whose apply failed cannot reach a new read index anyway (its applied index stays below the commit index). The hole is the other group: with nothing left to apply it would answer from the failed store. Red unit `tests/test_k545_reads_refused.py` (`2c0df076d7`), green with the check.

The other read handlers prove through `host_read_index` first (getattr, readlink, lookup, readdir, getchunks, writer and lane views, xattr, locks, recovery scan, pack reads, query), and a follower's proof returns only once its applied index reaches the leader's (`host_wait_applied_mode`). Static reading (a delegated audit, not run). What still answers from the store without that proof, in `src/server/raft_host.c`:

| function | answers | note |
|---|---|---|
| `host_remove_reply` | inode attributes on a replayed remove | the removed inode's group may not be the proven one. Gated: a failed member answers with the number only, as when the row is gone |
| `server_raft_host_ledger_count` | put-orphan pending count | diagnostic-sized; not gated |
| `server_raft_host_status`, `server_raft_host_kv_digest` | salt, has-root, raw row digest | status and diagnostics, meant to answer |
| `host_publication_committed` | publication verdict | leader only; its caller takes `host_read_index` first, so only a failure inside that request slips through |

Also open: only `EFS_ERR_IO` sets the flag, so another apply error that stalls a group leaves the idle group answering unless that error halts it (K507's halt, owed above).

## 2. What bounds its log

It stores entries and never applies them, so its own snapshot point never moves and its log is not cut. A follower refuses an AppendEntries that would hold more than `max_unapplied` entries past `last_applied`, keeps what it has and prints `raft: group=N AE busy: unapplied=... max=...` (`on_append`, `src/raft/raft.c`); a leader refuses new proposals at the same bound. `max_unapplied` is `mem_budget / 256`, never under 256 (`efs_raft_unapplied_cap`): 524,288 per group for the 128 MiB budget of a host with 2 GiB or more.

**In bytes (correcting an earlier line here that said 2 TiB in memory).** Memory is bounded: the disk store keeps command bytes only as a cache of `RAFT_COMMAND_CACHE_BYTES`, **2 MiB** per group (`cache_trim`, `src/raft/raft_disk.c`; `src/raft/raft_log.c` re-reads an evicted command from its frame). What grows with the count is the per-entry index, `struct raft_log_ent`, under 100 bytes each: under 50 MiB at 524,288. **The drive is not bounded in bytes**: the count is of entries, and a command on the wire may be 4 MiB (`EFS_WIRE_RAFT_MAX_CMD`), so the largest case is 2 TiB of log, cut only after entries apply. A byte bound beside the count, in the same `on_append` check, would close that; not built.

**The drive, by source.** The raft log honours **no** free-space floor: `log_write_locked` and `log_reserve_locked` (`src/raft/raft_log.c`) only try to allocate and write. When the drive fills, a failed write sets `io_failed`, which stays until a restart and covers every group on the member, and the raft core fences its storage (`fence_storage`: follower, no campaigns). The log is in `mdraft/log` under the metadata storage path, by default the first fragment root.

The fragment store does have a floor, `efs_storage_phys_floor` (5 % of the filesystem or 1 GiB, plus 256 MiB), enforced by `server_phys_admit_locked`. **Reusing it for the log is not safe:** a full fragment store stops *at* that floor, so every member would then refuse every log entry, and the `unlink` that would free space could not commit. No floor for the log is built (ruled, Dec 24); the tech lead's row carries the drive case.

At real entry sizes (a few hundred bytes) the entry bound is reached at a few hundred MiB of log. **Devel has the same state for the same time:** a member whose apply fails there stores and never applies until `AE busy` at the same entry bound. It is an old limit.

**A snapshot image and a failed store.** Before: `host_snap_chunk` took the image and imported it into that store. Now it answers `EFS_ERR_STORE` (BUSY until Dec 26, see "What came after the second reading"). An import already running when the failure starts still finishes, and the member stays failed: a later good apply no longer ends the state (`apply_lost`, `src/raft/raft.c`), until a restart; the line names `efsd --rebuild-kv`. Red `test_k545_import_keeps_failed_state`. The flag is in memory only. **For K507 (`claude/k507-devel`, not this branch):** there a finishing import clears a damaged store's halt too (the W130 healing block does not look at `halt_txn == EFS_ERR_STORE`); sent to that session. The log line should name `efsd --rebuild-kv` once K548 exists. Red `test_k545_image_refused`.

**What "AE busy" does to the leader** (by source): the reply sets `peer_busy_until` two heartbeats ahead (100 ms) and moves `next_index` back to the proven prefix only; until then `send_ae` sends that peer no entries, only the heartbeat. So it is not a tight loop: at most one refused batch (up to 1 MiB, `EFS_RAFT_AE_BYTES`) per 100 ms. It stays a follower that is behind. It does not hold back the leader's log cut: the leader snapshots at its **own** applied index (`efs_raft_snapshot`) once per 512 MiB of commands (`EFS_RAFT_SNAP_BYTES`) and keeps that window for appends. A follower that falls behind the window is sent a snapshot image; what a member with a failed apply does with one is traced below (Dec 26).

## 3. Retrying a part-failed apply

Safe for the store. `host_apply` stages every write of an entry in one apply scope (`efs_kv_lsm_apply_begin`), and `efs_kv_lsm_apply_end` writes them together with the apply cursor as one `lsm_batch`, one WAL record; on any failure nothing is written. If the WAL record is written but the memory table refuses it, `io_failed` is set and only a restart, which replays the whole record, clears it. Process state outside the store (counter notes, the GC pending list) is aborted or separate (`docs/how-it-works/apply-visibility.md`); not audited here.

## 4. The step-down line

```
raft: group=N apply fails with an I/O error; this member does not lead until it works at index=I
raft: group=N leader steps down: apply-failed for T ticks (pressure=0 applied=A commit=C)
```

The first prints only when the state changes (`apply works again at index=I` when it clears). A leader also prints its usual `leader steps down ... why=apply-failed` line. The wait is `4 * election_ticks` = 400 ticks of 5 ms: 2 s at the default, then an election (0.5 to 1 s). Shown so far by `test_raft`, not by `efsd`.

**What a caller could see through the replayed remove, before the gate:** nothing. Only the unlink paths call `host_remove_reply`. The reply carries the inode (mode, link count, size, times), but `efs_client_rpc_unlink` (`src/client/inode_rpc.c`) reads only `r.status`, and `unlink()`/`rmdir()` return 0 or an errno. The stale fields reached the wire and no syscall.

## The member-wide gate

A member halted for its store: a failed apply in any group, or a damaged row in any group (`host_store_failed`; K507's `host_store_damaged` marks the damaged row, so it is covered when the two meet). Such a member:

- refuses every linearizable read, so it judges no inode (`inode_reaped`, `recovery_prove`);
- runs no reclaim deletion: the journaled record stays (`deleter_main`);
- does not report reclaim recovery complete: the walk stops, waits, and scans from the start once the store works (`recover_main`).

Red units `tests/test_k545_halted_member.py` (`b9283e6e8d`), green with `e963e23bd4`. Not covered by this gate: recovery recovering from a **sound** member's 60 s without a provable read (K546's page), and the pack object read of a member that falls back to a voter.

## The two at-once step-downs

Units (red at `41d516a751`; both edited after that commit, then run red again against its `raft.c`, green with the fix): `test_k545_first_failed_read_steps_down` and `test_k545_append_failed_leader_leaves` in `tests/test_raft.c`.

**Election times while the read is held (a measurement, not a rule).** A follower's deadline is random in one to two election timeouts (`reset_election`), and a voter that heard the leader within its own timeout refuses; so with the default 500 ms expect about 0.5 to 1 s, longer after a refused round. The unit's figures are not the default's: heartbeat 10 ticks, election timeout 100 on the sick member and 120 and 140 on the others (so that member 0 wins at boot), 5 ms a tick, the same on the Mac and Linux: the others elect after 199 ticks (1.0 s) in the group whose apply read blocks and after 169 ticks (0.85 s) in the member's other group. The second figure rests on source, not on a cluster: the host's pump ticks both groups in one loop (`efs_raft_tick`, `src/server/raft_host.c`), and the apply runs inside it, so a blocked read stops both groups' heartbeats. The unit models that by ticking neither group of the sick member.

**The append unit's transport.** The test's `send_now` returns the peer's `efs_raft_recv` result, and `start_prevote` gives up on any send error but `EFS_ERR_AGAIN`, so a fenced member as first peer would stop every campaign. `host_send` returns only `OK` or `AGAIN`. The unit cuts the fenced member off for that reason. A real wire is shown only by the member cell, not run.

**What callers get (by source, not run).**

| call | answer |
|---|---|
| the one whose own append failed in `append_local` | `EIO`; the entry is not in the log. Not retried: `rpc_resolve_identified` acts only on `BUSY`/`NET` after a lost reply |
| **one whose entry was appended and whose disk sync then failed** (`efs_raft_propose_local`, then `efs_raft_disk_sync_release(_wait)`, `src/server/raft_host.c`) | **`EIO` for an entry that is in the leader's memory log, can be sent and can commit on the two followers.** `EIO` is not resolved by identity, so a repeat by the application can meet `EEXIST` or `ENOENT`. Old code, not changed here; a line for a row |
| an identified mutation (create, unlink, link) appended and not yet answered when the leader left | `host_wait_applied_mode` returns `BUSY` at its cap (2 s; 30 s for progress-only waits); the client resends the same identity, the member refuses at its read gate with `NOT_PRIMARY`, the client goes to another member, and `host_opid_replay` / `host_remove_replay` there answers from the receipt or runs it once |
| rename | resends inside one call keep the identity. **`efs_client_rename_at` itself calls again, under a new identity, when the call returns `BUSY`, `NET` or `NO_QUORUM`** (up to 8 tries inside the deadline): a first rename that committed and was not resolved can then answer `ENOENT` |
| create with `O_EXCL`, unlink | one call: no new identity. An unresolved outcome reaches the application as an error; its own repeat is a new operation |
| the same, past the client's 30 s | `EBUSY`/`EIO`, outcome unknown, as during any long election |
| `stat`, `readdir` on a member with a failed apply | `host_read_index` refuses with `NOT_PRIMARY`; another member serves them |
| `stat`, `readdir` on a member fenced after a failed append | a follower with no leader: `host_remote_cmd_impl` waits 400 ms for one, answers `NOT_PRIMARY` with no hint, and the client goes to another member. That holds for one reader: concurrent readers share a round (`host_remote_read_index`) and can time out with `BUSY`, on which the client stays with this member. For the member cell |

**Not stepped down: the member's other group.** After a failed apply read in one group the member refuses its own reads in both, and still leads the other group until that group's apply fails too. By source a follower's read there still gets its proof from this leader (`server_raft_host_submit`, `clen == 0`, is not gated). Whether that group's calls all get through is for the member cell.

`v1.0.0-alpha` has the same unfenced `append_local`. A failed deferred sync surfaces at the next append, which then fences.

**Linux (`fcstor004`, `e11f12f3e0` and base `03dab82519`), purpose and verdict: PASS for the units.** `test_raft` and the three `test_k545_*.py` units pass plain, under ASan+UBSan and under TSan with no report; the election figures are the same as on the Mac. Every test that slices `raft.c` or `raft_host.c`: 99 run, 3 red (`test_fault_units`, `test_k329_stat`, `test_k389_held_slice`), the same three as on the base. Joined with `claude/k507-devel` `17403cd593` (scratch `6cbd009937`): the same units, `test_k507_import_halt`, the five K507 C units and `test_k545_k507_joined` pass plain and under ASan; under TSan `test_k507_apply_time` and `test_k507_damaged_apply` report a race on those tests' own fault flag (`__wrap_pread` against the main thread), all else is clean. Joined: a 100 ms read error is applied after 2 tries (505 ms), no halt; a lasting one halts at try 5 after 2.0 s. No mounted or cluster case was run.

To reproduce, on a tree of the commit: `make -j all efsd libefs.a`, then `make tests/test_raft && ./tests/test_raft`, and `python3 tests/test_k545_reads_refused.py` (same for `halted_member`, `image_refused`); sanitizers with `CC="gcc -fsanitize=thread"` (or `address,undefined`), for the Python units through a `cc` shim of that command first in `PATH`; `EFS_STORE_ROOT` an owned directory on the data volume.

## With K507's apply part

K507 (`claude/k507-devel` `4334eeea85`) makes a failed block read during apply `EFS_ERR_IO` for passes 1 and 2 and `EFS_ERR_STORE` at pass 3, which halts the group (`host_mark_incompatible`) until a restart. K545 acts on `EFS_ERR_IO` only. Together, on one member:

| | leader | follower | reads |
|---|---|---|---|
| pass 1, 2 | steps down at pass 1 | state noted, holds campaigns | refused |
| pass 3 | halted: steps down at once, never campaigns | halted | must stay refused (see below) |
| after | until restart | until restart | refused |

- **The passes are not spaced today.** The entry is retried on every leader message (heartbeats are 50 ms apart) and `KV_APPLY_IO_PASSES 3` (`src/kv/kv_lsm.c:76`, used at `:82-86`) counts retries, not time; `kv_seg_apply_io_failed` (`src/kv/kv_seg.c`) keeps the count per block. By source a read error lasting about 100 ms halts the group until a restart.
- **Ruled (fable, Dec 24): spaced, by time, not by count.** A read error on the member's own block halts the group only when the same block has failed on every attempt across a stated time, with at least three attempts and the last no earlier than K545's dwell after the first: four election timeouts, 2.0 s at the default. A good read of that block in between clears the count. A block that does not validate (`PROTO`, and later a wrong sum under K506) halts at once. A member goes through: failed apply; steps down and refuses reads; halted for good if the block still fails after the dwell.
  Before the halt it behaves as above and retries once per election timeout: `apply_committed` skips the retry until `election_ticks` have passed (red `d3988d266a`, `test_k545_apply_retry_paced`; `test_follower_apply_retry` now waits a timeout between its retries). Only a successful apply ends the state. `test_follower_apply_retry` (from `2e89073851`, "a quiet follower does not stay unreadable until a new write") asserted the retry on the very next unchanged heartbeat; it now asserts no retry inside an election timeout and the same retry after it (its own commit on `claude/k545-landing`, `624e017550`).
  Lane 2's half is done on `claude/k507-devel` `226d5aa1ba`: the store keeps count and clock (`apply_io_dwell_ms`, 0 = 2000 ms, which equals the dwell at the default election timeout) and returns `IO` or `STORE` itself. The two branches are not merged or run together.
- A write error (`io_failed`) has no pass count, so it stays `EFS_ERR_IO` and K545 handles it.
- **Halted members:** covered by the member-wide gate above.
- `test_k507_apply_read` on `k507-devel` merged with this branch (clean merge, Mac): PASS, 18 of 600 rows not read, none accepted by `apply_end`.
- **K549's entry point:** `int efs_kv_lsm_damaged(struct efs_kv *kv)` (lane 2 sets it), read by the host at `attach_replica`, which then calls K507's `host_store_damaged` for the group.
- **K548:** K507's `host_store_damaged` stops asking for images and `host_snap_chunk` answers BUSY. That is the function K548 would change; to be agreed with lane 1 through the tech lead before either edits.

## The release wait found under K398 (a client row, not part of K545)

- `ll_release` (`src/client/efs_fuse/ll_run.c:519`) → `efs_delegation_detach` (`delegation.c:969-980`) → `reconcile(f, 0, CLOSE_DESCRIPTION)` for the last handle.
- `reconcile` asks the delegation view; with no voter connection `delegation_query` returns `EFS_ERR_NET` without sending (`src/client/inode_rpc.c:5613`).
- `reconcile` treats it as an election (`delegation.c:441`, `:628`) and retries until 30 s without progress. Nothing on the path looks at `session_fenced`.

Measured: 33.95 s (page `docs/status/2026-12/mount-close-exit-evidence-20261224.md` on branch `claude/mount-exit-evidence`).

## If every member is in that state

The group has no leader. Calls fail after the client's 30 s, as they do today, `raft-status` shows no leader and each member's log says why. A cause that goes away heals by the retry. `io_failed` does not go away: the members need a restart after the drive is repaired. A single-member group is left as it is.

## Which states stop the whole member

| state | member-wide | why |
|---|---|---|
| apply returns `EIO` (any group) | yes | the store, which both groups share, failed |
| damaged stored row (`damaged_row`); K507's halt (`host_store_damaged` sets it) | yes | the store holds something it cannot read |
| K549's halt at start | yes, **required of it**: it has to end in `host_store_damaged` | same |
| group halted for an entry it cannot apply (`UNSUPPORTED`, `TXN_FULL`, `TXN_VALUE`) | no, that group only | the entry is at fault, not the store: nothing was written, the other group's rows are whole. The halted group's reads are already refused (`read_proof_host_gate`), so it gives no verdict either |

## Callers while every member has failed

Every read start answers `EFS_ERR_NOT_PRIMARY` with no hint, the answer a client already gets during an election; it retries at its existing pace until its 30 s budget and returns `EIO`. By source only: the all-members cell has to show the end and the retry rate.

A first successful apply turns reads back on (`test_k545_apply_retry_paced` checks both edges; the line `apply works again` is printed there).

## A leader that cannot apply for `ENOMEM` (built, fable's ruling)

Before: only the 3/4-backlog exit, which light load never reaches, so the group's calls failed while the shortage lasted. Now it takes the same exit as `EIO` (four election timeouts) and the line names the cause: `leader steps down: apply-failed: no memory`. It does **not** feed `host_store_failed`: the store is sound, so reads keep their ordinary rule and reclaim goes on. If all three members are short of memory the group has no leader and each log says why. It is not paced: a passing shortage is retried on the next message. Red `eb4861b55f`, `test_k545_apply_nomem_leader_gives_up`.

## Which failures are retried more slowly

Only `EIO` (and, after an `EIO`, any refusal until a success): one election timeout, **500 ms** at the default, instead of the next leader message (50 ms). Every other code, `ENOMEM` included, is retried on the next message as before.

## Joined with K507

`claude/k545-k507-joined-scratch` (this branch merged with `claude/k507-devel` `226d5aa1ba`, clean; merged nowhere). Mac, no sanitizer: a real raft follower whose apply reads a real store through a failing `pread`, heartbeats in real time: a 100 ms error ends applied with no halt (2 attempts, 0.7 s); a lasting one halts at the 4th attempt after 2.1 s. `test_k507_apply_time` and the whole `test_raft` pass there.

## Linux, fcstor006 (shared host), no daemons of a cluster

Builds rc 0: `d16b30fb4a`, base `03dab82519`, and **a join with an old K507** (`claude/k507-devel` `226d5aa1ba`, not `db99d012e8` as written here before; one conflict in `host_snap_chunk`: both refusals kept). `test_raft` and the three host units pass plain, ASan+UBSan and TSan, on the branch and joined; the joined K545+K507 test passes all three ways with no report (100 ms error: applied, no halt; lasting: halt at try 5, 2.0 s). The first joined TSan run reported a race in the test's own fault flag, and the joined image unit did not compile; both were the tests (fixed `3d47d03fc0` and in the scratch). Every `tests/test_*.py` and unit that names `raft.c`, `raft_host.c` or `reclaim.c`: branch 109 run, 4 red; base 106, 3 red. The three reds in both trees were harnesses the sweep ran the wrong way, not results (see "The swept reds"); the fourth was `test_make_test_recipe` (the three new units were not in `make test`), fixed here. **Not run:** the member cells on both trees, the mounted case with calls resuming, the all-members case.

## The swept reds

| test | in the sweep | run as meant (`fcstor004`) |
|---|---|---|
| `test_fault_units` | NOTRUN: needs `K416_CC` and `K416_CPPFLAGS`, which `make test-fault-units` sets | `make test-fault-units`: base `03dab82519` 36 harnesses, 0 failed. **At `e11f12f3e0` two K389 cases of the fault build's `test_raft` were red**, from a guard the at-once step-down had put inside `send_ae`; fixed in `8e74e46207` |
| `test_k389_held_slice` | NOTRUN: needs a `make EFS_FAULTS=1` library | PASS, both trees |
| `test_k329_stat` | NOTRUN: a mounted three-member cell that takes a mode argument | run with the hold cells below |

## The group-hold hook

`EFS_FAULT_GROUP_APPLY_FILE` (K136, K149, K329 cells) answered `EFS_ERR_IO` for a member that only lags. With K545 that is a failed store: the member refuses every read and gives up its lead. The hook now defers the entry with `EFS_ERR_BUSY` before anything runs. A first form (`c20fc254ad`) set `BUSY` where the dispatch's result is read, which for most commands is a verdict: the member skipped the entry, and the K136 cell found its replicas differing. `EFS_FAULT_TXN_APPLY_FILE` stands for refused persistence and still answers `IO`.

## The member cell, base against this branch

PASS for the change. Lane 2's cell, `scripts/evidence/k543/unreadable_block_cell.py` with `read_fault.c` (`claude/k543-cell` `48857f94d413`, not on devel): three members over TCP, one mount, one block of a level 1 segment unreadable on the leader of both groups. `fcstor004` (shared with another session's cluster run, so times are not measurements), TCP, buffered mount, base `03dab82519` and `ee5d32a709`, one run each. The cell asserts only its setup and exits 0 whenever it completes; the verdict is read from its lines.

| | base `03dab82519` | `ee5d32a709` |
|---|---|---|
| `write`, `fsync`, `unlink` after the failed compaction | `EIO` after 30.00 s | ok, 0.02 s |
| held 190 s, after asking for the lead to move to the damaged member (the script's line says `leader placed at node 1`; on the branch the move was refused) | write, fsync, create, unlink `EIO` at 30 s, read at 30 to 60 s | all ok at 0.0 s for 191 s |
| the damaged member | keeps leading, applies nothing | `apply-failed` step-down in both groups 2 ms after the failed compaction; member 2 led both groups 0.8 s later (group 0 by its `became leader` line; group 2 by member 3 refusing `AE from=1 term=5`, that `became leader` line not printed); it follows, applies nothing, and its `applied` falls behind `commit` |
| made to lead again | leads, calls `EIO` | "could not be made to lead" (expected: it does not campaign) |

The branch's run made 20,000 more files with no error (longest 1.51 s); the compaction failed and the member stepped down during that run of creates. New mounts `by2` and `by3` failed with `resource busy` after the restart on the branch, `by1` on the base. The branch's two are within seconds of the next leader changes (17:17:58, 17:18:03); **Open:** lane 2 saw the same on a join with K507 (`807a3954db`, its cell): every change through the old mount succeeded, two new mounts failed with `resource busy` while the damaged member was up. So a new mount beside a damaged member is not shown to work.

Cause, by source and the clients' timings (no traced run yet): **this change causes it.** `host_read_index()`'s store-failed return (`src/server/raft_host.c`) is `NOT_PRIMARY` with no leader named. On the base the damaged member, as a follower behind on apply, waits about 0.4 s and names the leader (`host_follower_read_result()`, `src/server/read_proof.c`): its `by2` and `by3` mounted in 0.5 s. On this branch `session_command_reply()` (`src/client/inode_rpc.c`), told of no other member, asks member 1 again all eight times (3.95 s, as measured) and returns `BUSY`, which `main.c` does not retry (K484). The base's `by1` failure (7.15 s), with the damaged member leading, is consistent with eight `BUSY` answers from it. Made at `be95b230de`: the store-failed refusal names the leader when this member knows one, for one group and for a pair. `tests/test_k545_reads_refused.py` was red on the branch for a follower that knows the leader and is green now; with no leader known, or only itself, it names nobody. On fcstor008 (build of the commit) that test, the other two K545 units, `test_mkdir_admission_apply.py`, `test_readindex_pair.py` and `test_txn_read_authority.py` pass. Sanitizer entries: `readindex_pair` and `k379_trunc_unhosted` under ASan, `k379_trunc_unhosted` under TSan (`readindex_pair` is not a TSan entry), all pass. **Not run:** a new mount beside a damaged follower on a cluster.

To reproduce, per tree on a mount host: `git archive <commit>` into a new directory, the same of `48857f94d413 scripts/evidence/k543` over it, `make -j8 all tests/faults/efsd`, then `K543_AT=middle K543_LEAD=1 python3 scripts/evidence/k543/unreadable_block_cell.py` with `EFS_STORE_ROOT`, `TMPDIR` and `EFS_MOUNT_ROOT` set to owned directories and `EFS_FUSE_PREFIX` to the private libfuse.

## The command the log line names

The "installed over a failing store" line (`src/raft/raft.c`) names `efsd --rebuild-kv`. That flag does not exist yet (not on devel, not joined with K507): it is K548's. K545 should land with or after K548, or the words come out until then. K507's side of an import finishing on a damaged store is fixed there (`claude/k507-devel` `d3357dcaeb`, `test_k507_import_halt`; reported by that session, not run here).

## The group-hold cells and the fault units

| cells (`fcstor004`) | base `03dab82519` | `e11f12f3e0` (hook answers `IO`) | `8e74e46207` (hook answers `BUSY` late) | `ee5d32a709` |
|---|---|---|---|---|
| K329 lag | pass | fail | fail | pass |
| K329 busy, signal, silent | pass | pass | pass | pass |
| K149, K136 | pass | pass | fail | pass |

`make test-fault-units` at `bb2dd2edfc`: 36 harnesses run, 0 failed. ASan+UBSan and TSan of `test_raft` and the K545 units ran at `8e74e46207`, before the hook moved (the move is inside `#if EFS_FAULTS`).

## A malformed row is not a failed store; a failed store leaves every lead at once (Dec 26, rulings)

The join counted any `damaged_row` as a failed store, so a member with one group halted for a malformed row refused the
reads of its other group while still leading it, until `low_capacity`'s 400 ticks (`test_w130_dir_fault` "self
redirect", 3 of 10 under load, 0 of 10 on `81e91a0462c0`).

- `host_store_failed()` is now a failed apply, or a halt for an unreadable block or a failed KV WAL (`halt_txn`). A
  malformed stored row halts its own group only (W165); the member leads and serves the other one.
- The pump takes a failed member's leads on its next pass (`efs_raft_store_failed`, "leader steps down: store failed"),
  without the dwell. A single voter keeps the lead. Campaigns and TimeoutNow stay vetoed by the pressure call.
- **It stays a voter** (ruled Dec 26). It appends and acknowledges to its own synced log and never applies; it never
  leads. A follower whose own append or sync fails sends no acknowledgement: `log_sync` leaves `io_failed` set
  (`src/raft/raft_log.c`, `raft_log_defer_end`) and `recv_batch_finish` / `on_ae_req` fence the group
  (`fence_storage`, `src/raft/raft.c`). That holds when log and KV share the failing drive (`mdraft/`, `mdraft/kv`).
- **Operator.** `raft-status` says, for each group and for as long as it lasts, `store failed, not leading, still
  voting; rebuild: efsd --rebuild-kv`.
- **Limits, by source, not run.** While it lasts only the sound members can lead. Its log does not grow without end:
  a follower refuses a batch that would hold more than `max_unapplied` entries past `applied` (`src/raft/raft.c`
  `on_ae_req`, "AE busy"), mem_budget / 256 = 524,288 entries per group with the usual 128 MiB budget
  (`efs_raft_unapplied_cap`, `efs_kv_lsm_mem_budget`). **Past that it stops acknowledging**, so from then on, with one
  more member down, nothing commits until this one is rebuilt or the other returns.
- Callers, before: `test_w130_dir_fault`'s three FUSE creates took 1.63 s against 0.09 s, without an error.
- Not changed here: a leader that meets an unreadable block in a serve path (not an apply) answers that call with the
  error and is not halted by it.

## A failed flush or merge, and what stays (Dec 26, second reading and rulings)

- A failed flush or merge of the KV store is a failed store at once (`efs_kv_lsm_store_bad`, probed where the WAL is),
  only for an unreadable segment or errno EIO or EROFS (a file system turned read-only by a write error). The KV
  returns EIO for every write error, so errno is noted where the call fails (`kv_note_bad`), before any clean-up and
  on the thread that failed: a flush finishes its segments on threads of their own, and reading errno at the end of
  the flush missed their EIO (test_k543_lastkey_fault W-EIO, red before). No space and no memory do not count and
  behave as before. The pressure rule (`host_kv_pressure`) bounds
  memory only, there is no drive reserve that would stop writes before a merge runs out of space.
- `halt_txn` has one writer: STORE and IO are never replaced by TXN_FULL, TXN_VALUE or a heal.
- Reclaim asks again for the inodes of a halted group instead of taking them as alive.
- raft-status: a failed member at its apply bound "votes, no longer takes entries"; a rebuild needs a sound member.
- Not built: a transient apply EIO that later succeeds leads again (nothing was lost); the state is in memory only, so
  a restarted member shows clean until it meets the damage again; a leader transfer to a failed member costs one lost
  election.

## Not covered

- All members unable to apply: NOTRUN. Lane 2's script damages one victim (`VICTIM = 1`, its read shim in that process only); the case needs the script extended.
- A damaged member that leads only one of the two groups: NOTRUN, lane 2's cell places both.
- Rename across a step-down (the new identity, above): not exercised by the cell; for a ruling.
- The count of refused REPORT records in `raft-status`: not done.

## What came after the second reading (Dec 26; PASS on the units and cells named, lists NOTRUN)

Source `010e3df459b7` (the measurements at the commits named), fcstor012 (loopback, XFS on NVMe, no mount) unless said.

- **Unreadable new files (B, C2) and a short last block (D).** K543 arms: before, a merge published an output
  whose last block could not be read and dropped its inputs (B, C2 `ACCEPTED` on `d8f027a72d16`); now the flush keeps the
  WAL and the merge its inputs (EIO or unparsable: failed store; no memory: merged again later). A block tail shorter
  than a record was skipped by a scan without error; now an error. `make tests/test_k543_lastkey_fault && ./tests/test_k543_lastkey_fault`.
- **A member that takes no image** was sent it again and again: 1,548 chunk-0 sends and about 1.4 million rejected
  appends in 60 s (`d8f027a72d16`, one member's KV barrier failing, creates running). Its replies now say so and the
  leader only heartbeats it: 2 sends, about 1,700 rejects (`010e3df459b7`). The mark clears when a reply stops saying it
  (restart, or apply works again). Unit `test_snapshot_refused_for_good` / `_passing` in `tests/test_raft`; the 60 s cell
  is a script outside the repository (the unit reproduces the mechanism). A passing refusal still gets a chunk per write.
- **`efsd --rebuild-kv`** was accepted on every member in turn, which left no leader. It now asks the other members and
  refuses unless each group keeps a majority of sound, caught-up engines without this one; a rebuild already begun
  (`mdraft/rebuild`) is finished without asking. `python3 tests/test_k102_join_rebuild_refused.py` (red on `0bc6c13a4a`).
- ThreadSanitizer, `test_raft` and `test_k543_lastkey_fault`: no warning.
- `test_k397_fsync_budget.py sixfsync` (mounted, fcstor006): fsync held 31.1 s, the same on `d8f027a72d16`; not of these
  changes and not in the gate. `test_k106_accept_starved.py handover` PASS on both.

Later the same day, from the second reader (source `60dd8d7129`): under the host's write path (append, submit, data-only
flush) the refusing member got **no** appends and did not catch up after a restart; a data pass no longer takes the
heartbeat's turn (`tests/test_raft`: 0 appends in 1,000 ticks before, 99 after). A merge input that cannot be read now
marks the store failed (`M-merge-input-EIO`), and `--rebuild-kv` refuses when `identity.bin` cannot be opened for any
reason but absence. Live, writes running: after a restart the member is within 50 entries of the leader in 0.6 s. The live cell does not tell the two
sources apart (without the repair it also caught up, in 1.6 s): the unit is the proof.

Rulings after that (source `d182c730cb`): `raft-status` advises a restart only when the engine stopped its own writes
with nothing bad on the drive (full drive, no memory); an unreadable block, a drive error (the log's included) or
broken rows still say `efsd --rebuild-kv`. A flush with no memory to read its new file back stops the store until a
restart and logs `kv-flush: no memory to read back` (accepted for 1.0.2; a merge tries again later).
`test_k397_fsync_budget.py sixfsync` holds 31.1 s on `99b14b1145ca` too.

Two more from the P2 reading (source `5ce5004b59`): a level 0 file the merge's range step cannot read now marks the store
failed and is named (`R-level0-last-key-EIO`). A record that swallows its neighbour was answered by a snapshot point get
with rc 0, skipped two rows in a live scan with rc 0, and a merge published without them; every block read now gets the
point get's whole-block check (`D-swallow-get-scan-merge` in `tests/test_k543_lastkey_fault`). The check
refuses that block because a later record in it is damaged too. A length that swallows its neighbour and leaves the
rest well formed passes every reader: blocks carry no checksum (K506). Run on `99b14b1145ca` too: its scan returns rc 0 two rows short and its merge
publishes without them. Cost (fcstor008 alone, 4,000,000 rows of 100 B, three rounds in turn, `a286c772f2b6` against
`8a23ae2c70`): merge 0.83 to 0.88 s (+6 %), full scan 0.336 to 0.363 s (+8 %; +11 % while the check also built an
index). The cost is the walk itself.


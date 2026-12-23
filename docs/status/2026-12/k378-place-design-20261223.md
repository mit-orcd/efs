# K378 parts b and c: the missing copy goes where there is room (design note, Dec 23, 2026)

Item: [K378](../k/K378.md). Status: **the cell is red, no product code written.** For fable, before any code.
Statements about the code are by source at `e304de5be` unless they say "run".

**In POSIX terms:** a file is saved with `fsync()` = 0 while one of three servers is down, so its parts have two of three copies.
The server comes back full. A fourth server with room joins. The third copy is never made, and when one more server stops,
`read()` returns `EIO` for that file. With room available the copy should be made; no call failed and nothing told the program.

## What was run

| Arm (two rounds each) | Debt | Copies made | Rebuild PUTs refused by member 3 (rc=-11) | Verdict | Files `EIO` with member 1 stopped |
| --- | --- | --- | --- | --- | --- |
| `join`: a fourth member with 1 GiB joins | 48 chunks | **0** in 90 s; member 4 stays at 0 B | 184, 180 | **FAIL (RED)** | 8 of 38, 8 of 38 |
| `three`: nothing changes | 48 | 0 in 90 s | 91, 180 | PASS, visibility only: every member's status said DEGRADED, 48, in every sample. The resending (part b) is in this arm too | 8 of 38, 7 of 38 |
| `raise`: member 3 restarts with 1 GiB instead of 16 MiB | 48 | 48 within 6 s, 5 s | 0, 0 | PASS | 0 of 38 |
| `free`: 16 whole files deleted, quota unchanged | 48 | 48 within 5 s, 5 s | 1, 0 | PASS | 0 of 22 |
| control `--how fill`: member 3 full and **up**, four runs | none | - | - | NOTRUN as expected: the save was refused and no chunk was left on two copies | - |

With all members up every file read back whole in every arm. So release note L103's remedy, larger quota or freed space, is now **run**, not only read.
The refusals come once a second from each group's leader, nearly always for the same first mark: in `join` round 1, 98 lines from member 1 and 93 from
member 3, whole log. Each one costs two fragment GETs and one PUT. In the control the 33rd save failed after 30.1 s, `ENOSPC` in three runs and
`EIO` in one: that is [K481](../k/K481.md), not this item.

## Part b: no payload until the member can take it

Today `dg_one()` (`src/server/raft_host.c:14427`) reads both sources and sends the fragment. After a refusal, `dg_ready()` (14361) asks the member with an
empty COMMIT, which a full member answers well, so the next pass sends everything again.

1. On `EFS_ERR_QUOTA`, mark the member "full" in the leader's memory. Do this for the member, not for each mark.
2. While it is so marked, `dg_ready()` asks with the existing `EFS_MSG_STATUS` (no payload, no new message) and sends only if
   `quota - used` and `available_bytes` cover a fragment. The room is counted down for each PUT of the same pass.
3. The announced `used` in the node table cannot serve: it changes only in 5% steps from 50% to 80% (`efs_pack_used_band()`), so 100% and 85% look
   alike. The refusal's own `reclaimed` counter (`efs_put_reply_full()`) is on the wire already but `dg_put_fragment()` drops it.
4. The wait is not a failure. `rebuild_failures` counts the refusal that starts it, once, not one per second.

A new leader starts without the mark and pays one refused send. No format or protocol change.

## Part c: another member takes the fragment

**A new metadata command is needed; this is a log format change** (fresh clusters, no compatibility). No existing command changes the node of a live
object: `PACK_SWITCH` writes a new object, and only for packed small files. Call it `DEGRADED_MOVE`: the 66-byte mark body and the new node.

**Row first, then store.** In one batch on the chunk's group the command replaces the node of the missing fragment in the chunk row (base or span)
and in the mark. The mark stays. The rebuild then runs unchanged, because its target is still `d->nodes[fi]`. The other order, store first, needs a
changed `REBUILD_PUT` (`server_rebuild_put_parts()` refuses a node the mark does not name) and leaves an unnamed fragment after a crash.

| Case | What happens |
| --- | --- |
| When | Only after a `QUOTA` refusal from the named member, and part b's question still says no room. A member that is down is not covered (question 1) |
| Which member | `efs_place_spare()`, as the client does in `reroute_untried_fragments()`; candidates are committed members, up, not full by part b's question |
| Exactly three members | `efs_place_spare()` returns 0: no command, the mark stays, status shows it as in arm `three` |
| Crash before the command | As today: mark and row name the old member |
| Crash after it, before the store or before the clear | Row and mark name the new member, two copies: an ordinary mark, the next pass finishes it |
| The new member fills up first | It refuses, and is treated the same way. No swing back and forth: a move needs a target that said it has room |
| File rewritten, cut or removed meanwhile | The command checks mark and row as `efs_meta_apply_degraded_mark()` does and answers `NOT_FOUND` or `STALE`, writing nothing |
| Reader with the old row | The two good fragments do not move, so it decodes from them. If one of those is also gone, it fetches the row again and retries: `efs_client_fetch_published_chunk_obs()`, and the shared reader through `efs_chunk_read_key()`, which includes the nodes |
| Writer with the old row | The apply takes the superseded object from the stored row, not from the client (`publish_inner_as()`), and compares generations, not nodes. An `fsync()` that still names the old member needs a change, below |
| Packing | `pack_switch_member()` compares a digest of the row: `STALE`, packed in a later pass |

**Must change with it.** `efs_meta_degraded_live()` calls a row whose nodes differ from the mark damaged (`EFS_ERR_PROTO`). After a move that is
normal for a request made before it:

- A recovering old member read its inventory before the move and then asks for a mark. `rv_mark()` treats `PROTO` as final, and **its store stays
  fenced, `fsync()` = `EIO`, until a restart**. `efs_meta_apply_recovery_mark()` must answer `NOT_FOUND` here: nothing is owed by that member any more.
- **An `fsync()` on the mount that wrote the part**, if it was published but not yet proven when the move happened: two copies are durable, the third
  slot still names the old member. The client asks for a mark for that member (`src/client/data_commit.c:757`), and
  `efs_meta_apply_degraded_mark()` answers `STALE` because the row names another node. The client then leaves the stripe unproven, so
  `fsync()` can return `EIO` although the data is safe. The answer must say "moved, already recorded" without weakening `slot_rebuilt()`
  (line 516), which takes an OK as proof of a second durable copy. Which answer does both is question 6.
- A late `DEGRADED_CLEAR` with `rebuilt=1` from the previous leader must answer a verdict, not damage.

None of these halts the group today: the three commands are on the list in `host_apply` whose refusals are only answers.

**A fragment the old member stored late.** Its file name carries the object's generation and no row points at it, so no `read()` can return it; it only
takes space until the file is removed, when every member deletes the whole inode. It can happen when a leader change falls between the PUT and
the clear. The existing one-fragment GC record (the ORPHANED branch of `efs_meta_apply_degraded_clear()`) **cannot simply be reused**: its key is
the object, so `gc_queue()` overwrites it when the object itself dies, and an acknowledgement on its way for the old node would then count
for the new one. See question 2.

## Open questions

1. Does part c also apply to a member that is down for long, or only to one that is full? This note covers full only: a down member may still hold the
   fragment and usually comes back.
2. The late fragment: accept it until the file is removed, or give it a GC record with a key of its own (a second format change)?
3. Packed segments follow the same rule (`src/server/segment_rebuild.c:595` sends to `o->nodes[fi]` only) and have their own mark and object. Same change
   now, or a row of its own? They are not in this cell.
4. K20 wants the owing member named. `struct efs_msg_status_reply` has no field for it: a change of the status message. In this item, or in K20?
5. How long must "no room" last before a move? At once is simplest; a wait avoids moving copies when a delete is about to free space. No measured basis.
6. What does `DEGRADED_MARK` answer for a slot that has moved, so that `fsync()` succeeds with two proven copies and `slot_rebuilt()` stays strict?

Tests owed with the code: this cell green in `join`; `fsync()` on the writing mount after a move; a unit for the command (base, span, superseded, replay); an old member restarting around the
move; a leader change between PUT and clear.

## How it was run

- Cell: `scripts/evidence/k378/rebuild_place.py` at `6c5d623b2` (sha256 `3ca2bb47...4d`), order of wave 1798: member 3 (quota 16 MiB) is filled to 15 MiB and
  stopped, 8 files of 1 MiB are saved, it returns, takes 16 of the 64 owed fragments and is full. The mount is closed before the watch.
- Binaries: plain build of `e304de5be`; the two commits differ only in the cell. sha256: `efsd` `dfdcb4a0...7d3`, `efs-fuse` `4715f30b...797`, `efs-mgmt` `c739672f...38b`.
- Host: fcstor005 (24 CPUs, kernel 5.14.0-687.39.1.el9_8), shared with other sessions. All members and the mount on this one host, TCP over
  127.0.0.1, one store per member, the four arms at the same time. No faults or debug prints built in.
- Each arm, from the source tree after `make efsd efs-fuse efs-mgmt`, on a verified data volume, with its own 20 free ports:

```sh
env EFS_TRANSPORT=tcp EFS_STORE_ROOT=/data1/NN/<run> TMPDIR=/data1/NN/<run>/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts \
  EFS_EVIDENCE_PORTS=24100-24119 python3 scripts/evidence/k378/rebuild_place.py join     # three | raise | free; control: --how fill
```

- Exit 0 PASS, 1 FAIL, 3 NOTRUN. The script stops its daemons and keeps stores and logs; remove the run directory by name afterwards.
- Limits: one host, 48 chunks, 1 MiB files, no packed files, no RDMA, no leader change during the watch, 90 s.

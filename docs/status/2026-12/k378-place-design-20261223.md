# K378 parts b and c: the missing copy goes where there is room (design note, Dec 23, 2026)

Item: [K378](../k/K378.md). Status: **the cell is red, no product code written.** For fable, before any code.
Statements about the code are by source at `e304de5be` unless they say "run".

**In POSIX terms:** a file is saved with `fsync()` = 0 while one of three servers is down, so its parts have two of three copies.
The server comes back full. A fourth server with room joins. The third copy is never made. While one more server is stopped,
`read()` returns `EIO` for that file; it reads back whole when that server is up again. With room available the copy should be made; no call failed and nothing told the program.

## What was run

| Arm (two rounds each) | Debt | Copies made | Rebuild PUTs refused by member 3 (rc=-11) | Verdict | Files unavailable (`read()` = `EIO`) while member 1 was stopped |
| --- | --- | --- | --- | --- | --- |
| `join`: a fourth member with 1 GiB joins | 48 chunks | **0** in 90 s; member 4 stays at 0 B | 184, 180 | **FAIL (RED)** | 8 of 38, 8 of 38 |
| `three`: nothing changes | 48 | 0 in 90 s | 91, 180 | PASS, visibility only: every member's status said DEGRADED, 48, in every sample. The resending (part b) is in this arm too | 8 of 38, 7 of 38 |
| `raise`: member 3 restarts with 1 GiB instead of 16 MiB | 48 | 48 within 6 s, 5 s | 0, 0 | PASS | 0 of 38 |
| `free`: 16 whole files deleted, quota unchanged | 48 | 48 within 5 s, 5 s | 1, 0 | PASS | 0 of 22 |
| control `--how fill`: member 3 full and **up**, four runs | none | - | - | NOTRUN as expected: the save was refused and no chunk was left on two copies | - |

With all members up every file read back whole in every arm. 
The refusals come once a second from each group's leader, nearly always for the same first mark: in `join` round 1, 98 lines from member 1 and 93 from
member 3, whole log. Each one costs two fragment GETs and one PUT. In the control the 33rd save failed after 30.1 s, `ENOSPC` in three runs and
`EIO` in one: that is [K481](../k/K481.md), not this item.

## Release note L103 as an operator meets it: four members, one run

Arm `operator`, two rounds with each remedy, four runs, all PASS. The same in all four unless a range is given.

| Step | Seen |
| --- | --- |
| 1. Fill until a save is refused | The 33rd file: `fsync()` failed after 30.1 s, `EIO` in three runs, `ENOSPC` in one (K481). Member 3 full and up: 0 degraded chunks |
| 2. Stop member 3, save 8 files of 1 MiB | **Every `write()` was complete, every `fsync()` and `close()` returned 0** (8 of 8 in each run). The mount's log: 72 lines `degraded acknowledgement ... for node 3 ... (why=no-spare marks=3:...)`, 8 for each of 9 inodes |
| 3. Start member 3, still full | `Degraded chunks: 72`, `rebuilt=0`. 64 are the 8 files; the other 8 are the ninth inode, the file refused in step 1, which the mount stored after member 3 had stopped |
| 4. Member 4 joins, 65 s | 72 still degraded, 0 copies made, 130 refusals (rc=-11), member 4 at 0 B |
| Stop member 1, read on a fresh mount | 8 of 40 saved files **unavailable while member 1 was stopped** (`EIO`), the other 32 whole |
| Start member 1, read again, copies still missing | **All 40 whole**, compared byte for byte. Nothing was lost |
| 5. The remedy | All 72 copies made, on member 3. Larger quota: 2.3 s and 1.2 s from the stop of member 3. Freed space: 1.3 s and 1.8 s from the first step of deleting 16 files |
| Read again, all up, then with member 1 stopped | All files whole both times: 40 of 40 after the larger quota, 24 of 24 after the deletes |

The status line changes by itself; no command is needed. One run, larger quota, asked at member 1 (the same at all four members):

```text
before:       Degraded chunks: 72 (group 0: 36, group 2: 36); rebuilt=0 retired=0 failures=69
              Protection: DEGRADED: 72 chunks and 0 packed segments on two of three fragments, ...
2.3 s later:  Degraded chunks: 0 (group 0: 0, group 2: 0); rebuilt=72 retired=0 failures=1
              Protection: full (2+1: every chunk and packed segment tolerates one lost node)
```

**How the quota was raised: member 3 was stopped (SIGTERM) and started again on its own store with a larger `--quota`.** The restart is needed: no command
raises the quota of a running server (`shrink-quota` only lowers it; `docs/operations/operations.md` says the same). The options besides
`--quota` are those it ran with before:

```sh
efsd --join 127.0.0.1:24100 --listen 127.0.0.1:24102 /data1/13/k378/operator-06u5a_ea/n3 --quota 1G --writers 2 --discovery-port 0
```

The times are for 72 chunks (4.5 MiB) on one host and say nothing about a larger debt. `rebuilt=` and `failures=` count since each server's start,
so they can drop when a server restarts, as here. The refused file of step 1 was not read back: its `fsync()` had returned an error.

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
- Binaries: plain build of `e304de5be`; the commits differ only in the cell. Arm `operator`: round 1 at `e44849af9`, round 2 at `90ae3475a`, which
  corrects only how the mount's log lines are counted; round 1's were counted from its kept log. sha256: `efsd` `dfdcb4a0...7d3`, `efs-fuse` `4715f30b...797`, `efs-mgmt` `c739672f...38b`.
- Host: fcstor005 (24 CPUs, kernel 5.14.0-687.39.1.el9_8), shared with other sessions. All members and the mount on this one host, TCP over
  127.0.0.1, one store per member, the four arms at the same time. No faults or debug prints built in.
- Each arm, from the source tree after `make efsd efs-fuse efs-mgmt`, on a verified data volume, with its own 20 free ports:

```sh
env EFS_TRANSPORT=tcp EFS_STORE_ROOT=/data1/NN/<run> TMPDIR=/data1/NN/<run>/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts \
  EFS_EVIDENCE_PORTS=24100-24119 python3 scripts/evidence/k378/rebuild_place.py join     # three | raise | free; control: --how fill
# release note L103: rebuild_place.py operator --remedy raise --watch 65     (or --remedy free)
```

- Exit 0 PASS, 1 FAIL, 3 NOTRUN. The script stops its daemons and keeps stores and logs; remove the run directory by name afterwards.
- Limits: one host, 48 to 72 chunks, 1 MiB files, no packed files, no RDMA, no leader change during the watch, 90 s.

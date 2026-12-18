# Limit lines draft (release notes, table form of L30 to L47)

Source: devel 254d88f0a (rebased; it contains 974b12a37). Line numbers re-checked on 254d88f0a: src/client/efs_fuse/write.c and src/server/raft_host.c and src/client/write.c were remapped from a15da70ac where they moved; the other cited files are unchanged between the two. Figures from Codex 590 (`/Users/mike/Documents/Codex/2026-12-16/ea/outputs/alpha-32/review-2507/590.md`) where marked. Draft only: not
applied to docs/release-notes/alpha-1.0.md. Nothing run on a host.
Table rows contain pipe characters by necessity (table syntax); the 220-character limit does not apply to them.

## New lines

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L45 | An extending write fails with `EIO` (blocking descriptor) or `EAGAIN` (with `O_NONBLOCK`) after an earlier `fsync()` or `close()` of an append on this mount failed | Only after a failed `fsync()` or `close()` of a file this mount appended to. The next `write()` or `pwrite()` that ends past the appended bytes first tries to publish the append, and fails if it cannot | The call returns `-1` with `EIO` or `EAGAIN` and does not write. It keeps failing until the append's bytes are stored. A later `fsync()` that succeeds lets the next write past the end clear the condition, once the append's chunk is stored. The last close of the file on this mount drops the condition even when that close returns `EIO`: the flush fails, then the release runs regardless (see the Reference cell). Do: `fsync()` the file again once the cause is gone. No fixed deadline | by source, not measured: `src/client/efs_fuse/write.c:331-348, 557-565, 737-744`; `src/client/write.c:11682-11700`, `2708-2715`. Close path: the flush handler returns `-EIO` (`src/client/efs_fuse/write.c:1129-1143`), and the release handler does not read that result (`src/client/efs_fuse/release.c:10-34`), so the last release reaches `efs_close_note` and `efs_client_append_closed` (`src/client/efs_fuse/open.c:510-537`). The kernel sends release after flush on the last close; that is FUSE behaviour, not in this repo, not measured. [K273](../status/k/K273.md) |
| L47 | `fsync()` or `close()` on a full cluster can return `EIO` where `ENOSPC` is expected | The cluster is full and a flush fails before the members give their quota verdict | The call returns `-1` with `EIO`, not `ENOSPC`. Bytes are kept and offered again on a later `fsync()` or `close()` unless the members refuse them for good. L41 covers the unreachable-server case; this line covers the other failures before the verdict | by source, not measured: `src/client/efs_fuse/write.c:1072-1078, 1138-1139`; `src/client/write.c:4269-4280` (D86). [K176](../status/k/K176.md), L41 |

Not in the table: the mount start-up stall (former L46) is row [K414](../status/k/K414.md), OPEN, devel daa53b64f. No user line until K414 closes.

## Clause to add to L35 (dead issuer)

Add to L35's Trigger cell, after its current text: "fsync() can return `EIO` when a member that issued a transaction is gone and the transaction is still unresolved after leadership moved; a retry can succeed once recovery completes ([K148](../status/k/K148.md))."

## For K148's page: the 400 ms mechanics

By source, not measured (devel 254d88f0a, line numbers re-checked):
- The bound is 80 x 5 ms: `HOST_READ_TRIES` 80 and `HOST_TICK_US` 5000 (`src/server/read_proof_host.h:21-22`), 400 ms.
- The REPORT wait loop's bound is `end`, set once on entry: `uint64_t end = now_us_() + (uint64_t)HOST_READ_TRIES * HOST_TICK_US;` (`src/server/raft_host.c:33563`). It is checked at `raft_host.c:33577-33578` and passed to `host_recover_dead_issuers` (`:33582`).
- `host_recover_dead_issuers` checks `end` only before each record (`raft_host.c:30201-30202`). `host_txn_recover_one` (`:30203`) has no deadline, so a recovery already started can run past `end`.
- One wait: the non-own apply wait has grant and cap both 400 ms (`raft_host.c:6676-6678`; `src/server/apply_wait.h:35-43`).
- The final rerun: the comment at `raft_host.c:33550-33551` says its wait is up to `HOST_APPLY_WAIT_CAP_US` (2 s, `:114`). This comes from the comment, not traced; its wait mode was not checked.
- The earlier "no caller bound" wording is withdrawn.

## Sentence for P22's owed times (utimensat without quorum)

Replace "the times are owed" in P22 with: "`utimensat()` with no quorum returns `EBUSY` when the last member answer was BUSY, otherwise `EIO` (`src/client/efs_fuse/namespace.c:485` and `490-492`;
SETATTR loop at `src/client/inode_rpc.c:3932-3946`)." `futimens()` is not in this sentence until a mounted cell confirms its errno.

## Not written as lines

- K146: no line. It stays Owed until lane 3 has a cell (Codex 590 gives the release and lock-retention path; no published coverage).

## L29 timers (K042): two timers, not one number

Source: devel 254d88f0a (line numbers re-checked).
- 15 s: the storage-fence barrier. `efs_session_revoke` calls `efs_session_storage_barrier` at `src/common/session_revoke.c:496` (phase name at :495). That calls `sess_retry_until` (:32-55), which
sets its own deadline at :39 (now + 15000 ms), clamped by any earlier caller deadline at :40, and repeats BUSY and NOT_PRIMARY with 100 ms pauses (:49-52). `include/efs/session_revoke.h:85-86` says
the same. L29's "repeats only BUSY and NOT_PRIMARY for 15 s ... phase=storage-fence" is correct for this timer.
- 20 s: the per-shard cleanup budget. `EFS_SESSION_CLEANUP_BUDGET_MS` is 20000 (`include/efs/session_revoke.h:84`). It bounds `efs_session_cleanup_bounded` (`src/common/session_revoke.c:97`, deadline
at :122-125), called per shard from `sess_item_step` (:291, :293) after the fence. Its BUSY and NOT_PRIMARY retries (:141-151) run until that deadline, only for steps the server certifies as
retry-safe (:133-140).

Sentence for K042's page: "The storage-fence step gives up after 15 s of BUSY or NOT_PRIMARY (`session_revoke.c:39`); each metadata shard's cleanup gets its own 20 s budget (`session_revoke.h:84`,
`session_revoke.c:122-125`), so a stop can fail at either phase."

## L45 second route: what keeps the flush BUSY or AGAIN through the cap (answer only, not in L45)

Source at devel 254d88f0a (line numbers re-checked); by source, not measured.
- The cap: `fuse_unit_begin` loops with `round` 0 to 8; at `round == 8` it returns `-EBUSY` (`src/client/efs_fuse/write.c:342-343`). The loop runs again only when the flush returned OK (`write.c:344-348`).
- Each round: `efs_client_append_ahead` (`write.c:336`) or `efs_client_unit_begin` (`write.c:337`). Either returning AGAIN (or BUSY, which returns at once, `write.c:338-339`) sends the call to `efs_append_flush_report("unit")` (`write.c:344`).
- Any non-OK flush result ends the call at once with `-EAGAIN` (`write.c:347-348`). It does not retry. So the cap counts successful flushes that leave the same AGAIN condition in place.
- What a flush waits for: `efs_append_flush_report` (`src/client/efs_fuse/append.c:316-338`) calls `append_flush_room_run` (`append.c:253-295`), which waits for buffer room (`efs_buf_pressure_wait`, `append.c:290`) until the RPC deadline. At the deadline it returns `EFS_ERR_AGAIN` (`append.c:291-293`, and `:285-286` for BUSY past deadline). A BUSY from the wait also becomes AGAIN there. It converts to QUOTA only when the store refuses as full (`append.c:334-336`).
- Load route: the room wait can end at the RPC deadline with AGAIN, so `fuse_unit_begin` returns `-EAGAIN` at once (`write.c:347-348`). The cap is not reached. For a blocking descriptor `fuse_write_errno` gives `-EIO` (`write.c:560-565`). A failure of the cluster is not required for this; the room wait is the path that load alone can hit. Not measured.
- Cap route: needs 8 successful flushes that leave the AGAIN condition in place. The conditions in `efs_client_unit_begin` are: the unit has an unpublished append (`src/client/write.c:11061-11064`); a dead span whose members are not gone (`write.c:11066-11075`, K201); and a merged span past `EFS_PUB_UNIT_MAX` (64 chunks, `include/efs/protocol.h:1753`; `write.c:11091-11094`). `efs_client_append_ahead` stays 1 while the granted chunk has no stored object (`write.c:11691-11694`). I did not trace whether a successful flush always clears these. "Not shown" is counted as load.
- Errno at the cap: `-EBUSY` becomes `-EAGAIN` and then `-EIO` on a blocking descriptor (`write.c:560-565`).
- Answer: load alone can reach AGAIN through the flush-room wait (the deadline ends it). The cap route is not shown to need a failure; it is not shown to be load-free either, so it counts as load.

## Lane cell per new line

- L45: `tests/test_k273_write_past_append.py` runs the mounted success path (a write past an unpublished append succeeds). The failing path needs a flush that fails after a failed `fsync()`. No existing hook for that was found in this pass.
- K414 (former L46): `EFS_FAULT_HOLD_REQUEST_FILE` (`src/server/handler.c:296-318`, fault builds only, `EFS_FAULTS`). Write `97 -1 0 <fifo>` to the gate file (97 is `EFS_MSG_RAFT_STATUS`, `include/efs/protocol.h:160`). The first status request on that member is then held until the fifo is opened. The hook fires once and holds only that request, not the declaration.
- L47: `tests/test_k176_full_store.py` (mounted full-store run; budget row in `tests/budgets.tsv:199`). Its non-quota, pre-verdict leg was not identified.

## Notes not in the table

- Background launcher (traced): the parent forks, then waits up to 30 s for the child's readiness byte (`src/client/efs_fuse/main.c:1113-1130`). The child does discovery, declaration, status and view inside `efs_fuse_bootstrap` (`main.c:1153`), and writes the readiness byte at FUSE_INIT (`src/client/efs_fuse/plock_init.c:907`, `777-793`). So the 30 s covers the child's whole bootstrap. On timeout the parent sends SIGTERM, waits 200 ms, sends SIGKILL, and exits 1 (`src/client/efs_fuse/plock_init.c:795-821`, `main.c:1136-1145`); nothing is left mounted. The message is "did not start serving within 30s" when the wait ran the full window (`main.c:1137-1138`).
- An earlier note said the `efs-mgmt raft-status` command could not be found. It is named in the error text at `src/client/efs_fuse/main.c:726`; that note is withdrawn.
- K146: no line (unchanged).

## Final user text, one section (for the tech lead's review)

Source for the rows marked "by source" is devel 254d88f0a; cells marked "measured" are the named runs, figures as reported by their lanes and not re-run here.

### L30 (final, replaces the current row)

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L30 | A dead appender is fenced by the operator only; no session expires by itself in alpha | A client is killed or powered off while its append report is parked, not yet stored, and it still holds the file open for append | While the dead client's reservation stands, other mounts' `open()`, `stat()`, `read()`, append (`O_APPEND` `write()`) and `truncate()` by path all return `EIO`, each after about 30 s (measured 30.00 to 30.09 s). No call returns old or partial bytes. The reservation stands until the operator fences the dead session (`efs-mgmt raft-session NODE:PORT fence UUID`, [user guide](../using/alpha-1.0-guide.md#a-dead-client-that-held-a-file-open-for-append-k129)). After the fence, calls succeed: `stat()` shows the stored size and `read()` returns the stored bytes, each call in under 0.35 s | measured on efs1 (aarch64 VM, kernel 6.19.14-108.fc42.aarch64), cell `lost-killed` in test file 5bff94db9 (also in `claude/cells-vm` 80a37a5c5), devel 974b12a37 as the lane reports it, three runs (run dirs `/data1/efs/runs/l30-974d-r1` to `-r3`), figures as printed by cells lane 1 (session local_d70a1141), not re-run here. The cell asserted `truncate()` by path returns `EBUSY` (test line 478), and it failed on that verdict in all three runs. Fable ruled `EIO` (POSIX lists truncate() with no EBUSY; no decision names EBUSY in this window). The cell is to change to assert `EIO`; the tree read here still asserts `EBUSY`. Append: not reproduced in three strict runs, so the row states its `EIO` as measured. K194 page note: wave 993, devel 946f4c03e. [K129](../status/k/K129.md), [K155](../status/k/K155.md), [K194](../status/k/K194.md) |

Left out of L30 on purpose: `ftruncate()` on a descriptor opened before the holder died. Not measured (lane 1 could not set it up: opening the other descriptor first stopped the REPORT from parking), and not traced here.

### D151 line (ID to assign; K329 silent holder)

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L-ID (HELD for K329) | Another mount's `stat()`, `open()` for reading, `write()`, append and `truncate()` on a file that a live mount still holds unstored bytes for return `EIO` | HELD: not for the release-note file yet. The trigger and the healthy-cluster clause are not true on devel: K329 waves 994 and 995 saw 1 `EIO` in 20 loaded runs with a healthy holder. Publish with K329's fix, worded from its green cell. Until then the row is the held draft text only: a live mount's flush makes no progress for the budget (about 30 s) | `EIO` at 30.0 to 30.1 s on each call, until the holder stores or discards its bytes; one release-note line, no code (held) | held for [K329](../status/k/K329.md) (fix and green cell pending). Figures: measured on amd, 3 of 3 runs, silent holder, EIO at 30.0 to 30.1 s: run dir `/data1/efs/runs/k329-red-260` (runs tmp1 to tmp3 are the silent-holder runs), source tree `/data1/efs/src/f2c978c96-k329` (commit `f2c978c96`), state page on `claude/k329-design` at `114f4791f`, the K329 design session's run (figures as reported by the tech lead, not re-run here). Decision D151 ([decisions](../status/decisions.md)) |

### L45 (first route)

| L45 | An extending write fails with `EIO` (blocking descriptor) or `EAGAIN` (with `O_NONBLOCK`) after an earlier `fsync()` or `close()` of an append on this mount failed | Only after a failed `fsync()` or `close()` of a file this mount appended to. The next `write()` or `pwrite()` that ends past the appended bytes first tries to publish the append, and fails if it cannot | The call returns `-1` with `EIO` or `EAGAIN` and does not write. It keeps failing until the append's bytes are stored. A later `fsync()` that succeeds lets the next write past the end clear the condition, once the append's chunk is stored. The last close of the file on this mount drops the condition even when that close returns `EIO`: the flush fails, then the release runs regardless (see the Reference cell). Do: `fsync()` the file again once the cause is gone. No fixed deadline | by source, not measured: `src/client/efs_fuse/write.c:331-348, 557-565, 737-744`; `src/client/write.c:11682-11700`, `2708-2715`. Close path: the flush handler returns `-EIO` (`src/client/efs_fuse/write.c:1129-1143`), and the release handler does not read that result (`src/client/efs_fuse/release.c:10-34`), so the last release reaches `efs_close_note` and `efs_client_append_closed` (`src/client/efs_fuse/open.c:510-537`). The kernel sends release after flush on the last close; that is FUSE behaviour, not in this repo, not measured. [K273](../status/k/K273.md) |

### L47

| L47 | `fsync()` or `close()` on a full cluster can return `EIO` where `ENOSPC` is expected | The cluster is full and a flush fails before the members give their quota verdict | The call returns `-1` with `EIO`, not `ENOSPC`. Bytes are kept and offered again on a later `fsync()` or `close()` unless the members refuse them for good. L41 covers the unreachable-server case; this line covers the other failures before the verdict | by source, not measured: `src/client/efs_fuse/write.c:1072-1078, 1138-1139`; `src/client/write.c:4269-4280` (D86). [K176](../status/k/K176.md), L41 |

### L35 sentence (add to the Trigger cell of L35)

fsync() can return `EIO` when a member that issued a transaction is gone and the transaction is still unresolved after leadership moved; a retry can succeed once recovery completes. (K148 page: the 400 ms mechanics are in the draft, "For K148's page".)

### P22 sentence (replaces "the times are owed")

`utimensat()` with no quorum returns `EBUSY` when the last member answer was BUSY, otherwise `EIO`. `futimens()` is not in this sentence until a mounted cell confirms its errno.


## For K194's page note (not user text)

- Writer's own truncate, measured on efs1 (`claude/cells-vm` `80a37a5c5`, case `lost-killed-ftruncate`, `tests/test_k188_held_append.py`): with the writer's REPORT parked, `ftruncate(fd, 0)` on the writer's own descriptor blocks and returns 0 after about 30.79 s. Afterwards another mount's `stat()` shows size 0 and `read()` returns 0 bytes. So the writer's own truncate resolves the reservation.
- Other mounts' calls while the reservation stands are the decided cell `lost-killed`: `open`, `stat`, `read`, append and `truncate(0)` return `EIO` (measured on devel 974b12a37, three runs; fable ruled EIO for truncate, the cell to change from EBUSY).
- The `ftruncate()` arm on a descriptor opened before the holder died (the L30 case) is not measured. Lane 1 could not set it up.

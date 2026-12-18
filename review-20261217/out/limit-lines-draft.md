# Limit lines draft (release notes, table form of L30 to L47)

Source: devel a15da70ac (cited files unchanged on the head). Figures from Codex 590 (`/Users/mike/Documents/Codex/2026-12-16/ea/outputs/alpha-32/review-2507/590.md`) where marked. Draft only: not
applied to docs/release-notes/alpha-1.0.md. Nothing run on a host.
Table rows contain pipe characters by necessity (table syntax); the 220-character limit does not apply to them.

## New lines

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L45 | An extending write fails with `EIO` (blocking descriptor) or `EAGAIN` (with `O_NONBLOCK`) after an earlier `fsync()` or `close()` of an append on this mount failed | Only after a failed `fsync()` or `close()` of a file this mount appended to. The next `write()` or `pwrite()` that ends past the appended bytes first tries to publish the append, and fails if it cannot | The call returns `-1` with `EIO` or `EAGAIN` and does not write. It keeps failing until the append's bytes are stored. A later `fsync()` that succeeds lets the next write past the end clear the condition, once the append's chunk is stored. The last close of the file on this mount drops the condition even when that close returns `EIO`: the flush fails, then the release runs regardless (see the Reference cell). Do: `fsync()` the file again once the cause is gone. No fixed deadline | by source, not measured: `src/client/efs_fuse/write.c:331-348, 557-565, 737-744`; `src/client/write.c:11667-11685`, `2708-2715`. Close path: the flush handler returns `-EIO` (`src/client/efs_fuse/write.c:1125-1139`), and the release handler does not read that result (`src/client/efs_fuse/release.c:10-34`), so the last release reaches `efs_close_note` and `efs_client_append_closed` (`src/client/efs_fuse/open.c:510-537`). The kernel sends release after flush on the last close; that is FUSE behaviour, not in this repo, not measured. [K273](../status/k/K273.md) |
| L46 | A mount exits with status 1 when a member answers the protocol declaration and then does not answer the start-up status request | The member answers the declaration, then stalls on the start-up status request. A member that does not answer the declaration at all is skipped and does not cause this | Two outcomes. If another member answers the status request with an export root, the mount goes on. If no member gives a root within the start-up attempts, the mount prints `Could not establish the single Raft export root` and exits 1. Each stalled attempt can wait 30 s per stalled member, so the exit can take far longer than 30 s. Do: retry the mount once the member answers, or bring the member back | by source, not measured: `src/client/efs_fuse/main.c:608-611, 626-627` (skip); `632-633` and `include/efs/common.h:77` (30 s); `645-649` (success on root); `624, 657-660` (attempts; no root); `723-729` (exit 1). Derived: 50 attempts x 30 s is about 25 min, not measured. [K202](../status/k/K202.md) |
| L47 | `fsync()` or `close()` on a full cluster can return `EIO` where `ENOSPC` is expected | The cluster is full and a flush fails before the members give their quota verdict | The call returns `-1` with `EIO`, not `ENOSPC`. Bytes are kept and offered again on a later `fsync()` or `close()` unless the members refuse them for good. L41 covers the unreachable-server case; this line covers the other failures before the verdict | by source, not measured: `src/client/efs_fuse/write.c:1068-1074, 1138-1139`; `src/client/write.c:4269-4280` (D86). [K176](../status/k/K176.md), L41 |

## Clause to add to L35 (dead issuer)

Add to L35's Trigger cell, after its current text: "fsync() can return `EIO` when a member that issued a transaction is gone and the transaction is still unresolved after leadership moved; a retry can succeed once recovery completes ([K148](../status/k/K148.md))."

## For K148's page: the 400 ms mechanics

By source, not measured (devel a15da70ac):
- The bound is 80 x 5 ms: `HOST_READ_TRIES` 80 and `HOST_TICK_US` 5000 (`src/server/read_proof_host.h:21-22`), 400 ms.
- The REPORT wait loop's bound is `end`, set once on entry: `uint64_t end = now_us_() + (uint64_t)HOST_READ_TRIES * HOST_TICK_US;` (`src/server/raft_host.c:33554`). It is checked at `raft_host.c:33568-33569` and passed to `host_recover_dead_issuers` (`:33573`).
- `host_recover_dead_issuers` checks `end` only before each record (`raft_host.c:30192-30193`). `host_txn_recover_one` (`:30194`) has no deadline, so a recovery already started can run past `end`.
- One wait: the non-own apply wait has grant and cap both 400 ms (`raft_host.c:6676-6678`; `src/server/apply_wait.h:35-43`).
- The final rerun: the comment at `raft_host.c:33541-33542` says its wait is up to `HOST_APPLY_WAIT_CAP_US` (2 s, `:114`). This comes from the comment, not traced; its wait mode was not checked.
- The earlier "no caller bound" wording is withdrawn.

## Sentence for P22's owed times (utimensat without quorum)

Replace "the times are owed" in P22 with: "`utimensat()` with no quorum returns `EBUSY` when the last member answer was BUSY, otherwise `EIO` (`src/client/efs_fuse/namespace.c:485` and `490-492`;
SETATTR loop at `src/client/inode_rpc.c:3932-3946`)." `futimens()` is not in this sentence until a mounted cell confirms its errno.

## Not written as lines

- K146: no line. It stays Owed until lane 3 has a cell (Codex 590 gives the release and lock-retention path; no published coverage).

## L29 timers (K042): two timers, not one number

Source: devel a15da70ac.
- 15 s: the storage-fence barrier. `efs_session_revoke` calls `efs_session_storage_barrier` at `src/common/session_revoke.c:496` (phase name at :495). That calls `sess_retry_until` (:32-55), which
sets its own deadline at :39 (now + 15000 ms), clamped by any earlier caller deadline at :40, and repeats BUSY and NOT_PRIMARY with 100 ms pauses (:49-52). `include/efs/session_revoke.h:85-86` says
the same. L29's "repeats only BUSY and NOT_PRIMARY for 15 s ... phase=storage-fence" is correct for this timer.
- 20 s: the per-shard cleanup budget. `EFS_SESSION_CLEANUP_BUDGET_MS` is 20000 (`include/efs/session_revoke.h:84`). It bounds `efs_session_cleanup_bounded` (`src/common/session_revoke.c:97`, deadline
at :122-125), called per shard from `sess_item_step` (:291, :293) after the fence. Its BUSY and NOT_PRIMARY retries (:141-151) run until that deadline, only for steps the server certifies as
retry-safe (:133-140).

Sentence for K042's page: "The storage-fence step gives up after 15 s of BUSY or NOT_PRIMARY (`session_revoke.c:39`); each metadata shard's cleanup gets its own 20 s budget (`session_revoke.h:84`,
`session_revoke.c:122-125`), so a stop can fail at either phase."

## Lane cell per new line

- L45: `tests/test_k273_write_past_append.py` runs the mounted success path (a write past an unpublished append succeeds). The failing path needs a flush that fails after a failed `fsync()`. No existing hook for that was found in this pass.
- L46: `EFS_FAULT_HOLD_REQUEST_FILE` (`src/server/handler.c:296-318`, fault builds only, `EFS_FAULTS`). Write `97 -1 0 <fifo>` to the gate file (97 is `EFS_MSG_RAFT_STATUS`, `include/efs/protocol.h:160`). The first status request on that member is then held until the fifo is opened. The hook fires once and holds only that request, not the declaration.
- L47: `tests/test_k176_full_store.py` (mounted full-store run; budget row in `tests/budgets.tsv:199`). Its non-quota, pre-verdict leg was not identified.

## Notes not in the table

- Background launcher (traced): the parent forks, then waits up to 30 s for the child's readiness byte (`src/client/efs_fuse/main.c:1113-1130`). The child does discovery, declaration, status and view inside `efs_fuse_bootstrap` (`main.c:1153`), and writes the readiness byte at FUSE_INIT (`src/client/efs_fuse/plock_init.c:907`, `777-793`). So the 30 s covers the child's whole bootstrap. On timeout the parent sends SIGTERM, waits 200 ms, sends SIGKILL, and exits 1 (`src/client/efs_fuse/plock_init.c:795-821`, `main.c:1136-1145`); nothing is left mounted. The message is "did not start serving within 30s" when the wait ran the full window (`main.c:1137-1138`).
- An earlier note said the `efs-mgmt raft-status` command could not be found. It is named in the error text at `src/client/efs_fuse/main.c:726`; that note is withdrawn.
- K146: no line (unchanged).

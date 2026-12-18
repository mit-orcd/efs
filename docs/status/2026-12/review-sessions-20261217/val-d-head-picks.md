# Validation D: CREATE EBUSY becomes EIO (K372), commits 10442669c and 50aeb4d69

Read-and-test sub-session of the coordinator (local_f78da5ba-b5e9-4c85-9bfa-66d14d829502). Facts only; nothing landed, nothing pushed, no `codex/*` branch changed.

Rows: K372 (open O_CREAT returns EBUSY after 30 s, file may appear later) and K406 (EEXIST without O_EXCL after eight failed lookups).

## Status

- **Scratch head `claude/val-d`: NOT BUILT as briefed.** The pick series stopped at 10442669c (brief rule: a pick that needs code not on devel stops the series). Reason in "Build" below.
- **Linux gate: NOTRUN.** No host was taken. No tsan run. (Nothing to gate: the group did not build.)
- Mac checks: run on the scratch trees named below, not on `claude/val-d`.
- Evidence in this file: the Codex-history reds (b) and the devel-based diagnostic.

## Source identity

- devel: `46f4a5f09` (no K372 commits).
- `10442669c` (parent `3ab6311242`), `50aeb4d69` (parent `4cac73b32`).
- Order on `codex/astra-alpha-integration`: 10442669c first, 50aeb4d69 later. 50aeb4d69 sits on top of `4cac73b32` (K389 fixture commit, not in group D), so the D pair is not self-contained on devel.

## Build (what happened)

1. `claude/val-d` created from devel as a worktree at `/private/tmp/claude-501/s/709030231254/scratchpad/val-d`.
2. `git cherry-pick 10442669c`: conflict (DU) in `scripts/evidence/k372/retained.py`. That file exists only on the integration branch; it is created by `b4b8198a8` and changed by the D commit. Clean hunks: `src/client/efs_fuse/namespace.c`, `tests/test_create_credentials.py`.
3. Series stopped at 10442669c as the brief says. `50aeb4d69` was not picked. Cherry-pick aborted; worktree clean at devel.
4. Diagnostic only (not gated): the non-evidence hunks apply cleanly to devel. See the devel-based table below.

## Mac checks

Run on the commit trees, because `claude/val-d` does not exist as a built head.

| Check | Tree | Result |
|---|---|---|
| `scripts/gen_settings.py --check` | 50aeb4d69 tree | PASS, rc 0 |
| `tests/test_env_inventory.py` | 50aeb4d69 tree | rc 0 |
| `tests/test_make_test_recipe.py` | 50aeb4d69 tree | rc 0 |
| `tests/test_sanitizer_run.py` | 50aeb4d69 tree | rc 1: `VERDICT: FAIL (expected 144 catalogue entries, found 146)` |
| same | 3ab631124 (parent of 10442669c) | rc 1, same message |
| same | devel 46f4a5f09 | rc 0 |
| same | devel + D hunks (below) | rc 0 |

The sanitizer catalogue failure comes from the integration history, not from the K372 commits: it fails on the parent too.

Sliced tests for the changed create function: `tests/test_create_credentials.py` and `tests/test_create_request.py` (see (b)).

## (b) Red before, green after (Codex history)

Test files taken from the commit; source from the parent.

- **10442669c.** Parent `3ab631124` + commit's `tests/test_create_credentials.py`:
  `Assertion failed: (efs_fuse_create_at(1,"full",0640,&fi,&ino,NULL)==-EIO&&deadline==10&&ino==999), function main, file test.c, line 420.` rc 1. Behavioural assert, not a compile error.
  Commit tree: same test, rc 0.
- **50aeb4d69.** Parent `4cac73b32` + commit's `tests/test_create_request.py` and `scripts/evidence/k372/retained.py`:
  - `tests/test_create_request.py`: `Assertion failed: (efs_client_create_resume(&r,0)==EFS_ERR_BUSY&&!r.complete&&!r.attempted&&submits==count), ... line 488.` rc 1.
  - `retained.py`: rc 83 (commit message says 12 late submissions; cut lines show `late=1` in the late cuts; I did not recount the total).
  - Commit tree: `test_create_request.py` rc 0; `retained.py` rc 0; `order.py` rc 0 (5 offline controls, exact replies match across orders); `retained.py --wave814` rc 81: `total=13 wave814_violations=3 wrong_errno=0 not_absent=3 unresolved=1`.

So the commit fixes the two named checks; the wave-814 absence failures remain (K372 row: still red).

## Devel-based diagnostic (not gated)

Hunks applied to devel 46f4a5f09 with `git apply` (no conflict for source or test):

| Hunk | Test only on devel | Test + source on devel |
|---|---|---|
| 10442669c (namespace.c + test_create_credentials.py) | rc 1, `line 420` (same assert as above) | rc 0; `test_sanitizer_run.py` rc 0 |
| 50aeb4d69 (inode_rpc.c + test_create_request.py) | rc 1, `line 488` | rc 0 |

Both D source hunks pass their own tests on devel, without any integration-only file. Only the evidence script depends on the integration branch.

## (a)/(c)/(d)/(e) per commit

### 10442669c: EBUSY → EIO for an exhausted CREATE wait (`namespace.c`)

**(a) POSIX view.** Applies to `open(path, O_CREAT)` and `open(path, O_CREAT|O_EXCL)`, i.e. calls that arrive with a file handle (`fi`).
- Before: the create's single budget (`end = now + 30 s`, or the caller's deadline if sooner) runs out with the request unanswered → `-1`, `errno = EBUSY`.
- After: same condition → `-1`, `errno = EIO`.
- Also: a slot allocation refused when the inherited deadline has already passed → `EIO` now, `EBUSY` before (immediate, not after 30 s).
- Unchanged: a completed server verdict (`EXIST`, `QUOTA`, `OVERFLOW`, `ACCES`, and a completed `BUSY` result); `mknod` (no `fi`) keeps `EBUSY`; `mkdir` has its own path (`efs_fuse_mkdir_at`) and does not call the create path, so it is not touched.
- **Linux on a local file system:** `open(O_CREAT)` has no create timeout that returns an error: the caller sleeps in the kernel until the create completes, and returns success or an fs error (ENOSPC, EDQUOT, EROFS, EEXIST with O_EXCL, EIO on device or fs failure). `EBUSY` is not a create error on Linux. Man-page text checked: `open(2)` (search excerpt from man7.org mirrors: EBUSY only for O_EXCL on a block device in use; the full ERRORS list was not retrieved, so EIO on open is not confirmed from it).
- **Nearest comparable case (stalled backend):** NFS. A hard mount retries indefinitely (the caller blocks). A soft mount gives up and returns EIO after retrans/timeo (`nfs(5)`, search excerpt from man7.org mirrors). So EIO is the errno Linux uses for "the backend could not complete the operation in time".
- **xfs:** I did not read xfs source, and I ran nothing as root. Expected from general knowledge, not verified here: a local xfs create on a stalled device does not time out; it blocks in the kernel until the journal or I/O completes, and fails only with fs errors (EIO on I/O error or forced shutdown, ENOSPC). Treat that line as unverified until someone cites `fs/xfs/` source.

**(b)** Red and green above (Codex history and devel diagnostic).

**(c)** No new bound, default, retry, sleep or timeout. Uses the existing 30 s budget. Lines in the commit tree:
- `src/client/efs_fuse/namespace.c:125-127`: slot-allocation `expired` check and `return expired ? -EIO : …`.
- `src/client/efs_fuse/namespace.c:147-150`: `if (fi && create_rc == EFS_ERR_BUSY && !pending_create->request.complete && stats_now_ms() >= end) create_rc = EFS_ERR_IO;`.
- Test harness adds `expiry_ms` in `scripts/evidence/k372/retained.py` (not product code).

**(d) Overlap with held branches** (`git diff devel...<branch>` line ranges, not rebased):
- `claude/k398-fence`: `src/client/inode_rpc.c` hunk at 2672 (fence function). No overlap with `namespace.c`.
- `claude/times-fix`: `namespace.c` at 624-650 and 743-744; `inode_rpc.c` at 81, 1184, 4368, 4418, 4964, 4977-4980. No overlap with the D lines 125-150.
- `claude/k403-latch`, `claude/k387-get-order`, `claude/k385-mask`: no hunks in `namespace.c` or `inode_rpc.c`.

**(e) Verdict (agent's recommendation; the decision is the coordinator's):** land with a named change. Leave out the `scripts/evidence/k372/retained.py` hunk, which needs `b4b8198a8`. The `namespace.c` and `tests/test_create_credentials.py` hunks apply and pass on devel (table above).

**Facts for the user's decision:**
- With 10442669c alone, an attempted CREATE still sits queued with its owner after EIO. The file can still appear later. Measured before this change (K372 row, wave 758): after EIO the file was absent in 70 of 70; after EBUSY it existed in 2 of 3. Those are pre-D runs.
- A retry without `O_EXCL` after such an EIO, where the file did land, reaches the server's EXIST and then K406's lookup loop (see K406 below).
- Errno change for the caller: `EBUSY` → `EIO`. This is the user's decision (brief). Facts only here.

### 50aeb4d69: check the deadline before the first CREATE submission (`inode_rpc.c`)

**(a) POSIX view.** `open(O_CREAT…)` after the probe, admission or ACK refresh has used the budget.
- Before: the CREATE is still sent after the deadline. The server may apply it; the caller gets EBUSY after 30 s; the file may then appear (the 12 late submissions in the commit message).
- After: `efs_client_create_resume` returns `EFS_ERR_BUSY` before `attempted = 1`. The caller then cancels the never-sent identity (`efs_client_create_cancel`, `!attempted` path) and frees the slot. Combined with 10442669c, the caller gets `EIO`. Nothing was sent under that identity, so the file cannot appear later from it.
- Identities already attempted keep their existing recovery owner (commit message); those can still appear later.

**(b)** Red and green above.

**(c)** No new bound or timeout. One check of the existing deadline: `src/client/inode_rpc.c:2078` (commit tree), `if(!r->attempted && efs_client_rpc_past_deadline())return EFS_ERR_BUSY;`. Lines 2076-2077 are the comment.

**(d) Overlap:** none with the five branches (see above; `k398-fence` hunk is at 2672, `times-fix` hunks in `inode_rpc.c` are at 81, 1184, 4368+).

**(e) Verdict (agent's recommendation):** land with a named change. The source hunk and `tests/test_create_request.py` apply and pass on devel. Do not take `scripts/evidence/k372/retained.py` without `4cac73b32` and `b4b8198a8`, which sit on the integration branch. Note the parent dependency: 50aeb4d69 is stacked on the K389 fixture commit `4cac73b32`.

Facts for the user: wave-814 absence failures (3 violations, 1 unresolved) still stand after this commit; K372 row says still red. Live visibility not run.

## K406 interaction

- K406 (`namespace.c:156-183` on devel; `161-188` in the 10442669c tree): after the server's `EXIST` verdict without `O_EXCL`, the client looks the name up up to 8 times (sleeps 1, 2 … 64 ms, about 127 ms) and returns `EEXIST` if all fail.
- D does not enter that path for its own changes: the EIO conversion sets `create_rc = EFS_ERR_IO` before `fuse_create_errno`, so `e == -EIO`, and the slot-allocation `expired` branch returns `-EIO` before any lookup. The loop runs only for `e == -EEXIST`, i.e. a server EXIST verdict.
- Interaction that matters for K372's second half: after an EIO, a retry with `O_CREAT` (no `O_EXCL`) of a name that did land gets the server's EXIST, then K406's loop; if the eight lookups fail, that retry returns `EEXIST`. D does not change that; K406's fix decides it.
- D's EIO path prints the existing stderr line `create %s failed (EIO efs_rc=…)`; it does not call `fuse_create_eio_note`, so the `create-eio` diagnostic line is not emitted for these failures (`docs/how-it-works/failure-routes.md`, `create-eio`).

## Open facts for the user

1. EBUSY → EIO for exhausted `open(O_CREAT…)` waits: the user's decision (brief).
2. Attempted CREATEs can still land after EIO (K372's second half). Whether to cancel or retry them is not decided here.
3. K406 decides what a non-`O_EXCL` retry sees after the file lands; D does not change it.
4. Integration branch: sanitizer catalogue 146 vs expected 144 (fails at parent too).
5. The D pair is not a self-contained pair on devel (50aeb4d69 depends on 4cac73b32; 10442669c's evidence script depends on b4b8198a8).

## Left undone

- `claude/val-d` not built as a group head (series stopped by the brief's rule). No Linux gate, no tsan.
- The named Mac checks were run on the commit trees and the devel diagnostic tree, not on a `claude/val-d` head.
- xfs behaviour: from general knowledge and the NFS man page; xfs source not read.
- Scratch worktrees left for the coordinator to delete: `scratchpad/k372-p`, `k372-p2`, `k372-c1`, `k372-c2`, `val-d` (detached or `claude/val-d` branch; no push).

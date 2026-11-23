# K163: session fence after a member is killed, stale leader hint (W8, Nov 23 2026)

Verdict: FIX, with a residual. Cause traced by reading, reproduced live and with a deterministic stub; fixed in
`sess_rpc` (`src/mgmt/efs_mgmt.c`), in the retry of the plain fence steps and in the reporting of the cleanup budget
(`src/common/session_revoke.c`, `include/efs/session_revoke.h`). Live, one fence per kill, no retry wrapper, node9900,
36 rounds per tree: devel `72c7fcea2` 3 complete; head 31 complete. The other 5 are BEGIN answered BUSY (see Residual);
no failure is a stale-hint or cleanup failure any more. The K163 row is the coordinator's.

## Cause

`raft-session fence` submits every stage through `sess_rpc` (`src/mgmt/efs_mgmt.c`, the transport of
`struct efs_session_rpc` in `cmd_raft_session_fence`). A member that is not the leader answers
NOT_PRIMARY with a hint naming the leader it last knew. Right after a SIGKILL the survivors still name
the killed member until an election replaces it. `sess_rpc` then:

1. `sess_leader_address` asks the seed for the member list and resolves the hint to the dead member's address;
2. `efs_connect_declared(dead)` fails;
3. the old code answered `out->rc = EFS_ERR_IO` and returned at once. `out->leader_hint` kept the stale
   value, which is why the failure printed `rc=-1 primary=3`.

`efs_session_storage_barrier` (`src/common/session_revoke.c`) retries only BUSY and NOT_PRIMARY, for its
15 s deadline, every 100 ms. It never retries IO (an ambiguous transport result must not be resent), so
the first dead hint ended the fence: `phase=participant-floor rc=-1`. The row said the barrier "got
NOT_PRIMARY"; it got IO, converted below it. The barrier loop was right; the conversion was the gap.

A connect that fails sends nothing, so the request was not proposed: that is a definite non-admission, the
same class as the NOT_PRIMARY the hint came in. A failure after the request was sent (`send_recv`) is still IO.

K156 (a non-serving member answers NOT_PRIMARY without a hint; ladders ask another voter) did not change
this route: both files were identical on devel before and after K156, and the
no-hint branch of `sess_rpc` (retry the seed) already existed. K156 only makes the no-hint answer more likely.

## Fix

1. `sess_rpc` (`src/mgmt/efs_mgmt.c`; `session_revoke.c` only passes through `sess_seed_submit`): when the dial
   to a redirected target (a hint, not the seed) fails, nothing was sent, so the request was not proposed: definite
   non-admission, the class of the answer that carried the hint. The call takes the next member of LIST_NODES
   (`sess_next_member`, skipping the seed and the member just left) as its next of the existing eight attempts: no
   pause, no extra attempt. With no other member it ends NOT_PRIMARY at once. A failing seed stays IO (status 3).
   Deviation from the review (N2): `efs_connect_declared` does not tell a refused connect from a refused
   declaration, and `tests/test_declaration_gate_handler.py` forbids a second `efs_connect_tcp` in efs-mgmt, so a
   member that refuses the declaration (version) is skipped like a down one and the fence ends NOT_PRIMARY
   (status 7) and says so in its error output.
2. `session_revoke.c`: the 15 s loop of `efs_session_storage_barrier` (100 ms between tries, the existing
   deadline) is now `sess_retry_until`; BEGIN, the three session reads, the bitmap reads and ACK use it through
   `sess_rpc_np` with NOT_PRIMARY as the only retried result (BUSY of BEGIN is not a no-op certificate and is not
   retried). The barrier phases (`storage-fence`, `participant-floor`, `finish`) keep BUSY and NOT_PRIMARY.
   No new timeout, attempt count or sleep: the pause is the existing 100 ms of the loop.
   Cleanup keeps its own 20 s loop (`efs_session_cleanup_bounded`); a budget that ends on NOT_PRIMARY now returns NOT_PRIMARY
   (reason `no-member-admitted`), not BUSY.

## Test and mutants

`tests/test_k163_stale_hint.py` (fast suite, row in `tests/budgets.tsv`). A stub seed answers the declaration,
LIST_NODES (member 3 on a bound, never-listening port) and RAFT_MKFS:

1. `commands-policy`: a stale hint ends rc=-15 after one request (devel: -1), the next call is admitted;
2. a closed seed stays rc=-1;
3. `raft-session fence` (one touched shard): the first request of each kind (BEGIN, session GET, STORAGE_FENCE, bitmap
   read, FENCE_LOC, ACK, FINISH, and the final GET, keyed on FINISH having been seen) is stale; the fence completes (devel: fails at BEGIN, rc=-1; checked on node9900);
4. BEGIN answered BUSY once is not retried (fence ends rc=-13).

`tests/test_storage_fence_retry.py` (deterministic clock) now also covers the NOT_PRIMARY-only loop: BUSY returns
at once, NOT_PRIMARY retries for 150 tries to the 15 s deadline and restores the caller's deadline.

`scripts/evidence/k163/mutants.py TREE` (scratch copy, rebuilds `efs-mgmt` per mutant): 9 of 9 killed on node9900:
dead hint answers IO; the seed treated as a hint; dead hint ends the call (no next member); BEGIN, session GET, final GET,
bitmap word read and ACK each on plain `sess_rpc`; BEGIN BUSY retried. The cleanup NOT_PRIMARY report is covered by
`tests/test_session_cleanup_cli.py` (no mutant).
The earlier "7 of 7" was wrong for the final GET: the stub answered both GETs under one kind, so that mutant survived; fixed.

## Live driver

`scripts/evidence/k163/live_fence.py TREE ROUNDS`: four formed efsd on private ports; per round admit a ticket,
SIGKILL the leader of group 0 or 2, run `raft-session fence` once through a survivor, no retry wrapper. Six copies in
parallel, six rounds each (36 per tree), node9900, trees from `git archive`, built there. Load average at batch
start 9.4 (devel) and 9.0 (head), other sessions' work on the host; each batch adds six clusters. Raw logs:
`~/efs-artifacts/w8-k163-20261123/` (`r5-*.log`, `trace*.log` for the debug build; every file is in the
`SHA256SUMS` there, which hashes to `8a7f59190b6f601c...`). Earlier batches (36 rounds each, load 0.6: devel
`c60946b3f` 3 of 36, first head 23 of 36; first fix version 10 of 24) agree and are superseded.

| Tree | Rounds | fence rc=0 | begin IO (-1) | begin BUSY (-13) | participant-floor IO | cleanup |
|---|---|---|---|---|---|---|
| devel `72c7fcea2`, load 3.2 at start | 36 | 3 | 18 | 2 | 9 | 4 (IO) |
| head (this page's commit), load 2.5 at start | 36 | 31 | 0 | 5 | 0 | 0 |

Six copies in parallel add six clusters each; the load shown is the host's before the batch. Logs `r5-*.log`. The
earlier head (before the next-member rotation) completed 26 of 36 with 9 cleanup failures, all victim member 2.

## Residual

- **BEGIN answered BUSY**, 5 of 36 on the head (2 of 36 on devel), 0.4 to 0.9 s after the kill, victims 2 and 3. BEGIN is not
  retried on BUSY by design: a BUSY of BEGIN is not a no-op certificate. Cause not traced: the candidates are the read-authority
  expiry mapped to BUSY while the new leader is not yet readable (`host_submit_read`, `raft_host.c`) and a session still FENCING.
  Left open; it is not a stale hint.

### Cleanup after killing member 2 (traced, fixed)

Not an election. A debug build (scratch copy, one `TRACE` line per `sess_rpc` attempt and reply) of the same live
loop showed, for every failing round (victim member 2, in group 0 and in group 2 alike): the `EFS_MD_REQ_SESSION_APPEND_NEXT`
(`c1=38`) requests of the cleanup go to the seed (member 1), which answers NOT_PRIMARY with hint 1 (member 2) every
50 ms for the whole 20 s budget. The leaders of groups 0 and 2 were settled within 1 s (polled every second:
`{0: 1, 2: 3}`). The hint is not a leader: `host_pick_peer` (`src/server/raft_host.c`) answers a member that does not
host both groups of a dual-group step with the lowest member that does (`rid` order, `skip=-1`), up or down. With four
members that is member 2, so as long as member 2 is down the seed names it. The old and the first-round code could not leave
that: the dead hint ended the call (IO), then NOT_PRIMARY at the caller, and the caller restarted at the seed for 20 s;
the budget ended on NOT_PRIMARY and `efs_session_cleanup_bounded` reported its initial BUSY, printed
`uncertified-busy` (a reason that names a BUSY certificate that never existed).

Fix (same rule, no new pause or attempt): `sess_rpc` takes the next member of LIST_NODES in list order, skipping the seed
and the member just left, once per attempt of its existing eight, instead of ending the call; a member that serves
or hints a live leader proceeds as before. With no other listed member the call still ends NOT_PRIMARY at once (the
unit stub). `efs_session_cleanup_bounded` returns NOT_PRIMARY when its budget ends on it, and
`efs_session_cleanup_reason` names it `no-member-admitted` (status 7, not 3). The server hint is the cause; fixing it
(skip members that are down) belongs to `raft_host.c`, outside this task's scope: **follow-up for the coordinator**.

## Host checks

Head `404763f59` (devel `1ef2fdc3d`, wave 118, merged; wave 118 does not touch `src/mgmt` or `session_revoke.c`), node9900,
Python 3.9.25, logs `r7-*.log` (checked tree: `604ce1555` merged, plus the one-line `test_mgmt_session_routing.py` fix below):

| Check | Result |
|---|---|
| `make -j16 efsd efs-mgmt` | exit 0 |
| `tests/test_k163_stale_hint.py` | devel `72c7fcea2` FAIL (part 1), head PASS (parts 1 to 4, 3a) |
| mutants (`mutants.py`, 9) | 9 of 9 killed, unmutated PASS, exit 0 |
| `make -i -j16 test EFS_TEST_JOBS=8` | one ignored error: `test_mgmt_session_routing.py` did not compile (it slices `sess_rpc` by text and lacked `sess_next_member`); fixed, test PASS on the host; everything else passed |
| TSan (`make tsan-check`) | PASS, 70 run, 0 failed |
| ASan (`make asan-check`) | PASS, 84 run, 0 failed |

The full `make test` was not rerun after the one-line fix; TSan and ASan ran on the tree before it.

## Time without progress

`efs_client_session_end` reports progress only per finished fence or cleanup item. BEGIN, the two GETs, the storage-fence and the bitmap reads
now wait for a leader up to 15 s each, so a revoke can be silent for as long as an election lasts. With today's election times
(observed: a stale hint cleared in 0.7 s; 12 of 12 leaders settled within 1 s) that is far below the stop tooling's 30 s
no-progress window; only an election longer than 30 s, or a lost quorum, reaches it, and then the first call that runs out its 15 s
ends the revoke with NOT_PRIMARY (status 7, "no member admitted the request"), so the silence is at most 15 s plus the
calls before it. I did not read the stop tooling's own window logic.

A hinted member that refuses the protocol declaration (version) is now treated as a member to skip: the call goes to the next
member and, with none left, ends NOT_PRIMARY; the fence prints "members were down, or refused the protocol declaration".

## Not verified

- Why BEGIN answers BUSY in 5 of 36 rounds (not traced; see Residual).
- The server hint itself (`host_pick_peer` names a down member): not changed; follow-up for `raft_host.c`.
- A member that refuses the declaration (version) is skipped like a down one; not exercised.
- the load 25 or more sighting on fstor007 (not used).
- A member killed after the request was sent (IO from `send_recv`) is unchanged: ambiguous, not resent.

## Reproduce

```
COPYFILE_DISABLE=1 git archive <ref> | gzip | orcd node9900 "tar -xz -C /tmp/efs-w8-x"
make -j16 efsd efs-mgmt EFS_FUSE_PREFIX=<libfuse>
python3 tests/test_k163_stale_hint.py .          # fails on devel, passes with the fix
python3 scripts/evidence/k163/live_fence.py . 6  # one copy; run six in parallel for load
python3 scripts/evidence/k163/mutants.py .       # scratch copy only
```

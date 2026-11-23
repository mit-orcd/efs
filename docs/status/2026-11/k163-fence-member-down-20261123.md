# K163: session fence after a member is killed, stale leader hint (W8, Nov 23 2026)

Verdict: FIX, with a residual. Cause traced by reading, reproduced live and with a deterministic stub; fixed in
`sess_rpc` (`src/mgmt/efs_mgmt.c`) and in the retry of the plain fence steps (`src/common/session_revoke.c`).
Live, one fence per kill, no retry wrapper: 3 of 36 complete on devel `c60946b3f`, 23 of 36 on the head
(`784a7d029`). The other 13 are not stale-hint failures: 9 in cleanup and 4 BEGIN answered BUSY, see Residual.
The K163 row is the coordinator's.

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
this route: `git diff c60946b3f HEAD -- src/mgmt/efs_mgmt.c src/common/session_revoke.c` is empty, and the
no-hint branch of `sess_rpc` (retry the seed) already existed. K156 only makes the no-hint answer more likely.

## Fix

1. `sess_rpc` (`src/mgmt/efs_mgmt.c`; `session_revoke.c` only passes through `sess_seed_submit`): when the dial
   to a redirected target (a hint, not the seed) fails, the call returns NOT_PRIMARY at once. Nothing was sent, so
   the request was not proposed: definite non-admission, the class of the answer that carried the hint. No pause,
   no loop, no extra dial (the one dial the old code made); the caller's next `sess_rpc` starts at the seed again.
   A failing seed stays IO (status 3). Deviation from the review (N2): `efs_connect_declared` does not tell a
   refused connect from a refused declaration, and the declaration gate test
   (`tests/test_declaration_gate_handler.py`) forbids a second `efs_connect_tcp` in efs-mgmt, so a hinted member
   with a version mismatch also ends NOT_PRIMARY (status 7, retried to the deadline, never completes) instead of IO.
2. `session_revoke.c`: the 15 s loop of `efs_session_storage_barrier` (100 ms between tries, the existing
   deadline) is now `sess_retry_until`; BEGIN, the three session reads, the bitmap reads and ACK use it through
   `sess_rpc_np` with NOT_PRIMARY as the only retried result (BUSY of BEGIN is not a no-op certificate and is not
   retried). The barrier phases (`storage-fence`, `participant-floor`, `finish`) keep BUSY and NOT_PRIMARY.
   No new timeout, attempt count or sleep: the pause is the existing 100 ms of the loop.
   Cleanup keeps its own 20 s loop (`efs_session_cleanup_bounded`).

## Test and mutants

`tests/test_k163_stale_hint.py` (fast suite, row in `tests/budgets.tsv`). A stub seed answers the declaration,
LIST_NODES (member 3 on a bound, never-listening port) and RAFT_MKFS:

1. `commands-policy`: a stale hint ends rc=-15 after one request (devel: -1), the next call is admitted;
2. a closed seed stays rc=-1;
3. `raft-session fence`: the first request of each kind (BEGIN, session GET, STORAGE_FENCE, bitmap reads, FINISH,
   final GET) is stale; the fence completes (devel: fails at BEGIN, rc=-1; checked on node9900);
4. BEGIN answered BUSY once is not retried (fence ends rc=-13).

`tests/test_storage_fence_retry.py` (deterministic clock) now also covers the NOT_PRIMARY-only loop: BUSY returns
at once, NOT_PRIMARY retries for 150 tries to the 15 s deadline and restores the caller's deadline.

`scripts/evidence/k163/mutants.py TREE` (scratch copy, rebuilds `efs-mgmt` per mutant): 7 of 7 killed on node9900
at `12955198c`: dead hint answers IO; the seed treated as a hint; BEGIN, session GET, final GET, bitmap word read
each on plain `sess_rpc`; BEGIN BUSY retried. Not covered by the stub: ACK (needs a touched shard; live only).

## Live driver

`scripts/evidence/k163/live_fence.py TREE ROUNDS`: four formed efsd on private ports; per round admit a ticket,
SIGKILL the leader of group 0 or 2, run `raft-session fence` once through a survivor, no retry wrapper. Six copies in
parallel, six rounds each (36 per tree), node9900, trees from `git archive`, built there. Load average at batch
start 0.64 (devel) and 0.65 (head); each batch adds six clusters. Raw logs: `~/efs-artifacts/w8-k163-20261123/`
(`lf3-dev3-*.log`, `lf3-fix3-*.log`, `lf4-1.log`, listed in `SHA256SUMS` there, which itself hashes to
`aee4027e91aa656d...` at the time of writing).

| Tree | Rounds | fence rc=0 | begin rc=-1 (IO) | begin rc=-13 | participant-floor rc=-1 | cleanup |
|---|---|---|---|---|---|---|
| devel `c60946b3f` | 36 | 3 | 23 | 3 | 6 | 1 (rc=-1) |
| head `784a7d029` | 36 | 23 | 0 | 4 | 0 | 9 (rc=-13) |

Earlier 24-round runs of the first version of the fix (`a310283bf`: 10 of 24, 7 ended `begin` status 7) are
superseded by this table.

## Residual

- **BEGIN answered BUSY** (4 of 36 on the head, 3 on devel): the reply is BUSY at once (0.4 s), right after the
  previous round restarted the killed member; BEGIN is not retried on BUSY by design. Not analysed further.
- **Cleanup, 9 of 36 on the head, all with victim member 2, 20 s, rc=-13 `uncertified-busy`.** What the code does:
  `efs_session_cleanup_bounded` retries NOT_PRIMARY every 50 ms for its 20 s budget (`EFS_SESSION_CLEANUP_BUDGET_MS`)
  and, when the budget ends with no other result, returns its initial value EFS_ERR_BUSY. So these runs got
  NOT_PRIMARY (hint naming the killed member 2) for the whole 20 s. After the failure the survivors lead both
  groups (`lf4-1.log`: groups 0 and 2 led by member 3), so the election finished, but not within 20 s for the
  groups cleanup used; which group and why was not traced. Did my change cause it? It did not create the
  unavailability: on devel the same state ended at once as rc=-1 (IO, 1 of the 4 rounds that reached cleanup);
  the head waits the 20 s and reports BUSY. The head reaches cleanup in 32 of 36 rounds, devel in 4 of 36, so
  the counts are not comparable as rates. The budget is unchanged.

## Host checks

Head `12955198c` product code (the later commit changes tests and the driver only), node9900, Python 3.9.25,
shared with a wave gate (load 1.5 to 18):

| Check | Result |
|---|---|
| `make -j16 all` | 0 |
| `tests/test_k163_stale_hint.py` | devel FAIL (part 1), head PASS (4 parts) |
| mutants | 7 of 7 killed, unmutated PASS |
| `test_make_test_recipe.py` | 0 |
| TSan, ASan (`make tsan-check`, `asan-check`) | each 1 failed (70, 84 run): `meta_apply` at `tests/test_meta_apply.c:2193` (K161); also fails on the base `fd14c1cf3` |
| `make test` at `12955198c` | rc=2: `tests/test_storage_fence_retry.py` sliced the barrier by its old text (my change broke it); fixed in `784a7d029` |
| `make test` at `784a7d029` | RESULT_TEST |

## Not verified

- Why cleanup sees NOT_PRIMARY for 20 s after killing member 2, and why BEGIN is BUSY after the restart.
- ACK on the head through the stub; the load 25 or more sighting on fstor007 (not used).
- A member killed after the request was sent (IO from `send_recv`) is unchanged: ambiguous, not resent.

## Reproduce

```
COPYFILE_DISABLE=1 git archive <ref> | gzip | orcd node9900 "tar -xz -C /tmp/efs-w8-x"
make -j16 efsd efs-mgmt EFS_FUSE_PREFIX=<libfuse>
python3 tests/test_k163_stale_hint.py .          # fails on devel, passes with the fix
python3 scripts/evidence/k163/live_fence.py . 6  # one copy; run six in parallel for load
python3 scripts/evidence/k163/mutants.py .       # scratch copy only
```

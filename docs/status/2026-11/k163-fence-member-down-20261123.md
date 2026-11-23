# K163: session fence after a member is killed, stale leader hint (W8, Nov 23 2026)

Verdict: cause traced by reading and reproduced deterministically with a stub; fixed in `sess_rpc`
(`src/mgmt/efs_mgmt.c`); the live K54 race was NOT reproduced (see the table). The K163 row is the
coordinator's.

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

In `sess_rpc`: when the connect to a redirected target fails, fall back to the seed, set rc to
NOT_PRIMARY and continue inside the same 8 attempts and 50 ms pause; the seed knows the new leader once
it is elected. A seed that cannot be reached stays IO (fail closed, no loop). The barrier then keeps
reselecting inside its existing 15 s deadline. No new timeout, attempt or sleep: a stale hint costs two of
the eight attempts (request, failed dial), the pause is the existing one.

Every `sess_rpc` caller gets this (BEGIN, FINISH, the ACK, the commands-policy and expiry commands): a
dead hint now ends as NOT_PRIMARY (status 7, definite, can be repeated) instead of IO (status 3).

## Test and mutants

`tests/test_k163_stale_hint.py` (fast suite, row in `tests/budgets.tsv`): a stub seed on a private port
answers the declaration, LIST_NODES (member 3 on a closed port) and RAFT_MKFS (first NOT_PRIMARY hint=2);
`efs-mgmt commands-policy NODE:PORT get` runs through the same `sess_rpc`.

1. stale hint then the seed admits: exit 0 (devel: rc=-1);
2. the seed names the dead member every time: 8 attempts (4 requests), rc=-15;
3. the seed itself closed: rc=-1.

`scripts/evidence/k163/mutants.py TREE` (scratch copy, builds efs-mgmt): three mutants, all killed
(fallback keeps the dead target; fallback also for the seed; no fallback).

## Runs (node9900, binaries built from the commits named; raw logs outside Git in `~/efs-artifacts/w8-k163-20261123/` on node9900, deleted with the trees)

| What | Tree | Result | Load (uptime 1 min) |
|---|---|---|---|
| stub test | devel `c60946b3f` | FAIL, rc=-1 at part 1 | 6.2 |
| stub test | branch base `fd14c1cf3` | FAIL, rc=-1 at part 1 | 6.2 |
| stub test | base + fix | PASS 3 of 3 runs, 0.29 s each | 6.1 to 6.8 |
| mutants | base + fix | 3 of 3 killed, unmutated PASS | 2.9 |
| K54 test in a loop, 4 parallel | branch base | 8 of 8 PASS, no `participant-floor` | 6.5 to 6.9 |
| K54 test in a loop, 4 parallel | base + fix | 8 of 8 PASS | 6.5 to 6.9 |
| K54 test in a loop, 8 parallel | branch base | 16 of 16 PASS | 2.4 to 3.3 (start of each batch) |

The live window did not open at node9900 load 2 to 7 (wave 116 saw it once at load 25 to 30 on
fstor007): 0 of 24 failures on the base. Devel `c60946b3f` was only run through the stub; its efs-mgmt
source is the same as the base's. The wave 117 gate checks are listed in the report (build, make test,
sanitizers); their results are in the session report, not on this page.

## Reproduce

```
COPYFILE_DISABLE=1 git archive HEAD | orcd node9900 'tar -x -C /tmp/efs-w8-x'   # on a build host
make -j16 efsd efs-mgmt EFS_FUSE_PREFIX=<libfuse>
python3 tests/test_k163_stale_hint.py .          # fails on devel, passes with the fix
python3 scripts/evidence/k163/mutants.py .       # scratch copy only
```

## Not verified

- The live race itself (SIGKILL of the session group's leader, fence at once, under load 25 or more): not
  reproduced in 24 runs, so the fix is proven on the stub path, not on the original sighting.
- fstor007 (the host of the sighting) was not used.
- A member killed after the request was sent (IO from `send_recv`) is unchanged: still ambiguous, still not resent.
- Whether the barrier's 15 s covers an election under load 25 or more: it is the existing deadline, not changed.

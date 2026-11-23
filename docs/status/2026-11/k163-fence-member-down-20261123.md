# K163: session fence after a member is killed, stale leader hint (W8, Nov 23 2026)

Verdict: cause traced by reading, reproduced live (participant-floor, rc=-1, primary=<killed member>) on devel
and the branch base, and with a deterministic stub; fixed in `sess_rpc` (`src/mgmt/efs_mgmt.c`). The phases
without the barrier (begin, cleanup) still fail under the same kill and are listed below. The K163 row is the coordinator's.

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

In `sess_rpc`: when the connect to a redirected target fails, fall back to the seed through the existing
no-hint branch (`reseed:`: seed again, the existing 50 ms pause), with rc NOT_PRIMARY. A seed that cannot
be reached stays IO (fail closed, no loop). The barrier then keeps reselecting inside its existing 15 s
deadline. No new timeout, attempt or sleep: a stale hint costs two of the eight attempts (request, failed dial).

Which phases of `efs_session_revoke` benefit: the ones through `efs_session_storage_barrier` (15 s, 100 ms
pause): `storage-fence`, `participant-floor`, `finish`. Plain `sess_rpc` (8 attempts, about 0.4 s) are BEGIN,
the session reads, `participant-ack` and the final read; `cleanup` has its own 20 s loop
(`efs_session_cleanup_bounded`). For the plain ones a dead hint now ends as NOT_PRIMARY (status 7, definite,
repeatable) instead of IO (status 3), but still ends after the 8 attempts.

## Test and mutants

`tests/test_k163_stale_hint.py` (fast suite, row in `tests/budgets.tsv`): a stub seed answers the
declaration, LIST_NODES (member 3 on a bound, never-listening port) and RAFT_MKFS (first answer NOT_PRIMARY
hint=2); `efs-mgmt commands-policy NODE:PORT get` goes through the same `sess_rpc`. It does not drive the
fence, so the barrier-plus-`sess_rpc` composition is covered only by the live driver below.

1. stale hint then the seed admits: exit 0 (devel: rc=-1);
2. the seed names the dead member every time: 8 attempts (4 requests), rc=-15;
3. the seed itself unreachable: rc=-1.

`scripts/evidence/k163/mutants.py TREE` (scratch copy): three mutants (reseed keeps the dead target;
fallback also for the seed; no fallback) must all be killed.

## Live driver

`scripts/evidence/k163/live_fence.py TREE ROUNDS`: four formed efsd on private ports; per round admit a
ticket, SIGKILL the leader of group 0 or 2, run `raft-session fence` once through a survivor, no retry wrapper.
Six copies in parallel, four rounds each, per tree (24 rounds). Trees: `git archive` of devel `c60946b3f`,
of the branch base `fd14c1cf3`, and of the fix head `a310283bf`; efsd and efs-mgmt built on node9900.

| Tree | Rounds | fence rc=0 | participant-floor rc=-1 | begin | cleanup |
|---|---|---|---|---|---|
| devel `c60946b3f` | 24 | 3 | 6 | 14 (status 3) | 1 |
| base `fd14c1cf3` | 24 | 6 | 6 | 11 (status 3) | 1 |
| fix `a310283bf` | 24 | 10 | 0 | 7 (status 7) | 7 (status 3) |

Load at start of each tree's batch: 3.3, 2.8, 2.3 (1 min average, node9900; the batch itself adds six
clusters). In every participant-floor failure `primary=` named the killed member, as in the wave 116 sighting
(`rc=-1 primary=3`, scenario (i) of the K54 test).

Other runs on node9900: stub test FAIL on devel and base (rc=-1 at part 1), PASS on the fix; the K54 test
itself passed 8 of 8 and 16 of 16 on the base at load 2 to 7 (its retry wrapper hides begin and cleanup, and
the participant-floor window did not open there).

Host checks on the fix head `a310283bf` (node9900, Python 3.9.25; load 0.7 to 20, other sessions share it):

| Check | Result |
|---|---|
| `make -j16 all`, `make -j16 efsd` | 0, 0 |
| `tests/test_k163_stale_hint.py` | devel archive FAIL, base FAIL, fix PASS |
| mutants | 3 of 3 killed, unmutated PASS |
| `test_make_test_recipe.py`, `gen_settings.py --check` | 0, 0 |
| `make test` | stops at rc=2: `tests/test_not_running_reply.py` (K156) does not compile on Python 3.9 (nested quotes in an f-string, line 67); the same on devel `c60946b3f`. Tests after it, including this one, did not run inside `make test` |
| TSan, ASan (`sanitizer_check.sh`) | each 1 failed (70 and 84 run): `meta_apply` at `tests/test_meta_apply.c:2193` (K161); `./tests/test_meta_apply` also exits 1 on the base `fd14c1cf3` |

None of the three failures is in a file this change touches.

## Reproduce

```
COPYFILE_DISABLE=1 git archive <ref> | gzip | orcd node9900 "tar -xz -C /tmp/efs-w8-x"
make -j16 efsd efs-mgmt EFS_FUSE_PREFIX=<libfuse>
python3 tests/test_k163_stale_hint.py .          # fails on devel, passes with the fix
python3 scripts/evidence/k163/live_fence.py . 4  # one copy; run several for load
python3 scripts/evidence/k163/mutants.py .       # scratch copy only
```

Raw driver logs stay on node9900 in `~/efs-artifacts/w8-k163-20261123/` (kept there, not in Git).

## Not verified, remaining

- BEGIN (and the session reads, ACK) after the kill: 7 of 24 rounds on the fix end NOT_PRIMARY (status 7)
  after the 8 attempts. Fixing that needs a NOT_PRIMARY-only retry loop around BEGIN inside a deadline;
  raising the 8 is not allowed. The K54 test hides it by repeating the command on `phase=begin`.
- `cleanup` fails status 3 in 7 of 24 rounds on the fix (1 on devel): a different path
  (`efs_session_cleanup_bounded`), not analysed here; the K54 test repeats it too.
- The cause of those two was not traced; the first-failing-reply rc was not recorded per round.
- fstor007 (the host of the sighting) was not used; load 25 or more was not reproduced.
- A member killed after the request was sent (IO from `send_recv`) is unchanged: ambiguous, not resent.

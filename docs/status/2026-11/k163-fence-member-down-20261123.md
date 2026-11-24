# K163: session fence after a member is killed, stale leader hint (W8, Nov 23 2026)

Verdict: FIX. Cause traced by reading, reproduced live and with a deterministic stub; fixed in `sess_rpc`
(`src/mgmt/efs_mgmt.c`), in the retry of the fence steps and in the reporting of the cleanup budget
(`src/common/session_revoke.c`, `include/efs/session_revoke.h`). Live, one fence per kill, no retry wrapper, node9900,
36 rounds per batch: devel `72c7fcea2` 3 complete; the final head 72 of 72 (two batches). Earlier heads: 26, then 31
of 36 (see Residual history). The K163 row is the coordinator's.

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
   non-admission, the class of the answer that carried the hint. The call rotates to the next member by advertised id
   (`sess_next_member`; chosen by id, not by list order, because `handler.c` copies the server's node array and does not
   promise an order), as one of its existing eight attempts: no pause, no extra attempt. A per-call set of ids is kept:
   a member whose dial failed, or that only hinted at one that failed, is not tried again, and a reply whose hint names
   a failed member rotates instead of dialing it. With dual hosts 2 and 7 and member 2 down, the sequence is seed, 2
   (fails), 3 (hints 2), 7. With no member left the call ends NOT_PRIMARY at once; a failing LIST_NODES keeps its own
   rc (IO or PROTO). A failing seed stays IO (status 3). Deviation from the review (N2): `efs_connect_declared`
   does not tell a refused connect from a refused declaration, and `tests/test_declaration_gate_handler.py` forbids a
   second `efs_connect_tcp` in efs-mgmt, so a member that refuses the declaration (version) is skipped like a down
   one and the fence ends NOT_PRIMARY (status 7) and says so in its error output.
2. `session_revoke.c`: the 15 s loop of `efs_session_storage_barrier` (100 ms between tries, the existing
   deadline) is now `sess_retry_until`; BEGIN, the three session reads, the bitmap reads and ACK use it through
   `sess_rpc_np` with NOT_PRIMARY as the only retried result; BEGIN goes through `sess_rpc_begin`, which retries BUSY too
   (see BEGIN below). The barrier phases (`storage-fence`, `participant-floor`, `finish`) keep BUSY and NOT_PRIMARY.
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
3a. placement: a seed that always hints a down member (member 2) and a live third member: served after one hint;
3b. dual hosts 2 and 7, member 2 down, list not in id order: seed, 2 (dial fails), 3 (hints 2), 7 serves; no member left:
    NOT_PRIMARY after one request; a failing LIST_NODES keeps its rc (IO);
4. BEGIN answered BUSY once is retried in the same deadline; the fence completes.

`tests/test_storage_fence_retry.py` (deterministic clock) now also covers the NOT_PRIMARY-only loop: BUSY returns
at once, NOT_PRIMARY retries for 150 tries to the 15 s deadline and restores the caller's deadline.

`scripts/evidence/k163/mutants.py TREE` (scratch copy, rebuilds `efs-mgmt` per mutant): 12 of 12 killed on node9900:
dead hint answers IO; the seed treated as a hint; dead hint ends the call (no next member); the dead set not kept for a
rotated member; the skip set ignored; a LIST_NODES failure turned into NOT_PRIMARY; BEGIN, session GET, final GET, bitmap
word read and ACK each on plain `sess_rpc`; BEGIN BUSY not retried. The cleanup NOT_PRIMARY report is covered by
`tests/test_session_cleanup_cli.py` (no mutant). The earlier "7 of 7" was wrong for the final GET (the stub answered both
GETs under one kind, so that mutant survived); fixed and recounted.

## Live driver

`scripts/evidence/k163/live_fence.py TREE ROUNDS`: four formed efsd on private ports; per round admit a ticket,
SIGKILL the leader of group 0 or 2, run `raft-session fence` once through a survivor, no retry wrapper. Six copies in
parallel, six rounds each (36 per tree), node9900, trees from `git archive`, built there. Load average at batch
start 9.4 (devel) and 9.0 (head), other sessions' work on the host; each batch adds six clusters. Raw logs:
`~/efs-artifacts/w8-k163-20261123/` (`r5-*.log`, `trace*.log` for the debug build; every file is in the
`SHA256SUMS` there, which hashes to `e74075e5397e03e5...`). Earlier batches (36 rounds each, load 0.6: devel
`c60946b3f` 3 of 36, first head 23 of 36; first fix version 10 of 24) agree and are superseded.

| Tree | Rounds | fence rc=0 | begin IO (-1) | begin BUSY (-13) | participant-floor IO | cleanup |
|---|---|---|---|---|---|---|
| devel `72c7fcea2`, load 3.2 at start | 36 | 3 | 18 | 2 | 9 | 4 (IO) |
| final head `9ebb2090f` + mutants fix, load 0.9 at start | 72 (2 batches) | 72 | 0 | 0 | 0 | 0 |

Six copies in parallel add six clusters each; the load shown is the host's before the batch. Logs `r5-*.log` (devel) and
`r9-live-*.log` (head). History of the head: before the next-member rotation 26 of 36 (9 cleanup failures, all victim
member 2); with the rotation 31 of 36 (the other 5 were BEGIN answered BUSY, retried now).

## Residual

- **BEGIN answered BUSY** (5 of 36 on the head before, 0.4 to 0.9 s after the kill): BEGIN now retries BUSY inside the
  15 s window (`sess_rpc_begin`). A repeat of the same bytes is safe in every state BEGIN can meet
  (`efs_session_begin_fence`, `src/meta/session.c`; states are ACTIVE and FENCING only): record not found changes nothing;
  FENCING is a no-op OK; ACTIVE raises the epoch once. If another coordinator finished the fence between two sends, the
  repeat opens a new epoch, which the GET that follows reads; every later step is bound to that epoch (a stale epoch is
  refused STALE, never completed). `src/client/inode_rpc.c` said "a second BEGIN only raises the epoch"; that is true only
  from ACTIVE, and the comment is corrected. The reviewer's reading of the BUSY (the server's forward to the dead leader
  answers BUSY before any append, `raft_host.c:5153-5162`, `:5259-5261`) fits the 0.4 s; I did not trace it, only
  removed the failure: 72 of 72 complete.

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

Head `9ebb2090f` (devel `1ef2fdc3d` merged; only `mutants.py` differs in the final commit), node9900, Python 3.9.25, load 0.7 to 1.1, logs `r9-*.log`:

| Check | Result |
|---|---|
| `make -j16 efsd efs-mgmt` | exit 0 |
| `tests/test_k163_stale_hint.py` | devel `72c7fcea2` FAIL (part 1), head PASS (1.7 s) |
| mutants (`mutants.py`, 12) | 12 of 12 killed, unmutated PASS, exit 0 |
| `make -i -j16 test EFS_TEST_JOBS=8` | exit 0, no ignored errors |
| TSan (`make tsan-check`) | PASS, 70 run, 0 failed |
| ASan (`make asan-check`) | PASS, 84 run, 0 failed |

A first attempt of this run failed because I had deleted the scratch `TMPDIR` (live loops and `make test` found no directory); it is replaced by the run above.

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

- The cause of the BEGIN BUSY is the reviewer's reading, not traced; the failure is removed by the retry.
- A member that refuses the declaration (version) is skipped like a down one; not exercised.
- The server hint is K168 (next section). The zero-hint rule is covered by a unit test of the real reply builders (and a source-text check in the live test).
- The load 25 or more sighting on fstor007 (not used). A member killed after the request was sent (IO from
  `send_recv`) is unchanged: ambiguous, not resent.

## K168: the server hint

Cause: `host_pick_peer` names the lowest member that hosts both groups without asking whether it is up, so a member that is down is
named for as long as it is down. A failed forward also left the zeroed reply from `host_rpc_submit` (hint 0), which clients read as node 1.

Fix (`src/server/raft_host.c`, hint functions only; the forward picks still use `host_pick_peer`): `host_hint_peer` names the remembered
leader (single group) or the lowest hosting member that is not self and not believed down, else -1. `host_peer_believed_down` uses what
the member already knows: the heartbeat down mark (3 missed heartbeats of 2 s, cleared by the next answered one) and the peer pool
cooldown after a failed dial (10 s). Every hint site uses it; `host_rpc_submit` and `host_remote_cmd_impl` set hint -1 on a failed forward.
A member that died a moment ago is still named until the heartbeat marks it (about 6 s); this is a view, not a ban.

Review rounds 1 and 2 found the sites one by one; the search is now by field. Hints reach a client in `leader_hint` (the raft RPC reply) and
`primary_id` (inode, query and xattr replies, and `set_inode_rc(..., NOT_PRIMARY, id)`; the local `hint` variables flow into them). The
value can come from four places: **A** Raft's own view of a leader (`view.leader`, `efs_raft_leader`, `host_halted_hint`, `lag.leader`,
`host_leader_cover_pick`, `host_report_primary_pick`), which can name a dead leader until its election ends (N2: not liveness-checked,
on purpose: Raft's view is the authority); **B** `host_hint_peer` / `host_hint_leader`, which skip a member believed down; **C** a hint relayed
from another member's reply (its origin there is A or B, or -1 after a failed forward); **D** the constant -1. A raw
`host_pick_peer` or `host_fwd_leader_pick` result is not a hint and must never be stored in either field.

| Writer (function) | Value from | Can name a member believed down |
|---|---|---|
| `host_forward_refused` (every forwarded-submit refusal: `host_propose_impl`, `host_cfg`, `host_propose_wait_idx_impl`; round 3 added the last) | B: the sink takes the group and calls `host_hint_leader` itself; it takes no id from the caller (before: Raft's `lid`, and for an unhosted group the raw never-cleared `g_fwd_leader`) | no |
| `host_hint_peer`, `host_hint_leader` and their hint sites (APPEND_NEXT, CLEANUP_PROBE, CLOSE_APPEND, expiry RENEW/ENABLE/POLICY_SET, `host_append_authority`, `host_close_append_step` hint, lane bootstrap, retired-group hints) | B | no |
| `server_raft_host_query_read` `primary_id` (also the query page replies) | B after round 2 (was a raw pick); a covering leader from `host_leader_cover_pick` overrides it | no, except a leader named by Raft's view (A) |
| `host_read_index`, `host_read_index_pair`, `host_wait_applied*`, `host_append_authority` leader fields (`*leader_hint = lid`, `v.leader`) | A | yes, until the election ends |
| `host_halted_hint` (incompatible group) | A | yes, as above |
| `server_raft_host_submit` PUT_TICKET_STATUS refusal (`hint = authority.leader`) and `authority.leader_hint` from `host_append_authority` (session create/fence/storage-fence) | A (published view; `host_append_authority`'s own hint sites are B) | as A |
| `host_namespace_leader_hint` (`set_inode_rc(..., NOT_PRIMARY, hint)` in getattr, readlink, lookup, mkdir, rmdir, unlink, link, rename_at, lookup_path: 9 of the 11 callers), `host_leader_hint` (lock wait) | A (`host_local_leader`, the published view; excludes self) | as A |
| `server_raft_host_expire` `primary_id` (`result.primary_id`), lock-wait `w->hint` | C (relayed from the expiry or the wait's leader read: A) | as A |
| `server_raft_host_append`, `server_raft_host_create_retained` `primary_id = leader + 1` | A (`host_leader_cover_pick`) | as A |
| `server_raft_host_report` (`host_report_primary_pick`) | A | as A |
| ticket read-lag reply (`lag.leader`) | A | as A |
| `host_rpc_submit`, `host_remote_cmd_impl` failed-forward reply | D (-1) | no |
| relayed `rep.leader_hint` after a forward | C | as its origin |
| `set_inode_rc(..., NOT_PRIMARY, -1)` (stopping) | D | no |
| the other `set_inode_rc(..., NOT_PRIMARY, hint)` callers (read paths) | C or A through `host_read_index` / `host_wait_applied*` locals | as A |
| `read_proof.c` `*leader_hint` | A, relayed `rhint` (C), `gate_hint` | as A |

Round 3 found one more site by hand (`host_propose_wait_idx_impl` passed `host_fwd_leader_pick` to `host_forward_refused`, which stored it; the
value of an unhosted group is the raw, never-cleared `g_fwd_leader`), so the shape changed, not only the line. The sink now computes the
hint: `host_forward_refused(h, group, leader_hint)` calls `host_hint_leader`, and no helper takes a hint id from a caller.
`tests/test_k168_hint_writers.py` checks sinks, not names: every store to `leader_hint`, `primary_id`, `*hint`, `*leader_hint`, `*primary_id`,
every assignment to a local `hint`/`lid`/`hh`/`preferred`, and every `set_inode_rc(..., NOT_PRIMARY, x)` third argument (228 sinks) must take its
value from an allowlisted source (a constant, `host_hint_peer`, `host_hint_leader`, `host_halted_hint`, `host_reply_hint`, `efs_raft_leader`,
`host_namespace_leader_hint`, `host_leader_hint`, `host_leader_cover_pick`, `host_report_primary_pick`, a published view's `.leader`, a relayed
reply field); a raw `host_pick_peer` / `host_fwd_leader_pick` may only be the right-hand side of an assignment to `rid`, `peer`, `first`,
`target` or `gs->leader` (never an argument or a returned value, so it cannot travel through a helper), and in a function where one is
stored no sink may mention that variable. The expiry POLICY_INFO and ORIGIN replies carry flag bits in `leader_hint` with rc OK; they are
listed as data. Limit: a raw pick passed as a variable through an argument of an allowlisted source is not tracked past the variable name.
The remaining raw picks are forward targets or `server_raft_host_status`'s display. Two mutants (the sink storing a raw pick; a raw pick kept
in a `hint` variable) are killed by this test, as are the B1, N1 and query-path mutants (by source text, not behaviour).

`tests/test_query_target_route.py` stubs `host_hint_peer` with `host_pick_peer`, so liveness on the query path is checked by source text
(`test_k168_hint_writers.py`) and by the live test's hint sites; that slice test exercises only the route choice, not a down member.

Round 4 (nits and two answers). The guard now asserts its counts (raft_host.c 228 sinks and 23 functions with raw picks; `read_proof.c` 12 sinks, no raw
picks) so a new sink shows up as a diff, scans `read_proof.c` too, and states its limit: names it trusts (`peer`, `leader`, `primary`, `w->hint`) are not
traced, so a membership scan stored into `peer` or a raw pick stored into another struct field would pass. `test_k168_hint_unit.py` runs the real
`host_fwd_leader_pick` and shows it never names this member (self as remembered leader gives -1; a mutant that drops the self test is killed).

*Behaviour change.* A hosting follower that refuses a member's forward now names the leader from the published view (`host_local_leader`, at most one pump
cycle old, then `host_hint_leader`'s liveness check) where it read `efs_raft_leader` live under `h->mu` before.

*Can a retired replica's frozen leader reach a client? Yes, before this round, without a time bound.* `host_retire_check` sets `retired` and stops
campaigning, but the replica stays attached and `hosted` is never cleared, so `host_publish_view` keeps publishing it. A retired replica is no longer a
voter and gets no heartbeats; with campaigning off `start_election` only resets the timer (`raft.c`), so `r->leader` stays at the last leader it heard, for
as long as the process runs (a restart starts at -1). `host_halted_hint`, `host_leader_cover_pick` (create-retained and append `primary_id`) and
`host_leader_hint` (lock-wait) did not check `retired`, so a client talking to the retired member could be sent to that stale leader, which may be down
or no longer in the group. The client then fails over (K163 rotation, K54 ladder), so this costs a retry, not a hang. Fix, small and in this branch: all
three return -1 for a retired group (the other hint helpers already did: `host_local_leader` and `host_fwd_leader_pick` check `retired`). Not covered by
a runtime test (it needs a member removal); the three one-line checks are readable in the source.

Test `tests/test_k168_hint_down.py` (live, four members, 26 s on node9900, `test-long`, budget 40 s): fails on the base tree
("a hint still names the member that is down"); passes on the head. Hints moved off the killed member in 5 s, named it again 1 s after
restart, and left a SIGSTOPped member after 12 s.

Mutants (`scripts/evidence/k168/mutants.py`): killed: every liveness signal ignored; heartbeat mark ignored; lowest hosting member named again;
hint 0 left after a failed forward (submit, remote cmd). The live test alone let "peer pool cooldown ignored" survive (the heartbeat mark
suffices after a SIGKILL); `tests/test_k168_hint_unit.py` runs the real `host_rpc_submit`, `host_remote_cmd_impl`, `host_peer_believed_down`
and `host_hint_peer` with stubs, feeds each liveness input alone and fails every forward path, and kills it and the zero-hint mutants.

Live, final head, six parallel fence loops of six rounds (load 2.4): 36 of 36 fences rc 0; with the client rotation disabled in a scratch
build (a dead hint ends the call): 36 of 36 rc 0, through the hint alone. K54 FUSE ladder unchanged: `test_k54_member_down_fence` PASS,
`test_k54_member2_unmount` PASS (needs `make tests/faults/efsd` first). K163 mutants 12 of 12 killed.

Four existing tests slice `raft_host.c` and needed stubs for the new helpers (`test_lookup_read_group`, `test_readindex_operation`,
`test_readindex_pair`, `test_query_target_route`); the `make -i test` run showed their failures, the ASan run showed `readindex_pair`;
all four pass on node9900 after the stub change.

Final host run, source head `3ebb2ecb0` (round 4; `d086b3f17` only adds a `host_group_retired` stub to `test_readindex_result`), node9900, load 0.4 to 4,
logs `m-*.log` and `n-test.log` (SHA256SUMS hashes to `e94c8e95b7a68342...`): build rc 0; 36 of 36 fences rc 0 (6 loops of 6 rounds); K54 ladder and
`test_k54_member2_unmount` PASS; unit, writers, `test_lookup_read_group`, `test_readindex_operation`, `test_readindex_pair`, `test_query_target_route`,
`test_k163_stale_hint`, `test_k168_hint_down`, `test_forward_once`, `test_propose_hold_ownership` all PASS; K168 mutants 12 of 12 killed, unmutated PASS;
TSan 70 run, 0 failed; ASan 84 run, 0 failed. `make test` failed at `3ebb2ecb0` in `test_readindex_result` (its slice lacked `host_group_retired`); at
`d086b3f17` it is rc 0, no ignored errors. Not verified: the retired-replica fix has no runtime test (it needs a member removal).

## Reproduce

```
COPYFILE_DISABLE=1 git archive <ref> | gzip | orcd node9900 "tar -xz -C /tmp/efs-w8-x"
make -j16 efsd efs-mgmt EFS_FUSE_PREFIX=<libfuse>
python3 tests/test_k163_stale_hint.py .          # fails on devel, passes with the fix
python3 scripts/evidence/k163/live_fence.py . 6  # one copy; run six in parallel for load
python3 scripts/evidence/k163/mutants.py .       # scratch copy only
python3 tests/test_k168_hint_down.py .           # live, four members
python3 scripts/evidence/k168/mutants.py .       # scratch copy only
```

# K106 (a): requests in flight to a halted member (Task Z2, Nov 22)

Verdict: **PARTIAL, K106 stays OPEN.** Linked item: row K106 (`docs/status/k/K106.md`), alpha 1.0 Stage 1. Fixed and gated here: the
DATA_COMMIT wait (39 s on devel, 6.1 s on the branch). Not fixed: the REPORT in flight (16 to 21 s, then `EIO`) and the 5 s protocol
declaration every new PUT dial pays until the member is marked down. W5's work (`36a32c00c`, cherry-picked) is kept but changes no
measured wait (see "The W5 commit").

- Base: devel `65cc5b54f`. Branch: `claude/z2-k106-halted-member-3b6d2b` (W5's cherry-pick, then the `data_commit.c` change, tests, this page).
- Build identity: trees exported with `git archive` (no `.git`), so `build=unknown` in the daemon and client logs; base and fix trees were built the same way.
- Environment: fstor007 (shared with other sessions: load average 9 to 34 during the runs), one private loopback cluster of three
  `tests/faults/efsd` members (`tests/k33_daemons.py`, free ports, never 17432 to 17435), both Raft groups led by node 3, one `efs-fuse`
  mount on node 1 (a second mount for reads), TCP, buffered I/O, 1 GiB quota per member, 276,100-byte files (three chunks, a fragment on
  every member). Work under `/tmp/efs-z2-*`, removed at the end.
- Raw logs: `~/efs-artifacts/z2-k106-20261122/` on fstor007 with `SHA256SUMS` (build logs, `run-*`, `inflight-*`, `gate-fix.log`,
  `halt-*`, `ops-*.jsonl`, `make-test*.log`, `san-tsan.log`, `san-asan.log`). Not committed; not needed to reproduce. The kept work
  directories (client and daemon logs) and the three source trees were deleted after the runs; `work-dirs-removed.txt` lists them.

## The mechanism (what notices a halted member before 30 s)

Evidence, not a shorter timeout: the node-waiter verdict (`efs_client_conn_await_reply`, `src/client/node_cache.c`). A request waiting
for its reply runs, after `EFS_NODE_PROBE_MS` (1 s), one real exchange on a new connection (connect and an answered protocol
declaration). An answer means the member is alive and the request merely slow: keep waiting. Silence for the whole 5 s declaration bound
(a stopped process: its kernel accepts the connection and nothing answers) marks the member down and shuts down the conns whose owners
wait there, so their receives fail at once and the caller's existing retry runs. A reply already readable is never cut. No timeout,
bound, attempt count or sleep changed anywhere in this task.

## Before and after, per request type

One request of the type is held inside the member before dispatch (`EFS_FAULT_HOLD_REQUEST_FILE`, fifo, no timer), that member gets
SIGSTOP and stays stopped up to 45 s (longer than the 30 s transport timeout), then SIGCONT and the held first copy runs late.
`tests/test_k106_inflight_live.py KIND` prints one line per kind. Seconds are the wall time of the one mount call.

| Request type (kind) | devel `65cc5b54f` | branch | Receipt that covers the resend |
|---|---|---|---|
| LOOKUP (`stat`), READDIR, READLINK, GETCHUNKS, GET_CHUNK (`read`) | 6.0 to 7.1 s (read 5.0 to 7.1) | same | reads, no state |
| INODE_CREATE (mkdir, K114 live test), CREATE_RETAINED (`createfile`), UNLINK, RENAME_AT, SETATTR (chmod), LINK, XATTR set, APPEND | 6.06 to 6.13 s | same | op-id receipt (`opid-receipt: replay`), K114 fix 1 and U4 |
| RAFT_MKFS PUT ticket (`ticket`) | 6.36 s | 6.1 to 8.5 s (load) | ticket commands are idempotent by identity (K106 round 3) |
| **DATA_COMMIT (`commit`)** | **39.06, 39.13, 39.05 s** | **6.03, 6.08, 6.10, 6.05, 6.14 s** | idempotent barrier: a read of the member's commit state, no receipt needed |
| REPORT_CHUNKS (`report`) | 16.12 s, 21.33 s, then `EIO` (both runs) | 16.02 s, 21.02 s, then `EIO` | not cut: owed, see below |
| PUT_CHUNK (`putchunk`, one member held and stopped) | 22.30 s, ok | 22.03 s, ok | not cut: owed, see below |

Not exercised (no request of that type reached a member): `putsegment`, `readsegment`, `readpack` (`not-triggered` in `inflight-*.log`);
FLOCK belongs to Z3. The first `putchunk` run (40 s, `EIO`) held the PUT on all three members and is not evidence (harness error, fixed
by `SINGLE_HOLD` in the test).

Where the 30 s `fsync` of the row comes from: the halt runs (about a minute each; `K106_HOLD=45 K106_META=1`, 4 writer threads and the metadata
mix, node 3 stopped at +5 s) on devel show a `fsync-split flush_ms=30049` about 22 s after the stop, with the first `node-waiter-cut`
earlier and no REPORT time: a stripe flush waiting in `commit_one` (no hook, so the waiter's cut does not reach its conn).

| Halt run (3 alternating pairs, 45 s hold) | longest operation, devel | longest operation, branch |
|---|---|---|
| pair 1 | stat 6.06 s | fsync 6.01 s |
| pair 2 | **fsync 30.05 s** | rename 6.06 s |
| pair 3 | **fsync 30.05 s** | fsync 8.02 s |

Errors: 0 operations on every run, both trees. Three pairs is a small sample (devel earlier: fsync 30.07 s once, 20.03 s at a 20 s hold);
the unit and live gates below are the proof, not these runs.

## Change

`src/client/data_commit.c`, `commit_one`: `efs_client_conn_await_reply(j->node, conn)` after a successful send, before the receive. On
silence the receive fails, the conn is dropped, the node is down, the second attempt finds no conn and one reprobe fails, `rc=NET`:
the stripe is "not proven on this member", the existing quorum rule acknowledges it degraded ("2 of 3 durable; marked degraded for
rebuild on return"), exactly what devel does after 35 s. Durability is unchanged: success still needs two proven fragments. COMMIT is
idempotent, so the late first copy that the resumed member runs changes nothing.
`data_commit.c` is in no other session's area (rules, Nov 22 list).

## The W5 commit (`36a32c00c`)

Read critically. Its mechanism is the node-waiter verdict (above), not a shorter wait. It cut three receives in `inode_rpc.c`:
`efs_client_rpc_writer_view`, `efs_client_rpc_lane_writer_view` and `efs_client_rpc_publication` (submit and status; retire stays uncut).
Findings:

- It applied cleanly onto devel (K115's `network.c` change and wave 111's LOOKUP, READLINK and CREATE changes do not touch these three
  functions; LOOKUP and READLINK go through `rpc_send_recv_shard_once`, already cut: 6.06 s above).
- **Two of its three sites have no product caller.** `git grep` finds `efs_client_rpc_lane_writer_view`, `efs_client_rpc_publication` and
  `efs_client_publication_progress`, `_writeback` and `_admit_write` only in `publication_writeback.c` (which nothing calls), declarations
  and tests (`test_lane_writer_view_rpc.py`, `test_publication_rpc.py`). A live scenario holding `LANE_WRITER_VIEW` or `PUBLICATION_STATUS`
  never fires (tried, `holds type=... not seen`, removed). `efs_client_rpc_writer_view` has one caller, the REPORT stale-retry
  (`write.c:1725`, `stale_retry_owned`), reachable only after a refused REPORT; it has no live scenario. All three cuts are covered by W5's unit stubs only.
- Resend safety, by reading: writer view and lane writer view are reads. Publication submit and status are answered by the host from the
  stored outcome for the publication id (`server_raft_host_publication`: `efs_meta_publication_result` first, ADMIT and PUBLICATION
  commands carry the id), and the client already resends them after BUSY or NOT_PRIMARY.
- Kept as is: it is small, tested by W5's four stub scenarios and four mutants, and harmless on dead code. Whether the dead publication
  client (`publication_writeback.c`, the publication RPCs) should be deleted is a separate question for the coordinator.
- **Dead code, confirmed (review round).** `graphify explain publication_writeback` lists `efs_client_publication_writeback`, `_progress`,
  `_admit_write` and `_retire` as its only members; `git grep` over `src` and `include` finds each of them, and
  `efs_client_rpc_lane_writer_view` and `efs_client_rpc_publication`, only in their definitions and in `client_internal.h` declarations.
  The file is compiled (`Makefile:140`) and unit-tested (`tests/test_publication_writeback.py`); `src/client/README.md:28` says the
  staged interfaces "are not called by the active REPORT driver". Nothing in the client reaches it. Removal is the coordinator's decision;
  it is not deleted here.
- **K106 is shown fixed live for exactly these request types** (live scenario, node stopped with the request in flight): `DATA_COMMIT`
  (the change here: 39 s to about 6 s, `commit` gate) and, already cut on devel and measured unchanged, INODE_LOOKUP, READDIR, READLINK,
  CREATE, CREATE_RETAINED, XATTR, APPEND, UNLINK, RENAME_AT, SETATTR, LINK, the ticket (RAFT_MKFS) and GET_CHUNK. Cut by W5's commit with
  a unit test only, no live scenario: `efs_client_rpc_writer_view` (reachable only after a refused REPORT), the lane writer view and the
  publication RPCs (dead). Not fixed: REPORT_CHUNKS, the PUT dial of a halted member; not exercised: putsegment, readsegment, readpack.
- **Review round (hint naming the cut member, `skip`).** After a cut, a NOT_PRIMARY from a follower could name the member just cut as
  leader; `efs_client_conn_get` refuses a member marked down for 30 s and the three loops returned `EFS_ERR_NET` instead of asking another
  voter. `rpc_hint_or_voter` now drops a hint that names a down member and picks `raft_voter_conn_skip(shard, nid, skip)`, so `skip` (set
  by `rpc_retry_peer` to the member just cut) is read: the next voter is another one, bounded by the 8 attempts and the caller's deadline.
  Unit cases in the three tests and a mutant (the down check removed) that fails each. The harness `commit` gate bound is derived
  (`K106_EXPECT_VERDICTS=2` times EFS_NODE_PROBE_MS + EFS_NODE_ADMISSION_MS read from `node_cache.c`: the cut and the repeat's one reprobe),
  and after SIGCONT it waits for the late copy's `dispatched` line (printed after the handler returned; a missing line now fails the
  run) and reads the data back through a second mount instead of sleeping.

## Tests

| Test | devel text | branch |
|---|---|---|
| `python3 tests/test_k106_commit_cut.py` (unit: production text of `commit_one`, stubbed transport; order `shrd`, hook once, one reprobe, rc NET; a failed send never reaches the hook) | FAIL | PASS |
| mutant: hook removed from `commit_one` | FAIL (killed) | |
| `K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py commit` (live: DATA_COMMIT held in node 1, node 1 stopped, the write and fsync return the same bytes in about 6 s) | FAIL (39.05 s, rc 1) | PASS (6.03 to 6.10 s, wall 10 to 13 s) |
| W5's `test_k114_read_sites.py view lane_view publication report` | FAIL | PASS |

W5's commit was never run on Linux and broke four existing unit tests that compile the production text of the functions it changed
(`test_writer_view_rpc.py`, `test_lane_writer_view_rpc.py`, `test_publication_rpc.py`, `test_inode_writer_view_budget.py`: no stub for
the hook and the peer skip, and the old `EFS_ERR_NET` assertion on a failed receive) and the `data_commit.c` unit fixtures needed the
hook stub (`tests/test_data_commit.c`, the review-graph fixture). All are updated: a failed receive now repeats on another voter (BUSY at
the attempt bound, OK when the second attempt answers); a publication retire still returns the network error after one receive.

Linux checks on a tree exported from the committed head (fstor007; overlay on the devel export, every changed file's sha256 compared with
`git show HEAD:<file>`): `make -j8 all efsd tests/faults/efsd` rc 0; `make -k test` rc 0; `python3 tests/test_make_test_recipe.py` PASS;
`python3 scripts/gen_settings.py --check` PASS; the live regression of the earlier cuts
(`test_k114_read_sites_live.py getchunks query mkdir`, `test_k114_false_cut.py` truncate, append, create, chmod, xattr, utimens, flock)
all rc 0; `tests/test_data_commit` and `_index` PASS. `tests/sanitizer_check.sh tsan`: VERDICT PASS (70 run, 0 failed, 877 s); `asan`: VERDICT PASS (84 run, 0 failed, 546 s).

Review round (head `57b40f111` minus the page; fstor007, tree exported from the commit): build rc 0; the four edited unit tests, `test_k106_commit_cut.py`
PASS; `test_k114_read_sites.py view lane_view publication report` PASS (the first run failed: its compiled copy of the three functions lacked
`rpc_hint_or_voter`, fixed in `57b40f111`); live `K106_EXPECT_VERDICTS=2 ... commit` 3 of 3 rc 0 at 6.03 s each (bound 12 s); `make -k test` rc 0 on the
fixed tree; `tests/sanitizer_check.sh asan` VERDICT PASS (84 run, 0 failed, 535 s) on the tree before the one-file test fix. tsan was not rerun (the
round changed one product function and tests; the tsan PASS above is for the previous head). Logs `r2-*.log`, `r3-*.log` in the artifact directory.

Final run on devel `b5ba068df` (branch head `a7ad873ce`, fstor007, tree exported from the commit): build rc 0; the four edited unit tests, `test_k106_commit_cut.py` and
`test_k114_read_sites.py view lane_view publication report` PASS; live `K106_EXPECT_VERDICTS=2 ... commit` 3 of 3 rc 0 (6.02, 6.07, 6.02 s); `tests/sanitizer_check.sh asan`
PASS (84 run, 0 failed, 529 s); `make -k test` rc 2 with exactly one failure, the other agent's stale hash pin `test_concurrent_create_observer.py` (`unreviewed suite`), not this
branch. `tests/sanitizer_check.sh tsan`: FAIL, one test of 70, `k38_swept_hint_live`: a ThreadSanitizer data race in the server (`host_hosts`, `raft_host.c:4888`, read by
`server_raft_host_report`, against `attach_replica`, `raft_host.c:9121`, written under the host mutex by `host_learn_membership`). The branch changes only
`src/client/inode_rpc.c` and `src/client/data_commit.c`, neither on that stack; the report is kept as `r4-tsan-k38-report.txt`. It was not run on plain devel here, so
whether devel carries it is unconfirmed; it needs an owner (raft_host.c) and is not a K106 finding. The previous head's tsan was PASS (70 run, 0 failed).

Budget rows added to `tests/budgets.tsv`; the unit test is in `make test-report-pressure`, the live gate in `make test-long`.

## Reproduce

```bash
git archive <commit> | ssh <host> 'mkdir -p /tmp/efs-z2 && tar -x -C /tmp/efs-z2'   # fstor007 or node9900, via the checked orcd helper
cd /tmp/efs-z2 && export EFS_FUSE_PREFIX=<libfuse prefix with lib64 and include> TMPDIR=/tmp
make -j8 all efsd tests/faults/efsd
K106_KEEP=1 python3 tests/test_k106_inflight_live.py            # every kind, one line each (about 12 minutes)
K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py commit   # the gate
python3 tests/test_k106_commit_cut.py
K106_HOLD=45 K106_META=1 K106_KEEP=1 python3 tests/test_k106_halt_fsync_live.py   # the load run; summarise ops.jsonl by operation
```

Cleanup: `~/bin/edelete --force --delete /tmp/efs-z2` and the kept `/tmp/efs-k106*` work directories.

## What is not done (owed on the row)

- **REPORT in flight (16 to 21 s then `EIO`, both trees).** The REPORT is the one type `rpc_reply_wait_cut` still refuses
  (`inode_rpc.c`, K122). Timeline of the run: the first copy waits its 8 s budget uncut (`cut=deadline wait_ms=8008`), the resolve step dials the stopped member again
  (5 s silent declaration), and the fsync ends `EIO outcome unknown after the bound` at 16 s. K122 is FIXED on devel (wave 106) so the cut
  is now possible, but the safe-repeat argument for a REPORT is the PUT ticket plus the `late_image` guard, not an op-id receipt, and the
  K114 review that removed REPORT from the cut found exactly the late-first-copy case. It needs a scenario of its own (REPORT cut and
  repeated, the chunk rewritten, the first copy released late: the older object must lose) before the cut is enabled, and the REPORT loop
  in `write.c` is X1's (K152). Left unchanged.
- **PUT dial of a halted member, 5 s per new PUT** (`putchunk`: 22 s for three chunks, 4 silent declarations; no error). A silent declaration
  is one failure of four before the member is marked down; the per-PUT mark (round 7) keeps one PUT from dialling twice. Marking the member
  down after the first silent declaration was tried in round 5 (with a guard) and not kept; redoing it needs the false-cut gate
  (`test_k114_false_cut.py`, a loaded run) and is not part of this change.
- Kinds not exercised (above), distinct hosts and RDMA (the hook covers TCP only), the 3-pair halt run is a small sample.

## What the K row should say

Part (a): fixed for reads, the directory and attribute mutations with an op-id receipt (6.0 to 6.1 s), the PUT ticket and, since Z2, the
DATA_COMMIT barrier (39 s to 6.1 s). Open: the REPORT in flight (16 to 21 s, `EIO`; needs the K122-order scenario and X1's loop) and the
5 s declaration per new PUT. Row stays OPEN.

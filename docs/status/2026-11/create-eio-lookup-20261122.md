# `test_ao_readdir_live.py`: a path component answered EIO under load (Task Y3, wave 112)

**Verdict: cause in the base, not in wave 112. Fix written but not exercised by
the live test: the failure is about 1 in 2,600 runs and the exact status was not
caught in a log.** Not merged, not pushed. No K row; blocks alpha: no (a retry
class mapped to EIO, found only under load 40 or more with injected apply sleeps).

- Purpose: wave 112 (`f0648e207`, base devel `65cc5b54f`) was held because
  `tests/test_ao_readdir_live.py` failed on node9900 with an application EIO from
  `open(..., 'wb')` and no log line. Which tree owns it: wave 112 (the cohort
  change `d93b762d1`) or the base.
- Environment: node9900 (192 cores), load 20 to 67 from the runs themselves and
  other sessions; trees are copies of the coordinator's built wave 112 and base
  trees plus the diagnostic patch below; `tests/faults/efsd` members (3), mount
  built without fault hooks, TCP, buffered I/O. The test sets
  `EFS_FAULT_DIR_SPREAD_MIN=64`, which the mount ignores (its build has no hooks)
  and the members honour, and injects 400 ms apply and read sleeps.
- Diagnostic patch (permanent, in this branch): client `create-eio stage= parent=
  name= efs_rc=` at every EIO exit of the FUSE create and of the LOOKUP before it;
  member `raft-host: inode-rpc-error rc= hint= from=` when a status has no
  inode-RPC code, and `raft-host: txn-coord-read-index rc= hint= from=` when a
  coordinator ReadIndex fails with anything but BUSY or NOT_PRIMARY. Route:
  [`create-eio`](../../how-it-works/failure-routes.md).

## 1. Silent EIO exits (by reading)

Client: `fuse_stat_errno` returns EIO for every status without an errno of its
own, and nothing printed it except the CREATE tail (`create %s failed`). Silent
before this change: `efs_fuse_lookup_at` (`lookup_rc` of the parent-fenced LOOKUP,
the missing or wrong parent row), `efs_fuse_create_at` (`stat_refresh` of the
parent, `efs_file_open`, `efs_open_acquire_created`, `efs_client_create_stage_open_result`),
and the client's RPC layer (`rpc_status_to_efs` maps any status it does not know,
including the server's initial `EFS_INODE_RPC_ERROR`, to IO). Bounded waits end as
BUSY, not EIO (`efs_fuse_create_begin_wait`, `efs_fuse_create_resume_wait`).
Server: the LOOKUP handler never logs; `dirop_fail_on` keeps EXIST, NOT_FOUND and
NOT_EMPTY quiet and rate-limits BUSY and STALE to 20 lines per second.

## 2. What the failures were

Both failures with the diagnostic (wave 112 `w112-18-8`, base `base-26-2`) are the
kernel's LOOKUP of the existing directory `ao-stable` in the root, not the CREATE
of `stable-NNNN`:

```
mount:   create-eio stage=lookup parent=1 name=ao-stable efs_rc=-1   (twice, 0.4 s apart)
member:  raft-host: inode-rpc-error rc=-1 hint=1 from=server_raft_host_lookup
```

The failing file name in the traceback is the path the application opened; the
component that failed was its directory, so the name appears in no member log. The
members were inside the injected 400 ms apply sleeps (`read-sleep us=379182
group=0`, `apply-sleep ... group=2`) while a hashed create in the same directory
was in flight (`create parent=... rc=-13 hashed=1`, `txn-drop ... finisher abort`).

## 3. Cause

`server_raft_host_lookup` answers IO from its last `set_inode_rc`, with no
transaction-coordinator forward (the unhosted path would have forwarded). The only
step on that path that turns a retryable refusal into IO is `host_txn_coord`
(`src/server/raft_host.c`): a row held by a pending transaction asks the
coordinator group for its decision through `host_read_index`, and any result but
BUSY became `EFS_ERR_IO`. A follower whose ReadIndex cannot apply the leader's
index in time returns NOT_PRIMARY with the leader's hint
(`host_follower_read_result`), which the client retries; IO is final. The
unhosted-coordinator branch of the same function already returns NOT_PRIMARY.

**Not proven:** no log line named the status (the member line
`txn-coord-read-index` was only in the builds of runs 3 and 4, 1,800 runs per tree
with no EIO; both EIO failures came from the builds of runs 1 and 2). The reading above is the only
non-BUSY to IO conversion in the LOOKUP read path that a hosted coordinator can
reach, and it matches both traces; a storage IO error in the KV read would look the
same from the client. The new member line names the status the next time.

## 4. Wave 112 against the base

Interleaved on node9900, each round runs N copies of each tree at once, each with
its own `TMPDIR`; a passing fixture is deleted. Failures of any kind per runs:

| Run | Copies per tree per round | Rounds | wave 112 | base `65cc5b54f` |
|---|---|---|---|---|
| 1 | 8 | 40 | 1 EIO of 320 | 0 of 320 |
| 2 | 8 | 60 | 0 of 480 | 1 EIO of 480 |
| 3 | 12 | 50 | 0 of 600 | 0 of 600 |
| 4 | 20 | 60 | 1 of 1,200 (`daemon stop`, a `KeyboardInterrupt` in the test's status poll, not EIO) | 0 of 1,200 |
| Total | | | 1 EIO of 2,600 | 1 EIO of 2,600 |

The coordinator's earlier counts (wave 112 2 of 48 and 3 of 129, base 0 of 80 and
0 of 160) are consistent with the same low rate under their load. The two
trees differ in product code only by the cohort change, the `txn.c` accumulator
`memset`, comments and the K129 cause line; none is on the LOOKUP path. The
pre-soak-merge base `489f892b5` was not run: the base already fails.

## 5. Fix and test

`host_txn_coord` returns NOT_PRIMARY as well as BUSY; every other failure keeps
the I9 IO refusal and now prints `txn-coord-read-index`. Test
`tests/test_txn_coord_read_index.py` (unit, in `make test`): NOT_PRIMARY and BUSY
pass through, an unhosted coordinator stays NOT_PRIMARY, IO stays IO (the other
statuses: section 7); it fails on the old mapping (the mutant) and
passes on the fix. The live failure
was not reproduced with the fix: at about 1 in 2,600 a fixed tree cannot be shown
to differ.

## 6. Raw evidence and reproduction

Raw logs and the two retained failing fixtures from the coordinator
(`ab-wave112-2-14`, `ab-wave112-3-4`, without `.wal` and data) are in
`~/efs-artifacts/y3-eio-20261122/` on node9900 with `SHA256SUMS`; runs 1 to 4 under
`run1` to `run4` (only failing logs kept). Reproduce: build both trees with
`make -j32 all efsd tests/faults/efsd`, then run
`python3 tests/test_ao_readdir_live.py` in 8 to 20 parallel copies per tree, each
with its own `TMPDIR`, until a copy fails; read `mnt.log` for `create-eio` and the
members' logs for `inode-rpc-error` and `txn-coord-read-index`.

## 7. Follow-up from the K156 review (branch `claude/y3-k156-followup`, rebased on devel `620c46c37`)

- **The route.** By reading: the local leader path of a ReadIndex ends OK, BUSY or
  NOT_PRIMARY; `host_rpc_submit` adds INVAL, NOMEM and IO; `host_remote_cmd` turns an
  IO at the deadline into BUSY; the remote reply is OK, BUSY or NOT_PRIMARY, UNFORMED
  and, from a member that is stopping, INVAL: `server_raft_host_submit` answered
  `running=0` with INVAL at once. Nothing there produces NET, NO_QUORUM or PROTO (an
  earlier version of this page said `host_remote_cmd` returns them; it does not, and
  the NET/NO_QUORUM mapping and its copy in `ask_coord` were dead code and are
  removed). A ReadIndex that reached a stopping leader therefore ended as
  `EFS_ERR_INVAL`, which the client never retries: EIO.
- **Fixed at the source, not at each receiver.** Two rounds of mapping the stopping
  peer's INVAL where it arrived (`host_read_refusal`) each left a read open: the
  parent-only recheck, the hashed-group read and the lanes read passed the raw INVAL
  on. Now a member that is not running answers NOT_PRIMARY with no hint, in
  `server_raft_host_submit` and at the entry of every inode handler (the LOOKUP,
  CREATE, GETATTR, UNLINK, RENAME, SETATTR, APPEND, HOLD, FLOCK, READDIR and the
  chunk, publication and xattr handlers, 27 entries); INVAL is a malformed request
  only and stays fatal. `host_read_refusal` is removed, so a real protocol INVAL is
  no longer retried for the whole NOT_PRIMARY budget and hidden as EBUSY. Audited
  and left alone: the Raft frame intake (`server_raft_host_receive`, no client), the
  SALT operation and the status/query management handlers (INVAL or BUSY to an
  operator tool, never to the FUSE path); an UNFORMED member answers UNFORMED as
  before. No caller treats a peer's INVAL specially on a read path.
- **No hint back to the refuser.** `host_read_index_admitted` set the hint to the
  leader it asked before the remote read; when that peer refused (NOT_PRIMARY) the
  hint named the refuser and the client followed `primary_id` straight back. It is
  now cleared on a refusal; the coalescer keeps no hint on a refusal, so the caller
  backs off (`primary_id=0`) instead. A BUSY (unreached) peer is still the hint.
  The coordinator's leader (never this member) reaches the LOOKUP through the
  per-call `struct host_txn_read_context`, as before.
- **Diagnostics.** `txn-coord-not-primary` says a coordinator read was refused as
  retryable and carries the raw rc; each kind of member line has its own window (<= 20
  per second). The unhosted-coordinator NOT_PRIMARY prints nothing. The client
  `create-eio` line has one window per stage (<= 20 per second each), and the 21st
  line of a window says once that further lines are suppressed, so a burst is
  never silent; `stage=reopen` and `stage=file-open` print `errno=`. `from=` is
  explained in the route.
- **Cohort bound.** `HOST_COHORT_ORDINARY_VALUE_MAX` is `EFS_TXN_BASE_VALUE_MAX`
  (784 with today's fence history), so growth of it fails the build.
- **Frame test.** `tests/test_txn_stack_frames.py` is back to devel's limits and
  compiler coverage; this branch does not change it.
- **Tests.** `tests/test_not_running_answer.py` (the submit entry compiled from the
  real source; a scan that no `running` guard answers INVAL; three mutants);
  `tests/test_lookup_replacement.py` (the LOOKUP entry, and each of its reads, parent
  pair, recheck, hashed group and lanes, ending in a retry or the real failure,
  never IO, with mutants); `tests/test_follower_read_redirect.py` (the refuser is
  never the hint, with a mutant); `tests/test_txn_coord_read_index.py` (INVAL and
  UNFORMED stay IO, seven mutants); the authority and reuse tests assert each case.
  A stopping coordinator leader or a stopping member of a live cluster was not run.

## 7a. Round 4: one not-running answer in the dispatcher (host-free part)

Round 3 changed 28 handler entries, but `server_handle_conn` checks
`server_raft_host_active()` first and keeps the value it set before the check
(INVAL for xattr, readlink, append-holders, create-retained, readdir,
publication, the lane and writer views; ERROR for getchunks, lookup-path and
report; no reply at all for LOOKUP and the nine create/getattr/... types). The
handler entries were reachable only in the window between that check and their
own, so most of round 3 did not change what a client receives.

- **Source.** `src/server/not_running_reply.h` holds one table of the 25
  host-backed request types with their reply type and size; the dispatcher calls
  it once before its type switch and sends NOT_PRIMARY, no hint, for every type
  in it. A report receipt query gets the receipt reply. The handler entry checks
  stay as the answer for a direct caller and for the race after the dispatcher's
  check. `server_raft_host_readlink` was missed in round 3 (INVAL while not
  running) and now answers like the others; `server_raft_host_mkfs` answers
  NOT_PRIMARY too.
- **Dual-group ladder.** `rpc_send_recv_dual_once` paused on a hintless
  NOT_PRIMARY but did not set `skip = nid`, so the re-pick could land on the
  member that had just refused. It skips it now, as the single-group ladder does.
- **`host_remote_cmd_impl`.** It set `skip = rid`, but with a live local view that
  still named the refusing member (a stopping leader) the next round took the
  view's leader, found it equal to `skip`, waited a tick and reset `skip` to -1,
  and asked the same member again every tick until the election ended. The skip
  now stays while the view names that member.
- **Tests.** `tests/test_not_running_reply.py` runs the real builder for every
  message type of the enum (a type that is neither answered nor exempt, with its
  reason, fails; twelve mutants after round 5: a silent drop, INVAL, a hint, a short reply, an
  MKFS rc and hint, the receipt reply); the dispatcher itself is not linked into a
  test (it needs a live connection and the whole server), so its wiring is a
  source check: one call, before the switch, the reply sent.
  `tests/test_remote_cmd_stopping_leader.py` runs the real `host_remote_cmd_impl`
  against a stopping leader (asked once, then skipped until the view moves; the
  old reset is a mutant). `tests/test_dual_ladder_not_primary.py` runs the real
  dual ladder (the re-pick skips the refuser; the missing skip is a mutant).
- **Review of 2451da63c (B1, N1 to N3).**
  - *B1, reply shapes.* The first table sent READDIR as the full struct with `format` 0 and GETCHUNKS as the full
    98 KiB struct. The client, the peer forward and efs-mgmt validate those two by
    `efs_readdir_reply_for_req_ok` and `efs_getchunks_reply_len_ok` and answered PROTO (EIO). READDIR now sends
    the header only with `format = EFS_READDIR_FORMAT`; GETCHUNKS sends `EFS_GETCHUNKS_REPLY_HDR_LEN` bytes.
    `tests/test_not_running_reply.py` runs those validators on the builder's bytes, and runs the dispatcher's
    step (`server_answer_not_running`, now a function in the header: answers when the host is not serving,
    sends nothing when it runs, returns 0 for exempt types) with a recording connection, 12 mutants. The
    dispatcher itself (`server_handle_conn`) is still not linked into a test; only its call site is read
    (one call, before the switch, gating it).
  - *Other opcodes walked.* Generic client receives need `plen >= reply_len`; LOOKUP and the mutation replies
    need the exact struct size, which the table sends; the writer, lane and publication views and
    APPEND_HOLDERS (mgmt) check `len == sizeof` and read the status before any field; XATTR sends its header,
    which its callers accept; REPORT_CHUNKS sends the receipt reply only for a receipt query. RDMA streaming
    replies (chunk data) are not host-backed types and never pass through the table; the post-switch release of an
    RDMA frame and the free run for an answered request too (read, not run).
  - *Client ladders that returned the status.* The single-group ladder (`rpc_send_recv_shard_once`), the
    getchunks ladder and the dual ladder already skip the refuser on a hintless NOT_PRIMARY. The writer-view,
    publication, lane writer view and lane bootstrap ladders returned it to the caller, and the readdir ladder
    returned it too (EBUSY at best); round 5 below replaces that first fix.
  - *mgmt.* `efs-mgmt` `sess_rpc` retries a NOT_PRIMARY without a hint against the seed up to 8 times, 50 ms
    apart, and returns it; raft-append-holders and the others print it. Read, not run.
  - *N1.* The dispatcher gate is `running && !stopping`; `server_raft_host_stop` sets `stopping` first, so new
    requests are refused from the start of the stop while `running` stays set for the joins that need the pump
    (clearing it first would stop the pump under an in-flight propose). `running` stays 1 while the stop destroys
    `query_lock`, finishes `fin` and frees `h`. A request that passed the dispatcher step is safe against that only
    because the connection handlers drain before the host stops (`efsd.c`, `shutdown_bounded`), not because of an
    ordering inside the host. Inside the switch the host-backed cases do not re-read the state; a stop that begins
    after the step reaches the handler's own entry check, which reads `running` and `stopping` (`host_accepting`)
    and answers NOT_PRIMARY, never an INVAL or a drop.
  - *N2.* `server_raft_host_query_snapshot` and `server_raft_host_query_page` answer BUSY when the host is not
    serving, since `query_lock` is destroyed during the stop.
  - *N3, known.* With every member not running the client returns BUSY at its deadline, cycling the
    members inside the existing backoff. With two members down the dual ladder's single `skip` can alternate
    between them until the deadline.
- **Run, Nov 23.** The evidence run (20 orderly and 20 SIGKILL member stops under LOOKUP,
  readdir, xattr and create load) is in `tests/live/member_stop_loop.py` with
  `tests/live/y3-not-running-diag-v2.patch`; its results are in the section
  "Member-stop run, Nov 23" below. Peer and management replies that still say INVAL or BUSY when not running
  (mkfs entry excepted: mkfs, status, kv_digest, resync, step_down,
  recovery_group, recovery_mark, host_append_owner, the BUSY fence)
  and a fragment PUT during a stop (answers IO) are known and unchanged.
  Three server-to-server types call a host entry and are exempt from the dispatcher step on purpose:
  PACK_OBJECT_READ and RECOVERY_SCAN answer rc NOT_PRIMARY (the reading member goes on to the next hosting
  peer; `recovery.c` treats NOT_PRIMARY as transient and retries the page after `RV_RETRY_MS`);
  STORAGE_SESSION_FENCE answers BUSY while the host is not running (K109: not sealed is not a refusal) and
  the fencing caller retries. The exempt list in `tests/test_not_running_reply.py` says so per type.

### Round 5 (review of e1b01f571, host-free)

- *B1/N3, one helper for the hintless ladders.* `rpc_hintless_refused` sets `skip` to the refuser and clears
  the target; the next pick goes to a different voter at once with no new pause. The existing backoff
  (`rpc_writer_retry_pause`) applies only after every voter of the group has refused in the same call. Writer
  view, publication, lane writer view, lane bootstrap and readdir use it. Lane bootstrap now picks through
  `rpc_hint_or_voter` with the skip (it re-picked the owner before and could ask the refuser again).
- *B2, readdir.* A hintless NOT_PRIMARY no longer marks a live member down or ends EIO: it sets the skip, goes
  through the existing BUSY retry (`attempt < 15`), and ends NOT_PRIMARY (a BUSY, not EIO) when every voter
  refused; no `note_fail`.
- *N1, readdir entry.* The not-running answer sets `out->status` directly; `set_inode_rc` stores `primary_id`
  at the offset of this reply's `format` word. `tests/test_not_running_answer.py` checks `format` with a mutant.
- *N2, entry checks.* Every handler entry tests `host_accepting(h)` (`running && !stopping`); a source check
  fails an entry that tests `running` alone. The dead `serving` locals and the LOOKUP `if (!serving) break`
  are removed. The dispatch `if` and `switch` are braced.
- *Round 6 nits.* The helper also forgets the noted leader (`rpc_forget_leader`, not `note_fail`): every pick that
  is not the skip asks the noted leader first, so a refusing noted leader was asked again after the skip moved on
  (voters 1, 2, 3; noted 3 stopping, 1 in an election: picks 3, 1, 3 and voter 2 never asked; now 3, 1, 2).
  The readdir transport retry has its own counter, so a dropped connection after two refusals no longer ends
  NET (EIO). Readdir's hintless NOT_PRIMARY now joins the existing BUSY retry (`attempt < 15`, same deadline,
  not a raised bound; it stopped after one round of voters before): at most about 9.6 s of backoff
  (50, 100, 200, 400 ms, then 800 ms eleven times), cut earlier by the caller's deadline, and the answer is BUSY.
  Known limit: the pick takes a single `skip`, so when the two lowest voters both refuse, the picks alternate
  between them and a third voter is not asked until they answer.
- *Tests.* `tests/test_hintless_ladders.py` now runs all five ladders with scripted refusals: one refusal then an answer (the next voter is asked at once, nobody marked down)
  and every voter refusing (the backoff runs once, the call ends bounded, not EIO). Seven mutants: the branch result
  ignored in each of the five ladders, the skip not set, and an unconditional wait. The first hop's wait, bootstrap's
  skip and readdir's EIO are covered by those runs, not by their own mutants. Linux runs owed: `make test`, TSan, ASan, the member-stop loop.

## 8. The one unexplained `efsd` exit (run 4, `w112-46-5`)

`efsd` node 3 exited with status 1 0.6 s after the cluster started; the harness
reported it ("died unexpectedly") and the test's `daemon stop` assertion in its
cleanup saw the same exit code. Its `n3.log` sat in the run's own fixture
(`TMPDIR` of my parallel runner) and was deleted with it, so the cause was not read.
By reading, exit 1 that early is any failed startup step in `src/server/efsd.c`
(about twenty `return 1` paths) and the obvious candidate is a listener refusal:
`efs_net_listen` (`src/common/network.c`) prints `bind failed ... Address already in
use` or `listen failed` and `efsd` returns 1. The harness (`tests/k33_daemons.py`)
probes rather than reserves its ports: `free_ports` binds port 0 and closes it, and
`hold_port` binds it again later with `SO_REUSEADDR` (silently giving up when that
fails). Two parallel copies that probed the same port in that window both hold it
(two non-listening sockets with `SO_REUSEADDR` may share a port), and the second
`listen` fails. Not shown; no more runs were made for it. A fix would keep the
socket `bind(0)` returned instead of closing and rebinding it.
`test_ao_readdir_live.py` itself keeps its fixture (it prints `AO retained fixture`
and never deletes it); the harness now also prints the last 1,500 bytes of the dead
member's log into the test's own output, so the reason survives when the fixture
is deleted.

## Member-stop run, Nov 23 (PASS on errors; the not-running answer was not exercised)

Purpose: K156's owed live run. Verdict: **PASS** for application errors, **NOTRUN** for the
not-running answer itself.

- **Tree.** `89dde88a6` (wave 117 head, which contains `0ac925af3`), extracted with `git archive` to
  `/tmp/efs-y3-m89` on node9900, then `patch -p1 < tests/live/y3-not-running-diag-v2.patch`
  (the patch only prints `Y3DIAG-*` lines; `-DEFS_BUILD_ID` is "unknown"), then
  `make -j16 all && make -j16 tests/faults/efsd`, rc=0. The first build's log was overwritten by a
  second, no-op `make` (the patch had already been applied by the first); the binaries contain the
  `Y3DIAG` strings (`strings`: efsd 4, efs-fuse 1, tests/faults/efsd 4). The v2 patch replaces the
  Nov 22 patch, which no longer applies to the round-6 dispatcher.
- **Host.** node9900, 3 members of `tests/faults/efsd` and two `efs-fuse` mounts (nodes 1 and 2) on
  loopback ports 18700+, buffered I/O, no RDMA. `uptime` at start: load average 2.50, 4.29, 4.45;
  at the end 7.92, 7.02, 5.58 (`uptime-stops.txt`). Nothing else of mine ran on the host; the
  coordinator's gate had ended (`pgrep` empty).
- **Command.** `cd /tmp/efs-y3-m89; EFS_FUSE_PREFIX=/data1/efs/deps/libfuse TMPDIR=/tmp/efs-y3-m89-tmp
  python3 tests/live/member_stop_loop.py --stops 20 --mode both --members 3 --port-base 18700`;
  exit 0. Load per mount: stat of an existing and of a missing name, readdir, setxattr, getxattr,
  create (write 64 bytes), unlink. Each stop: stop the member, 2 s, restart it, wait for "listening",
  4 s of load; stops rotate over members 1, 2, 3.
- **Counts.** Application errors (any OSError by operation and errno), EIO, hangs: **0 in every one
  of the 40 stops.**

  | mode | stops | app errors | EIO | lookup / readdir / create ok |
  |---|---|---|---|---|
  | orderly (SIGTERM) | 20 | 0 | 0 | 38,184 / 38,183 / 38,182 |
  | SIGKILL | 20 | 0 | 0 | 70,237 / 70,236 / 70,236 |

  `Y3DIAG` counters over all 40 stops: `server-not-running` 0, `lookup-wait` 0,
  `lookup-wait-on-stopping` 0, `lookup-wait-cut-by-stop` 0, `submit-not-running` 0 (pattern
  kept, no longer printed), `client-status:7` (NOT_PRIMARY) 0, `create-eio` 0. The only non-OK
  client statuses were `1` (NOT_FOUND: the missing-name probes, expected) and `5` (BUSY, retried
  inside the client): orderly 46,153 and 9,231, SIGKILL 40,037 and 8,006, the same ratio (5 to 1)
  in every stop and in both modes, so not caused by the stops (their source was not traced).
- **What this does not show.** The run never exercised the not-running answer: no request reached a
  member that was stopping, no client ever received a NOT_PRIMARY, and the LOOKUP wait never ran at
  all. The criterion "the lookup wait never runs on a stopping member" is therefore true only because
  no wait ran; it is not evidence for the round-6 wrapper change. Reading (not measured): a stopping
  member closes its connections in one step, so a client sees a closed transport and moves to
  another voter, and the window between `stopping` being set and the listener closing is shorter
  than the time for a new request to arrive. The Nov 22 `r8` run (older tree, old patch, 40 stops, 0
  errors, 0 `server-not-running`) showed the same. The orderly mode did not produce more client
  errors than SIGKILL either, so the "orderly worse than kill" expectation was not seen.
  A run that would exercise it: hold a member inside its stop (a fault hook in
  `server_raft_host_stop` that sleeps after `stopping` is set, behind `EFS_FAULTS`) with many more
  client workers and persistent connections, or send requests by a raw client at a member that is
  held in that state, and count `Y3DIAG-SERVER not-running` and `lookup-wait-cut-by-stop`.
  Until then the not-running answer is covered by `test_not_running_answer.py`,
  `test_not_running_reply.py`, `test_lookup_replacement.py` and their mutants only.
- **Gate fixes found by the coordinator's wave-117 gate** (`9fc877b21`): `test_not_running_reply.py`
  used nested quotes in an f-string (Python 3.9 on the hosts) and read `sent` in the same `printf`
  as the call that sets it (gcc evaluates arguments right to left); `test_k114_read_sites.py`
  (`view`, `lane_view`, `publication`) spliced `rpc_hintless_refused` without `raft_group_voters`,
  `rpc_forget_leader`, `g_client`. All four commands pass on node9900 (Python 3.9, gcc).
- **My other touched tests on node9900** (`/tmp/efs-y3-fix`: `cp -a` of the tree above, diag patch
  reversed, 5 changed files added): `python3 -m py_compile` on all 77 touched test files, no failure;
  76 of the 77 listed tests (the live `member_stop_loop.py` and `k33_daemons.py` helper excluded
  from the list) exit 0 except `test_k146_flock_release_retry.py` and `test_k21_flock_admission.py`,
  which exit 3 with `NOTRUN: needs tests/faults/flock-client`. They are wave tests, not changed by K156;
  the fix tree did not build `tests/faults/flock-client`, so they did not run (not a failure, not
  a pass; the coordinator's gate runs them). `make test`, TSan and ASan of the merged head are the
  coordinator's wave gate.
- **Raw logs** (outside Git): `node9900:~/efs-artifacts/y3-k156-20261123/` (`stops.log`, `rc.txt`,
  `uptime-*.txt`, `build.log`, `patch.log`, `fix/`, `SHA256SUMS`; `stops.log` sha256
  `006de56132682a7da302273d33fb4a2d608a481edc0ce205a6894ed332b1ba09`, `SHA256SUMS` sha256
  `76c6a4baaa782034677550cfe67c0f8e178935ad27f70513aeb62255d9cb1d52`). The host trees were deleted
  after the run.
- **Reproduce.** Extract the tree, apply the patch, build as above, run the command; delete the work
  directory with `~/bin/edelete --force --delete`.

## Not-running answer on a live member, and what K156 closes (Nov 23, second run)

Purpose: K156's owed live evidence of the dispatcher's not-running answer. Verdict: **PASS** for the
answer end to end (45 answers, 6 request types, 0 application errors, 0 EIO in 12 holds); **NOTRUN**
for any stop race, which no orderly or SIGKILL stop can produce (below).

**Why the 80 stops of Nov 22 and 23 produced no answer (by reading, with lines).**
- A stop drains handlers before the host stops. `shutdown_bounded` clears `running` (the accept loop
  leaves), calls `server_handlers_begin_stop()` and drains every connection handler
  (`src/server/efsd.c:588-600`); only afterwards does the teardown thread reach `sd_raft`, which calls
  `server_raft_host_stop()` (`efsd.c:378-382`) and sets `stopping`. A busy handler finishes its
  request and then closes; a client sees a closed connection and moves to another voter. No
  request is dispatched on a host that is `stopping`.
- The start side is the same. `efs_listen_tcp` binds at `efsd.c:1449`, but `accept()` runs at
  `efsd.c:1629`, after `server_raft_host_start` (`:1544`); a failed host start returns 1 and the
  daemon exits (`:1544-1549`). Connections that arrive earlier wait in the kernel backlog. No request
  is served before the host runs.
- So the dispatcher's not-running answer, and each entry's `host_accepting` check, cover an order
  the daemon does not produce: they are defence in depth. Paths that call a host entry without the
  dispatcher (the host's own threads, and the three server-to-server types the page marks exempt)
  were not audited beyond that list.

**Which window produced the original EIO.** Not a stop. `test_ao_readdir_live.py` stops no member (its
only stop is the final teardown); the two sightings ran inside injected 400 ms apply sleeps
(section 2), and the member line named `from=server_raft_host_lookup`. The only non-BUSY to IO
conversion on that path was `host_txn_coord` (section 3): a coordinator ReadIndex that returned
NOT_PRIMARY (or a refusal) became `EFS_ERR_IO`, which the client never retries. That path is changed by
this branch (section 5, `src/server/raft_host.c` `host_txn_coord`: BUSY and NOT_PRIMARY pass through
as retries; hard failures stay IO). The exact status was never logged (section 3, "Not proven"), so
the closure is by reading plus `test_txn_coord_read_index.py` and its mutants, not by a live
rate (about 1 in 2,600 runs).
- **Closes the observed defect:** the `host_txn_coord` change (round 1) and the LOOKUP entry's retry
  mapping (`test_lookup_replacement.py`).
- **Defence in depth, no known live trigger:** the stopping peer's INVAL becoming NOT_PRIMARY
  (`server_raft_host_submit`, the entries, the dispatcher step, `stopping`, `host_accepting`, the
  LOOKUP wrapper's cut by a stop), and the exemptions list. The hintless-NOT_PRIMARY ladders in
  `inode_rpc.c` (`rpc_hintless_refused`) also answer an election (a member with no leader known), a
  state a live cluster does reach, but no run has shown that either.
- The observed EIO most likely came from the LOOKUP's coordinator ReadIndex refusal that `host_txn_coord` turned into IO; the round 1 change (`raft_host.c:7306-7320`) closes that. The status was never logged, so a KV read IO error is not excluded.

**The run.** Tree: the coordinator's wave tree `78a780ce1` on node9900, `cp -a` to a private
directory, plus `git diff --binary 78a780ce1 HEAD` (gzipped, 7.6 KB, patch rc=0; HEAD `2453461e2`),
plus `y3-not-running-diag-v2.patch` (rc=0), `make -j16 all && make -j16 tests/faults/efsd`
rc=0; `python3 -m py_compile` and `tests/test_not_running_reply.py` (Python 3.9, gcc) rc=0.
Hook: under `EFS_FAULTS` only, while the file named by `EFS_FAULT_HOST_NOT_RUNNING_FILE` exists,
`server_raft_host_active()` returns 0, so the dispatcher answers every host-backed request
NOT_PRIMARY without a hint; handlers, entries and the Raft pump are unchanged (the entries'
`host_accepting` is not toggled: the dispatcher answers first, and 18 tests compile that
function's text). The file is read per request, no pointer is kept, and nothing is compiled without
`EFS_FAULTS`; `tests/test_not_running_reply.py` builds the function both ways and has a mutant.
**It tests the answer end to end, not a stop race.**
Command: `python3 tests/live/member_stop_loop.py --stops 12 --mode refuse --hold-s 3 --members 3
--port-base 18700` (EFS_FUSE_PREFIX=/data1/efs/deps/libfuse), exit 0. Per stop one member (1, 2, 3,
1, ...) answers not-running for 3 s under load on both mounts, then 4 s of load.
Host: node9900, load average 3.34 at the start and 11.47 at the end (`uptime-run.txt`); the
coordinator's gate had ended.

| `Y3DIAG-SERVER not-running` by request type | count (12 holds) |
|---|---|
| INODE_LOOKUP (43) | 18 |
| RAFT_MKFS (95, the submit entry: creates, unlinks, xattr writes) | 16 |
| INODE_GETATTR (47) | 6 |
| INODE_READDIR (49) | 2 |
| INODE_GETCHUNKS (69) | 2 |
| REPORT_CHUNKS (67) | 1 |

All 45 answers fell in the four holds of member 1 (stops 1, 4, 7, 10); members 2 and 3 got none in
their 8 holds (reading: the clients' noted leader and owner picks go to member 1 first, so a refusing
follower is rarely asked). Application errors and EIO: 0 in all 12 holds; 23,684 lookups, 23,683
readdirs and creates ok. `lookup-wait`, `lookup-wait-on-stopping`, `lookup-wait-cut-by-stop`: 0 (the
wait needs a replaced-name LOOKUP in flight; not seen). `client-status:7` (NOT_PRIMARY) is 0 because
the ladders consume NOT_PRIMARY before `rpc_status_to_efs`; that the clients moved to another voter
is shown only by the zero errors and the continued progress of every operation, not by a ladder
counter. Not verified: the lookup wait never runs on a member that is not accepting (needs a stop
race); that the hintless ladders skip the refuser at once (unit tests only).

**The steady BUSY (`client-status:5`).** 5,609 over these 12 holds, 1 per 5 NOT_FOUND (28,006) in
every hold, also with no member refusing in 8 of them (members 2 and 3), and the same ratio in the
stop runs. It is therefore not caused by the not-running answer or by a stop. Its source I
cannot name from this trace: `Y3DIAG-CLIENT` prints the status, not the operation. The probable
cause is the create, unlink or xattr load meeting a normal intent or a lease on the shared directory
(BUSY is retried inside the client), but that is a reading, not a measurement; naming it needs the
operation in the diagnostic line.

Raw logs (outside Git): `node9900:~/efs-artifacts/y3-k156-r2-20261123/` (`refuse.log` sha256
`34d3617daa26e283426370ffc6983c2cdee1061b3ae106f1abece904895ed9d3`, `SHA256SUMS` sha256
`a406b9632f6c742c0b704815da2b4e6fdffcbb8fdb9162bd13881eb094483e4a`). Trees deleted after the run,
including the old `/tmp/efs-y3r*`.

## Limits

- The status behind the IO was not observed; section 3 is a reading of the code
  consistent with two traces, not a measurement.
- The live test was not shown to pass with the fix at a rate that would differ
  from 1 in 2,600.
- The `daemon stop` failure in run 4 was an `efsd` exit with status 1 whose cause is
  not known (section 8); the `KeyboardInterrupt` in its log is the harness
  interrupting the main thread after the death.

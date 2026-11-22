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

## 7. Follow-up from the K156 review (branch `claude/y3-k156-followup`, rebased on devel `f82e40dde`)

- **What a coordinator ReadIndex can return, and what is retryable.** By reading:
  the local leader path ends OK, BUSY or NOT_PRIMARY; `host_rpc_submit` (the call to
  the leader) adds INVAL, NOMEM and IO; `host_remote_cmd` already turns an IO at the
  deadline into BUSY; the remote reply is OK, BUSY or NOT_PRIMARY, INVAL when the
  peer is not running (`server_raft_host_submit` answers `running=0` at once) and
  UNFORMED. Nothing there produces NET, NO_QUORUM or PROTO; an earlier version of
  this page said `host_remote_cmd` returns them, which was wrong, and the mapping
  of NET and NO_QUORUM to BUSY (and its copy in `ask_coord`) was dead code and is
  removed. The route that remained: a coordinator leader that is shutting down
  answers INVAL at once, `host_txn_coord` returned IO, the LOOKUP ended EIO.
  `host_read_refusal` now turns INVAL and UNFORMED ("this peer is not serving",
  that is, not the leader here) into NOT_PRIMARY, which the client re-resolves and
  retries; NOMEM, IO and the rest stay IO. INVAL from a bad local argument of
  `host_rpc_submit` is indistinguishable and would be retried too; the
  `txn-coord-read-retry` line keeps the raw rc. It is applied where the K156 path
  reads: `host_txn_coord` and the LOOKUP's own `host_read_index_pair` in
  `server_raft_host_lookup`. The other callers of the pair read are unchanged.
  Not exercised against a stopping coordinator leader on a cluster.
- **The coordinator's leader reaches the LOOKUP reply.** After an OK pair read the
  read-proof loop leaves the handler's hint at this member, and `set_inode_rc`
  answers `primary_id=0` for a NOT_PRIMARY that names the member itself, so the
  client backs off as in an election. `host_txn_coord` records the coordinator
  group's leader (never this member) for `host_txn_read_coord`, which clears the
  hand-off before and takes it right after the call into the LOOKUP's own
  `struct host_txn_read_context` (`coord_leader`); the LOOKUP uses it when its hint
  is unset or is this member. State is per call, not per thread: no other handler
  carries it, and a swallowed hint cannot reach a later reply. Tested through the
  real LOOKUP in `tests/test_lookup_replacement.py` (with a mutant) and in
  `tests/test_txn_coord_read_index.py`.
- **Diagnostics.** `txn-coord-not-primary` and `txn-coord-read-retry` lines say a
  coordinator read was refused as retryable, so the shipped lines can confirm the
  hypothesis as well as refute it; each kind of member line has its own window
  (<= 20 per second), so an election storm cannot starve `inode-rpc-error`. The
  unhosted-coordinator NOT_PRIMARY return prints nothing. The client `create-eio`
  line is at most 20 per second (a time window, plus a count of suppressed lines at
  the next second); `stage=reopen` (EEXIST then OPEN returned -EIO) now prints;
  `stage=file-open` and `reopen` print `errno=` instead of a mislabeled `efs_rc=`.
  `from=` is explained in the route.
- **Cohort bound.** `HOST_COHORT_ORDINARY_VALUE_MAX` is `EFS_TXN_BASE_VALUE_MAX`
  (784 with today's fence history), so growth of it fails the build.
- **Frame test.** `tests/test_txn_stack_frames.py` is NOTRUN unless the compiler is
  gcc 11 on x86-64 (the table is measured there); `make_test_summary.sh` lists any
  line containing NOTRUN and gives such a run INCOMPLETE (read, not run); clones
  (`.constprop`, `.part`, `.isra`, `.cold`) are matched by base name (the maximum);
  the limit is the measured frame plus 3 KB (rounded up to a whole KB), so a 24 KB
  local fails in every function. Only gcc 11 on node9900 was checked.
- **Tests.** `tests/test_txn_coord_read_index.py` scripts seven mutants (old mapping,
  stopping peer stays IO, hint not recorded, own id carried, hint not cleared before
  the call, context never takes it, one window for every kind); the authority and
  reuse tests assert each refusal case by case (BUSY, NOT_PRIMARY, INVAL and
  UNFORMED to NOT_PRIMARY, IO, NOMEM, NO_QUORUM, NET, PROTO to IO) and still that no
  decision is returned and no local read happens on any refusal.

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

## Limits

- The status behind the IO was not observed; section 3 is a reading of the code
  consistent with two traces, not a measurement.
- The live test was not shown to pass with the fix at a rate that would differ
  from 1 in 2,600.
- The `daemon stop` failure in run 4 was an `efsd` exit with status 1 whose cause is
  not known (section 8); the `KeyboardInterrupt` in its log is the harness
  interrupting the main thread after the death.

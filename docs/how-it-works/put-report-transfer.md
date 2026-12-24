# PUT to REPORT: who retains unpublished work

Start here for "after a fragment PUT lands who owns retrying its REPORT until
metadata publication acknowledges it". The active path is `client/write`, with
its ticket ledger in `client/put_ticket_owner`. A landed PUT, acknowledged REPORT
and retired ticket are three different completion points.

| Boundary | Owner and release condition |
|---|---|
| Fragment acknowledgements → landed PUT | `dcache_put_now_budgeted` installs the candidate in the export table, records its ticket with `putid_note`, and, when the dcache has the slot and no newer snapshot is recorded there, installs the object and snapshot sequence in it before `efs_client_put_release(seq, 1)`. The ticket remains `putting` throughout installation, so settlement cannot sweep it. It then marks the chunk and inode dirty for REPORT. |
| Dirty marks → REPORT attempt | `report_dirty_ino_run` takes the inode publication slot before detaching `dirty_snap`. The slot prevents the inode appearing clean while this attempt owns its marks. The attempt builds immutable chunk records and corresponding snapshot sequences under the snapshot locks, then releases those locks for the RPC. |
| Successful REPORT → exact acknowledgement | The attempt updates committed bases and calls `putid_drop_snapshot(ino, ci, generation, snapshot_seq)`. Both generation and sequence must match, so an old response cannot discard a newer identity. Sent units are published; held units are re-marked and yield AGAIN. |
| Ordinary failure → retryable marks | The attempt re-marks the detached snapshot **before** releasing the publication slot and freeing the snapshot. There is no clean interval for eviction. Explicit retired-inode/stuck-record paths may abandon an identity and record a writeback error; that is failure, not acknowledgement. |
| Retry and lost response | `report_dirty_ino_complete` owns the caller's absolute completion deadline. Held units can be flushed and retried; a definite resolved PARTIAL/STALE receipt may re-enter publication within the remaining allowance. An unknown outcome remains an error. Neither the deadline nor the identity is silently renewed by a network retry. A held unit's flush runs under the caller's deadline. The REPORT after it is a new publication: in a wait scope it has a new wait; without one it gets its own 8 s inside the caller's deadline, if there is one (a whole-mount REPORT with no deadline gets 8 s each time too). A single-file call with neither has only the first 8 s (K171, K190). |
| Publication → ticket retirement | Dropping the exact PUT identity calls `efs_client_put_done`. This grants permission to settle; it does not erase the ledger entry. `efs_client_put_settle` sends, for each stream, the done tickets before the first live one, or before one whose verdict a chunk still waits to read. It marks a ticket done itself when no PUT runs on it and no table names its object, and puts the streams of one Raft group into one batch. It does this without holding the ledger lock over network I/O. Only the exact acknowledged sequences are forgotten. An unknown response retains the tickets. Fsync kicks settlement but does not wait for retirement. |

`efs_client_put_retry_admitted` is a separate authority check for reusing a PUT:
it needs the exact inode/chunk/object tuple, a landed but not done local ticket,
and a fresh server ADMITTED response. It rechecks local ownership after the RPC.
A retained ticket after a lost response is not by itself permission to retry.

For source detail, read `dcache_put_now_budgeted`, `putid_drop_snapshot`,
`report_dirty_ino_run`, and `report_dirty_ino_complete` in
[src/client/write.c](../../src/client/write.c), then the public calls in
[src/client/put_ticket_owner.c](../../src/client/put_ticket_owner.c).
The [PUT lifecycle](put-lifecycle.md) covers fragment deadlines and the PUT window;
the [write map](write-path-map.md) is the deeper concern index. The standalone
`publication_writeback.c`/`publication_ack_owner.c` interfaces model epoch-owned
writer publication but are not called by this active REPORT path. Their tests
must not be cited as proof of this transfer.

## Checks and scope

`python3 tests/test_put_ticket_owner.py` links the complete ticket owner and uses
its public calls. It pauses a real settlement at its RPC boundary, lands a newer
PUT in the same stream, then releases either an exact acknowledgement or an
unknown response. It checks exact retirement, unknown retention, stale `done`
rejection and fresh admission before retry. No private ledger state is read.

The existing `test_report_resolved_retry.py`, `test_report_pressure.py`,
`test_k38_stale_span_replay.py` and `test_report_snapshot_locks.py` cover bounded
completion, mark restoration, stale replay and lock scope. These are source-splice
or source-structure tests, not a live REPORT/PUT race. Replacing them would require
a larger write-owner boundary; this trace did not justify that runtime change.
The new deterministic settlement race does not claim whole REPORT-path coverage.
See [source-specific evidence](../status/2026-11/put-report-transfer-20261113.md).

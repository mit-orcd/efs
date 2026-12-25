# K538: reply paths that did not note an answering member (2026-12-24)

Verdict: PASS for the unit; NOTRUN for a mounted run. Base 053dd76e95bb, branch claude/k538-red.

A dial a member leaves unanswered for 6 s marks it down, unless one of its replies was read meanwhile.
The mark cuts **every** wait on that member (`node_mark_silent_locked`): a namespace call, a read, a
`write()`, `fsync()` or `close()` waiting on it gets the member-down error although the member is answering.
So each path below can cut short the same waits; they differ only in whose answers did not count.

| Path | Function (inode_rpc.c line at base) | Noted before | Noted now |
|---|---|---|---|
| directory listing | efs_client_rpc_readdir_cur (2525) | no | yes, shared line |
| writer view | efs_client_rpc_writer_view (2647) | no | yes, shared line |
| publication | efs_client_rpc_publication (3636) | no | yes, shared line |
| lane writer view | efs_client_rpc_lane_writer_view (3710) | no | yes, shared line |
| chunk map by file id | efs_client_rpc_getchunks_fileid (3922) | no | yes, shared line |
| metadata request | rpc_send_recv_dual_once (4769) | no | yes, shared line |
| snapshot query | query_snapshot_rpc (5407) | no | yes, shared line |
| session command, put ticket, degraded mark, revoke, unpark, delegation query | rpc_mkfs_exchange (2730) and its six callers | no | yes, shared line |
| namespace shard request, getattr, data commit | 1441, 2411, data_commit.c:335 | yes | yes (both) |

The shared line: every path above waits in `efs_client_conn_await_reply()` and, when the reply was read,
ends in `efs_client_conn_release()`. The wait flags the slot, the release notes the member. A failed read
ends in a drop, which notes nothing.

**Two paths differ**: `publication` with `query_only==2` (retire) and the pinned snapshot query read their reply
without the await, so the release has nothing to note. Each notes on its own line, with an arm each, red with the line removed: `test_publication_rpc.py` (retire) and
`test_query_snapshot_failover.py` (pinned).

The release notes what `efs_client_node_note_reply` notes (a time stamp), not what `efs_client_node_note_ok` does:
it does not clear `mute`, the fail streak or a down mark. Left so (tech lead): the time stamp answers the one question
the verdict asks, and clearing `mute` on every reply would move verdicts in cases nobody has tested.

The await also flags the slot when it ends by deadline or end of file. Every caller of an await (namespace shard,
getattr, readdir, both writer views, publication, chunk query, dual exchange, query snapshot, data commit, and the
callers of `rpc_mkfs_exchange`) **drops** the conn when the receive fails and releases only after a successful one, so
none notes a silent member. A drop leaves the flag; the slot's next dial clears it (arm `redial`).

One unit arm covers the awaited ones: they have the same await, receive, release shape (checked by listing each
function's release). The arm drives `rpc_mkfs_exchange` and the release.

Unit, `python3 tests/test_k538_unnoted_reply.py CASE` (Linux only), fcstor009:

| Case | Base | With the change |
|---|---|---|
| unnoted | marked down at 6002 ms, red | not marked, wait runs its 12 s, green |
| noted | green | green |
| silent | marked down at 6002 ms | the same |

TSan: unnoted and silent, 0 warnings. The 30 `tests/test_node_waiter_cut.py` lines: 30 pass.

Not covered: the member stays "mute" after the fix in
`unnoted` (no new traffic is sent to probe it), as `noted` does not. No mounted run.

# What a client does about a member that does not answer: the waits, from source (1.2 study)

- Scope: a source study for one design covering [K417](../k/K417.md), [K449](../k/K449.md) and the client half of [K395](../k/K395.md). No code, no host, no run. Read at devel `3c0131a3c`; line numbers are that tree's. `write.c` and `raft_host.c` were read only.
- Verdict: PASS for the reading (every constant below was opened at its line). NOTRUN for anything timed: nothing here was measured; times are the constants' values and the logs K449 and K395 already cite.
- Line numbers: exact where one line is cited; a range names the block (about +-3 lines).
- Method: `graphify explain` for `node_cache.c` and `efs_wait_over` (the graph has no node for `read_frag_timeout_ms`), then the files. Items I did not trace are marked **not traced**.

## 0. What the client already has to tell a silent member from a slow one

| Fact | Where | Scope | Lifetime |
|---|---|---|---|
| `node_down_until_ms[idx]`: the member is marked down for `EFS_NODE_DOWN_MS` = 30000 ms | node_cache.c:31, set at :651, :675, :819, :1080 | one process (one mount) | 30 s, then one reprobe per `EFS_NODE_PROBE_MS` = 1000 ms (:38, :861) |
| Set by 4 failures in a row (`EFS_NODE_DOWN_FAILS`, :25, :650), or at once by silence: TCP accepted and the protocol declaration unanswered for the whole local bound (`node_mark_silent_locked`, :668) | node_cache.c:668-690, :1076-1090 | | |
| `op_silent`: silent once in this PUT, never dialled again by it | node_cache.c:590, write.c:5384 | one PUT | the PUT |
| `g_boot_silent[i]`: a node that did not answer the 3 s declaration at mount start | main.c:598, :646 | main.c only (`static`) | start-up |
| The members' view of a silent peer: a leader counts a voter silent after `HOST_UNRESPONSIVE_TICKS` = 4 x 100 ticks x 5 ms (`HOST_TICK_US` 5000) = 2.0 s without an acknowledgement | raft_host.c:78, :20346-20367, read_proof_host.h:21 | server only; used by the packer | |
| Election timeout: drawn per election from [base, 2 x base), base `HOST_ELECT_BASE` = 100 ticks = 0.5 s, so 0.5-1.0 s | raft_host.c:72 | server | |
| Membership view: `efs_membership` carries id, port, token, address per member, no health field | membership.h:36-46; polled every `EFS_VIEW_POLL_MS` 1000 ms (node_cache.c:200) | client | |

Reading: the 2.0 s liveness verdict and the 0.5-1.0 s election exist on the members; nothing in `efs_membership` carries either to the client. I did not search the other reply types for a health field (**not traced**).

## 1. K417: the wait that bounds each client tier

The per-call budget is 30 000 ms (`EFS_IO_TIMEOUT_MS`, common.h:77), set per FUSE call, for example `ll_mkdir_run` (ll_run.c:161-164, `stats_now_ms() + 30000`, never past an inherited deadline). A second, progress-based stop sits beside it: `efs_wait_over` (progress.c:665) ends a wait 30 s (`EFS_WAIT_B_MS`, progress.h:130) after the last progress event, which is why a call can outlast 30 s from its start.

| Tier | The wait that bounds it | Constant, file:line | What ends it early |
|---|---|---|---|
| Metadata RPC (stat, mkdir, create, rename, REPORT) | per-call deadline plus attempt loop: bounded callers loop until the deadline, deadline-less callers get 16 attempts | `for (; deadline_bounded \|\| attempt < 16 ...)` inode_rpc.c:4548 (shard variant :1294); `efs_wait_over` :4551; exit `retry-stop` :4690-4700 | a reply; the retry pause `EFS_BUSY_PACE_MS` 50, 100, 200, 400, 800 ms (busy_pace.h:6; `rpc_writer_retry_pause` inode_rpc.c:2614) is cut at the deadline (:2619-2627) |
| ... one attempt's receive | the pooled connection's receive timeout, 30 s | node_cache.c:306, :723, :990 (`efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS)`); `efs_client_conn_await_reply` :1248 | the node-waiter: after `EFS_NODE_PROBE_MS` 1 s of silence one real exchange (connect plus declaration, bound 5 s) runs; silent means the member is marked down and the socket shut (node_cache.c:1232-1318 (`efs_client_conn_await_reply`), `node_exchange` :708). The source comment gives "about 6 s" (inode_rpc.c:4594). Called for every mutation with an op-id or a REPORT (`rpc_reply_wait_cut` :1203, used :1372 and :4596) |
| ... a refusal | BUSY: back off, then the next pick skips the refuser (`skip = nid`, inode_rpc.c:4661) **except REPORT_CHUNKS**, which keeps the same member (`target = nid`, :4659) | | NOT_PRIMARY without a hint: skip and ask another voter at once, no wait, until every voter has refused (`rpc_hintless_refused`, :988-1000; the dual loop's hintless branch :4680-4692) |
| ... member marked down | `raft_dual_voter_conn` passes over it (`efs_client_node_is_down`, inode_rpc.c:945-959) | | |
| Data PUT (one chunk, 3 fragments) | the call deadline, polled in slices of at most 2 s | write.c:5656-5657 (`wait_ms = left > 2000 ? 2000 : left`); deadline expiry drops each pending connection and counts a failure (:5640-5654) | a down or op-silent member is skipped at once: `failed[i] = 1` (write.c:5384-5388); a quota refusal places the fragment elsewhere (`put_quota_has_spares`, :6002-6014, :6126, :6170) |
| ... ticket admission | 50 tries x 20 ms for a session or proposal answer; a full stream waits on the stream | put_ticket_owner.c:606-608; `stream_wait` :611-618 | a progress stop (`operation_stalled_out`), the deadline, a cancel |
| ... fsync's COMMIT proof | a fixed 60 s when the parent has no deadline, then an unbounded `pthread_join` of each COMMIT thread after a cancel | data_commit.c:537, :604, :627 | this is K417's tier (ii) fsync candidate, unchanged |
| Fragment read | one attempt per fragment, 2000 ms, then the next fragment (reconstruction) | `read_frag_timeout_ms` read.c:107; used :406 (`packed_fetch`) and :1027 (`efs_client_get_fragment`); never extends an inherited deadline | the member marked down: the fragment is skipped without a dial (see section 2.2) |
| Mount start-up | whole boot bound 35 s; inside it: 3 s per node for the declaration (`protocol_check`), 3 s per node again for the membership view, then each metadata bootstrap ask until the bound | `EFS_BOOT_BOUND_MS` main.c:604, set :1264; `protocol_check` :619-660 (3 s, `t = left < 3000 ? left : 3000`); `efs_client_view_mount` node_cache.c:281-310 (3 s at :297-298), called main.c:857; `raft_bootstrap_metadata` main.c:667-700 | a node that did not answer `protocol_check` is skipped by the bootstrap (`g_boot_silent`, :690) but **not** by `efs_client_view_mount`, which dials every node again (node_cache.c:288-293) |
| Membership view (runtime) | `EFS_VIEW_AWAIT_MS` 2000 ms to learn an id the table lacks; a miss is remembered 1000 ms | node_cache.c:205-206, :517, :543 | the caller's deadline (:518-520) |
| Unmount | revoke and settle run with the thread deadline **cleared** (`set_deadline_ms(0)`): the revoke in 16 parallel shards, the settle in up to 64 rounds | inode_rpc.c:5783-5789, put_ticket_owner.c:985-992, `efs_client_shutdown` node_cache.c:1335-1372 | each exchange falls back to the connection's own 30 s receive bound, cut by the node-waiter exchange (node_cache.c:1248-1262, `unbounded` branch); the total is **not traced** (no deadline spans the revoke) |

Candidates K417 already lists, checked against this tree: the 800 ms last BUSY pause (busy_pace.h:6) is the cheapest explanation for "a few seconds over"; the unbounded join (data_commit.c:604) the fsync one; both stand. Nothing here explains tier (i), the 56-60 s stat; the only structures that can run two full waits in a row are a second `efs_metadata_begin` after a STALE (efs_fuse/lookup.c:304 and :561) and the identified-mutation resolve (`rpc_resolve_identified`, inode_rpc.c:1545-1580, a fresh window), **not traced further**.

## 2. K449's three figures: what the client could know sooner

### 2.1 First metadata call, 5 s: `EFS_NODE_ADMISSION_MS` 5000 (node_cache.c:41; used :711 in `node_exchange`, :883 in `efs_client_conn_get`)

Which call waited: the first call of a mount that needs the hung member (mkdir, or a stat of a new name). It sits in `conn_get`'s dial, between connect and declaration answer, up to `admission_end` (:883-886). The kernel of a SIGSTOPped process accepts TCP and answers nothing, so connect succeeds (`node_exchange` comment :695-707). Only after the whole bound is the member marked down (`whole`, :1023; `node_mark_silent_locked` :1074); every later call skips it (:893-896), which is why the second call costs 3.5 ms.

The structure that multiplies it: voters are tried one after another. `raft_dual_voter_conn` (inode_rpc.c:945-959) calls `efs_client_conn_get(id)` for the first live voter and returns only when that call returns; a silent first voter holds the whole 5 s. The client has no second dial in flight.

| What it already knows | When | Gap to 5 s |
|---|---|---|
| the member is in cooldown (30 s) | only after a first silent dial in this process | none for the first call of a mount; each mount pays once, because the mark is per process |
| the other voters answered | at once, they are alive | the first call never asks them while the first dial is waiting |
| leader's 2.0 s silence verdict | on the leader at +2.0 s | not sent to clients (section 0) |
| election 0.5-1.0 s, killed member 1.3 s (K449) | for a killed leader; a stopped follower starts none | for a hung follower no election runs, so only a hedge helps |
| `EFS_NODE_PROBE_MS` 1000 ms: the waiter already starts a real exchange at 1 s | for a call already waiting on a reply (node_cache.c:1232-1318) | the same 1 s check is **not** applied to a dial (the dial waits the whole 5 s) |

Where the client could learn sooner, read-only: (a) at the second voter after `EFS_NODE_PROBE_MS` (1 s) or one election timeout (1.0 s), i.e. a second dial in `raft_dual_voter_conn` while the first is still unanswered; (b) from the answering voters' view if a health bit were carried (section 0); (c) one mark shared by all mounts of a host (K449's mount B paid 5.0 s again). K449 asks for no change to the bound; these are the places a design would touch.

### 2.2 Reads, about 2.0 s: `read_frag_timeout_ms` 2000 (read.c:107; :406, :1027)

Which call waited: `read()` of a fragment on a fresh mount with a second member stopped; each fragment attempt (cold dial included) waits at most 2 s, then reconstruction tries the next fragment (read.c:99-106 comment). The log spacing (+2.1, +4.1, +6.1, +8.0 s) is four such attempts, then `node-dial-silent: node=3 marked down`.

From source: a dial cut by the caller's own deadline is not counted as silence (`caller_bound`, node_cache.c:884-886; `silent = ... (!caller_bound && remaining == 0 ...)` :1021-1022; the streak counts only `now < admission_end || silent`, :1078), and the read's 2 s deadline is what bounds the dial. So the four 2 s attempts mark nothing by themselves. What produced the mark afterwards (a dial with the whole 5 s, or the 1 s waiter exchange of another call) is **not traced**; I state it as the open question the design must answer, not as a finding.

| What it already knows | When | Gap to 2.0 s |
|---|---|---|
| member in cooldown: the fragment is skipped without dialling (`efs_client_node_is_down`, write.c:5384 for PUT; read path uses the same check) | after the mark | the first four reads before the mark each pay 2.0 s |
| the same hung member in the same mount (a PUT's `op_silent`) | within one PUT | not used by reads of other files |
| 2.0 s equals the leader's own silence verdict (raft_host.c:78) | coincidence, not a link | if the fragment attempt were shortened, a slow but live member would be cut as silent |

Candidate: a silent verdict from a 2 s bounded dial that is the member's (declaration unanswered, no reply queued) counts toward the mark the way a whole-bound one does; the code deliberately does not (comment node_cache.c:1061-1065: a caller's expiry is cancellation, not a peer verdict). The design question is whether that rule can be relaxed when the caller bound is itself the read bound.

### 2.3 Mount, 11 s = 3 s + 3 s + 5 s

Which call waited: `efs-fuse` mounting through member 3 with member 1 stopped; the parent waits for FUSE_INIT within the 35 s boot bound (main.c:1281).

| Step | Constant | What the client knows afterwards |
|---|---|---|
| `protocol_check` dials node 1, no declaration answer | 3 s (main.c:630-637) | `g_boot_silent[0] = 1` (main.c:646) |
| `efs_client_view_mount` dials node 1 first again | 3 s (node_cache.c:297-298; the loop is in node order, :288) | it does not read `g_boot_silent` (the array is `static` in main.c:598) |
| the first metadata call needing node 1 | 5 s admission (node_cache.c:41, :883) | the dial's whole-bound verdict marks it for 30 s |

What it already knew sooner: at 3 s the client has the silent verdict for node 1 (main.c:646) and passes it to the bootstrap loop (:690) but to neither the view mount nor the checkout mark. The two later waits (3 s, 5 s) re-learn what the first established. Sharing that verdict (a process-wide silent mark set at the first verdict, the way `op_silent` is shared inside one PUT) would remove 8 s of the 11 s on this tree's reading; I did not run it (**not measured**).

## 3. K395's client half: BUSY counts as an answer

POSIX terms: `fsync()` returns EIO (errno 5) about 31 s after it began, with the member answering BUSY every 50 ms and never a leader hint (K395 wave 1353: 272 refusals over 60.9 s, the client gave up at about 30 s). The client never asks another member for that fragment in the meantime. Why: a BUSY is a healthy negative reply (write.c:6182-6183 comment), so the member is neither marked down nor `op_silent`, and the placement is fixed by the ticket.

Read-only sites where another member could be tried:

| Site | What happens now | Another member could be tried here |
|---|---|---|
| write.c:6144-6151 (K34): two fragments acknowledged, the third member alive but BUSY (`failed[mi] == 3`) | fixed 50 ms pause (`report_retry_pause(50000)`, :6147; defined :3283), resend the missing fragment to the same member, until the deadline or the PUT's own wait (`own_wait_expired`) | the same branch has the alternative the QUOTA branch already uses: return `rc` so the caller places the object again around the member (`put_quota_has_spares` :6002, return :6126) |
| write.c:6182-6193: the whole attempt answered BUSY (nothing acked) | same ticket, same placement, fixed 50 ms pause (:6187), `counted -= scoped` keeps the wait counting | none today; a BUSY with no leader hint repeated N times could be told apart from pressure (a hint is what a healthy BUSY carries) |
| write.c:6155-6159: member in down cooldown, reprobe once | reprobes once, then names it missing | already the other-member route; BUSY never reaches it because BUSY does not mark down |
| put_ticket_owner.c:606-608: ticket admission, 50 x 20 ms | a session or proposal answer pauses 20 ms; breaks after 50 tries | a REPORT's BUSY keeps its coordinator on purpose (inode_rpc.c:4651-4660 comment: switching only adds redirects); the PUT path has no such pin |
| inode_rpc.c:4659-4661 (metadata): REPORT_CHUNKS keeps the same coordinator on BUSY, any other type skips it | the REPORT loop for K395 E1 (27 BUSY answers x 400 ms, K395 wave 1321) is this pin | a REPORT is replay-safe by publication id, but the identity must stay the same to be replayed; a switch is permitted when the answerer gives no leader hint for N consecutive answers, **not traced** how the server joins a REPORT sent to a second coordinator |
| node_cache.c:41 / :883 | not involved: the member answers, the dial succeeds | |

The member side (why the refuser has no leader view for 60 s) is K395's own open question and was not read here (`raft_host.c` reserved).

## 4. What the design question reduces to

1. A silent verdict is learned in four places that do not talk: `protocol_check` (main.c:646), `efs_client_view_mount` (node_cache.c:297), the checkout dial (node_cache.c:1021-1090) and the node-waiter exchange (node_cache.c:1232-1318). Sections 2.1 and 2.3 are about reuse of one verdict.
2. A refusal (BUSY, hintless NOT_PRIMARY) is treated as proof of life in three places (inode_rpc.c:4659, write.c:6144-6193), a leaderless refuser is distinguishable only by its missing hint. Section 3 is about that distinction.
3. A bounded caller's expiry (read 2 s, any deadline under 5 s) is deliberately not a verdict (node_cache.c:1061-1065). Section 2.2 is about whether that stays so.

Not covered: RDMA connection upgrade waits (node_cache.c:1042-1054), the membership poll thread's own timeouts, the stop-control path, and the K417 tier (i) (56-60 s) which this reading does not explain.

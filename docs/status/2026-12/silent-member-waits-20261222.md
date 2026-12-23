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

## 5. Log read (D): what set the down mark after the four 2 s reads

Kept run `/data1/efs/runs/k130h-w1/k130h-soqjb096/mnt-rbc3.log` (fstor007, TCP, member 3 stopped, fresh mount on member 1, sequential `read_all`, tests/k130_hung_member.py:268-283, :330-340). The lines up to the mark:

```
15:38:09.873Z efs-fuse: ... starting export=default
15:38:12.877Z node 127.0.0.1:60657 did not answer the protocol 26 declaration (older daemon or down)     <- protocol_check, 3 s
15:38:12.884Z fuse serving
15:38:14.992Z efs-fuse: node 3 refused or did not answer the protocol 26 declaration (rc=-6): incompatible server
15:38:16.999Z ... same line
15:38:19.004Z ... same line
15:38:20.885Z ... same line
15:38:20.885Z node-dial-silent: node=3 marked down, other dials ended=1 waits ended=0
```

Same shape in two other kept runs: `k130h-x1/k130h-8emy5srg/mnt-rbc3.log` (serving 15:41:17.252Z, mark 15:41:25.256Z) and `k130h-w2/k130h-nutnrq1u/mnt-rbr3.log` (serving 15:38:47.819Z, mark 15:38:55.825Z). The mark is at "fuse serving" + 8.00-8.01 s in all three.

The code path, from the print itself: `node-dial-silent` is printed only at node_cache.c:1091 and only when `newly || waits` is non-zero. `newly` is set only by `node_mark_silent_locked` (node_cache.c:1074), which is called only on the `whole` branch (:1072-1074); the streak branch (:1075-1086, the four-failures rule) leaves `newly` at 0 and prints nothing. So the mark is not the four failures counting up. `whole = silent && !cut && !waited` (:1023), and `silent` needs `!caller_bound` (:1021-1022): the dial that marked had **no caller deadline under the 5 s admission bound**, so it ran the whole `EFS_NODE_ADMISSION_MS` (node_cache.c:41, :883-887) and its declaration stayed unanswered to its end. Counting back 5.000 s from 15:38:20.885 gives a start at about 15:38:15.885, which is serving + 3.00 s (+3.00 s and +3.00 s in the other two runs). The "other dials ended=1" is a second dial of the same member, cut by the mark (`node_cut_slot_locked`, :1087-1090 and :668-690); it printed no line of its own (a cut dial does not, :1024-1028).

What the three earlier lines (14.992, 16.999, 19.004) are: the read's own dials, each cut by the read's 2 s deadline (`read_frag_timeout_ms`, read.c:107, :406, :1027); `caller_bound` is true for them, `silent` is false, they are not `whole`, and `now < admission_end` fails when they end, so they do not count toward the streak either (:1078). The 20.885 line is the whole-bound dial's own "incompatible server" print, not a fourth read.

Not named by the log: **which thread started the 5 s dial at serving + 3.00 s**. It dials member 3 through `efs_client_conn_get` with no thread deadline. The mount log has no line for it, and the three runs agree to 6 ms on the offset, so it is a timer, not a read. Candidates in the client are the threads that start after the mount is up; I did not find the 3 s timer in a read of `src/client/*.c` (a grep for 3000 and `sleep(3)` found none outside the receive timeouts). To name it, one diagnostic line at the dial's start (caller thread name or the call site's return address, at node_cache.c:883) in a private build would do. So the 2 s reads do not mark member 3; a third-party 5 s dial does, 8 s after the mount comes up.

## 6. Design note B (K449 section 2.1): a second dial after 1 s, in `raft_dual_voter_conn`

No code was written. Read at devel `3cd93b615`; `inode_rpc.c` and `node_cache.c` are free, `write.c` is not (K403) and is not touched.

### 6.1 The change

`raft_dual_voter_conn` (inode_rpc.c:945-959) takes the first live dual voter in id order and calls `efs_client_conn_get(id)`, which returns only after the dial's whole bound (node_cache.c:883-1090). With the first voter hung, that is 5 s. The proposal: when that dial has been unanswered for `EFS_NODE_PROBE_MS` (1000 ms, node_cache.c:38, the interval `efs_client_conn_await_reply` already uses for a reply wait, :1232-1318), start one dial to the next live voter. The first dial keeps running to its own verdict: at 5 s it still marks the member down exactly as today (`whole`, :1023-1074). No constant changes.

The hedge races **connections, never requests.** Whichever dial returns a declared connection first is the one the caller then sends the request on (inode_rpc.c:4567, `efs_conn_send_msg`). The other dial's connection, if it ever answers, is released to its pool with nothing sent on it (`efs_client_conn_release`, as at inode_rpc.c:4633 for a used one). The request is therefore written to exactly one socket by the hedge.

Shape that keeps the first dial's verdict: the first `efs_client_conn_get` runs in a short helper thread (the pattern is `node_probe_run`, node_cache.c:799-831, with its `node_probe_inflight` and `node_probes_stop` join at shutdown, :833-846); the caller waits on a condition with a 1 s timeout, then dials the second voter on the caller's own thread (a live voter's declaration takes milliseconds) and takes the first conn ready. The helper is only needed when the pool has no ready connection (a pooled connection returns from `conn_get` at once, :893-955): the steady state, and K449's 3.5 ms second call, are untouched. The alternative with no thread (slice the declaration wait in 1 s polls on the caller's thread) cannot keep the first dial running while the request is sent on the second voter, so it would lose the 5 s mark and every later call would pay the extra 1 s; I rule it out.

Scope to decide: `raft_voter_conn_skip(shard)` (inode_rpc.c:853, via `raft_voter_conn` :923, the picker for single-shard calls such as the stat of a new name) was not read; K449's mount B first call was such a stat. The same helper would serve it.

### 6.2 When both answer: which wins, and why no mutation is submitted twice

- **Which wins:** the first dial to return a declared connection; a tie goes to the first voter in id order (the call tries it first, so it is the one already holding a result). Everything after the choice is today's code: the request, retries and the identity stay with the chosen member.
- **No second submission by the hedge:** the loser's connection carries no request (above). So there is no "both answer" for a mutation: only one voter receives it.
- **The retry path that can already send one identity to two members, which the hedge does not add to:** a lost reply or a refusal re-sends the same bytes to another voter (`target = 0; skip = nid`, inode_rpc.c:4571-4580, :4601-4613, :4661). That is covered by the existing identity and dedup:
  - **Identity:** an identified directory mutation (CREATE, UNLINK, LINK, RENAME_AT) carries an op-id suffix of client uuid, session epoch and sequence (`rpc_identified`, inode_rpc.c:101-111; the strings at :126-132; allocated by `opid_begin` :513, `opid_take_locked` :450). The retry copies the request once (`create_retry`, :4538-4546, :4548) and only refreshes the acknowledged-sequence field before each attempt (`opid_retry_ack`, :715-723); the identity itself is immutable (comment :710-714).
  - **Dedup at the member before the apply:** `host_opid_replay` (raft_host.c:21768-21802) probes the durable window (`efs_meta_apply_opid_probe`, include/efs/meta_apply.h:849), and for a transaction that has committed its dentry but not yet its receipt it checks the pending receipt key (:21776-21794); a hit answers the original reply and logs `opid-receipt: replay` (:21800).
  - **Dedup at the apply:** the create apply probes the same window again inside the apply (src/meta/meta_apply/create.c:179, with the receipt written in the same batch, :212, :361), so two copies that both pass the leader's check are applied once (README I16, src/meta/meta_apply/README.md:126).
  - **Resolve:** a lost-reply identified op that ran out of budget is re-sent under a fresh bound before the caller sees an error (`rpc_resolve_identified`, inode_rpc.c:1545-1580, :1591).
- **Not identified:** a type without an op-id suffix has no receipt; today it is already retried only where the code treats it as safe to repeat, and the hedge changes none of that because it sends nothing twice.

### 6.3 What the second dial costs

| Item | Cost | Where |
|---|---|---|
| Connections | one more TCP connection plus a declaration to the second voter, once, only when the first dial is still unanswered at 1 s; if it answers it is used and stays pooled, reaped idle after `EFS_CLIENT_CONN_IDLE_MS` 30 s | node_cache.c:151, :893-955 |
| Admission slots | one pool slot of the second voter (`conn_busy[idx][s]`, held for the dial; a pool is at most `pool_size()` slots, node_cache.c:81-89) and one of the first voter's for the helper's whole dial (as today: the caller held it) | node_cache.c:960-1100 |
| The first voter | still dialled to its verdict: the same one connection for at most 5 s, then marked down 30 s | node_cache.c:1021-1090 |
| The second voter's listener | one more accept. Under accept starvation (K106 accept-starved) that is one more connection into a starved queue: the hedge fires only on a dial already silent for 1 s, once per call | tests/test_k106_accept_starved.py |
| A caller that queues for a pool slot (`waited`) | does not take part in the first dial's mark (`whole` needs `!waited`, :1023); unchanged | |
| RDMA | the second dial pays the upgrade (`efs_rdma_client_upgrade`, node_cache.c:1042-1054) like any dial | |

### 6.4 tsan-relevant state the race touches

| State | Guard today | What the hedge adds |
|---|---|---|
| `g_client.conn[idx][s]`, `conn_busy`, `conn_dial_fd`, `conn_wait`, `node_mute`, `node_noaccept`, `node_down_until_ms`, `node_fail_streak` | `conn_lock[idx]`, per node, plus `conn_cv[idx]` | two threads now dial **different** nodes, so different locks; the first dial's verdict and the second's connection are never under one lock at once. Needs a check that no path takes `conn_lock[A]` then `conn_lock[B]` (the mark code `node_cut_slot_locked` holds one) |
| the handoff between helper and caller (the ready conn, which dial finished, a "caller already chose" flag) | new: one mutex and condition in a small struct, ordering: helper sets result and signals under it; the caller reads under it; a helper that finishes after the choice releases its conn itself | the one new race: a conn arriving after the choice must go back to the pool, not leak or be double-owned |
| `efs_client_rpc_deadline_ms`, `efs_net_deadline_ms`, `efs_wait` scope | thread-local | the helper has no deadline, so its `caller_bound` is false and it runs the whole 5 s and marks (what the design wants); the caller's deadline must not be copied into the helper |
| `op_silent[]`, `op_silent_n` | thread-local (node_cache.c:578-579) | a helper's mark lands in the helper's copy: lost for the caller; irrelevant to a metadata RPC (PUT-only) |
| `rpc_tl_*` (sent, lost, answer) | thread-local | untouched: the helper only dials |
| shutdown | `node_probes_stop` joins probe threads (:833-846) | the helper must be counted the same way, or unmount frees locks it uses |

### 6.5 The red-first cell

Cell A (red on devel, green with the change), on a private three-member cluster through the tests/k130_hung_member.py harness (by hand, ORCD/fstor007, TCP): SIGSTOP the member that `raft_dual_voter_conn` tries first; fresh mount on another member; one `mkdir` of a new name as the mount's first call. Expected: red = the call returns after 5.0-6.1 s (K449's figures); green = it returns within about 1.1-1.5 s (1 s plus one live dial); the first call's name exists exactly once; the members' logs show no `opid-receipt: replay` for it (the hedge never submitted twice); and the mount log still shows `node-dial-silent: node=<stopped> marked down` at 5 s (the first dial's verdict kept); the second call is milliseconds.

Cell B (both answer): stop the first voter for 1.2 s and resume it so both dials can answer; repeat the `mkdir`. Expected: it succeeds once, no EEXIST, one apply (`readdir` shows one entry), the loser's connection is back in its pool (a following call to that member does not dial), no `opid-receipt: replay` or exactly one only if the reply was lost (then `opid-receipt: replay` proves the existing dedup).

Cell C (tsan, deterministic): a unit harness slicing `efs_client_conn_get` and the hedge helper against a fake listener that accepts and never answers the declaration (the SIGSTOP kernel behaviour) and a live one; loop the choice 10,000 times with the second voter answering at random microsecond offsets around the 1 s point (shortened by a test hook like `efs_client_view_poll_ms`, node_cache.c:203) under `EFS_TEST_TSAN=1`; the handoff and the conn release are the entry to run.

### 6.6 What this does not change, and what I did not read

- The 5 s bound, `EFS_NODE_DOWN_MS`, the 2 s read bound, the 3 s start-up waits (section 2.3 is a separate change).
- Not read: `raft_voter_conn_skip` and its shard variant; the server's accept path and per-connection cost; how often the first dual voter in id order is a hung one in real clusters (K449 measured a stopped member 2).
- Nothing was run: no cell exists yet, and the numbers in 6.5 are the expectation from K449's figures plus the 1 s constant, not a measurement.

## 7. Ruling on sections 5 and 6 (fable, Dec 22)

Accepted as a design note, not as a go to build.

- Order: piece A first (one shared silent verdict per process). After it, the mount's own protocol check leaves the down mark, so the first call does not dial the silent member; B then helps only for a member that goes silent after the mount is up.
- After A: rerun K449's shape, then measure that remaining case (member stopped after the mount, first metadata call and first read). B is decided on that figure; no B code before.
- Scope if B is built: the wait is in `efs_client_conn_get`, not in the pickers. `raft_voter_conn_skip` (`inode_rpc.c:853-890`) and `raft_voter_conn_avoid` have the same shape as the dual picker, so B is one helper that both use.
- Conditions if B is built: never two `conn_lock` held at once, the helper thread counted at shutdown, cell C green under tsan before it lands.
- Section D: one diagnostic line in a private build names the thread that starts the 5 s dial, not merged. Read `efs_client_view_poll_ms` (`node_cache.c:203`) and what `efs_fuse/main.c` starts after the serving line first.

## 8. Design note: a member at its connection cap is busy, not down (K387, Dec 22)

Not built. `src/client/node_cache.c` only. Line numbers are devel `c84e018b8`.

**In POSIX terms.** A member at its connection cap accepts a new socket and closes it. Today four such dials mark it down for 30 s; with two members marked, `put_fragments()` counts fewer than two live ones and `fsync()` returns `EIO` on a healthy cluster. After the change the mark is not set; the call waits for a connection inside its own bound.

**The class.** A dial is *refused by a live member* when all hold: the TCP connect succeeded; `efs_conn_declare` returned `EFS_ERR_NET`; the dial was not cut and is not silent; and `recv(fd, MSG_PEEK | MSG_DONTWAIT)`, taken before the connection is destroyed, does not return `EAGAIN` (the peer ended the stream). `ECONNREFUSED`, a timeout (socket still open, `EAGAIN`) and a local failure are as today. A reply that is not a good hello (`EFS_ERR_PROTO`) is as today.

- `errno` is not read. `efs_recv_all` leaves it stale after a clean end of stream, and a reset's error is consumed by the failed `recv`, so from `node_cache.c` the two cannot be told apart. They count the same; the log line says "closed or reset". If the line must say which, it takes one assignment in `efs_recv_all` (`src/common/network.c`), outside the file named for this fix.

**What a refused dial does.** No streak count and no down mark. It sets `node_noaccept` (K106's state): a slot that holds a connection is preferred, so with a full pool a caller queues for a slot, as today.

**A mount that holds no connection to the member** (today: `free_slot = empty`, dial, and `NULL` back at once on refusal).

- The checkout does not return. It releases the slot and waits on `conn_cv` in the existing 50 ms slices until `admission_end` (the 5 s admission bound or the caller's earlier deadline).
- One waiter per `EFS_NODE_PROBE_MS` (1 s) dials, using `node_probe_after_ms` as the gate, and keeps the connection it gets. No new number, no new field. Without the gate, 12 mounts with 8 writers would offer a capped member more dials than its accept loop takes (10 ms sleep per refusal), and the backlog would turn refusals into timeouts, which are counted.
- A dial that ends in `ECONNREFUSED` or a timeout clears `node_noaccept`, so a member that died while full is counted and marked at today's pace, not one dial a second.
- At the bound the checkout returns `NULL`, uncounted, as the pool-full timeout does today.

**Two of three.** Never at once: a fragment gets no connection only after the whole checkout bound. Then `put_fragments()` behaves as for a full pool: the member is not marked, so it counts as live; with two of three acknowledged the write is recorded degraded and rebuilt; with fewer it retries on its own pauses (100, 200, 400 ms) and returns after the fourth attempt. `write.c` is not changed.

**A dead member.** A process that exits closes its sockets; at most one dial can see that as "refused by a live member", and the next gets `ECONNREFUSED` and counts. A stopped one stays in the silent path (K106, K449).

**Open for the ruling.**

1. Is the 5 s checkout bound "the budget's rule" for going to two of three, or must a refused member be waited for up to the operation's own no-progress budget?
2. A mount with no connection can lose every race for a free slot to mounts that hold 14 to 62 (wave 1402). The design gives it five or so tries per checkout, not a share. A share needs the member (a reserve or a queue in `efsd.c`): not in this change.
3. Not covered: a new mount's discovery and view reads dial once per address outside this pool, so a mount against full members still fails at start.

**Proofs.** Red first: cap 128, 12 mounts with 8 writers (`tests/k387_cap_cell.py`): no `fsync()` error, and no "marked down" line for a member that closed a connection in the last second; the stock cap is the control. Unit, in `tests/test_node_waiter_cut.py`: a peer that accepts then closes, and one that accepts then resets (no mark after more than four dials, checkout returns at its bound, one dial a second); a refused port marks after four, as today; a member that dies while the state is set is marked without the 1 s pacing.

**Not shown.** The hunter's traced build used RDMA to one member; the 1.1 s between the mark and `fsync()`'s return is not explained and this note does not address it.

### 8.1 Three checks from the source (devel `b72e27821`; read, not run)

**1. One full member, a mount with no connection to it: the design as written is too slow.** `put_fragments_parallel_once` takes the checkouts one after another and sends after them (`write.c:5389`); a missing fragment with two acknowledgements is resent once when the member is not marked (`write.c:6104-6110`). So a chunk waits 5 s twice, about 10 s, and holds its other two connections meanwhile. Today the four refusals mark the member in milliseconds and every chunk for 30 s goes two-of-three at no wait.

Amendment (the tech lead's proposal, fits the file): the first caller waits the full bound and sets `node_noaccept` to 2 ("a bound was spent"; no new field). While it is 2, a checkout with no held connection returns `NULL` at once and uncounted, except the one dial per `EFS_NODE_PROBE_MS`; a chunk then costs its first 5 s once per mount and nothing after. If another member is also in that state, the checkout waits the full bound, because returning at once would leave one acknowledgement. An answered hello sets it to 0, as today. The price is the same as today's mark: writes are degraded while the state holds.

**2. Yes, the pool flush can drop connections the mount cannot get back.** `efs_client_conn_invalidate_node` closes every idle connection to the member (`node_cache.c:1160-1177`). It runs before the resend (`write.c:6109`) and after a hard failure (`write.c:6199`), both for any member not marked down. `efs_client_conn_drop` does the same flush after one failed connection (`node_cache.c:1201-1221`; `write.c`'s reply path and `read.c` call it). The idle reap closes a connection unused for 30 s (`node_cache.c:151, 154-167`). After a plain refused checkout there is usually nothing idle to lose, but one failed send or reply on one connection closes the rest.

Amendment, `node_cache.c` only: while `node_noaccept` is set, the two flushes close only the connection that failed, and the reap leaves one. A restarted member's stale connections then fail one at a time and are dropped; its answered probe clears the state and the flush works as before.

**3. Two full members: no error before 30 s, by the sum; not run.** A mount holding no connection to either spends 5 s on each per attempt, gets the one healthy acknowledgement and `EFS_ERR_NO_QUORUM` (`write.c:5804-5805`), neither member marked, so `live` is 3.

- Outside a wait scope the PUT sets its own 30 s deadline (`write.c:6267-6268`), which also ends each checkout: attempt 1 ends at 10 s, attempt 2 at 20.1 s, attempt 3 is cut at 30 s and returns `EFS_ERR_BUSY`.
- In a wait scope: four attempts of 10 s plus pauses of 100, 200 and 400 ms (`write.c:6238-6246`), about 40.7 s; `own_wait_expired` is renewed by the one acknowledgement at about 10 s, so it does not end it sooner.

So the earliest error is at about 30 s, and it needs both checkouts to take their whole bound. An attempt whose checkouts return early would break the sum: under the amendment in 1 the second full member must therefore always wait.

### 8.2 Ruling (fable, Dec 22), as relayed by the tech lead

Accepted with the change of 8.1 item 1, all in `node_cache.c`:

- The 5 s checkout bound is waited once. While the state holds, a later checkout for that member returns at once and uncounted, and one probe a second goes on. Writes go to two of three meanwhile.
- With two members in that state every call waits, so `EIO` comes only at the 30 s budget.
- Visible: one log line when the state begins, one when it ends, and a count of the stripes written degraded for this reason.
- Release note: "A mount that cannot connect to a full member writes with reduced redundancy until it can."
- `network.c` is not changed; "closed or reset" in the log line is enough.

**The idle connections (tech lead, after 8.1; replaces the earlier hand-over to `write.c`).** All in `node_cache.c`: while the member is in the full state, `efs_client_conn_invalidate_node` and `efs_client_conn_drop` close only the failed connection, and the reap leaves the last one. A connection that is really dead still goes, because it fails its own use; once the state ends the old behaviour is back. `write.c` is not touched and nothing waits for K403. The cell measures connections held per member and mount before and after.

**Two full members can pass 30 s (for the K387 row).** Path: a PUT inside a wait scope with no thread deadline (`write()` and its flush, `efs_fuse/write.c:718, 1004`). `own_wait_expired` is `EFS_WAIT_B_MS` after the last progress (`progress.c`, `look`), here the one acknowledgement at about 10 s, so it expires at about 40 s; it is looked at only at the end of an attempt (`write.c:6227`). Attempt 3 ends at about 30.3 s and retries; attempt 4 ends at about 40.7 s and returns. So the call ends after the fourth attempt, about 30.7 s after its last progress, not at 30 s from its start. By reading, not run.

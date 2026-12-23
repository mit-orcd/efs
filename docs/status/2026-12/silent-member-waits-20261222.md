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

### 8.3 Red first (Dec 22, fstor007; branch `claude/k387-red`, no product code)

**Units, `tests/test_node_waiter_cut.py` at `1785bef31`** (`devel` `20a2aea8d` plus the units). Red there and again on the head with K449 (`b76a34859`): `dial_closed`, `dial_closed_two`, `dial_closed_ends` (a closed dial is counted against the member), `full_flush` (idle connections are closed). Only the first failing assert of each is shown red. They expect log lines `node-full:` and `node-full-ended:`. The count of degraded stripes has no unit, and the new cases are in no Makefile or sanitizer list yet. Green as before: `dial_refused`, `answers_dial`, `drop_one`, `dial_marks`.

**Mounted runs are not red on `devel`.**

```bash
python3 tests/k387_cap_cell.py cap128 1 OUTDIR      # K387_MOUNTS=12 K387_WRITERS=8, EFS_SERVER_MAX_CONNS 128 in a scratch tree
python3 tests/k387_one_full_cell.py warm            # and: cold; stock cap 4096, member 2 full; own driver, not k395_real_limit.py
```

| Run | Calls that failed | Slowest | Degraded lines |
|---|---|---|---|
| cap 128, two rounds (without K449) | none; 96 of 96 files exact | 1.0 s, 0.4 s | 130, 50 |
| stock cap, same load (control) | none | 0.6 s | 0 |
| one member full, mount started after (with K449) | none of 35,739 `fsync()` | 0.8 s | all 35,739 (unmount line) |
| one member full, mounted before, idle 35 s (with K449) | none of 5,191 `fsync()` | 0.2 s | 5,103 of 5,191 (unmount line) |

The cap 128 rounds logged 9 and 2 quorum lines and no error reached a caller. Connections held per mount and member at cap 128: most during the load 1 to 42, at the end 1 to 34; none fell to zero. The `fsync()` `EIO` after 30.5 s that the tech lead reports from K395's runs, with its client rule, is NOTRUN here.

**Did the condition hold?** Yes in both one-full arms: cold, member 2 logged its cap before the mount and cleared it only at the end; warm, it flapped for some seconds as the mount's idle connections were reaped and stayed set for the whole 60 s of writing. The degraded lines are capped at 100 a second; the counts above are the unmount line's.

**What a full member did with a dial.** While writing, closed: the mount's declarations failed 10 ms apart. At the cold mount one went unanswered for the whole 3 s, so K449's check marked member 2 as silent. The likely cause is the listen backlog behind the test's own fill (the member closes at most 100 over-cap dials a second, `efsd.c`); not shown. If a full member can leave a dial unanswered, the class of section 8 and the `dial_closed*` units do not cover it.

**Unexplained.** Warm `fsync()` median 69 ms against 5 ms cold, both writing two of three.

Builds: the cap rounds at `a8cc9c1ef`, the one-full arms at `3a26ad088` (cold) and `68d86e880` (warm). x86, gcc, private libfuse 3.18.3, members on 127.0.0.1, `EFS_TRANSPORT` not set (the warm mount logged RDMA up on `mlx5_0`), stores under `/data1/efs/runs/k387`.

### 8.4 Ruling on the source answers (fable, Dec 22), as relayed by the tech lead

A marked member may stay out of reads for now. The fix must keep: (1) the mark ends by itself (its down-until time) or at the member's next answer; (2) a read short of two fragments always probes a marked member before it fails.

**(2) does not hold today for a member marked mute** (which the mount's own check does since K449): `efs_client_node_reprobe` (`node_cache.c:802`) only starts the background probe and returns 0. The base read then pauses and retries (`read.c:726-734`); the packed and published-span paths (`read.c:529-545`, and the span reprobe before `packed_short`) fail at once. Red unit: `python3 tests/test_node_probe_exchange.py short_read` (run on the Mac, Python 3.9.6); the default run stays green. Constraint for the fix: the same file holds that a caller does not wait on a mute member, so only the short read should wait, at most one checkout bound, when it is about to fail anyway.

### 8.5 Mounted runs after the ruling (Dec 22, fstor007)

**Two members full: red** (`tests/k387_one_full_cell.py two` and `two-free` at `b33e630e5`; client `devel` `20a2aea8d` with K449, stock cap 4096, mount started 15 s after the fill and holding a connection to member 1 only). Expected for `two`: `EIO` from `fsync()` after 29 to 45 s. For `two-free`, member 3 freed at +10 s: 0. Seen, two runs of each: all four `fsync()` calls `EIO` after 0.15 to 0.80 s, logged `only 1/3 peers live`. The first run of these arms is not counted: an idle mount still held a connection to each full member.

**The unanswered dial is the member's listen queue, filled by the test.** `cold` arm, member 2's `ss -ltn` during the mount and the host's `/proc/net/netstat`:

| Mount after the fill | Waiting (backlog 512) | Marked silent at mount | ListenOverflows / ListenDrops |
|---|---|---|---|
| at once, 3 runs | 349 to 351 | 3 of 3 | +0 / +0 |
| 15 s later, 2 runs | 0 | 0 of 2 | +0 / +0 |

The member takes over-cap dials off the queue at about 100 a second (`efsd.c`), so 350 waiting dials outlast the mount's 3 s bound. No counter rose.

**Cap 128 with K395's driver** (`tests/k395_real_limit.py` at `211f41774`, arm `cap`; members and rule client from `/data1/efs/src/622137b38-k395r-rule2`; control client: `devel` with K449). Three runs without and two with `K395_REFILL=1`:

| Client | Runs with a failed call | What failed |
|---|---|---|
| K395 rule | 3 of 5 | 6 `fsync()` `EIO` in each, about 31 s |
| `devel` control | 3 of 5 | `open()` `EIO` after 17 to 88 s (7 calls); 1 `fsync()` `EIO` at 30.6 s |
| K395 rule `0620580b5`, plain build of members and client | 2 of 3 | 6 `fsync()` `EIO` in each, 30.5 to 30.9 s |

So `devel` is not clean under this shape either, and its failure is mostly at `open()`. At cap 4096 the same driver passed three times on the plain rule build.

## 9. Design: a put or a read waits for a member that is only busy or silent (Dec 22, no product code)

Line numbers are `devel` `d671dc4ee`.

**To rule first.**
1. *Two members halted (`SIGSTOP`), or powered off after being marked silent.* This client cannot tell them from a member that will answer, so as designed a put then ends at the budget, later than today (no measured time for a put today). That conflicts with "two members truly gone ends at the same time as today" unless "gone" means refused. The alternative is to wait one check's verdict only, which keeps today's end within one probe bound.
2. *The read's verdict.* The probe keeps asking a silent member (K106), so "while its check is still running" lasts the whole budget. The narrow reading is the running check's next verdict: an answer and the read goes on, silence and it fails as today. I propose the narrow one.

**Three states, asked of `node_cache.c`.** *Answering*. *Waitable*: its dials are accepted and closed (full), or it is marked silent and nothing has refused since. *Gone*: a dial or probe got `ECONNREFUSED`, or a connect timed out on a member never seen silent. New: one per-member bit, "refused since the mark", set by a refused dial or probe and cleared by any answer (`node_mute` keeps its meaning).

**Part A, full members.** Section 8 as ruled, in `node_cache.c`: a full member is not marked down, so `write.c:6230-6233` counts it live and the fail-fast block is not reached. **That alone does not give the budget.** A checkout that returns no connection sets `failed[]=1` (`write.c`, `put_fragments_parallel_once`), two such give `NO_QUORUM` (`:5831`), and the put counts it (`++hard_attempts`, `:6219`; four attempts, `:6254`). With a 5 s checkout bound the fourth can come before 30 s, and at once if a later checkout does not wait. So a put short of two acknowledgements must also call the helper of part B **before `:6219`**, and not count the attempt when it returns 1. A full member is waitable. That is a `write.c` change.

**Part B, one helper for silent and full members, used by put and read.**
`int efs_client_nodes_wait_answer(const efs_node_id_t *nodes, int n, struct efs_wait *w)` in `node_cache.c`: while a named member is waitable, it waits on that member's `conn_cv` as the checkout does (`node_cache.c:962`), starting its probe when none runs (`efs_client_node_is_down`, at most one per `EFS_NODE_PROBE_MS`). Returns 1 when one answers (and clears this put's `efs_client_op_silent` mark for it), 0 when none is waitable or the time of `efs_wait_until(w, NULL)` has passed, the test `own_wait_expired` makes (`write.c:2191`).

- **Ends the wait early:** an answered probe or any reply (the mark clears, `conn_cv` is broadcast); the member is killed (next probe refused, so it is gone, within a probe period); the caller gets `SIGKILL` (the loop tests `efs_wait_cancelled()`, and the put returns `EFS_ERR_BUSY` as `report_retry_pause` does, `write.c:3309-3318`).
- **Progress:** only a fragment acknowledged for this put (`own`, K171) or the read's own events. An answered declaration is not progress, so a flapping member cannot renew the budget. No new constant: the budget is that of `w`; a call with neither scope nor deadline gets `EFS_IO_TIMEOUT_MS`, as `write.c:6295` does.
- **A member really down:** refused at once, gone, not waited for.
- **Two members refused (killed):** neither is waitable, the helper returns 0 at once, and today's path runs unchanged (one forced reprobe, then `NO_QUORUM`): same errno, same time.
- **Halted or vanished members:** see ruling 1.

**Where.**
- Put (`write.c`): the call before `:6219`, and in the `live < 2` block `:6234-6252` (which holds the forced reprobe at `:6242`). K459 holds `:6237`, so this lands after K459.
- Not mine: `write.c`, `read.c` and the prototype in `client_internal.h`. I need them given to me, or their owner adds the calls.
- Read (K449 row, queued behind K424's test): `read_reprobe_down` (`read.c:468-476`) calls the helper when the read is short of two fragments; its callers at `:726` and `:1301`, and the packed path at `:529-545`, which calls `efs_client_node_reprobe` itself. A read that has two fragments never waits.

**Proofs.** Red now: `two`, `two-free` (part A with its `write.c` call), `test_node_probe_exchange.py short_read` (part B; red on the Mac and on fstor007, Python 3.9). To write: two members stopped, then continued before 30 s, `fsync()` returns 0; two killed, `EIO` in today's time (green now, must stay); one killed while the put waits, `EIO` within seconds of the kill; the writer killed while it waits, it exits at once. Existing cases that pin two members down: `test_k35_fsync_degraded.py` case 5 (`EIO`, then OK after they return) and `test_k397_fsync_budget.py` `two_starved`; both run before landing.

**Open.** The devel `open()` `EIO` at cap 128 (8.5) is a metadata call; this design does not touch it.

### 9.1 Cap 128, `devel` control: which budget ended each failed call (mount logs of the runs in 8.5)

Line numbers are of the build (`claude/k387-red`: `devel` `20a2aea8d` with K449). Kept runs on fstor007, `/data1/efs/runs/k387`: `c-hykiug49` (p1), `c-gd_9vq9n` (f1), `c-53v_to0w` (f2).

| Calls | Ended by | Member answered in the 30 s before? |
|---|---|---|
| 6 `open()` (p1 1, f2 5) | **A fixed number of tries**: 16 for a lookup with no deadline, `inode_rpc.c:1296`, `reason=attempt-cap`, after 16.0 to 18.5 s, `last_status=5` (BUSY) | Yes: the last answer was BUSY |
| 1 `open()` (f1, 34.8 s) | **The create's own 30 s deadline**, `namespace.c:127`: one reply wait on member 2 took it all (`reason=deadline`, then `recv rc=-6 nid=2`), then the abandon sealed the create in 4.3 s | None logged for this mount from 21:18:58.1 to 21:19:27.7 |
| 1 `fsync()` (f2, 30.6 s) | The `put` returned BUSY after 30 583 ms. **The exact line is not recorded**: no attempt line was printed. 30 s without progress fits (`write.c:6185`; admission `put_ticket_owner.c:606`, which also has a 50-try cap) | Yes: a BUSY lookup reply at 21:20:28.5, inside the call (21:20:12.5 to 21:20:43.1) |

The 17 to 88 s of f2's opens are five lookups in one directory, one behind another, each 16 to 18.5 s of its own.

**None is the two-full defect**: none of the three mount logs has `peers live`, a `put_fragments` attempt or a pool checkout time-out. The lookups are a try count running out against a group that keeps answering BUSY; why it is BUSY for 16 s with member 2 at its cap is not examined. The `fsync()` and the create are time budgets.

Also in f2's log, not in the driver's list of failed calls: two `flush` replies (`close()`) failing after 30.0 and 30.6 s on the same inode, the first `append-wait-timeout` (no progress on the append lock).

### 9.2 Ruling-pending answers and the units (Dec 22, no product code)

The tech lead's answers, subject to fable: "gone" means refused (halted and powered-off members are waited for until the budget ends); `read()` waits for the running check's next verdict only. `write.c` is mine for this after K459 lands, when the lead says; `read.c` and the prototype after the ruling, announced first.

**Contract of the helper**, needed by the killed-writer case: `efs_client_nodes_wait_answer` returns 1 when a member answered, 0 when none is left to wait for or the budget ran out, and `EFS_ERR_BUSY` when the caller was killed; the put returns that at once.

| Unit | Red today because | Level |
|---|---|---|
| `test_put_retry_budget.py two_stopped` (scope, and deadline only): continued at 20 s, the put returns 0 | `NO_QUORUM` after 10 ms | put loop, stepped clock, helper stubbed |
| `two_stopped_flapping`: seven answers before the stripe completes, none counted | same | same |
| `one_killed`: the last member waited for is killed at 5 s, `NO_QUORUM` (`EIO`) within 1.1 s; one of two halted killed, it still waits for the other | same | same |
| `writer_killed`: killed at 5 s, `BUSY` at once, no further attempt | same | same |
| default run: two refused members, `NO_QUORUM`, two attempts, one forced reprobe, no wait | **green today; must stay** | same |
| `test_node_probe_exchange.py wait_answer`: a silent member that answers gives 1; one that then refuses gives 0 within two probe periods | the function does not exist; a stand-in returns 0 | helper |
| `test_node_probe_exchange.py short_read` | see 8.4 | read |

The put units prove what `write.c` does with the stub's answers, not the helper. With a throwaway `write.c` change calling the helper before `++hard_attempts` (not committed) all four put scenarios pass, so the cases are satisfiable. "Killed while waiting" for the helper itself is not yet a unit.

### 9.3 Ruling (fable, Dec 22, as relayed): go, both points as answered. What it asks to have on the page

**Why a connect timeout after the mark does not count as gone.** A member whose listen queue overflows drops the SYN, so a client sees a connect that times out: the same thing a powered-off or halted host shows. That member is the one at its connection cap, which must be waited for. Only `ECONNREFUSED` says the process is not there, so only a refusal ends the wait early.

**No latch.** A put that ended at the budget on two silent members leaves no verdict behind: the next call waits a full budget again. Line for the row: *after `EIO` from `fsync()` with two members silent, each later call waits the whole no-progress budget again before its own `EIO`.*

**Locks while the helper waits** (`efs_client_nodes_wait_answer`, `node_cache.c`). It waits in `pthread_cond_timedwait` on one member's `conn_cv`, holding that member's `conn_lock` only, which the wait releases. The probe thread (`node_probe_run`, `node_exchange`) takes `conn_lock` of its own member and no other client lock, so it needs nothing the waiting call holds (a put ticket, a range or inode lock) to record a verdict and broadcast. The wait is in 50 ms slices, as the pool checkout's is: they cover the other members' verdicts, and a `signal` meant for a checkout waiter that this wait takes.

**With the put part** (not in the first commit, because it is not true until the put waits): the user guide's member-loss part gets *"With two of three members halted, each `fsync()` returns `EIO` after the no-progress budget."*

**First commit** (helper and K449's read part): `short_read` and `wait_answer` green; 31 harnesses that compile the two files and all Makefile cases of `test_node_waiter_cut.py` pass on node9900; `test_node_probe_exchange.py` now takes the sanitizer flags and its three cases are clean under TSan; `tsan-check` entries `k387_checkout_order` and the eleven `waiter_cut_*` pass (12 of 12, node9900). A read's wait ends at the probe's next verdict, so it adds at most one exchange bound.

### 9.4 The connection-cap state, as built (section 8; units only so far)

- A dial that connects and is closed or reset before a reply byte sets `node_noaccept` to 2 (no count, no down mark) and logs `node-full:`. The 5 s checkout bound, waited once without a shorter caller deadline, sets 3; then a checkout returns at once unless a second member is in the state.
- With no connection held, one dial per second; with one held, the background probe, so the state ends in both.
- An answered hello ends the state; so does a refused, unconnected or silent one (not a member at its cap). Each logs `node-full-ended:`.
- The invalidate and drop flushes close only the failed connection; the reap leaves one.
- The wait helper does not watch members at their connection cap: the checkout itself waits for them, and dials once a second.
- **Not built:** the count of stripes written degraded for this reason (it needs `write.c`; with the put part).
- **One member at its connection cap and one gone:** ruled in 9.5; not built.
- **Units** (`tests/test_node_waiter_cut.py` `dial_closed*`, `full_flush`; node9900, plain and `tsan-check`): pass. ASan: NOTRUN there (no runtime); these entries are in the TSan list only.
- **Not run:** the mounted cells of 8.3 and 8.5 against this build.

### 9.5 Ruling (fable, Dec 22), as relayed: one member at its connection cap and one gone (put part; not built)

- `fsync()` waits for the member at its cap until the no-progress budget ends, then returns `EIO`, as for two silent members (9.3).
- Progress is a fragment of this call stored, nothing else. A dead member's reconnect attempts do not renew the budget, and neither does a connection that is granted and closed again without a byte.
- Owed with the put part: a unit that holds both sides (the granted-and-closed connection does not extend the wait; a stored fragment does), red on devel, and a case of the mounted run. The wait helper must then also wait for a member at its cap.


### 9.6 Mounted cells with the connection-cap state (Dec 22, fstor007, `f4ac80b81`)

x86, private libfuse 3.18.3, three members as daemons on one host, stores under `/data1/efs/runs/k387`, mounts under `/data1/efs/mounts/k387`, built with `make all tests/faults/efsd`.

`python3 tests/k387_one_full_cell.py warm|cold|two|two-free` (stock cap 4096; "at its cap" is filled by the cell):

| Arm | Result |
|---|---|
| warm: member 2 at its cap | 43,216 `fsync()`, none failed; no degraded acknowledgement (the mount held connections) |
| cold: the same, mount started after | 39,896 `fsync()`, none failed, slowest 5.0 s (the bound, waited once); 5,756 degraded lines |
| two members at their cap | four `fsync()` `EIO` after 40.7 to 40.8 s (the cell's window is 29 to 45 s) |
| two-free: member 3 freed at +10 s | four `fsync()` returned 0 at 12.6 s |

Mount logs: one `node-full:` line per member per mount, `node-full-ended:` when the cell frees the member, no member marked down by a closed dial.

**Cap 128 is slower than devel.** `K387_MOUNTS=12 K387_WRITERS=8 python3 tests/k387_cap_cell.py cap128 ROUND OUTDIR`, `EFS_SERVER_MAX_CONNS` 128 in a scratch copy of each tree; rounds 3 to 5 alternate devel `1bd02c242` and this branch (which also carries the K449 read part).

| Build | Rounds | Failed calls | Slowest call per round (s) | Slowest `open()` (s) |
|---|---|---|---|---|
| this branch | 1 to 5 | none | 14.0, 14.1, 0.1, 1.0, 8.0 | 0.05, 5.0, 0.07, 0.08, 8.0 |
| devel | 3 to 5 | none | 1.0, 0.8, 0.5 | 0.08, 0.06, 0.14 |

The stock cap on this branch (one round, same load): none failed, slowest 0.6 s. Likely cause, by reading and not traced: a checkout with no held connection now waits up to the 5 s bound for a member at its cap, and with several members at their cap every such call waits, where devel returned at once and went on with another member or two fragments. Metadata calls use the same checkout, so `open()` waits too.

### 9.7 `devel` alone: lost mount, pool connections, pool size, member cap (K387, Dec 22-23)

Source `1bd02c242`, no product change, node9901 (one host, three members and every mount), `gcc -O3`, RDMA on `mlx5_0`. "Cap" is `EFS_SERVER_MAX_CONNS`, changed in a scratch copy where named; the default is 4096. "Pool" is the client's `conn_pool_size`, connections per mount and member, 64 in the source.

**A mount that lost all three members comes back without a remount** (cap 128, `tests/k387_lost_mount.py`, 12 mounts of 8 writers, lost = 8 of 8 `fsync()` `EIO`). Every 5 s, `write()`+`fsync()` of a new file, `read()` of an old one and `stat()`: all succeeded from the first probe, about 10 s after the loss (not measured finer): with the other mounts closed, 120 of 120 probes of each over 10 min in one run and 12 of 12 over 1 min in another; with them still writing, 120 of 120 over 10 min. Member-port sockets fell back once mounts closed (loaded run, ESTAB per member: 132/122/141 at the loss, 23/27/21 with every mount closed; the idle run: 110/71/101, then 9/14/19).

Both mounts the cell picked as lost had their first closed dial in their first second (a new mount holds few or no connections to the full member). Warm mounts fail too: in the loaded run, two mounts 35 s and 14 s old at their first closed dial then failed fast (`scripts/evidence/k387/warm.py STORE...` reads the times from the kept logs).

**What the connections are.** One pool per mount and member serves data PUT and GET and every metadata RPC; no delegation or side connection stays open. Peak busy slots, counted in a private build: one mount with 8 writers reaches 64 of 64 on each member when writing (at that moment one member's slots were all metadata, one's all PUT, one half each), 13 to 36 when reading. Each slot is held for one RPC and a PUT holds three.

**A smaller pool is not the fix.** Cap 4096, `python3 tests/k387_pool_rates.py ROUND OUTDIR MOUNTS WRITERS MB` (shapes `12 8 128`, `1 8 1024`, `1 32 256`), one build per pool size, five rounds (3 to 7) with the pool order rotated, 45 of 45 runs rc 0, no earlier process left before each. Rounds 1 and 2 are not used: processes of an earlier run of mine were still there. Slot waits come from a counter in a private build (`python3 scripts/evidence/k387/poolwait.py` in a scratch copy of the tree; pool size by replacing `conn_pool_size = 64;` in `src/client/node_cache.c`; the peak-slot count above is `scripts/evidence/k387/pooldiag.py` and `scripts/evidence/k387/poolsum.py`; time from first finding no free slot to getting one, by caller; data is `put_fragments*`, `get_pair*`, `get_fragment*`, the rest metadata). Medians of five:

| Shape, pool | Write / read MiB/s | Slowest `fsync()` (s) | Data: % of checkouts queued, median wait (ms) | Metadata: same |
|---|---|---|---|---|
| 12 mounts x 8, 16 | 778 / 7540 | 8.5 | 33, 11 | 39, 19 |
| 32 | 775 / 7064 | 7.4 | 18, 15 | 48, 18 |
| 64 | 723 / 7054 | 11.3 | 2.4, 2.0 | 6.9, 2.7 |
| 1 mount x 8, 16 | 540 / 4167 | 0.40 | 31, 1.6 | 41, 1.4 |
| 32 | 553 / 4316 | 0.42 | 21, 1.5 | 28, 1.4 |
| 64 | 559 / 4320 | 0.45 | 0.5, 0.2 | 3.0, 0.2 |
| 1 mount x 32, 16 | 513 / 3988 | 0.53 | 38, 0.6 | 53, 1.1 |
| 32 | 547 / 4584 | 0.61 | 16, 0.5 | 28, 1.0 |
| 64 | 549 / 4526 | 0.58 | 0.6, 0.3 | 12, 0.4 |

The 12-mount write and `fsync()` ranges overlap between pool sizes. The longest metadata wait reaches 400 to 600 ms at every size. One checkout was refused at its bound (pool 16, 12 mounts); no call failed.

**Member cap 128 against 1,024**, `K387_MOUNTS=12 K387_WRITERS=8 python3 tests/k387_cap_cell.py stock ROUND OUTDIR`, five alternating rounds: at 128, `fsync()` `EIO` 6, 0, 5, 7, 4 (round 2: 3 mounts refused; round 3: also 1); at 1,024 no failed call and no refused mount. The host's `nofile` hard limit is 524288 and `efsd` raises its soft limit to it; a member's descriptor, thread and RDMA memory use was not measured. The cap is a compile constant: an operator has no setting for it.

**Trace lines of `claude/k387-mark-trace` (`08e8e29e80e8`)** printed on a real mount (cap 128, `EFS_DCACHE_TRACE=1`): 14 `node-mark:` lines, member 1 only, 8 `down=1` and 6 clears. No `mute=` line, as the mark was never set.

## 10. Design: a call waits for a member at its connection cap only when no other member can serve it (Dec 23, not built)

The rule under which part A (`f4ac80b81`) was sent back: under 12 mounts of 8 writers `open()` took 8.0 s against 0.14 s, because the checkout waited for the full member although another could have answered. Sections 8 and 9 do not state it. It replaces 8.1 item 1 ("the first caller waits the full bound") and the states 2 and 3 of 9.4. Source lines are `coord/land12` `afccb6613`.

### 10.1 Two checkouts (`node_cache.c`)

A member is **full** while a dial to it was closed or reset before a reply byte (section 8; refused, unconnected or silent ends it, so does an answered hello). Never a down mark, never a count.

- `efs_client_conn_get(node)`: today's. It waits, inside 5 s and the caller's deadline, for a full member too. Only a call with no other member uses it.
- A second checkout that does not wait for a full member: a held idle connection, else `NULL` at once, uncounted. A pool that is merely busy on a member that is not full is waited for as today.
- One dial a second to a full member goes on (the probe), so the state ends.

`NULL` for a full member never runs `efs_client_conn_invalidate_node`.

### 10.2 Per call: who else can serve

A member that is not the leader forwards metadata reads (`host_fwd_*`) and commands (`host_remote_cmd`) to the leader over member-to-member connections (`raft_host.c`), so any voter of the group can take them.

| Call | Another member? | Nobody else: waits where | Where the choice falls |
|---|---|---|---|
| Metadata by shard or group: `rpc_send_recv_shard_once`, `rpc_send_recv_dual_once`, `getattr_send`, `getchunks_fileid`, writer and lane views, `put-ticket`, `degraded-mark`, delegation query, session commands | Yes: every voter | Every voter full: in the voter walk, on the leader's checkout, inside the RPC's own deadline | `inode_rpc.c` `raft_voter_conn_skip` (853-889), `raft_voter_conn_avoid` (894-920), `raft_dual_voter_conn` (936-960): all voters without waiting, then the waiting checkout; `rpc_primary_conn` (731) never waits |
| The same after a `NOT_PRIMARY` answer that named a member (`target`), or a cached read route | Yes if it is a hint: ask another voter, which forwards | **Must reach the leader:** the session policy query and the expiry switch are refused, not forwarded (`raft_host.c:7323`). They wait for the named member | `inode_rpc.c` 980, 1304, 1311, 3347, 3466, 3785, 4561; `session_revoke_submit` (5303) |
| Report receipt query | Yes: it asks member by member and skips one that does not answer | Never waits | `inode_rpc.c:4893` |
| `COMMIT` of data a member acknowledged | Not for that copy; the stripe's other two can prove it | Waits for the full member only if a stripe has fewer than two proofs | `data_commit.c` 325 (`commit_one`), 443 (`prove_rpc`) |
| `read()`: a fragment fetch | Yes while two other fragments answer | Short of two: the wait helper, then the checkout | `read.c` `get_pair_start` (171), `get_fragment_run` (931), `packed_fetch_run` (347); the helper calls at 476 and 545 |
| `write()`/`fsync()`: a PUT | Yes while two of the three can be stored (with more than three members, a spare) | Fewer than two connections: waits for the missing ones inside the put's no-progress budget, before `++hard_attempts` | `write.c:5479` (checkouts), 6282, 6297 |
| View round, `statfs` usage, feature poll, probes | They ask each member, or any | Never wait | `node_cache.c` `view_round`, `namespace.c:443`, `support.c:247` |

With one of three members full, a `write()` is then stored on two at once and recorded degraded (the release note of 8.2 stands).

**Not shown.** A forward that needs a new member-to-member connection to a full leader is refused like any dial (`efsd.c:1716` counts members against the cap); the existing connections serve, and a starved leader hands leadership over. Not examined. The receipt query's and the delegation calls' rows are by reading.

### 10.3 What K449 and K459 changed in section 9

- **K449 (in `coord/land12`):** part B is built for silent members: `efs_client_nodes_wait_answer` (`node_cache.c:1380`), the refusal bit, probe verdicts, and both `read()` calls (`read.c` 476, 545). It does not watch full members; that is left, as 9.4 and 9.5 say. The mount's own check marks a silent member, and the view read skips it.
- **K459:** its `write.c` changes do not touch the put retry loop; "K459 holds `:6237`" no longer holds. The lines of section 9 moved: `++hard_attempts` is 6282, the `live < 2` block 6297-6305.
- **Left for part 1** (`node_cache.c`): the full state, the second checkout, the helper waiting for a full member. **Part 2** (`write.c`): the put row above. The metadata, commit and read rows are in `inode_rpc.c`, `data_commit.c`, `read.c`, which section 9 did not name.

### 10.4 Gate

The shape that showed the slowdown: 12 mounts x 8 writers, default cap and cap 128, alternating with the base, five rounds: slowest `open()`, `stat()`, `fsync()` per round, failed calls, refused mounts.

### 10.5 Ruled and built (Dec 23; stands above 10.1 and 10.2 where they differ)

- One checkout. `efs_client_conn_get` never waits for a member at its cap: a free held connection, else it queues for a busy held one as for a busy pool, else (none held) `NULL` at once, uncounted, no mark. No second checkout.
- One dial a second per member and mount while it stays full, by the background probe, shared by all callers. A dial that gets through, or a refused or silent one, ends the state.
- A full member is unusable only while this mount holds no connection to it (`node_full_unheld_locked`, asked by the checkout, the PUT and the helper). Through a held one it takes fragments and answers reads, so neither a `write()` nor a `read()` waits for it (`two_full_held`, `dial_closed_helper_held`). Only a caller short of two usable members waits, in `efs_client_nodes_wait_answer`, which looks again in each round; the PUT does so (`write.c`) before it counts an attempt.
- Held connections are kept for a full member only (not for a silent one). A dead one is removed where it is found: the failed one by its user (`efs_client_conn_drop`), an idle one by the peer check at its next checkout.
- The voter walk in `inode_rpc.c` passes over a full voter because the checkout returns at once (`tests/test_k387_voter_walk.py`, which stubs the checkout). `read.c` (K473) and `data_commit.c` (D166) are unchanged. The calls with no retry loop of their own are in 10.6.
- Units: `test_node_waiter_cut.py dial_closed*` and `full_flush` (64 waiting callers: `dial_closed_wait`), red on `afccb6613`'s `node_cache.c`.

Owed, not shown: the metadata retry when the named target or every voter is full (16 tries, one walk per period); whether `APPEND` must reach the leader; a packed `read()` short of two, which retries at once without the helper (`read.c`, its `recovered` flag); what a new mount dials in its first second; degraded stripes and dials per second beside the base; the free-slot preference (its own commit); the live cells (K106, K109, one member killed) and the 10.4 gate.

### 10.6 Calls with no retry loop, and callers killed at a member at its cap (Dec 23)

For a caller:

- One dial closed by a member no longer fails `readdir()` or a replay's writer view: the call asks again with the metadata retry's pause while a voter is at its cap (first success after 1550 ms in the unit; the base reaches a member on its second call).
- With every voter full for good, `readdir()` costs up to 9.55 s of pauses and then fails, where it failed at once before. A `create` or `unlink` in the same directory on that mount can wait behind it (kernel rule on the directory lock, not measured).
- A background report's replay has no deadline, so with every voter full N inodes can pay 9.55 s each, one after another. A caller that waits brings its own deadline. No code for this: if a cell at the cap shows a background report longer than 60 s, one pause count for the replay round is the next step.
- One call pauses at most 15 times in all (`test_k387_oneshot.py`; before that a connection got and lost started the count again: writer view 38 s). A hinted member at its cap is left at once for the other voters.
- `publication`, `lane_writer_view` and `lane_bootstrap` take the same path and have no caller in `src`.

One member at its cap for 160 s under 6 writers, mounted after it was full (`tests/k387_one_full_cell.py cold`, `K387_WATCH=160`, `96d5bb4eee1d`): with a 4 GiB quota the calls failed `ENOSPC` after 65,536 successful `fsync()` of 64 KiB, which is the quota to the byte; with `K387_QUOTA=64G` on node9900, 88,478 `fsync()`, none failed, longest 0.1 s.

Callers killed (`tests/k387_one_full_cell.py kill`, `K387_QUOTA=64G K387_WATCH=60`; node9900, private 3-member cluster, RDMA, member 1 held at its cap by a filler that takes every freed slot; both metadata leaders are placed on it first, and it hands both to member 2 when it reaches the cap (`accept-starved: leadership handed`); 64 callers on mount `mv` `kill -9` every 0.2 s; writers on `mv`, `m2`, `m3`). No call failed in any arm; `m2` and `m3` stayed at or under 0.2 s. Slowest call of the writers on `mv`, one value per run:

| tree | slowest call on `mv` |
|---|---|
| K465 base `bcc9af9e74f7` | 0.1 s |
| K387 `f7fad37dded4` | 0.1 s |
| K465 `4536fff89fca` | 4.0, 3.7 s |
| `f7fad37dded4` + K465 | 20.4, 64.6, 64.7 s |
| `96d5bb4eee1d` (no pauses) + K465 | 20.8 s |
| `797797040f62` + K465 | 15.2 s |

Counted on `mv` in two more runs of `74cde39f8e70` + K465 (private counters, not committed; 20.4 and 65.8 s): during the stall the mount holds one busy connection to member 1, every other call queues for it (`checkout deadline reached`), and the once-a-second probe loses. Of 17 destroyed connections to member 1 in the second run, 2 went at unmount, 1 by `efs_client_conn_given_up()`, none by `efs_client_conn_drop()`, and 14 at release marked `CONN_WAIT_CUT`; by source that mark is K465's kill check in `efs_client_conn_await_reply()`. No member was marked down. The repair is K465's.

K465's repaired head `1b3214e8867e`, three alternating rounds (same cell and host; rounds 1/2/3):

| tree | slowest `open()` on `mv` | degraded acknowledgements on `mv` | longest killed batch to exit |
|---|---|---|---|
| base `bcc9af9e74f7` | 0.1 / 0.5 / 0.2 s | 0 / 0 / 0 | 0.0 / 0.2 / 0.1 s |
| K465 `1b3214e8867e` | 4.0 / 3.9 / 2.8 s | 3691 / 3232 / 2795 | 4.0 / 3.9 / 2.6 s |
| K465 + K387 `2507b7337900` | 21.3 / 2.5 / 21.6 s | 2114 / 5505 / 1 | 21.3 / 2.5 / 16.4 s |

What holds the one connection (merged tree, private print per checkout, not committed): in a 21.0 s `open()`, 23 of the 29 checkouts that ended were the delegation watcher's `DELEGATION_NEXT`, 900 ms each, 20.7 s in all; a median of 3 callers waited. Member 1 was a follower then.

A fresh mount with no kills on K387 alone (`tests/k387_one_full_cell.py one`) did not reach the state of one held connection to a full leader: the leadership moves away at the cap, and the mount marked member 1 down at mount (`did not answer the declaration`) in the second try or held none to it in the first. Its `open()` and `read()` were milliseconds (8 readers) in that state, which says nothing about the asked one.

Not run: three alternating rounds, a stopped member during the kills, real dialers instead of the filler, ASan and the full TSan list on this head.

K465 head `6c2f89c3d1cc` (one non-waiting look for the reply before the cut), same cell, three alternating rounds on fstor007, all RDMA, load 11 to 67 (rounds 1/2/3; private counters on `mv`, not committed). The base arm's `open()` was 0.1 s with no degraded acknowledgement in every round.

| | K465 alone | K465 + K387 |
|---|---|---|
| slowest surviving `open()` | 3.8 / 3.8 / 3.8 s | 72.1 / 36.0 / 2.4 s |
| degraded acknowledgements at unmount | 3180 / 3572 / 3497 | 4 / 1480 / 6426 |
| marks on them | `1:DA` | `1:A`, never `D` |
| connections closed after a kill (of them: reply arrived just after the look) | 60/29/59 (51/26/46) | 16/12/26 (14/11/17) |
| dials to member 1 (failed) | 188/121/183 (109/70/110) | 24/14/37 (0/0/2) |
| connections set up on `mv` (base: 48/43/48) | 646/587/634 | 60/244/639 |

- K465 alone marks member 1 down through the failed-dial count in `efs_client_conn_get`; dials take up to 3.4 s.
- With K387, the away marks are `write.c`'s placement after a fragment checkout returned `NULL` (two more runs, printed): a full member with no held connection (11,617 `NULL`s, 5,808 degraded), or the one held connection busy under the watcher past the 5 s checkout bound (11 and 5). The two-fragment write in the first case is what a mount with no connection does by design. The away mark there is right too: it is K35's, and it is what makes `reroute_untried_fragments()` choose a fourth member (it does not look at the connection cap). What must not happen is a down mark on a healthy member.
- `EIO` replies went to killed processes only (by pid); no surviving call failed.

Which member the delegation watcher asks (private prints, K387 with K465 `9927b6258211`, one kill-cell run on node9900, no stall in that run). Member 1 handed both groups to member 2 when it reached its cap. For group 2 the mount then had no noted leader (24 polls), took the first voter by rank, member 1, and member 1, a follower, answered `rc=0` with the leader in the reply. `delegation_query()` reads that name only on `NOT_PRIMARY`, so it does not note the leader from a successful answer. Member 1 parked 158 group-2 polls while member 2 led.

Forms. A mount that holds a delegation and is otherwise idle sends 2.2 polls a second (two groups, one per 900 ms); a mount that holds none sends none.

| Form | D92 contact | Idle polls per mount | A recall is learned |
|---|---|---|---|
| (a) ask a member where the mount has another connection | kept | 2.2/s | at once |
| (b) on the only connection, ask without parking (non-zero cursor), every 900 ms | kept | 2.2/s | up to 900 ms later |
| (c) note the leader from a successful answer, so the watcher asks the leader | kept | 2.2/s | at once |

(c) is the smallest: one call to `rpc_note_leader()`. A member at its cap hands leadership away (11 ms here), so a watcher that follows the leader does not park there. It does not cover a capped leader that has no member to hand to; (b) would.

K465 head `9927b6258211` (a kill cuts nothing), same cell, three alternating rounds on fstor007, RDMA, load 60 to 81, rounds 1/2/3, private counters. Merged arm: this branch at `6b4f08c48829` with that head.

| | base `34868b4177a3` | K465 alone | K465 + K387 |
|---|---|---|---|
| degraded acknowledgements at unmount | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| down or away marks | none | none | none |
| slowest surviving `open()` | 0.1 / 0.3 / 0.1 s | 2.5 / 0.1 / 0.2 s | 0.1 / 0.1 / 0.1 s |
| longest killed batch to exit | 0.0 / 0.2 / 0.0 s | 2.3 / 0.1 / 0.1 s | 0.1 / 0.1 / 0.1 s |

K488 `44936348edbd` against `406d747d0d09` (neither has K387), same host: degraded 0/0/1 against 0/0/0; the one is `write.c`'s away mark after member 1, at its cap, closed four dials. `open()` at most 0.2 s in both.

(c) built (`delegation_query()` notes a voter other than the answering one that a successful answer names; unit cases in `test_k387_oneshot.py`). Measured on fstor007, one file held open, 30 s each, private counters:

| polls/s, member asked | before | after |
|---|---|---|
| healthy | 2.20, member 1 | 2.20, member 1 |
| member 1 at its cap, leadership handed to member 2 | 2.27, member 1 | 2.20, member 2 |

(b), for a capped leader with nobody to hand over to, is not built: no run here produced that state. In the cold cell below no checkout reached the 5,001 ms bound.

Cold cell, three members, member 2 full before the mount starts, 6 writers of 64 KiB files for 60 s, three alternating rounds on fstor007 (base `34868b4177a3`; merged: `1021f237476c` with K465 `9927b6258211`):

| rounds 1/2/3 | base | merged |
|---|---|---|
| failed calls | 0 | 0 |
| stripes written with two of three copies, per minute | 39,670 / 5,071 / 41,191 | 39,278 / 38,623 / 41,593 |
| checkouts over 4.9 s | 0 | 0 |

Every stripe of those 60 s has two copies, on base as with K387. The third is made later by the group leader's rebuild pass (every 1 s, up to 256 marks); while the member is at its cap the leader's PUT to it fails, the mark is kept and the member is skipped for 10 s. The runs end before the cap lifts, so a completed rebuild was not observed here.

Four members, member 2 full (`k387_one_full_cell.py four`), three rounds: no failed call, no degraded acknowledgement; the fragment goes to the fourth member.


## One connection to a member (K387, Dec 23): `write()` + `fsync()` returns `EIO`

**One kept connection a member is not enough today.** POSIX would have the calls succeed; they return `EIO` and nothing is
acknowledged as durable.

- Cell: `tests/test_k484_mount_full.py late` (3 members on one host behind a proxy each, TCP, fstor007), with a 40 s
  idle first; 4 MiB `write()`, `fsync()`, `close()`. Private builds with a connection trace, never committed; control
  arms cap the pool at 1 (private switch) and leave every dial open.
- Head `09941ab80ad8` + `a71367be081f` + K484 `023dceba1`, every member closing new dials: `EIO` 5 of 5, 241-329 s.
- Same head, control (1 connection, dials open): `EIO` 2 of 2, 165 and 337 s.
- Base `406d747d0d09` + `a71367be081f`, control: `EIO` 5 of 5, 184-320 s. So the defect is older than K387. (Base with
  every dial closed fails another way: `write()` `EIO` at 30 s, the members taken for silent.)
- Cause: the delegation watcher's long poll (message 95, parks 900 ms) holds the member's only connection and takes it
  again at once; waiting callers are not served in turn. In one head control run it held connections for 403 s summed
  over the three members, the PUTs for 15 s; every slot dump at a checkout deadline showed message 95. A PUT's checkout
  runs out its 5 s.
- Why a call outlives 30 s without progress: each new series of PUT attempts begins its own wait and its own 4
  attempts (10 s each, two checkouts in turn); an unscoped `fsync()` or `close()` flush has no clock of its own. In the
  head control run `fsync()` took 76 s and `close()`'s flush 69 s.

Also not shown: the warm-cache proof runs do not show the reap rule (keep the last connection); head and prior head both
count 0 two-copy writes there. Only the unit `test_node_waiter_cut.py full_flush` is red without it.

Reproduce: build the arm, then `python3 tests/test_k484_mount_full.py late` with `EFS_STORE_ROOT` set; the idle, the
pool cap and the trace are private edits (pool: `pool_size()` returns 1).

### The fix: the watcher leaves a place (product code `91ec7c3a7`)

A delegation watcher asks with a parking poll only if a connection to that member stays for other calls: parked polls + 1
must be fewer than the places, where places is the pool size, or the connections held while the member closes new dials
(or is silent). Otherwise it asks without parking (`ino` 0, `gen` 1: the reply holds the same events, at once) and
pauses 100 ms, or less when other delegation work wakes it. No wire change. `386d617c30af` adds a comment in the source
and a unit case only.

- **A mount with pool size 1 never parks.** With files open and nothing happening it asks up to 10 times a second per
  metadata group, where a parked poll asks about once a second. A mount with no open or cached file does not ask at all.
- **After the pool shrinks to one place**, a call can still wait for one poll that was parked before: up to 900 ms, not
  the 100 ms of the pause.
- The rule is **not** a bound on the ask rate under load: see the rates below.

### Runs on the fix (Dec 23)

Commits: head `386d617c30af` (product code of `91ec7c3a7`) unless said; devel `5ad027ec38c5`; "base" in the connection
cells is `406d747d0d09` + `a71367be081f` + K484 `023dceba1`. Three members and the mounts on one host, TCP, libfuse
3.18.3, stores under `/data1/efs/runs/k387fix`. Both cells import `Proxy`, `SHIM` and `wait_start` from
`tests/test_k484_mount_full.py` at `023dceba1` (branch `claude/fix-k484`, not on this branch; used unchanged).

**One and two connections** (`K387_CAP=1|2 [K387_BOTH=1] python3 tests/k387_conn_cell.py`, fstor007): each proxy keeps
at most that many connections and closes further dials; 4 MiB `write()` + `fsync()`.

| Arm | Fix | Base |
|---|---|---|
| 1 connection, 5 runs | 5 pass, 0.1 s | 5 `EIO`, 61-121 s |
| 2 connections, 5 runs | 5 pass, 0.1-1.0 s | 5 `EIO`, 90-121 s |
| both groups led by one member, 1 and 2 connections | 2 pass, 0.1 and 1.0 s | 2 `EIO`, 121 and 91 s |
| no limit, 2 runs | 2 pass, 0.1 s | 2 pass, 0.1 s |

The fix arms had no down mark and no degraded acknowledgement. Base runs at 2 connections counted up to 3 degraded
acknowledgements. Asks with a file open and no other load, fix: 2.2 a second on a healthy mount (none without parking;
the base asks the same); 20 a second with 1 connection (10 a group); 2.3-3.1 with 2, and 11 with 2 when one member leads
both groups. For 12 mounts at a member with 1 connection each this gives 240 asks a second (computed, not run). The base
has no open-file figure at a limit: its `write()` never returned.

**Recall time** (`K387_ROUNDS=100 python3 tests/k387_recall_cell.py`, node9901, a shared host; my own fault rounds were
not running): mount A dials through the proxies and holds a written, `fsync()`ed file open; mount B, dialling directly,
times `open()` of it, 1.2-2.2 s later. "One" is 1 connection a member with further dials closed; "load" is A reading
and writing other files. Devel has no "one" figure: A's `fsync()` returns `EIO` there.

100 `open()` per phase, ms (min / median / p90 / max), no failures; asks per second in the phase:

| Phase | Fix | asks/s | Devel | asks/s |
|---|---|---|---|---|
| one, idle | 21 / 61 / 101 / 122 | 24 | `EIO` | - |
| one, load | 21 / 22 / 22 / 41 | 148 | `EIO` | - |
| many, idle | 21 / 21 / 22 / 22 | 4.3 | 21 / 21 / 22 / 24 | 4.2 |
| many, load | 21 / 22 / 23 / 26 | 180 | 21 / 22 / 23 / 24 | 158 |

So a member at one connection costs an idle holder up to about 100 ms more on a peer's `open()` (the pause), and nothing
under load, where other work wakes the watcher; then it asks 148 times a second, the order of the unlimited mount's own
rate.

The cell can see the pause: a private build with a 900 ms pause instead of 100 ms gave, in "one idle", median 501 ms,
p90 861 ms, max 902 ms. Runs before `2c11e6ca5` timed the `open()` at a fixed point of the watcher's cycle and are not
used.

**Member faults** (node9901; `tests/test_k106_halt_fsync_live.py`, 3 rounds each; longest operation, errors 0
everywhere; no connection limit):

| Case | Fix | Devel |
|---|---|---|
| frozen member, `fsync()` load | 5.6, 5.6, 7.0 s | 5.5, 6.5, 5.6 s |
| frozen member, `K106_META=1 K106_QUOTA=16G` | 6.3, 5.6, 5.6 s | 5.6, 7.1, 5.6 s |
| K488: the same with `K106_HOLD=60` | 6.3, 5.6, 5.6 s | 5.6, 5.6, 5.6 s |
| member killed | 1.3, 1.3, 7.5 s | 1.3, 1.7, 1.3 s |
| member killed, `K106_META=1` | 1.6, 1.3, 1.3 s | 5.3, 1.3, 1.3 s |

"Member killed" is a copy of that test with `c.procs[STOP].send_signal(signal.SIGSTOP)` replaced by
`c.stop(STOP, signal.SIGKILL)` and the `SIGCONT` line by `pass`. K109 (stalled member at unmount) and the three
`inflight` cases pass on the fix. Down marks per round: fix 0 in all rounds; devel 1 in two of the three `fsync()` load
rounds, not explained. Every round counts `no-spare` degraded acknowledgements (one of three members out), of the same
size in both arms (4,500-20,500 fix, 5,400-24,500 devel, growing with the length of the run); the other causes are 0.

**Asks to a frozen member** (one round, `K106_HOLD=60`, private build printing each ask, not committed): before the stop
2 a second go to the frozen member; the ones in flight at the stop wait for the silence verdict (`node-waiter-cut`,
about 6 s later); no further ask goes to it for the rest of the 60 s. The other members get 2 a second.

**Units** (`91ec7c3a7`-era tree, fstor007 and node9901): the node and delegation units pass, 75 of 75, after `dial_only`
was made independent of the background probe; `test_node_waiter_cut.py` and `test_k114_read_sites.py` cases 49 run,
0 failed (devel: 35 run, 0 failed); TSan 0 warnings on `dial_only`, `dial_kept`, `full_flush`, the one-shot and K114
query units. The earlier red of the unit then called `kept_after_mark` was a build failure, not a test result.

**Not shown:** no run has a pool size of 1 on a member that takes dials (unit only); no 12-mount run; the recall and
fault rounds are one host each.

### The slow return after a restart: closed without code (Dec 23, from the kept logs)

The measure of wave 1766 ("first connection to the returned member more than 2 s after it is back") times the first
pooled connection, which only a mount with no call notices. What a program can see is a chunk stored on two members
after the returned member listens again. A write does not wait for the pooled connection: before it names a fragment
missing it tests a down-marked member itself (`efs_client_node_reprobe()`, `write.c`; a silent member excepted), and after
an answered probe the mark is gone and the checkout dials. That does not depend on the member count.

The fix arm in these logs is `09941ab80ad8` + K484 `023dceba1`, not `91ec7c3a7`: the poll, probe and down-mark
functions are the same in both; no restart run was made on `91ec7c3a7`. The change built for this (`241bd3874`,
reverted by `98012740a`) is not in what lands.

Stores on two members for member 3, the returned one, per arm (`/data1/efs/runs/k484eq`, node9901; times after
"node 3 listening"; "probe ok" is each mount's first answered probe):

| Arm, rounds | before probe ok (last) | after probe ok (last) | of those, member closing the mount's dials |
|---|---|---|---|
| base, 15 s calls, 3 | 176, 10, 0 (17.0 s) | 774, 859, 610 (121.8 s) | 2,240 of 2,243 |
| fix, 15 s calls, 3 | 89, 0, 0 (2.7 s) | 37, 0, 0 (0.38 s) | 37 of 37 |
| base, 5 s calls, 3 | 24, 7, 8 (6.4 s) | 1197, 1348, 1259 (96.0 s) | all |
| fix, 5 s calls, 3 | 0 | 0 | - |

The fix's 126 are all in one round (`eq15-094237-k-1`), in the three mounts whose dials the member closed at its
connection limit right after it came back; its 37 after "probe ok" are within 20 ms of it, one mount. No store on two
is lost to a mount that had not dialed. (The cell's own counter also counts members 1 and 2: its 62 and 47 in the 5 s
rounds are theirs.)

The 37 after "probe ok" are not the poll but this row's own subject, a member at its limit closing dials: they end
within 20 ms. All 126 were rebuilt: each has its `raft-host: rebuilt` line in a member log, the last 3.13 s after
member 3 listens (from the logs; no status query was made).

**Limit, the silent member (by source, not run):** a down-marked member that was silent (accepted TCP, answered
nothing) is not tested by a write; only the background probe clears that mark. If that probe has ended (the member was
restarted, so it met a refused dial), the next one starts with a caller or the poll's visit, so on a mount that was
idle and then writes, stores on two can go on up to n-1 s after the member is back (n members). This is the reason
for the parked 1.2 form (`241bd3874`).

Why the first pooled connection is late on an idle mount: `view_round()` asks one member a second, only starts a probe
at a down one, and the probe's connection is closed; the pooled one is made at the next visit, 2.0 s later (24 of the
25 mounts above 2 s). Left as it is: a connection made earlier would be one at a member that may be at its limit, for a
mount that needs none.

**The 7.5 s killed-member round:** two `rename` requests were in flight at the killed member; the retries were answered
`BUSY` until recovery ended that member's unfinished transaction (`txn-recover ... age=6.8s -> ABORT`, 0.6 s
before the replies). Devel's 5.3 s `unlink()`: `txn-recover ... age=6.4s -> COMMIT` 3 ms before it returned. The match
of transaction to call is by timing.

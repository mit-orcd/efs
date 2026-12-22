# K395: a connection allowance for members (design note, no code)

For [K395](../k/K395.md), waves 1406, 1410, 1426, 1442 and 1443. Read from source on devel bcc473e05. Nothing here has been run.

**The defect in POSIX terms.** A member at 4,096 connections closes every new one, other members' included. It cannot take the new leader's Raft connection, names no leader for 10 to 59 s, and calls through it wait or fail.

## Counts

`g_live_conns` stays the number of handler threads (drain and log lines unchanged). New: `g_member_conns`, the handlers charged to the member pool. Ordinary = live − member.

- Ordinary cap: `EFS_SERVER_MAX_CONNS` (4,096), as today.
- Member pool: 40 × (`node_count` − 1), read at each admission so it follows membership. It never borrows from the ordinary cap and cannot grow otherwise.
- Waiting places: 2 × (`node_count` − 1).

A member not yet formed, or a join, may see `node_count` 1: use at least one peer's worth (40 and 2).

| efsd.c (devel line) | Today | Becomes |
|---|---|---|
| 193 declaration | live count | adds `g_member_conns`, the waiting array |
| 216-217 `accept_starved_set` log | live | live and member |
| 222-249 `g_conn_fds[4096]` | registry for shutdown | sized 4,096 + 600 + 30 (16 members); without this `conn_register` refuses every member over the cap |
| 369 drain, 625 forced-stop log | live | unchanged |
| 686, 694 handler end and wrap failure | live − 1 | live − 1, and member − 1 when this connection was charged to the pool (flag kept by the thread) |
| 1671 starvation clears under the cap | live < 4,096 | ordinary < 4,096 |
| 1696 accept error log | live | unchanged |
| 1715-1724 over the cap, close and sleep 10 ms | close | ordinary full: into a waiting place, else close. No sleep: it delays the next member accept, and each close already consumes one pending connection |
| 1727, 1733 register or thread failure | live − 1 | unchanged (nothing charged to the pool yet) |

## Admission

The class comes from the declaration (`CLIENT_HELLO`, 21 bytes on the wire: length, type, magic, version, features). efsd.c reads it with `MSG_PEEK`, so the handler still receives and answers it and nothing on the wire changes.

- **Under the ordinary cap:** admitted as today. The handler thread peeks first: 5 bytes for length and type, then the rest if the type is `CLIENT_HELLO` (a connection may open with `HEARTBEAT`; that stays ordinary). With the bit and room in the pool, it moves its charge: member + 1, which frees the ordinary slot. Pool full: it stays ordinary.
- **Over the ordinary cap:** the socket takes a waiting place, without a thread. With the bit and pool room: charge the pool, start the handler. Anything else: close.

Charged once; given back where the handler ends and on each failure above.

**For fable:** ruling 1 says a connection admitted by the bit never takes an ordinary slot. Here that holds for every declared one while the pool has room. With the pool full and ordinary slots free, I let it stay ordinary, as devel does; refusing it would be worse than devel for a real member.

## The waiting set in the accept loop

One `poll()` over the listener and the waiting sockets; timeout = the smaller of 250 ms and the nearest deadline (monotonic clock). `SO_RCVLOWAT` = 21 so a partial declaration does not wake the loop; reset to 1 on hand-over. Every call on a waiting socket is non-blocking, and `accept()` is taken on each turn when the listener is readable, so waiting sockets cannot delay other accepts. Deadline 50 ms to start with, to be measured between hosts. Set full: the new socket is closed and its dialer redials. At stop, waiting sockets are closed with the listener.

## Member traffic only in the pool

Peer connections are all made in peer_pool.c, the only caller of `efs_conn_declare_server`. They carry more than Raft and heartbeat: `HELLO` (join), `RAFT`, `RAFT_MKFS`, chunk, segment, GC, rebuild, recovery, fence and `DATA_COMMIT` requests, and **forwarded client requests** (`host_inode_forward`: the `INODE_*`, publication and lane types). On RDMA the first message after the declaration is `RDMA_SETUP`.

So the rule is a list of types a member sends, `RDMA_SETUP` passing without deciding. It excludes little more than client-only types (chunk PUT from a client, bench, features): a liar can run metadata calls inside the pool, which costs pool places and nothing a client cannot already do.

This needs a few lines in handler.c, not only efsd.c: the handler loop must see the pool flag, check the first request after the declaration, log one line with the peer's address and close. The 50 ms bound on that first request also belongs there, because the handler today treats a receive timeout as "keep waiting". `RDMA_SETUP` can take longer than 50 ms; the bound starts after it.

## A client that sets the bit

It can at worst fill the member pool: members are then where devel is at the cap, and no ordinary slot is taken by it. A silent or non-member first request is closed. Requests are not authenticated, so a hostile client can do worse today; outside this row. Release note: the reserve protects members from client load, not from a hostile client.

**Identity, from source:** a connection carries none. The declaration is magic, version and feature bits (protocol.h:496); there is no TLS and no cluster secret. Only the join `HELLO` carries a node id and token, inside one request, unchecked for other requests. A limit; nothing is built on it.

## Descriptors at start

After the existing `RLIMIT_NOFILE` raise (efsd.c:1037-1049): if the limit is below 4,096 + 600 + 30 + a margin for store files, log one line with both numbers. I propose to warn, not to refuse, since today's binary starts with any limit. **For fable** if it should refuse.

## The starvation reader (not mine to write)

raft_host.c:10325, `int starved = !stopping && server_accept_starved();`, would make a leader hand over at the ordinary cap although members still get in. The cap cause should count only when the pool is full too. That is one new function in efsd.c (`server_members_starved()`) and that one line calling it, for whoever holds raft_host.c.

## Cells

- Mounted: from hunt-k075-k048 (refills freed slots in both arms).
- Unit, mine: one real efsd built with a small `EFS_SERVER_MAX_CONNS` (needs an `#ifndef` at server_internal.h:17). Fill it with declared client connections, then: a dial with the bit and a heartbeat is served (red on devel: closed); the same without the bit is closed; a silent dial is closed after the deadline and does not delay a member dial behind it; a bit-setting dial whose first request is a client type is closed with one line; pool full is refused; all counts return to zero after the connections close.

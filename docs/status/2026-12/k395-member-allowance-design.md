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
| 686, 694 handler end and wrap failure | live − 1 | live − 1, and member − 1 when the connection is charged to the pool |
| 1671 starvation clears under the cap | live < 4,096 | ordinary < 4,096 |
| 1696 accept error log | live | unchanged |
| 1715-1724 over the cap, close and sleep 10 ms | close | ordinary full: into a waiting place, else close; no sleep (see For fable) |
| 1727, 1733 register or thread failure | live − 1 | live − 1, and member − 1 for a connection that came through a waiting place (charged before these calls) |

## Admission

The class comes from the declaration (`CLIENT_HELLO`, 21 bytes on the wire: length, type, magic, version, features). Nothing on the wire changes.

- **Under the ordinary cap:** admitted as today. The handler already learns the bit (`decl.server`, protocol.c:969); at that point it moves its charge to the pool if there is room (member + 1, which frees the ordinary slot). Pool full: it stays ordinary.
- **Over the ordinary cap:** the socket takes a waiting place, without a thread. efsd.c reads the declaration with `MSG_PEEK`, so the handler still receives and answers it. With the bit and pool room: charge the pool, then register and start the handler. Anything else: close.

Charged once; given back where the handler ends and on each failure above.

## The waiting set in the accept loop

One `poll()` over the listener and the waiting sockets; timeout = the smaller of 250 ms and the nearest deadline (monotonic clock). `SO_RCVLOWAT` = 21 so a partial declaration does not wake the loop; reset to 1 on hand-over. Every call on a waiting socket is non-blocking, and `accept()` is taken on each turn when the listener is readable, so waiting sockets cannot delay other accepts. Deadline 50 ms to start with, to be measured between hosts. Set full: the new socket is closed. At stop, waiting sockets are closed with the listener.

What a closed dial costs the dialer (peer_pool.c): the declaration fails and `peer_connect` returns NULL. For a pooled dial, three failures in a row put the peer in a 10 s cooldown for new dials (peer_pool.c:37-38, 446-457), ended early by a heartbeat that gets through. Heartbeat and Raft dial with `server_peer_conn_new`, which the cooldown does not stop.

## Member traffic only in the pool

Peer connections are all made in peer_pool.c, the only caller of `efs_conn_declare_server`. From the send sites in `src/server` and the host-backed list at handler.c:94-103, members send:

`HELLO`, `HEARTBEAT`, `RAFT`, `RAFT_MKFS`, `DATA_COMMIT`, `GET_CHUNK`, `REBUILD_PUT`, `PUT_ORPHAN_DELETE`, `PUT_SEGMENT`, `GET_SEGMENT`, `SEGMENT_AUDIT`, `PACK_OBJECT_READ`, `GC_INODE_BATCH`, `GC_FRAG_BATCH`, `GC_SEGMENT_BATCH`, `RECOVERY_SCAN`, `STORAGE_SESSION_FENCE`, and the forwarded client requests (`INODE_*`, `XATTR`, `REPORT_CHUNKS`, `LANE_*`, `PUBLICATION*`, `CREATE_RETAINED`, `RETAINED_ABANDON`, `QUERY_SNAPSHOT`); on RDMA `RDMA_SETUP` comes first and does not decide.

This is read by hand from the source, not observed. A type missing from it closes a real member connection, so each close logs the type, and the list is checked against a run of the suites before it is trusted. It excludes little more than client-only types: a liar can run metadata calls inside the pool, which costs pool places and nothing a client cannot already do.

One dial sends nothing (raft_host.c:5929, a liveness probe that closes at once), which is harmless. Heartbeat (cluster.c:476) and the Raft sender (raft_host.c:1455) keep their connection after the first message.

## A client that sets the bit

It can at worst fill the member pool: members are then where devel is at the cap, and no ordinary slot is taken by it. A silent or non-member first request is closed. Requests are not authenticated, so a hostile client can do worse today; outside this row. Release note: the reserve protects members from client load, not from a hostile client.

**Identity, from source:** a connection carries none. The declaration is magic, version and feature bits (protocol.h:496); there is no TLS and no cluster secret. Only the join `HELLO` carries a node id and token, inside one request, unchecked for other requests. A limit; nothing is built on it.

## Descriptors at start

After the existing `RLIMIT_NOFILE` raise (efsd.c:1037-1049), check against the 16-member figure, because members are added online: **5,297** before store files and margin (wave 1410: 4,257 / 4,497 / 4,737 / 5,297 for 3 / 6 / 9 / 16 members; this counts the member's own 38 outgoing connections per peer and the listener, not only what it accepts).

## The starvation reader (not mine to write)

raft_host.c:10325, `int starved = !stopping && server_accept_starved();`, would make a leader hand over at the ordinary cap although members still get in. The cap cause should count only when the pool is full too. That is one new function in efsd.c (`server_members_starved()`) and that one line calling it, for whoever holds raft_host.c.

## For fable

1. **Pool full, ordinary slots free.** Ruling 1 says a connection admitted by the bit never takes an ordinary slot. Proposed: that holds for one admitted over the cap; under the cap, with the pool full, a member stays ordinary as on devel, because refusing it would be worse than today.
2. **The member-only rule needs handler.c**, not only efsd.c. The dialer waits for the declaration's reply before it sends anything (protocol.h:498), so the first request cannot be seen while the socket is in a waiting place. The handler loop must see the pool flag, check the first request, log one line with the peer's address and type, and close. The 50 ms bound on that request belongs there too, because the handler today treats a receive timeout as "keep waiting". `RDMA_SETUP` can take longer than 50 ms; the bound starts after it.
3. **Dropping the 10 ms sleep** at the cap. The comment says it keeps a connection storm from spinning. Here each turn consumes one pending connection and then blocks in `poll()`, and the sleep would hold up the next member accept.
4. **Waiting places.** A silent dial needs no bit and holds a place for 50 ms, so 4 places (3 members) admit at least 80 dials a second even when all are silent. Wave 1442 counted 15 to 45 member dials a second. A declaring dial frees its place within a round trip. Is 2 per peer enough, or should the number be larger, as it costs only descriptors?
5. **Low descriptor limit:** warn (proposed, today's binary starts with any limit) or refuse to start?

## Cells

- Mounted: from hunt-k075-k048 (refills freed slots in both arms).
- Unit, mine: one real efsd built with a small `EFS_SERVER_MAX_CONNS` (needs an `#ifndef` at server_internal.h:17). Fill it with declared client connections, then: a dial with the bit and a heartbeat is served (red on devel: closed); the same without the bit is closed; a silent dial is closed after the deadline and does not delay a member dial behind it; a bit-setting dial whose first request is a client type is closed with one line; pool full is refused; all counts return to zero after the connections close.

## As built

Waiting places are 16 per peer, not 2: the refill cell refused most of a member's dials with 2 (figures on [K395](../k/K395.md)).

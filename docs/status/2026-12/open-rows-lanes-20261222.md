# Open rows by file lane, Dec 22 (devel 0ccae8d46)

Read by four Haiku readers from the row pages, 129 OPEN and 29 VERIFY rows; no host. The coordinator checked only the rows of the lanes started on Dec 22 (below) against the source. Everything else is a reading and is checked before a fix starts.

Lanes: 1 = write.c, client_internal.h, put_ticket_owner.c (K403's series, then the 1.1 client work); 2 = raft_host.c, handler.c, src/meta, src/raft, src/kv (metadata track); 3 = free; ? = the page names no file.

| Lane | OPEN rows with a fix owed or written | OPEN rows with only a run, a read or a ruling owed |
| --- | --- | --- |
| 1 | 18 | 5 |
| 2 | 30 | 19 |
| 1+2 | 1 | 1 |
| 3 | 27 | 11 |
| ? | 11 | 6 |

## Free lane: OPEN rows with a fix owed or written

| Row | Kind | Fix | Red case | Cause | Files | First |
| --- | --- | --- | --- | --- | --- | --- |
| [K264](../k/K264.md) | product | yes | no | inferred | src/client/read.c | none (label alpha 1.1 by D161) |
| [K278](../k/K278.md) | product | yes | no | yes | src/client/read.c, src/server/read_proof.c | replacement must keep prefetch lead and reject stale maps |
| [K281](../k/K281.md) | product | yes | no | yes | src/server/store.c | design choice: PUT dedupe or digest in GET (wire change) |
| [K299](../k/K299.md) | product | yes | no | yes | src/server/recovery.c, src/server/store.c | the user's blocks call |
| [K304](../k/K304.md) | feature | yes | no | inferred | src/common/telemetry.c | none |
| [K309](../k/K309.md) | product | yes | no | inferred | src/server/store.c | measure first; fragment write path rewritten in alpha 1.2 |
| [K313](../k/K313.md) | product | yes | no | inferred | src/client/inode_rpc.c | measure first; namespace window needs a design |
| [K314](../k/K314.md) | product | yes | no | yes | src/client/efs_fuse/getattr.c | measurement first (perf lock contention) |
| [K317](../k/K317.md) | product | yes | no | inferred | src/server/writer.c | measure first (perf c2c) |
| [K321](../k/K321.md) | product | yes | no | inferred | src/common/rdma_message.c, src/common/rdma.c | establish the message rate first |
| [K322](../k/K322.md) | product | yes | no | yes | src/client/read.c | measurement first (perf c2c) |
| [K325](../k/K325.md) | product | yes | no | inferred | src/server/store.c | measure first (perf c2c during reclaim) |
| [K355](../k/K355.md) | product | yes | no | yes | src/server/store.c, src/server/reclaim.c | measure reclaim at 4 and 14 stores first |
| [K356](../k/K356.md) | product | yes | no | yes | src/server/reclaim.c | measurement at 4 and 14 stores |
| [K359](../k/K359.md) | product | yes | no | yes | src/client/efs_fuse/namespace.c | statvfs measurement at 3 and 9 members first |
| [K396](../k/K396.md) | product | yes | no | inferred | src/client/progress.c, src/client/bufpool.c | none |
| [K401](../k/K401.md) | product | written | no | yes | src/client/read.c | none (part A in 1.1, rest in 1.2) |
| [K406](../k/K406.md) | product | yes | no | yes | src/client/efs_fuse/namespace.c | none |
| [K411](../k/K411.md) | test | yes | no | inferred | src/bench/kv_model.c | fable's ruling on the bench fix; efsd callers' busy path unresolved |
| [K420](../k/K420.md) | product | written | on a branch: tests/test_k420_pool_cooldown.py | yes | src/server/peer_pool.c | none |
| [K421](../k/K421.md) | product | yes | no | yes | src/client/inode_rpc.c | whether a server path answers crossed hints (K168) |
| [K424](../k/K424.md) | product | written | no | inferred | src/client/read.c | none (D166, alpha 1.1) |
| [K444](../k/K444.md) | product | written | on a branch: tests/test_k444_unmount_wait.py | yes | src/client/efs_fuse/main.c, src/client/inode_rpc.c | clean git-archive compare owed |
| [K450](../k/K450.md) | product | yes | no | yes | src/client/efs_fuse/support.c | fable's three conditions: K131/K167 errnos, cost, chown and root cells |
| [K452](../k/K452.md) | tool | written | on a branch: tests/test_k452_stop_leaderless.py | yes | scripts/client.sh | none |
| [K453](../k/K453.md) | product | yes | on a branch: tests/test_k444_unmount_wait.py | yes | src/client/inode_rpc.c, src/client/efs_fuse/main.c | cell lives on claude/fix-k444-unmount-wait, not on devel |
| [K455](../k/K455.md) | product | yes | no | yes | src/client/efs_fuse/getattr.c | K450 decision: default_permissions or removal of exemption |

## Lanes started on Dec 22 (one session each, no file shared)

| Files | Rows, in order | Session |
| --- | --- | --- |
| src/client/write.c | K403, then K439, K446 | fix-k433 |
| src/client/node_cache.c, src/client/efs_fuse/main.c | K449 piece A, then K387 client side | hunt-k427 |
| src/client/efs_fuse/ support.c, getattr.c, namespace.c | K450 with K455, K406 | fix-k423 |
| src/server/peer_pool.c, then src/client/inode_rpc.c | K444 with K453 (two edits), K420, K408 (one site), K421 | test-k293 |
| scripts/client.sh, then src/server/recovery.c | K452, K299 | fix-k432-k425 |
| none (measurement) | K435, number of seal files | test-k205-k426 |
| none (reading) | K408 all sites, K213, K349 | hunt-k395 |

Waiting: src/server/efsd.c (K395, K387 member side) for the leader-restart arm; K412 for the times-fix.

# Metadata and file storage at the server boundary

Source locations refer to the message-format revision `9fdfd960103be628ca8ee71961206bb1430adaf5`.
Use `git show <revision>:src/server/<file>` to read a line. The seam adds an
include to each of the four callers. Counts are direct calls between server
translation units, including code under compile-time conditions and test-hook-only code. The shutdown
registration is a separate reference. The weak declaration in `store.c:3281`
does not count. Inline helpers, macros and calls into libraries are outside
this count.

| Caller | Direct calls | Functions | Defining files |
|---|---:|---:|---:|
| raft_host.c | 42 | 20 | 9 |
| efsd.c | 26 | 20 | 5 |
| handler.c | 31 | 24 | 9 |
| cluster.c | 20 | 8 | 1 |

The four callers use 58 functions at 119 call sites and register
`server_put_sync_abandon` once. The eleven files make 77 direct calls
back into the other server files. The shared pool and metrics helpers are
included in this count in the other direction.

## What must remain real

The existing daemon skips storage workers and storage barriers in metadata
mode. It still maintains a node table. A join changes peers, records their
addresses and persists them. A restart loads them and may rejoin in the
background. A heartbeat also reports GC activity and expiry. The following
definitions were in `store.c` at the message-format revision.

- `server_dedupe_nodes_locked` – Merge repeated node IDs under the server lock.
- `server_format_storage_paths` – Render the path field for the node record or HELLO.
- `server_gc_status` – Collect GC and expiry health for heartbeat reporting.
- `server_load_nodes` – Restore persisted peers at startup.
- `server_local_node` – Find or reconstruct this member in the node table.
- `server_nodes_flush_dirty` – Persist pending peer changes after unlocking.
- `server_nodes_mark_dirty` – Record that the peer table changed.
- `server_rejoin_cluster` – Try the persisted peers in the background.
- `server_save_nodes` – Save the peer list on join or startup.
- `server_sync_local_membership` – Refresh the local node by ID.

## Shared code on the 1.0.2 branch

Both targets link `libefs-meta.a`. It contains the node and peer table
routines in `meta_nodes.c`, directory helpers in `cluster_nodes.c`,
background rejoin in `meta_rejoin.c` and heartbeat in `server_health.c`.
The archive excludes client objects. The caller supplies storage hooks.
The heartbeat always samples expiry. Its storage call reads the live
reclaim journal in `efsd`. In `efsd-meta`, `storage_none.c` returns zero
reclaim counters because this mode has no fragment journal.

The reduced daemon keeps the UUID and epoch check for local revocation.
There is no fragment certificate to write. File operations must be
refused before dispatch. An unexpected storage call reports its function
and stops. The tables below describe the original message-format revision.

## Call sites

M denotes the retained server side, including shared services. S denotes
the eleven files omitted by the probe. “Misplaced” means the work serves
both modes but currently lives in a storage file.

| Caller in src/server | Direction | Callee | Metadata-only behaviour | Owner |
|---|---|---|---|---|
| `cluster.c:29` `hello_build` | M → S | `store.c` `server_format_storage_paths` | Render the path field for the node record or HELLO | misplaced |
| `cluster.c:34` `hello_build` | M → S | `store.c` `server_local_node` | Skip HELLO usage accounting | storage |
| `cluster.c:37` `hello_build` | M → S | `store.c` `server_compute_local_usage` | Skip HELLO usage accounting | storage |
| `cluster.c:167` `server_join_cluster` | M → S | `store.c` `server_local_node` | Find or reconstruct this member in the node table | misplaced |
| `cluster.c:178` `server_join_cluster` | M → S | `store.c` `server_dedupe_nodes_locked` | Merge repeated node IDs under the server lock | misplaced |
| `cluster.c:180` `server_join_cluster` | M → S | `store.c` `server_local_node` | Find or reconstruct this member in the node table | misplaced |
| `cluster.c:190` `server_join_cluster` | M → S | `store.c` `server_format_storage_paths` | Render the path field for the node record or HELLO | misplaced |
| `cluster.c:195` `server_join_cluster` | M → S | `store.c` `server_dedupe_nodes_locked` | Merge repeated node IDs under the server lock | misplaced |
| `cluster.c:198` `server_join_cluster` | M → S | `store.c` `server_nodes_mark_dirty` | Record that the peer table changed | misplaced |
| `cluster.c:200` `server_join_cluster` | M → S | `store.c` `server_nodes_flush_dirty` | Persist pending peer changes after unlocking | misplaced |
| `cluster.c:230` `server_join_as_new` | M → S | `store.c` `server_format_storage_paths` | Render the path field for the node record or HELLO | misplaced |
| `cluster.c:411` `server_nodes_keep_members` | M → S | `store.c` `server_nodes_mark_dirty` | Record that the peer table changed | misplaced |
| `cluster.c:413` `server_nodes_keep_members` | M → S | `store.c` `server_nodes_flush_dirty` | Persist pending peer changes after unlocking | misplaced |
| `cluster.c:700` `heartbeat_thread` | M → S | `store.c` `server_local_node` | Find or reconstruct this member in the node table | misplaced |
| `cluster.c:721` `heartbeat_thread` | M → S | `store.c` `server_gc_status` | Collect GC and expiry health for heartbeat reporting | misplaced |
| `cluster.c:868` `rejoin_thread` | M → S | `store.c` `server_nodes_mark_dirty` | Record that the peer table changed | misplaced |
| `cluster.c:870` `rejoin_thread` | M → S | `store.c` `server_nodes_flush_dirty` | Persist pending peer changes after unlocking | misplaced |
| `cluster.c:873` `rejoin_thread` | M → S | `store.c` `server_rejoin_cluster` | Try the persisted peers in the background | misplaced |
| `cluster.c:877` `rejoin_thread` | M → S | `store.c` `server_nodes_mark_dirty` | Record that the peer table changed | misplaced |
| `cluster.c:879` `rejoin_thread` | M → S | `store.c` `server_nodes_flush_dirty` | Persist pending peer changes after unlocking | misplaced |
| `efsd.c:430` `sd_recovery` | M → S | `recovery.c` `server_recovery_stop` | Skip storage shutdown phase | storage |
| `efsd.c:431` `sd_packer` | M → S | `packer.c` `server_packer_stop` | Skip storage shutdown phase | storage |
| `efsd.c:432` `sd_writers` | M → S | `writer.c` `server_writer_pool_stop` | Skip storage shutdown phase | storage |
| `efsd.c:433` `sd_put_sync` | M → S | `store.c` `server_put_sync_stop` | Skip storage shutdown phase | storage |
| `efsd.c:434` `sd_reclaim` | M → S | `reclaim.c` `server_reclaim_shutdown` | Skip storage shutdown phase | storage |
| `efsd.c:437` `sd_usage` | M → S | `store.c` `server_usage_flush_dirty` | Skip storage shutdown phase | storage |
| `efsd.c:1773` `main` | M → S | `store.c` `server_storage_direct_io_check` | Skip full-member startup or diagnostics | storage |
| `efsd.c:1785` `main` | M → S | `store.c` `server_put_sync_init` | Skip full-member startup or diagnostics | storage |
| `efsd.c:1786` `main` | M → S (atexit) | `store.c` `server_put_sync_abandon` | Skip full-member startup or diagnostics | storage |
| `efsd.c:1916` `main` | M → S | `store.c` `server_format_storage_paths` | Render the path field for the node record or HELLO | misplaced |
| `efsd.c:1923` `main` | M → S | `store.c` `server_load_nodes` | Restore persisted peers at startup | misplaced |
| `efsd.c:1929` `main` | M → S | `store.c` `server_sync_local_membership` | Refresh the local node by ID | misplaced |
| `efsd.c:1937` `main` | M → S | `store.c` `server_compute_roots_usage` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2002` `main` | M → S | `store.c` `server_local_node` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2011` `main` | M → S | `store.c` `server_sync_local_membership` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2012` `main` | M → S | `store.c` `server_usage_save` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2022` `main` | M → S | `reclaim.c` `server_reclaim_init` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2075` `main` | M → S | `store.c` `server_save_nodes` | Save the peer list on join or startup | misplaced |
| `efsd.c:2096` `main` | M → S | `store.c` `server_save_nodes` | Save the peer list on join or startup | misplaced |
| `efsd.c:2110` `main` | M → S | `store.c` `server_put_sync_serving` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2111` `main` | M → S | `writer.c` `server_writer_pool_start` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2122` `main` | M → S | `writer.c` `server_writer_pool_stop` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2125` `main` | M → S | `packer.c` `server_packer_start` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2130` `main` | M → S | `writer.c` `server_writer_pool_stop` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2136` `main` | M → S | `recovery.c` `server_recovery_start` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2160` `main` | M → S | `store.c` `server_format_storage_paths` | Skip full-member startup or diagnostics | storage |
| `efsd.c:2164` `main` | M → S | `store.c` `server_local_node` | Skip full-member startup or diagnostics | storage |
| `handler.c:521` `server_handle_conn` | M → S | `store.c` `server_dedupe_nodes_locked` | Merge repeated node IDs under the server lock | misplaced |
| `handler.c:541` `server_handle_conn` | M → S | `store.c` `server_nodes_mark_dirty` | Record that the peer table changed | misplaced |
| `handler.c:543` `server_handle_conn` | M → S | `store.c` `server_nodes_flush_dirty` | Persist pending peer changes after unlocking | misplaced |
| `handler.c:559` `server_handle_conn` | M → S | `store.c` `server_export_acquire_or_create_locked` | Refuse the file RPC before dispatch | storage |
| `handler.c:584` `server_handle_conn` | M → S | `store.c` `server_export_put` | Refuse the file RPC before dispatch | storage |
| `handler.c:609` `server_handle_conn` | M → S | `store_nvme.c` `efs_store_nvme_bind` | Refuse the file RPC before dispatch | storage |
| `handler.c:642` `server_handle_conn` | M → S | `store.c` `server_export_put` | Refuse the file RPC before dispatch | storage |
| `handler.c:652` `server_handle_conn` | M → S | `put_upload.c` `server_put_upload` | Refuse the file RPC before dispatch | storage |
| `handler.c:654` `server_handle_conn` | M → S | `reclaim.c` `server_full_answer` | Refuse the file RPC before dispatch | storage |
| `handler.c:658` `server_handle_conn` | M → S | `store.c` `server_put_sync_position` | Refuse the file RPC before dispatch | storage |
| `handler.c:670` `server_handle_conn` | M → S | `put_upload.c` `server_rebuild_put` | Refuse the file RPC before dispatch | storage |
| `handler.c:672` `server_handle_conn` | M → S | `reclaim.c` `server_full_answer` | Refuse the file RPC before dispatch | storage |
| `handler.c:681` `server_handle_conn` | M → S | `put_orphan.c` `server_put_orphan_delete` | Refuse the file RPC before dispatch | storage |
| `handler.c:709` `server_handle_conn` | M → S | `reclaim.c` `server_reclaim_accept` | Refuse the file RPC before dispatch | storage |
| `handler.c:719` `server_handle_conn` | M → S | `segment_store.c` `server_segment_put` | Refuse the file RPC before dispatch | storage |
| `handler.c:727` `server_handle_conn` | M → S | `segment_store.c` `server_segment_audit` | Refuse the file RPC before dispatch | storage |
| `handler.c:736` `server_handle_conn` | M → S | `segment_store.c` `server_segment_get` | Refuse the file RPC before dispatch | storage |
| `handler.c:777` `server_handle_conn` | M → S | `reclaim.c` `server_reclaim_accept` | Refuse the file RPC before dispatch | storage |
| `handler.c:816` `server_handle_conn` | M → S | `reclaim.c` `server_reclaim_accept` | Refuse the file RPC before dispatch | storage |
| `handler.c:854` `server_handle_conn` | M → S | `packer.c` `server_packer_compact_request` | Refuse the file RPC before dispatch | storage |
| `handler.c:860` `server_handle_conn` | M → S | `store.c` `server_gc_status` | Refuse the file RPC before dispatch | storage |
| `handler.c:922` `server_handle_conn` | M → S | `store.c` `server_dedupe_nodes_locked` | Merge repeated node IDs under the server lock | misplaced |
| `handler.c:960` `server_handle_conn` | M → S | `store.c` `server_local_node` | Find or reconstruct this member in the node table | misplaced |
| `handler.c:1004` `server_handle_conn` | M → S | `segment_rebuild.c` `server_segment_degraded_now` | Skip fragment health sampling | storage |
| `handler.c:1035` `server_handle_conn` | M → S | `store.c` `server_put_sync_commit` | Refuse the file RPC before dispatch | storage |
| `handler.c:1039` `server_handle_conn` | M → S | `store.c` `server_put_sync_history` | Refuse the file RPC before dispatch | storage |
| `handler.c:1053` `server_handle_conn` | M → S | `put_upload.c` `server_data_prove` | Refuse the file RPC before dispatch | storage |
| `handler.c:1065` `server_handle_conn` | M → S | `store.c` `server_put_sync_stats` | Refuse the file RPC before dispatch | storage |
| `handler.c:1066` `server_handle_conn` | M → S | `recovery.c` `server_recovery_stats` | Refuse the file RPC before dispatch | storage |
| `handler.c:1091` `server_handle_conn` | M → S | `store.c` `server_put_sync_stats` | Omit durability-window settings | storage |
| `handler.c:1121` `server_handle_conn` | M → S | `store.c` `server_local_node` | Refuse the file RPC before dispatch | storage |
| `raft_host.c:2914` `apply_pack_cmd` | M → S | `recovery.c` `server_recovery_kick` | Data command excluded by the mode gate | storage |
| `raft_host.c:3017` `server_raft_host_degraded_check` | M → S | `put_upload.c` `server_degraded_mark_decode` | Data command excluded by the mode gate | storage |
| `raft_host.c:3031` `host_degraded_check` | M → S | `put_upload.c` `server_degraded_mark_decode` | Data command excluded by the mode gate | storage |
| `raft_host.c:3180` `apply_degraded_clear_cmd` | M → S | `recovery.c` `server_recovery_kick` | Data command excluded by the mode gate | storage |
| `raft_host.c:3191` `apply_recovery_mark_cmd` | M → S | `put_upload.c` `server_degraded_mark_decode` | Data command excluded by the mode gate | storage |
| `raft_host.c:3587` `apply_session_cmd` | M → S | `put_fence.c` `server_put_session_fence` | Validate UUID and floor, then fence KV session only | metadata |
| `raft_host.c:11463` `host_gc_export` | M → S | `store.c` `server_export_acquire_or_create_locked` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:11534` `host_gc_inode_nodes_batch` | M → S | `reclaim.c` `server_reclaim_accept` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:11702` `host_gc_segment_nodes_batch` | M → S | `reclaim.c` `server_reclaim_accept` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:11778` `host_pack_retire_pass` | M → S | `packer.c` `server_pack_crash_point` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:12804` `host_gc_records` | M → S | `reclaim.c` `server_reclaim_accept` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:12805` `host_gc_records` | M → S | `packer.c` `server_pack_crash_point` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:12867` `host_gc_metadata_waiting` | M → S | `store.c` `server_local_node` | Find or reconstruct this member in the node table | misplaced |
| `raft_host.c:13305` `host_gc_frag_pass` | M → S | `store.c` `server_export_put` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:14088` `host_gc_trunc_pass` | M → S | `store.c` `server_export_acquire_locked` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:14093` `host_gc_trunc_pass` | M → S | `store.c` `server_export_put` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:14402` `dg_get_fragment` | M → S | `store_nvme.c` `efs_store_nvme_bind` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:14456` `dg_put_fragment` | M → S | `put_upload.c` `server_degraded_mark_encode` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:14457` `dg_put_fragment` | M → S | `put_upload.c` `server_rebuild_put_parts` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:14462` `dg_put_fragment` | M → S | `store.c` `server_put_sync_commit` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:14464` `dg_put_fragment` | M → S | `store.c` `server_put_sync_settled` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:14479` `dg_put_fragment` | M → S | `put_upload.c` `server_degraded_mark_encode` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:14556` `dg_ready` | M → S | `store.c` `server_put_sync_settled` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:14807` `host_rebuild_pass` | M → S | `segment_rebuild.c` `server_test_rebuild_sample_held` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:14889` `host_rebuild_pass` | M → S | `store.c` `server_export_put` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:15000` `put_orphan_delete_rpc` | M → S | `put_orphan.c` `server_put_orphan_delete` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:15273` `host_gc_thread` | M → S | `segment_rebuild.c` `server_segment_rebuild_reset` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:15311` `host_gc_thread` | M → S | `segment_rebuild.c` `server_segment_rebuild_pass` | Skip fragment garbage collection and packing | storage |
| `raft_host.c:18964` `server_raft_host_submit` | M → S | `put_upload.c` `server_degraded_mark_decode` | Data command excluded by the mode gate | storage |
| `raft_host.c:19620` `server_raft_host_storage_session_fence` | M → S | `put_fence.c` `server_put_session_fence` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:19623` `server_raft_host_storage_session_fence` | M → S | `put_fence.c` `server_put_session_begin` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:19624` `server_raft_host_storage_session_fence` | M → S | `put_fence.c` `server_put_session_end` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:20010` `recovery_chunk_cb` | M → S | `put_upload.c` `server_degraded_mark_encode` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:20193` `server_raft_host_recovery_mark` | M → S | `put_upload.c` `server_degraded_mark_encode` | No fragment rebuild or recovery pass | storage |
| `raft_host.c:24835` `host_append_extent` | M → S | `store.c` `server_export_acquire_locked` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:24842` `host_append_extent` | M → S | `store.c` `server_export_put` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:33490` `host_report_chunk_size` | M → S | `store.c` `server_export_acquire_locked` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:33494` `host_report_chunk_size` | M → S | `store.c` `server_export_put` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:34640` `server_raft_host_lane_bootstrap_rpc` | M → S | `store.c` `server_export_acquire_locked` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:34651` `server_raft_host_lane_bootstrap_rpc` | M → S | `store.c` `server_export_put` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:34977` `server_raft_host_getchunks` | M → S | `store.c` `server_export_acquire_locked` | No admitted file-data or storage fence RPC | storage |
| `raft_host.c:34982` `server_raft_host_getchunks` | M → S | `store.c` `server_export_put` | No admitted file-data or storage fence RPC | storage |
| `packer.c:212` `pk_propose` | S → M | `raft_host.c` `server_raft_host_pack_propose` | No packer worker or data operation here | storage |
| `packer.c:583` `pk_get_fragment` | S → M | `peer_pool.c` `server_peer_conn_get` | No packer worker or data operation here | storage |
| `packer.c:592` `pk_get_fragment` | S → M | `peer_pool.c` `server_peer_conn_drop` | No packer worker or data operation here | storage |
| `packer.c:596` `pk_get_fragment` | S → M | `peer_pool.c` `server_peer_conn_release` | No packer worker or data operation here | storage |
| `packer.c:655` `pk_base_run` | S → M | `raft_host.c` `server_raft_host_kv` | No packer worker or data operation here | storage |
| `packer.c:826` `pk_put_fragment` | S → M | `peer_pool.c` `server_peer_conn_new` | No packer worker or data operation here | storage |
| `packer.c:827` `pk_put_fragment` | S → M | `peer_pool.c` `server_peer_conn_get` | No packer worker or data operation here | storage |
| `packer.c:836` `pk_put_fragment` | S → M | `peer_pool.c` `server_peer_conn_drop` | No packer worker or data operation here | storage |
| `packer.c:841` `pk_put_fragment` | S → M | `peer_pool.c` `server_peer_conn_release` | No packer worker or data operation here | storage |
| `packer.c:893` `pk_probe` | S → M | `peer_pool.c` `server_peer_conn_new` | No packer worker or data operation here | storage |
| `packer.c:1167` `pk_segment` | S → M | `raft_host.c` `server_raft_host_kv` | No packer worker or data operation here | storage |
| `packer.c:1321` `pk_get_segfrag` | S → M | `peer_pool.c` `server_peer_conn_get` | No packer worker or data operation here | storage |
| `packer.c:1333` `pk_get_segfrag` | S → M | `peer_pool.c` `server_peer_conn_drop` | No packer worker or data operation here | storage |
| `packer.c:1337` `pk_get_segfrag` | S → M | `peer_pool.c` `server_peer_conn_release` | No packer worker or data operation here | storage |
| `packer.c:1758` `pk_group` | S → M | `raft_host.c` `server_raft_host_kv` | No packer worker or data operation here | storage |
| `packer.c:1772` `pk_group` | S → M | `raft_host.c` `server_raft_host_unresponsive_voters` | No packer worker or data operation here | storage |
| `packer.c:1776` `pk_group` | S → M | `peer_pool.c` `server_peer_is_down` | No packer worker or data operation here | storage |
| `packer.c:1902` `pk_group` | S → M | `raft_host.c` `server_raft_host_pack_leader` | No packer worker or data operation here | storage |
| `packer.c:2055` `pk_main` | S → M | `raft_host.c` `server_raft_host_group_commit` | No packer worker or data operation here | storage |
| `packer.c:2078` `pk_main` | S → M | `raft_host.c` `server_raft_host_pack_leader` | No packer worker or data operation here | storage |
| `packer.c:2108` `pk_main` | S → M | `efsd.c` `server_shutdown_fault_park` | No packer worker or data operation here | storage |
| `packer.c:2171` `server_packer_compact_request` | S → M | `raft_host.c` `server_raft_host_pack_leader` | No packer worker or data operation here | storage |
| `put_orphan.c:88` `server_put_orphan_delete` | S → M | `raft_host.c` `server_raft_host_put_orphan_proof` | No put_orphan worker or data operation here | storage |
| `put_upload.c:115` `put_upload` | S → M | `efsd.c` `server_stop_requested` | No put_upload worker or data operation here | storage |
| `put_upload.c:124` `put_upload` | S → M | `raft_host.c` `server_raft_host_submit` | No put_upload worker or data operation here | storage |
| `put_upload.c:182` `put_upload` | S → M | `efsd.c` `server_stop_requested` | No put_upload worker or data operation here | storage |
| `put_upload.c:228` `server_rebuild_put_parts` | S → M | `raft_host.c` `server_raft_host_degraded_check` | No put_upload worker or data operation here | storage |
| `put_upload.c:296` `server_data_prove` | S → M | `raft_host.c` `server_raft_host_submit` | No put_upload worker or data operation here | storage |
| `reclaim.c:539` `segment_acceptable` | S → M | `raft_host.c` `server_raft_host_pack_object` | No reclaim worker or data operation here | storage |
| `reclaim.c:1121` `recover_walk` | S → M | `raft_host.c` `server_raft_host_inode_reaped` | No reclaim worker or data operation here | storage |
| `reclaim.c:1159` `recover_main` | S → M | `raft_host.c` `server_raft_host_active` | No reclaim worker or data operation here | storage |
| `recovery.c:379` `rv_raft` | S → M | `raft_host.c` `server_raft_host_recovery_group` | No recovery worker or data operation here | storage |
| `recovery.c:389` `rv_raft` | S → M | `raft_host.c` `server_raft_host_recovery_prove` | No recovery worker or data operation here | storage |
| `recovery.c:428` `rv_inventory` | S → M | `raft_host.c` `server_raft_host_recovery_group` | No recovery worker or data operation here | storage |
| `recovery.c:436` `rv_inventory` | S → M | `raft_host.c` `server_raft_host_recovery_scan` | No recovery worker or data operation here | storage |
| `recovery.c:491` `rv_mark` | S → M | `raft_host.c` `server_raft_host_degraded_check` | No recovery worker or data operation here | storage |
| `recovery.c:509` `rv_mark` | S → M | `raft_host.c` `server_raft_host_inode_reaped` | No recovery worker or data operation here | storage |
| `recovery.c:522` `rv_mark` | S → M | `raft_host.c` `server_raft_host_recovery_mark` | No recovery worker or data operation here | storage |
| `recovery.c:600` `rv_seg_state` | S → M | `raft_host.c` `server_raft_host_pack_state` | No recovery worker or data operation here | storage |
| `recovery.c:819` `rv_watch_pass` | S → M | `raft_host.c` `server_raft_host_degraded_check` | No recovery worker or data operation here | storage |
| `recovery.c:991` `server_recovery_start` | S → M | `thread.c` `efsd_pthread_create` | No recovery worker or data operation here | storage |
| `segment_rebuild.c:135` `sr_rpc` | S → M | `peer_pool.c` `server_peer_conn_get` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:148` `sr_rpc` | S → M | `peer_pool.c` `server_peer_conn_drop` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:157` `sr_rpc` | S → M | `peer_pool.c` `server_peer_conn_release` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:226` `sr_propose` | S → M | `raft_host.c` `server_raft_host_pack_propose` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:243` `server_segment_mark` | S → M | `raft_host.c` `server_raft_host_kv` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:357` `sr_audit_node` | S → M | `raft_host.c` `server_raft_host_gc_running` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:664` `server_segment_degraded_now` | S → M | `raft_host.c` `server_raft_host_kv` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:690` `server_segment_rebuild_pass` | S → M | `raft_host.c` `server_raft_host_kv` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:705` `server_segment_rebuild_pass` | S → M | `raft_host.c` `server_raft_host_gc_running` | No segment_rebuild worker or data operation here | storage |
| `segment_rebuild.c:746` `server_segment_rebuild_pass` | S → M | `raft_host.c` `server_raft_host_gc_running` | No segment_rebuild worker or data operation here | storage |
| `segment_store.c:74` `sg_get64` | S → M | `raft_host.c` `server_raft_host_pack_object` | No segment_store worker or data operation here | storage |
| `segment_store.c:82` `sg_get64` | S → M | `raft_host.c` `server_raft_host_pack_state` | No segment_store worker or data operation here | storage |
| `segment_store.c:314` `server_segment_put` | S → M | `raft_host.c` `server_raft_host_pack_state` | No segment_store worker or data operation here | storage |
| `segment_store.c:315` `server_segment_put` | S → M | `raft_host.c` `server_raft_host_pack_object` | No segment_store worker or data operation here | storage |
| `store.c:583` `server_gc_status` | S → M | `raft_host.c` `server_raft_host_ledger_count` | Read Raft counters for the heartbeat | misplaced |
| `store.c:606` `server_gc_status` | S → M | `raft_host.c` `server_raft_host_expiry_status` | Read Raft counters for the heartbeat | misplaced |
| `store.c:1621` `sync_fragment_parents` | S → M | `storage_roots.c` `server_storage_sync_parents_with` | No store worker or data operation here | storage |
| `store.c:3295` `compute_dir_usage` | S → M | `efsd.c` `server_stop_requested` | No store worker or data operation here | storage |
| `store.c:3311` `compute_dir_usage` | S → M | `storage_roots.c` `server_storage_metadata_path` | No store worker or data operation here | storage |
| `store.c:3340` `server_compute_usage` | S → M | `storage_roots.c` `server_storage_root_mode` | No store worker or data operation here | storage |
| `store.c:3898` `server_load_nodes` | S → M | `cluster.c` `server_heartbeat_apply_locked` | Apply restored peer liveness | misplaced |
| `store.c:3929` `server_rejoin_cluster` | S → M | `cluster.c` `server_join_cluster` | Contact a retained peer | misplaced |
| `store_nvme.c:37` `nvme_get` | S → M | `iostats.c` `efs_iostats_measure_us` | No store_nvme worker or data operation here | storage |
| `store_nvme.c:40` `nvme_get` | S → M | `iostats.c` `efs_iostats_add` | No store_nvme worker or data operation here | storage |
| `store_nvme.c:41` `nvme_get` | S → M | `iostats.c` `efs_iostats_measure_us` | No store_nvme worker or data operation here | storage |
| `writer.c:189` `run_job` | S → M | `iostats.c` `efs_iostats_now_us` | No writer worker or data operation here | storage |
| `writer.c:216` `run_job` | S → M | `iostats.c` `efs_iostats_measure_us` | No writer worker or data operation here | storage |
| `writer.c:234` `run_job` | S → M | `iostats.c` `efs_iostats_add` | No writer worker or data operation here | storage |
| `writer.c:235` `run_job` | S → M | `iostats.c` `efs_iostats_measure_us` | No writer worker or data operation here | storage |
| `writer.c:237` `run_job` | S → M | `iostats.c` `efs_iostats_now_us` | No writer worker or data operation here | storage |
| `writer.c:320` `slot_run_locked` | S → M | `iostats.c` `efs_iostats_now_us` | No writer worker or data operation here | storage |
| `writer.c:364` `slot_handoff` | S → M | `iostats.c` `efs_iostats_now_us` | No writer worker or data operation here | storage |
| `writer.c:368` `slot_handoff` | S → M | `iostats.c` `efs_iostats_now_us` | No writer worker or data operation here | storage |
| `writer.c:468` `submit_and_wait` | S → M | `iostats.c` `efs_iostats_now_us` | No writer worker or data operation here | storage |
| `writer.c:472` `submit_and_wait` | S → M | `iostats.c` `efs_iostats_now_us` | No writer worker or data operation here | storage |
| `writer.c:530` `server_writer_pool_start` | S → M | `thread.c` `efsd_pthread_create` | No writer worker or data operation here | storage |

## Inspect a closed source

Build with `make efs-meta-inspect`. Stop writers or use an immutable copy.
Run `./efs-meta-inspect KV-DIR` on a directory containing its MANIFEST,
segments and complete numbered WAL. Use `--unopened-bulk` only on the
original segment output of the bulk writer before its first open. It
requires at least one segment and no WAL file. Do not use that switch to
recover a store with a missing log. This MANIFEST has no WAL watermark
that could prove whether older WAL files were lost.

The inspector opens the files for reading. It does no log repair, orphan
collection, checkpointing or compaction. It reports each nonempty
(group, kind) in numeric order. Each winning live row contributes its key
and then its value in key order. Each field starts with its four-byte
big-endian length. The count is unsigned 64-bit. The checksum is BLAKE3.
An identity, a replicated membership row or a local record disqualifies
the source. A successful census does not validate allocator high-water
marks or certify a seed.

On a formed metadata member after an orderly stop with successful metadata
persistence, the owner checks the membership row for each assigned group
while holding the store lock. It refuses a missing group 0 record and
unreadable or divergent records before advancing the boot counter.
If only group 2 is missing, the member can start when the group 0 record
matches its identity exactly. The group 0 leader proposes the missing
record to group 2 again. A member never copies it locally.
The rule does not apply to an interrupted formation or an unclean stop.
The identity can legitimately run ahead of a joining member's local KV.
No new persistent marker distinguishes those states.

### Formation is a separate check

Before stopping a fresh three-member cluster, run `efs-mgmt raft-status HOST:PORT`
on each member. Wait for the same leaders and `formation_complete=1` on all
three distinct members. Each member checks both stored records against
its membership and waits for evidence of a completed local sync. A zero
means the check could not confirm both records at that moment. A write
still waiting for sync can also give zero. The first positive status
check writes one line in that member's log. Restart rules are unchanged.

In a three-member test the first stopped store held only group 0's
membership key, even though both groups had leaders and matching rows.
The original metadata-only check refused that copy.
In a fresh run the explicit `efs-mgmt mkfs` completed before the stop.
Both anchors were present and the intact store restarted. The fixture
in `tests/live/d173_missing_membership.py` checks the two keys directly.
The result does not prove that automatic formation alone always completes
or that a successful proposal has reached a particular follower.

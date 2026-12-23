# I8 server-side size inventory

Base commit `f86db27ba9b66eef43efcb406d64ad1793f29c61`.
Scope covers tracked files in `src/server`, `src/meta`, `src/kv`, `src/raft`,
`src/common`, and `src/mgmt`, including their subdirectories. The table lists
files over 2,000 physical lines and C function definitions over 200 physical
lines, ordered by descending line count.

File rows start at line 1. Function rows start at the definition's first line
and include its closing brace, blank lines, and comments. Branch counts include
`if`, `for`, `while`, `do`, `case`, `default`, `?:`, `&&`, and `||`.
Each `do … while` counts once, and switch arms are counted individually.
Deepest nesting counts nested conditionals, loops, and switches, with an
`else if` chain at one level and unbraced bodies included. The counts use
written source across conditional-compilation alternatives, excluding
preprocessor directives and macro expansions. Branch and nesting counts
apply to function rows.

| Item | File and line | Lines | Branches | Deepest nesting |
| --- | --- | ---: | ---: | ---: |
| `raft_host.c` (file) | `src/server/raft_host.c:1` | 35313 | — | — |
| `efs_mgmt.c` (file) | `src/mgmt/efs_mgmt.c:1` | 4323 | — | — |
| `metadata.c` (file) | `src/meta/metadata.c:1` | 4250 | — | — |
| `raft.c` (file) | `src/raft/raft.c:1` | 3935 | — | — |
| `store.c` (file) | `src/server/store.c:1` | 3935 | — | — |
| `kv_lsm.c` (file) | `src/kv/kv_lsm.c:1` | 3034 | — | — |
| `txn.c` (file) | `src/meta/txn.c:1` | 2649 | — | — |
| `packer.c` (file) | `src/server/packer.c:1` | 2192 | — | — |
| `efsd.c` (file) | `src/server/efsd.c:1` | 2189 | — | — |
| `server_handle_conn()` | `src/server/handler.c:166` | 1514 | 391 | 7 |
| `server_raft_host_submit()` | `src/server/raft_host.c:18467` | 985 | 536 | 5 |
| `main()` | `src/server/efsd.c:1363` | 827 | 208 | 4 |
| `server_raft_host_rename_at()` | `src/server/raft_host.c:29708` | 757 | 304 | 4 |
| `host_report_once()` | `src/server/raft_host.c:33413` | 577 | 173 | 4 |
| `publish_inner_as()` | `src/meta/meta_apply/publish.c:228` | 543 | 161 | 4 |
| `kv_compact_locked()` | `src/kv/kv_compact.c:529` | 493 | 139 | 4 |
| `cmd_status()` | `src/mgmt/efs_mgmt.c:384` | 403 | 112 | 4 |
| `server_raft_host_rmdir()` | `src/server/raft_host.c:26740` | 399 | 149 | 5 |
| `unlink_batch()` | `src/meta/meta_apply/namespace.c:139` | 379 | 113 | 3 |
| `server_raft_host_mkdir()` | `src/server/raft_host.c:26068` | 362 | 117 | 4 |
| `host_unlink_txn()` | `src/server/raft_host.c:27274` | 318 | 122 | 4 |
| `create_file_batch()` | `src/meta/meta_apply/create.c:89` | 314 | 88 | 3 |
| `host_truncate_lazy()` | `src/server/raft_host.c:28195` | 291 | 74 | 4 |
| `host_pub_pack_inner()` | `src/server/raft_host.c:31029` | 287 | 78 | 4 |
| `rotate_run()` | `src/raft/raft_log.c:811` | 280 | 84 | 4 |
| `host_create_ex()` | `src/server/raft_host.c:22154` | 280 | 114 | 3 |
| `host_pump()` | `src/server/raft_host.c:10502` | 277 | 74 | 4 |
| `host_propose_impl()` | `src/server/raft_host.c:7099` | 261 | 94 | 5 |
| `host_unlink_impl()` | `src/server/raft_host.c:27628` | 261 | 71 | 5 |
| `pk_group()` | `src/server/packer.c:1755` | 248 | 78 | 5 |
| `server_raft_host_start()` | `src/server/raft_host.c:16367` | 244 | 37 | 2 |
| `on_ae_req()` | `src/raft/raft.c:1788` | 242 | 72 | 5 |
| `efs_meta_apply_rename()` | `src/meta/meta_apply/namespace.c:849` | 239 | 63 | 4 |
| `server_raft_host_link()` | `src/server/raft_host.c:29251` | 239 | 71 | 3 |
| `efs_delegation_apply_attrs()` | `src/meta/delegation.c:427` | 217 | 104 | 4 |
| `host_query_thread()` | `src/server/raft_host.c:15628` | 212 | 72 | 5 |
| `apply_session_cmd()` | `src/server/raft_host.c:3515` | 209 | 84 | 3 |
| `host_hashed_create_txn()` | `src/server/raft_host.c:25827` | 208 | 83 | 3 |
| `mkdir_batch()` | `src/meta/meta_apply/create.c:558` | 207 | 47 | 3 |
| `send_ae()` | `src/raft/raft.c:1045` | 207 | 52 | 5 |
| `pk_segment()` | `src/server/packer.c:982` | 206 | 53 | 4 |
| `host_apply()` | `src/server/raft_host.c:4338` | 206 | 156 | 2 |
| `host_gc_thread()` | `src/server/raft_host.c:15099` | 202 | 29 | 3 |
| `efs_kv_lsm_view_export_from()` | `src/kv/kv_lsm.c:2799` | 201 | 54 | 3 |

# Alpha 1.0 — supported surface and effective settings (draft)

This reference lists the commands and settings intended for alpha 1.0.
**In** means part of the release scope, not that qualification is complete;
**out** means unsupported in alpha. Rows marked *proposed* still await a
decision. An unsupported command may still exist in the binaries.

For setup and everyday use, start with the [user guide](alpha-1.0-guide.md).

**Re-audited Nov 24 at devel `f6704c81d`** ([Stage 2 documents page](../status/2026-11/stage2-documents-20261124.md)):
43 `efs-mgmt` commands, 11 `efsd` options and 9 `efs-fuse` options are in
`include/efs/cli_help.h` and all are named here or in another user page
(`python3 tests/test_cli_docs.py`, PASS). Seven rows are still *proposed*;
the [recommendation per row](#proposed-rows-recommendation-for-the-user)
is at the end of this page. Nothing in it is decided until the user answers.

[Alpha guide](alpha-1.0-guide.md) · [POSIX subset](alpha-1.0-posix.md) ·
[Release notes draft](../release-notes/alpha-1.0.md) ·
[Findings](../status/2026-10/s-docs-alpha-1.0-20261024.md)

The alpha profile (A2) is: Linux FUSE client, RDMA or TCP, direct fragment
I/O, `.efs` commands on, background packing on, expiry governed by the
cluster expiry policy (off until an operator turns it on), containers
absent. Since A7 (D42) these are the only behaviors: fragment I/O is always
`O_DIRECT`, `.efs` follows the cluster commands-policy (on by default), and
expiry is in every build and follows the cluster expiry policy (D43; no
build switch, no environment variable; findings F7 and F8 closed).

## Binaries and scripts

| Surface | Alpha | Reason |
| --- | --- | --- |
| `efsd` | in | Storage and metadata daemon |
| `efs-fuse` | in | Linux FUSE client; the only client in alpha (decided Oct 22, W152) |
| `efs-mgmt` | in, the commands marked in below | Operator status and administration |
| `scripts/server.sh`, `scripts/client.sh` | in | Start, stop and mount wrappers with orderly-stop checks (`server_processes.py`, `client_processes.py`) |
| `efs-bench`, `blake3-bench` | out | [Developer measurement tools](benchmarks.md); no user workflow depends on them |
| `tests/cluster.sh`, devops and portal deployment scripts | out | Test-cluster harnesses, not shipped product; the portal is not in this repository |
| NFS re-export | out | Decided out of alpha (user, Oct 22; beta backlog W152); the switch is removed (D42) |
| macOS client | out | Decided out of alpha (user, Oct 22; W152) |
| Containers | out | Removed from devel (D37) |

## `efsd` arguments and options

| Argument or option | Alpha | Reason |
| --- | --- | --- |
| `efsd ADDR:PORT STORAGE` | in | Creates a cluster in fresh storage, or restarts the node of that store (K33) |
| `efsd --join [SEED] STORAGE` | in | Joins through SEED or local-subnet discovery, or restarts a joined store |
| `STORAGE` (1–24 roots, comma-separated) | in | Deployment input |
| `--listen ADDR:PORT` | in | A joiner's own endpoint; needed when it cannot be derived (several nodes on one host) |
| `--discovery-port N`, `--discover-on IFACE` | in | Deployment input for discovery (default UDP 17430; 0 turns it off) |
| `--quota SIZE` | in | Deployment input; default is the automatic safe quota |
| `--direct-io`, `--no-direct-io` | removed | Fragment I/O is always `O_DIRECT`; efsd refuses both flags and a root without `O_DIRECT` (D42) |
| `--meta-storage PATH` | in | Deployment input: Raft/KV on another root; it does not move an existing `mdraft/` |
| `--writers N` | out, *proposed* | Tuning switch (default 8), 0 to 64. The [settings page](../how-it-works/settings.md) calls it Justified (A8); the user has not decided (D46 item 8, question 6) |
| `--no-persist` | removed | Membership is always persisted; efsd refuses the flag (D42, finding F6) |
| `--perf`, `--strace` | out | Profiling; needs `perf`/`strace` and `ptrace_scope` 0; not a supported operation |
| `--help`, `--version` | in | |
| `--node-id`, `--addr`, `--port`, `--storage`, `EFS_MD_RAFT_N` | removed | Refused with an error naming the replacement (K33, W153) |

## `efs-fuse` arguments and options

| Argument or option | Alpha | Reason |
| --- | --- | --- |
| `efs-fuse NODE:PORT [NODE:PORT ...] MOUNTPOINT` | in | One address is enough; the client discovers the rest. There is one export and no export label |
| `-o OPTIONS` and other libfuse options (`-f`) | in, passed to libfuse unchanged | No EFS-specific mount option exists; only the defaults are qualified |
| `--stop MOUNTPOINT`, `--resume MOUNTPOINT` | in | Drain and stop control used by `client.sh stop` |
| `--stop MOUNTPOINT --force-discard` | in, explicit loss | Discards unresolved writes; for a client that cannot drain |
| `--help`, `--help-fuse`, `--version` | in | |
| `--perf`, `--strace` | out | Profiling only |
| `--bench`, `--bench-time`, `--bench-mib` | removed | Refused: the in-process client benchmark left the product binary; nothing used it (finding F5). Use `efs-bench` |

## `efs-mgmt` commands

| Command | Alpha | Reason |
| --- | --- | --- |
| `status` | in | Members, reachability, quota/usage, usable 2+1 capacity, cluster state, degraded chunks and packed segments, `Protection:`, abandoned uploads, build identity of every member, metadata leader placement; exits 1 with a member down |
| `raft-status` | in | Per-group term, commit, applied, voters and follower bound |
| `settings` | in | S4: effective settings of one node (`settings NODE:PORT`) or of a mounted client (`settings --mount MOUNTPOINT`); read-only (section below) |
| `kvdigest` | out, test/diagnostic | Test and diagnostic command. Per-key-kind count and digest of one Raft group's rows on one member, read between applies; run it on every member to check that the replicas hold identical rows (`NODE:PORT GROUP [KIND [AFTER_KEY_HEX]]`; test helper `assert_replicas_identical`). It scans the whole key-value store under the host lock: never run it against a loaded production member |
| `version`, `io-stats`, `gc-status` | in | Read-only diagnostics |
| `sync-status` | in, *proposed* | Read-only durability state per root, and the phase and result of a verified recovery after an unclean stop (K36) |
| `mkfs` / `raft-mkfs` | in | Optional: forms at once before automatic formation; afterwards a no-op |
| `commands-policy` | in | `.efs` is in the alpha profile; the durable versioned mask |
| `pack-compact` | in, *proposed* | Packing control: summary (`0`) or on-demand compaction of shared segments |
| `raft-resync` | in, *proposed* | Asynchronous recovery of an eligible, non-retired follower from its healthy leader snapshot, including W130/W165 halts; leader/retired targets refuse. Request acceptance is not completion; verify catch-up and readback ([runbook](alpha-1.0-guide.md#a-metadata-replica-halts-w130w165)) |
| `shrink-quota` | out, *proposed* | Reduces the running quota only; lost at restart; no migration. Use `--quota` |
| `raft-step-down` | out, *proposed* | Leader transfer used by the failover harness; no operator workflow |
| `data-commit` | out, *proposed* | Durability barrier; the orderly stop already runs it |
| `raft-change` | out | Manual voter change; K33 changes the voters itself, and a manual change leaves the default layout |
| `raft-dir`, `raft-session` and every `raft-<op>`: `raft-getattr`, `raft-lookup`, `raft-lookup-path`, `raft-create`, `raft-readlink`, `raft-unlink`, `raft-rmdir`, `raft-link`, `raft-setattr`, `raft-rename`, `raft-readdir`, `raft-publish`, `raft-getchunks`, `raft-append`, `raft-append-holders`, `raft-hold`, `raft-flock`, `raft-fcntl` | out | Debug commands that bypass FUSE and read or change metadata directly. Two of them are also operator tools in the alpha runbooks: `raft-session fence` resumes a failed mount-session revoke and fences a dead appender's session, and `raft-append-holders NODE:PORT INO` (K155) names the sessions that hold OPEN append rows on an inode so the operator can tell which session to fence (K129, [failure routes](../how-it-works/failure-routes.md#append-foreign-open)). They stay *out* as a general surface; whether those two move to *in* is not decided (see the recommendations below) |
| `add-node` | removed | Refused, naming `efsd --join`: one way to add a node (K33, finding F4) |
| `add-storage` | removed | Refused: a node's storage roots are fixed when its store is created; a restart with other roots is refused (finding F11) |
| `expiry-policy` | in | D43: `expiry-policy NODE:PORT cluster get` / `cluster set on\|off EXPECTED_VERSION` turns expiry on or off for the whole cluster at runtime (versioned like `commands-policy`, off by default); `get`/`set ROOT GENERATION ...` reads and sets a folder policy (set needs uid 0). Qualified by the `d5-expiry` gate |
| `expiry`, `expiry-status`, `expiry-clock`, `expiry-enable`, `expiry-id` | in | D43: path and deadline inspection, renewal, worker status, clock health and existing-file deadlines; refused (rc -16) while the cluster expiry policy is off |

`efs-mgmt` has no authentication: any host that reaches a daemon port can
run every command, including the mutating ones (finding F12; the user's
scope decision is still open, so this is the current state, not a
decision). Keep the cluster ports on a trusted network. A command the
build does not have (a misspelt name)
answers `Unknown command: NAME` and exits 1; the removed `add-node` and
`add-storage` are refused by name with the replacement and exit 2.

## `.efs` commands

| Command | Alpha | Reason |
| --- | --- | --- |
| `.efs/ls`, `.efs/find`, `.efs/stats`, `.efs/help` | in | D34/W91–W92; present on every mount while the cluster commands-policy allows it (mask 3, the default) and needs Python 3 on the client ([commands](efs-commands.md)); `EFS_COMMANDS` is removed (D42) |
| Expiry options of the commands | out | Rejected by the commands; the `.efs` commands neither set nor show expiry. Expiry itself ships through `efs-mgmt` (D43) |
| The former `.stats`/`.find` lookup-only files | removed | Replaced by `.efs/stats` and `.efs/find` (W92); `operations.md` still described `.stats` (finding F9, corrected) |

## Environment variables

Only the rows marked in are part of the alpha deployment surface. Everything
else is a documented internal tunable, observability setting or test hook.
A7 removed the A/B selectors; the remaining tuning/support decisions are
tracked in A8, not an invitation to restore alternate product behaviors.

| Variable | Side | Alpha | Reason |
| --- | --- | --- | --- |
| `EFS_TRANSPORT=auto\|tcp\|rdma` | both | in | Transport choice; default `auto` (logs the transport used); `rdma` refuses to start without a usable device |
| `EFS_RDMA_DEV`, `EFS_RDMA_GID_INDEX` | both | in | RDMA device and RoCE GID selection |
| `EFS_COMMANDS`, `EFS_COMMANDS_SERVER`, `EFS_EXPIRY`, `EFS_FUSE_EXPORT` | both | removed | Refused at startup (D42, D43): `.efs` follows `efs-mgmt commands-policy`; expiry follows `efs-mgmt expiry-policy NODE:PORT cluster` (the refusal names it); NFS re-export is not in alpha |
| `EFS_CLIENT_META_MB`, `EFS_DCACHE_HARD_BYTES`, `EFS_DCACHE_DRAIN_BYTES`, `EFS_DCACHE_READ_BYTES`, `EFS_DCACHE_BYTES`, `EFS_NUMA_NODE` | client | in (A8) | Client memory sizing and NUMA placement; bounded, defaults are the qualified values ([A8](../status/2026-11/a8-tunables-20261110.md)) |
| `EFS_CLIENT_CONNS_PER_NODE`, `EFS_RDMA_BUFS`, `EFS_READ_MAP_TTL_MS`, `EFS_RESOLVE_MS`, `EFS_CLIENT_VIEW_POLL_MS`, `EFS_REPORT_MAX_RECORDS`, `EFS_REPORT_MAX_BYTES`, `EFS_REPORT_ADMIT_MS` | client | removed (A8) | Refused at startup; built-in values |
| `EFS_QUERY_DISK_MAX_MIB`, `EFS_QUERY_DISK_TOTAL_MIB`, `EFS_QUERY_DISK_RESERVE_MIB`, `EFS_QUERY_EXPORT_MAX_MS`, `EFS_QUERY_REFRESH_MS` | server | in | Query-cache sizing and refresh interval (a large namespace may need them; the refresh interval is justified operator configuration under A8) |
| `EFS_PACK_*`, `EFS_REBUILD_PER_PASS`, `EFS_DIR_SPREAD_MIN`, `EFS_PUT_SYNC_MS`, `EFS_REPORT_RECEIPT_JOIN_MS` | server | removed (A8) | Refused at startup; built in, or `EFS_FAULT_*` hooks in test builds (the packer waits, the directory spread); D37 allows no setting that disables the packer |
| `EFS_READ_PREFETCH`, `EFS_FUSE_SPLICE_READ`, `EFS_METADATA_BALANCE`, `EFS_QUERY_BACKEND`, `EFS_KV_BLOOM`, `EFS_RAFT_BATCH_NOOP`, `EFS_RAFT_BATCH_OVERLAP`, `EFS_UNMOUNT_REVOKE`, `EFS_RDMA_FIRST` | both | removed | Refused at startup (D42); one built-in behavior each. `EFS_RDMA_FIRST` is now `EFS_RDMA_TRACE=1` (diagnostics only) |
| `EFS_READ_VERIFY` | client | removed | The client re-hash is built in (D42 GET-path audit); a set value stops efs-fuse |
| `EFS_RAFT_APPLIED_INTERVAL_MS` | server | in (A8) | Checkpoint cadence (10..1000 ms) |
| `--writers N` (efsd option) | server | *proposed* | Durable I/O workers (0..64): the [settings page](../how-it-works/settings.md) calls it Justified (A8), the efsd table above says "out, proposed". The two pages no longer contradict each other: both say it awaits the user's answer (question 6) |
| `EFS_GC_BACKLOG_IDLE_MS` | server | removed (A8) | Refused at startup; 20 ms built in |
| `EFS_FAULT_GC_DISABLE` | server | out | Test builds only (`EFS_FAULTS=1`); was `EFS_GC_DISABLE` |
| `*_DBG`, `*_TRACE`, `*_PROF`, `*_OBS`, `EFS_LOG_TS`, `EFS_PERF_*`, `EFS_STRACE_*` | both | out | Observability and profiling |
| `EFS_FAULT_*` | both | out | Test builds only; a normal build names them as ignored at startup (W149) |
| `EFS_FUSE_LOG`, `FUSE_THREAD_STACK`, `MALLOC_ARENA_MAX` | `client.sh` | in, wrapper defaults | The wrapper sets the last two when unset |

The [power-user page](power-user.md) describes most of these variables; its
descriptions are not a support statement.

## S4 — effective settings

**Status: implemented (W122, D46 item 3); evidence in
[S4 effective settings](../status/2026-10/s4-effective-settings-20261030.md).**
`efs-mgmt settings NODE:PORT` lists the node's effective settings, one line
per setting, from the values the daemon recorded when it read them; the
[A6 inventory](../how-it-works/settings.md) is the list of
what is covered (the 9 deployment inputs and the numeric tunables, plus the
active policies, the transport and the build). The command is read-only and
has no write form.

```text
# daemon settings; observability (34) and fault/test hooks (62) are not listed (127.0.0.1:17432)
build                  efsd v… (branch …, built … on …)   -      built-in     build
…
EFS_RAFT_APPLIED_INTERVAL_MS   50   100   environment   numeric tunable
--writers              2       8       command line  numeric tunable
commands-policy        mask=3 version=0   mask=3 version=0   policy   policy
```

Columns (tab separated): name, effective value, default, provenance, kind.
Provenance is `built-in` (the default is in force), `environment` (the
variable is set and the daemon accepted it; a value outside the allowed
range is logged and the default shows as `built-in`), `command line`,
`automatic` (the daemon chose: transport `auto`, the RDMA device and GID
index) or `policy` (a cluster policy). Rows are sorted by kind, then name.
The header line says how many observability and fault/test settings the
listing leaves out. The page is one reply of at most 8 KiB; the command
exits non-zero when the node refuses, cannot be reached or the reply is
truncated, or when a cluster policy cannot be read.

| What | Where the operator sees the effective value |
| --- | --- |
| Deployment inputs and numeric tunables of the daemon (`EFS_*`, `--writers`) | `efs-mgmt settings NODE:PORT` |
| Cluster `.efs` policy and cluster expiry policy (with their versions) | `efs-mgmt settings NODE:PORT` (rows `commands-policy`, `expiry-policy`); `commands-policy get` and `expiry-policy cluster get` still answer alone |
| Durability window | `efs-mgmt settings NODE:PORT` (`durability-window`); `sync-status` adds per-root state and recovery |
| Transport (TCP, or RDMA and its device) and build identity | `efs-mgmt settings NODE:PORT` (`transport`, `build`); `--version`, `efs-mgmt version NODE:PORT` |
| Endpoint, storage roots, quota, usage, membership, voters | `efsd` startup lines, `efs-mgmt status`, `efs-mgmt raft-status` (unchanged) |
| The client's own settings (budgets, connection pool, transport, direct I/O) | `efs-mgmt settings --mount MOUNTPOINT` on the host that has the mount |

A setting that is read lazily (the RDMA receive buffers and the packing
tunables on a node that has not packed yet) shows the environment text, or
the default, until its first read. Direct I/O is always on; the `direct-io`
row says so and has no environment variable.

**Client listing: `--mount`, not a `.efs` file.** `.efs` exists on a mount
only while the cluster commands policy enables it, and the file would need a
new virtual-file path in the FUSE layer. The client already serves a private
control socket for `efs-fuse --stop`; `settings` is one more command on it
(the socket is mode 0600, owner only), so the listing works whether or not
`.efs` is enabled and is read by the same user who mounted.

Removed settings (A6, `docs/how-it-works/settings.md`) such as `EFS_FEATURES_TTL_MS`, `EFS_QUERY_CATALOG_MIB`, `EFS_GC_DISABLE` and `EFS_KV_COMPACT_DIE` are not settings any more: efsd and efs-fuse stop with a message naming one that is still set.

## Proposed rows: recommendation for the user

Seven rows are *proposed*. This page does not decide them. Each line is a
recommendation from the Nov 24 audit, with what changes if the answer is the
other one. The run-map question is 6.

| Row | Recommendation | Why, from the code and tests today | If the answer is the other way |
| --- | --- | --- | --- |
| `efsd --writers N` | in, as justified operator configuration (bounded 0..64) | The settings page justifies it (A8); `scripts/qualify_matrix.json`, the daemon tests (`tests/k33_daemons.py`, 2) and the soak profile use it; `0` runs durable I/O inline and is used by the leak gate only | Out: change the settings page to "test-only", drop the `--writers` row from `efs-mgmt settings`, and refuse a value other than the default outside `EFS_FAULTS` builds (product change; not done here) |
| `sync-status` | in | Read-only; the only view of the verified recovery after an unclean stop (K36, release note L28); the guide uses it twice and 6 tests run it | Out: the guide's restart section and L28 lose their check command |
| `pack-compact` | in | Packing is on by default and this is its only operator control (summary, on-demand compaction); 5 tests run it. Task Z (Oct 28) proposed *out* and D46 item 8 adopted neither; this recommendation differs from Task Z's | Out: the guide line and the packing tests keep working; operators cannot force compaction |
| `raft-resync` | in | The W130/W165 halt runbook depends on it (the guide names it three times; 6 tests) | Out: the halt runbook has no recovery step and every halt needs a restart or a rebuilt member |
| `shrink-quota` | out | Lowers the running quota only and is lost at restart; `--quota` is the supported way (the guide and `operations.md` mention it and would be edited) | In: describe the loss at restart as a limit |
| `raft-step-down` | out | Used by the failover harness; no operator workflow needs it (`operations.md` lists it once as a debug command) | In: add a runbook step that uses it |
| `data-commit` | out | The orderly stop already runs it; neither guide nor `operations.md` names it | In: document when an operator would run it |

Not among the seven, found in this audit: `raft-session fence` and
`raft-append-holders` are listed *out* with the other debug commands, yet
the K129 runbook (decided Nov 21: a dead appender is fenced by the operator
only, no session expiry in alpha) needs both. Recommendation: list them as
*in* for those two uses. It is a new row for the user, not a change made here.

## Qualification and history

Current acceptance and unresolved defects are tracked in the
[release checklist](../status/alpha-1.0-2plus1-checklist.md).
The [October source audit](../status/2026-10/docs-audit-20261027.md) and
[earlier live audit](../status/2026-10/docs-audit-20261025.md) apply to their
recorded builds. Documentation edits do not rerun those gates.

# Security Triage Report: EFS `v1.0.5.0-alpha`

- **Tag:** `v1.0.5.0-alpha`
- **Commit SHA:** `88f7d5aac6b9578c4b707893cba103d18a338fb3`
- **Previous release tag:** `v1.0.4-alpha` (`eb7441bb28df4ae4049e27031dc7791b52ce6124`)
- **Delta reviewed:** 103 files under `src/`, `include/`, and `Makefile` (+7209 / -2971)
- **Date:** 2027-01-02
- **Scope:** Fast, high-signal vulnerability triage prioritizing the `v1.0.4-alpha..v1.0.5.0-alpha` delta plus a grep-driven sweep of the full tagged tree and Makefile hardening review.

## Verdict

**Not safe on untrusted networks; safe only on an isolated, trusted cluster network. No new critical or high memory-corruption bugs were found in the `1.0.4 -> 1.0.5.0` delta.**

All Critical and High findings are inherited architectural issues (zero transport authentication/encryption and a 3 GiB pre-HELLO TCP allocation). Two of the three pre-existing issues noted in earlier `astra/meta-105` reviews are fixed in this tag (`protocol.c` oversized compact-inode draining and `tests/test_gc_status_expiry.py` protocol 35 update); the third (`kv_lsm.c:3171` world-readable snapshot temp file without `O_NOFOLLOW`/`O_EXCL`) remains present alongside several similar file-creation sites.

---

## Findings

### [CRITICAL] C1: Unauthenticated RPC surface exposing Raft consensus, destructive admin/GC ops, and arbitrary filesystem access
- **Status:** Inherited from `v1.0.4-alpha` (extended by new protocol 35 / metadata-only RPC paths)
- **Confidence:** High
- **Location:** `include/efs/protocol.h:520-528`, `src/common/protocol.c:1100-1160`, `src/server/handler.c:488-2040`
- **Trigger:** Unauthenticated network client able to reach an `efsd` TCP or RDMA listener.
- **Scenario:** `efs_decl_gate_frame()` (`protocol.c:1100`) accepts any `CLIENT_HELLO` carrying magic `"EFSP"` and `EFS_PROTOCOL_VERSION` (35). Setting `EFS_HELLO_F_SERVER` (`1ull`) or `EFS_HELLO_F_ADMIN` (`2ull`) with `cluster = 0` clears `g->limited` and sets `g->server = 1` (`protocol.c:1126-1127`); the server also echoes its own `member_cluster` ID in `CLIENT_HELLO_REPLY`. (`protocol.h:523` explicitly notes `/* Not authentication. */`).
- **Impact:** Any network-reachable attacker can inject raw Raft messages (`EFS_MSG_RAFT`, `handler.c:1936`), submit metadata commands or trigger `mkfs` (`EFS_MSG_RAFT_MKFS`, `handler.c:1941`), force leader step-down/resync (`handler.c:1983-1990`), delete fragments/inodes/segments via GC and orphan-delete RPCs (`handler.c:920-1065`), shrink node quotas (`handler.c:1403`), read/write raw chunks and segments, and perform arbitrary filesystem mutations with caller-supplied `uid`/`gid`.
- **Evidence:** `src/common/protocol.c:1126-1127` sets `g->server` and `g->limited` directly from untrusted `h.features`; `src/server/handler.c:499` passes `decl.server` to `server_raft_host_from_member()`.
- **Fix:** Add mutual TLS (mTLS) or authenticated transport encryption for TCP/RDMA; authenticate cluster members and `efs-mgmt` with cryptographic identities rather than self-declared `CLIENT_HELLO` flags; until implemented, enforce strict L3/firewall isolation so `efsd` ports are unreachable from untrusted hosts.

### [HIGH] H1: Unauthenticated 3 GiB heap allocation per TCP connection before `CLIENT_HELLO` (remote OOM DoS)
- **Status:** Inherited from `v1.0.4-alpha`
- **Confidence:** High
- **Location:** `include/efs/protocol.h:25`, `src/server/handler.c:430-465`, `src/common/protocol.c:273`
- **Trigger:** Unauthenticated network client (before `CLIENT_HELLO`).
- **Scenario:** `EFS_MSG_MAX_LEN` is `3072u * 1024 * 1024` (3 GiB). In `server_handle_conn()` (`handler.c:430-465`), the server reads a 4-byte length `len` and 1-byte `type`, then immediately calls `payload = malloc(payload_len)` (`handler.c:455`) and blocks in `efs_recv_all()` (`handler.c:460`) *before* `efs_decl_gate_frame()` checks `CLIENT_HELLO`. The client-side `efs_recv_msg()` (`protocol.c:273`) has the same 3 GiB single-shot `malloc`.
- **Impact:** Sending 5 bytes (4-byte length + 1-byte type) on a small number of concurrent TCP connections (up to `EFS_SERVER_MAX_CONNS`) forces `efsd` to allocate multi-GiB buffers and hold worker threads blocked, enabling trivial remote OOM-kill or memory exhaustion.
- **Evidence:** `src/server/handler.c:431` checks `len > EFS_MSG_MAX_LEN`, line 455 calls `malloc(payload_len)`, and line 488 calls `efs_decl_gate_frame()`.
- **Fix:** Before `decl.declared` is set, cap accepted frame length to `1 + sizeof(struct efs_msg_client_hello)` (25 bytes) and set a short `SO_RCVTIMEO`. After declaration, enforce per-opcode maximum payload sizes before allocating, and stream multi-hundred-MiB payloads in bounded chunks.

### [MEDIUM] M1: World-readable (`0644`) state/WAL/snapshot files and predictable temp files opened without `O_NOFOLLOW`/`O_EXCL`
- **Status:** Inherited from `v1.0.4-alpha` (pattern still present in `kv_lsm.c` and across `store.c`, `reclaim.c`, `raft_host.c`, `kv_wal.c`)
- **Confidence:** High
- **Location:**
  - `src/kv/kv_lsm.c:3171` (`view_export`: `open(tmp, O_CREAT | O_TRUNC | O_WRONLY, 0644)` — pre-existing `astra/meta-105` finding still present)
  - `src/server/store.c:2348` (`put_sync_record_beside`, `0644`), `src/server/store.c:2575` (`0644`), `src/server/store.c:259` (`usage_save`: `fopen(tmp, "wb")` with default umask, no `O_NOFOLLOW`, no `fsync` before `rename`)
  - `src/server/reclaim.c:262, 292` (`0644`, no `O_NOFOLLOW`/`O_EXCL`)
  - `src/server/raft_host.c:5389, 10238, 11562`, `src/kv/kv_wal.c:391, 810`, `src/server/cluster.c:358`, `src/server/member_store.c:226` (has `O_NOFOLLOW`, still `0644`)
- **Trigger:** Local unprivileged user on an `efsd` host.
- **Scenario:** Storage/metadata directories are created with `0755` and internal metadata snapshots, WALs, reclaim journals, durability records, and member state files are created with `0644`. Predictable `.tmp`/`.new` paths are opened with `O_CREAT | O_TRUNC` without `O_NOFOLLOW | O_EXCL`.
- **Impact:** Local users on the host can read filesystem metadata snapshots, WAL entries, and cluster state; if a local attacker has write access to a storage/temp directory, predictable temp files will follow a planted symlink and truncate/overwrite an arbitrary target file owned by the `efsd` user.
- **Evidence:** Direct `open(..., O_CREAT | O_TRUNC, 0644)` calls at the lines cited above.
- **Fix:** Create storage/metadata directories with `0700` and internal files with `0600`. Open temporary files with `O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC` (or `mkstemp()`, as `src/server/put_fence.c:165` already does).

### [MEDIUM] M2: Missing compiler and linker hardening flags in release `Makefile`
- **Status:** Inherited from `v1.0.4-alpha`
- **Confidence:** High
- **Location:** `Makefile:27-33, 51`
- **Trigger:** Build-time configuration (increases impact of any future memory-corruption bug).
- **Scenario:** `CFLAGS` sets `-O3 -g -fno-omit-frame-pointer -march=native -mtune=native -std=c99 -Wall -Wextra -D_GNU_SOURCE -Wno-stringop-truncation -Wno-format-truncation`, and `LDFLAGS` sets `-lpthread -lm -ldl -libverbs`.
- **Impact:** Binaries are built without explicit `-fstack-protector-strong`, `-D_FORTIFY_SOURCE=2` (or `3`), `-fPIE`/`-pie`, full RELRO (`-Wl,-z,relro,-z,now`), or `-Werror=format-security`, and truncation warnings are globally suppressed.
- **Evidence:** `Makefile:27-33` and `Makefile:51`. (Only `Makefile:1637` references `_FORTIFY_SOURCE`, via `-U_FORTIFY_SOURCE` for a unit-test `memcpy` wrapper.)
- **Fix:** Add `-fstack-protector-strong -D_FORTIFY_SOURCE=2 -fPIE -Werror=format-security` to `CFLAGS` and `-pie -Wl,-z,relro,-z,now` to `LDFLAGS`, and remove `-Wno-stringop-truncation -Wno-format-truncation` once clean.

### [LOW] L1: Shell command injection via `system()` / `popen()` in benchmark binaries
- **Status:** Inherited from `v1.0.4-alpha` (present in `efs_bench.c` which grew by +514 lines in `1.0.5.0`)
- **Confidence:** High
- **Location:** `src/client/efs_bench.c:1456, 2206`, `src/bench/bench_local.c:213, 224`, `src/bench/kv_model.c:403`
- **Trigger:** Local user controlling `EFS_PERF_PATH` or the benchmark binary's path.
- **Scenario:** `efs_bench.c` and `bench_local.c` read `EFS_PERF_PATH` and interpolate it inside single quotes into a shell string passed to `system(cmd)`. `kv_model.c:403` interpolates `readlink("/proc/self/exe")` into single quotes passed to `popen(cmd, "r")`.
- **Impact:** A path containing a single quote (`'`) breaks out of quoting and executes arbitrary shell commands under the benchmark process's privileges. Not present in `efsd` or `efs-mgmt`.
- **Evidence:** `snprintf(cmd, sizeof(cmd), "perf report ... -i '%s' > '%s' 2>/dev/null", perf_path, report); system(cmd);` at `efs_bench.c:1452-1456, 2202-2206`.
- **Fix:** Replace `system()`/`popen()` with `fork()` + `execvp()` and `dup2()` (matching `src/common/recorder_start.h:52`).

### [LOW] L2: Unchecked `fwrite`/`fsync` and non-atomic in-place overwrite in `server_save_nodes()`
- **Status:** Inherited from `v1.0.4-alpha`
- **Confidence:** High
- **Location:** `src/server/meta_nodes.c:175-193`
- **Trigger:** Disk full / I/O error / crash during cluster node table persistence.
- **Scenario:** `server_save_nodes()` opens `nodes` directly with `fopen(path, "wb")` (truncating the existing file in place), ignores the return values of `fwrite()`, `fflush()`, `fsync(fileno(f))`, and `fclose()`, and does not `fsync` the parent directory.
- **Impact:** A crash or write error mid-save can leave a truncated/corrupt `nodes` file silently persisted.
- **Evidence:** `src/server/meta_nodes.c:175-193`.
- **Fix:** Write to a sibling temp file with `0600`, check all write/fsync/close returns, atomically `rename()`, and `fsync` the parent directory.

### [INFO] I1: Unauthenticated UDP discovery responder bound to `INADDR_ANY`
- **Status:** Inherited from `v1.0.4-alpha`
- **Confidence:** High
- **Location:** `src/server/discovery.c:199-255`
- **Trigger:** Any host on the local L2 / UDP-reachable network.
- **Scenario:** `efs_disc_responder_start()` binds a UDP socket on `INADDR_ANY` with `SO_BROADCAST` and responds to any valid probe with node/cluster discovery info. Probe decoding and reply encoding are bounds-checked (`EFS_DISC_ANSWER_MAX`), so there is no memory-safety issue, only unauthenticated topology disclosure.
- **Fix:** Allow disabling UDP discovery or binding it to a specific cluster interface in production deployments.

---

## Pre-Existing `astra/meta-105` Pattern Check

| Pattern | Status in `v1.0.5.0-alpha` | Evidence |
|---|---|---|
| TCP `efs_recv_msg` not draining oversized compact-inode body on error | **Fixed** | `src/common/protocol.c:262-265` drains via `recv_drain(fd, plen)` before returning `EFS_ERR_PROTO`. |
| Snapshot export temp file opened with `O_CREAT|O_TRUNC`, `0644`, no `O_NOFOLLOW`/`O_EXCL` | **Still present** (see M1) | `src/kv/kv_lsm.c:3171` |
| `tests/test_gc_status_expiry.py` protocol-version mismatch | **Fixed** | `tests/test_gc_status_expiry.py:21-22` expects and replies with protocol `35`, matching `EFS_PROTOCOL_VERSION 35u` (`include/efs/protocol.h:520`). |

---

## Verified Clean Areas (Grep Sweep & Delta Check)

- **Fault-injection hooks (`EFS_FAULT_*`):** All 149 `getenv`/`env_on` references to `EFS_FAULT_*` across `src/` are guarded by `#if EFS_FAULTS` (0 unguarded in default release builds; `efsd.c:1703` also logs ignored fault env vars via `efs_faults_env_ignored`).
- **RDMA memory registration:** All `ibv_reg_mr()` and `qp_access_flags` sites (`src/common/rdma.c:1144, 1181, 1502`) use `IBV_ACCESS_LOCAL_WRITE` only — no remote read/write/atomic access flags.
- **TCP listen address:** `src/server/efsd.c:1882` explicitly rejects `0.0.0.0` (`INADDR_ANY`) for the daemon's TCP endpoint.
- **Unsafe string / format functions:** No `gets()` or `sprintf()`/`vsprintf()` calls in `src/`; all non-literal `strcpy()` calls checked (`efs_mgmt.c:3851`, `network.c:212`, `inode_rpc.c:2034`, `store.c:1542,1666,3448`, `readdir.c:272,275`, `put_fence.c:145,159`) are length-checked or bounded. No user-controlled non-literal format strings found.
- **Path / component validation:** `efs_inode_component()` (`include/efs/compact_inode.h:69`) and `raft_host.c:19626, 19673` reject NUL, `/`, `.`, and `..`.
- **Hardcoded secrets:** None found.

---

## What Was Verified vs. Reasoned

- **Verified by compilation / execution on macOS (arm64):**
  - `tests/test_compact_inode.c` + `src/wire/wire.c` compiled with `clang -Wall -Wextra -Wformat=2 -fsanitize=address,undefined` and passed.
  - `tests/test_rdma_message.c` + `src/common/rdma_message.c` compiled with `clang -Wall -Wextra -Wformat=2 -fsanitize=address,undefined` and passed.
  - `clang --analyze -Wall -Wextra -Wformat=2` run on 12 portable files: `protocol.c`, `rdma_message.c`, `wire.c`, `member_store.c`, `reclaim.c`, `storage_none.c`, `put_fence.c`, `raft.c`, `kv_lsm.c`, `discovery.c`, `efs_mgmt.c`, and `handler.c`. Result: 0 true-positive memory/format bugs (2 dead-store warnings in `include/efs/cli_help.h:37`; 2 inspected false positives in `protocol.c:791` and `not_running_reply.h:105`).
- **Verified by static inspection / grep / git diff only (Linux-only headers/APIs):**
  - `src/server/store.c` (`sys/vfs.h`), `src/server/efsd.c`, `src/server/raft_host.c`, `src/common/rdma.c` (`libibverbs`), `src/client/efs_fuse/` (`fuse3`).

## Out of Scope

- Full Linux build, cluster/RDMA/POSIX test execution, fuzzing, and line-by-line audit of all 347 files (e.g., deep Raft/LSM state-machine logic or cryptographic/BLAKE3 implementation in `deps/blake3`).

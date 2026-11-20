# U4 / K114: READDIR transport retry candidate; remaining identities blocked

Verdict: **LOCAL REGRESSION PASS; LINUX QUALIFICATION NOTRUN; U4 INCOMPLETE**.
This is task-specific evidence, not a K114 disposition or merge recommendation.
No K row, status README, ledger, historical evidence, devel or remote branch changed.

## Source and scope

Base `00d306feaf35400913ce9c24749470b11b858164`; tested implementation commit
`6c962dc0a6d5b948d988925ac95dfcce5955e07c`, branch
`u4-request-identities-20261118`. The later evidence/graph commit does not change
these tested production/test bytes. `work/raw/tested-source.json` outside this
repository records full SHA256s and byte equality against that commit for the
client source, relevant tests/recipe/catalogue and every tracked include file.

Only production symbol changed: `efs_client_rpc_readdir_cur` in
`src/client/inode_rpc.c`. A failed send/receive now forgets the failed leader,
selects another voter, pauses within the existing 16-attempt bound, and repeats
from the unchanged name/source cookie. Each receive calls the silent-peer hook.
Nothing publishes entries, count, done or cookie until a complete validated
successful reply. The caller deadline still applies. Protocol failures fail
closed rather than being retried. READDIR obtains fresh server page proofs;
there is no mutation receipt and no snapshot across successive pages. No wire,
log, store or session encoding changed. No budget was increased.

Recipe: `make test` includes `python3 tests/test_u4_readdir_retry.py`; its new
5-second catalogue ceiling matches the existing deterministic K114 harnesses,
with Linux qualification explicitly unmeasured. No setting is added. The client
guide documents the page semantics. Existing boundary tests and K114's hook-site
allowlist now accept the newly retried site.

## Environment, commands and results

Local Darwin 25.6 arm64, Apple clang 21.0.0. Actual function text is compiled
with transport seams, current protocol/header validation and allocator. One
initial member, one replacement member, directory inode 42, a two-entry output
buffer, input source 3 / name `middle`. No daemon, live Raft, disk store, mount,
network transport, RDMA, data I/O or quota fixture. No timing claim.

Run from the tested checkout:

```
python3 tests/test_u4_readdir_retry.py
python3 tests/test_readdir_reply_boundary.py
python3 tests/test_readdir_collection.py
python3 tests/test_readdir_source_cursor.py
python3 tests/test_readdir_migration_race.py
EFS_TEST_SANITIZE=1 python3 tests/test_u4_readdir_retry.py
EFS_TEST_TSAN=1 python3 tests/test_u4_readdir_retry.py
python3 tests/test_k114_read_sites.py getchunks
python3 tests/test_k114_read_sites.py query
python3 tests/test_k114_read_sites.py pinned
python3 tests/test_k114_read_sites.py report
python3 tests/test_k114_read_sites.py mkdir
python3 tests/test_k114_read_sites.py bounded
make all
make test
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
python3 tests/test_graph_community_labels.py
```

The first thirteen commands PASS. The new regression covers lost reply with a
partial payload, failed send, identical request bytes/cursor on another voter,
malformed replacement frame, 16-attempt exhaustion and deadline expiry; errors
retain all output. ASan/UBSan and TSan here instrument this harness only, **not
the full product**. Both make commands exit 2 at unchanged Linux-specific
`src/common/log_ts.c` (`cookie_io_functions_t`, `fopencookie` unavailable).
No test suite success is inferred from that build failure.

Canonical graph rebuild PASS: 20,994 nodes, 88,821 edges, eight known-bug checks.
Coverage limits reported: protocol.h partial syntax extraction at line 383,
83 files without modeled symbols and 2,311 unresolved calls. Graph validation
results PASS (13 tests and four label tests), retained separately; graph edges are navigation, not runtime proof.

## Baseline and mutants

To retain a run, set `EFS_U4_RAW_DIR` to a new directory outside Git. The test
records compiler/run arguments, build/run exits, generated C and executable
SHA256s. `EFS_U4_SOURCE` selects explicit alternate `inode_rpc.c` bytes.
Recreate the baseline with
`git show 00d306feaf35400913ce9c24749470b11b858164:src/client/inode_rpc.c`.
Mutants use the tested candidate, replacing only within
`efs_client_rpc_readdir_cur`: (1) remove its `efs_client_conn_await_reply` call;
(2) remove the `attempt < 15` pause/goto block at `transport_retry`.
Run the same test with each source. All three compile successfully and abort
with assertion exit -6; no timeout or compiler error counts as a kill.
Candidate, ASan/UBSan and TSan all return 0.

| Source | Full inode_rpc.c SHA256 | Executable SHA256 |
|---|---|---|
| candidate | cc5e80a70c4e96a2e8fc90b90000570f66c63478dab4f485b9e2d1ebe9efed4b | 6b996b009bcc7eef3be15c0a5a70e1e34f08b34f4f28ef4e4b4c12c6f337591f |
| baseline | a6069ae42fe24991bc3407fedc3c7228f5fda2c5f1880876d7fbde9385645173 | 25c02bd9ff2bb4ffc15a54a6ee6bad25b8a56c874f720b1688bc79f740b400d8 |
| no hook | 3eba2457dc83ae94da2853fb9442ad93e3f079e76f9400581bf015e3017a15b7 | b05f631060eb78efa40a752fec5e123baaaebc1a8071a66b7c5d292ef7cbcb71 |
| no retry | 726c5eb0ab6e699a5efd881727c5b48e87859d34c12b99124c46196b1f10d0ee | 4be203fdad5b3cd91ed0884165fab301e7b7cae0798408e438876d64bdb8f5a9 |

## External blocker and work still required

Read-only inventory of intel1 failed before connection: first execution was
restricted; the approved elevated attempt returned `Network is unreachable`
for 10.0.0.208:22. Exact command and tool-output transcription are retained in
`host-attempt.txt`. No source transfer/execution, task gate acquisition or remote
state mutation occurred. U3 retains first priority. Host workload, mounts, ports,
six-task/investigation gates and cooperative locks must be inspected before any
future transfer; availability is unknown. No other host substituted. The ORCD access brief and corrective review in
`/Users/mike/Documents/Codex/artifacts/five-tasks-20261118/` were read; wave101
still makes fstor007/node9900 unavailable. No ORCD connection was attempted.
Future ORCD access must positively validate the shared master endpoint and
disable inner SSH fallback dialing; the supplied original helper is unsafe.

NOTRUN: live Linux READDIR lost reply, halted member/false cut, leader change,
late first copy and replay; full Linux build/test; full product sanitizers;
quiet-host overlap-monitored timings. These are required before qualification.
No timeout, retry budget, session-fencing policy or external workload changed.

Chmod/chown/utimens, XATTR mutations, HOLD and FLOCK identities are **not
implemented** and remain uncut. K114 design and current apply were read before
this change. Current SETATTR wire carries full opid but `pack_setattr_cmd` /
`apply_setattr_cmd` keep session only; `efs_meta_apply_setattr` has no receipt.
UTIMENS similarly lacks sequence receipts, additionally crossing inode/lane
state (`pack_utimens_cmd`, `apply_utimens_cmd`, `host_utimens`). XATTR carries
session only and its CREATE/REMOVE errors must be durably replayed, alongside
effects. HOLD session-set idempotence is insufficient against delayed opposite
edges. FLOCK GRANT/RELEASE apply has no sequence; leader-memory `host_lock_wait`
needs same-identity join/cancel semantics and durable completed-grant receipts
so a late duplicate cannot enqueue again or reacquire after unlock. Bounds must
be preserved; no automatic session fencing. Each family needs its own atomic
receipt/effect regression, reordered duplicate after later operation, restart /
leader change / replay proof, meaningful mutants, and live tests before cut
eligibility changes. No K122 REPORT, K129 policy, K131 design or K138 fix touched.

Prior K120 evidence located read-only at
`/Users/mike/Documents/Codex/efs-k120/docs/status/2026-11/k120-flock-wait-reproduction-20261113.md`
and its `scripts/evidence/k120/k120_wait_duplicate.py`. It reports pinned
`eeadf00d3d6d7c06f4c8721bb3bc39759af17bc3` seam reproduction, with live TCP
NOTRUN, not a merged fix. Do not cite it as current qualification.

Conflict notes for U2/U3: READDIR change touches no raft_host or namespace apply
symbol; shared `inode_rpc.c`, Makefile and budgets catalogue can conflict.
Remaining identity families overlap U2's UTIMENS/cross-group boundaries and U3's
raft_host/namespace/opid work. Resolve by explicit symbol agreement, never by
merging sibling branches. Coordination notes were sent after direct user
approval; reusable outside-chat handoff is in U4 `outputs/handoff.md`.

## Raw retention and cleanup

Raw root (outside Git):
`/Users/mike/Documents/Codex/2026-11-18/efs-u4-20261118/work/raw/`.
`SHA256SUMS` identifies every retained file, including original baseline,
candidate and mutant source/executable/command records, sanitizer runs, local
build failures and graph checks. `tested-source.json` identifies exact source.
No private capture is required to reproduce the regression.

Temporary ordinary test harnesses clean their own directories. Explicit raw
runs and this isolated clone are intentionally retained for review; no daemon,
mount, store, remote directory, lock or long-running test was created by U4.
No shared or foreign file was edited or deleted. No merge, push or deployment.

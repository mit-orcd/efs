# Readdir listing timeout: bounded attribution, 2026-11-22

Purpose: investigate the recurring coverage gate failure in
`dir_readdir_listing` (zero-based rounds 8 and 9). Native diagnostic controls:
PASS. Product cause: NOT ESTABLISHED. Live EFS qualification: NOTRUN.
No incorrect-listing assertion was established by the supplied incident report.
This change does not claim to fix EFS.

Base: `17453ad0b331712215c92c66bdee3c7ac1e6c48d`.
Diagnostic source: `8e8be60288d69751150b97b421b64485015d1520`.
Incident source: `5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`.
No product binary was built or run. Private independent clone only; no shared
checkout, ledger, active soak, VM, service, mount, guard or deadline changed.

## Evidence and product-path analysis

Supplied compact receipts at
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01/`:
`coverage-round8-summary.json`, `coverage-round9-summary.json`,
`readdir-listing-native-control.json`. The round summaries identify FAIL;
the delegated incident report identifies the original 15s timeout. They do not
locate its region. Exact-incident-source native controls passed in
0.740/0.423/0.495s with empty cleanup. No raw artifacts were copied or retained.

Graph query `dir_readdir_listing timeout` found the case, wr, sh and metadata
readdir paths. `graphify explain efs:component:client` identified the client
guide. An ambiguous plain client query and nonexistent fuse tag were navigation
gaps, not runtime evidence. Read failure routes and the client guide, then:
- `src/client/efs_fuse/write.c:efs_fuse_flush_ino` calls
  `efs_append_flush_report`: each of the 50 wr context exits can include
  flush/report work before enumeration begins. Durability must not be weakened.
- `src/client/efs_fuse/getattr.c:dirh_fill/efs_fuse_readdir_ino` refreshes
  directory authority and gathers pages; parent stat also occurs in dirh_fill.
- `src/client/inode_rpc.c:efs_client_rpc_readdir_cur` checks caller deadlines
  and retries transport from an unchanged cursor. These paths are candidates,
  not independently reproduced causes.

## Change and interpretation

Reuse `deep_phase_only.Collector/Summary`, following names/mtime patterns.
58 allowed worker phases plus spawn: setup, each of 50 write/context-close
regions, listdir, listdir-check, ls-launch-wait, ls-check, case-complete.
Record cap 128; inherited datagram cap 4096, packet bound 512 bytes, nonblocking
sender and private temporary Unix socket. No filenames, payloads, command
output or exception text enter retained summaries. No additional generic
collector or live launch wiring.

The case's AST after stripping marker statements equals the original fixture.
wr and sh remain unchanged. ls-launch-wait is deliberately a combined Python
region (shell startup, capture, wait and return-code check), not separate
launch/wait timings. write-close combines open, buffered write and context
exit, not a claim about close(2) alone. Exact-set assertions remain intact.
Adjacent identity-joined markers alone measure durations; lost markers remain
unknown. Completion precedes result publication and cleanup. Native PASS cannot
establish EFS correctness or identify the live timeout cause.

## Reproduction and results

Environment: macOS 26.6.2 arm64, Python 3.15.2, native temporary filesystem,
buffered Python I/O, 50 one-byte files, one suite worker, no EFS topology,
transport, feature configuration or quota. Requires Python and shell ls;
collector controls require permission to bind a local AF_UNIX datagram socket.
The initial sandbox run passed five controls but blocked both socket controls
with EPERM; rerun outside that restriction passed all seven.

From repository root:
```sh
python3 tests/test_soak_listing_phase_only.py
python3 tests/test_soak_deep_phase_only.py
python3 tests/test_soak_mtime_phase_only.py
python3 tests/test_soak_names_phase_only.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
python3 tests/test_graph_community_labels.py
```

Listing controls: 7 PASS in 17.232s. Native real runner received all 59 records,
zero missing/invalid/overflow. An injected 30s wr stall in a disposable suite
copy returned FAIL at the original 15s gate (15.298s elapsed, outer bound 25s),
last marker write-close-00, no invented interval. Worker cleanup left the native
mount directory empty and the collector socket removed. Other controls cover
AST/gate identity, disabled observer and payload correctness, complete ordering,
delayed write/listdir/sh/assertion regions, injected write exception and wrong
listdir/ls sets, privacy, bounds, foreign identities, reversed order and missing
successors. Temporary directories clean themselves; no manual fixture cleanup
or raw captures required.

Existing collector controls: deep 12 PASS, mtime 6 PASS, names 6 PASS.
Canonical graph: PASS, 22575 nodes, 93954 edges, 8 known-bug checks.
Known extraction gaps: protocol.h parser warning, 86 code files without symbols,
2675 unresolved calls; graph navigation is not product proof.
Graph tests: 13 PASS in 83.189s; community-label tests: 4 PASS in 0.076s.
Paraphrase navigation reached the owner for 4/24 queries (reported limitation,
not an asserted correctness gate).

Remaining gate: parent review/integration and a later authorized, contained
single-round diagnostic after the current 24h run. Parent owns lease/cgroup,
process cleanup, unchanged gate and deployment; this module owns only its
temporary socket/thread. Do not infer RPC cause from a last received marker.

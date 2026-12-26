# Removal of the unlinked typed publication client code

Lands after the 1.0.1 cut, last (after C3 and the 1.0.2 join). Commit `68e4a39a73` on devel `8bf5a1cf3fb3`;
basis [dead-code review](../../reviews/dead-code-review-20261021.md) section 4, W1. Verdict: PASS for what was run, both
commits on Linux (below); the owed runs on fcstor003 (below) give the same results on both trees; several mounted tests still NOTRUN or red on both.

## What went

Every function below was absent from `efs-fuse`, `efsd`, `efs-mgmt` and `efs-bench` linked with `--gc-sections`: the
dcache typed writer and publication calls, the publication, lane writer view, lane bootstrap and writer admission RPCs,
`writer_state.c` apart from `free`, `owned` and `report`, `publication_writeback.c`, `publication_ack_owner.c`, and their
prototypes (`client_internal.h`; 42 lines of `include/efs/writer_state.h`). `src/common`, the rest of `include/` and the
server handlers stay. The shared code only that client used went in a second commit (below). The `e->writer` branches in `write.c` stay (second step).

Tests deleted: `test_publication_writeback.py`, `test_lane_writer_view_rpc.py`, `test_lane_bootstrap_rpc.py`,
`test_writer_admission_rpc.py`. Cases cut: the typed blocks of `test_client_memory.py`, three functions of
`test_bufpool.c`, `lane_view` and `publication` of `test_k114_read_sites.py`, three ladders of
`test_hintless_ladders.py`, three asserts of `test_append_prepared.py`, the faulted replies of `test_publication_rpc.py`.

The deleted unit also guarded K217 (no new use of the attach-writer functions). What replaces that guard is that the
functions that could attach one are gone. K217's row keeps three mounted tests (`test_k217_dropped_read.py`,
`test_k217_shapes.py`, `test_k201_mounted.py window tail`); they do not replace the guard, since they never make a
writer-owned cache entry.

## Proof

Host fcstor012 (x86_64, RHEL 9.8, 24 cpus, libfuse 3.18.3), no mounts. Base `8bf5a1cf3fb3`, head `25606f6724` (the final
commit differs by a docs link, a docstring and one evidence-script line). Trees from `git archive`.

- `make all`, `EFS_FAULTS=1`, `EFS_PUT_PHASE_DIAGNOSTICS=1`: built, same 23 warnings. `EFS_MEMCHECK=1` fails on both (no
  valgrind headers); with a no-op `valgrind/memcheck.h` on `CPATH` both build.
- Linker: add `CFLAGS += -O0 -fno-inline -ffunction-sections -fdata-sections` and `LDFLAGS += -Wl,--gc-sections` after
  the `LDFLAGS` line, build the four programs, compare `nm --defined-only`: 8010 symbols on both, none lost.
  Unreachable object functions 91 to 33, none new.
- `make -i test`, no `EFS_STORE_ROOT`: the same 12 commands fail on both.
- ASan: `client_memory`, `slot_flush_node_move(_third)`. TSan: `slot_flush_node_move(_third)`, `read_sites_*` (6). PASS.
  `test_bufpool` PASS under ASan+UBSan and TSan. Full `asan-check` and `tsan-check` NOTRUN.
- `make docs-check`: PASS.

## Known reds and gaps (same on base)

- `test_bufpool` built with `EFS_FAULTS=1` aborts on `!efs_buf_alloc(1)`. `all` builds it, so `fault-gate-bins` builds it
  with faults, but no target or script found runs that build. No K row or known-errors entry names it. The assert
  (2026-10-07) is older than the drain's parity reserve (`3c6e7afd4d`, 2026-11-25); that this is the cause is by reading.
- The `tests/*.py` that name the client sources (`grep -lE 'write\.c|inode_rpc\.c|writer_state|client_internal|csrc|
  write_c|publication'`, `_live` left out): 517 on base, 513 on head (the four deleted). Run bare in a cleaned tree, 54
  exit nonzero on both, and `test_d39_model.py` once timed out on head under 8 in parallel.
  - Why bare fails: nothing was built (no `libefs.a` or binaries; `tests/faults/efsd` missing is the message of most
    daemon tests), no test store, no case argument or variable (`k114`, `node_waiter_cut`, `k122`, `k249`, `u1`), or
    exit 77 for lack of FUSE. `k171_idle_kick`, `k240_report_no_id` and a number of the daemon-free ones printed no
    reason.
  - On base, built (`make all test-bins tests/faults/efsd`) with a test store and each test's Makefile arguments: 26
    pass. All 26 also pass on head (22 in the head `make -i test`, `create_retry_ack`, `d39_model`, `kv_flush_finish`
    and `read_proof_shutdown` run the same way).
  - `test_k527_refused_later.py` RED on base: K527, open, 1.0.2, run by hand.
  - `test_code_graph.py`: needs `graphify-out/graph.json`, absent from an archive.
  - `test_faults_env_ignored.py`, `test_fuse_worker_options.py`, `test_put_drain.py`: passed in `make -i test`.
  - 23 left out because they mount or name `efs-fuse`, and fcstor012 is server-only: NOTRUN on base and head. 18 are
    in `test-long`, `test_k122_retained.py` in its own targets; `test_k208_shrink_beside_fsync.py`,
    `test_k249_slot_put_mounted.py`, `test_k384c_report_race.py` and `test_u1_flush_direct_mounted.py` are in no target.

## Owed at the merge gate

On a mount host: the mounted tests above and the full `asan-check` and `tsan-check`.

## Second commit: the shared code (abc27dea33)

Owner's yes of 2026-12-25 for the `src/common` and `include` code only the typed-publication client used.
Removed: 505 lines there (`publication_ack.{h,c}`; nine `writer_ranges.h` helpers; three `dirty_ranges.h`
helpers), 14 files in all, +32 -1025. `test_writer_ranges.c` and `test_dirty_ranges.c` are gone with their
Makefile targets and budget rows. They also asserted on the kept `ack`, `valid`, `plan_valid` and
`publication_complete` functions; the only unit coverage of those is now `writer_state_lifetime` in
`test_bufpool.c` (with a STALE case added). `test_publication_ack.c` keeps the digest, ticket-identity
and ordered-retirement checks, now through `efs_publication_from_request` and the apply functions.

Proof, per name, `git grep -ow NAME -- src include tests scripts Makefile`: 0 hits for
`efs_publication_ack_{admit,request,consumed,rejected,next,complete,queue,entry}`, `same_stream`,
`intent_digest`, `EFS_PUBLICATION_ACK_H`, `efs_writer_ranges_{authority,admit,plan,plan_base}`,
`efs_writer_plan_{base_valid,materialize,report}`, `efs_writer_buffers_overlap`,
`efs_writer_publication_bind`, `efs_dirty_ranges_{write,clip,overlay}`.

Kept, with the user that keeps it:

- `efs_writer_state_report` is still called by `write.c` (`e->writer`, the second step), so it stays with what it
  calls: `efs_writer_publication_complete`, `efs_writer_ranges_ack`, `efs_dirty_ranges_ack`,
  `efs_writer_plan_valid`, `efs_dirty_ranges_valid` and the structs. Nothing in `src` attaches an `e->writer`, so this never runs; it goes
  with the `e->writer` branches, which this yes does not cover.
- `efs_writer_view_reply_valid`: `src/client/inode_rpc.c`.
- `efs_lane_writer_view_reply_valid`: `tests/test_lane_writer_host.py` checks the server's reply with it.
- Publication parsing, digest, retire and the wire messages: the server.

Local checks (Mac, `-O0`, ad-hoc flags): `test_shared_primitives`, `test_bufpool` and `test_publication_ack`
pass (the last with a stub for `efs_log_timestamps_enabled`); `-fsyntax-only` over `src` and `tests` adds no
error against the base; the 22 Python tests that name these headers or `writer_state` pass on base and head;
the sanitizer lists name none of the removed files or targets; nine Python tests of the recipe, budgets and selector give the same results as the base
(`test_k109_stalled_member_unmount` fails on both); `make docs-check` passes. NOTRUN: the Linux builds, `make test`,
the sanitizer entries.

## Linux run of both commits (Dec 25)

Base `8bf5a1cf3fb3`, head `a4dd3ede56`, trees from `git archive`, libfuse 3.18.3, RHEL 9.8, 24 cpus.

**fcstor007 (server only):** `make -j8 all`, `make -i -j8 test-bins decoder-bins`, `make -i -j8 test` without
`EFS_STORE_ROOT` and with `efs-fuse` made non-executable.

- Both build with 23 warnings; `test-bins` has no ignored failure.
- `make -i test`: the same 13 recipes fail on both (they need a test store or a client); compared by recipe line.
- ASan 8 of 8 (`client_memory`, `k170_*`, `k226_record_lock_release`, `write_gate_refusal`,
  `slot_flush_node_move(_third)`) and TSan 13 of 13 (the same without `client_memory`, and `read_sites_*`) PASS.
- `test_bufpool`, `test_publication_ack`, `test_shared_primitives` PASS under ASan+UBSan and under TSan.
- A first run there, with `EFS_STORE_ROOT` set, built and mounted client binaries on that server-only host. It was
  stopped by process id, checked for leftovers and run again without the variable; its figures are not used.

**fcstor003 (mount host):** the 13, each as `python3 tests/test_NAME.py` with `EFS_STORE_ROOT=/data1/06/k423-rm`,
`EFS_MOUNT_ROOT` and `TMPDIR` under `/tmp/efs/mounts/k423-rm`. **All 13 PASS on base and on head** (26 runs, rc 0):
`env_removed`, `cli_surface`, `direct_io_required`, `transport_select`, `retired_root_markers`, `k293_rename_cells`,
`k38_swept_hint_live`, `k190_swept_base_live`, `k88_chunk_hints_live`, `client_stop`, `client_ready`,
`stop_dirty_drain`, `k398_ten_store`. No mount, `efsd` or `efs-fuse` left.

Still NOTRUN: `make test-long`, the four mounted tests in no target (listed above), full `asan-check` and `tsan-check`,
and the mounted K217 tests.

## The owed runs (Dec 26, fcstor003)

Head `eadaf96a29` against base `8bf5a1cf3fb3`, one after the other on the same host.

- `make -i test-slow` and full `asan-check`: no ignored failure, both trees.
- `make -i test-long`: the same three ignored results on both trees: `test_k252_mounted` NOTRUN and the K249 driver
  NOTRUN (plain build, no fault hook), and `test_k211_turn_content` fails its `past` case on both (the file and byte
  count it names differ between the two runs).
- full `tsan-check`: 178 run, 1 not passed on both: `tsan_tsd_destructor`, reported NOTRUN (test rc 3).
- The mounted tests in no target, fault build, same result on both trees: `k249` PASS; `k208` NOTRUN (its cell logged
  too few stale rounds and tested nothing); `k384c` FAIL ("fsync(2) returned 0 and the peer read fails"); `u1`, `u1
  --zero` and `u1 --restart` FAIL ("event deadline expired"). My own builds and smoke runs shared the host during part
  of these runs, so the failures are shown not to differ with the removal, not explained.

So the removal changes no result that was obtained; `k208`, `k384c`, `u1`, `k252` and the mounted K217 tests still prove
nothing about it.

## Later merges

`claude/102-trial-join2` (`585c0fe9ef`): drop its K538 line in `efs_client_rpc_publication` and its 6 lines in
`test_publication_rpc.py`. `claude/c3-joint` (`64e189470e`): drop its `put_stored_mask` line in
`efs_dcache_publication_request_ticketed`. `scripts/evidence/k171/handover_units.txt` still names the four deleted tests
(a dated K171 page replays it).

With the second commit, the `c3-joint` merge also conflicts in two places. Resolution, tried in a scratch merge
where `test_publication_ack` then passed:

- `Makefile` `COMMON_SRCS`: the first line without `publication_ack.c`, the second line as `c3-joint` has it
  (with `fragment_layout.c`).
- `tests/test_publication_ack.c`: not "its 9 lines stay". Keep this branch's `ticket_identity`, set
  `put_fragment_len=4096` and add `r.put_stored_mask=5;`, then
  `r.put_stored_mask=8;assert(parse(&r)==EFS_ERR_INVAL);r.put_stored_mask=5;` before `assert(parse(&r)==EFS_OK);`.

`tests/sanitizer_run.py` `EXPECTED` also conflicts there, with or without this branch: merge base 183/176, the
devel base 185/178, `c3-joint` 184/177, so 186/179 if the entries are independent (not run). The second commit
adds no conflicting file to the `102-trial-join2` merge (same 40 files with and without it; hunks not compared).

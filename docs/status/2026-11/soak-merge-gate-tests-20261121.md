# Soak-merge gate tests repaired (Task Y2, Nov 21)

**Purpose:** ten Linux gate commands failed on devel `5a0ecccca` after the soak-repair
merge `c327e6fc5` (gate log `merge-wave110-20261121-fstor007`, `fail-<N>.log`).
**Verdict: PASS** (each command 3 runs on fstor007, see Reproduction).
**Result:** 1 product defect (READLINK missing from the unformed-metadata refusal
list), 10 harness updates (nine from the failure list plus `test_gc_status_expiry.py`, found by `make test`: same v5 expectation, `accept_declaration` now expects 6). No assertion removed or loosened.

| # | Command | Cause | Wrong side | Fix |
|---|---|---|---|---|
| 14 | `test_k136_create_capture.py` | merge added `target, target_len` to `create_file_batch` (`src/meta/meta_apply/create.c:60`); the harness call had too few arguments | harness | pass `NULL,0` before `&ino` |
| 101, 313, 371 | `test_fuse_lease_retention`, `test_open_lease`, `test_wb_worker_budget` | `wb_lock_budget` (`src/client/efs_fuse/open.c`) is a wrapper over `wb_lock_budget_observed`; the harnesses extract only the wrapper | harness | also extract `wb_lock_budget_observed` |
| 546 | `test_report_owner_prepare.py` | the merge put `host_namespace_session_prepare` between `..._prepare_owner` and `..._admit_covered`, so the slice ending at `admit_covered` now contained it | harness | end the slice at `host_namespace_session_prepare(` |
| 766 | `test_client_memory.py` | `fuse_write_admit` (`write.c:118`) compares with `FUSE_PRESSURE_CONTENDED` (`append.h:40`), not in the stub | harness | `#define FUSE_PRESSURE_CONTENDED 1`, as the sibling pressure tests do |
| 198 | `test_tmpdir_hygiene.py` | `tests/test_create_credentials.py` used the template `/tmp/efs-symlink-refusal-XXXXXX`; `scripts/soak/deep_phase_only.py` used `dir='/tmp'` | harness / script | build the marker from `$TMPDIR`; drop `dir='/tmp'` (`bind` still fails loudly if the path exceeds `sun_path`) |
| 77 | `test_soak_symlink_probe.py` | the probe creates a 4095-byte symlink target on the host file system; XFS (fstor007, node9900 `/tmp`) stores at most 1024 bytes (`ENAMETOOLONG`); EFS's own limit is 4095 | harness | scratch directory falls back to `/dev/shm` (tmpfs) when `$TMPDIR` cannot hold a 4095-byte target; the 4095 case and all assertions stay |
| 428 | `test_declaration_gate_handler.py` | the merge bumped `EFS_PROTOCOL_VERSION` 5 to 6 (`include/efs/protocol.h:463`, atomic symlink CREATE payload) and updated the live scripts to v6, not this test | harness (expectation obsolete by design) | expect `6u` (comment after it tolerated) and `CLIENT_HELLO` v6; the gate itself is protocol-wide (`efs_decl_gate_frame`, `src/common/protocol.c:897`), so READLINK (179/180) needs no gate entry |
| 627 | `test_decoder_refusal.py` | same bump: it declared v5 and asserted `served==5` | harness | declare and expect 6 |
| (extra, `make test`) | `test_gc_status_expiry.py` | same protocol bump | harness | declare and answer 6 |
| (found while checking 428/627) | `src/server/handler.c` `unformed_metadata` | READLINK is client metadata but was missing from the list that refuses client metadata before formation (W153), so an unformed daemon answered it with an INVAL reply instead of closing | **product** | add `EFS_MSG_INODE_READLINK`; `test_declaration_gate_handler.py` asserts it. The READLINK handler already refuses any payload length other than `sizeof(struct efs_msg_inode_getattr)` (`handler.c:1051`) |

New expectations: protocol 6 is the line `#define EFS_PROTOCOL_VERSION 6u` in
`include/efs/protocol.h`; the new refusal is the `case EFS_MSG_INODE_READLINK`
line in `unformed_metadata`.

## Reproduction

Source commit: see `git log` of branch `claude/y2-soak-merge-gate-tests-d3782a`.
On fstor007 (XFS `/`, load about 6 from other sessions): `git archive` the commit
into `/tmp/efs-y2-tests-*`, `make -j16 all efsd` with `EFS_FUSE_PREFIX` pointing at a
directory with `lib64` and `include` links, then `python3 tests/test_<name>.py` for
each of the ten names, three runs each. Logs and `SHA256SUMS`:
`~/efs-artifacts/y2-gate-tests-20261121/` on the ORCD hosts.

## Other runs (fstor007, same tree)

- `make -k -j16 test`: all pass except `test_u4_wait_queue.py`, which refused my run because `TMPDIR` was inside the source tree (my setup, not a product fault); rerun with `TMPDIR` outside the tree: PASS.
- `tests/sanitizer_check.sh tsan`: 70 run, 1 failed (`read_sites_mkdir`); `asan`: 84 run, 1 failed (`identified_resolve`). Both are Y3's (`test_k114_read_sites`, `test_w155_identified_resolve`), untouched here; every other case passes.
- Mac: `test_make_test_recipe`, `gen_settings --check`, `test_code_graph`, `docs-check` pass.

## Review follow-up (commit after `aa3ca9e72`)

- READLINK before formation: `test_w153_formation.py` sends type 179 to the unformed seed and asserts the connection closes with no reply and the `refused metadata message 179` log line.
- `test_decoder_refusal.py`: READLINK (179, 16 bytes) and LOOKUP (43, 272 bytes), one byte short and one byte long, must get an INVAL reply of the matching reply type.
- Protocol regex anchored to the exact define; `test_create_credentials.py` uses `efs_tmp_path()`.
- `test_soak_symlink_probe.py` stays under `TMPDIR` and skips the atomic case when `TMPDIR` cannot store a 4095-byte target (XFS, APFS); verified on fstor007 with `TMPDIR` on `/dev/shm`. The gate recipe needs a tmpfs or ext4 `TMPDIR` for that case to run.
- LOOKUP with the host not active still sends no reply (pre-merge behaviour). The client then times out and retries another node (`inode_rpc.c` recv-failure branch); an INVAL reply would instead be a final EINVAL. Left unchanged.
- fstor007: the five tests above 3 runs each PASS; ASan 84 run, 1 failed (`identified_resolve`, Y3's).

## Not verified

The two Y3 sanitizer cases; node9900; a full `make test-all` Linux gate.

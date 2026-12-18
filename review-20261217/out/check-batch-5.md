# CHECK rows, batch 5 of 5: plan test bodies against the Owed line

Source only. Read at devel `8d54b39d2`. Plan groups from `scripts/candidate_plan.tsv` and `scripts/candidate_groups.tsv`: G(tcp) is `make test-all`; K284 group is `tests/test_k236_cross_mount.py --quota-observation` (1 rep, 600 s floor). Nothing was run. CHECK is not a pass until read.

| Row | Owed (short) | Plan test body | Verdict | Reason (file:line) |
|---|---|---|---|---|
| K253 | the privileged suite on a gate host with the fix; P23 of the POSIX limits page | `test_k167_setattr_estale` | narrower | Unit (`test_k167_setattr_estale.py:2`). It covers the privilege rules: EPERM for a non-owner, EACCES for UTIME_NOW, root passes (lines 4-7). No privileged run on a gate host is in the plan. P23 is not referenced in the body. |
| K262 | frozen candidate: G `test_k262_rw_span` and Q3T `k14-torn-read` with phase 9; `test_k262_same_mount` not in test-long | `test_k262_rw_span` (G); `k14-torn-read` (Q3T) | narrower | `test_k262_rw_span.py:2` is the read-over-chunks case. Phase 9 is in the K14 phase set (`scripts/qualify_matrix.json:805` lists phases 1 2 3 7 8 9). `test_k262_same_mount` is not in the plan, which matches the Owed note. The phase-9 result is not read. |
| K284 | rows for the limits (writer open, never-stored size, A's own reopen); fix merged | `test_k236_cross_mount.py --quota-observation` (K284 group) | narrower | The mode checks that a peer's stat() and pread() return a pwrite() stored inside the call, with no fsync (`test_k236_cross_mount.py:109`). Which of the three listed limits it covers is not read. One rep, 600 s floor. |
| K285 | option 2 of the design note (D98) with its red-before; built by the coordinator's session | `test_k236_cross_mount.py --quota-observation` (K284 group) | does not match | Option 2 is not in devel. The K284 group runs no red-before for it. |
| K286 | option 1 (D98): peer stat() from stored attributes; red-before in `--quota-observation` | same | does not match | The observation mode checks the peer's stat() (line 109), but no red-before is shown and option 1 is not on devel. Not run. |
| K287 | read admission of K285 option 2 (D98), with a red-before for the owner's read after a peer's read | same | does not match | No owner-read-after-peer-read red-before in the body (grep for admission: no hit beyond imports). The K285 option is not on devel. |
| K288 | design-note rider: return the stored error at once for a non-reading caller when the view has has_quota_attrs; checked against unlink-under-ENOSPC tests | same | does not match | No `has_quota_attrs` hit in the body. No unlink-under-ENOSPC test in any plan group. |
| K338 | final candidate's run; a paused appender past the 30 s bound makes B's pwrite() fail with EIO (about 31.7 s); fence order is K129's | `test_k190_cut` (G) | does not match | Grep for the 30 s bound, EIO at 31.7 s, and a paused appender finds no timed case. `test_k190_cut.py:59` is a source slice that names a paused fault point, not a run. |
| K363 | the 64-bit build on its own branch: every EFS_HASH_SIZE user listed first, format and wire version bumped, data-path and corruption tests, size measured | `test_frag_record.c`, `test_get_integrity.py`, `test_membership.c`, `test_sum_sizes.c` (G) | does not match | The 64-bit build is on its own branch (wave 515 plan), not devel. The plan runs devel's 32-hash tests and none of the Owed items (format bump, wire version, size measure). |
| K386 | the fix with a red-before; rides on K388's turn design | `test_k122_same_chunk.py` `multi8` (G) | matches | The body states the 1 s per-call bound (`test_k122_same_chunk.py:6-9`). The Dec 14 red was this bound on devel `defda7249` and the K388 d3 head (Owed text). The plan runs the case that failed. It is not a pass: the fix is not built, and the group shows no red-before. |

## Notes for the tech lead

- K285, K286, K287, K288 all rest on the same K284 group, which runs only `--quota-observation`. None of the four design options is on devel, so none can pass there.
- K386 is the only batch-5 row whose plan test is the case that failed (`multi8`). It matches on the test, not on the fix.
- Not checked: K262's phase-9 run result, K284's three limits (which cases the mode covers), and whether `tests/test_k190_cut.py` has a timed case under a different name.

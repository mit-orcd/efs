# Astra's metadata database work, second package: review (fable, Dec 29, 2026)

Reports, kept with eight phrases reworded by me (no figure, path or command changed):
[status](../../../review-20261217/out/astra-meta-102-status-2.md),
[formation design](../../../review-20261217/out/astra-meta-102-formation-design.md),
[fill report](../../../review-20261217/out/astra-meta-102-fill-1.md).
Branch `astra/meta-102` at `e7d8bdf7e785`. It now contains my wording commit `5ce165c91c` and devel `0f2b0e4f9e` (merge
`6adc146a2dda`), then four commits of its own. Nothing is merged into devel or pushed.

| Step | Astra's result | Review |
|---|---|---|
| 1. Merge and checks | merged devel, 79 conflicts, all in `docs/status/` and the release guide, all taken from devel; 11 units, `efsd-meta`, 14 targeted checks, 7 + 7 checker entries PASS | accepted. Checked in git: both commits are in the branch |
| 2. The 14 live cases after the ten moves | 14 of 14, once each, three members on fcstor012 (TCP loopback), inspection on fstor007 | accepted; this closes what the first review listed as not run after the moves |
| 3. "Formation finished" signal | one field `formation_complete` in the status reply (the spare word, the reply does not grow), printed by `efs-mgmt raft-status`, one log line. Stopped at leaders (earlier run, `d8f6399d32`): record missing in 10 of 20 starts. Stopped at the signal (`1c4a8eab59`): 0 of 20, all three members start again in 20 of 20, 60 of 60 stores hold both records. 55 address and 49 thread checker entries PASS | accepted as a test aid. Product diff since the merge, read by me: `include/efs/protocol.h` (the spare word gets a name), `src/mgmt/efs_mgmt.c` (15 lines), `src/server/raft_host.c` (35 lines). The two runs differ in build and in where the poll ran; Astra says they do not measure an effect, only that waiting for the signal is enough |
| 4. First fill | NOTRUN: the tracker refused activity `fill` on both hosts twice | **my error**: `fill` needs a host alone and I named two shared hosts. Astra did the right thing and started nothing. Its report has the method and the limits; no figure |

## Open after this package

- **The start check on the branch is unchanged.** `stopped_anchors()` in `src/server/member_store.c` still refuses a
  member whose group 2 record is missing ("missing membership anchor"), where release 1.0.2 starts and lets the leader
  write the record again (see the correction on [the first review](astra-meta-102-review-20261229.md)). Astra worked
  from the first version of my text, which said to leave it; the corrected steps 3c and 3d did not reach it. Before
  anything of this branch lands, the check follows 1.0.2: group 2 missing while group 0 is there and agrees = start.
  Astra's own design note agrees on the mechanism: the group has to finish it, a member must not copy the record itself.
- NOTRUN, with reasons: a fresh failing baseline on the new build (a binary built with `-march=native` on an AVX-512
  host stopped with SIGILL on the AVX2 member host; builds for the member host use `x86-64-v3` since then);
  `member_view` under the checkers (its fixture binds port zero, outside Astra's port range).
- No release suite, no POSIX suite, no mounted test on the branch. No speed figure of the metadata database yet.
- `include/efs/protocol.h` is touched (a name for an existing spare word). For the tech lead when the branch is joined.

## Wording

Eight phrases in the three reports ("run roots" to "run directories" and the like). Left: names of test files, test
cases and program output. Which words stop Astra's tooling is still not known to me.

# K379: what one truncate pass proposes, and how many passes the mounted step needs

Source read on the Mac, no host. Lines are `src/server/raft_host.c` on `claude/train1` bd261a083 (devel
7cc9d6531 plus pieces A, B and K407/K384); the same lines on devel a217eb165 are in brackets where they differ. The
pass logic is the same on both: only the line numbers moved.

## (1) What one of the 128 proposals covers

`TRUNC_PASS_PROPOSALS 128u` (13529 [13482]) is a count of calls to `host_gc_propose()`, one raft command each. The
counter `budget` starts at 128 (13758) and goes down by one for every proposal ATTEMPTED, whether or not it
returned `EFS_OK` (`budget--` at 13828, 13883, 13902, 13910 comes after the `host_gc_propose` call and does not look at its result; on devel 13684, 13739, 13758, 13766). A proposal is one of three
commands, and what each covers is:

| command | covers | where |
|---|---|---|
| `EFS_MD_CMD_TRUNC_SWEEP` | ONE inode, ONE metadata group, up to 16 lanes (a lane bit mask `batch`) | built 13870-13883 [devel 13726-13739]; lane cap `EFS_MD_TRUNC_SWEEP_LANES_MAX 16` at include/efs/meta_cmd.h:328 |
| `EFS_MD_CMD_SWEEP_DONE` | ONE inode, the mask of lanes found swept (`ready`, may span both groups) | 13893-13902 [devel 13749-13758] |
| `EFS_MD_CMD_RETIRE` | ONE inode: retires the swept history entry (when nothing is `pending`), or retires an inode whose history is empty | 13905-13910 [devel 13761-13766] and 13823-13828 [devel 13679-13684] |

So a proposal covers one inode; a TRUNC_SWEEP covers at most 16 of that inode's lanes (lane bit mask), and only lanes of one
group (the `todo[g]` loop, 13866-13869). `EFS_META_LANES` is 64 (include/efs/meta_apply.h:23); a chunk's lane is
`chunk_index % EFS_META_LANES` (src/meta/meta_apply/publish.c:174, 347). A TRUNC_SWEEP entry applies at most 16 lanes x 64
chunk rows (comment at meta_cmd.h:328). "Entries" in the sense of fence-history entries: one sweep sweeps the history up to
the picked entry (`hist.count = at + 1`, 13834; `trunc_pick`, 13602), and the command carries up to
`EFS_FENCE_HISTORY_MAX` (32) (epoch, size) pairs (include/fence_view.h:11), but one entry is the sweep's `target`.

Other limits of the same pass, in addition to 128:
- 32 inodes: `TRUNC_PASS_INODES 32u` (13527 [13480]); the counter `swept` goes up only for an inode that `trunc_pick` chose
  (13836, `swept++`), so an inode with an empty history (RETIRE only, 13819-13829) spends budget but not an inode slot.
- 256 candidate markers per scan: `TRUNC_SCAN_INODES 256u` (13528); the scan stops at 256 (13665) and the cursor resumes after
  the last visited inode (13921-13930).
- A time cap, not a hard 128: `trunc_pass_room()` (13638-13643) allows the very first proposal (budget ==
  128) even when the scan was slow, then stops once `now_us_() - started >= GC_FRAG_BUDGET_US` (200000 us,
  `GC_FRAG_BUDGET_US`, defined at 11101). The comment at 13632-13637 says why: a 128-proposal pass took seconds.
- An inode must be at least 2 s old before it is swept: `TRUNC_SWEEP_MIN_AGE_NS` = 2000 ms (13530 [13483]),
  checked by `trunc_sweep_due` (13550-13575) inside `trunc_pick` (13602).

Check of the Codex answer ("128 attempts, 32 inodes, up to 16 lanes per sweep batch; each batch, SWEEP_DONE and RETIRE
spends one slot"): right on all four, with two additions: (a) it is "attempts", failed proposals spend a slot too; (b) 128 is
not a hard bound once the 200 ms budget has run out: after that only the first proposal is guaranteed, and the pass is
reported `capped` (13931).

## (2) Passes the K379 fixture needs (scripts/evidence/k379/mounted_step.py on devel)

Fixture (mounted_step.py:6, 41-53): eight files of 4 MiB, four under root (group 0) and four under a directory with an even
inode (group 2), each truncated to 0 once (55); four members, group 0 led by node 1, group 2 by node 4 (36-37 and
`place_leaders`).

- Chunks: `EFS_DEFAULT_CHUNK_SIZE` = 128 KiB (include/efs/common.h:29), so a 4 MiB file has 32 chunks and, by
  `chunk_index % 64`, active lanes 0..31 (32 lanes). (This assumes the mount's chunk size is the default; the pass reads it
  from the export, 13771.)
- Lane groups: a lane's shard is `(inode shard + lane * stride) & 0xFFF` with an odd stride (src/kv/kv_key.c:32-38), and the
  group is the shard's parity (include/efs/raft.h:84-87), so the 32 lanes split 16 and 16 between the two groups. One
  TRUNC_SWEEP batch holds 16 lanes, so each group takes exactly one batch.
- Per inode, when everything works first time: 2 TRUNC_SWEEP (one per group) + 1 SWEEP_DONE + 1 RETIRE = 4 proposals.
  The pass on a leader only sees the markers of its own group (`prefix` is the group's anchor, 13757), so each leader has 4
  inodes: 16 proposals and 4 inodes, far below 128 and 32.
- So the fixture needs ONE productive pass per leader. It is not the proposal count that sets the time but the 2 s minimum
  age: the first pass that sees a marker only records its age (`trunc_pick` returns -1 while young), passes run every
  `GC_LOOP_MS` 1000 (11100; devel 11053; loop sleep at 14966), so the sweep happens in the first pass at or after 2 s: pass 1
  records, pass 2 (about 1 s) still young, pass 3 (about 2 s) sweeps, proposes SWEEP_DONE and RETIRE in the same pass.
  Expected `pending` back to 0 about 2-3 s after the truncates; the script reports the measured time in its
  `pending ... then 0 after N s` line (mounted_step.py:68).
- Caveat: SWEEP_DONE and RETIRE are only proposed if `trunc_stamps()` read after the sweeps shows the lanes ready (13886-13890);
  if the other group's leader has not applied the TRUNC_SWEEP yet, SWEEP_DONE waits for the next pass (+1 s). Then two
  productive passes. I have not run it; this is from the source.

What would not fit in one pass: a file with all 64 lanes active (two batches per group, 6 proposals an inode) allows 21 inodes
in 128, so more than ~21 such files would take a second pass; the K379 fixture has 8 files of 32 lanes.

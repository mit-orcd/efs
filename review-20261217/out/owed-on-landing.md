# Blocks-yes rows whose owed item is code not on devel

Source only. Devel head read: `8d54b39d2`. Branch ancestry checked with `git merge-base --is-ancestor <ref> 8d54b39d2`. Train membership from `review-20261217/docs-tooling-train-list.md` (fable's rulings). Nothing run.

"In a planned train" means the train list names the row. No train list in devel names the other rows, so they are marked "none named".

## Rows

| Row (state) | Unlanded item | Branch or ref, and on devel? | In a planned train? | The row's claim (Item, short) |
|---|---|---|---|---|
| K285 (VERIFIED) | Option 2 of design note D98, with its red-before; "built by the coordinator's session" | no branch named in the row; no ref found | owed on landing (train list, CHECK ruling) | Peer and read admission of quota attributes (D98 option 2) |
| K286 (VERIFIED) | Option 1 of D98: peer stat() from stored attributes; red-before in `--quota-observation` | no branch named; none found | owed on landing (train list names it with K285, K363) | Peer stat() of a quota-bearing file returns the stored attributes |
| K287 (VERIFIED) | Read admission of K285 option 2, with an owner-read-after-peer-read red-before | no branch named; none found | none named; K287 is also listed as do-not-match (astra spec) | Owner's read after a peer's read is admitted under the D98 rule |
| K288 (VERIFIED) | Design-note rider: stored error at once for a non-reading caller when the view has `has_quota_attrs`, checked against unlink-under-ENOSPC | no branch named; none found | none named; do-not-match (astra spec) | Non-reading caller gets the stored error at once |
| K363 (VERIFIED) | 64-bit build on its own branch (wave 515 plan): EFS_HASH_SIZE users, format and wire version bump, corruption tests, size | "its own branch": no name in the row; no ref with 64-bit or hash in the name | owed on landing (train list) | Fragment hashes sized for 64-bit; format and wire version bumped |
| K403 (OPEN) | The fix: the stuck give-up ends as `write.c:4260` does; the `unresolved` route by source | `claude/k403-latch` (a7bb1e00f): not on devel | **yes, train 2** (K403 + K217; test_k217_dropped_read.py:100,102 in the same series) | After one EIO for given-up bytes, the file is usable on that mount (its test) |
| K407 (OPEN) | Part 1 and part 2 of the MANIFEST open fix: only ENOENT means no list; other open errors and any ferror() refuse | `claude/k407-manifest-open-b00894` (3795a12e5), `claude/k407-part2` (5f99bc403), `claude/k407-land` (b2095958b): none on devel | none named | Only ENOENT on the MANIFEST open means an empty store; any other error must refuse, not unlink segments |
| K384 (VERIFY) | The second path's fix, ready for its gate: row cites `claude/k407-manifest-open-b00894` at `9dce03d60` | `9dce03d60` exists but is not an ancestor of devel; the branch head is `3795a12e5`, a different tip. The row's commit and the branch head disagree. | none named | The calls affected (three ways in); red-before plain and TSan |
| K386 (OPEN) | The fix with a red-before; rides on K388's turn design | `claude/k388-close-cell` (efc937b7f), `claude/k388-design-20261217` (d5a06c822): not on devel | none named | The 1 s bound on the longest call of `test_k122_same_chunk` multi8 |
| K389 (OPEN) | Design to fable first (what is pinned, who releases it, what a resumed member does with a held REPORT), then the fix | `claude/k372-k389-design` (ece61b2a9): not on devel | none named | A frozen REPORT past the id window must not drop bytes or let the client's EIO stand |
| K374 (OPEN) | Fix for alpha 1.0: B plus write age in one fix, conditions a-e on the page first, then red-before, fix, ASan | no branch named; none found | none named | Write age and the B condition (per the page) |
| K376 (OPEN) | Folded into K374's fix: send 0 so the member stamps its own clock; red-before with a faked process clock | no branch named; none found | none named (folded into K374) | Member clock stamps the request, not the client |
| K280 (VERIFIED) | A fix (same-size truncate under own exclusive rights skips the barrier), and an EFS_FAULTS hook for a red-before | no branch named; none found | none named | Same-size truncate under own rights must not wait on the barrier |
| K338 (VERIFY) | Fix shape "nothing built" (fable, Dec 11): a pinned set for extending writes was rejected; the live cell decides | no branch; nothing built per the row | none named | A paused appender past 30 s must not make B's pwrite() fail with EIO |
| K399 (OPEN) | A red-before unit in `tests/test_raft.c`, a mounted face, and the fix | no branch named; none found | none named | A leader its followers cannot dial must not stall the group (per the row) |
| K218 (VERIFIED) | Against D53, not built: a call can return an error and its first copy commit after quorum returns | no branch; "not built" per the row | none named | A call that returns an error must not commit later |
| K234 (VERIFIED) | The fix "in review; four items first": the unmount waits until nothing is dirty or in flight, reports loss truthfully | no branch named; the row names none | none named | Unmount waits until nothing is dirty or in flight |
| K289 (VERIFIED) | "The coordinator's review and landing; candidate group K289 on a frozen candidate" | no branch named; the fix's location is not in the row | none named | A mount of a formed cluster must not fail with "cluster not formed" |

## Excluded, checked

- **K196**: owed "when the K171 branch lands". K171's fix is on devel (`c5f2376dd` is an ancestor). The owed item is a 32-appender stress run, not code.
- **K190**: the owed gate test `test_k190_size_past_refused` is on devel (grep count 1). The O_APPEND rule and review items are not code assigned here.
- **K135**: owed "a live reproduction on devel" with the w123 branch as reference. `devel-w123-recovery` (e56f8308f) is not on devel, but the owed item is a devel run.
- **K395, K397**: owed items are a diagnosis and a design before any code. No code is owed yet.

## Notes for fable

- K403 is the only row in a named train (train 2). The rest are "none named".
- K384's cited commit `9dce03d60` is not on the branch's current head `3795a12e5`. Check which one the row means before the wave.
- No branch was found for K285, K286, K287, K288, K363, K374, K376, K280, K338, K399, K218, K234, K289. Their code may exist only in a session worktree; the row names none.
- Not checked: K388 itself (its state and whether it is blocks-yes), and whether `claude/k388-design-20261217` (d5a06c822) holds the design doc committed as `0f993d8e5`.

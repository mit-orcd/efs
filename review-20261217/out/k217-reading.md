# K217: does any test provoke the real stuck-flush path, and what the K403 branch does to it

Source only. Read at devel `8d54b39d2` and at `claude/k403-latch` (diff only, `a7bb1e00f`). No host, no run, no branch changed. Not run: nothing below was executed; each claim is from reading.

## 1. Owed question: is the give-up forced by a hook, and is the EIO left by the hook or by a latch?

- The gate test `tests/test_k217_dropped_read.py` forces the give-up with `EFS_FAULT_GIVE_UP` (test header lines 5-8; hook at `src/client/write.c:2915-2933`). The hook is one-shot: it calls `unlink(path)` when it fires (`write.c:2931`), so the EIO that follows is not "the hook still armed". `tests/test_k403_write_latch.py` relies on the same one-shot behaviour (its header: "the hook removes its trigger file").
- So the repeated EIO after the give-up is the latch on the file, not the hook. This answers the Dec 14 owed question in the K217 row ("whether the repeated EIO is the hook still armed or a latch").
- The K217 test pins the latch. `tests/test_k217_dropped_read.py:97-102` asserts that write(), fsync() and close() through a descriptor opened after the give-up return EIO, and that close() of the writing and of a later read-only descriptor return EIO. That is the behaviour K403 changes (section 3).

## 2. Does any existing test provoke the real path?

- The real path is `report_rec_stuck` (`write.c:3476-3490`), called from the REPORT claim loop (`write.c:4015`). It returns a stuck record only when the record's base is not the committed generation (`write.c:3480-3482`), it is not a delta on the committed base, and two consecutive STALE rounds carried the same record (`write.c:3488-3489`).
- The forced hook calls the same three give-up functions as the real path (`write.c:2925-2931` against `write.c:4019-4032`): `wb_error_record_add`, `dcache_identity_abandon` and `putid_drop_snapshot`. It differs in where it runs (before `report_cut_units`, at `write.c:3023`), and the real path clears the unit flag on the previous record (`EFS_CHUNK_REC_F_UNIT_NEXT`) only through the later cut, while the hook clears it directly (`write.c:2927-2928`). Not checked whether the two leave the same unit state.
- No gate test reaches `report-stuck` on its own. The only tests that name it are counters and drivers outside the gate: `scripts/evidence/k88/bench_chunk_hints.py` (slot-less writers whose CAS hint is gone, which ends in `report-stuck`), `scripts/evidence/k212/drop_probe.py` (forced hook), and count lines in `scripts/evidence/k190/*.py` and `k17/c1_one_host.py`.

## 3. What it would take to provoke the real path

- A member that answers STALE to the same record twice while its base is not committed. The member hook exists: `EFS_FAULT_REPORT_STALE_FILE` (`src/server/raft_host.c:32138-32150`), used by `tests/test_k188_held_append.py`. Its default is one-shot (the file is removed to make it once), so a persistent mode is needed.
- The base condition (`write.c:3480-3482`) is not shown to hold in that setup. Whether a rebuilt record keeps a non-committed base under a persistent STALE answer has not been checked; it needs a run with the `report-stuck` line counted.
- Assertions to carry over: the `report-stuck` line appears once; read() returns the stored bytes; the errno set is the one the row names.
- Not built and not run. This is a plan for a test, not a result.

## 4. The K403 branch, from its diff only (`claude/k403-latch`)

- `src/client/write.c` +19 lines: a new `wb_error_discarded()` (write.c around line 329 on the branch), called from `dcache_given_up_drop` when a newer record waits (line 12018) and at the end of that function (line 12032), and from `dcache_identity_abandon` for a dead unit (line 12071). It ends the unresolved error and leaves one EIO per description that has not seen it.
- `tests/test_k201_mounted.py` changed its expectations: below the published size, the sequence is now `OK, EIO, OK, OK, OK, OK` (branch line 408), where devel expects six EIO. The branch comment says that a description opened later gets none.
- `tests/test_k217_dropped_read.py` is not changed on the branch, so it keeps the devel expectations in section 1.
- Consequence (reading only, not run): on the branch, the K217 assertions at `test_k217_dropped_read.py:100` and `:102` would fail, because a descriptor opened after a below-size give-up gets no EIO. That is the same cell the K403 test covers ("below the published size"). K217 cannot be VERIFIED on the branch until its test and the K403 expectation agree.
- Train 2 (before assembly): K403 is listed in train 2 with this branch. Any train that includes `claude/k403-latch` must update `test_k217_dropped_read.py` in the same change, or K217 goes red. Not checked whether the branch as listed is the same head as `a7bb1e00f`.

## 5. What K217 still owes, restated

- A forced give-up is tested (done, gate). The real stuck path is not provoked in any gate test (section 2).
- The repeated EIO is a latch (section 1). Its fix and its expected behaviour are K403's decision, and K217's test must follow that decision (section 4).
- Left open by the row: a given-up multi-chunk set and a revoked delegation (K236 case). Not read here.

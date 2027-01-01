# Consolidation, round 3: four small items, then the branch is ready

From Mike. This continues your work on branch `astra/consolidate-105` in the worktree
`/Users/mike/git/efs-wt-astra-consolidate`. Your head `bb234b9d88d4` was read line by line together with
`round2.md`. R1 to R7, Q1, Q2 and Q5 are accepted as they are. Thank you for the measurements in Q2 and Q3.
Four small items remain. Work on the same branch, one commit per item, subject line starting with the item
number (for example `T1 (K391, K505): ...`).

General rules, as before:
- Edit only files under `src/`, `include/`, `tests/`, and your report folder
  `review-20261217/out/astra-consolidate-20261231/`. Do not open pages under `docs/status/k/`.
- Hosts, ports (26400-26499) and run folders as in the first text. Hosts come from the tracker.
- If a step is declined by your tooling, write NOTRUN with one line why and go on with the NEXT item.
  Do not try the same step in another form.
- Do not raise a time limit to make a check pass. Say so if an item seems to need one.
- Do not merge `devel`, `astra/meta-105` or any other branch into this one.

## Items

**T1 (K391, K505), `src/server/store.c`: give both location tables a fixed upper size.**
Your Q3 measurement shows about 84 bytes of memory per stored fragment with no upper limit, and a pause
of about 48 ms for every PUT on that member while a table of one million entries doubles. Both numbers
grow with the amount of stored data. Mike's rule for this project: no cost may grow with the amount of
stored data. Please build what you proposed in Q3:
- One named constant for the largest slot count of each table: 1,048,576 slots (about 40 MiB per table).
  No setting for it.
- K391 table (`up_note`, `up_lookup`): at the limit, keys that are not yet in the table are not added.
  Keys already in the table keep being updated, including the mark for a second copy. From the first
  key that was not added, `up_lookup` no longer answers "not stored here" for a key it does not find;
  it hands over to the ordinary walk over the storage paths, as `devel` does. One log line when this
  happens, once per server start.
- K505 table (`frag_idx_note`): at the limit, keys that are not yet in the table are not added; existing
  entries keep being updated; `read_fragment_verified` uses its home-first walk for the others.
- The K355 shortcut in `server_delete_fragment_if_sum` keeps needing a found entry without the
  second-copy mark, so it needs no change. Please confirm that in one sentence in the report.
- Unit case (may use a smaller limit through a test-only define): fill past the limit, then show
  (a) the slot count stays at the limit, (b) a key that was not added is still found and read through
  the ordinary walk, (c) a key in the table is still found in one probe, (d) a second copy of a key in
  the table still gets its mark.
- Measurement, once, on one host: your Q3 probe with 3,000,000 keys. Wanted in the report: slot count,
  memory of each table, and the longest PUT pause seen, next to your Q3 row for 1,000,000 keys.

**T2 (K429), `src/client/write.c`, `dcache_reclaim_main` (about line 13498).**
There are 16 reclaim workers and one shared `g_reclaim.wake_on_store`. Each worker that ends a batch
with `npopped` stores its own `stalled` value there. A worker that ends a batch where everything was
stored writes 0 and so clears the flag another worker set a moment earlier for its own parked batch. A
later stored PUT from the foreground then wakes nobody. Wanted: a worker whose batch was stored does not
clear the flag; only the store that uses the flag, or the parked worker's own retry, clears it. Unit
case in `tests/test_k176_flush_park.py` with two workers: worker A parks a batch, worker B ends a stored
batch after that, then one foreground PUT is stored; worker A must retry exactly once.

**T3 (K391), `src/server/store.c`, `shard_io_thread` and `fragment_write_note`.**
Since R8 the tables are noted only after a write that ended with OK. That was asked and is right for a
write that was turned away before it created a file. One case is left: `shard_io_thread` created the
file and the write or its sync then ended with an error code. The file stays on its storage path, no
table knows it, and with the K391 table active `up_lookup` answers "not stored here" on the next
attempt. The next attempt may then pick another storage path, so two files exist for one fragment, and
the K355 shortcut later removes only the one the table knows. On `devel` the next attempt finds the
first file through the walk and writes over it.
Wanted: after such a write the next attempt for the same fragment finds and reuses that file, as on
`devel`. Either note the location whenever the file exists after the call, or remove a file that this
same call created; take the smaller change and say which you took. Unit case in
`tests/test_k391_restart_upload.c`: two storage paths, table active, the first write of a fragment ends
with an error code after the file was created, the second write ends with OK; afterwards exactly one
file exists for that fragment and the usage count equals one fragment.

**T4 (K592), `src/server/store.c`, `read_file_bytes`.**
After 256 different over-length files no further line is written, and `fragment_long_reads` has no
reader outside the tests. Wanted: one extra log line, once, when the list of 256 is full, that says
further over-length files are only counted; and the count printed in that line and in the existing line
(as `long_reads=`). No new exported function.

## Verification on the new head (once, after all commits)

1. `make -i test` at the new head; table of every line that differs from your round 2 table.
2. The two extra build lists (the thread checker build and the address checker build), because
   `store.c` and `write.c` changed. Wanted: same result as round 2.
3. The unit cases of T1, T2 and T3 by name with PASS, and the T1 measurement.
4. `python3 scripts/gen_settings.py --check`, `python3 tests/test_env_inventory.py`, `make docs-check`.

Not needed again: `make -i test-long`, the mounted runs and the POSIX suites. Those run once more on the
joined branch after your report.

## Report

Write `review-20261217/out/astra-consolidate-20261231/round3.md` on the branch with:
- one table: item, commit, files, unit case, result;
- the T1 measurement row next to the Q3 row;
- the verification tables;
- the new head;
- a list of anything that is NOTRUN, each with its reason.

Then stop and tell Mike the new head. Do not start other work on this branch.

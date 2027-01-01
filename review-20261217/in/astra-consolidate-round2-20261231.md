# Consolidation, round 2: changes asked after the source read

From Mike. This continues your work on branch `astra/consolidate-105` in the worktree
`/Users/mike/git/efs-wt-astra-consolidate`. Your head `e475ab9e3fa9` was read line by line. The work is
good and release 1.0.5.0 will include it. Before it goes to `devel`, the items below need a change or an
answer. Work on the same branch, one commit per item, subject line starting with the item number
(for example `R1 (K413): ...`).

General rules, as before:
- Edit only files under `src/`, `include/`, `tests/`, and your report folder
  `review-20261217/out/astra-consolidate-20261231/`. Do not open pages under `docs/status/k/`.
- Hosts, ports (26400-26499) and run folders as in the first text. Hosts come from the tracker.
- If a step is declined by your tooling, write NOTRUN with one line why and go on with the NEXT item.
  Do not try the same step in another form.
- Do not raise a time limit to make a check pass. Say so if an item seems to need one.
- Do not merge `devel`, `astra/meta-105` or any other branch into this one.

## Part 1: items that need a code change

**R1 (K413), `src/client/write.c`, `put_fragments_parallel_run` (about line 6294) and
`put_fragments_parallel_body` (about line 6564).**
Before your change the line was `if (unanswered) *quota_mask |= missing;`. Now a local
`full = unanswered ? missing : *quota_mask` is used and the function returns `EFS_ERR_QUOTA` while
`*quota_mask` is still 0. The caller then meets `rc != EFS_ERR_QUOTA || !quota_mask` and leaves the loop.
Result: a member that said "full" a moment ago and gives no answer on this attempt ends the PUT with
QUOTA although a spare member has room. `write()`, `fsync()` or `close()` return ENOSPC where the base
placed the object on the spare.
Wanted: the caller places around the members in `full` (hand that mask out next to the mask of fresh
answers), without renewing the "full" mark from an old answer. Add one unit case: four or more members,
one marked full that gives no answer, one spare with room; the PUT must end with OK.

**R2 (K683), `src/client/node_cache.c`, `efs_client_conn_await_commit` (about lines 1572-1581).**
The thread's time limit becomes min(parent, now + `EFS_WAIT_B_MS`) at the first wait and is not set back for
the retry. The base waited until the job's own limit (60 s). A member whose COMMIT answer arrives after 30 to
60 s is now counted as unproven; with two such members `fsync()` returns EIO where the base returned 0.
Wanted: the short bound applies only where the connect found the port shut and no reply is
queued. A plain wait for an answer keeps the job's own 60 s limit. Add one unit case: a member that answers COMMIT
after 40 s; the result must be OK.

**R3 (K683), same file, `conn_await` (about lines 1518-1528).**
One probe that finds the port shut ends the connection of the waiting COMMIT. Read the member's stop order in
`src/server/efsd.c`: if the listener shuts before requests in progress are answered, an answer that is
on its way is dropped. Either show from the source that this order cannot happen (write the function
names and lines into the report), or ask for a second probe after a short pause before ending the connection.

**R4 (K677), `src/server/store.c`, `read_fragment_verified` (about line 3728).**
The counter that the K490 work added (sent in the head of the DATA_COMMIT reply at
`src/server/handler.c` about line 1311, read by `node_finds_note` in `src/client/data_commit.c`
lines 297-313) is now left unchanged when the probe of the storage paths ended with `EFS_ERR_IO`.
The client uses a change of that counter to prove again every fragment this member acknowledged.
With your change a storage path that starts answering EIO on `open()` or `pread()` no longer causes
that second proof.
Wanted: the K490 counter counts in both cases as in the base; the new read-error counter counts in
addition. Keep the new log line, but print it at most once per storage path in 10 s, as the function at
lines 394-409 of the same file does. `server_fragment_read_errors()` has no caller: give it one or remove it.

**R5 (K355), `src/server/store.c`, `server_delete_fragment_if_sum` (about lines 1278-1286).**
The loop ends after the first removed copy unless a duplicate mark is set. That mark is kept in a
65,536-slot table in memory and is empty after a restart. If the same fragment generation exists on two
storage paths, the second copy then stays on disk for good and the next start counts it as used space.
Wanted: after a restart, or whenever the mark for this key is not known, visit every storage path as the base
did. The K391 table already has `UP_DUPLICATE` from the inventory; you may use it. Also in
`shard_io_thread` (about lines 3346-3384): on EEXIST at one storage path the code goes on to the next one and
can create a second copy; stop there instead, and call `up_note` only after the `open()` returned OK.
Add one unit case: two copies on two storage paths, restart, removal; both are gone and usage is debited once.

**R6 (K592), `src/server/store.c`, `read_file_bytes` (about line 1910), and `tests/test_store_gc.c`.**
Ruling: the K592 row asks that an over-long fragment file is reported, not that the read is turned
down. So the store code keeps serving the right bytes and logs the line; the test block that came from
commit `b2e33e1dc3` (it expects `EFS_ERR_FRAG_FORMAT` and a count of one more) changes to expect OK,
the right bytes, and the log line once. This is the abort of `d173_store_gc` in both extra build lists.
Also wanted: no added system call per read. Today there is one `fstat()` on every fragment read.
Take the size from the read itself (for example ask `pread()` for one page more than span + 4096 and
look at how much came back), and make the "already reported" table not print again for a file it
reported before when more than 256 such files exist (a counter plus the first 256 lines is enough).

**R7 (K670), `src/client/efs_bench.c`.**
On a shut port the tool prints a result line without the marker word that the K670 test looks for.
Make it print that marker and return non-zero when no operation completed. The K670 test must pass.

**R8, small items in `src/server/store.c`.**
- The three `up_*` state variables of the K391 table are read and written sometimes under `up_lock` and sometimes
  not (lines 689, 708, 721, 764, 811, 823, 839). Use one rule for each (all under the lock, or all
  atomic loads and stores).
- `server_fragment_path` (lines 895-903) calls `frag_idx_note` and `up_note` before the file exists.
  A PUT that does not complete leaves the entries. Note them after the write returned OK, or drop them
  on the paths that return early.

## Part 2: items that need an answer from the source, and a change only if the answer says so

For each, write into the report: the functions and lines you read, the answer in two or three sentences,
and what you changed (or "no change").

**Q1 (K435), `src/server/reclaim.c` `sc_collect` and `src/server/raft_host.c` about lines 19010-19060,
19757 and 20463.**
`sc_collect` removes the session certificate once FINISH is committed. The check_only request at 20463
answers OK only while the certificate exists. Question: after all members restarted and collected the
certificate, can a repeated FINISH for the same epoch in state ACTIVE (accepted near 19757) still get a
majority of OK answers, or does every member answer BUSY each time? If BUSY: let the member's check
accept "the step before this epoch is finished" as sealed, or do not collect while the session record
is still at that epoch.

**Q2, `src/server/raft_host.c`, `host_lookup_once` (about 22768) and `host_create_ex` (about 23656).**
Both now answer `EFS_ERR_BUSY` when the parent's revision slot changed during the read. The slot is one
of 4,096 (`src/kv/kv_lsm.c` 1381-1401) and every create in that directory changes it. Question: with
16 and with 64 clients creating files in ONE directory, how many LOOKUP and CREATE requests get BUSY
per 100,000, and does any of them reach the program as an error after the client's retries
(`src/client/inode_rpc.c` 1670-1727)? Measure it once on a three-member cluster with `efs-bench` or
mdtest in one directory; report the counts. If any request reaches the program as an error, or more
than 1 in 100 gets BUSY, change the code to read again through `efs_meta_apply_lookup_tx` as the base
did instead of answering BUSY.

**Q3 (K391 and K505), `src/server/store.c`, `up_note` (694-732) and `frag_idx_note` (545-569).**
Mike's rule: a cost that grows with the amount of stored data is not accepted. Report, from the source
and from one run: bytes of memory per stored fragment for each table; whether each PUT takes `up_lock`
for writing; how long all PUTs wait when the table grows; what share of fragments enters the K505
table after a storage path was added. Then propose (do not build yet) the smallest change that gives
each table a fixed upper size, with the ordinary scan as the path for entries that do not fit. Two or
three sentences per table.

**Q4 (K429), `src/client/write.c`, `dcache_reclaim_main` (about lines 13272 and 13479).**
After one batch in which no PUT was stored and one ended with a code other than BUSY or the drain
budget, all workers wait on a condition with no time limit until `kicks` changes. Question: when every
writer is itself waiting for cache room, who calls `reclaim_kick`? If nobody does, let a waiting writer
kick again, or end the wait on progress of any PUT.

**Q5 (K481), `src/client/put_window.c` (lines 285-297, 319-322) and `write.c` about 6343.**
`w->quota` stays set while the owning PUT still retries, so an `fsync()` that waits in
`put_win_wait_marked` returns ENOSPC although the chunk may be stored a moment later. Question: what
happens to those bytes after that `fsync()` returned ENOSPC, and can the mark be set only when the
owner's result is final?

## Part 3: verification on the new head (once, after all commits)

1. `make -i test` and `make -i test-long` at the new head; table of every line that differs from your
   part B table.
2. The two extra build lists (the thread checker build and the address checker build) as in part B.
   Wanted: no abort left; `tsan_tsd_destructor` may stay NOTRUN with its reason.
3. The unit cases added in R1, R2, R4, R5, R6 by name with PASS.
4. Because R2 and R3 change how the client waits for members: the unit entries whose names start with
   `test_k106` and `test_k109`, and one mounted run with one of three members stopped during writes
   (as in your part C), each with its result.
5. POSIX suites once over TCP and once over RDMA at the new head, as in part C.
6. `python3 scripts/gen_settings.py --check`, `python3 tests/test_env_inventory.py`, `make docs-check`.

## Report

Write `review-20261217/out/astra-consolidate-20261231/round2.md` on the branch with:
- one table: item, commit, files, unit case, result;
- the answers to Q1 to Q5;
- the tables of part 3;
- the new head;
- a list of anything that is NOTRUN, each with its reason.

Then stop and tell Mike the new head. Do not start other work on this branch.

# K190 piece 3, piece A: the narrowed claim (Dec 1)

Row [K190](../k/K190.md) (blocks alpha), piece A of the [design](k190-piece3-design-20261201.md). **Verdict: PASS for
what was run. Not run: a gate, TSan, a live reproduction of the fixed interleaving, more than 3 members.** K190 stays
open.

Tested commit `965a87bba` (the first version `5b4f64943` changed after review: floor over the `REPORT`'s own lanes and
cached row, records grouped by file), which holds devel `f6776ed5b`. Later commits on the branch change this page only.

## What changes for a program

Mount A rewrites bytes inside a file's size and also writes past it, then `fsync()`s. Mount B calls `stat()` and
`read()` meanwhile.

| | Devel | This commit |
|---|---|---|
| the record of rewritten old bytes applies before the record past the old size | `stat()` already shows the new size; `read()` of the new range returns zeros, no errno; they stay if that record is lost and A's host dies ([D70](../decisions.md)) | `stat()` shows the old size until a record past it applies |

- **Removed:** that transient, where a `REPORT` holds one record past the old size and otherwise only one-chunk
  rewrites inside it.
- **Left until piece D:** zeros under the new size between several records past the old size, and an early new size
  from a multi-chunk rewrite inside it (below).
- **A rewrite inside the old size sends the same records as today,** with the same entries and waits. Where no record of
  the file reaches past the old size every claim is unchanged; beside an extending record only the claim value of the
  one-chunk rewrites is lower.

Stored difference: such a rewrite no longer raises the end held by its lane or by the inode row. Nothing else is stored
differently, and no call returns a new errno.

## The rule (`host_pub_narrow`)

The member takes a size the file already has, at least: the base size of the inode row the `REPORT` has already read (it
is read again only past the 32-file row cache) and the end claims of the lanes that hold **this file's records in this
`REPORT`**, at the row's content epoch. A one-chunk record whose written end is at or below that size claims at most
it, if another record of the file reaches past it and so still carries the new size. A unit of several chunks with one
record left to publish goes as a one-chunk record and counts as one. Claims stay as before for: a file with one unit in
the `REPORT`, an owed `O_APPEND` end ([K194](../k/K194.md)), an open `O_APPEND` reservation, a command of another content
epoch or file generation than the row, and every multi-record unit (its transaction id hashes its claims, so a re-sent
`REPORT` has to carry the same ones whatever the size is by then).

- **Grouping is by file, not by position.** The client copies each file's records into a `REPORT` together, then
  `report_units_shape` sends every record outside a unit first (file by file, so two files' records of this kind do not
  interleave) and all units after them. With two or more files, a file's one-chunk records and its units are therefore
  apart. `5b4f64943` grouped neighbours only and lowered nothing there; its test run fails that case now.
- **A floor that is low only lowers less.** No claim goes below its own record's end, and a size within a content epoch
  only grows, so an older cached row gives a smaller floor. A command of an older epoch or FileID than the file's is
  refused by the apply (row check in the inode's group; a lane that has the newer fence) or, in a lane not yet fenced,
  stored with a claim `stat()` does not count (`src/meta/meta_apply/publish.c`, by reading).

## Not fixed by this piece

- **Two or more records past the old size:** one applying alone still shows the new size with zeros where the others
  belong, until they apply. This is the set, piece D.
- **A multi-chunk rewrite inside the old size** published as a unit still claims the new size.
- A one-chunk record that starts inside the old size and ends past it counts as past it.
- **A record inside the size whose end only another lane shows:** filling a hole, or writing further into a partly
  written chunk, below the end of a chunk that this `REPORT` has no record in the lane of. The floor does not reach it
  and the early new size stays, as on devel. A rewrite of bytes published before is always reached: its own lane holds
  at least their end, or the row's base size does.
- The size is read from the serving member's own copy. Where that is low (a lagging or absent metadata group) fewer
  claims are lowered, never more. Not exercised: all runs had 3 members, each holding every group.

**Cost by reading,** for each file with two or more units in a `REPORT`: one sort of the `REPORT`'s units; the row only
if not cached; one lane read per distinct lane among the file's records (at most one per record, at most 64); the append
state only when a claim can be lowered. A `REPORT` with 64 or more consecutive chunks of one file still reads 64 lanes,
the sequential stream below among them. The many-file drain was not measured.

**Cost measured** ([`narrow_probe.py`](../../../scripts/evidence/k190/narrow_probe.py)` count`, clock around the call,
all members of a run): 3 stream runs made 195 to 211 calls each, median 12 to 16 records and as many lanes (at most 127
records, 64 lanes), median 4.6 to 5.3 µs a call, 90th percentile 18 µs, longest 23, 28 and 323 µs; **1.7 to 1.9 ms
summed over a run of 6 to 8 s** (under 0.04%). The run of the shared-file cases: 121 calls, median 1.4 µs, 0.35 ms in
all. The call runs inside the serving member's log sync hold.

## Delta review follow-ups (Dec 1, after wave 218 took `b909f836d`)

Comment, test and mutants only; no code change.

- The epoch and FileID test in `host_pub_narrow` reads the row the pack already checked each record against, so it does
  not guard a truncate or replacement made since. That is the apply's refusal (`publish.c`). The comment says so, and
  the harness cases that set another epoch or FileID on the row are marked as covering a guard.
- New harness cases: the floor starts from the cached row's size; a failed allocation of the by-file list lowers
  nothing, ends the `REPORT` in phase `size-cut` and batches no record.
- What a program sees on that allocation failure (read from source, not forced): the member answers the `REPORT` with
  an error status, the client does not resend it, and that `fsync()` returns -1 with `EIO`; the `REPORT`'s records are
  not published and the mount marks them dirty again for a later `fsync()` or `close()`.
- Mac: `test_k190_cut` PASS; `narrow_mutants.py` now has 22 mutants, 22 killed by an assertion. No host run: the unit
  test and the mutants compile on the Mac, and the product diff is a comment.

## Environment

fcstor009, kernel 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9.25. Three members and the mounts on one host over TCP,
ports 19700 to 19799, test trees under `/tmp/efs-k190-n2` (deleted after), FUSE through a private libfuse, store quota
8 GiB for the stream runs, the tests' own settings otherwise. Binaries, first 16 hex of sha256:

| Tree | efsd | efs-fuse | tests/faults/efsd |
|---|---|---|---|
| devel `f6776ed5b` | `3e748072426527ff` | `fcdecf8afefb33f8` | `6c73f6a30660fd12` |
| `965a87bba` | `5b716aa22acaa05d` | `c2a44ca59e7e111c` | `cfe4b52113e6091e` |

Both builds gave the same 4 compiler warnings.

## Results

| Check | Result |
|---|---|
| `tests/test_k190_cut.py` (the narrowed claim run through `host_report_once`'s own statements: size shown with one record applied or lost, low floor, non-adjacent units, one record left of a unit, cached row, lanes read, boundary, never raised, units kept, every exemption) | PASS, Mac and fcstor009; ASan `k190_cut` PASS |
| [`narrow_mutants.py`](../../../scripts/evidence/k190/narrow_mutants.py), Mac | 18 of 18 killed by an assertion, among them "no lowering", "call removed" and "not grouped by file" |
| The same test file on devel `f6776ed5b` and on `5b4f64943`, Mac | devel: assertion `shown(4ull * CS, 0, 1) == 4ull * CS` (with only the rewrite applied the file would show the new size). `5b4f64943`: the lane-read assertion; with that removed, the non-adjacent case |
| `test_meta_apply`, `test_pub_stage`, `test_k211_pin_claim` | PASS |
| 33 Python harnesses over `REPORT`, publication, transaction, append and retained-row code and the recipe, with IP sockets refused | 32 PASS; `test_k152_double_stale` needs sockets and passed in the live run |
| Live: `k190_size_past_refused` (12 cases), `k190_swept_base_live`, `k152_double_stale`, `k209_late_prepare`, `pub_unit_forward_abort`, `k43_coordinator_kill`, `k211_append_beside`, `k207_otrunc_writer` | 8 of 8 PASS |
| Does the rule fire live | yes: 20 claims lowered in one run of `shared inside-single inside-units` (PASS), all cases with the member's refusal fault on; 0 in 3 runs of the sequential stream below |
| `make docs-check`, `test_code_graph` (15, Mac), `test_make_test_recipe` (no new budgets row; 1599 s of 1750) | PASS |

There is no live case for the table at the top: no fault hook holds one record's apply back while another's runs. No
test sets the two assignments of the cached row in the pack loop; without them a row is read again, nothing else.

## Speed

**No claim lowered, and no cost measured.** In the sequential stream the change lowers nothing (probe above) and its
step takes under 2 ms a run. The rates on this host are two-valued: a first `fsync()` that stalls (below) takes a fifth
off a run, so a median moves with how many runs stall. That count does not differ between the trees (last table).

[`stream_rate.py`](../../../scripts/evidence/k190/stream_rate.py)` 1024 16 128` (one writer, 1 GiB in 128 KiB calls,
`fsync()` per 16 MiB), 18 rounds a tree, trees alternating. Every run: size and content exact, no `report-sync-fail`.

| | devel `f6776ed5b` | `965a87bba` |
|---|---|---|
| all 18 rounds, median / mean MiB/s | 177.1 / 166.8 | 149.9 / 157.6 |
| runs with an `fsync()` over 0.5 s | 6 | 10 |
| median of the other runs, MiB/s | 178.4 | 177.8 |
| median of the stalled runs, MiB/s | 141.0 | 141.0 |
| rounds 1 to 6, median | 177.1 | 149.4 |

This commit over devel: **0.85** on the 18-round medians (0.84 on rounds 1 to 6), 0.95 on the means, **1.00** on the
runs without a stall. An earlier series of the first version (`5b4f64943` against devel `73b759e8a`) gave 0.91, 0.97 and
1.02, with 11 stalled runs against devel's 8.

**The comparison on runs without a stall (1.00) is the valid one.** Whether a run stalls is chance at the mount (K232: the
mount served before group 2 had its first leader, [page](k232-leader-hint-20261201.md)), so a median over all runs
measures that chance, not the change. The script now waits for a leader of both groups before it mounts; the numbers
here were taken without that wait.

Whether the change makes the stall more frequent, 100 runs a tree of `stream_rate.py 16 16 128` (16 MiB and one
`fsync()`, trees alternating; scratch copies that skip the script's 6 s counter wait), every run correct:

| | devel `f6776ed5b` | `965a87bba` |
|---|---|---|
| stalled runs of 100 | 48 | 41 |
| of them about 0.8 s / 1.6 s / 2.4 s | 17 / 31 / 0 | 7 / 33 / 1 |
| median of the other runs' `fsync()`, ms | 69.5 | 69.5 |

41 against 48 is within chance (Fisher exact, two-sided, p = 0.39): the 10 against 6 above is not repeated. A 6- or
18-round median on this host cannot judge a 0.95 target while the stall hits about every second run.

**Seen on devel too, not this row. Named later the same day: K232, see [its page](k232-leader-hint-20261201.md); the
reading below is superseded.** The first `fsync()` of a new file, 16 MiB written, returns
0, bytes correct, in about 0.07 s or else only after 0.77 to 0.83 s, 1.59 to 1.63 s or (once) 2.38 s; no run of the
100-run series lay between 0.2 and 0.75 s. The mount's `fsync-split` line puts it all in `flush_ms`, which spans the
whole call (the fragment writes, the `REPORT` and the data commit; its `report_ms` is taken after all of them and reads
0), so it does not say which part waits. By reading:

- The client's `BUSY` pace (`include/efs/busy_pace.h`: 50, 100, 200, 400, then 800 ms) adds up to 0.75, 1.55 and 2.35 s
  after four, five and six answers. Each group lies 20 to 80 ms above one of these, which is what an answer that stays
  `BUSY` for between 0.35 and 2.35 s would give. Which request gets it, and why, is not named.
- On this path that pace is used by the single-request retry in `inode_rpc.c` (`rpc_writer_retry_pause`: writer views,
  tickets, publication and others) and by the `REPORT` loop's new attempt after an `ABORTED` answer (`write.c`). Its
  third user is the owed-append worker.
- Two other pauses on this path fit less: the `REPORT` loop's resend after `BUSY` stops doubling at 400 ms and would also
  end at 1.15 s, which was not seen; a failed fragment write waits 100 to 400 ms plus jitter and prints a line, and
  none of the 32 kept mount logs has one.
- Three of those 32 logs, all 1.6 s stalls, also hold `append-wait ... holder_op=pressure`, printed once a wait passes
  one second: a pressure flush had held the file's append lock that long, with no recorded progress for 0.99 to 1.0 s,
  while another call waited for it.
- The 800 ms bound in `efs_fuse/write.c` is for a `write()` without a deadline, not this path.

One log line in each of the two retry pauses and about ten of the 5 s runs were to name the request: they did, it is the
mount's `ESTABLISH` of a group-2 shard, refused with `NOT_PRIMARY` while that group has no leader.

## Reproduce

Build both trees (`make -j16 efsd efs-fuse efs-mgmt libefs.a tests/faults/efsd`), then from the top of the tree, one at
a time, with `EFS_EVIDENCE_PORTS=19700-19799` and a private `TMPDIR` (needs `/dev/fuse` and libfuse 3):

```sh
python3 tests/test_k190_cut.py
EFS_SAN_ONLY=k190_cut bash tests/sanitizer_check.sh asan
python3 scripts/evidence/k190/narrow_mutants.py
python3 tests/test_k190_size_past_refused.py            # and each other live test named above
python3 scripts/evidence/k190/narrow_probe.py keep .     # scratch tree only
K190_KEEP=/tmp/slow python3 scripts/evidence/k190/stream_rate.py 1024 16 128
python3 scripts/evidence/k190/narrow_probe.py count . /tmp/narrow.probe   # scratch tree only; rebuild the members
```

The socket-refusing wrapper is [`nonet.c`](../../../scripts/evidence/k171/nonet.c). Each test and stream run was bounded
at 290 s (each 16 MiB run at 120 s); processes and mounts under the trees were swept after each. The 100-run series used
copies of both trees with `time.sleep(6)` in `stream_rate.py` set to 0 and its observation-line assertion removed, and
ran it with `16 16 128`. The tree was deleted at the end; no process, mount, screen or listener of it was left.

Logs, host scripts and manifests (outside Git), `~/efs-artifacts/k190-20261130/narrow/` on the Mac and in the ORCD
home: `fcstor009-965a87bba-logs.tar.gz` (this version) and `fcstor009-5b4f64943-logs.tar.gz` (the first one);
`SHA256SUMS` sha256 `e6249ffd7e8211c656125b7332b2fb8d9efb9e55abebbc39913d8f5c706ab29b`.

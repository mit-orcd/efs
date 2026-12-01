# A member stopped by force in `reclaim` or `usage-flush`: what does the next start lose? (Dec 1)

Rows: [K36](../k/K036.md), [K223](../k/K223.md). Release gate: NOTRUN (facts only, no product change).
**Verdict: nothing was lost or left wrong. 18 forced member stops (exit status 3) in these two phases, in 12 runs on
two members or one: the next start ran no recovery, replayed every pending reclaim record, and one second after all
members answered (the second sample) each held the same fragment files and byte count as a member that never stopped,
after a backlog of at most 1,000 records; 0 wrong sizes or bytes in 1,200 reads of kept files, and 0 in 1,200 more with
another member down. The control (ordinary stop, 9 member stops in 6 runs, 600 + 600 reads) ended the same. Found beside
it, and not harmless: a stop or exit while a member rebuilds a damaged reclaim journal leaves the rebuild undone, and
the dead files' fragments stay (store-level harness, 6 of 6 per case; not run with daemons).** The forced stops come from
a measurement build with added park lines. Devel was at `fcd3fe178`; later devel up to `230166f89` leaves `reclaim.c`,
`efsd.c`, `store.c` and `recovery.c` unchanged and was not run. RDMA NOTRUN.

## In operator terms: forced stop in `reclaim` or `usage-flush`

A storage daemon does not finish its stop, exits 3 after 50 s, and its last line says `put_sync=done` with
`reclaim_journal=stuck` or `usage_flush=stuck`. At that moment files had been unlinked and others overwritten
(`unlink()`, `write()` and `fsync()` all returned 0), and the member had not yet freed the old bytes.

Values are those of the 12 forced runs.

| What you read | Just before the stop | After the restart | What ends it |
|---|---|---|---|
| `statvfs()` free space (`df`) on a mount | 27 to 52 MB below the final value: old bytes of overwritten files count as used until deleted | final value in the sample 7 s after convergence, 12 of 12 runs (a mount asks the members again at most every 5 s) | the member deleting; control: 24 to 52 MB, then the same |
| `efs-mgmt status`, `used` of a stopped member | 65.8 to 78.6 x 10^6, the member that stayed up 52.4 x 10^6 | equal to the member that stayed up when all answered, except both stopped members in one run (54.1 x 10^6), equal one second later | the same |
| `gc-status` `reclaim_pending_bytes` | 180 to 315 x 10^6 | 0 to 199 x 10^6 at the first answer, 0 one second later | the same |
| fragment files on the member (800 when done) | 3,952 to 5,836 | 800 to 3,327 at the first answer, 800 one second later | the same |
| a kept file's size or bytes | not read before the stop | right: 100 of 100 per run with all members up and again with a never-restarted member down | |
| an unlinked name | | `ENOENT` (0 of 600 present, every run) | |
| a quota refusal | NOTRUN (by reading, admission compares the same `used`, recounted at start) | | |

In POSIX terms: `unlink()` and an overwriting `write()` plus `fsync()` had succeeded; POSIX expects the space to come
back and the new bytes to read. Both held. The delay in freeing space is the same as after an ordinary stop with work
pending: it is the time the member needs to delete its backlog, here at most 1,000 records, done by the second sample.

## By reading (devel `fcd3fe178`)

| | `reclaim` stop step | `usage-flush` stop step |
|---|---|---|
| What it would have written | Nothing. `server_reclaim_shutdown` (`src/server/reclaim.c`) stops and joins the journal's threads and closes a file. A record is on disk (appended and `fsync()`ed) when it is accepted, and an ordinary stop leaves pending records too | `meta/usage.bin`, the member's byte count (`server_usage_flush_dirty`, `src/server/store.c`) |
| What a clean start assumes | Nothing about this step: every start verifies and replays the journal before it listens (`server_reclaim_init`) | Nothing: no code reads the file (its magic number is used only by the writer). Every start counts the files of every root |
| What repairs it, when | The replay at the next start: fences installed, pending bytes taken out of `used`, deletions carried out again. A missing file is accepted, and a fragment of a newer write under the same name is kept (identity and checksum differ) | The count at the next start |

The run agrees on `usage.bin`: after a forced stop it still held 335,544,320 (its last write during the writes), and in
the `usage-flush` runs it was then overwritten with 2^50; the next start reported the right `used`.

The guide says a stop "flushes fragment syncs, the reclaim journal and usage". The reclaim step flushes nothing.

## Result

Three members; the stopped ones are members 2 and 3, or member 2 alone. Each run: 700 files of 1 MiB; the victims'
reclaim deleters stop taking work after 100 deletions (marker file); 50 of 100 kept files overwritten and 600 unlinked;
`SIGTERM` to the victims one after another; marker removed; 10 s; start.

| Cell | Runs | Member stops | Exit, seconds | Phase and barriers on the outcome line | Records pending at the stop | Recovery, journal failures | Converged after all answered |
|---|---|---|---|---|---|---|---|
| `orderly`, 2 and 3 | 3 | 6 | 0, 0.16 to 0.21 | `done`, all `done` | 1,000 each | 0, 0 | 1.03 to 1.04 s |
| `orderly`, 2 | 3 | 3 | 0, 0.21 to 0.26 | `done`, all `done` | 1,000 | 0, 0 | 1.02 s |
| `reclaim`, 2 and 3 | 3 | 6 | 3, 50.02 | `reclaim`; `put_sync=done reclaim_journal=stuck usage_flush=not_reached` | 1,000 each | 0, 0 | 1.03 to 1.04 s |
| `reclaim`, 2 | 3 | 3 | 3, 50.02 | the same | 1,000 | 0, 0 | 1.02 to 1.03 s |
| `usage-flush`, 2 and 3 | 3 | 6 | 3, 50.02 | `usage-flush`; `put_sync=done reclaim_journal=done usage_flush=stuck` | 1,000 each | 0, 0 | 1.03 to 1.04 s |
| `usage-flush`, 2 | 3 | 3 | 3, 50.02 | the same | 1,000, 804, 1,000 | 0, 0 | 1.02 s |

Records were 600 of deleted files and 400 of overwritten pieces (204 in the 804 case). Every start logged
`replayed` with exactly the pending number. Convergence is sampled once a second: the first sample (taken when all
answered) still showed work, the second none. No chunk was degraded at the end.

## Found beside it: a rebuild of a damaged reclaim journal is not resumed

**Corrected later on Dec 1 by [the run with daemons](k229-reclaim-rebuild-20261201.md):** the control below ("removed")
holds only with this harness's stubbed answer to "is this file deleted?". With daemons even a completed rebuild keeps
every plainly created-and-unlinked file; the stop adds the renamed and hard-linked ones.

A member whose journal fails verification at start logs `reclaim: journal verification FAILED ... data PUTs refused
until recovery`, sets the journal aside, writes a new state record and rebuilds by scanning its files. Nothing on disk
says that the rebuild is unfinished. If the daemon stops (the ordinary stop is enough: it ends the scan) or dies before
`reclaim: recovery complete ...`, the next start verifies the new, empty journal, admits writes and never scans again.

| Case (harness over the node's store code, test oracle for "dead", no Raft host or cluster) | Runs | Next start | Two dead files' fragments 5 s later | A store-level fragment write for them (their deaths were never checkpointed) |
|---|---|---|---|---|
| control: the rebuild runs to the end | 6 | writes admitted | removed | refused (`EFS_ERR_STALE`) |
| `server_reclaim_shutdown` during the rebuild | 6 | writes admitted at once, no rebuild | still there | returns 0 |
| process exit during the rebuild | 6 | the same | still there | returns 0 |

In operator terms: the status behind `gc-status` goes from fail closed and recovering to `ok` across the restart (the
harness reads the two fields; `efs-mgmt` was not run). In POSIX terms: files that were unlinked long before (the call
returned 0) keep their space on that member, so `statvfs()` free space stays lower and `status` `used` higher.

No later collector found by reading: the cluster drops a pending deletion once every member has accepted it; the only
caller of the routine that deletes a dead file's fragments (`server_gc_inode_delete`, and through it
`gc_dead_directory`, whose "orphan sweep" comment names no other caller) is the journal's deleter; and K36 recovery's
file phase (`server_recovery_scan_local`) drops only a file that fails its own proof (bytes, record, identity), which a
dead file's intact fragment does not. None of this was run.

The accepted write above is below the daemon's ticket and authority checks. By reading, a death already checkpointed
(a bitmap under `meta/`, outside the journal, written within about a second of acceptance) still refuses writes
(`inode_is_dead`), so for older records only the deletion is lost. By reading, no live file's bytes are touched (the
rebuild removes only what it proves dead; the harness's live file kept its directory and took writes, its bytes were not
compared). A deletion this member had not yet accepted is sent again and is not affected. The design
([fast delete and reclaim](../../backlog/fast-delete-reclaim.md)) says recovery happens before writes are re-admitted
and that a dead file's fragments are eventually deleted; by this harness the first does not hold, and nothing found
brings about the second. The unit test comment "an interrupted recovery never re-admits writes" (`tests/test_reclaim.c`)
covers only the same process. It needs a damaged journal first. A fix is not proposed.

## Proposed text (the coordinator owns rows, README and guide)

README:

> - `2026-12/forced-stop-reclaim-usage-20261201.md`, linked as "Forced stop in reclaim or usage-flush" (Dec 1): 18 forced stops,
>   nothing lost (hooked build). Beside it: an interrupted reclaim-journal rebuild is not resumed (harness, 6 of 6).

K36 row:

> Dec 1 (facts): a forced stop in `reclaim` or `usage-flush` costs nothing at the next start: pending records replayed,
> usage recounted, 18 forced member stops, kept files exact ([page](../2026-12/forced-stop-reclaim-usage-20261201.md)).

New row (number yours), suggested "blocks alpha: no" because it needs a damaged journal and costs space only:

> A stop or crash while a member rebuilds a damaged reclaim journal leaves the rebuild undone: the next start admits
> writes, and the fragments of the files whose deletions only that journal held stay on the member (store-level harness;
> no later collector found by reading)
> ([page](../2026-12/forced-stop-reclaim-usage-20261201.md), `scripts/evidence/forced-reclaim/interrupted_rebuild.c`).

Guide, stop section: replace "flushes fragment syncs, the reclaim journal and usage" with

> flushes fragment syncs, stops the reclaim threads (pending deletions are already on disk) and writes the usage record

and add after the exit statuses: "A forced stop in `reclaim` or `usage-flush` loses nothing: the next start replays
pending deletions and recounts usage."

## Method

`fcstor010`: 24 cores, Linux `5.14.0-687.39.1.el9_8`, gcc 11.5.0, Python 3.9.25. Three members and one or two mounts on
one host, loopback TCP, ports 19400-19499, direct I/O default, one root per member on XFS on md RAID1, quota 8G,
private copy of the shared libfuse. Tree: `efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e 635a21a07`
(5,292 files checked against the commit; `src`, `include`, `Makefile` and `tests` equal devel `fcd3fe178`). The driver
`run.py` as run is that of commit `121191167` (sha256 `0a52948e10b5c8eb7c735ac9741410207c8f5f2d12d491518a6c37b9d44a1123`).

Measurement build, not the product (`run.py patch`, then `make -j20 efsd efs-fuse efs-mgmt` and
`make -j20 tests/faults/efsd` copied over `efsd`; 4 warnings, none from the added lines): (1) a reclaim deleter takes
no more work while `$EFS_FACTS_HOLD` exists, after `$EFS_FACTS_HOLD_AFTER` deletions; (2) the test hook
`server_shutdown_fault_park("reclaim")` in `server_reclaim_shutdown` after the stop is announced, before the joins;
(3) the same hook `"usage-flush"` before the usage write. The 50 s deadline is the product's.

| Binary | sha256 |
|---|---|
| `efsd` (fault hooks, measurement edits) | `884632f0ff50183e9c35cba9fe02480e478c860540db44823cd08f22b0eb67bb` |
| `efs-fuse` | `1e7b4e8af1cd139fe13df5e5691570ce2a67efd6e7621f2d49c2e9a87db97abb` |
| `efs-mgmt` | `642d507c50cfc4dd281ffd85374bacc7a8c01a1124d6cbe2bc78ae384d8d4dbf` |
| harness | `640a350a9408d173731011206066939fcfaf89a973339d2e475a2662294e9d84` |

```
export EFS_EVIDENCE_PORTS=19400-19499        # EFS_RUN_RM names the delete command
ulimit -n 16384
R=scripts/evidence/forced-reclaim/run.py
cp -a <tree> <copy> && python3 $R patch <copy>
make -C <copy> -j20 efsd efs-fuse efs-mgmt && make -C <copy> -j20 tests/faults/efsd && cp <copy>/tests/faults/efsd <copy>/efsd
for v in 2,3 2; do for c in orderly reclaim usage-flush; do python3 $R run <copy> <out>/$c-$v $c $v 3; done; done
python3 $R report <out>/*/
```

Harness, in an unpatched built tree (the binary above was built from commit `635a21a07`; the committed source differs
only in its last statement, a message removed after the run, and was not rebuilt):

```
make tests/test_reclaim
$(make -s -n -B tests/test_reclaim | grep -e '-o tests/test_reclaim ' |
  sed 's|-o tests/test_reclaim tests/test_reclaim.c|-Itests -o /tmp/interrupted_rebuild scripts/evidence/forced-reclaim/interrupted_rebuild.c|')
for c in none stop crash; do TMPDIR=<disk directory> /tmp/interrupted_rebuild $c; done
```

Clean up: both remove their stores; remove the built copy, the binary and the outputs.

## Limits

- The park is in the stopping thread; the deleters and the checkpoint thread end normally. A thread cut off inside an
  `unlink()` or a journal write by the exit was not produced (by reading those steps repeat or are rename-atomic).
- No forced stop with a natural cause; no load during the stop; three members at once, packed-segment records (none were
  produced), exit status 4 from a failed usage write, a full filesystem, RDMA and separate hosts: NOTRUN.
- The first sample after the restart is taken when all members answer; what they report before that was not read.
- The harness is one node's store code without a cluster. The interrupted rebuild was not run with daemons.
- A first round (one run per cell, members 2 and 3, driver of commit `635a21a07`) also ran no recovery and no wrong
  read (0 of 450), converged in 1.0 to 2.1 s. It kept 4 KiB files too; these were packed during the slower runs, which
  moved the final counts, so the series was run with 1 MiB files only.

## Evidence

Outside Git, Mac `~/efs-artifacts/forced-reclaim-20261201/`: `evidence.tar.gz` (results, all member and mount logs,
summary, harness logs, the added lines, binaries, build logs, scripts as run, the first round), `head.diff.gz`,
`head.commit`, `SHA256SUMS` (`f8d2fcc9eaff9c068f83efb37fc5046f27cb298769f88894555cf9fe6f7b0b7b`).

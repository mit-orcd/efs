# A damaged reclaim journal, with daemons: the rebuild keeps plainly deleted files (Dec 1)

Row: [K229](../k/K229.md). Release gate: NOTRUN (facts only, no product change).
**Verdict: FAIL. With daemons, a rebuild of a damaged reclaim journal that runs to its end removes none of the files that
were simply created and unlinked: 4 of 4 stayed on the member in 9 of 9 runs, through every later restart, a second
rebuild and the unlink of every file in the mount. It removed the deleted files that had been renamed or hard-linked
first. A stop or SIGKILL inside the rebuild keeps those too, until another damaged journal is rebuilt (6 of 6 runs). Old
copies of overwritten files whose records only the lost journal held stay as long as the file lives (9 of 9). No living
file's fragments changed and every read was right.** One member of three, TCP, one host. The preparation used a
measurement build; every start from the damaged one on ran the unmodified daemon.

This corrects the [forced-stop page](forced-stop-reclaim-usage-20261201.md): its control "the rebuild runs to the end:
removed" is a store-level harness with a stubbed "is this file deleted?" answer. The daemon's answer is different.

## What was done

Three members; files of 1 MiB. Written: 4 kept, 2 to be overwritten, 12 to be unlinked in three kinds: **plain**
(created and unlinked in the root), **renamed** (renamed into a subdirectory first), **linked** (hard-linked into a
subdirectory first, both names unlinked). With member 1's deleters held: overwrite 2 files, unlink the 12 (every call
returned 0), wait until members 2 and 3 have deleted and only member 1's journal still holds the records (12 file records,
16 old-copy records). Stop all three (exit 0), flip one byte of member 1's newest journal segment header. Then:

- **complete** (3 runs): all three start; the rebuild runs to its end (0.6 to 1.0 s).
- **stop** (3 runs): member 1 starts alone, so its rebuild cannot judge any file; ordinary stop (exit 0 after 0.11 s,
  no `recovery complete` line); then all three start.
- **kill** (3 runs): the same with SIGKILL.

Every run then: 120 s of looks, an ordinary restart of member 1, a SIGKILL restart (K36 recovery), reads of all living
files with member 2 and then member 3 down, 8 new files, a second damage on member 1 (one byte of the state record
`.efs-reclaim-state`; the first flips a segment header) rebuilt with all members up, and the unlink of every file in the
mount.

## Results

Files of member 1, by stage (all 9 runs agree within each cell; "left" = deleted files that still have fragments there):

| Stage | complete: plain / renamed / linked left | stop and kill: left | old copies of the 2 overwritten files |
|---|---|---|---|
| after the first start with all members, 120 s | 4 / 0 / 0 of 4 | 4 / 4 / 4 | 16 of 16 fragment files |
| ordinary restart | 4 / 0 / 0 | 4 / 4 / 4 | 16 |
| SIGKILL restart (`fragments checked=... dropped=0`) | 4 / 0 / 0 | 4 / 4 / 4 | 16 |
| second damaged journal, rebuild completed | 4 / 0 / 0 (`0 dead inodes fenced`) | 4 / 0 / 0 (`8 dead inodes fenced`) | 16 |
| every file in the mount unlinked | 4 / 0 / 0 | 4 / 0 / 0 | 0 |

In operator terms (`efs-mgmt status`, `gc-status`, `statvfs()`; bytes are the same in all runs):

| State | member 1 `used` | members 2 and 3 `used` | `statvfs()` free below a cluster whose member 1 had no leftover (computed: twice the difference) |
|---|---|---|---|
| complete cell, any look before the new files | 6,291,456 | 3,145,728 | 6,291,456 B |
| stop and kill cells, same looks | 10,485,760 | 3,145,728 | 14,680,064 B |
| after the second rebuild (8 new files written), every cell | 10,485,760 | 7,340,032 | 6,291,456 B |
| mount empty | 2,097,152 | 0 | 4,194,304 B (free 17,175,674,880 of 17,179,869,184) |

- `gc-status` on member 1 shows `reclaim_state=fail_closed_recovering` while it rebuilds; after the next start it shows
  `ok` with 0 journal records and 0 pending bytes (a few records pass through while later unlinks are carried out). No
  field says that fragments are left; only `used` differs between members.
- For how long: nothing in these runs ever removed a plain file's fragments. The longest end condition tried is an empty
  mount. No operator command that would remove them was looked for.

In POSIX terms: `unlink()` returned 0 for the files long before; `statvfs()` goes on counting their space as used. No call
returned an error. No `read()` returned wrong bytes.

## The two questions that decide whether it blocks

1. **Can a store accepted for a deleted file become bytes that `read()` returns? No, by reading; not provoked.** A member
   stores a fragment only under a ticket that is admitted at that moment (`src/server/put_upload.c`; admission does not
   look at the file's row, `efs_put_ticket_admit`). A read asks for (inode, chunk, generation) named by a chunk row of a
   living file; a publication for a deleted file attaches nothing a name leads to (`src/meta/meta_apply/publish.c`), and a
   leftover fragment's generation is in no living row. This rests on the inode number never being handed out again (a new
   row's generation is always 1, `src/meta/meta_apply/create.c`); see "Can the number come back" below. Measured only:
   8 new files in each of 9 runs got none of the earlier files' inode numbers and read back right. A late store request
   through a running daemon: NOTRUN.
2. **Are living files' fragments touched? No.** In every look of 9 runs, member 1's 48 fragment files of living data were
   present with the same SHA-256, until the files were unlinked. All living files read back right after the first start,
   with member 2 down and with member 3 down (6 of 6 files each time, so member 1's fragments served), and after the second
   rebuild.

**Old copies of living files (the open point of the earlier page): never found while the file lives.** 16 fragment files
(1,114,112 B) stayed in 9 of 9 runs through both rebuilds and K36 recovery, and went when the file itself was unlinked.

## Cause (by reading; the three kinds are the test of it)

The rebuild asks `server_raft_host_inode_reaped` for each inode directory. It answers "deleted" only if the row is absent
**and** the row's key has a transaction version above 0 ("inode numbers are never reallocated"). A version is written by
the transaction path (`src/meta/txn.c`). Plain create and unlink go through the log path: `src/meta/meta_apply/namespace.c`
(unlink) and `reclaim.c` (the last close) delete the row with a plain delete, and `meta_write_batch` adds no version. So
the answer for a plainly deleted file is "not proven", the same as for a file that never existed, and the rebuild keeps
it. The renamed and linked files had gone through the transaction path and were fenced (8 of 8 in every completed rebuild).
`tests/test_reclaim.c` and `tests/test_store_gc.c` replace the function with a stub; no test found that runs the real
answer on a plainly unlinked file.

The stop cells show the effect the row describes: the next start finds the new, empty journal, logs `records=0 replayed`
and does not scan again, so even the files the rebuild would have recognised stay.

## Can the number come back (by reading)

**No path read hands a deleted number out again, but only the allocator's watermark prevents it.** The second guard,
`alloc_inode_unused` (`src/meta/meta_apply/init.c`, named by the [design](../../backlog/fast-delete-reclaim.md) too),
asks for the same transaction version, so it treats a plainly deleted number as never used. The writers of a shard's
watermark all move it forward: mkfs writes it only when there is no root; log-path create and mkdir (`create.c`) store a
value above the number they took, which `alloc_next_free` finds searching upward from the watermark and
`alloc_hint_or_next` accepts from a proposer's hint only at or above it; the transaction path stores such a value under
an exclusive intent (`efs_meta_apply_alloc_prepare`; the log path answers `BUSY` meanwhile, `alloc_key_claim`), and the
hashed create in `raft_host.c` compares and sets against the value read before it chose. The comment on
`alloc_next_free` speaks of a rewind after an unlink; no current writer that does that was found. Moving a shard between
groups, rebuilding a member's metadata and a run that forces a low watermark: not examined.

## Member 1 left alone until its rebuild ends

**The rebuild did not end in the time given: no result on what it leaves.** In 1 run with 10 inode directories (an
earlier fixture, plain deleted files only), member 1, started alone from the damaged journal, logged no
`recovery complete` in 3,600 s, the run's deadline. A second series with 18 directories was stopped by hand after about
36 min, also without the line. By reading (`recover_walk`, `src/server/reclaim.c`), each inode directory the member
holds (living files' too) is tried up to 600 times with a 0.1 s pause; one still not judged is skipped, and the scan
then logs `recovery complete` and admits writes with that directory left. That end: NOTRUN. Why 3,600 s were not enough
for it: cause not established (the scan logs nothing between the failed verification and its end).

## Proposed text (the coordinator owns rows and README)

- K229 title: "A rebuild of a damaged reclaim journal keeps every plainly deleted file's fragments, and one cut off by a
  stop or crash is not resumed: space is never given back." Cause: as above, by reading. Invariant: after a rebuild, and
  at every later start until it has completed, no fragment of a deleted file stays and no store for one is accepted.
  Owed: fix (the proof of deletion, and resuming); a test with the real dead check; old copies of living files.
- Blocks alpha: suggested no (needs a damaged journal; space only; no living byte or read affected). It happens every
  time once the journal is damaged.
- README line, linking `2026-12/k229-reclaim-rebuild-20261201.md`: "Damaged reclaim journal with daemons: FAIL: plainly
  deleted files are never removed by the rebuild (9 of 9); living files untouched."

## Method

Source: devel `f6776ed5b` plus this branch's documents and scripts (product sources identical). Devel up to `820c8f033`
leaves `reclaim.c`, `store.c`, `put_upload.c`, `src/meta` and the dead check in `raft_host.c` unchanged and was not run. Driver as of `b20856212` (the
earlier runs: `abbe0920a`). `scripts/evidence/forced-reclaim/k229.py`
with `run.py`'s helpers. Build on Linux, in two copies of the tree:

```
make -j20 efsd efs-fuse efs-mgmt                                  # head: the product daemon and client
python3 scripts/evidence/forced-reclaim/run.py patch <meas copy>  # measurement edits: the deleter hold
make -C <meas copy> -j20 tests/faults/efsd
cp <meas>/tests/faults/efsd <meas>/efsd ; cp <head>/efsd <meas>/efsd.product ; cp <head>/efs-fuse <head>/efs-mgmt <meas>/
```

Run (each cell its own port range; a private libfuse; deletion command in `EFS_RUN_RM`):

```
ulimit -n 16384
EFS_EVIDENCE_PORTS=19400-19424 python3 <meas>/scripts/evidence/forced-reclaim/k229.py run <meas> <out> complete 3
python3 <meas>/scripts/evidence/forced-reclaim/k229.py report <out>
```

Cells `complete`, `stop`, `kill`, `alone`. Host `fcstor010` (24 cores, Python 3.9, local disk), loopback TCP, 8 GiB quota
per member, `--writers 2`. Binaries (SHA-256, first 16): daemon `a4445f4b9e7e0f1a`, measurement daemon `1a20a9e31e4bd086`,
`efs-fuse` `9c5fbb27338fa73b`, `efs-mgmt` `6a84603e0635abe1`.

Earlier runs with the first fixture (4 plain deleted files, no renamed or linked ones), one each of `complete`, `stop`
and `kill`, and one `complete` run with the final fixture, agree: every plain file left, `0` fenced for plain files.

## Limits

One member damaged, three members, one host, TCP; packed segments, a second storage root, more than 1,024 deleted files
in one rebuild, files under a hashed or cross-group parent (the plain files were created and unlinked in the root, on the
log path), a damaged state record on the first damage, a stop in the middle of a scan that had already fenced some
files, load during the rebuild: NOTRUN. In the measured history the deletions were never checkpointed (the deleters were
held); a checkpointed death still refuses stores by reading. Looks are 10 s apart. A late store through a daemon: NOTRUN.

## Evidence

Outside Git on the Mac: `~/efs-artifacts/k229-20261201/` (`SHA256SUMS`, SHA-256
`08731bf82b75a177b97f905bf426905fb60937ac20096133a17854c1b648312b`): results, daemon and mount logs, build logs, hashes
and the measurement diff; shared with the [record-lock page](k227-k228-witness-20261201.md). The host tree was deleted.

## Fix, part 1: the proof of deletion (Dec 6, branch `claude/k229-reclaim-rebuild-8fa9f6`)

Row: [K229](../k/K229.md), stays OPEN (part 2 below). Verdict: part 1 PASS on the `complete` cell, part 2 NOTRUN.

**What changed.** Plain `unlink()` of the last name (`src/meta/meta_apply/namespace.c`), the last close of an unlinked
file (`efs_meta_apply_reclaim`, `reclaim.c`) and the `drop_row` path of `efs_meta_apply_reap_done` (`sweep.c`) delete the
inode row in one batch with a new item from `meta_ver_mark_item` (`rows.c`): the version key of the inode key, set to
its old value plus 1. That is the proof of deletion the rebuild (`server_raft_host_inode_reaped`) and the inode allocator
(`alloc_inode_unused`) read. The allocator now treats a plainly deleted number as used, as the design says.
Version keys are kept for good, one per deleted file (about 28 bytes each); removing them would undo the guard.

**`drop_row` by reading.** The reap marker and the row delete are written in one batch by unlink and reclaim, and a
zero-link row gets an orphan index, not a reap marker, so a row with nlink 0, no lease and a reap marker was not
reached by any path read; the mark is there for the case it is. No unit case reaches it.

**Unit cases (red on devel, green here).** `tests/test_meta_apply.c: test_k229_unlink_leaves_version` (fails on devel
92b5e4b3b at line 98: "unlinked file: version above 0") and a check in `tests/test_session.c` after the last close
(fails on devel at line 206: "reclaim leaves version"). Both run in `make test`.

**Mutants (each turns a case red).**
- drop the put in `namespace.c`: `test_meta_apply` red.
- drop the put in `reclaim.c`: `test_session` red.
- write version 0 instead of old + 1: `test_meta_apply` red.

**With daemons** (host `fcstor010`, ordinary user, loopback TCP, stores on the local disk of the host, three members,
8 GiB quota each, 1 MiB files; cell `complete`, 2 runs per tree, same preparation as above: 4 plain, 4 renamed, 4 linked
deleted files, 2 overwritten files; member 1's journal damaged, all three started). Devel 014e8ba5c with the same unit
cases against the branch with the commits above:

| After the rebuild ran to its end | devel | branch |
|---|---|---|
| plain deleted files left on member 1 | 4 of 4 (2 of 2 runs) | 0 of 4 (2 of 2 runs) |
| dead inodes fenced by the rebuild | 8 | 12 |
| member 1 fragment files of deleted files | 32 (2,228,224 B) | 0 |
| `used` per member (member 1, 2, 3) | 6,291,456 / 3,145,728 / 3,145,728 | 4,194,304 / 3,145,728 / 3,145,728 |
| `statvfs()` free | 17,167,286,272 | 17,171,480,576 (4,194,304 B more) |

On the branch the later stages of the run (ordinary restart, SIGKILL restart, a second damaged journal, an empty mount)
leave 0 of 4 plain files; 0 of 4 renamed and linked; 12 reads of living files with member 2 or 3 down: 0 bad; new
files: 0 bad, 0 inode numbers reused. Old copies of overwritten files stay while the files live (16 files), as before.
Driver `scripts/evidence/forced-reclaim/k229.py` (cell `complete`, build and run as in Method above); raw output deleted
with the host trees, not kept.

**Not done (part 2).** A stop or SIGKILL inside the rebuild is not resumed at the next start (`src/server/reclaim.c`;
cells `stop` and `kill`): NOTRUN here. The unit cases do not run the real `server_raft_host_inode_reaped`; the cell
`complete` does.

## Fix, part 2: resume a cut-off rebuild (Dec 7, branch `claude/k229-resume-rebuild`, from devel cd385b3b1)

Verdict: PASS on the cells `stop` and `kill` (1 run each per tree); the row's remaining owed items are listed below.

**What changed (`src/server/reclaim.c`).** Before a damaged journal is set aside, the member writes and fsyncs
`<storage_paths[0]>/.efs-reclaim-recovering` (and its directory). The recovery thread removes it, fsynced, just before
writes are re-admitted. A start that finds the file with a journal that verifies (the new, empty one the cut-off
rebuild left) stays fail closed (`reclaim_state=fail_closed_recovering`, data PUTs refused) and runs the scan again.
A file whose removal fails keeps the member fail closed, so the next start scans again. No old encoding is read.

**Unit cases (`tests/test_reclaim.c`, `make test`).** `interrupted rebuild resumes`: a corrupt journal, a start whose
rebuild cannot judge (no Raft host), a stop, then a start that must refuse a live inode's PUT with `EFS_ERR_IO`, and
once the oracle answers must fence the two dead inodes and remove the file. Red on devel cd385b3b1 at
`t_resume` (`reclaim_fail_closed` is 0 after the second start), green here. Mutants: resume off (`resume = 0`): red;
marker never set: red in `t_resume`; marker never removed: red in `t_fail_closed` (it asserts the file is gone after a finished rebuild; the check in `t_resume` is not reached). A removal that fails after the scan logs `reclaim: recovery scan finished but <path> could not be removed (errno=N)` and a marker that cannot be created logs `cannot create <path> (errno=N); refusing to start`; neither is covered by a case.

**With daemons** (`fcstor010`, ordinary user, three members, 1 run per cell and tree, driver
`scripts/evidence/forced-reclaim/k229.py`, cells `stop` and `kill`): deleted files of member 1 (plain / renamed /
linked, of 4 each) after the first start of all three members:

| Tree | stop | kill |
|---|---|---|
| devel cd385b3b1 | 4 / 4 / 4 left, until the second damaged journal is rebuilt | 4 / 4 / 4 left, same |
| branch | 0 / 0 / 0 | 0 / 0 / 0 |

After the second rebuild both trees end at 0 / 0 / 0; reads of living files were right and no inode number was reused.
**Limits.** The member-alone cell (`alone`, no end in 3,600 s) is not touched by this change; one run per cell; a stop
in the middle of a scan that had already fenced some files was not made separately; a store-level `PUT` for a deleted
file through a running daemon was not run.

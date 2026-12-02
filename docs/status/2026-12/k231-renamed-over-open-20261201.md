# K231: a file renamed over keeps its size for the descriptors still open on it (Dec 1)

**Verdict: PASS** for the fix on `amd` (three loopback TCP members, one mount, FUSE). `make test` on amd (rc 0, 642 s; its two link failures were harness stubs, fixed in `ac0bb0bce`), TSan (102 run) and ASan (116 run) on the pre-merge tree: one failure each, `k170_drain_scratch` (TSan, a 200 ms `waited` assertion in the write-pressure deadline case, code K231 does not touch) and `k206_namespace_size` (ASan, the same missing stub, fixed in `ac0bb0bce`; not re-run on amd). `make test-long`, RDMA and
separate hosts are NOTRUN. Row [K231](../k/K231.md) (blocks alpha: yes).

## What was wrong (POSIX terms)

One mount. Thread A has `open(f)` and `write()`s 16 bytes (buffered); thread B calls `rename(tmp, f)`. POSIX: the old
file is unlinked but stays a whole file through A's descriptor until the last `close()`: `write()` returns its count,
`fsync(fd)` 0, `fstat(fd).st_size` is what was written, `close()` 0.

On devel `05aab9b0c` the renaming thread's `close()` of `tmp` (its own file) returned `EIO` in 3 of 3 pinned runs
(`rename_open.py` now names the failing call), the driver ended with an error in 20 of 20 runs, and the direct case
below gets `EIO` from `fsync(fd)` on the old descriptor. After it, the descriptors of the old file got `EIO` from `close()` (346 in one run).

## Cause

- Client: `efs_export_rename` (`src/meta/metadata.c`) removed the victim's whole row (`efs_export_unlink`), where
  `unlink()` keeps a nameless ghost row (`nlink` 0) for open descriptors. The file's dirty chunk stayed in the dirty set
  with no row, so `report_dirty_ino_run` (`src/client/write.c`, the inode loop: "unlinked before the report; skip")
  sent no size record for it, and the fallback loop skips inodes that are in the dirty set.
- Member: `host_report_once` (`src/server/raft_host.c`, pack loop) refuses a whole REPORT when a chunk record has no size
  record for an inode whose row is live (it is: the file is open): `pack-nosize`, answered invalid argument (-5), log
  line `raft-host: REPORT rec ino=N ci=C has no size record; rejecting batch`. Every other INVAL site on the path was
  logged and none fired.
- Counts, one run: 224 inodes rejected by the member = 224 the client skipped for "no local row" = 224 in the client's
  `flush-meta ... efs_rc=-5` lines; 1,026 refused REPORTs; 346 `close()` EIO; 5 of 7 runs ended in EIO.

## The change

The last link of a regular file that is renamed over stays as a nameless ghost row with its size and chunks, exactly
as `unlink` keeps it, and only when the victim's row is the table's canonical row and it has no other link (otherwise
the old removal). The local size is therefore the one that travels in the size record: it is never older than this
mount's own writes. The ghost row is dropped by the existing last-close reclaim (`efs_client_stage_evict_ino`) once
no descriptor and no dirty data is left. The member's check is not relaxed.

## Victims with two links, and victims nobody has open

- Hard-linked victim, mounted (`test_k231_open_unlinked.py cases`, the hardlink cases, amd; in the first version `hardlink`): a file with links `a` and `b`, a descriptor
  open on `b` and then (second round) on `a`, the first name and the table's canonical row; a file is renamed over
  that name. PASS both rounds: `fstat(fd).st_nlink` is 1, a write of 200 bytes past the old end, `fsync()` 0, exact
  read back through the descriptor and through the other link, `close()` 0, no refused REPORT in the log. (A victim
  with two links takes the old removal path, as before: its other link keeps the data on the member.)
- Not open at the rename: `efs_client_rename_at` now calls `efs_client_stage_evict_ino(victim)` after the rename
  (the same reclaim `close()` runs), which drops a ghost that is not dirty, pinned or open. Measured with a debug
  print: for a victim the local table knows by name, the row is gone right after the call (`get` NOT_FOUND). With a
  victim that is open the row stays and goes at the last close.
- The loop of 10,000 rename-overs (`scripts/evidence/k231/rename_rows.py`, a build that prints the files table's
  `inode_count` every 1000 renames) shows +1 row per rename, 10,001 after 10,000, with the reclaim call and 10,002
  without it. Those are not ghosts: after the first round the local table no longer finds the victim by name
  (`lookup` -3 at the rename), so no ghost is made and the previous file's row stays as a cached live row with a stale
  `nlink` until the staging-cache evictor (cap `EFS_CLIENT_META_MB`) takes it. This is how the table behaved before the
  change too (the count does not depend on it); the bound by the cap was not measured here.
- Other-mount rename over a file this mount has open (K167's case): NOTRUN.

## Other records that can refuse a whole REPORT (by reading)

After the fix a REPORT that carries unrelated files is still refused whole (INVAL, retained, resent) by: a unit chain
that crosses inodes, exceeds `EFS_PUB_UNIT_MAX` or repeats a chunk (`host_pub_units_valid`); a size record with an
owed end of 0 and an epoch (`owed_end`); an unknown flag; a malformed chunk record (`pack-invalid`); a chunk record
without a size record. None of these is produced by a sequence of POSIX calls on a healthy mount that we know of; the
last one was the one that rename produced. Client-side ways a chunk record can still leave without its size record (found by the review, to be fixed on their
own branch): the repair list of the report builder is full (`EFS_REPORT_REPAIR_MAX`), or its GETATTR fails with
something other than NOT_FOUND (`write.c` about 3385); and a hard-linked victim loses its other links' rows on
rename (`efs_export_unlink`, devel behaviour, not widened by this change). Until then those two sequences can still
produce the refusal.
The client keeps the batch and resends it; per-file REPORTs carry one inode
only, so another file's flush is not held by it. The 30 s wait of an unrelated flush (`append-wait-timeout`) was
seen in 1 of 3 devel runs and 0 of 3 fixed runs; with 0 refused REPORTs on the fix it has no cause left, but 3 runs
do not prove it gone.

Already stated elsewhere, not decided again: [K167](../k/K167.md) (a file renamed over by another mount stays writable
through open descriptors: the member no longer removes a row with an open lease) and [K131](../k/K131.md) (open of the
name sees the old or the new file). Neither covers this mount's own local row.

## Results (amd, the fix tree on devel `05aab9b0c`; summaries in the pack named below)

| case | devel | fix |
| --- | --- | --- |
| direct: rename over the open file, write past the old end, `fsync` / `fstat` / read back / `close` (20 rounds) | `EIO` at `fsync(fd)` | PASS (5 runs, 3 to 4 s) |
| direct: the same with `unlink()` | PASS | PASS (5 runs, 2 to 4 s) |
| `rename_open.py same` with writes, 500 renames, four open modes (driver case) | exit 1 in 20 of 20 | exit 0 in 20 of 20 (7 to 8 s) |
| kept runs: `no size record` / `efs_rc=-5` in the logs | 1,129, 1,051, 1,028 / 361, 318, 269 | 0, 0, 0 / 0, 0, 0 |
| 8 jobs at once (amd, 8 processes, disjoint ports): rename, unlink, hardlink, driver | n/a | 3 to 4 s, 3 to 4 s, 3 s, 10 s (three drivers) |
| unit `test_hardlink_alias` (ghost kept, victim with another link removed as before) | assertion fails | PASS |

The driver's `bad_content` count is high in both builds: the writer modes overwrite the tags the reader looks for; the
test asserts errors only.

## Reproduce

```
make tests/faults/efsd efs-fuse efs-mgmt tests/test_hardlink_alias
./tests/test_hardlink_alias
EFS_EVIDENCE_PORTS=19900-19999 TMPDIR=/tmp/<run dir> python3 tests/test_k231_open_unlinked.py cases   # rename, unlink, hardlink, hardlink-other on one cluster; also: driver, hardlink-driver
EFS_EVIDENCE_PORTS=... K126_KEEP=1 K126_ROUNDS=500 K131_WRITE=1 K131_MODES=rdonly,wronly,trunc,creat \
  python3 scripts/evidence/k126/rename_open.py same        # names the failing call; grep the logs for the counts above
```
Linux with FUSE, loopback TCP; clean the run directory and mounts after. The devel column: run the same commands on
a tree with `src/meta/metadata.c` from `05aab9b0c`. Tests are in the `make test-long` list with budget rows
(rename 5 s, unlink 5 s, hardlink 5 s, driver 15 s; measured with 8 of them at once on amd, x1.25 rounded).

## Limits

One host, loopback TCP. Not run: other mounts renaming over (K167's case), `make test-long`, RDMA. Raw outputs: Mac `/Users/mike/efs-artifacts/k231-20261201/` (`SHA256SUMS`); not in Git.

## Piece 2, item 1: a victim with another link (Dec 1)

`efs_export_rename` removed a victim that had another link with `efs_export_unlink`, which drops every alias row and the
chunks: the other name then lost its size and data (fsync EIO, st_size 4,096, wrong blocks). It now removes only the
victim's name through `efs_export_unlink_name_ex(.., keep_last=1)`, as `unlink()` does; the other link keeps its row,
size and chunks with a link count of one. Unit: `tests/test_hardlink_alias.c`. Acceptance: the Facts witness driver
`scripts/evidence/k231/rename_open.py` (from `claude/k231-witness-facts`, f66fa8a55), 100 rounds per cell on amd, three
loopback members, FUSE, `EFS_EVIDENCE_PORTS=19500-19599`: `link one`, `link two`, `rename two`, `unlink one`: 0 of 100
rounds fail in each (devel and piece 1: `link` 100 of 100). Report-builder and ghost-lifetime items are not done.

Since the first measurements the four sequential cases (rename, unlink, hardlink, hardlink-other) run as one command,
`cases`, on one cluster start: 2.7 to 4.2 s at 8 jobs on amd (24 runs, six of the eight jobs this command), one row of
10 s instead of four of 5 s. Each failure names its case (`K231 case rename: ...`). On devel `55df57d87` the command is red
at the rename case in 3 of 3 runs; `driver` takes 4.0 to 4.8 s and `hardlink-driver` 2.9 to 4.5 s in the same load.

## Piece 3 (Dec 2): the report builder, the ghost of an unlinked file, st_nlink 0 and ftruncate

- **A chunk record never leaves without its size record.** `report_hold_unsized` (before both claims in
  `report_dirty_ino_run`) holds the records of a file that has no size record in the REPORT; the other files' records go.
  A dirty inode without a staged row now goes to the repair list when it has chunk records (before, its records
  left unsized); the repair pass notes a NOT_FOUND answer (the file is gone: its records ship, the member skips them),
  and a full repair list or a GETATTR failure of another kind leaves the file unsized, so it is held. Unit:
  `tests/test_k231_unsized_records.py` (one case per path, the order and sequence numbers of the rest kept) and the
  sliced harnesses of the report loop (`test_k122_report_loop`, `test_report_retry_eof`; a GETATTR failure now holds
  the records where it used to ship them).
- **The ghost of an unlinked file.** `efs_client_unlink` calls `efs_client_stage_evict_ino(victim)` after the commit, as
  `rename_at` does (it takes a nameless row that is not dirty, pinned, open or locked). 10,000 times write `v`, unlink
  it, one mount, amd, a build that prints the files table's `inode_count` every 1000 calls (`scripts/evidence/k231/rows_patch.py`,
  `scripts/evidence/k231/unlink_rows.py`): devel `58d72fbe0` 1,001 ... 10,001 rows; this change 1 throughout.
- **The rename loop is not a ghost.** `rename_rows.py` (10,000 rename-overs of a closed file): 1,001 ... 10,001 rows
  on devel and with this change alike. Debug prints at `rename_at` show the cause: after the first round the local
  table does not find the name `v` before the next rename (`lookup` -3), though it finds it right after the previous
  rename, so there is no victim by name, the previous file's row is not a ghost and stays as a cached row until the
  staging evictor (cap `EFS_CLIENT_META_MB`) takes it. What removes the name between the two renames (the
  `open(O_TRUNC)` or the create that follows) was not found; the growth is bounded by the cap, not measured here.
- **st_nlink 0 and ftruncate through the descriptor** are asserted in the `cases` command: after the unlink or the
  rename-over, `fstat(fd).st_nlink` is 0; after the write and read-back, `ftruncate(fd, 5000)` returns 0, the size is
  5,000 and the first 5,000 bytes read back exact. Both held on the first run (no code change was needed for them).

### Piece 3, after the review (Dec 2)

- **What a held file returns.** `fsync()` and the flush of `close()` already turn every failed REPORT into EIO (ENOSPC for a
  full quota) in `src/client/efs_fuse/write.c` (`fuse_fsync_run`, `efs_fuse_flush_ino`); the EBUSY of the held-record wait
  reached a caller that maps through the generic table: the REPORT before a truncate (`ftruncate()` EBUSY). Records held
  for want of a size record now end a sync REPORT with EIO (`EFS_ERR_QUOTA` as before behind a refused byte), not EBUSY;
  EBUSY stays for a unit that is not whole in time.
- **No stack of timeouts.** Records held for want of a size record wait for no unit or writer, so
  `report_dirty_ino_complete` gives them one more round (the unit wait of the round is real progress) and then ends: two
  runs, two GETATTRs at most, not the 16 rounds. The records stay dirty; the next flush asks again.
- **Whole-mount sync and unmount.** A REPORT of the whole dirty set sends every other file's records and holds the
  unsized file's, then returns EIO. The unmount drain (`efs_client_note_meta_change`, every 200 ms for up to 60 s) and the
  stop loop (10 ms) go round again; a file unsized for one round is sized the next, so the 60 s never run out and no
  DATA LOSS is printed; one that stays unsized for 60 s is reported, which is the truth. Neither loop spins: each pass
  asks the server once for each file in the repair list (at most 8) and sleeps.
- **A repair list of one entry per file.** The fallback for a chunk-only file with no row checked the size records, never
  the repair list, so a file of 8 chunks filled all 8 places with itself and every other file without a row was held
  in every round. `report_repair_add` takes one entry per file; a unit case.
- **Unsized records can still leave on purpose.** Without memory (`report_hold_file` cannot allocate; the size record
  dropped in `report_claim_sizes` when its index cannot be allocated, and the held-record list that cannot grow) the
  records stay in the REPORT and the member refuses the whole batch, which retains everything and is sent again.
- **Cost of the scan for a dirty file without a row** (under the snapshot lock, in the first loop): one REPORT with 768
  records and 100 dirty inodes with no row and no record of their own (a full scan each): 26 microseconds on amd
  (1,552-byte records, one cache line read per record).

## Piece 4: the last link renamed over (Dec 2), not reproduced

- **What the branch would need.** The `else` branch of `efs_export_rename` (`efs_export_unlink` of the victim) runs for a
  non-directory victim with `nlink <= 1` only when two rows of the inode exist and `inode_ptr()` resolves to the other
  one, not to the row of the name renamed over; the file's row and chunks then go.
- **What was run** (piece 3's code, amd): `link(a, b); unlink(a)` and the reverse, then a descriptor on the surviving
  name, writes, a rename over it, a write past the old end, `fsync()`, read back, `close()`: the same directory, every
  ordered pair of two directories, and every pair of four (once): `fsync()` 0, `st_size` exact, `st_nlink` 0, exact
  read back. The unit `tests/test_hardlink_alias.c` does both unlink orders on a plain export: the surviving name's row is
  the canonical one, so the ghost branch is taken and the row keeps `nlink` 0 and its size. Both are kept as guards
  (the `last-link` case of `cases` and the unit case).
- **Not shown.** The sharded export (the client's, `EFS_KV_SHARD_BITS`) with the name and the inode on different
  shard tables: a sharded unit did not get a faithful setup (`rename_at` answered INVAL, the root row not in the
  shard table chosen). No change was made to the branch.

## Rename-over row growth (Dec 2): cause, bound, proposed fix (no code yet)

- **Symptom.** 10,000 rounds of `write v; create m; rename(m, v)` in one directory (`scripts/evidence/k231/rename_rows.py`)
  leave 10,001 rows in the mount's table: the closed victim of every rename is not reclaimed.
- **Cause.** The reclaim in `efs_client_rename_at` finds the victim by the local name `v` after the RPC. From round 2 on
  the name is not in the local table (probe: `local=0` while the request names the right victim). It is present at the end
  of every rename and gone at the next one: `open(v, O_TRUNC)` ends in `efs_client_truncate`, which upserts the SETATTR
  reply (`ops.c:2056`). The reply has parent 0 and no name; `efs_export_upsert_inode` reads a different parent as a rename
  and rebinds the row to parent 0, dropping its dentry (backtrace: `efs_fuse_truncate_run`, `efs_client_truncate`,
  `efs_export_upsert_inode`; `k231-rebind ino=9298 from=1106/v to=0/`). The same upsert is in `efs_client_setattr`
  (`ops.c:1910`, every setattr without mode or owner: size, times); the unlink path's local lookup misses the same way for a file truncated before its unlink
  (not measured).
- **Bound.** About 4.7 KB per leaked row (47.3 MB for 10,001 rows, table slabs included). The row LRU evicts them at
  `EFS_CLIENT_META_MB`: at 16 MiB the table saw-tooths between 0.9 and 22 MB over 40,000 rounds (rows 176 to 4,302), no
  growth. At the default 256 MiB the leak therefore holds up to 256 MiB (about 55,000 such rows) before eviction starts;
  nothing is lost, the rows are re-fetchable. A mount that truncates and renames over files all day sits at its cap.
- **Proposed fix (needs the lead's go).** In `efs_client_truncate` and `efs_client_setattr`, give the reply the held
  row's parent and name before the upsert, as the K220 line already does for set-ID bits (`efs_export_get_inode` is
  there). Not in `efs_export_upsert_inode`: a nameless row from the server may be meant (ghost). Test: the
  `rename_rows.py` count falls to 1, plus a unit that upserts a parent-0 reply over a bound row. Also grep the other
  upserts of server replies for the same parent-0 shape.
- **Method.** Measurement build: `python3 scripts/evidence/k231/rows_patch.py <tree> [vic]` on a copy (`vic` adds the
  lookup and rebind probes; keep with `K231_KEEP=1`). amd, 3 loopback members, FUSE, `EFS_EVIDENCE_PORTS`, run at
  `EFS_CLIENT_META_MB=256` (10,000 rounds) and `=16` (40,000 rounds). Raw logs not committed.

## Rename-over row growth: the fix (Dec 2), `claude/k231-rebind`

- **Rule.** `efs_export_upsert_inode` (`src/meta/metadata.c`): a reply with parent 0 and no name keeps the parent the
  row has. It writes no name back: a row that is already unbound or a ghost stays so; a reply that does name a binding
  still moves the row. A hard-linked ino's reply is applied to the row `inode_ptr` finds for the ino (as before); every
  alias row keeps its own parent and name and takes the shared attributes (`sync_hardlink_attrs`). A descriptor opened
  through either name therefore changes the same row.
- **Staleness.** Not more than before: the local binding is read-only for this reply. If another mount renamed or
  unlinked the name meanwhile, this mount's lookup of the old name finds its (stale) binding exactly as it did before the
  truncate, and the member validates it as today; before the fix the truncate removed that binding and the lookup asked
  the member at once. Mounted check `rebind` (its own command `test_k231_open_unlinked.py rebind`, row 8 s: eight copies at once on intel1, 3 rounds, slowest 5.9 s; `cases` is as on devel): B renames the file (round 2: unlinks it), A truncates through
  its descriptor; A's lookup of the old name is ENOENT, of the new name the inode. It also passes without the fix (the
  member decides in both), so it guards against new staleness and does not show the fix.
- **Every upsert of a server reply over an existing row** (`ops.c`): 1228 and 1321 (getattr adopt, 1321 is a directory's
  attributes, which flipped the directory's own binding), 1729 and 1733 (create), 1910 (every setattr without mode or owner, so utimens()/futimens() too: the guard at 1905 is
  only `!(mask & (MODE|UID|GID))`), 2056 (truncate), and 2176 and 2345 (`efs_export_upsert_namespace`): fixed by the rule above.
  1299 and 1439 (link count, set-ID, size from the held row) upsert a copy of the held row and keep its binding.
  chmod and chown go through `efs_export_set_mode`/`set_owner`, which do not upsert; no fallocate path upserts. On devel
  the accidental cure for a stale name (the truncate unbinding it) is gone: the member decides, as the `rebind` check shows. Unit `tests/test_hardlink_alias.c`: a parent-0 reply over a bound row, one case per shape (size, times,
  link count, set-ID bit, content epoch, a directory), an unbound ghost, the two names of a hard link, and a reply that
  names a new binding, the survivor of a hard link whose other name is unlinked (size 777, resolves); red on the old `metadata.c` ("reply shape 0 unbound the row"), green on the fix.
- **Measured** (amd, 3 loopback members, FUSE, 10,000 rounds, `rows_patch.py [lk]` builds, before = piece 4 head,
  after = the fix): `rename_rows.py`: rows 10,001 (47.3 MB) before, 2 (0.26 MB) after. `unlink_rows.py` with an
  `open(O_TRUNC)` before the unlink (`K231_TRUNC=1`): before, the probe never ran in 10,000 rounds, i.e. the local
  lookup found no victim every time (your guess holds; the row count itself was not measured); after, 1 row. Without the
  truncate: 1 row before and after, but the table's bytes grew 1.4 to 13.4 MB before and stayed at 0.19 to 0.22 MB
  after. Explained (review): `idx_put` and `idx_get` reject key 0, so `child_vec_get(ex, 0, 1)` never finds a vector for
  parent 0 and allocates a new one on every call (`metadata.c`, `child_vec_get`); on devel each flip of the directory's
  row to parent 0 leaked one vector. The branch still leaked one per first-seen row arriving with parent 0; `child_idx_add`
  now returns for parent 0 as `name_idx_put` does, and the unit asserts `child_vec_count` is unchanged after parent-0 upserts. The two rows left
  after 10,000 rename-overs are the directory `d` (parent 1) and the live file `v` (parent `d`, nlink 1, the last
  round's file); the temporary names' files are gone. Member lookups of 10,000 `open(O_TRUNC)`, write, close, `stat` rounds
  (`scripts/evidence/k231/lookups.py`): 40,000 `efs_client_rpc_lookup_parent` calls before and after, so no lookups are saved in that
  loop: the cost removed is the missed victim in rename and unlink, not a member lookup per open.
- **Owed.** The growth was bounded by `EFS_CLIENT_META_MB` (256 MiB default, about 55,000 such rows, nothing lost, rows
  re-fetched); the fix removes the cause for the truncate, setattr and attribute-reply shapes above.
- **Gate note (Dec 2).** d4_progress timed out under TSan and ASan on amd on this head and on devel 00d638a88 alike; amd's disk was 88 percent full.

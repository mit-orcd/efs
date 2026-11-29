# A mount that renamed a file kept its old size and mtime (Nov 27 2026)

Current disposition: [K174](../k/K174.md) is **VERIFY**, **blocks alpha: yes**;
the fix is on devel since wave 130 (gate `31cc06b36`). The **candidate run
is still owed**. The checkpoint below records the original pre-merge results;
its “not merged, no gate run” statement is historical.

## Historical pre-merge checkpoint (November 27, 2026)

Verdict: **data-affecting defect, reproduced on devel `19bdc27db` (FAIL): after another mount truncated a file, a
1-byte write on the mount that had renamed it put the old length back on disk, zeros past the new end. Fixed by
`acc5047f0` on branch `claude/r3-stale-attrs` (PASS: the byte check, the same table after it and a new two-mount test).
The coordinator's independent review of `cec3e6986` said merge with nits; the changes made for the nits are not
re-reviewed. Not merged, no gate run.** Found while measuring [K167](../k/K167.md). Row K174, **blocks alpha: yes** (on devel
`5d801ada1`).

## Cause

- `efs_client_rename_at` ([ops.c](../../../src/client/ops.c)) marked every renamed non-directory dirty, with no data:
  an inode-only mark.
- `efs_client_ino_has_unpublished_data` ([write.c](../../../src/client/write.c)) counts that mark. So
  `overlay_local_size` answered `getattr` and `lookup` with the renaming mount's own size and mtime over the server's,
  and `adopt_rpc_inode` refused a shrink or an older mtime into the local row.
- A later non-append write on that mount published the old length ([bytes on disk](#wrong-bytes-on-disk); the write
  path was not traced in code).
- This explains truncate down, shorter rewrite and times set back. Growth and a newer mtime are adopted even with the
  mark, and `chmod` is fresh because mode is never overlaid.
- Traced live before the fix: `overlay ino=6281 rpc=5000/… local=8192/… rec=1 marked=1 chunks=0 pub=0 dcache_pin=0`.
  After it, no line of the traced renaming mount has `rec=1 marked=1 chunks=0`.

## Wrong bytes on disk

[`byte_check.py`](../../../scripts/evidence/r3/byte_check.py) on nuc: product `efsd` and `efs-fuse` (not the fault
build), 3 members started with the `k33_daemons.py` arguments (`--quota 1G --writers 2`), no client setting (no
`EFS_CLIENT_*`, `EFS_FAULT_*` or `EFS_TEST_*`), `EFS_TRANSPORT=tcp`. Sequence: a file of
8192 bytes; rename on mount A; truncate to 5000 on mount B (B reads 5000); on A open, write 1 byte at offset 0, close;
unmount A and B; a new mount C on the third member reads size and content. No call returned an error.

| Case | Before: C reads | After: C reads |
|---|---|---|
| A only renamed a file B wrote; nothing on A between B's truncate and the open | **8192 bytes, zeros from 5000** | 5000, exact |
| A wrote the file, closed it, renamed it (A stats it before the write: 8192 before, 5000 after) | **8192, zeros from 5000** | 5000, exact |
| control: never renamed | 5000, exact | 5000, exact |
| A writes, renames with the descriptor open and nothing flushed, writes 100 more, closes (to a new name; over a file) | 8292, exact | 8292, exact |
| not a default: a third mount with `EFS_CLIENT_META_MB=16` writes and renames 800 files, one per directory | 800 exact; evictor dropped 4551 rows, 701 tabs | 800 exact; 4448 rows, 704 tabs |
| Verdict | FAIL, 2 of 6 cases | PASS, 6 of 6 |

An earlier revision of the script (A also stat'ed in the first case) gave the same two failures and the same pass
(runs `byte-before2`, `byte-after`). Its first run (`byte-before`) put 1500 files in one directory; the evictor
dropped nothing, which fails that case by design, hence one directory per file.

## Why the mark existed

- `af6f380cf` (Aug 25) added it after create and both renames (not link) and gives no reason. Likely reason (reading
  of history): the close's size REPORT was batched and async, so a rename reply could carry a stale size of 0 (the
  comment `7fa99e806` put on why rename did not upsert the reply), and the mark kept the local size and mtime in charge.
- A row that owes data now has its own mark, and today's REPORT inode record sends no name, so `718be2fb0`'s later
  reason (the evictor drops the row, the report skips it) cannot lose a name. `1f4ab2a7e` (Nov 10) took directories out.
- Live after the change: unflushed data across a rename arrived whole, and 800 files written and renamed on a mount
  capped at 16 MB, whose evictor dropped rows and tabs in that run, all read exact (table above; which rows it dropped
  was not recorded).

## Could the mark alone change the server

No, by reading `src/server/raft_host.c` at `19bdc27db`. A REPORT with no chunk record is answered OK and applies nothing
(`host_report_once`, `if (count == 0)`), and otherwise an inode record is read only to give its size to the chunk
records of the same inode (`sz = irecs[j].size`); its mtime is not read there. So the data-less mark draining by itself
could not push the old size over another mount's truncate. It took a later write on the renaming mount: that file's
chunk record then carried the stale local size, which is the failure shown above. So, from this defect, an existing
store holds an undone truncate only where the renaming mount wrote to the file afterwards (by reading; the `long-src`
run below, where B's values survived A's unmount with no write, agrees but does not prove it). Not run against an older
server.

## Other callers of `efs_client_mark_ino_dirty`

| Caller | Marks a file that has no data? |
|---|---|
| `efs_client_rename_at` | yes: removed by `acc5047f0` |
| `create_stage_inode` with publish | yes for a regular file, reached only through `efs_client_create*` (`efs_bench`, `tests/test_k88_chunk_hints.c`). FUSE reaches publish only through `mkdir` (a directory is not marked); FUSE create and symlink pass publish 0 |
| five in `write.c`: `dirty_snap_remark_locked`, `dcache_put_now_budgeted`, `dcache_note_size`, `report_units_remark`, `write_chunks_no_replicate` | no, by name and reading: a failed flush re-marked, after a PUT, a write's size, held chunk records, written chunks; the paths were not each run |
| hard link, `chmod`, `chown`, set times, truncate, `O_TRUNC` | do not call it: link and setattr apply the reply; truncate publishes dirty data first, then sends setattr |

Live on nuc, before and after: A hard-links, chowns or rewrites with `O_TRUNC` a file, or holds one it opened with
`O_TRUNC` or `ftruncate`d; B then truncates, rewrites shorter or sets the time back. 15 of 15 cases were fresh on A at
its first stat with both builds ([`stale_attrs.py`](../../../scripts/evidence/r3/stale_attrs.py)).

## Fix

The mark is removed; nothing else changes in behaviour. The server commits a rename before it answers, so the renaming
mount owes no REPORT. Marks the file already has (from writes) stay. Nothing in `write.c`, `efs_fuse/write.c`,
`append.c` or `bufpool.c` changed.

**What the old test assertion guarded.** `tests/test_committed_directory_stage.py` asserted that renaming a regular file
adds the mark (`marks==6` from 4). The comment that `1f4ab2a7e` replaced said why: the row had to be dirty before the
stripes dropped, or the staging evictor could forget it and the REPORT would skip a name no longer staged. With no mark
no REPORT is owed, so there is none to skip. The test now asserts: a clean file gets no mark (4 stays 4; fails on the
old `ops.c`), a file already marked keeps it (6 stays 6), pins and locks balance, and, as before, the row is still
pinned after the stripes drop. After the review the test also stubs the calls that can drop a mark (a REPORT, teardown)
and counts mark calls: a rename that reports a regular file's mark away fails the marked-file assertion. A file with
unpublished data is held by its own marks and pins ([stage_evict.c](../../../src/client/stage_evict.c) rules 1 and 2;
by reading). Neither version of the test runs the evictor.

**Gate test.** [`tests/test_renamed_truncate_live.py`](../../../tests/test_renamed_truncate_live.py), in `test-long`,
budget 10 s: three loopback daemons, mounts A and B; A renames a file (one B wrote, one it wrote itself), B truncates to
5000, A stats and writes 1 byte; a third case renames with unflushed data; a fresh mount reads all three. nuc: on the old
source 2 of 2 runs FAIL (A stats 8192; the fresh mount reads 8192, 3192 zeros; 5.4 and 5.0 s), after the change 3 of 3
PASS (6.0, 6.7, 6.1 s). Trees: old is `36ea486db` plus the test; new is `3909bdbd1` plus the `Makefile`, budget row and
two test files later committed in `0bf8b6941`. Builds: old `ee9e94bf25da5fdc…` `ops.c`, `efs-fuse` `8413f9f2a841606c…`, fault `efsd`
`9b1cccef39ae4fa4…`; new `0f1a4db9dfbc61c8…`, `72ba4d36762ef823…`, `0f5a9e5325a8bf99…`; test `02eb869a793bf55e…`. The
changed `test_committed_directory_stage` and `test_make_test_recipe` (177 budget rows, 1657 s of 1750 s) PASS on the Mac
and nuc.

## Source, builds, environment

| Host | Before | After |
|---|---|---|
| nuc: Rocky 10.2, kernel 6.12.0-211.67.1.el10_2, libfuse 3.16.2, GCC 14.3.1, 8 cores | `36ea486db` (`src` as devel): `efsd` `f6b7cb4ff625178b…`, `efs-fuse` `d65674a9f638908c…` | `acc5047f0`: `efsd` `b72e7f2c5fcaa9a8…`, `efs-fuse` `7386b2160d37b200…` |
| node9900: kernel 5.14.0-687.39.1.el9_8, GCC 11.5.0, 192 CPUs, libfuse from `/data1/efs/deps/libfuse` | tar of `6ede10a1e` plus diff `d22ac6c7f15f0cf8…` to devel: `efsd` `ea3cc3594b406008…`, `efs-fuse` `b671144a32db7003…` | same tar plus diff `f24b5d01afef56a3…` to `acc5047f0`: `efsd` `183c79afcfbff269…`, `efs-fuse` `8e2e210748a9330d…` |

The byte check and the 15 caller cases used a later nuc build of the same two sources (`36ea486db`; `cec3e6986`,
`src` as `acc5047f0`): `efsd` `be7f9e3ce0b0bf4a…` and `8b8dfe1a5fcba1d5…`, `efs-fuse` `9f176bc9648707a1…` and
`797b27772da70042…`; `byte_check.py` `a47940ed0a3aff0c…`.

`ops.c` is `ee9e94bf25da5fdc…` before and `0f1a4db9dfbc61c8…` after on both. Cluster: 3 members on loopback,
`tests/k33_daemons.py` defaults, stores under the run directory, two FUSE mounts (A on member 1, B on member 2); on nuc
ports 18900-18999. The client's FUSE replies use entry and attribute timeouts of 0. Traced builds add
[trace_patch.py](../../../scripts/evidence/r3/trace_patch.py) (one line per attribute decision with `EFS_R3_TRACE=1`);
`efs-fuse` on nuc `a505129db26c7e35…` before and `e109c01df956197e…` after, on node9900 `336091d5e1f888ad…` before.
node9900 load at start 4.5, no `efsd` running; another user's EFS mount on the host was not touched. The exit codes of
the node9900 `stale_view_live.py` runs were not recorded (the wrapper logged a literal `rc=$?`); completeness rests on
15 result rows and the script's end lines in each log.

## Results

[`stale_view_live.py`](../../../scripts/evidence/k167/stale_view_live.py): A renames, B changes the target by path, A
stats at once and 2 s later; 5 rounds per operation. Cells are rounds stale on A (at once, after 2 s). B read its own
change every time.

| Run | truncate | utimens | chmod |
|---|---|---|---|
| nuc before | 5, 5 | 5, 5 | 0, 0 |
| nuc after | 0, 0 | 0, 0 | 0, 0 |
| node9900 before, run 1 | 3, 1 | 5, 0 | 0, 0 |
| node9900 before, run 2 | 3, 1 | 1, 0 | 0, 0 |
| node9900 before, traced | 1, 1 | 4, 0 | 0, 0 |
| node9900 after, runs 1 and 2 | 0, 0 | 0, 0 | 0, 0 |

Earlier the same night nuc gave the same 5, 5 on `6e09dea4e` and `ebf56dfca`, and fstor007 (5.14) showed most cases
fresh after 2 s. On node9900 the traced renaming mount's stale answers carry the data-less mark, and where a later stat
was fresh the mark had gone. **What removes it on 5.14 was not traced.**

[`stale_attrs.py`](../../../scripts/evidence/r3/stale_attrs.py) on nuc, 96 cases before and after: B truncates down or
up, rewrites shorter with `O_TRUNC`, sets times back or forward, or chmods; A is polled for 3 s.

| A's state | Stale on A before | After |
|---|---|---|
| closed, fsynced and closed, never opened, `mknod`; A truncated, set times or chmod'ed it itself first | none | none |
| open and synced, open read-only | none | none |
| renamed by A (new name, over a file, across directories, only renamed) | truncate down, rewrite, time back | none |
| renamed and held read-only | the same by path and descriptor; a descriptor read returns 8192 bytes | none |
| open with unflushed data, also renamed in that state | truncate down, rewrite, time back and forward; A's publication then undoes B's truncate, rewrite or time back | unchanged (allowed: unpublished data); where A also renamed, A's 8192 bytes reach B intact in all six operations (followed by zeros after the truncate up) |

A 1-byte write on A after B's change (9 cases, nuc):

| A's file and descriptor | Before (length B reads) | After |
|---|---|---|
| renamed, new or held descriptor, B truncated to 5000 | 8192, zeros from 5000 | 5000 |
| renamed, B rewrote to 3000 | 8192, zeros from 3000 | 3000 |
| renamed, held `O_APPEND`, 10 bytes | 5010 | 5010 |
| renamed, B set the time back, A only `fsync`s | A stale until the `fsync` | fresh before it |
| never renamed (controls) | 5000 | 5000 |

Also before the fix (nuc, `ebf56dfca`): three renamed cases stayed stale for 60 s and B's values survived A's unmount
(run `long-src`); a listing or an open without a close left A stale, while open and close, `fsync`, or closing a held
descriptor made it fresh (run `trace-act`).

Tests after the fix. Mac and node9900 (Python 3.9.25): the 15 tests that name `ops.c`,
`tests/test_k165_rename_stale_pause.py` and `tests/test_rename_flags.py`, 17 of 17 PASS; these include every test that
names `efs_client_rename_at`. The changed test fails on the old source on the Mac
(`OPS_SOURCE=<old ops.c> python3 tests/test_committed_directory_stage.py`, at the first regular-file assertion). Also,
from `client/ops` rows of `tests/budgets.tsv` and a search for the mark's name: `test_bench_profile`, `test_d39_model`,
`test_fold_observation`, `test_pub_units`, `test_report_pressure` and `test_rdma_trace` PASS on the Mac;
`test_dir_ops_busy` and `test_k128_utimens_writer` (they need FUSE) PASS on node9900. `test_bench_cli`,
`test_qualify_driver`, `test_storage_principles` and `test_apply_unsupported` fail on the Mac, with the same last error
line on unchanged devel `19bdc27db`; they were not run on Linux.

## K174 row

The row is `docs/status/k/K174.md` on devel `5d801ada1`. The lines this page proposed for it:

- Title: A mount that renamed a file keeps its old size after another mount truncates it, and its next write puts the old length back on disk
- Cause: efs_client_rename_at marked a renamed file dirty with no data; the overlay took the mark for unpublished data, kept the local size and mtime over the server's, and a later write published that length.
- Owners: src/client/ops.c (efs_client_rename_at, overlay_local_size, adopt_rpc_inode); src/client/write.c (efs_client_ino_has_unpublished_data)
- Reproducer: tests/test_renamed_truncate_live.py: rename on A, truncate to 5000 on B, 1-byte write on A; a fresh mount reads 8192, zeros from 5000. devel 19bdc27db source, nuc, Nov 27.
- Invariant: A mount with no unpublished data for a file shows the server's size and mtime, and its later write never undoes another mount's completed truncate or rewrite.
- Owed: Merge and gate; byte check not run on kernel 5.14. Open: efs_bench's create still marks an empty file; efs_wb_pending is not in efs_client_ino_has_unpublished_data (untraced).
- Blocks alpha: yes. With no client setting another mount's completed truncate or rewrite is undone on disk and no error is returned.

## Not covered

No gate run. Open, found by reading and review, not changed here:

- `create_stage_inode` with publish still marks a regular file created through `efs_client_create*` with no data, the
  same overlay pattern on a path FUSE does not use (`efs_bench.c`, the empty `payload` file;
  `tests/test_k88_chunk_hints.c`). Not run.
- `efs_wb_pending` counts in `append.c`'s idle check but not in `efs_client_ino_has_unpublished_data`. Not traced.

`write.c` callers of the mark were read, not each run. The byte check and the new test were not run on kernel 5.14.
Symlinks, a rename racing a write on the same mount and the 4096-operation report drain were not run. The cost of a
close after a rename was not measured.

## Reproduce

Prerequisites: a Linux host with FUSE, `~/bin/edelete`, no listener on 18900-18999.

```bash
git archive 36ea486db | ssh nuc 'mkdir -p ~/efs-r3/src ~/efs-r3/tmp ~/efs-artifacts/r3-20261127 && tar -x -C ~/efs-r3/src'
```

```bash
git archive acc5047f0 | ssh nuc 'mkdir -p ~/efs-r3/after && tar -x -C ~/efs-r3/after'
```

```bash
scp scripts/evidence/r3/* nuc:efs-r3/
```

Then on the host. Build `src` and `after`, copy each to a `trace` tree, patch and build it. `table.sh` runs the K167
script, the matrix and the write cases (about 6 minutes per tree); every run is one screen with a 270 s limit and a
pre-run check (`<name>.pre`):

```bash
for t in src after; do (cd ~/efs-r3/$t && make -j8 all efsd tests/faults/efsd tests/faults/symlink-replay-client); done
```

```bash
cp -a ~/efs-r3/src ~/efs-r3/trace && python3 ~/efs-r3/trace_patch.py ~/efs-r3/trace && (cd ~/efs-r3/trace && make -j8 all efsd tests/faults/efsd tests/faults/symlink-replay-client)
```

```bash
bash ~/efs-r3/table.sh before src
```

```bash
bash ~/efs-r3/table.sh after after
```

```bash
A=$HOME/efs-artifacts/r3-20261127; bash ~/efs-r3/run.sh before-trace ~/efs-r3/trace ~/efs-r3/stale_attrs.py EFS_R3_TRACE=1 KEEP=$A/before-trace-logs CASES=renamed_only:trunc_down,renamed_new:utime_back,renamed_held:rewrite_short
```

```bash
A=$HOME/efs-artifacts/r3-20261127; bash ~/efs-r3/run.sh long-src ~/efs-r3/src ~/efs-r3/stale_attrs.py POLL=60 NOACT=1 END_UMOUNT=1 KEEP=$A/long-src-logs CASES=renamed_only:trunc_down,renamed_only:utime_back,renamed_over:trunc_down
```

The byte check (about 80 s per tree), then the 15 caller cases:

```bash
bash ~/efs-r3/run.sh bytes-before ~/efs-r3/src ~/efs-r3/byte_check.py KEEP=$HOME/efs-artifacts/r3-20261127/bytes-before-logs
```

```bash
bash ~/efs-r3/run.sh bytes-after ~/efs-r3/after ~/efs-r3/byte_check.py KEEP=$HOME/efs-artifacts/r3-20261127/bytes-after-logs
```

```bash
for t in src:before after:after; do c=; for s in selflink selfchown selfotrunc otrunc_held ftrunc_held; do for o in trunc_down rewrite_short utime_back; do c=$c,$s:$o; done; done; n=others-${t#*:}; bash ~/efs-r3/run.sh $n ~/efs-r3/${t%:*} ~/efs-r3/stale_attrs.py KEEP=$HOME/efs-artifacts/r3-20261127/$n-logs CASES=${c#,}; done
```

The gate test is in neither archive above. Copy it into both trees, then run it on each (it needs the build above):

```bash
for t in src after; do scp tests/test_renamed_truncate_live.py nuc:efs-r3/$t/tests/; done
```

```bash
bash ~/efs-r3/run.sh live-before-1 ~/efs-r3/src tests/test_renamed_truncate_live.py
```

```bash
bash ~/efs-r3/run.sh live-after-1 ~/efs-r3/after tests/test_renamed_truncate_live.py
```

[matrix.py](../../../scripts/evidence/r3/matrix.py), [actions.py](../../../scripts/evidence/r3/actions.py) and
[trace_of.py](../../../scripts/evidence/r3/trace_of.py) print the tables from the `.out` files;
[ports.py](../../../scripts/evidence/r3/ports.py), [run.sh](../../../scripts/evidence/r3/run.sh) and
[table.sh](../../../scripts/evidence/r3/table.sh) carry the port range and the paths above. On node9900: build each tree
with the same targets plus `efs-fuse efs-mgmt` against the libfuse prefix, then in a screen run
`python3 scripts/evidence/k167/stale_view_live.py` twice per tree, and once on a traced tree with `EFS_R3_TRACE=1
KEEP=<dir>`; read the `R3` lines of `renamer.log`. Clean up with `rm -rf ~/efs-r3` on nuc and by removing the run
directory on node9900.

Raw output (outside Git): nuc `~/efs-artifacts/r3-20261127/` and the Mac copy `~/efs-artifacts/r3-20261127/nuc/`,
`SHA256SUMS` sha256 `d0c0ceb3550dc3fc…` (192 files); node9900 `~/efs-artifacts/r3-20261127/` and the Mac copy
`~/efs-artifacts/r3-20261127/node9900/`, `SHA256SUMS` sha256 `eb31221139eb6541…` (31 files). Runs named `t-*` used
earlier revisions of `stale_attrs.py` that are not kept. The byte check and caller runs (`byte-*`, `bytes-*`,
`others-before`, `others-after`) are in `SHA256SUMS-bytes` there, sha256 `94636e35145e9698…` (45 files), on both. The
gate test runs and their build logs (`live-*`) are in `SHA256SUMS-live`, sha256 `902351fbdb69c231…` (12 files), on both.

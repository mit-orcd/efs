# K206: `rename()` and `link()` keep unflushed writes (Nov 29 2026)

Purpose: fix [K206](../k/K206.md) (blocks alpha) and gate it. Found and located on the
[facts page](facts-four-findings-20261129.md#follow-up-the-cause-rename-and-no-put-delay).

Verdict: **PASS** for the fix on the cells below (`fcstor010`, TCP). Full gate (`make test-all`) and RDMA: **NOTRUN**.

## In POSIX terms

| call on mount A, with `write()` returned and no `fsync()` yet | before | after |
|---|---|---|
| `rename(f, g)`: root to root, onto an existing target, directory to directory, root to directory, directory to root | returns 0; `stat()` shows the old published size; `fsync()` and `close()` return 0; every mount has the short file | size and bytes are the written ones on both mounts |
| `rename(f, g)` in one directory, `g` still known to A as a directory that B removed | same loss | kept |
| `link(f, g)`, `g` still known to A after B's `unlink()` or `rename()` of it | same loss | kept |
| controls: the same after `fsync()`, other-mount append, same-directory `rename()`, plain `link()` | correct | unchanged |
| **changed result:** after A's unflushed write at 128 KiB, B `truncate()`s to 4 KiB; A renames in the root, then `fsync()` | 4096 bytes (what a local file system gives) | 135168 bytes: zeros from 4 KiB to 128 KiB, then A's bytes. The recorded [K188](../k/K188.md) rule (as on NFS), and what a same-directory `rename()` gives on both builds |

## Cause and fix

The server accepts the call. The client then replays it on its own table. Where that replay fails, a fallback stored
the server's reply over the held inode row (`efs_export_upsert_inode`), including the published size, mtime and content
epoch. The next report claims no more than that size, so the written bytes stay stored above the end of file.

`efs_export_upsert_namespace` (`src/meta/metadata.c`), used by both fallbacks (`efs_client_rename_at`,
`efs_client_link`): for a regular file whose row is already held, keep **size, mtime (with nanoseconds) and content
epoch**; take binding, link count, ctime, mode, owner and the rest from the reply. A file with no held row, and a
directory, take the reply whole.

- The condition is "a row is held", not "the file is dirty": a replayed call never takes these three from the reply
  either, and a dirty test would race with a report that completes between the reply and the apply (by reading, not
  forced).
- Another mount's change still arrives, by the authority reads: an append (`grown-*` cells) and a cut of a synced file
  (`cut-synced-rename-root`) are seen on both builds. A held older epoch is kept (unit cell `rename, newer epoch`);
  that the server refuses an older claim at REPORT is K185 behaviour, read, not re-tested here.

## Why the local replay fails

Found with an instrumented copy of `src/meta/metadata.c` in the unit harness; line numbers are those of `891fa1dc2`.
The client's table is split by inode shard: a file's row is on the file's table, a directory's row on the directory's
own. The client tries `efs_export_rename_at`, then `efs_export_rename`; the first hands on to the second.

| call | local function and line | result |
|---|---|---|
| rename of a file in the root, between directories, from or to the root (both tries) | `efs_export_rename` 3363: the destination directory's row is not on the table the call works on | `EFS_ERR_INVAL` |
| file onto a name A still has as a directory (both tries) | `efs_export_rename` 3394 | `EFS_ERR_INVAL` |
| link onto a name A still has | `efs_export_link` 3048 | `EFS_ERR_EXIST` |
| source row not held (unit cell only) | `efs_export_rename_at` 3332, `efs_export_rename` 3359 | `EFS_ERR_NOT_FOUND` |

A same-directory rename below the root works because `efs_export_rename_at` hands on the parent's table, which holds
that directory's row.

**Not fixed:** the replay itself. So the local replay still fails for a `rename()` in the root, between directories and
from or to the root. A repair moves names between shard tables and touches child lists, rollups, a replaced target on a
third table and parent times, and would leave the stale-name cells failing. The guard closes every cell by itself. No
visible effect of the failed replay beyond the loss was seen: the old name is gone on both mounts after each `rename()`
cell, on both builds. Same family as W56 (ghost names).

## What the failed replay leaves in the mount's table

The review of the fix named three leftovers, by reading. None is new: the fallback before the fix left them too.

- After a `rename()` in the root or between directories, the old name's directory-entry row stays on the parent's table.
- After the `link()` fallback the old name has no local row while the link count is 2.
- After a `rename()` onto an existing target, the target's row is not removed.

`stat()` of the old name is still `ENOENT`: every LOOKUP asks the server (the review's reading; the `stat()` cells of the
run below agree).

`readdir()` does not show them. By reading, `efs_fuse_readdir_ino` (`src/client/efs_fuse/getattr.c`) builds a listing
from the server's readdir pages only (`efs_client_rpc_readdir_cur`). Measured with
[`readdir_after.py`](../../../scripts/evidence/k206/readdir_after.py): 10 cases (the seven `rename()` shapes root, root
onto an existing target, directory to directory, the same onto an existing target, root to directory, directory to root,
same directory; `rename()` onto a stale directory name; `link()` onto a stale name in the root and in a directory),
20 rounds each, three members, mounts a and b. Both mounts list the directories right after the call, after `fsync()`,
after the old name is created again or the first name is unlinked, and after all names are removed, and compare names and
`d_ino`. **0 findings and 0 errors in 200 rounds** on the build of `a6a3e2a32`, and again 0 and 0 in 200 rounds on devel
`0908af396` (private network namespace; `efsd` `809d219e5a662681025eb7a869eea3a4fc803c230e99c8cc63cd215609292c92`,
`efs-fuse` `e478a36463f28010f9f17ccca57bbcfb2a29b22619ecfffbb7896bb343408b67`; log
`fcstor010:~/efs-artifacts/k144-20261129b/readdir.log`, sha256
`15ee4d0b1749ac5d86082412ec3e29fbca199e47ace03f1484881a350418aa49`). Not run on the build before the fix. Other readers
of the local table inside the client were not traced.

## Other callers of `efs_export_upsert_inode` (`src/client/ops.c`)

| line | caller | verdict |
|---|---|---|
| 1106 | `adopt_rpc_inode`, no row held | safe: nothing to overwrite |
| 1172 | `adopt_rpc_inode`, update | safe: upserts local fields merged; shrinks only a file that is not dirty |
| 1194 | `adopt_rpc_inode`, directory | safe: directories only |
| 1306 | `efs_client_stat_open` | safe: the current local row with new link count and ctime |
| 1600, 1604 | `create_stage_inode` | unchanged: runs only when the local create fails, for an inode the server just made; a held row with bytes would need the mount to learn the number first (not shown reachable, not forced) |
| 1775 | `setattr_rpc_dual_apply` | safe: keeps size and epoch unless truncating; time changes report first |
| 1920 | `efs_client_truncate` | the new size is the intent; writes overlapping a truncate are K207, not examined here |

## Results

| check | before (`891fa1dc2` plus the two new tests) | fixed |
|---|---|---|
| [`test_k206_namespace_size.py`](../../../tests/test_k206_namespace_size.py), 13 cells | 8 fail | 13 pass (Mac and `fcstor010`) |
| [`test_k206_namespace_live.py`](../../../tests/test_k206_namespace_live.py), 18 cells | 11 fail, 3 runs of 3 | 20 runs of 20 pass, 3.9 to 6.0 s |
| [`link_size.py`](../../../scripts/evidence/facts/link_size.py), 34 cells, 60 rounds each (2040) | 15 cells short in 60 of 60 (before `fsync()`, after it, after `close()`); 19 cells 0 | 0 short in all 34 |
| [`scripts/evidence/k206/mutants.py`](../../../scripts/evidence/k206/mutants.py) | | 10 of 10 killed |
| 17 `ops.c` harnesses, `rollup_budget`, `rollup_allocation_failure`; `test_stage_evict`, `test_hardlink_alias`, `test_child_vec_index` | not run | pass |
| ASan entries `k206_namespace_size inode_lock_stripes stage_evict_lru rollup_budget rollup_allocation_failure` | not run | 5 of 5 pass |
| TSan, run directly: `k206_namespace_size`, `inode_lock_stripes` | not run | pass, no report |
| related mounted tests (list below) | not run | 12 of 12 pass |
| POSIX suite / two-client suite ([`scripts/evidence/k206/posix_run.py`](../../../scripts/evidence/k206/posix_run.py)) | 218 of 218 / 72 of 72 | 218 of 218 / 72 of 72 |

The 15 short cells before: `stale-dirty`, `stale-ren`, `stale-dir`, `stale-dirty@own`, `dirty+rename`,
`stale-dirty+rename`, `stale-ren+rename`, `stale-dir+rename`, `append+rename`, `live+rename`, `stale-dir+rename@own`,
`dirty+mvdir@own`, `append+mvdir@own`, `dirty+mvdir`, `dirty+mvup@own`. In each, B's later extend showed the cut bytes
again. Cell names: header of `link_size.py`.

Budget row for the mounted test: 15 s, 1 slot, `test-long`. The unit test is in `make test` (30 s ceiling).

## Tested

- Source: fix commit `0e05ca8f0`. Its `src/`, `include/`, `tests/*.py`, `Makefile` and `tests/sanitizer_check.sh`
  are those that ran (as WIP `f674fc62b`); it adds one `tests/budgets.tsv` row and `posix_run.py`. Before: `891fa1dc2`
  with the two new tests copied in.
- Build: base tarball `6ede10a1e` plus `git diff --binary 6ede10a1e <commit>`, `make -j12 all tests/faults/efsd`
  (gcc 11.5.0), exit 0, 10 warnings each, none naming `ops.c` or `metadata.c`.

| sha256 | fixed | before |
|---|---|---|
| `efsd` | `e03f70e700d1af8a8dea3d7eb662f7a44d5a33e131b208fd16a1bce9c2ea9af7` | `f651ef79327b04b473c6ab081f4c00e43f414889ac1e9110c6d3d4f224ff4d6c` |
| `efs-fuse` | `86d1046298f1f35f4e51876f0798e0a03df24a1d67f51854523470fc74ebee47` | `817bd76586d676695af2024f5282f46ab473393854564f503ac604ca0e4b65f1` |
| `efs-mgmt` | `e794e56cd1766981969378b97fde8f8649aaf141e9c4e4054418f79cdd0e15f2` | `a5bd74b3cecd3e01dbce89dd7f51f7e472011ced24445315299905ab5b1a125c` |
| `tests/faults/efsd` | `bd0a8edb1c7bbdb33d3d02a6fcffa553decae4bd8fe7dcc2b3e895fa17f72d22` | `2afcec4963dcc32e90fd3fb475b7b33fa7196bb617738280f2cbfc226c99780c` |

- Host `fcstor010` (24 cores, Python 3.9.25, private copy of libfuse). 3 members and 2 to 3 FUSE mounts on loopback,
  TCP, RDMA not used, buffered I/O, no fault variable, harness `tests/k33_daemons.py` (store quota 1 GiB in the live
  test, 64 GiB in the counts and POSIX runs). The before and fixed count series ran at the same time.

## Reproduce

From the root of a built tree, with `LD_LIBRARY_PATH` for libfuse and `TMPDIR` set (`make tests/faults/mapttl-client`
too, for `test_k185_read_truncate.py`):

```bash
G="python3 -u scripts/evidence/k185/gate_ports.py"; export EFS_EVIDENCE_PORTS=19400-19499
python3 tests/test_k206_namespace_size.py
python3 scripts/evidence/k206/mutants.py
$G tests/test_k206_namespace_live.py
$G scripts/evidence/facts/link_size.py --rounds 20 --cells synced,dirty,grown,stale-synced,stale-dirty,stale-grown,stale-ren,stale-seen,stale-dir,dirty@own,stale-dirty@own,synced+rename,dirty+rename,stale-dirty+rename,stale-ren+rename,stale-dir+rename,append+rename,live+rename,dirty+rename@own,stale-dirty+rename@own,stale-ren+rename@own,stale-dir+rename@own,live+rename@own,synced+mvdir@own,dirty+mvdir@own,append+mvdir@own,dirty+mvdir,dirty+mvup@own,synced+mvdir,synced+mvup@own,dirty+lndir@own,synced+lndir@own,dirty+recreat,stale-dirty+recreat
$G scripts/evidence/k206/posix_run.py OUT_DIR
$G scripts/evidence/k206/readdir_after.py
EFS_SAN_ONLY="k206_namespace_size inode_lock_stripes stage_evict_lru rollup_budget rollup_allocation_failure" bash tests/sanitizer_check.sh asan
EFS_TEST_TSAN=1 python3 tests/test_k206_namespace_size.py
EFS_TEST_TSAN=1 python3 tests/test_inode_lock_stripes.py
```

Related mounted tests, each through `$G`: `test_renamed_truncate_live`, `test_k121_unlink_link`,
`test_k121_client_refresh`, `test_k126_client_refresh` (`rename`, `unlink`), `test_k126_rename_guard`,
`test_k149_rename_stale_victim`, `test_k131_rename_open`, `test_k185_read_truncate`, `test_k189_mkdir_exclusive`,
`test_k189_name_matrix` (`root nested --families-ab`), `test_k193_kind_errnos`. Each harness removes its work
directory on pass.

Logs: `fcstor010:~/efs-artifacts/k206-20261129/`, 81 files listed in its `SHA256SUMS` (sha256
`0dfa8d1e455f63421faca5b5ae804d4e03b87bf881a463295258559682b20896`).

## Limits

- `test_k131_rename_open.py` starts its driver as a child process, which `gate_ports.py` does not reach: its daemons
  (`rename_open.py`) listened on ephemeral loopback ports outside 19400 to 19499. Seen in two runs of the related list:
  six `efsd` sockets each, attributed to this test in the second, none left listening, none of the live cluster's ports.
- Directory renames are covered by the unit cell only (plus the related mounted tests).
- `link()` onto a name A still has as a directory (`stale-dir` in `link_size.py`: 60 of 60 short before, 0 after) has
  no cell in either new test.
- No mounted test ran a sanitizer build of `efs-fuse`. No crash or restart during a call.

# A mount that renamed a file keeps its old size and mtime (Nov 27 2026)

Verdict: **FAIL — defect reproduced (found while measuring [K167](../k/K167.md)); no fix in `src/`.** A mount that renamed a
file keeps showing the old size and mtime after another mount truncates, rewrites or back-dates it, and a 1-byte
non-append write there restores the old length with zeros. No K row yet; recommended **blocks alpha: yes** (write then
rename is a common pattern, and another mount's completed change can be undone).

## Source, builds, environment

- Source `ebf56dfca` (wave 129; devel `19bdc27db` has the same `src/client`). Extra baseline `6e09dea4e`.
- Host nuc: Rocky 10.2, kernel 6.12.0-211.67.1.el10_2, libfuse 3.16.2, GCC 14.3.1, 8 cores, 30 GB.
- 3 members on loopback, TCP, `tests/k33_daemons.py` defaults, two FUSE mounts (A on member 1, B on member 2), ports
  18900-18999. The client's FUSE replies use entry and attribute timeouts of 0.
- Builds: `src` unmodified (`efs-fuse` sha256 `ba9af64eab18…`, `efsd` `7dcedc58c75f…`); `trace` = src plus
  [trace_patch.py](../../../scripts/evidence/r3/trace_patch.py) (one log line per attribute decision with
  `EFS_R3_TRACE=1`); `fix` = trace plus [fix_rename_only.py](../../../scripts/evidence/r3/fix_rename_only.py), an
  **experiment, not a fix**. All hashes are in `identity.txt`.

## Results

[`stale_view_live.py`](../../../scripts/evidence/k167/stale_view_live.py): A renames, B changes the target by path, A
stats at once and 2 s later; 5 rounds each. B read its own change every time.

| Build | truncate stale on A | utimens | chmod |
|---|---|---|---|
| `6e09dea4e` | 5, 5 | 5, 5 | 0, 0 |
| `ebf56dfca`, two runs | 5, 5 | 5, 5 | 0, 0 |
| trace | 5, 5 | 5, 5 | 0, 0 |
| experiment (rename mark removed) | 0, 0 | 0, 0 | 0, 0 |

fstor007 (kernel 5.14) earlier showed fewer cases still stale after 2 s (truncate 1 of 5, utimens 0 of 5). Unexplained.

[`stale_attrs.py`](../../../scripts/evidence/r3/stale_attrs.py), trace build; B truncates down or up, rewrites shorter
with `O_TRUNC`, sets times back or forward, or chmods:

| A's state | Stale on A | Read by | Made fresh by |
|---|---|---|---|
| closed, fsynced and closed, never opened, `mknod` | no | path | |
| A truncated, set times or chmod'ed it itself, then B changed it | no | path | |
| open and synced, open read-only | no | path, descriptor | |
| renamed by A (new name, over a file, across directories, only renamed, renamed and held) | truncate down, rewrite, time back; the other three are fresh | path, descriptor (a read returns 8192 bytes) | below |
| open with unflushed data | truncate down, rewrite, time back and forward | path, descriptor | allowed: unpublished data |

Polls lasted 3 s. On the unmodified build three renamed cases stayed stale for 60 s, and B's values survived A's
unmount (run `long-src`).

One action by A on a renamed file after B's truncate to 5000 (run `trace-act`): a listing, or an open without a close,
leaves it stale (fresh after that close); open and close, `fsync` on a new or the held descriptor, and closing the held
descriptor make it fresh. A 1-byte write through a new or a held descriptor leaves **8192 bytes on both mounts, zeros
from 5000**; after B's rewrite to 3000, zeros from 3000. `O_APPEND` through a held descriptor lands correctly (5010).
Mounts that never renamed the file write correctly. The write cases were repeated on the unmodified build (run
`unpatched-write`) with the same results. With the mark removed every renamed case is fresh and every write correct.

By code reading, not observed: the mark otherwise drains on a flush or `fsync` of that inode, at 4096 operations, or at
unmount.

## Cause

- Trace: A's RPC row is new (`rpc=5000`), the answer is the local row (`local=8192`), and the inode's dirty state is
  `rec=1 marked=1 chunks=0 pub=0 dcache_pin=0`: a mark with no data. The lookup memo serves the same new row.
- Code: `efs_client_rename_at` ([ops.c](../../../src/client/ops.c)) marks every renamed non-directory;
  `efs_client_ino_has_unpublished_data` ([write.c](../../../src/client/write.c)) counts that mark;
  `overlay_local_size` then answers with the local size and mtime, and `adopt_rpc_inode` refuses a shrink or an older
  mtime. How the write path publishes the old size was observed, not traced in code.
- Other callers of `efs_client_mark_ino_dirty` that change no data: `create_stage_inode` with publish, which FUSE reaches
  only for `mkdir` (excluded). The five callers in `write.c` are named like data or re-mark paths and were not tested.
  FUSE link, setattr, unlink and symlink do not call it directly.
- Allowed and not part of this: with unflushed data A's size wins, and its later publication also undoes B's truncate,
  rewrite or time (publication order, as I read `architecture.md`). The experiment does not change that.

## Proposed K row

- Title: A mount that renamed a file keeps its old size and mtime after another mount changes it, and its next overwrite restores the old size
- Cause: efs_client_rename_at marks a renamed file dirty with no data (ops.c, kept by 1f4ab2a7e); the getattr overlay counts the mark as unpublished and replaces the server's size and mtime with local ones.
- Owners: src/client/ops.c (efs_client_rename_at, overlay_local_size, adopt_rpc_inode); src/client/write.c (efs_client_mark_ino_dirty, efs_client_ino_has_unpublished_data)
- Reproducer: 3 members, 2 mounts: A renames a file, B truncates it to 5000, A stats 8192; A writes 1 byte and closes, B reads 8192, zeros from 5000. Unmodified ebf56dfca on nuc, run unpatched-write, Nov 27 UTC.
- Invariant: A mount with no unpublished data for a file shows the server's size and mtime, and its later write never undoes another mount's completed truncate or rewrite.
- Owed: Fix and failing-before test; decide what the rename mark protects (its test pins it); test write.c mark callers, the 4096-op drain and a data read on a new open; no gate run.

## Not a fix, and open

Removing the mark reverses an invariant that `1f4ab2a7e` kept on purpose ("Keep regular-file staging protected"):
`tests/test_committed_directory_stage.py` fails on it at `marks==6`. The only safety control is
`open_written_renamed` (A renames with unflushed data; B reads all 8192 bytes). No gate was run. By reading, a change in
`getattr.c` or `lookup.c` alone could at most hide the stat symptom, since A's local row itself stays at the old size.
Candidate sites: the mark in `efs_client_rename_at` with that test, or the overlay and adopt rules ignoring a mark
without data (`ops.c` and `write.c`).

## Reproduce

Prerequisites: a Linux host with FUSE, `~/bin/edelete`, no listener on 18900-18999.

```bash
git archive ebf56dfca | ssh nuc 'mkdir -p ~/efs-r3/src ~/efs-r3/tmp ~/efs-artifacts/r3-20261127 && tar -x -C ~/efs-r3/src'
```

```bash
scp scripts/evidence/r3/* nuc:efs-r3/
```

Then on the host. Each `run.sh` is one screen with a 270 s limit and a pre-run check of load, daemons, listeners and
mounts (`<name>.pre`):

```bash
cd ~/efs-r3/src && make -j8 all efsd tests/faults/efsd tests/faults/symlink-replay-client
A=$HOME/efs-artifacts/r3-20261127
bash ~/efs-r3/run.sh baseline $HOME/efs-r3/src $HOME/efs-r3/src/scripts/evidence/k167/stale_view_live.py KEEP=$A/baseline-logs
bash ~/efs-r3/run.sh long-src $HOME/efs-r3/src $HOME/efs-r3/stale_attrs.py POLL=60 NOACT=1 END_UMOUNT=1 KEEP=$A/long-src-logs CASES=renamed_only:trunc_down,renamed_only:utime_back,renamed_over:trunc_down
bash ~/efs-r3/run.sh unpatched-write $HOME/efs-r3/src $HOME/efs-r3/stale_attrs.py KEEP=$A/unpatched-write-logs CASES=closed:trunc_down:write_new,never_opened:trunc_down:write_new,renamed_new:trunc_down:write_new,renamed_over:trunc_down:write_new,renamed_only:trunc_down:write_new,renamed_held_rw:trunc_down:write_held,renamed_held_ap:trunc_down:append_held,renamed_only:rewrite_short:write_new,renamed_only:utime_back:fsync_new
cp -a ~/efs-r3/src ~/efs-r3/trace && python3 ~/efs-r3/trace_patch.py ~/efs-r3/trace
cp -a ~/efs-r3/trace ~/efs-r3/fix && python3 ~/efs-r3/fix_rename_only.py ~/efs-r3/fix
```

Build `trace` and `fix` with the same `make`, and run the same scripts with their trees (`EFS_R3_TRACE=1`). The full
matrix is `CASES` unset, split by state into runs under 270 s; [matrix.py](../../../scripts/evidence/r3/matrix.py),
[actions.py](../../../scripts/evidence/r3/actions.py) and [trace_of.py](../../../scripts/evidence/r3/trace_of.py) print
the tables from the `.out` files. [ports.py](../../../scripts/evidence/r3/ports.py) and
[run.sh](../../../scripts/evidence/r3/run.sh) carry the port range and the paths above. Clean up with
`rm -rf ~/efs-r3`.

Raw output (outside Git): nuc `~/efs-artifacts/r3-20261127/` and the Mac copy
`~/efs-artifacts/r3-20261127/nuc/`, 137 files, `SHA256SUMS` sha256 `537cb2e17e56254f…`. Runs named `t-*` there used
earlier revisions of `stale_attrs.py` that are not kept.

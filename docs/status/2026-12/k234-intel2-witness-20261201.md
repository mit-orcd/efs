# K234 on intel2: no loss without a fault, the forced hold loses files on devel and not on the branch (Dec 1)

Row: K234. Release gate: NOTRUN (facts only, no product change). Follows [the fast-host page](k234-witness-20261201.md).
**Verdict: on intel2 devel `fde2d658a` lost no file in 16 plain runs (orderly `fusermount3 -u` after `write()`+`close()`
of 1,024 or 1,300 files of 3 chunks), so the loss is still not reproduced without a fault. With the K190 session's
forced hold, devel read short in 5 of 11 runs (213 to 850 of 1,024 files short, client exit 15, no loss line) and
`claude/k190-piece-c` `a0028bc2a` in 0 of 11.** RDMA NOTRUN.

## In operator terms

**Plain (my driver, [`unsynced.py`](../../../scripts/evidence/k234/unsynced.py), `K234_CHUNKS=3 K234_ONE_WRITE=1`).**
Each file is 3 chunks of 128 KiB, one `write()` per file, then `close()`, no `fsync()`; at once `fusermount3 -u`; a
new mount on another member reads every file. Per tree 16 runs without `fsync()` (8 at 1,024 and 8 at 1,300 files) and
4 with `fsync()` on every file before `close()` (control): 40 runs in all.

- `fusermount3 -u` returned 0 in 0.00 to 0.01 s with the client still running (40 of 40); `efs-fuse` then exited 0
  after 0.12 to 0.47 s; `UNMOUNT DATA LOSS` 0 of 40.
- Files short, missing or wrong: **0 of 40 runs, both trees** (control 0 of 8). The intel2 drain was no longer than on
  fcstor010: the writers' closes publish the files while they are written, so little is left at the unmount.
  Writing 1,024 files took about 17 to 21 s here (smoke runs) against 3.7 s on fcstor010.

**Forced hold (the K190 session's own driver `scripts/evidence/k190/many_files.py stop:1024` with `K190_HOLD_MS=10000
K190_ONE_WRITE=1 K190_HANG=170`; the files stay open and `efs-fuse` gets `SIGTERM`, not `fusermount3 -u`).**
`tests/faults/fullwait-client` keeps the first background whole-set `REPORT` for 10 s, then fails it. Devel has no such
hook, so the devel tree is devel plus only the hold hooks of the branch's `write.c`
([`report-hold.patch`](../../../scripts/evidence/k234/report-hold.patch), 61 added lines, test build only).

| Tree | runs | read back short | files short | exit | `UNMOUNT DATA LOSS` / `data-loss` |
|---|---|---|---|---|---|
| devel `fde2d658a` + hold hooks | 11 | **5** | 213, 818, 682, 850, 837 (of 1,024; 811, 206, 342, 174, 187 whole) | 15 | 0 |
| `claude/k190-piece-c` `a0028bc2a` | 11 | 0 | 0 | 15 | 0 |

In POSIX terms: `close()` of an unsynced file promises nothing, but the stop returned without an error or a log line
while up to 83 percent of the files did not exist at their full size on the next mount (data silently lost; the
`SIGTERM` exit status 15 is also that of a clean stop). The branch reads every file whole in the same runs.

## Limits

- My own driver did not take the hold: closed files are published as they are written, so no background whole-set
  `REPORT` carries them; the forced runs are the K190 driver's. The hold is a fault (a forced reproduction): it says
  what a held `REPORT` does to devel, not how often a slow host meets that.
- Devel is the branch's merge base `fde2d658a` (the branch differs in `write.c`, `efs_fuse/main.c`,
  `client_internal.h`), not the devel head `756cbaa71`. The branch moved while I ran; `a0028bc2a` was named by the lead.
- intel2 (Rocky 10, 8 CPUs, kernel and gcc 14.3 of the host, system libfuse 3.16, Python 3.12) was shared: K171 and
  K190 sessions ran there before and after; load 3 to 10 during my series. Ports 19700 to 19799. NOTRUN: the 2 of 16
  loss of the K190 session without a fault; 4,096 files; RDMA.

## Reproduce

`git archive` of each commit, `make -j8 efsd efs-fuse efs-mgmt` (devel plus `git apply -p1 report-hold.patch` and
`make EFS_FAULTS=1 tests/faults/fullwait-client` in a separate copy for the hold; the fault client is copied into the
run tree). Plain case: `EFS_EVIDENCE_PORTS=... K234_CHUNKS=3 K234_ONE_WRITE=1 python3 scripts/evidence/k234/unsynced.py
run <tree> <out> 1024 nosync wait`. Forced case, from the root of each tree:
`K190_HOLD_MS=10000 K190_ONE_WRITE=1 K190_HANG=170 python3 scripts/evidence/k190/many_files.py stop:1024` (the branch's
copy of the script in both trees). Binaries and scripts hashed in the archive. Raw logs stay outside Git: Mac
`~/efs-artifacts/k234-intel2-20261201/` (`SHA256SUMS` SHA-256
`4e8157d04c83369622f7c45c8d38b5ec1f0fac6a8345065a99fea40a59f7d371`). intel2 tree deleted.

## Proposed text

- K234: "intel2 witness (facts session): plain orderly unmount after close() of 1,024/1,300 files of 3 chunks: 0 files
  short in 40 runs on devel `fde2d658a` and `claude/k190-piece-c` `a0028bc2a`; with the K190 forced hold (`SIGTERM`,
  files open): devel + hold hooks 5 of 11 runs short (213 to 850 of 1,024 files, exit 15, no loss line), branch 0 of
  11. The loss without a fault was not reproduced."

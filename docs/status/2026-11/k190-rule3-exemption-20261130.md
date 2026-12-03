# K190: the ordered publication without the `O_APPEND` exemption

**Verdict, PASS for the question asked, on `c6712fe7d` (without K211 piece 1b) and on `b506d037c` (with it): removing the exemption raised no error in the runs below.** One mount's own `O_APPEND` writing: no failed call on either tree, 3 runs a tree a head. Another mount's `pwrite()` beside an appender: the same outcome on both trees in all three [K211](../k/K211.md) shapes, where two shapes fail with `fsync()` `EIO` on both. One gate test of the measurement build, `test_k190_size_past_refused.py`, is **not reliable** on the host used (5 of 12 whole runs failed on `c6712fe7d`, [below](#the-mounted-test-that-failed)). Row: [K190](../k/K190.md); The measurement build it uses is not accepted and not on devel: its source, its page (`docs/status/2026-11/k190-ordered-publish-20261129.md`) and the reproducers named below that are not in this tree are at commit `b506d037c` and its descendant `d7e60acdb` (local branch `claude/angry-bell-8bd3c4` until Dec 2; K190 landed with wave 252, and the branch is now a bundle outside Git: `/Users/mike/efs-artifacts/k190-angry-bell-20261202/angry-bell.bundle`, sha256 `6affe8d699a3a8f9cf607913c475f0c6e6a1cde3d9dfbc69c02d9f241cbc4854`, head `d7e60acdb`). This page lands as documents and scripts only, with no `src` change.

## In POSIX terms

The measurement build publishes a file's records of one flush in file order (rules 1 and 2) and leaves a file with an open `O_APPEND` reservation on the old path, where a lost record leaves the size above it: after the operator ends a dead appender's session, `read()` returns zeros inside the file size, no errno. The "non-exempt" tree below is a copy with only that exemption removed ([`noexempt.py`](../../../scripts/evidence/k190/noexempt.py), two `if` conditions in `raft_host.c`, plus one log line per file that takes the ordered path with a reservation open).

## Trees, host

| Tree | Source | sha256, first 16: `efsd` / `efs-fuse` / `tests/faults/efsd` |
|---|---|---|
| exempt, first head | `c6712fe7d`: devel `a102e2b78` + `c2d51b09c` | `59480aeb9c188d42` / `3750d97f58adaf41` / `2c089af9572f0861` |
| non-exempt, first head | the same plus `noexempt.py` | `ebf8116fd1d240c4` / `3750d97f58adaf41` / `0919856b1429a0a0` |
| parked head (test comparison only) | `c2d51b09c` | `caf8ab6cf3d480b4` / `06c63b9683007afe` / `014eee53f7572557` |
| exempt, second head | `b506d037c`: the first head + devel `9a5b886d7` | `b456a4a5b3a24e36` / `3a2bdd55c989016d` / `32aa0279d60eede3` |
| non-exempt, second head | the same plus `noexempt.py` | `84bae366cdcfa56a` / `3a2bdd55c989016d` / `60b0d4e4400ff415` |

fcstor009: kernel 5.14.0-687.39.1.el9_8, 24 CPUs, 250 GB, gcc 11.5.0, Python 3.9.25, `/tmp` on XFS, private copy of libfuse 3.16.2; 3 members on one host, TCP, 8 GiB quota a member in the reproducers, default member I/O. No other `erbmi1` process at the start; load 0.1 to 5.1, from these runs. Source on the host: base `6ede10a1e` plus `git diff --binary`, compared by blob hash (first head 2,828 files, second 2,839), none differ.

## Build and listed tests

The list: `test_meta_apply`, `test_pub_stage`, `test_k211_pin_claim`; 14 Python units; mounted `k190_size_past_refused`, `k190_swept_base_live`, `k211_append_beside`, `k209_late_prepare`, `k207_otrunc_writer`, `pub_unit_forward_abort`, `k43_coordinator_kill`.

- `c6712fe7d`: build rc 0, 5 compiler warnings; 23 of 24 passed in the first run, `k190_size_past_refused` failed.
- `b506d037c`: build rc 0, 6 compiler warnings; 24 of 24 passed in one run (`k190_size_past_refused` in 14 s).

## One mount appending to its own file

[`append_self.py`](../../../scripts/evidence/k190/append_self.py)` 60 2` (two threads, 100 KiB `write()`s through `O_APPEND`, `fsync()` after every fourth, `close()`, read back), order alternating. Every run: no failed call, no `report-no-progress`.

| Head, run in order | `write()` | `fsync()` | `close()` | files | ordered-open log lines |
|---|---|---|---|---|---|
| `c6712fe7d` exempt 1 | 4850 | 1164 | 194 | 97 | 0 |
| `c6712fe7d` non-exempt 1 | 4800 | 1152 | 192 | 96 | 3648 |
| `c6712fe7d` non-exempt 2 | 4350 | 1044 | 174 | 87 | 3306 |
| `c6712fe7d` exempt 2 | 4400 | 1056 | 176 | 88 | 0 |
| `c6712fe7d` exempt 3 | 4900 | 1176 | 196 | 98 | 0 |
| `c6712fe7d` non-exempt 3 | 4150 | 996 | 166 | 83 | 3154 |
| `b506d037c` exempt 1 | 4450 | 1068 | 178 | 89 | 0 |
| `b506d037c` non-exempt 1 | 4350 | 1044 | 174 | 87 | 3306 |
| `b506d037c` non-exempt 2 | 4800 | 1152 | 192 | 96 | 3648 |
| `b506d037c` exempt 2 | 4850 | 1164 | 194 | 97 | 0 |
| `b506d037c` exempt 3 | 4450 | 1068 | 178 | 89 | 0 |
| `b506d037c` non-exempt 3 | 4850 | 1164 | 194 | 97 | 3686 |

The non-exempt runs log exactly 38 such lines per finished file in all six, so every file went the ordered way, and equal totals across heads come from equal file counts.

Files in 60 s, means: first head 94.3 exempt, 88.7 non-exempt; second head 91.7 and 93.3; all six runs 93.0 and 91.0, ranges overlapping. The 6 % gap of the first series did not repeat. Per-call times were not recorded, and the logs of passing runs are not kept, so refused or repeated sets that ended without an errno were not counted.

## A `pwrite()` writer beside another mount's appender

[`append_beside.py`](../../../scripts/evidence/k190/append_beside.py)` 60 SHAPE`, 3 runs a tree a head, order alternating.

| Head | Shape | exempt | non-exempt |
|---|---|---|---|
| `c6712fe7d` | `beside` | 3 of 3 pass; A `fsync()` 296, 336, 328 | 3 of 3 pass; A `fsync()` 264, 376, 360 |
| `c6712fe7d` | `below` | 3 of 3: A `fsync()` `EIO` after 0.1 to 0.3 s | 3 of 3: `EIO` after 0.1 to 0.5 s |
| `c6712fe7d` | `past` | 3 of 3: A `fsync()` `EIO` after 0.2 to 0.9 s | 3 of 3: `EIO` after 0.3 to 2.7 s |
| `b506d037c` | `beside` | 3 of 3 pass; A `fsync()` 344, 288, 384 | 3 of 3 pass; A `fsync()` 296, 368, 400 |
| `b506d037c` | `below` | 3 of 3: A `fsync()` `EIO` after 0.1 to 0.2 s | 3 of 3: `EIO` after 0.1 to 0.9 s |
| `b506d037c` | `past` | 3 of 3: A `fsync()` `EIO` after 0.5 to 5.6 s | 3 of 3: `EIO` after 0.3 to 2.5 s |

No refused `RESOLVE COMMIT` line in the 24 failing runs. Ordered-open lines in the failing non-exempt runs: 3 to 59 on the first head; on the second 40, 93, 12 (`below`) and 8, 1, 6 (`past`). So `below` and `past` reached the ordered path only briefly before the `EIO` that ends them. For the passing `beside` runs the logs were not kept: that they took the ordered path is by reading.

## A dead appender's lost record, then an extend

`scripts/evidence/k190/rows_above_size.py 3 append` (at `b506d037c`) (24 chunk-sized appends, chunk 7 refused, appender killed). The same on both heads.

| Tree | After the operator fence, before any further extend | Zero ranges below the size |
|---|---|---|
| exempt | size 3,145,728, 6 of 6 a head | `[917504, 1048576)`, 6 of 6: `read()` returns zeros, no errno |
| non-exempt, `ftruncate()` runs | size 917,504, 3 of 3 a head | none; the later `ftruncate()` to 3 MiB reads zeros from 917,504, as POSIX requires of an extension |
| non-exempt, `pwrite()` runs | size 3,145,728: the other mount's own byte at 3 MiB - 1, written while the reservation was open | `[917504, 3145727)`, 3 of 3 a head: the gap below that mount's byte, whose writer died ([D72](../decisions.md)) |

On both trees, while the reservation was open `ftruncate()` returned `EBUSY` (3 of 3) and `pwrite()` + `fsync()` returned 0 with `stat()` size 0. Only chunk-aligned appends: a reservation that straddles the refused chunk was not made.

## The mounted test that failed

`test_k190_size_past_refused.py` stops at its first failing case. Whole runs on `c6712fe7d`: 7 of 12 passed. On the parked head, alternating with 6 of those: 4 of 6 passed. One whole run on `b506d037c` passed, which says nothing about the rate.

| Failure | Runs | What the log shows |
|---|---|---|
| setup not made, `killed-single`; `fsync()` `EIO` | 3 (`c6712fe7d`) | a background flush published chunks 0 to 6 first; the `fsync()` rounds then commit nothing, and the second identical one ends in `report-no-progress` (in the one log read: 11 ms, `rc=-14`) |
| setup not made, `survivor-single`; `fsync()` still waiting | 1 (`c6712fe7d`) | the same background flush; round of 17 chunks, 0 committed |
| setup not made, `resend-single`; `fsync()` 0 | 2 (parked head) | the test found no stale round with both published and left-out chunks; cause not read |
| `pwrite()` `EAGAIN`, `survivor-single` | 1 (`c6712fe7d`), and 1 of 2 repeats of that case alone | the refusal hit a background flush while the file was still being written; the injected hold answered its resend busy 41 times in 30 s (`retry-stop ... reason=deadline`), and the waiting `pwrite()` returned `EAGAIN` |

The `EAGAIN` is the documented answer of a `write()` that reaches its deadline having accepted nothing ([K170](../k/K170.md), K171 commit 5); here the busy state is injected and the test, blocked in that call, cannot release it. Before this test can gate, its setup must not depend on whether a background flush runs first.

## Reproduce

Needs Linux with FUSE, `~/bin/edelete`, and `EFS_FUSE_PREFIX` where the system libfuse is older than 3.12. Unpack the tree of `b506d037c` as `/tmp/efs-k190-NAME/merged`. [`rule3_run.sh`](../../../scripts/evidence/k190/rule3_run.sh) uses ports 19700 to 19799, one mode at a time, logs in `/tmp/efs-k190-NAME/logs`; `check` first, `exp` second (it makes the non-exempt copy), then `above` and `beside` in either order. Each step is bounded at 290 s.

```bash
bash /tmp/efs-k190-NAME/merged/scripts/evidence/k190/rule3_run.sh /tmp/efs-k190-NAME check
```

```bash
bash /tmp/efs-k190-NAME/merged/scripts/evidence/k190/rule3_run.sh /tmp/efs-k190-NAME exp
```

```bash
bash /tmp/efs-k190-NAME/merged/scripts/evidence/k190/rule3_run.sh /tmp/efs-k190-NAME above
```

```bash
bash /tmp/efs-k190-NAME/merged/scripts/evidence/k190/rule3_run.sh /tmp/efs-k190-NAME beside
```

Expected checks: `ordered-open lines` is 0 on the exempt tree by construction and above 0 on the other, else the run did not take the ordered path. The test repeats: `python3 tests/test_k190_size_past_refused.py` (whole, or one case name) with the same port variables. Cleanup: remove `/tmp/efs-k190-NAME` with `edelete --force --delete`.

Raw logs, outside Git: `~/efs-artifacts/k190-20261130/` in the ORCD home. `fcstor009-c6712fe7d-logs.tar.gz` sha256 `02aebb10ef5778b2...`; `fcstor009-b506d037c-logs.tar.gz` sha256 `ee66833ceeee4530...`; `SHA256SUMS` sha256 `6ee4ed6eb5c1ff98...`. The run trees on fcstor009 were deleted.

## Limits

One host, TCP, one series a head. NOTRUN: appends that straddle a refused chunk; a record lost while the appender stays alive; an appender with more than two threads, several appending mounts; per-call latency; the full gate, `make test`, sanitizers, RDMA, several hosts, a stopped member. The `below` and `past` shapes end in `EIO` on both trees, so they say little about the ordered path there: rerun all three shapes on both trees once K211 piece 2 exists.

# K182: the stack frames over their limits (gcc 14, gcc 15)

**Verdict: PASS on gcc 11.5.0 (the gate compiler), 14.3.1 and 15.2.1, seven compiler setups. Two stale limits lowered, none raised.** Row: [K182](../k/K182.md). Question: which frames exceed `tests/test_txn_stack_frames.py`, why, and what keeps them inside. efsd threads have a 1 MiB stack.

## Cause

Two frames were large on every compiler: `server_raft_host_rename_at` held two arrays of 144 guards (48 KB each), `cmd_status` a second copy of the member table (67 KB).

The other three overs (`host_report_once`, `server_raft_host_mkdir`, `host_put_orphan_pass`) are not a gcc 15 effect. They appear with `-fstack-protector-strong` (Ubuntu's gcc default), on gcc 15, on gcc 11.5 (all three, with the Ubuntu-like flag set) and, for the first two, on gcc 14: with it, arrays of inlined helpers stop sharing stack slots. One flag at a time on gcc 15: `-fstack-clash-protection`, `-fcf-protection=full` and `_FORTIFY_SOURCE=3` stay within the limits; the protector alone gives 30,360 / 28,488 / 8,208. Plain gcc 15 and gcc 15 with `-march=znver5` were within every limit before the change.

## Change

| Function | Change |
|---|---|
| `server_raft_host_rename_at` | the two guard arrays are allocated only by a directory rename that fills them; failure is `EFS_ERR_NOMEM` before any PREPARE (the application's rename() returns EIO), nothing stored |
| `cmd_status` | reads the decoded member list in place and frees it after its last use; no new allocation |
| `host_report_once` | its inlined `host_report_session_admit` held 4,096 shard numbers (16 KB). Now allocated at the first shard that needs admission; failure is `EFS_ERR_NOMEM` before any admission. `noinline` was the wrong fix: the helper's own frame was 17,232, over the 8,192 default |
| `server_raft_host_mkdir` | `noinline` on `host_fwd_create` (own frame 4,592). Of the other inlined helpers none changed the frame |
| `host_put_orphan_pass` | no large helper: its reversed batch moved into the heap scan record it already allocates |

## Frames in bytes, devel `fea6134da` before / this change after

Each cell: before / after. Limits at the time of the change: rename_at 123,904, report_once 26,624, mkdir 25,600, cmd_status 73,728, orphan_pass 8,192 (default).

| Compiler setup | rename_at | report_once | mkdir | put_orphan_pass | cmd_status | test before, after |
|---|---|---|---|---|---|---|
| gcc 11.5.0 (gate) | 107,040 / 10,272 | 24,568 / 17,272 | 23,696 / 23,696 | 7,888 / < 4,096 | 72,272 / 6,992 | PASS, PASS |
| gcc 11.5, Ubuntu-like flags | 108,224 / 11,472 | 30,328 / 18,776 | 28,144 / 24,240 | 8,224 / < 4,096 | 76,432 / 9,104 | FAIL, PASS |
| gcc 14.3.1 | 107,096 / 10,328 | 24,568 / 17,240 | 23,816 / 23,816 | 7,856 / < 4,096 | 72,272 / 6,992 | PASS, PASS |
| gcc 15.2.1 | 107,320 / 10,552 | 24,568 / 17,240 | 24,136 / 24,136 | 7,856 / < 4,096 | 72,272 / 6,992 | PASS, PASS |
| gcc 15 `-march=znver5` | 107,832 / 11,064 | 24,664 / 17,368 | 24,648 / 24,648 | 7,872 / < 4,096 | 72,256 / 6,992 | PASS, PASS |
| gcc 15, Ubuntu-like flags | 109,112 / 12,344 | 30,552 / 18,968 | 29,000 / 24,904 | 8,208 / < 4,096 | 76,416 / 9,088 | FAIL, PASS |
| gcc 14, Ubuntu-like flags | 108,312 / 11,544 | 30,360 / 18,808 | 28,264 / 24,360 | 8,192 / < 4,096 | 76,416 / 9,072 | FAIL, PASS |

The Ubuntu-like gcc 15 setup reproduces the row's rename_at figure (125,240) exactly at `5360d98ee`. The smallest margin left is mkdir under it: 696 bytes.

## The two lowered limits

| Function | Limit | gcc 11.5 project flags | Largest of the seven setups | File's margin rule on gcc 11.5 |
|---|---|---|---|---|
| `server_raft_host_rename_at` | 123,904 → 13,312 | 10,272 | 12,344 (gcc 15, Ubuntu-like) | 12,288 |
| `cmd_status` | 73,728 → 10,240 | 6,992 | 9,104 (gcc 11.5, Ubuntu-like) | 8,192 |

The limits must hold under the hardened flags too, so both sit above the rule the file states (measured rounded up to 1 KB, plus 1 KB): the rule's values fail the frame test under those flags, `cmd_status` on all three compilers and `rename_at` on gcc 15, which is this row's failure. The measured column of the file holds the gcc 11.5 figures.

Re-measured with the lower limits on `0a063dbdf` (this series merged with devel `199f48cd0`, wave 155): the frame test passes on all seven setups. The five frames are unchanged from the "after" figures above on every setup; `raft_host.c` changed with the merge (sha256 `de0c877b…`), `efs_mgmt.c` did not. The new limits refuse the old frames on gcc 11.5: on devel `199f48cd0` the new test fails on `rename_at` 107,040; with only that tree's `efs_mgmt.c` put into this one it fails on `cmd_status` 72,272.

fcstor006 (gcc 11.5.0): `/tmp/efs-rename/src` is the base tarball of `6ede10a1e` plus `git diff --binary` to `730adf631`, then to `0a063dbdf` (two test files); run `python3 tests/test_txn_stack_frames.py`, again with `CC=` the Ubuntu-like wrapper. nuc (gcc 14.3.1, 15.2.1): `git archive 0a063dbdf Makefile include src tests`, same command per wrapper. Logs: `~/efs-artifacts/rename-errno-frames-20261129-fcstor006-b/` on the author's Mac, `SHA256SUMS` sha256 `567d3ff49e190b1cf69ea4ffdc915586c1d19f1cccc16ae9f1d4d8b889678e3e`.

### Which flags produce the larger frames

**`-fstack-protector-strong`, and for `rename_at` on gcc 15 also `-march=znver5`.** Project CFLAGS plus one flag at a time, `rename_at` / `cmd_status` in bytes, on `0a063dbdf`'s sources:

| Added flag | gcc 11.5.0 | gcc 14.3.1 | gcc 15.2.1 |
|---|---|---|---|
| none | 10,272 / 6,992 | 10,328 / 6,992 | 10,552 / 6,992 |
| `-fstack-protector-strong` | 11,472 / 9,088 | 11,544 / 9,072 | 11,832 / 9,072 |
| `-fstack-clash-protection` | 10,272 / 6,992 | 10,328 / 6,992 | 10,552 / 6,992 |
| `-fcf-protection=full` | 10,272 / 6,992 | 10,328 / 6,992 | 10,552 / 6,992 |
| `-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3` | 10,272 / 7,008 | 10,328 / 6,992 | 10,552 / 7,008 |
| `-march=znver5 -mtune=znver5` | not measured | 10,360 / 6,992 | 11,064 / 6,992 |
| protector and `znver5` | not measured | 11,640 / 9,072 | **12,344** / 9,072 |

The largest `cmd_status`, 9,104 on gcc 11.5 with the Ubuntu-like set, equals the protector's 9,088 plus the 16 bytes `_FORTIFY_SOURCE=3` adds alone.

One run per compiler, from the tree root ([`frames_by_flag.sh`](../../../scripts/evidence/k182/frames_by_flag.sh)): `sh scripts/evidence/k182/frames_by_flag.sh gcc` on fcstor006 (11.5.0), and with the argument `znver5` after `gcc` and after `/opt/rh/gcc-toolset-15/root/usr/bin/gcc` on nuc. Logs: `~/efs-artifacts/rename-errno-frames-20261129-flags/` on the author's Mac, `SHA256SUMS` sha256 `177f8c0ea4fcb6c1d82f8e97de5a75a578764a43cb4e520d6be0d3a2d2e02a4d`.

## Reproduction

Tested source: `1b7fb62ac` (the measured `raft_host.c` has sha256 `b53be1a5…`, `efs_mgmt.c` `498e71a2…`); before: devel `fea6134da`. Environment: nuc, x86_64, 8 threads, RHEL gcc 14.3.1 and gcc-toolset-15 15.2.1; project CFLAGS; trees copied with `git archive`.

```sh
python3 tests/test_txn_stack_frames.py --print            # gcc 14, frames over 4,096 bytes
python3 tests/test_txn_stack_frames.py
CC=/opt/rh/gcc-toolset-15/root/usr/bin/gcc python3 tests/test_txn_stack_frames.py
```

The other setups are `CC=` a two-line `sh` wrapper that execs the compiler with the extra flags, `"$@"` in the middle:

- `-march=znver5`: `gcc15 "$@" -march=znver5 -mtune=znver5`
- Ubuntu-like gcc 15: `gcc15 -fstack-protector-strong -fstack-clash-protection -fcf-protection=full "$@" -march=znver5 -mtune=znver5 -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3`
- Ubuntu-like gcc 14 and gcc 11.5: `gcc "$@" -fstack-protector-strong -fstack-clash-protection -fcf-protection=full -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3`

Which helper matters for one caller: [`frame_what_if.py`](../../../scripts/evidence/k182/frame_what_if.py) `. noinline server_raft_host_mkdir host_fwd_create`.

`efs-mgmt status` before and after, and the directory renames that now allocate, on 3 members on one host (TCP, 1 GiB quota each, about 30 s, needs FUSE and `tests/faults/efsd`): build `efs-mgmt` once with the parent's `src/mgmt/efs_mgmt.c`, then run [`status_and_rename.py`](../../../scripts/evidence/k182/status_and_rename.py) `. PATH-TO-THAT-BINARY`. On a shared host set `PYTHONPATH=$PWD/scripts/evidence/k182/portrange` for listener ports 18900 to 18999 ([`sitecustomize.py`](../../../scripts/evidence/k182/portrange/sitecustomize.py)). The script removes its cluster on PASS and keeps it on failure.

gcc 11.5 rows: fcstor006, x86_64, 24 cpus, gcc 11.5.0, Python 3.9.25; base tarball of `6ede10a1e` plus `git diff --binary 6ede10a1e` to `fea6134da` (before) and to `d57f3783e`, this series merged with devel `4e872f068` (after; `raft_host.c` sha256 `b53be1a5…`, unchanged by the merge). Logs: `~/efs-artifacts/rename-errno-frames-20261129-fcstor006/` on the author's Mac, `SHA256SUMS` sha256 `b4c48432065e920e4a4934ec8cf149bd5d0119893042f5f657531e1f78f13215`.

## Results

`status_and_rename.py`: PASS. `status` text is identical from both binaries on all 3 members with every member up (1,626 bytes) and on members 1 and 2 with member 3 stopped (1,430 bytes). rename() of a directory to another parent and over an empty directory: success; over a non-empty split directory: ENOTEMPTY; over an empty split directory: success; contents as expected on a new mount, replicas identical.

`test_report_session_admission.py` gained the refused-allocation case (nothing admitted) and passes plain, under `-fsanitize=thread` and under `-fsanitize=address,undefined`.

## Limits

`status_and_rename.py` and `test_k193_kind_errnos.py` also passed on an AddressSanitizer and UndefinedBehaviorSanitizer build with leak detection (`make -j8 EXTRA_DEFS="-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic" LDFLAGS="-lpthread -lm -ldl -libverbs -fsanitize=address,undefined" tests/faults/efsd efs-mgmt efs-fuse libefs.a`, run with `EFS_SANITIZE=1`): no report. No allocation failure was injected into rename_at; that path is verified by reading. Raw logs: `~/efs-artifacts/rename-errno-frames-20261129/` on the author's Mac, `SHA256SUMS` sha256 `4f3731bb4e212a7426e06dd1b6019b9570014d67728a0dcffcdd515bbc7ca1c9`.

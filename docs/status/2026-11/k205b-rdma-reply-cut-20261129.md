# K205 path b: over RDMA a request to a frozen member is cut as over TCP (Nov 29)

**Verdict: PASS for path b on one host.** In 54 of 54 RDMA runs with the fix and
no [K205](../k/K205.md) path a (a server forward to the frozen member that waited
29 s or more), every `write()` returned the full count and no errno; 42 of them
caught a request waiting on the frozen member (a cut). The other 6 of the 60 runs
had such a forward. One (RESOLVE, without
[K205's server fix](#combined-with-k205s-server-fix)) returned full counts; in 5,
each with a batched PREPARE, which that fix does not cover, `write()` returned an
errno: 1 of 24 runs without the fix, 1 of 12 with its commit `bbfea4bfc`, 3 of 24
with its final head `b4a1572fa`. "Path a alone returns no errno from `write()`" is
not met.
Devel before the change failed 7 of 12. Full gate by this session: NOTRUN.

- **Purpose / rows:** K205 path b and the open RDMA part of
  [K106](../k/K106.md) (`open()` and `mkdir()` held 30 s). Design: session
  K171's note `k171-rdma-reply-cut.md`, approved by the coordinator.
- **Source:** before: devel `5ec369398`. After: `2fab5241c` (one function,
  `efs_client_conn_await_reply` in `src/client/node_cache.c`, with its tests);
  `c9a460190` moves test stubs only. Both are in devel (wave 159,
  `3244243f0`); the coordinator reports its gate on `981f9c2a0` as 941 commands,
  FAIL 0, on two hosts, TSan and ASan PASS.

## What an application saw

One of three members is stopped (`SIGSTOP`). A request already sent to it over
RDMA got no verdict: `write()` returned -1 `EAGAIN` or `EIO`, or 1,048,528 of
1,048,576 bytes, about 30 s later; `fsync()` returned `EIO` and `rename()`,
`unlink()` and `rmdir()` took up to 30 s. A local file system, and this cluster
with all members running, complete these calls. Over TCP the client gives up on
the member after about 6 s. Internals: the reply-wait cut returned at once for a
connection with an RDMA channel. It now waits on the completion fd and the TCP
control socket, and after the same silent 5 s declaration exchange it shuts that
socket down, which retires the connection. No wire or server change, no new
timer, no changed bound.

## Environment

fcstor011: Linux 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9.25, 24 cores,
263 GB RAM, `mlx5_0` (Ethernet link layer, 25 Gb/s). Three members and one
mount on that host at 127.0.0.1, ports 19200 to 19299, `EFS_RDMA_DEV=mlx5_0`,
stores and work directories under `/tmp`, buffered I/O. Stopped-member runs:
`stall_long.py member 40`, 32 GiB quota, two writers with 1 MiB `write()` calls.
Live tests: `K106_QUOTA=16G`.

| Build (sha256, 12 digits) | `efs-fuse` | `tests/faults/efsd` |
|---|---|---|
| devel, traced server (all devel runs below) | `0b3c71979e00` | `69ac5d339586` |
| fix, traced server (acceptance, TCP, metadata runs) | `dcff9d75617f` | `0a614a90b372` |
| fix, untraced (live tests after) | `4142b90baec5` | `ec84d9eeea6a` |

"Traced" means
[`trace_forward.py`](../../../scripts/evidence/k205b/trace_forward.py) patched `src/server/raft_host.c` in the build
copy to log a forwarded command that took 1 s or more; it is how path a runs are
marked. Devel untraced `efsd` was `df26f7c88486` (premise probe only).

## Reproduce

On the host: `$HOME/efs-base-6ede10a1e.tar.gz` (the source of `6ede10a1e`),
`$HOME/efs-deps/libfuse`, and the diff from `6ede10a1e` to the commit under test
as `$R/diff.gz` (`git diff --binary 6ede10a1e <commit> | gzip -9`).

```sh
D=/tmp/efs-k205b-fuse; mkdir -p $D/lib64/pkgconfig
cp -a $HOME/efs-deps/libfuse/include $D/; cp -a $HOME/efs-deps/libfuse/lib64/libfuse3.so* $D/lib64/
sed "s|^prefix=.*|prefix=$D|; s|^libdir=.*|libdir=\${prefix}/lib64|" $HOME/efs-deps/libfuse/lib64/pkgconfig/fuse3.pc > $D/lib64/pkgconfig/fuse3.pc
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
mkdir -p $R/tree && cd $R/tree && tar xzf $HOME/efs-base-6ede10a1e.tar.gz
gzip -dc $R/diff.gz | git apply --binary -p1 --whitespace=nowarn -
python3 <scripts>/trace_forward.py $PWD      # traced builds only
make -j24 all tests/faults/efsd
```

`<scripts>` is [`scripts/evidence/k205b/`](../../../scripts/evidence/k205b/);
`$DEV` and `$FIX` are built trees. Common environment:

```sh
export EFS_RDMA_DEV=mlx5_0 K205B_PORTS=19200-19299 EFS_K205B_RM="$HOME/bin/edelete --force --delete"
```

| Run | Command | Check |
|---|---|---|
| Premise | `EFS_TRANSPORT=rdma python3 shutdown_probe.py $DEV 3` ([`shutdown_probe.py`](../../../scripts/evidence/k205b/shutdown_probe.py), [`shutdown_probe.c`](../../../scripts/evidence/k205b/shutdown_probe.c)) | receive result and time with and without `shutdown()` |
| Before | `sh run_stall.sh <out> 3 rdma:$DEV` | errno, short counts |
| Acceptance | `sh run_stall.sh <out> 12 rdma:$DEV rdma:$FIX` ([`run_stall.sh`](../../../scripts/evidence/k205b/run_stall.sh), [`stall_long.py`](../../../scripts/evidence/k205b/stall_long.py), [`summarize.py`](../../../scripts/evidence/k205b/summarize.py)) | no errno, no short count without path a |
| TCP | `sh run_stall.sh <out> 3 tcp:$DEV tcp:$FIX` | unchanged |
| Live tests | `sh run_live.sh <out> 3 $FIX` and `$DEV` ([`run_live.sh`](../../../scripts/evidence/k205b/run_live.sh), [`live_over.py`](../../../scripts/evidence/k205b/live_over.py)) | `test_k114_false_cut.py` ×7 over RDMA, `test_k106_halt_fsync_live.py` over RDMA and TCP |
| Metadata calls | `sh run_meta.sh <out> 3 $DEV $FIX` ([`run_meta.sh`](../../../scripts/evidence/k205b/run_meta.sh), [`per_op.py`](../../../scripts/evidence/k205b/per_op.py)) | errno and longest time per call, 40 s freeze |
| Unit | `python3 tests/test_node_waiter_cut.py rdma` | PASS |
| Mutants | `python3 scripts/evidence/k205b/mutants.py $PWD` ([`mutants.py`](../../../scripts/evidence/k205b/mutants.py)) | 5 of 5 killed |

`live_over.py` runs the test's source with its `EFS_TRANSPORT = 'tcp'` line
replaced and refuses an RDMA run whose mounts did not log `RDMA transport up`.
Cleanup: the runners remove each run's stores; afterwards remove `$R` and `$D`
with `edelete --force --delete` and check that no process, mount or listener of
the run is left.

## Results

**Premise** (devel, one stopped member, receive bound 8 s), 3 of 3 each:
untouched socket, `EFS_ERR_NET` after 8000 ms; `shutdown()` of the control
socket 2 s into the receive, `EFS_ERR_NET` after 2002 ms; `shutdown()` before
the receive, after 0 ms.

**Before, 3 RDMA runs on devel:** runs 1 and 2 full (longest 7.54 s and
7.99 s); run 3 short count on both files (1,048,528 of 1,048,576) after 30.1 s,
no `node-waiter-cut` line.

**Acceptance, 12 alternating RDMA rounds, all valid.** Longest `write()` in
seconds, files f / g. "cut" is a `node-waiter-cut` line in the mount log. Every
`fsync()` and `close()` returned 0 and the read-back matched in all 24 runs.

| Round | devel | devel `write()` | fix | fix `write()` |
|---|---|---|---|---|
| 1 | 7.79 / 7.73 | full | 7.55 / 7.55 | full |
| 2 | 7.54 / 7.54 | full | 7.77 / 7.72 | full |
| 3 | 30.05 / 30.18 | short, both | 6.88 / 6.79 | full, cut |
| 4 | 8.01 / 8.01 | full | 9.58 / 9.67 | full |
| 5 | 30.00 / 30.06 | `EAGAIN` both (+a) | 6.68 / 6.62 | full, cut |
| 6 | 30.33 / 30.31 | g short | 7.74 / 7.77 | full |
| 7 | 7.52 / 7.54 | full | 7.72 / 7.71 | full |
| 8 | 30.15 / 30.06 | `EAGAIN` both | 7.93 / 7.73 | full |
| 9 | 30.17 / 30.07 | `EAGAIN`, `EIO` | 30.18 / 6.78 | full, cut (+a) |
| 10 | 30.00 / 30.07 | short, `EAGAIN` (+a) | 7.40 / 7.43 | full |
| 11 | 8.03 / 7.06 | full | 7.69 / 7.62 | full |
| 12 | 30.00 / 30.00 | `EAGAIN` both | 30.04 / 29.67 | f `EIO`, g full, cut (+a) |

- Devel: 7 of 12 fail (5 without path a, 2 with it). Fix: 10 of 10 without path
  a are full; 4 of 12 runs had a cut.
- Fix, rounds 9 and 12 (+a): the mount's request to **running** member 1 took
  30.1 s because member 1 had forwarded to the stopped member and waited
  30,001 to 30,002 ms: a batched `TXN_BATCH` command, sub-command RESOLVE
  (round 9) and **PREPARE** (round 12, `write()` -1 `EIO`). All waits of 20 s or
  more after the fix were on running member 1.
- Lost PUT-ticket exchanges, fix: every one in the 12 runs named stopped member
  3 and was sent to another voter. Devel: calls also ended in a network error
  naming a running member (`nid=1`) or none (`nid=0`) in rounds 3, 5, 8 and 10
  (devel has no cut of the server forward).

**TCP, 3 rounds each:** devel 3 of 3 full (longest 7.73, 7.68, 7.73 s); fix 3 of
3 full (7.58, 7.13, 8.44 s; one run had a cut).

**Live tests**

| Test | Devel | Fix |
|---|---|---|
| `test_k114_false_cut.py`, 7 scenarios, RDMA | 7 of 7 FAIL (no `node-waiter-cut` within 40 s) | 7 of 7 PASS, each call 6.05 to 6.08 s, one cut each |
| `test_k106_halt_fsync_live.py`, RDMA, 3 runs | passes, longest `fsync()` 20.03 to 20.13 s (until the member resumed), no cut | passes, longest 6.07 to 6.12 s, 37,444 to 40,300 calls, 0 errors |
| same, TCP, 3 runs | 6.06 to 6.13 s | 6.06 to 6.11 s |

**Metadata calls, RDMA, 40 s freeze, 4 threads, 3 runs each**

| | Devel | Fix |
|---|---|---|
| Failed calls | run 1: `fsync()` `EIO` ×2; run 2: `fsync()` `EIO` ×1; run 3: none | none in 3 runs |
| Longest call | `rename()` 30.06 s, `fsync()` 30.00 s, `unlink()` 30.01 s, `rmdir()` 30.06 s | 6.06, 6.13, 6.07 s |
| `open(O_CREAT\|O_EXCL)` / `mkdir()` longest | 0.08 s or less (no request of theirs was caught) | `open` 0.08 s or less; `mkdir()` up to 6.06 s |
| Calls made | 28,916 / 37,733 / 38,630 | 75,360 / 77,570 / 75,730 |
| Cuts | 0 | one per run |

The 30.1 s `open()` and `mkdir()` after a **leader** halt (K106, session K171,
fcstor005) was not reproduced here. The nearest measured case is the K114 create
scenario over RDMA: no cut within 40 s on devel, success in about 6 s fixed.

## Combined with K205's server fix

### With the server fix at `bbfea4bfc` (not its final head)

Same host, same day, both builds traced with K205's `trace_forward.py`. "Both" is
the merge of `217198be1` and `bbfea4bfc` (K205 server fix, called F1 here; tree
`71a4ec2851f8`, not a commit, no conflict): `efs-fuse` `8e1abf5ca024`,
`tests/faults/efsd` `661b1aea28bd`. "Path b only" is `217198be1`:
`eafcc33e0066`, `58e2dce8257b`. Driver: K205's matrix
(`scripts/evidence/k205/run_matrix.sh` and `stopped_forward.py` at `bbfea4bfc`):
two writers with 1 MiB `pwrite()`, leaders of groups 0 and 2 placed as
`1:3`, `3:1`, `2:3`, `3:2`, member 3 stopped 40 s, 32 GiB quota, ports 19200 to
19299, RDMA on `mlx5_0`. Three rounds, 12 runs each build, alternating.

```sh
export EFS_RDMA_DEV=mlx5_0 EFS_K205_RM="$HOME/bin/edelete --force --delete"
sh <scripts>/run_combined.sh <out> $BOTH $BONLY 19200-19299
```

[`run_combined.sh`](../../../scripts/evidence/k205b/run_combined.sh) is the
run's wrapper with its paths turned into arguments;
[`matrix_table.py`](../../../scripts/evidence/k205b/matrix_table.py) prints the
per-run lines.

| 12 runs each, all valid | Both fixes | Path b only |
|---|---|---|
| Runs without a forward wait of 29 s or more | 11: **0 failed**, longest `write()` 9.86 s, 10 with a `node-waiter-cut` | 12: **0 failed**, longest 7.64 s, 10 with a cut |
| Runs with such a wait | 1, batched **PREPARE**: one `write()` -1 `EIO` after 30.03 s, the other file's longest 30.03 s, full | 0 |
| Such waits on the four commands F1 covers | 0 | 0 |
| Runs in which F1 cut a forward | 1 (batched RESOLVE; passed, longest 9.86 s) | not in this build |
| Lost PUT-ticket calls that ended in a network error | 0 | 0 |

`fsync()`, `close()` and the sampled read-back were good in all 24 runs.

- **Path b:** 23 of 23 runs without a 30 s forward wait returned full counts, 20
  of them with a cut. K205's page reports the same driver on fcstor006 failing 10
  of 12 without either fix and 12 of 12 with F1 alone; no build without the path b
  fix was run here.
- **F1:** this series does not show its effect. Neither build had a 30 s wait on
  a covered command; F1 fired once.
- **"Path a alone returns no errno from `write()`" is not shown.** The one run
  with a 30 s forward wait was PREPARE, which F1 does not cover: member 1 waited
  30,001 ms on stopped member 3 (and led that group itself when the wait ended),
  the mount's `REPORT` to member 1 reached its bound, and `write()` returned
  `EIO`, outcome unknown.

### With the server fix at its final head `b4a1572fa`

Same host, same driver, same day. Built tree: the merge of devel `3244243f0` and
`b4a1572fa`, `6c4270e3557d83b6c13018a822cca84a5c7616bf` (not a commit, no
conflict), traced; `efs-fuse` `ddd636d4f9cf`, `tests/faults/efsd`
`bc349cba0099`. 4 placements, 6 rounds, 24 runs, all valid: **21 PASS, 3 FAIL**.

```sh
git merge-tree --write-tree 3244243f0 b4a1572fa      # 6c4270e3...; git diff --binary 6ede10a1e <it> for diff.gz, then build as under Reproduce
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0 EFS_K205_RM="$HOME/bin/edelete --force --delete"
sh $T/scripts/evidence/k205/run_matrix.sh $T <out>/comb 19200-19299 6 "1:3:3 3:1:3 2:3:3 3:2:3"
python3 $T/scripts/evidence/k205/count_forwards.py <out>/comb
python3 <scripts>/matrix_table.py <out>
```

| Runs | `write()` | `fsync()`, `close()`, sampled read-back |
|---|---|---|
| 21 without a forward wait of 29 s or more (20 with a cut) | every call full, no errno, longest 9.10 s | good |
| 3 with such a wait, batched PREPARE (4 forwards) | 6 calls not full, one per writer: `EIO` 3, `EAGAIN` 2, short count 1 | `fsync()` and `close()` 0; sampled read-back 0 MiB wrong, file size equal to the bytes accepted |

In the three failed runs running member 1 waited 30,001 to 30,003 ms on stopped
member 3; when the wait ended another member led the group than the one the
forward was sent to. The writers had blocking descriptors, and all calls but the
failed ones succeeded.

| Run | File: `write()` of 1,048,576 bytes | What the mount log ties it to |
|---|---|---|
| `stall-3-2-3-1` | f: -1 `EIO` after 30.00 s; g: -1 `EIO` after 30.04 s | each call failed while flushing the **other** file to free buffer space: that file's `REPORT` to member 1 carries this call's deadline, reached it, outcome unknown |
| `stall-1-3-3-2` | f: -1 `EIO` after 30.03 s | 1 ms after the `REPORT` of the other file ended with outcome unknown, while f waited for buffer space (both calls had the same deadline, so only the timing ties them) |
| `stall-1-3-3-2` | g: -1 `EAGAIN` after 30.00 s | no buffer space by the call's deadline; overlaps the PREPARE wait |
| `stall-2-3-3-4` | f: 1,048,528 returned after 31.15 s | the last 48 bytes failed with `EIO` when the `REPORT` of f, under the same deadline, ended with outcome unknown |
| `stall-2-3-3-4` | g: -1 `EAGAIN` after 30.04 s | no buffer space by the call's deadline; overlaps the PREPARE wait |

A local file system returns the full count here. POSIX gives `EAGAIN` to a
non-blocking descriptor only, and `EIO` on a `write()` to one file because another file's flush has no known outcome
tells the caller the wrong file failed. (Internals: `fuse_write_admit_run` drains
any dirty inode and returns that flush's error to the waiting call.)

- No command the server fix covers (DECIDE, RESOLVE, DROP, TXN_RETIRE) had a
  logged forward of 1 s or more, so this series does not exercise it. No
  `forward-cut` line appeared; that line prints only for the last copy of a
  window, so its absence does not prove no cut.
- Lost PUT-ticket calls that ended in a network error: 0.

### All runs with the path b fix

| Server fix in the build | Runs | 29 s wait on a covered command | Runs with an errno (all on PREPARE) |
|---|---|---|---|
| none (acceptance and path-b-only runs) | 24 | 1 (acceptance round 9, full counts) | 1 |
| `bbfea4bfc` | 12 | 0 | 1 |
| `b4a1572fa` | 24 | 0 | 3 |

The rows are different builds and short series; they do not compare the server
fix's heads or show its effect.

## Unit and sanitizers

On fcstor011, 40 of 40 affected unit tests PASS on the sources of `2fab5241c`. The new `rdma` scenario fails on devel's `node_cache.c`, takes
0.25 s alone (3 runs) and kills 5 of 5 mutants. TSan list entries for
`node_cache.c` 18 of 18; the ASan list has one such entry (`member_view`, PASS),
so all 22 waiter scenarios were also run with `EFS_TEST_SANITIZE=1`: 22 of 22.
At `c9a460190`, and on its merge with `claude/k171-close-deadline-75ee53`
(`c4b3319b8`, no conflict): 22 of 22 plain, 22 of 22 ASan/UBSan, 5 of 5 mutants,
TSan `rdma` 10 of 10.

## Limitations and open items

- Still waits the 30 s bound (by design, not changed): a request that may not be
  sent twice; a fragment or GET reply with no hooked request outstanding to that
  member; a send blocked on RDMA credits before the hook; a member whose RDMA
  path is dead while TCP answers. A new dial's RDMA upgrade stays bounded by the
  dial's 5 s. None was seen as a 30 s wait on the stopped member after the fix.
- A waiter running the 5 s exchange does not service its own ring or credits
  meanwhile. Harmless towards a frozen member, brief towards a live one.
- **Accepted difference from TCP** (found by the independent review, confirmed by
  reading, not reproduced): over TCP a reply already queued on the socket is not
  cut. The same guard (`node_cut_slot_locked`) polls the control socket, which
  cannot see a reply that landed in the RDMA ring. After the cut a one-frame
  reply is still delivered; a reply with two or more unconsumed frames is lost:
  `efs_rdma_message_ready` takes one frame, finds the control socket closed and
  retires the connection, the receive returns `EFS_ERR_NET` and the caller sends
  the request again (only requests that may be sent twice are cut). It needs a
  member that answers just as its 5 s of silence ends, and that member is marked
  down anyway. Draining the ring before retiring would change `rdma.c`, outside
  this change.
- A resumed member may still execute a request it had received (over RDMA the
  server reads its ring before it looks at the closed socket). By reading, the
  mutation dedupe does not depend on the transport: the operation id (client
  UUID, session epoch, sequence) travels in the request body, its verdict is kept
  in replicated KV and checked at apply, and a sequence at or below the
  acknowledged floor is answered `STALE` with no effect. Requests without an
  operation id and the full-window path were not traced. Live:
  `test_k114_false_cut.py` 7 of 7 over RDMA (above).
- Path a is open for batched PREPARE (5 of 60 runs, with and without the server
  fix) and, without that fix, for RESOLVE (acceptance round 9, full counts after
  30.18 s).
- NOTRUN: `test_k171_halted_leader_abandon.py` (not on devel); `make test` and
  `make test-all`; full sanitizer lists; valgrind; members on distinct hosts;
  K114 live over TCP; the K205 matrix without the path b fix on fcstor011; more
  than three members (at three every member holds every group, so a forward by a
  member with no copy of the target group cannot occur in these runs).

## Raw logs

Outside Git, ORCD home: `~/efs-artifacts/k205b-20261129/`, `SHA256SUMS` sha256
`7700fb08363eb5264e6e5720cf854d84575ca90e71fe583886e90b0c0a7c4f61` (9 of 9 files
verified). It includes `combined-matrix.tar.gz` (`81c4b3dbd3c6962b…`, the
`bbfea4bfc` series) and `final-matrix.tar.gz` (`c2473f77f2ff6341…`, the
`b4a1572fa` series, with its binary hashes, diff and build log). Daemon logs of
the successful live runs and the member logs of the metadata runs were not kept.
The unit rerun at `c9a460190` kept no logs. fcstor011 was left with no
directory, process, mount, listener or screen of this work.

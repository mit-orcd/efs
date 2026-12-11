# K301: a path call right after close() waits for that close, not for a timer or a barrier of its own

Dec 11 2026. For [K301](../k/K301.md) (blocks alpha 1.0, D107). Two changes: the first is
merged (`4b44375ff`), the [second](#second-change-the-call-starts-over-after-the-close)
(`f404869db`) is ready for VERIFY. The target, as restated by the coordinator: a path call
right after `close()` costs a settled call plus the time the close takes to give its
rights back, with 3 Raft commits, 12 RPCs and no fixed retry sleep. PASS for `chmod()` on
intel2: 3 commits, 12 RPCs (settled 11), 19 ms against 10.5 ms settled.

## In POSIX terms

On one mount: `write()` 4 KiB, `fsync()`, `close()`, then at once `chmod()`,
`utimensat()`, `rename()` or `unlink()` by path. `close()` returns before the kernel's
FUSE RELEASE, which gives the mount's write rights back (about 8 ms on intel2). The
call's LOOKUP met those rights, asked to recall them (a barrier: three commits for
nothing, as the mount was already giving them back), and then looked again only 20 ms
later. Results and errno were always correct.

## Change

Both in `src/client/efs_fuse/delegation.c`.

1. **Wake.** A parked lookup or stat is run again when a pass over its file's rights ends
   (`transition_release()`) or when the `close()` ends, not only at its 20 ms timer. The
   count it watches is kept per inode bucket, so a parked call holds no reference on the
   mount's record of the file. The timer stays for what no local step ends (another
   mount's rights, an election, BUSY).
2. **No barrier beside the mount's own close.** While the last `close()` of exclusive
   rights is running, a reading call sends nothing and waits for it. Its no-progress
   budget moves when that close's data publication moves. Afterwards it looks as usual:
   no rights left, so it reads; rights kept because the close failed, so it sends the
   barrier as before. A `close()` of shared rights holds nothing up. A lookup that gets
   there before the RELEASE does behaves as before.

## Unit red/green

`tests/delegation_attr_wake.py` (run by `make test` through `tests/test_k171_progress.py`).
The production park, worker, wake, `efs_delegation_detach` and (last four rows) the
metadata step run with real threads against a model of the member.

| Case | `devel` | Wake only (`1bf830ad6`) | Fix |
|---|---|---|---|
| release ends while the call is still asking, before it parks | FAIL | pass | pass |
| release ends after the park, before the call is queued | FAIL | pass | pass |
| release ends while the call sleeps in the queue | FAIL | pass | pass |
| release ends while the worker is asking again | FAIL | pass | pass |
| a woken call behind one still waiting on another file runs | FAIL | pass | pass |
| release that did not free the file: exactly one more look, then the timer | FAIL | pass | pass |
| lookup during the mount's own close: nothing sent until it ends, no barrier | FAIL | FAIL | pass |
| the close could not give the rights back: then one barrier | FAIL | FAIL | pass |
| lookup before the RELEASE: barrier as before, woken by the close | FAIL | FAIL | pass |
| close with no exclusive rights does not hold a lookup up | pass | pass | pass |

Red run: `EFS_ATTR_WAKE_SOURCE=<other delegation.c> python3 tests/delegation_attr_wake.py`.
`EFS_TEST_TSAN=1` and `EFS_TEST_SANITIZE=1`: clean, on the Mac.

## Mounted, intel2

Four `efsd` on loopback TCP, 2+1, buffered I/O, stores under `/data1/efs/runs/k301`
(local NVMe), member 1 leads group 0, member 2 group 2, idle host (load under 4, the
run's own), system gcc, libfuse 3.18.3 from `make libfuse`. `git archive` exports of
`devel` `2ecc19909` and of the fix `d7bcab17f`, both with the test-only probes of the
[round counter](metadata-rounds-20261210.md); `efs-fuse` sha256 `240503e38dbc4ba7…` and
`498ee5cc98165fbe…`. 200 calls per row after 20 warm-up, two repetitions alternating
builds, 0 errors. A new file gets 4 KiB, `fsync()`, `close()`; the call follows at once.

| Call | p50 ms `devel` | p50 ms fix | The call's RPCs |
|---|---|---|---|
| `chmod()` | 38.9, 39.1 | 19.2, 19.2 | 20 → 15 |
| `utimensat()` | 47.9, 48.0 | 28.7, 28.7 | 20 → 15 |
| `rename()` | 42.2, 42.1 | 22.2, 22.4 | 19 → 14 |
| `unlink()` | 33.3, 33.3 | 13.8, 13.4 | 13 → 8 |
| `chmod()`, settled file (control) | 10.5, 10.4 | 10.4, 10.5 | 11 |

Commits for `chmod()`: in each call's window (RELEASE included) `devel` proposes 9.8
records and the fix 6.8; a settled file's `chmod()` proposes 3. In the traced calls the
resumed LOOKUP sends only reads and the SETATTR sends what it sends on a settled file.
With the wake alone (`e1b160543` against `8a0e0adb2`) the same table gave 26.8, 35.9,
30.3 and 21.0 ms with RPC counts unchanged.

A larger file: 512 MiB written without `fsync()`, `close()`, then `stat()` and
`chmod()` at once, 10 files: all succeeded with the full size, `stat()` in 31 to 65 ms
(`scripts/evidence/meta-rounds/close_stat.py TREE OUT`, same environment; not run on
`devel`). Times that short mean the data was published by the time `close()` returned,
so this does not exercise a long publication inside the RELEASE.

## Second change: the call starts over after the close

After the first change `chmod()` still sent 15 RPCs against 11. All four extra ones were
reads: the LOOKUP of the name before the call parks, and after the wake a rights view, that
LOOKUP again, the same LOOKUP once more and a second view that checks nothing moved in
between. A settled file needs one LOOKUP, because its reply says no mount holds rights.

Now a call that waited for its own mount's `close()`, and has sent no barrier, is not
resumed but run again from `ll_lookup`/`ll_getattr`. One LOOKUP answers it. If rights are
still out (the close failed, or another mount took them) the fresh run takes a barrier and
parks again. A read that cannot park carries on where it is.

The eight milliseconds are the close's own work, three commits in series: the SURRENDER,
then, before the next rights view is answered, one commit on the other metadata group and
one on the home group (`host_delegation_sync`, `raft_host.c`). The call's SETATTR needs
them done too: its barrier is refused BUSY until the other group has been told. Removing
that time needs a server protocol change, which is a separate row.

Unit cases in `tests/delegation_attr_wake.py`, `devel` `0dfeb8952` against `f404869db`:

| Case | `devel` | Fix |
|---|---|---|
| lookup during the mount's own close: nothing sent until it ends, then one lookup, no view, no barrier | FAIL | pass |
| the close could not give the rights back: one fresh lookup, one barrier, parked until they are back | FAIL | pass |
| another mount took the rights as the close ended: the same | FAIL | pass |
| a read that cannot park waits for the close, then one view, no barrier | pass | pass |

The other eight cases pass on both. All twelve: three runs each with `EFS_TEST_TSAN=1` and
`EFS_TEST_SANITIZE=1` on the Mac, clean.

**intel2**, environment and method as above, `devel` `0dfeb8952` against `f404869db`,
`efs-fuse` sha256 `7111f16d8899aad2…` and `0a5fdb34e9c1f16a…`, two repetitions, 200 calls
per row, 0 errors:

| Call right after `close()` | The call's RPCs | p50 ms `devel` | p50 ms fix |
|---|---|---|---|
| `chmod()` | 15 → 12 | 19.0, 19.3 | 19.7, 19.3 |
| `utimensat()` | 15 → 12 | 28.7, 28.6 | 29.1, 28.6 |
| `rename()` | 14 → 11 | 22.6, 22.4 | 22.4, 22.2 |
| `unlink()` | 8 → 5 | 13.7, 14.0 | 13.5, 13.8 |
| `chmod()`, settled file (control) | 11 | 10.4, 10.4 | 10.5, 10.5 |

**Time did not change**; three reads fewer per call is the whole gain. About 1 ms was
expected. Why it did not show was not traced. Commit proposals per call window are the same
on both builds, RELEASE included (first repetition, `devel` and fix): `chmod()` 6.75 and
6.80, `utimensat()` 8.82 and 8.76, `rename()` 11.74 and 11.75, `unlink()` 4.79 and 4.77.
Settled `chmod()`: 3.

### K329 on the second change

Same script and method as [below](#stat-beside-a-create-load-k329), `devel` `0dfeb8952`
against `f404869db`, 20 alternating pairs per row. No `EIO`, `EBUSY` or wrong size in any
run; every failure is the `stat()` taking longer than 5 s.

| Host, leaders | Build | Over the 5 s bound | `stat()` of the open file, p50 / max s |
|---|---|---|---|
| amd, split | `devel` | 0 of 20 | 1.49 / 4.20 |
| amd, split | fix | 0 of 20 | 1.35 / 3.51 |
| amd, together | `devel` | 17 of 20 | 6.53 / 9.02 |
| amd, together | fix | 20 of 20 | 7.10 / 9.07 |
| intel2, together | `devel` | 2 of 20 | 2.50 / 5.24 |
| intel2, together | fix | 1 of 20 | 2.48 / 5.43 |

amd had other jobs on it (1-minute load 3.6 to 11.6) and the fix was the slower one in 14
of 20 pairs there with leaders together. On idle intel2 it was slower in 9 of 20, median
difference -0.05 s, so the amd gap is not read as caused by the change. `efs-fuse` sha256:
amd `03da224cda883f14…` and `3509f47813c75125…`, intel2 `ab8dbee74eaaee4a…` and
`61a3e2d2e6e8b356…`.

### Gates on the second change

`f404869db` against `devel` `0dfeb8952`.

- Mac: `test_k171_progress.py`, `test_k236_own_offer_stat.py`,
  `test_k236_one_request_proof.py`, `test_k167_setattr_estale.py`,
  `test_lookup_memo.py`, `test_write_privileges.py`, `test_write_budget.py`,
  `test_flock_description_release.py`, `test_open_lease.py`, `test_put_phase.py`,
  `test_d39_model.py`, `test_make_test_recipe.py`, `test_sanitizer_run.py`,
  `test_rdma_progress_ready.py`, `test_soak_put_attribution.py`,
  `delegation_lifetime.py`: pass.
- amd: `test_k236_cross_mount.py`, every Makefile line but `--stat-beside-creates`: pass.
  The `--created-lost-reply` line needed `tests/faults/symlink-replay-client` built first;
  then 3 of 3.
- amd: `test_k280_same_size_truncate.py`, `test_k296_rights_holder.py`,
  `test_k171_idle_kick.py` 40 of 40, TSan `k171_progress`: pass.
- amd, `make -i EFS_FUSE_PREFIX= test`: three errors on each side. Two are the same
  (Makefile lines 675 and 874). The third differs: `test_append_single_host.py` on the
  fix, `test_readindex_tickets.py` on `devel`, both a deliberately broken harness binary
  that hung past its 5 s limit instead of failing (lines 1099 and 810). With 15 more runs
  of each on both builds, `test_append_single_host.py` timed out 2 times in 16 on the fix
  and 0 in 16 on `devel`; `test_readindex_tickets.py` 0 in 16 on the fix and 1 in 16 on
  `devel`. Neither compiles client code, and `delegation.c` is the only source file that
  differs.

The amd and intel2 runs are of `f404869db`, before `devel` was merged into the branch.

Not checked on this change: a `stat()` run again through `ll_getattr` (the unit cases and
the mounted rows go through `ll_lookup`); `stat()` or `chmod()` after a large `close()`
(`close_stat.py` was not rerun); settled-file RPC counts for `utimensat()`, `rename()` and
`unlink()`, so only `chmod()` is compared with a settled call; RDMA; `make test-long`.

## Reproduce

On a host with stores at `/data1/efs/runs/<run>`, `D` a new directory under `/tmp`:
export `devel` to `$D/pdevel` and the fix to `$D/phead` (`git archive`), copy
`scripts/evidence/meta-rounds` of the fix to `$D/scripts`, then in each tree
`python3 $D/scripts/probe.py . && make -j16 efsd efs-fuse efs-bench efs-mgmt`, and for
each:

```bash
cd $D && MR_OPS="ac_chmod ac_utime ac_rename ac_unlink chmod" EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=$D EFS_EVIDENCE_PORTS=23400-23499 python3 scripts/run.py pdevel devel-1 split mount
```

```bash
cd $D && python3 scripts/gaps.py devel-1 head-1
```

```bash
cd $D && python3 scripts/analyze.py phead head-1 ac_chmod chmod
```

([gaps.py](../../../scripts/evidence/meta-rounds/gaps.py), `scripts/evidence/meta-rounds/gaps.py`:
the call's own RPCs; `analyze.py` beside it: the proposals per window.) Raw logs were not kept.

## Gates

On the fix at `d7bcab17f`, against `devel` `2ecc19909`.

- Mac, every test that slices a touched function: `delegation_lifetime.py`,
  `test_k171_progress.py`, `test_k236_own_offer_stat.py`,
  `test_k236_one_request_proof.py`, `test_k167_setattr_estale.py`,
  `test_lookup_memo.py`, `test_write_budget.py`, `test_write_privileges.py`,
  `test_flock_description_release.py`, `test_open_lease.py`, `test_put_phase.py`,
  `test_d39_model.py`, `test_make_test_recipe.py`, `test_sanitizer_run.py`: pass.
  Harness stubs gained the new names.
- amd, `make -j16 EFS_FUSE_PREFIX= all`, then `make -i EFS_FUSE_PREFIX= test`: the same
  three errors on both sides (`test_build_libfuse.py`, which the empty prefix breaks; a
  daemon start in `k33_daemons.py`; the scratch-path lint on `test_store_durability.c`),
  and on the fix once the `test_k171_progress.py` hang that
  [K213](../k/K213.md) records on `devel` (`stepped harness hung`). After it: that test
  15 of 15 on each side, and the `stepped` binary alone 20,000 of 20,000 on each side.
- `devel` moved to `ef8501278` during the runs (K328, K330: server and docs only). It is
  merged into the branch; the amd gates were not run again on the merge.
- amd, every `test_k236_cross_mount.py` line of the Makefile but `--stat-beside-creates`
  (below): pass, except that `--created-commits` once counted 13.25 commits per file
  (limit 12) while `make test` loaded the host; an earlier run counted 11.67. Its sum
  includes the periodic commits, so it grows with time taken. On idle intel2, 22
  alternating pairs all passed: written files, mean of runs 7 to 22, `devel` 138.5 and
  fix 138.1 commits per 12 files.
- amd: `test_k296_rights_holder.py`, `test_k280_same_size_truncate.py`: pass.
- amd: `EFS_FUSE_PREFIX= EFS_SAN_ONLY=k171_progress bash tests/sanitizer_check.sh tsan`:
  PASS.
- amd: `test_k171_idle_kick.py` 40 of 40. Before, it failed 2 of about 36: its observer
  (`tests/live/k201_committed_read.c`) read the size and then the bytes, and the
  publication it waits for could land between them
  (`committed observation failed ... rc=0 bytes=1048576`). It now looks again when the
  size moved.

## `stat()` beside a create load (K329)

[K329](../k/K329.md) asks whether this change makes it worse. The case: another mount's
`stat()` of a file held open must return its size within 5 s beside a create load.
Run with `scripts/evidence/k236/stat_beside_times.py together|split` on trees built with
`make all tests/faults/efsd`; `together` puts both metadata leaders on member 1,
`split` on members 1 and 2. Leaders were as forced before and after every run.

**amd**, 20 alternating pairs per placement, other sessions' jobs on the host (1-minute
load 3.2 to 12.1, 32 CPUs). `efs-fuse` sha256: `devel` `06174b58e9bcf5a8…`, fix
`cd07dae5dfc7c7e3…`.

| Placement | Build | `EIO`, `EBUSY` or wrong size | Over the 5 s bound | `stat()` of the open file, p50 / max s |
|---|---|---|---|---|
| split | `devel` | 0 | 0 of 20 | 1.71 / 3.09 |
| split | fix | 0 | 0 of 20 | 1.76 / 2.95 |
| together | `devel` | 0 | 18 of 20 | 6.58 / 9.87 |
| together | fix | 0 | 20 of 20 | 6.68 / 14.62 |

With the leaders together the loaded host is past the bound on both builds. The fix was
the slower one in 11 of the 20 pairs, median difference 0.3 s, and had the two longest
runs (11.2 and 14.6 s).

**intel2**, idle, leaders together, 20 alternating pairs: 0 failures on both; open file
p50 / max `devel` 2.31 / 2.48 s, fix 2.32 / 2.62 s. `efs-fuse` sha256
`21aa5c761e3e77a8…` and `d4ccd67710c53f1d…`.

**Whether the new code runs at all in this case:** a build of the fix with a line logged
at each new path, 8 runs (4 per placement): each run parked 2 calls, no call ever waited
for its own mount's `close()` and none was woken early. The `stat()` is on a mount that
never had the file open, so neither part applies to it.

Earlier, with the wake alone (`045003ade`): amd with leaders as elected, `devel` 16 of 44
runs failed, the wake 23 of 44; fcstor005, 10 runs each, all correct and under 1.1 s on
both. That change kept the mount's file record alive for a parked call; this one does
not.

## Not checked

- Raft commits were counted per call window and by the proposals of one call kind
  (`chmod()`), not for `utimensat()`, `rename()` or `unlink()`.
- How often a lookup beats its mount's RELEASE and so still sends a barrier: no direct
  count. Over 200 `chmod()` calls the mean proposal count fell by 2.99 of a barrier's 3,
  so it was rare there.
- Non-parked waits (a change by this mount, `reconcile`'s retry) still use 20 ms waits.
- A waiting call's no-progress budget following a long publication inside the RELEASE
  (`note_recall_progress` to `release_moved` to `own_release`): no unit or mounted case.
  The new lock there was checked by reading: none of the locks taken in the function
  that calls it is held at its three call sites; its callers were not traced.
- A `stat()` by path while this mount's RELEASE is stalled now waits for it, where
  before the recall thread could serve it. The one test that holds a RELEASE
  (`--reopen`) calls `open()` during the hold and passed; none calls `stat()` there.
- `test_k201_mounted.py` and `test_k188_held_append.py`, which use the changed observer.
- RDMA; `make test-long`; `make tsan-check` and `asan-check` beyond the one TSan entry;
  ASan/TSan of the mounted client.

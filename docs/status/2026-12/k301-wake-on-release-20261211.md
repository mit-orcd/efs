# K301: a path call right after close() no longer waits out a 20 ms timer

Dec 11 2026. For [K301](../k/K301.md) (blocks alpha 1.0, D107). **This change is ready
for VERIFY; K301 stays OPEN.** PASS for the wake-up: the 20 ms idle wait is gone. FAIL
for K301's target: `chmod()` right after `close()` is 26.8 ms against 10.4 ms on a
settled file, still with 20 RPCs (see "What is left").

## In POSIX terms

On one mount: `write()` 4 KiB, `fsync()`, `close()`, then at once `chmod()`,
`utimensat()`, `rename()` or `unlink()` by path. `close()` returns before the kernel's
FUSE RELEASE, which gives the mount's write rights back (about 13 ms on intel2). The
call's LOOKUP met those rights, waited, and only looked again 20 ms later, so each call
took about 12 ms longer than it had to. Results and errno were always correct.

## Change

`src/client/efs_fuse/delegation.c`: every pass over a file's rights already ends in
`transition_release()`, which counts it and wakes parked `open()` calls. It now wakes
parked lookups and stats too. A parked call reads the file's count before it asks, so a
pass that ends during the question, or before the call is queued, still wakes it. The
worker runs the first call that is due, not only the head of the queue. The 20 ms timer
stays for everything no local pass ends (another mount's recall of its own rights, an
election, BUSY).

## Unit red/green

`tests/delegation_attr_wake.py` (run by `make test` through `tests/test_k171_progress.py`).
The production park, worker and wake run with real threads; the metadata step is a stub
and the worker's timer is off, so an answered call was woken.

| Case | `devel` source | Fix |
|---|---|---|
| release ends while the call is still asking, before it parks | FAIL | pass |
| release ends after the park, before the call is queued | FAIL | pass |
| release ends while the call sleeps in the queue | FAIL | pass |
| release ends while the worker is asking again | FAIL | pass |
| a woken call behind one still waiting on another file runs | FAIL | pass |
| release that did not free the file: exactly one more look, then the timer | FAIL | pass |

Red run: `EFS_ATTR_WAKE_SOURCE=<devel's delegation.c> python3 tests/delegation_attr_wake.py`.
`EFS_TEST_TSAN=1` (3 runs) and `EFS_TEST_SANITIZE=1` (3 runs): clean, on the Mac.

## Mounted, intel2

Four `efsd` on loopback TCP, 2+1, buffered I/O, stores under `/data1/efs/runs/k301`
(local NVMe), member 1 leads group 0, member 2 group 2, idle host, system gcc, libfuse
3.18.3 from `make libfuse`. The trees were `git archive` exports (build id
"unknown"; no binary hashes kept). `devel` is `8a0e0adb2`; fix is merge `e1b160543` (`595a30c6d`
plus that `devel`). Both with the test-only probes of the
[round counter](metadata-rounds-20261210.md). 200 calls per row after 20 warm-up, two
repetitions alternating builds, 0 errors. A new file gets 4 KiB, `fsync()`, `close()`;
the call follows at once.

| Call | p50 ms `devel` | p50 ms fix | LOOKUP idle ms `devel` → fix (p50) | RPCs of the call, both |
|---|---|---|---|---|
| `chmod()` | 38.8, 38.9 | 26.8, 26.9 | 19.5 → 0.1 | 20 |
| `utimensat()` | 48.2, 48.1 | 35.9, 35.9 | 19.6 → 0.1 | 20 |
| `rename()` | 42.2, 42.5 | 30.3, 29.9 | 19.6 → 0.1 | 19 |
| `unlink()` | 33.0, 33.2 | 21.0, 21.1 | 19.6 → 0.1 | 13 |
| `chmod()`, settled file (control) | 10.3, 10.5 | 10.4, 10.3 | not parked | not counted |

"Idle" is from the last reply to the LOOKUP's first thread to the first send of the
thread that resumed it; 82 to 100 % of calls parked. In the fix runs the call resumed
about 4 ms after it started, and the RELEASE replied at about 14 ms.

## Mounted, amd (slow commits)

Same probe, amd while another gate ran (a commit took about 7 ms; RELEASE replied at
about 37 ms). Idle time 19.5 → 0.0 ms as above and RPC counts equal, but wall time
barely moved (`chmod()` 80.2, 77.6 → 75.4, 74.6 ms; `unlink()` 60.2, 59.6 → 71.1,
58.3 ms): the resumed call's next question waits at the member for the release's own
commits, so the old timer mostly overlapped work that had to happen anyway.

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

([gaps.py](../../../scripts/evidence/meta-rounds/gaps.py), `scripts/evidence/meta-rounds/gaps.py`:
idle time, the call's own RPCs.) Raw logs were not kept.

## Gates

All on the fix as `e1b160543`, against `devel` `8a0e0adb2`.

- Mac, every test that slices `delegation.c`: `delegation_lifetime.py`,
  `test_k171_progress.py`, `test_k236_own_offer_stat.py`,
  `test_k236_one_request_proof.py`, `test_k167_setattr_estale.py`,
  `test_lookup_memo.py`, `test_write_budget.py`, `test_write_privileges.py`,
  `test_make_test_recipe.py`: pass. Two harness stubs gained the new statics.
- amd, `make -j16 EFS_FUSE_PREFIX= all`, then `make -i EFS_FUSE_PREFIX= test`: the same
  three errors on both sides (`test_build_libfuse.py`, which the empty prefix breaks;
  a daemon start in `k33_daemons.py`; the scratch-path lint on
  `test_store_durability.c`).
- amd, two or more mounts, pass: `test_k236_cross_mount.py` plain, `--contended-recall`,
  `--own-barrier`, `--parked-open`, `--reopen`, `--created-window-peer`,
  `--cancel-stat --worker-pressure --open-pressure --independent-recall
  --lost-access-reply --metadata-revision`, `--recovery --unknown-outcome
  --idle-requests --fenced-resume --fenced-barrier`; `test_k296_rights_holder.py`;
  `test_k280_same_size_truncate.py`.
- `test_k171_idle_kick.py`: 30 of 30 on each side in an alternating series. It failed
  twice on the fix before that: its observer (`tests/live/k201_committed_read.c`) reads
  the size and then the bytes in two calls, and the publication it waits for can land
  between them (`committed observation failed ... rc=0 bytes=1048576`).
- TSan through the gate entry on amd:
  `EFS_FUSE_PREFIX= EFS_SAN_ONLY=k171_progress bash tests/sanitizer_check.sh tsan`: PASS.
- `test_k236_cross_mount.py --stat-beside-creates` fails on `devel` too; see below.

## `stat()` beside a create load (K329)

[K329](../k/K329.md) asks whether this fix changes it. The case: another mount's
`stat()` of a file held open must return its size within 5 s beside a create load.

**fcstor005**, 10 runs each, alternating, leaders as elected,
`scripts/evidence/k236/stat_beside_times.py`, built with `make libfuse` and
`make -j24 all tests/faults/efsd`, stores under `/data1/10`. Another session's K208 job
ran on the host (1-minute load 8.9 to 10.0, 24 CPUs). Every `stat()` returned the right
size. `devel` `5c5aeec87`; fix `045003ade` (same product code but for this change).
`efs-fuse` sha256: `devel` `6a7e234860d0d1e9…`, fix `a9b4d6c081826d84…`.

| Seconds | `devel` p50 / max | Fix p50 / max | K236 series on `410ad5d4d`, idle host |
|---|---|---|---|
| `stat()` of the open file | 0.93 / 1.01 | 0.59 / 0.98 | 0.61 / 1.07 |
| `stat()` of the closed file | 0.37 / 0.55 | 0.29 / 0.53 | 0.26 / 0.49 |

Leaders (group 0, group 2 as member) and open-file seconds, per run:

| Run | `devel` | Fix |
|---|---|---|
| 1 | m1,m1 0.99 | m2,m2 0.86 |
| 2 | m1,m2 0.68 | m1,m2 0.22 |
| 3 | m1,m1 0.99 | m1,m1 0.98 |
| 4 | m3,m3 0.91 | m2,m3 0.61 |
| 5 | m1,m2 0.34 | m1,m1 0.80 |
| 6 | m1,m3 0.34 | m2,m1 0.39 |
| 7 | m1,m1 0.95 | m1,m3 0.58 |
| 8 | m1,m1 0.97 | m1,m2 0.31 |
| 9 | m1,m3 1.01 | m1,m1 0.95 |
| 10 | m1,m2 0.34 | m1,m3 0.32 |

With one member leading both groups both builds take 0.8 to 1.0 s, so the p50
difference is mostly which placement each side drew, not a gain from the fix.

**amd**, the unwrapped case (5 s bound; leaders not recorded), alternating series,
fix against `devel`. Failed runs / runs, with the failing `stat()` times:

| Series (1-minute load) | `devel` | Fix |
|---|---|---|
| 5 pairs (3 to 6) | 2/5: 6.6, 5.9 s | 3/5: 5.9, 7.0, 5.8 s |
| 12 pairs (5 to 57) | 4/12: 5.2 to 16.6 s | 8/12: 6.9 to 17.4 s, one `EIO` at 30.4 s, one `EBUSY` at 20.5 s |
| 12 pairs, fix first (4 to 8) | 3/12: 6.0 to 9.4 s | 5/12: 5.9 to 6.6 s |
| 15 pairs, order alternating (4 to 7) | 7/15: 5.5 to 7.8 s | 7/15: 6.1 to 9.4 s |

In all, `devel` failed 16 of 44 and the fix 23 of 44. The quiet-host series is even and
fcstor005 shows no slowdown, but a small effect on a loaded host is **not excluded**.
What is known about reach: an instrumented build of the fix (8 runs, 4 failed) parked 1
or 2 calls per run, the other mount's `stat()`, and woke none early. The one other
difference is that a parked call now keeps the mount's record of the file, so that
mount's recall poll stays running while the call is parked. The `EIO` and `EBUSY` are
errors K329 already records on `devel` without this change.

## What is left

The call still takes about 17 ms more than on a settled file for `chmod()` (26.8
against 10.4 ms). That is not idle time: the LOOKUP arrives while the rights are being
given back and takes its own rights barrier (begin, wait, cancel), with the RPCs and
commits that costs. Making the LOOKUP wait for this mount's release **before** it sends
the barrier would likely get close to the settled figure (about 11 RPCs, 3 commits). It
changes who asks for what, not just when a waiter wakes, so it is not in this change.

## Not checked

- Raft commits per call were not counted per call; Codex's count (6 against 3) was
  made on the call's own requests. The per-window proposal totals on amd were equal
  within 1 % (10.2 and 10.1, release included).
- Non-parked waits (a change by this mount, `efs_metadata_begin` with `reading=0`;
  `reconcile`'s retry) still use their 20 ms waits.
- RDMA; more than one mount in the measurement (two-mount behaviour is covered by the
  `test_k236_cross_mount.py` cases above only).
- `make test-long`; `make tsan-check` and `asan-check` beyond the one TSan entry above.
- ASan/TSan of the mounted client.

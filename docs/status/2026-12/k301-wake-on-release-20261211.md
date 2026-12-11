# K301: a path call right after close() no longer waits out a 20 ms timer

Dec 11 2026. For [K301](../k/K301.md) (blocks alpha 1.0, D107). State proposed:
**VERIFY**. Verdict: PASS for the wake-up (the idle wait is gone); the call still costs
more than on a settled file (see "What is left").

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
3.18.3 from `make libfuse`. `devel` is `8a0e0adb2`; fix is merge `e1b160543` (`595a30c6d`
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
- `test_k236_cross_mount.py --stat-beside-creates`: **flaky on both sides** (the other
  mount's `stat()` takes more than its 5 s bound): `devel` failed 9 of 29, the fix 17
  of 30, with other gates loading the host. The change is not the cause: an
  instrumented build of the fix, 8 runs of which 4 failed, parked 1 or 2 calls per run
  (the other mount's `stat()`) and **woke none** through the new path. This is
  [K329](../k/K329.md), which asks whether this fix changes it: it does not.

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
- `make test-long`, `make tsan-check` / `asan-check` as a whole.
- ASan/TSan of the mounted client.

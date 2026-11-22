# K153: devel repair after `14f98d351`, and a run-based comparison of the two fixes

Verdict: **PASS for the gate repair; KEEP the landed fix with named follow-ups.**
Linked row: [K153](../k/K153.md).

## Source and environment

- Tested head: branch `z5c-k153-b5ba` (cut from devel `b5ba068df`; the measured code is the `3dcd30184` client code plus the four gate-fix commits)
  (four test/soak commits and one admission-constant commit).
- Compared trees on fstor007 (Linux, 96 CPUs, TCP loopback, buffered I/O):
  `8f2ac6540` (poll, wave 111), devel `3dcd30184` plus the repairs ("landed"),
  and `877854066` on branch `claude/z5-k153-admission-wake-4c2524` ("mine").
- Shared host: `uptime` load 9 to 54 during the runs (recorded per run); numbers are noisy.
- Raw logs, not in Git: `~/efs-artifacts/z5b-k153-20261122/` on fstor007 with `SHA256SUMS`.

## Devel repair (all from the missing `efs_buf_pressure_progress` in subset links)

Gate on devel `3dcd30184`, `make_test_summary.sh`, 8 jobs: 791 commands, 6 FAIL (940 s).
Wave 111 (`8f2ac6540`) was FAIL 0.

| Failure | Cause | Fix |
| --- | --- | --- |
| `tests/test_put_window_interface` (link) | `put_window.c` calls `efs_buf_pressure_progress` | stub in the test |
| `tests/test_fence_read.py`, `tests/test_rdcache_steal.py` | splice of `rdcache_put_inner` | stub in each splice |
| `tests/test_make_test_recipe.py` | budget row said `test-long`, Makefile runs it in `test` | row target `test` |
| `tests/test_readdir_phase_observer.py` | `threading.getprofile` (3.12) and `co_qualname` (3.11) on fstor007's Python 3.9 | fallbacks in the test and `scripts/soak/readdir_steps_sitecustomize.py` |
| `tests/test_tmpdir_hygiene.py` | `dir='/tmp'` in the concurrent-create test and `scripts/soak/readdir_phase_summary.py` | dropped (socket path 86 characters under the default macOS TMPDIR; a TMPDIR over about 60 characters makes the collector bind fail loudly) |
| `scripts/check_k_register.py` | K153.md State text | the coordinator's (wave 113) |

After the repairs the same gate: 791 commands, FAIL 1 (`check_k_register`, above), NOTRUN 3 (all host limits), 1009 s.
TSan on devel: `tests/sanitizer_check.sh tsan` PASS, 70 run, 0 failed.

## Landed fix against the brief

- Lost wake: the waiter resets its flag and rechecks the reserve under `g_bp_mu`; every
  capacity decrement sets flags under the same mutex. No gap found.
- No `usleep`, no pass count in admission; deadline is absolute, the 800 ms fallback is now
  named (`NO_DEADLINE_WAIT_MS`, `efs_fuse/write.c`).
- Wake predicate is "something changed", not "room for me": every other-thread free of any size
  marks and broadcasts to all waiters (`bufpool.c` `pressure_changed_locked`).
- Cost with no waiter: every append-stripe unlock, read-cache fill, last pin release and
  dcache pin release takes the global `g_bp_mu` for an empty list scan. Not isolated by a run (below).
- Fence, stop and sticky PUT error do not signal waiters; admission does not look at them.
  By reading only: a waiter whose stripes are all contended sleeps to its deadline and returns
  `-EAGAIN`, where the poll retried and met the fence. Not run.
- `dcache_note_committed` signals only through `dcache_pin_release`, which can return early. By reading, not run.
- Remaining sleeps outside admission: `usleep` in `append_retry_wait` and `append_identity_begin`
  (`efs_fuse/append.c`), not changed here.

## Mutants of the landed fix against `tests/test_pressure_notifications.py`

| Mutant | Result |
| --- | --- |
| drop the condvar broadcast in `pressure_changed_locked` | killed (test aborts) |
| drop the notify in `efs_buf_free` | killed |
| drop the stripe latch in `efs_buf_pressure_unlock` | killed |
| drop `efs_buf_pressure_progress` in `put_win_close` | killed |
| drop `efs_buf_pressure_reset` in admission | **survives** (would spin, not lose a wake) |
| drop the progress calls in `read.c` | **survives** |
| drop the progress call in `dcache_pin_release` | **survives** |

The read, dcache and reset sites have no test. The test bounds are 2000 ms and 200 ms.

## Measurement: 3-member loopback, 4 writers of 1 MiB, 32 MiB client budget, 30 s, 4 alternating pairs

| Tree | p50 | p99 | max | client CPU | MiB/s | CPU per MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| poll (`8f2ac6540`) | 1.2 ms | 598 ms | 1188 ms | 5.7 s | 53 | 3.6 ms |
| landed | 8.9 ms | 536 ms | 1466 ms | 10.6 s | 63 | 5.6 ms |
| landed (second set) | 8.9 ms | 363 ms | 730 ms | 14.9 s | 90 | 5.5 ms |
| mine | 9.3 ms | 440 ms | 1096 ms | 12.4 s | 78 | 5.3 ms |

Medians; no write errors, no `write-pressure-exhausted` in any run. Landed against mine
(same four pairs): p50 8.9 against 9.3 ms, p99 363 against 440 ms, CPU per MiB 5.5 against 5.3 ms:
within the noise. Both wake designs cost about 50 percent more CPU per MiB and a p50 about 7 times the poll's.

Zero-pressure writes (default budget, 3 pairs of 20 s, poll against landed): inconclusive.
CPU per write 2.4 to 2.7 ms (poll) against 2.0 to 4.9 ms (landed). Read throughput was not measured.

## Recommendation

Keep the landed fix; replacing it with mine is not justified. Follow-ups: tests for the
`read.c`, `dcache_pin_release` and reset sites (three surviving mutants); a fence/stop
wake or a bounded-by-fence check in the admission loop; the `dcache_note_committed` signal;
and the shared p50 and CPU regression against the poll, whose cause is unproven.

## Reproduction

`scripts/evidence/k153/run_pairs.sh` and `pressure_load.py` are at commit `877854066`
(branch `claude/z5-k153-admission-wake-4c2524`). Run `run_pairs.sh BEFORE_TREE AFTER_TREE OUTDIR 4 30`
on a host with both trees built; the mutants are one-line `sed` edits listed above.

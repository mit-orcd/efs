# test_k170_open_flush `own_cancel=timeout`, macOS only: the test's own cancel is lost (Dec 24)

**The product is not involved. The bound missed is the harness's 30 s per case process
(`tests/test_k170_open_flush.py:629`); the cancel is the test's own.** Repaired in the test only; the bound stays.

## What hangs

The case `own_cancel` starts a thread doing `close()`. The harness's stand-in for the flush pass sets `parked` and calls
`pause()` (line 222, the test's hook, "a cancellation point"). The main thread waits for `parked`, calls
`pthread_cancel()` (line 564) and `pthread_join()`. In a hung run (macOS `sample`): main in `pthread_join`; the thread
still in `pause()` → `__sigsuspend`, under `efs_dcache_flush_ino` (the stand-in). No EFS deadline or wait is running.

## Cause (inferred from the runs below)

A cancel that lands while the thread is going into `pause()` is lost on macOS: the thread then blocks for good. Binaries
built from the case on the merge base `48a8247bde`, macOS 27.2.1, arm64:

| Variant | Hung |
|---|---|
| unchanged | 2 of 20, then 2 of 100, then 6 of 300 |
| cancel sent while the thread still runs, before `pause()` (busy loop added) | 0 of 100 |
| cancel sent 50 ms after `parked`, thread already blocked | 0 of 100 |
| hook polls instead: `for(;;){pthread_testcancel();sched_yield();}` | 0 of 300 |

The whole test on the Mac: 7 of 40 red on the base, 3 of 40 on the K527 prototype, all with this message.

**Linux does not show it:** fcstor008 (RHEL 9.8, 5.14.0-687.39.1, gcc's default `cc`, Python 3.9.25, shared, load about
4.5, no mount), `own_cancel` 300 times as devel has it (`4428cbe27c`) and 300 times with the repair (`a9ab2a9d74`): no
failure in either; the whole test passed with the repair.

## Repair (`a9ab2a9d74`)

The last row, in the test's hook. The case still fails without what it guards: with `put_win_own_restore()` emptied it is
red (`own_cancel owning_after=1`, Mac), and it passed 100 of 100 with it.

On a Linux host, from a tree of the commit (compile once, 300 runs):
`K170_MODES="$(python3 -c 'print("own_cancel "*300)')" python3 tests/test_k170_open_flush.py`

## Reproduce the Mac hang

Build the test's `t.c` (keep its temporary directory) with its own compile line and run `t own_cancel` in a loop with a
5 s limit; `sample PID` on one that does not end.

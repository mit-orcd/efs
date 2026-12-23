# K472: `stat()` returned `EINTR` for a signal the program handles (Dec 22)

Verdict: units PASS; mounted `stat()` PASS; mounted `open()` `NOTRUN`. Base: `K410`
(`claude/reverent-maxwell-f5a6fe`).

## What the program saw

On `devel` (`3220c9971`, two mounts, a `SIGCHLD` handler) `stat()` of a file the other mount was writing returned
`EINTR`, with `SA_RESTART` and without it; a local file system never does. Cell:
`tests/k472_mounted_signal_eintr.py` on `claude/k472-mounted-signal-eintr`.

## Cause

FUSE tells the daemon that a request's caller has a signal; it does not say which. A parked `stat()`, a parked
`open()`, a failing `stat()` and the session wait each ended on that notice.

## Fix (`23341918c`)

They ask `fuse_req_killed()` (`write.c`): the notice, and `SIGKILL` pending on the calling thread, read from
`/proc/<tid>/status`. `write()` and `fsync()` already decided this way. The kernel sends one notice per request, so a
signalled parked `open()` looks again every 20 ms for a `SIGKILL` that follows. A blocking lock keeps `EINTR` on any
signal.

Units, `tests/delegation_attr_wake.py`: `signal-stat`, `kill-stat`, `signal-open`, `kill-open`, `signal-kill-open`,
`signal-errno`. Before the fix all but `kill-open` fail.

## Why `open()` returned `EINTR` so rarely in the cell

Read from the probe, not traced: it forks one short child per iteration and then calls `stat()` before `open()`. The
child's one `SIGCHLD` arrives during the `stat()` wait, so the `open()` that follows usually has no signal left to
take. A low `open()` count says nothing about `open()`; the unit cases cover it.

## Linux run (node9900, `fa4c539d771b`)

`make -j48 all tests/faults/efsd`; the cell of `claude/k472-mounted-signal-eintr` copied into the tree, twice, run with
`EFS_STORE_ROOT`, `EFS_MOUNT_ROOT` and `TMPDIR` under the run's directories; `make -i test`; `make tsan-check`.

- Cell, both rounds: `stat()` PASS in both signal arms, 0 `EINTR` in 1,865/1,773 and 582/545 calls, of which
  1,834/1,773 and 550/545 waited over 10 ms (`devel`: 477 of 509). `open()`: 0 waited calls, `NOTRUN`; by its own rule
  the cell as a whole is `NOTRUN`.
- `make -i test`: 0 ignored failures.
- TSan: 138 run, 2 failed: `session_latch` (the entry does not compile on the base either; fixed on `devel` by
  `61a341d26`) and `tsan_tsd_destructor` (`NOTRUN`, this toolchain does not show the case).

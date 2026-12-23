# K472: `stat()` returned `EINTR` for a signal the program handles (Dec 22)

Verdict on the fix: units PASS; Linux build, TSan and the mounted cell `NOTRUN` (no ORCD socket). Base: `K410`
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

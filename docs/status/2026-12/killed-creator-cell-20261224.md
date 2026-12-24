# Killed-creator cell: another mount's setattr and open after the creator's efs-fuse is SIGKILLed (2026-12-24)

Status: the arms are measured; the long run (heal time, fence time) is cancelled, see "Not measured". Verdict on
the setattr-STALE candidate: closes as part of P25 (docs/using/alpha-1.0-posix.md, P25: a mount killed while it holds
a file's cache rights blocks that file until an operator fences it).

## Build and command

- Source: devel `177b41f64aed` (tree `~/orcd/scratch/efs/177b41f64aed-setattr` on fcstor006, built there with
  `make libfuse LIBFUSE_VERSION=3.18.3` and `make FUSE_ROOTS=$HOME/efs/libfuse all efsd tests/faults/efsd efs-mgmt efs-fuse`).
- Cell: `scripts/evidence/setattr-stale/killed_creator.py`, commit `cd37b58e79e2` (ref `claude/setattr-killed-cell`).
  Earlier cells on that ref: `784c42be358f` (red-branch parent), `366594ebb0ce`.
- Command: `EFS_STORE_ROOT=/data1/09/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 ARMS_ONLY=<arm> python3 scripts/evidence/setattr-stale/killed_creator.py <run>`
- Environment: fcstor006, EPYC 7402P, three members on loopback over TCP, store `/data1/09/<run>/store`, one mount
  per member (A on member 1, B on member 2), run in a screen.

## Arms

| Arm | Run (kept) | Log | What runs |
|-----|------------|-----|-----------|
| killed-setattr | `killed3-36d91ad6` | `~/orcd/scratch/efs/killed3-36d91ad6/cell.log` | A creates `f`, writes 64 KiB, no fsync, no close; A's efs-fuse SIGKILLed. B: stat, chmod, utimensat, chown, truncate once a second for 120 s |
| killed-open | `killed4-36d91ad6` | `~/orcd/scratch/efs/killed4-36d91ad6/cell.log` | as killed-setattr, plus open(O_RDWR)+close on B |
| alive-setattr (control) | `killed4-36d91ad6` | same log | as killed-setattr with A's efs-fuse left alive |

Mount logs: `/data1/09/<run>/store/c-*/b.log` (B's efs-fuse log; the members' logs are in the same cluster directory).

The killed-setattr run was stopped by its owner (pid) during the drain fix: no summary line, so the per-call lines
are the data. The 120 s probe ended at second 119; the calls still blocked then were not waited on.

## Verdicts per arm

A verdict is PASS when the arm measured what its line in this page says it measures; for the limit arms the expectation is
the documented P25 behaviour (each call EIO after 30 s, none succeeds). FAIL is a different result; NOTRUN is not run here.

| Arm | Verdict | Basis |
|-----|---------|-------|
| killed-setattr (`killed3-36d91ad6`) | PASS | Every call EIO after its 30 s, none succeeded, none BUSY or STALE (per-call table). The run was stopped by its owner, with no summary line; the per-call lines are the data. |
| killed-open (`killed4-36d91ad6`) | PASS | Same as killed-setattr, with open(O_RDWR) and close() (per-call table). |
| alive-setattr control (`killed4-36d91ad6`) | PASS | 600 of 600 calls OK with the holder alive (Reading against P25). |
| stat-behind, control | PASS | 20 of 20 G stats OK, at most 0.023 s (arm "stat-behind", below). |
| stat-behind, arm 1 | PASS | 60 of 60 G stats OK, at most 0.022 s; one parked F stat EIO at 30.001 s. |
| stat-behind, arm 3 | PASS | 60 of 60 G stats OK, at most 0.022 s; three parked F stats EIO at 30.000, 59.997 and 89.998 s. |
| kernel arm 1 (two stats of one name, strace) | PASS | The second same-name LOOKUP reached the daemon only after the first reply (matched by reply time, since the caller pid is not in the 32-byte strace buffers). |
| kernel arm 2 (same directory, devel and 1.0) | PASS | Creates, unlink and rename of other names in the dead file's directory wait 20 to 29 s and then succeed; control directory and a third mount are not held. Tables in [K556](../k/K556.md). |
| lock arm (vanished waiter) | NOTRUN here | Its page is on `claude/lock-fence` (51a729a5e7); not run by this page. |
| cell.py (earlier cell) | NOTRUN | No result on this page; see "Scripts on this branch". |
| fence time, heal time | NOTRUN | See "Not measured". |

## Host load (not the product's timing)

fcstor006 was under gate part 6b while these runs went. The gate session's sar reading: load 90 at 11:50, 585 at 12:00,
back to 12-23 from 12:04 (local time). Load can slow a call; it does not change which errno a call returns. The
per-call seconds below are therefore marked "under load". The two killed arms and the control ran in that window.

## Holder row, by second (killed-setattr)

`raft-rights-holder` on members 1, 2 and 3 at each second:

- before the kill: `phase=exclusive owner=A epoch=1 fenced=0 barrier none`
- second 0: `phase=exclusive owner=A`
- seconds 1 to 29: `phase=pausing owner=A epoch=1 fenced=0 barrier uuid=150a1207…` (B's first calls begin the barrier)
- seconds 30 to 119: `phase=recall owner=A epoch=1 fenced=0 barrier none`

The row never returned to `shared` and the owner never changed. The fence did not run within 120 s (`fenced=0`).

Control (alive-setattr): `exclusive` at second 0, `shared owner none` at second 1, and it stayed shared.

## Per-call table (killed-setattr)

All 15 completed calls returned EIO. Each ended 30 s after the one before it, in a chain from second 0 to second 450.
Start is the probe second the call was issued; end = start + seconds taken.

| # | Start (s) | Call | Errno | Seconds taken | End (s) |
|---|-----------|------|-------|---------------|---------|
| 1 | 0 | stat | EIO | 30.00 | 30 |
| 2 | 29 | chmod | EIO | 30.97 | 60 |
| 3 | 59 | chmod | EIO | 30.94 | 90 |
| 4 | 89 | truncate | EIO | 30.90 | 120 |
| 5 | 119 | chmod | EIO | 30.87 | 150 |
| 6 | 81 | chown | EIO | 98.92 | 180 |
| 7 | 112 | chown | EIO | 97.88 | 210 |
| 8 | 87 | truncate | EIO | 152.91 | 240 |
| 9 | 117 | truncate | EIO | 152.88 | 270 |
| 10 | 87 | chown | EIO | 212.92 | 300 |
| 11 | 114 | truncate | EIO | 215.89 | 330 |
| 12 | 58 | stat | EIO | 301.95 | 360 |
| 13 | 102 | chmod | EIO | 287.91 | 390 |
| 14 | 64 | chown | EIO | 355.95 | 420 |
| 15 | 37 | stat | EIO | 412.98 | 450 |

Reading: the ends are 30, 60, …, 450 s. The calls queued behind one another on the same file, each taking its 30 s in
turn, and no call outlived its own 30 s. The 413 s stat (row 15) is the fifteenth in the queue.

Mount B's log for the same run has exactly fifteen `reply-eio` lines, one per 30 s, all of the same form:

```
2026-12-24T16:49:42.069Z reply-eio call=attr-resume ms=30002     (row 1)
...
2026-12-24T16:56:42.091Z reply-eio call=attr-resume ms=30000     (row 15, the stat that took 412.98 s)
```

The lines carry no age and no last-refusal field: the handler is `attr-resume` and the wait is `ms`. Row 15's line is
the 16:56:42 line above. The `create-eio`/`ll_lookup` lines at 16:57:00 come after the arm's teardown and are not
part of the probe.

No later call on the name succeeded in the 120 s probe.

## Per-call table (killed-open)

The arm was stopped at teardown. Of the 720 calls issued, the completed ones were: open EIO 3 (30.98 s max), stat EIO 2
(93.92 s max), truncate EIO 1 (30.89 s). 714 of 720 were still blocked when the 60 s drain ended. Their ENOTCONN and
ECONNABORTED results came after the arm's `done` line, from teardown; they are not measurements.

Holder row at 119 s: `phase=recall owner=A epoch=1 fenced=0 barrier none`.

## Driver and thread count

One thread per call per second, no per-file lock in the driver. Five calls per second in the killed-setattr arm, six in
killed-open, so about 600 to 720 threads over an arm, most blocked at once. This is not bounded and must be fixed before
another arm (one outstanding call per kind, skips counted). The serialisation above is therefore not the driver's
doing: the driver starts every call at its second, and the mount log shows the queue at the attr wait.

## Reading against P25

- The K510 red-first draft (`tests/test_setattr_stale_red.py`, on the two page branches before they landed, not on devel) asserted what the inner `efs_client_rpc_setattr` returns after one send (`STALE` for an exclusive holder and for a pending mirror). That is the layer below the resend loop, not an outcome a caller gets, so the test is dropped; no `STALE` reached a caller in any arm here.

- P25 names `stat()`, `open()` and `unlink()` (EIO after 30 s on every try, until fenced). This arm adds `chmod()`,
  `chown()` and `utimensat()`, and `truncate()` (P39). They fail the same way. Every call here was EIO; none was BUSY,
  STALE or success.
- The setattr-STALE candidate: no STALE reached a SETATTR in any arm. The killed arms refuse at the attr wait before a
  SETATTR is sent (`attr-resume`), and the control gets no refusal. So the candidate is part of P25's state.
- Queueing, corrected (client source, read for this page; no run). The earlier reading (one attr thread runs each
  parked call for its whole 30 s, so they queue) is WRONG. `run_attr_step` (`src/client/efs_fuse/delegation.c:1432`)
  runs one non-waiting step per due request; each call's end is its own: `w.from_ms = p->from` and `until` at 1437–1441.
  The attr thread (`attr_events`, started once at 1821) re-queues a waiting call every 20 ms and holds no 30 s wait.
  So parked calls on different files do not queue behind one another in EFS. The fifteen 30 s waits are sequential
  because each call's LOOKUP is sent only after the previous call's LOOKUP returned EIO: a path-based chmod, chown,
  truncate or stat issues a kernel LOOKUP of the same name first (only lookup and getattr park: ll_run.c 54–62, 103–111).
  The likely serialiser is the kernel's same-name lookup (one lookup of a name at a time), not a client lock. Not
  measured; inference from the 30.0 s spacing of the ends and the 412.98 s stat.
- Setattr-STALE candidate: CLOSED as part of P25. Live holder: 600 of 600 calls OK (alive arm, row shared at
  second 1). Killed holder: no STALE reached a SETATTR; the refusal is at attr-resume. Earlier live-holder runs
  (635 and 982 calls per operation, all rc 0, row shared throughout) are green.

## Not measured

- The fence: none ran in 120 s, so there is no fence time.
- The heal time: the row stayed in RECALL to second 119. The configured session timeout and lease times were not read,
  so there is no expiry to compare with.
- v1.0.0-alpha: not built and not run.
- Bytes after healing or remounting: not read; no heal.
- Mirror-pending: `raft-rights-holder` does not print it.
- Load: the runs were under gate part 6b's load; the seconds are not the product's timing (errnos stand).
- The lock arm (vanished waiter) is on `claude/lock-arm4-vanished` (`0cbbd31dc74e`): the probe got EAGAIN for 300 s and no fence was seen.

## Reproduce

On fcstor003 to fcstor006 only (the script's work directory is fixed at `/tmp/efs/runs/<run>`), not under another gate's load, from the tree at commit `cd37b58e79e2`:

```bash
EFS_STORE_ROOT=/data1/NN/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 \
  ARMS_ONLY=killed-setattr python3 scripts/evidence/setattr-stale/killed_creator.py <run>
```

Raw logs are not committed (see docs rules); the paths above name where they are kept.

## Arm: does a read of another file wait behind a parked read? (measured, fcstor003, devel 177b41f64aed)

Script: `scripts/evidence/setattr-stale/stat_behind_parked.py` (this branch). Run `stat-36d91ad6`, store
`/data1/09/stat-36d91ad6/store`, mounts `/tmp/efs/mounts/stat-36d91ad6`, log `~/orcd/scratch/efs/stat-36d91ad6/cell.log`
(raw log kept off git). Shared `cluster` hold (fcstor003, others on the host: load 0.5 at the start). Three members, three mounts:
C writes G every 0.2 s (holds G's rights); A writes F (64 KiB), keeps it open, and its efs-fuse is SIGKILLed while it
holds F's rights; B does the reads. Bounded driver: one G stat at a time in the main process, once a second; each F
stat is its own short process running one `os.stat`. Attribute and entry timeouts are 0 (`lookup.c` 21–22), so every
B stat reaches the client.

| phase | B's G stats (issued each second) | seconds taken, max / mean | errno | F stats ahead |
|---|---|---|---|---|
| control: nothing parked | 20 | 0.023 / 0.0043 | OK 20 | none |
| arm 1 | 60 | 0.022 / 0.0007 | OK 60 | one F stat: 30.001 s, EIO |
| arm 3 | 60 | 0.022 / 0.0004 | OK 60 | three F stats: 30.000, 59.997, 89.998 s, all EIO |

Result: no G stat waited behind a parked F stat (none over 0.03 s in 140). Reads of another file on the same
mount, in the same directory, do not stand behind a parked read of the dead holder's file. The three F stats
ended 30.0 s apart, one after another: reads of the SAME name serialise (the kernel allows one lookup of a name
at a time), and each waits its own 30 s from its start. This is the measured form of the queue on page 1 above.

Not measured here: whether G's stats needed a recall during the arm (no row was captured per second; the control
shows the same ~ms reads). Creates, unlinks and renames in the same directory as the parked lookup are measured in the
kernel-inference arms below and in [K556](../k/K556.md) (on devel); a second dead file in the same directory is not measured.

## Reconciling the 15 calls (killed3 run, the earlier chain)

Lead's reading: only reads park (GETATTR by inode, LOOKUP by name), and chmod and the other changing calls wait on
their own FUSE worker. The chain holds: a path-based chmod, chown, truncate or stat first makes a kernel LOOKUP of the
name (only a LOOKUP parks: `ll_run.c` 54–62); that LOOKUP waits its 30 s and returns EIO, and the changing call then
ends without a SETATTR. So all 15 calls reached the park through their LOOKUP (the log's 15 `attr-resume` lines are
those LOOKUPs; the calls were stat, chmod, chown, truncate, utimensat by path). The spacing comes from the kernel's
one-lookup-per-name, measured above. The earlier phrase "the attribute threads queue them" is withdrawn (see the
correction above). The per-call line of the killed3 run does not name the LOOKUP separately; this is an
inference from the source and the measured same-name serialisation, not a per-call trace.

## What this changes for P25

The measured effect is "reads of the same name queue, each waiting its own 30 s"; reads of other names in the same
directory do not wait (this arm). The kernel-inference arms found the other direction for namespace calls: a create,
unlink or rename of another name in the dead file's directory, on the same mount, waits and then succeeds. That is
P25's sentence on devel ([P25](../../using/alpha-1.0-posix.md)) and the row [K556](../k/K556.md). The proposed P25
sentence "attribute reads of other files … wait behind it" is still NOT supported by the stat arm, so it is not added.

## Kernel inference: arm 1 (two stats of one name) and arm 2 (same-directory creates)

Script: `scripts/evidence/setattr-stale/kernel_arms.py` (this branch). Devel `a9097736007e` (ancestor of devel), built on
fcstor005 in my own tree. Shared `cluster` hold on fcstor005 (sanitizer holds there; load 19 at the start). Two mounts:
A creates `d/f` (64 KiB), keeps it open and its efs-fuse is SIGKILLed while it holds f's rights; B probes. Attribute and
entry timeouts are 0. Runs `k538arm1-36d91ad6` and `k538arm2-36d91ad6`, stores `/data1/09/k538arm-36d91ad6/`, logs
`~/orcd/scratch/efs/k538-arms-36d91ad6/`.

**Arm 1.** B runs with `--strace` (efs-fuse's own `strace -tt` on the daemon, `main.c` 581–600), so every FUSE request
read from /dev/fuse and every reply written to it is timed. strace attached after the mount, so the device fds are not
in the file; a message is taken as FUSE when its header length equals the syscall's return value. The 32-byte buffers
hold no caller pid, so requests are matched to the two driver processes by time (the two replies that end them).
Times from the first driver issue (the trace runs 1.138 s behind the driver's clock; the match is exact on both ends).

| process | issued | request arrived at the daemon | reply | errno |
|---|---|---|---|---|
| P1 | 0.010 s | LOOKUP of f, 0.010 s | 30.014 s | EIO |
| P2 | 0.011 s | LOOKUP of f, 0.010 s (same moment as P1's) | none in the trace | — |
| P2, second request | (not a new call) | LOOKUP of f, 30.014 s: sent by the kernel after P1's reply | 60.016 s | EIO |

So both LOOKUPs reached the daemon together, and P2's own request was never answered in the trace. The request that
ended P2 arrived only when P1's reply went out, and then waited its own 30 s. Each call's clock started at its own
issue; the second wait started again when the second request was sent, which is the kernel's doing (one lookup of a name
at a time), not a 30 s wait inside the daemon. What the trace does not say: why request 16 got no reply; the kernel
re-sent the lookup, and the first attempt was not answered before the mount closed (about 62 s).

Answer to the peer's question: the driver calls by path (`os.stat`, `os.chmod`, `os.utime`, `os.chown`, `os.truncate` on
the path, `killed_creator.py` lines 77–82), so each of the 15 calls began with a kernel LOOKUP of the name. The log
`reply-eio … call=attr-resume` line does not carry the request's start, so the mount log alone cannot show arrivals;
arm 1 shows the pattern directly. An fstat on an open fd would test the same thing without a LOOKUP, not run here.

**Arm 2.** One stat of `d/f` waits; from 1 s, creates of a new name in `d` (the dead file's directory) and in `e` (control,
same mount), one a second, one outstanding per directory; one unlink of `d/x` at 5 s and one rename of `d/y` at 10 s.

| call | issued | returned | took | errno |
|---|---|---|---|---|
| stat `d/f` | 0 s | 30.015 s | 30.015 s | EIO |
| create in `d`, the first (`new1`) | 1 s | 30.020 s | 29.004 s | OK |
| creates in `d` at 2–30 s | skipped: one create still outstanding (29 seconds) | | | |
| creates in `d` at 31–60 s | 31–60 s | 31.017–60.019 s | 3–6 ms each | OK, 30 of 30 |
| unlink of `d/x` | 5 s | 30.024 s | 25.0 s | OK |
| rename of `d/y` | 10 s | 30.033 s | 20.0 s | OK |
| creates in `e` (control), 1–60 s | 1–60 s | | 4–8 ms each | OK, 60 of 60 |

Result: a create, an unlink and a rename of other names in the dead file's directory wait for the parked lookup and go on
the moment it returns. A directory's lookup and namespace changes are serialised behind the parked LOOKUP of one of its
names; the control directory is not. So the P25 limit covers that directory's namespace calls, not only that file. This
is not attributed to the kernel's directory lock by measurement; the arm shows the wait, the cause is inferred (a parked
lookup holds the parent directory shared, which a create, unlink or rename needs exclusively). Unmeasured: other
directories of the same mount beyond `e`; a second dead file in `d`.

## Corrections carried by this arm

- The attr thread holds no 30 s wait (see the correction above). The chain is the kernel's one-lookup-per-name.
- P25's sentence should name the directory for namespace changes (creates, unlinks, renames) of its names, and the
  file for reads of it. Proposed for fable's decision; the wider "attribute reads of other files" sentence stays out
  (the stat-behind arm above).

## Scripts on this branch

- [`scripts/evidence/setattr-stale/killed_creator.py`](../../../scripts/evidence/setattr-stale/killed_creator.py): the 15 calls and the killed-open arm above.
- [`scripts/evidence/setattr-stale/stat_behind_parked.py`](../../../scripts/evidence/setattr-stale/stat_behind_parked.py): the stat-behind arm above.
- `kernel_arms.py`: on devel (landed with the K556 follow-up, `bd224564225e`), not on this branch; the devel copy has the third mount that the directory arm uses. The kernel-inference arms and the directory arm are on that page's sections above.
- [`scripts/evidence/setattr-stale/cell.py`](../../../scripts/evidence/setattr-stale/cell.py): the earlier cell for chmod, chown, utimensat and truncate beside a writer, and the lock windows. No result of it is on this page; it is kept as the reproduction of the STALE candidate that P25 closed, and its own results are not claimed here.

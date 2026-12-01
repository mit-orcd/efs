# `fsync()` returns `EIO` for under a second after two members return from a kill (Nov 30)

**Verdict: reproduced on devel `ec9a8ef78`; covered by [K36](../k/K036.md) (decisions D42 / F23) and published as POSIX
limit [P15](../../using/alpha-1.0-posix.md). Not K34 or K39.** Facts only; no product change. Asked after the K171
session saw it (2 of 9 on its branch, 1 of 9 on devel `59788ec39`).

## What an application sees

Three members, two killed with `SIGKILL` and started again; all three answer `efs-mgmt raft-status`. On a mount of the
member that stayed up, a **new** file: `open(O_CREAT|O_EXCL)` and `write()` of 1 MiB succeed, `fsync()` returns -1
`EIO`. POSIX with every member running: `fsync()` returns 0. P15 allows it: a member back from an unclean stop proves
nothing until its verified recovery is done, and two members unproven is `EIO`.

On disk: a second mount read every failed file complete before any retry. `fsync()` again on the same descriptor, about
20 s later, returned 0, `close()` followed, and both mounts read the bytes written. No new file read back wrong.

## Results

20 runs per cell, a new cluster each run, members down 10 s (60 s in the two-member `ended` cell, see below). From
t0, the moment all three members answer, one new file every 0.5 s for 20 s (800 files per cell).

| Killed | Mount while they were down | Runs with `EIO` on a new file | Failed files | Last failed call returned, s after t0 (after restart) |
|---|---|---|---|---|
| 2 | idle | 6 of 20 | 12 of 800 | 0.76 (0.76) |
| 2 | `fsync()` of an unsynced file running at the restart | 4 of 20 | 4 of 800 | 0.71 (0.77) |
| 2 | that `fsync()` and `close()` returned before the restart (the sighting's setting) | 4 of 20 | 7 of 800 | 0.88 (0.89) |
| 1 | idle | 0 of 20 | 0 of 800 | none |
| 1 | `fsync()` running at the restart | 0 of 20 | 0 of 800 | none |
| 1 | `fsync()` returned before the restart | 0 of 20 | 0 of 800 | none |

Every failed call was `fsync()` with `EIO`, and every failed call returned before the last restarted member logged
`fence cleared`; none began or returned after it.

### Down marks (the K34 / K39 question)

| Killed, mount | Runs with the returned member(s) marked down at t0 | Marks cleared by, s after t0 | Down marks set after t0 | Member marked down at an unproven new-file stripe |
|---|---|---|---|---|
| 2, idle | 20 of 20 (both) | 0.90 | 0 | 0 of 96 stripes |
| 2, busy | 17 of 20 (both) | 0.82 | 0 | 0 of 32 stripes |
| 2, ended | 20 of 20 (both) | 0.88 | 0 | 0 of 56 stripes |
| 1, idle / busy / ended | 20 / 20 / 20 of 20 | 0.01 | 0 | no unproven stripe |

- Two killed: the mount still holds the marks it set during the outage (also when no application used it). A `PUT`
  that finds one of three members unmarked logs `only 1/3 peers live`, clears the marks and succeeds on the retry. That
  line, seen in the sighting, is not the failure: in all 14 failing runs every down mark had been cleared before the first
  refused COMMIT, and at none of the 184 unproven stripes was a member marked down.

### The one-member control

No call failed. Stripes of new files ended degraded for two separate reasons:

| What happened after t0 | idle | busy | ended |
|---|---|---|---|
| **Stale down mark:** runs where a first `PUT` left the returned member out, within 10 ms of t0 (chunk `PUT`s); stored on two, published degraded (`degraded acknowledgement`) | 10 of 20 (52) | 12 of 20 (76) | 11 of 20 (60) |
| **Recovery fence:** runs where the returned member refused a COMMIT and `fsync()` marked the stripes degraded and returned 0 | 8 of 20 | 15 of 20 | 14 of 20 |
| Runs with both | 0 | 8 | 5 |

In the idle cell, where no run had both, the stripes of the second row had been stored on all three. The stale mark (the
first row here, the re-probe above with two killed) is the only thing seen that touches the K34 / K39 subject, a returned
member still marked down. With one killed it cost one copy of the chunks concerned until rebuild, and no error. The
rebuild was not checked.

## Cause

A restarted member is "recovery uncertain" until verified recovery has finished and refuses COMMIT
(`src/server/store.c:1899`, reply from `handler.c` `EFS_MSG_DATA_COMMIT`). The member answers management requests and
stores fragments meanwhile. The mount does not retry a refusal (`src/client/data_commit.c:321`). With two members
refusing, a stripe has one durable fragment of three:

```
fsync ino=8193 chunk=7 ... fragments=PPD: 1 of 3 durable; need 2 (rc=-1)
```

`P` is stored and not proven. `rc=-1` is `EFS_ERR_IO`, which the client sets from a reply; no reply would be `-6`. All
refused COMMITs of a restarted member after t0 (46 two-member, 37 one-member) were logged before that member's
`fence cleared` line, none after.
With one member refusing, the two others prove the stripe.

### How long the window is

| Cell | `recovery: verified in` ms, median / max | Member restarts that waited once on `ReadIndex not proven yet` |
|---|---|---|
| 2, idle | 915 / 941 | 22 of 40 |
| 2, busy | 279 / 949 | 8 of 40 |
| 2, ended | 387 / 969 | 16 of 40 |
| 1, all three | at most 60 | 0 of 60 |

The wait is `RV_RETRY_MS`, 500 ms (`src/server/recovery.c:74`); in the log of one run the `waiting` line and the next
`group 2 replica applied` line are 500 ms apart. Of the 23 two-member runs whose last fence cleared more than 0.5 s after
t0, 12 had a failed file; of the other 37, 2. In the 11 late-fence runs without one, the first two files' `fsync()`
returned only after the fence had cleared (0.97 to 1.65 s after t0); what they waited for was not examined.

These stores held a handful of fragments. Recovery reads every local fragment whole
([K36 page](../2026-10/k36-verified-recovery-20261024.md)), so on a store with data the window is longer. Measured Dec 1
([stores with data](../2026-12/recovery-window-stores-20261201.md)): about 15 s per GiB stored, and it ends when the
**first** of the two fences clears, not both as this page and its proposed text say.

`raft-status` answering says nothing about the fence. `efs-mgmt sync-status` prints
`recovery uncertain: fenced (COMMIT returns EIO) until verified` (by source, `src/mgmt/efs_mgmt.c`; not run here).

## The file written before the kill (a different rule)

In the `busy` and `ended` cells a file had 4 MiB written and not synced when the members were killed; its `fsync()`
started right after the kill. Its content was not read back.

| Killed, mount | Result (20 of 20 runs each) |
|---|---|
| 2, busy | `fsync()` -1 `EIO` 10.8 to 12.0 s after the kill (after the restart): `a member of another incarnation lost a fragment` (data never proven durable; fail closed, K110 / K125) |
| 2, ended | `fsync()` -1 `EIO` after 30.00 s with both members still down (mount log: `resource busy`, `efs_rc=-13`); `close()` -1 `EIO` |
| 1, busy and ended | `fsync()` returned 0; `close()` (`ended`) returned 0 |

## For the coordinator

Proposed addition to [K36](../k/K036.md): "Nov 30: with two of three members killed and restarted, `fsync()` of a new
file returns `EIO` until both fences clear (14 of 60 runs, 23 of 2400 files, last such call 0.88 s after all members
answered, none after the fence); data stored on all three, a retry returned 0. Behaviour of D42, published as P15
([facts](../2026-11/two-members-restart-fsync-eio-20261130.md))."

Not decided here: whether `fsync()` should wait for a refusing member that is recovering instead of failing, and whether
the 500 ms retry pause is acceptable (it is most of the window on these stores).

## Setup

- Source `ec9a8ef78` (5106 files checked by blob hash); `make -j20 all`, 10 warnings. Product `efsd`
  `99b4575dc1d667f70fd12952bef82cf74e01378362d3215dbdf6991c593dc9b2`, `efs-mgmt`
  `2a082271ebbe13c1795dea3eb577bb5e383c321f4bf424949b7ed55fbcbeca6f`.
- All runs used a **traced** `efs-fuse` (`trace.py`, log lines only; 0 new warnings)
  `fc5f0136e4b81f9d1b27e428fe7107731ca0be1eea4d29e1e9c7f12e9a36efe2`; the untraced one
  (`709b4bf0205702a64e0a68f3c54fc5c25ff33caf275fad0f6cb370499f4ec07d`) was not used. The sighting, with the same two
  log lines, was on untraced builds.
- `fcstor010`: 24 cores, Linux `5.14.0-687.39.1.el9_8`, XFS, Python 3.9.25. Three members and two mounts on one host,
  loopback TCP, ports 19400-19499, one root per member, `--quota 1G --writers 2`, product defaults otherwise.
- The two-member and one-member series ran at the same time on that host.

## Reproduce

Needs Linux with FUSE and a built tree. `trace.py` edits a **copy**.

```
cp -a <built tree> <traced copy>
python3 scripts/evidence/two-restart/trace.py <traced copy>
make -C <traced copy> efs-fuse
EFS_EVIDENCE_PORTS=19400-19449 python3 scripts/evidence/two-restart/restart.py <traced copy> <out>/two-idle two idle 20
python3 scripts/evidence/two-restart/summarize.py <out>/two-idle
```

The other cells: `two|one` and `idle|busy|ended`. A run takes under a minute (two-member `ended` about 75 s) and deletes
its stores (`EFS_RUN_RM`).

## Not run

Untraced series; RDMA; separate hosts; six or more members; a store with data; members stopped in order; the mount on a
killed member; other load on the host.

## Evidence

Mac `~/efs-artifacts/two-restart-20261130/`: result files, series logs, mount and member logs of all runs, the traced
sources; `SHA256SUMS`
`d3e649143f878168e5eeebd532c68ae547b0b764da8b6577c0830be771e47e6c`.

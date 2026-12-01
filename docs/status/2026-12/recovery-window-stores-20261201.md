# Two members back from a kill: `fsync()` fails for the whole recovery, about 15 s per GiB stored (Dec 1)

**Verdict: on devel `448c7ee80` the `EIO` window of [P15](../../using/alpha-1.0-posix.md) grows linearly with what a
member stores: 15 s at 1.06 GiB, 69 s at 4.66 GiB, 278 s at 18.7 GiB (medians of 20 runs), 869 and 879 s at 58.4 GiB per member (2 runs).** "Seconds"
holds only for nearly empty stores. Same behaviour as the [Nov 30 facts](../2026-11/two-members-restart-fsync-eio-20261130.md)
([K36](../k/K036.md), D42), no new defect. Facts only; no product change.

## What an application sees

Three members, two killed with `SIGKILL` and started again; all three answer `efs-mgmt raft-status`. On a mount of the
member that stayed up, a **new** file: `open(O_CREAT|O_EXCL)` and `write()` of 128 KiB succeed, `fsync()` returns -1
`EIO` at once (longest single call in any run 0.48 s). POSIX with every member running: `fsync()` returns 0.

This lasts until the **first** of the two members finishes its verified recovery. In all 62 two-member runs every file
whose `open()` started before the first `fence cleared` line failed, no failed call returned after it, and **35 files in
13 runs started between the two fences succeeded** (1 at 4.66 GiB in 1 run, 26 at 18.7 GiB in 10, 8 at 58.4 GiB in 2).
The 1.06 GiB series cannot tell the two fences apart: they were at most 0.15 s apart, against a 0.5 s file interval.
The Nov 30 page and K36 say "until both fences clear"; that is wrong. With one member killed, no call failed.

On disk: a second mount read every failed file complete before any retry; `fsync()` again on the same descriptor, after
both fences had cleared, returned 0, `close()` followed, and the bytes read back equal.

## Window against stored data

Seconds, min / median / max, from the moment all three members answer. One cluster per size, filled once; a new file
every 0.5 s. "Stored" is what one member's fragment files occupy on disk.

| Stored per member | Fragment files | Runs with `EIO`, two killed | Failed new files | Last failed `fsync()` returned | First fence cleared | Second fence cleared |
|---|---|---|---|---|---|---|
| 1.06 GiB | 16,404 | 20 of 20 | 620 of 860 | 15.00 / 15.01 / 15.01 | 15.07 / 15.11 / 15.22 | 15.09 / 15.18 / 15.33 |
| 4.66 GiB | 71,788 | 20 of 20 | 2,781 of 3,020 | 69.00 / 69.00 / 69.51 | 69.01 / 69.24 / 69.93 | 69.12 / 69.31 / 70.12 |
| 18.7 GiB | 288,102 | 20 of 20 | 11,140 of 11,393 | 277.0 / 278.0 / 280.5 | 277.5 / 278.1 / 280.7 | 277.6 / 278.5 / 281.7 |
| 58.4 GiB | 899,986 | 2 of 2 | 3,496 of 3,528 | 868.5, 878.5 | 868.6, 879.0 | 871.2, 880.5 |

- "Last failed" moves in steps of the 0.5 s file interval; the first fence is the real end of the window.
- The restart itself is outside the window: from starting the daemons to "all three answer" took 0.07 s, 0.57 s,
  2.1 s and 4.2 to 4.7 s (medians; both values for the largest).
- Every failed call was `fsync()` with `EIO`.

### One member killed (control)

| Stored per member | Runs | Failed new files | Fence cleared, s after "all answer" |
|---|---|---|---|
| 1.06 GiB | 2 | 0 of 84 | 14.93, 14.94 |
| 4.66 GiB | 2 | 0 of 300 | 68.92, 69.07 |
| 18.7 GiB | 2 | 0 of 1,132 | 277.49, 276.83 |
| 58.4 GiB | NOTRUN | | |

### Growth

| Stored per member | Recovery of one member, median | Per fragment file | Per GiB on disk | Fragment pass + metadata pass |
|---|---|---|---|---|
| 1.06 GiB | 15.2 s | 0.92 ms | 14.2 s | 7.2 + 7.9 s |
| 4.66 GiB | 69.3 s | 0.97 ms | 14.9 s | 34.6 + 34.7 s |
| 18.7 GiB | 278 s | 0.97 ms | 14.9 s | 139 + 139 s |
| 58.4 GiB | 879 s | 0.98 ms | 15.1 s | 442 + 438 s |

- Every fragment file occupied exactly 68 KiB (large files only), so bytes and file count grew together: **these runs
  cannot say whether the time follows bytes or files.** Small-file and segment stores were not measured.
- At this rate the window passes 5 s at about 0.35 GiB per member and 30 s (the wait set as the bar for an
  `fsync()` that waits) at about 2 GiB. Computed; no run at those sizes. D64's text does not say how a refusal from a recovering member counts toward
  its no-progress budget; that code was not examined.
- The metadata pass and the fragment pass each read every fragment whole with `O_DIRECT` and hash it
  (`server_recovery_prove_file`, `src/server/store.c:2461`, reached from the directory walk and from `rv_have`,
  `src/server/recovery.c:512`), one after the other on the one recovery thread (`rv_main`). No product change was tried.
- One member recovering alone took as long as two at once (medians within 1.4%). All three stores shared one RAID1 pair
  of SATA SSDs, so this says nothing about separate disks.
- From 4.66 GiB up each member holds 9.5 to 9.9% more fragment files than the filled data needs at 2+1 (0.1% at
  1.06 GiB). Recovery checked all of them, and its metadata pass checked as many references as files (within 0.3%)
  with 0 missing. Why was not examined; the stores are deleted.

## The stripe a returned member was left out of: is it rebuilt without a client call?

**Yes in 20 of 20 runs on nearly empty stores; no finding.** A new cluster per run, one member killed and restarted
with nothing using the mount, four new 1 MiB files from "all answer", then no file call. `efs-mgmt status` was polled
for `Degraded chunks`; then the other non-mount member was killed and a new mount read the four files, which needs the
returned member's fragments.

| Runs | How chunks became degraded | Highest count seen (min / median / max) | Back to 0, s after "all answer" | `rebuilt/retired/failures` | Read with the other member down |
|---|---|---|---|---|---|
| 10 | a `PUT` left the returned member out (as on a stale down mark, Nov 30) | 1 / 1 / 8 | 0.41 / 1.43 / 2.03 | 1/0/0 or 8/0/0 | equal |
| 5 | `fsync()` marked them (recovery fence); no `PUT` left it out | 8 / 8 / 8 | 1.42 / 1.83 / 1.83 | 8/0/0 | equal |
| 5 | never degraded | 0 | | 0/0/0 | equal |

No call failed. In these runs recovery took 9 to 49 ms and the fence cleared within 0.02 s of "all answer". **On stores
with data the degraded count was not measured**: the series above removed each run's files and waited for 0 without
recording when it got there.

## Proposed text (the coordinator edits P15 and K36)

P15, replacing "which on a small store takes seconds":

> Recovery reads every fragment the member stores twice, one at a time: about 15 s per GiB stored (about 1 ms per 68 KiB
> fragment file; measured 15 s at 1.06 GiB, 69 s at 4.66 GiB, 278 s at 18.7 GiB (medians of 20 runs) and 869 and 879 s
> at 58.4 GiB per member (2 runs); one host, SATA SSDs). With two of a stripe's members back from such a stop, `fsync` of new data returns `EIO` until
> the first of them is done.

K36, addition, which also corrects "until both members have finished":

> Dec 1, stores with data (`448c7ee80`): the two-member `EIO` window is the recovery time of the faster member and grows
> linearly, median 15 / 69 / 278 s (20 runs each) and 869 / 879 s (2 runs) at 1.06 / 4.66 / 18.7 / 58.4 GiB per member.
> It ends when the first of the two fences clears, not the second. Data stored, a retry returned 0; with one member
> killed 0 failed calls ([facts](../2026-12/recovery-window-stores-20261201.md)).

## Setup

- Source `448c7ee80` (5,153 files checked by blob hash against it); `make -j20 all`, 10 warnings. Product binaries, no
  fault hooks, no added log lines: `efsd` `9dbe91d469c84245c1d76b161eeb87fc9608d746745cdd7e1d0774d7d5e52a62`, `efs-fuse`
  `2181af67665d612f7fde283a0cbc085f3746bf3240df251f6f53f64d3309fdd9`, `efs-mgmt`
  `4a8f49fda6c772bb37599fec1d974f7484d0495de5986bcaf30724d79673a34b`. Private copy of the shared libfuse.
- `fcstor010`: 24 cores, 250 GB RAM, Linux `5.14.0-687.39.1.el9_8`, Python 3.9.25. Three members and the mounts on one
  host, loopback TCP, ports 19400-19499, one root per member, all on one XFS file system on md RAID1 of two SATA SSDs
  (`MR000480GXBGH`). `--writers 2`; `--quota` 10G, 16G, 40G, 108G (rebuild check 1G); otherwise defaults.
- Fill: twice the size per member of random bytes in files of up to 1 GiB, 8 writers; 11.8, 63, 263 and 885 s.
- Members down 10 s. A recovery after `SIGKILL`: the host was not rebooted, so directory and inode caches were warm;
  fragment reads bypass the page cache.

## Reproduce

Script: `scripts/evidence/two-restart/window.py` (beside `restart.py`, which it imports). Needs Linux with FUSE, a built tree and, for the largest size, about 200 GB free under `TMPDIR`.

```
cd scripts/evidence/two-restart
export EFS_EVIDENCE_PORTS=19400-19499
python3 window.py rebuild <built tree> <out>/rb 20
python3 window.py data <built tree> <out>/d1 1 20 2
python3 window.py data <built tree> <out>/d4 4 20 2
python3 window.py data <built tree> <out>/d16 16 20 2
ulimit -n 16384   # every failed file keeps its descriptor for the retry
python3 window.py data <built tree> <out>/d50 50 2 0
python3 window.py report <out>/rb <out>/d1 <out>/d4 <out>/d16 <out>/d50
```

The four sizes took 12 minutes, 33 minutes, 1 h 54 min and 46 minutes here, the rebuild check 8 minutes. Stores are
deleted at the end of each series (`EFS_RUN_RM`). A run counts as completed only when every restarted member cleared its
fence, no chunk stayed degraded and all members were voters again.

## Not run

One-member control at 58.4 GiB; more than 2 two-member runs there; small files and segments; separate hosts or separate
disks; NVMe; RDMA; six or more members; a reboot or power loss before recovery; other load; foreground traffic beyond one
small file every 0.5 s.

## Evidence

Mac `~/efs-artifacts/recovery-window-20261201/`: `ev.tar.gz` (result files, series and daemon logs, scripts, build log;
`old/` holds partial series on `c67bbb36c` and aborted attempts, not used here) and `report.txt`, made from the
archive by the committed `window.py` (its first-fence lines were added after the runs; the script as run,
`5abe3cfedc9f1abf8b051ee7df154725accdd803cc3d67bb316021f3189b0c9b`, is in the archive), hashes in `SHA256SUMS`
`133bd16a499e04a73d9aa2b3bc4a40c42ea28897c2af9bc75370b60a9fff2a36`. All 20 rebuild runs and 68 series runs of the tables completed; 0 NOTRUN among them.

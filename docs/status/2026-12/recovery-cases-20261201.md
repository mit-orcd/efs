# Restart with data on the stores: an orderly restart shows no `fsync()` window; after a kill it ends when two members of a stripe are verified (Dec 1)

**Verdict (devel `676afdb54`, three members, about 5 GiB stored per member; facts only, no product change):**

1. **Two or three members stopped with `SIGTERM` and restarted: no recovery ran and no `fsync()` failed.** 80 of 80
   runs, 200 stops, all exit status 0. 60 more runs under write load ran no recovery and failed no `fsync()`: with one
   member stopped no call failed; with two or three stopped some `write()` calls in flight returned `EIO` or a short
   count. With all three stopped while a small file was being created every 0.5 s, one `open()` in each of 20 runs
   returned `EIO`. A member stopped while it is still recovering exits with status 4 and recovers again.
2. **All three killed with `SIGKILL`: `fsync()` of a new file returns `EIO` until the SECOND member is verified**
   (median 81 s), 20 of 20 runs. The first fence does not end it.
3. **Fragment size: the window follows both the number of fragment files and the bytes.** The product cannot make
   larger fragments (every one is 68 KiB); a measurement build with 1 MiB chunks took 45.8 s for 5.44 GiB where the
   product took 69.3 s for 4.66 GiB.
4. **One member killed: no call failed; new stripes stay degraded for the whole recovery and are then rebuilt with no
   file call** (2 GiB written during recovery: all proven again 161 s after the members answered, median of 5 runs).

[K36](../k/K036.md), D42; extends the [two-member figures](recovery-window-stores-20261201.md).

Words used: *t0* is the moment all three members answer `efs-mgmt raft-status` after the restart. A member's *fence*
clears when its verified recovery is done. Seconds are min / median / max over the runs.

## 1. Orderly stop and restart

Members get `SIGTERM` one after another, each after the previous one exited (2 then 3; for all three 3, 2, 1; the mount
is on member 1), stay down 10 s and are started. *Idle*: a new 128 KiB file (`open`, `write`, `fsync`, `close`) every
0.5 s from t0. *Writing*: the same series from 3 s before the first stop.

| Stopped | Load | Runs | Files begun from t0: failed | First good `close()` returned | Longest call | Members that ran a recovery |
|---|---|---|---|---|---|---|
| 2 | idle | 20 of 20 | 0 of 840 | 0.03 / 0.04 / 0.05 | 0.05 | 0 of 40 |
| 2 | writing | 20 of 20 | 0 of 820 | 0.41 / 0.53 / 0.99 | 11.29 | 0 of 40 |
| 3 | idle | 20 of 20 | 0 of 840 | 0.65 / 1.11 / 1.96 | 1.96 | 0 of 60 |
| 3 | writing | 20 of 20 | 0 of 824 | 0.75 / 0.86 / 1.89 | 11.93 | 0 of 60 |

- Every stop: exit status 0, `shutdown: outcome=orderly rc=0 put_sync=done`, every store recorded clean, 0.11 to
  0.41 s. Restart to t0: 0.26 to 0.49 s.
- No file whose calls all returned success read back different.
- Calls caught by the outage blocked and then succeeded (two stopped: 560 files begun before t0, 0 failed).
- **All three stopped, one `open()` failed in every run** (20 of 20; 20 of 564 files begun before t0):
  `open(O_CREAT|O_EXCL)`, issued 0.5 s after the first `SIGTERM` and 0.04 to 0.34 s before the last member exited,
  returned -1 `EIO` after 9.55 s (in every run), with all three still down, 0.5 to 0.8 s before the restart began. The
  name was not created (`ENOENT` afterwards). The next file's `open()` waited across the same restart and succeeded. The mount log (run 1)
  has `create-eio stage=lookup-no-parent-row parent=1 name=s00007 efs_rc=-6`: the parent lookup found no member
  reachable (`src/client/efs_fuse/lookup.c:345`). A local file system has no such failure; all members down is outside
  the one-member-down promise, and [K156](../k/K156.md) covers a healthy cluster only. Not traced further.

### A stop while the member is still recovering is not orderly

One member killed, restarted, and sent `SIGTERM` 10 s into its recovery's fragment pass, 3 of 3 runs: it exits in 0.16
to 0.21 s with **status 4** (`shutdown: outcome=barrier-failed rc=4`, `put_sync=failed`), logs `stopped UNCLEAN
(recovery not verified)`, and the next start **runs the whole recovery again** (67.1 / 67.7 / 68.3 s). This is the
documented behaviour ([guide](../../using/alpha-1.0-guide.md)). An orderly restart therefore shows no window only on
members that finished any earlier recovery.

### Stops under write load

Eight processes on the same mount write 256 MiB files in 4 MiB `write()` calls, `fsync()`, `close()` and remove them,
from 5 s before the first stop until the run ends (1.6 to 3.8 GiB written per run); the small-file series starts at t0 as
in *idle*. Every failed and every short call is recorded with its times.

| Stopped | Runs | Members that ran a recovery | Small files begun from t0: failed | Load calls begun from t0: failed or short | Load calls begun before t0 |
|---|---|---|---|---|---|
| 1 | 20 of 20 | 0 of 20 | 0 of 840 | 0 | none failed or short |
| 2 | 20 of 20 | 0 of 40 | 0 of 840 | 0 | `write()`: 1 `EIO`, 23 short; no `open`, `fsync` or `close` failed |
| 3 | 20 of 20 | 0 of 60 | 0 of 840 | 0 | `write()`: 6 `EIO`, 25 short; `open()`: 1 `EIO`; no `fsync` or `close` failed |

The last column's `fsync` and `close` results cover the calls that were made: a file whose `write()` returned `EIO` was
closed without an `fsync()`.

- All stops exit 0 under this load too (0.16 to 2.07 s).
- **A `write()` caught by the loss of two or three members can return -1 `EIO` or a short count** (7 `EIO` and 48 short
  counts, 1,048,528 to 4,194,256 of 4,194,304 bytes; 13 of 20 runs with three stopped, 12 of 20 with two). Every one
  was begun before t0 (from 2 s before to 0.2 s after the first `SIGTERM`) and returned 0.3 to 16 s after that signal:
  some while members were stopping or down, 16 only after the members answered again, up to 1.9 s past t0. None returned before the
  second member had been signalled, which came about 0.2 s after the first. After a short count the next `write()` calls and the file's `fsync()` succeeded. The contents of these files
  were not read back.
- Cause line: each of the 55 failed or short calls, and no other, has one client log line within 2 ms of its return,
  `write-admission-fail entry=write_buf stage=buffer rc=-5` (`fuse_write_admission_error`,
  `src/client/efs_fuse/write.c`), with the write's own deadline still 13 to 30 s ahead: not a deadline expiry. The
  short counts are the same refusal reaching a later piece of a 4 MiB `write()` (by the sizes; not traced). Searched:
  [K170](../k/K170.md), [K172](../k/K172.md) and [K176](../k/K176.md) (members running, a passed deadline or a full
  store), [K171](../k/K171.md) (`close`), [K205](../k/K205.md) (one member stopped, after 30 s) and
  [K219](../k/K219.md) (appends, no member down) describe other conditions; none matches.
  [D64](../decisions.md) lets a write fail while more members are down than the promise covers; the 16 that returned
  after the members answered had begun during that time. Cause inside the admission not traced.
- An earlier pass of both cells (10 runs each, errors counted without call or time) also ran no recovery and failed no
  small file from t0; its writers counted 10 `EIO`.
- **One member stopped under the same load (the control, inside the one-member-down promise): no failed or short call**
  in 20 of 20 runs.

## 2. All three members killed

`SIGKILL` all three, 10 s, start all three; a new file every 0.05 s from t0 until 5 s after the last fence. 4.62 GiB
stored per member (71,240 fragment files), 20 of 20 runs, all 60 recoveries ran.

| Fence | Cleared, s after t0 |
|---|---|
| first | 80.57 / 80.87 / 81.83 |
| second | 80.64 / 80.93 / 81.99 |
| third | 80.73 / 81.20 / 82.09 |

- 34,593 files begun from t0, 32,404 failed, every one at `fsync()` with `EIO`. Last failed call returned at 80.61 /
  80.91 / 81.95 s; longest single call 1.46 s.
- **No `fsync()` returned 0 before the second fence in any run, and none begun after the second fence failed.** In 15
  of 20 runs `fsync()` calls begun after the first fence still failed (44 calls). The third member is not needed: in 16
  of 20 runs 88 `fsync()` returned 0 before the third fence.
- On disk: all 32,404 failed files returned 0 from a second `fsync()` on the same descriptor at the end of the run and
  read back equal on another mount.
- 81 s here against 69 s with two killed at 4.66 GiB is not a comparison: three recoveries shared one disk pair, and
  this series wrote ten times as many files while they ran.

## 3. Bytes or files

The question was the same stored bytes in large fragments. **The product has no such state**: the chunk is 128 KiB
(`include/efs/common.h:29`, no setting), so a 1 MiB or 1 GiB file consists of the same 69,632-byte fragment files
([architecture](../../how-it-works/architecture.md)). The second row is a **measurement build** with 1 MiB chunks (the
default define changed, one client `_Static_assert` removed); it shows how recovery scales, not how the alpha behaves.
Two members killed, 20 of 20 runs each:

| Build | Fragment file | Files per member | Stored per member | One member's recovery, median | Fragment pass + metadata pass | Last `fsync()` `EIO`, median |
|---|---|---|---|---|---|---|
| product (`448c7ee80`, [earlier page](recovery-window-stores-20261201.md)) | 69,632 B | 71,788 | 4.66 GiB | 69.3 s | 34.6 + 34.7 | 69.0 s |
| 1 MiB chunks (`676afdb54`) | 528,384 B | 11,054 | 5.44 GiB | 45.8 s | 22.8 + 22.9 | 45.5 s |

- Per stored GiB: 14.9 s against 8.4 s. Two points solved for two terms: **about 0.48 ms per fragment file plus 6.9 s
  per 10^9 bytes** (both passes together). At 68 KiB the two halves are equal; at 516 KiB the file term is 12%.
- One independent check of that split: the 1 MiB build at 1.02 GiB (2,065 files) gives 8.6 s predicted, 8.5 s measured
  (one run). The product's other sizes (15.2, 278, 869 and 879 s against 15.8, 278 and 869 predicted) have one fragment
  size, so they confirm linear growth, not the split.
- The product row is from the earlier head with two members recovering. With the same-head one-member point of section
  4 instead (68.5 s, 71,224 files) the terms come out 0.48 ms and 6.9 s again.
- So larger fragments alone would not go below about 7.4 s per stored GiB on these disks.
- The 1 MiB store holds 11,054 files where the fill needs 8,192 at 2+1 (35% more; product 9.5%), so equal data meant
  more bytes on disk. Why was not examined.
- Packed small-file segments can have smaller fragments; not measured.

## 4. One member killed

`SIGKILL` member 2 or 3 in turn, 10 s, start. 4.66 GiB stored per member.

| Written from t0 | Runs | Failed calls | Recovery | Highest degraded count | `Degraded chunks` back to 0: after the fence | after t0 |
|---|---|---|---|---|---|---|
| a 128 KiB file every 0.5 s until fence + 5 s | 20 of 20 | 0 (2,971 files) | 68.1 / 68.5 / 69.2 | 137 / 137 / 139 | 0.9 / 2.0 / 2.4 | 69.4 / 70.4 / 71.4 |
| one 2 GiB file (16,384 stripes), done at 16 s, then no file call | 5 of 5 | 0 | 86.5 / 91.2 / 92.9 | 16,384 | 69.1 / 69.4 / 80.1 | 155.7 / 160.8 / 171.8 |

- Every `fsync()` during the recovery returned 0 on the two other fragments: the stripe is marked degraded and **stays
  so until after the fence**; the count never fell before it.
- All marked stripes were rebuilt (rebuilt = marked, 0 retired, 0 failures). In the 2 GiB runs nothing but `efs-mgmt
  status` polls ran after 16 s, so the rebuild needed no file call. Rate there: 205 to 237 stripes per second.
- Then the other non-mount member was killed (5 runs of each row): all 744 small files and all five 2 GiB files read
  back equal, which needs the returned member's fragments.
- A `PUT` that left the returned member out was rare (at most 1 per run in the first row, 0 in the second): **almost
  every rebuilt stripe already had its fragment on that member.** The rebuild reads the two other fragments,
  reconstructs and sends it again without asking whether the target has it (`dg_one`, `src/server/raft_host.c:12986`).
- Writing during the recovery lengthened it (68.5 s to 91 s median, one disk pair). In 3 of the 5 runs the walk also
  verified the 16,384 fragments just written (88,350 checked against 71,966).
- Until a mark clears, the product counts two proven fragments for the stripe. A second member failure in that interval
  was not tested.

## Why two passes (by reading, nothing run; line numbers here and in section 4 are those of `676afdb54`)

Pass 1 (`rv_fragments`, `src/server/recovery.c:335`; the directory walk passes no expected digest,
`src/server/store.c:2627`) reads every fragment file on every root and drops one whose record does not name the object
its file name names, or whose payload does not hash to the record's digest (`server_recovery_prove_file`,
`store.c:2461`). It proves that each file **present** is self-consistent. It cannot see a missing file, or a
self-consistent file that is not the published object. Pass 2 walks what metadata publishes with a fragment on this
member (`recovery.c:891`), which is trustworthy only after the Raft phase (`recovery.c:886`), and asks for presence and
for the record digest to equal the published checksum (`rv_have`, `recovery.c:512`; compare at `store.c:2498`); what
fails is dropped and marked for rebuild (`rv_chunk_ref`, `recovery.c:529`). It asks by calling the same function, which
**reads and hashes the whole payload again**. I found nothing that second payload read establishes beyond those two
checks: the 4 KiB record at the end of the file, or the digests seen in pass 1, would answer both for a file that has
not changed since. Neither the [protocol text](../../how-it-works/protocols/data.md#verified-recovery-k36) nor the
[design page](../2026-10/k36-verified-recovery-20261024.md) gives a reason for the repeat. Packed segments are read a
second time the same way (`server_segment_recovery_check`, `src/server/segment_store.c:626`). A change would have to
account for files rewritten between the passes.

## Is a stripe written after the restart refused only because of the member-wide fence? (by reading)

Yes. A `COMMIT` request is empty (`src/server/handler.c:977`). The member runs the durability barrier on every root and
only then answers `EIO` if a root is still "recovery uncertain" (`put_sync_commit_root`, `store.c:1899`): the new
fragment is already covered by the barrier when the refusal is sent. The client proves a fragment acknowledged in the
member's current boot by sequence and the reply's boot verifier alone (`src/client/data_commit.c:599-601`); only a
fragment acknowledged by an earlier boot needs the barrier history (`data_commit.c:603`), which an uncertain root
withholds (`store.c:2106`). So the new stripe's proof needs nothing from the old state. Lifting the one condition is
not enough, though: with an OK reply and no history the client declares an earlier boot's fragment lost, not pending
(`data_commit.c:607`), so the reply would need a third answer; and the rebuild's fence probe (empty `COMMIT`,
`raft_host.c:12929`, and `server_put_sync_settled` at `raft_host.c:12874` and `:12964`) and the segment audit
(`segment_store.c:460`) rely on the member-wide state. A recovery that ends `FAILED` keeps the store fenced. Not tried.

## Proposed text (the coordinator edits P15 and K36)

P15, replacing "with two of a stripe's members back from such a stop, `fsync` of new data returns `EIO` until the first
of them is done":

> `fsync` of new data returns `EIO` until two of the stripe's three members are done: with two members back from such a
> stop until the first is done, with all three until the second (81 s median at 4.62 GiB per member). A member stopped
> in an orderly way (exit status 0) runs no recovery when it starts again.

K36, addition:

> Dec 1 (`676afdb54`): members stopped with `SIGTERM` and restarted ran no recovery and failed no `fsync()` (one, two
> or three of them, 140 of 140 runs; a member stopped while still recovering exits 4 and recovers again, 3 of 3). All three killed: `EIO` until the second fence, median 81 s at 4.62 GiB per member (20
> runs). One killed: 0 failed calls; stripes written during the recovery stay degraded until after it and are rebuilt
> without a client call (2 GiB: 161 s after the restart, 5 runs). A 1 MiB-chunk measurement build gives about 0.48 ms
> per fragment file plus 6.9 s per GB ([facts](../2026-12/recovery-cases-20261201.md)).

## Setup

- Product build: devel `676afdb54` plus this branch's scripts (5,201 files checked against `52d93400d`), `make -j20
  all`, 9 warnings; no fault hooks, no added log lines. `efsd`
  `e3fba17b6fe9c3ad834c2e35b3aeeb0e25132cd9341ab3958b63668f77c1e582`, `efs-fuse`
  `af1d95766c3776063014e39090f834e99ad83ee00a8c3addd22724c637eaf99a`, `efs-mgmt`
  `932341393e0289a5db6f146e5d0ecc684e18217ca21d16a150d4348fab29cbaa`. `recovery.c`, `store.c`, `data_commit.c` and
  `segment_store.c` equal `448c7ee80`.
- Measurement build (1 MiB chunks): the same tree after the two edits of `cases.py chunk`. `efsd`
  `973daa79ef0a24e69c4bd771008bffe8ecc377a17ff611f5639d9e50dfaab0bf`, `efs-fuse`
  `efd510b3448d32374c693d75c116aeabe4c5f1940cf787f714a033c48917f3d7`, `efs-mgmt`
  `c458026a9c0d10d723c65696a13cbf5571409807f122192ddf9505c2545bf493`; diff in the archive.
- `fcstor010`: 24 cores, 250 GB RAM, Linux `5.14.0-687.39.1.el9_8`, Python 3.9.25. Three members and the mounts on one
  host, loopback TCP, ports 19400-19499, direct I/O default, one root per member, all on one XFS file system on md
  RAID1 of two SATA SSDs. Quota 16G per member (load cells 40G). Private copy of the shared libfuse.
- Fill: 8 GiB of random bytes in files of up to 1 GiB, 8 writers. One cluster per cell; runs one after another.
- Kills without a reboot: directory and inode caches were warm; fragment reads bypass the page cache.

## Reproduce

`scripts/evidence/two-restart/cases.py` (imports `window.py` and `restart.py` beside it). Linux with FUSE, a built
tree, about 50 GB free under `TMPDIR`.

```
cd scripts/evidence/two-restart
export EFS_EVIDENCE_PORTS=19400-19499
ulimit -n 16384
for c in stop2-idle stop2-busy stop3-idle stop3-busy; do python3 cases.py run <tree> <out>/$c 4 $c 20; done
EFS_EVERY=0.05 python3 cases.py run <tree> <out>/kill3-idle 4 kill3-idle 20
EFS_VERIFY=5 python3 cases.py run <tree> <out>/one 4 one 20
EFS_VERIFY=5 EFS_BULK_GIB=2 python3 cases.py run <tree> <out>/bulk 4 bulk 5
python3 cases.py run <tree> <out>/stop-recovering 4 stop-recovering 3
for c in stop3-load stop2-load; do python3 cases.py run <tree> <out>/$c 4 $c 10; done
python3 cases.py report <out>/*
cp -a <tree> <tree1m> && python3 cases.py chunk <tree1m> 1048576 && make -C <tree1m> clean && make -C <tree1m> -j20 all
python3 window.py data <tree1m> <out>/kill2-1m 4 20 0 && python3 window.py report <out>/kill2-1m
```

## Not run

Segments and small files; six or more members; separate hosts or disks; NVMe; RDMA; a reboot or power loss; a stop that
ends forced (exit status 3), or with status 4 for another reason than a running recovery; an orderly stop beside a frozen member ([K223](../k/K223.md)); outages longer than
10 s; a one-member orderly stop of the mount's own member (1) or of member 3 (only member 2 was stopped, and which
member led was not recorded); a second failure while stripes are degraded; the 1 MiB measurement build beyond what `window.py data` reads back.

## Evidence

Mac `~/efs-artifacts/recovery-cases-20261201/`, hashes in `SHA256SUMS`
`2c57e779427e7c2bc937ea7caf1a7f8a6dba765d93cc7083b51868e80a838a5a`: `ev-main.tar.gz` (the cells of sections 2 to 4 and
the idle and writing stop cells: result files, series and daemon logs, scripts, both build logs, the 1 MiB diff, binary
hashes, 1 GiB smoke runs), `ev-extra.tar.gz` (stop during recovery and the load cells, the first load pass as `*-v1`)
and `report.txt` (`cases.py report` and `window.py report` over all of them). Scripts as run: the idle, writing,
three-killed, one-member and 2 GiB cells with `cases.py` at `c5d88008d`
(`4d94d6ddc1f29afce19cd0958f5b2350e13d41867ea1d3ad0431d1fec1231dff`); stop during recovery and the first load pass at
`f9217cb212473fbefcca4492caf9392bf0490da4ef48009fd41c5f4ff6bafbc0`; the 2 and 3 member load cells at
`c28bb3ad28d8737051ac3e340bb8c7b0c8f25b9f5e8a2bf902cbd391ad850969`; the one-member load cell at
`5a29427a2c37a87d47be61cd0fc2d6006aa08fc05ed79c6be516f2bed6ac7ee0`. The report was made with the last of these (the
first load pass with its own). Every run of every cell above completed: 0 NOTRUN.

# A member stopped by force (exit status 3): is the next start unclean? (Dec 1)

Rows: [K36](../k/K036.md), [K223](../k/K223.md). Release gate: NOTRUN (facts only, no product change). **Verdict: it
depends on how far the stop got. Forced after the PUT-sync barrier (phase `raft-host`): the next start runs no
recovery and no file call failed (5 of 5 runs, 10 forced stops). Forced before it (phase `packer`): both members ran
recovery and `fsync()` of new files returned `EIO` until the first recovery was done, about 70 s (3 of 3 runs). No
forced stop appeared without a test hook: beside a frozen member, the one natural trigger seen so far (K223), the
fault-hook daemon with no hook set ended 132 of 132 stops with exit status 0 in 5.2 to 5.6 s. The unhooked product
binary `efsd` was not run in that case. The forced stops here come from test hooks, so they are test-daemon and
measurement-build results. Only the two-member idle case was run.**

## In operator terms

`SIGTERM` to a storage daemon. If a thread does not finish, the daemon exits with status 3 after 50 s without tearing
down. Whether the next start is "unclean" (verified recovery, and with two such members `fsync()` of new files returns
`EIO` until recovery of one is done) is decided by one word of its last log line:
`shutdown: outcome=forced rc=3 phase=... put_sync=done|not_reached`.

| The stop's last line says | Next start | New files on a mount, two members stopped this way |
|---|---|---|
| `put_sync=done` | clean: `stopped clean` was written before the stop hung; no recovery | every call succeeded |
| `put_sync=not_reached` | `recovery uncertain (unclean stop ...)`, recovery runs | `fsync()` `EIO` until the first recovery is done |

## Result

Three members, about 4.7 GiB stored per member (4.99 and 5.04 x 10^9 bytes). One run: `SIGTERM` member 2,
wait for its exit, then member 3; 10 s; start both; a new 128 KiB file every 0.5 s from the moment all three answer (`t0`) on the mount of member 1
(`cases.py`, cell `stop2-idle`).

| Park | Runs | Forced stops: exit, time | Recoveries at the next start | New files from `t0`: failed | Fence cleared after `t0` |
|---|---|---|---|---|---|
| `raft-host` (after the barrier) | 5 | 10: status 3, 50.02 s | 0 of 10 | 0 of 210 | none |
| `packer` (before it) | 3 | 6: status 3, 50.02 s | 6 of 6, verified in 69.8 to 70.7 s, nothing dropped or missing | 422 of 459, all `fsync()` `EIO`, in 3 of 3 runs; the retried `fsync()` at the end returned 0 and the bytes were equal, 422 of 422 | first 69.8 / 69.9 / 70.6 s; the last failed call returned at 69.5 / 69.5 / 70.5 s (min / median / max) |
| none, one member frozen with `SIGSTOP` (K109 driver) | 112 + 20 | 0 forced: status 0, 5.2 to 5.6 s | not examined | not examined | |

For comparison, two members killed with `SIGKILL` at 4.66 GiB per member: `fsync()` `EIO` for a median 69 s
([earlier page](recovery-window-stores-20261201.md)).

## By reading, not measured

- The record that makes a root clean is written by the PUT-sync stop (`server_put_sync_stop`, `src/server/store.c`),
  stop phase 6 of 11 in `src/server/efsd.c`; the next start recovers only when that record is not clean
  (`server_recovery_start`). So a forced stop in `recorders`, `handler-drain`, `rejoin`, `recovery`, `packer`,
  `writer-pool` or `put-sync` leaves the root unclean, and one in `reclaim`, `usage-flush`, `raft-host`, `peer-pool`
  or `storage-roots` leaves it clean. Only `packer` and `raft-host` were run.
- A forced stop in `reclaim` or `usage-flush` would leave `reclaim_journal` or `usage_flush` not `done` on a root the
  next start treats as clean. What that costs was not examined.

## Proposed text (the coordinator owns the guide)

`docs/using/alpha-1.0-guide.md`, the table row "A daemon crashes, is killed or stops forced (rc 3)" is wider than the
behaviour. Proposed first cell:

> A daemon crashes, is killed, or stops forced (rc 3) before its PUT-sync barrier (`put_sync=not_reached` or `stuck` on
> its `shutdown: outcome=forced` line)

and one sentence after the stop section's exit statuses: "A forced stop whose line says `put_sync=done` left the roots
clean: the next start runs no recovery."

## Method

`fcstor010` as on the [K224 page](k224-witness-20261201.md) (24 cores, one pair of SATA SSDs, loopback TCP, ports
19400-19499, private libfuse), tree of `77a5d1ad8` (product sources equal devel `a502ddd8b`) with `cases.py` of this
commit, `make -j20 all` and `make -j20 tests/faults/efsd`.

- `packer`: `tests/faults/efsd` (devel's fault-hook build) copied over `efsd`, `EFS_FAULT_SHUTDOWN_PARK=packer` on
  every daemon: the packer thread never ends once the stop begins. sha256
  `3be12863729a821165a5a93dc798261775ab1346f72daa3bf1cc56a52e291be2`.
- `raft-host`: the same after `cases.py park <copy>` (one line: the same hook before the first step of `sd_raft`),
  sha256 `19be89a5a22b45fca45226481c4ed5833a519b64ad35188f8720c3994092fefa`. The Raft host keeps running until the
  deadline, where K223's real case was stuck part-way through joining it.
- Frozen member: `scripts/evidence/rejoin-wait/k109-rep.sh` (private namespaces, `tests/faults/efsd` with no stop hook
  set, the same file as the `packer` daemon): first `5 4` (20 stops; the script loads the shared libfuse of the home
  directory, whatever was exported), then `14 8` (112 stops, K223's series size) from a copy whose one
  `export EFS_FUSE_PREFIX` line names the private libfuse.
- Other binaries (sha256): `packer` tree `efs-fuse` `c403091d58e6b01b5d69b066845cb1ba3fd19ba7b50faa6380a1d60d6aa703b0`,
  `efs-mgmt` `3642135b1835bba0f3ee7a7d68d1e0697a38a11563b6f10d14e9fd49e54c2a85`; `raft-host` tree `efs-fuse`
  `a7888e4cccab299284ca160dbf86faff9810e4287a8713f32b1c8e2ed707bd6f`, `efs-mgmt`
  `d4f7e735ba170ddc13bd3133816bb698c46130a0cacf94abfa84d109cdbc9b57`.
- The 50 s deadline is the product's; it was not shortened.

```
export EFS_EVIDENCE_PORTS=19400-19499        # EFS_RUN_RM names the delete command
ulimit -n 16384
C=scripts/evidence/two-restart/cases.py
cp -a <tree> <park> && python3 $C park <park> && make -C <park> -j20 all tests/faults/efsd && cp <park>/tests/faults/efsd <park>/efsd
EFS_FORCE_PARK=raft-host python3 $C run <park> <out>/raft-host 4 stop2-idle 5
make -C <tree> -j20 all tests/faults/efsd && cp <tree>/tests/faults/efsd <tree>/efsd
EFS_FORCE_PARK=packer python3 $C run <tree> <out>/packer 4 stop2-idle 3
python3 $C report <out>/raft-host <out>/packer
O=<dir> bash scripts/evidence/rejoin-wait/k109-rep.sh 14 8 <tree>
```

Clean up: the drivers stop their processes and delete their stores; remove the copies and outputs.

## Limits

- Few runs; one host; files already stored before the stops were not read back.
- No forced stop was produced by a stalled disk or any other natural cause. Other natural triggers may exist.
- Forced stops of one member or three, under write load, in other phases, and over RDMA: NOTRUN.

## Evidence

Outside Git, Mac `~/efs-artifacts/forced-stop-20261201/`: `ev-forced.tar.gz` (results, report, all logs, the 20 frozen
member runs, the added line, both fault daemons, build logs, scripts as run), `ev-frozen112.tar.gz` (the 112 stops),
`SHA256SUMS` `cf6bc634079f928c64007ee980591df074cc414728eeacc02ac3de69d869d8ea`.

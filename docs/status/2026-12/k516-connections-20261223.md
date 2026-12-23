# K516: a member reaches 4,096 connections with 12 mounts, December 23

**Verdict: cause of the pile found; no fix.** When a member stores a mount's fragments more slowly than the mount sends
them, the mount drops the connection 2 s after the other two members answered and dials a new one, while the member keeps
the old one, with its thread, until that PUT's turn comes. Nothing bounds the number of those.

## Cause

1. **Member, the queue.** `server_put_upload` takes the mount's stripe mutex in `server_put_stream_begin`
   (`src/server/put_fence.c`, `put_session_mu`, 64 stripes by session uuid) and releases it in `server_put_session_end`
   after `efs_store_put`. It is there so that a session or stream seal waits for a PUT in flight. It also lets only one
   PUT of a session store at a time.
2. **Mount, the dial.** After two acknowledgements the third reply is awaited for 2 s at most (`src/client/write.c`, the
   drain after quorum); then `efs_client_conn_drop` closes the connection (and the idle ones to that member) and the
   chunk is recorded degraded. The next PUT dials.
3. **Member, the old connection.** Its thread is blocked on the mutex, so it does not see that the mount closed. Nothing
   counts it against the mount. It stores the fragment when its turn comes and replies to a closed peer.

The mount's own bound holds: at most 64 established sockets per mount to the member, 768 for 12 mounts.

## Figures

Tree: devel `090704361` plus `scripts/evidence/k516/diag_tree.py`, test build. Three members on fcstor008 (24 CPUs, the
default 8 writer threads), 12 mounts on node9900, 4 drives a member, 8 files of 8 MiB per mount with `dd conv=fsync`.
"Slow": 200 ms before each write job of drive 0, member 2 only. One run a row. Sockets: the highest 2 s sample of member 2
from the mount host, all states but TIME-WAIT.

| Run | Transport | Sockets (highest CLOSE-WAIT) | 4,096 reached | PUT on member 2: stream begin avg / max; store avg / max | Two-of-three acknowledgements | `fsync()` errors |
|---|---|---|---|---|---|---|
| slow (`slowr2`, two `eu-stack` walks in it) | RDMA | 3,054 (2,624) | yes | 16.5 / 41.2 s; 77 / 614 ms | 5,654 | 0 |
| slow (`slowt2`, meant as TCP, ran RDMA) | RDMA | 3,797 (3,033) | yes | 18.1 / 52.8 s; 70 / 601 ms | 5,797 | 0 |
| slow (`slowt3`) | TCP | 3,557 (3,078) | yes | 15.9 / 41.0 s; 58 / 401 ms | 5,788 | 0 |
| not slowed (`fastr2`) | RDMA | 753 (0) | no | no PUT over 1 s; all PUTs p50 5 ms | 0 | 0 |

- CLOSE-WAIT is first sampled about when the first PUT over 1 s ends (`slowr2`: 18:44:34 and 18:44:33); the cap follows 15 s
  later in each slow run (18:44:48, 18:46:33, 18:50:09).
- Where the time goes: a store on drive 0 averages 207 to 226 ms and on the other drives 7 to 27 ms. All 8 writer threads
  were in the hook's sleep in both stack dumps. Eight writers at 200 ms on one job in four give about 160 PUTs/s, which is
  about what member 2 did (7,838 in 42 s). So in this cell the writer pool and the slow drive set the rate; the mutex is
  where the backlog waits, without a bound. The rate does not tell whether the mutex limits a healthy member.
- Stacks of member 2 (slow, RDMA): 1,931 of 2,189 and 4,306 of 4,653 threads in `pthread_mutex_lock` under
  `server_put_stream_begin`. `eu-stack` walks the threads one at a time, so the dump is not one instant and does not show
  how many stores ran at once.
- Kept logs of an earlier run of this shape (`k505cn2one-4-base-1`): 613 of 736 connections closed by one mount carried
  one message, got no answer and lived 2.00 s; 7,163 of 7,534 closed by member 2 carried one request and one reply,
  found the peer gone, and lived 18 s at the median. Member 2 opened connections as fast as the mounts dialled
  (about 400/s) and closed about 140/s.
- The 2 s wait after two acknowledgements is a candidate for the deadline [K393](../k/K393.md) asks for (two of three on a
  healthy cluster); not shown.
- The K505 page on the EIO (`claude/fix-k505`, `k505-fsync-eio-20261223.md`) puts the 96-mount failures to K387. Those
  runs also have one-message drops and thousands of degraded acknowledgements; which of the two filled the members is not
  separated.

## Does it fall back, and is anyone refused

One more run (same tree and shape, members on fcstor009, mounts on node9901; mounts and members left up after the writes;
sockets sampled each second):

- The count falls by itself. Highest 3,869 from the mounts (member log: `live_conns=4096` at 19:06:14); 1,725 CLOSE-WAIT
  when the last write ended (19:06:40), 0 at 19:06:56, 16 s later. All sockets from the mounts were 768 or fewer from
  19:06:47, 7 s after the writes, the drive still slow.
- **A new dial was refused while the member was at the cap, fast, not made to wait.** Probe 8's mount, started in the
  window where the cap refused connections (19:06:14.508 to 15.522), logged `node 10.1.223.63:19661 did not answer the
  protocol 26 declaration (older daemon or down)` 4 ms after starting to dial, mounted without it, and its write was
  recorded on two copies (`why=no-spare`). The message names the wrong cause. `efs-mgmt status` returned 1 in 12 ms at
  19:06:15.087, in the same window.
- The other 12 probe mounts did not log that. All 13 mounted within 0.5 s and their 64 KiB write and `fsync()` returned
  0 (47 ms to 4.0 s): a mount or write that succeeds does not show that member 2 was reached.
- A member's own new dial during the cap was not exercised. Rebuild uploads to member 2 failed 34 times with rc -13,
  19:06:26 to 19:06:49, after the window.

Drops against the cap, from the three slow runs' mount logs: 8,571 RDMA connections closed, 6,958 of them with one
message sent and no reply (`slowr2`); 8,934 and 7,262 (`slowt2`). The TCP run has no such counters. That is over 4,096
places in about 45 s of writes.

## Second run: drive normal again

Same setup; the drive was set back to normal 5 s after the last write (writes end 19:19:33.8, normal 19:19:38.6).

- Member 2's sockets from the mounts: highest 3,748; back to 768 or fewer at 19:19:39, 5 s after the writes.
- Degraded chunks: 62 at 19:19:00, 5,612 when the writes ended, 0 at 19:19:55, 17 s after the drive was normal.
  `rebuilt=5822`, `failures=42` (41 rc -13, 1 rc -6). Each member then held 6,155 chunk-size fragment files.
- `efs-mgmt status` returned 1 on all 7 samples from 19:19:10 to 19:19:40. At the cap member 2 also handed its
  leadership of group 2 to member 3 (`accept-starved: leadership handed to member 3`), which the first run did not log.
- No probe mount's dial was refused in this run.

The status lines, word for word (first run; neither names a member):

```
Degraded chunks: 5486 (group 0: 2747, group 2: 2739); rebuilt=293 retired=0 failures=24
Protection: DEGRADED: 5486 chunks and 0 packed segments on two of three fragments, no fault tolerance until rebuilt (W154/K37 rebuild when the missing node is up)
```

In the first run status returned 1 four times during the load and listed member 2 as `DOWN` while it ran. In the second
run it still returned 1 at 19:19:40, 26 s after the last cap window (13.410 to 14.454), so status failing follows the
slow answer, not only the cap.

One rebuild upload failed with rc -6 (no connection, or send or receive failed) at 19:19:11.179, inside the first cap
window (10.863 to 11.909). It may be a member's own dial refused at the cap; the log does not say whether it dialled.

By source, today's close after 2000 ms is also followed by one resend of the third fragment on a new connection
(`write.c` 5875-5885, 6197-6201).

## Seen on the way

All 8 writer threads of member 2 slept on the one slow drive, so its other three drives got nothing meanwhile. No work
on it here. The form of a fix is in [form B](k516-k393-fix-forms-20261223.md).

## Trial: no second send (not taken)

Branch `claude/k516-no-resend` (3eefad6e96, on `9f247620a9`): after two acknowledgements a third member that is only slow
is not sent its fragment again. Its two units fail on the base and pass with it. Members on fcstor009, 12 mounts on
node9901, RDMA, drive 0 of member 2 slowed by 200 ms throughout, 8 files of 8 MiB a mount, fresh cluster each round.

| Round (in order) | Peak sockets from mounts | Cap hit (member log) | Sends per chunk to member 2 | Writes | Degraded 0 after writes |
|---|---|---|---|---|---|
| base b3 | 3,867 | not read | 1.86 | 41 s | not within 300 s |
| fixed n1 | 3,630 | 0 | 1.00 | 23 s | 160 s |
| base b4 | 3,571 | 2 | 1.81 | 41 s | 295 s |
| fixed n2 | 3,584 | 0 | 1.00 | 25 s | 160 s |
| base b5 | 3,837 | 1 | 1.85 | 39 s | 286 s |
| fixed n3 | 3,625 | 0 | 1.00 | 23 s | 157 s |
| fixed, 32 MiB files (L1) | 3,851 | 3 | 1.00 | 63 s | not within 660 s |

**Verdict: no.** The peak does not clearly drop, and with four times the data the fixed build reaches the 4,096 limit
(peak is a 1 s sample, so it can miss the limit). Each chunk still leaves one abandoned upload at the member, and they
arrive faster than it stores them. "Cap hit" counts `accept-starved: set` lines. No round had a `write()` or `fsync()`
error, and every file read back equal from another mount. Longest flush: base 38 to 40 s, fixed 23 s, 51 s in L1.

Scripts: `scripts/evidence/k516/noresend-members.sh`, `scripts/evidence/k516/noresend-run.sh`,
`scripts/evidence/k516/noresend-sum.py`, `scripts/evidence/k516/diag_sends.py` (client send count, never committed to
src) with `diag_tree.py`. L1 changes the source file in `noresend-run.sh` to 32 MiB. Kept: node9901
`/data1/efs/runs/k516a-*`, fcstor009 `/tmp/efs/logs/k505c/k516a-*`, trees and samples in
`~/orcd/scratch/efs/9f247620a-k516a`.

## Red check

`scripts/evidence/k516/check_sockets.py SAMPLES MOUNT_HOST_IP 12 FROM TO` fails above 64 sockets a mount. On the kept
samples it is red for the three slow runs and green for `fastr2`. It needs `diag_tree.py`: devel has no hook that delays
a PUT (only BUSY, stop-after-store and a lost reply).

## Reproduce

```sh
git archive 090704361 | tar -x -C TREE && python3 scripts/evidence/k516/diag_tree.py TREE   # build efsd on the member's CPU
bash scripts/evidence/k516/sample-member.sh OUT          # member host
bash scripts/evidence/k516/sample-mount.sh OUT           # mount host
```

The driver as it ran is `scripts/evidence/k516/drive.sh` (the K505 count script with the member started with
`K516_SLOW_US`, and `EFS_TRANSPORT` overridable): `K516_SLOW_US` comes from `K516` for member 2 only.

```sh
K516=200000 bash drive.sh serve CTL                       # member host; add EFS_TRANSPORT=tcp for TCP
NM=12 NW=8 MIB=8 bash drive.sh client CTL OUT 4 1 base=TREE    # mount host; same EFS_TRANSPORT
python3 check_sockets.py OUT_OF_sample-member 172.16.99.0 12   # the check
```

Its read-count step fails on this tree (devel has no counters), so the script ends with a FAILED line. Kept: fcstor008
`/tmp/efs/logs/k505c/k505c{slowr2,fastr2,slowt2,slowt3}-4-base-1`, node9900 `/data1/efs/runs/k516-*`, the tree, samples
and stacks in `~/orcd/scratch/efs/090704361582-k516`.

The drain and probe run: `scripts/evidence/k516/members.sh` (member host, address 10.1.223.63 written in),
`scripts/evidence/k516/drain-probe.sh` (mount host), `scripts/evidence/k516/sample-d.sh`, tree built with
`diag_tree.py`; both `$R` paths are `~/orcd/scratch/efs/090704361582-k516`, `tree2` being `tree` with the member binary
rebuilt. The normal-again run used
`scripts/evidence/k516/members-normal.sh` and `scripts/evidence/k516/drain-normal.sh` (switch file `$R/normal-e`); kept:
node9901 `/data1/efs/runs/k516e`, fcstor009 `/tmp/efs/logs/k505c/k516e` and `member2-e.samples`. Kept: node9901 `/data1/efs/runs/k516d`,
fcstor009 `/tmp/efs/logs/k505c/k516d` and `member2-d.samples` in that scratch directory.

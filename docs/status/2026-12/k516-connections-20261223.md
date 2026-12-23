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
  when the last write ended (19:06:40), 0 at 19:06:56, 16 s later.
- A new mount was not refused: 13 probe mounts during the load each mounted in 0.1 s (the first 0.5 s), their first
  64 KiB write and `fsync()` took 47 ms to 4.0 s. One probe every 2.5 s; the member stayed near 4,096 for about 6 s.
- `efs-mgmt status` showed member 2 `DOWN` once while it was running (see the K505 page on `claude/fix-k505`).
- Members 1 and 3 kept their established connections. Their rebuild uploads to member 2 failed 34 times with rc -13 and
  were retried. A new dial from a member during the cap was not exercised.

The form of a fix is in [the two forms](k516-k393-fix-forms-20261223.md).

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

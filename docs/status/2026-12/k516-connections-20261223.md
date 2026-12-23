# K516: a member reaches 4,096 connections with 12 mounts, December 23

**Verdict: cause found by source and one diagnostic run; no fix, no red unit yet.** A member stores one data fragment at a
time for each mount. When that is slower than the mount's writes, the mount drops the connection 2 s after the other two
members answered and dials a new one, while the member keeps the old one, with its thread, waiting for its turn.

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

Tree: devel `090704361` plus `scripts/evidence/k516/diag_tree.py`, test build. Three members on fcstor008 (24 CPUs), 12
mounts on node9900, 4 drives a member, 8 files of 8 MiB per mount with `dd conv=fsync`. "Slow": 200 ms before each write
job of drive 0, member 2 only. One run a row.

| Run | Transport | Member 2 sockets from the mounts, peak | 4,096 reached | PUT on member 2: stream begin avg / max; store avg / max | Two-of-three acknowledgements | `fsync()` errors |
|---|---|---|---|---|---|---|
| slow (`slowr2`) | RDMA | 768 open + 2,599 CLOSE-WAIT | yes | 16.5 / 41.2 s; 77 / 614 ms | 5,654 | 0 |
| slow (`slowt2`, meant as TCP, ran RDMA) | RDMA | not tabulated | yes | 18.1 / 52.8 s; 70 / 601 ms | 5,797 | 0 |
| slow (`slowt3`) | TCP | 768 open + 2,793 CLOSE-WAIT | yes | 15.9 / 41.0 s; 58 / 401 ms | 5,788 | 0 |
| not slowed (`fastr2`) | RDMA | 753 open, no pile | no | no PUT over 1 s; all PUTs p50 5 ms | 0 | 0 |

- Stacks of member 2 (slow, RDMA): 1,931 of 2,189 and 4,306 of 4,653 threads in `pthread_mutex_lock` under
  `server_put_stream_begin`. `eu-stack` walks the threads one at a time, so the dump is not one instant and does not show
  how many stores ran at once.
- One store at a time per mount fits the rate: 12 mounts at about 70 ms a store is about 170 PUTs/s; member 2 did 7,838
  in about 42 s.
- Kept logs of an earlier run of this shape (`k505cn2one-4-base-1`): 613 of 736 connections closed by one mount carried
  one message, got no answer and lived 2.00 s; 7,163 of 7,534 closed by member 2 carried one request and one reply,
  found the peer gone, and lived 18 s at the median. Member 2 opened connections as fast as the mounts dialled
  (about 400/s) and closed about 140/s.
- Not only a slow drive: the trigger is a member that stores a mount's fragments more slowly than the mount sends them,
  by more than 2 s. A healthy member also stores one fragment at a time per mount; whether that limits healthy throughput
  was not measured. [K393](../k/K393.md) (two of three on a healthy cluster) may share this; not shown.
- The K505 page on the EIO (`claude/fix-k505`, `k505-fsync-eio-20261223.md`) puts the 96-mount failures to K387. Those runs also have one-message
  drops and thousands of degraded acknowledgements; which of the two filled the members is not separated.

## Smallest rule (proposed, not built)

At most the pool's size per mount and member: the mount keeps the connection of an abandoned PUT in its pool slot until
the reply or the close arrives, and does not dial past the pool; with no free slot the chunk is recorded on two members
without a dial. Separate from the bound: the stripe mutex could be a read/write lock (PUTs shared, seals exclusive) so
that one mount's PUTs store side by side. Neither was tried.

Red cell: the slow row above with the check "established plus CLOSE-WAIT from one mount at most 64" (red: about 3,500
from 12 mounts).

## Reproduce

```sh
git archive 090704361 | tar -x -C TREE && python3 scripts/evidence/k516/diag_tree.py TREE   # build efsd on the member's CPU
bash scripts/evidence/k516/sample-member.sh OUT          # member host
bash scripts/evidence/k516/sample-mount.sh OUT           # mount host
```

The driver is `scripts/evidence/k505/count.sh` (branch `claude/fix-k505`) with the member started as
`K516_SLOW_US=200000` for member 2 only, `NM=12 NW=8 MIB=8`, one arm, one round; for TCP its line
`export EFS_TRANSPORT=rdma` must be changed. Its read-count step fails on this tree (devel has no counters). Kept: fcstor008
`/tmp/efs/logs/k505c/k505c{slowr2,fastr2,slowt2,slowt3}-4-base-1`, node9900 `/data1/efs/runs/k516-*`, the tree, samples
and stacks in `~/orcd/scratch/efs/090704361582-k516`.

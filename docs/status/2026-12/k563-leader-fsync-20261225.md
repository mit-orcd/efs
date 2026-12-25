# K563: a leader's KV cursor can outlive its own log at a power cut

Verdict: **FAIL** (red) at `8bf5a1cf3fb3` and `d6c2a095ec2a`. No fix yet. Linked: K563.

## Effect

Power is cut while a leader has applied an entry that both followers committed before the leader's own log fsync finished. At the next start `attach_replica` finds the applied index above the log's end, and `efsd` exits:

```
raft-host: attach failed rc=-7
raft-host: start failed
```

The whole `efsd` stops, both groups with it.

## Why (by source, `8bf5a1cf3fb3`)

- `try_commit` leaves the leader's own vote out above `durable_idx`; two followers are a majority (`raft.c`, the `ae_capped` tests).
- `apply_committed` holds back only during a follower's receive batch (`recv_replies`), not for the leader's unsynced tail.
- The pump holds the KV WAL fsync over its applies and ends with `host_kv_dispatch`, whose worker calls `efs_kv_lsm_sync_prefix`, or with `efs_kv_lsm_sync_release`. Neither waits for the Raft log: that fsync is owed by the proposing thread (`efs_raft_disk_sync_release_wait`, outside `h->mu`). `host_durable_synced` only reads the watermark, for commit.
- Followers: `recv_batch_finish` persists, then acks, then applies.

## The red (run, fcstor012, three real `efsd` on loopback, no mount)

`red.py` holds member 1's `raft.log` fdatasync (member 1 leads both groups), sends one create, waits for `applied` to move, kills member 1, and puts `raft.log`, the KV WAL and `applied.N` back to their content at their last completed fdatasync (`durable_shim.c`). The create's client is not answered. The entries applied under the hold are not identified.

| Commit | Start from the synced content | Start from the files as written (control) |
|---|---|---|
| `8bf5a1cf3fb3`, probe build | exit 1, rc=-7; loaded applied=21, log ends at 19 (rerun: 23 and 22) | runs |
| `8bf5a1cf3fb3` | exit 1, rc=-7 | runs |
| `d6c2a095ec2a` | exit 1, rc=-7 (no probe line: same check by source) | runs |

## How often (run, probe build, `8bf5a1cf3fb3`, one run)

`load.py`, 32 clients of `efs-mgmt raft-create`, 60 s, 56,953 creates, one leader on member 1 and one on member 2, stores on local NVMe (xfs). A thread compares the published durable cursor with the last index the log fsync covers, about every 250 us. The published cursor trails the KV fsync, so these are lower bounds.

| Leader | Share of samples above | Share of KV syncs above | Most entries ahead |
|---|---|---|---|
| member 1 | 2,809 / 245,207 (1.1%) | 345 / 24,193 (1.4%) | 6 |
| member 2 | 1,427 / 240,970 (0.6%) | 157 / 24,049 (0.7%) | 3 |

Followers: 0 samples above on all three members.

Not measured: FUSE report traffic (nested log holds, where the leader's fsync is owed by another caller), RDMA, slower disks, and how often both leaders are above at the same instant.

## What is lost

By source, no committed row: each entry applied ahead was fsynced by both followers before their acks. A three-member cluster has two groups, so at most two members are leaders and can refuse at one cut. Two refusals leave no quorum in either group. Neither commit has `--rebuild-kv`, and a rebuild needs a leader's image, which needs two members up. I know no supported way back. One refusal leaves the other two serving (by source).

## A fix, in two sentences

A leader must not apply past its own fsynced log (cap apply at `durable_idx`), so neither the KV cursor nor `applied.N` can pass it. For a store already in this state, the start should clamp to the log end and let the KV cursor suppress the re-applied entries, instead of refusing; that second part is unchecked.

## Reproduce

From a built tree at either commit (`make tests/faults/efsd efs-mgmt`), with `EFS_STORE_ROOT` and `TMPDIR` under the host's data volume:

```bash
cc -shared -fPIC -O2 -pthread -o durable_shim.so scripts/evidence/k563_fsync/durable_shim.c -ldl
```

```bash
EFS_EVIDENCE_PORTS=19100-19199 EFS_EVIDENCE_REUSE=1 python3 scripts/evidence/k563_fsync/red.py . durable_shim.so
```

Probe build (a copy of the tree at `8bf5a1cf3fb3`): `python3 scripts/evidence/k563_fsync/probe.py COPY`, build it, then `python3 scripts/evidence/k563_fsync/load.py . COPY/tests/faults/efsd 60 32`. The daemons are stopped by the scripts; the run's stores and logs stay under the run directory.

Raw output, kept while this is open: fcstor012 `/data1/01/k485-halt/k563fs`.

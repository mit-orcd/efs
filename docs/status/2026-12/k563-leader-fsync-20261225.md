# K563: a leader's KV cursor can outlive its own log at a power cut

Verdict: **FAIL** (red) at `8bf5a1cf3fb3` and `d6c2a095ec2a`. No fix yet. Linked: K563.

## Effect

Power is cut while a leader has applied an entry that both followers committed before the leader's own log fsync finished. At the next start `attach_replica` finds the applied index above the log's end, and `efsd` exits:

```
raft-host: attach failed rc=-7
raft-host: start failed
```

The whole `efsd` stops, both groups with it (`efsd.c` 2015; run at both commits).

## Why (by source, `8bf5a1cf3fb3`)

- `try_commit` leaves the leader's own vote out above `durable_idx`; two followers are a majority (`raft.c` 1320 and 1363).
- `apply_committed` holds back only during a follower's receive batch (`recv_replies`, `raft.c` 640-644), not for the leader's unsynced tail.
- The pump holds the KV WAL fsync over its applies and ends with `host_kv_dispatch`, whose worker calls `efs_kv_lsm_sync_prefix`, or with `efs_kv_lsm_sync_release` (`raft_host.c` 10601, 10722-10726, 10119). Neither waits for the Raft log: that fsync is owed by the proposing thread (`efs_raft_disk_sync_release_wait`, outside `h->mu`, `raft_host.c` 7231; the fdatasync is `raft_log.c` 208). `host_durable_synced` (10663) only reads the watermark, for commit.
- Followers: `recv_batch_finish` persists, then acks, then applies.

## The red (run, fcstor012, three real `efsd` on loopback, no mount)

`red.py` holds member 1's `raft.log` fdatasync (member 1 leads both groups), sends one `raft-create`, waits for `applied` to move, kills member 1, and puts `raft.log`, the KV WAL and `applied.N` back to their content at their last completed fdatasync (`durable_shim.c`). The create's client is not answered. The create itself is never proposed: the two records past the synced log in one dumped run (`records.py`) are the client's session entry (command 9, the create's first step) and an internal pack-index entry (command 78). Followers had applied both at the kill. Transport tcp, `tests/faults/efsd`, quota 256M per member.

| Commit | Start from the synced content | Start from the files as written |
|---|---|---|
| `8bf5a1cf3fb3`, probe build | exit 1, rc=-7; loaded applied / log end 21/19, 23/22, 21/20 (three runs) | runs |
| `8bf5a1cf3fb3` | exit 1, rc=-7 | runs |
| `d6c2a095ec2a` | exit 1, rc=-7 | runs |
| `d6c2a095ec2a`, start line added | exit 1, rc=-7; 21/19 | runs |

Shim control (`NOHOLD=1`, `8bf5a1cf3fb3` probe build, one run): no fsync held, same kill and restore from the shim's copies; the member starts, loaded applied = log end in both groups.

## How often (run, probe build, `8bf5a1cf3fb3`, one run)

`load.py`, 32 clients of `efs-mgmt raft-create`, 60 s, 56,953 creates, one leader on member 1 and one on member 2, stores on local NVMe (xfs). A thread compares the published durable cursor with the last index the log fsync covers, about every 250 us. Both the published cursor and the log's synced mark trail their fsyncs, so the shares are approximate. Being above is what a power cut needs, not what makes it certain (a real cut may keep unsynced bytes), so these are not refusal rates.

| Leader | Share of samples above | Share of KV syncs above | Most entries ahead |
|---|---|---|---|
| member 1 | 2,809 / 245,207 (1.1%) | 345 / 24,193 (1.4%) | 6 |
| member 2 | 1,427 / 240,970 (0.6%) | 157 / 24,049 (0.7%) | 3 |

Followers: 0 samples above on all three members.

Not measured: an idle cluster, FUSE report traffic (nested log holds, where the leader's fsync is owed by another caller), RDMA, slower disks, and how often both leaders are above at the same instant.

## What is lost

One leader, one power cut: that member cannot start; the other two keep quorum (not run). A three-member cluster has two groups, so at most two members are leaders and can refuse at one cut, and two refusals leave no quorum in either group. By source no committed row is lost: each entry applied ahead was fsynced by both followers before their acks. Neither commit has `--rebuild-kv` (grep), and where it exists it needs a leader's image, which needs two members up. No manual recovery was tried.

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

`red.py` exits 0 while the defect is present; a fix turns that round. `python3 scripts/evidence/k563_fsync/records.py SYNCED WRITTEN` lists the records past the synced log (`raft.log.synced` and `n1.written/mdraft/log/raft.log` in the run's work directory).

Probe build (a copy of the tree at `8bf5a1cf3fb3`): `python3 scripts/evidence/k563_fsync/probe.py COPY`, build it, then `python3 scripts/evidence/k563_fsync/load.py . COPY/tests/faults/efsd 60 32`. The daemons are stopped by the scripts; the run's stores and logs stay under the run directory.

Raw output, kept while this is open: fcstor012 `/data1/01/k485-halt/k563fs`.

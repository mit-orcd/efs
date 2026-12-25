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

## How many members one power cut can catch: one of three; two is possible from four members on

By source, not run. Three members, both groups on voters `0x7`. This corrects an earlier version of this page and the report that two leaders could refuse at one cut.

Suppose A, leading group 0, has applied `e` past its synced log, and B, leading group 2, has applied `f` past its own, at the same instant. Each member has one `raft.log` for both groups, written at append (`raft_log.c` 280), and an fsync makes a prefix of it durable. `e` committed without A's own vote, so B had synced it; likewise A had synced `f`. So A wrote `f` before `e`, and B wrote `e` before `f`. A leader writes before its followers do: A wrote `e` before B did, B wrote `f` before A did. That is a cycle. The premises: one file descriptor for both groups (`raft_disk_internal.h`, `struct efs_raft_disk`), followers fsync before they ack (`raft.c` 342 and 2962, `raft_log.c` 326-339), a rotation fsyncs before its rename (seen by grep, `rotate_run` not read end to end), and a drive that keeps what it said it synced.

A second cut cannot add a second member while the first is down: the remaining leader needs its own vote for a majority, and that vote counts only up to its synced log (`raft.c` 1363).

So on three members one member refuses, the other two keep a majority (not run as a test of its own; they served through the recovery runs below), and every file stays available. The next member failure stops the cluster.

**Four or more members** (`efs_md_group_voters`, `raft.h` 73): group 0 has members 1-3 and group 2 has members 2-4. The cycle needs each leader to be a voter of the other's group. With member 1 leading group 0 and member 2 or 3 leading group 2 it does not close, both can be ahead at one cut, and group 0 is left with one voter of three: no majority. The same holds for group 2 with member 4 leading it and member 2 or 3 leading group 0. With leaders 1 and 4 each group keeps two. So the alpha sizes 6 and 9 can lose a group to one cut. Not run.

Leaders in a running cluster (`leaders.py`, `8bf5a1cf3fb3`, one run): right after formation member 1 led both groups; after 10 full restarts of all three, two different members led in 8 and one member led both in 2. There are two groups (`groups=2`).

## What is lost

By source no committed row: each entry applied ahead was fsynced by both followers before their acks.

## The way back at 1.0.1

No documented way, no start option and no command does it for a stopped member: `raft-resync` and `raft-change` need a running cluster and do not repair a member that cannot start; `--no-persist` is gone; the operations guide says a member with a lost store cannot be replaced (K495). Two ways by moving files aside worked in runs on this session's own copies of the cut store (`recover.py`, probe build, members 2 and 3 running). Nothing here is a tested procedure.

| What was done to the refused member's `mdraft` | Log not cut | Log cut (snapshot point above 0) |
|---|---|---|
| nothing | rc=-7 | rc=-7 |
| `applied.*` moved aside | rc=-7 (the KV row alone is ahead) | rc=-7 |
| member 3's `log/raft.log` copied over its own | starts; 10/10 files answer | starts; 10/10 |
| `kv/` and `applied.*` moved aside | starts, replays; 10/10 | **starts and answers "not found" (`EFS_INODE_RPC_NOT_FOUND`) for 10/10 older files; no line says rows are missing** |
| the same, then `raft-resync` on groups 0 and 2 | 10/10 | image installed, 10/10 |
| `kv/`, `applied.*` and `log/` moved aside, identity kept | starts, installs images, catches up | starts; applied still 0 after about 30 s, no image |

That starred row is K563's known start below the log cut, reached by hand: `8bf5a1cf3fb3` does not check it, and the replayed creates only log `apply create rc=-3`.

- **Copy of a follower's log.** Removes nothing. Risks: the donor must be stopped or quiet while copying (the run stopped it, so the cluster had no majority for that time); it brings the donor's term and vote; if the donor's log were cut above this member's KV cursor, rows would be missing and `8bf5a1cf3fb3` does not check that. In the run both cuts were equal.
- **KV aside, then resync.** Needs a running leader. From the start until the image is in, the member is hollow and nothing stops it answering reads or being elected. It drops the KV rows no image carries: the two I found are the cursor and the import mark (`\xff\xff` keys).
- **Log aside.** Forgets term, vote and acked entries. Not a way to use.
- **One member refused:** either of the first two. **Two refused** (not from one cut on three members; possible from four members on, or with a drive that loses synced writes): a group without a majority has no leader, so resync has no source; a copy of the log from that group's third voter is the only one of these that would apply, not tried. **All three of three:** nobody to copy from. The tries ran at `8bf5a1cf3fb3` only; whether `raft-change` could drop a voter was not tried.

The getattr counts are what member 1's socket answered; `efs-mgmt` follows no redirect, but the server may forward a read, so a `0` is not proof the row is local. The "not found" row is: the same files answered 0 before the cut and after the resync.

## Design note

**(A) A leader does not expose its KV ahead of its own log.** Two forms. A1: the pump fsyncs `raft.log` before the KV release in each cycle. It adds up to one fsync per cycle in series with the KV fsync (the run had about 400 KV syncs/s per leader). A2: cap a leader's apply at `durable_idx`. No new fsync; apply of a follower-committed entry waits for the fsync the proposer already owes. Measured: the cursor was above in 1.4% and 0.7% of KV syncs, which is how often either form would have made something wait; the wait and the fsync cost are not measured. A2 is the one I would take. The cap has to sit in `apply_committed` for any role, since a leader that steps down keeps a commit index above its synced log (by source, not worked through).

**(B) A start that accepts a KV ahead of the log** clamps to the log end and takes the tail from the leader, with the KV cursor suppressing entries it already holds (that suppression is from the pump's comment, not checked here). It also accepts a log that lost synced entries for any other reason, with no bound on the gap, so it hides damage the refusal now shows. With one member affected the leader has the tail. With two refused on a larger cluster the group has no leader to give the tail until a refused member is admitted, and then the tail has to come from the third voter. With all three (only possible with a drive that lies) the members would start with KV rows no log holds and could disagree. With A in place, B serves only stores already hit under an older build; under the no-compatibility rule that is the owner's call.

## Reproduce

From a built tree at either commit (`make tests/faults/efsd efs-mgmt`), with `EFS_STORE_ROOT` and `TMPDIR` under the host's data volume:

```bash
cc -shared -fPIC -O2 -pthread -o durable_shim.so scripts/evidence/k563_fsync/durable_shim.c -ldl
```

```bash
EFS_EVIDENCE_PORTS=19100-19199 EFS_EVIDENCE_REUSE=1 python3 scripts/evidence/k563_fsync/red.py . durable_shim.so
```

`red.py` exits 0 while the defect is present; a fix turns that round. Recovery and leader runs: `python3 scripts/evidence/k563_fsync/recover.py . durable_shim.so PROBE/tests/faults/efsd [cut]` (probe: `probe.py COPY attach-only`), and `python3 scripts/evidence/k563_fsync/leaders.py .`. The first three red runs deleted the failing start's store (the synced copies and the as-written store were kept); `red.py` now renames it aside. `python3 scripts/evidence/k563_fsync/records.py SYNCED WRITTEN` lists the records past the synced log (`raft.log.synced` and `n1.written/mdraft/log/raft.log` in the run's work directory).

Probe build (a copy of the tree at `8bf5a1cf3fb3`): `python3 scripts/evidence/k563_fsync/probe.py COPY`, build it, then `python3 scripts/evidence/k563_fsync/load.py . COPY/tests/faults/efsd 60 32`. The daemons are stopped by the scripts; the run's stores and logs stay under the run directory.

Raw output, kept while this is open: fcstor012 `/data1/01/k485-halt/k563fs`.

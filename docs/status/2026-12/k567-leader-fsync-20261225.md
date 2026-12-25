# K567: a leader's KV cursor can outlive its own log at a power cut

Verdict: **FAIL** (red) at `8bf5a1cf3fb3` and `d6c2a095ec2a`. No fix yet. Linked: K567 (found reading K563's repair).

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

Seven later runs on the same host, the same binary among them, showed none (see "Both leaders at the same instant"): do not read the table as a rate.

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

No documented way and no start option. The first round, on copies of the cut store (`recover.py`, probe build, members 2 and 3 running), is below; the second round after it compares rows and finds that replacement works too. Nothing here is a tested procedure.

| What was done to the refused member's `mdraft` | Log not cut | Log cut (snapshot point above 0) |
|---|---|---|
| nothing | rc=-7 | rc=-7 |
| `applied.*` moved aside | rc=-7 (the KV row alone is ahead) | rc=-7 |
| member 3's `log/raft.log` copied over its own | starts; 10/10 files answer | starts; 10/10 |
| `kv/` and `applied.*` moved aside | starts, replays; 10/10 | **starts and answers "not found" (`EFS_INODE_RPC_NOT_FOUND`) for 10/10 older files; no line says rows are missing** |
| the same, then `raft-resync` on groups 0 and 2 | 10/10 | image installed, 10/10 |
| `kv/`, `applied.*` and `log/` moved aside, identity kept | starts, installs images, catches up | starts; applied still 0 after about 30 s, no image |

That starred row is K563's known start below the log cut, reached by hand: `8bf5a1cf3fb3` does not check it, and the replayed creates only log `apply create rc=-3`.

- **Copy of a follower's log.** Removes nothing. Risks: the donor must be stopped or quiet while copying (the run stopped it, so the cluster had no majority for that time); it brings the donor's term and vote; if the donor's log were cut above this member's KV cursor, rows would be missing: `efs_raft_restore_applied` (`raft.c` 3351) raises applied to the log's cut without a word. In this first run both cuts were equal. The second round did it (cursor 313, donor cut 1265) and ended with equal rows only because images (incl 1301 and 596) were installed after the start; no resync was asked for, so most likely the leader had by then cut its log past the copy's end (inferred). Without an image those rows stay missing.
- **KV aside, then resync.** Needs a running leader. From the start until the image is in, the member is hollow and nothing stops it answering reads or being elected. It drops the KV rows no image carries: the two I found are the cursor and the import mark (`\xff\xff` keys).
- **Log aside.** Forgets term, vote and acked entries. Not a way to use.
- **One member refused:** either of the first two. **Two refused** (not from one cut on three members; possible from four members on, or with a drive that loses synced writes): a group without a majority has no leader, so resync has no source; a copy of the log from that group's third voter is the only one of these that would apply, not tried. **All three of three:** nobody to copy from. The tries ran at `8bf5a1cf3fb3` only; replacement by `raft-change` is in the second round.

The getattr counts are what member 1's socket answered; `efs-mgmt` follows no redirect, but the server may forward a read, so a `0` is not proof the row is local. The "not found" row is: the same files answered 0 before the cut and after the resync.

## Second round: the ways back with every row compared

`scripts/evidence/k567_fsync/recover.py` at `8bf5a1cf3fb3`, same host, on copies of its own cut store. After each try all members were stopped and each one's rows of both groups (`efs_kv_group_export` on a copy of its `kv/`, `kvdump.c`) compared byte for byte with member 2's. Members 2 and 3 alone were equal before the first try.

| one member refused, two healthy | result |
|---|---|
| as cut | refuses, `rc=-7` |
| member 3's `raft.log` copied over (donor stopped) | starts; rows equal. Also equal when done 300 creates later, but that depended on an image arriving (see the donor risk above) |
| `kv/` + `applied.*` aside, then `raft-resync` 0 and 2 | starts, images installed, rows equal |
| `kv/`, `applied.*`, `log/` aside, identity kept | starts, image installed, rows equal; also with `raft-resync`. The first round's cut-log try installed no image in 30 s; why the two differ is not known |
| whole `mdraft/` aside, same start command | refused: "holds EFS data but no member identity"; nothing changed |
| **replacement:** member 4 joins (`--join-with-member-down`), then `raft-change GROUP 14` for both groups | group 2 was on `0xe` from the join alone, group 0 needed `raft-change`; rows equal on members 2, 3, 4; with member 2 stopped too, 3 and 4 applied 5 more creates |

So replacement works with 1.0.1's commands while member 1 stays refused. This corrects the first round, which called it unsupported from `operations.md` (K495) without trying it. It needs a fourth server or a fresh store, and was tried once on loopback with no file data. Member 1 stayed down and was not removed from the member list (no command removes a member). Also not looked at: what happens to fragments the old member held was not looked at.

**Two refused members:** by source, no command. The group has no majority, so it has no leader, and `raft-resync`, `raft-change` and a join all need one. What is left is by hand: give a refused member the log of the group's healthy voter (the copy above, not tried with two refused). If that third voter is also gone, there is no way back.

## Both leaders at the same instant

`load.py`, the probe now also writing each "leader is above" interval with `CLOCK_MONOTONIC` (one clock on one host); leaders on members 1 and 2.

- Without the slow drive: 8 runs of 60 s in the second round (86,851 to 88,255 creates each), one of them the first round's probe binary again: **no leader sample above at all**. The first round's one run (56,953 creates, same host, binary and placement) had 1.1% and 0.6%. The first run was also much slower (56,953 creates), so the host was in a different state; what made it so was not recorded. Neither figure is a rate to plan by.
- With an artificial slow log drive (`jitter.c`: 0 to 4 ms before each `raft.log` fdatasync, all members; 51,000 creates): 4 to 12 intervals per leader per minute, 3 to 15 ms in all, median 0.5 to 1.3 ms. **No two leaders overlapped** in either run. At these shares independent chance would also give none, so the runs neither test nor support the ordering argument.

## Design note: two repairs

**A. The leader does not apply past its own synced log** (cap in `apply_committed`, any role). No new fsync. What a create pays, by source: only a proposer that opens the log hold (`quiet == 1`, `raft_host.c` 7147) waits for the leader's log sync before it returns. One that joins a hold already open (`quiet == 2`, the common case under concurrent load) does not, and I saw no later wait for the leader's own sync on its way to the reply. Such a create would pay the rest of one leader log fsync, only in cycles where both followers answer before the leader's fsync ends; how often that is has no stable figure (above). (The red's unanswered client was waiting in session registration, not on a create's own entry.) Not measured: the length of that wait on a real drive. The other form of A, the pump syncing `raft.log` before every KV release, costs up to one extra fsync per cycle (about 400 KV syncs/s per leader in that run) and is not worth it.

**B. A start accepts a KV ahead of its log** and takes the tail from the leader. No cost in service. It hides any other loss of the log, needs re-applying suppressed by the KV cursor (read from a comment, not checked), and with a group without majority it starts members whose rows no log holds. With A in, B only serves stores already hit; under the no-compat rule that is the owner's call.

## Reproduce

From a built tree at either commit (`make tests/faults/efsd efs-mgmt`), with `EFS_STORE_ROOT` and `TMPDIR` under the host's data volume:

```bash
cc -shared -fPIC -O2 -pthread -o durable_shim.so scripts/evidence/k567_fsync/durable_shim.c -ldl
```

```bash
EFS_EVIDENCE_PORTS=19100-19199 EFS_EVIDENCE_REUSE=1 python3 scripts/evidence/k567_fsync/red.py . durable_shim.so
```

`red.py` exits 0 while the defect is present; a fix turns that round. Recovery and leader runs: `python3 scripts/evidence/k567_fsync/recover.py . durable_shim.so PROBE/tests/faults/efsd ./kvdump` (the first round's table is from the version at `dbf3fd48c4`), and `python3 scripts/evidence/k567_fsync/leaders.py .`. `kvdump` is `cc -std=gnu11 -O2 -D_GNU_SOURCE -Iinclude -o kvdump scripts/evidence/k567_fsync/kvdump.c libefs.a -pthread -lm -ldl -libverbs` after `make libefs.a`. For the slow-drive load, `cc -shared -fPIC -O2 -o jitter.so scripts/evidence/k567_fsync/jitter.c -ldl` and run `load.py` with `LD_PRELOAD=$PWD/jitter.so K567_JITTER_US=4000`. The first three red runs deleted the failing start's store (the synced copies and the as-written store were kept); `red.py` now renames it aside. `python3 scripts/evidence/k567_fsync/records.py SYNCED WRITTEN` lists the records past the synced log (`raft.log.synced` and `n1.written/mdraft/log/raft.log` in the run's work directory).

Probe build (a copy of the tree at `8bf5a1cf3fb3`): `python3 scripts/evidence/k567_fsync/probe.py COPY`, build it, then `python3 scripts/evidence/k567_fsync/load.py . COPY/tests/faults/efsd 60 32`. The daemons are stopped by the scripts; the run's stores and logs stay under the run directory.

Raw output, kept while this is open: fcstor012 `/data1/01/k485-halt/k563fs` (second round: `rec7.log`, `load7*.log`, build `p7` = `probe.py` on `8bf5a1cf3fb3`).

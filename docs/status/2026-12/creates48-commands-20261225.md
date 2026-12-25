# Which of a create's commits can go (Dec 25, source and kept logs, nothing run)

**Verdict: analysis, no code, no host.** It answers from the [48-create run](creates48-run-20261224.md) (source
`8bf5a1cf3fb3`) which of a new empty file's metadata commits could be removed.

## A correction first

The run page's "7.7 commands" counted **requests** of type `RAFT_MKFS` at one member: reads, forwarded proofs and
commits together. Its "about 16 ms of the 19.9 ms if a rank's requests follow one another" is wrong: they do not. The
client's frames of single creates (1-rank cells) show most of them running beside the rank, on the mount's release
path and a rights worker.

## The eight commits (8.0 log entries per create, measured)

H is the metadata group of the file's inode, O the other one. Handling times: shared cell, 48 ranks, the member that
leads H, round 1.

| # | commit (group) | who sends it | who waits | what it protects | handling |
| --- | --- | --- | --- | --- | --- |
| 1 | CREATE (parent's) | client, `CREATE_RETAINED` submit | `open()` | the name and inode exist once (`EEXIST`, retry receipt) | 0.9 ms (mean with the probe) |
| 2 | open step: lease edge, grants the creator its rights (H) | client | `open()` | another mount's `unlink()` cannot remove an open file's data; a killed mount's lease ends with its session | 1.5 ms |
| 3 | MIRROR (O) | H's leader, on the mount's rights query | nobody, for an empty file | O does not accept another mount's write under the creator's cached bytes (D74) | 1.7 ms |
| 4 | SYNC (H) | H's leader | as 3 | H records that O knows | not counted (local) |
| 5 | SURRENDER (H) | client, at the last close | nobody (`RELEASE`) | another mount need not recall from a mount that has closed; a dead mount does not hold closed files | 1.5 ms |
| 6 | MIRROR (O) | H's leader | nobody | as 3, for the ended right | 1.7 ms |
| 7 | SYNC (H) | H's leader | nobody | as 4 | not counted |
| 8 | lease close edge (H) | client, at the last close | nobody | an unlinked file's space is freed | 1.5 ms |

Reads beside them, per create: 2.7 rights queries (they drive 3 to 4 and 6 to 7, and take 2.8 ms because they wait
for them), 2 proofs, about 4 lookups and 1 getattr of the parent, and 1 create **probe** sent before the submit.
The 8 match the earlier count (8.0 on this code against 3.0 before D83,
[K236 page](../../testing/k236-finish-20261204.md)); the run's counters show commands 1 (create) once and 9 (session)
seven times per file.

**What a rank waits for:** 4 lookups, the getattr, the probe, commits 1 and 2: about 4.4 ms of handling at the leader
out of 19.9 ms per rank. **The other 15.5 ms are not explained** (client side, or queueing before a handler; the
client's waits were not measured).

## Per commit: can it ride, be asked once, or wait?

| # | answer | commits after | status of the question |
| --- | --- | --- | --- |
| 1 | stays | 1 | |
| 2 | rides in CREATE: the same apply takes the lease and the grant. D83's chosen option reads "grants cache rights in the create itself"; today it is the open step. Needs the inode in the parent's group (true in this run, not checked for split directories) | -1, and one round trip of `open()` | not decided against |
| 3, 4, 6, 7 | **K345 B**: no mirror while the file has no lane in O; the first lane there makes it owed and waits for it before any publication | -4 for a never-written file; a written file keeps what its lanes need | **decided, do not reopen:** B is alpha 1.3 by the user's word; its design needs the user's word on D83 ([K345](../k/K345.md), [commit path study](k345-commit-path-20261212.md)) |
| 5 | inside the close commit: **taken out** by the user (D83 addendum 2), after another mount's `stat()` returned `EIO`. Dropping the give-back altogether: not decided, needs the user's word with its prices (D92 has since made a fence alone release a dead mount's rights). Batched over many files: see 8 | | |
| 8 | after the reply already. New, not decided: one entry releasing many files of a session (8, and 5 with it), sent when a few are queued or after a short delay | 2 per file becomes 2 per batch | open |

Not commits, on the rank's own path: the **probe** asks whether a never-sent identity was executed, but its reply also
names the shard the client must be admitted on, so skipping it needs the client to know that shard another way. The
4 lookups and the getattr come from `entry_timeout` and `attr_timeout` 0.0, the strict-consistency choice; none of the
steps below touches it.

## Three steps, by gain over risk

This order assumes the limit is commit load (Raft log sync busy about 0.9 of the create phase). If the rank's own
serial path is the limit instead, only step 1 gains.

| step | commits per new empty file | risk | red test before it |
| --- | --- | --- | --- |
| 1. Lease and grant in CREATE (#2) | 8 to 7 | low to moderate: create apply and the client's open | `tests/test_k236_cross_mount.py --created-commits`, its band lowered by one; another mount's `unlink()` right after create keeps the open file readable; a killed creator leaves no pending row |
| 2. K345 B | 7 to 3 | moderate to high: ordering between two groups | the same count case, under 4 for unwritten files; mount B writing through O while A holds unstored bytes is not stored under them |
| 3. Batched release (#5, #8) | 3 to about 1 | moderate: a later release delays another mount's first `open()` or `unlink()` | `--stat-beside-creates`; `unlink()` of a just-closed file frees its space within a bound |

Step 2 is the large one. It waits for the user's word on D83; step 1 does not.

## How far that gets

- One measurement of what fewer commits buy: Dec 5, amd, three members on one host over loopback, disk, no write,
  older code. 8 commits per file gave 1,216 to 1,459 new files/s, 3 gave 1,977 to 2,856: **1.5 to 2 times** (runs
  noisy with leader placement).
- By that, steps 1 and 2 (8 to 3) might take this run's 2,500 creates/s to about 4,000 to 5,000. Step 3 is not
  modelled: group commit already shares a sync among 8 to 9 entries, and the cost per entry against per sync is not
  measured.
- If the limit is the rank's serial path, the steps remove 1 of its 2 commits and 1 of its 7 or 8 round trips: about
  1.3 times.
- **Against NFS:** the baseline is 7 to 15 times faster at create (the figure as given to me; I have not read its
  conditions). These three steps do not close that; 3.5 times or more would remain.

## What decides the model

1. The client's wait per step (R1 to R5) at 48 ranks, without a preload that slows the mount: it accounts for the
   15.5 ms.
2. Sync time against entries per sync, from the `wal_entries` histogram in the kept member logs.
3. Not checked: the kernel's background-request limit for `RELEASE` (not set by the mount), and the 4 rights workers
   (`RECALL_WORKERS`), which at one 2.8 ms query each serve about 1,400 files/s, below the 2,500 created.

# Alpha 1.0.2: what is investigated for it, in which lanes (Dec 24)

The user, Dec 24, in the "fable questions" session: "it looks like K507, K550 and K543 should be investigated already for 1.0.2
in parallel". So a 1.0.2 follows the frozen 1.0.1 ([D198](../decisions.md),
[its plan](alpha-1.0.1-freeze-20261223.md)), and these three are its first content. The decision row is the tech lead's to
record once the user has typed it in that session; until then the rows below keep their "1.2" track line.

Written by fable from the rows and from the tech lead's lane message of the same day. Nothing here is built yet.

**Dec 28 ([D227](../decisions.md)):** five items that had not started move to 1.0.3: [K567](../k/K567.md), [K550](../k/K550.md),
[K547](../k/K547.md)'s rule for grant 0 (the refusal of a sessionless `ACTIVATE_LANE` stays), [K593](../k/K593.md)'s c1 and c5,
and two small parts of [K584](../k/K584.md). The text below is as written on Dec 24.

**Dec 28 ([D228](../decisions.md)):** [K594](../k/K594.md), [K595](../k/K595.md) and [K598](../k/K598.md) are added to 1.0.2:
the copy of outgoing RDMA payloads, the client's wait for each socket in turn over TCP, and the member's copies of an incoming
RDMA write.

**Dec 28 ([D229](../decisions.md)):** five client items are added to 1.0.2: [K401](../k/K401.md), [K365](../k/K365.md),
[K602](../k/K602.md), [K265](../k/K265.md) and [K603](../k/K603.md). K401's part A and K265's demand fix are already in local
devel with landing 1.

**Dec 28 ([D232](../decisions.md)):** fourteen errors, K522, K535, K536, K541, K578 to K580, K583, K585 and K587 to K591, are
not repaired in 1.0.2. Where the text below counts K541 in, it no longer does; their repairs are kept on branches.

**Dec 28 ([D233](../decisions.md)):** those fourteen go into 1.0.3. [K506](../k/K506.md) goes to 1.1, a design first, and
[K527](../k/K527.md) leaves 1.0.2 (it stays 1.2); where the text below counts either in 1.0.2, it no longer does.

**Dec 28 ([D241](../decisions.md)):** [K631](../k/K631.md)'s client repair is 1.0.2 work; its server repair goes into 1.0.3.

**Dec 28 ([D238](../decisions.md)):** [K625](../k/K625.md), [K626](../k/K626.md), [K629](../k/K629.md) and a growing `fallocate()`'s 8 s limit
([K541](../k/K541.md)) go into 1.0.3; 1.0.2 has them as known problems.

**Dec 28 ([D236](../decisions.md)):** [K121](../k/K121.md)'s data loss is repaired in 1.0.2.

**Dec 28 ([D237](../decisions.md)):** [K365](../k/K365.md) leaves 1.0.2 and goes to 1.1.

## Rules for this work

- 1.0.1 stays frozen and its gate has the hosts first. Investigation runs on the Mac until the gate leaves a host.
- Per item: read the source, a red unit first, a one-page design to fable through the tech lead, then the change.
- Each fix keeps its red-first cell. Nothing of it lands on devel before the 1.0.1 cut unless the user says so.
- Lanes do not share files; where two do (lanes 1 and 3), they agree the functions before editing.
- A finding about saved data goes to the user as a question, as under D198.

## The three items and their parts

### K543: what the repair in 1.0.1 leaves open

The repair ([K543](../k/K543.md)) stops new damage: a compaction that cannot read a level 1 segment's last block now ends,
and the member stops taking metadata changes. It heals nothing already damaged. Open:

| Row | What is wrong today | Owed for 1.0.2 |
|---|---|---|
| [K547](../k/K547.md) | Sound members apply a write or setattr for a file without asking for a grant. With a wrong inode number from a damaged leader, one user's bytes were stored in another user's file. | The rule for grant 0 publishes and for setattr, each with a red unit. First by weight. |
| [K545](../k/K545.md) | A member that cannot apply keeps leading: every change returns EIO after 30 s until it is stopped. | Step down when apply cannot proceed; one line saying that apply stopped; a count of refused REPORT records in raft-status. |
| [K548](../k/K548.md) | A resync of a damaged member merges into its store instead of replacing it; nothing says why the local store could not be read. | Replace on resync with a comparison cell; a tested way to rebuild a damaged member. |
| [K549](../k/K549.md) | A merge that meets two level 1 segments over one key range picks a winner in silence: newer values are lost. | The merge refuses and says so, with a unit. |
| [K546](../k/K546.md) | By source: a member takes a row missing from its own store as proof that a file is dead. | A unit with a store that hides a live inode row, red first; then the rule. |

### K507: a damaged metadata block read as a verdict

[K507](../k/K507.md): a block with bad lengths gives PROTO, which apply takes as the command's verdict and skips; the member
then differs from the others in silence (by source). In a unit a damaged key length overran a buffer. A fix exists on a branch
(PROTO from the store's own block is IO for apply; key lengths bounded in writers, block index and iterator); it is not
merged. Owed: fable's read of its final diff; the red unit through host apply (CREATE and UNLINK on a segment with one
damaged length); the state of the branch against devel and against the K543 repair; the lists.

### K550, with K538 and K541: a member that is full or silent

[K550](../k/K550.md): with one member's listen backlog full and two members live, open(O_CREAT|O_EXCL) and fsync() return
EIO at 30 s with nothing sent to another member; mkdir, unlink, rename and a fresh write succeed after a wait (mounted
cell, devel, session's report). Also seen there and not analysed: pread() EIO at 16 s with "read: no quorum" in 2 of 5
rounds. Owed: the same cell on v1.0.0-alpha (is 1.0.1 worse than 1.0); why create and fsync are not sent again; the early
pread; then one rule together with [K538](../k/K538.md) (a member marked down while it answers on open connections) and
[K541](../k/K541.md) (fsync() EIO before 30 s without progress).

## Lanes (tech lead, Dec 24; sessions that hold the context, no new session yet)

| Lane | Files | Rows | Session | Starts |
|---|---|---|---|---|
| 1. Server apply, grant check | `src/meta/publish.c`, apply in `src/server/raft_host.c`, snapshot import | K547, then K548 | local_1951adf1 | when its flock arm is reported |
| 2. Metadata store | `src/kv` | K549, K507's store part | local_95f118ec | after the K543 repair's two gate gaps |
| 3. Raft host | `src/server/raft_host.c`, `src/raft`, `src/server/recovery.c`, `reclaim.c` | K545, K546 | local_de4255d0 | after the k398 runs and mount traces the gate needs |
| 4. Client member waits | `src/client/node_cache.c`, `inode_rpc.c` | K550 (comparison with 1.0, the early pread); one rule for K538, K541, K550 | local_bca8500a; local_816bcbc2 | running |

Not placed yet: K507's apply part (lane 1 or 3 once lane 2 has named its files).

## Added by the user on Dec 24

Proposed by fable as open rows where data can be lost or wrong without the program being told. Asked "Add K531, K527 and
K490 to 1.0.2, with a design first for K506?", the user answered in the "fable questions" session: "Yes, add them". So K531,
K527 and K490 are 1.0.2 content; K506 gets a design first, and whether its change of the stored format enters 1.0.2 is asked
again with that design. Lanes for the four are the tech lead's to set; K527 and K531 share the client write path with each
other and not with lane 4.

| Row | In POSIX terms | Note |
|---|---|---|
| [K531](../k/K531.md) | After a program rewrote the same part of a file without a pause, the mount may no longer store it: close() returns EIO, everything since the last successful fsync() can be lost. | Healthy cluster, one mount. Left out of 1.0.1 (D207). |
| [K527](../k/K527.md) | Two uploads of one part outstanding, the later refused: this mount's older bytes can go over another mount's newer ones. | A prototype is under review; not a landing form. |
| [K490](../k/K490.md) | fsync() returns 0 with a copy counted that its member already knows is lost. | Row not re-read on Dec 24. |
| [K506](../k/K506.md) | The metadata store has no checksum over its rows: a bit that changes on the drive is read back as metadata. | The root under K507 and K543; a change of the stored format, so a design first. |

## Numbers handed out (tech lead, Dec 24)

No branch picks a number of its own; ask the tech lead for the next one. Branches that still carry another number change it when they
are joined.

| What | devel, 1.0.1 | 1.0.2 (K507, K545, K546, K490) | 1.1: C1b, D173 and C2 joined | 1.1: C3 |
|---|---|---|---|---|
| `EFS_PROTOCOL_VERSION` | 27 | 28 | 29 | 30 |
| `IDENT_VERSION` (`identity.bin`) | 16 | 17 | 18 (`b361b0a7ce04` still says 17) | asked for if the file changes |
| Messages | up to 250 | 252, 253 (K546) | 251 (D173) | none |
| `EFS_ERR_` codes | - | -38 `EFS_ERR_STORE` (K507) | -39 `EFS_ERR_METADATA_ONLY` (D173) | none |
| KV kinds | - | none | 70 `EFS_KV_KIND_DIR_LANE` | none |
| `QUERY_DISK_FORMAT` | 7 | 7 | 8 | asked for at the join |
| Durability record | `EFSDUR03` | `EFSDUR04` (K490) | `EFSDUR04` after the join | `EFSDUR04` |

`EFS_PROTOCOL_VERSION` 31 is for D173 if it lands without C2 and C3. 32 is given to 1.0.4 ([K625](../k/K625.md), the give-back at the
last `close()`): 1.0.3 and 1.0.4 refuse each other. A branch that joins after 1.0.4 takes a higher number than 32.

Dec 28: `EFS_ERR_NOT_RESIDENT` (D184 step 2, Astra's branch) gets -40; -38 is `EFS_ERR_STORE`'s. The next free error number is
-41.

Dec 28, MANIFEST reader bits: 16u is `EFS_KV_READER_LEVELS` (levels 2 and deeper; defined only in the commit that writes them)
and 32u is kept for [K506](../k/K506.md).

Dec 28 ([D239](../decisions.md)): D173 lands first and separately, not joined with C1b, C2 or C3 (the third column's head is
older than this). Its numbers: `EFS_PROTOCOL_VERSION` 31, `IDENT_VERSION` 18, error -39, message 251 and refusal code 6,
lane kind 70, `QUERY_DISK_FORMAT` 8.

Release notes, owed (Dec 28, figures from the tech lead):

- [K598](../k/K598.md): 7,692 instead of 8,171 PUTs of 64 KiB fit into the 512 MiB assembly budget.
- [K595](../k/K595.md): with two or three TCP members full at the first look a write can take up to 300 ms at the send step;
  1.0.1 takes about 100.

## The gate's source trees (fable, Dec 24)

On Dec 24 the shared ORCD scratch refused new files (`EDQUOT`) while two gate trials of 1.0.1 ran; many unpacked source trees lay there.
For 1.0.2's gate each part unpacks its tree on `/data1` of its own host and removes it at its end; the shared scratch holds the
bare repository only.

## What is not checked

The lanes are the tech lead's message, not yet seen running. The K550 figures are one session's report of one host. The
four added rows were chosen by their titles and kinds, not by a full read of each row; no lane holds them yet.

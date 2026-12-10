# Metadata operations: round trips, commits and what limits cross-directory rename()

Dec 10 2026. For [K275](../k/K275.md), [K276](../k/K276.md) and [K279](../k/K279.md).
Investigation only, no product change. Verdict: PASS (the counts were taken; this is
no performance or release gate).

## Answers

- A `rename()` waits for **3 durable Raft commits, one after another** (PREPARE group,
  DECIDE, RESOLVE). A cross-directory rename whose two directories are in different
  Raft groups, with the two group leaders on different members, waits for **8**,
  because the 4 PREPAREs for the other member's group are forwarded and committed
  one at a time. A member that leads neither group forwards all 8 and waits for
  **11**.
- Every `host_read_index` on a leader sends a heartbeat round to its followers; on a
  follower it asks the leader (which runs a round). Each costs 0.03 to 0.4 ms here.
  A mounted rename makes 11 to 13 of them. They are not where the time goes.
- Mounted `chmod()` and `utimensat()` wait for **2 extra commits** that the client
  makes around the change (its cache-rights barrier): 3 commits for `chmod()`,
  5 for an mtime change.
- Eight clients renaming between disjoint directory pairs are **not run one at a
  time** on the members: 7.6 of 8 handlers were in flight on average, with no BUSY
  answer, no client retry pause and under 2 ms of mutex wait per rename. No lock or
  shared intent was found. What is slow is the length of the commit chain, and each
  commit gets slower under load (all four members share one disk here).
- Confirmed from the Codex profile: the client sends a LOOKUP of the destination
  name before the rename RPC and one GETATTR per parent after it.

## Environment

- Source `63c910575` (devel) plus the test-only probes of
  [probe.py](../../../scripts/evidence/meta-rounds/probe.py). Built on amd
  (32 CPUs, system libfuse 3.18.2, nothing downloaded):
  `make -j16 EFS_FUSE_PREFIX= efsd efs-fuse efs-bench efs-mgmt`.
  Probe build SHA-256: efsd `2a7683b29827e59b`, efs-fuse `c70608f8d567737a`,
  efs-bench `e9fc299d66a312c3`, efs-mgmt `dceebd433d180d70` (first 16 hex digits).
- Four `efsd` on loopback TCP, 2+1, buffered I/O, stores on amd's local NVMe under
  `/data1/efs/runs/mr-rounds`. G0 voters are members 1, 2, 3; G2 voters 2, 3, 4.
  M1 hosts only G0, M4 only G2, M2 and M3 both.
- Two leader placements: **split** (M1 leads G0, M2 leads G2, the ORCD shape) and
  **dual** (M2 leads both). Tables are split unless marked.
- One worker, 200 repetitions after 20 warm-up, 20 ms pause between operations.
  Directory layout LOCAL. Every series ended with 0 errors and unchanged leaders.
- amd is shared; load average was 0.4 to 5.4. **Counts and order are results; times
  are medians and only indications.** With no pause between operations the same
  rename took 33 ms instead of 13.6 ms (cause not examined).

## Reproduce

Scripts: [probe.py](../../../scripts/evidence/meta-rounds/probe.py) (the test-only
edits), [run.py](../../../scripts/evidence/meta-rounds/run.py) (cluster and
workloads: `scripts/evidence/meta-rounds/run.py`),
[analyze.py](../../../scripts/evidence/meta-rounds/analyze.py) (the tables:
`scripts/evidence/meta-rounds/analyze.py`).

On amd, from a checkout of this branch (`D` is a new directory of your own under
`/tmp`, `S` one under `/data1/efs/runs`):

```bash
mkdir -p $D/tree && git archive HEAD | tar -x -C $D/tree && cp -r $D/tree/scripts/evidence/meta-rounds $D/scripts
cd $D/tree && python3 $D/scripts/probe.py . && make -j16 EFS_FUSE_PREFIX= efsd efs-fuse efs-bench efs-mgmt
cd $D && EFS_STORE_ROOT=$S TMPDIR=$D EFS_EVIDENCE_PORTS=23400-23499 python3 scripts/run.py tree split4 split direct mount
cd $D && python3 scripts/analyze.py tree split4 same xgroup sgroup
```

Mounted series: `analyze.py tree split4 rename_same rename_xgroup rename_sgroup chmod
utime_clean utime_dirty utime_newdirty create_excl unlink mkdir`. Dual: replace
`split` with `dual`. Concurrency: `run.py tree csplit split conc`, then
`analyze.py tree csplit conc`; `CONC_LOG=0` runs it with the probes silent. Cleanup:
the driver stops its daemons and mounts; remove `$D` and `$S`. Raw probe logs were
not kept.

## Counts per operation

"Client RPCs" are what the client sends. "Member requests" are member-to-member
requests on the reply path (forwarded proposals, forwarded ReadIndex, a forwarded
whole operation). "Commits" are durable Raft waits on the reply path, all
sequential.

| Operation | FUSE requests | Client RPCs | ReadIndex calls | Member requests | Commits | p50 ms split | p50 ms dual | Wall time covered |
|---|---|---|---|---|---|---|---|---|
| (a) rename, same dir, direct | none | 3 | 4 | 0 | 3 | 13.6 | 13.7 | 98% |
| (b) rename, same dir, mount | 4 LOOKUP, 1 RENAME | 10 | 11 | 2 | 3 | 16.2 | 25.8 | 91% |
| (c) rename, other group, direct | none | 4 | 6 | 8.5 | 8 (dual 3) | 37.9 | 17.3 | 99% |
| (c) same, mount | 4 LOOKUP, 1 RENAME | 11 | 13 | 10.5 | 8 | 40.0 | 32.0 | 96% |
| (d) rename, same group, direct | none | 4 | 5 | 0 | 3 | 15.2 | 16.2 | 98% |
| (d) same, mount | 4 LOOKUP, 1 RENAME | 11 | 12 | 2 | 3 | 17.3 | 27.7 | 92% |
| (e) chmod, mount | 2 LOOKUP, 1 SETATTR | 11 | 9 | 1 | 3 | 11.8 | 19.8 | 91% |
| (f) utimensat mtime, clean file | 2 LOOKUP, 1 SETATTR | 11 | 12 | 7 | 5 | 27.2 | 42.8 | 95% |
| (f) after write() to an existing file | 2 LOOKUP, 1 SETATTR | 11 | 12 | 7 | 5 | 33.7 | 57.5 | 97% |
| (f) after write() to a new file | 2 LOOKUP, 1 SETATTR | 25 | about 26 | 12 | about 11, some overlapping | 114.7 | 118.5 | **83%** |
| (g) open(O_CREAT\|O_EXCL), mount | 2 LOOKUP, 1 CREATE | 6 | 5 | 1 | 2 (2 more after reply) | 7.1 | 21.8 | 90% |
| (g) unlink, mount | 2 LOOKUP, 1 UNLINK, 1 FORGET | 4 | 4 | 1 | 1 | 3.6 | 4.7 | **76%** |
| (g) mkdir, mount | 2 LOOKUP, 1 MKDIR | 4 | 4 | 3 | 1 | 3.9 | 4.6 | **78%** |

Over 10% unexplained, split placement:

- unlink (24%) and mkdir (22%): outside any RPC 14% and 13% (kernel and system call
  outside FUSE requests 6 to 7%, the rest in the client daemon), RPC transport 6 to
  7%, handler time in no listed step 3%.
- utimensat on a new file (17%): 13% is member handler time in no listed step, in
  session requests whose wait the probes do not cover; 3% is outside any RPC.

The dual member counts and ordering were compared in detail only for the direct
renames. Why several dual mounted operations are slower than split was not examined.

## Cross-group rename by who runs it

Same-name-absent `rename()` of a file between two LOCAL directories in different
groups, direct client, one worker, 200 repetitions. "One" is split, "both" is dual,
"neither" is a third placement (`run.py tree n1 neither direct`, M1 leads G0, M4
leads G2; M1 hosts only G0, so it forwards the whole operation to M2, which leads
nothing). The neither run was added later the same day with a rebuild of the same
product source.

| | Leads both | Leads one (G2) | Leads neither |
|---|---|---|---|
| PREPARE proposals, G0 + G2 | 4 + 4 | 4 + 4 | 4 + 4 |
| PREPAREs forwarded | 0 | 4 (G0) | 8 |
| PREPARE commits waited for in turn | 1 (all 8 share a fsync) | 5 (4 forwards, then 1 shared fsync) | 8 |
| us per forwarded PREPARE | none | 2023, 3968, 3746, 4414 | 4515 to 7939 |
| DECIDE (one, on a coordinator picked by hash of the transaction id) | local | forwarded in 48% | forwarded always |
| RESOLVE (one per group) | 2, sharing one fsync | 2 in turn, 1 forwarded | 2 in turn, both forwarded |
| Commits on the reply path | **3** | **8** | **11** |
| Handler p50 ms (indication) | 16.7 | 35.4 | 86.3 |

The forwards are strictly sequential: each starts after the previous reply. A forward
costs one whole commit at the other leader; getting the request there and back is
under 0.1 ms (concurrency series). The us values are medians in the most frequent
order. The neither run's disk was slower (its same-directory rename ran at 22/s
against 30/s in the split run), so compare its counts, not its times.

**Why four per group.** `host_rename_txn_prepare` (`src/server/raft_host.c:28151`)
proposes one PREPARE command per row the rename changes, and each group holds four:

| Source directory's group | Destination directory's group |
|---|---|
| delete the old name | put the new name |
| bump the source directory's change sequence | bump the destination directory's change sequence |
| source directory inode: mtime, ctime, entry count | destination directory inode: mtime, ctime, entry count |
| moved file's inode: parent, ctime (the file's inode was in this group in every run) | retry receipt, so a resent request gets the first answer |

Same directory is 6 (one directory, so one sequence and one directory inode). The
timestamp path sends its PREPAREs for one group as a single TXN_BATCH entry
(one forward, one commit); rename's PREPAREs do not go through that batch.

## Sequence tables

Columns: "order" is relative to the row above (`seq` = starts after it ends,
`with` = shares its wait). "reply" = the system call's return waits for it.
M1 leads G0, M2 leads G2. A ReadIndex row marked "leader" is a heartbeat round to a
quorum; "follower" is a request to the leader, its round, then a local apply wait
(under 1 us here). A "commit" is append, log fsync, replication and quorum; its
internal split was not measured.

### (a) rename(), same directory, direct client (199 of 200 in this order)

| # | Step | Where | Order | Reply | us |
|---|---|---|---|---|---|
| 1 | LOOKUP destination name (ENOENT), 1 ReadIndex leader | client to M1 | first | yes | 205 |
| 2 | RENAME_AT RPC, containing 3 to 8 | client to M1 | seq | yes | 13251 |
| 3 | ReadIndex G0, leader | M1 | seq | yes | 96 |
| 4 | 6 PREPARE appends, one shared fsync | M1 | seq (the 6 `with` each other) | yes | 1750 |
| 5 | wait apply | M1 | seq | yes | 337 |
| 6 | commit DECIDE, wait apply | M1, G0 | seq | yes | 3046 + 352 |
| 7 | commit RESOLVE, wait apply | M1, G0 | seq | yes | 3704 + 213 |
| 8 | ReadIndex G0, leader (attributes for the reply) | M1 | seq | yes | 64 |
| 9 | GETATTR parent, 1 ReadIndex leader | client to M1 | seq | yes | 75 |
| 10 | TXN_RETIRE (batched, 0 to 0.07 per rename seen) | M1 | after | no | |

### (d) rename(), two directories in one group, direct

As (a) with 8 PREPAREs in step 4 (1769 us, then apply 2703), RESOLVE as one
TXN_BATCH of 2, and two GETATTRs in step 9 (one per parent). 3 commits.

### (c) rename() across groups, direct, split leaders (119 orders; which group coordinates varies)

| # | Step | Where | Order | Reply | us |
|---|---|---|---|---|---|
| 1 | LOOKUP destination name, ReadIndex G2 leader | client to M2 | first | yes | 222 |
| 2 | RENAME_AT RPC to M1, which forwards the whole operation | client to M1 to M2 | seq | yes | 35524 |
| 3 | ReadIndex G0, follower | M2 asks M1 | seq | yes | 197 |
| 4 | ReadIndex G2, leader | M2 | seq | yes | 94 |
| 5 | PREPARE 1 of G0: forward, commit | M2 to M1 | seq | yes | 2023 |
| 6 | PREPARE 2 of G0 | M2 to M1 | **seq** | yes | 3968 |
| 7 | PREPARE 3 of G0 | M2 to M1 | **seq** | yes | 3746 |
| 8 | PREPARE 4 of G0 | M2 to M1 | **seq** | yes | 4414 |
| 9 | 4 PREPAREs of G2, one shared fsync | M2 | seq (the 4 `with` each other) | yes | 4430 |
| 10 | wait apply G0, G2 | M2 | seq | yes | 0 + 1060 |
| 11 | commit DECIDE on the coordinator group (G2 local, or G0 forwarded) | M2 | seq | yes | 3823 |
| 12 | RESOLVE G0: forward, commit | M2 to M1 | seq | yes | 4640 |
| 13 | RESOLVE G2: commit | M2 | **seq** | yes | 3879 |
| 14 | wait apply | M2 | seq | yes | 118 |
| 15 | ReadIndex G0, follower (reply attributes) | M2 asks M1 | seq | yes | 123 |
| 16 | GETATTR old parent | client to M1 | seq | yes | 87 |
| 17 | GETATTR new parent | client to M2 | seq | yes | 81 |

**Dual leaders** (103 of 200): no forwards; ReadIndex G0 and G2, then all 8
PREPAREs under one fsync (2101 us, apply 1365), DECIDE (4117), both RESOLVEs under
one fsync (4786), ReadIndex, two GETATTRs. 3 commits.

### (b), (c), (d) through a mount

The member sequence of RENAME_AT is the direct one. Around it (169 of 200 for the
same directory; times from that series):

| # | Step | Sent by | Order | Reply | us |
|---|---|---|---|---|---|
| 1, 2 | kernel LOOKUP of each directory name under `/` (routed to M2, a G0 follower) | FUSE LOOKUP x2 | seq | yes | 549, 262 |
| 3, 4 | kernel LOOKUP source name, destination name | FUSE LOOKUP x2 | seq | yes | 187, 132 |
| 5 | GETATTR old parent (permission check) | inside FUSE RENAME | seq | yes | 108 |
| 6 | LOOKUP source name (which inode; sticky bit) | inside RENAME | seq | yes | 88 |
| 7 | GETATTR new parent (permission check) | inside RENAME | seq | yes | 65 |
| 8 | LOOKUP destination name (sticky bit, victim) | inside RENAME | seq | yes | 62 |
| 9 | RENAME_AT | inside RENAME | seq | yes | 13875 |
| 10 | GETATTR parent (two when the parents differ) | inside RENAME | seq | yes | 81 |

### (e) chmod() through a mount (197 of 200)

| # | Step | Where | Order | Reply | us |
|---|---|---|---|---|---|
| 1, 2 | kernel LOOKUP directory, file | M2, M1 | seq | yes | 588, 224 |
| 3 | GETATTR file | M1, ReadIndex | seq | yes | 163 |
| 4 | barrier view (session read) | M1, ReadIndex | seq | yes | 115 |
| 5 | **barrier begin: commit SESSION** | M1, G0 | seq | yes | 1946 |
| 6, 7 | barrier view; GETATTR | M1, ReadIndex each | seq | yes | 66, 59 |
| 8 | SETATTR: ReadIndex, **commit SETATTR** | M1 | seq | yes | 3509 |
| 9, 10 | GETATTR; barrier view | M1, ReadIndex each | seq | yes | 56, 47 |
| 11 | **barrier end: commit SESSION** | M1, G0 | seq | yes | 4222 |

### (f) utimensat() setting mtime, clean file (108 of 200)

Rows 1 to 7 and the three rows after SETATTR are those of chmod (SESSION commits
1958 and 7948 us). SETATTR (15345 us) goes to M1, which forwards the whole
operation to M2:

| # | Step | Where | Order | Reply | us |
|---|---|---|---|---|---|
| 1 | ReadIndex G0, leader, then forward the operation | M1 to M2 | first | yes | 34 |
| 2 | ReadIndex G0 follower, twice | M2 asks M1 | seq | yes | 90, 63 |
| 3 | ReadIndex G2, leader | M2 | seq | yes | 168 |
| 4 | commit TXN_BATCH of 4 PREPAREs (forwarded), wait apply | M2 to M1 | seq | yes | 3621 |
| 5 | commit DECIDE (forwarded) | M2 to M1 | seq | yes | 3666 |
| 6 | commit RESOLVE (forwarded), wait apply | M2 to M1 | seq | yes | 4473 + 629 |

### (f) utimensat() with data written first

- **Existing file** (4 KiB `write()`, fd open): the `write()` had already published
  before it returned (REPORT_CHUNKS inside the FUSE WRITE), so `utimensat()` is the
  clean sequence with 5 PREPAREs instead of 4.
- **New file** (`O_CREAT|O_EXCL`, 4 KiB `write()`, fd open): the publication happens
  inside the `utimensat()` call. In order: lookups and GETATTR; barrier session
  commits; GETCHUNKS; commit PUT_TICKET_ADMIT (7.5 ms); REPORT_CHUNKS to M2, which
  forwards commit REPORT_PUBLISH to M1 (6.4 ms); commit SESSION; commit
  PUT_TICKET_SETTLE and further SESSION commits on G0 and G2, partly in parallel
  (up to 23 ms); then GETATTR, SETATTR as above (28 ms), GETATTR, barrier end
  (14 ms). 98 orders in 200; the full 146-row trace is not reproduced here.
- The probe at the client's "is there unpublished data" test just before SETATTR
  read false in every call of both cases: it had been published by then.

### (g) comparison operations

| Operation | Sequence on the reply path (us) | After the reply |
|---|---|---|
| open(O_CREAT\|O_EXCL) | 2 kernel LOOKUPs; GETATTR parent; CREATE_RETAINED probe, answers BUSY meaning "no receipt, here is the shard" (72); CREATE_RETAINED submit: ReadIndex, commit CREATE (1872); commit SESSION registering the open (4376) | one SESSION commit on G0, one on G2 |
| unlink() | 2 LOOKUPs; GETATTR; UNLINK: ReadIndex, commit UNLINK_GUARD (2080) | none seen |
| mkdir() | 2 LOOKUPs; GETATTR; INODE_CREATE to M2: ReadIndex G0 follower, commit CREATE forwarded to M1 (2313) | none seen |

## Eight clients at once

Separate `efs-bench` processes, 400 renames each, no pause, disjoint directories.

| Case | 1 client /s | 8 clients /s | Handlers in flight, mean (peak) | Handler p50 ms, 1 to 8 | Mutex wait ms per rename at 8 | Retries |
|---|---|---|---|---|---|---|
| across groups, split | 13.5 | 30.3 | 7.64 (8) | 70 to 247 | 1.83 | 0 |
| across groups, dual | 24.5 | 96.9 | 7.15 (8) | 40 to 72 | 1.43 | 0.002 extra handlers |
| same dir (8 different dirs), split | 30.2 | 125.8 | 7.91 (8) | 33 to 60 | 0.93 | 0 |
| same dir, dual | 30.3 | 109.2 | 6.64 (8) | 32 to 58 | 1.32 | 0.010 extra handlers |

With the probes silent (split): 13.4 to 29.2 and 29.7 to 123.0, so the logging did
not shape the result.

- No client retry pause, no failed apply verdict, and the only error reply was the
  expected ENOENT of the destination lookup.
- The largest mutex wait is `h->mu` in `host_command_cohort_flush`
  (`src/server/raft_host.c:21670`), 0.7 ms of a 252 ms mean handler (split).
- Across groups, split, ms per rename from 1 to 8 clients: forwarded G0 PREPAREs
  30.8 to 89.6; wait apply G2 3.5 to 42.3; wait apply G0 0.4 to 22.4; forwarded
  RESOLVE 8.2 to 22.5; follower ReadIndex 0.3 to 19.2. A forwarded proposal spends
  8.3 to 22.9 ms **inside** the other leader and under 0.1 ms getting there and
  back, so it is the commit that slows, not the connection. The forwarded ReadIndex
  is answered in 0.13 ms; its cost at 8 is the local wait to apply.
- Why the chain is serial: `host_command_cohort_flush` shares one fsync only for a
  leading run of entries whose group this member leads; for any other group it takes
  one entry (`raft_host.c:21689`) and the proposal is forwarded and waited for. The
  RESOLVEs in `host_txn_commit_ex` (`raft_host.c:22279`) go through the same flush.
  [K243](../k/K243.md) removed the serial PREPARE waits for led groups only.

The cluster-side ceiling Codex saw with eight mounts (175 to 232 renames/s) was not
reproduced as a lock here. This run cannot rule out something that only appears on
ORCD (RDMA, one disk per member, their directory set).

## Candidates for removal, by time on the reply path

Times are split-placement medians. This lists what each step protects; it proposes
no design.

| # | Step | Time | What it guarantees today | What breaks without it |
|---|---|---|---|---|
| 1 | New file's data publication inside `utimensat()` (admit, publish, settle, session commits) | most of the 88 ms this call takes beyond the clean-file case (115 against 27) | The data's publish lands before the new mtime (`namespace.c`, comment in `efs_fuse_utimens_ino`) | A later publication overwrites the mtime the caller set with the write time (`write(); futimens(); close()` shows close time). Which of the individual commits are needed was not examined |
| 2 | Cross-group rename: 4 PREPAREs of the non-led group one after another | about 14 of 40 ms | Every participant has durably recorded its intent before DECIDE | Removing a PREPARE breaks atomicity: `rename()` could leave both names or neither. The need is that all are applied before DECIDE; whether anything also needs them one at a time was not established |
| 3 | `chmod()`/`utimensat()`: the two barrier commits (`fuse_setattr_held`, `efs_metadata_begin`/`end` in the client) | 6 of 12 ms; 10 of 27 ms | Other mounts' cache rights on the file are recalled and held off while the attributes change ([K236](../k/K236.md)) | Another mount could go on serving old attributes, or publish buffered writes over the change |
| 4 | RESOLVE committed before the reply (two, serial, across groups) | 3.9 ms; 8.5 ms across groups | The new names are in place in every participant's rows when `rename()` returns | A `stat()` or `open()` right after, from any mount, could meet an unresolved intent and have to wait or get EBUSY. How each reader handles that was not traced |
| 5 | `open(O_CREAT)`: commit that registers the open | 4.4 of 7.1 ms | Every returned descriptor holds a server lease (`open.c`, `efs_open_acquire_fileid_run`) | An `unlink()` elsewhere could free the inode while this descriptor still reads and writes it |
| 6 | DECIDE commit | 3.0 to 4.4 ms | It is the commit point | `rename()` returns 0 and recovery later aborts it |
| 7 | PREPARE under one fsync (the led group) | 1.8 to 4.4 ms | As row 2 | As row 2 |
| 8 | Client round trips around a mounted rename: GETATTR and LOOKUP before (4 RPCs), parent GETATTR after; 4 kernel LOOKUPs | about 1.5 plus 0.1 to 0.2 ms | EACCES on a parent without write and search permission; EPERM under the sticky bit; the destination inode being replaced is the one the request names (K126); `stat()` of a parent after `rename()` shows the new mtime/ctime (`ops.c:2233`) | Those errnos or that stat result. Whether the member would refuse the same cases by itself was not checked. The kernel LOOKUPs are the kernel's, not the client's |
| 9 | Root-directory LOOKUPs routed to a follower | about 0.2 to 0.5 ms each | Nothing by itself; the follower answers correctly | Nothing; the leader could answer them without the extra hop |
| 10 | ReadIndex before the transaction (one per group, K121) | 0.03 to 0.2 ms each | The member has not been deposed and its rows are current | A deposed leader validates the rename against, or a lookup returns, a name that was already renamed or removed |
| 11 | ReadIndex after commit, for the reply's attributes | 0.06 to 0.12 ms | The reply's inode attributes are current | The client could cache attributes older than its own rename |

## Not checked

ORCD, RDMA and separate disks per member; the split of a commit into leader fsync,
replication, follower fsync and apply; HASHED directories; rename over an existing
destination; renaming a directory; three-member topology; eight separate mounts.
The client mount ran with FUSE debug logging and the probes, which add some client
time.

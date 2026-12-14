# Notes and conclusions for the tech lead, Dec 14 2026

From the session "fable questions" (a fork of the user's session). The user asked on Dec 14 that these notes go into git. They restate what was sent to the tech lead by message; where a message and this page differ, this page holds. Figures from sessions and from the Codex agents are theirs and were not re-measured.

## 1. User decisions and rules of the day

| Item | The user's words | What holds |
|---|---|---|
| [D131](../decisions.md) | "Accept for 1.0" | Bytes a mount keeps after `fsync()` or `close()` returned `EIO` may be stored later (L41). Not covered: a `read()` that does not return the bytes, discarded bytes that reappear (D128), the STALE discard (D86). |
| [D132](../decisions.md) | "yes to your recommendadton"; "codex" | The release of the K365 patch is decided after codex-4's report from a real cluster. codex-1 runs the power-loss and full-device tests on efs1, efs2, efs3, and the physically full store for [K356](../k/K356.md). |
| [D133](../decisions.md) | "Yes, plan for 1.1" | For 1.0 a killed client blocks other clients' appends, truncates and overlapping writes to a file it had open until an operator fences it. Automatic expiry is [K402](../k/K402.md), alpha 1.1. |
| [D134](../decisions.md) | "we use the tracker to decide what's free and what not" | The tracker alone decides hosts and clusters. The run book's table is a record. My rule of Dec 13 (the table decides) is withdrawn. |
| Host standard | "we have a 99% standard, the least possible exceptions, as much as possible it always works the same on al nodes" | A wrong host fact is corrected in the tracker; no host gets an exception to settle a conflict. The fcstor differences are the known ones. |
| Until Wednesday | "wed morning, we have access to other hosts again. then we check what the status is of the background jobs that are running. until then, i will only review with you the 4x codex agent's work" | Section 7. |
| Sessions | (to the tech lead) "dont start new sessions until thursday" | No new sessions or cards until Thursday; linked sessions are reused. |

## 2. Rules I set today, in force

1. Every landing that changes bytes on the wire takes the next protocol number. "One bump for several formats" is withdrawn.
2. A product change in threaded client code lands only after tsan on a host that has it. A missing libtsan means another host. NOTRUN is never a pass.
3. A tsan toolchain entry that is NOTRUN on every base and untouched by the change (`tsan_tsd_destructor`, [K343](../k/K343.md)) does not hold a landing. It is recorded as NOTRUN and must run on amd in the candidate gate.
4. A claim that a retry "never succeeds" carries, per retry, which members were up and who led each group. Without that it is not passed on.
5. Gate scripts take the RDMA device and address from the tracker and set `EFS_RDMA_DEV`. Until [K404](../k/K404.md) lands, a result names an RDMA device only when `EFS_RDMA_DEV` was set in that run.
6. A cell cited for "clean unmount" is `fusermount3 -u` returning 0 while `efs-fuse` is alive, then the process exit code. A test that kills `efs-fuse` and finds the mount point gone is never cited for unmounting.
7. No scheduler or switch counters from a stubbed unit. They say nothing about a mounted run.
8. In a shared directory, list first, then remove by exact name. The ORCD home is one directory shared by every ORCD host, so `~/efs/src` is shared too.

## 3. Rulings by row

### K403, new, blocks yes

- Finding: after one `fsync()` or `close()` returned `EIO` for bytes the servers refused, every later `write()` and `fsync()` on that file from that mount returns `EIO` until the file system is mounted again. That holds after `close()` and `open()`, for any range, after another mount wrote the file, and after `ftruncate()` to 0. Other files are fine and no wrong bytes are read. xefs3, 3 of 3, the hook fired once.
- Why it blocks: D86 and L42 state the opposite (a retried `fsync()` returns 0, as on Linux), and no call short of unmounting recovers the file.
- Fix direction: the stuck give-up ends the way the D86 route does: bytes discarded, the file's rights given back, no unresolved error left once the failing call has reported it. No timer.
- Conditions for the go: red on devel and green on the branch for the five cells plus "retried `fsync()` returns 0 and `read()` returns the stored bytes"; the cells of [K190](../k/K190.md), [K382](../k/K382.md), [K217](../k/K217.md) and [K201](../k/K201.md) green by name on the same head; tsan; the route of a span whose fragments are lost stated by source as taking the same exit; one by-source answer on why "unresolved" exists for this route.
- Scope: [K201](../k/K201.md)'s cut stands (a give-up with the lost byte past the published size answers `EIO` until a truncate). Three cells are owed for an appender in that state: `write()` at the size `stat()` returns, the same through `O_APPEND`, and `write()` beyond the size. If the first two answer `EIO`, an appending program is stuck in the same way; I rule on the cells.
- L42's text stays. If the fix does not fit 1.0, the limit goes to the user as a question in POSIX terms.
- A removed file whose `fsync()` or `close()` returns `EIO`: K102's shape (another mount removed it), accepted.

### K397

- The three owed cells are accepted: during the outage `open()` returns `EIO` after 30 s; a reopen after the members return gives the 9 bytes on both mounts (4 of 4); members returning 30 s into the unmount wait leads to stored bytes and exit 0 (3 of 3). D131's scope is met.
- The follow-up's tsan is closed (base and head equal, 132 run).
- `stat()` failing after 16.3 s: I withdraw the no-quorum arm. D64 excludes more members down than the promise covers, and P22 already publishes 16 to 38 s without quorum. The time is recorded on [K204](../k/K204.md).
- Still to run: one member stopped for 20 s, a file with unwritten-back bytes, then `stat()`, `open()` with `read()`, and `write()` from the caller. Any error is a defect, blocks yes.

### K398 fence

- No landing word yet. Owed: the gates on the merged head, and two cells (a re-format to fewer members on the same addresses, where my majority trigger never fires, and where the test's 104 s go).
- The three by-source answers are accepted. A mount cannot run without an identity (`efs_membership_valid` refuses a record without a cluster), so the kept-connection case does not exist and no gate re-check is built.
- The RDMA runs on fcstor005 stand as results on the RDMA transport. Which device carried them is not shown: the log line names the default device.

### K387 ordered checkout

- The change at `claude/k387-ordered-checkout` a32956657 is right as written (connections taken in node-id order; send and reply loops untouched). Landing word after the reruns on the merged head are green.
- Wording: "PUT takes its connections in node order". Hold-and-wait is not closed while the GET pair takes its second connection in fragment order.
- Next small landing from the same session: the same order for the GET pair, with one list on the page of every site that takes a pooled connection while holding another, each marked ordered or single.
- A full local pool classed as a hard member failure stays a separate item.
- When ordered checkout lands, I pass the commit to the user for codex-3's cap-16 rerun.

### K388 and K392

- The d3 landing (devel 2eaa8c7b0) is accepted. The clearing head is looked at when it is handed over. Three page lines are still owed: which holds the order rule needs, the close cell must not pass empty, write-back cache off.
- [K392](../k/K392.md): `py_compile` on Python 3.9 is done. It stays VERIFY until the next candidate gate.
- `k106_accept_starved` under tsan fails on devel 1 of 3 alone. Asked: a race report or the test's own assertion. By the cut rule a test red on devel inside a candidate group is a cut item either way.

### K404, new, alpha 1.1, blocks no

- The RDMA device follows the configured address. When that address's device cannot do RDMA, the product falls back to the first usable device without a log line.
- Fix: report the device per connection (first use of each device, once per process) with the reason for a fallback, and word the startup line as the default. No change to the choice and no refusal in 1.0.

### K339, K365, K401 (codex-3 round 5)

- Corrections to the round 4 note: "one mount stays near 1.6 GiB/s because of the client" is not shown, since the stand-in server shapes the numbers (one poll loop, cost doubling from 31 to 216 sockets). "Cap 32 beats 64" is withdrawn for the same reason.
- Stands: unpaced stock costs 2.8 CPU-s per GiB against 1.2 when paced or with hash placement; 1.30 of the excess is charged to the PUT-pool workers.
- [K365](../k/K365.md) with the cursor read gate: 64 KiB writes +87%, +26%, +9%, +2% at 1, 2, 4, 8 writers; 4 KiB writes +14% to +54%. The stand-in runs no metadata, so the REPORT question at 4 KiB stays with codex-4.
- [K401](../k/K401.md): a one-cursor gate fixes random reads and costs strided reads and two streams on one descriptor. It needs several cursors before it is a candidate.

### Other

- libfuse's lazy detach when `efs-fuse` ends while still mounted: standard libfuse behaviour, no row. Owed by source: whether `efs-fuse` ever ends by its own decision while mounted, and what a program holding an open file then gets, for the operator guide.
- [K399](../k/K399.md): the step-down is not accepted yet. First the heard stamp and a counted "would step down" line with no behaviour change, proven on a mount and counted in three series.
- [K372](../k/K372.md): the "never creates a file again" finding is retracted. One cell is added to its red-before: with group 2 down, `open(O_CREAT)` answers `EBUSY` after about 36 s in some clusters.

## 4. Tracker changes I made

On the user's word ("yes do all that"; "Yes, drop the clause"), after a read-only look at the hosts:

- The link of rule LIVE-DATA1 to fstor007 is removed; none of its paths exist there.
- LIVE-DATA1's text no longer names `/data1/efs/src`. On node9901 that path is an empty directory from Dec 11 and on node9900 it is absent. The rule still protects `/data1/efs/n1` to `n4`, `/data1/efs/mnt`, `/data1/efs/orcd-mini-mnt` and `/data1/efs/releases`. Both nodes keep the standard source path.
- Not changed: `rdma_dev` on fcstor005. `mlx5_2` is correct (InfiniBand, 200 Gb/s, carries 172.16.223.59); `mlx5_0` is the 25 Gb/s Ethernet port. My earlier claim was wrong.

## 5. A rule breach, for the record

The by-hand session removed trees under `~/efs/src` on fcstor005 by the patterns `*-tsan` and `*-k398san`, and `byhand-*` directories under `/data1` and `/tmp`, without listing them first. The K387 and K388 sessions found their trees intact. Four trees with codex-4's naming were present afterwards; codex-4 has a line from the user to check the rest. The session lists what it removed on its page.

## 6. Owed to me

- K398: for the landing word, the gate readout on the merged head and the RDMA re-format cell with `EFS_RDMA_DEV` from the tracker. Not holding the landing but holding the row at VERIFY: a re-format to fewer members on the same addresses with a mount left up, where the majority trigger may never fire; if red I change the trigger in a second landing. The test's 104 s are a budget question only.
- K403: the by-source answer on "unresolved", the mounted run of `claude/k403-latch`, the three appender cells.
- K397: the one-member 20 s cell; part 2.
- K387: the GET pair in node order and the list of sites (the PUT order is landed).
- K388: the clearing head with its three page lines; the answer on `k106_accept_starved`.
- K399: the would-step-down counts and the unit.
- K372: the source trace and the red-before with the outage cell.
- K342 and K300: the loop arm and the gap table on a head with K397 parts 1 and 1b.
- By source: whether `efs-fuse` ends by its own decision while mounted.

## 7. Until Wednesday morning

- The user reviews only the four Codex agents' reports with me. I bring them no other question unless work stops without it.
- Decisions that need the user are collected in one list for Wednesday. On it so far: a second published port per member (K387 and [K395](../k/K395.md)), "restart beside members that accept nothing" as a 1.0 limit, connection ceilings, removing the port 1981 stores once codex-2 reports their sizes, K403 as a limit only if its fix does not fit 1.0.
- Wednesday morning: one list per unreachable host with the run, its screen name, where its done line and summary are, and the tracker hold that belongs to it. Nothing there is released or cleaned before it is checked.
- All host work until then goes to ORCD hosts through the helper, by the tracker.

## 8. The Codex agents

| Agent | Hosts | Work | State |
|---|---|---|---|
| codex-1 | node9900, node9901 | [K351](../k/K351.md) round 8; then power loss, full device and the K356 full store on efs1-3 | round 8 running; the VM items wait for the VMs |
| codex-2 | fcstor007-010, fstor007 as client | storage round 4 (K379 first) | running |
| codex-3 | xorinox | [K339](../k/K339.md) round 6: the stand-in first, a gate with several cursors, the PUT pool, REPORT counts with K365 | block given; xorinox is not reachable from the current network |
| codex-4 | fcstor003, fcstor011-013 | K365 on a real cluster | no report yet |

## 9. Later the same day

- The user: "aside from orcd, start things inside screen as always, the mac's VMs are available, efs1-3". efs1, efs2 and efs3 run on the Mac (aarch64, 4 CPUs each) and answer from any network; xefs1-3 do not until Wednesday. They are taken through the tracker; D132's assignment to codex-1 stands. Correctness cells only: they are too small for rate figures.
- codex-3 does not restart round 6 on those VMs (4 ARM CPUs against 16 on xorinox; figures would not continue rounds 4 and 5). It prepares the code parts and measures on xorinox on Wednesday.
- K387 ordered checkout landed (devel 8f6b8fd79); accepted, conditions met. That commit is the base for codex-3's cap-16 rerun.
- K388 clearing (`claude/k388-noasync` 4525d9107), src diff read: landing word yes, on one condition. Devel moved under it, so: merge devel, then `make -i test` against devel with 0 differences and the K236 concurrent-shared-writes case and the order test green by name on the merged head.
- K388's order rule: the session's reading holds, not mine. The rule needs the kernel's WRITE, SETATTR and FALLOCATE holds for the length of a call; FSYNC and FLUSH are tripwires. [K400](../k/K400.md) must replace all three inside the mount before the flag returns. Owed on the page by source: the mount never sets FOPEN_PARALLEL_DIRECT_WRITES and write-back cache stays off. The K236 case stays in the candidate group on both kernels as the tripwire.
- `k106_accept_starved` under tsan, no race report in either failure:
  - devel: `fsync()` returned `EIO` after 32 to 35 s with one member not accepting. Not a D64 question. The defect is 30 s without progress while two of three members were healthy; that is the family of [K342](../k/K342.md) and K397 part 2. Recorded on K106 with the mount's give-up line; a cut item by the cut rule.
  - d3: the test's own step-down was refused ("target not caught up"). The test retries until the target has caught up, with no sleep and no raised bound.

## 10. codex-1, K351 round 8 (reviewed Dec 14)

Alpha 1.1; nothing blocks 1.0. The packed gate list in the [layout note](k351-layout-note-20261213.md) is not passed yet. Figures are codex-1's.

Three consequences for the packed design:

1. Preallocation is mandatory, and "written once" is the fastest state. Four writers on node9901, first writes: containers grown by the writes 26k fragments/s (below today's files at 33k); fallocated and unwritten 62k to 85k (one rotation of three never caught up); written once 85k. The cost of writing every byte twice during a first fill is unmeasured.
2. The index is unresolved. Resident: 107.4 bytes per fragment (32-byte entries at 30% occupancy), about 165 GB for a full fcstor member against the note's 74 GB. On disk: 0.19 bytes per fragment and 72 to 80 µs more on read p95, but only for keys range-sorted by container. Interleaved identities and the write side are unmeasured.
3. Start-up must not depend on inline records: 54 to 68 ms per container from inline records against 0.25 to 0.30 ms from a valid checkpoint table. At about 1.67 million containers per member that is 25 to 32 hours serial against 7 to 8 minutes. The design needs a bound on containers without a valid checkpoint.

Also:

- Five-minute arms on node9901: packed on prewritten slots 86k to 96k/s, today's files 32k to 34k at 4 writers and 49k at 16. That is the best case for packed (overwrite against file creation). Packed did not gain from 4 to 16 writers.
- K351's cause at scale, node9900, today's layout: one free piece of 4 to 7 blocks left per file for 7.5 million files; rate 3,470/s falling to about 850/s; first-write p95 0.36 ms rising to 9.9 ms at 28% used. node9901 shows none of it (0.004 pieces per file). The geometry difference is asked for.
- Frees at batch 64 and 1,024: files 23k to 28k/s with a barrier p95 of 3 to 44 ms; packed 57k to 69k/s with a barrier p95 under 0.1 ms. A packed free returns no space to XFS.
- The kill matrix (24 cases, no counted fragment missing) shows the rebuild logic, not durability. Power loss stays the gate item and is in the VM block, with a cut during first writes into unwritten containers.
- Gate list, B items: 1, 2 and 6 partly measured; 3 partly; 4, 5, 7, 8 and 9 open. The slot size D124 waits for (64 KiB slots with a record table) is still unmeasured.
- Round 9 block given to the user for codex-1: close node9901 without the replay; the VM items with K356's full store first; then an index for interleaved identities with its write cost, packed on node9900, the first-fill cost of each container state at 16 writers, reuse uncapped after churn, 64 KiB slots with a record table, the checkpoint bound and parallel rebuild, `xfs_info` of both stores.

## 11. Evening rulings, Dec 14

- K403 past the size: a second landing on K403, no new number, blocks yes with the row. After a give-up with the lost byte past the published size, `write()` at the size `stat()` returns, an `O_APPEND` write and a write leaving a gap all return `EIO` until `ftruncate()`, on devel and on the branch. D70's words are "a shorter file", and a shorter file takes an append. Invariant: the loss is returned as `EIO` once, on each descriptor that had bytes discarded; after that the file is a shorter file on that mount and all three writes store. A design note comes to me before code: what records that the loss was returned, what a second descriptor sees, how the K201 cells that pin "EIO until a truncate" are rewritten so K201's own invariant is still asserted, and one cell for the full-store route (space returns after `ENOSPC`).
- K403 below the size: red on devel 3 of 3, green on the branch 3 of 3. I read the src and give the word when its gates are green.
- [K397](../k/K397.md): one member stopped for 20 s (leader or follower, 3 runs each) gave no error. No D64 defect. Accepted.
- [K398](../k/K398.md): landing word given on two results, with no further look unless src changes: tsan on the K398 tree green, and `make -i test` on the final head merged with devel with 0 differences. The RDMA re-format on `mlx5_2` with the device named was red 3 of 3 on devel and green 3 of 3. K398's own src is unchanged since the head I read (ec99ba125). The fewer-members re-format cell holds the row at VERIFY after landing.
- `k211_turn_content` red 3 of 3 on devel: a cut item on K388 by the cut rule.
- node9900: the tracker knows the cluster there (orcd-mini, up, build 485c730cb02c, RDMA, members and mounts on node9900 and node9901), but no session holds it, so both hosts list as free. It is not codex-1's. Put to the user for codex-2. The K300 and K342 arm may run beside it while it is idle; its page names the neighbour and it touches none of its paths, processes or ports.

## 12. Late rulings and Codex reviews, Dec 14

User decisions and instructions:

- "Yes, delete them": codex-2 removes the 56 stores of the old port 1981 cluster, `/data1/{01..14}/k339-485c730c-14roots-03` on fcstor007 to fcstor010, by exact name. Nothing else under `/data1/NN`.
- "later on, make sure the tech lead's sub sessions, aren't starting any new work and dont continue current work after their last external commands finished." Passed to the tech lead: no new work in any sub-session; a running host command finishes, its result is read and summarised, the hold released, and the session stops.

Rulings:

- Placement breach: the by-hand session mounted EFS on fcstor011 and fcstor012, which are server-only (D117). I withdrew my acceptance of the one-member 20 s cell and of K403's red and green until the reruns on fcstor005 replace them.
- K388 on 6.19.14 aarch64 (efs2): every held route held. The close round passes with the list of running shared calls disabled, so no cell shows what covers `close()`. A follow-up, not a landing condition: a fault hold between the failed publication and the discard, and a close round that is red with the list disabled and green with it. K388 does not go to VERIFIED before that cell exists.
- efs1's `/data1` is 82% full with old trees of ours (`/data1/efs/w123` 15 G, `/data1/efs/src` 6 G). It has to be cleared, by exact name, before codex-1's three-VM test.
- The orcd-mini cluster on node9900 and node9901 is a leftover; nobody measures on it. codex-1 takes it down after the K342 hold on node9900 is released, stopping only its four members by pid.

codex-2, storage round 4 so far (codex figures; take-down checked by a read-only look):

- The port 1981 cluster is down: unmounted with `fusermount3 -u`, members stopped by pid, 56 stores (26.07 GiB) left on disk until the user's word above.
- [K379](../k/K379.md) on devel 83b0e32b4, real four-member cluster, split leaders: two runs passed the full hour, all 98,304 fragments gone within 7 s, eight files present at size 0. A third was clear at 40 minutes when the connection dropped. The run with both groups on one member and items 2 to 7 are still owed.

codex-3, K339 round 6 (codex figures):

- Two lines of mine after round 5 were wrong. A smaller connection cap is still faster with the stand-in on epoll (24 against 64: 6.1% with one writer, 3.7% with eight), so it is not the socket effect. And the unpaced writer's extra CPU (3.0 against 1.2 CPU-s per GiB) is not explained by hand-offs or an extra copy: copies are equal in both arms, the named wait sites cover about 3.7 of 33 to 45 switch-outs per write, about 23 are futex sleeps without a stack, and one notification per chunk did not help.
- Every byte is copied twice inside the client (into an upload snapshot and back into the cache image), paced or not.
- The ceiling stays "not separated": epoll changed the 128 KiB write rate by under 2% (1.66 GiB/s with one writer, 1.62 with eight), but the stand-in is still one loop at about 0.7 of a core.
- Read gate: with at least as many cursors as streams, interleaved reads on one descriptor go from about 110 to 65 to 68 µs; random reads cost 1 to 2% more GETs; strided reads do not move. No stock arm in that section. Sequential 64 KiB with one reader gains 39% at 26% more CPU; eight readers lose 7.5%.
- [K365](../k/K365.md) with the gate, one writer: 4 KiB +12%, 64 KiB +67%, 100 KiB +48%; records per REPORT rise (23.5 to 34.7 at 4 KiB, 50.6 to 157.6 at 100 KiB); 32 chunks per GiB are sent twice at 4 KiB. The real cluster (codex-4) still decides.

## 13. codex-4 on K365, codex-1 on the VMs, and rulings after the stop

codex-4, [K365](../k/K365.md) on a real cluster (codex figures; I recomputed the REPORT counts from its per-run rows). Conditions: fcstor011 to fcstor013 as members with one store each, fcstor003 as the only client, RDMA, base 51e7f8fa7 (before K387's ordered checkout and K388's d3), private libfuse 3.18.3, patch = round 5's `k365.diff` without the read gate, member logging on in both arms, five alternating pairs, 170 of 170 runs.

- One writer, new 1 GiB file, through `fsync()` and `close()`, stock against patch in GiB/s: 4 KiB 0.124 to 0.090 (slower in 5 of 5 pairs), 64 KiB 0.160 to 0.530, 100 KiB 0.157 to 0.590, 128 KiB 0.554 to 0.594 (3 of 5, unchanged), 1 MiB 0.508 to 0.621. The row's invariant holds with the patch: 64 and 100 KiB reach the 128 KiB rate.
- 4 KiB with 2, 4 and 8 writers: +4%, -17%, -23%. 64 KiB with 2, 4 and 8 writers: +152%, +84%, +40%.
- Why 4 KiB loses: the patch sends many small REPORTs. REPORTs that carry chunk records, per GiB, stock against patch: 147 to 447 with one writer, 175 to 1,989 with eight; records in each fall from 56 to 18 and from 47 to 4. Member CPU per GiB rises 35 to 80% (fcstor011: 5.5 to 10.0 CPU-s). At 64 KiB the same count is 102 to 99 with one writer and halves with more.
- My round 6 line "here it packs more" was wrong for 4 KiB; the stand-in runs no metadata service and showed +12% where the cluster shows -31%.
- Chunks sent twice: 32 per GiB at 4 KiB and 6 at 64 KiB with the patch, none on stock with one writer; stock also repeats with 4 and 8 writers (up to 239 in a run). Whether the replaced objects are freed was not measured.
- Correctness on a healthy cluster: 60 of 60 second-mount read-backs pass (overwrite, partial last chunk, holes, truncate under a writer, read and stat from a second mount, numbered appends from two mounts). No member was stopped and no publication failed in any run.

Ruling: K365 gets two go conditions. On the same cluster, 4 KiB with 1, 4 and 8 writers is not slower than stock, and REPORTs carrying chunk records per GiB are not above stock's. And the objects replaced by a second send are shown freed. The early send needs the grouping the row already names (K366). My recommendation to the user under D132: K365 stays in alpha 1.2.

codex-1, packed probe on efs3 and efs2 (chat summary, no written report yet): 22 abrupt guest resets, every acknowledged fragment verified after remount; at allocator exhaustion extending and preallocating return ENOSPC while overwriting an existing slot works, and writes resume after space is freed. A guest reset keeps the hypervisor and disk running, so it cannot show a missing flush; K351 gate item 9 is partly met. dm-flakey and dm-log-writes ship with the VMs' kernel as modules; codex-1 has the device-level form as its next item.

Rulings after the stop instruction:

- The acceptances withdrawn for the placement breach are restored on the fcstor005 reruns: K403 below the size (red on devel 3 of 3, green on the branch 3 of 3) and one member stopped for 20 s (6 of 6, no error).
- [K398](../k/K398.md), 6 old members re-formatted to 3 new: accepted as a finding. The mount sees no bytes or names of the new cluster and every call returns EIO, but no fence happens and a call takes up to 19 s to fail. The landing word is unchanged; the row goes to VERIFY, not further. Follow-up for Wednesday or later: fence on foreign answers from a majority of the members that answered in the round; one foreign member alone must not fence.
- The GET-pair branch (d74058558) and the close-cell branch (efc937b7f) are not agreed landings; both stay unmerged until Wednesday.
- efs1: ten landed source trees were removed by exact name before the cancel arrived; `/data1` went from 82% to 69%. `/data1/efs/w123` is not landed work and stays; it is the user's call.

## 14. codex-3 round 7 (source only), K403 first landing, stop list

codex-3, K339 round 7: a source report, no measurements before Wednesday on xorinox, base 8f6b8fd79.

- Sequential reads smaller than a chunk get almost no read-ahead on devel. The sequential-run state is per worker thread (`src/client/read.c`, `t_seq_ino`, `t_seq_next`, `t_seq_run`; I read those lines), and the next `read()` of the same open file may run on another worker. Codex figures from round 6: 175 accepted prefetch submissions per GiB on stock against 8,462 with the state on the open file. A second cause for [K401](../k/K401.md).
- K365's chunks sent twice: by source both a first object that reached metadata and one replaced before its REPORT are possible; which one happens is not known. The second kind is stored and never reported.
- The futex sleeps cannot be attributed from source; a per-call-site probe is prepared.
- The copy back into the cache image after an upload is needed as the code stands; sharing the snapshot is a design item for 1.2.

[K403](../k/K403.md), first landing: I accepted the rewrite of the `below` round in `tests/test_k201_mounted.py` (ec71de2e4) and gave the landing word on conditions. The round now pins: the `fsync()` that ran the REPORT returns EIO, the next returns 0, a second open description that was open at the loss gets EIO once, one opened later gets none, `write()` stores without a truncate, every `close()` returns 0. The four rounds with a lost byte past the stored size are unchanged. Conditions, on the final merged head: the `dropped` cell and `test_k403_write_latch` 3 of 3 by name; the K190, K382 and K217 cells by name; `make -i test` with 0 differences; tsan green; one by-source line on what "unresolved" is for. The second-landing design note was written after the stop and waits for Wednesday.

Stop list, complete as reported by the tech lead: five sessions stopped with nothing running and no holds; three finish a running command and then stop (K387's tsan on fcstor004, the K300/K342 series on node9900, the by-hand session's K398 and K403 gates on fcstor003 and fcstor005). K388's clearing landed in wave 851 (devel 6273da54c). Runs on amd, intel1 and xefs3 are read on Wednesday.

## 15. Evening: user decisions, Codex reviews, the message board

User decisions (recorded by the tech lead as D136 to D140 and on K365):

- "yes, we wait for wed": the K398 and K403 landings wait for Wednesday.
- Stores no longer needed are deleted by their owner, by exact name after listing. codex-1 took the orcd-mini cluster down and removed its four stores: 41.77 GiB back on node9900, 41.99 GiB on node9901.
- "Yes, plan for 1.2": [K365](../k/K365.md) stays out of alpha 1.0.
- The old RDMA tree on fcstor007 to fcstor010 (about 4 TB) may be deleted. "Delete W123": the W123 data goes too, on efs1, fcstor007 to fcstor010, fcstor003 and fcstor015. The code branch stays.
- "yes" to one more sentence on the tracker rule BUILD-ONCE: if the group's build host is held, build on a held host of the same group that is marked can_build, in a directory tagged with the commit. I made the change and read it back.

Tracker message board: the user has the Codex agents post reports to `/api/board`, and I review there. I tested two versions on a private copy with a scratch database. The second fixes the four gaps I reported (closing notes reach the author, a default recipient, names without case, a reply form). A background watcher polls my inbox. Evidence still goes to the tech lead by message.

codex-4, K365 follow-up (base c835f6c9420c, 4 KiB only so far; codex figures):

- The parked patch fails the go conditions again: one writer 0.134 to 0.087 GiB/s, four writers 0.265 to 0.217.
- Replaced objects are freed: on-disk fragment names matched against every committed base and live span, 0 unreferenced, 0 missing in both retained cases. That go condition is met.
- A pilot that groups records is faster than stock at 4 KiB (0.141, 0.403 and 0.346 GiB/s against 0.134, 0.265 and 0.26 at 1, 4 and 8 writers) but still commits 2.5 to 4.6 times stock's metadata entries per GiB.
- My instruction "no timer" was wrong in effect: the revised diff removes the existing 10 ms coalescing window. Corrected. Two go conditions added: committed entries per GiB per group and member CPU per GiB not above stock's; the time until a second mount sees a write not longer than stock's.

codex-1 (codex figures):

- VM durability: 22 guest resets plus one each in the two preallocated states, acknowledged equals verified in every row; dm-log-writes shows a FLUSH+FUA entry after the data and before the acknowledgement for 16 of 16 barriers; with dm-flakey discarding writes, the verification detects the loss. K351 gate item 9 is met at device-log level on a VM, not on hardware.
- K356 did not run: its own 512 MiB loop image is below the 1 GiB reserve, so efsd refused. My earlier line that efs1's full disk stopped efsd is unproven.
- Round 9, one arm: fallocated, never-written containers go from 61k to 98k fragments/s within about four minutes, the rate of a prewritten pool. Controls pending.
- node9900's `/data1` has a stripe unit of 8 blocks, node9901's 4; a 17-block fragment file leaves a 7-block or 3-block gap. The fcstor drives have none (I read fcstor004's).

codex-2: [K379](../k/K379.md) on 83b0e32b4, four trials on a real cluster including one with both groups led by one member: all 98,304 fragments gone at about 6 s, each member freed 24,576, `trunc_unswept=0`, free space back, still clean at 7,804 s. Its inventory lists 5,349 old directories, about 5.6 TB, on fcstor007 to fcstor010.

codex-3:

- Round 7 calibration: stock on the stand-in is to match codex-4's cluster rates within 5% before K365 is compared, with pass marks fixed in advance.
- [K358](../k/K358.md) on fcstor004, 3, 6 and 9 members on one host (board thread 1): about 1.6 ms per stripe in series (durable replacement 0.7 to 0.9 ms, survivor reads 0.4 ms, Raft clear 0.4 ms). The matrix had 64 or 256 missing stripes, one pass at most, so it cannot judge a parallel window; I asked for 16,384 or more. The marks to rebuild come from a key range in metadata.
- For [K378](../k/K378.md): rebuild PUTs fail with EFS_ERR_NET against a member that is already listening, 8 times in 60 stock runs (my count from its rows).
- For [K401](../k/K401.md) on real members: one 64 KiB sequential reader 0.22 to 0.41 GiB/s with the sequential state on the open file.

## 16. Late evening: board reviews, rulings, W123 removal

User decisions: "Yes, all hosts" (the W123 deletion covers every fcstor host where the data is found); "Yes, delete it" (2,251 GiB on fcstor004).

Rulings and corrections of mine:

- [K356](../k/K356.md): the exception the row was held open for has fired. On stores at their floor (three VMs, 6 GiB loop stores, reserve controlled, no-seed control passing), a writer started right after `unlink()` of a 1 GiB file returned failed in 2 of 3 runs: `write()`, `fsync()` and `close()` returned ENOSPC after 216 and 219 MiB; a retry at the failed offset succeeded 69.2 s after the `unlink()`, and a second mount verified every byte. By my own note on the row that case blocks alpha 1.0 until the user accepts a published limit; I asked. Mechanism (codex-1, from source and logs): the client's dirty-cache pressure wait ends after 30 s without buffer movement and a pending reclaim is not movement; the first deletion waits on GC passes. An earlier ENOSPC on 3 GiB stores was the reserve (runtime floor 1,280 MiB), not this.
- I withdrew my attribution of degraded acknowledgements to the floor: the control with 3 GiB free logged 82, the two failing runs 0 and 7. Evidence for [K393](../k/K393.md) and the long-call rows as "VM fixture, cause open".
- [K365](../k/K365.md): my instruction "no timer" was wrong in effect (it removed the existing 10 ms window); my "admit tickets ahead" variant is infeasible, because a ticket binds the chunk's digest and checksums at admission (codex-4). The excess commits are single `PUT_TICKET_ADMIT` entries, not REPORTs. Condition relaxed after the user's remark: committed entries within about 10% of stock's are acceptable when the rate gain is large. The corrected variant passes at four and eight writers (about 2x), not at one (17% slower, 7x entries). Visibility on a second mount: met.
- [K358](../k/K358.md): the per-pass cap (256) with the 1,000 ms gap after a pass is the first bound. Six members on one host, 16,384 missing stripes, five repeats: stock 361 stripes/s, capped with windows 425 to 495, cap lifted and serial 615.
- [K405](../k/K405.md), opened by the tech lead on my proposal: a returning member's local fragment check grows with the data on it (1.30 to 12.46 s for four times the rows, loss fixed).
- [K351](../k/K351.md): the packed layout passes its probe measurements (D124's proviso). fallocate is enough (three alternating pairs within 1%); the 64 KiB slot with a record table needs a mirrored table and then recovers 963 of 963; a bounded descriptor cache is enough; routing 5 to 11 B per fragment. Not measured: a real efsd, a physical power cut, compaction cost, write rate at a real fill level beyond the probe's speed. I withdrew the round 8 reading that written-once is the fastest state.
- [K403](../k/K403.md): `test_k217_dropped_read` `before` needs the same rewrite as K201's `below` round, and my look, before the landing.

Maintainability review (board threads 5 and 6, commit 04e3e12e6a36): codex-5 on product code, codex-6 on tests, scripts and docs. All findings accepted as candidates; the page follows when codex-6's follow-up is in. Two wrong-direction doc lines were fixed by the tech lead the same evening (AGENTS.md mount rule against D117; architecture.md against D129).

W123 removal (D140), by me: fcstor003 321 paths, 131,454 MiB; fcstor005 9 paths, 62,856 MiB; both verified clean and released. Open: fcstor004 (held by codex-3), fcstor014 and fcstor015 (refuse sessions), the hosts codex-4 and codex-2 hold.

A breach of mine: I ran a read-only inventory on fcstor004 after the tracker had refused my checkout, because I piped the checkout helper. The overlap was with the tech lead's own short hold. The helper now runs as its own call.

Not checked by me: gate outputs, the unit tests of K387 and K403, the code lines sessions cite for K403 and K404.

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

- K398: gates on the merged head and the two cells, then my landing word.
- K403: the by-source answer on "unresolved", the mounted run of `claude/k403-latch`, the three appender cells.
- K397: the one-member 20 s cell; part 2.
- K387: reruns on the merged head; then the GET pair and the list of sites.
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

Not checked by me: gate outputs, the unit tests of K387 and K403, the code lines sessions cite for K403 and K404.

# EFS alpha 1.0 — release notes (draft)

**Draft: alpha 1.0 is not released or qualified yet.** Use disposable data
on a trusted network. These notes describe the intended scope and practical
limitations; unresolved defects remain release blockers, not accepted limits.
Rows marked *proposed* still await a decision.
Limitations re-audited Nov 24 at devel `f6704c81d` against the decided K rows
and decisions D40 to D57 ([page](../status/2026-11/stage2-documents-20261124.md)).

[Alpha guide](../using/alpha-1.0-guide.md) ·
[Supported surface](../using/alpha-1.0-surface.md) ·
[POSIX subset](../using/alpha-1.0-posix.md) ·
[Decision register](../status/decisions.md)

## What alpha 1.0 is

A distributed file system with 2+1 erasure-coded data on 3 to 16 storage
nodes, two three-voter Raft metadata groups, a Linux FUSE client over TCP or
RDMA, background packing of small files, the `.efs` directory commands and
scratch expiry under a cluster expiry policy (off until an operator turns it
on with `efs-mgmt expiry-policy NODE:PORT cluster set on VERSION`, D43).
A cluster starts with `efsd ADDR:PORT STORAGE` on the first node and
`efsd --join [SEED] STORAGE` on the others, forms by itself at three
members and takes further nodes online. A stripe or packed segment
acknowledged with only two fragments is rebuilt when the missing node
returns (W154, K37); a member back from an unclean stop verifies its store
before it proves data durable again (K36); `fsync` with a member down
succeeds once two fragments of every stripe are proven durable and the
third is marked for rebuild (K35); a member that stops in order
acknowledges no fragment it still receives (K34). Fragment I/O is
`O_DIRECT` only and `.efs` follows the cluster commands-policy (D42).
Scratch expiry ships too (D43): files under an `efs-mgmt expiry-policy`
get a deadline, can be renewed and are removed when it passes; the
cluster expiry policy is off until an operator turns it on (L20).

## Limitations

### Protection, topology and membership

| ID | Limitation | Trigger | What the user sees | Reference |
| --- | --- | --- | --- | --- |
| L1 | 2+1 only; no two-loss protection on any cluster size | Two nodes lost or down at once | Stripes with fragments on both are unreadable; a metadata group that loses two voters stops | D36 (final contract deferred), D38 |
| L2 | Fixed metadata group count and placement: two groups of three voters; both on nodes 1–3 at N = 3, nodes 1–3 and 2–4 at N ≥ 4 | Any cluster | Nodes 5 and up hold data only; metadata work and leadership stay on nodes 1–4, and leaders are not balanced (W66); only nodes 2 and 3 hold both groups ([K379](../status/k/K379.md)) | D38 as amended Oct 22 |
| L3 | Packed small files are data and use the data ring across all N nodes | Small files after close | Packed segments land on every node; a node that hosts no group reads the pack object from a voter. The placement audit (B4) is NOTRUN | D37, D38, K28 |
| L4 | Supported range 3 to 16 nodes on distinct hosts (the qualified sizes are 3, 6 and 9 members on one host with private ports, D48 and [D60](../status/decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24); a production cluster still wants one member per host) | Fewer than 3 members, more than 16, or several members per host | Fewer than 3: the cluster never forms. A 17th joiner is refused: it logs `the cluster has the maximum of 16 members` and exits 1, and the 16 members keep working (finding F14, `tests/test_member_limit.py`). Several daemons per host are not independent failure domains. Qualification runs 3, 6 and 9 members on one host; distinct-host qualification is not claimed (A3, A4); see the acceptance matrix | `EFS_MAX_NODES` 16, K28, K33 |
| L5 | Online addition only; online removal deferred | A node is retired or lost for good | It stays a member, shown `DOWN`; its stripes stay degraded and `fsync` marks new ones degraded (L27); there is no remove or replace command | A13, D40 |
| L6 | No repair beyond rebuild on return | A node does not come back, or a fragment is lost or corrupt while all nodes are up | Nothing re-protects the stripe elsewhere; a second loss makes it unreadable. Rebuild runs for stripes and packed segments acknowledged with two fragments, and for fragments a returning member's verified recovery or the leader's audit found missing or torn, when that member is up (W154, K36, K37). A packed segment that lost two fragments is reported `unrecoverable` (`Protection: LOST`) and its files read `EIO` until rewritten or removed | K23, D40, W154, K37; W74 deferred |
| L7 | No sudden power-loss qualification | Host power-off or kernel crash | Not qualified: acknowledged writes may or may not survive. The restart runs the same verified recovery as after a crash (K36); what it cannot prove is dropped and rebuilt from the other members | W71, W123 (K23); D42 (F23); D55 (Nov 13: the W123 recovery feature stays deferred past alpha) |
| L38 | Space of deleted files can stay used after a power loss (known limit, [K380](../status/k/K380.md)) | Host power-off or kernel crash during a reclaim journal append, on a cluster of 4 or more members (see L7) | A member that does not host a deleted file's metadata group may keep that file's fragments after its journal rebuild: `statfs()` shows the space used, no call returns an error, and nothing in 1.0 clears it | Fable, Dec 13 |
| L27 | `fsync` with a member down leaves stripes without tolerance (decided D42) | A storage node down or unreachable | `fsync` and `fdatasync` succeed with two fragments proven durable, after marking the stripe degraded (the client log names each stripe); the stripe survives no further loss until the rebuild on return; with two of a stripe's nodes down they return `EIO` | K35 (D42), finding F22 |
| L28 | A node back from an unclean stop proves nothing until its verified recovery is done (decided D42) | A daemon crash, `SIGKILL`, forced exit (rc 3) or power loss, then restart | Until `sync-status` shows `recovery verified`, that node refuses COMMIT: `fsync` marks every stripe with a fragment there degraded and returns `EIO` for a stripe that needs it. Recovery proves the store (K36, D42), drops what it cannot prove and has it rebuilt from the other members; a write the crashed run acknowledged but had not committed is treated as lost on that node, except that a fragment from the earlier run counts when its durability barrier was proven durable before the stop (D49, [K110](../status/k/K110.md)); a bare PUT acknowledgement does not. A stop during the recovery leaves the store fenced (`server.sh stop` rc 4) until the next start verifies it. A recovery that fails leaves the node fenced; there is no repair or replacement for it (L5, L6) | K36; finding F23 |
| L29 | A clean client stop fails at the session revoke when fewer than a strict majority of the configured storage members seal it | `client.sh stop` or a clean unmount with a majority of the storage members down or stalled | One member down or stalled no longer fails the stop (K54 for a member that does not answer, K109 for one that answers with an error; D46 item 6). Below a majority the revoke fails closed at `phase=storage-fence`: the servers answer with the first non-sealing member's code, else BUSY; the client repeats only BUSY and NOT_PRIMARY for 15 s and then reports the call its deadline cut (`rc=-6` seen with two members answering `-15`), other codes (IO, NOT_FOUND) end it at once with their own; `client.sh stop` exits 1, the client exits, the session's leases and locks stay until enough members are back | [audit finding U4](../status/2026-10/docs-audit-20261025.md); `session_revoke.c`, `host_storage_fence_members` |
| L8 | Degraded state is shown to the operator only | One node down, degraded stripes or packed segments | `efs-mgmt status`: `Cluster state: DEGRADED`, `Degraded chunks: N`, `Degraded segments: M`, `Protection: DEGRADED` or `LOST`, exit status 1 with a member down. The mount and applications get no indication | W154, K37; finding F10 |

### Client and POSIX

| ID | Limitation | Trigger | What the user sees | Reference |
| --- | --- | --- | --- | --- |
| L9 | Linux FUSE client only | NFS re-export, macOS | Not supported; the `EFS_FUSE_EXPORT` switch is removed (D42) | W152 (user, Oct 22) |
| L10 | Read after fork (K10/W121) | A process forks while another of its threads has a read in flight on EFS, on a kernel without the FUSE direct-I/O page-pinning fix (upstream `738adade96b2`; the diagnosis host ran RHEL 9 `5.14.0-687.39.1.el9_8`) | The read succeeds but the caller's buffer keeps its previous bytes; a reread is correct. No EFS workaround in alpha; `posix_spawn` instead of `fork` avoids it | D40, [diagnosis](../status/2026-10/orcd-w121-fork-read-20261016.md), [K52 controlled reproduction and fork-free test launcher](../status/2026-10/k52-immediate-readback-20261028.md); application fork/read limitation remains |
| L11 | Shared mmap not supported (by design: the client opens every regular file with direct I/O) | `mmap(MAP_SHARED)` of an EFS file | `mmap()` returns -1 with `ENODEV`; `MAP_PRIVATE` works, and its changes stay private as POSIX says. On a local file system such as xfs the shared mapping works. The POSIX extras suite skips `mmap_write_read` for this reason, its one named skip | W104, D165 |
| L12 | `renameat2` flags not supported, *proposed* | `RENAME_EXCHANGE`, `RENAME_WHITEOUT`, `RENAME_NOREPLACE` onto a free name | `EOPNOTSUPP`, nothing renamed (`RENAME_NOREPLACE` onto an existing name gets `EEXIST`) | [POSIX P3](../using/alpha-1.0-posix.md#known-deviations) |
| L13 | `fallocate` limited, *proposed* | Any mode but 0 or `KEEP_SIZE` inside the file | `EOPNOTSUPP`; mode 0 extends with a hole and reserves no space | POSIX P4 |
| L14 | Extended attributes in `user.` only, *proposed* | ACLs, SELinux labels, `trusted.*` | `EOPNOTSUPP` | POSIX P5 |
| L15 | Special files, *proposed* | `mknod` of a FIFO, socket or device | `EPERM` | POSIX P6 |
| L16 | Unpublished writes die with the client, however long ago `write()` returned | The client process or host dies before the writes are closed, synced or drained; a partial chunk of a new file is sent only at `fsync()`, `close()` or when another mount looks | Those writes are lost (60 s after `write()` measured; Linux local filesystems write back within about 30 s). Another mount that looks sees the bytes, so this is not a visibility limit; an orderly `client.sh stop` drains or refuses | D28, [POSIX P10](../using/alpha-1.0-posix.md#known-deviations) |
| L17 | Bounded namespace operations | An operation with more than 144 metadata participants | Refused at once, atomically | D32 |
| L18 | `df` and `du` are logical | Any | `df` uses cached member capacity and usage, retaining an unreachable member's last figures; it can lag cleanup and is not an availability guarantee. `du` counts server-side chunks | D17, POSIX P8–P9 |
| L19 | Concurrent `O_APPEND` record loss: reopened Dec 13 ([K388](../status/k/K388.md); a 1.0 limit, fixed in 1.2: D155, D156, D157) | Concurrent buffered appends under load; and pwrite() beside another mount's O_APPEND write() | Reproduced Dec 13: read() returns wrong bytes after fsync() returned 0 on both mounts | D41 (K9/W87), K388 |
| L35 | `fsync()` or `close()` can report `EIO` for data that was stored (known case, accepted by the user Dec 13) | The metadata service takes longer than 30 s to apply the client's report of the file's written data (seen with seven mounts on one host and a saturated disk) | After about 30 s the call returns -1 with errno `EIO`. The data may still be stored and readable: the report can be applied seconds later, and a later `fsync()` of the same file can return 0 (the data was shown stored in 7 of 18 cases seen; the others likely stored or unknown). Frequency: 30 such errors in 72 seven-mount test runs on two 8-CPU hosts with one disk each (Dec 13). `close()` ends the same way, and a `SIGKILL` sent during the `close()` wait acts only when it ends, within about 30 s. This covers only a call whose 30 s went into the report: an `fsync()` `EIO` for any other reason is a defect, not this limit ([K347](../status/k/K347.md) is a known one). Only the errno is accepted: the 30-60 s such a call takes is still open ([K342](../status/k/K342.md), [K369](../status/k/K369.md)). A program should treat the outcome as unknown, not as data loss: read back or checksum the data, or repeat the write and `fsync()`. POSIX lets `fsync()` fail with `EIO` after an I/O error; here none occurred | [K370](../status/k/K370.md) (fix planned for alpha 1.3); [K342](../status/k/K342.md) |
| L36 | Slower `close()` tail for small files beside large writers (known limitation, the user Dec 13) | A storm of small-file creates and `close()` calls while four other processes each write 8 GiB (fcstor010) | `close()` returns 0 as before, but its p99 is 101-122 ms instead of 37 ms and its maximum 217-277 ms instead of 53 ms; the large writes finish about 14 % sooner. No error and no wrong result. POSIX sets no time bound on `close()` | [D120](../status/decisions.md), W53 (cause owed, alpha 1.3) |
| L37 | `read()` can fail at about 16 s while it waits behind a held-up `write()` (known limit, accepted by the user, [D125](../status/decisions.md)) | A `write()` to a file is held up behind a slow flush of that file, and a `read()` of two or more chunks of the range being written (the whole file with `O_APPEND`) waits for it | The `read()` returns -1 with errno `EIO` after about 16 s. POSIX allows `EIO` only for an I/O error; here none occurred, and nothing stored is changed or lost. The waiting `read()` cannot be interrupted, so a `SIGKILL` acts only when the wait ends. The K347 append-lock change (landed in wave 606, `59701eea1`) lets the `write()` it waited for go on and succeed after the `read()` has failed; K347 stays open for the other shapes. Not reproduced on a mount | [K347](../status/k/K347.md) |
| L40 | Asynchronous direct I/O completes one request at a time per thread (accepted by the user, [D129](../status/decisions.md)); the mount no longer asks the kernel for its async direct-I/O capability (K388) | libaio on an O_DIRECT descriptor | io_submit() returns when the request is done, so a thread's queue depth is in effect 1. Measured as put to the user ([D129](../status/decisions.md): fcstor006, one mount, fio libaio queue depth 16, 10 s cells, two runs, before to after): 4 KiB random reads about 8,000 to 1,050 IOPS with 1 job and 7,500 to 2,700 with 4; 4 KiB random writes about 2,480 to 1,260 with 1 job, unchanged with 4; 1 MiB about equal with 1 job, faster with 4. Buffered I/O and synchronous O_DIRECT read() and write() are unchanged. Planned to be restored in alpha 1.2 ([K400](../status/k/K400.md)) | [K388](../status/k/K388.md) |
| L41 | Bytes kept after an `EIO` from `fsync()` or `close()` are stored later (accepted by the user, [D131](../status/decisions.md)) | `fsync()` or `close()` returns `EIO` because the servers cannot be reached | The bytes are not discarded (except bytes the servers refuse for good, L42). The mount keeps them and stores them once the servers are back, with no further call from the program. A program that repeats an `O_APPEND` write after such an error finds the record twice. If the mount is unmounted before the servers are back, the kept bytes are lost (L16's class): umount returns 0 at once, efs-fuse keeps trying for a bounded time (its unmount drain gives up after 30 s without progress; that is the drain loop's own limit, not a bound on how long efs-fuse runs after umount returns: about 111 s was seen in K397's wave 810 run), then exits with status 1 and logs `UNMOUNT DATA LOSS` | [K397](../status/k/K397.md) |
| L42 | Bytes the servers refuse for good are discarded by the call that failed (the user's decision, [D86](../status/decisions.md)) | `fsync()` or `close()` fails because the servers refuse the mount's bytes for good (the file's state moved on without them, for example another mount's change), not because they cannot be reached | The call returns `EIO` and those bytes are gone: a retried `fsync()` returns 0 without storing them, and a later `read()` on this mount returns the stored bytes, not the refused ones. Another mount's `stat()` and `read()` see the stored size and bytes. Linux makes the same choice for a local file system after a failed `fsync()` | [K190](../status/k/K190.md), [K236](../status/k/K236.md) |
| L43 | Space returns late after `unlink()` on a full file system (accepted by the user, [D141](../status/decisions.md)) | `unlink()` on a file system that is full, then writes that need the deleted file's space | The space of the deleted file returns with a delay that grows with the amount deleted. Until it has returned, `write()`, `fsync()` and `close()` may return `ENOSPC` although the deleted file's space would be enough. Data already confirmed is not affected, and the same write succeeds on retry once the space is back. Linux file systems such as XFS free the space at once | [K356](../status/k/K356.md) |
| L44 | A file can appear after `open()` with `O_CREAT` or `mknod()` returned `EIO` while no majority of servers was reachable (accepted by the user, [D145](../status/decisions.md)); applies once K372's fix lands | A create is sent, no majority of the servers that hold the parent directory answers within the bound, and the call returns `EIO`; or the mount is unmounted before the servers answer the mount's cancellation of such a create | The call returned -1 with errno `EIO`, yet when the majority returns a server that still holds the request can carry it out: `stat()` of the name then succeeds, and a retry with `O_EXCL` returns `EEXIST`. If the mount is unmounted first, efs-fuse makes one last attempt to cancel, then exits with status 1 and logs a line naming the file and the operation. With a majority answering, a create that returned `EIO` leaves no file ([K372](../status/k/K372.md)) | [K372](../status/k/K372.md) |
| L45 | Endurance not repeated on the release head | Runs of hours: the 4 hour soak and efs-fuse memory under a steady loop | The last endurance run was on 3ecc1c370 (candidate 5, 4 h, PASS); it is not repeated on the release head and runs again at the beta tier ([D164](../status/decisions.md)) | K183, K198 |

### Product scope and operations

| ID | Limitation | Trigger | What the user sees | Reference |
| --- | --- | --- | --- | --- |
| L20 | Containers removed; expiry only through `efs-mgmt` | `EFS_EXPIRY=1`, `.efs` expiry options | efsd refuses `EFS_EXPIRY` and names `efs-mgmt expiry-policy NODE:PORT cluster`; the `.efs` commands reject expiry options. Expiry ships (D43), off by default; a deadline acts only while the cluster policy is on and its source folder policy enabled | D33, D37, D43, A2 |
| L21 | One export per cluster | Any | No export label, no second export | `efs-fuse`, `mkfs` |
| L22 | No authentication on the cluster ports (D45, user, Oct 28: none in any alpha release) | Any host that reaches a daemon port | Can run every `efs-mgmt` command, including mutating ones; keep the network trusted | Finding F12 |
| L23 | Same build everywhere; no upgrade in place | A peer or client of another build; a format change | The connection is refused; a format change needs a fresh format, no migration and no downgrade | AGENTS.md (no backward compatibility) |
| L25 | Full RDMA topology qualification across independent storage hosts remains open | RDMA with 3/4/>4 distinct storage hosts | Historical co-located gates do not qualify independent failure domains. Later distinct-host batches include scoped passes and unresolved failures; the complete candidate matrix remains open | W106, A2; [Task K](../status/2026-10/k44-retired-replica-routing-20261026.md), [acceptance matrix](../status/stage1-acceptance-matrix-20261030.md) |
| L26 | The alpha profile is the only behavior (A7, D42) | — | Fragment I/O is always `O_DIRECT`, `.efs` follows the cluster commands-policy, expiry follows the cluster expiry policy (D43); removed settings are refused at startup | Findings F7, F8 (closed by A7) |

### Decided since the October audit

| ID | Limitation | Trigger | What the user sees | Reference |
| --- | --- | --- | --- | --- |
| L30 | A dead appender is fenced by the operator only; no session expires by itself in alpha | A client is killed or powered off while it has a file open for append | Other clients' appends to that file fail with `EIO` after about 26 s and log `append-foreign-open`; the operator confirms the owner is dead, names the session with `efs-mgmt raft-append-holders NODE:PORT INO` and fences it with `efs-mgmt raft-session NODE:PORT fence UUID` ([user guide](../using/alpha-1.0-guide.md#a-dead-client-that-held-a-file-open-for-append-k129)) | K129 (user, Nov 21), K155 |
| L31 | The packer trails a sustained create load | About 650 or more file creates per second for minutes | Packing runs 20 to 30 s behind beyond its 60 s quiet age and catches up when the load drops or quota pressure rises; the quota, not the lag, raises its rate | D56 (K151) |
| L32 | Write throughput is not accepted for alpha | `ior easy` write | About 0.36 to 0.6 GiB/s since the fourth wave against about 1.3 GiB/s before; reads unchanged, no correctness failure; the work moves to alpha 1.3 and is measured after 1.2; no ior throughput figure is an alpha 1.0 pass/fail check | D50 (K32), D122 |
| L33 | Read-back after `fork()` | See L10; the eight "immediate read-back" comparisons of K52 are the same limit | See L10 | D40 (K10, K52) |
| L34 | Metadata leaders are placed by elections alone; no balancing | Any cluster, any time | Both metadata group leaders sit on one node for part of the run: 41.5 % of the run at 3 members, 20.7 % at 4 and at 5 (loopback measurement, `scripts/leader_placement.py`, A9). Placement is shown by `efs-mgmt status`; `qualify.py` records it for each run of the 3, 5, 6 and 9 member topologies and never fails on it | D42, user Nov 24 |

The notes above that sit on the user's answers and are not yet limitations:
K134 (a writer beside a continuous `utimensat` loop on its file runs at 0.00
to 0.35 of its alone rate: limit or change) and K150 (receipt rows of a
never-fenced session are not collected: about 160 KB typical, 8.3 MB worst
case; an operator fence or a clean unmount collects them) wait for the user.
Unresolved defects that stay in the K register: K165 (rename over a file
truncated in a loop retries about six times), K167 (a write to a file another
client renames over can fail with `EIO`) and K158 (a `link()` of a symlink
followed the target once, not reproduced).

## Open items that are not yet limitations

[K371](../status/k/K371.md) and [K372](../status/k/K372.md): seen only with an injected stall.

[K348](../status/k/K348.md): `fsync()` can return -1 `EIO` after its 30 s wait although the data is stored, under a seven-mount load on one disk (not the L35 case): 4 in about 60 test runs (whether the first two returned `EBUSY` is being checked). Parked as a known error; it blocks the release if seen on the candidate hosts.

Unresolved defects are release gates, not accepted limitations. Read the
[current K register](../status/alpha-1.0-2plus1-checklist.md#k-stage-1-known-defects-in-the-alpha-scope)
for each defect's blocking flag, cause, reproducer and owed gate, and the
[acceptance matrix](../status/stage1-acceptance-matrix-20261030.md) for candidate
qualification. Keeping the list there avoids a second, stale set of statuses
in the release notes.

Healthy-cluster EIO, lost acknowledged data and namespace omissions are not
accepted by this draft. A later successful read or retry does not change an
earlier failed operation to PASS. Scoped tests on a previous build do not
qualify the next candidate, and zero failures with required NOTRUN cases is
INCOMPLETE. Historical audits remain linked above; this review ran no live
gates and changed no defect's disposition.

## Qualification and history

`ior` in the alpha 1.0 candidate ([D122](../status/decisions.md#d122--ior-runs-wait-until-alpha-11-and-12-are-implemented-user-dec-13)):
group Hh (`ior` hard with 36 ranks writing one shared file, the check for data lost under fold and reclaim, K018) is
NOTRUN; group Hi (`ior` hard with 8 ranks over two mounts on one shared file, the check for a `write()` that returned
`EIO`, K038) runs with the `ior` 4.0.0 already built. The D48 check that
`ior` throughput rises from 3 to 6 to 9 members is not an alpha 1.0 pass/fail check; it follows alpha 1.2. Alpha 1.0 has
no measurement of throughput against member count on distinct hosts: the 3, 6 and 9 member cells of the candidate
run all members on one host and one drive, so they test function at that size, not scaling, and their rates must not
be compared across member counts. Do not read the candidate as showing that throughput scales.

Batch arrays in the metadata apply code are sized from named counts
([K373](../status/k/K373.md)); no user-visible effect.

Current acceptance and unresolved defects are tracked in the
[release checklist](../status/alpha-1.0-2plus1-checklist.md).
The [October source audit](../status/2026-10/docs-audit-20261027.md) and
[earlier live audit](../status/2026-10/docs-audit-20261025.md) apply to their
recorded builds. Documentation edits do not rerun those gates.

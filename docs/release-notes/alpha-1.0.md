# EFS alpha 1.0 — release notes

**Released Dec 21, 2026 at commit `d6c2a095ec2a` (tag `v1.0.0-alpha`), on the user's yes.** Use disposable data
on a trusted network. The [gate report](../status/2026-12/release-gate-d6c2a095ec2a-20261221.md) gives the results, and its section 5 lists the exceptions the release
accepts: two test groups are FAIL as groups with every red line placed, and some cases did not run.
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
| L12 | `renameat2` flags not supported | `RENAME_EXCHANGE`, `RENAME_WHITEOUT`, `RENAME_NOREPLACE` onto a free name | `EOPNOTSUPP`, nothing renamed (`RENAME_NOREPLACE` onto an existing name gets `EEXIST`) | [POSIX P3](../using/alpha-1.0-posix.md#known-deviations) |
| L13 | `fallocate` limited | Any mode but 0 or `KEEP_SIZE` inside the file | `EOPNOTSUPP`; mode 0 extends with a hole and reserves no space | POSIX P4 |
| L14 | Extended attributes in `user.` only | ACLs, SELinux labels, `trusted.*` | `EOPNOTSUPP` | POSIX P5 |
| L15 | Special files | `mknod` of a FIFO, socket or device | `EPERM` | POSIX P6 |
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
| L44 | A file can appear after `open()` with `O_CREAT` or `mknod()` returned `EIO` while no majority of servers was reachable (accepted by the user, [D145](../status/decisions.md)) | A create is sent, no majority of the servers that hold the parent directory answers within the bound, and the call returns `EIO`; or the mount is unmounted before the servers answer the mount's cancellation of such a create | The call returned -1 with errno `EIO`, yet when the majority returns a server that still holds the request can carry it out: `stat()` of the name then succeeds, and a retry with `O_EXCL` returns `EEXIST`. If the mount is unmounted first, efs-fuse makes one last attempt to cancel, then exits with status 1 and logs a line naming the file and the operation. With a majority answering, a create that returned `EIO` leaves no file ([K372](../status/k/K372.md)) | [K372](../status/k/K372.md) |
| L45 | Long endurance is not established | Runs of many hours | The 4-hour load runs over TCP and over RDMA passed on the release commit, as readings only, not as proof; long runs are part of the beta gate ([D164, D168](../status/decisions.md)) | K183, K198, K29 |

### Product scope and operations

| ID | Limitation | Trigger | What the user sees | Reference |
| --- | --- | --- | --- | --- |
| L20 | Containers removed; expiry only through `efs-mgmt` | `EFS_EXPIRY=1`, `.efs` expiry options | efsd refuses `EFS_EXPIRY` and names `efs-mgmt expiry-policy NODE:PORT cluster`; the `.efs` commands reject expiry options. Expiry ships (D43), off by default; a deadline acts only while the cluster policy is on and its source folder policy enabled | D33, D37, D43, A2 |
| L21 | One export per cluster | Any | No export label, no second export | `efs-fuse`, `mkfs` |
| L22 | No authentication on the cluster ports (D45, user, Oct 28: none in any alpha release) | Any host that reaches a daemon port | Can run every `efs-mgmt` command, including mutating ones; keep the network trusted | Finding F12 |
| L23 | Same build everywhere; no upgrade in place | A peer or client of another build; a format change | The connection is refused; a format change needs a fresh format, no migration and no downgrade | AGENTS.md (no backward compatibility) |
| L25 | RDMA on distinct storage hosts is shown for three members only | RDMA with four or more distinct storage hosts | The release commit passed the POSIX suites over RDMA with three members on three hosts. The other RDMA groups ran all members on one host, so they do not show independent failure domains | W106, A2; [gate report](../status/2026-12/release-gate-d6c2a095ec2a-20261221.md) |
| L26 | The alpha profile is the only behavior (A7, D42) | — | Fragment I/O is always `O_DIRECT`, `.efs` follows the cluster commands-policy, expiry follows the cluster expiry policy (D43); removed settings are refused at startup | Findings F7, F8 (closed by A7) |

### Decided since the October audit

| ID | Limitation | Trigger | What the user sees | Reference |
| --- | --- | --- | --- | --- |
| L30 | A dead appender is fenced by the operator only; no session expires by itself in alpha | A client is killed or powered off while it has a file open for append | Other clients' appends to that file fail with `EIO` after about 26 s and log `append-foreign-open`; the operator confirms the owner is dead, names the session with `efs-mgmt raft-append-holders NODE:PORT INO` and fences it with `efs-mgmt raft-session NODE:PORT fence UUID` ([user guide](../using/alpha-1.0-guide.md#a-dead-client-that-held-a-file-open-for-append-k129)) | K129 (user, Nov 21), K155 |
| L31 | The packer trails a sustained create load | About 650 or more file creates per second for minutes | Packing runs 20 to 30 s behind beyond its 60 s quiet age and catches up when the load drops or quota pressure rises; the quota, not the lag, raises its rate | D56 (K151) |
| L32 | Write throughput is not accepted for alpha | `ior easy` write | About 0.36 to 0.6 GiB/s since the fourth wave against about 1.3 GiB/s before; reads unchanged, no correctness failure; the work moves to alpha 1.3 and is measured after 1.2; no ior throughput figure is an alpha 1.0 pass/fail check | D50 (K32), D122 |
| L33 | Read-back after `fork()` | See L10; the eight "immediate read-back" comparisons of K52 are the same limit | See L10 | D40 (K10, K52) |
| L34 | Metadata leaders are placed by elections alone; no balancing | Any cluster, any time | Both metadata group leaders sit on one node for part of the run: 41.5 % of the run at 3 members, 20.7 % at 4 and at 5 (loopback measurement, `scripts/leader_placement.py`, A9). Placement is shown by `efs-mgmt status`; `qualify.py` records it for each run of the 3, 5, 6 and 9 member topologies and never fails on it | D42, user Nov 24 |

### Known limits added for the release

Unless a row says otherwise, the fix is planned for alpha 1.2.

| ID | What the user sees | Reference |
| --- | --- | --- |
| L46 | After `fsync()` or `close()` returned `EIO` for data the servers refused, every later `write()` and `fsync()` on that file from that mount returns `EIO` until the file system is mounted again. | [K403](../status/k/K403.md) |
| L47 | File times. A file written on one mount can show a newer `st_mtime` when another mount first looks at it. A client whose clock runs ahead makes later writes leave `st_mtime` unchanged. `ftruncate()` to the file's current size returns 0 but changes neither `st_mtime` nor `st_ctime`. With client clocks 20 s or more apart, `fsync()` or `close()` on another mount can return `EIO`, and that call's bytes are discarded. Operating rule: keep all clients and servers on NTP. | [K374](../status/k/K374.md), [K376](../status/k/K376.md), [K377](../status/k/K377.md), [K382](../status/k/K382.md), [K412](../status/k/K412.md) |
| L48 | Bytes of a call that returned `EIO` can appear later, if a server was frozen for longer than the client's request-id window. | [K389](../status/k/K389.md) (extends L35) |
| L49 | When a server cannot accept new connections (seen only in a test that makes `accept()` fail on some of six members while six programs call `fsync()`), `fsync()` can return `EIO` after about 30 s. Not seen under real load; whether a real descriptor limit does the same is being tested. (Corrected Dec 22: this line named an overloaded server.) Whether the data was stored is not established. | [K395](../status/k/K395.md) (joins L35 as a second condition) |
| L50 | A blocking `flock()` that waits for a lock another program holds gives up after about 4 minutes and returns `EAGAIN`, even with no signal, which POSIX does not allow (a blocking `flock()` waits). The waiting program does not get the lock, so locking stays exclusive. While it waits, Ctrl-C (SIGINT) and SIGKILL act only when the wait ends. Programs that hold a lock file for longer than 4 minutes should expect waiters to fail with `EAGAIN` and retry. Byte-range locks taken with `fcntl()` `F_SETLKW` keep waiting (seen past 5 minutes); whether a signal interrupts them was not checked. | [K106](../status/k/K106.md), flock() |
| L51 | An `unlink()` or `rename()` that returned `EBUSY` or `EIO` can still take effect later: check the name before retrying. | [K126](../status/k/K126.md) (same form as L44) |
| L52 | A call can take longer than 30 s to return its error: seen up to 60 s, and up to minutes while a server is starved. | [K397](../status/k/K397.md), [K417](../status/k/K417.md) |
| L53 | On a saturated disk, `fsync()` can return `EIO` and the data be stored later. | [K342](../status/k/K342.md), [K347](../status/k/K347.md) (extend L35) |
| L54 | `write()` or `fsync()` can return -1 with `EIO` after about 30 s while one of three servers accepts no connections and the mount makes no progress, although the other two are healthy. Seen only in sanitizer builds under load, on two hosts. The failed call's bytes may be stored later, as in L41; a program that repeats an `O_APPEND` write may find the record twice. Repeat the write and `fsync()`. Fixed in 1.2. | [K106](../status/k/K106.md), write under load (with [K342](../status/k/K342.md), [K397](../status/k/K397.md)) |
| L55 | After a write is acknowledged with two of three copies, the third copy can take up to about 30 s to be made. | [K378](../status/k/K378.md) |
| L56 | Host capacity: seven mounts on one 8-CPU host miss test deadlines over TCP; one RDMA mount of seven can stall directory operations. | [K300](../status/k/K300.md), [K349](../status/k/K349.md) |
| L57 | Operating rule: unmount every client before re-formatting. A mount left up across a re-format can read another file's bytes. | [K398](../status/k/K398.md) |
| L58 | With more than about 60 mounts per server, `fsync()` and `open()` can return `EIO` within seconds on a healthy cluster. The data is not damaged; retry. | [K387](../status/k/K387.md) |
| L59 | After `EIO` from a create, stat the name before retrying: it may exist. | [K372](../status/k/K372.md) (L44, drafted earlier) |
| L60 | With one member silent but not stopped (it accepts requests and does not answer), `open()` with `O_CREAT` and other namespace calls may return -1 with `EBUSY` after the call's deadline (up to about 30 s), and each repeated call may wait again for as long as that member stays silent. No wrong data. Whether a call can still succeed through another member within its deadline, and whether a leader change ends it, is not established. Fixed in 1.2. | [K372](../status/k/K372.md) (silent member) |
| L61 | A file of 16,385 to 65,536 bytes takes 208,896 bytes of store space (three 69,632-byte fragment files): 12.7 times its size at 16 KiB + 1 B, 3.19 times at 64 KiB. Files of 16 KiB or less are packed and don't take this. Measured at 64 KiB on fcstor, three members, one repetition; the other sizes from source. | [K422](../status/k/K422.md) |
| L62 | While many small files are being written, used space can be far above their settled size: 4 KiB files peaked at 26 times (3.9 GB for 256 MiB of files), a mixed population at 15 times, settling in about 10 minutes. A burst that fits a quota once settled can meet `ENOSPC` or `EDQUOT` while it is written. fcstor, three members, one repetition. | [K423](../status/k/K423.md) |
| L63 | Eight readers reading 64 KiB blocks over RDMA are slower on eight files than on one shared file: 0.764 GiB/s (one directory) and 1.155 GiB/s (eight directories), against 1.404 GiB/s (medians of 3 runs; client fcstor004, three members fcstor007-009, 64 KiB `O_DIRECT` reads). | [K424](../status/k/K424.md) |
| L64 | After unmounting, wait for the efs-fuse process to exit before mounting the same file system on the same mount point again: a mount started while it is still exiting can fail with "cannot establish safe-stop control channel". Seen once (client fstor007), not reproduced. | [K425](../status/k/K425.md) |
| L65 | Two mounts that reserve space at the same time, together more than the store has, can both get success instead of one getting `ENOSPC`. Seen once under test load (node9900). | [K426](../status/k/K426.md) |
| L66 | `unlink()`, `rmdir()`, `rename()`, `mkdir()`, the first `stat()` of a file, and `read()` while another file is written can take about 50 ms instead of about 1 ms: over RDMA with one thread up to 7% of metadata calls (unlink rate 195/s instead of 946/s), over TCP at most 0.13%. Results are correct. Client fstor007, three members fcstor011-013, 3 repetitions. | [K427](../status/k/K427.md) |
| L67 | If the servers refuse every write admission, the program gets a short `write()` and then `EIO` from `write()`, `fsync()` and `close()`, as it should, but the mount keeps retrying in a tight loop while the refusals last: one busy client thread, about 1,260 admission attempts a second (Grok's run on a VM, with a fault hook). Reads of that file wait and may return `EIO` after about 30 s. Once the servers accept again, the retry stops by itself, the bytes `write()` accepted are stored, reads return the data and a plain unmount succeeds, so first restore the servers. Only if they will not recover, unmount with `--force-discard`: the writes still held are dropped, it prints how many ("UNMOUNT DATA LOSS: n chunks never put"), and the programs that made them were already given `EIO`. Fixed in 1.2. | [K429](../status/k/K429.md) |
| L68 | After an operator fences a mount's session (`efs-mgmt raft-session fence`), the programs get -1 `EIO` from `fsync()` and `close()` as they should and nothing acknowledged is lost, but `client.sh stop` and `client.sh stop --force-discard` fail ("client stop stalled ... phase draining step 1") and efs-fuse keeps running after the mount is gone. As the second stop says, "SIGTERM to the reported PID abandons its unflushed state": send SIGTERM to that efs-fuse process; it exits. Fixed in 1.2. | [K431](../status/k/K431.md) |
| L69 | `efs-fuse` (and `client.sh` mounts) fail at start with "efs-fuse: cannot establish safe-stop control channel" when the path under `$TMPDIR` is too long for its control socket. No mount appears and nothing is written. Use a shorter `TMPDIR`. Fixed in 1.2. | [K432](../status/k/K432.md) |
| L70 | With two mounts rewriting the same multi-chunk extent and calling `fsync()` after each write, a single `write()`, `fsync()` or `close()` can take 8 to 12 s; the data is correct. Fix in 1.2. | [K122](../status/k/K122.md) (contended rewrite) |
| L71 | Server memory over long runs is not established for 1.0: the 4-hour endurance run failed its memory-plateau rule in 18 of 97 windows, and whether that is a leak or the rule is not separated. Watch the efsd resident size on long-running servers. Long runs are part of the beta gate. | [K183](../status/k/K183.md) |
| L72 | The mount process efs-fuse grows to about 480 MiB under a steady create, write, fsync, rename, read and unlink load, and there is no hard cap on its resident memory. What bounds it is not known yet. Long runs are part of the beta gate. | [K198](../status/k/K198.md) |
| L73 | Appends could stall near zero for minutes without a leader change. The fix is shown only by the shorter append and load runs (OT, OR) in the 1.0 gate; long runs are part of the beta gate. | [K29](../status/k/K029.md) |
| L74 | Removing a large directory leaves a small amount of metadata behind on the servers (64 records and one inode number per removed directory of the hashed kind), and renaming over such a directory does the same. It is never collected in 1.0. No file data is affected. Fixed in 1.2. | [K136](../status/k/K136.md) |
| L75 | With one of three servers stopped, `write()` can return -1 `EIO`, or a short count, after about 30 s instead of waiting until the other two servers take the data. No wrong bytes have been seen. Repeat the write; fixed in 1.2. | [K205](../status/k/K205.md) |
| L76 | On a loaded cluster, `stat()` of a file that another mount has open for writing can return -1 `EIO` or `EBUSY` after tens of seconds, although all servers are healthy. Repeat the call. Fixed in 1.2. | [K329](../status/k/K329.md) |
| L77 | Sequential `dd` with 1 MiB blocks, 8 GiB, three members on fcstor: write 480 to 680 MiB/s and read about 1,750 MiB/s over TCP or 2,400 to 2,480 MiB/s over RDMA, against 3,238 MiB/s write and 3,014 MiB/s read for one drive behind a member. Closing this gap is the 1.1 performance target. | [K339](../status/k/K339.md), [K263](../status/k/K263.md) (D161) |
| L78 | Each storage server keeps one small file for every client session that has ended, and never removes it, so a store that has served very many mounts holds many such files and reads them when it recovers. No data is affected. Found by reading the source after the release; not measured. | [K435](../status/k/K435.md) |
| L80 | Near a full backing file system, `df` can show free space while `fsync()` and `close()` return `ENOSPC`. `write()` still returns its count; no data that `fsync()` confirmed is lost. | [K443](../status/k/K443.md) |

## Fixed, with the stated case still to be verified in 1.2

These fixes are in 1.0, but the case each row states has not been shown on a test yet, so none is listed as a pass:

- [K5](../status/k/K005.md): unregistered session identities bypass fencing
- [K12](../status/k/K012.md): O_EXCL create answered EEXIST
- [K15](../status/k/K015.md): append reservation replay across leader changes
- [K20](../status/k/K020.md): capacity reporting and silent protection debt
- [K48](../status/k/K048.md): a listing misses a name with one replica halted
- [K75](../status/k/K075.md): migration planning and log apply forwarded to each other
- [K109](../status/k/K109.md): a stalled member's storage-fence error fails clean unmounts
- [K113](../status/k/K113.md): snapshot rejoin under sustained load (distinct hosts, RDMA, 512 MiB window)
- [K122](../status/k/K122.md): a late REPORT copy over a newer object
- [K130](../status/k/K130.md): a whole-chunk rewrite after a small write fails fsync
- [K170](../status/k/K170.md): a write under client cache pressure fails with ENOMEM
- [K217](../status/k/K217.md): the writer's mount returns dropped bytes after an EIO
- [K220](../status/k/K220.md): non-root write() waits for an attribute read
- [K224](../status/k/K224.md): efs-fuse SIGSEGV in a truncate
- [K273](../status/k/K273.md): extending pwrite() after an unpublished O_APPEND write
- [K341](../status/k/K341.md), [K367](../status/k/K367.md), [K369](../status/k/K369.md): metadata-leader timing under load
- [K393](../status/k/K393.md): two-of-three acknowledgements under load (the deadline question)

## Open defects and known errors

- [K158](../status/k/K158.md): a `link()` of a symlink followed the target once; not reproduced.
- [K348](../status/k/K348.md): `fsync()` can return -1 `EIO` after its 30 s wait although the data is stored, under a
  seven-mount load on one disk (not the L35 case). A known error; it is not among the release gate's red lines.
- [K371](../status/k/K371.md): seen only with an injected stall.
- [K213](../status/k/K213.md): five tests that failed once or a few times under load, with no error returned to an application.
- [K15](../status/k/K015.md): after a lost reply to an append, one internal report took 3383 ms against a 3.0 s test bound under load; within the bound in the runs made alone. No data was lost or reordered.
- [K147](../status/k/K147.md): small-file packing was about 25 s from done when a 450 s test bound ended, under another user's load on the host. No errors, and packing kept progressing.
- [K450](../status/k/K450.md): a process that is not UID 0 but holds `CAP_FOWNER` gets `EPERM` from `utimensat()` with explicit times and from `chmod()` on a file it does not own; Linux allows both. To be fixed in 1.2.
- [K451](../status/k/K451.md): any user may `touch` the mount's top directory without write permission on it; Linux returns `EACCES`. To be fixed in 1.2.

The [K register](../status/alpha-1.0-2plus1-checklist.md#k-stage-1-known-defects-in-the-alpha-scope) holds each
defect's state, cause and reproducer, and [known errors](../status/known-errors.md) the rare ones. A later successful
read or retry does not turn an earlier failed operation into a pass.

## Qualification and history

`ior` in alpha 1.0 ([D122](../status/decisions.md#d122--ior-runs-wait-until-alpha-11-and-12-are-implemented-user-dec-13)):
group Hh (`ior` hard with 36 ranks writing one shared file, the check for data lost under fold and reclaim, K018) is
NOTRUN and part of the beta gate ([D168](../status/decisions.md)); group Hi (`ior` hard with 8 ranks over two mounts on one shared file, the check for a `write()` that returned
`EIO`, K038) passed at the release commit. The D48 check that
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

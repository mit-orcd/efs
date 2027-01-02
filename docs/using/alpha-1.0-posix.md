# Alpha 1.0.1 — POSIX subset

EFS provides a Linux FUSE mount. This page lists its filesystem operations,
known deviations and the tests used to check them. A supported operation is
not a claim that every failure or concurrency case is qualified.

Alpha 1.0.1 was released on Dec 28, 2026. Read the release limitations of
[1.0.1](../release-notes/alpha-1.0.1.md) and [1.0](../release-notes/alpha-1.0.md)
before using it. The tables below were audited for 1.0; dated results are of the
builds they name, and the 1.0.1 notes add limits found since.

[Alpha guide](alpha-1.0-guide.md) · [Supported surface](alpha-1.0-surface.md) ·
[Testing](../how-it-works/testing.md)

**Re-audited Nov 24 at devel `f6704c81d`** ([Stage 2 documents page](../status/2026-11/stage2-documents-20261124.md)):
the case counts in the next table are counted from the test registrations in
the suites (not from a run), the dated results below are the last executions,
and the gaps that the open and decided K rows add are P16 to P20 below.

## Suites and recorded results

| Suite | File | Cases | What it covers |
| --- | --- | --- | --- |
| Core | `tests/posix/posix_suite.py` | 218 | One mount: files, directories, names, links, attributes, permissions, errors, locks, sync, `O_DIRECT`, sparse files, concurrency, optional calls |
| Extras | `tests/posix/posix_extras.py` (`--suite extras`) | 5 | mmap and the `.efs` commands |
| Two-client | `tests/posix/posix_2client.py` | 72 (68 in the dated runs below; four `peer_*` cases were added since) | Visibility, races, locks and overlapping writes across two mounts on different hosts |
| Durability | `tests/posix/posix_persist.py` | 27 | Prepare, orderly unmount and remount, then verify bytes and metadata |
| Expiry | `tests/posix/posix_expiry.py` | `d5-expiry` | Expiry lifecycle on a private four-node fixture: the cluster expiry policy off by default, on/off at runtime, folder coverage, restarts and member loss, physical reclamation, then the core suite with expiry on (D43) |

Selected recorded results are below. Each row applies to its named source,
not the audit base. Complete C1 candidate qualification remains open. Its
shape depends on user question 1 of the [run map](../status/2026-11/stage2-run-map-20261122.md#questions-for-the-user):
if D48 and the Nov 21 rule stand (3, 6 and 9 members on one host, private
ports), the cells are `loopback-3`, `loopback-6` and `loopback-9`, TCP and RDMA;
if distinct hosts stay required (checklist A4 as written), no single-host cell
can pass and the 3, 4 and more than 4 distinct-host cells are needed. Later outcomes are in the
[acceptance matrix](../status/archive/stage1-acceptance-matrix-20261030.md); a cross-host client does not make
co-located storage daemons independent failure domains.

| Run | Build | Core | Extras | Two-client | Durability |
| --- | --- | --- | --- | --- | --- |
| [Task M, Oct 27](../status/2026-10/gate-fstor007-20261027.md): three daemons on one host, RDMA, O_DIRECT | `7ca545e2b` (wave-19 product unchanged) | 218/218 (combined all-suite run) | 3/5, 2 SKIP | 68/68 | NOTRUN |
| [Task K, orcd-mini, Oct 27](../status/2026-10/k44-retired-replica-routing-20261026.md): four daemons on one host, RDMA, cross-host client | `00e85a299` | 218/218 | cold-query coverage INCOMPLETE | 68/68 | NOTRUN |
| [Task O](../status/2026-10/dir-ops-busy-under-load-20261027.md): four loopback daemons, TCP | `503e17f2d` | 218/218 | NOTRUN | NOTRUN | NOTRUN |
| [orcd-mini, Oct 24](../status/2026-10/orcd-mini-deploy-cb970ca7c-20261024.md): three daemons on one host, RDMA, direct I/O | `cb970ca7c` | 216/216 | 4/5, 1 SKIP | 68/68 | 27/27 |
| [X6 dry runs, Nov 21](../status/2026-11/candidate-run-plan-20261121.md#dry-runs-3-6-and-9-members-tcp-node9900): 3, 6 and 9 members on one host, TCP, direct I/O | `6e120d58f` | 218/218 at each size | not run | not run | not run |
| [Stage 2 dry run, Nov 22](../status/2026-11/stage2-run-map-20261122.md#dry-run): three members, TCP | `add6c334a` | not run | 4 pass, 1 SKIP (60 s) | not run | not run |
| [Intel, Oct 23](../status/2026-10/intel-devel-testing-posix-20261023.md): four daemons on two hosts, TCP, direct I/O | `163241584` | 216/216 | 4/5, 1 SKIP | 68/68 | 27/27 |

The one SKIP in the October 23–24 runs is `mmap_write_read` (writable shared
mmap, W104). Task M's 221/223 combined result additionally skips a cold-query
case; that skip is incomplete query coverage, not an unsupported filesystem
operation or a PASS. Default-profile cold-query coverage remains incomplete.
W159, K43, K48 and W166 retain failed or unqualified scenarios (below and in
the release notes).
The two F13 cases added after these runs (`dir_rename_noreplace_free_name`,
`mknod_special_files_refused`) run on a private loopback mount in
`tests/test_operator_workflows.py` (`make test-long`); see
[the F-findings fixes](../status/2026-10/s-docs-fixes-alpha-1.0-20261024.md).

## Supported operations

Each line names its suite coverage. Consult the dated rows above and the
known gaps below; a coverage claim is not fresh execution on this audit base.

- **Regular files:** create, open (`O_CREAT`, `O_EXCL`, `O_TRUNC`, `O_APPEND`,
  `O_NOFOLLOW`, `O_DIRECTORY`), read, write, `pread`/`pwrite`, `readv`/`writev`,
  seek past end, holes and sparse files, overwrite, append, truncate and
  `ftruncate` up and down, zero-length writes, multi-chunk files and chunk
  boundaries (`basic_*`, `trunc_*`, `sparse_*`, `content_*`, `writev_readv_chunk_straddle`).
- **Directories:** `mkdir` (including `-p` and umask), `rmdir`, `readdir`
  with `.` and `..`, hidden names, many entries, nesting deeper than 64 levels,
  `mkdirat`/`unlinkat`, `openat` (`dir_*`, `mkdirat_unlinkat`, `opt_openat`).
- **Names:** any byte except `/` and NUL, control and high bytes, NFC and NFD
  forms side by side, case-sensitive; a component longer than 255 bytes fails
  `ENAMETOOLONG`, as does a path beyond `PATH_MAX` (`names_*`, `case_sensitive_names`).
- **Rename:** files and directories, within and across directories, over an
  existing file or empty directory, into a subdirectory, at the export root
  (`dir_rename_*`, `root_rename_*`, `rename_*`).
- **Links:** hard links (shared data, `nlink`, unlink of one name, across
  directories), symbolic links (relative, absolute, dangling, chains, to
  directories), `link` of a symlink (`hardlink_*`, `symlink_*`, `link_*`).
- **Unlink while open:** an open descriptor keeps reading and writing the file
  after its last name is gone (`unlink_open_file`, `nlink_after_unlink_open`).
- **Attributes:** `chmod`, `chown` to oneself, `utimensat` with nanoseconds,
  `touch`, `stat` fields, `ctime` updates, directory `mtime`/`ctime` updates on
  child changes, unique `st_ino` (`attr_*`, `dir_times_*`, `mtime_*`).
- **Permissions:** owner, group and other bits on files and directories,
  search and list bits, sticky, setuid/setgid bits stored, setgid directory
  inheritance, `access` (`perm_*`). These cases SKIP when the suite runs as
  root, because root bypasses the checks; the recorded runs were not root.
- **Errors:** the expected `errno` for each impossible operation
  (`err_*`, `trailing_slash_on_file`, `creat_existing_dir_eisdir`).
- **Locks:** `flock` (shared, exclusive, release on close, second descriptor)
  and `fcntl` byte-range locks, also across two clients (`flock_*`,
  `fcntl_*`, `peer_flock_exclusive`, `peer_fcntl_range_*`).
- **Sync:** `fsync`, `fdatasync`, `fsync` on a directory; a reopen after
  `fsync` sees the bytes (`fsync_*`, `fdatasync_write`), with every member
  up (P15).
- **`O_DIRECT`:** aligned reads and writes; 4 KiB read-modify-write inside a
  chunk; unaligned `O_DIRECT` fails `EINVAL`, as on a local file system
  (`direct_*`).
- **Extended attributes:** the `user.` namespace: set, get, list, remove;
  names up to 255 bytes, values up to 4,096 bytes, at most 16 KiB of
  encoded attributes per inode (`opt_xattr`).
- **`SEEK_HOLE`/`SEEK_DATA`** (`opt_seek_hole_data`).
- **`copy_file_range`:** the client has no handler, so the kernel copies through
  ordinary reads and writes; passes on the recorded hosts (`opt_copy_file_range`).
- **`statfs`:** sane values (`statfs_sane`); see `df` below.
- **Private mmap:** `MAP_PRIVATE` mappings work and never dirty the file
  (`mmap_private_not_visible`). From 1.0.1, after a cluster is re-formatted under a mount that stays up, a
  `MAP_PRIVATE` page resident before the mount was fenced may still show the old bytes; a page read after it raises
  SIGBUS ([K398](../status/k/K398.md)).
- **Concurrency on one mount:** creates, appends (one and two processes),
  disjoint and overlapping writes, create/unlink, readdir under writes
  (`concurrent_*`, `create_excl_two_proc`).
- **Two clients:** names, contents, sizes, attributes, links and removals made
  on one mount are seen on the other without a remount; races on `O_EXCL`,
  rename, unlink and hard links end with one winner and consistent state;
  overlapping and extending writes from both sides give the bytes POSIX
  requires (all 72 `peer_*` cases; 68 in the dated runs). Known exception: `rename()` onto a name that another client is unlinking at that moment can fail with `ENOENT` and leave the source in place (K221). K236 (D74, blocks alpha): the suite closes the file after every step; with a descriptor open on two mounts, D74's cache rights are built (a mount caches writes only while no other mount has the file open) and covered by `tests/test_k236_cross_mount.py`; verification on a current tree is owed (D108).
- **Durability across an orderly remount:** closed files with or without
  `fsync`, multi-chunk and sparse files, truncates, renames, unlinks, hard
  links, symlinks, modes, setgid inheritance, sizes and `mtime` (all 27
  `posix_persist.py` cases). This is an orderly unmount, not a crash.
- **`.efs` commands** (extras: `virt_stats_readable`, `virt_find_query`,
  `virt_find_not_a_real_dir`), while the cluster commands-policy allows them
  (the default; `EFS_COMMANDS` is removed, D42).

## Known deviations

| # | Deviation | What the user sees | Suite case | Disposition |
| --- | --- | --- | --- | --- |
| P1 | Shared mmap. Every open is `FOPEN_DIRECT_IO` and the client does not ask the kernel for direct-I/O mmap | `mmap` with `MAP_SHARED` fails (the kernel refuses it); private mappings work. SQLite in WAL mode stops with "disk I/O error" for this reason; its default journal mode works | `mmap_write_read` SKIP (extras) | Limitation, W104 |
| P2 | Read after `fork()` on kernels without the FUSE direct-I/O page-pinning fix (upstream `738adade96b2`) | A read in flight while another thread of the process forks can return success with part of the caller's buffer still holding its previous bytes (the partial memory page at the start or the end of the buffer, or a page the caller writes to during the call); a retry reads correctly. Measured Nov 30: seen on el9 kernels 5.14.0-687, not on el10 6.12.0-211 or 7.0.0-43; a process that starts children with `posix_spawn()` instead of `fork()` is not affected | Not in the POSIX suites; `tests/live/orcd_raft_kv/fork_repro.py` | Limitation K10/W121 (D40) |
| P3 | `renameat2` flags. The client refuses every flag | `RENAME_EXCHANGE` and `RENAME_WHITEOUT` fail `EOPNOTSUPP`, files unchanged. `RENAME_NOREPLACE` onto an existing name fails `EEXIST` (the kernel checks first); onto a name that does not exist it fails `EOPNOTSUPP` | `dir_rename_exchange_preserves_both_files`, `dir_rename_noreplace`, `dir_rename_noreplace_free_name` (finding F13) | Limitation (accepted, D171) |
| P4 | `fallocate` | Mode 0 extends the size with a hole and reserves no space (`ENOSPC` can come later, at write); `FALLOC_FL_KEEP_SIZE` inside the file succeeds and does nothing; past the end, and every other mode (punch hole, zero range, collapse, insert) fail `EOPNOTSUPP` | `opt_fallocate` | Limitation (accepted, D171) |
| P54 | `open()` with `O_TMPFILE`; `pathconf()` | `O_TMPFILE` with write access fails `EOPNOTSUPP`; `pathconf()` gives 32 for `_PC_FILESIZEBITS` and 127 for `_PC_LINK_MAX`, the generic FUSE answers, not EFS's limits | Astra E3, Dec 23 | Limitation |
| P5 | Extended attributes outside `user.` | `security.*`, `system.*` (POSIX ACLs) and `trusted.*` fail `EOPNOTSUPP`: no ACLs and no SELinux labels on EFS files | `opt_xattr` covers `user.` only | Limitation (accepted, D171) |
| P6 | `mknod` | Only regular files; FIFOs, sockets and device nodes fail `EPERM` and leave no name | `mknod_special_files_refused` (finding F13) | Limitation (accepted, D171) |
| P7 | No client page cache. Every open bypasses the kernel page cache | Correct cross-client reads, but no cached rereads; `O_DIRECT` alignment rules still apply to applications that request it | Design (client Part D); covered indirectly by the two-client suite | Documented behavior |
| P8 | `df` reports logical 2+1 capacity | Total and free come from the 3-of-N bound over node quotas, not physical bytes; members that share one file system each count its free space, so keep each store on its own drive; freed space appears after asynchronous unlink cleanup | `statfs_sane` | Documented behavior |
| P9 | `st_blocks` | Counts chunks present on the server per lane (D17), so `du` can differ from size/512 for files another client wrote | `sparse_st_blocks` | Documented behavior |
| P10 | Unpublished buffered writes, however old (D28) | `write()` returned, no `fsync()` or `close()` yet, and the client process or host dies: the bytes are lost. There is no time by which they are sent: they can stay on the client however long ago `write()` returned, also for finished parts of a large `write()` and for existing files ([K531](../status/k/K531.md)). A whole 128 KiB chunk was measured sent within about 12 ms, and a partial chunk of a new file (measured: 64 KiB, and the last chunk of a 1 MiB write) stayed in the client's memory until `fsync()`, `close()` or another mount's look (60 s measured); do not count on either. Linux local filesystems write back within about 30 s. This is durability, not visibility: another mount's first `stat()` or `read()` shows the size and bytes (it makes the writer publish, 23-28 ms; 95 ms for a 1 MiB `read()`). An orderly stop drains such writes or refuses | [Two-mount probe](../status/2026-12/partial-chunk-visibility-20261213.md) (one VM, TCP, one run per case); `posix_persist.py` covers orderly remounts only | Limitation (D28); to change in 1.2 (D188, K477) |
| P11 | Large namespace operations | An operation touching more than 144 metadata participants is refused at once and atomically (D32) | Not in the POSIX suites | Limitation (D32) |
| P12 | Reserved `.efs` name | With `.efs` on, every directory resolves `.efs` to the command directory unless a real `.efs` entry exists, which wins; the command directory is not listed and not writable | `virt_find_not_a_real_dir` (not listed, not writable); the precedence of a real `.efs` has no POSIX case | Documented behavior |
| P13 | W159: namespace latency under load | Fixed-progress apply waits merged in wave 9. K50's separate sixteen-attempt exhaustion is fixed in wave 22: transient admission retries use the inherited callback deadline; RMDIR now has the same 30 s bound as MKDIR. Real deadline exhaustion still fails. The original loaded-core timeouts, including mtime and directory cases on one test host, are not causally closed by these fixes | `dir_times_mkdir_rmdir`, `dir_many_files`, `concurrent_creates_same_dir`; `tests/test_dir_ops_busy.py` | Broader W159 remains OPEN; [Task O evidence](../status/2026-10/dir-ops-busy-under-load-20261027.md) |
| P14 | Concurrent `O_APPEND` record loss (K9/W87) was never reproduced and has no root cause | Reopened Dec 13 under [K388](../status/k/K388.md): `read()` returned wrong bytes after `fsync()` returned 0 beside another mount's `O_APPEND` `write()`; whether that is K9's loss is not known | `concurrent_appends`, `peer_concurrent_append` PASS; `test_k211_turn_content` red (K388) | D41 closed it without resolution and was not a passing gate; reopened under K388, which blocks alpha |
| P15 | `fsync` with a member down is degraded | `fsync`/`fdatasync` succeed when two fragments of every stripe the file's writes touched are proven durable and a third that is not is marked degraded; `EIO` with two of a stripe's nodes down or unproven. A member back from an unclean stop proves nothing until its verified recovery (K36) is done, which reads every fragment the member stores: measured 15 s at 1.06 GiB stored per member, 69 s at 4.66 GiB, 278 s at 18.7 GiB and about 870 s at 58.4 GiB (68 KiB fragment files, three members on one host with SATA disks, `448c7ee80`); with two of a stripe's members back from such a stop, `fsync` of new data returns `EIO` until the first of them is done (with all three back from such a stop, until two are done: 81 s at about 5 GiB per member); a member stopped in the ordinary way (`SIGTERM`) needs no recovery and causes no such window | `tests/test_data_commit.c`, `tests/test_k35_fsync_degraded.py` (K35), `tests/test_k36_recovery.py` (K36); not in the POSIX suites | Decided D42 (findings F22, F23); implementation qualified only in the cited scopes |
| P16 | K165 (open): a rename over a file that another writer truncates in a loop is retried | The rename succeeds, after about six guard attempts instead of one (6.3 against 1.3 in `tests/test_k131_rename_open.py`, O_TRUNC mode); no wrong result | `tests/test_k131_rename_open.py` (test-long) | Open; the user decided Nov 23 to rework the rename and keep the victim pin (D57); a correctness requirement is kept (K121, K126) |
| P17 | K167: a write to a file that another client renames over | A descriptor opened on the old file can get `EIO` at its write or close, about 5 percent of opens in a loop of 1,000 renames (68 to 220 `EIO` per run on devel `1ef2fdc3d`); POSIX says the descriptor stays writable | `K131_WRITE=1 K131_MODES=wronly python3 scripts/evidence/k126/rename_open.py` (not a gate case) | Open, cause not traced (the K row says it does not block alpha; the K165 rework traces it); not an accepted limit |
| P18 | K134: a writer beside a continuous `utimensat()` loop on the same file | Both make progress, but slower than alone, and no share is guaranteed: a `write()` stream (128 KiB `pwrite()` plus `fsync()`, 8 lanes) on one mount ran at about 0.5 of its alone rate, and the `utimensat()` loop on a second mount at about 0.72 of its own. No call fails. Measured on one host, three loopback members over TCP, three runs, Nov 25. | `scripts/evidence/k134/rates.py`; `tests/test_k128_writer_stall.py` (run by hand) | Known limitation (user, Dec 22): no fair-share mechanism. Neither POSIX nor Linux promises a share. [K134](../status/k/K134.md) |
| P19 | K158 (open, not reproduced): `link()` of a symlink followed the target once | One failure in nine runs of `qualify_ao_readdir.py --posix`, then none in 15 runs and about 19,200 loop executions | the `link_of_symlink` case of the core suite | Open until a second sighting; the suite case does not yet print inode and mode |
| P20 | K150: per-session receipt rows on inode shards | Fixed: rows below the client's acknowledgement floor are collected, so receipt state is bounded by the session's live work | `./tests/test_session test_k150_window_growth`, `tests/test_k150_collector.py` | Built as the user chose (D58); K150 VERIFIED Dec 7 on candidate 1 |
| P21 | K236 (blocks alpha; fix built, verification owed, D108): order and visibility of `write()` between two mounts | Before the fix (devel `a79d5ba04`, Dec 2): with a file open on two mounts, a `write()` was not seen by the other mount until `fsync()`, `close()` or memory pressure (100 s measured), and an unsynced `pwrite()` was stored over the other mount's later, `fsync()`ed write to the same chunk (20 of 20 runs); every call returned 0. Built since (D74): a mount caches writes only while no other mount has the file open; another mount's open recalls the rights after a flush | `tests/test_k236_cross_mount.py` (make test-all); `scripts/evidence/k225/older_range.py` (by hand) | Defect, fix built (D74); FIXED after the verification run (D108) |
| P22 | K204: no quorum (two of three members stopped) | `ftruncate()`, `stat()`, `open()`, `unlink()`, `rmdir()` and `rename()` fail with `EIO` (8 s for `ftruncate()`, 16 to 38 s for the others); `readlink()`, `readdir()` and xattr reads fail with `EBUSY` (`EIO` from 1.0.5.0, K517); nothing is changed by a failed call; service returns with quorum | `tests/test_k204_getattr_eio.py`, `tests/test_k204_lookup_eio.py`; forced runs on the page | Outside what alpha serves (one member down); the times and the three `EBUSY` reads are owed |
| P23 | K253: the mount checks permissions itself and reads the calling thread's capabilities from `/proc` | By a process that is not UID 0 and holds `CAP_DAC_OVERRIDE` or `CAP_DAC_READ_SEARCH`, `access(dir, X_OK)` on a directory it may not search returns 0 (Linux: -1 `EACCES`), and `faccessat(AT_EACCESS)` on a file it may only reach by the capability returns -1 `EACCES` (Linux: 0). Where the mount cannot read `/proc/<pid>` (`hidepid`, a caller in another PID namespace), UID 0 keeps every permission and no other capability counts | `tests/posix/posix_root.py` (`userns_user_acts_only_on_own_files`, `timestamp_export_root_readonly`), `tests/test_k450_capable.py`; `hidepid` and the other PID namespace not run on a mount | Not a limit ([D180](../status/decisions.md)): [K450](../status/k/K450.md) fixed, in 1.0.1; [K451](../status/k/K451.md) closed. The `access()` difference is open under D180 on no row of its own |
| P24 | K236 (D109): a hung metadata leader holds another mount's call for 30 s | When the leader of one metadata group hangs (not stopped, not killed), a call that needs a file's cache rights and passes through that group waits up to 0.9 + 30 s: `fsync()` returns 0 after 30 to 35 s, and another mount's `stat()` returns the right size at about 30 s or -1 `EIO` at 30.0 s. A member that is stopped meanwhile takes about 30 s to exit. New with K236. A killed leader costs 0.4 to 1.4 s | `scripts/evidence/k236/tell_leader_lost.py` (amd, 18 runs) | Limitation (D109) |
| P25 | K236 (D92, D78, D59): a mount killed or cut off while it holds a file's cache rights blocks that file until an operator fences it | After `kill -9` (or a network cut or SIGSTOP) of a mount that holds a file's cache rights, another mount's `stat()`, `open()` and `unlink()` of that file each return -1 `EIO` after 30 s, on every try (the first `stat()` by path after the kill takes 60 s: the kernel sends LOOKUP twice, revalidating its cached name and then looking it up afresh, each with D78's 30 s; `scripts/evidence/k236/dead_after_look.py`), for as long as the session is not fenced (measured 12 min, K294); POSIX expects them to succeed. This includes a file whose `close()` returned -1 `ENOSPC` before the kill: the bytes were never stored, and after the fence the file reads as stored (possibly size 0, D103). Nothing takes the rights over by itself (D78); only the operator fences a session (D59). To find that session without the dead mount's log: `efs-mgmt raft-lookup-path NODE:PORT /PATH` gives the file's inode number (`ino=`; the path is from the filesystem root; ask another member while it answers `status=7`; a directory listing on a mount can wait on the file too) and `efs-mgmt raft-rights-holder NODE:PORT INO` prints the `owner uuid=` to fence ([steps](../how-it-works/failure-routes.md#raft-rights-holder), K296). After `efs-mgmt raft-session fence` of that session completes its FINISH step, the other mount's calls succeed; a fence that then reports itself incomplete in its cleanup phase has already released the rights. The fence also ends that session's metadata barrier (a held `truncate()`). On the fenced mount, if it is alive: from its first refused call to a member, or at most 30 s after it last proved its session ACTIVE, `read()` and `write()` return -1 `EIO` (also on a descriptor opened before the fence) and unflushed bytes are lost (`fsync()`/`close()` EIO, D86); `stat()` and `readdir()` still work; before that it can return bytes older than another mount has since stored. Not bounded: pages of a `MAP_PRIVATE` or executable mapping already in the kernel, and a paused VM whose clock does not advance Also in 1.0, while a call on a file whose holder is dead waits (30 s), creating, removing and renaming other names in the same directory on that mount wait until it ends and then succeed; several calls on the dead file make that wait repeat, 30 s each; other directories, and reads of other files, are not affected; it ends when the operator fences the dead client ([K556](../status/k/K556.md)). | [K236 test page, "D92"](../testing/k236-finish-20261204.md); `scripts/evidence/k05/partition_client.py` | Limitation (D92, D78, D59) |
| P26 | D90: `pwrite()` on a descriptor opened with `O_APPEND` appends | A file holds `aaaa`; a descriptor opened with `O_APPEND` calls `pwrite(fd, "ZZ", 2, 1)`: it returns 2 and the file is `aaaaZZ`, size 6, as on Linux on every file system. POSIX says the bytes go to the given offset (`aZZa`, size 4). The descriptor's offset is not moved in either case | `tests/posix/posix_suite.py` case `o_append_pwrite_absolute` | Deviation kept on purpose (D90, the user's decision): programs on Linux expect it |
| P27 | K262: `read()` and `write()` on one mount are atomic per FUSE request | A `read()` and a concurrent `write()` of the same range on one mount see each other whole, but only per FUSE write request: a `write()` larger than `max_write`, or a 1 MiB one from a buffer that is not page-aligned, reaches the mount as several requests, and a concurrent `read()` can return the bytes of the first requests only. A `read()` over more than one chunk (128 KiB) of a file being appended to waits for each append: a reader following the end of a file got about 17,000 reads per 10 s against 40,000 before | `scripts/evidence/k14/k14_atomic_cluster.sh` phase 9; `tests/test_k262_rw_span.py` | Limit of FUSE request size (architecture 7.3); the append wait is the cost of the fix |
| P28 | K171: only `close()`, `fsync()` and `O_SYNC` writes flush their own bytes | Beside another process that rewrites the same file without pause, `close()`, `fsync()` and an `O_SYNC` `write()` store their own bytes and return. `ftruncate()`/`truncate()`, `utimensat()`, `fallocate()`, an `O_APPEND` `write()` and a write on a file another mount has open still wait for every upload of the file and can return -1 `EIO` after the no-progress budget (D64) while the rewriter runs | `scripts/evidence/clientflush/close_beside_rewriter.py` | Those calls need every upload of the file marked before their next step |
| P29 | D93 (K252): after an `O_SYNC` or `O_DSYNC` `write()` fails, the range is unknown | After `write()`/`pwrite()` on an `O_SYNC` or `O_DSYNC` descriptor returns -1 `EIO` (or `ENOSPC`), `read()` on that mount shows the new bytes, and a later `fsync()` or `close()` may still store them; it returns 0 only once they are stored. Exceptions: bytes the members refuse for good are discarded and a later `fsync()` returns 0 without them (D86); a mount without cache rights on the file discards the call's bytes before it returns. Rewrite the range after the error, as on Linux | `tests/test_k252_mounted.py` | The bytes overlap earlier unsynced writes in the cache and cannot be taken back |
| P30 | K186 (D106, D66): a `read()` larger than 1 MiB is consistent per 1 MiB request, not per call | When it overlaps another mount's truncate or shrink it can return old bytes only, with a short count ending at a multiple of 1 MiB (a length the file never had); when the other mount truncates and rewrites, old bytes followed by new ones. A `read()` of at most 1 MiB into one page-aligned buffer is one request and returns the old file or the new one; unaligned buffers or `readv()` of small buffers make smaller requests. Nothing wrong is stored. Programs: treat a short count as short and read again, or read at most 1 MiB from a page-aligned buffer. Local XFS does not do this; ext4 buffered reads returned zeros inside in 75 cases | `scripts/evidence/k186/race.py` (characterisation: counts, does not fail) | Published limit (D106) |
| P31 | W53 (D120): `close()` of small files during a create storm beside large writers | `close()` returns 0; p99 101-122 ms instead of 37 ms, maximum 217-277 ms, on one server beside four 8 GiB writers; no error, no wrong result | Not in the POSIX suite (W41 storm measurement) | Known limitation of alpha 1.0 (user, Dec 13); cause in alpha 1.3 |
| P32 | `.efs/find` and `.efs/ls` are a catalog view refreshed every `EFS_QUERY_REFRESH_MS` (60 s by default) | `readdir()` and `lookup` under `.efs/find` do not show a file created less than about 60 s ago; no error; the namespace itself (`stat()`, `open()`, `readdir()` of the real directory) is current | Not a POSIX path: a query view ([efs-commands](efs-commands.md)) | Property of the query view, not a defect (fable, Dec 13) |
| P33 | K370: `fsync()` or `close()` `EIO` after the report of the written data took the whole 30 s | The call returns -1 with `EIO` after about 30 s although the data may be stored; a later `fsync()` can return 0. Treat the outcome as unknown: read the data back, or write again and `fsync()` | Not in the POSIX suite (seven mounts on one host, saturated disk) | Known limitation of alpha 1.0 (user, Dec 13), release notes L35; alpha 1.3 |
| P34 | K347: `read()` waiting behind a held-up `write()` of the same file | `read()` of two or more chunks of the written range returns -1 with `EIO` after about 16 s, and the wait cannot be interrupted | Not in the POSIX suite; not reproduced on a mount | Accepted limit (D125), release notes L37 |
| P35 | K356 (D141, L43): space returns late after `unlink()` on a full file system | After `unlink()` on a full file system, `write()`, `fsync()` and `close()` may return `ENOSPC` until the deleted file's space has returned, a delay that grows with the amount deleted; data already confirmed is not affected and the same write succeeds on retry once the space is back. XFS frees the space at once | none (VM fixture in K356) | Accepted for alpha 1.0 (D141); fix in alpha 1.2 |
| P36 | Asynchronous direct I/O | With the mount declining `FUSE_CAP_ASYNC_DIO`, a thread using libaio on an `O_DIRECT` file can wait in `io_submit()` for each request. Small random I/O can slow sharply. | K388, one file per job, L40 | Accepted cost (D129). |
| P38 | Bytes refused permanently | When the members permanently refuse the bytes, the failed flush discards them and releases cache rights. Both mounts see the stored version. A later `fsync()` can succeed without storing the discarded bytes. | K190, K236, L42 | D86 requires discard. D128 forbids discarded bytes from reappearing. |
| P39 | Other calls blocked by a dead client | In the K388 design a dead client can also block truncates and overlapping writes on a file it held open. The affected calls fail with `EIO` after their no-progress budget until the operator fences the session. | Wider scope of P25 and L30 | D133. Exact coverage depends on the member design. |
| P40 | Calls on a fenced mount | On the fenced mount only, between the fence and its next contact with a member, `read()` can return bytes older than another mount has since stored, and `write()` can return a count for bytes that are never stored. Its unflushed bytes are lost and its `fsync()` and `close()` return `EIO`. `read()` returns `EIO` once the mount knows it is fenced. From 1.0.3, on a mount fenced while it runs, `read()` of a file it had to itself may be answered from memory with older bytes: the check of the mount's right is at most 1 s old when a `read()` begins to be answered, and the reply itself may come a little later; after that `EIO` (longest seen 0.75 s; K668); a page of a mapping fetched in that time is such a read (by reading, not run). `stat()` and `fstat()` can answer from what the mount holds for up to 30 s, as before. No other mount sees wrong data. | P25, K005 | D92, D86 |
| P41 | Writer outcome after P34 | An error from the blocked `read()` does not tell the reader whether the concurrent `write()` succeeded. That write can still finish successfully. | K347 | D125 |
| P43 | A gap below another writer’s data | If one mount dies before sending its bytes and another has stored bytes farther along, the later bytes keep their offsets and the gap reads as zeros. The lost write alone cannot extend the file. | K190 | D72 |
| P44 | Space after a shrink | `ftruncate()` can expose the new size before `statfs()` shows the space back. | Logical truncate | D25 allows deferred reclamation only. |
| P45 | Eviction of an idle query | A new query can evict the least recently used idle stream when a member’s 16 slots are full. The next page of the evicted stream fails as stale. If every stream is busy the new query is refused. | K169 | D62 |
| P46 | First writes and extending writes | First writes to an existing file can take extra time to obtain cache rights. Extending a file can also be slower because `fsync()` waits for all publication records to apply. | K236 and K190. The D75 comparison measured 17–28% slower extending streams. | D73, D75, D83. D83 gives a new file's rights in the create; existing files keep the cost of their first writes. |
| P47 | A flush making progress | Continued fragment acknowledgements can keep `write()` or `close()` waiting beyond 30 s. The progress budget measures time without progress. | K171, K172 | D64, D80 |
| P48 | Unfenced shard after unmount (L45) | A `open(O_CREAT)` or `mknod()` returned `EIO` and the mount is unmounted before a member answers. The session revoke cannot fence one shard, because that shard has no quorum. When the shard recovers, a create already committed on it can appear: the file exists although the failed call returned `EIO`, and POSIX says a failed create makes no file. Shards the revoke reaches are fenced and cannot apply. | K372 (session fence; [K372](../status/k/K372.md)) | L45 (open for the user). No change in alpha 1.0; fixing it needs a quorum for the fence. |
| P49 | Directory spreading while a create is unanswered (L46) | While a directory is being spread, which starts when it passes 65,536 entries (default build), a create in it can be refused by a seal on its routed shard and still commit on the dentry shard the new layout gives. If the layout moves before the member answers, the file can still appear after a refusal. A directory already spread (HASHED) is not affected. | K372 | L46 (open for the user). Not changed in alpha 1.0. |
| P50 | `close()` waits for the file's publication (K130, K441) | `close()` of any descriptor open for writing, an inherited or close-on-exec copy included, waits until the file's written data is published, as NFS does; `fork()` plus `exec()` in a process holding such a descriptor can wait that long. On the same mount, `close()` of a descriptor opened read-only also waits while an `fsync()` of the same file is in flight: the Linux kernel's FUSE flush takes the inode lock that `fsync()` holds (NFS skips read-only descriptors; FUSE does not). A read-only `open()` on another mount waits for the writer's publication by design. | `tests/test_k441_readonly_close.py`, `tests/test_k130_leader_change.py` | Stated behaviour; [K441](../status/k/K441.md) |
| P51 | `close()` while `efs-fuse --stop` tears the mount down (K441) | A `close()` in flight while `efs-fuse --stop` tears the mount down can return -1 with `ENOTCONN` or `ECONNABORTED` (Linux FUSE; neither is in `close()`'s list). The bytes are stored, or the stop exits non-zero and reports the loss. Measured: `ECONNABORTED` in 3 and 5 of 1,584 rounds (eight copies at once, Dec 22). Kernel source: upstream v5.14 `fs/fuse/dev.c` `fuse_abort_conn` (:2110) ends in-flight and queued requests with `-ECONNABORTED` (`end_requests` :2070); `ENOTCONN` once the connection is gone (`fuse_get_req` :122); RHEL backport observed, not read. | `tests/test_k441_stop_close.py` | Stated behaviour; [K441](../status/k/K441.md) |
| P52 | Many writers on one range: a slow `write()` or `fsync()` (K386, D159) | When two or more mounts rewrite the same range, each `write()` followed by `fsync()`, a call normally returns 0 with the right bytes stored, but one writer can wait far longer than the others, because nothing orders them: up to 16 s with 8 writers, 30 s with 32, 46 s with 64 (Dec 18); 1.2 s with 2 writers and 3.0 s with 4 (Dec 23), and 12 s and 23 s there with eight copies of the test at once, each with its own cluster and file. One writer alone is not affected (0.4 s under that load). No error was seen in those runs. On 1.0.1 one `write()` returned `EIO` after 30 s without its turn and its bytes were not saved: once in three runs of one release test (two writers on each of two mounts for 60 s, RDMA, a loaded host); 30 rounds of the same load alone failed in none ([release notes](../release-notes/alpha-1.0.1.md)). A program with a timeout of its own can take the wait for a hang | `tests/test_k122_same_chunk.py`, `scripts/evidence/k386/eight.sh` | Limit of 1.0; writers served in order of arrival is planned for alpha 1.1 ([D159](../status/decisions.md)); [K386](../status/k/K386.md) |
| P53 | A lock request that was waiting when its mount was killed | The holder's unlock grants the waiting request of the killed mount, and the grant is held until the operator fences that client. Another mount's non-blocking `LOCK_EX\|LOCK_NB` on the file fails with `EAGAIN` for as long as the grant is held (measured: once a second for 300 s, no fence). `F_GETLK` reports that lock with pid 0 (measured). After the fence the non-blocking request succeeds in the fence second (measured, fence at 20.1 s). A blocking request from another mount, and a mount that is cut off rather than killed, were not measured. | Not in the suite. Measured by `scripts/evidence/setattr-stale/lock_fence.py` and `scripts/evidence/setattr-stale/lock_vanished.py` | Limitation, planned for a later release ([K557](../status/k/K557.md)): the server withdraws a waiting request only on `WAIT_CANCEL`, and a closed connection sends none (source reading of `src/server/raft_host.c` 21167–21186; not run). |

**Rare errors and test observations (D67)**

These observations include probes and tests that never failed on a mount. The register distinguishes them from accepted behavior.

| Row | What happened | Scope |
| --- | --- | --- |
| K215 | A late publication step near a shrink or outstanding append can leave `read()` failing with `EBUSY` or `fsync()` and `close()` failing with `EIO` until cleanup or append close. | Three apply-level orders only. Stored data remained correct. |
| K213 | Four intermittent test failures concerned tracing, an internal busy reply, a delayed daemon exit and missing statistics. Application calls succeeded with correct bytes. | Only these four are parked. The separate `test_k122_same_chunk` case blocks alpha. |
| K337 | During rolling restarts with quorum, `rename()` returned `EIO` once. | No repeat in 20 runs and 180 restarts. Stored data correct. |
| K346 | A `truncate()` from 300 MiB to 10 MiB reported `EIO` or `EBUSY` but the size changed. | One of nine runs on an unlanded K342 patch. No sighting on devel. |
| K350 | On one test host, a new fragment’s first write to XFS sometimes returned its full count with about 6 ms of system CPU instead of under 1 ms. | Regional and transient. Correct bytes. Warning and guide remain in VERIFY. |
| K348 | With seven mounts on a saturated disk, `fsync()` failed with `EIO` despite stored data. | K348’s corrected account records four in about 60 runs, one waiting on the append lock and three at PUT. P33 concerns REPORT. |
| K375 | After a stale refusal, `unlink()` retried with the current identity returned `EIO` once. | One of six loaded test runs, none in the following 20. Stored data correct. |
| K390 | Beside another mount’s append, `fstat()` reported a size 1,728 bytes short after an unaligned 1 MiB `pwrite()` and successful `fsync()`. | One of 24, then zero in 4,792 traced runs. Stored bytes for that write remain unknown. |

These requirements are **not waived as alpha limitations**: no unexplained
loss of acknowledged bytes or directory names, and no EIO from ordinary
writes on a healthy cluster. K38/K40 responsive-pressure fixes are merged
(waves 9 and 19); K43 still records writer BUSY after coordinator SIGKILL,
K48 an unexplained 95/96 listing after a replica halt, and W166 retains its
stalled-follower/production-window gates. Later passes do not close those
failures. See [open defects](../release-notes/alpha-1.0.md#open-defects-and-known-errors).

Also fixed in November and waiting for their run on the frozen candidate (VERIFY, not gaps): K159 (an open that meets a second replacement of the name returned `ESTALE`, about 0.6 per 1,000 renames), K161 (a create right after a successful `mkdir` of its parent), K164 and K166 (a create or rename into a hashed directory racing its `rmdir`), K156 (a `LOOKUP` of an existing directory returning `EIO`).

Decided limits that are not POSIX deviations: K151 (D56): the packer trails a sustained create load by tens of seconds (about 650 creates per second leaves it 20 to 30 s behind beyond the 60 s quiet age) and catches up when the load drops or quota pressure rises; K236 (coordinator, Dec 7; not a user decision): a killed `efs-bench` (since D88 it holds a pending open on each file it writes) leaves a file other clients can use, but its space is not freed by `unlink()` until an operator fences the bench's session, which the bench prints at start as `session uuid= epoch=`; K129 (user, Nov 21): a SIGKILLed appender keeps its OPEN append rows until an operator fences its session, and other clients' appends to that file fail with `EIO` after about 26 s (`append-foreign-open`); K10 and K52 (D40): read after `fork()` (P2).

Not POSIX deviations, but limits a user meets: no expiry options in the
`.efs` commands (expiry is operated with `efs-mgmt`, off by default; with
it on, a file whose deadline passed disappears from its directory like an
unlink and cannot get a second hard link while it has a deadline), no NFS
re-export, no macOS client, one export per cluster.

## Qualification and history

Current acceptance and unresolved defects are tracked in the
[release checklist](../status/alpha-1.0-2plus1-checklist.md).
The [October source audit](../status/2026-10/docs-audit-20261027.md) and
[earlier live audit](../status/2026-10/docs-audit-20261025.md) apply to their
recorded builds. Documentation edits do not rerun those gates.

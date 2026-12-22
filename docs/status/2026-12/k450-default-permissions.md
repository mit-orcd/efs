# K450: let the kernel check permissions (`default_permissions`)

Design note, Dec 22, source `c294ad09a`. No product code. Rows: [K450](../k/K450.md), [D180](../decisions.md).

## 1. Why the mount runs without it

`check_access` (support.c:874-879, from `7e442fa96`) says the option "would also gate the export root, which is owned by root", making the mount read-only for users. The mount now gates the top directory itself: `check_dir_wx`/`check_dir_x` have no exemption, and merge `fe4b6214d` removed the one for `utimensat()`. The comment is stale. One exemption is left: **listing** (getattr.c:494 skips `R_OK` for the root). Measured: top directory mode 0300, `listdir()` by its owner succeeds on today's mount and returns `EACCES` with the option. That is a second defect of the K451 kind; `ls` on Linux refuses.

## 2. What the kernel would then decide

With the option the kernel runs its ordinary checks (path search, `open()`, `opendir()`, `access()`, create, unlink, rename, sticky directories, `chmod()`, `chown()`, `utimensat()`) with capabilities, user namespaces, fsuid, supplementary groups and NFS server threads as on any Linux file system. It cannot be turned on for some of them only.

| Topic | Effect |
|---|---|
| Stale mode/owner | `attr_timeout` is 0 (lookup.c:21), so the kernel refetches before each check: a peer's `chmod()` is seen on the next call (measured: 000 refuses, 755 allows at once). Check and operation stay separate steps, as today. |
| Cost | One GETATTR for each check, including each path component. Measured below. |
| `access()` | The kernel answers it; `ll_access` is no longer called. |
| Virtual inodes | The kernel checks the virtual node's own mode; `virtual_access` (the parent's permission) stays. `.efs/stats` read by its owner worked. |
| ACLs | None to add: only `user.*` xattrs exist. |
| Truncate by descriptor, set-ID clearing | The kernel may send the clearing as a `chmod` in the same SETATTR (comment in `fuse_setattr_apply`). Owner `truncate()` of a 06755 file gave 0755. **Not tried:** a non-owner writer truncating or writing a set-ID file; this can turn into `EPERM`. |
| A name removed or replaced mid-call | **Risk.** The new GETATTR before `open()`/`chmod()` answers `ENOENT` for a gone inode; the K131/K167 paths return `ESTALE` so the kernel walks again, the GETATTR path does not. Run the K131/K167 mounted tests. |

Measured on fcstor006 (three members and two mounts on one host, loopback, non-root; 3 rounds of 1,000 calls):

| Call | Today | With the option |
|---|---|---|
| `stat()`, 5 components deep | 0.54-0.56 ms | 0.66-0.68 ms |
| `open()`+`close()` | 3.10-3.13 ms | 3.07-3.13 ms |

On a real network each extra GETATTR that reaches the metadata leader costs a round trip for each component. **Not measured:** GETATTR counts, a remote leader, create rates.

## 3. Sites that treat uid 0 as privileged

| Site | Calls | Linux tests |
|---|---|---|
| support.c:926 `check_access` | `open`, `opendir`, `access`, search, create, truncate by path | `CAP_DAC_OVERRIDE`, `CAP_DAC_READ_SEARCH` |
| support.c:952 `check_sticky` | `unlink`, `rmdir`, `rename` | owner or `CAP_FOWNER` |
| support.c:1027 `check_chown_perm` | `chown` | `CAP_CHOWN` |
| lookup.c:475 `check_utimens_perm` | `utimensat` | owner or `CAP_FOWNER`; touch also write permission |
| lookup.c:497 `mode_only` | truncate with set-ID clearing | not a check of its own |
| namespace.c:528 chmod | `chmod` | owner or `CAP_FOWNER`; `CAP_FSETID` keeps set-group-ID |
| namespace.c:551, :590 set-ID clearing | `write`, `truncate` | `CAP_FSETID` keeps the bits |

So sticky directories and uid 0 with dropped capabilities are the same decision: the option fixes every row the kernel checks; the set-ID rows stay the mount's.

## 4. Recommendation

**Turn the option on**, added by efs-fuse itself (beside `max_read`, main.c), not left to the caller. It fixes K450, the sticky and dropped-capability cases and the listing gap, with no capability code of our own. Condition: the root cells pass (`posix_root.py`, 62 XFS cases including the five K450 cells; `posix_identity.py`; K131/K167 mounted), and the GETATTR cost on a remote leader is accepted.

Dead code after that: `check_access` for `access`/`open`/`opendir`/truncate, `check_dir_x`, `check_dir_wx`, `check_sticky*`, `check_utimens_perm`, the owner test in chmod, `check_chown_perm`, `ll_access`. Stays: `virtual_access`, the set-ID clearing (until the tests say otherwise), `check_access` for virtual nodes.

**If not**, the `/proc` helper: asked only when a call would be refused; reads `/proc/<tid>/status` once (`ctx->pid` is a thread id); grants `CAP_FOWNER`/`CAP_FSETID` only if `CapEff` has it, the fourth `Uid`/`Gid` fields equal `ctx->uid`/`gid` (refuses nfsd, which overrides only the reported credentials), `uid_map` is the initial identity map, and `ctx->pid` is not 0. The caller sleeps in the call, so its id is not reused; after a kill it could be, and only a task that already passes the uid/gid match would be read. It fixes `chmod`/`utimensat` only.

## Not tried

Anything needing root: other users, `allow_other`, capabilities, sticky directories, user namespaces, NFS export. efs1-3 lack free space for a member today.

## 5. Remote members, and the K131/K167 cells (Dec 22)

Option-on build: the option added to `main.c`'s `-o` string, not committed. Both builds from devel `c48baea0b`, alternated.

**K131/K167**, fcstor006, loopback, two rounds: `test_k131_rename_open`, the write variant, `unlink_open.py`, `truncate_estale_live.py` and `held_capture_open.py` (fault builds) pass with the same errno results in both builds. A wider script of by-path calls against a mount renaming over the name (40 s) shows `ENOENT` on plain devel already for `stat`, `chmod`, `utimensat`, `chown`, `access`, `opendir`. Two cases appear **only with the option**, in both rounds:

| Call on the mount not renaming | Plain | Option on |
|---|---|---|
| `open(O_RDONLY)` | 0, 0 | 10, 7 `ENOENT` |
| `truncate()` | 0, 0 | 5, 7 `ENOENT` |

Path: the kernel's permission GETATTR of the replaced inode answers `ENOENT`, where OPEN and the truncate answer `ESTALE` and the kernel walks again. A fix would answer `ESTALE` for a gone inode in GETATTR without a handle.

**GETATTR requests per call** (members and leaders on fcstor007, mount on fcstor006; libfuse `-d`, 10 calls):

| Call | Plain | Option on |
|---|---|---|
| `stat()` depth 1 / 5 / 10 | 1 / 1 / 1 | 3 / 7 / 12 |
| `open()`+`close()` | 0 | 3 |
| create, 5 deep | 0 | 9 |
| `readdir()` of 1,000 | 1 | 4 |

LOOKUP counts are the same in both. Not every GETATTR need be a member RPC (the lookup memo answers some directory rows).

**Staleness.** Mount B changes a mode, then mount A calls `open`, `stat`, `create`, `listdir` (directory 000/755, and a file for `open`), with a create loop running on A: 4,500 calls in each build, 0 granted or refused the old way. Source risk not reproduced: `lookup_memo_take` (getattr.c, 50 ms, `LOOKUP_MEMO_US`) can answer a directory GETATTR from an earlier lookup's row, and another mount's `chmod()` does not clear it; a permission GETATTR would use it, today's checks fetch fresh. Group change: NOTRUN, the owner's result depends on owner bits alone. Owner change: NOTRUN (needs root); owner, group and mode come from one inode row in one reply (`fill_stat_from_inode`).

**Timing with a remote leader: NOTRUN.** No mount host was free for a performance hold. RDMA: NOTRUN (fstor007 held). So section 2's cost figures are loopback only.


## 6. Ruling and the `/proc` helper (Dec 22; built)

`default_permissions` is **rejected as it stands**: it shows `ENOENT` across a `rename()` (section 5), which today's mount does not, and costs 3 to 12 GETATTRs per call. It stays a later option with two conditions: GETATTR without a handle answers `ESTALE` for a gone inode, and the GETATTR count comes down. No timing run.

**One function**, `caller_capable(cap, uid, gid)` (support.c), asked **only when the ordinary owner/group/other rule is about to refuse** (or, for set-ID, about to clear bits). Every `uid == 0` test goes away as a grant of its own:

| Site | Ordinary rule, then capability |
|---|---|
| `check_access` (support.c:926) | mode bits; `CAP_DAC_OVERRIDE` (execute needs an execute bit or a directory), `CAP_DAC_READ_SEARCH` (read, and search of a directory) |
| `check_sticky` (:952) | owner of entry or directory; `CAP_FOWNER` |
| `check_chown_perm` (:1027) | owner changing to own group; `CAP_CHOWN` |
| `check_utimens_perm` (lookup.c:475) | owner, or touch with write permission; `CAP_FOWNER` |
| chmod owner test (namespace.c:560) | owner; `CAP_FOWNER` |
| set-ID clearing (namespace.c:583, :622), `mode_only` (lookup.c:497) | clear; `CAP_FSETID` keeps the bits |

`caller_capable` answers yes only if all hold: `ctx->pid > 0`; `/proc/<pid>/status` (`ctx->pid` is a thread id) shows fourth `Uid` and `Gid` fields equal to `ctx->uid` and `ctx->gid` and `CapEff` has the bit; and the inode's ids are mapped in the caller's user namespace (`/proc/<pid>/uid_map`, `gid_map`). The fsuid condition refuses a server thread that asks for another user (nfsd reports its own credentials in `status`).

Which ids must be mapped, per the kernel (v6.19, read Dec 22):

| Call | Capability | Kernel function | Mapped in the caller's namespace |
|---|---|---|---|
| permission check | `CAP_DAC_OVERRIDE`, `CAP_DAC_READ_SEARCH` | `generic_permission` (fs/namei.c) -> `capable_wrt_inode_uidgid` (kernel/capability.c) | uid and gid |
| unlink, rmdir, rename in a sticky directory | `CAP_FOWNER` | `__check_sticky` (fs/namei.c) -> `capable_wrt_inode_uidgid` | uid and gid |
| chown, chgrp | `CAP_CHOWN` | `chown_ok`, `chgrp_ok` (fs/attr.c) -> `capable_wrt_inode_uidgid` | uid and gid (current ids) |
| chmod, utimensat of another's file | `CAP_FOWNER` | `inode_owner_or_capable` (fs/inode.c) | uid only |
| chmod keeping S_ISGID | `CAP_FSETID` | `in_group_or_capable` -> `capable_wrt_inode_uidgid` | uid and gid |
| write/truncate keeping set-ID | `CAP_FSETID` | `setattr_should_drop_suidgid` -> `capable` | the initial namespace: identity map |

**`/proc` not readable** (`hidepid`, caller in a PID namespace the mount cannot see, caller gone): today's answer, which is yes for uid 0 and no for everyone else. So in those cases root with dropped capabilities stays granted, as today. This gap stays on the K450 row.

**`access()` (ruled Dec 22).** Linux checks `access()` with the real uid and, for a non-root one, without effective capabilities; `chdir()` and `chroot()` keep them. All arrive as one FUSE ACCESS request, and the last two always ask `X_OK` alone on a directory. So for a non-root uid the request asks no capability when the mask has `R_OK` or `W_OK` or the object is not a directory, and asks it for `X_OK` alone on a directory. Two differences from Linux stay, both for a non-root caller holding `CAP_DAC_OVERRIDE` or `CAP_DAC_READ_SEARCH`: `access(dir, X_OK)` returns 0 where Linux returns -1 `EACCES` (also for a path that leads through such a directory), and `faccessat(AT_EACCESS)` on a file returns -1 `EACCES` where Linux returns 0.

**Cost.** Granted by the ordinary rule: nothing. Refused: up to three small reads (`status`, `uid_map`, `gid_map`), no member request. uid 0 asks `CAP_FOWNER` (times) and `CAP_FSETID` (set-ID) before any attribute request, so it pays `/proc` reads and no request. Measured as root on efs1, three members on one host, `EFS_RPC_PROF` counts per call, devel 6740aa5aa and the branch identical: `utimensat()` on own and another's file 4 requests (2 GETATTR); `chmod()` 5 (3 GETATTR); `write()` with or without a set-ID bit 0 GETATTR.

**Staleness.** Mount B changes a mode, then mount A calls `open`, `stat`, `create`, `listdir` (directory 000/755, and a file for `open`), with a create loop running on A: 4,500 calls in each build, 0 granted or refused the old way. Source risk not reproduced: `lookup_memo_take` (getattr.c, 50 ms, `LOOKUP_MEMO_US`) can answer a directory GETATTR from an earlier lookup's row, and another mount's `chmod()` does not clear it; a permission GETATTR would use it, today's checks fetch fresh. Group change: NOTRUN, the owner's result depends on owner bits alone. Owner change: NOTRUN (needs root); owner, group and mode come from one inode row in one reply (`fill_stat_from_inode`).

**Timing with a remote leader: NOTRUN.** No mount host was free for a performance hold. RDMA: NOTRUN (fstor007 held). So section 2's cost figures are loopback only.


## 6. Ruling and the `/proc` helper (Dec 22; built)

`default_permissions` is **rejected as it stands**: it shows `ENOENT` across a `rename()` (section 5), which today's mount does not, and costs 3 to 12 GETATTRs per call. It stays a later option with two conditions: GETATTR without a handle answers `ESTALE` for a gone inode, and the GETATTR count comes down. No timing run.

**One function**, `caller_capable(cap, uid, gid)` (support.c), asked **only when the ordinary owner/group/other rule is about to refuse** (or, for set-ID, about to clear bits). Every `uid == 0` test goes away as a grant of its own:

| Site | Ordinary rule, then capability |
|---|---|
| `check_access` (support.c:926) | mode bits; `CAP_DAC_OVERRIDE` (execute needs an execute bit or a directory), `CAP_DAC_READ_SEARCH` (read, and search of a directory) |
| `check_sticky` (:952) | owner of entry or directory; `CAP_FOWNER` |
| `check_chown_perm` (:1027) | owner changing to own group; `CAP_CHOWN` |
| `check_utimens_perm` (lookup.c:475) | owner, or touch with write permission; `CAP_FOWNER` |
| chmod owner test (namespace.c:560) | owner; `CAP_FOWNER` |
| set-ID clearing (namespace.c:583, :622), `mode_only` (lookup.c:497) | clear; `CAP_FSETID` keeps the bits |

`caller_capable` answers yes only if all hold: `ctx->pid > 0`; `/proc/<pid>/status` (`ctx->pid` is a thread id) shows fourth `Uid` and `Gid` fields equal to `ctx->uid` and `ctx->gid` and `CapEff` has the bit; and the inode's ids are mapped in the caller's user namespace (`/proc/<pid>/uid_map`, `gid_map`). The fsuid condition refuses a server thread that asks for another user (nfsd reports its own credentials in `status`).

Which ids must be mapped, per the kernel (v6.19, read Dec 22):

| Call | Capability | Kernel function | Mapped in the caller's namespace |
|---|---|---|---|
| permission check | `CAP_DAC_OVERRIDE`, `CAP_DAC_READ_SEARCH` | `generic_permission` (fs/namei.c) -> `capable_wrt_inode_uidgid` (kernel/capability.c) | uid and gid |
| unlink, rmdir, rename in a sticky directory | `CAP_FOWNER` | `__check_sticky` (fs/namei.c) -> `capable_wrt_inode_uidgid` | uid and gid |
| chown, chgrp | `CAP_CHOWN` | `chown_ok`, `chgrp_ok` (fs/attr.c) -> `capable_wrt_inode_uidgid` | uid and gid (current ids) |
| chmod, utimensat of another's file | `CAP_FOWNER` | `inode_owner_or_capable` (fs/inode.c) | uid only |
| chmod keeping S_ISGID | `CAP_FSETID` | `in_group_or_capable` -> `capable_wrt_inode_uidgid` | uid and gid |
| write/truncate keeping set-ID | `CAP_FSETID` | `setattr_should_drop_suidgid` -> `capable` | the initial namespace: identity map |

**`/proc` not readable** (`hidepid`, caller in a PID namespace the mount cannot see, caller gone): today's answer, which is yes for uid 0 and no for everyone else. So in those cases root with dropped capabilities stays granted, as today. This gap stays on the K450 row.

**Cost.** Granted by the ordinary rule: nothing. Refused: up to three small reads (`status`, `uid_map`, `gid_map`), no member request. Root acting on another user's object takes the same reads on each such check, although the call succeeds. `stat()`, `open()` and create of one's own objects: unchanged, no extra GETATTR.

**Staleness.** Capabilities are read at the check, nothing is cached. Mode and owner come from the same fetch as today. A thread id is not reused while its caller sleeps in the call; after `SIGKILL` it could be, and only a task that passes the uid/gid match would be read.

**Cells.** `posix_root.py` (mounted, as root) and `tests/test_k450_capable.py` (unit, a fake `/proc`: a different fsuid, id ranges, unreadable `/proc`, pid 0). `/proc` with `hidepid` and a caller in another PID namespace were not run mounted.

**Result (efs1, built from the branch).** `posix_root.py`: EFS 70 PASS, 2 XFAIL (the two differences above), 0 FAIL, 4 SKIP, 1 NOTRUN, with [K455](../k/K455.md)'s cell passing; XFS 72 PASS, 0 FAIL. `posix_identity.py` passed. Run: `posix_root.py` with `--peer` a second mount of a three-member cluster, as root; the XFS control with `--xfs-control` on a `nosuid,nodev` bind mount.

**Proposed text for the pages (not applied).**

- [POSIX page](../../using/alpha-1.0-posix.md) P23, when this lands: "The mount checks permissions itself and reads the calling thread's capabilities from `/proc`. By a process that is not uid 0 and holds `CAP_DAC_OVERRIDE` or `CAP_DAC_READ_SEARCH`, `access(dir, X_OK)` on a directory it may not search returns 0 (Linux: -1 `EACCES`), and `faccessat(AT_EACCESS)` on a file it may only reach by the capability returns -1 `EACCES` (Linux: 0). Where the mount cannot read `/proc/<pid>` (hidepid, a caller in another PID namespace), uid 0 keeps every permission and no other capability counts."
- [Release notes](../../release-notes/alpha-1.0.md), in place of the K450 and K451 lines: "A non-root holder of `CAP_DAC_OVERRIDE` or `CAP_DAC_READ_SEARCH` gets 0 from `access(dir, X_OK)` where Linux returns `EACCES`, and `EACCES` from `faccessat(AT_EACCESS)` on a file where Linux returns 0. To be fixed in 1.2."

## 7. Mounted cells as root (Dec 22, efs1)

Product `0bbe6bd53` with `tests/posix/` from this branch; efs1 (Fedora 42 aarch64, kernel 6.19.14, libfuse 3.18.3), three members on one volume over loopback TCP, `--quota 256M`, two mounts made by root with `-oallow_other`, `default_permissions` off. Verdicts: **K451 PASS; K450 and K455 FAIL (red, as expected); stale `stat()` FAIL.**

| Cells | XFS control | EFS |
|---|---|---|
| `posix_root.py` (with `--peer`) | 63 PASS, 0 FAIL, 3 SKIP, 2 NOTRUN | 58 PASS, 5 FAIL, 4 SKIP (POSIX ACLs), 1 NOTRUN (needs remount) |
| K451 `timestamp_export_root_readonly` | PASS | PASS |
| K450 four `fowner_*` cases | PASS | FAIL: `EPERM`/`EACCES` with `CAP_FOWNER` |
| K450 `userns_capabilities_refused`, sticky directories | PASS | PASS |
| K455 `export_root_list_requires_read` | PASS | FAIL: `listdir()` succeeds, errno 0 |

**Lookup memo, second user** (`tests/posix/memo_two_users.py`, 100 rounds each, root changes on mount A, uid 65533 asks on mount B): after `chmod(d, 0700)` returned, `stat(d)` gave the old mode 0755 in 50; after `chown(d, root)` returned, the old owner in 38. `listdir`, `access`, `stat` of a child, `open` and create were refused in every round: stale attributes, no stale grant. The same cell with the memo off was run only with one user (section 5 cell, 0 of 400 stale).

Commands, as `admin` on efs1 in the built tree (`make EFS_FUSE_PREFIX=/data1/efs/libfuse/3.18.3 efsd efs-fuse efs-mgmt tests/faults/efsd`; `cc -o identity_probe tests/posix/identity_probe.c`): the driver starts the cluster and runs `sudo python3 tests/posix/posix_root.py <mnt-a> identity_probe --tag T --evidence DIR --peer <mnt-b>`, then `sudo python3 tests/posix/memo_two_users.py <mnt-a> <mnt-b>`; XFS: the same `posix_root.py` with `--xfs-control` on a `nosuid,nodev` bind mount of a root-owned directory. Raw logs: efs1 `/data1/efs/runs/k450-cells`.

## Cost of the /proc reads (Dec 22, without root)

No root on a physical host, so: a process in `unshare -U -r` holds every capability and its own uid is mapped; its `open()` of its own mode-0000 file is refused by the mode bits and then granted after `caller_capable` reads `status`, `uid_map` and `gid_map`, the path root takes on another user's 0600 file. Source 245f7eae2 (devel eaeed0a4a for arm C), client fcstor005, three members on fcstor004 (leader remote, TCP), one cluster, arms alternating, 1,000 files, five rounds; times are per call, `open()` includes `close()`.

| Arm | `open()` median (range), us | `stat()` median (range), us | `/proc` reads per `open()` / per `stat()` |
|---|---|---|---|
| A: branch, mode 0000 | 2467 (2444..2496) | 177 (174..184) | 3 / 0 |
| B: branch, mode 0600 | 2521 (2470..2573) | 176 (175..193) | 0 / 0 |
| C: devel, B's files | 2478 (2404..2535) | 174 (173..185) | 0 / 0 |
| D (extra): branch, 0600 files in a mode-0000 directory | 2430 (2390..2507) | 207 (206..216) | 3 / 3 |

- One check (the three files) by itself: 25.5 us (20,000 calls, `readcost.c`), about 1% of an `open()`. A minus B is inside the range of the runs.
- `stat()` of a file needs no check of its own. When the lookup needs the capability (D) it costs 31 us more, 18% of a remote-leader `stat()`.
- Reproduce: `scripts/evidence/k450/userns_cost.sh BINDIR SEED MNTBASE OUTDIR` on the client of a running cluster (BINDIR/head and BINDIR/base hold the two `efs-fuse`); it runs `scripts/evidence/k450/userns_cost.py` and `scripts/evidence/k450/readcost.c`.


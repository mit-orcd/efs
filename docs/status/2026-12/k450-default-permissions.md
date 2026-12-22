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

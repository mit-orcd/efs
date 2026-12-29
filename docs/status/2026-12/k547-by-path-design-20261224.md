# K547 step 2: attributes by path, ownership checked at apply (design, 1.0.2)

Ordered by the tech lead on Dec 24, after [the grant rule](k547-grant-check-design-20261224.md). Devel
`6bff6dad0647`; by source; no code changed; no host.

**What it stops, and what it does not.** It stops a change that lands on the wrong file because a damaged store gave
the client a wrong number: the applying replica reads the owner from its own row. It is **not proof of who the
caller is**: the sending mount states uid, groups and capability, and a replica believes it. A caller that is root,
or holds the capability, passes on any file.

## Today

The client alone checks (`efs_fuse/namespace.c` 561, `check_chown_perm` and `check_access` in
`efs_fuse/support.c`), against the row it was told. The four commands carry a session and no caller. Red for two of
them in `tests/test_k547_grant.c` (`chmod` and `setxattr` by a stranger on a 0600 file).

## The four commands carry the caller

`SETATTR`, `UTIMENS`, `XATTR` and `TRUNCATE` (client request and log command) gain: uid, gid, supplementary groups
(bounded, as in the query message), and two bits the mount sets: *capable* (its check passed only by a capability)
and, for truncate, *by open handle*. Apply reads the row in the inode's group and refuses: ownership rows with `EPERM` (a
new wire code beside `EFS_ERR_ACCES`), permission rows with `EACCES`. A refusal needs no damage: a `chown` from
another mount between the client's check and the apply reaches it, and the answer is then what POSIX says.

| Change | Accepted when (`capable` passes every row) |
| --- | --- |
| `chmod` | caller owns the file; **or** the new mode only clears set-ID bits and the sender holds the file's lease row (K392: a `write()` by a non-owner, whose descriptor may be another uid's or older than a `chmod`, `namespace.c` 577) |
| `chown`/`chgrp` | caller owns it, keeps the owner, and the group is unchanged or one of the caller's |
| `utimens` with given times | caller owns it |
| `utimens` "now" | caller owns it or has write permission; the request must say which of the two it is |
| `setxattr`/`removexattr` `user.*` | write permission; POSIX ACL names: owner; `trusted.*`, `security.*`: capable; removing `security.capability` with write permission |
| `truncate(path)` | write permission (mode bits, **not** ownership) |
| `ftruncate(fd)` | the sender's lease row for the file, as in the grant rule: permission was checked at `open()`, and a later `chmod 000` must not fail it |

The lane halves of `utimens` (`lane_bits`, the other group) carry no row and are not checked; the home entry is.

## Cost

No extra entry, round trip or KV read: apply already reads the row. Each of the four commands grows by 16 bytes plus
4 per group. `ftruncate` adds one point read (the lease row).

## Limits

- The verdict comes from each replica's own row. A replica whose row is damaged now answers differently from the
  sound ones (it refuses what they apply, or the reverse) and drifts further; [K545](../k/K545.md) covers what such
  a member does once it notices.
- A wrong number that names a file of the same owner passes.
- The mode-bit evaluation exists only in the client today (`check_mode`); it moves to shared code, not copied.

## Upgrade, tests

A wire and log change, so protocol and `identity.bin` versions go up as on the grant page; no mixed builds. Owed
before a landing form: a unit per table row (accepted and refused), then the POSIX suites on a mount as two users,
with a refusal count of 0 (NOTRUN, no host).

**Not checked:** which internal client paths send these commands besides the ones named (a grep of the FUSE client
found `chmod`, `chown`, `utimens`, `truncate` from `namespace.c` and `fuse_kill_privileges`; `efs-bench` sends
`utimens`); the kernel's own set-ID clearing through `SETATTR`; default ACL inheritance at create.

# K398: design facts before the fix (Dec 14)

The row: [K398](../k/K398.md). The failure and its probe: [k398-reformat-20261214.md](k398-reformat-20261214.md).
Everything here is by source, `devel` `b2f4e212e`. Nothing is built.

## The declaration today

`struct efs_msg_client_hello` is magic, version, features; the reply is rc, version (`protocol.h`). **Neither direction
carries the cluster's identity**, so part 1 needs a wire change (version 25 to 26).

The identity exists: the seed mints a random 64-bit `cluster` when a store is formatted (`member_store.c`,
`mint_token`), every member stores it, and the client receives it in the membership record at mount.

## Part 1: refuse at the connection

| | proposal |
|---|---|
| request | adds `cluster`: what the client mounted; 0 before its first membership record, and for `efs-mgmt` |
| reply | adds `cluster`: the member's own; 0 while joining or unformed |
| member refuses | both nonzero and different |
| client refuses | reply's `cluster` nonzero and different from the mounted one, before any request |
| either side 0 | no verdict: a member that cannot yet say is retried, never a fence |

Every client connection is declared through `protocol.c` (`efs_fd_declare`, `efs_conn_declare`) and every member checks
in `efs_decl_gate_frame`, so each side has one place.

## Part 2: fence the mount

**The fence has to be raised by the declaration check, not only by `view_refused_locked`.** Once part 1 refuses the
connection, the client never gets the new cluster's membership record, so `view_refused_locked` is not reached for
another cluster. Keep the fence there too (a divergent record from the same identity).

The view thread connects every second (`EFS_VIEW_POLL_MS`), so the mount learns within about a second with no call
from the program.

What honours the fence today: `read()` (D92, `ll_read`), a `stat()` answered from the mount's own rights
(`efs_client_session_usable`), `write()`. Not seen in the handlers: `lookup`, `getattr` from a member, `open`,
`readdir`, `flush`, `fsync`. Each needs the check, so that every call answers the fence's `EIO` and `fsync()`/`close()`
never return 0 after a failed `pwrite()`.

A buffered `read()` or `mmap` of pages the kernel already holds does not reach the daemon. It returns old bytes, never
the new file's; the row allows that. Making those fail as well would need the inodes invalidated at the fence.

## State held across the restart

| state | what stops it |
|---|---|
| session id | refused at the connection by part 1 (without it: unknown session, fence at the next admission) |
| leases and cache rights | part 1 for anything sent. Rights used **locally** are trusted for up to 30 s after the last session proof, without a connection: old bytes until the view thread's refusal fences (part 2) |
| lock owners | part 1 for requests. The new cluster does not know the lock and grants it again; the old program still believes it holds it, and learns only from the fence's `EIO` on its next call |
| append reservations | refused at the connection by part 1 |
| resent opids | refused at the connection by part 1: the resend needs a new connection, declared first |

Not checked: that the RDMA data path cannot reach a member without a declared connection first.

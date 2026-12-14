# K398: design facts and the fix on the branch (Dec 14)

The row: [K398](../k/K398.md). The failure and its probe: [k398-reformat-20261214.md](k398-reformat-20261214.md).
By source and by test, the branch `claude/k398-fence`. **Not landed.**

## Wire

Every change of bytes on the wire takes the next number: this is 25 → 26. The client declaration gains `cluster` (what
the client mounted) and `features` bit `EFS_HELLO_F_ADMIN`; the reply gains `cluster` (the member's own). The seed
mints `cluster` when a store is formatted (`member_store.c`, `mint_token`): it draws again while the value is 0 and
asserts it is not, so 0 only ever means "cannot say".

Mixed builds were refused between daemons already (the join `HELLO` carries the build id). A mount or tool was refused
on the version only. A 25 binary and a 26 one refuse each other at once with a logged line: the member refuses the
16-byte declaration and answers; the client refuses a reply of the other length.

## Part 1: refuse at the connection

| case | verdict |
|---|---|
| member and client name different clusters | both refuse (`EFS_ERR_FOREIGN`) |
| client has an identity, reply says 0 | client refuses (`EFS_ERR_UNFORMED`) and sends nothing on the connection |
| declared 0, no server or operator flag, member has an identity | served the membership record, node list, Raft status and heartbeat only |
| member has no identity yet | no verdict from the member; it holds no cluster's data |

The operator flag is said by `efs-mgmt` and each C harness in its own `main()` (`efs_declare_admin()`), never from the
environment and never by `efs-fuse` (`test_live_protocol_version.py` reads the sources). A connection that names a
different cluster is refused with the flag set too. It is not authentication, like the server bit.

Every client connection is declared through `protocol.c` and every member checks in `efs_decl_gate_frame`. RDMA, by
source: the upgrade is asked on the TCP connection after an accepted declaration (`client/node_cache.c`,
`server/peer_pool.c`); the member refuses an upgrade on an undeclared or limited connection, and the same
`server_handle_conn` loop, with the same gate state, serves the frames afterwards. A member restart drops the queue
pair.

A refused connection counts against the member like a failed dial, so it goes into the same back-off as a dead one.

## Part 2: fence the mount

One foreign answer can be a reused address while the mount's own cluster is healthy, and the fence is permanent. So
one foreign member is only refused. The mount fences when **more than half of its node table** answers as another
cluster. The view thread asks every second (`EFS_VIEW_POLL_MS`), so a mount that makes no call is fenced too.

A fenced-for-replacement mount answers `EIO` on every entry of its FUSE table: `read`/`write` by the session fence,
the rest by a check at the top of each handler. `init`, `destroy`, `forget`, `forget_multi`, `release`, `releasedir`
are left alone, so unmount works. `copy_file_range` and `ioctl` are not in the table. An ordinary session fence is
unchanged.

A buffered `read()` or `mmap` of pages the kernel already holds does not reach the daemon: old bytes, never the new
file's.

## State held across the restart

| state | what stops it |
|---|---|
| session id | refused at the connection |
| leases and cache rights | nothing is sent. Rights used **locally** are trusted for up to 30 s after the last session proof: old bytes until the fence |
| lock owners | requests are refused. The new cluster grants the lock again; the old program learns at its next call |
| append reservations | refused at the connection |
| resent opids | a resend needs a new connection, declared first |

## Test

`tests/test_k398_reformat.py` (three members, FUSE). Red on `devel`: 7 leaks of new-cluster data, 10 calls without
`EIO`. On the branch: one foreign member leaves the mount reading and creating; members answering 0 are sent nothing
and do not fence; after the re-format a mount that made no call is fenced, no call returns new bytes, every call and
every operation of the table answers `EIO`, and the fenced mount unmounts cleanly. A source check in the same test
fails when a table entry has no fence check or no walk. Unit: `tests/test_declaration_gate.c`.

**Over RDMA** (`fcstor005`, `EFS_TRANSPORT=rdma`, mount logs say `transport rdma`; the log line names the
default device, `mlx5_0`, and which device carried the connections is not shown: `EFS_RDMA_DEV` was not set): the first version of the
test (`35744a6b4`: the re-format cells only, which `devel` can run) is red on `devel` `ea53b2821` 3 of 3 (6, 7 and 7
leaks, 10 calls without `EIO`); the test above passes on the branch 3 of 3. Eight copies at once, three rounds, TCP:
24 of 24, 72 to 104 s. Logs: `byhand-k398-rdma-20261214.tar.gz`, sha256
`ca479e5f59b81fe3fb8c9d08cfb30cda04c6bb0750d7c9f0f1562afa852c1541`.

## Three questions from the review, by source

1. **No pooled connection is dialled before `efs_declare_mounted`.** `efs_fuse_bootstrap` dials four times before the
   identity is set: `efs_client_discover_nodes`, `protocol_check`, `raft_bootstrap_metadata` and
   `efs_client_view_mount`. Each uses its own socket and closes it, and sends only `LIST_NODES`, `RAFT_STATUS` or the
   membership read, which a limited connection serves. The first pooled dial is after `efs_client_session_start`.
2. **The gate does not re-check; a mount never keeps a connection answered 0.** A formed member reads `identity.bin` in
   `member_store_open` (`efs_declare_member`) before `efsd` listens, so it cannot accept a client before it knows its
   cluster. A joining store does listen with identity 0 (`join_as_new`), and the connection it accepts then is not
   limited. A mount has named its cluster, so `declare_check` turns that reply into `UNFORMED` and every caller of the
   declaration closes the socket on any error. A program that ignored the reply would keep full service; none in the
   tree does.
3. **`UNFORMED` from a pooled dial never reaches a program as such.** The dial returns no connection and counts as a
   failed dial (`EFS_NODE_DOWN_FAILS` in a row mark the member down for `EFS_NODE_DOWN_MS`), so the caller retries
   within its budget. A normally restarting member does not answer 0 (point 2). Only a joining store, a store with no
   identity yet, and the fault hook do.

Member-to-member declarations carry 0; the join `HELLO` has its own checks. The `SERVER` and `ADMIN` flags skip the
limit and are not authentication (L22).

**Can a mount run with identity 0? No.** `efs_declare_mounted` has one caller, `efs_client_view_mount`, and it is reached
only with a record that passed `efs_member_view_parse_reply`, which ends in `efs_membership_valid`
(`src/common/membership.c`: a record with `!ms->cluster` is invalid). With no such record the function fails after its
40 rounds and `efs_fuse_bootstrap` returns 1 (`src/client/efs_fuse/main.c`, "K33: the committed record this mount
starts from"): the mount does not start. The first pooled dial is after it (answer 1). No flow needs a mounted client
without an identity; `efs-mgmt` and the live tests are not mounts and declare `ADMIN`.

**Over InfiniBand, device named (Dec 14, `fcstor003`).** `EFS_TRANSPORT=rdma`, `EFS_RDMA_DEV=mlx5_2`, members and
mounts on `172.16.223.57` (the tracker's device and address; the logs say `rdma on mlx5_2`), 200 Gb/s InfiniBand,
loopback on one host. The re-format cells (`35744a6b4`) are red on `devel` `7c818e057` 3 of 3, and the branch's test
(tree `4e0f8eccf`) is green 3 of 3. Logs: `byhand-k398-rdma-mlx5_2-20261214.tar.gz`, sha256
`74a6a0debf1958e0649d159a5533bfd0e3a3a7b5a4687f76189b444aefceb2ce`.

**Gates on `fcstor005`, tree `4e0f8eccf`** (no RDMA device set, so none is named): build, `py_compile` on Python 3.9,
`make -i test` clean, `k36`, `k36seg`, `k21` seven clients and `asan-check` (144 run, 0 failed) pass; `posix-core` and
`posix-2client` pass (verdict `NOTRUN` only for the unselected identity gate); `sixcut` fails `hand-overs never settled`
(known, [K395](../k/K395.md)). `make -i test-long` had five ignored failures:

| Test | Cause | State |
| --- | --- | --- |
| `test_k54_member_down_fence`, `test_expiry_policy_live`, `posix_expiry --private` | this branch: hand-built declarations gave the 24-byte body a length of 17 | fixed in `5ccddb463`, all three pass (`fcstor011`) |
| `test_k122_same_chunk` | longest call 1.27 s over the 1.00 s bound; 3 of 3 pass on the branch, 1 of 3 fails on `devel` | timing, not this branch |
| `test_k211_turn_content` `past` | fails 3 of 3 on the branch and on `devel` `7c818e057` | [K388](../k/K388.md) |


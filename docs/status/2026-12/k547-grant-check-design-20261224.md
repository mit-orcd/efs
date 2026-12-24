# K547: what a member checks about the sender, and a rule for it (design, not built)

For [K547](../k/K547.md), bucket 1.0.2. Verdict: **defect shown** (FAIL) on the Mac, by the red unit
`tests/test_k547_grant.c` (build line in its header), by the K543 route: B's create carries A's live file number,
the sound store gives B another one and no open of A's file, and B then writes to it on a lane of either group
(chunk 1 leaves size 131088, as in the cell) and chmods it to 0666: 3 of 3 accepted. Source `6bff6dad0647`, read
on the Mac; no host run.

## Apply paths that change a file's bytes, size or attributes

`raft_host.c` = `src/server/raft_host.c`. "Session" = the sender's session is current.

| Command (raft_host.c line) | Checks about the sender |
| --- | --- |
| REPORT_PUBLISH 3906, REPORT_APPEND 3992 | session; `efs_delegation_publish_group` (delegation.c:214) |
| PUBLICATION 3854 (publish.c:890) | the same function |
| with grant 0 (delegation.c:166) | **nothing**: accepted unless someone holds exclusive rights |
| SETATTR 2476 | session; no grant in flight (`unbarred`) or the sender's barrier; no open, no uid |
| UTIMENS 2545 | the same (attr.c:561) |
| XATTR 2503 | the request id only; session checked by the proposer and again at apply; no open or owner |
| TRUNCATE 2606 (append.c:525) | session; SHARED phase or the sender's barrier; compares what was seen |
| APPEND_ATOMIC 3275, CATCHUP 3289 | session |
| APPEND_COMPLETE_ATOMIC 5429 | the reservation's owner |
| ACTIVATE_LANE 2659 | session in the fenced form; the unfenced form is also accepted |
| CREATE, UNLINK, RMDIR (nlink, ctime) | session, names; no open |
| DIR 3325, TXN and TXN_BATCH 4010/4164 (rename, link, cross-group) | apply the proposer's row images; no sender check seen |
| SESSION (lease open/close, delegate, hold), LOCK | session; change no bytes, size or attributes |
| PUT_TICKET admit/settle, expiry, mkfs, members | change no file bytes or attributes |
| degraded, recovery, sweeps, pack, reap | sent by members, no client sender |

Nowhere does apply ask whether the sender has the file open. A stranger's write in the K543 cell (case u2,
devel and 1.0) left another user's 0600 file at 131088 bytes.

## Rule proposed for publications

A record with grant 0 is applied only if its session holds a lease row (normal or pending) for
(file, generation). A record with a grant keeps today's check.

- **Who has one:** every FUSE open and create registers it before the first write; `efs-bench` holds a pending
  open for this reason already (efs_bench.c:443). A shared writer therefore passes unchanged.
- **Refusal:** `EFS_ERR_DELEGATION` (-36), the existing per-record verdict. The client keeps its bytes, does
  not rebase them into a new unconditional write (write.c:8372), and the writer gets EIO at `fsync()`/`close()`.
  There is nothing for a sender without an open to do next.
- **Risk to prove first:** any legitimate publication that arrives after its lease is gone (retained bytes
  after a failed close, release order, mmap writeback) would become EIO. Not checked. Gate: count refusals in
  the whole POSIX suite and the fault cells with the rule on; the count must be 0.

**The other group.** Lease rows live in the inode's group; a lane of the other group cannot read them at apply.
Lanes alternate groups, so every odd chunk is in the other one: the reported write (chunk 1) is one. Lane 0 is
always in the inode's group.

| Option | Stops the reported write | Still accepted | Cost |
| --- | --- | --- | --- |
| A: check at apply in the inode's group, on publications and on ACTIVATE_LANE | yes, at activation: the 1000-byte file had only lane 0 | an already active lane of the other group | one KV point read per file per REPORT; no entry, row or wire byte |
| B: A, plus the other group's leader asks the home group before proposing | yes | the same lanes when the damaged member leads (its own table shows B's open) | plus one cross-group read per (mount, file) |
| C: mirror open leases to the other group | yes | nothing | one raft entry per open for writing |

B's create puts B's open on the right number on sound members, and on the live number only on the damaged one.
So A's apply check holds on sound members whoever leads. B's proposer check does not: with the damaged member
leading both groups it passes. In the K543 cells the writes landed after that member was stopped.

**Chosen (fable, Dec 24): B for 1.0.2.** C, a raft entry per open, is not taken for its cost on every healthy open.

**What B leaves open.** The other group's lanes are checked by the proposer only. A damaged member that still
leads both groups answers the check from its own table, which shows the stranger's open, and sound members apply
the publication on an already active lane of the other group. With [K545](../k/K545.md) (a member that cannot
apply steps down), B's gap needs damage that has not yet been noticed.

**A writer whose grant was recalled** still has the file open, so it publishes with grant 0 and passes. A record
that carries the old grant is refused -36, as today. **Release order** (release.c): the lease CLOSE runs whatever
`efs_delegation_detach` returned, so a last flush that failed does not keep the open. Kept bytes under an
exclusive grant carry that grant and are judged by it; whether a shared writer can publish after its last CLOSE
is not proven either way. That is the risk above.

## SETATTR, UTIMENS, XATTR, TRUNCATE by path

No open exists (`chmod(path)`), so there is no grant to ask for, and the member is told no caller uid: the
client alone checks permission (lookup.c:446). The only member-side rule would be to send the caller's uid and
groups in the command and check ownership at apply. It stops a wrong number, not a forged uid, and changes four
commands. **For fable to decide separately; not part of the rule above.**

## Condition 1: a legitimate publication whose lease row is gone

**Answer: no case found, so no client change before B.** The rule looks at lease rows for grant 0 only, and grant-0
bytes come only from a shared-mode `write()`, which publishes or discards them before it returns, so before any
RELEASE. `tests/test_k547_no_grant0_bytes.py` (green on devel; a change that breaks a case reopens this):

| Case | Why there is none | Unit |
| --- | --- | --- |
| Bytes kept after a failed `close()` | A shared-mode failure discards what the call staged (O_APPEND too: it stages only after a reservation, which it then holds and gives back). Exclusive-mode bytes carry their grant, not 0 (next paragraph) | A; B |
| Release order | A grant-0 publication ends inside its `write()`; exclusive holders drain with their grant before they give it back | A |
| `mmap` writeback | No shared mapping: every open and create is `direct_io`, `DIRECT_IO_ALLOW_MMAP` is not requested (libfuse 3.18.3 does not set it by default, `fuse_lowlevel.c` 2801-2817), `WRITEBACK_CACHE` is cleared | C (source only) |
| Shared writer after its last CLOSE | As release order | A |

**Exclusive bytes, by source, only partly shown:** unit B shows that the entry and its grant outlive the last
close while nothing gave the rights back. It does not show that no path zeroes the grant with bytes left:
`set_mode(f, 0, ...)` runs when the server's view names no owner (`delegation.c` 541 and 570). The server drops an
owner on the mount's own surrender (after its drain), or by fence, recovery or reclaim, where the session or the
file is gone. Not proven by a unit.

The last close does send the lease CLOSE without asking whether bytes are unpublished (`release.c`, `open.c` 608);
that is harmless as long as the table holds. My first answer on this page's history (hold the lease row,
`f97c1e14ee`) rested on that alone and is withdrawn.

**The mount's answer**, PASS (TCP, quota 4G per member; fcstor004, kernel 5.14.0-687.39.1.el9_8, head `44abe7c660`, three members, one mount,
private libfuse 3.18.3): `MAP_SHARED` fails with errno 19 `ENODEV`, with and without `PROT_WRITE`; `MAP_PRIVATE`
maps, and a store into a writable private mapping leaves the file unchanged. `tests/test_k398_reformat.py` maps
`MAP_PRIVATE`, `PROT_READ` (line 190): FUSE refuses only shared mappings under `direct_io`; a private one is filled
through the page cache and is never written back.

Reproduce with `scripts/evidence/k547/mmap_fact.py` (its header has the command). Built with `make all tests/faults/efsd`; stores under `/data1/05/k547m-100432`, logs in
`~/orcd/scratch/efs/k547m/100432` (kept). On the same host and head: `test_open_interface`,
`test_k547_no_grant0_bytes.py`, `test_k547_lane.py`, `test_report_activation.py` and `test_fuse_lease_retention.py`
passed; the build had 22 warnings (not compared with devel).

The gate's posix run shows the same on RDMA (gate part 5, `5ae80a04032c`, read by the tech lead):
`~/orcd/scratch/efs/gate101/5ae80a04032c/p5/084125/q3r/o/gates/posix-extras/results.tsv` on node9901 has
`mmap_write_read SKIP mmap unsupported: [Errno 19] No such device` and `mmap_private_not_visible PASS`.

**Not in the 1.0.2 trial:** the check where the lease is dropped (`44abe7c660`, the `lease-close` line and its abort);
its author has not run it against the fault cells.
**A refusal that can happen:** a shared `write()` that already returned EIO with an unknown REPORT outcome can
still reach the server after the CLOSE and get -36. Its bytes were discarded at the client.

**Not proven:** publishers that are not the FUSE client; a mount run of the cases (close() failing with a member
down, then recovery); a refusal count of 0 over the suites (NOTRUN, no host).

## Condition 2: `ACTIVATE_LANE` without a session, and `XATTR`

- **`ACTIVATE_LANE`, 25-byte form: was a way in, now refused (changed on this branch).** The way in is the pair:
  a sender without the file open activates the lane with no sender named, and the other group then takes its chunk,
  past a check that sits on activation. No server path sends that form: `ACTIVATE_LANE` is proposed only by a REPORT
  (`host_pub_pack_inner`, `host_report_once`), and a REPORT without a session is refused (`raft_host.c`, "Every
  REPORT names the mount session", K5). `tests/test_k547_lane.py` runs exactly the sequence (stranger, lane 1 not
  active, sessionless activation, publish of chunk 1): red before (rc 0, lane active, published), green with the
  refusal (`EFS_ERR_PROTO`). The comment at the apply is corrected. The fenced form gets B's lease check.
  **Limit:** the other group's apply does not read the inode's lanes, so this stops the sequence only through the
  proposer returning on the refusal; a proposer that ignores it is B's documented gap.
- **`XATTR`: a way in for the attribute.** The proposing member checks the sender's session (`host_sess_gate`) and
  the apply checks it again through the operation probe (`efs_session_accept_floor`, `meta_apply/init.c` 274);
  neither checks an open, a grant or an owner. Red in
  `tests/test_k547_grant.c` (B's `setxattr` on A's 0600 file, rc 0). It belongs to the by-path step, with
  `chmod`, `utimens` and `truncate`.

**Sender-less requests.** A REPORT without a session is already refused by the raft host, so a grant-0 record
always has a sender for the lease check (unit: `tests/test_k547_lane.py`, `host_report_once()` with no session). An earlier version of this page said the opposite from `handler.c` alone.

## Upgrade from 1.0 or 1.0.1 (condition 3)

A fresh cluster; no mixed builds. Both numbers are needed:

| Who compares | Where | What it stops |
| --- | --- | --- |
| Member to member, client to member: exact `EFS_PROTOCOL_VERSION` (27) at CLIENT_HELLO, before any other frame | accept `src/server/handler.c` 283, `src/common/protocol.c` 963; dial `protocol.c` 871, used by `src/server/peer_pool.c` 319 (the only dialer in `src/server`) | two builds talking to each other |
| Member to its own store: exact `IDENT_VERSION` (16) in `identity.bin` | `src/server/member_store.c` 122 ("another build wrote this store; format a new cluster"), at start (`efsd.c` 1740) | a new build replaying an old store's log under the new rule, and an old build on a new store |

The protocol number is kept in no store, so a protocol bump alone leaves an upgraded binary free to start on old
stores; members that had applied different lengths of the log would then decide old entries by different rules.
**Mechanism: both numbers, one pair for the release** (fable): 1.0.2 takes protocol 28 and identity 17 once, in
one commit the tech lead places with the first 1.0.2 fix; K547, K507's status reply, the by-path commands and
K506's segment version ride on it. This branch changes neither: its code uses `EFS_PROTOCOL_VERSION` and
`IDENT_VERSION` by name. Both refusals are shown once by the real programs with their final text, each naming the
action ("format the cluster afresh"; "use a client of the same release"). Not read: whether the RDMA data path declares the same way.


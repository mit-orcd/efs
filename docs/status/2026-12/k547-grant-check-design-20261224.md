# K547: what a member checks about the sender, and a rule for it (design, not built)

For [K547](../k/K547.md), bucket 1.0.2. Verdict: **defect shown** (FAIL) on the Mac, by the red unit
`tests/test_k547_grant.c` (build line in its header): a session with no open on a 0600 file publishes to a lane
of either group and chmods it to 0666, 3 of 3 accepted. Source `6bff6dad0647`, read on the Mac; no host run.

## Apply paths that change a file's bytes, size or attributes

`raft_host.c` = `src/server/raft_host.c`. "Session" = the sender's session is current.

| Command (raft_host.c line) | Checks about the sender |
| --- | --- |
| REPORT_PUBLISH 3906, REPORT_APPEND 3992 | session; `efs_delegation_publish_group` (delegation.c:214) |
| PUBLICATION 3854 (publish.c:890) | the same function |
| with grant 0 (delegation.c:166) | **nothing**: accepted unless someone holds exclusive rights |
| SETATTR 2476 | session; no grant in flight (`unbarred`) or the sender's barrier; no open, no uid |
| UTIMENS 2545 | the same (attr.c:561) |
| XATTR 2503 | the request id only; no session check seen |
| TRUNCATE 2606 (append.c:525) | session; SHARED phase or the sender's barrier; compares what was seen |
| APPEND_ATOMIC 3275, CATCHUP 3289 | session |
| APPEND_COMPLETE_ATOMIC 5429 | the reservation's owner |
| ACTIVATE_LANE 2659 | session in the fenced form; the unfenced form is also accepted |
| CREATE/UNLINK/RENAME/LINK (nlink, ctime) | session, names; no open |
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

**The other group.** Lease rows live in the inode's group. A lane of the other group cannot read them at apply.
Lane 0 is always in the inode's group, so one-chunk files are covered.

| Option | Covers | Cost per write |
| --- | --- | --- |
| A: check at apply in the inode's group, and in ACTIVATE_LANE | home lanes; a new lane of either group | one KV point read per file per REPORT; no new entry, row or wire byte |
| B: A, plus the other group's leader asks the home group before proposing | every lane, but only the proposer checks | one cross-group read per (mount, file), cacheable |
| C: mirror open leases to the other group | every lane, at every replica's apply | one raft entry per open for writing |

**Recommended: B.** The case to stop is a wrong inode number, not a hostile member, so a check by the proposer
is enough, and C puts a write on every open. With B the red unit's "other group" line stays accepted at apply;
its test then has to go through the handler. If the invariant must hold at every replica, it is C.

## SETATTR, UTIMENS, XATTR, TRUNCATE by path

No open exists (`chmod(path)`), so there is no grant to ask for, and the member is told no caller uid: the
client alone checks permission (lookup.c:446). The only member-side rule would be to send the caller's uid and
groups in the command and check ownership at apply. It stops a wrong number, not a forged uid, and changes four
commands. **For fable to decide separately; not part of the rule above.**

## Upgrade from 1.0 or 1.0.1

A changes what apply accepts, so members of different builds would diverge. No mixed builds and no kept stores:
a freshly formatted cluster (AGENTS.md). The fix must make an older member or store refuse loudly, for instance
by the protocol number (27 now, protocol.h:496). Not checked: whether members compare it with each other or
with their store.

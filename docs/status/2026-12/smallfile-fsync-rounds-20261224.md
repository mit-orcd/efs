# One 4 KiB file: open(O_CREAT), write(), fsync(), close(), one thread

**Verdict: NOTRUN.** Source reading at devel `053dd76e95bb` and figures from traces other sessions kept. Nothing
was built or run. Asked for Mike's goal of beating NFS with three servers (D5,
[d5-reference.md](d5-reference.md): NFS ahead 6.92x on 0-byte and 8.10x on 4 KiB creates at one rank).

**D5's create rows call no fsync()** (mdtest runs without `-y`, [d4-mdtest.md](d4-mdtest.md)). There `close()`
publishes the data: it waits for R6 to R9 below and not R10. D5's fsync row is ior with 16 MiB files, another shape.

## Waited round trips, in order

Times, two sources that must not be added to each other:

- **T** = medians of 5 files, grok-4's kept trace of `1c52ade33` (board #656 post 3444; read from its `post.txt`,
  not measured again): client fcstor004, members on fcstor007 to 009, one store each, TCP. open 1.65 ms,
  write 0.06, fsync 4.64, close 0.02.
- **K** = [k256-create-steps-20261223.md](k256-create-steps-20261223.md): three members on one host and one drive,
  TCP; `open()` 7.0 ms.

| # | call | round trip | waits for | T (us) | drive syncs it waits on | already planned? |
| --- | --- | --- | --- | ---: | --- | --- |
| R1 | open | LOOKUP (kernel) | read | 97 | none | |
| R2 | open | parent GETATTR | read | 104 | none | |
| R3 | open | CREATE_RETAINED probe | read | 102 | none | |
| R4 | open | CREATE_RETAINED | 1 commit | 543 (K: 3,500) | Raft log, quorum | |
| R5 | open | LEASE_EDGE_DEFERRED: open lease, clear pending | 1 commit | 468 (K: 3,400) | Raft log, quorum | K256 "For 1.1", K339 lease commands at 1.2; no row owns it |
| | write | none waited; a rights query is sent behind it | | 58 | none | |
| R6 | fsync or close | rights query: the answer waits until both groups know the grant | read behind 2 commits (MIRROR, SYNC) | 885 | 2 Raft log | **K345 option B, alpha 1.3, needs Mike's word on D83** |
| R7 | fsync or close | put ticket admit | 1 commit | 636 | Raft log | K445, T1, T2c (throughput; none removes it for one writer) |
| R8 | fsync or close | PUT, three fragments side by side | member write | 752 | none | |
| R9 | fsync or close | REPORT (size, chunk map) | 1 commit | 596 | Raft log | |
| R10 | fsync | DATA_COMMIT, three members side by side | store barrier | 1,153 | `syncfs()`, then the record's `fdatasync()` | [Dec 8](fsync-data-commit-20261208.md): three sharing ideas no-go |

So: `open()` 3 reads and 2 commits; `fsync()` 5 rounds in series; `close()` after it none.

**Not waited, but on the same drives.** Ticket settle, lease close, the give-back of the new file's rights
([K334](../k/K334.md)), session collect. Per new file T's members made about 29 syncs each: 14 Raft log, 14 KV
WAL, 1 `syncfs()`, 1 record. The KV WAL sync runs on its own worker and no reply waits for it (only the applied
checkpoint reads `cursor_durable`, `raft_host.c:9525`). One idle drive does a 4 KiB `fdatasync()` in 0.26 ms and two
streams halve each other ([drive-fdatasync-floor.md](drive-fdatasync-floor.md)). Whether fewer KV syncs are safe was
not studied. The counts agree with what I can name for open + close (5 log syncs: R4, R5, MIRROR, SYNC, lease
close; K256 measured about 5) and for an overwrite's write + fsync (3: R7, R9, settle; Dec 8 measured 3.07). The
rest of T's 14 I did not match one by one.

**Planned items and this count.** K401 (read-ahead), C1b (damaged copies), C3 (stored length; fewer bytes in R8, no
round) and D173 (metadata-only cluster) remove none of R1 to R10. "DIR_LANE" I did not find as a plan item; the
directory's lane stamp is inside R4's own batch.

## The floor: what has to be waited for

"Waited" counts steps the program sits through; a commit is one quorum-durable Raft command. Times add T's
medians (round trips above) and T's client remainder, which is not in any round trip: 0.33 ms in `open()`,
0.62 ms in `fsync()` (used for `close()` too), plus `write()` and `close()`. Floors are sums of parts, not
measurements. **Standing** = no decision of Mike's reopened and no ticket change. **Idea** = also a put ticket
handed out by the CREATE, which changes K13.

| per file | today: rounds / commits / ms | floor, standing | floor, idea | today / floor | D5: NFS ahead, today -> at floor |
| --- | --- | --- | --- | --- | --- |
| (a) create + close, 0 bytes | R1-R5: 5 / 2 / 1.67 | R1, R4: 2 / 1 / 1.00 | same | 1.7x | 6.92x -> 4.1x |
| (b) 4 KiB + close | R1-R9: 9 / 6 / 5.20 (from source; T has no close without fsync) | R1, R4, R7, R8, R9: 5 / 3 / 3.66 | R1, R4, R8, R9: 4 / 2 / 3.02 | 1.4x, idea 1.7x | 8.10x -> 5.7x, idea 4.7x |
| (c) 4 KiB + fsync | R1-R10: 10 / 6 / 6.37 | R1, R4, R7, R8, max(R9, R10): 5 / 3 / 4.21 | R1, R4, R8, max(R9, R10): 4 / 2 / 3.58 | 1.5x, idea 1.8x | no D5 row |

**The floor is still slower than NFS, by about 4x to 6x, and the part is the commit and the data steps.**
The D5 column assumes D5's run behaves like T (other commit and hosts; D5 keeps ratios, not times). Under
that assumption NFS takes about 0.24 ms per 0-byte file, and EFS's one CREATE commit alone is 0.54 ms. A member
`fdatasync()` in T's cell has a median of 0.25 ms (p90 0.62), so drive sync is about half a commit; a whole
read round (LOOKUP) is 0.10 ms, so network is not what keeps the floor up. FUSE and client work (about 1 ms in
(b)) matter next. Even data carried inside the REPORT commit (no ticket, PUT or barrier; not studied) leaves (b)
at about 2.3 ms, NFS still about 3.5x ahead.

### What each removal needs

| removed | how | needs | stops or risks |
| --- | --- | --- | --- |
| R2, R3 | client keeps the directory's layout and computes the CREATE's shard; the server applies setgid | wire change | a moved layout is already sealed and retried (K184, `raft_host.c:22558`); a cached setgid or group would be stale, so inheritance has to move to the apply |
| R5 wait | CREATE's apply writes the grant; R5 is sent behind the reply | D83 already says "in the create itself" | change 1 below |
| R6 wait | wait for the rights query before R9, not before R7 | client only | change 3 below |
| R6 commits (MIRROR, SYNC) | none while the file has no lane in the other group | **K345 option B, alpha 1.3, Mike's word** | one commit cannot write both groups: MIRROR goes to group home^2, SYNC home. A new file's inode takes the dentry's shard (`create.c:230`) and lane 0 is the inode's shard, so a one-chunk file never publishes there. The mirror row's readers are publication (`publish.c:890`, `raft_host.c:3941`) and the SYNC proof; a missing row reads as "shared", so a later chunk in the other group needs it written first |
| R7 | CREATE reserves a ticket for chunk 0 (same group as the inode, so one commit) | **K13 change** | see below |
| R10 as a separate step | beside R9 | client only | change 2 below |

**A ticket handed out at create.**
- K13: the ticket holds the body's digest, checksums and nodes (`put_ticket.h`), none known before `write()`. A blank
  reservation means the member can no longer check the bytes against the ticket.
- Unused tickets: every 0-byte file leaves one to reject and settle (a commit nobody waits for, batched), and a stream
  retires only from its head (`put_ticket.c:444`), so a file held open without a write holds every later ticket; 4096
  live tickets per session and lane shard.
- K372 (abandoned create): the seal has to reject the reservation too.
- A second mount opening in between does not stop it: a ticket is no permission, publication checks the right.
- D83 does not stop it. Metadata against data group does not for chunk 0; chunks 1 and up can be in the other group.

Also in R8: each member asks the lane leader for the ticket's state before storing (`put_upload.c:122`); that
read stays in every floor.

## Changes (numbered as sent first)

Change 1 is worth building alone: nothing above absorbs it. **Change 3 is new and the largest without a decision**
(0.89 ms of each new file's first `close()` or `fsync()` on T's TCP cell; its RDMA cell shows a median of 0, not
explained, so the gain depends on how long ago the query was started).

### 3. The rights query is waited for before REPORT, not before the ticket

`put_ticket_owner.c:257` calls `file_grant()`, which blocks until both groups know the create's grant. Admission
checks no right (`put_ticket.c:368-391`); publication does (`delegation.c:181`), and the grant's value is known
before the query. So R7 and R8 can run while the query does (1.39 ms against 0.89 on T).
- **Keeps:** nothing is published under a grant the members have not confirmed; a failed query sends no REPORT and
  the tickets are settled as rejected.
- **Touches:** `put_ticket_owner.c`, `efs_fuse/delegation.c`, the REPORT send.
- **Red unit:** hold the query's reply (the `grant-view` fault hold exists): PUT_TICKET_ADMIT must be sent. Mutants:
  REPORT sent before the answer; a failed query still publishes.

### 1. open() does not wait for R5

R4's apply writes the lease, pending under the create's token. **It does not write the grant** (an earlier version of
this page said it did): R5's apply does, in `efs_delegation_created()` from `session.c:1496`, when the edge is OPEN
with CLEAR_PENDING. So the change moves that row into CREATE's batch, and K372's seal of an abandoned create has to
remove it; a create whose reply is lost must not leave a right no handle knows about.

- **Gain:** one of two waited commits of `open()`: 3.4 of 7.0 ms (K), 0.47 of 1.65 ms (T). Every create, with or
  without fsync(), so D5's create rows too. In one directory the kernel runs creates one at a time, so the rate
  rises by the same share. It does not come near 7x alone.
- **Needed, or the wait only moves to close():** the grant in R4's apply and its bit in R4's reply (wire change);
  R5 goes behind the reply in the order `open.c` already keeps with OPEN and CLOSE of the inode.
- **fsync() returning 0:** unchanged, it waits for none of this. **To show before building:** a pending lease holds
  an unlinked file against reclaim as an open lease does, and a mount that dies before R5 leaves nothing behind.
  Neither was checked.
- **Touches:** `efs_fuse/namespace.c` (about line 256), `efs_fuse/open.c` (`efs_open_acquire_created`), the
  CREATE_RETAINED reply in `raft_host.c` and `protocol.h`.
- **Red unit:** slice the create path with the lease RPC held: `open()` must return (today it does not). Mutants:
  CLOSE passes R5; a ticket goes before the grant is known. `test_meta_apply` `test_create_initial_lease_atomic`
  already pins that R4 writes the lease; add the reclaim arm there.

### 2. fsync() sends DATA_COMMIT when the PUTs are answered, beside REPORT

Today `fuse_fsync_run()` (`efs_fuse/write.c:1095`) calls `efs_client_data_commit()` after the flush and REPORT have
returned. The fragments are already recorded at PUT acknowledgement (`efs_client_stripe_note`).

- **Gain:** the shorter of R9 and R10: 0.60 of 4.64 ms (T, 13%); 0.53 of 2.92 ms (Dec 8, RDMA, overwrite, 18%).
  fsync() only: nothing for D5's create rows. I found no row or plan that has it.
- **fsync() returning 0 still means both:** the REPORT accepted, and every fragment proven durable or its stripe
  marked degraded. The same messages go to the same members (the Dec 8 ruling on K35/K106 timing is untouched).
  A degraded mark needs a published object (`data_commit.c:759`), so a proof that finds a member missing waits for
  the REPORT and runs again; a REPORT that is replayed with new objects is proven again.
- **Touches:** a start point after the PUT phase inside the flush, `data_commit.c`, `efs_fuse/write.c`.
- **Red unit:** slice `fuse_fsync_run` with stubs whose flush holds the REPORT until DATA_COMMIT has been asked
  (today: never). Mutants: return 0 before the REPORT's answer; mark degraded before publication; skip the second
  proof after a replay.

Smaller, not designed: R2 and R3 are reads in front of the create (0.21 ms of T's 1.65).

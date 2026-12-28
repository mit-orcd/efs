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
| (b) 4 KiB + close | R1-R9: 9 / 6 / 5.22 (from source; T has no close without fsync) | R1, R4, R7, R8, R9: 5 / 3 / 3.66 | R1, R4, R8, R9: 4 / 2 / 3.02 | 1.4x, idea 1.7x | 8.10x -> 5.7x, idea 4.7x |
| (c) 4 KiB + fsync | R1-R10: 10 / 6 / 6.37 | R1, R4, R7, R8, max(R9, R10): 5 / 3 / 4.21 | R1, R4, R8, max(R9, R10): 4 / 2 / 3.58 | 1.5x, idea 1.8x | no D5 row |

**The floor is still slower than NFS: 2.2x to 4.5x on T's hosts, 4x to 6x if D5's hosts keep their factor over T.**
An earlier version put NFS at 0.24 and 0.64 ms a file, taken from T's times; that was wrong.
[d4-mdtest.md](d4-mdtest.md) has E0's own rates in D5's set-up: 316.5 creates/s at 1 rank, 0 bytes (3.16 ms) and
150/s at 4 KiB (6.67 ms). With D5's ratios, NFS is about **0.46 ms** and **0.82 ms** a file (derived: D4's binary is
`1e6cabc97`, D5's `f3ef950d96`; D5's own E0 rates are only in its raw logs). T did the same calls in 1.67 and
5.22 ms, 1.9x and 1.3x faster than D4; not explained. See the NFS caveat below before reading any of these.
- The remainder the floors keep (0.36 ms in (a), 1.03 ms in (b)) is mostly two reads outside R1-R10 and about 0.17
  and 0.5 ms of the client's own time (below).
- The CREATE commit is 0.54 ms. A member `fdatasync()` in T's cell has a median of 0.25 ms (p90 0.62), about half
  of it; a whole read round (LOOKUP) is 0.10 ms. Network is not what keeps the floor up.

**These figures are for one isolated file; D5 is a stream of 64.** In T only 7 of the 14 Raft log syncs per member
fall inside the calls; in a stream the rest land on the next file's CREATE. The steady-state figure on hand is
K256's 7.0 ms per `open()`. Commits per file, waited or not, counted from source (T's 14 syncs say the count is
not complete):

| per file | today | floor, standing | floor, idea |
| --- | --- | --- | --- |
| (a) 0 bytes: CREATE, R5, MIRROR, SYNC, lease close | 5 | 5 | 6 (the unused ticket is settled) |
| (b), (c): those, admit, REPORT, ticket settle | 8 | 8 | 7 |

So the standing floor cuts no commit; it only stops waiting for them. Mike's answer under D83 was "Cut commits
first". Only K345 option B (MIRROR and SYNC, 2 per file) and the ticket idea remove any.

### What each removal needs

| removed | how | needs | stops or risks |
| --- | --- | --- | --- |
| R2, R3 | client keeps the directory's layout and computes the CREATE's shard; the server does the parent checks and setgid | wire change | a moved layout is already sealed and retried (K184, `raft_host.c:22572`); the directory write-and-search check and setgid use the fresh parent today (`namespace.c`, `check_dir_wx`), so both have to move to the server |
| R5 wait | CREATE's apply writes the grant; R5 is sent behind the reply | D83 already says "in the create itself" | change 1 below |
| R6 wait | wait for the rights query before R9, not before R7 | client only | change 3 below |
| R6 commits (MIRROR, SYNC) | none while the file has no lane in the other group | **K345 option B, alpha 1.3, Mike's word** | one commit cannot write both groups: MIRROR goes to group home^2, SYNC home. A new file's inode takes the dentry's shard (`create.c:230`) and lane 0 is the inode's shard, so a one-chunk file never publishes there; publication at home also refuses while the mirror is pending (`delegation.c:181`), so B changes that too. The mirror row's readers are publication (`publish.c:890`, `raft_host.c:3941`) and the SYNC proof; a missing row reads as "shared", so a later chunk in the other group needs it written first |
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

**A second mount and the rights.** With the grant in CREATE's apply, another mount can open the file before the
creator has attached it. By source, the creator's watcher then makes a record for the unknown file and answers the
recall (`delegation.c:783`), and `efs_delegation_attach()` afterwards sets grant 1 and exclusive regardless
(`:893`), a stale right. The same window exists today between R5's apply and its reply; change 1 widens it and has to
make attach check for it. Not tested.

## Many processes: 48 and 64 ranks, 64 directories, 0 bytes

**NFS caveat.** D5 records only the client's mount line (`vers=4.2,...,proto=rdma`). The server's export option
(`sync` or `async`), where it logs, and its drive cache are not recorded and cannot be read from the client. **We do
not know that this NFS server makes a create durable before it answers. If it does not, every ratio on this page
compares a durable create with one that is not.** `exportfs -v` and the drive settings on the server would settle it.

| | 48 ranks | 64 ranks (hardware threads) |
| --- | --- | --- |
| EFS today, creates/s (D4) | 2,156 | 2,574 |
| NFS, derived with D5's 14.17x and 15.32x | 30,500 | 39,400 |
| time per create in a rank, queueing included, EFS / NFS | 22 ms / 1.57 ms | 25 ms / 1.6 ms |
| time one create holds its directory, EFS at most / NFS needs (see below) | 12.8 ms / 0.91 ms | 12.5 ms / 0.82 ms |
| creates per Raft log entry | 1: CREATE is not batched (batches exist for tickets, transactions, lease cleanup) | 1 |
| creates per drive sync, per member | not counted: D4 ran the stock build | not counted |

Nearest counts: [K256](k256-create-steps-20261223.md), 8 processes, a directory each, one drive for three members:
about 1 Raft log sync per file per member, so about one create (5 entries) per sync; with one process 5 syncs. T's
16-file cell: about 6.5 log syncs per file against 14 alone. A member has one log store for both groups
(`raft_host.c:16494`), so the groups share syncs.

| what limits it | what is known | bound |
| --- | --- | --- |
| kernel lock on the directory, held across the whole create | VFS, so it binds NFS's client too. mdtest 4.0.0 source: without `-u`, `-I 1` makes 64 directory loops, every rank walks them in the same order with no barrier between, so ranks queue behind one another; not a directory per rank | today R1 to R5 are held (R1 LOOKUP inside it) |
| one directory | 372 creates/s at 48 ranks; NFS derived 3,100/s (8.34x). A floor create holds the lock for a lookup and one commit, at least 0.64 ms on T: **at most about 1,500/s, so one directory cannot reach NFS by sharing commits** | per directory |
| one group per directory | 64 directories spread over both groups; not the limit here | |
| one pump thread and one `h->mu` per member, for both groups | `host_pump()`; hold times not counted at this load | unknown |
| the client (one mount) | the same mount did 20,000 stats/s at 48 ranks; limits by constant: 128 FUSE threads, 128 pending creates, a 64-slot opid window per session and shard (equal to the rank count at 64). Whether session commands go out one at a time: **not read** | reads not below 20,000 requests/s; creates unknown |
| the second commit of `open()` | inside the lock hold | change 1 |

**Creates in service are fewer than ranks.** mdtest 4.0.0 releases all ranks together and each walks the same 64
directories in the same order. In an ideal train of R ranks the mean number of creates holding a directory is
64R / (63 + R): **7.2 at 8 ranks, 27.7 at 48, 32.3 at 64**; variation only lowers it. So the time one create holds its
directory is at most:

| ranks | creates/s | hold, at most | NFS would need |
| --- | --- | --- | --- |
| 1 | 224.6 | 4.5 ms | |
| 8 | 1,201.6 | 6.0 ms | |
| 48 | 2,155.7 | 12.8 ms | 0.91 ms |
| 64 | 2,573.9 | 12.5 ms | 0.82 ms |

**If one drive sync carried N creates** (N is at most 28 at 48 ranks and 32 at 64), the rate is the least of:

| bound | formula | with today's figures, 48 ranks |
| --- | --- | --- |
| waiting | creates in service / (waited commits x commit time) | at 0.54 ms (T, unloaded) 25,600/s with 2 commits, 51,000/s with 1; at 4.2 to 5 ms (loaded one-drive runs below) 2,800 to 6,600/s |
| drive | syncs/s x N | N = 24: 16,000/s at 1.5 ms a sync (one drive shared, K256), 90,000/s at 0.26 ms (idle drive) |
| apply, one lane per member | 47,795/s for one create with its chunk, **the store alone** (`efs-kv-bench`, no Raft, no RPC, 8 million files; 17,609/s at 134 million; `claude/d184-store-fill:docs/status/2026-12/d184-store-fill-20261224.md`, `d6ce31876b`, not on devel) | below 47,795/s: a FUSE create is several commands, not one |

Kept rates by rung:

| rung | creates/s | commits/s | conditions |
| --- | --- | --- | --- |
| store alone | 47,795 | none (47,795 applies/s) | one applier |
| cluster, no FUSE | 6,330 | 6,330 (one commit a create assumed) | 32 loaders, 32 directories, TCP loopback, one drive (`claude/d178-fill-state:docs/status/2026-12/d178-fill-plan-20261223.md`, `d43be23a31`) |
| cluster, no FUSE | 3,832 | 3,832 (one a create assumed) | 16 workers, 64 directories, RDMA loopback, one drive (d173-on-devel page, not on devel) |
| FUSE (D4, 48 ranks) | 2,156 | about 10,800 if each file's 5 commands are 5 commits (counted from source for one file) | TCP, a drive per member |

**Answer.** Load adds about 3x to the time a create holds its directory (4.5 ms alone, 12.8 ms at 48 ranks); the rest
of the 22 ms per rank is queueing behind the other ranks in the same walk, which NFS pays too. NFS's rate at 48 ranks
needs a hold of at most 0.91 ms. T holds 1.65 ms alone and the standing floor about 1.0 ms, so **with today's walk
the floor is at or above the whole budget before any load.** Sharing commits raises the drive bound, not the hold.
No kept run says which of the pump, `h->mu` or the sync adds the load part. One 48-rank run with the batch counters
(`EFS_BATCH_OBS`) and in-flight counts would.

## The client's own time: about 0.17 ms (create) and 0.5 ms (4 KiB), not 0.36 and 1.03

**Correction.** The 0.36 and 1.03 ms were "call time minus the rounds R1-R10", and R1-R10 is not all the waited
traffic. Every frame in T's `tcp-1` cell shows two more waited reads: an `open()` sends a LOOKUP about 200 us long
**before** R1 (R1 is its second LOOKUP, as K256 also saw), and `fsync()` waits for a GETCHUNKS of about 130 to 230 us
before the rights query. Own time below is the call minus the union of every request-reply interval started in it
(medians, 5 files).

| call | call time, us | own, us | where |
| --- | --- | --- | --- |
| `open()` | 1,649 | 149 | about 25 to the first LOOKUP, 36 between the two LOOKUPs, the rest between rounds and 28 after the last reply |
| `write()` | 58 | 15 | |
| `fsync()` | 4,642 | 305 | about 70 to GETCHUNKS, 145 from its reply to the rights query, the rest between rounds |
| `close()` | 20 | 20 | no request |

- **(a)** about 170 us; **(b)** under 500 us. The floors (1.00, 3.66, 3.02 ms) are unchanged, because they kept the old
  remainder, which contains the two reads. Removing those too could take about 0.3 ms more from (b) and 0.2 ms from
  (a); whether each can be removed is not examined.
- The 16-process cell cannot be split this way: other processes' requests cover the gaps.
- **Tracing:** T's client ran with a preload that writes one log line per frame (a formatted `write()` under a mutex)
  and copies each frame. An `open()` logs about 12 lines. At an assumed 2 to 5 us a line that is under 60 us of the
  149: **an estimate, there is no untraced arm.**
- No profile of the client's CPU in these calls was found. Board thread 656 read the same logs and closed with "the
  client's own work between them is small".

## Changes (numbered as sent first)

Change 1 is worth building alone: nothing above absorbs it. Its price is more than the first
estimate (grant moved into CREATE's apply, the seal, the attach check, a longer P25 window) for 0.47 of 1.65 ms on T. Change 3 has the largest possible gain without a
decision; I found no row or page that proposes it.

### 3. The rights query is waited for before REPORT, not before the ticket

Gain: **0 to 0.9 ms** of a new file's first `close()` or `fsync()`. T's TCP cell waits 0.89 ms; its RDMA cell shows a
median of 0 for the same round while `fsync()` still takes 4.12 ms, so the query had often been answered already.
K397 ([by-hand page](byhand-checks-20261214.md), part 1b) rules that a publication must not go out after a failed
query, and that admission does not check the grant; the change keeps the first and relies on the second.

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
- **fsync() returning 0:** unchanged, it waits for none of this.
- **A pending lease against reclaim: it holds the file, by source.** `efs_lease_any()` counts every lease row but a
  closed replay record (`session.c:890-908`), and reclaim asks it (`reclaim.c:28`, `sweep.c:427`).
  `test_create_initial_lease_atomic` already unlinks a pending-created file and finds it surviving with `nlink` 0.
- **A mount dying before R5.** Today: a linked, empty file and a pending lease, no right; other mounts use the file,
  and fencing the session deletes the lease with its other lease rows (`efs_session_cleanup_select()` takes them by
  owner, whatever their value). With the grant in CREATE's batch it also leaves an exclusive right: another mount's
  `stat()`, `open()` or `unlink()` of that file returns -1 `EIO` after 30 s until the operator fences the mount
  ([limits page](../../using/alpha-1.0-posix.md), P25). The completed fence releases it by owner, whatever lease the
  session holds (D92, `session.c:365`). Today that window needs a mount to die with the right already handed to it;
  change 1 adds the time between R4 and R5.

- **Touches:** `meta_apply/create.c`, `session.c` and `delegation.c` (`efs_delegation_created`), the abandon seal, the
  CREATE_RETAINED reply in `raft_host.c` and `protocol.h`, `efs_fuse/namespace.c` and `open.c`,
  `efs_fuse/delegation.c` (attach).
- **Red unit:** in `test_meta_apply`, CREATE's apply must write the EXCLUSIVE rights row (today it writes none);
  the seal must remove it. In a client slice with the lease RPC held, `open()` must return. Mutants: CLOSE passes R5;
  a ticket goes before the grant is known.

**Build with it:** the rights query has only to finish before REPORT, not before the ticket (change 3 below).
Moving the grant into CREATE starts that query earlier; waiting for it later takes it off the path.

### 2. fsync() sends DATA_COMMIT when the PUTs are answered, beside REPORT

Today `fuse_fsync_run()` (`efs_fuse/write.c:1095`) calls `efs_client_data_commit()` after the flush and REPORT have
returned. The fragments are already recorded at PUT acknowledgement (`efs_client_stripe_note`).

- **Gain:** the shorter of R9 and R10: 0.60 of 4.64 ms (T, 13%); 0.53 of 2.92 ms (Dec 8, RDMA, overwrite, 18%).
  fsync() only: nothing for D5's create rows. I found no row or plan that has it.
- **fsync() returning 0 still means both:** the REPORT accepted, and every fragment proven durable or its stripe
  marked degraded. The same messages go to the same members (the Dec 8 ruling on K35/K106 timing is untouched).
- **As first written here it was unsafe with a member down.** An earlier version said such a proof "waits for the
  REPORT and runs again". Today's proof does not: when the mark answers NOT_FOUND for an unpublished stripe it calls
  `stripe_close_for_absence()` (`data_commit.c:759-770`, `:481`), which settles the ticket on the lane group and fences
  a later publication, here the REPORT in flight. A scratch run of `test_data_commit.c` showed one
  `efs_client_put_terminal()` call for an unpublished stripe with one member down. **Rule for the change:** the early
  proof sends COMMIT only; marking and closing wait for the REPORT's answer, and a REPORT replayed with new objects is
  proven again.
- **Touches:** a start point after the PUT phase inside the flush, `data_commit.c`, `efs_fuse/write.c`.
- **Red unit:** slice `fuse_fsync_run` with stubs whose flush holds the REPORT until DATA_COMMIT has been asked
  (today: never). Mutants: return 0 before the REPORT's answer; mark degraded before publication; skip the second
  proof after a replay.

Red unit for change 2, no repair: `tests/test_fsync_commit_beside_report.py` on `claude/k-fsync-commit-red` (not in the
Makefile). Red on `053dd76e95bb` in its `beside` arm only, which asks for the REPORT and the proof under way together:
a proof that merely moves before the REPORT stays red. A throwaway overlapping repair passes; with it, skipping the
second proof turns `replay` red and ignoring the REPORT's answer turns `fail` red. It does **not** pin the member-down
rule above (no arm with a member down yet). About 6 s on today's tree (its 2 s waits); not run with gcc or Python 3.9.

Smaller, not designed: R2 and R3 are reads in front of the create (0.21 ms of T's 1.65).

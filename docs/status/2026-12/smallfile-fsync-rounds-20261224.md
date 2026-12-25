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

## The two changes with the largest gain not already scheduled

Larger than change 2 but scheduled: R6 (885 us, and 2 commits per file) is K345 option B.

### 1. open() does not wait for R5

R4's apply already writes the lease, pending under the create's token, and the grant (D83). R5 turns the pending
lease into an open one and answers "the rights are yours" (`raft_host.c:17892`). The pending form is what lets a
create with a lost reply be sealed or abandoned (K372); after a good reply only R5's two effects are left.

- **Gain:** one of two waited commits of `open()`: 3.4 of 7.0 ms (K), 0.47 of 1.65 ms (T). Every create, with or
  without fsync(), so D5's create rows too. In one directory the kernel runs creates one at a time, so the rate
  rises by the same share. It does not come near 7x alone.
- **Needed, or the wait only moves to close():** R4's reply carries the grant bit R5 carries now (wire change);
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

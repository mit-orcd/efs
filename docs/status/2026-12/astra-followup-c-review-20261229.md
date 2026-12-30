# Review of Astra's follow-up package C on 1.0.2 (fable, Dec 29, 2026)

Astra's four measurement steps on unchanged 1.0.2 (`4cdd730c418f`), TCP, three members on fcstor012, one mount on
fstor007, shared hosts. Measurement only; no product change. The six reports are under
`review-20261217/out/astra-next-20261229c/`. I read all of them, checked three source claims at the tag, and worked
out the figures marked "mine" from Astra's tables. I ran nothing.

Wording: 46 phrases in the six files were reworded by me before the commit (store "root" to "directory", "fault
build" to "test-hook build", "permission check" to "access check", "payload", "captured"); no figure, path or
command changed. One product log line that contains such a word is left as it is printed.

## What the measurements say

| Step | Row | Result | My reading |
|---|---|---|---|
| 1b | K633 | create rate 160.6 files/s up to 65,000 entries, 79.7 beyond 70,000; two further directories fall at their own 65,536 while the cluster already holds far more names | reproduced on 1.0.2; the cost follows the directory, not the cluster |
| 1c | K633 | per create on the leading member: log writes 8.3 to 12.1 in each of the two logs; fdatasync time 12.3 to 19.3 ms; 359 KB written per create, almost all to the find-and-statistics catalogue (`mdraft/query-cache`) | the lost time is the log, not the catalogue (below) |
| 1d | K637, K633 | `unlink()` 595 per second at 60,000 entries, 144 at 200,000; the member writes 3.8 more log records per unlink and 397 KB of catalogue | most of the unlink slowdown is on the members, not in the mount (below) |
| 1a | K633 | NOTRUN: the release build shows neither a directory's layout nor how many entries are left to move | accepted; the reason is in the source lines Astra names |
| 2 | K627, K445 | sync calls per call fall with eight threads for all six operations (create 10.9 to 2.5, append 18.2 to 3.5) | the members already group syncs; one thread pays for every record alone |
| 3 | K608, K275 | of ten requests per `rename()`, four are the kernel's lookups and six the mount's own | two of the six can go without a design change (below) |
| 4 | K391 | after a restart, one `access()` per store for every new piece (4 and 8), none on a first start, none with one store | the checks are real but small: 75 and 132 µs per piece |

## Four things that change what we thought

1. **K633: the time is lost in the metadata log.** The rate falls from 160.62 to 79.72 files/s, that is 6.3 ms more
   per create (mine). The fdatasync time on the leading member grows by 7.0 ms per create, all of it in the two logs,
   and each log gets 3.78 more records per create. The catalogue takes 25 of the 33 extra writes and 99 % of the
   extra bytes but under 1 ms. So the cause to find is: which 3.8 commands per create are added once a directory is
   split, and whether they stop. The same 3.78 appears per unlink at 200,000 entries, long after the split began,
   which speaks against "a migration that ends". Not decided.
2. **A split directory makes a member write about 360 to 400 KB per create or unlink** into the catalogue, against
   2.9 KB before. At 80 creates per second that is about 29 MB/s of drive writes (mine). Time is small today; the
   bytes are a cost that grows with the directory. No row holds this (searched "query cache", "catalogue":
   [K610](../k/K610.md) is its size limit). A new row is the tech lead's.
3. **K637 is mostly not a client cost.** The unlink slows by 5.3 ms per call (mine, from 595.36 and 143.91 per
   second); 3.0 ms of that is fdatasync time on the member and 3.8 ms all traced member time. What is left for the
   mount's rescan of the directory is at most about 1.5 ms, and it was not measured by itself. For the 1.0.6 scope
   this means K637 cannot be judged before a run that separates the two.
4. **K391's likely cause explains about a tenth of it.** One `access()` costs about 17 to 19 µs. With 14 drives
   that is about 0.25 ms per piece (mine, linear), where the row reports 2.4 ms more per upload. And the restarted
   one-store cluster, which makes no such check, is also slower than its first start (191 against 220 MiB/s, one
   control run). The row's cause line should say: the per-store checks are confirmed and grow with the store count,
   but they are not the 2.4 ms.

## Correction, the same day (found by the rows session, K673)

Point 2 above is too strong. "360 to 400 KB per create or unlink" is an average over a window of 2,000 calls, not
shown to be written with each call: the catalogue's publisher runs on a 60 s timer (`src/server/raft_host.c` 15640),
so the bytes may depend on time and not on calls, and a slower run then looks worse per call. "2.9 KB before" is
all of the member's writes per create below the split, not catalogue writes. What stands: in these windows a member
wrote that much catalogue in a split directory and none in a small one. Astra's next package counts bytes per
publication and publications per second.

## Commands per call (mine, from Astra's applied-index columns and log writes, one thread)

| Call | Records in each log per call | Syncs per call | Calls per second, 1 and 8 threads |
|---|---:|---:|---|
| create (open with O_EXCL, close) | 8.0 | 10.9 | 143 and 919 |
| 4 KiB `write()` with O_APPEND | 10.5 | 18.2 | 73 and 177 |
| `rename()` | 9.0 | 8.5 | 191 and 654 |
| 4 KiB `pwrite()` and `fsync()` | 3.1 | 7.3 | 131 and 476 |
| `unlink()` | 1.0 | 2.0 | 628 and 1,839 |
| `mkdir()` | 1.0 | 2.4 | 649 and 1,905 |

A create is eight replicated commands where a mkdir is one, and it is 4.5 times slower. A 4 KiB append is ten or
eleven commands and puts 35 KB into the two logs for 4 KiB of data. This is the plainest lead for the goal "faster
than NFS with three servers": name the eight, nine and ten commands, and see which are owed.

## Rename, request by request (K608)

Confirmed in the source at the tag: the mount reads the source parent, looks the source up, reads the destination
parent again even when it is the same directory (`src/client/efs_fuse/release.c` 135 to 152), and after the commit
reads the parent once more and discards the answer (`src/client/ops.c` 2418 to 2424). Astra marks the second parent
read "not decided" and the last read "no" for the call itself. That is two of ten requests. Two more (the mount's
own lookups of the old and the new name) repeat what the kernel asked a moment before, but are needed as the code
stands. The kernel's four go away only with K639. So K608 alone removes two requests, perhaps four.

## Checked by me, and not

- Checked at `v1.0.2-alpha`: `submit_and_wait_inner` searches the stores only when there is more than one
  (`src/server/writer.c` 425 to 429); the two parent reads in `release.c`; the read after the commit in `ops.c`.
- Not checked: the traces, the reducer scripts, the archive, the hosts, the other source lines Astra cites.
- All rates are from shared hosts; the comparison across store counts in step 4 rests on three runs and one
  control.

## For the tech lead

- K633: add the 1.0.2 figures and "the extra time is 3.8 more log records per create with their syncs".
- K637: add "member-side time is the larger part at 200,000 entries; client share not separated".
- K391: change the cause line as in point 4.
- K608: add the request-by-request table's result (four kernel, six mount, two removable as the code stands).
- New row candidate: catalogue bytes per create and unlink in a split directory (point 2).
- Rows and numbers are yours; I changed none.

# K186: one read() split into several requests, options (design, Nov 29 2026)

**No fix stays inside the client; nothing is built.** [K186](../k/K186.md) stays parked as a known error
([D67](../decisions.md), blocks alpha: no). Every option that meets D66 needs a new cluster rule (server, probably
wire) or a kernel change.

Facts are the [K186 section of the K185 page](k185-read-truncate-20261127.md#k186-one-read-across-several-requests)
(run on nuc, `04793a68d` plus test hooks, script `scripts/evidence/k186/read_split.py`); not measured again. The
options table adds costs and what the reader gets to that page's list. No run of its own.

## In POSIX terms

B calls `pread(fd, buf, 1 MiB, 0)`; the kernel sends two 512 KiB requests. Between them A truncates and closes.

| A does | B's call returns today | Required (D66) |
| --- | --- | --- |
| `ftruncate(100000)` | 524288, old bytes, no error | old 1 MiB, or new 100000 bytes |
| `ftruncate(0)`, writes 1 MiB | 1048576: first half old, second half new | all old, or all new |

Nothing wrong is stored. Three limits make it a design problem: only the first request's errno reaches `read()` (a
later `EIO` becomes a short count, which is the defect); a short answer ends the call; and two `pread`s of 512 KiB
produce the same two requests as one of 1 MiB, so the client cannot know that a request continues a call.

With K187 and K195 ([this branch's runs](read-two-clients-20261129.md)) these results are the same, and a reader that
holds unflushed data on the file now gets the same results as any other reader (before, it got the old full length,
which was K195). By code; the split case was not rerun.

## Options

| # | Option | B gets in the race | Cost on the normal read path | Server / wire |
| --- | --- | --- | --- | --- |
| 1 | Raise the request size (`max_read` 524288 to 1048576, `main.c`, `plock_init.c`) | `read()` up to 1 MiB with a page-aligned buffer: all old or all new. Above 1 MiB, unaligned (16-byte offset: 1048560 + 16 ...) or `readv` of small buffers (1024 x 1 KiB: 262144 steps): the defect, at another step | no new work; throughput not measured; undoes the reason for 512 KiB (unaligned 1 MiB splits unevenly). 1 MiB is the kernel limit seen | none |
| 2 | Client keeps the old mappings for a guessed continuation | guess right and objects still stored: old 1 MiB. Guess wrong (a new `read()` after A's `ftruncate` returned): pre-truncate bytes, worse than today. Old objects can be gone within about 1 s of a rewrite: defect | per-handle state and pinned mappings | none |
| 3 | Keep the old version for a reader that began before the truncate: members retain superseded and trimmed objects while another session holds the file open, client pins mappings | old version for chunks mapped before the cut; others need a read at an old epoch. The client still guesses where a `read()` ends (the stale read of 2) | pinned mappings; none until a race | new sweep/reaper rule and a view-at-epoch request (wire); store growth with no bound while a descriptor is open |
| 4 | Truncate and shrink wait for, or are refused by, another session's open lease | old 1 MiB: complete, since A's `ftruncate`/`O_TRUNC` has not happened. A gets `EBUSY` (not a POSIX errno for this) or blocks with no limit while any other host holds the file open; two holders that both truncate block each other | read: none. open: fence the mapping and take the size again after the lease commits (about one GETATTR an open; today both are taken before the lease) | server rule at truncate apply plus `open.c`; no wire change found by reading, not proven for the waiting form |
| 5 | Truncate waits only for reads in progress (read lease and recall) | old 1 MiB for synchronous reads. Any expiry brings the defect back; a reader that stops after an exact multiple of the step holds the truncate until `close`; asynchronous reads not worked out | a lease on the read path: a metadata round trip per read, or per open plus recall | new messages and lease state |
| 6 | Kernel marks continuations or fails the whole call (with 3) | old 1 MiB, or an errno | none in EFS beyond 3 | kernel change, and 3's |
| 7 | Client answers every large request short on purpose (considered now) | never mixed, but a large `read()` returns a short count even with no truncate | more system calls on every large read | none; rejected |

A reader on the truncating mount itself shares its session, so 4 does not cover it. Raising the size (1) is the only
small client-only change; it moves the step and does not meet D66, so it is not built. The coordinator does not take it
as a mitigation (Nov 29): it only moves the step and gives up the reason for 512 KiB.

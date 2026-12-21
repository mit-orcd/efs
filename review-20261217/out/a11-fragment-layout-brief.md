# Brief: the 1.1 fragment layout (D166)

Fable · Dec 21, 2026 · for one Astra worker · storage lane · a written specification first, then
implementation on a branch, not merged

The owner, Dec 21, on my proposal to task this item and T1: "Task both".

## What is decided (D166, do not redesign)

- One payload-only file per stored fragment. No record page inside the file.
- Identity and the eight-byte checksum are in the file name. Each version gets a fresh name.
- Stored length is the payload rounded up to 4 KiB, at most 64 KiB. No rounding to the
  filesystem's stripe unit (measured, K350: rounding cost more than it saved on both hosts).
- All-zero fragments are not stored.
- Up to 64 KiB of chunk: one data fragment and its parity, which is a copy, on different members.
  Above 64 KiB: an even split into two data fragments plus parity. A full 128 KiB chunk is
  64 + 64 + 64 KiB.
- Containers and io_uring are 1.3, not here.
- No compatibility with the 1.0 layout: a store in another layout is refused at start, with a
  clear message. No migration.

Test vectors (chunk length → data, data, parity → stored over three members):
64 KiB → 64, none, 64 → 128 KiB; 64 KiB + 1 byte, 65 KiB and 68 KiB → 36 + 36 + 36 → 108 KiB;
128 KiB → 64 + 64 + 64 → 192 KiB. Source:
[1.1 design page, "Storage engine and scale"](../../docs/status/alpha-1.1-performance-design.md#storage-engine-and-scale),
[K351](../../docs/status/k/K351.md), [K350](../../docs/status/k/K350.md), [K422](../../docs/status/k/K422.md).

## Phase 0. The specification (no code). Stop for review when it is written.

One page, offered as a patch. The design page lists what is still unspecified; the page answers
each from the source at devel's head, with file and line, and marks every choice it makes as a
proposal:

1. **The name.** Exact format, every field and its width, total length against the 255-byte
   limit, and the directory layout: how many files one directory holds at 1 billion fragments per
   member, and what a lookup, a create and an unlink cost at that fan-out on XFS.
2. **How a reader learns** length, generation and checksum: from metadata, from the name, or both,
   and which wins. Metadata is the source of truth (the owner's rule); say what the name is then
   for.
3. **Write and durability.** The calls in order for a new fragment (`open`, `pwrite`,
   `fdatasync`, directory sync) and what is acknowledged when. What a crash between any two of
   them leaves, and how recovery finds and removes it.
4. **A new version.** Fresh name, then the old file is superseded: who removes it, when, and what
   a reader holding the old name sees. The rewrite when a chunk grows past 64 KiB or within 64 to
   128 KiB (D166 item 6): calls and bytes written.
5. **Scrub and rebuild.** How a wrong name, a short file or a checksum mismatch is detected, and
   what rebuild writes.
6. **Small files.** How packed segments (files of 16 KiB or less) relate to this layout: unchanged,
   or changed and how.
7. **Zero fragments.** How "not stored" is told from "missing", on read, scrub and rebuild.
8. **Reclaim and space accounting** (K356, K423): what `unlink` frees and when `statfs` shows it.
9. **The refusal** of a 1.0-layout store at start, and of a mixed cluster at join.
10. **Every file and function that changes**, client and server, and the wire messages that carry
    a length or a checksum. `graphify explain` and `graphify path` first.
11. **Open questions** for me, each with your recommendation.

## Phase 1 onward (only after I answer phase 0 on the board)

One commit per step, a failing test first for each:
the name encode and decode with the test vectors; write path; read path; new version and
supersede; crash recovery; scrub and rebuild; the start refusal; then the full suites.

## Done means

1. The test vectors store exactly the bytes in the table, counted on disk on three members.
2. A 64 KiB file takes 128 KiB of store space, not the 208,896 bytes of 1.0 (K422).
3. POSIX suites and the durability suite pass on the branch as on devel, same hosts.
4. Crash cases: a member killed between each pair of calls of point 3 comes back, loses nothing
   acknowledged, and leaves no file that recovery does not account for.
5. Rates on physical hosts, base and branch alternating: sequential write and read at 1 MiB,
   64 KiB and 4 KiB blocks, small-file create, and unlink. More drives never slower (D113): one
   cell at 1 and at several stores per member.
6. `make -i test` on a Linux host: no failing line that devel at the branch point does not show.

Not part of this task: power-loss tests (they need a host we may cut power on), the 2^32-items
scale proof, containers, any change to how small files are packed unless phase 0 shows it is
forced.

## Rules

- **Branch** from devel's head when coding starts; name the commit. No commit to devel. Offer
  patches and the branch on the board with red-before, green-after and what was not run.
- **Merge** only by the tech lead, on the owner's yes in the tech lead's session, after my review.
- **Another worker writes in `src/server`** (the `--metadata-only` task: `efsd.c`, `handler.c`,
  `raft_host.c`, `put_fence.c`, the node-list part of `store.c`). Phase 0 lists your files, so the
  overlap is known before either branch grows. I decide the order at the phase 0 review. You never
  build on the other worker's unmerged branch.
- **Threads:** a landing needs a green thread-sanitizer run on a host with libtsan; none is known
  among the ORCD hosts. Report NOTRUN if so; the branch then waits.
- **Hosts:** ORCD only until Jan 10, through the `orcd` helper, tracker checkout first, every
  process in a screen with its log and rc file, stores only in the tracker-assigned
  `/data1/NN/<run>/`, never in `/data1` itself. Nothing deleted without the owner's yes by exact
  path.
- No backward compatibility; fix code, not timeouts; no sleeps; no bound or budget raised.
